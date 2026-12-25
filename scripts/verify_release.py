#!/usr/bin/env python3
"""Bind a draft and its public readback to the recipe commit and accepted images."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import quote

API_TIMEOUT = 30
ASSET_TIMEOUT = '120s'

try:
    from .verify_staged import load_acceptance
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from verify_staged import load_acceptance


def expected_commit():
    workflow_sha = os.environ.get('GITHUB_SHA', '')
    if not re.fullmatch(r'[0-9a-f]{40}', workflow_sha):
        raise ValueError('GITHUB_SHA must be an explicit full commit SHA')
    return workflow_sha


def lookup(endpoint, allow_missing=False):
    args = ['gh', 'api', endpoint]
    if not allow_missing:
        return json.loads(subprocess.check_output(args, timeout=API_TIMEOUT))
    # Only an explicit API 404 means absent; never create on an auth,
    # transport or malformed response. gh --include emits HTTP headers.
    response = subprocess.run([*args, '--include'], stdout=subprocess.PIPE, timeout=API_TIMEOUT)
    headers, separator, body = response.stdout.partition(b'\r\n\r\n')
    status = re.fullmatch(rb'HTTP/\d(?:\.\d)? (\d{3})(?: [^\r\n]*)?',
                          headers.splitlines()[0] if headers else b'')
    if separator and status and response.returncode == 1 and status[1] == b'404':
        error = json.loads(body)
        if isinstance(error, dict) and error.get('message') == 'Not Found':
            return None
    if response.returncode or not separator or not status or status[1] != b'200':
        raise ValueError('Cannot read GitHub object: ' + endpoint)
    obj = json.loads(body)
    if not isinstance(obj, dict):
        raise ValueError('Malformed GitHub object: ' + endpoint)
    return obj


def creation_attempts(kind, name):
    # Only continue on a confirmed 404 immediately after creation. Never retry writes.
    for delay in (0, 1, 2, 4, 8):
        if delay:
            print(f'Waiting {delay}s for created {kind}: {name}', file=sys.stderr)
            time.sleep(delay)
        yield
    raise ValueError(f'Created {kind} not visible: {name}')


def verify_tag(tag, repository, workflow_sha, *, allow_missing=False):
    ref = lookup(f'repos/{repository}/git/ref/tags/{quote(tag, safe="")}', allow_missing)
    if ref is None and allow_missing:
        return False
    if not isinstance(ref, dict) or ref.get('ref') != f'refs/tags/{tag}':
        raise ValueError('Missing or unexpected exact release tag ref: ' + tag)
    target = ref.get('object')
    seen = set()
    # At most ten annotated tag objects; never follow a cycle or a non-tag object.
    for _ in range(11):
        if (not isinstance(target, dict) or not isinstance(target.get('sha'), str)
                or not re.fullmatch(r'[0-9a-f]{40}', target['sha'])):
            raise ValueError('Missing or malformed release tag object')
        sha = target['sha']
        if target.get('type') == 'commit':
            if sha != workflow_sha:
                raise ValueError('Release tag commit does not match GITHUB_SHA')
            return True
        if target.get('type') != 'tag' or sha in seen:
            raise ValueError('Unexpected release tag object type or cycle')
        seen.add(sha)
        if len(seen) > 10:
            raise ValueError('Release tag chain exceeds dereference limit')
        target = json.loads(subprocess.check_output([
            'gh', 'api', f'repos/{repository}/git/tags/{sha}'], timeout=API_TIMEOUT)).get('object')


def positive_id(value):
    return type(value) is int and value > 0


def find_draft(repository, url, tag):
    prefix = f'https://github.com/{repository}/releases/tag/'
    slug = url.removeprefix(prefix)
    if not url.startswith(prefix) or not re.fullmatch(r'[A-Za-z0-9._-]+', slug) or (
            slug != tag and not re.fullmatch(r'untagged-[0-9a-f]+', slug)):
        raise ValueError('Unexpected uploaded draft URL for ' + tag)
    for _ in creation_attempts('draft', tag):
        release = lookup(f'repos/{repository}/releases/tags/{slug}', allow_missing=True)
        if release is not None:
            break
    if (not isinstance(release, dict) or not positive_id(release.get('id'))
            or release.get('tag_name') != tag or release.get('draft') is not True
            or release.get('html_url') != url):
        raise ValueError('Uploaded draft identity does not match ' + tag)
    return release['id']


def read_release(repository, release_id, tag, draft, notes):
    release = json.loads(subprocess.check_output([
        'gh', 'api', f'repos/{repository}/releases/{release_id}'], timeout=API_TIMEOUT))
    if (release.get('tag_name') != tag or release.get('name') != tag
            or release.get('body') != notes
            or not positive_id(release.get('id')) or release['id'] != release_id
            or release.get('draft') is not draft or release.get('prerelease') is not False):
        raise ValueError('Unexpected release identity/state')
    return release


def verify(tag, accepted, binding, release_id, *, draft=False):
    expected = {entry['name']: entry for entry in load_acceptance(accepted, binding)}
    workflow_sha = expected_commit()
    repository = os.environ['GITHUB_REPOSITORY']
    if not positive_id(release_id):
        raise ValueError('Expected a positive numeric Release ID')
    notes = Path(accepted).with_name('release-notes.md').read_text()
    release = read_release(repository, release_id, tag, draft, notes)
    assets = release['assets']
    if len(assets) != len(expected):
        raise ValueError('Release asset count mismatch')
    if {asset['name'] for asset in assets} != set(expected):
        raise ValueError('Release asset names mismatch')
    for asset in assets:
        name = asset['name']
        row = expected[name]
        if asset['state'] != 'uploaded' or type(asset.get('size')) is not int or asset['size'] != row['size']:
            raise ValueError('Release asset state/size mismatch: ' + name)
        digest = row['digest']
        if asset.get('digest'):
            if asset['digest'] != digest:
                raise ValueError('Release asset digest mismatch: ' + name)
        else:
            # Older GitHub assets may lack digest metadata. Stream a readback,
            # avoiding another firmware-sized allocation or temporary artifact.
            if not positive_id(asset.get('id')):
                raise ValueError('Invalid Release asset ID: ' + name)
            with subprocess.Popen(['timeout', '--kill-after=5s', ASSET_TIMEOUT,
                                   'gh', 'api', f'repos/{repository}/releases/assets/{asset["id"]}',
                                   '-H', 'Accept: application/octet-stream'], stdout=subprocess.PIPE) as proc:
                assert proc.stdout is not None
                actual = 'sha256:' + hashlib.file_digest(proc.stdout, 'sha256').hexdigest()
                status = proc.wait()
                if status in (124, 137):
                    raise ValueError('Release asset download timed out: ' + name)
                if status or actual != digest:
                    raise ValueError('Release asset download mismatch: ' + name)
    if draft or any(not asset.get('digest') for asset in assets):
        # Recheck the bound asset set, ignoring counters such as download_count.
        def asset_identity(rows):
            keys = ('id', 'name', 'state', 'size', 'digest', 'updated_at')
            return sorted((tuple(row.get(key) for key in keys) for row in rows), key=lambda row: row[1])

        latest = read_release(repository, release_id, tag, draft, notes)
        if asset_identity(latest['assets']) != asset_identity(assets):
            kind = 'Draft' if draft else 'Release'
            raise ValueError(f'{kind} assets changed during verification')
    verify_tag(tag, repository, workflow_sha)
    print('Verified release title, notes, tag commit, image names, count, sizes, uploaded state and SHA-256', file=sys.stderr)
    return release_id


def main():
    if len(sys.argv) == 3 and sys.argv[1] in ('--check-tag', '--require-tag', '--wait-tag'):
        option, tag = sys.argv[1:]
        repository, commit = os.environ['GITHUB_REPOSITORY'], expected_commit()
        if option == '--wait-tag':
            for _ in creation_attempts('tag', tag):
                if verify_tag(tag, repository, commit, allow_missing=True):
                    return
        if not verify_tag(tag, repository, commit, allow_missing=option == '--check-tag'):
            print(tag)
        return
    if len(sys.argv) == 4 and sys.argv[1] == '--find-draft':
        print(find_draft(os.environ['GITHUB_REPOSITORY'], *sys.argv[2:]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    ids = parser.add_mutually_exclusive_group(required=True)
    ids.add_argument('--draft-id', type=int)
    ids.add_argument('--public-id', type=int)
    parser.add_argument('tag')
    parser.add_argument('accepted')
    parser.add_argument('binding')
    args = parser.parse_args()
    draft = args.draft_id is not None
    result = verify(args.tag, args.accepted, args.binding, args.draft_id if draft else args.public_id, draft=draft)
    if not draft:
        print(result)


if __name__ == '__main__':
    main()

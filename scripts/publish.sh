#!/usr/bin/env bash
set -euo pipefail

# Read-only freshness gate; API errors/malformed replies fail closed.
# Ref checks and Release writes are separate operations, not atomic.
current_main() {
  local head
  head=$(gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/main" --jq '.object.sha') || return 1
  [[ "$head" =~ ^[0-9a-f]{40}$ ]] || return 1
  if [ "$head" != "$GITHUB_SHA" ]; then
    echo '::notice::Obsolete build: skipping release mutations; caches may continue.'
    exit 0
  fi
}
current_main
# Independent native acceptance remains mandatory even if record upload failed.
acceptance=${1:?Missing stage acceptance digest}
proof=firmware/accepted-images.json
verified=$(python3 scripts/verify_staged.py firmware "$proof" "$acceptance")
mapfile -t images <<< "$verified"
VERSION="$(cat firmware/version.txt)"
missing_tag=$(python3 scripts/verify_release.py --check-tag "$VERSION")
if [ -n "$missing_tag" ]; then
  current_main
  # Create only: an intervening tag creation fails; never update a ref.
  gh api --method POST "repos/$GITHUB_REPOSITORY/git/refs" \
    -f ref="refs/tags/$VERSION" -f sha="$GITHUB_SHA" --silent
  python3 scripts/verify_release.py --wait-tag "$VERSION"
else
  python3 scripts/verify_release.py --require-tag "$VERSION"
fi
current_main
draft_url=$(gh release create "$VERSION" "${images[@]}" --target "$GITHUB_SHA" \
  --verify-tag --title "$VERSION" --notes-file firmware/release-notes.md --prerelease=false --draft)
printf 'Uploaded draft: %s\n' "$draft_url"
# The Release list can omit drafts. Resolve the returned URL directly.
draft_id=$(python3 scripts/verify_release.py --find-draft "$draft_url" "$VERSION")
python3 scripts/verify_release.py --draft-id "$draft_id" "$VERSION" "$proof" "$acceptance"
current_main
gh api --method PATCH "repos/$GITHUB_REPOSITORY/releases/$draft_id" \
  -F draft=false -f make_latest=true -f target_commitish="$GITHUB_SHA" --silent ||
  echo "::warning::Publication response uncertain; verifying Release $draft_id without repeating PATCH"
release_id=$(python3 scripts/verify_release.py --public-id "$draft_id" "$VERSION" "$proof" "$acceptance")
# Recheck before pruning, before removing older standard releases.
current_main
# The REST list can omit newly published releases even after exact
# readback succeeds. Require a complete GraphQL inventory instead.
deleted_ids=()
refresh_releases() {
  releases=$(python3 scripts/release_inventory.py) &&
    eligible=$(python3 scripts/release_retention.py "$SYSTEM" "$VERSION" "$release_id" "${deleted_ids[@]}" <<< "$releases")
}
if refresh_releases; then
  older=$eligible
  while IFS=$'\t' read -r old_id tag publication; do
    [ -n "$old_id" ] || continue
    endpoint="repos/$GITHUB_REPOSITORY/releases/$old_id"
    if ! old_release=$(gh api "$endpoint") ||
      ! python3 scripts/release_retention.py --check-candidate "$old_id" "$tag" "$publication" <<< "$old_release"; then
      echo "::warning::Skipping release $tag (ID $old_id): could not confirm selected identity and state"
      continue
    fi
    # Save the raw ref SHA, not the peeled commit of an annotated tag.
    if ! tag_sha=$(gh api "repos/$GITHUB_REPOSITORY/git/ref/tags/$tag" --jq '.object.sha') ||
      [[ ! "$tag_sha" =~ ^[0-9a-fA-F]{40}$ ]]; then
      echo "::warning::Skipping tag $tag: could not read its ref SHA"
      tag_sha=''
    fi
    if ! refresh_releases; then
      echo '::warning::Release inventory unavailable or inconsistent; stopping cleanup'
      break
    fi
    candidate="$old_id"$'\t'"$tag"$'\t'"$publication"
    if [[ $'\n'"$eligible"$'\n' != *$'\n'"$candidate"$'\n'* ]]; then
      echo "::warning::Release $tag (ID $old_id) is no longer eligible; retaining it"
      continue
    fi
    current_main
    # Bind deletion to the same ID even if the tag now points to a replacement Release.
    if ! gh api --method DELETE "$endpoint"; then
      echo "::warning::Failed to delete release $tag (ID $old_id)"
      continue
    fi
    # A previously deleted ID under any tag contradicts DELETE; a
    # different ID reusing this tag only protects this ref.
    deleted_ids+=("$old_id")
    if ! refresh_releases ||
      ! tag_unused=$(jq -r --arg tag "$tag" 'all(.[][]; .tag_name != $tag)' <<< "$releases"); then
      echo "::warning::Keeping tag $tag: Release inventory unavailable or inconsistent; stopping cleanup"
      break
    fi
    [ -n "$tag_sha" ] || continue
    if [ "$tag_unused" != true ]; then
      echo "::warning::Keeping tag $tag: a Release still uses it"
      continue
    fi
    # A count-preserving change between pages can hide a reused tag.
    # Require two matching reads; the Release and Git APIs are not atomic.
    post_delete_releases=$releases
    if ! refresh_releases || [[ "$releases" != "$post_delete_releases" ]]; then
      echo "::warning::Keeping tag $tag: Release inventory changed before tag deletion or could not be confirmed; stopping cleanup"
      break
    fi
    if ! current_main; then
      echo "::warning::Keeping tag $tag: could not verify main"
      continue
    fi
    # The lease protects the ref SHA, not Release writes after the snapshot.
    git push --no-follow-tags "--force-with-lease=refs/tags/$tag:$tag_sha" origin ":refs/tags/$tag" ||
      echo "::warning::Failed to delete tag $tag (Release $old_id, ref $tag_sha)"
  done <<< "$older"
else
  echo "::warning::Release inventory unavailable; retaining all releases"
fi

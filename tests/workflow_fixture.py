"""Read the native ImmortalWrt production workflow."""
from pathlib import Path

import re

import yaml

ROOT = Path(__file__).resolve().parents[1]
ENTRY = WORKFLOW = ROOT / '.github/workflows/W1700K.yaml'
INPUT_ENV = {'system': 'SYSTEM', 'title': 'DISTRO_TITLE', 'tc': 'TC_PREFIX',
             'cc': 'CC_PREFIX', 'dl': 'DL_PREFIX', 'tb': 'TB_PREFIX'}


def workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def expand_caches(steps):
    """Replay the real composite with the caller's output bindings."""
    call, = (s for s in steps if s.get('uses') == './.github/actions/maintain-caches')
    source = (ROOT / call['uses'] / 'action.yml').read_text()
    for key, expression in call['env'].items():
        output = re.fullmatch(r'\$\{\{ (steps\.[\w.-]+) \}\}', expression)[1]
        source = re.sub(r'\benv\.' + key + r'\b', output, source)
    runs = yaml.safe_load(source)['runs']
    assert runs['using'] == 'composite'
    assert all(s['shell'] == 'bash -e {0}' for s in runs['steps'] if 'run' in s)
    index = steps.index(call)
    return steps[:index] + runs['steps'] + steps[index + 1:]


def build_job(document=None):
    return (workflow() if document is None else document)['jobs']['immortalwrt']


def selected_inputs():
    env = build_job()['env']
    return {key: env[name] for key, name in INPUT_ENV.items()}

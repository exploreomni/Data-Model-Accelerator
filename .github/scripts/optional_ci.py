"""Check operator-supplied reviews for optional hosted CI profiles before pip.

Run without arguments to print the exact review scopes. This does not generate
approvals, access GitHub or resolve packages. The runner must restrict changes
to the approval records independently of the source checkout.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
LOCKS = ROOT / '.github/requirements'
POLICY = ROOT / 'skills/data-model-accelerator/scripts/dependency_review.py'
spec = importlib.util.spec_from_file_location('_ci_review', POLICY)
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)

JOBS = {
    'qualification': ('dbt-qualification', 'native-local-dbt'),
    'hex': ('validation', 'synthetic'),
    'powerbi': ('powerbi-validation', 'powerbi'),
    'tableau': ('tableau-validation', 'tableau'),
}


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scope(lane, repository):
    workflow, job = JOBS[lane]
    return dict(repository=repository, workflow=workflow, job=job, lane=lane,
                actions=['acquire', 'install', 'import', 'execute'], runtime='ubuntu-24.04-x64-python3.12',
                lock_sha256=fingerprint(LOCKS / (lane + '.txt')),
                installer_sha256=fingerprint(LOCKS / 'bootstrap.txt'),
                browser_lock_sha256=fingerprint(LOCKS / 'browser.txt') if lane == 'qualification' else None,
                workflow_sha256=fingerprint(ROOT / '.github/workflows' / (workflow + '.yml')),
                wheels_sha256=fingerprint(ROOT / '.github/scripts/offline_wheels.py'),
                setup_sha256=fingerprint(ROOT / '.github/actions/setup-ci/action.yml'),
                provenance_sha256=fingerprint(LOCKS / 'native-wheels.json'),
                runner_sha256=fingerprint(ROOT / '.github/scripts/prepare_runner.sh'),
                policy_sha256=fingerprint(POLICY), gate_sha256=fingerprint(Path(__file__)))


def _unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError('ambiguous_ci_approval')
    return record


def check(selected, job, repository, workflow_ref, records):
    lane = Path(selected).stem
    path = LOCKS / (lane + '.txt')
    if selected != '.github/requirements/' + path.name or not path.is_file():
        raise ValueError('unrecognized_ci_profile')
    names = set()
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith(('#', '--hash=sha256:')):
            continue
        match = re.match(r'([a-zA-Z0-9._-]+)(?:==| @ )', line)
        if not match:
            raise ValueError('unrecognized_ci_package')
        names.add(match[1].casefold())
    readers = names & {'pypdf', 'pypng', 'simplejpeg', 'numpy'}
    if lane not in JOBS:
        if readers:
            raise ValueError('unexpected_optional_dependency')
        return
    expected = {'pypdf', 'pypng', 'simplejpeg', 'numpy'} if lane == 'qualification' else {'numpy'}
    workflow, required_job = JOBS[lane]
    expected_workflow = f'{repository}/.github/workflows/{workflow}.yml'
    if (readers != expected or not repository or job != required_job
            or workflow_ref.partition('@')[0] != expected_workflow):
        raise ValueError('unexpected_optional_scope')
    key = policy.digest(scope(lane, repository))
    grant = json.loads(records, object_pairs_hook=_unique)[lane]
    review_id = policy.check_review(key, grant['review'])
    policy.check_approval(key, review_id, grant)


def main():
    repository = os.environ.get('GITHUB_REPOSITORY', 'exploreomni/Data-Model-Accelerator')
    if len(sys.argv) == 1:
        for lane in JOBS:
            target = scope(lane, repository)
            print(json.dumps(dict(scope=target, scope_sha256=policy.digest(target)), sort_keys=True))
        return 0
    if sys.argv[1:] != ['--check']:
        return 2
    try:
        check(os.environ['CI_REQUIREMENTS'], os.environ['GITHUB_JOB'], os.environ['GITHUB_REPOSITORY'],
              os.environ['GITHUB_WORKFLOW_REF'], os.environ.get('OPTIONAL_CI_REVIEWS', ''))
    except (ValueError, TypeError, KeyError, AttributeError, OSError, RecursionError):
        print('CI dependency scope or approval missing, stale or invalid. See CONTRIBUTING.md.')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

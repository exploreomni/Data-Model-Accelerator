"""Offline checks for the DMA maintainer profile split. Never resolve or install."""
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import os
import tempfile
import unittest
from unittest.mock import patch

from reader_fixture import ReaderFixture, pin


ROOT = Path(__file__).resolve().parents[1]
LOCKS = ROOT / '.github/requirements'
WORKFLOWS = ROOT / '.github/workflows'
GENERATOR = runpy.run_path(str(ROOT / '.github/scripts/update_locks.py'))
CI = runpy.run_path(str(ROOT / '.github/scripts/optional_ci.py'))
READERS = {'numpy', 'pypdf', 'pypng', 'simplejpeg'}
FULL_ONLY = READERS | {'python-docx', 'pandas', 'dbt-core'}


def declared(path):
    """Follow only the checked-in, relative requirements includes."""
    packages = set()
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('-r '):
            child = (path.parent / line[3:].strip()).resolve()
            child.relative_to(ROOT)
            packages.update(declared(child))
        else:
            name = re.match(r'([a-zA-Z0-9._-]+)[>=]', line)
            if not name:
                raise ValueError('Unexpected dependency input')
            packages.add(re.sub(r'[-_.]+', '-', name[1]).lower())
    return packages


def blocks(lane):
    """Keep every hash and continuation line when comparing the reviewed pins."""
    text = (LOCKS / (lane + '.txt')).read_text(encoding='utf-8')
    body = text.split('\n\n', 1)[1]
    records = re.split(r'(?m)(?=^[a-z0-9][a-z0-9.-]*(?:==| @ ))', body)
    result = {re.split('==| @ ', item, 1)[0]: item for item in records if item}
    if not result or ''.join(result.values()) != body or any('--hash=sha256:' not in row for row in result.values()):
        raise ValueError('Unrecognized or incomplete lock')
    return result


class DependencyProfiles(unittest.TestCase):
    def test_development_inputs_exclude_rich_documents_and_simulations(self):
        lean = declared(ROOT / 'requirements-dev.txt')
        full = declared(ROOT / 'requirements-qualification.txt')
        self.assertFalse(lean & (FULL_ONLY | {'pillow'}))
        self.assertTrue(FULL_ONLY <= full)
        self.assertTrue(lean < full)
        self.assertTrue(lean <= blocks('development').keys())
        self.assertTrue(full <= blocks('qualification').keys())
        self.assertNotIn('pillow', blocks('qualification'))

    def test_lean_lock_reproduces_the_metadata_subset_without_repinning(self):
        required = {'ruamel-yaml', 'ruamel-yaml-clib'}
        for lane in ('deployment', 'lint', 'source-adapters', 'dbt-metadata'):
            required.update(blocks(lane))
        full = blocks('qualification')
        # The standalone lint lock may resolve different versions. Preserve the
        # metadata job's original versions from the shared full environment.
        expected = {name: row for name, row in full.items() if name in required}
        self.assertEqual(expected.keys(), required)
        self.assertEqual(blocks('development'), expected)
        self.assertTrue({'cryptography', 'sqlglot', 'duckdb', 'ruamel-yaml', 'jsonschema', 'sqlfluff'} <= required)
        self.assertFalse(required & FULL_ONLY)

    def test_guard_catches_optional_transitive_pins_before_installation(self):
        check = GENERATOR['check_development_scope']
        check(LOCKS / 'development.txt')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test.txt'
            for name in sorted(FULL_ONLY | {'Pillow', 'Python_Docx'}):
                path.write_text('fixture==1\n' + name + '==1\n', encoding='utf-8')
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Optional package'):
                    check(path)

    def test_ci_preserves_no_skips_full_suite_and_advisory_coverage(self):
        lanes = GENERATOR['LANES']
        self.assertEqual(lanes['development'], ['requirements-dev.txt'])
        self.assertEqual(lanes['qualification'], ['requirements-qualification.txt'])
        metadata = (WORKFLOWS / 'validation.yml').read_text(encoding='utf-8').split('  metadata-contracts:', 1)[1]
        self.assertIn('requirements: .github/requirements/development.txt', metadata)
        full = (WORKFLOWS / 'dbt-qualification.yml').read_text(encoding='utf-8')
        self.assertIn('requirements: .github/requirements/qualification.txt', full)
        self.assertIn('result.wasSuccessful() and not result.skipped', full)
        workflow = (WORKFLOWS / 'security.yml').read_text(encoding='utf-8')
        audit = next(line for line in workflow.splitlines() if 'audit_locks.py bootstrap' in line)
        self.assertTrue({'development', 'qualification', 'hex', 'tableau', 'powerbi', 'training'} <= set(audit.split()))


class HostedApprovals(unittest.TestCase):
    repo = 'testing/fixture'

    def record(self, lane):
        provider = ReaderFixture()
        target = CI['scope'](lane, self.repo)
        review = provider.dependency_review(target)
        binding = dict(scope_sha256=pin(target), review_sha256=pin(review))
        return dict(provider.authorize_dependency(binding), review=review)

    def verify(self, lane, records, *, repo=None, job=None, workflow=None):
        source, name = CI['JOBS'][lane]
        owner = repo or self.repo
        ref = f'{owner}/.github/workflows/{workflow or source}.yml@refs/heads/test'
        CI['check'](f'.github/requirements/{lane}.txt', job or name, owner, ref, records)

    def test_only_requested_computations_and_full_qualification_need_approval(self):
        for name in ('development', 'security', 'deployment', 'source-adapters', 'lint'):
            CI['check'](f'.github/requirements/{name}.txt', '', '', '', '')
        with self.assertRaises(ValueError):
            CI['check']('.github/requirements/training.txt', '', '', '', '')
        for lane, (workflow, job) in CI['JOBS'].items():
            with self.subTest(lane=lane):
                workflow_text = (WORKFLOWS / (workflow + '.yml')).read_text(encoding='utf-8')
                self.assertIn(f'  {job}:', workflow_text)
                self.assertIn(f'requirements: .github/requirements/{lane}.txt', workflow_text)
                with self.assertRaises(ValueError):
                    self.verify(lane, '')
                grant = json.dumps({lane: self.record(lane)})
                self.verify(lane, grant)
                self.verify(lane, grant)
                for change in (dict(repo='testing/other'), dict(job='other'), dict(workflow='other')):
                    with self.assertRaises(ValueError):
                        self.verify(lane, grant, **change)

    def test_changed_lock_or_policy_invalidates_approval(self):
        lane = 'qualification'
        grant = json.dumps({lane: self.record(lane)})
        original = CI['fingerprint']
        for changed in ('qualification.txt', 'bootstrap.txt', 'browser.txt', 'action.yml', 'dependency_review.py',
                        'native-wheels.json', 'dbt-qualification.yml', 'optional_ci.py', 'offline_wheels.py'):
            def fingerprint(path):
                return pin('changed') if path.name == changed else original(path)
            with self.subTest(file=changed), patch.dict(CI['scope'].__globals__, fingerprint=fingerprint):
                with self.assertRaises(ValueError):
                    self.verify(lane, grant)

    def test_expired_denied_ambiguous_and_advisory_records_hold(self):
        lane = 'powerbi'
        past = '2000-01-01T00:00:00Z'
        grant = self.record(lane)
        for change in (dict(expires_at=past), dict(decision='denied'), dict(reference=''),
                       dict(review_sha256=pin('different')), dict(scope_sha256=pin('different'))):
            with self.assertRaises(ValueError):
                self.verify(lane, json.dumps({lane: {**grant, **change}}))
        for change in (dict(expires_at=past), dict(open_advisories=1), dict(evidence={})):
            review = {**grant['review'], **change}
            with self.assertRaises(ValueError):
                self.verify(lane, json.dumps({lane: dict(grant, review=review, review_sha256=pin(review))}))
        with self.assertRaises(ValueError):
            self.verify(lane, '{"powerbi": {}, "powerbi": ' + json.dumps(grant) + '}')
        # These lanes currently have identical locks but independent scopes.
        with self.assertRaises(ValueError):
            self.verify('tableau', json.dumps({'tableau': grant}))

    def test_hosted_entry_checks_supplied_record_without_echoing_it(self):
        # Simulate runner metadata with no inherited credentials or real approvals.
        env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR') if k in os.environ}
        env.update(CI_REQUIREMENTS='.github/requirements/hex.txt', GITHUB_REPOSITORY=self.repo,
                   GITHUB_WORKFLOW_REF=self.repo + '/.github/workflows/validation.yml@refs/heads/test',
                   GITHUB_JOB='synthetic')
        approval = json.dumps({'hex': self.record('hex')})
        script = str(ROOT / '.github/scripts/optional_ci.py')
        for supplied, expected in [('', 1), ('invalid-fixture', 1), (approval, 0)]:
            result = subprocess.run([sys.executable, '-I', '-S', '-B', script, '--check'],
                                    env=dict(env, OPTIONAL_CI_REVIEWS=supplied), timeout=15,
                                    capture_output=True, encoding='utf-8')
            self.assertEqual(result.returncode, expected)
            self.assertNotIn('fixture', result.stdout + result.stderr)
            self.assertNotIn('Traceback', result.stderr)

    def test_checks_precede_installs(self):
        action = (ROOT / '.github/actions/setup-ci/action.yml').read_text(encoding='utf-8')
        self.assertNotIn('vars.DMA_OPTIONAL_CI_REVIEWS', action)
        self.assertIn('inputs.optional-reviews', action)
        for workflow, job in CI['JOBS'].values():
            content = (WORKFLOWS / (workflow + '.yml')).read_text(encoding='utf-8')
            self.assertIn("SHADOWED: ${{ vars.DMA_OPTIONAL_CI_REVIEWS != '' }}", content)
            self.assertIn(f'  {job}:\n    needs: approval-source', content)
            self.assertIn('name: dma-optional-ci\n      deployment: false', content)
            self.assertIn("if: needs.approval-source.result != 'success'", content)
            self.assertEqual(content.count('optional-reviews: ${{ vars.DMA_OPTIONAL_CI_REVIEWS }}'), 1)
        self.assertLess(action.index('update_locks.py --check'), action.index('optional_ci.py --check'))
        self.assertLess(action.index('optional_ci.py --check'), action.index('offline_wheels.py'))
        self.assertEqual(action.count('offline_wheels.py'), 2)
        dbt = (WORKFLOWS / 'dbt-qualification.yml').read_text(encoding='utf-8')
        self.assertEqual(dbt.count('offline_wheels.py'), 4)
        self.assertNotIn('-m pip install', action + dbt)


if __name__ == '__main__':
    unittest.main()

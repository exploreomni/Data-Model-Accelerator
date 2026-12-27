"""Offline preparation checks with synthetic files only."""
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REFRESH = runpy.run_path(str(ROOT / '.github/scripts/refresh_locks.py'))
GEN = REFRESH['gen']
WHEELS = GEN.wheels
SHA = 'a' * 64


class LockRefresh(unittest.TestCase):
    def test_groups_sources_and_refreshes_pinned_hashes(self):
        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder) / 'a.in', Path(folder) / 'b.in'
            a.write_text('Demo_App==1.0\nother==2\n', encoding='utf-8')
            b.write_text('demo-app==1.0 \\\n    --hash=sha256:' + SHA + '\n', encoding='utf-8')
            with patch.object(WHEELS, 'release', return_value=[{'digests': {'sha256': 'b' * 64}}]):
                REFRESH['update_source_pins']('demo-app==1.1', [a, b])
            self.assertEqual(a.read_text(encoding='utf-8'), 'Demo_App==1.1\nother==2\n')
            self.assertIn('demo-app==1.1', b.read_text(encoding='utf-8'))
            self.assertIn('b' * 64, b.read_text(encoding='utf-8'))
            self.assertNotIn(SHA, b.read_text(encoding='utf-8'))
            a.write_text('demo-app==1.2\n', encoding='utf-8')
            for request in ('demo-app==2', 'unknown==2', 'demo-app>=1', 'demo-app==1 --extra-index-url x'):
                with self.assertRaises(ValueError):
                    REFRESH['update_source_pins'](request, [a, b])

    def test_affected_environments_include_nested_inputs(self):
        simulated = {'inputs': GEN.input_hashes()}
        simulated['inputs'][GEN.SCRIPTS + 'requirements-tableau-e2e.txt'] = SHA
        self.assertEqual(REFRESH['affected'](simulated), ['powerbi', 'qualification', 'tableau'])

    def test_cannot_bless_other_changes(self):
        clean = dict(added=[], changed=[], removed=[], errors=[], imports_changed=[])
        for field in clean:
            with self.subTest(field=field), self.assertRaises(ValueError):
                REFRESH['check_scope']({**clean, field: ['.github/workflows/security.yml']}, REFRESH['sources']())

    def test_desktop_review_is_read_only_and_normalizes_newlines(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'profile.txt'
            path.write_bytes(b'fixture\r\n')
            digest = hashlib.sha256(b'fixture\n').hexdigest()
            pins = {path: SHA}
            self.assertEqual(REFRESH['review_smoke_locks'](pins), {path: digest})
            self.assertEqual(pins[path], SHA)
            self.assertEqual(path.read_bytes(), b'fixture\r\n')
            self.assertFalse(REFRESH['review_smoke_locks']({path: digest}))

    def test_only_complete_patch_for_the_same_revision(self):
        body = b'diff --git a/a b/a\n+example\n'
        log = ['DMA-BASE abc', 'log DMA-PATCH diff --git a/a b/a', 'log DMA-PATCH +example',
               'DMA-SHA256 ' + hashlib.sha256(body).hexdigest()]
        self.assertEqual(REFRESH['read_proposal'](log, 'abc'), body)
        for lines, ref in ((log, 'def'), (log + log, 'abc'), (log[:2] + log[-1:], 'abc')):
            with self.assertRaises(ValueError):
                REFRESH['read_proposal'](lines, ref)

    def test_installer_understands_all_reviewed_locks(self):
        for name in GEN.LANES:
            path = GEN.LOCKS / (name + '.txt')
            self.assertEqual(set(GEN.previous_blocks(path)), set(WHEELS.locked_pins(path)))

    def test_wrong_origin_yanked_mismatched_hash_and_incompatible_wheels(self):
        filename = 'demo-1-py3-none-any.whl'
        item = dict(filename=filename, digests={'sha256': SHA}, yanked=False,
                    url='https://files.pythonhosted.org/packages/' + filename)
        data = dict(info=dict(name='demo', version='1'), urls=[item])
        fetch = WHEELS.release.__globals__
        for change in ({'url': 'https://other.invalid/' + filename}, {'yanked': True},
                       {'digests': {'sha256': 'b' * 64}}, {}):
            reply = dict(data, urls=[dict(item, **change)])
            with patch.dict(fetch, fetch=lambda *args: json.dumps(reply).encode()), self.assertRaises(ValueError):
                WHEELS.select('demo', '1', {SHA}, {'py3-none-any': 0} if change else {})

    def test_network_guard_and_direct_wheel_metadata(self):
        command = WHEELS.DENY_NETWORK + "\nsys.audit('socket.connect', None, None)"
        result = subprocess.run([sys.executable, '-I', '-S', '-B', '-c', command], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'network access is disabled', result.stderr)
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as wheel:
            wheel.writestr('demo.dist-info/METADATA', 'Name: demo\nVersion: 1\nRequires-Dist: demo @ https://other.invalid/d.whl\n')
        data.seek(0)
        with self.assertRaises(ValueError):
            WHEELS.verify_identity(data, 'demo', '1')

    def test_resolver_origin_bound_to_local_file(self):
        item = dict(metadata=dict(name='demo'), is_direct=False,
                    download_info=dict(url='file:///wheel.whl', archive_info=dict(hashes=dict(sha256=SHA))))
        for staged in ({}, {'file:///wheel.whl': ('demo', 'untrusted', 'b' * 64)}):
            with self.assertRaises(ValueError):
                GEN.restore_origin(item, staged)

    def test_batch_keeps_distinct_reviewed_digests(self):
        check = REFRESH['reviewed_wheels']
        self.assertEqual(check([SHA, 'b' * 64]), [SHA, 'b' * 64])
        for values in (None, [], [SHA, SHA], [SHA, ''], [SHA, 'unreviewed']):
            with self.assertRaises(ValueError):
                check(values)

    def test_missing_approval_holds_before_package_access(self):
        with patch.dict(WHEELS.select.__globals__, release=lambda *args: self.fail('unexpected lookup')):
            with self.assertRaisesRegex(ValueError, 'reviewed wheel'):
                WHEELS.select('demo', '1', set(), {})

    def test_read_only_preparation(self):
        config = (ROOT / '.github/workflows/prepare-locks.yml').read_text(encoding='utf-8')
        for required in ('contents: read', 'persist-credentials: false', 'ubuntu-24.04', 'reviewed_sha',
                         'codex/lock-refresh/$GITHUB_SHA', 'Reviewed-Wheel-SHA256', '--wheel-sha256'):
            self.assertIn(required, config)
        for denied in ('actions/setup-python@', 'pull_request_target', 'contents: write', 'git push', 'DMA_OPTIONAL_CI_REVIEWS', 'secrets.'):
            self.assertNotIn(denied, config)

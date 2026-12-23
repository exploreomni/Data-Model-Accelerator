"""Synthetic setup inspections only. No installed skills, host discovery or network."""
import importlib.util
import json
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/data-model-accelerator/scripts'
SPEC = importlib.util.spec_from_file_location('setup', SCRIPTS / 'accelerator_setup.py')
S = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(S)
MARKER = "START_PROTOCOL = 'omni-start-v1'\n"


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path


def bundle(root, main, version=None):
    names = S.OAA_SKILLS if main == S.OAA else (S.DMA,)
    if version:
        put(root.parent / 'package.json', json.dumps(dict(name=main, version=version, skills=names)))
    for name in names:
        put(root / name / 'SKILL.md', '---\nname: ' + name + '\n---\n# Fixture\n')
    for key in S.REQUIRED[main]:
        # Even entry scripts containing top-level exceptions must remain inert.
        put(root / main / key, MARKER + 'raise RuntimeError("never import this")\n')
    return root


class SetupTests(unittest.TestCase):
    def test_fixture_pins_come_from_the_reviewed_inventory_only(self):
        bundle(self.root, S.DMA)
        base = self.root / S.DMA / 'examples' / 'synthetic'
        fixture = put(base / 'input/table.txt', 'A\nB\n')
        plan = put(base / 'test-plan.json', json.dumps({
            'frozen_input_hashes': {'input/table.txt': S.hashlib.sha256(fixture.read_bytes()).hexdigest()}}))
        pin = S.hashlib.sha256(plan.read_bytes()).hexdigest()
        with patch.object(S, 'FIXTURES', {'synthetic/test-plan.json': pin}):
            self.assertEqual(S.inspect_setup(self.root)['dma']['fixture_pins'], 'match')
            for invalid in (b'A\r\nB\r\n', b'altered\n'):
                fixture.write_bytes(invalid)
                report = S.inspect_setup(self.root)['dma']
                self.assertEqual((report['status'], report['fixture_pins']), ('drift', 'different'))
                self.assertEqual(fixture.read_bytes(), invalid)
            plan.write_bytes(b'{"frozen_input_hashes":{"../forbidden":"not-a-pin"}}')
            with patch.object(S, '_read', wraps=S._read) as reads:
                self.assertEqual(S.inspect_setup(self.root)['dma']['status'], 'drift')
                self.assertFalse(any('forbidden' in str(c.args[0]) for c in reads.call_args_list))

    def test_crlf_interprets_protocol_but_does_not_approve_file_bytes(self):
        bundle(self.root, S.DMA)
        entry = self.root / S.DMA / 'scripts/accelerator_start.py'
        raw = entry.read_bytes()
        self.assertEqual(S.inspect_setup(self.root)['dma']['integrity'], 'unverified')
        entry.write_bytes(raw.replace(b'\n', b'\r\n'))
        row = S.inspect_setup(self.root)['dma']
        self.assertEqual(row['start_protocol'], S.PROTOCOL)
        self.assertEqual((row['crlf_files'], row['status'], row['comparison']), (1, 'drift', 'unknown'))
        self.assertIn('clean copy', row['recovery'])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name).resolve()
        self.root = self.parent / 'installed skills' / 'skills'
        self.other = self.parent / 'other' / 'skills'
        self.ref = self.parent / 'reference' / 'skills'

    def test_mismatched_dependency_guard_blocks_pair_without_loading_either_copy(self):
        bundle(self.root, S.OAA)
        bundle(self.other, S.DMA)
        self.assertEqual(S.inspect_setup(self.root, companion_root=self.other)['pair'], 'compatible_entry')
        put(self.other / S.DMA / 'scripts/dependency_review.py', 'raise RuntimeError("changed")')
        self.assertEqual(S.inspect_setup(self.root, companion_root=self.other)['pair'], 'entry_mismatch')

    def test_released_skills_match_checkout(self):
        names = {path.parent.name for path in (ROOT / 'skills').glob('*/SKILL.md')}
        self.assertEqual(names, {S.DMA, *S.DMA_OPTIONAL})
        inspected = S.inspect_setup(ROOT / 'skills')['dma']
        self.assertTrue(all(inspected['optional_skills'].values()))
        self.assertEqual(inspected['fixture_pins'], 'match')
        self.assertEqual(inspected['status'], 'ready')

    def test_pair_rechecks_shared_decisions_after_edits_without_using_timestamps(self):
        bundle(self.root, S.OAA)
        bundle(self.other, S.DMA)
        for key in ('scripts/interview_decisions.py', 'scripts/interview_draft.py',
                    'references/interview-decisions.md', 'references/dependency-vetting.md'):
            with self.subTest(key=key):
                path = self.other / S.DMA / key
                before = path.read_bytes()
                path.write_bytes(before.replace(b'never', b'prior'))
                self.assertEqual(S.inspect_setup(self.root, companion_root=self.other)['pair'], 'entry_mismatch')
                path.write_bytes(before)
                self.assertEqual(S.inspect_setup(self.root, companion_root=self.other)['pair'], 'compatible_entry')

    def test_scan_uses_live_directory_handle_and_rechecks_changed_files(self):
        from contextlib import contextmanager
        bundle(self.root, S.DMA)
        baseline = S._snapshot(self.root, S.DMA)
        opened = []
        reads = []

        @contextmanager
        def pinned(path):
            handle = SimpleNamespace(path=path)
            opened.append(handle)
            try:
                yield handle
            finally:
                self.assertIs(opened.pop(), handle)

        def read(parent, name, limit):
            self.assertIs(opened[-1], parent)
            self.assertEqual(Path(name).name, name)
            data = (parent.path / name).read_bytes()
            self.assertLessEqual(len(data), limit)
            reads.append(name)
            return data

        adapter = SimpleNamespace(pinned_directory=pinned, read=read, canonical_path=lambda path: path)
        with patch.object(S, '_windows', return_value=adapter):
            self.assertEqual(S._snapshot(self.root, S.DMA), baseline)
            self.assertFalse(opened)
            self.assertEqual(len(reads), len(baseline[1]))
            with patch.object(adapter, 'read', return_value=b''):
                with self.assertRaisesRegex(ValueError, 'file changed'):
                    S._snapshot(self.root, S.DMA)
            self.assertFalse(opened)

    def test_joint_install_has_unknown_version_and_unknown_host_state(self):
        bundle(self.root, S.OAA)
        bundle(self.root, S.DMA)
        put(self.root / S.DMA_OPTIONAL[0] / 'SKILL.md', 'optional')
        unrelated = put(self.root / 'unrelated/scripts/.env', 'fixture-secret-content')
        put(self.root / S.DMA / 'examples/demo/.env', 'fixture-secret-content')
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with patch.object(S, '_read', wraps=S._read) as reader:
            report = S.inspect_setup(self.root, host='Cursor')
        self.assertFalse(any(call.args[0] == unrelated for call in reader.call_args_list))
        self.assertEqual(report['host'], 'Cursor')
        self.assertEqual((report['host_activation'], report['native_integration']), ('unknown', 'unknown'))
        self.assertTrue(report['dma']['optional_skills'][S.DMA_OPTIONAL[0]])
        self.assertFalse(report['dma']['optional_skills'][S.DMA_OPTIONAL[1]])
        for role in ('oaa', 'dma'):
            row = report[role]
            self.assertEqual((row['status'], row['version'], row['comparison']), ('ready', None, 'unknown'))
            self.assertEqual(row['start_protocol'], 'omni-start-v1')
            self.assertEqual(len(row['identity_sha256']), 64)
        self.assertNotIn('fixture-secret-content', json.dumps(report))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_separate_roots_and_references_in_either_order(self):
        bundle(self.root, S.DMA)
        bundle(self.other, S.OAA, '1.2.3')
        bundle(self.ref, S.DMA)
        other_ref = bundle(self.parent / 'oaa-ref/skills', S.OAA, '1.2.3')
        for roots in ((self.root, self.other, self.ref, other_ref), (self.other, self.root, other_ref, self.ref)):
            result = S.inspect_setup(roots[0], companion_root=roots[1], reference_root=roots[2],
                                     companion_reference_root=roots[3])
            self.assertEqual(result['oaa']['version'], '1.2.3')
            for role in ('oaa', 'dma'):
                self.assertEqual(result[role]['comparison'], 'match')
                self.assertEqual(result[role]['status'], 'ready')

    def test_missing_bundle_or_required_reference_helper_and_sibling(self):
        result = S.inspect_setup(self.root)
        self.assertEqual((result['oaa']['status'], result['dma']['status']), ('missing', 'missing'))
        bundle(self.root, S.OAA)
        bundle(self.root, S.DMA)
        paths = ('omni-bi-engineer/SKILL.md', S.OAA + '/scripts/accelerator_setup.py',
                 S.OAA + '/references/start-omni.md', S.OAA + '/scripts/analyst_project.py')
        for key in paths:
            (self.root / key).unlink()
        put(self.root / S.DMA / 'scripts/guided_workflow.py', '')
        result = S.inspect_setup(self.root)
        self.assertEqual(result['oaa']['status'], 'incomplete')
        self.assertEqual(result['oaa']['missing'], sorted(paths))
        self.assertEqual(result['dma']['status'], 'incomplete')
        self.assertEqual(result['dma']['missing'], [S.DMA + '/scripts/guided_workflow.py'])
        self.assertTrue(result['dma']['recovery'])

    def test_old_or_ambiguous_protocol_and_wrong_skill_name(self):
        bundle(self.root, S.DMA)
        for marker in ("START_PROTOCOL = 'omni-start-v0'", '# ' + MARKER, MARKER * 2, 'pass',
                       '"""\n' + MARKER + '"""', MARKER + 'START_PROTOCOL = None'):
            put(self.root / S.DMA / 'scripts/accelerator_start.py', marker)
            self.assertEqual(S.inspect_setup(self.root)['dma']['status'], 'blocked')
        put(self.root / S.DMA / 'scripts/accelerator_start.py', MARKER)
        put(self.root / S.DMA / 'SKILL.md', '---\nname: wrong\n---')
        self.assertEqual(S.inspect_setup(self.root)['dma']['invalid'], [S.DMA + '/SKILL.md'])

    def test_comparison_reports_all_differences_and_ignores_caches(self):
        bundle(self.root, S.OAA)
        bundle(self.ref, S.OAA, '1.2.0')
        put(self.root / S.OAA / 'scripts/__pycache__/file.pyc', 'generated')
        put(self.root / S.OAA / 'references/.DS_Store', 'generated')
        self.assertEqual(S.inspect_setup(self.root, reference_root=self.ref)['oaa']['comparison'], 'match')
        put(self.root / 'omni-bi-engineer/scripts/helper.py', 'extra')
        put(self.ref / S.OAA / 'references/more.md', 'baseline')
        changed = S.OAA + '/scripts/analyst_project.py'
        put(self.root / changed, 'retain my edits')
        row = S.inspect_setup(self.root, reference_root=self.ref)['oaa']
        self.assertEqual(row['status'], 'drift')
        self.assertEqual(row['comparison'], 'different')
        self.assertEqual(row['changed'], [changed])
        self.assertEqual(row['extra'], ['omni-bi-engineer/scripts/helper.py'])
        self.assertEqual(row['missing'], [S.OAA + '/references/more.md'])
        self.assertNotEqual(row['identity_sha256'], row['reference_sha256'])

    def test_unavailable_or_incompatible_reference_is_never_a_match(self):
        bundle(self.root, S.DMA)
        self.assertEqual(S.inspect_setup(self.root, reference_root=self.ref)['dma']['status'], 'blocked')
        bundle(self.ref, S.DMA)
        put(self.ref / S.DMA / 'scripts/accelerator_start.py', 'old')
        result = S.inspect_setup(self.root, reference_root=self.ref)['dma']
        self.assertEqual((result['status'], result['comparison']), ('blocked', 'unavailable'))

    def test_duplicate_companion_is_visible_and_conflicting_copy_blocks(self):
        bundle(self.root, S.DMA)
        bundle(self.other, S.DMA)
        result = S.inspect_setup(self.root, companion_root=self.other)['dma']
        self.assertEqual(result['duplicates'], [dict(root=str(self.other), conflict=False)])
        put(self.other / S.DMA / 'references/start-omni.md', 'different')
        result = S.inspect_setup(self.root, companion_root=self.other)['dma']
        self.assertEqual(result['status'], 'blocked')
        self.assertIsNone(result['root'])
        self.assertTrue(result['duplicates'][0]['conflict'])

    def test_no_paths_discovered_from_arbitrary_manifest(self):
        bundle(self.root, S.OAA)
        put(self.root.parent / 'package.json', json.dumps(dict(name=S.OAA, version='1', skills=['../bad'])))
        self.assertEqual(S.inspect_setup(self.root)['oaa']['status'], 'blocked')

    def test_bounds_and_windows_reparse_points(self):
        bundle(self.root, S.DMA)
        for budget in ('MAX_ENTRIES', 'MAX_BYTES'):
            with patch.object(S, budget, 2):
                self.assertEqual(S.inspect_setup(self.root)['dma']['status'], 'blocked')
        info = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with patch.object(Path, 'lstat', return_value=info):
            self.assertEqual(S.inspect_setup(self.root)['dma']['status'], 'blocked')
        self.assertEqual(S.inspect_setup(self.root / '..' / 'skills')['dma']['status'], 'blocked')

    def test_never_follows_symlinked_directory_or_helper(self):
        bundle(self.root, S.DMA)
        try:
            self.other.parent.mkdir()
            self.other.symlink_to(self.root, target_is_directory=True)
        except (OSError, NotImplementedError):
            # Windows without link privileges still exercises the rejection.
            with patch.object(Path, 'lstat', return_value=SimpleNamespace(st_mode=stat.S_IFLNK)):
                self.assertEqual(S.inspect_setup(self.other)['dma']['status'], 'blocked')
            return
        self.assertEqual(S.inspect_setup(self.other)['dma']['status'], 'blocked')
        (self.root / S.DMA / 'scripts/unexpected.py').symlink_to(self.root / S.DMA / 'SKILL.md')
        self.assertEqual(S.inspect_setup(self.root)['dma']['status'], 'blocked')


if __name__ == '__main__':
    unittest.main()

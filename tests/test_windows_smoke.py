"""Exercise the DMA smoke selector, interruption policy and capability checks."""
import io
import json
import tempfile
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_windows_smoke as smoke
import windows_test_support as support


class SmokeTests(unittest.TestCase):
    def test_encoding_preflight_runs_once_and_blocks_before_launch(self):
        for passed in (True, False):
            gate = Mock(return_value={'passed': passed})
            inventory = Mock(return_value={'passed': True})
            with self.subTest(passed=passed), patch.object(smoke.runpy, 'run_path', side_effect=[
                    {'scan': gate}, {'scan': inventory}]), \
                    patch.object(smoke, 'run', return_value={'status': 'PASSED'}) as run, \
                    patch.object(sys, 'stdout', io.StringIO()):
                self.assertEqual(smoke.checked_run(['IR', 'WB']), int(not passed))
                gate.assert_called_once_with()
                self.assertEqual(inventory.call_count, int(passed))
                self.assertEqual(run.call_count, int(passed))
        with patch.object(smoke.runpy, 'run_path', return_value={'scan': lambda: {'passed': True}}) as check, \
                patch.object(smoke, 'run', return_value={'status': 'PASSED'}) as launch:
            self.assertEqual(smoke.checked_run(['EN-5']), 0)
            check.assert_called_once_with(str(smoke.TESTS.parent / 'scripts/check_dependency_changes.py'))
            launch.assert_called_once_with(['EN-5'])

    def test_changed_dependency_inventory_blocks_before_launch(self):
        with patch.object(smoke.runpy, 'run_path', return_value={'scan': lambda: {'passed': False}}), \
                patch.object(smoke, 'run') as launch, patch.object(sys, 'stdout', io.StringIO()):
            self.assertEqual(smoke.checked_run(['EN-5']), 1)
            launch.assert_not_called()

    def test_versioned_map_and_defaults_have_no_duplicates(self):
        self.assertEqual(smoke.VERSION, 'dma_windows_smoke.v1')
        modules = smoke.selection(smoke.DEFAULT)
        self.assertEqual(len(modules), 12)
        self.assertEqual(smoke.selection(['PATHS']), ['test_windows_paths'])
        self.assertEqual(smoke.selection(['EN-3', 'EN-5']), ['test_text_encoding'])
        self.assertIn('test_looker_branch_review', smoke.selection(['RT-6']))
        self.assertIn('test_windows_smoke_profile', smoke.selection(['RT-3']))
        self.assertEqual(smoke.selection(['EN-2', 'EN-7', 'EN-8']), ['test_product_encoding', 'test_text_recovery'])
        self.assertEqual(modules, smoke.selection([*smoke.DEFAULT, 'IR-7', 'SM-1', 'DMA-6']))
        self.assertEqual(smoke.selection(['GV-2']), ['test_looker_branch_audit', 'test_looker_wave_client'])
        self.assertEqual(smoke.selection(['RG-3', 'RG-4', 'GV-1']),
                         ['test_looker_wave_index', 'test_looker_predicates', 'test_looker_wave_host'])
        with self.assertRaises(KeyError):
            smoke.selection(['../outside'])

    def test_only_windows_link_creation_privilege_is_optional(self):
        problem = OSError()
        link = Mock()
        link.symlink_to.side_effect = problem
        for platform, error, expected in [('win32', 1314, unittest.SkipTest), ('win32', 5, OSError),
                                          ('linux', 1314, OSError), ('darwin', None, OSError)]:
            problem.winerror = error
            with patch.object(sys, 'platform', platform), self.assertRaises(expected):
                support.create_test_link(link, 'test.sql')

    def test_skip_rules_are_method_platform_and_reason_specific(self):
        key = 'test_engagement_stages.StageTests.test_source_symlink_rejected'
        with patch.object(sys, 'platform', 'win32'):
            self.assertEqual(smoke.skip_status(key, support.LINK_REASON), 'platform_skipped')
            self.assertEqual(smoke.skip_status(key, 'permission error'), 'unexpected_skip')
            self.assertEqual(smoke.skip_status('other.case', support.LINK_REASON), 'unexpected_skip')
        with patch.object(sys, 'platform', 'darwin'):
            self.assertEqual(smoke.skip_status(key, support.LINK_REASON), 'unexpected_skip')
        self.assertEqual(smoke.skip_status('test_modeling_lints.ModelingLintTests.test_clean_page_passes',
                                           smoke.YAML), 'runtime_pending')
        self.assertEqual(smoke.skip_status('another.Experimental.test_clean_page_passes',
                                           smoke.YAML), 'unexpected_skip')

    def test_missing_and_unexpected_skips_cannot_report_success(self):
        class Case(unittest.TestCase):
            def runTest(self):
                self.skipTest('unexpected secret diagnostic')
        for suite in (unittest.TestSuite(), unittest.TestSuite([Case()])):
            with patch.object(unittest.TestLoader, 'discover', return_value=suite):
                report = smoke.run_module('test_windows_smoke')
                self.assertEqual(report['status'], 'INCOMPLETE')
                self.assertNotIn('secret', str(report))

    def test_interruptions_timeouts_and_outer_budget_list_unrun(self):
        for reason in (KeyboardInterrupt, subprocess.TimeoutExpired('fixture', 1)):
            result = smoke.run(['IR'], launch=Mock(side_effect=reason), emit=Mock())
            self.assertEqual(result['status'], 'INCOMPLETE')
            self.assertEqual(result['completed'], 0)
            self.assertEqual(result['incomplete'], [smoke.GROUPS['IR'][0]])
            self.assertEqual(result['unrun'], list(smoke.GROUPS['IR'][1:]))
            self.assertNotEqual(smoke.exit_code(result['status']), 0)
        launch = Mock()
        with patch.object(smoke, 'monotonic', side_effect=[0, 600, 600]):
            result = smoke.run(['IR'], launch=launch, emit=Mock())
        launch.assert_not_called()
        self.assertEqual(result['unrun'], list(smoke.GROUPS['IR']))
        self.assertFalse(result['under_ten_minutes'])

    def test_windows_utf8_is_scoped_to_child_and_preserves_isolation(self):
        for platform in ('win32', 'darwin', 'linux'):
            for approved in (True, False):
                with self.subTest(platform=platform, approved=approved), patch.object(sys, 'platform', platform):
                    args = smoke._arguments('test_modeling_lints', approved)
                    self.assertEqual(args[:4], [sys.executable, '-I', '-S', '-B'])
                    self.assertEqual(args[4:6] == ['-X', 'utf8'], platform == 'win32')
                    self.assertEqual('-c' in args, approved)
                    self.assertEqual('--module' in args, not approved)
                    self.assertNotIn('site-packages', str(args))

    def test_utf8_backstop_round_trips_but_still_fails_encoding_lint(self):
        source = ("from pathlib import Path\nimport sys\n"
                  "p = Path('synthetic.txt')\n"
                  "value = 'R\\xe9sidence \\xb7 \\u2014 \\u6771\\u4eac'\n"
                  "p.write_text(value)\n"
                  "assert p.read_text() == value and p.read_bytes() == value.encode('utf-8')\n"
                  "print(sys.flags.utf8_mode)")
        lint = smoke.runpy.run_path(str(smoke.TESTS.parent / 'scripts/check_text_encoding.py'))
        issues = list(lint['inspect_source'](source, 'synthetic.py'))
        self.assertEqual([item['reason'] for item in issues], ['missing_encoding'] * 2)
        with patch.object(sys, 'platform', 'win32'):
            prefix = smoke._arguments('test_windows_smoke', False)[:6]
        args = [*prefix, '-c', source]
        with tempfile.TemporaryDirectory() as tmp:
            if sys.platform == 'win32':
                child = smoke._windows(args, {}, Path(tmp).resolve(), 10)
            else:
                child = subprocess.run(args, cwd=tmp, env={}, capture_output=True, timeout=10)
        self.assertEqual((child.returncode, child.stdout.strip()), (0, b'1'))

    def test_only_recognized_platform_skips_can_coexist_with_pass(self):
        key = 'test_engagement_stages.StageTests.test_source_symlink_rejected'
        class Available(unittest.TestCase):
            def runTest(self):
                pass

        class Unavailable(unittest.TestCase):
            def id(self):
                return key

            def runTest(self):
                self.skipTest(support.LINK_REASON)
        with patch.object(sys, 'platform', 'win32'), patch.object(unittest.TestLoader, 'discover', side_effect=[
                unittest.TestSuite([Unavailable()]), unittest.TestSuite([Unavailable(), Available()])]):
            report = smoke.run_module('test_engagement_stages')
            self.assertEqual(report['status'], 'INCOMPLETE')
            self.assertEqual(report['executed'], 0)
            def launch(module, timeout):
                if module == report['module']:
                    return report.copy()
                return dict(status='PASSED', module=module, discovered=1, executed=1, passed=1)
            summary = smoke.run(['WT-7'], launch=launch, emit=Mock())
            self.assertEqual(summary['status'], 'INCOMPLETE')
            self.assertEqual(summary['incomplete'], ['test_engagement_stages'])
            self.assertEqual(summary['platform_skipped'], 1)
            report = smoke.run_module('test_engagement_stages')
            self.assertEqual(report['status'], 'PASSED')
            self.assertEqual(report['executed'], 1)
            summary = smoke.run(['WT-7'], launch=launch, emit=Mock())
            self.assertEqual(summary['status'], 'PASSED')
            self.assertEqual(summary['platform_skipped'], 1)
            self.assertEqual(summary['platform_holds'][0]['case'], key)
            self.assertFalse(summary['platform_holds'][0]['verified'])
            self.assertEqual(summary['dependency_holds'], [])
            report['skipped'][0]['reason'] = 'other'
            self.assertEqual(smoke.run(['WT-7'], launch=launch, emit=Mock())['status'], 'INCOMPLETE')

    def test_summary_rejects_missing_or_inconsistent_success_counts(self):
        module = smoke.selection(['WT-8'])[0]
        valid = dict(status='PASSED', module=module, discovered=1, executed=1, passed=1)
        missing = [{k: v for k, v in valid.items() if k != key} for key in valid]
        contradictory = [
            dict(discovered=0, executed=0, passed=0), dict(discovered=2), dict(executed=True),
            dict(passed=None), dict(passed=0), dict(executed=-1), dict(failed=['fixture']),
            dict(errors=['fixture']), dict(status='PENDING'), dict(module='other'), dict(exit_code=1),
            dict(skipped=None), dict(skipped=[{}]), dict(status='UNKNOWN'),
        ]
        for report in [None, *missing, *(dict(valid, **overrides) for overrides in contradictory)]:
            with self.subTest(report=report):
                result = smoke.run(['WT-8'], launch=Mock(return_value=report), emit=Mock())
                self.assertEqual(result['status'], 'INCOMPLETE')
                self.assertEqual(smoke.exit_code(result['status']), 2)
                self.assertEqual(result['incomplete'], [module])
                self.assertEqual((result['passed'], result['completed']), (0, 0))

    def test_pending_must_match_unique_optional_methods_and_real_execution(self):
        module = 'test_modeling_lints'
        row = dict(case=module + '.ModelingLintTests.test_clean_page_passes',
                   status='runtime_pending', reason=smoke.YAML)
        for override in (dict(status='PASSED'), dict(discovered=3, skipped=[row, row]),
                         dict(discovered=1, executed=0, passed=0)):
            def launch(name, timeout):
                if name == module:
                    return dict(module=name, status='PENDING', discovered=2,
                                executed=1, passed=1, skipped=[row]) | override
                return dict(module=name, status='PASSED', discovered=1, executed=1, passed=1)
            with self.subTest(override=override), patch.object(smoke.profile, 'visibility', return_value='unknown'):
                result = smoke.run(['DMA'], launch=launch, emit=Mock())
                self.assertEqual(result['status'], 'INCOMPLETE')
                self.assertEqual(result['incomplete'], [module])

    def test_summary_distinguishes_actual_missing_runtime_methods_from_platform(self):
        covered = smoke._pending(smoke.selection(['DMA']))
        def launch(name, timeout):
            skipped = [dict(case=test, status='runtime_pending',
                            reason=smoke.SIGNING if dep == 'cryptography' else smoke.YAML)
                       for dep, tests in covered.items() for test in tests if test.startswith(name + '.')]
            skipped += [dict(case=test, status='platform_skipped', reason=support.LINK_REASON)
                        for test in smoke.LINK_CASES if test.startswith(name + '.')]
            pending = any(row['status'] == 'runtime_pending' for row in skipped)
            return dict(status='PENDING' if pending else 'PASSED', module=name, discovered=1 + len(skipped),
                        executed=1, passed=1, skipped=skipped)
        with patch.object(sys, 'platform', 'win32'), patch.object(smoke.profile, 'visibility', return_value='unknown'):
            summary = smoke.run(['DMA'], launch=launch, emit=Mock())
        self.assertEqual(summary['status'], 'PENDING')
        self.assertEqual(summary['runtime_pending'], 15)
        self.assertEqual(summary['platform_skipped'], 2)
        self.assertEqual({row['dependency']: row['tests'] for row in summary['dependency_holds']}, covered)
        self.assertEqual({row['case'] for row in summary['platform_holds']}, smoke.LINK_CASES)

    def test_progress_and_failed_assertion_do_not_disappear(self):
        output = io.StringIO()
        def launch(name, timeout):
            self.assertTrue(0 < timeout <= 600)
            return dict(status='FAILED', module=name, discovered=1, failed=['fixture'], executed=1, passed=0)
        result = smoke.run(['GV-2'], launch=launch, emit=lambda msg, **opts: print(msg, file=output, **opts))
        self.assertEqual(result['status'], 'FAILED')
        self.assertEqual(result['failures'], 2)
        self.assertIn('[2/2] test_looker_wave_client', output.getvalue())

    def test_launcher_error_keeps_failure_exit_and_zero_completed(self):
        for launch in (Mock(side_effect=OSError), Mock(return_value=dict(
                status='ERROR', module='test_windows_smoke', reason='invalid_module_result', exit_code=1))):
            with self.subTest(launch=launch):
                result = smoke.run(['WT-8'], launch=launch, emit=Mock())
                self.assertEqual(result['incomplete'], ['test_windows_smoke'])
                self.assertEqual((result['completed'], result['errors']), (0, 1))
                self.assertEqual(smoke.exit_code(result['status']), 1)

    def test_windows_long_path_fails_without_disclosing_paths_or_losing_other_failures(self):
        problem = OSError('private fixture path')
        problem.winerror = 206

        class LongPath(unittest.TestCase):
            def runTest(self):
                with self.subTest(step='create'):
                    raise problem

        class Failure(unittest.TestCase):
            def runTest(self):
                self.fail('fixture assertion')

        module = 'test_windows_smoke'
        suite = unittest.TestSuite([LongPath(), Failure()])
        with patch.object(sys, 'platform', 'win32'), patch.object(unittest.TestLoader, 'discover', return_value=suite):
            child = smoke.run_module(module)
            self.assertEqual(child['status'], 'ERROR')
            self.assertEqual(child['diagnostic'], 'windows_path_too_long')
            self.assertNotIn('private fixture path', str(child))
            child['recovery'] = 'private fixture path'
            output = Mock()
            summary = smoke.run(['WT-8'], launch=Mock(return_value=child), emit=output)
            self.assertNotIn('private fixture path', str(output.call_args_list))
            self.assertEqual((summary['status'], summary['errors'], summary['failures']), ('FAILED', 1, 1))
            self.assertIn('shorter', summary['recovery'])
            self.assertEqual(smoke.exit_code(summary['status']), 1)

    def test_long_path_diagnostic_requires_windows_os_code_and_preserves_launch_failure(self):
        for platform, code, expected in (('win32', 206, True), ('win32', 5, False),
                                         ('win32', None, False), ('darwin', 206, False)):
            error = OSError('private fixture path [WinError 206]')
            if code is not None:
                error.winerror = code
            with self.subTest(platform=platform, code=code), patch.object(sys, 'platform', platform):
                result = smoke.run(['WT-8'], launch=Mock(side_effect=error), emit=Mock())
                self.assertEqual((result['status'], result['errors'], result['completed']), ('FAILED', 1, 0))
                self.assertEqual('diagnostic' in result, expected)
                self.assertNotIn('private fixture path', str(result))

    def test_discovery_long_path_reaches_parent_as_an_incomplete_failed_module(self):
        error = OSError('private fixture path')
        error.winerror = 206
        name = 'test_windows_smoke'
        with patch.object(sys, 'platform', 'win32'), \
                patch.object(unittest.TestLoader, 'discover', side_effect=error), \
                patch.object(sys, 'stdout', io.StringIO()) as out:
            self.assertEqual(smoke._module_exit(name, smoke.nullcontext()), 1)
            self.assertNotIn('private fixture path', out.getvalue())
            result = smoke.run(['WT-8'], launch=Mock(return_value=json.loads(out.getvalue())), emit=Mock())
            self.assertEqual((result['status'], result['incomplete']), ('FAILED', [name]))
            self.assertEqual(result['diagnostic'], 'windows_path_too_long')

    def test_native_child_uses_a_unique_short_temporary_folder_and_keeps_error(self):
        name = 'test_windows_smoke'
        error = OSError('private fixture path')
        error.winerror = 206
        folders = []

        def launch(args, env, root, timeout, activation):
            folders.append(root)
            self.assertTrue(root.is_dir() and root.name.startswith('d-'))
            self.assertGreater(len(root.name), 2)
            raise ValueError('fixture wrapper') from error

        with patch.object(sys, 'platform', 'win32'), patch.object(smoke, '_windows', side_effect=launch):
            for _ in range(2):
                summary = smoke.run(['WT-8'], emit=Mock())
                self.assertEqual((summary['status'], summary['incomplete']), ('FAILED', [name]))
                self.assertEqual(summary['diagnostic'], 'windows_path_too_long')
        self.assertEqual(len(set(folders)), 2)
        self.assertFalse(any(folder.exists() for folder in folders))


if __name__ == '__main__':
    unittest.main()

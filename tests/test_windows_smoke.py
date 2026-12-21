"""Exercise the DMA smoke selector, interruption policy and capability checks."""
import io
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_windows_smoke as smoke
import windows_test_support as support


class SmokeTests(unittest.TestCase):
    def test_versioned_map_and_defaults_have_no_duplicates(self):
        self.assertEqual(smoke.VERSION, 'dma_windows_smoke.v1')
        modules = smoke.selection(smoke.DEFAULT)
        self.assertEqual(len(modules), 12)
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

    def test_progress_and_failed_assertion_do_not_disappear(self):
        output = io.StringIO()
        def launch(name, timeout):
            self.assertTrue(0 < timeout <= 600)
            return dict(status='FAILED', module=name, discovered=1, failed=['fixture'], executed=1, passed=0)
        result = smoke.run(['GV-2'], launch=launch, emit=lambda msg, **opts: print(msg, file=output, **opts))
        self.assertEqual(result['status'], 'FAILED')
        self.assertEqual(result['failures'], 2)
        self.assertIn('[2/2] test_looker_wave_client', output.getvalue())


if __name__ == '__main__':
    unittest.main()

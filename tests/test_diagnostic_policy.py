"""Diagnostics are independent of BI source, user choices and stage."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/data-model-accelerator'
sys.path.insert(0, str(SKILL / 'scripts'))
import diagnostic_policy as policy
import check_installation


class DiagnosticPolicyTests(unittest.TestCase):
    def test_all_host_entries_and_independently_invoked_skills_carry_the_same_boundary(self):
        skills = list((ROOT / 'skills').glob('*/SKILL.md'))
        self.assertGreaterEqual(len(skills), 8)
        for entry in skills + [ROOT / 'AGENTS.md', ROOT / 'CLAUDE.md',
                               ROOT / '.cursor/rules/omni-accelerators-entry.mdc',
                               SKILL / 'references/start-omni.md']:
            with self.subTest(entry=entry.name):
                text = entry.read_text(encoding='utf-8')
                self.assertIn(policy.DEBUG_RULE, text)
                path = text.split('[diagnostic boundaries](')[1].split(')')[0]
                self.assertEqual((entry.parent / path).resolve(), SKILL / 'references/diagnostic-execution.md')
        guidance = (SKILL / 'references/diagnostic-execution.md').read_text(encoding='utf-8')
        for phrase in ('synthetic fixture from scratch', 'SHA-256', 'transitive', 'block outbound traffic',
                       'Read-only browser QA', 'API/CLI-only', 'unverified'):
            self.assertIn(phrase, guidance)

    def test_only_bounded_file_tools_and_no_implicit_permissions(self):
        for scope in ([], ['file_read'], ['assigned_file_write'], ('file_read', 'assigned_file_write')):
            self.assertTrue(policy.bounded_scope(scope))
        for scope in (['network'], ['browser'], ['shell'], ['script_injection'], ['file_write'],
                      ['file_read', 'file_read'], ['file_read', '*'], [['file_read']], 'file_read', None, {}):
            self.assertFalse(policy.bounded_scope(scope))
        report = policy.specialist_policy()
        report['tool_ceiling'].append('shell')
        self.assertEqual(policy.specialist_policy()['tool_ceiling'], ['file_read', 'assigned_file_write'])

    def test_identified_install_does_not_qualify_a_diagnostic_worker(self):
        report = check_installation.preflight()
        self.assertEqual(report['diagnostics']['rule'], policy.DEBUG_RULE)
        for flag in ('execution_authorized', 'browser_script_injection_allowed', 'host_isolation_verified'):
            self.assertIs(report['diagnostics'][flag], False)
            self.assertIs(policy.specialist_policy()[flag], False)

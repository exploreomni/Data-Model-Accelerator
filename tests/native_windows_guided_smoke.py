"""Exercise real Windows filesystem protections in the guided workflow."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'
sys.path.insert(0, str(SCRIPTS))
import guided_workflow as guided
import workflow_files


class NativeWindowsGuidedSmoke(unittest.TestCase):
    def test_private_run_recovery_and_writer_contention(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            self.assertEqual(workflow_files.workspace_check(workspace)['platform']['status'], 'supported')
            source, run = workspace / 'source', workspace / 'run'
            source.mkdir()
            (source / 'fact.sql').write_bytes(b'select 1\r\n')
            state = guided.start_engagement(source, run)
            self.assertEqual(guided.status_engagement(run)['state_sha256'], state['state_sha256'])
            with guided._lock(run):
                with self.assertRaisesRegex(ValueError, 'Another workflow writer'):
                    guided.resume_engagement(run)
            (run / 'state.json').unlink()
            resumed = guided.resume_engagement(run)
            self.assertEqual(resumed['revision'], state['revision'] + 1)
            self.assertEqual(resumed['source_fingerprint'], state['source_fingerprint'])
            self.assertFalse(resumed['readiness']['execution_authorized'])


if __name__ == '__main__':
    if os.name != 'nt':
        raise SystemExit('Run this qualification on native Windows 11 x64 with a fixed local NTFS workspace.')
    unittest.main()

"""Compile-only evidence registration, private handoff and drift checks."""
import copy
import hashlib
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from runpy import run_path

_text = run_path(str(Path(__file__).with_name('text_fixtures.py')))
read_utf8, write_utf8 = _text['read_utf8'], _text['write_utf8']

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'))
import delivery_portal
import frontend_continuation
import guided_workflow
import looker_compiled_evidence as evidence
import test_guided_workflow as fixtures
from windows_test_support import create_test_link


class LookerCompiledEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.engagement = fixtures.GuidedWorkflowTests('test_unverified_claim_cannot_advance_handoff')
        self.engagement.setUp()
        self.addCleanup(self.engagement.doCleanups)
        self.run = self.engagement.run
        self.start = self.engagement.start(dict(fixtures.BASE, semantic_target='omni'))
        directory = self.engagement.root / 'packet'
        (directory / 'sql').mkdir(parents=True)
        raw = b'WITH base AS (SELECT * FROM sample_relation WHERE region IS NULL)\r\nSELECT * FROM base\r\n'
        self.digest = hashlib.sha256(raw).hexdigest()
        self.sidecar = directory / 'sql' / (self.digest + '.sql')
        self.sidecar.write_bytes(raw)
        self.path = directory / 'packet.json'
        base = {'dashboard_id': 'report-a', 'element_id': 'metric-a', 'state_id': 'default'}
        alternate = dict(base, state_id='adjusted')
        case = {**base, 'query_fingerprint': 'a' * 64, 'model': None, 'explore': 'sample',
                'source_query_id': 'query-a', 'source_query_sha256': 'd' * 64,
                'origin': {'kind': 'looker_compiler_response', 'capture_hash': 'c' * 64, 'binding_id': 'binding-a',
                           'observed_dashboard_id': 'report-a', 'observed_element_id': 'metric-a'},
                'sql_file': {'path': 'sql/' + self.sidecar.name, 'sha256': self.digest, 'bytes': len(raw)},
                'context': {'principal': 'capture-fixture', 'timezone': 'UTC', 'source_instance': 'demo',
                            'source_revision': None, 'evidence_mode': 'synthetic_fixture', 'requested_state': {'timezone': 'UTC'}},
                'observations': [{'kind': 'access_context', 'description': 'Restrictive identity-specific result.'}]}
        other = dict(case, **alternate, query_fingerprint='b' * 64,
                     origin={'kind': 'reviewed_archive_sql', 'receipt_sha256': 'f' * 64,
                             'archive_manifest_sha256': 'e' * 64, 'receipt_reference': 'review-r1'})
        for row in (case, other):
            row['case_id'] = evidence._case_id((row['dashboard_id'], row['element_id'], row['state_id']),
                                               row['source_query_sha256'], row['query_fingerprint'], self.digest, row['context'])
        self.packet = {'schema_version': 1, 'kind': evidence.KIND,
                       'cases': [case, other],
                       'coverage': [dict(base, status='observed', case_id=case['case_id'], definition_gaps=[{
                           'state_id': 'default', 'element_id': 'metric-a', 'kind': 'materialized_table_only',
                           'required_source': 'view definition', 'reference': 'demo_view'}]),
                                    dict(alternate, status='observed', case_id=other['case_id']),
                                    dict(base, state_id='untested', status='unresolved', reason='Branch unavailable'),
                                    dict(base, element_id=None, state_id='other', status='outside_scope', reason='Deferred')]}
        write_utf8(self.path, json.dumps(self.packet))

    def register(self):
        return guided_workflow.record_evidence(self.run, self.path, evidence.KIND)

    def test_cli_registration_preserves_private_evidence_and_returns_scoped_summary(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(guided_workflow.main(['record-evidence', '--run', str(self.run), '--kind', evidence.KIND,
                                                   '--path', str(self.path), '--no-render']), 0)
        state = self.register()
        typed = [row for row in state['evidence'] if row['kind'] == evidence.KIND]
        self.assertEqual(len(typed), 1)
        self.assertEqual(typed[0]['assurance'], 'recorded_unverified')
        self.assertFalse(state['readiness']['execution_authorized'])
        request = {'schema_version': 2, 'choice': 'prepare_handoff', 'request_reference': 'synthetic-r1',
                   'domain_id': None, 'topic_names': [], 'target_surfaces': ['app'], 'task_mode': 'migration',
                   'dashboard_ids': ['report-a']}
        key = frontend_continuation.choose(state, request)
        output = self.engagement.root / 'out'
        frontend_continuation.prepare(state, key, self.path.parent, output, 'synthetic://disclosure')
        public = read_utf8(output / 'inputs/domain-context.json')
        summary, = json.loads(public)[evidence.KIND]
        self.assertEqual(summary['packet_sha256'], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual([summary[k] for k in ('observed', 'unresolved', 'outside_scope', 'sql_files')], [2, 1, 1, 1])
        self.assertEqual(summary['case_modes'], {'synthetic_fixture': 2})
        self.assertEqual(summary['definition_gaps'], {'materialized_table_only': 1})
        for private in ('region IS NULL', 'Restrictive identity-specific', 'capture-fixture', self.digest, str(self.path)):
            self.assertNotIn(private, public)
        handoff = json.loads((output / 'continuation.json').read_bytes())
        self.assertIsNone(handoff['native_validation'])
        self.assertIsNone(handoff['topic_readback'])
        self.assertEqual(handoff['topic_names'], [])
        self.assertTrue(any('lack compiled evidence' in note for note in handoff['unresolved']))
        self.assertTrue(any('definition gaps' in note for note in handoff['unresolved']))

    def test_sql_drift_stales_prior_review_and_continuation(self):
        state = self.register()
        review, root = self.engagement.handoff(state)
        guided_workflow.record_handoff(self.run, review, root, checkpoint=True)
        initial = frontend_continuation.scoped_context(state, None)
        self.sidecar.write_bytes(self.sidecar.read_bytes().replace(b'\r\n', b'\n'))
        changed = guided_workflow.resume_engagement(self.run)
        for kind in (evidence.KIND, 'checkpoint_handoff'):
            row = next(row for row in changed['evidence'] if row['kind'] == kind)
            self.assertEqual(row['status'], 'stale')
        self.assertNotIn('delivery', changed)
        self.assertNotIn(evidence.KIND, frontend_continuation.scoped_context(changed, None))
        self.assertIn(evidence.KIND, initial)
        self.assertNotEqual(delivery_portal.context_fingerprint(state), delivery_portal.context_fingerprint(changed))

    def test_declared_kind_coverage_and_sidecar_validation(self):
        with self.assertRaisesRegex(ValueError, 'declared evidence kind'):
            guided_workflow.record_evidence(self.run, self.path, 'other')
        for problem in ('digest', 'size', 'unobserved', 'duplicate', 'duplicate-id', 'swapped-case', 'source',
                        'origin', 'archive-origin', 'empty-reason', 'scope', 'path', 'mode'):
            with self.subTest(problem=problem):
                payload = copy.deepcopy(self.packet)
                case = payload['cases'][0]
                if problem == 'digest':
                    self.sidecar.write_bytes(self.sidecar.read_bytes().replace(b'base', b'zero'))
                elif problem == 'size':
                    case['sql_file']['bytes'] += 1
                elif problem == 'unobserved':
                    payload['coverage'][0].update(status='unresolved', reason='missing')
                elif problem == 'duplicate':
                    payload['coverage'].append(dict(payload['coverage'][0]))
                elif problem == 'duplicate-id':
                    case['case_id'] = payload['cases'][1]['case_id']
                elif problem == 'swapped-case':
                    payload['coverage'][0]['case_id'] = payload['coverage'][1]['case_id']
                elif problem == 'source':
                    del case['source_query_sha256']
                elif problem == 'origin':
                    del case['origin']['binding_id']
                elif problem == 'archive-origin':
                    del payload['cases'][1]['origin']['archive_manifest_sha256']
                elif problem == 'empty-reason':
                    payload['coverage'][-1]['reason'] = ' '
                elif problem == 'scope':
                    case['element_id'] = None
                elif problem == 'path':
                    case['sql_file']['path'] = '../source.sql'
                elif problem == 'mode':
                    case['context']['evidence_mode'] = 'parity_verified'
                with self.assertRaises(ValueError):
                    evidence.inspect_packet(self.path, payload)
                if problem == 'digest':
                    self.sidecar.write_bytes(self.sidecar.read_bytes().replace(b'zero', b'base'))

    def test_sidecar_symlink_rejected(self):
        self.sidecar.unlink()
        create_test_link(self.sidecar, self.path)
        with self.assertRaises((ValueError, OSError)):
            self.register()

    def test_gap_only_packet_can_record_unavailable_states(self):
        packet = dict(self.packet, cases=[], coverage=self.packet['coverage'][2:])
        summary = evidence.inspect_packet(self.path, packet)
        self.assertEqual(summary['sql_files'], 0)
        self.assertEqual(summary['observed'], 0)
        self.assertEqual(summary['unresolved'], 1)

    def test_reused_saved_query_id_requires_new_case_when_its_definition_changes(self):
        self.packet['cases'][0]['source_query_sha256'] = '1' * 64
        with self.assertRaisesRegex(ValueError, 'Case identity differs from its source query'):
            evidence.inspect_packet(self.path, self.packet)

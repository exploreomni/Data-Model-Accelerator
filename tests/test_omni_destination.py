"""Destination evidence, false authored receipts and a sparse branch write, offline."""
import hashlib
import json
from pathlib import Path
from runpy import run_path
import sys
import tempfile
import unittest
from unittest.mock import patch

write_utf8 = run_path(str(Path(__file__).with_name('text_fixtures.py')))['write_utf8']

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'
sys.path.insert(0, str(SCRIPTS))
import omni_destination as dest


PATH = 'WAREHOUSE.CORE/entries.view'
NATIVE = 'warehouse_core__entries'
TARGET = {'model_id': 'shared', 'branch_id': 'dev', 'environment': 'development', 'connection_id': 'conn'}


def captured(authored=None, effective=None):
    def receipt(source, mode, files):
        return {'target': dict(TARGET), 'source': source, 'mode': mode, 'revision': 'read-17',
                'fully_resolved': mode == 'combined', 'coverage': 'complete',
                'response': {'files': files, 'viewNames': {PATH: NATIVE} if PATH in files else {},
                             'checksums': {p: 'opaque-v1' for p in files}}}
    return dest.capture(TARGET, receipt('scoped_authored_export', 'extension', authored or {}),
                        receipt('model_combined', 'combined', effective or {PATH: 'table_name: ENTRIES\r\n'}))


def reseal(packet):
    return dest.capture(packet['target'], packet['authored'], packet['effective'])


class DestinationTests(unittest.TestCase):
    def test_empty_authored_inherited_and_exact_crlf_digest(self):
        packet = captured()
        reviewed = dest.review_destination(packet)
        self.assertEqual({}, reviewed['authored'])
        self.assertEqual({PATH: NATIVE}, reviewed['view_names'])
        self.assertEqual({PATH: hashlib.sha256(b'table_name: ENTRIES\r\n').hexdigest()}, reviewed['effective_sha256'])
        self.assertEqual({}, reviewed['checksums'])
        self.assertEqual('opaque-v1', reviewed['effective_checksums'][PATH])
        self.assertEqual(dest.summary(captured()), dest.summary(packet))

    def test_incomplete_filtered_denied_unavailable_mixed_branch_revision_and_combined_are_distinct(self):
        for field, value, code in [('coverage', 'partial', 'authored_partial'), ('coverage', 'denied', 'authored_denied'),
                 ('coverage', 'unavailable', 'authored_unavailable'), ('source', 'model_extension', 'branch_authored'),
                 ('revision', 'earlier', 'revision_mismatch'), ('mode', 'combined', 'authored_mode'),
                 ('fully_resolved', True, 'authored_mode'), ('target', {**TARGET, 'branch_id': 'other'}, 'scope_mismatch')]:
            with self.subTest(field=field, value=value):
                packet = captured()
                packet['authored'][field] = value
                with self.assertRaisesRegex(ValueError, code):
                    dest.review_destination(reseal(packet))

    def test_integrity_scope_names_and_path(self):
        packet = captured()
        packet['effective']['response']['files'][PATH] += '# drift'
        with self.assertRaisesRegex(ValueError, 'pin_mismatch'):
            dest.review_destination(packet)
        packet = captured({PATH: '# preserve\n'})
        packet['authored']['response']['viewNames'][PATH] = 'other'
        with self.assertRaisesRegex(ValueError, 'identity_conflict'):
            dest.review_destination(reseal(packet))
        packet = captured()
        packet['effective']['response']['files']['../elsewhere.view'] = 'x'
        with self.assertRaises(ValueError):
            dest.review_destination(reseal(packet))

    def test_cli_captures_and_reopens_without_overwriting_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            packet = captured()
            for key in ('target', 'effective', 'authored'):
                write_utf8(root / key, json.dumps(packet[key]))
            args = ['capture']
            for k in ('target', 'authored', 'effective', 'output'):
                args.extend(['--' + k, str(root / k)])
            with patch('builtins.print'):
                self.assertEqual(0, dest.main(args))
                self.assertEqual(0, dest.main(['inspect', '--packet', str(root / 'output')]))
                self.assertNotEqual(0, dest.main(args))
            self.assertEqual(packet, json.loads((root / 'output').read_bytes()))


class EngagementTests(unittest.TestCase):
    def test_existing_run_records_reuses_supersedes_and_detects_drift(self):
        import guided_workflow as guided
        from test_guided_workflow import collector
        with tempfile.TemporaryDirectory() as tmp, patch.object(guided, '_assess_repository', collector):
            root = Path(tmp).resolve()
            source, run = root / 'source', root / 'run'
            source.mkdir()
            guided.start_engagement(source, run, {})
            def register(packet, path):
                write_utf8(path, json.dumps(packet))
                return guided.record_evidence(run, path, dest.KIND)
            first = captured()
            register(first, root / 'v1.json')
            again = register(first, root / 'v1.json')
            self.assertEqual(sum(r['kind'] == dest.KIND for r in again['evidence']), 1)
            self.assertEqual(dest.from_engagement(run, first['sha256']), first)
            second = captured(effective={PATH: 'table_name: ENTRIES\nlabel: Latest\n'})
            register(second, root / 'v2.json')
            with self.assertRaisesRegex(ValueError, 'current_receipt_required'):
                dest.from_engagement(run, first['sha256'])
            self.assertEqual(dest.from_engagement(run, second['sha256']), second)
            write_utf8(root / 'v2.json', '{}')
            with self.assertRaisesRegex(ValueError, 'current_receipt_required'):
                dest.from_engagement(run, second['sha256'])


@unittest.skipIf(sys.platform == 'win32', 'Native transport runs on its qualified host')
class SparseWriteTests(unittest.TestCase):
    def test_extension_write_and_lost_reply_resume(self):
        import omni_native as native
        from test_omni_native_independent import Remote, uid
        from types import SimpleNamespace
        active = {'model_id': uid(1), 'branch_id': uid(2), 'connection_id': uid(3),
                  'environment_connection_id': uid(3), 'principal_id': uid(7),
                  'environment': 'development', 'instance_url': 'https://demo.omniapp.co'}
        base, delta = 'table_name: ENTRIES\n', 'measures:\n  total:\n    aggregate_type: count\n'
        class Layered(Remote):
            def __init__(self):
                super().__init__(active, {PATH: base})
                self.editable = {}
                self.posts = []
            def request(self, method, path, params=None, body=None):
                if method == 'GET' and path.endswith('/yaml') and params.get('mode') == 'extension':
                    if path == '/api/v1/models/' + active['model_id'] + '/yaml':
                        return native.Response(200, json.dumps(self.snapshot({})).encode())
                    self.assert_branch(path, params)
                    return native.Response(200, json.dumps(self.snapshot(self.editable)).encode())
                if method == 'POST':
                    self.posts.append(body)
                    self.editable[PATH] = body['yaml']
                    self.files[PATH] = base + body['yaml']
                    raise native.TransportError(uncertain=True)
                response = super().request(method, path, params, body)
                if method == 'GET' and params and params.get('branchId') and path.endswith('/yaml'):
                    obj = json.loads(response.body)
                    obj['viewNames'] = {PATH: NATIVE}
                    return native.Response(200, json.dumps(obj).encode())
                return response
            def assert_branch(self, path, params):
                if path != '/api/v1/models/' + active['branch_id'] + '/yaml' or 'branchId' in params:
                    raise AssertionError('incorrect scoped extension read')
        remote = Layered()
        before = native._state(remote, active)
        packet = captured(effective={PATH: base})
        reviewed = dest.review_destination(packet)
        out = {'files': {PATH: delta}, 'effective_files': {PATH: base + delta}}
        request = {'target': active, 'expected_remote': before['hashes'], 'commit_message': 'Add reviewed measure'}
        journal = SimpleNamespace(data={'updates': []}, save=lambda: None)
        with patch.object(native, '_reviewed_reuse', return_value=(reviewed, out)):
            pretend = {**reviewed, 'authored': {PATH: base}}
            with patch.object(native, '_reviewed_reuse', return_value=(pretend, out)):
                with self.assertRaisesRegex(native.AdapterError, 'branch_authored_mismatch'):
                    native._apply_reuse(remote, request, before, journal, lambda: None)
            self.assertEqual([], remote.posts)
            with self.assertRaises(native.TransportError):
                native._apply_reuse(remote, request, before, journal, lambda: None)
            after = native._apply_reuse(remote, request, native._state(remote, active), journal, lambda: None)
        self.assertEqual(len(remote.posts), 1)
        self.assertEqual(remote.posts[0]['previousChecksum'], hashlib.sha256(base.encode()).hexdigest())
        self.assertEqual(remote.posts[0]['mode'], 'extension')
        self.assertEqual(remote.posts[0]['yaml'], delta)
        self.assertEqual(after['snapshots']['resolved']['files'][PATH], base + delta)
        self.assertEqual(journal.data['updates'][0]['state'], 'confirmed')

class RegressionChecks(unittest.TestCase):
    @unittest.skipIf(sys.platform == 'win32', 'Native transport runs on its qualified host')
    def test_topic_only_skips_unrelated_schema_and_qualified_catalogs_stay_distinct(self):
        import omni_native as native
        bad_schema = {'files': {PATH: 'unhandled'}, 'viewNames': {PATH: NATIVE}}
        context = {'warehouse': 'snowflake'}
        native._guard_legacy_view_edits({'summary.topic': 'base_view: v'}, {'summary.topic'}, bad_schema, context)
        schema = {'files': {PATH: '{"catalog":"A","schema":"CORE","table_name":"ENTRIES"}'}, 'viewNames': {PATH: NATIVE}}
        with patch('omni_contract._load', side_effect=json.loads):
            proposed = {'other.view': '{"catalog":"B","schema":"CORE","table_name":"ENTRIES"}'}
            native._guard_legacy_view_edits(proposed, set(proposed), schema, context)
            proposed['other.view'] = schema['files'][PATH]
            with self.assertRaisesRegex(ValueError, 'existing_view_requires_destination'):
                native._guard_legacy_view_edits(proposed, set(proposed), schema, context)

    @unittest.skipIf(sys.platform == 'win32', 'Native transport runs on its qualified host')
    def test_branch_readback_compares_boolean_and_number_distinctly(self):
        import omni_native as native
        state = {'snapshots': {'resolved': {'files': {'entries.view': '{"hidden":1}'}}}}
        with patch('omni_contract._load', side_effect=json.loads):
            with self.assertRaisesRegex(ValueError, 'effective_candidate_mismatch'):
                native._assert_candidate(state, {'reuse': {}, 'files': {'entries.view':'{"hidden":true}'}})

    def test_possible_fanout_and_changed_key_leave_quantitative_checks_pending(self):
        import omni_inventory
        from omni_reuse_impact import assess_impact
        before = {'a.view': '{"dimensions":{"id":{}}}', 'b.view': '{}', 'c.view': '{}',
                  'main.topic':'{"base_view":"a","joins":{"b":{},"c":{}}}',
                  'other.topic':'{"base_view":"c"}'}
        after = {**before, 'a.view':'{"dimensions":{"id":{"primary_key":true}}}',
                 'main.topic':'{"base_view":"a","joins":{"b":{"c":{}},"c":{}}}'}
        # JSON is a subset of YAML. This fixture exercises the production inventory
        # graph and lifecycle analysis independently of the optional YAML parser.
        with patch.object(omni_inventory, 'yaml', object()), patch.object(omni_inventory, '_load', side_effect=json.loads):
            report = assess_impact(before, after, {})
        self.assertEqual({'main','other'}, {row['topic'] for row in report['topics']})
        self.assertEqual({f['code'] for f in report['findings']},
                         {'multiple_join_paths_review_required','primary_key_validation_pending'})
        self.assertIn('restricted_viewer_access', next(r for r in report['topics'] if r['topic'] == 'main')['required_checks'])
        self.assertFalse(report['native_verified'])

    @unittest.skipIf(sys.platform == 'win32', 'Native transport runs on its qualified host')
    def test_fresh_native_identity_can_disprove_an_inferred_or_previously_mapped_name(self):
        import omni_native as native
        root = 'entries.view'
        destination = {'target': TARGET, 'view_names': {root:'entries'}, 'identity_origins': {root:'root_path'}}
        generated = {'files': {root:'label: New'}}
        with self.assertRaisesRegex(native.AdapterError, 'reuse.identity_changed'):
            native._check_reuse_names(destination, generated, {'files': {root:'label: Old'}},
                                      {'view_names': {}}, {root:'different'})

    @unittest.skipIf(sys.platform == 'win32', 'Native transport runs on its qualified host')
    def test_automatic_capture_requires_distinct_layers_that_reconstruct_the_entire_effective_model(self):
        import omni_native as native
        schema = {'orders.view':'{"id":1}', 'suppliers.view':'{}'}
        authored = {'orders.view':'{"comment":"count"}'}
        combined = {'orders.view':'{"id":1,"comment":"count"}','suppliers.view':'{}'}
        with patch('omni_contract._load', side_effect=json.loads):
            self.assertTrue(native._reconstructs_effective(schema, authored, combined))
            self.assertTrue(native._reconstructs_effective(schema, {}, schema))
            self.assertFalse(native._reconstructs_effective(schema, combined, combined))
            self.assertFalse(native._reconstructs_effective(schema, {}, combined))
            self.assertFalse(native._reconstructs_effective(schema, authored, {**combined,'other.view':'{}'}))

"""Identity metadata is testable without connecting to Omni or loading parser packages."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'))
import omni_contract as contract
import omni_identity as identity
import omni_inventory as inventory
from omni_query_views import analyze_query_views
from omni_topic_trees import build_topic_trees
from test_omni_contract import context, files


class ViewIdentityTests(unittest.TestCase):
    def test_metadata_matches_only_exact_paths_in_either_direction(self):
        paths = {'alpha/events.view': '', 'beta/events.query.view.yaml': '', 'model.yaml': ''}
        expected = {'alpha/events.view': 'events', 'beta/events.query.view.yaml': 'beta__events'}
        forward = dict(expected, **{'model.yaml': ''})
        reverse = {name: path for path, name in expected.items()}
        for source in (forward, reverse):
            self.assertEqual(expected, identity.normalized_view_names(paths, source))
        self.assertEqual(('view', 'events'), identity.native_identity('alpha/events.view', expected))
        self.assertEqual(('query_view', 'beta__events'), identity.native_identity('beta/events.query.view.yaml', expected))
        self.assertEqual(('view', 'beta__events'), identity.model_identity('beta/events.query.view.yaml', expected))
        for raw in ({'events.view': 'events'}, {'../alpha/events.view': 'events'},
                    {'alpha/events.view': ''}, {'unknown': {'name': 'events'}},
                    {'model.yaml': 'alternate'}, {'alpha/events.view': 'ambiguous', 'other': 'alpha/events.view'},
                    {'alpha/events.view': 'events', 'beta/events.query.view.yaml': 'events'}):
            with self.subTest(raw=raw), self.assertRaises(identity.IdentityError):
                identity.normalized_view_names(paths, raw)

    def test_mapped_yaml_filename_from_api_keeps_exact_path_and_name(self):
        path = 'views/customers.yaml'
        names = identity.normalized_view_names({path: ''}, {'client_accounts': path})
        self.assertEqual(('view', 'client_accounts'), identity.native_identity(path, names))
        with self.assertRaisesRegex(identity.IdentityError, 'unresolved'):
            identity.native_identity(path, {})
        self.assertEqual((None, None), identity.model_identity('docs/notes.yaml', {}))

    def test_physical_table_default_uses_exact_file_stem_independent_of_native_view_name(self):
        for path in ('sales/ENTRIES.view', 'sales/ENTRIES.view.yaml', 'views/sales/ENTRIES.yml'):
            self.assertEqual('ENTRIES', identity.implicit_table_name(path))
            self.assertEqual('ENTRIES', identity.implicit_table_name(path, 'ENTRIES'))
            self.assertIsNone(identity.implicit_table_name(path, 'entries'))
            self.assertIsNone(identity.implicit_table_name(path, 'sales__ENTRIES'))
        for path in ('ENTRIES.query.view', 'ENTRIES.topic', 'context', 'unscoped/ENTRIES.yaml'):
            self.assertIsNone(identity.implicit_table_name(path))

    @unittest.skipUnless(contract.yaml is not None and contract.sqlglot is not None, 'Pinned YAML/SQL runtime required')
    def test_static_check_accepts_only_same_case_physical_table_and_matching_namespace(self):
        source, ctx = files(), context()
        path = 'GOLD/EVENTS.view'
        source[path] = source.pop('events.view').replace('table_name: EVENTS\n', '')
        ctx['view_names'] = {path: 'events'}
        self.assertEqual('passed', contract.check_model(source, ctx)['status'])
        ctx['bindings']['events']['namespace']['table'] = 'events'
        issues = contract.check_model(source, ctx)['findings']
        self.assertTrue(any(f['code'] == 'binding.namespace_unresolved' and f['location'] == '/table_name' for f in issues))
        ctx['bindings']['events']['namespace'].update(table='EVENTS', schema='OTHER')
        issues = contract.check_model(source, ctx)['findings']
        self.assertTrue(any(f['code'] == 'binding.namespace_mismatch' and f['location'] == '/schema' for f in issues))

    def test_scoped_folder_requires_corroborated_model_root_and_schema(self):
        params = {'physical_catalog': 'WAREHOUSE', 'physical_schema': 'CORE'}
        self.assertEqual(('view', 'warehouse_core__ledger'),
                         identity.native_identity('WAREHOUSE.CORE/ledger.view', {}, 'GOLD', **params))
        self.assertEqual(('view', 'core__ledger'), identity.native_identity('CORE/ledger.view', {}, 'GOLD', **params))
        self.assertEqual(('view', 'ledger'), identity.native_identity('CORE/ledger.view', {}, 'CORE', **params))
        self.assertEqual(('view', 'ledger'), identity.native_identity('ledger.view', {}, 'GOLD', **params))
        self.assertEqual(('view', 'ledger'), identity.native_identity('export/views/ledger.view'))
        for path in ('export/views/ledger.view', 'export/WAREHOUSE.CORE/ledger.view', 'OTHER.CORE/ledger.view'):
            with self.subTest(path=path), self.assertRaises(identity.IdentityError):
                identity.native_identity(path, {}, 'GOLD', **params)
        with self.assertRaisesRegex(identity.IdentityError, 'unresolved'):
            identity.native_identity('CORE/ledger.view', {})
        with self.assertRaisesRegex(identity.IdentityError, 'schema_mismatch'):
            identity.native_identity('CORE/ledger.view', {}, 'CORE', physical_schema='OTHER')
        for path in ('topics/portfolio.topic.yaml', 'captured/model.yaml', 'export/relationships'):
            self.assertIsNotNone(identity.native_identity(path, {}))

    def test_observed_name_wins_and_retains_difference_for_review(self):
        path = 'WAREHOUSE.CORE/ledger.view'
        names = {path: 'finance_entries'}
        namespace = {'physical_catalog': 'WAREHOUSE', 'physical_schema': 'CORE'}
        self.assertEqual(('view', 'finance_entries'), identity.native_identity(path, names, 'GOLD', **namespace))
        self.assertEqual(['identity.mapped_name_differs_from_convention'],
                         identity.identity_diagnostics(path, names, 'GOLD', **namespace))
        self.assertEqual(['identity.catalog_mismatch'], identity.identity_diagnostics(
            path, names, 'GOLD', physical_catalog='OTHER', physical_schema='CORE'))

    def test_verified_schema_spaces_default_variants_and_catalog_ambiguity(self):
        parameters = {'physical_schema': 'SALES OPS', 'physical_catalog': 'LAB DATA'}
        for path, default, expected in (
                ('SALES OPS/ledger.view', 'GOLD', 'sales_ops__ledger'),
                ('LAB DATA.SALES OPS/ledger.view', 'GOLD', 'lab_data_sales_ops__ledger'),
                ('LAB DATA.SALES OPS/ledger.view', 'LAB DATA.SALES OPS', 'ledger'),
                ('SALES OPS/ledger.view', 'LAB DATA.SALES OPS', 'ledger')):
            self.assertEqual(('view', expected), identity.native_identity(path, {}, default, **parameters))
        for path, default in (('LAB DATA.SALES OPS/ledger.view', 'SALES OPS'),
                              ('sales ops/ledger.view', 'GOLD'), ('SALES  OPS/ledger.view', 'GOLD')):
            with self.assertRaises(identity.IdentityError):
                identity.native_identity(path, {}, default, **parameters)

    def test_mapped_path_cannot_collide_with_an_unmapped_root_name_in_capture(self):
        from omni_destination import review_destination
        from test_omni_destination import captured, PATH, NATIVE
        with self.assertRaisesRegex(ValueError, 'duplicate_native_identity'):
            review_destination(captured(effective={PATH: 'dimensions: {}', NATIVE + '.view': 'dimensions: {}'}))

    def test_metadata_context_rejects_ambiguous_aliases_and_unrecognized_shape(self):
        self.assertEqual((None, None), identity.context_names({}))
        self.assertEqual(({}, None), identity.context_names({'view_names': {}}))
        for value in ({'view_names': None}, {'view_names': {'x': 'views/x.yaml'}}, {'default_schema': {}},
                      {'view_names': {'x.view': 'x', 'nested/x.view': 'x'}}):
            with self.subTest(value=value), self.assertRaises(identity.IdentityError):
                identity.context_names(value)

    @unittest.skipUnless(contract.yaml is not None and contract.sqlglot is not None, 'Pinned YAML/SQL runtime required')
    def test_inventory_static_lineage_and_topic_tree_agree_on_two_same_leaf_files(self):
        source = files()
        raw = source.pop('events.view')
        ctx = context()
        original = ctx['bindings'].pop('events')
        names = {'WAREHOUSE.CORE/events.view': 'canonical_events', 'mart/events.view': 'mart__events'}
        ctx['view_names'] = names
        for path, name in names.items():
            source[path] = raw
            ctx['bindings'][name] = copy.deepcopy(original)
        source['activity.topic'] = source['activity.topic'].replace('events', 'canonical_events')
        observed = inventory.inspect_model(source, {'view_names': names})
        self.assertTrue(set(names.values()) <= {record['name'] for record in observed['objects']})
        checked = contract.check_model(source, ctx)
        self.assertEqual('passed', checked['status'], checked['findings'])
        lineage = analyze_query_views(source, ctx)
        self.assertIn('canonical_events.total', lineage['field_lineage'])
        self.assertIn('mart__events.total', lineage['field_lineage'])
        self.assertEqual('canonical_events', build_topic_trees(source, ctx)['topics'][0]['nodes'][0]['view_id'])
        source['activity.topic'] = source['activity.topic'].replace('canonical_events', 'events')
        self.assertIn('topic.base_view_unresolved', {f['code'] for f in contract.check_model(source, ctx)['findings']})

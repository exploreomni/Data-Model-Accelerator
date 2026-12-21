"""The migration register proposes one tier; only an exact, confirmed revision is dispatchable."""
import csv
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest

SCRIPT, = (Path(__file__).resolve().parents[1] / 'skills').glob('*/scripts/migration_register.py')
spec = importlib.util.spec_from_file_location('register_under_test', SCRIPT)
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)


class RegisterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.book = self.root / 'intake.xlsx'
        self.inventory = {
            'platform': 'Looker', 'instance': 'source-a', 'scope': 'Shared', 'captured_at': '2026-12-15',
            'coverage': 'partial', 'assets': [
                {'asset_type': 'Dashboard', 'asset_id': '0007', 'title': 'Weekly', 'usage': 'Past month',
                 'dependencies': ['model/explore']},
                {'asset_type': 'Look', 'asset_id': '0007', 'title': 'Monthly'},
                *[{'asset_type': 'Look', 'asset_id': str(i), 'title': 'Source ' + str(i)} for i in range(1, 11)]]}
        R.create_workbook(self.inventory, self.book)
        self.headers, data = R.excel.read(self.book.read_bytes())
        self.records = [dict(zip(self.headers, row)) for row in data]

    def save(self):
        self.book.write_bytes(R.excel.build(self.records, self.inventory['instance']))

    def preview(self):
        return R.preview(self.inventory, self.book)

    def test_looker_status_handoff_preserves_confirmed_scope_and_typed_ids(self):
        self.records[0].update({'Scope decision':'Migrate','Business owner':'Team','Priority tier':'Tier 1',
                                'Priority order':'1'})
        self.records[1]['Scope decision']='Retire'
        self.save()
        base = self.preview()
        meta = self.inventory['looker_review'] = dict(schema='looker-source-status.v1',instance='source-a',
            scope='Shared',captured_at='2026-12-15',model_id='model',model_revision='v7',evidence_sha256='a'*64,
            live_topics=['orders'],stale_after_days=10,observations=[
                dict(asset_type='Dashboard',asset_id='0007',topics=['orders','items'],captured_at='2026-12-15',
                     source_status='present',last_used='2026-12-04'),
                dict(asset_type='Look',asset_id='0007',never_seen=True,captured_at='2026-12-15')])
        result = self.preview()
        confirmed = R.confirm(self.inventory,self.book,None,result['preview_sha256'],'owner')
        self.assertEqual(confirmed['assets'],base['proposed'])
        self.assertEqual(confirmed['source_review'],result['source_review'])
        rows = {(r['asset_type'],r['asset_id']):r for r in result['source_review']['assets']}
        self.assertEqual(rows['dashboard','0007']['covered_topics'],['orders'])
        self.assertEqual(rows['dashboard','0007']['uncovered_topics'],['items'])
        self.assertEqual(rows['dashboard','0007']['review_reasons'],['source_stale'])
        self.assertFalse(rows['dashboard','0007']['retirement_authorized'])
        self.assertEqual(rows['look','0007']['usage'],'never_seen')
        self.assertEqual(rows['look','2']['usage'],'unknown')
        for value in ('false', True):
            meta['observations'][0]['never_seen'] = value
            with self.assertRaises(ValueError):
                self.preview()
        del meta['observations'][0]['never_seen']
        meta['observations'].append(meta['observations'][0].copy())
        with self.assertRaisesRegex(ValueError,'duplicate_stale'):
            self.preview()
        meta['observations'].pop()
        meta['observations'][0]['captured_at']='2026-12-13'
        with self.assertRaisesRegex(ValueError,'duplicate_stale'):
            self.preview()

    def test_first_wave_needs_exact_approval(self):
        for i, record in enumerate(self.records, 1):
            record.update({'Scope decision': 'Migrate', 'Business owner': 'Team', 'Priority tier': 'Tier 1',
                           'Priority order': str(i + 1)})
        self.records[0]['Priority order'] = '5'
        self.records[1]['Priority order'] = '3'
        for record, edit in zip(self.records[2:], [
                {'Scope decision': 'Defer', 'Priority order': '1'},
                {'Scope decision': 'Retire'}, {'Scope decision': 'Needs review'},
                {'Scope decision': '', 'QA decision': 'Approve'}, {'Scope decision': 'Maybe'},
                {'Business owner': ''}, {'Priority order': '0'}, {'Date migrated': '2026-12-01'},
                {'Priority tier': 'Tier 2'}, {'Priority tier': ''}]):
            record.update(edit)
        self.records.append({**self.records[0], 'Source ID': 'foreign'})
        self.save()
        result = self.preview()
        self.assertEqual(result['status'], 'preview')
        self.assertNotIn('assets', result)
        self.assertEqual([(r['asset_type'], r['asset_id']) for r in result['proposed']],
                         [('look', '0007'), ('dashboard', '0007')])
        self.assertEqual({r['reason'] for r in result['held']},
                         {'deferred', 'retired', 'needs_review', 'no_decision', 'unmapped_decision', 'missing_owner',
                          'invalid_priority', 'already_migrated', 'later_tier', 'unknown_tier', 'outside_inventory'})
        digest = result['preview_sha256']
        with self.assertRaisesRegex(ValueError, 'confirmation_reference'):
            R.confirm(self.inventory, self.book, None, digest, '')
        confirmed = R.confirm(self.inventory, self.book, None, digest, 'owner decision #12')
        self.assertEqual(confirmed['assets'], result['proposed'])
        self.assertEqual(confirmed['status'], 'confirmed')
        self.records[1]['Scope decision'] = 'Retire'
        self.save()
        with self.assertRaisesRegex(ValueError, 'preview_changed'):
            R.confirm(self.inventory, self.book, None, digest, 'owner decision #12')

    def test_refresh_prefills_source_only_and_preserves_human_cells(self):
        self.assertEqual(self.records[0]['Dependencies'], 'model/explore')
        self.assertEqual(self.records[1]['Usage evidence'], '')
        self.assertFalse(any(row['Scope decision'] or row['Priority order'] for row in self.records))
        self.records[0].update({'Constraints or notes': 'Keep original terminology', 'Scope decision': 'Defer'})
        self.records[1]['Data QA notes'] = 'Owner question'
        self.save()
        original = self.book.read_bytes()
        with self.assertRaises(OSError):
            R.create_workbook(self.inventory, self.book)
        self.assertEqual(original, self.book.read_bytes())
        self.inventory['assets'][0]['title'] = 'Renamed'
        del self.inventory['assets'][1]
        next_book = self.root / 'next.xlsx'
        result = R.create_workbook(self.inventory, next_book, previous=self.book)
        headers, rows = R.excel.read(next_book.read_bytes())
        data = [dict(zip(headers, row)) for row in rows]
        self.assertEqual((data[0]['Asset title'], data[0]['Scope decision'], data[0]['Constraints or notes']),
                         ('Renamed', 'Defer', 'Keep original terminology'))
        self.assertEqual(data[-1]['Data QA notes'], 'Owner question')
        self.assertEqual(result['retained_outside_capture'], 1)
        self.assertIn({'asset_type': 'look', 'asset_id': '0007', 'reason': 'outside_inventory'},
                      R.preview(self.inventory, next_book)['held'])

    def test_adopt_csv_custom_labels_configured_tier_order_and_partial_inventory(self):
        src = dict(self.inventory, platform='Tableau', instance='site-b', assets=[
            {'asset_type': 'Workbook', 'asset_id': '007', 'title': 'Ops'},
            {'asset_type': 'Workbook', 'asset_id': '008', 'title': 'Sales'},
            {'asset_type': 'Workbook', 'asset_id': '009', 'title': 'HR'}])
        csv_path = self.root / 'custom.csv'
        csv_path.write_bytes(('Type,Key,Team says,Wave,Rank,Team,Shipped\r\n'
                              'Workbook,007,Approved,Second,1,Sales,\r\n'
                              'Workbook,008,Approved,Urgent,8,Opérations,\r\n').encode('cp1252'))
        config = {'instance': 'site-b', 'tiers': ['Urgent', 'Second'], 'decisions': {'Approved': 'Migrate'},
                  'columns': dict(zip(R.COLUMNS, ['Type', 'Key', 'Team says', 'Wave', 'Rank', 'Team', 'Shipped']))}
        result = R.preview(src, csv_path, config)
        self.assertEqual([r['asset_id'] for r in result['proposed']], ['008'])
        self.assertEqual(result['held'][1]['reason'], 'absent_from_tracker')
        for bad in ({**config, 'instance': 'other'}, {**config, 'decisions': {'Retire': 'Migrate'}}):
            with self.assertRaises(ValueError):
                R.preview(src, csv_path, bad)
        digest = result['preview_sha256']
        with self.assertRaisesRegex(ValueError, 'preview_changed'):
            R.confirm({**src, 'scope': 'Different'}, csv_path, config, digest, 'review-1')
        with self.assertRaisesRegex(ValueError, 'preview_changed'):
            R.confirm(src, csv_path, {**config, 'tiers': list(reversed(config['tiers']))}, digest, 'review-1')

    def test_source_and_duplicate_guards(self):
        result = self.preview()
        with self.assertRaisesRegex(ValueError, 'empty_first_wave'):
            R.confirm(self.inventory, self.book, None, result['preview_sha256'], 'review-2')
        with self.assertRaisesRegex(ValueError, 'instance'):
            R.preview({**self.inventory, 'instance': 'elsewhere'}, self.book)
        with self.assertRaisesRegex(ValueError, 'platform'):
            R.preview({**self.inventory, 'platform': 'Tableau'}, self.book)
        self.records.append(self.records[0])
        self.save()
        with self.assertRaisesRegex(ValueError, 'duplicate_typed_asset_id'):
            self.preview()
        self.inventory['assets'].append(self.inventory['assets'][0])
        with self.assertRaisesRegex(ValueError, 'duplicate_source_typed_asset'):
            self.preview()

    def test_legacy_tier_scoper_cannot_skip_confirmed_register(self):
        buf = io.StringIO(newline='')
        csv.writer(buf).writerow(self.headers)
        with self.assertRaisesRegex(ValueError, 'requires_confirmed_import'):
            R.tracker_tools.scope(buf.getvalue().encode(), {'columns': R.COLUMNS, 'tiers': R.DEFAULT_TIERS})


if __name__ == '__main__':
    unittest.main()

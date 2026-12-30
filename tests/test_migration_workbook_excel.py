"""Exercise the portable workbook contract without Excel or third-party packages."""
from datetime import date
from io import BytesIO
import importlib.util
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
[HELPER] = (ROOT / 'skills').glob('*/scripts/migration_workbook_excel.py')
SPEC = importlib.util.spec_from_file_location('migration_workbook_excel', HELPER)
X = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(X)
N = X.NS


def replaced(raw, parts):
    buffer = BytesIO()
    with ZipFile(BytesIO(raw)) as src, ZipFile(buffer, 'w', ZIP_DEFLATED) as dst:
        for name in src.namelist():
            dst.writestr(name, parts.get(name, src.read(name)))
    return buffer.getvalue()


def parsed(raw, path):
    with ZipFile(BytesIO(raw)) as z:
        return ET.fromstring(z.read(path))


class WorkbookCodecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = X.TEMPLATE.read_bytes()
        cls.base = X.build([{'Asset type': 'Report', 'Source ID': '0007'}], 'Warehouse QA')

    def test_blank_template_and_source_columns(self):
        headers, rows = X.read(self.template)
        self.assertEqual(headers, list(X.HEADERS))
        self.assertEqual(rows, [])
        with self.assertRaisesRegex(ValueError, 'source_instance_required'):
            X.source_instance(self.template)
        self.assertEqual(X.source_instance(self.base), 'Warehouse QA')
        self.assertEqual(X.read(self.base)[1][0][2], '0007')
        self.assertEqual(X.read(self.base)[1][0][6:], [''] * 13)
        template = parsed(self.template, 'xl/worksheets/sheet1.xml')
        exported = parsed(self.base, 'xl/worksheets/sheet1.xml')
        sample = template.find(N+'sheetData')[1]
        records = exported.find(N+'sheetData')
        self.assertEqual(len(records), 201)
        self.assertEqual(len(sample), len(X.HEADERS))
        for row in records[1:]:
            self.assertEqual([c.get('s') for c in row], [c.get('s') for c in sample])
        self.assertEqual(len(exported.find(N+'dataValidations')), 6)
        self.assertEqual(len(exported.findall(N+'conditionalFormatting')), 3)

    def test_table_expands_and_preserves_notes_numeric_dates_and_literal_identifiers(self):
        inputs = [{'Asset type': 'Report', 'Source ID': f'{i:016}', 'Asset title': 'Demand & <mix>'}
                  for i in range(206)]
        inputs[-1].update({'Scope decision': 'Migrate', 'Priority order': 3, 'Date migrated': '2026-12-15',
                           'Data QA notes': ' keep CR\r+LF\n+_x0041_ ', 'Asset title': '=A1'})
        inputs[-1]['Source ID'] = '_x005F_x0041_x0042_'
        raw = X.build(inputs, 'Demo & review')
        h, rows = X.read(raw)
        self.assertEqual(len(rows), 206)
        last = dict(zip(h, rows[-1]))
        for name, value in inputs[-1].items():
            self.assertEqual(last[name], str(value))
        self.assertEqual(rows[0][2], '0000000000000000')
        self.assertEqual(rows[0][3], 'Demand & <mix>')
        sheet = parsed(raw, 'xl/worksheets/sheet1.xml')
        self.assertIsNone(sheet.find('.//' + N + 'f'))
        data = sheet.find(N+'sheetData')
        self.assertEqual(data[-1].get('r'), '207')
        self.assertEqual(len(data[-1]), len(X.HEADERS))
        self.assertEqual(data[-1][2].get('s'), data[1][2].get('s'))
        self.assertEqual(data[-1][8].findtext(N+'v'), '3')
        self.assertEqual(data[-1][17].findtext(N+'v'), str((date(2026, 12, 15)-date(1899, 12, 30)).days))
        table = parsed(raw, 'xl/tables/table1.xml')
        self.assertEqual(table.get('ref'), 'A1:S207')
        self.assertEqual(table.find(N+'autoFilter').get('ref'), 'A1:S207')
        self.assertEqual(X.source_instance(raw), 'Demo & review')
        with ZipFile(BytesIO(raw)) as out, ZipFile(BytesIO(self.template)) as src:
            self.assertEqual(src.namelist(), out.namelist())
            changed = {name for name in src.namelist() if src.read(name) != out.read(name)}
        self.assertEqual(changed, {'xl/tables/table1.xml', 'xl/worksheets/sheet1.xml', 'xl/worksheets/sheet2.xml'})

    def test_custom_headers_shared_rich_strings_and_sparse_cells(self):
        book = parsed(self.base, 'xl/workbook.xml')
        sheets = book.find(N+'sheets')
        sheets[0].set('name', 'Selected assets')
        sheets.remove(sheets[1])
        table = parsed(self.base, 'xl/tables/table1.xml')
        table.set('displayName', 'ForeignTable')
        shared = f'<sst xmlns="{N[1:-1]}"><si><r><t>00</t></r><r><t>07</t></r><rPh><t>phonetic</t></rPh></si></sst>'
        xml = f'''<worksheet xmlns="{N[1:-1]}"><sheetData>
        <row r="1"><c t="str"><v>Instruction</v></c></row>
        <row r="4"><c t="str"><v>Original ID</v></c><c t="str"><v>Owner</v></c><c t="str"><v>Keep</v></c></row>
        <row r="6" hidden="1"><c t="s"><v>0</v></c><c r="C6" t="b"><v>1</v></c></row>
        <row r="7"><c s="1"/></row></sheetData></worksheet>'''
        raw = replaced(self.base, {'xl/workbook.xml': ET.tostring(book),
              'xl/tables/table1.xml': ET.tostring(table), 'xl/worksheets/sheet1.xml': xml,
              'xl/sharedStrings.xml': shared})
        self.assertIsNone(X.source_instance(raw))
        self.assertEqual(X.read(raw, sheet='Selected assets', header_row=4),
                         (['Original ID','Owner','Keep'], [['0007','','TRUE']]))
        with self.assertRaisesRegex(ValueError, 'outside_headers'):
            X.read(raw, sheet='Selected assets', header_row=1)

    def test_formula_with_cache_and_ambiguous_headers_are_rejected(self):
        sheet = parsed(self.base, 'xl/worksheets/sheet1.xml')
        decision = sheet.find(N+'sheetData')[1][6]
        ET.SubElement(decision,N+'f').text = 'A2'
        ET.SubElement(decision,N+'v').text = 'Migrate'
        with self.assertRaisesRegex(ValueError, 'values_only_export'):
            X.read(replaced(self.base, {'xl/worksheets/sheet1.xml': ET.tostring(sheet)}))
        sheet = parsed(self.base, 'xl/worksheets/sheet1.xml')
        sheet.find(f".//{N}c[@r='B1']/{N}v").text = ' source  PLATFORM '
        with self.assertRaisesRegex(ValueError, 'ambiguous_workbook_headers'):
            X.read(replaced(self.base, {'xl/worksheets/sheet1.xml': ET.tostring(sheet)}))

    def test_offset_customer_table_accepts_only_literal_mapped_inputs(self):
        part = 'xl/worksheets/sheet1.xml'
        xml = f'''<worksheet xmlns="{N[1:-1]}"><sheetData>
        <row r="4"><c r="B4" t="str"><v>Source ID</v></c><c t="str"><v>Finance QA</v></c>
        <c t="str"><v>Scope</v></c><c t="str"><v>Rank</v></c></row>
        <row r="5" hidden="1"><c r="B5" t="str"><v>00007</v></c><c r="C5"><v>17</v></c>
        <c r="D5" t="str"><v>Migrate</v></c><c r="E5"><v>1</v></c></row></sheetData></worksheet>'''
        literal = replaced(self.base, {part: xml})
        self.assertEqual(X.read(literal, header_row=4), (['Source ID', 'Finance QA', 'Scope', 'Rank'],
                                                        [['00007', '17', 'Migrate', '1']]))
        mapped = ['Rank', ' Source   ID ', 'scope', 'Optional notes']
        for column in ('C', 'D', 'E'):
            with self.subTest(column=column):
                sheet = ET.fromstring(xml)
                cell = sheet.find(f".//{N}c[@r='{column}5']")
                formula = ET.Element(N+'f')
                formula.text = 'A1'
                cell.insert(0, formula)
                raw = replaced(self.base, {part: ET.tostring(sheet)})
                with self.assertRaisesRegex(ValueError, 'values_only_export'):
                    X.read(raw, header_row=4)
                if column == 'C':
                    self.assertEqual(X.read(raw, header_row=4, selected_headers=mapped),
                                     (['Source ID', 'Scope', 'Rank'], [['00007', 'Migrate', '1']]))
                    # An array extending from the finance column into Scope makes its cached value unsafe.
                    formula.attrib.update(t='array', ref='C5:D5')
                    raw = replaced(self.base, {part: ET.tostring(sheet)})
                with self.assertRaisesRegex(ValueError, 'values_only_export'):
                    X.read(raw, header_row=4, selected_headers=mapped)

    def test_capture_is_displayed_and_incomplete_customer_values_survive_refresh(self):
        capture = {'platform': 'Legacy BI', 'scope': 'Portfolio A & B', 'captured_at': '2026-01-05',
                   'coverage': 'partial'}
        raw = X.build([{'Source ID':'0009','Priority order': 'please discuss', 'Date migrated':'awaiting review'}],
                      'QA workspace', capture=capture)
        sheet = parsed(raw, 'xl/worksheets/sheet2.xml')
        for i, key in enumerate(('platform', 'scope', 'captured_at', 'coverage'), 7):
            self.assertEqual(sheet.findtext(f".//{N}c[@r='C{i}']/{N}is/{N}t"), capture[key])
        h, rows = X.read(raw)
        self.assertEqual(dict(zip(h, rows[0]))['Priority order'], 'please discuss')
        self.assertEqual(dict(zip(h, rows[0]))['Date migrated'], 'awaiting review')
        self.assertEqual(X.source_instance(raw), 'QA workspace')

    def test_template_missing_or_moved_instance_is_not_a_foreign_workbook(self):
        guide = parsed(self.base, 'xl/worksheets/sheet2.xml')
        guide.find(f".//{N}c[@r='B6']/{N}v").text = 'Another entry'
        with self.assertRaisesRegex(ValueError, 'source_instance_required'):
            X.source_instance(replaced(self.base, {'xl/worksheets/sheet2.xml': ET.tostring(guide)}))
        book = parsed(self.base, 'xl/workbook.xml')
        sheets = book.find(N+'sheets')
        sheets.remove(sheets[1])
        with self.assertRaisesRegex(ValueError, 'source_instance_required'):
            X.source_instance(replaced(self.base, {'xl/workbook.xml': ET.tostring(book)}))

    def test_bad_input_reports_value_errors(self):
        for data in (b'broken', b''):
            with self.assertRaises(ValueError):
                X.read(data)
        with self.assertRaisesRegex(ValueError, 'doctype'):
            X.read(replaced(self.base, {'xl/workbook.xml': '<!DOCTYPE workbook><workbook/>'}))
        for record in ({'Wrong header': 'text'}, {'Asset title': '\x00x'}, {'Priority order': []}):
            with self.assertRaises(ValueError):
                X.build([record], 'Workspace')

    def test_report_is_a_separate_three_table_literal_only_workbook(self):
        base = {'asset_type': 'Dashboard', 'asset_id': '0004', 'entry_id': 'qa-2', 'revision': 1,
                'team': 'QA', 'actor': 'Reviewer', 'at': '2026-01-05T13:10:00Z',
                'summary': '=1+1', 'evidence_ref': 'case-01', 'wave_sha256': 'a'*64,
                'sha256': 'b'*64, 'previous_sha256': None}
        report = {'platform': 'Sample BI', 'instance': 'Synthetic',
                  'work_log': [{**base,'kind':'issue','category':'data','status':'open','next_action':'Retest'}],
                  'mappings_and_artifacts': [{**base,'kind':'mapping','status':'proposed',
                                              'component':'Drill view','target_kind':'Topic','target_ref':'0008'}],
                  'asset_updates': [{'asset_type':'dashboard','asset_id':'0004', 'Data QA notes':['one','two'],
                                     'Formatting QA notes':[],'Rework status':'Open'}]}
        result = X.build_work_report(report)
        book = parsed(result, 'xl/workbook.xml')
        self.assertEqual([s.get('name') for s in book.find(N+'sheets')],
                         ['Work log','Mappings and artifacts','Asset QA updates'])
        for name in ('Work log', 'Mappings and artifacts', 'Asset QA updates'):
            headers, rows = X.read(result, sheet=name)
            item = dict(zip(headers, rows[0]))
            self.assertEqual([item['Source ID'],item['Source instance']], ['0004','Synthetic'])
            if name != 'Asset QA updates':
                self.assertEqual((item['Summary'],item['Actor'],item['Evidence reference']),('=1+1','Reviewer','case-01'))
            else:
                self.assertEqual(item['Data QA notes'], 'one\ntwo')
                self.assertEqual(item['Formatting QA notes'], '')
                self.assertEqual(item['Rework status'], 'Open')
        for index in range(1,4):
            sheet = parsed(result, f'xl/worksheets/sheet{index}.xml')
            self.assertIsNone(sheet.find('.//'+N+'f'))
            table = parsed(result, f'xl/tables/table{index}.xml')
            self.assertTrue(table.get('ref').endswith('2'))
        report['asset_updates'][0]['Data QA notes'] = ['a'*17000,'b'*17000]
        _, rows = X.read(X.build_work_report(report), sheet='Asset QA updates')
        self.assertEqual([r[4] for r in rows], report['asset_updates'][0]['Data QA notes'])
        report.update(work_log=[], mappings_and_artifacts=[], asset_updates=[])
        self.assertEqual(X.read(X.build_work_report(report), sheet='Work log')[1],[])

if __name__ == '__main__':
    unittest.main()

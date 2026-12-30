"""Portable XLSX intake. Only the shipped blank template is ever rewritten."""
from bisect import bisect_left
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path, PurePosixPath
import re
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as ZlibError

HEADERS = (
    'Source platform', 'Asset type', 'Source ID', 'Asset title', 'Usage evidence',
    'Dependencies', 'Scope decision', 'Priority tier', 'Priority order', 'Business owner',
    'Constraints or notes', 'UAT status', 'QA decision', 'Data QA notes', 'Formatting QA notes',
    'Rework status', 'Omni URL', 'Date migrated', 'Omni Topic',
)
TEMPLATE = Path(__file__).resolve().parent.parent / 'assets' / 'migration-intake.xlsx'
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PACKAGE = '{http://schemas.openxmlformats.org/package/2006/relationships}'
R_TYPE = REL[1:-1] + '/'
MAX_ARCHIVE = 16 * 1024 * 1024
MAX_PART = 32 * 1024 * 1024
MAX_ROWS = 100_000
MAX_COLUMNS = 512
MAX_CELLS = 2_000_000
# The stored template needs one style row. Reserve the same entry space on export.
MIN_ENTRY_ROWS = 200
ADDRESS = re.compile(r'([A-Z]{1,3})([1-9][0-9]{0,6})')
INVALID_TEXT = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
INSTANCE_LABEL = 'Source instance / workspace'
ESCAPED = re.compile(r'_x([0-9a-fA-F]{4})_')


def _need(value, reason):
    if not value:
        raise ValueError(reason)


def _text(value):
    _need(isinstance(value, str) and len(value) <= 32767 and not INVALID_TEXT.search(value),
          'invalid_workbook_text')
    return value


def _instance(value):
    _text(value)
    _need(value == value.strip() and 0 < len(value) <= 256 and not any(ord(c) < 32 for c in value),
          'workbook_source_instance_required')
    return value


@contextmanager
def _parts(raw):
    _need(isinstance(raw, bytes) and 0 < len(raw) <= MAX_ARCHIVE, 'workbook_size_limit')
    try:
        with ZipFile(BytesIO(raw)) as z:
            entries = z.infolist()
            _need(len(entries) <= 2048 and sum(e.file_size for e in entries) <= 96 * 1024 * 1024,
                  'workbook_archive_limits')
            names = set()
            for e in entries:
                path = e.filename.rstrip('/')
                _need(path and path not in names and all(s not in ('', '.', '..') for s in path.split('/'))
                      and '\\' not in path and ':' not in path and not e.flag_bits & 1
                      and e.compress_type in (ZIP_STORED, ZIP_DEFLATED) and e.file_size <= MAX_PART,
                      'unsupported_workbook_member')
                names.add(path)
                _need(not ('vbaproject' in path.lower() or path.lower().startswith(('xl/activex/', 'xl/embeddings/'))),
                      'active_workbook_not_supported')
            yield z
    except (BadZipFile, LookupError, ET.ParseError, EOFError, ZlibError) as exc:
        raise ValueError('invalid_workbook_package') from exc


def _xml(z, path):
    raw = z.read(path)
    _need(b'<!DOCTYPE' not in raw.replace(b'\x00', b''), 'workbook_xml_doctype_forbidden')
    return ET.fromstring(raw)


def _sheets(z):
    book = _xml(z, 'xl/workbook.xml')
    rels = _xml(z, 'xl/_rels/workbook.xml.rels')
    refs = {}
    for link in rels.findall(PACKAGE + 'Relationship'):
        id_ = link.get('Id')
        _need(id_ and id_ not in refs, 'ambiguous_workbook_relationship')
        refs[id_] = link
    sheets = {}
    for item in book.findall(f'{NS}sheets/{NS}sheet'):
        name = item.get('name')
        _need(name and name.casefold() not in sheets, 'ambiguous_workbook_sheet')
        sheets[name.casefold()] = refs[item.attrib[REL + 'id']]
    return book, sheets, refs


def _target(link, expected):
    target = link.get('Target', '')
    _need(link.get('Type') == R_TYPE + expected and link.get('TargetMode', 'Internal') == 'Internal'
          and target and not any(c in target for c in '\\:#?') and not any(
              part in ('', '.', '..') for part in target.removeprefix('/').split('/')), 'invalid_workbook_relationship')
    return target[1:] if target.startswith('/') else str(PurePosixPath('xl') / target)


def _auxiliary(z, refs, kind):
    matches = [r for r in refs.values() if r.get('Type') == R_TYPE + kind]
    _need(len(matches) <= 1, 'ambiguous_workbook_relationship')
    return _xml(z, _target(matches[0], kind)) if matches else None


def _string(node):
    if node is None:
        return ''
    # Reading only text runs avoids joining phonetic annotations onto a displayed ID.
    value = ''.join(t.text or '' for t in node.findall(NS + 't') + node.findall(f'{NS}r/{NS}t'))
    return _text(ESCAPED.sub(lambda m: chr(int(m[1], 16)), value))


def _formats(styles):
    if styles is None:
        return []
    custom = {f.get('numFmtId'): f.get('formatCode', '') for f in styles.findall(f'{NS}numFmts/{NS}numFmt')}
    return [custom.get(f.get('numFmtId'), f.get('numFmtId', '0'))
            for f in styles.findall(f'{NS}cellXfs/{NS}xf')]


def _date_format(fmt):
    if fmt in ('14', '15', '16', '17', '22'):
        return 'datetime' if fmt == '22' else 'date'
    # Excel stores dates as numbers. Disregard escaped literals and locale tags
    # so a measurement formatted as 0 "days" remains a measurement.
    fmt = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', '', fmt.split(';', 1)[0].lower())
    if re.search(r'[yd]', fmt) and re.fullmatch(r'[dmyhsap/\s:.,\-]+', fmt):
        return 'datetime' if 'h' in fmt or 's' in fmt else 'date'
    return None


def _display_date(value, epoch1904, kind):
    serial = Decimal(value)
    if not 0 <= serial < 3000000:
        return value
    days = int(serial)
    if not epoch1904 and days == 60:
        return '1900-02-29'  # Excel's fictitious date stays visible for row-level review.
    base = date(1904, 1, 1) if epoch1904 else date(1899, 12, 30 if days > 60 else 31)
    try:
        day = base + timedelta(days=days)
        if kind == 'datetime' and serial != days:
            seconds = int((serial - days) * 86400 + Decimal('0.5'))
            return (datetime.combine(day, time.min) + timedelta(seconds=seconds)).isoformat()
        return day.isoformat()
    except OverflowError:
        return value


def _value(cell, strings, formats, epoch1904):
    _need(cell.find(NS + 'f') is None, 'workbook_formula_requires_values_only_export')
    value = cell.findtext(NS + 'v', '')
    kind = cell.get('t', 'n')
    if kind == 'inlineStr':
        return _string(cell.find(NS + 'is'))
    if kind == 's':
        _need(value.isascii() and value.isdigit() and len(value) <= 7 and int(value) < len(strings),
              'invalid_workbook_shared_string')
        return strings[int(value)]
    if kind == 'str':
        return _text(ESCAPED.sub(lambda m: chr(int(m[1], 16)), value))
    _need(kind in ('str', 'b', 'n', 'd'), 'unsupported_workbook_cell_value')
    if kind == 'b':
        _need(value in ('0', '1'), 'invalid_workbook_boolean')
        return 'TRUE' if value == '1' else 'FALSE'
    if kind == 'n' and value:
        _need(re.fullmatch(r'-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,3})?', value)
              and len(value) <= 100, 'invalid_workbook_number')
        style = cell.get('s', '0')
        _need(style.isascii() and style.isdigit() and len(style) <= 6 and
              (int(style) < len(formats) or (style == '0' and not formats)), 'invalid_workbook_style')
        fmt = formats[int(style)] if formats else 'General'
        if re.fullmatch('0{2,64}', fmt) and value.isdigit():
            return value.zfill(len(fmt))
        kind = _date_format(fmt)
        if kind:
            return _display_date(value, epoch1904, kind)
    return _text(value)


def _header(value):
    _need(isinstance(value, str), 'invalid_workbook_header')
    return ' '.join(value.split()).casefold()


def _project(header_cells, selected):
    return {col: label for col, label in header_cells.items() if selected is None or _header(label) in selected}


def _address(value):
    match = ADDRESS.fullmatch(value)
    _need(match, 'invalid_workbook_cell_address')
    column = 0
    for letter in match[1]:
        column = column * 26 + ord(letter) - 64
    _need(column <= 16384 and int(match[2]) <= 1048576, 'invalid_workbook_cell_address')
    return column, int(match[2])


def _reject_formula_ranges(data, first_row, last_row, columns):
    # Only the anchor of an array formula needs to contain <f>. The other cells can look literal.
    chosen = sorted(columns)
    for formula in data.iter(NS + 'f'):
        span = formula.get('ref')
        if span is None:
            continue
        start, _, end = span.replace('$', '').partition(':')
        left, top = _address(start)
        right, bottom = _address(end or start)
        _need(left <= right and top <= bottom, 'invalid_workbook_formula_range')
        if bottom >= first_row and (last_row is None or top <= last_row):
            offset = bisect_left(chosen, left)
            _need(offset == len(chosen) or chosen[offset] > right, 'workbook_formula_requires_values_only_export')


def _grid(z, name, book, sheets, refs, first_row, *, last_row=None, columns=None, selected_headers=None):
    _need(isinstance(name, str) and name.casefold() in sheets, 'workbook_sheet_not_found')
    sheet = _xml(z, _target(sheets[name.casefold()], 'worksheet'))
    data = sheet.find(NS + 'sheetData')
    _need(data is not None, 'invalid_workbook_sheet_data')
    pool = _auxiliary(z, refs, 'sharedStrings')
    strings = [_string(s) for s in pool.findall(NS + 'si')] if pool is not None else []
    formats = _formats(_auxiliary(z, refs, 'styles'))
    props = book.find(NS + 'workbookPr')
    epoch1904 = props is not None and props.get('date1904') in ('1', 'true')
    prev_row = count = 0
    for row in data:
        _need(row.tag == NS + 'row', 'invalid_workbook_sheet_data')
        rownum = row.get('r', str(prev_row + 1))
        _need(re.fullmatch(r'[1-9][0-9]{0,6}', rownum) and prev_row < int(rownum) <= 1048576,
              'invalid_workbook_row')
        prev_row = int(rownum)
        if last_row is not None and prev_row > last_row:
            break
        if prev_row < first_row:
            continue
        previous = 0
        record = {}
        for c in row.findall(NS + 'c'):
            count += 1
            _need(count <= MAX_CELLS, 'workbook_cell_limit')
            if 'r' in c.attrib:
                column, row_number = _address(c.get('r'))
                _need(row_number == prev_row, 'invalid_workbook_cell_address')
            else:
                column = previous + 1
            _need(previous < column <= 16384, 'invalid_workbook_column')
            previous = column
            if columns is not None and column not in columns:
                continue
            value = _value(c, strings, formats, epoch1904)
            if value:
                record[column] = value
                _need(len(record) <= MAX_COLUMNS, 'workbook_column_limit')
        if prev_row == first_row:
            if selected_headers is not None:
                # Inspect literal headers once, then avoid reading values in unmapped columns.
                columns = set(_project(record, selected_headers))
            _reject_formula_ranges(data, first_row, last_row, record if columns is None else columns)
        yield prev_row, record


def read(raw, *, sheet='Assets', header_row=1, selected_headers=None):
    """Read a contiguous table at any column, optionally returning only mapped fields in sheet order."""
    _need(type(header_row) is int and 1 <= header_row <= 1048576, 'invalid_workbook_header_row')
    if selected_headers is not None:
        _need(not isinstance(selected_headers, (str, bytes)) and hasattr(selected_headers, '__iter__'),
              'invalid_selected_workbook_headers')
        selected_headers = {_header(value) for value in selected_headers}
    with _parts(raw) as z:
        book, sheets, refs = _sheets(z)
        grid = _grid(z, sheet, book, sheets, refs, header_row, selected_headers=selected_headers)
        number, first = next(grid, (None, {}))
        _need(number == header_row and first and max(first) - min(first) + 1 == len(first),
              'missing_or_empty_workbook_headers')
        normalized = [_header(h) for h in first.values()]
        _need(all(normalized) and len(set(normalized)) == len(normalized), 'empty_or_ambiguous_workbook_headers')
        fields = _project(first, selected_headers)
        headers = list(fields.values())
        rows = []
        for _, record in grid:
            if record:
                _need(record.keys() <= first.keys(), 'workbook_cell_outside_headers')
                _need(len(rows) < MAX_ROWS and (len(rows) + 1) * len(headers) <= MAX_CELLS, 'workbook_row_limit')
                rows.append([record.get(i, '') for i in fields])
        return headers, rows


def source_instance(raw):
    """Read the first-party workspace entry. Foreign layouts require a separate caller binding."""
    with _parts(raw) as z:
        book, sheets, refs = _sheets(z)
        # The distributed AssetRegister identifies the template even if its guide is deleted.
        template = False
        for part in z.namelist():
            if part.startswith('xl/tables/') and part.endswith('.xml') and '/_rels/' not in part:
                table = _xml(z, part)
                if table.get('displayName') == 'AssetRegister':
                    names = {c.get('name') for c in table.findall(f'{NS}tableColumns/{NS}tableColumn')}
                    template = {'Source ID', 'Asset type', 'Scope decision'} <= names
                    if template:
                        break
        if 'start here' not in sheets:
            _need(not template, 'workbook_source_instance_required')
            return None
        if not template:
            label = dict(_grid(z, 'Start here', book, sheets, refs, 6, last_row=6, columns={2})).get(6, {})
            if label.get(2) != INSTANCE_LABEL:
                return None
        guide = dict(_grid(z, 'Start here', book, sheets, refs, 6, last_row=6, columns={2, 3})).get(6, {})
        if guide.get(2) != INSTANCE_LABEL:
            _need(not template, 'workbook_source_instance_required')
            return None
        return _instance(guide.get(3, ''))


def _inline(cell, text):
    cell.set('t', 'inlineStr')
    node = ET.SubElement(ET.SubElement(cell, NS + 'is'), NS + 't')
    if text != text.strip():
        node.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    # Adjacent escape-shaped literals can share their boundary underscore.
    node.text = re.sub(r'_(?=x[0-9a-fA-F]{4}_)', '_x005F_', text).replace('\r', '_x000D_')


def _put(cell, header, value):
    if value is None or value == '':
        return
    _need(type(value) in (int, str), 'invalid_workbook_text')
    value = _text(str(value))
    if header == 'Priority order' and re.fullmatch(r'[1-9][0-9]{0,8}', value):
        ET.SubElement(cell, NS + 'v').text = value
    elif header == 'Date migrated':
        try:
            day = date.fromisoformat(value)
        except ValueError:
            day = None
        if day and day.isoformat() == value and day >= date(1900, 3, 1):
            ET.SubElement(cell, NS + 'v').text = str((day - date(1899, 12, 30)).days)
        else:
            _inline(cell, value)
    else:
        _inline(cell, value)


def _serialize(node):
    return ET.tostring(node, encoding='utf-8', xml_declaration=True)


def _filled_sheet(src, rows):
    sheet = _xml(src, 'xl/worksheets/sheet1.xml')
    data = sheet.find(NS + 'sheetData')
    header, sample = data[:2]
    _need(len(sample) == len(HEADERS), 'invalid_builtin_workbook_template')
    styles = [cell.attrib['s'] for cell in sample]
    data.clear()
    # Stream one row at a time into a bounded buffer, retaining the template's sheet
    # settings around sheetData. Large notes must not allocate a whole expanded tree.
    ET.SubElement(data, 'asset-rows')
    prefix, suffix = _serialize(sheet).split(b'<asset-rows />')
    result = BytesIO()
    result.write(prefix)
    result.write(ET.tostring(header, encoding='utf-8'))
    fields = set(HEADERS)
    for index in range(max(len(rows), MIN_ENTRY_ROWS)):
        number = index + 2
        record = rows[index] if index < len(rows) else {}
        _need(isinstance(record, dict) and not (record.keys() - fields), 'unrecognized_workbook_fields')
        row = ET.Element(NS + 'row', dict(sample.attrib, r=str(number)))
        # SpreadsheetML assigns successive columns to contiguous cells. Emit
        # every field, including blanks, so the styles and positions stay aligned.
        for col, field in enumerate(HEADERS):
            cell = ET.SubElement(row, NS + 'c', s=styles[col])
            _put(cell, field, record.get(field))
        encoded = ET.tostring(row, encoding='utf-8')
        _need(result.tell() + len(encoded) + len(suffix) <= MAX_PART, 'workbook_sheet_size_limit')
        result.write(encoded)
    result.write(suffix)
    return result.getvalue()


def build(rows, instance, *, capture=None):
    """Populate the neutral template. No customer workbook or local path is modified."""
    instance = _instance(instance)
    _need(isinstance(rows, list) and len(rows) <= MAX_ROWS, 'workbook_row_limit')
    out = BytesIO()
    with _parts(TEMPLATE.read_bytes()) as src, ZipFile(out, 'w', ZIP_DEFLATED) as dst:
        last = max(len(rows) + 1, 2)
        table = _xml(src, 'xl/tables/table1.xml')
        address = f'A1:S{last}'
        table.set('ref', address)
        table.find(NS + 'autoFilter').set('ref', address)
        guide = _xml(src, 'xl/worksheets/sheet2.xml')
        control = guide.find(f".//{NS}c[@r='C6']")
        _inline(control, instance)
        if capture is not None:
            _need(isinstance(capture, dict), 'invalid_workbook_capture_metadata')
            for number, key in enumerate(('platform', 'scope', 'captured_at', 'coverage'), 7):
                value = _text(capture.get(key, ''))
                if value:
                    row = guide.find(f".//{NS}row[@r='{number}']")
                    _inline(row.find(f"{NS}c[@r='C{number}']"), value)
                    lines = sum(max(1, (len(line) + 84) // 85) for line in value.splitlines())
                    row.set('ht', str(min(400, max(22, lines * 16))))
        changes = {'xl/worksheets/sheet1.xml': _filled_sheet(src, rows),
                   'xl/worksheets/sheet2.xml': _serialize(guide), 'xl/tables/table1.xml': _serialize(table)}
        for name in src.namelist():
            info = src.getinfo(name)
            dst.writestr(info, changes[name] if name in changes else src.read(info))
    result = out.getvalue()
    _need(len(result) <= MAX_ARCHIVE, 'workbook_size_limit')
    return result

_REPORT_ID = (
    ('platform', 'Source platform'), ('instance', 'Source instance'), ('asset_type', 'Asset type'),
    ('asset_id', 'Source ID'), ('entry_id', 'Entry ID'), ('revision', 'Revision'),
)
_REPORT_EVIDENCE = (
    ('team', 'Team'), ('actor', 'Actor'), ('at', 'Recorded at'), ('evidence_ref', 'Evidence reference'),
    ('sha256', 'Entry SHA-256'), ('previous_sha256', 'Previous SHA-256'), ('wave_sha256', 'Wave SHA-256'),
)
_REPORTS = (
    ('work_log', 'Work log', 'WorkLog', _REPORT_ID + (
        ('kind', 'Entry kind'), ('category', 'Issue category'), ('status', 'Status'), ('summary', 'Summary'),
        ('next_action', 'Next action'), ('candidate_version', 'Candidate version')) + _REPORT_EVIDENCE),
    ('mappings_and_artifacts', 'Mappings and artifacts', 'MappingsAndArtifacts', _REPORT_ID + (
        ('kind', 'Entry kind'), ('component', 'Source component'), ('target_kind', 'Target kind'),
        ('target_ref', 'Target reference'), ('candidate_version', 'Candidate version'),
        ('status', 'Status'), ('summary', 'Summary')) + _REPORT_EVIDENCE),
    ('asset_updates', 'Asset QA updates', 'AssetQAUpdates', _REPORT_ID[:4] + (
        ('Data QA notes', 'Data QA notes'), ('Formatting QA notes', 'Formatting QA notes'),
        ('Rework status', 'Rework status'))),
)
CT = '{http://schemas.openxmlformats.org/package/2006/content-types}'
SHEET_CONTENT = 'application/vnd.openxmlformats-officedocument.spreadsheetml.'


def _report_notes(notes):
    """Continue long summaries on the next row for the same asset instead of truncating them."""
    _need(isinstance(notes, list), 'invalid_report_notes')
    chunks = []
    current = ''
    for note in notes:
        _text(note)
        if current and len(current) + len(note) + 1 > 32767:
            chunks.append(current)
            current = ''
        current = current + '\n' + note if current else note
    chunks.append(current)
    return chunks


def _report_values(report, key):
    records = report[key]
    _need(isinstance(records, list) and len(records) <= MAX_ROWS, 'workbook_row_limit')
    for record in records:
        _need(isinstance(record, dict), 'invalid_report_record')
        item = dict(record, platform=report['platform'], instance=report['instance'])
        if key != 'asset_updates':
            yield item
            continue
        data = _report_notes(item.get('Data QA notes'))
        visual = _report_notes(item.get('Formatting QA notes'))
        for i in range(max(len(data), len(visual))):
            yield {**item, 'Data QA notes': data[i] if i < len(data) else '',
                   'Formatting QA notes': visual[i] if i < len(visual) else ''}


def _report_sheet(report, key, fields):
    sheet = ET.Element(NS + 'worksheet')
    views = ET.SubElement(sheet, NS + 'sheetViews')
    view = ET.SubElement(views, NS + 'sheetView', workbookViewId='0', showGridLines='0')
    ET.SubElement(view, NS + 'pane', xSplit='4', ySplit='1', topLeftCell='E2', activePane='bottomRight', state='frozen')
    cols = ET.SubElement(sheet, NS + 'cols')
    wide = {'Summary', 'Source component', 'Next action', 'Target reference', 'Evidence reference',
            'Data QA notes', 'Formatting QA notes'}
    for i, (_, label) in enumerate(fields, 1):
        width = 48 if label in wide else 26 if label.endswith('SHA-256') or label == 'Recorded at' else 22
        ET.SubElement(cols, NS + 'col', min=str(i), max=str(i), width=str(width), customWidth='1')
    sheet_data = ET.SubElement(sheet, NS + 'sheetData')
    ET.SubElement(sheet_data, 'report-rows')
    parts = ET.SubElement(sheet, NS + 'tableParts', count='1')
    ET.SubElement(parts, NS + 'tablePart', {REL + 'id': 'table'})
    before, after = _serialize(sheet).split(b'<report-rows />')
    out = BytesIO()
    out.write(before)
    header = {field: label for field, label in fields}
    from itertools import chain
    row_num = 1
    for row_num, item in enumerate(chain((header,), _report_values(report, key)), 1):
        _need(row_num <= MAX_ROWS + 1, 'workbook_row_limit')
        row = ET.Element(NS + 'row', r=str(row_num))
        previous = -1
        for col, (field, _) in enumerate(fields):
            value = item.get(field)
            if value is None or value == '':
                continue
            _need(type(value) in (int, str), 'invalid_report_cell')
            style = '11' if row_num == 1 else '31' if header[field] in wide else '2'
            cell = ET.SubElement(row, NS + 'c', s=style)
            # Sparse report rows need an explicit position after each gap.
            if col != previous + 1:
                cell.set('r', f'{chr(65 + col)}{row_num}')
            previous = col
            _inline(cell, _text(str(value)))
        raw = ET.tostring(row, encoding='utf-8')
        _need(out.tell() + len(raw) + len(after) <= MAX_PART, 'workbook_sheet_size_limit')
        out.write(raw)
    out.write(after)
    address = f'A1:{chr(64 + len(fields))}{max(2, row_num)}'
    return out.getvalue(), address


def _report_table(index, name, address, fields):
    table = ET.Element(NS + 'table', id=str(index), name=name, displayName=name, ref=address,
                       headerRowCount='1', totalsRowShown='0')
    ET.SubElement(table, NS + 'autoFilter', ref=address)
    columns = ET.SubElement(table, NS + 'tableColumns', count=str(len(fields)))
    for i, (_, label) in enumerate(fields, 1):
        ET.SubElement(columns, NS + 'tableColumn', id=str(i), name=label)
    ET.SubElement(table, NS + 'tableStyleInfo', name='TableStyleLight1', showRowStripes='1')
    return _serialize(table)


def build_work_report(report):
    """Return a standalone customer-facing workbook. All history and references are literal text."""
    _need(isinstance(report, dict), 'invalid_report')
    _instance(report.get('instance'))
    _text(report.get('platform'))
    output = BytesIO()
    book = ET.Element(NS + 'workbook')
    sheets = ET.SubElement(book, NS + 'sheets')
    links = ET.Element(PACKAGE + 'Relationships')
    types = ET.Element(CT + 'Types')
    ET.SubElement(types, CT + 'Default', Extension='xml', ContentType='application/xml')
    ET.SubElement(types, CT + 'Default', Extension='rels', ContentType='application/vnd.openxmlformats-package.relationships+xml')
    def override(part, kind):
        ET.SubElement(types, CT + 'Override', PartName='/xl/' + part, ContentType=kind)
    override('workbook.xml', SHEET_CONTENT + 'sheet.main+xml')
    override('styles.xml', SHEET_CONTENT + 'styles+xml')
    override('theme/theme1.xml', 'application/vnd.openxmlformats-officedocument.theme+xml')
    ET.SubElement(links, PACKAGE + 'Relationship', Id='styles', Type=R_TYPE+'styles', Target='styles.xml')
    ET.SubElement(links, PACKAGE + 'Relationship', Id='theme', Type=R_TYPE+'theme', Target='theme/theme1.xml')
    with _parts(TEMPLATE.read_bytes()) as src, ZipFile(output, 'w', ZIP_DEFLATED) as dst:
        # The template supplies our visually verified fonts and cell styles. No customer XML is copied.
        for name in ('_rels/.rels', 'xl/styles.xml', 'xl/theme/theme1.xml'):
            dst.writestr(src.getinfo(name), src.read(name))
        for i,(key,title,table_name,fields) in enumerate(_REPORTS,1):
            part = f'worksheets/sheet{i}.xml'
            table = f'tables/table{i}.xml'
            ET.SubElement(sheets, NS+'sheet', {'name':title, 'sheetId':str(i), REL+'id':f'sheet{i}'})
            ET.SubElement(links, PACKAGE+'Relationship', Id=f'sheet{i}', Type=R_TYPE+'worksheet', Target=part)
            override(part, SHEET_CONTENT+'worksheet+xml')
            override(table, SHEET_CONTENT+'table+xml')
            raw, address = _report_sheet(report,key,fields)
            dst.writestr('xl/'+part,raw)
            dst.writestr('xl/'+table,_report_table(i,table_name,address,fields))
            rels = ET.Element(PACKAGE+'Relationships')
            ET.SubElement(rels, PACKAGE+'Relationship', Id='table', Type=R_TYPE+'table', Target='/xl/'+table)
            dst.writestr(f'xl/worksheets/_rels/sheet{i}.xml.rels',_serialize(rels))
        dst.writestr('[Content_Types].xml',_serialize(types))
        dst.writestr('xl/workbook.xml',_serialize(book))
        dst.writestr('xl/_rels/workbook.xml.rels',_serialize(links))
    raw = output.getvalue()
    _need(len(raw) <= MAX_ARCHIVE, 'workbook_size_limit')
    return raw

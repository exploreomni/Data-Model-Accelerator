"""Header-based batch scoping and guarded Excel table updates for one source instance."""
import argparse
from contextlib import contextmanager
import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
from urllib.parse import quote, urlsplit


def _intake():
    spec = importlib.util.spec_from_file_location('trusted_migration_preflight', Path(__file__).with_name('migration_preflight.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


P = _intake()
EDITABLE = {'url', 'date', 'topic', 'notes'}
MAX_ROWS = 100000


def header(value):
    P.require(isinstance(value, str), 'invalid_header')
    return ' '.join(value.split()).casefold()


def positions(headers, columns):
    names = [header(v) for v in headers]
    P.require(names and len(names) <= 512 and all(names) and len(set(names)) == len(names),
              'empty_or_ambiguous_headers')
    P.require({'asset_type','asset_id'} <= columns.keys(), 'type_and_id_headers_required')
    wanted = {role: header(label) for role, label in columns.items()}
    P.require(len(set(wanted.values())) == len(wanted) and set(wanted.values()) <= set(names),
              'configured_headers_missing_or_ambiguous')
    order = {name: i for i, name in enumerate(names)}
    return {role: order[label] for role, label in wanted.items()}


def key(kind, ident):
    P.require(isinstance(kind, str) and kind.strip() and type(ident) in (int, str) and str(ident).strip(),
              'asset_type_and_id_required')
    return (kind.strip().casefold(), str(ident).strip())


def table(headers, rows, columns):
    index = positions(headers, columns)
    P.require(isinstance(rows, list) and len(rows) <= MAX_ROWS, 'tracker_row_limit')
    by_key = {}
    for offset, row in enumerate(rows):
        P.require(isinstance(row, list) and len(row) == len(headers), 'ragged_tracker_row')
        if all(v in ('', None) for v in row):
            continue
        k = key(row[index['asset_type']], row[index['asset_id']])
        P.require(k not in by_key, 'duplicate_typed_asset_id')
        by_key[k] = (offset, row)
    return index, by_key


def csv_data(raw, delimiter=','):
    P.require(delimiter in (',',';','\t'), 'unsupported_delimiter')
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        encoding = 'utf-16'
    else:
        try:
            raw.decode('utf-8-sig')
            encoding = 'utf-8-sig'
        except UnicodeDecodeError:
            P.require(not raw.startswith(b'\xef\xbb\xbf'), 'invalid_utf8_with_bom')
            encoding = 'cp1252'
    text = raw.decode(encoding)
    P.require('\0' not in text, 'unexpected_binary_input')
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True)
    headers = next(reader, None)
    P.require(headers, 'missing_header_row')
    rows = []
    for row in reader:
        if row:
            P.require(len(rows) < MAX_ROWS, 'tracker_row_limit')
            rows.append(row)
    return headers, rows, encoding


def scope(raw, spec):
    headers, rows, encoding = csv_data(raw, spec.get('delimiter', ','))
    if 'scope decision' in (header(h) for h in headers) or {'decision', 'scope_decision'} & spec['columns'].keys():
        raise ValueError('priority_register_requires_confirmed_import')
    idx, roster = table(headers, rows, spec['columns'])
    P.require({'tier','priority','migrated'} <= idx.keys(), 'batch_scoping_headers_required')
    P.unique_strings(spec['tiers'], 'invalid_tier_selection')
    tiers = {value: rank for rank, value in enumerate(spec['tiers'])}
    priorities = None
    if 'priority_order' in spec:
        P.unique_strings(spec['priority_order'], 'invalid_priority_order')
        priorities = {value: rank for rank, value in enumerate(spec['priority_order'])}
    tags = None
    if 'tagged_values' in spec:
        tags = set(P.unique_strings(spec['tagged_values'], 'invalid_tag_values', allow_empty=True))
    def ordered(label):
        if priorities is not None:
            P.require(label in priorities, 'unmapped_priority')
            return priorities[label]
        P.require(re.fullmatch(r'[0-9]{1,9}', label), 'numeric_priority_or_explicit_priority_order_required')
        return int(label)
    facts = {}
    for item in spec.get('inventory', []):
        k = key(item['asset_type'], item['asset_id'])
        P.require(k not in facts and k in roster, 'duplicate_or_foreign_inventory_asset')
        facts[k] = item
    live = set(P.unique_strings(spec.get('live_topics', []), 'invalid_live_topics', allow_empty=True))
    report = []
    for k, (_,row) in roster.items():
        cell = lambda role: str(row[idx[role]] or '').strip()
        tier = cell('tier')
        if tier not in tiers:
            continue
        tagged = cell('migrated')
        is_tagged = bool(tagged) if tags is None else tagged in tags
        if is_tagged:
            continue
        f = facts.get(k, {})
        guard = []
        if f.get('source_status') == 'confirmed_missing':
            guard.append('source_missing')
        if f.get('freshness') == 'stale':
            guard.append('source_stale')
        if 'marker' in idx and cell('marker') in spec.get('retire_markers', []):
            guard.append('retirement_marker')
        topics = set(P.unique_strings(f.get('topics', []), 'invalid_asset_topics', allow_empty=True))
        covered = sorted(topics & live)
        report.append({'asset_type':k[0], 'asset_id':k[1], 'tier':tier, 'priority':ordered(cell('priority')),
                       'covered_topics':covered, 'uncovered_topics':sorted(topics-live),
                       'overlap_review':bool(covered), 'coverage_known':bool(topics) and 'live_topics' in spec,
                       'retire_review_reasons':guard, 'disposition':'review_retirement' if guard else 'selected'})
    report.sort(key=lambda r:(tiers[r['tier']],r['priority'],r['asset_type'],r['asset_id']))
    return {'schema':'migration-batch-scope.v1','encoding':encoding,'source_sha256':hashlib.sha256(raw).hexdigest(),
            'configuration_sha256':P.digest(spec),'assets':report}


def looker_review(inventory):
    """Review private inventory evidence without changing any migration decision.

    The read-only collector supplies both inventories at one observation date.
    Replaying a confirmed register must not depend on the current machine clock.
    """
    from datetime import date, datetime
    def day(value):
        try:
            return date.fromisoformat(value) if len(value) == 10 else datetime.fromisoformat(
                value.replace('Z', '+00:00')).date()
        except (ValueError, TypeError, AttributeError):
            raise ValueError('invalid_observation_date') from None

    def names(values):
        P.require(type(values) is list and all(type(v) is str and v and v == v.strip() for v in values)
                  and len(values) == len(set(values)), 'ambiguous_topic_evidence')
        return set(values)

    meta = inventory['looker_review']
    P.require(inventory['platform'].casefold() == 'looker' and type(meta) is dict
              and meta.get('schema') == 'looker-source-status.v1'
              and meta.get('instance') == inventory['instance']
              and meta.get('scope') == inventory['scope']
              and meta.get('captured_at') == inventory['captured_at']
              and type(meta.get('model_id')) is str and meta['model_id'].strip()
              and type(meta.get('model_revision')) is str and meta['model_revision'].strip()
              and re.fullmatch('[0-9a-f]{64}', str(meta.get('evidence_sha256',''))),
              'looker_inventory_scope_mismatch')
    as_of = day(meta['captured_at'])
    limit = meta.get('stale_after_days')
    P.require(limit is None or type(limit) is int and limit > 0, 'invalid_customer_staleness_rule')
    live = names(meta['live_topics']) if meta.get('live_topics') is not None else None
    assets = {key(a['asset_type'], a['asset_id']) for a in inventory['assets']}
    P.require(len(assets) == len(inventory['assets']) and type(meta.get('observations')) is list,
              'invalid_source_inventory')
    observations = {}
    for row in meta['observations']:
        asset = key(row['asset_type'], row['asset_id'])
        P.require(asset in assets and asset not in observations and row.get('captured_at') == meta['captured_at'],
                  'duplicate_stale_or_foreign_observation')
        observations[asset] = row
    result = []
    for kind, ident in sorted(assets):
        row = observations.get((kind,ident), {})
        topics = names(row.get('topics', []))
        known = live is not None and bool(topics)
        covered = sorted(topics & live) if known else []
        status = row.get('source_status','unknown')
        P.require(status in ('present','confirmed_missing','unknown')
                  and all(type(row.get(k,False)) is bool for k in ('retire_marker','never_seen')),
                  'invalid_source_observation')
        age, usage = None, 'unknown'
        if row.get('last_used') is not None:
            age = (as_of - day(row['last_used'])).days
            P.require(age >= 0 and not row.get('never_seen'), 'conflicting_usage_observation')
            usage = 'no_threshold' if limit is None else 'stale' if age > limit else 'current'
        elif row.get('never_seen') is True:
            usage = 'never_seen'
        reasons = []
        if status == 'confirmed_missing':
            reasons.append('source_missing')
        if usage == 'stale':
            reasons.append('source_stale')
        if row.get('retire_marker'):
            reasons.append('retirement_marker')
        result.append(dict(asset_type=kind,asset_id=ident,source_status=status,usage=usage,
                           last_used=row.get('last_used'),days_since_use=age,coverage_known=known,
                           covered_topics=covered,uncovered_topics=sorted(topics-live) if known else [],
                           overlap_review=bool(covered),review_reasons=reasons,retirement_authorized=False))
    return dict(schema=meta['schema'], captured_at=meta['captured_at'], stale_after_days=limit,
                model_id=meta['model_id'],model_revision=meta['model_revision'],
                evidence_sha256=meta['evidence_sha256'], assets=result)


def target_id(target):
    P.require(isinstance(target, dict) and set(target)=={'drive','item','worksheet','table'} and
              all(isinstance(v,str) and 0<len(v)<=256 and v not in ('.','..') and
                  not any(ord(c)<32 or c in '/\\' for c in v) for v in target.values()), 'invalid_workbook_target')
    return target


def safe_cell(field, value):
    P.require(field in EDITABLE and isinstance(value,str) and 0<len(value)<=8192 and
              not any(ord(c)<32 and c not in '\n' for c in value) and
              not value.lstrip().startswith(('=','+','-','@')), 'unsafe_or_unsupported_cell_value')
    if field=='url':
        url = urlsplit(value)
        P.require(url.scheme=='https' and url.hostname and not url.username and not url.password,
                  'invalid_artifact_link')
    if field=='date':
        from datetime import date
        P.require(date.fromisoformat(value).isoformat()==value, 'iso_date_required')


def plan(snapshot, request):
    """Snapshot values use displayed text so source IDs and leading zeros survive."""
    target = target_id(request['target'])
    P.require(snapshot['target']==target,'tracker_target_mismatch')
    idx, roster = table(snapshot['headers'],snapshot['rows'],request['columns'])
    changes=[]
    seen=set()
    P.require(0 < len(request['updates']) <= MAX_ROWS, 'invalid_update_count')
    for update in request['updates']:
        k=key(update['asset_type'],update['asset_id'])
        P.require(k in roster and k not in seen and update['fields'], 'missing_or_duplicate_update_key')
        seen.add(k)
        for role,value in sorted(update['fields'].items()):
            safe_cell(role,value)
            P.require(role in idx, 'missing_writable_header')
            previous=roster[k][1][idx[role]]
            P.require(isinstance(previous,str), 'text_cells_required')
            changes.append({'asset_type':k[0],'asset_id':k[1],'role':role,
                            'before':previous,'after':value})
    return {'schema':'migration-tracker-update.v1','target':target,'columns':request['columns'],
            'changes':changes}


def plan_after_merge(snapshot, request, wave, receipt, bindings):
    """Bind migrated status to a reviewed per-asset source crosswalk and the portfolio's verified merge."""
    scripts = Path(__file__).resolve().parent
    validator = scripts / 'omni_wave_receipt.py'
    if not validator.is_file():
        validator = scripts.parents[1] / 'omni-bi-engineer' / 'scripts' / 'omni_wave_receipt.py'
    spec = importlib.util.spec_from_file_location('packaged_wave_verifier', validator)
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    evidence = verifier.verify_receipt(receipt, wave)
    P.require(wave.get('action') == 'merge' and evidence['observed_status'] == 'merged_verified'
              and evidence['execution_mode'] == 'qualified_host', 'verified_main_merge_required')
    P.require(isinstance(bindings, dict) and bindings.get('schema') == 'tracker-wave-bindings.v1'
              and bindings.get('target') == request['target'] and bindings.get('wave_sha256') == evidence['request_sha256']
              and isinstance(bindings.get('assets'), list) and len(bindings['assets']) <= MAX_ROWS,
              'reviewed_tracker_bindings_required')
    scoped = {key(u['asset_type'],u['asset_id']) for u in request['updates']}
    by_dashboard = {}
    for case in wave['portfolio']['cases']:
        if case['wave_id'] == wave['wave_id']:
            by_dashboard.setdefault(case['dashboard_id'], set()).add(case['case_id'])
    current = {}
    for asset in bindings['assets']:
        identity = key(asset['asset_type'], asset['asset_id'])
        ids = P.unique_strings(asset['case_ids'], 'missing_parity_cases')
        P.require(identity not in current and identity in scoped and set(ids) == by_dashboard.get(asset['dashboard_id']),
                  'tracker_case_scope_differs')
        current[identity] = ids
    P.require(set(current) == scoped, 'missing_typed_asset_binding')
    return {**plan(snapshot, request),
            'release_evidence': {'wave_sha256': evidence['request_sha256'], 'receipt_sha256': evidence['receipt_sha256'],
                                 'bindings_sha256': P.digest(bindings), 'assurance': 'supplied_verified_merge_receipt'}}


def excel_col(zero):
    P.require(0 <= zero < 16384, 'outside_worksheet_columns')
    letters=''
    n=zero+1
    while n:
        n, remainder = divmod(n-1,26)
        letters=chr(65+remainder)+letters
    return letters


def graph_paths(target):
    target_id(target)
    drive,item,sheet,table_id=(quote(target[k],safe='') for k in ('drive','item','worksheet','table'))
    sheet_path=f'/v1.0/drives/{drive}/items/{item}/workbook/worksheets/{sheet}'
    return sheet_path, f'{sheet_path}/tables/{table_id}'


class GraphSession:
    """Delegated, already-open Microsoft Graph session. A host owns approval and concurrency."""
    def __init__(self, access_token, session_id, target, authorized_edit, write_policy, confirm_release=None):
        from http.client import HTTPSConnection
        for value in (access_token, session_id):
            P.require(isinstance(value, str) and value and all(32 < ord(c) < 127 for c in value),
                      'delegated_graph_session_required')
        P.require(callable(authorized_edit), 'authorized_edit_callback_required')
        self._headers = {'Authorization': 'Bearer ' + access_token, 'workbook-session-id': session_id}
        self._connection = HTTPSConnection
        self._target = dict(target_id(target))
        self._sheet, self._table = graph_paths(target)
        self._authorize = authorized_edit
        self._active = False
        self.write_policy = write_policy
        self.confirm_release = confirm_release

    @contextmanager
    def authorized_edit(self, target, pin):
        P.require(target == self._target and not self._active, 'wrong_or_active_workbook_session')
        with self._authorize(target, pin):
            self._active = True
            try:
                yield
            finally:
                self._active = False

    def _request(self, method, path, payload=None):
        cell = r'[A-Z]{1,3}[1-9][0-9]{0,6}'
        if method == 'PATCH':
            P.require(self._active and re.fullmatch(re.escape(self._sheet) + rf"/range\(address='{cell}'\)", path)
                      and isinstance(payload,dict) and set(payload) == {'values'} and isinstance(payload['values'],list)
                      and len(payload['values']) == 1 and isinstance(payload['values'][0],list)
                      and len(payload['values'][0]) == 1 and isinstance(payload['values'][0][0], str),
                      'approved_single_cell_write_required')
        else:
            P.require(method == 'GET' and (path in (self._table + '/headerRowRange', self._table + '/dataBodyRange')
                      or re.fullmatch(re.escape(self._sheet) + rf"/range\(address='{cell}:{cell}'\)", path)),
                      'invalid_graph_read_route')
        connection = self._connection('graph.microsoft.com', timeout=30)
        try:
            connection.request(method, path, body=json.dumps(payload).encode() if payload is not None else None,
                               headers={**self._headers, 'Content-Type': 'application/json'})
            response = connection.getresponse()
            P.require(200 <= response.status < 300, 'graph_request_unsuccessful')
            raw = response.read(P.LIMIT + 1)
            P.require(len(raw) <= P.LIMIT, 'scope_a_smaller_tracker_table')
            return json.loads(raw) if raw else {}
        finally:
            connection.close()

    def get(self, path):
        return self._request('GET', path)

    def patch(self, path, payload):
        return self._request('PATCH', path, payload)


class GraphTable:
    """Use the trusted host's existing delegated Graph connection and persistent workbook session."""
    def __init__(self, host, target):
        self.host=host
        self.target=target_id(target)
        self.sheet, self.table = graph_paths(target)

    def snapshot(self):
        headers=self.host.get(self.table+'/headerRowRange')
        body=self.host.get(self.table+'/dataBodyRange')
        h=headers['text']
        P.require(len(h)==1 and headers['columnIndex']==body['columnIndex'] and
                  headers['rowIndex']+1==body['rowIndex'], 'tracker_range_moved')
        return {'target':self.target,'headers':h[0],'rows':body['text'],'start_row':body['rowIndex'],
                'start_col':body['columnIndex']}

    def prepare(self, request):
        return plan(self.snapshot(), request)

    def read_row(self, row, cols):
        header_range=self.host.get(self.table+'/headerRowRange')
        h=header_range['text'][0]
        idx=positions(h,cols)
        start=header_range['columnIndex']
        P.require(row>header_range['rowIndex'] and row<1048576, 'outside_data_rows')
        address=f'{excel_col(start)}{row+1}:{excel_col(start+len(h)-1)}{row+1}'
        data=self.host.get(f"{self.sheet}/range(address='{address}')")
        P.require(data['rowIndex']==row and data['columnIndex']==start and len(data['text'])==1
                  and len(data['text'][0])==len(h) and len(data['formulas'][0])==len(h),
                  'unexpected_tracker_readback')
        return idx,start,data['text'][0],data['formulas'][0]

    def apply(self, prepared):
        P.require(prepared.get('schema')=='migration-tracker-update.v1' and prepared['target']==self.target,
                  'tracker_plan_target_mismatch')
        pin=P.digest(prepared)
        receipt={'schema':'migration-tracker-receipt.v1','plan_sha256':pin,'verified':[], 'status':'incomplete'}
        # Authorization is external and bound to the exact before/after changes.
        # The host supplies exclusive editing or equivalent conflict control for the session.
        with self.host.authorized_edit(self.target,pin):
            policy = self.host.write_policy(self.target)
            trusted = policy['columns']
            roles = {change['role'] for change in prepared['changes']}
            protected = policy['release_roles']
            P.require(isinstance(trusted, dict) and isinstance(protected, list) and set(protected) <= EDITABLE
                      and all(role in trusted and role in prepared['columns'] and
                              header(trusted[role]) == header(prepared['columns'][role])
                              for role in roles | {'asset_type', 'asset_id'}), 'operator_tracker_mapping_differs')
            # A local request cannot relabel a protected release column as ordinary notes.
            positions(list(trusted.values()), trusted)
            if roles.intersection(protected):
                P.require('release_evidence' in prepared, 'release_evidence_required_for_protected_columns')
            if 'release_evidence' in prepared:
                confirm = getattr(self.host, 'confirm_release', None)
                P.require(callable(confirm) and confirm(self.target, pin, prepared['release_evidence']) is True,
                          'operator_must_confirm_original_merge_and_bindings')
            snap=self.snapshot()
            cols=prepared['columns']
            indices, by_key=table(snap['headers'],snap['rows'],cols)
            P.require(isinstance(prepared['changes'], list) and 0 < len(prepared['changes']) <= MAX_ROWS * len(EDITABLE),
                      'invalid_tracker_changes')
            seen=set()
            for change in prepared['changes']:
                k=key(change['asset_type'], change['asset_id'])
                role=change['role']
                safe_cell(role,change['after'])
                P.require(role in indices and isinstance(change['before'], str), 'invalid_header_or_cell_preimage')
                P.require(k in by_key and (k,role) not in seen, 'changed_or_duplicate_tracker_key')
                seen.add((k,role))
            for change in prepared['changes']:
                k=key(change['asset_type'],change['asset_id'])
                role=change['role']
                row=snap['start_row']+by_key[k][0]
                try:
                    idx,start,values,formulas=self.read_row(row,cols)
                    P.require(key(values[idx['asset_type']],values[idx['asset_id']])==k, 'tracker_key_drift')
                    col=idx[role]
                    P.require(not str(formulas[col]).startswith('='), 'tracker_cell_is_formula')
                    if values[col] != change['after']:
                        P.require(values[col]==change['before'], 'tracker_value_conflict')
                        address=f'{excel_col(start+col)}{row+1}'
                        self.host.patch(f"{self.sheet}/range(address='{address}')", {'values':[[change['after']]]})
                    idx,_,values,formulas=self.read_row(row,cols)
                    P.require(key(values[idx['asset_type']],values[idx['asset_id']])==k and
                              values[idx[role]]==change['after'] and not str(formulas[idx[role]]).startswith('='),
                              'tracker_readback_mismatch')
                except Exception:
                    # A disconnected PATCH may already have landed. Never automatically replay it here.
                    return {**receipt,'reconcile':{'asset_type':k[0],'asset_id':k[1],'role':role}}
                receipt['verified'].append({'asset_type':k[0],'asset_id':k[1],'role':role})
        receipt['status']='verified'
        return receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command', required=True)
    sc=sub.add_parser('scope')
    sc.add_argument('--csv',required=True)
    sc.add_argument('--spec',required=True)
    up=sub.add_parser('plan-update')
    up.add_argument('--snapshot',required=True)
    up.add_argument('--request',required=True)
    release=sub.add_parser('plan-after-merge')
    for name in ('snapshot','request','wave','receipt','bindings'):
        release.add_argument('--'+name, required=True)
    args=parser.parse_args()
    try:
        if args.command=='scope':
            result=scope(P.read_bytes(args.csv),P.load_json(args.spec))
        elif args.command=='plan-update':
            result=plan(P.load_json(args.snapshot),P.load_json(args.request))
        else:
            result=plan_after_merge(*(P.load_json(getattr(args,k)) for k in ('snapshot','request','wave','receipt','bindings')))
    except (ValueError, IndexError, KeyError, TypeError, AttributeError, OSError, csv.Error):
        parser.exit(2,'Invalid tracker inputs. For a scope decision column, use migration_register.py preview and confirm. Check headers, typed IDs and requested fields.\n')
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()

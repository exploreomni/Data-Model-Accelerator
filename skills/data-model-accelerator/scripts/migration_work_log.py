"""Record private, versioned worker updates for assets in an owner-confirmed migration wave."""
import argparse
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import re
import sys

spec = importlib.util.spec_from_file_location('migration_register', Path(__file__).with_name('migration_register.py'))
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)
P = R.P
BASE = {'entry_id', 'revision', 'previous_sha256', 'asset_type', 'asset_id', 'kind', 'team', 'actor', 'at',
        'summary', 'evidence_ref'}
DETAIL = {
    'note': set(),
    'issue': {'category', 'status', 'next_action', 'candidate_version'},
    'mapping': {'component', 'target_kind', 'target_ref', 'candidate_version', 'status'},
}
ISSUE_STATES = {'open': {'open', 'fixed'}, 'fixed': {'reopened', 'verified'}, 'reopened': {'open', 'fixed'},
                'verified': {'reopened'}}
CATEGORIES = {'data', 'formatting', 'access', 'behavior', 'other'}


def _instant(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def _valid(update):
    P.require(isinstance(update, dict) and update.get('kind') in DETAIL, 'unsupported_work_entry')
    kind = update['kind']
    P.require(set(update) == BASE | DETAIL[kind], 'invalid_work_entry_fields')
    P.require(type(update['revision']) is int and 1 <= update['revision'] <= 999999, 'invalid_entry_revision')
    P.require(update['previous_sha256'] is None if update['revision'] == 1 else
              isinstance(update['previous_sha256'], str) and re.fullmatch('[0-9a-f]{64}', update['previous_sha256']),
              'previous_revision_pin_required')
    for key in (BASE | DETAIL[kind]) - {'revision', 'previous_sha256'}:
        P.require(isinstance(update[key], str) and 0 < len(update[key].strip()) <= 2048
                  and all(ord(c) >= 32 or c == '\n' for c in update[key]), 'nonempty_text_required_' + key)
    time = _instant(update['at'])
    P.require(time.utcoffset() is not None, 'timestamp_with_offset_required')
    if kind == 'issue':
        P.require(update['category'] in CATEGORIES and update['status'] in ISSUE_STATES, 'invalid_issue_fields')
    if kind == 'mapping':
        P.require(update['status'] in ('proposed', 'mapped', 'unresolved', 'superseded'), 'invalid_mapping_state')


def _key(platform, instance, update):
    return P.digest([platform, instance, *R.tracker_tools.key(update['asset_type'], update['asset_id']),
                     update['entry_id']])


def _verify_entry(path):
    value = P.load_json(path)
    P.require(isinstance(value, dict) and set(value) == {
        'schema', 'platform', 'instance', 'wave_sha256', 'update', 'sha256'}, 'invalid_saved_work_entry')
    P.require(value['schema'] == 'migration-work-entry.v1' and
              value['sha256'] == P.digest({k: v for k, v in value.items() if k != 'sha256'}), 'saved_work_entry_changed')
    update = value['update']
    _valid(update)
    expected = _key(value['platform'], value['instance'], update) + '.' + format(update['revision'], '06d') + '.json'
    P.require(path.name == expected, 'saved_work_entry_identity_changed')
    return value


def _transition(previous, update):
    revision = update['revision']
    if revision > 1:
        P.require(previous is not None and previous['sha256'] == update['previous_sha256'] and
                  previous['update']['kind'] == update['kind'], 'previous_entry_changed')
        P.require(_instant(update['at']) >= _instant(previous['update']['at']), 'revision_predates_predecessor')
    if update['kind'] != 'issue':
        return
    if revision == 1:
        P.require(update['status'] == 'open', 'new_issue_must_start_open')
        return
    prior = previous['update']
    P.require(update['category'] == prior['category'] and update['status'] in ISSUE_STATES[prior['status']],
              'invalid_issue_transition')
    if update['status'] == 'verified':
        P.require(prior['actor'].strip().casefold() != update['actor'].strip().casefold()
                  and prior['candidate_version'] == update['candidate_version'], 'independent_retest_of_fix_required')


def record(directory, inventory, tracker, config, wave, update):
    """The coordinator stores one create-only file per entry revision. Workers can retry the same revision."""
    _valid(update)
    current = R.confirm(inventory, tracker, config, wave.get('preview_sha256'), wave.get('confirmation_ref'))
    P.require(current == wave, 'confirmed_wave_receipt_changed')
    asset = R.tracker_tools.key(update['asset_type'], update['asset_id'])
    P.require(asset in {R.tracker_tools.key(row['asset_type'], row['asset_id']) for row in wave['assets']},
              'asset_outside_confirmed_wave')
    platform, instance = wave['platform'], wave['instance']
    prefix = _key(platform, instance, update)
    directory = Path(directory)
    revision = update['revision']
    previous = _verify_entry(directory / f'{prefix}.{revision-1:06}.json') if revision > 1 else None
    _transition(previous, update)
    value = {'schema': 'migration-work-entry.v1', 'platform': platform, 'instance': instance,
             'wave_sha256': wave['preview_sha256'], 'update': update}
    value['sha256'] = P.digest(value)
    path = directory / f'{prefix}.{revision:06}.json'
    try:
        R._new_private_file(path, json.dumps(value, ensure_ascii=True).encode())
    except FileExistsError:
        P.require(_verify_entry(path) == value, 'work_entry_revision_conflict')
    return {'status': 'recorded', 'sha256': value['sha256'], 'entry_id': update['entry_id'], 'revision': revision}


def report(directory, platform, instance):
    """Build customer-facing data for two detail tables. Never modify a customer's workbook."""
    directory = Path(directory)
    P.require(directory.is_dir(), 'work_log_directory_required')
    entries = []
    latest = {}
    for path in sorted(directory.glob('*.*.json')):
        if not re.fullmatch(r'[0-9a-f]{64}\.[0-9]{6}\.json', path.name):
            continue
        entry = _verify_entry(path)
        if (entry['platform'], entry['instance']) != (platform, instance):
            continue
        key = path.name.split('.')[0]
        update = entry['update']
        P.require(update['revision'] == (latest[key]['update']['revision'] + 1 if key in latest else 1),
                  'work_entry_history_incomplete')
        _transition(latest.get(key), update)
        latest[key] = entry
        entries.append({**update, 'wave_sha256': entry['wave_sha256'], 'sha256': entry['sha256']})
    entries.sort(key=lambda u: (_instant(u['at']), u['entry_id'], u['revision']))
    mappings = [u for u in entries if u['kind'] == 'mapping']
    notes = [u for u in entries if u['kind'] != 'mapping']
    issues = [v['update'] for v in latest.values() if v['update']['kind'] == 'issue']
    summaries = {}
    for issue in issues:
        key = R.tracker_tools.key(issue['asset_type'], issue['asset_id'])
        summary = summaries.setdefault(key, {'asset_type': key[0], 'asset_id': key[1], 'Data QA notes': [],
                                             'Formatting QA notes': [], 'Rework status': 'Closed'})
        category = issue['category']
        if category in ('data', 'formatting'):
            label = 'Data QA notes' if category == 'data' else 'Formatting QA notes'
            summary[label].append(f"{issue['entry_id']} ({issue['team']}, {issue['status']}): {issue['summary']}")
        if issue['status'] in ('open', 'reopened'):
            summary['Rework status'] = 'Open'
        elif issue['status'] == 'fixed' and summary['Rework status'] != 'Open':
            summary['Rework status'] = 'Ready for retest'
    return {'platform': platform, 'instance': instance, 'work_log': notes, 'mappings_and_artifacts': mappings,
            'open_issues': [row for row in issues if row['status'] != 'verified'],
            'asset_updates': list(summaries.values())}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    rec = sub.add_parser('record')
    for name in ('directory', 'inventory', 'tracker', 'wave', 'update', 'config'):
        rec.add_argument('--' + name, type=Path, required=name != 'config')
    rep = sub.add_parser('report')
    rep.add_argument('--directory', type=Path, required=True)
    rep.add_argument('--output', type=Path, help='New local companion report workbook')
    rep.add_argument('--platform', required=True)
    rep.add_argument('--instance', required=True)
    args = p.parse_args()
    try:
        if args.action == 'record':
            result = record(args.directory, P.load_json(args.inventory), args.tracker,
                            P.load_json(args.config) if args.config else None, P.load_json(args.wave), P.load_json(args.update))
        else:
            result = report(args.directory, args.platform, args.instance)
            if args.output:
                P.require(args.output.suffix.casefold() == '.xlsx', 'xlsx_output_required')
                R._new_private_file(args.output, R.excel.build_work_report(result))
                result = {'status': 'created', 'path': str(args.output), 'open_issue_count': len(result['open_issues'])}
        print(json.dumps(result))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        p.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()

"""Build a private migration register and confirm one reviewed wave against source evidence."""
import argparse
import csv
from datetime import date
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import secrets
import sys


def _local(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tracker_tools = _local('migration_tracker')
excel = _local('migration_workbook_excel')
P = tracker_tools.P
require = P.require
COLUMNS = {'asset_type': 'Asset type', 'asset_id': 'Source ID', 'decision': 'Scope decision',
           'tier': 'Priority tier', 'priority': 'Priority order', 'owner': 'Business owner',
           'migrated': 'Date migrated'}
DECISIONS = {'migrate', 'defer', 'retire', 'needs review'}
DEFAULT_TIERS = ['Tier 1', 'Tier 2', 'Tier 3']


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def validate_inventory(inventory):
    require(isinstance(inventory, dict) and all(_text(inventory.get(k)) for k in
            ('platform', 'instance', 'scope', 'captured_at')), 'source_capture_identity_required')
    require(inventory.get('coverage') in ('complete', 'partial', 'unknown'), 'inventory_coverage_required')
    assets = inventory.get('assets')
    require(isinstance(assets, list) and len(assets) <= tracker_tools.MAX_ROWS, 'invalid_inventory_assets')
    seen = set()
    for asset in assets:
        require(isinstance(asset, dict) and _text(asset.get('asset_id')) and
                isinstance(asset.get('title'), str), 'source_text_id_and_title_required')
        identity = tracker_tools.key(asset.get('asset_type'), asset['asset_id'])
        require(identity not in seen, 'duplicate_source_typed_asset_id')
        seen.add(identity)
        require(isinstance(asset.get('usage', ''), str) and isinstance(asset.get('dependencies', []), list)
                and all(_text(v) for v in asset.get('dependencies', [])), 'invalid_inventory_metadata')
    return inventory


def _new_private_file(path, data):
    """Publish a complete file once; an existing customer file wins even during a race."""
    path = Path(path).absolute()
    require('..' not in path.parts, 'relative_parent_forbidden')
    if os.name == 'nt':
        _local('windows_files').private_write(path, data, replace=False)
        return
    directory = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, directory)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, directory, dir_fd=fd)
            os.close(fd)
            fd = child
        name = '.migration-workbook-' + secrets.token_hex(16)
        temp = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            with os.fdopen(temp, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(name, path.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        finally:
            os.unlink(name, dir_fd=fd)
    finally:
        os.close(fd)


def create_workbook(inventory, output, *, previous=None):
    validate_inventory(inventory)
    output = Path(output)
    require(output.suffix.casefold() == '.xlsx', 'xlsx_output_required')
    prior = {}
    if previous is not None:
        raw = P.read_bytes(previous)
        require(excel.source_instance(raw) == inventory['instance'], 'previous_workbook_instance_mismatch')
        headers, rows = excel.read(raw)
        # Refresh only accelerator-format tables. Adopt all other trackers in place, read-only.
        require(list(headers) == list(excel.HEADERS), 'adopt_custom_tracker_without_rebuilding')
        _, roster = tracker_tools.table(headers, rows, {k: COLUMNS[k] for k in ('asset_type', 'asset_id')})
        for identity, (_, row) in roster.items():
            item = dict(zip(headers, row))
            require(item['Source platform'].strip().casefold() == inventory['platform'].strip().casefold(),
                    'previous_workbook_platform_mismatch')
            prior[identity] = item
    built = []
    for asset in inventory['assets']:
        identity = tracker_tools.key(asset['asset_type'], asset['asset_id'])
        item = prior.pop(identity, {})
        item.update({'Source platform': inventory['platform'], 'Asset type': asset['asset_type'],
                     'Source ID': asset['asset_id'], 'Asset title': asset['title'],
                     'Usage evidence': asset.get('usage', ''), 'Dependencies': '\n'.join(asset.get('dependencies', []))})
        built.append(item)
    # Keep earlier observations for the customer. Preview holds rows absent from today's inventory.
    built.extend(prior.values())
    capture = {k: inventory[k] for k in ('platform', 'scope', 'captured_at', 'coverage')}
    raw = excel.build(built, inventory['instance'], capture=capture)
    require(len(raw) <= P.LIMIT, 'workbook_exceeds_import_limit')
    _new_private_file(output, raw)
    return {'status': 'created', 'template_version': 1, 'path': str(output), 'assets': len(inventory['assets']),
            'retained_outside_capture': len(prior), 'platform': inventory['platform'], 'instance': inventory['instance'],
            'scope': inventory['scope'], 'captured_at': inventory['captured_at'], 'coverage': inventory['coverage'],
            'tracker_sha256': hashlib.sha256(raw).hexdigest(), 'inventory_sha256': P.digest(inventory)}


def _settings(config):
    if config is None:
        config = {}
    require(isinstance(config, dict) and set(config) <= {'columns', 'decisions', 'tiers', 'sheet', 'header_row',
                                                          'delimiter', 'instance'}, 'unknown_import_configuration')
    mapped = config.get('columns', {})
    require(isinstance(mapped, dict) and set(mapped) <= COLUMNS.keys() | {'platform', 'constraints'}, 'unknown_column_role')
    require(all(_text(label) for label in mapped.values()), 'invalid_column_mapping')
    tiers = config.get('tiers', DEFAULT_TIERS)
    P.unique_strings(tiers, 'invalid_tiers')
    require(all(t.strip() == t for t in tiers), 'invalid_tier_label')
    decisions = {v: v for v in DECISIONS}
    aliases = config.get('decisions', {})
    require(isinstance(aliases, dict), 'decision_mapping_required')
    for source, target in aliases.items():
        require(_text(source) and _text(target), 'invalid_decision_mapping')
        label, canonical = tracker_tools.header(source), tracker_tools.header(target)
        require(canonical in DECISIONS and decisions.get(label, canonical) == canonical, 'conflicting_decision')
        decisions[label] = canonical
    header_row = config.get('header_row', 1)
    require(type(header_row) is int and 1 <= header_row <= 10000, 'invalid_header_row')
    return {**COLUMNS, **mapped}, decisions, tiers


def _read_tracker(path, raw, config, instance, columns):
    suffix = Path(path).suffix.casefold()
    if 'instance' in config:
        require(config['instance'] == instance, 'tracker_instance_mismatch')
    if suffix == '.xlsx':
        marker = excel.source_instance(raw)
        require((marker if marker is not None else config.get('instance')) == instance, 'tracker_instance_binding_required')
        selected = set(columns.values()) | {'Source platform', 'Constraints or notes'}
        return excel.read(raw, sheet=config.get('sheet', 'Assets'), header_row=config.get('header_row', 1),
                          selected_headers=selected)
    require(suffix in ('.csv', '.tsv'), 'xlsx_csv_or_tsv_required')
    require(config.get('instance') == instance, 'tracker_instance_binding_required')
    require(config.get('header_row', 1) == 1 and 'sheet' not in config, 'csv_header_must_be_first_record')
    headers, rows, _ = tracker_tools.csv_data(raw, config.get('delimiter', '\t' if suffix == '.tsv' else ','))
    return headers, rows


def _hold_reason(cell, decisions, tiers):
    decision = decisions.get(tracker_tools.header(cell('decision')))
    if decision != 'migrate':
        return {'retire': 'retired', 'defer': 'deferred', 'needs review': 'needs_review'}.get(
            decision, 'unmapped_decision' if cell('decision') else 'no_decision')
    if cell('migrated'):
        try:
            valid_date = date.fromisoformat(cell('migrated')).isoformat() == cell('migrated')
        except ValueError:
            valid_date = False
        return 'already_migrated' if valid_date else 'review_migration_marker'
    if not cell('owner'):
        return 'missing_owner'
    if cell('tier') not in tiers:
        return 'unknown_tier'
    rank = cell('priority')
    if not re.fullmatch(r'[0-9]{1,9}', rank) or int(rank) == 0:
        return 'invalid_priority'
    return None


def preview(inventory, tracker, config=None, *, guided=False, reviewed_sha256=None):
    validate_inventory(inventory)
    columns, decisions, tiers = _settings(config)
    config = {} if config is None else config
    raw = P.read_bytes(tracker)
    if (guided and Path(tracker).suffix.lower() in ('.csv', '.tsv')
            and hashlib.sha256(raw).hexdigest() != reviewed_sha256):
        review = _local('text_recovery').tracker_review(tracker, raw, config)
        if review:
            return review
    headers, rows = _read_tracker(tracker, raw, config, inventory['instance'], columns)
    labels = {tracker_tools.header(h) for h in headers}
    for role, label in (('platform', 'Source platform'), ('constraints', 'Constraints or notes')):
        if tracker_tools.header(label) in labels:
            columns.setdefault(role, label)
    idx, roster = tracker_tools.table(headers, rows, columns)
    known = {tracker_tools.key(a['asset_type'], a['asset_id']): a for a in inventory['assets']}
    held = []
    order_input = io.StringIO(newline='')
    writer = csv.writer(order_input)
    scoped = {k: k for k in ('asset_type', 'asset_id', 'tier', 'priority', 'migrated')}
    writer.writerow(scoped)
    details = {}
    for identity, (_, row) in roster.items():
        kind, ident = identity
        def cell(role):
            return row[idx[role]].strip()
        require('platform' not in idx or cell('platform').casefold() == inventory['platform'].strip().casefold(),
                'tracker_platform_mismatch')
        reason = _hold_reason(cell, decisions, tiers) if identity in known else 'outside_inventory'
        if reason:
            held.append({'asset_type': kind, 'asset_id': ident, 'reason': reason})
        else:
            writer.writerow([kind, ident, cell('tier'), cell('priority'), ''])
            details[identity] = {'owner': cell('owner'), 'title': known[identity]['title']}
            if 'constraints' in idx and cell('constraints'):
                details[identity]['customer_constraints'] = cell('constraints')
    for kind, ident in sorted(known.keys() - roster.keys()):
        held.append({'asset_type': kind, 'asset_id': ident, 'reason': 'absent_from_tracker'})
    sorted_rows = tracker_tools.scope(order_input.getvalue().encode(), {'columns': scoped, 'tiers': tiers})['assets']
    first = sorted_rows[0]['tier'] if sorted_rows else None
    proposed = []
    for row in sorted_rows:
        identity = (row['asset_type'], row['asset_id'])
        if row['tier'] == first:
            proposed.append({k: row[k] for k in ('asset_type', 'asset_id', 'tier', 'priority')} | details[identity])
        else:
            held.append({'asset_type': identity[0], 'asset_id': identity[1], 'reason': 'later_tier'})
    report = {'schema': 'migration-priority-preview.v1', 'status': 'preview',
              'platform': inventory['platform'], 'instance': inventory['instance'], 'scope': inventory['scope'],
              'captured_at': inventory['captured_at'], 'coverage': inventory['coverage'], 'first_tier': first,
              'inventory_sha256': P.digest(inventory), 'tracker_sha256': hashlib.sha256(raw).hexdigest(),
              'config_sha256': P.digest(config), 'proposed': proposed,
              'held': sorted(held, key=lambda item: (item['asset_type'], item['asset_id']))}
    if inventory['platform'].casefold() == 'looker' and 'looker_review' in inventory:
        report['source_review'] = tracker_tools.looker_review(inventory)
    return {**report, 'preview_sha256': P.digest(report)}


def confirm(inventory, tracker, config, digest, confirmation_ref):
    result = preview(inventory, tracker, config)
    require(result['preview_sha256'] == digest, 'preview_changed_review_again')
    require(result['proposed'], 'empty_first_wave')
    require(_text(confirmation_ref) and len(confirmation_ref) <= 1024 and all(ord(ch) >= 32 for ch in confirmation_ref),
            'explicit_owner_confirmation_reference_required')
    return {k: v for k, v in result.items() if k not in ('schema', 'status', 'proposed', 'held')} | {
        'schema': 'migration-confirmed-wave.v1', 'status': 'confirmed', 'confirmation_ref': confirmation_ref,
        'assets': result['proposed']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for name in ('create', 'preview', 'confirm'):
        command = commands.add_parser(name)
        command.add_argument('--inventory', required=True, type=Path)
        if name == 'create':
            command.add_argument('--output', required=True, type=Path)
            command.add_argument('--previous', type=Path)
        else:
            command.add_argument('--tracker', required=True, type=Path)
            command.add_argument('--config', type=Path)
        if name == 'confirm':
            command.add_argument('--digest', required=True)
            command.add_argument('--confirmation-ref', required=True)
    args = parser.parse_args()
    try:
        inventory = P.load_json(args.inventory)
        if args.action == 'create':
            result = create_workbook(inventory, args.output, previous=args.previous)
        else:
            config = P.load_json(args.config) if args.config else None
            if args.action == 'preview':
                result = preview(inventory, args.tracker, config)
            else:
                result = confirm(inventory, args.tracker, config, args.digest, args.confirmation_ref)
        print(json.dumps(result, allow_nan=False))
        return 0
    except (ValueError, OSError, csv.Error) as error:
        print(json.dumps({'status': 'blocked', 'reason': str(error)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

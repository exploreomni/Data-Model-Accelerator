"""Offline Databricks AI/BI assessment. Both coordinators use this exact contract.

The trusted coordinator supplies the confirmed interview and independently saved
digests. A receipt records a choice, never permission for a service operation.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat


HERE = Path(__file__).resolve().parent
OFFLINE = dict(target_write_authority=False, migration_accepted=False, execution_performed=False)
PRIVATE_KEYS = {'authorization', 'apikey', 'clientsecret', 'password', 'accesstoken', 'refreshtoken',
                'token', 'cookie', 'setcookie', 'privatekey', 'credentials', 'personalaccesstoken',
                'omniapitoken', 'databrickstoken'}


def _local(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


register = _local('migration_register')


def _need(ok, reason):
    register.require(ok, 'databricks_aibi.' + reason)


def _text(value):
    return type(value) is str and 0 < len(value) <= 512 and value.isprintable() and value.strip() == value


def _pin(value):
    return type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None


def _bytes(value):
    # Only bounded, ordinary JSON data crosses the package boundary.
    stack = [(value, 0)]
    remaining = 500_000
    while stack:
        node, depth = stack.pop()
        remaining -= 1
        _need(depth <= 64 and remaining >= 0, 'split_oversized_scope')
        if type(node) is dict:
            _need(all(type(k) is str and re.sub('[^a-z]', '', k.lower()) not in PRIVATE_KEYS for k in node),
                  'private_material')
            stack.extend((v, depth + 1) for v in node.values())
        elif type(node) is list:
            stack.extend((v, depth + 1) for v in node)
        else:
            _need(node is None or type(node) in (str, int, float, bool), 'invalid_record')
    try:
        raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise ValueError('databricks_aibi.invalid_record') from None
    _need(len(raw) <= register.P.LIMIT, 'split_oversized_scope')
    return raw


def digest(value):
    return hashlib.sha256(_bytes(value)).hexdigest()


def _rows(rows, key):
    _need(type(rows) is list and all(type(r) is dict and _text(r.get(key)) for r in rows)
          and len({r[key] for r in rows}) == len(rows), 'invalid_inventory_rows')
    return rows


def validate_inventory(inventory):
    _bytes(inventory)
    register.validate_inventory(inventory)
    _need(inventory.get('schema') == 'databricks-aibi-inventory.v1'
          and inventory['platform'] == 'databricks_aibi' and inventory.get('access') == 'approved_export'
          and inventory.get('version') == 'draft' and _text(inventory.get('revision'))
          and _text(inventory['instance']) and type(inventory.get('issues')) is list
          and inventory['coverage'] == ('partial' if inventory['issues'] else 'complete')
          and 0 < len(inventory['assets']) <= 500, 'invalid_inventory')
    assets = inventory['assets']
    for asset in assets:
        _need(asset['asset_type'] == 'dashboard' and _text(asset['asset_id']) and asset.get('version') == 'draft'
              and _text(asset.get('revision')) and type(asset.get('provisional')) is bool
              and type(asset.get('issues')) is list and all(type(i) is str for i in asset['issues'])
              and all(_pin(asset.get(k)) for k in ('source_sha256', 'normalized_sha256')), 'invalid_dashboard')
        _rows(asset.get('datasets'), 'id')
        _rows(asset.get('pages'), 'id')
        _rows(asset.get('placements'), 'id')
    for key in ('source_sha256', 'normalized_sha256', 'revision'):
        expected = assets[0][key]
        if len(assets) > 1:
            expected = ('batch:' if key == 'revision' else '') + digest([[a['asset_id'], a[key]] for a in assets])
        _need(inventory.get(key) == expected, 'inconsistent_inventory')
    return inventory


def inventory_summary(inventory):
    """Available before choosing a destination or providing any model evidence."""
    assets = validate_inventory(inventory)['assets']
    return dict(status='inventory_only', dashboards=len(assets), coverage=inventory['coverage'],
                provisional=sum(a['provisional'] for a in assets), issues=len(inventory['issues']),
                **{k: sum(len(a[k]) for a in assets) for k in ('pages', 'placements', 'datasets')}, **OFFLINE)


def context_for(interview, inventory, *, engagement_id, coordinator, instance, destination, model_id=None):
    """Build a context from the active Start Omni response and the coordinator's own choices."""
    _need(type(interview) is dict and interview.get('step') == 'offline_inventory'
          and interview.get('coordinator', coordinator) == coordinator
          and interview.get('source') == 'databricks_aibi' and interview.get('offline_only') is True
          and interview.get('authorizes_read') is False and interview.get('authorizes_write') is False,
          'confirmed_offline_interview_required')
    pilot = interview.get('pilot')
    _need(type(pilot) is dict and pilot.get('source') == 'databricks_aibi' and pilot.get('read_only') is True
          and pilot.get('target_write_authority') is False, 'confirmed_pilot_required')
    context = dict(mode='migration', source_platform=pilot['source'], engagement_id=engagement_id,
                   coordinator=coordinator, instance=instance, model_id=model_id,
                   destination='multiple' if destination == 'both' else destination,
                   **{k: pilot.get(k) for k in ('method', 'treatment', 'selection', 'source_version', 'scope_sha256')})
    _context(context, inventory)
    return context


def _context(context, inventory):
    validate_inventory(inventory)
    _need(type(context) is dict and set(context) == {
        'mode', 'method', 'treatment', 'selection', 'source_version', 'scope_sha256', 'source_platform',
        'engagement_id', 'coordinator', 'instance', 'destination', 'model_id'}
        and context['mode'] == 'migration' and context['method'] == 'accelerator'
        and context['source_platform'] == 'databricks_aibi' and context['treatment'] == 'preserve'
        and context['coordinator'] in ('oaa', 'dma') and context['destination'] in ('app', 'dashboard', 'multiple')
        and context['selection'] in ('selected', 'batch') and _text(context['engagement_id'])
        and (context['model_id'] is None or _text(context['model_id']))
        and context['instance'] == inventory['instance'] and context['source_version'] == inventory['version']
        and context['scope_sha256'] == digest(inventory), 'confirmed_migration_scope_required')


def decision_items(context, inventory, confirmation_ref):
    """Only for a confirmed scope. Preserve other draft topics and the original brief."""
    _context(context, inventory)
    _need(_text(confirmation_ref), 'confirmation_required')
    choices = dict(work_type='migration', source_platform='databricks_aibi', treatment='preserve',
                   destination='both' if context['destination'] == 'multiple' else context['destination'],
                   source_description='AI/BI draft · accelerator · coordinator ' + context['coordinator'].upper())
    return [dict(id=k, value=v, status='confirmed', ref=confirmation_ref) for k, v in choices.items()]


def confirm_one(context, inventory, asset_id, confirmation_ref):
    """Record a single affirmative chat choice without requesting a tracker."""
    _context(context, inventory)
    _need(context['selection'] == 'selected' and len(inventory['assets']) == 1
          and inventory['assets'][0]['asset_id'] == asset_id and _text(confirmation_ref), 'confirm_one_dashboard')
    return dict(schema='databricks-aibi-single.v1', decision='Migrate', asset_type='dashboard', asset_id=asset_id,
                context_sha256=digest(context), inventory_sha256=digest(inventory), confirmation_ref=confirmation_ref)


def _selected(context, inventory, receipt, tracker, config):
    _need(type(receipt) is dict and _text(receipt.get('confirmation_ref')), 'confirmation_required')
    if context['selection'] == 'selected':
        _need(tracker is None and config is None and digest(receipt) == digest(
            confirm_one(context, inventory, receipt.get('asset_id'), receipt['confirmation_ref'])), 'changed_choice')
        return [dict(asset_type='dashboard', asset_id=receipt['asset_id'], priority=1)]
    _need(tracker is not None and receipt.get('schema') == 'migration-confirmed-wave.v1'
          and not any(a['provisional'] for a in inventory['assets'])
          and digest(receipt) == digest(register.confirm(inventory, tracker, config,
              receipt.get('preview_sha256'), receipt['confirmation_ref'])), 'changed_batch')
    return [{k: r[k] for k in ('asset_type', 'asset_id', 'priority')} for r in receipt['assets']]


def wave(context, inventory, semantic, target, receipt, *, tracker=None, config=None):
    """Pin confirmed inputs. Absent evidence stays absent and cannot later be substituted."""
    _context(context, inventory)
    selected = _selected(context, inventory, receipt, tracker, config)
    _need(semantic is None or (type(semantic) is dict and semantic.get('schema') == 'databricks-aibi-semantic.v1'
          and semantic.get('instance') == context['instance']
          and semantic.get('inventory_sha256') == context['scope_sha256']), 'different_semantic_snapshot')
    _need(target is None or (type(target) is dict and target.get('schema') == 'omni-model-snapshot.v1'
          and _text(context['model_id']) and target.get('model_id') == context['model_id']), 'different_model')
    return dict(schema='databricks-aibi-wave.v1', **context, selected=selected, source_revision=inventory['revision'],
                model_revision=(target or {}).get('revision'), coverage=inventory['coverage'],
                source_sha256=inventory['source_sha256'], inventory_sha256=context['scope_sha256'],
                semantic_sha256=digest(semantic), target_sha256=digest(target), receipt_sha256=digest(receipt),
                **OFFLINE)


def _header(current):
    return dict(schema='databricks-aibi-model-review.v1', wave_sha256=digest(current),
                **{k: current[k] for k in ('inventory_sha256', 'source_sha256', 'semantic_sha256',
                                           'target_sha256', 'receipt_sha256', 'model_revision')}, **OFFLINE)


def review(expected_wave_sha256, context, inventory, semantic, target, receipt, **options):
    """DMA verifies the coordinator's independent wave pin before offline analysis."""
    _need(HERE.parent.name == 'data-model-accelerator', 'use_paired_model_accelerator')
    current = wave(context, inventory, semantic, target, receipt, **options)
    _need(digest(current) == expected_wave_sha256, 'changed_wave')
    result = _local('databricks_aibi_model').plan(inventory, current, semantic, target)
    report = dict(**_header(current), **result)
    _bytes(report)
    return report


def resume(report, expected_report_sha256, expected_wave_sha256, context, inventory, semantic, target,
           receipt, **options):
    """Return the verified disposition to the original coordinator. No comparison or write is implied."""
    current = wave(context, inventory, semantic, target, receipt, **options)
    header = _header(current)
    _need(type(report) is dict and digest(report) == expected_report_sha256
          and header['wave_sha256'] == expected_wave_sha256
          and all(report.get(k) == v and type(report.get(k)) is type(v) for k, v in header.items())
          and all(type(report.get(k)) is list for k in
                  ('mappings', 'proposals', 'blockers', 'placements', 'dependencies', 'tests')), 'changed_review')
    selected = {row['asset_id'] for row in current['selected']}
    assets = [a for a in inventory['assets'] if a['asset_id'] in selected]
    expected = {(a['asset_id'], p['id']): digest(p) for a in assets for p in a['placements']}
    _need(all(type(r) is dict and r.get('asset_id') in selected and _text(r.get('placement_id'))
              and _pin(r.get('placement_sha256')) for r in report['placements'])
          and all(type(r) is dict and r.get('asset_id') in selected and _text(r.get('dataset_id'))
                  for r in report['dependencies']), 'invalid_review_scope')
    observed = {(r['asset_id'], r['placement_id']): r['placement_sha256'] for r in report['placements']}
    dependencies = {(a['asset_id'], d['id']) for a in assets for d in a['datasets']}
    _need(expected == observed and len(expected) == len(report['placements'])
          and dependencies <= {(r['asset_id'], r['dataset_id']) for r in report['dependencies']},
          'incomplete_review')
    held = bool(current['coverage'] != 'complete' or report['blockers'] or report['proposals']
                or not report['mappings'] or semantic is None or target is None)
    return dict(status='resolve_gaps' if held else 'review_candidates', coordinator=current['coordinator'],
                destination=current['destination'], selected=len(selected), wave_sha256=expected_wave_sha256,
                report_sha256=expected_report_sha256, native_validation='not_run',
                **{k: len(report[k]) for k in ('placements', 'dependencies', 'mappings', 'proposals', 'blockers')},
                **OFFLINE)


def _private(path):
    path = Path(path).absolute()
    _need('..' not in path.parts, 'private_folder_required')
    if os.name == 'nt':
        _local('windows_files').check_private_project(path.parent)
    else:
        parent = path.parent.lstat()
        _need(stat.S_ISDIR(parent.st_mode) and parent.st_uid == os.getuid() and not parent.st_mode & 0o077,
              'private_folder_required')
    return path


def retain(path, value):
    """Write a private checkpoint once. The coordinator stores the returned digest separately."""
    raw = _bytes(value)
    register._new_private_file(_private(path), raw)
    return hashlib.sha256(raw).hexdigest()


def reopen(path, expected_sha256):
    path = _private(path)
    raw = register.P.read_bytes(path)
    _need(hashlib.sha256(raw).hexdigest() == expected_sha256, 'changed_checkpoint')
    try:
        value = json.loads(raw.decode('utf-8'))
    except (ValueError, RecursionError):
        raise ValueError('databricks_aibi.invalid_checkpoint') from None
    _need(digest(value) == expected_sha256, 'changed_checkpoint')
    return value

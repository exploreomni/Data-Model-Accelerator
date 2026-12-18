"""Private, read-only Lightdash handoff. No tenant client, import jobs or publication.

Only the active migration coordinator supplies context and receipt pins. A digest
checks continuity, it is never evidence of a human decision or a grant of access.
"""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent


def _sibling(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


register = _sibling('migration_register')
evidence = _sibling('lightdash_evidence')
require = register.require


def _bytes(value):
    # Check every input, including local checkpoints saved before the DMA adapter runs.
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
    require(len(raw) <= register.P.LIMIT, 'lightdash.split_oversized_scope')
    stack = [value]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            require(all(type(key) is str and re.sub('[^a-z]', '', key.lower()) not in {
                'authorization', 'apikey', 'clientsecret', 'password', 'accesstoken', 'refreshtoken', 'token',
                'cookie', 'setcookie', 'privatekey', 'credentials', 'lightdashapikey', 'omniapitoken',
                'personalaccesstoken'} for key in node), 'lightdash.credential_material')
            stack.extend(node.values())
        elif isinstance(node, (list, tuple)):
            stack.extend(node)
    return raw


def digest(value):
    return hashlib.sha256(_bytes(value)).hexdigest()


def _text(value):
    return type(value) is str and 0 < len(value) <= 512 and value.isprintable() and value.strip() == value


def _pin(value):
    return type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None


def _active(context):
    require(type(context) is dict and set(context) == {
        'mode', 'method', 'source_platform', 'engagement_id', 'coordinator', 'destination',
        'instance', 'project_id', 'model_id'} and context['mode'] == 'migration'
        and context['method'] == 'accelerator' and context['source_platform'] == 'lightdash'
        and context['coordinator'] in ('oaa', 'dma') and context['destination'] in ('app', 'dashboard', 'multiple')
        and all(map(_text, context.values())), 'lightdash.active_migration_required')


def _context(context, inventory):
    _active(context)
    register.validate_inventory(inventory)
    require(inventory.get('schema') == 'lightdash-inventory.v1' and inventory['platform'] == 'lightdash'
            and inventory['instance'] == context['instance'] and inventory.get('project_id') == context['project_id']
            and _text(inventory.get('revision')) and _pin(inventory.get('source_sha256'))
            and inventory.get('access') in ('approved_export', 'read_only_listing')
            and type(inventory.get('issues')) is list and all(map(_text, inventory['issues']))
            and inventory['coverage'] in ('complete', 'partial')
            and all(row['asset_type'] in ('dashboard', 'chart') and _text(row['asset_id'])
                    for row in inventory['assets']), 'lightdash.inventory_mismatch')


def confirm_one(context, inventory, asset_type, asset_id, confirmation_ref):
    """Use only for a single report explicitly confirmed in chat, independent of a tracker."""
    _context(context, inventory)
    require(_text(confirmation_ref) and any(a['asset_type'] == asset_type and a['asset_id'] == asset_id
                                          for a in inventory['assets']), 'lightdash.confirm_one_typed_asset')
    return dict(schema='lightdash-single.v1', decision='Migrate', asset_type=asset_type, asset_id=asset_id,
                engagement_id=context['engagement_id'], inventory_sha256=digest(inventory),
                confirmation_ref=confirmation_ref)


def _selection(context, inventory, receipt, tracker, config):
    require(type(receipt) is dict, 'lightdash.confirmed_scope_required')
    if tracker is None:
        require(config is None and receipt.get('schema') == 'lightdash-single.v1'
                and digest(receipt) == digest(confirm_one(context, inventory, receipt.get('asset_type'),
                    receipt.get('asset_id'), receipt.get('confirmation_ref'))), 'lightdash.single_confirmation_required')
        return [dict(asset_type=receipt['asset_type'], asset_id=receipt['asset_id'], priority=1)]
    # Recompute from the original workbook, column mapping and owner reference.
    # No second decision, hand-entered list of IDs or re-ranking on the receiving side.
    require(receipt.get('schema') == 'migration-confirmed-wave.v1'
            and digest(receipt) == digest(register.confirm(inventory, tracker, config, receipt.get('preview_sha256'),
                                                          receipt.get('confirmation_ref'))), 'lightdash.changed_confirmation')
    return deepcopy(receipt['assets'])


def wave(context, inventory, semantic, target, receipt, *, tracker=None, config=None):
    """Freeze the selected scope, actual source definitions and read-only target snapshot together."""
    _context(context, inventory)
    require(type(semantic) is dict and semantic.get('schema') == 'lightdash-semantic.v1'
            and all(semantic.get(k) == inventory[k] for k in ('instance', 'project_id', 'revision')),
            'lightdash.stale_semantic_capture')
    require(type(target) is dict and target.get('schema') == 'omni-model-snapshot.v1'
            and target.get('model_id') == context['model_id'], 'lightdash.different_model')
    selected = _selection(context, inventory, receipt, tracker, config)
    require(0 < len(selected) <= 512, 'lightdash.split_wave')
    return dict(schema='lightdash-wave.v1', **context, selected=selected, source_revision=inventory['revision'],
                coverage=inventory['coverage'], issues=deepcopy(inventory['issues']),
                source_sha256=inventory['source_sha256'], inventory_sha256=digest(inventory),
                semantic_sha256=digest(semantic), target_sha256=digest(target), receipt_sha256=digest(receipt),
                target_write_authority=False, migration_accepted=False)


def review(expected_wave_sha256, context, inventory, semantic, target, receipt, *, tracker=None, config=None):
    """DMA only. Revalidate the retained inputs and propose changes without touching a model."""
    current = wave(context, inventory, semantic, target, receipt, tracker=tracker, config=config)
    require(digest(current) == expected_wave_sha256, 'lightdash.changed_wave')
    require(HERE.parent.name == 'data-model-accelerator', 'lightdash.send_to_dma')
    return _sibling('lightdash_model').plan(inventory, current, semantic, target)


def resume(report, expected_report_sha256, expected_wave_sha256, context, inventory, semantic, target, receipt,
           *, tracker=None, config=None):
    """Both starts verify the returned evidence against *independently retained* pins."""
    current = wave(context, inventory, semantic, target, receipt, tracker=tracker, config=config)
    require(type(report) is dict and report.get('schema') == 'lightdash-model-plan.v1'
            and digest(report) == expected_report_sha256
            and digest(current) == expected_wave_sha256 == report.get('wave_sha256')
            and all(report.get(k) == current[k] for k in
                    ('inventory_sha256', 'source_sha256', 'semantic_sha256', 'target_sha256'))
            and all(report.get(k) is False for k in ('target_write_authority', 'execution_performed', 'migration_accepted'))
            and all(type(report.get(k)) is list for k in ('mappings', 'proposals', 'blockers')),
            'lightdash.stale_or_unsafe_model_return')
    held = (current['coverage'] != 'complete' or current['issues'] or report['blockers'] or report['proposals']
            or not report['mappings'] or not _pin(target.get('revision_sha256')) or not _text(target.get('revision'))
            or report.get('model_revision') != target['revision']
            or any(m.get('status') != 'reuse' for m in report['mappings']))
    # Older DMA reports could claim reuse despite a failed or unexecuted role check.
    level = None if held else evidence.recheck(report, current, semantic, target)
    return dict(status='review_reuse_evidence' if level else 'resolve_model_gaps',
                comparison_evidence=level or 'unverified',
                coordinator=current['coordinator'], destination=current['destination'],
                wave_sha256=expected_wave_sha256, report_sha256=expected_report_sha256,
                selected=len(current['selected']), mappings=len(report['mappings']),
                blockers=len(report['blockers']) + int(not held and not level), proposals=len(report['proposals']),
                needs_scope_confirmation=False, target_write_authority=False,
                migration_accepted=False, native_validation='not_run')


def retain(path, value):
    """Store a private local checkpoint once, including on Windows. Never overwrite a prior run."""
    raw = _bytes(value)
    register._new_private_file(path, raw)
    return hashlib.sha256(raw).hexdigest()


def reopen(path, expected_sha256):
    value = register.P.load_json(path)
    require(digest(value) == expected_sha256, 'lightdash.changed_checkpoint')
    return value


def review_actions(context, host):
    """Mount only on an authenticated, Lightdash-specific migration session."""
    if not callable(getattr(host, 'read_lightdash_review', None)):
        return {}
    try:
        _active(context)
    except ValueError:
        return {}
    active = deepcopy(context)
    flow = _sibling('lightdash_review')
    return {'lightdash_review_status': lambda: flow.review_status(host, active),
            'lightdash_resume_review': lambda: flow.resume_review(host, active),
            'lightdash_review_proposal': lambda: flow.review_proposal(host, active)}

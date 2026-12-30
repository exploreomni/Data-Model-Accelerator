"""Compare private AI/BI build snapshots. This module grants no write authority.

The trusted host supplies the accepted Phase 3 evidence, binds the selected
asset and preflight digest to the private approval, and reads each snapshot
independently. It must verify the saved candidate and the latest written digest
before any separately approved restore. No deletion or publication is offered.
"""
import importlib.util
from pathlib import Path


_spec = importlib.util.spec_from_file_location('databricks_aibi_review',
                                              Path(__file__).with_name('databricks_aibi_review.py'))
review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(review)
digest, need = review.digest, review.need
text, pin = review.pilot._text, review.pilot._pin
SCHEMA = 'databricks-aibi-private-target.v1'
_BINDING = {'asset_id', 'asset_type', 'destination', 'folder_id', 'owner_id', 'document_id'}
_DOC = _BINDING | {'revision', 'structure_sha256', 'items'}
_ITEM = {'target_id', 'content_sha256', 'placement_sha256'}
_STATE = {'revision', 'document_id', 'workbook_model_id', 'content_sha256', 'absence_sha256', 'drift_sha256'}


def drift(doc):
    """Pin structure and item coverage separately from the saved content bytes."""
    need(type(doc) is dict and pin(doc.get('structure_sha256')) and type(doc.get('items')) is list
         and doc['items'], 'private_content_required')
    items = doc['items']
    need(all(type(item) is dict and item.keys() == _ITEM and text(item['target_id'])
             and pin(item['content_sha256']) and pin(item['placement_sha256']) for item in items)
         and len({i['target_id'] for i in items}) == len(items), 'private_item_coverage_required')
    return digest(dict(structure_sha256=doc['structure_sha256'], items=sorted(items, key=lambda i: i['target_id'])))


def _documents(snapshot, name, selected, wave_pin):
    need(snapshot.keys() == {'schema', 'wave_sha256', 'account_id', 'origin', 'coverage', 'documents'}
         and snapshot['schema'] == 'databricks-aibi-' + name + '.v1'
         and snapshot['wave_sha256'] == wave_pin and snapshot['coverage'] == 'complete'
         and type(snapshot['documents']) is list and len(snapshot['documents']) <= len(selected),
         'private_coverage_required')
    docs = {}
    for row in snapshot['documents']:
        need(type(row) is dict and _BINDING <= row.keys() and row['asset_type'] == 'dashboard'
             and row['asset_id'] in selected and row['asset_id'] not in docs, 'ambiguous_private_source')
        docs[row['asset_id']] = row
    need(name != 'live' or docs.keys() == selected, 'incomplete_private_target')
    return docs


def _approved(current, surface, asset):
    wave, recap, bindings = review.evidence(current)
    need(recap['status'] == 'review_candidates' and wave['coverage'] == 'complete'
         and surface in ('dashboard', 'app') and text(asset)
         and (current.get('destinations') or {}).get(asset, wave['destination']) == surface,
         'confirm_private_target')
    selected = {row['asset_id'] for row in wave['selected']}
    need(asset in selected, 'private_source_changed')
    live = _documents(current['live'], 'live', selected, bindings['wave_sha256'])
    ledger = _documents(current['publication'], 'publication', selected, bindings['wave_sha256'])
    doc, saved = live[asset], ledger.get(asset)
    model = current['inputs'][3]
    need(doc['destination'] == surface and text(doc['owner_id']) and text(doc['folder_id'])
         and 'draft_id' in doc and doc['draft_id'] is None and text(model['model_id'])
         and text(model['revision']) and pin(model['revision_sha256']), 'private_binding_changed')
    base = dict(schema=SCHEMA, wave_sha256=bindings['wave_sha256'], account_id=bindings['account_id'],
                origin=bindings['origin'], asset_id=asset, destination=surface, owner_id=doc['owner_id'],
                folder_id=doc['folder_id'], private=True, draft_id=None, model_id=model['model_id'],
                model_revision=model['revision'], model_revision_sha256=model['revision_sha256'])
    others = {r['document_id'] for group in (live, ledger) for key, r in group.items() if key != asset}
    if doc['document_id'] is None:
        need(saved is None and doc.keys() == _BINDING | {'draft_id', 'absence_sha256'}
             and pin(doc['absence_sha256']) and all(r.get('absence_sha256') != doc['absence_sha256']
             for key, r in live.items() if key != asset), 'fresh_private_absence_required')
    else:
        need(doc.keys() == _DOC | {'draft_id'} and text(doc['document_id']) and doc['document_id'] not in others
             and text(doc['revision']) and type(saved) is dict and saved.keys() == _DOC
             and all(doc[k] == saved[k] for k in _DOC - {'items'}) and type(saved['items']) is list
             and all(type(item) is dict and item.keys() == _ITEM | {'origin'} and item['origin'] == 'generated'
                     for item in saved['items']), 'preserve_existing_target')
        managed = [{k: item[k] for k in _ITEM} for item in saved['items']]
        need(drift(doc) == drift(dict(saved, items=managed)), 'preserve_existing_target')
    return base, doc, others


def _before(current, surface, metadata):
    need(type(metadata) is dict, 'private_snapshot_required')
    try:
        base, doc, others = _approved(current, surface, metadata.get('asset_id'))
    except (KeyError, IndexError, TypeError, AttributeError, OSError, RecursionError, OverflowError):
        raise ValueError('databricks_aibi.private_evidence_required') from None
    if doc['document_id'] is None:
        expected = dict(base, document_id=None, revision=None, workbook_model_id=None, content_sha256=None, drift_sha256=None,
                        absence_sha256=doc['absence_sha256'])
    else:
        need(text(metadata.get('workbook_model_id')), 'workbook_model_required')
        # The signed-in host fingerprints the same full payload as the candidate
        # and separately verifies the approved structure and managed item list.
        need(pin(metadata.get('content_sha256')) and metadata['content_sha256'] != drift(doc),
             'private_payload_required')
        expected = dict(base, document_id=doc['document_id'], revision=doc['revision'],
                        workbook_model_id=metadata['workbook_model_id'], drift_sha256=drift(doc),
                        content_sha256=metadata['content_sha256'],
                        absence_sha256=None)
    need(metadata.keys() == expected.keys() and digest(metadata) == digest(expected), 'private_target_changed')
    return others


def prior(current, surface, metadata):
    """Pin the host's fresh private observation, including the current workbook identity."""
    _before(current, surface, metadata)
    return digest(metadata)


def written(current, surface, before, after, candidate_sha256):
    """Require a fresh revision of precisely the approved candidate in its private scope."""
    others = _before(current, surface, before)
    need(type(after) is dict and after.keys() == before.keys() and pin(candidate_sha256)
         and after['content_sha256'] == candidate_sha256 and after['absence_sha256'] is None
         and pin(after['drift_sha256']) and after['drift_sha256'] != candidate_sha256
         and text(after['document_id']) and after['document_id'] not in others
         and text(after['workbook_model_id']) and text(after['revision'])
         and after['revision'] != before['revision'], 'private_candidate_unverified')
    changed = {'revision', 'content_sha256', 'drift_sha256'} if before['document_id'] is not None else _STATE
    expected = dict(before, **{k: after[k] for k in changed})
    need(digest(after) == digest(expected), 'private_binding_changed')
    return digest(after)


def restored(current, surface, before, after, live):
    """Verify the prior managed content at a new revision. A new document stays private."""
    need(type(after) is dict, 'private_snapshot_required')
    written(current, surface, before, after, after.get('content_sha256'))
    need(before['document_id'] is not None, 'retain_private_candidate')
    need(type(live) is dict and text(live.get('revision'))
         and live['revision'] not in (before['revision'], after['revision'])
         and digest(live) == digest(dict(before, revision=live['revision'])), 'private_restore_unverified')
    return digest(live)

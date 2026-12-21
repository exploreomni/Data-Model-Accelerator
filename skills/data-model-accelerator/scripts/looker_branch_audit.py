"""GV-2. Pure, private reconciliation for one Looker migration model.

Observations are not commands. Only a trusted, external receipt verifier can
attest a branch belongs to a wave. Never infer ownership or state from a name.
"""
from datetime import datetime, timedelta, timezone

from omni_wave_receipt import checked_target, digest, hashed, ident, need


def _timestamp(value):
    if type(value) is str:
        try:
            stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if stamp.tzinfo is not None:
                return stamp.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            pass
    return None


def _observation(item, target, connection_id):
    need(type(item) is dict and item.get('modelKind') == 'BRANCH'
         and item.get('baseModelId') == target['model_id'] and item.get('connectionId') == connection_id
         and item.get('deletedAt') is None and type(item.get('name')) is str and item['name'].strip(),
         'invalid_branch_inventory')
    checked_target(dict(target, branch_id=item.get('id')))
    row = {k: item.get(k) for k in ('id', 'name', 'createdAt', 'updatedAt', 'orgBranchId', 'baseModelId')}
    creator = item.get('createdById', item.get('createdBy'))
    if type(creator) is dict:
        creator = creator.get('id')
    return dict(row, instance_url=target['instance_url'], connection_id=connection_id,
                creator_id=creator if ident(creator) else None)


def _reconcile(row, verifier):
    try:
        proof = verifier(dict(row)) if verifier is not None else None
    except Exception:
        raise ValueError('wave.invalid_branch_proof') from None
    if proof is None:
        return dict(row, merged=False, merge_known=False, drafts_clear=False)
    need(type(proof) is dict and proof.get('row_sha256') == digest(row)
         and ident(proof.get('owner_wave_id')) and hashed(proof.get('creation_evidence_sha256'))
         and (proof.get('merged') is None or type(proof['merged']) is bool)
         and (proof.get('merged') is not True or hashed(proof.get('merge_evidence_sha256'))),
         'invalid_branch_proof')
    creator = proof.get('creator_id') or row['creator_id']
    original = proof.get('created_name')
    drafts = proof.get('draft_count')
    need((creator is None or ident(creator)) and (row['creator_id'] is None or creator == row['creator_id'])
         and (original is None or (type(original) is str and original.strip()))
         and (drafts is None or (type(drafts) is int and drafts >= 0 and hashed(proof.get('draft_evidence_sha256'))))
         and (proof.get('drafts_clear') is not True or drafts in (None, 0)), 'invalid_branch_proof')
    # Legacy merged=False with merge_known=False means unknown. It can never
    # count as proof of a merge. An unverified draft absence never enables cleanup.
    return dict(row, owner_wave_id=proof['owner_wave_id'], creator_id=creator,
                creation_evidence_sha256=proof['creation_evidence_sha256'],
                renamed=None if original is None else original != row['name'],
                merge_known=proof.get('merged') is not None, merged=proof.get('merged') is True,
                merge_evidence_sha256=proof.get('merge_evidence_sha256'),
                draft_count=drafts, draft_evidence_sha256=proof.get('draft_evidence_sha256'),
                drafts_clear=drafts == 0 and proof.get('drafts_clear') is True)


def inventory(target, connection_id, branches, verifier):
    """Validate the complete activeBranches list from a single scoped model."""
    need(type(branches) is list, 'incomplete_branch_inventory')
    ids, names, rows = set(), set(), []
    for item in branches:
        row = _observation(item, target, connection_id)
        need(row['id'] not in ids and row['name'].casefold() not in names, 'ambiguous_branch_inventory')
        ids.add(row['id'])
        names.add(row['name'].casefold())
        rows.append(_reconcile(row, verifier))
    rows.sort(key=lambda row: row['id'])
    return {'target': dict(target, branch_id=None), 'branches': rows, 'complete': True, 'evidence_sha256': digest(rows)}


def audit(observed, mode, *, now=None):
    """Compute review flags only. The returned report grants no deletion rights."""
    now = datetime.now(timezone.utc) if now is None else now
    need(isinstance(now, datetime) and now.tzinfo is not None and mode in ('simulation', 'qualified_host'),
         'branch_audit_context')
    now = now.astimezone(timezone.utc)
    need(observed.get('complete') is True and observed.get('evidence_sha256') == digest(observed['branches']),
         'incomplete_branch_inventory')
    findings = []
    for row in observed['branches']:
        timestamp = _timestamp(row['updatedAt'])
        if timestamp and timestamp > now:
            timestamp = None
        owner = row.get('owner_wave_id')
        merged = row['merged'] if row['merge_known'] else None
        reasons = []
        if owner and merged:
            reasons.append('merged')
        if owner and timestamp and now - timestamp > timedelta(days=7):
            reasons.append('idle_over_7_days')
        holds = []
        if not owner:
            holds.append('unverified_ownership')
        if merged is not True:
            holds.append('merge_unknown' if merged is None else 'unmerged')
        if row.get('renamed') is not False:
            holds.append('renamed' if row.get('renamed') else 'original_name_unknown')
        if not row['drafts_clear']:
            holds.append('active_drafts' if row.get('draft_count') else 'draft_clearance_unknown')
        if not timestamp:
            holds.append('last_change_unknown')
        findings.append(dict(branch_id=row['id'], name=row['name'], creator_id=row['creator_id'],
                             last_change=timestamp.isoformat() if timestamp else None, owner_wave_id=owner,
                             merge_state='unknown' if merged is None else 'merged' if merged else 'unmerged',
                             draft_count=row.get('draft_count'), review_reasons=reasons, holds=holds,
                             evidence_sha256=digest(row)))
    return dict(kind='looker_branch_audit.v1', mode=mode, observed_at=now.isoformat(),
                target=observed['target'], evidence_sha256=observed['evidence_sha256'],
                branch_count=len(findings), migration_count=sum(bool(r['owner_wave_id']) for r in findings),
                review_count=sum(bool(r['review_reasons']) for r in findings),
                branches=findings, authorization_granted=False)

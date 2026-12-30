"""One separately approved Databricks AI/BI private change, with durable readback.

The signed-in host owns verified identities, review ledger, isolated transports
and the compare-and-set at the service boundary. No source-provided action,
query, endpoint, path, credential or CLI command is accepted here.
"""
from copy import deepcopy
import importlib.util
from pathlib import Path
import time


_spec = importlib.util.spec_from_file_location('databricks_aibi_validation',
                                              Path(__file__).with_name('databricks_aibi_validation.py'))
validation = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validation)
access = validation.access
readback = access.pilot._local('databricks_aibi_readback')
digest, pin, text = access.digest, access.pin, access.text
need, invoke = access.require, access.invoke
ACTIONS = ('build_status', 'build_private', 'resume_build', 'restore_private',
           'check_candidate', 'recheck_publication')
STEPS = dict(validation.STEPS,
             build_ready='Review the selected private change, its owner and the recovery plan before approving it.',
             rehearsal_ready='Only a synthetic rehearsal is available. No live write is available here.',
             pilot_required='Complete the independent comparison and discrepancy test for this workspace first.',
             candidate_required='Review the frozen candidate and its governed query bindings in the artifact project.',
             permission_required='Confirm the exact requested operation and account with the authorized owner.',
             change_pending='Have the signed-in owner reconcile the reserved operation and its readback before resuming.',
             already_matches='The approved content already matches the private snapshot. No write is needed.',
             no_change='No private change is recorded. Keep the existing assessment.',
             private_checked='Readback matches. Request independent data, access and visual checks for this candidate.',
             rehearsal_checked='Simulated readback matches. Live delivery remains unverified.',
             retained='Keep the new candidate private. There is no earlier version to restore.',
             restored='The approved earlier private content was verified. Keep the new revision on record.',
             rehearsal_restored='The simulated prior content was restored and verified.',
             publication_required='Confirm the independent publication record and current workbook before checking it.',
             build_pending='Check the private host and the saved project with the owner before continuing.')
PINS = ('baseline_sha256', 'scope_sha256', 'candidate_sha256', 'iteration_sha256',
        'bindings_sha256', 'artifacts_sha256', 'stages_sha256')


def _out(status, **data):
    return access.reply(status, STEPS, publication_authorized=False, schedule_authorized=False,
                        model_promotion_authorized=False, **data)


def _successful(record, mode, total, *, difference=False):
    """Only the host can prove provenance. Reject a summary, incomplete control or cross-mode record."""
    need(type(total) is int and total >= 4 and record['mode'] == mode and record['read_only'] is True
         and record['restored'] is True and type(record['checked']) is int and 0 < record['checked'] <= total
         and type(record['issues']) is int and type(record['queries']) is int and record['queries'] >= 0
         and all(pin(record[k]) for k in ('scope_sha256', 'run_sha256', 'evidence_sha256'))
         and (record['outcome'] == 'failed' and record['issues'] > 0 if difference else
              record['outcome'] == 'matched' and record['issues'] == 0 and record['checked'] == total),
         'pilot_required')


def _qualification(host, basis):
    need(callable(getattr(host, 'verify_databricks_aibi_pilot', None)), 'pilot_required')
    record = invoke(host.verify_databricks_aibi_pilot, basis)
    mode = basis['mode']
    need(record['scope_sha256'] == digest(basis) and record['current'] is True and record['revoked'] is False
         and pin(record['verification_sha256']) and pin(record['negative_control_sha256'])
         and type(record['expires_at']) is int and record['expires_at'] > time.time(), 'pilot_required')
    match, different = record['match'], record['difference']
    _successful(match, mode, record['cases'])
    _successful(different, mode, record['cases'], difference=True)
    need(match['scope_sha256'] == different['scope_sha256'] and match['run_sha256'] != different['run_sha256']
         and match['evidence_sha256'] != different['evidence_sha256'], 'pilot_required')
    # Reconstruct the actual Phase 4 evidence digest. A failed access or
    # rendering check does not demonstrate detection of a changed data row.
    proof = record.get('negative_control')
    need(type(proof) is dict and proof.keys() == {'revisions_sha256', 'captures', 'differences'}
         and pin(proof['revisions_sha256']) and type(proof['captures']) is list
         and len(proof['captures']) == 2 * different['checked'] and all(map(pin, proof['captures']))
         and len(set(proof['captures'])) == len(proof['captures'])
         and proof['differences'] == ['row_difference'] and different['issues'] == 1
         and different['evidence_sha256'] == digest([proof['revisions_sha256'], proof['captures'], proof['differences']])
         and record['negative_control_sha256'] == digest([digest(basis), digest(different), proof]),
         'pilot_required')
    return digest([basis, match, different, record['negative_control_sha256']])


class _Build:
    """Reconstruct identity and scope from the reviewed checkpoint, never from a suggested action."""
    def __init__(self, active, host):
        self.active, self.host = active, host
        snap, review_pin = validation._accepted(active, host)
        current = self.current = snap['evidence']
        context, inventory, _, model, _ = current['inputs']
        request = dict(checkpoint_sha256=snap['checkpoint_sha256'], decision_sha256=review_pin,
                       wave_sha256=current['wave_sha256'], proposal_sha256=snap['proposal_sha256'])
        selection = invoke(host.describe_databricks_aibi_build, request)
        mode, asset_id = self.mode, self.aid = selection['mode'], selection['asset_id']
        need(mode in ('connected', 'rehearsal') and text(selection['actor']) and pin(selection['choice_sha256']),
             'select_one')
        self.actor = selection['actor']
        doc, = [d for d in snap['proposal']['files']['drift']['documents'] if d['asset_id'] == asset_id]
        self.asset, = [a for a in inventory['assets'] if a['asset_id'] == asset_id]
        self.surface = doc['destination']
        need(self.surface in ('app', 'dashboard') and access._selected(context['instance'], asset_id)
             and self.asset['version'] == 'draft' and not self.asset['provisional'], 'select_one')
        self.before = selection['before']
        self.target(self.before, initial=True)
        self.operation = 'create_private' if doc['status'] == 'initial' else 'update_private'
        self.source = dict(instance=context['instance'], dashboard_id=asset_id, revision=self.asset['revision'],
                           normalized_sha256=self.asset['normalized_sha256'])
        self.basis = dict(mode=mode, engagement_id=context['engagement_id'], account_id=current['account_id'],
                          origin=current['origin'], instance=context['instance'], model_id=model['model_id'],
                          model_revision_sha256=model['revision_sha256'], destination=self.surface,
                          converter_sha256=snap['converter_sha256'])
        self.slot = dict(schema='databricks-aibi-private-build.v1', asset_id=asset_id, **self.basis,
                         wave_sha256=current['wave_sha256'], proposal_sha256=snap['proposal_sha256'])
        self.binding = dict(request, asset_id=asset_id, destination=self.surface, source_revision=self.asset['revision'],
                            source_sha256=self.asset['source_sha256'], instance=context['instance'],
                            asset_sha256=digest(self.asset))
        candidate = self.candidate = invoke(host.verify_databricks_aibi_candidate,
                                            dict(self.binding, mode=mode, before=self.before, release=False))
        need(candidate.get('schema') == 'databricks-aibi-candidate.v1' and text(candidate.get('project_id'))
             and all(candidate.get(k) == self.binding[k] for k in ('wave_sha256', 'proposal_sha256', 'asset_id',
                                                                   'source_revision', 'source_sha256', 'destination'))
             and all(pin(candidate.get(k)) for k in PINS) and candidate.get('qa_verified') is False
             and all(candidate.get(k) is False for k in access.pilot.OFFLINE), 'candidate_required')
        self.content = candidate['content_sha256']
        need(pin(self.content) and text(candidate.get('document_id')) and
             (self.before['document_id'] is None or candidate['document_id'] == self.before['document_id']),
             'candidate_required')
        need(pin(selection['rollback_sha256']) and (self.operation == 'create_private'
             or selection['rollback_sha256'] == self.before['content_sha256']), 'candidate_required')
        need(self.before['content_sha256'] != self.content, 'already_matches')
        self.scope = dict(self.slot, candidate=candidate, actor=self.actor, source=self.source,
                          before_sha256=digest(self.before), choice_sha256=selection['choice_sha256'],
                          rollback_sha256=selection['rollback_sha256'], decision_sha256=review_pin)
        self.key = dict(slot_sha256=digest(self.slot), change_sha256=digest(self.scope), mode=mode)

    def target(self, metadata, *, initial=False, restored_from=None):
        try:
            need(metadata['asset_id'] == self.aid, 'target_changed')
            if initial:
                return readback.prior(self.current, self.surface, metadata)
            if restored_from is not None:
                return readback.restored(self.current, self.surface, self.before, restored_from, metadata)
            need(metadata['document_id'] == self.candidate['document_id'], 'target_changed')
            return readback.written(self.current, self.surface, self.before, metadata, self.content)
        except (ValueError, KeyError, TypeError, IndexError):
            raise access.Hold('target_changed') from None

    def _grant(self, operation, prior):
        request = dict(self.key, operation=operation, expected_sha256=digest(prior), scope=self.scope)
        grant = invoke(self.host.authorize_databricks_aibi_change, request)
        need(grant['approved'] is True and grant['revoked'] is False and grant['actor'] == self.actor
             and grant['scope_sha256'] == digest(request) and type(grant['expires_at']) is int
             and grant['expires_at'] > time.time() and pin(grant['approval_sha256'])
             and grant['approval_sha256'] != self.scope['decision_sha256'], 'permission_required')
        if self.mode == 'connected':
            verified = invoke(self.host.verify_databricks_aibi_change_signatures,
                              dict(request=request, grant=grant, candidate_sha256=digest(self.candidate)))
            need(verified == {'verified_sha256': digest([request, grant, self.candidate])}, 'permission_required')
        return dict(self.key, operation=operation, approval_sha256=grant['approval_sha256'],
                    scope_sha256=grant['scope_sha256'], expires_at=grant['expires_at'])

    def _check(self, grant):
        need(grant['expires_at'] > time.time(), 'permission_required')
        proof = invoke(self.host.verify_databricks_aibi_change, grant)
        need(proof.get('current') is True and proof.get('revoked') is False and grant['expires_at'] > time.time(),
             'permission_required')

    def _live(self):
        self._check(self.reader)
        current = invoke(self.host.read_databricks_aibi_build_state, self.reader)
        self._check(self.reader)
        need(digest(current['source']) == digest(self.source), 'source_changed')
        return current['target']

    def ledger(self, operation):
        event = invoke(self.host.read_databricks_aibi_change, dict(self.key, operation=operation))
        if event == {'state': 'absent'}:
            return None
        need(event['state'] in ('applied', 'verified') and event['operation'] == operation
             and all(event[k] == v for k, v in self.key.items())
             and pin(event['reservation_sha256']) and pin(event['transport_sha256'])
             and pin(event['approval_sha256']) and pin(event['after_sha256']), 'change_pending')
        return event

    def _perform(self, operation, prior, original=None):
        qualification = _qualification(self.host, self.basis)
        grant = self._grant(operation, prior)
        need(grant['approval_sha256'] != self.reader['approval_sha256']
             and (not original or original['approval_sha256'] != grant['approval_sha256']), 'permission_required')
        need(_Build(self.active, self.host).scope == self.scope
             and _qualification(self.host, self.basis) == qualification, 'candidate_required')
        need(digest(self._live()) == digest(prior), 'target_changed')
        self._check(grant)
        # Never substitute the live method during a rehearsal, even if it is installed.
        method = (self.host.rehearse_databricks_aibi_private if self.mode == 'rehearsal'
                  else self.host.perform_databricks_aibi_private)
        need(callable(method) and callable(getattr(self.host, 'confirm_databricks_aibi_change', None)),
             'reader_required')
        command = dict(grant, pilot_sha256=qualification, expected_sha256=digest(prior),
                       content_sha256=self.content if not original else self.before['content_sha256'],
                       rollback_sha256=self.scope['rollback_sha256'], candidate_scope_sha256=self.candidate['scope_sha256'])
        # The host consumes this exact approval once, then conditionally applies
        # the frozen bytes against the approved revision or verified absence.
        try:
            lock = invoke(self.host.reserve_databricks_aibi_change, command)
            need(lock['state'] == 'reserved' and pin(lock['reservation_sha256']), 'change_pending')
            self._check(grant)
            need(digest(self._live()) == digest(prior), 'target_changed')
            need(_Build(self.active, self.host).scope == self.scope
                 and _qualification(self.host, self.basis) == qualification, 'candidate_required')
            self._check(grant)
            result = invoke(method, dict(command, reservation_sha256=lock['reservation_sha256']))
            event = self.ledger(operation)
            need(event and event['approval_sha256'] == grant['approval_sha256']
                 and event['reservation_sha256'] == lock['reservation_sha256']
                 and event['transport_sha256'] == result['transport_sha256'], 'change_pending')
            return event
        except (Exception, KeyboardInterrupt):
            raise access.Hold('change_pending') from None

    def _verify(self, event, prior):
        after = self._live()
        observed = self.target(after, restored_from=prior if event['operation'] == 'restore_private' else None)
        need(observed == event['after_sha256'], 'target_changed')
        if event['state'] == 'applied':
            try:
                confirmed = invoke(self.host.confirm_databricks_aibi_change,
                                   dict(self.key, operation=event['operation'], event_sha256=digest(event),
                                        observed_sha256=observed))
                need(confirmed == {'state': 'verified'} and self.ledger(event['operation']) == dict(event, state='verified'),
                     'change_pending')
            except (Exception, KeyboardInterrupt):
                raise access.Hold('change_pending') from None
        return after

    def execute(self, action):
        if action == 'build_status':
            _qualification(self.host, self.basis)
            return _out('rehearsal_ready' if self.mode == 'rehearsal' else 'build_ready',
                        destination=self.surface, operation=self.operation)
        event = self.ledger(self.operation)
        if not event and action != 'build_private':
            return _out('no_change')
        if not event:
            _qualification(self.host, self.basis)
        self.reader = self._grant('read_state', self.before)
        recovery = bool(event)
        if not event:
            need(self.ledger('restore_private') is None, 'change_pending')
            event = self._perform(self.operation, self.before)
        restored = self.ledger('restore_private')
        if restored:
            prior = restored['prior']
            need(event['state'] == 'verified' and self.target(prior) == event['after_sha256']
                 and restored['approval_sha256'] != event['approval_sha256'], 'change_pending')
            self._verify(restored, prior)
            return _out('rehearsal_restored' if self.mode == 'rehearsal' else 'restored')
        after = self._verify(event, self.before)
        if action == 'restore_private':
            if self.operation == 'create_private':
                return _out('retained')
            restored = self._perform('restore_private', after, event)
            need(restored['prior'] == after, 'change_pending')
            self._verify(restored, after)
            return _out('rehearsal_restored' if self.mode == 'rehearsal' else 'restored')
        return _out('rehearsal_checked' if self.mode == 'rehearsal' else 'private_checked',
                    recovered=recovery, destination=self.surface, receipt_sha256=digest(dict(event, state='verified')))

    def check(self, published):
        """Rebind the read-only matrix to the exact applied version and independent QA assignment."""
        def resolved(published=published):
            current = _Build(self.active, self.host)
            need(current.key == self.key, 'candidate_required')
            event = current.ledger(self.operation)
            need(event and event['state'] == 'verified' and not current.ledger('restore_private'), 'change_pending')
            request = dict(self.key, receipt_sha256=digest(event), published=published)
            result = invoke(self.host.inspect_databricks_aibi_candidate_qa, request)
            need(result['current'] is True and result['revoked'] is False and pin(result['assignment_sha256'])
                 and text(result['reviewer']) and result['reviewer'] != self.actor
                 and type(result['expires_at']) is int and result['expires_at'] > time.time(), 'review_required')
            private = result['private']
            need(self.target(private) == event['after_sha256'], 'target_changed')
            target = private
            if published:
                # An independent, already completed publication can only be inspected here.
                prior_plan = validation._Plan(self.active, self.host, candidate=lambda: resolved(False))
                matched = prior_plan.recover()
                need(type(matched) is dict and matched['outcome'] == 'matched', 'publication_required')
                final = invoke(self.host.verify_databricks_aibi_candidate,
                               dict(self.binding, mode=self.mode, before=self.before, release=True))
                need(digest(final) == digest(dict(self.candidate, qa_verified=True)), 'publication_required')
                pub = result['publication']
                target = pub['target']
                need(pub['change_sha256'] == self.key['change_sha256'] and pub['private_sha256'] == digest(private)
                     and pin(pub['approval_sha256']) and pub['approval_sha256'] != event['approval_sha256']
                     and pin(pub['publication_sha256']) and pub['candidate_qa_sha256'] == digest(matched)
                     and text(target['workbook_model_id']) and text(target['revision'])
                     and target['revision'] != private['revision'] and type(target['private']) is bool
                     and target == dict(private, revision=target['revision'], private=target['private'],
                                        workbook_model_id=target['workbook_model_id']), 'publication_required')
            return dict(request, asset_id=self.aid, target=target, evidence_sha256=digest(result))

        result = validation._run(self.active, self.host, 'validate_private', candidate=resolved)
        return dict(result, publication_authorized=False, model_promotion_authorized=False, schedule_authorized=False)


def _run(active, host, action):
    try:
        build = _Build(active, host)
        if action in ('check_candidate', 'recheck_publication'):
            return build.check(action == 'recheck_publication')
        return build.execute(action)
    except access.Hold as error:
        return _out(str(error))
    except KeyboardInterrupt:
        return _out('cancelled')
    except Exception:
        return _out('build_pending')


def actions(context, host):
    """Expose fixed, zero-argument operations only to the verified AI/BI coordinator."""
    if not validation.review.actions(context, host):
        return {}
    active = deepcopy(context)

    def bind(name):
        return lambda: _run(active, host, name)

    return {'databricks_aibi_' + name: bind(name) for name in ACTIONS}

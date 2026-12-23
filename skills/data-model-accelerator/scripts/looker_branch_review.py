"""Lead review of migration branches on one saved Looker dashboard project.

Only the authenticated host supplies the vault, receipt verifier and lock.
Chat receives counts and opaque references. Only cleanup() can request DELETE.
"""
from copy import deepcopy
import re
import secrets
import time

import api_setup
import looker_branch_audit as branches
import migration_routing
from looker_branch_check import _answer, _current, _require_session, _SessionExpired
from looker_wave_client import LookerWaveClient, _safe_name
from omni_wave_receipt import digest, ident, need


def _group(row):
    if not row['owner_wave_id']:
        if re.match(r'^(?:looker[-_]wave|oaa[-_]batch)[-_]?\d', row['name'], re.I):
            return 'unverified'
        return 'unrelated'
    if not row['creator_id']:
        row['holds'].append('creator_unknown')
    try:
        _safe_name(row['name'])
    except ValueError:
        row['holds'].append('unsafe_name')
    if row['holds'] and row['holds'] != ['unmerged']:
        return 'unverified'
    if row['merge_state'] == 'merged':
        return 'merged'
    return 'idle' if 'idle_over_7_days' in row['review_reasons'] else 'active'


class GuidedBranchReview:
    """One conversation. Reports and cleanup attempts outlive the conversation."""
    def __init__(self, vault, *, transport=None):
        self.vault, self.transport = vault, transport
        self.pending = self.report = None

    def _save(self, kind, key, value):
        self.vault.record(kind, key, deepcopy(value))
        need(self.vault.read(kind, key) == value, 'journal_unconfirmed')

    def _project(self):
        project = deepcopy(self.vault.read('project', 'active'))
        need(project['confirmed'] is True and project['intent'] == 'migration'
             and project['prepare_only'] is False and project['omni_route'] == 'api'
             and project['mode'] == ('simulation' if self.transport is not None else 'qualified_host')
             and all(ident(project[k]) for k in ('engagement_id', 'lead_ref', 'principal_id', 'credential_revision',
                                                'connection_id', 'environment_connection_id')), 'saved_project')
        route, target = project['migration_route'], project['target']
        migration_routing.validate(route)
        need((route['method'], route['source_platform'], route['destination']) == ('accelerator', 'looker', 'dashboard')
             and route['coordinator_id'] == project['engagement_id'] and route['model_id'] == target['model_id']
             and route['target_origin'] == target['instance_url'], 'saved_route_changed')
        _require_session(project)
        api_setup.public_profile_reference('omni', project['api_profile'], target['instance_url'])
        return project

    @staticmethod
    def _scope(project):
        return dict(permission='branch_inventory', project_sha256=digest(project),
                    target=dict(project['target'], branch_id=None),
                    **{k: project[k] for k in ('engagement_id', 'mode', 'principal_id', 'api_profile',
                                              'connection_id', 'credential_revision', 'lead_ref')})

    def _grant(self, scope):
        key = digest(scope)
        grant = self.vault.read('approval', key)
        if (_current(grant) and grant.get('scope_sha256') == key and grant.get('decision') == 'approved'
                and grant.get('reviewer_ref') == scope['lead_ref'] and ident(grant.get('reference'))):
            return grant['reference']
        return None

    def _client(self, project, *, cleanup=None):
        scope = self._scope(project)
        model = scope['target']['model_id']
        routes = {'/api/v1/whoami': digest(dict(modelId=model)),
                  '/api/v1/models': digest(dict(modelId=model, include='activeBranches'))}

        def proof(row):
            value = self.vault.branch_proof(deepcopy(row))
            if not _current(value) or value.get('engagement_id') != project['engagement_id']:
                return None
            if value.get('merged') is True and value.get('merged_updated_at') != row['updatedAt']:
                return dict(value, merged=None)
            return value

        def authorize(operation, binding):
            need(project == self._project(), 'project_changed')
            grant = self._grant(scope)
            need(grant, 'review_expired')
            if operation == 'read':
                need(binding['method'] == 'GET' and routes.get(binding['path']) == binding['params_sha256'],
                     'inventory_only')
            else:
                need(cleanup and operation == 'delete_merged_branch', 'read_only')
                ticket, command, attempt = cleanup
                grant = self._grant(ticket)
                need(grant and binding['method'] == 'DELETE'
                     and binding['context_sha256'] == digest(command)
                     and binding['path'] == '/api/v1/models/' + model + '/branch/' + ticket['name']
                     and digest(self.vault.read('branch_attempt', ticket['key'])) == ticket['prior_sha256']
                     and attempt['approval'] == grant and _current(ticket), 'cleanup_changed')
                # Record only after the client's last readback, immediately before dispatch.
                self._save('branch_attempt', ticket['key'], attempt)
            return dict(operation=operation, binding_sha256=digest(binding),
                        reference=grant, lead_ref=scope['lead_ref'])

        return LookerWaveClient(scope['target']['instance_url'], model, api_profile=project['api_profile'],
                                authorize=authorize, principal_id=project['principal_id'],
                                connection_id=project['connection_id'], transport=self.transport,
                                environment_connection_id=project['environment_connection_id'], branch_proof=proof)

    @staticmethod
    def _model_key(scope):
        return digest([scope['mode'], scope['target']])

    def _audit(self, project):
        observed = self._client(project).active_branch_inventory()
        report = branches.audit(observed, project['mode'])
        scope = self._scope(project)
        counts = dict(merged=0, idle=0, active=0, unverified=0, unrelated=0)
        nonce, now = secrets.token_hex(16), int(time.time())
        report.update(scope=scope, issued_at=now, expires_at=min(now + 900, project['expires_at']),
                      inventory_sha256=digest(observed), nonce=nonce)
        eligible = []
        for row in report['branches']:
            group = row['group'] = _group(row)
            counts[group] += 1
            ref = row['reference'] = digest([nonce, row['branch_id']])[:16]
            row['key'] = digest([self._model_key(scope), row['branch_id']])
            prior = self.vault.read('branch_attempt', row['key'])
            row['prior_sha256'] = digest(prior)
            if prior is not None and prior.get('status') != 'held':
                row['holds'].append('previous_attempt')
            if group == 'merged' and not row['holds'] and project['migration_route']['allow_model_changes']:
                eligible.append(ref)
        need(len({r['reference'] for r in report['branches']}) == len(report['branches']), 'reference_collision')
        self.report = digest(report)
        self._save('branch_report', self.report, report)
        message = (f"Reviewed {report['branch_count']} branches. {counts['merged']} merged, "
                   f"{counts['idle']} idle over seven days, {counts['active']} active, "
                   f"{counts['unverified']} unverified and {counts['unrelated']} unrelated. ")
        message += (f"The lead can review or hold {len(eligible)} individually." if eligible
                    else "No branches are eligible for cleanup.")
        return _answer('review_branches', message, mode=report['mode'],
                       total=report['branch_count'], verified_migrations=report['migration_count'],
                       groups=counts, eligible=eligible, report_ref=self.report[:16])

    def _ticket(self, scope, ref, *, reconcile=False):
        need(type(ref) is str and re.fullmatch('[0-9a-f]{16}', ref), 'one_reference')
        ticket = self.vault.read('branch_ticket', ref)
        # A renewed login can reconcile a pending attempt on the same account.
        # Only the original session may dispatch the separately approved action.
        identity = {k: v for k, v in scope.items() if k != 'project_sha256'}
        need(ticket['reference'] == ref and ticket['identity_sha256'] == digest(identity)
             and (reconcile or ticket['inventory_scope'] == digest(scope)), 'ticket_changed')
        return ticket

    def _review(self, project, ref, hold):
        scope = self._scope(project)
        report = self.vault.read('branch_report', self.report)
        need(_current(report) and report['scope'] == scope and digest(report) == self.report
             and project['migration_route']['allow_model_changes'] is True, 'review_again')
        row = next(r for r in report['branches'] if r['reference'] == ref)
        need(row['group'] == 'merged' and not row['holds'], 'branch_held')
        ticket = dict(permission='delete_merged_branch', inventory_scope=digest(scope), report_sha256=self.report,
                      identity_sha256=digest({k: v for k, v in scope.items() if k != 'project_sha256'}),
                      prior_sha256=row['prior_sha256'],
                      target=scope['target'], lead_ref=scope['lead_ref'], engagement_id=scope['engagement_id'],
                      mode=scope['mode'], inventory_sha256=report['inventory_sha256'],
                      issued_at=report['issued_at'], expires_at=report['expires_at'],
                      **{k: row[k] for k in ('key','branch_id','name','reference','last_change','evidence_sha256')})
        with self.vault.cleanup_lock(self._model_key(scope)):
            previous = self.vault.read('branch_attempt', row['key'])
            need(digest(previous) == row['prior_sha256']
                 and (previous is None or previous['status'] == 'held'), 'reconcile_first')
            if hold:
                self._save('branch_attempt', row['key'], dict(status='held', report_sha256=self.report))
                return _answer('held', 'Branch held. A new review is required before cleanup.')
            need(not previous or previous['report_sha256'] != self.report, 'held')
            self._save('branch_ticket', ref, ticket)
        self.vault.review(deepcopy(ticket))
        if self._grant(ticket):
            return _answer('separate_cleanup', 'Lead approval recorded. Cleanup is a separate action. No branch was changed.')
        return _answer('held', 'I have no current lead approval. The branch remains on hold.')

    def step(self, action='audit', *, reference=None):
        """Route chat decisions. Even an authenticated approval here makes no remote writes."""
        if action == 'stop':
            self.pending = self.report = None
            return _answer('paused', 'Branch review paused.')
        try:
            project = self._project()
            scope = self._scope(project)
            if action == 'review':
                need(scope == self.pending, 'review_again')
                self.pending = None
                self.vault.review(deepcopy(scope))
            if not self._grant(scope):
                self.pending, self.report = scope, None
                return _answer('review_inventory', 'May the lead confirm a read-only review of branches on the saved model?')
            if action in ('audit', 'review'):
                self.report = None
                return self._audit(project)
            if action == 'reconcile':
                return self._resolve(project, self._ticket(scope, reference, reconcile=True), reconcile=True)
            need(action in ('hold','request_cleanup'), 'review_action')
            return self._review(project, reference, action == 'hold')
        except _SessionExpired:
            self.pending = self.report = None
            return _answer('review_pending', 'The signed-in branch review session expired.', reason='session_expired')
        except Exception:
            if action == 'reconcile':
                return _answer('review_pending', 'I could not confirm the outcome. Keep cleanup on hold for private review.')
            return _answer('review_pending', 'I could not verify this review. Refresh the saved project and branch evidence.')

    def cleanup(self, reference):
        """Separate trusted host action. Never retry a deletion after an uncertain result."""
        try:
            project = self._project()
            ticket = self._ticket(self._scope(project), reference)
            need(ticket['report_sha256'] == self.report and _current(ticket)
                 and project['migration_route']['allow_model_changes'] is True, 'fresh_approval_required')
            return self._resolve(project, ticket, reconcile=False)
        except Exception:
            return _answer('cleanup_held', 'Cleanup is on hold. Reconcile any previous attempt before further review.')

    def _resolve(self, project, ticket, *, reconcile):
        scope = self._scope(project)
        with self.vault.cleanup_lock(self._model_key(scope)):
            prior = self.vault.read('branch_attempt', ticket['key'])
            if reconcile:
                need(prior and prior['status'] == 'pending' and prior['ticket_sha256'] == digest(ticket),
                     'pending_attempt_required')
                current = self._client(project).active_branch_inventory()
                need(digest(current['branches']) == prior['remaining_sha256'], 'outcome_uncertain')
                self._save('branch_attempt', ticket['key'], dict(prior, status='absence_verified'))
                return _answer('absence_verified', 'The branch is absent and the remaining inventory matches.')
            approval = self._grant(ticket)
            need(approval and digest(prior) == ticket['prior_sha256']
                 and (prior is None or prior['status'] == 'held'), 'new_review_required')
            observed = self._client(project).active_branch_inventory()
            need(digest(observed) == ticket['inventory_sha256'], 'inventory_changed')
            remaining = [r for r in observed['branches'] if r['id'] != ticket['branch_id']]
            command = dict(ticket['target'], branch_id=ticket['branch_id'], operation='delete_merged_branch',
                           expected_snapshot_sha256=digest(observed), expected_main_sha256=None)
            attempt = dict(ticket_sha256=digest(ticket), approval=approval, status='pending',
                           remaining_sha256=digest(remaining), started_at=int(time.time()))
            client = self._client(project, cleanup=(ticket, command, attempt))
            receipt = client.delete_branch(command)
            self._save('branch_attempt', ticket['key'], dict(attempt, status='verified', receipt_sha256=receipt))
            return _answer('cleanup_verified', 'Cleanup verified. The remaining inventory matches.')

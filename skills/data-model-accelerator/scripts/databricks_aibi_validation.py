"""Read-only AI/BI comparison of one accepted proposal with a private existing target.

The authenticated host owns capability reviews, consent, deadlines, isolated
observation sessions, evidence retention and the atomic run ledger. No query
text, external code, host implementation or authority comes from the source.
"""
from contextlib import ExitStack
from copy import deepcopy
import importlib.util
from pathlib import Path


_spec = importlib.util.spec_from_file_location('databricks_aibi_cases',
                                              Path(__file__).with_name('databricks_aibi_cases.py'))
cases = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cases)
access = cases.access
review = access.pilot._local('databricks_aibi_review')
digest, pin, require, invoke = access.digest, access.pin, access.require, access.invoke
STEPS = dict(access.STEPS,
             review_required='Resume the saved proposal and check its assignment and decision.',
             select_one='Confirm one dashboard for the private comparison.',
             target_required='Keep the assessment. Select an existing private Omni target and review its current version.',
             target_changed='Confirm the current private document, owner and model before repeating the review.',
             access_required='Ask the access owner to verify the identities, grants and expected visibility.',
             delivery_required='Confirm the dashboard delivery formats and supply matching private file evidence.',
             control_required='Confirm the control values and affected visuals with the report owner.',
             validation_available='Review the accounts, roles and compute limits before choosing each read method.',
             validation_pending='Keep the assessment. Check the missing observation with the signed-in reviewer.',
             restore_required='Check the original view in the signed-in workspace before continuing.',
             receipt_pending='Resume the private check to reconcile its saved progress before another attempt.',
             interrupted='The initial views are restored. Review the scope and explicitly request another check when ready.',
             no_receipt='No check is recorded for this selection. Review the scope before starting.',
             historical_comparison='This is a saved comparison. Confirm the current version before relying on it.',
             publication_required='Verify the independent publication and its prior private QA receipt.',
             change_pending='Resume the private build and verify its current readback.',
             candidate_required='Confirm the exact frozen candidate and its current security review.',
             rehearsal_matched='Review the simulated comparison. Live verification is still pending.',
             rehearsal_failed='Review the simulated differences before a live comparison.',
             comparison_matched='Review the private comparison with the owner. Delivery still needs separate approval.',
             comparison_failed='Review the affected case with the owner and retain the current version.')
SIDES = ('source', 'omni')
ACTIONS = ('validation_status', 'validate_private', 'resume_validation')


class _Lookup:
    """Read a current decision without exposing the form or consume operations."""
    def __init__(self, host):
        self.host = host
        self.inspect_migration_review = host.inspect_migration_review
        self.resume_migration_review = host.resume_migration_review
        self.qualify_migration_review = host.qualify_migration_review

    def read_databricks_aibi_review(self):
        self.snapshot = deepcopy(self.host.read_databricks_aibi_review())
        return self.snapshot


def _accepted(active, host):
    lookup = _Lookup(host)
    event = review.actions(active, lookup)['databricks_aibi_resume_review']()
    require(event.get('review_status') == 'proposal_accepted' and pin(event.get('receipt_sha256'))
            and event['proposal_sha256'] == lookup.snapshot['proposal_sha256'], 'review_required')
    return lookup.snapshot, event['receipt_sha256']


def _target(current, doc):
    model = current['inputs'][3]
    return dict(account_id=current['account_id'], origin=current['origin'], model_id=model['model_id'],
                model_revision=model['revision'], model_revision_sha256=model['revision_sha256'],
                document_id=doc['document_id'], revision=doc['revision'], folder_id=doc['folder_id'],
                owner_id=doc['owner_id'], destination=doc['destination'], private=True, draft_id=None,
                live_sha256=digest(current['live']))


class _Plan:
    def __init__(self, active, host, *, candidate=None):
        self.active, self.host, self.candidate = active, host, candidate
        snap, receipt = _accepted(active, host)
        self.expires = snap['expires_at']
        current, files = snap['evidence'], snap['proposal']['files']
        context, inventory = current['inputs'][:2]
        docs = files['drift']['documents']
        private = candidate() if candidate else None
        if private:
            doc, = [d for d in current['live']['documents'] if d['asset_id'] == private['asset_id']]
            require(private['target']['asset_id'] == doc['asset_id'], 'target_changed')
        else:
            require(len(docs) == 1, 'select_one')
            require(docs[0]['status'] == 'unchanged', 'target_required')
            doc, = current['live']['documents']
        self.asset, = [a for a in inventory['assets'] if a['asset_id'] == doc['asset_id']]
        require(access._selected(context['instance'], self.asset['asset_id']), 'coverage_required')
        self.excluded = [r['path'] for r in files['content']['items'] if r['status'] == 'excluded'
                         and r['asset_id'] == self.asset['asset_id']]
        self.batch = context['selection'] == 'batch'
        self.target = private['target'] if private else _target(current, doc)
        source = dict(instance=context['instance'], dashboard_id=self.asset['asset_id'], version='draft',
                      revision=self.asset['revision'], normalized_sha256=self.asset['normalized_sha256'])
        base = dict(schema='databricks-aibi-validation.v1', engagement_id=context['engagement_id'],
                    checkpoint_sha256=snap['checkpoint_sha256'], proposal_sha256=snap['proposal_sha256'],
                    decision_sha256=receipt, source=source, omni=self.target, batch=self.batch, read_only=True)
        if private:
            base['candidate_sha256'] = digest(private)
        description = invoke(host.describe_databricks_aibi_validation, base)
        require(description.keys() == {'policy', 'target'} and digest(description['target']) == digest(self.target),
                'target_required')
        self.policy = deepcopy(description['policy'])
        self.cases, self.cost, self.subjects = cases.prepare(current, self.asset, self.policy)
        require(not self.policy['exports'] or doc['destination'] == 'dashboard', 'delivery_required')
        self.operations = {side: ['metadata', 'results', 'browser'] for side in SIDES}
        if self.policy['exports']:
            self.operations['omni'].append('files')
        self.scope = dict(base, policy_sha256=digest(self.policy), cases_sha256=digest(self.cases),
                          query_budget=self.policy['query_budget'], seconds=self.policy['seconds'],
                          exports=self.policy['exports'], roles=list(cases.ROLES), case_count=len(self.cases))
        self.info = access.capabilities(host, self.scope, self.operations)
        if private:
            require(self.info['mode'] == private['mode'], 'review_required')
        self.key = dict(scope_sha256=digest([self.scope, self.info]), mode=self.info['mode'], read_only=True)

    def current(self):
        return _Plan(self.active, self.host, candidate=self.candidate).key == self.key

    def check_methods(self):
        methods = ['read_databricks_aibi_validation_receipt',
                   'authorize_databricks_aibi', 'verify_databricks_aibi_access', 'read_databricks_aibi_metadata',
                   'read_databricks_aibi_target', 'begin_databricks_aibi_validation', 'finish_databricks_aibi_validation',
                   'interrupt_databricks_aibi_validation', 'snapshot_databricks_aibi_session',
                   'open_databricks_aibi_session', 'restore_databricks_aibi_session', 'observe_databricks_aibi_case']
        if self.policy['exports']:
            methods.append('verify_databricks_aibi_delivery')
        require(all(callable(getattr(self.host, method, None)) for method in methods), 'reader_required')

    def status(self):
        self.check_methods()
        return access.reply('validation_available', STEPS, mode=self.info['mode'], choices=access.choices(self.info),
                            cases=len(self.cases), query_limit=self.cost * 2 * len(self.cases),
                            seconds=self.policy['seconds'], exports=self.policy['exports'])

    def recover(self):
        record = invoke(self.host.read_databricks_aibi_validation_receipt, self.key)
        if record == {'state': 'absent'}:
            return None
        if record.get('state') == 'interrupted':
            require(record.get('scope_sha256') == self.key['scope_sha256'] and pin(record.get('run_sha256'))
                    and record.get('restored') is True, 'restore_required')
            return 'interrupted'
        require(record.get('state') == 'recorded', 'receipt_pending')
        receipt = record['receipt']
        count = receipt['checked']
        require(set(receipt) == set(self.key) | {'run_sha256', 'checked', 'queries', 'restored', 'issues',
                                                'evidence_sha256', 'outcome'}
                and all(receipt[k] == v for k, v in self.key.items()) and pin(receipt['run_sha256'])
                and receipt['restored'] is True and pin(receipt['evidence_sha256'])
                and type(count) is int and 1 <= count <= len(self.cases)
                and type(receipt['queries']) is int and 0 <= receipt['queries'] <= 2 * count * self.cost
                and type(receipt['issues']) is int and 0 <= receipt['issues'] <= 100
                and receipt['outcome'] == ('failed' if receipt['issues'] else 'matched')
                and (receipt['issues'] or count == len(self.cases)), 'receipt_pending')
        return receipt

    def outcome(self, receipt, recovered):
        prefix = 'rehearsal' if self.info['mode'] == 'rehearsal' else 'comparison'
        return access.reply(prefix + '_' + receipt['outcome'], STEPS, recovered=recovered,
                            cases=len(self.cases), checked=receipt['checked'], queries=receipt['queries'],
                            issues=receipt['issues'], receipt_sha256=digest(receipt), restored=True)


class _Run:
    def __init__(self, plan):
        self.plan, self.host = plan, plan.host
        self.reads = access.Reads(self.host, plan.scope, plan.info, plan.policy['seconds'], plan.expires)
        self.key = dict(plan.key, run_sha256=self.reads.run)
        self.queries, self.checked = 0, 0
        self.pins, self.sessions, self.baseline = [], set(), {}
        self.restore_errors = False

    def revisions(self):
        asset = self.plan.asset
        source = self.reads.source(asset['asset_id'], 'draft', self.plan.batch)
        require(source['revision'] == asset['revision'] and source['normalized_sha256'] == asset['normalized_sha256'],
                'source_changed')
        target = self.reads.call(self.host.read_databricks_aibi_target, 'omni', ['metadata'])
        require(digest(target) == digest(self.plan.target), 'target_changed')
        return digest([source['metadata_sha256'], source['listing_sha256'], target])

    def restore(self, request, session):
        # Restoring the initial local view is the only operation allowed after cancellation or expiry.
        try:
            result = invoke(self.host.restore_databricks_aibi_session, dict(request, **session))
            if result != {'restored': True, 'state_sha256': session['state_sha256']} or result['restored'] is not True:
                self.restore_errors = True
        except (Exception, KeyboardInterrupt):
            self.restore_errors = True

    def open_session(self, stack, side, role):
        request = dict(self.key, side=side, role=role, subject=self.plan.subjects[role])
        payload = self.reads.check(side, 'browser')
        # Snapshot is passive. Register cleanup before any view can be opened or changed.
        session = invoke(self.host.snapshot_databricks_aibi_session, dict(payload, **request))
        require(session.keys() == {'session_sha256', 'state_sha256'} and all(map(pin, session.values())))
        stack.callback(self.restore, request, session)
        self.reads.time_left()
        require(session['session_sha256'] not in self.sessions)
        self.sessions.add(session['session_sha256'])
        opened = self.reads.call(self.host.open_databricks_aibi_session, side, ['browser'],
                                 role=role, subject=request['subject'], **session)
        require(opened.get('opened') is True and opened.get('session_sha256') == session['session_sha256'])
        return session['session_sha256']

    def observe(self, side, session, case, delivery):
        policy = self.plan.policy
        operations = ['browser', 'results']
        if delivery:
            operations.append('files')
        role = case['role']
        subject = self.plan.subjects[role]
        item = self.reads.call(self.host.observe_databricks_aibi_case, side, operations,
                               case=case, subject=subject, session_sha256=session, query_limit=self.plan.cost,
                               delivery_sha256=delivery)
        require(item.keys() == {'queries', 'capture_sha256', 'context', 'results', 'visual'}
                and type(item['queries']) is int and 0 <= item['queries'] <= self.plan.cost, 'budget_reached')
        self.queries += item['queries']
        require(pin(item['capture_sha256']) and item['capture_sha256'] not in self.pins)
        self.pins.append(item['capture_sha256'])
        expected = dict(subject=subject, permission_mode=policy['permission_mode'], grants_sha256=policy['grants_sha256'],
                        policy_sha256=policy['source_access_sha256' if side == 'source' else 'target_access_sha256'],
                        snapshot_sha256=policy['snapshot_sha256'], resource_sha256=digest(self.plan.scope[side]),
                        identity_sha256=policy['identities'][side][role])
        require(digest(item['context']) == digest(expected), 'access_required')
        digest(item)
        if delivery:
            # Never trust an observer's self-reported file verdict. Use the independent OAA verifier.
            require(item['visual']['exports'] == {}, 'delivery_required')
            proof = self.reads.call(self.host.verify_databricks_aibi_delivery, 'omni', ['files'],
                                    document_id=self.plan.target['document_id'], case=case,
                                    channels=policy['exports'], delivery_sha256=delivery,
                                    capture_sha256=item['capture_sha256'])
            require(proof.keys() == {'delivery'} and proof['delivery']['binding_sha256'] == delivery,
                    'delivery_required')
            item['visual']['exports'] = proof['delivery']
        return item

    def compare(self):
        for role in cases.ROLES:
            with ExitStack() as stack:
                sessions = [self.open_session(stack, side, role) for side in SIDES]
                for case in self.plan.cases:
                    if case['role'] != role:
                        continue
                    delivery = None
                    if role in cases.ROLES[:2] and self.plan.policy['exports']:
                        delivery = digest([self.key, case, self.plan.policy['exports']])
                    pair = [self.observe(side, session, case, delivery if side == 'omni' else None)
                            for side, session in zip(SIDES, sessions)]
                    issues = cases.compare(self.plan.asset, self.plan.policy, case, pair, self.plan.excluded,
                                           self.baseline, delivery)
                    self.checked += 1
                    if issues:
                        return issues
            require(not self.restore_errors, 'restore_required')
        return []

    def execute(self):
        first = self.revisions()
        require(self.plan.current(), 'review_required')
        require(invoke(self.host.begin_databricks_aibi_validation, self.key) == {'state': 'reserved'},
                'receipt_pending')
        try:
            issues = self.compare()
            require(not self.restore_errors, 'restore_required')
            require(self.revisions() == first, 'source_changed')
            require(self.plan.current(), 'review_required')
            for side, operations in self.plan.operations.items():
                self.reads.check(side, *operations)
        except (Exception, KeyboardInterrupt):
            try:
                stopped = invoke(self.host.interrupt_databricks_aibi_validation,
                                 dict(self.key, restored=not self.restore_errors))
                require(stopped == {'state': 'interrupted'}, 'receipt_pending')
            except (Exception, KeyboardInterrupt):
                raise access.Hold('restore_required' if self.restore_errors else 'receipt_pending') from None
            require(not self.restore_errors, 'restore_required')
            raise
        receipt = dict(self.key, checked=self.checked, queries=self.queries, issues=len(issues), restored=True,
                       outcome='failed' if issues else 'matched', evidence_sha256=digest([first, self.pins, issues]))
        try:
            result = invoke(self.host.finish_databricks_aibi_validation,
                            dict(receipt=receipt, differences=issues, captures=self.pins))
            require(result == {'state': 'recorded', 'receipt_sha256': digest(receipt)}
                    and self.plan.recover() == receipt, 'receipt_pending')
        except (Exception, KeyboardInterrupt):
            raise access.Hold('receipt_pending') from None
        return self.plan.outcome(receipt, False)


def _run(active, host, action, *, candidate=None):
    try:
        plan = _Plan(active, host, candidate=candidate)
        if action == 'validation_status':
            return plan.status()
        receipt = plan.recover()
        if receipt == 'interrupted':
            if action == 'resume_validation':
                return access.reply('interrupted', STEPS)
        elif receipt:
            if candidate and receipt['outcome'] == 'matched':
                return access.reply('historical_comparison', STEPS, mode=plan.info['mode'], recovered=True,
                                    receipt_sha256=digest(receipt))
            return plan.outcome(receipt, True)
        if action == 'resume_validation':
            return access.reply('no_receipt', STEPS)
        require(action == 'validate_private', 'permission_required')
        plan.check_methods()
        return _Run(plan).execute()
    except access.Hold as error:
        return access.reply(str(error), STEPS)
    except KeyboardInterrupt:
        return access.reply('cancelled', STEPS)
    except Exception:
        return access.reply('validation_pending', STEPS)


def actions(context, host):
    if not review.actions(context, host):
        return {}
    active = deepcopy(context)

    def bind(action):
        return lambda: _run(active, host, action)

    return {'databricks_aibi_' + name: bind(name) for name in ACTIONS}

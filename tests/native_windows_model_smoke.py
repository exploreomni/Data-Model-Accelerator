"""Opt-in native Windows model qualification using an in-memory Omni transport."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest


def event_design():
    columns = {'id': 'number', 'recorded_at': 'timestamp', 'value': 'number', 'tenant_id': 'string'}
    return {'schema_version': 1, 'id': 'activity', 'revision': 1,
            'entities': [{'id': 'events', 'name': 'Events', 'domain': 'activity', 'layer': 'gold',
                          'grain': 'One row per event', 'keys': ['id'],
                          'columns': [{'name': name, 'type': kind, 'description': 'Synthetic ' + name}
                                      for name, kind in columns.items()],
                          'depends_on': [], 'asset_ids': [], 'security': 'Synthetic fixture only',
                          'history': 'Current state', 'disposition': 'create', 'reuse': None,
                          'source_paths': ['events.sql'], 'catalogue_pointers': ['/objects/events']}],
            'relationships': [], 'assets': [], 'decisions': [], 'existing_models': []}


def start_design(workspace, semantic_target='omni'):
    import guided_workflow as guided
    source = workspace / 'input'
    source.mkdir()
    (source / 'events.sql').write_text("select 1 as id, current_timestamp as recorded_at, 4 as value, 'sample' as tenant_id")
    run = workspace / 'engagement'
    catalogue = workspace / 'catalogue.json'
    design = event_design()
    catalogue.write_text(json.dumps({'objects': {'events': {'columns': design['entities'][0]['columns']}}}))
    answers = {'engagement_type': 'new_model', 'priority_domain': 'activity',
               'framework': 'native_sql', 'warehouse': 'snowflake', 'semantic_target': semantic_target,
               'deliverables': ['documentation'], 'migration_scope': 'model_semantic',
               'input_handling': 'metadata_only'}
    guided.start_engagement(source, run, answers, catalogue)
    state = guided.stage_action(run, 'import-design', document=design)
    return run, state


def qualify(workspace):
    import deployment_authority as authority
    import engagement_stages as stages
    import generate_omni_model as generator
    import guided_workflow as guided
    import omni_native as native
    import workflow_files
    from test_generate_omni_model import inputs
    import test_omni_native_independent as fixture

    if not fixture.RUNTIME:
        raise SystemExit('This smoke needs the already-approved project runtime for Ed25519, YAML and SQL parsing.')
    check = unittest.TestCase()
    windows = workflow_files.windows
    capabilities = workflow_files.workspace_check(workspace)
    check.assertEqual(capabilities['platform']['status'], 'supported')
    engagement, state = start_design(workspace)
    check.assertTrue(state['readiness']['generation_ready'], state['readiness'])
    key = fixture.Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(fixture.Encoding.Raw, fixture.PublicFormat.Raw)
    uid = fixture.uid
    target = {'instance_url': 'https://synthetic-native.omniapp.co', 'model_id': uid(1), 'branch_id': uid(2),
              'connection_id': uid(3), 'environment_connection_id': uid(3), 'principal_id': uid(5),
              'environment': 'development'}
    private = workspace / 'operator'
    windows.mkdir_private(private)
    policy_path = private / 'policy.json'
    policy = {'schema_version': 1, 'kind': 'deployment_runner_policy', 'mode': 'live', 'runner_id': 'smoke',
              'windows_operations': ['omni_model_update', 'omni_query_execute', 'design_review'],
              'allowed_actions': ['deploy_development'], 'destinations': {'dev': target},
              'state_root': str(workspace / 'journals'), 'issuers': {'synthetic': {'actors': ['reviewer'],
              'purposes': ['model_signoff', 'deployment_approval'],
              'public_key': base64.b64encode(public).decode('ascii')}}}
    windows.private_write(policy_path, fixture.canonical(policy))

    def sign(purpose, bindings, claims=None):
        now = datetime.now(timezone.utc)
        payload = {'schema_version': 1, 'kind': 'deployment_attestation', 'purpose': purpose, 'mode': 'live',
                   'issuer': 'synthetic', 'actor': 'reviewer', 'id': purpose, 'issued_at': now.isoformat(),
                   'expires_at': (now + timedelta(minutes=20)).isoformat(),
                   'review_reference': 'synthetic://smoke/' + purpose, 'bindings': bindings}
        if claims is not None:
            payload['claims'] = claims
        signature = base64.b64encode(key.sign(fixture.canonical(payload))).decode('ascii')
        return {'payload': payload, 'signature': signature}

    design_approval = sign('model_signoff', stages.review_bindings(state, ['events']))
    state = guided.stage_action(engagement, 'approve-design', entities=['events'], policy=policy_path,
                                attestation=design_approval)
    check.assertEqual(stages.approved_entities(state), {'events'})
    spec, context, model, placement = inputs()
    context['catalogue_sha256'] = state['inputs']['catalogue']['sha256']
    model['design_review_sha256'] = fixture.digest(design_approval)
    spec['pins'].update(context_sha256=fixture.digest(context), model_sha256=fixture.digest(model),
                        catalogue_sha256=context['catalogue_sha256'])
    spec['review'].update(reference=design_approval['payload']['review_reference'],
                          evidence_sha256=fixture.digest(design_approval),
                          spec_sha256=fixture.digest({k: v for k, v in spec.items() if k != 'review'}))
    result = generator.generate_model(spec, context, model, placement)
    output = engagement / 'candidate'
    generator.write_candidate(result, output)
    with windows.pinned_directory(output, private_root=True) as directory:
        files = {name: windows.read(directory, name, native.MAX_BYTES, private=True).decode('utf-8')
                 for name in result['files']}
    check.assertEqual(files, result['files'])
    before = {**files, 'activity.topic': files['activity.topic'] + '\n# previous revision\n'}
    remote = fixture.Remote(target, before)
    options = {'policy_path': policy_path, 'candidate_root': output, 'transport': remote}
    inspected = native.inspect_remote(target, destination_id='dev', **options)
    check.assertEqual(inspected['expected_remote'], remote.expected())
    request = {'schema_version': 1, 'kind': 'omni_native_request', 'run_id': 'windows-model',
               'destination_id': 'dev', 'target': target, 'operation': 'update_and_validate',
               'files': files, 'context': context, 'expected_remote': inspected['expected_remote'],
               'warning_policy': 'fail', 'commit_message': 'Reviewed synthetic topic'}
    preflight = {name: True for name in ('principal_namespace_verified', 'permissions_verified',
                 'existing_destination_approved', 'synthetic_data_only', 'isolated_destination', 'branch_exclusive')}
    preflight.update(target_sha256=fixture.digest(target), audience_sha256='c' * 64,
                     access_policy_sha256='d' * 64, evidence_sha256='e' * 64, evidence_reference='synthetic://preflight')
    policy_hash = authority.hash_json(policy)
    approval = sign('deployment_approval', native.request_bindings(request, policy_hash), {'preflight': preflight})
    calls_before = len(remote.calls)
    stale = {**request, 'commit_message': 'Unreviewed change'}
    check.assertEqual(native.run(stale, approval=approval, **options)['status'], 'blocked')
    inherited_policy = private / 'inherited.json'
    inherited_policy.write_bytes(fixture.canonical(policy))
    denied = native.run(request, approval=approval, **{**options, 'policy_path': inherited_policy})
    check.assertEqual(denied['status'], 'blocked')
    check.assertEqual(len(remote.calls), calls_before)
    remote.write_error = native.TransportError('transport.timeout', uncertain=True)
    remote.write_commits_before_error = True
    check.assertEqual(native.run(request, approval=approval, **options)['status'], 'pending')
    remote.write_error = None
    receipt = native.run(request, approval=approval, **options)
    check.assertEqual(receipt['status'], 'simulated_passed', receipt)
    check.assertFalse(receipt['native_verified'])
    check.assertEqual(native.verify_receipt(request, receipt, policy_hash)['status'], 'integrity_verified')
    writes = [call for call in remote.calls if call['method'] == 'POST']
    check.assertEqual([(call['body']['fileName'], call['body']['branchId']) for call in writes],
                      [('activity.topic', target['branch_id'])])
    check.assertEqual(remote.files, files)
    journal = native._Journal(policy, output, request, policy_hash)
    try:
        with check.assertRaisesRegex(native.AdapterError, 'run_already_active'):
            native._Journal(policy, output, request, policy_hash)
        check.assertEqual(journal.data['updates'][0]['state'], 'confirmed')
    finally:
        journal.close()
    check.assertEqual(guided.resume_engagement(engagement)['workflow']['approvals'], state['workflow']['approvals'])
    # An independently signed query of the reviewed branch exercises the row
    # collector. A model approval cannot authorize a query, even for this branch.
    import migration_collectors
    query = dict(request, run_id='readback-query', operation='query', query_mode='execute', timezone='UTC',
                 query={'modelId': target['model_id'], 'table': 'activity', 'fields': ['events.total'], 'limit': 10},
                 expected_remote=remote.expected())
    proof = sign('deployment_approval', native.request_bindings(query, policy_hash),
                 {'preflight': dict(preflight, effective_timezone='UTC')})
    before_query = len(remote.calls)
    check.assertEqual(migration_collectors.collect_omni(query, approval=approval, **options)['status'], 'blocked')
    check.assertEqual(len(remote.calls), before_query)
    remote.query_reply = native.Response(200, b'[{"events.total":1}]', 'application/json')
    result = migration_collectors.collect_omni(query, approval=proof, **options)
    check.assertEqual(result['status'], 'collected', result)
    check.assertEqual(result['payload'], [{'events.total': 1}])
    check.assertEqual(result['remote_before'], result['remote_after'])
    check.assertFalse(result['native_verified'] or result['acceptance_ready'] or result['execution_observed'])
    check.assertEqual(migration_collectors.collect_omni(query, approval=proof, **options)['status'], 'blocked')
    check.assertEqual(sum(call['path'] == '/api/v1/query/run' for call in remote.calls), 1)
    engineering = workspace / 'engineering'
    windows.mkdir_private(engineering)
    run, design = start_design(engineering, semantic_target='retain_existing')
    review = sign('model_signoff', stages.review_bindings(design, ['events']))
    guided.stage_action(run, 'approve-design', entities=['events'], policy=policy_path, attestation=review)
    check.assertEqual(stages.approved_entities(guided.resume_engagement(run)), {'events'})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--approved-model-runtime', action='store_true',
                        help='Use the existing, operator-approved semantic/signature dependencies.')
    args = parser.parse_args()
    if os.name != 'nt':
        parser.exit(2, 'Run on native Windows 11 x64 with a fixed local NTFS workspace.\n')
    if not args.approved_model_runtime:
        parser.exit(2, 'Supply --approved-model-runtime only with an already-approved Python environment.\n')
    base = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(base / 'tests'), str(base / 'skills/data-model-accelerator/scripts')]
    with tempfile.TemporaryDirectory() as temp:
        qualify(Path(temp))
    print('Windows guided model smoke passed using synthetic transport, signed approval and private NTFS state.')


if __name__ == '__main__':
    main()

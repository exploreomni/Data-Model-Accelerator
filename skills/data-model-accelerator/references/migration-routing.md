# Scope a model gap before intake

Use [Start Omni](start-omni.md) for new engagements. Opening this checkout does not select the owner. Assess model reuse and downstream requirements together.

Keep one coordinator. When the user started with the Omni Artifact Accelerator
(OAA), it owns the visual migration. A DMA specialist works only on the named
model gaps. If DMA started the engagement, keep its selected scope and resume
its existing state. Preserve legacy runs as saved. A model-only request never
becomes an artifact build through a tracker or a detected tool.

For a new one-for-one Sigma report, use the [single report interview](sigma-interview.md#one-sigma-report) from either entry. Keep one owner and one requested destination. Supply evidence to the artifact assessment before intake. Return the specific differences and `next_step` from `assess-migration` in plain language. A missing definition, an unverified input table or a failed SQL read is a request for evidence. Never treat one as a reason to create a model. An editable analysis and an input table that writes data back require different decisions.

When a scoped request carries `pilot_review` set to `sigma-tabs-v1`, return that marker, the same decision and the specific model findings to OAA. Leave the tab, filter and totals comparison with OAA. Skip duplicate inventory and tracker intake for that report. Respect a confirmed wave if one is present. OAA offers batch planning after the pilot passes or when requested. A review or upload alone grants no authority to start a batch.

## Decide whether DMA work is needed

1. Reuse the authorized source definition, revision, typed asset IDs and
   destination observations. Check the actual connection, Topic, base view,
   fields, calculations, joins, grain, nulls, dates, filters and effective
   access. A link, query result or matching name alone cannot prove reuse.
2. If the binding is equivalent, return it to the visual workflow. If evidence
   is missing, request the smallest missing observation. Both paths skip DMA
   intake. Keep unrelated work moving while the affected query waits.
3. For a confirmed mismatch, describe the affected field or behavior, the
   evidence and the smallest change. Check model and warehouse restrictions.
   Reuse an open DMA task for the same scope. Keep any alternative modeling
   workflow the user already selected.

MCP, CLI and API availability only establish possible transports. DMA never
starts, accepts, cancels or publishes a BI Importer job. An explicit choice of
Importer stays with the coordinator, which must check the export, access and
mapping and obtain specific approval before a transfer. On an ambiguous write
or unknown run ID, reconcile it first. After a repeated failure with unchanged
inputs, name the missing prerequisite and give one next action.

## Agent commands

Run from the skill directory with the approved interpreter. These local
commands use the standard library and the normal guided state controls.
Keep evidence outside the repository and never pass credentials.

```sh
python -I -S -B scripts/guided_workflow.py assess-migration --document ROUTE.json
```

This read-only check creates no project. Use the coordinator's retained
summary. `decision_sha256` references the original decision and its evidence.
The summary alone cannot prove a live binding or authenticate an approval.
For example, an assessment-only handoff can contain the following.

```json
{
  "schema_version": 1,
  "coordinator": "oaa",
  "coordinator_id": "example-analysis",
  "decision_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "method": "accelerator",
  "source_platform": "sigma",
  "source_revision": "r12",
  "assets": [{"asset_type": "workbook", "asset_id": "orders"}],
  "destination": "dashboard",
  "treatment": "preserve",
  "model_id": "sales",
  "target_origin": "https://example.invalid",
  "gap_ids": ["joins"],
  "confirmed_wave_sha256": null,
  "allow_model_changes": false,
  "allow_warehouse_changes": false,
  "authorizes_target_write": false
}
```

The response lists checks for the named gaps. With changes restricted,
return the diagnosis to the original engagement. Never edit a route to gain
permission. Request a new decision from the coordinator. An empty OAA gap
list returns control without opening a modeling project.

If the earlier comparison needs an independent check, add
`--comparison PAIRED.json`. Supply the same `decision_sha256` and two objects,
`source` and `target`. Each maps `connection`, `topic`, `base_view`, `fields`,
`formulas`, `joins`, `grain`, `nulls`, `dates`, `filters` and `access` to
lowercase SHA-256 digests of comparable, reviewed definitions, including
explicit evidence of absence where relevant. Missing evidence, contradictory
gap IDs and differences require review. Matching digests report local agreement
only. Verify actual behavior and access in the original workflow.

## Start or resume bounded work

Only proceed when the result permits model intake and the user selected the
corresponding scope. Supply the same private directory on retries.

```sh
python -I -S -B scripts/guided_workflow.py start --migration-route ROUTE.json --repo INPUT --run RUN
python -I -S -B scripts/guided_workflow.py resume --run RUN
```

An OAA gap selects `model_semantic` within DMA. Excluding warehouse edits
selects `omni_native_only`. Keep the original decision and model identity,
including the tenant on an Omni destination capture. Repeat the same start
to resume the existing directory. A changed source needs reassessment.
For a change of method or destination, reconcile outstanding operations,
review affected approvals and retain the original engagement. Never revise
the state or an old receipt by hand.

For a confirmed wave, retain its exact file digest and use the existing
[observe, use_existing and adopt commands](migration-workbook.md) with the
same inventory, tracker, mapping and receipt. Do not ask for confirmation
again. A stale tracker or an out-of-wave typed ID blocks the affected work.
When OAA proceeded without a tracker, continue without creating one.

Pass the reserved `migration_route` returned by `claim-work` and
`prepare-dispatch` into each worker brief. Select a narrower slice with
`migration_assets` when appropriate. Keep one writer per artifact and return
issues, mappings and resolution evidence to the coordinator.

Use the [frontend continuation](frontend-continuation.md) only for its supported
surfaces. Return model findings to the original project for all other outcomes.
Keep the affected query on hold until the coordinator rechecks its binding,
access and behavior. All review, execution and publication approvals remain
separate.

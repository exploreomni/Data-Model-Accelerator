# Shared definitions for Looker dashboard migrations

Use this read-only pilot only for the Looker-to-Omni dashboard portion of an existing migration. Keep the current coordinator, project, audiences and approved source IDs. A dashboard repair or outside rebuild retains its migration lineage. A new model, standalone App or unrelated refactor follows its usual process.

## Review an OAA audit

1. Ask the artifact coordinator for the private `looker-workbook-pilot.v1` report, its exact main snapshot and the independent evidence for the scoped field definitions. Use the existing engagement. Match the tenant, model, saved project and Looker revisions. Resolve any incomplete register, unknown audience or conflicting workbook before delivery.
2. Run the command from the DMA checkout with the selected isolated Python launcher. Set the project variable to the existing private OAA engagement. The examples assume its files are under `evidence`. Omit `--output` for a summary. The private review can contain sensitive definitions, so choose a new filename each time.
3. Give the review back to OAA. Have OAA reconcile it against current captures with `looker_workbook_audit.py --review`. Show the user one list of reusable fields, proposed moves, affected dashboards and holds. Clear pending reviews using fresh evidence.

On macOS or Linux use the shell from the DMA checkout.

```sh
project="$HOME/Omni/pilot"
python3 -I -S -B "$PWD/skills/data-model-accelerator/scripts/looker_workbook_plan.py" --audit "$project/evidence/audit.json" --baseline "$project/evidence/baseline.json" --output "$project/evidence/review.json"
```

Only the agent runs these commands. Keep user choices in chat. On Windows the agent can use PowerShell from the DMA checkout on a fixed local NTFS drive.

```powershell
$project = Join-Path -Path $HOME -ChildPath 'Omni\pilot'
$planner = Join-Path -Path $PWD -ChildPath 'skills\data-model-accelerator\scripts\looker_workbook_plan.py'
py -3 -I -S -B "$planner" --audit "$project\evidence\audit.json" --baseline "$project\evidence\baseline.json" --output "$project\evidence\review.json"
```

Use the full local paths shown above when crossing between checkouts. DMA also accepts plain child paths from the current working directory. Parent traversal, symlinks and Windows junctions are rejected. Each pilot file has an **8 MiB** limit including its encoding, escapes and final newline. If a file is too large, prepare a smaller complete group of dependent dashboards with a fresh audit and matching baseline. Preserve every required dependency and evidence record.

Read `status`, `expected_documents`, `inspected_documents`, `coverage_gaps` and `questions` before the individual asset holds. The total `holds` counts every coverage gap plus the holds on inspected assets. An incomplete audit can still produce a private review, but it cannot prepare a branch. A complete inventory can still have unresolved audience questions. An unknown audience requires confirmation. Conflicting audience evidence keeps the stricter Viewer rules and adds `reconcile_audience` until the owner resolves the conflict and OAA refreshes the audit.

The baseline follows [the existing wave shape](../scripts/omni_migration_wave.py). Preserve the instance_url, model_id, null branch_id, revision, authored, resolved and schema file maps. Maintain exact text alongside the parsed extensions. The isolated CLI accepts the JSON subset of YAML. For native YAML the operator can supply an independently approved duplicate-rejecting parser to `looker_workbook_plan.plan(audit, main, yaml_parser=...)`. Unknown formatting or ambiguous insertions remain held. Do not reserialize the original files to defeat that check.

## Field evidence

For each proposed field, supply the effective definition through the authored workbook layer and its context in the original OAA capture under `contexts[view.field]`. The evidence provider must independently verify these facts.

- Identify `view_path`, optional `topic_path` and `join_scope` (shared or topic). A qualified view needs authoritative `view_names` keyed by full path. Pass these in the context as well as the workbook inventory.
- Pin `data_type`, `grain`, `join_sha256`, `access_sha256` and `dependencies_sha256`. The access evidence must match the captured document. Include independently confirmed `joins_verified`, `cardinality_verified` and `access_verified`. If evidence is missing, request only the missing proof.
- For existing candidates, supply `existing[field_name]` with the same data type, grain, three hashes and join scope. Equality includes SQL, aggregation, filters, type, dependencies, join path and effective access. Preserve visibility of reused definitions. New fields are hidden. Different labels stay with their controls or tiles.
- Move only verified Topic-dependent logic into the Topic's views block. Preserve the original name where safe. A true override receives a stable isolated name. Ambiguous paths, security changes, joins requiring new design, unresolved references and collisions require separate modeling review. No automatic widening of joins or grants.

## Check the dependency order

For a new Looker dashboard migration, use OAA's `omni_wave_parity.migration_portfolio(groups)` as the complete portfolio. Preserve its `looker_regression` registration. Review the [scoped regression checks](omni-migration-waves.md#scope-existing-looker-dashboard-regression) before merge. If the current host cannot verify the registration, hold the operation. Keep previously saved untyped waves on their original workflow.

`plan` returns exact proposed model additions and a separate sequence for each document. Reuse does not require an empty wave. Keep all changes private until separately approved. For reviewed new merge and prior-period helper definitions, use the OAA population proof. Require at least 100,000 rows or 110% of the full count rounded up, whichever is greater. An increased limit still needs a fresh run against the proposed query. Do not raise the existing validation probe cap. Review changed figures with the business owner.

`prepare_branch(audit, main, branch_id, wave_id, portfolio)` checks a build proposal with the existing wave validator. Supply an independently inventoried portfolio and the ID of a verified new development branch. The pilot does not create the branch or execute the proposal. Preserve the baseline, authored and resolved changes, review hash, intended file order and approvals. A subsequent authorized host must verify freshness, branch ownership, add-only changes, model validation, affected and neighboring tiles, access and approval before any merge. Reconcile uncertain writes through the existing wave mechanism.

`assess_dependencies(audit, baseline, current, verify=..., build=..., merge_receipt=...)` evaluates model prerequisites separately for each dashboard. A new wave needs an exact qualified-host merge receipt, matching main readback, successful regression and current bindings. For reuse only, supply the unchanged main snapshot without build or receipt. The trusted verifier receives the review, document, dependencies, current main revision and receipt hashes. It must independently authenticate them and check the current queries, controls, audience, access, analyst ownership and any time-limited retention decisions. A saved file or a simulated receipt cannot authenticate these checks. Never interpret a pilot result as production readiness. Keep publication, current workbook readback and restricted-audience validation separate.

See [field planning tests](../../../tests/test_looker_promotion.py) and [wave handoff tests](../../../tests/test_looker_workbook_plan.py) for synthetic examples.

## External generator handoff

Before a Looker generator writes any dashboard fields, have its owner provide a private `looker-generator-fields.v1` proposal. Bind the exact main baseline and destination to the producer ID, owner, version and provenance. Include source origin, dashboard or Look ID, source revision, field ID, consuming tiles, reviewed definition, join and access context, hidden visibility and evidence for each proposed field.

Call `looker_workbook_plan.plan_generator_fields(main, package, verify=...)` with a trusted verifier that independently authenticates the producer and complete package digest. Review the original source expressions and dependencies against retained evidence. Resolve held definitions, reuse equivalent fields and isolate asset-specific logic. Apply additions only through the separately approved branch workflow. Recapture in OAA after model validation and before dashboard delivery. This interface returns a proposal with no workbook edits. It does not change external writers or authorize a deployment.

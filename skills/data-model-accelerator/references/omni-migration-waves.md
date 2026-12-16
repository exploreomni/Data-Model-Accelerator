# Release a migration wave

Use this route when an approved migration adds model definitions in successive waves and earlier dashboards must keep working. Keep model changes in DMA. The Artifact Accelerator supplies the dashboard regression cases and consumes the release evidence. Existing standalone development and ordinary candidate validation keep their respective entry points.

## Prepare the wave

Use `scripts/omni_native.py wave-plan --request PLAN --candidate-root CANDIDATE --output PRIVATE_OUTPUT` under the approved Python runtime. The output must be outside the candidate directory. This local preparation works with the existing approved model YAML parser, or JSON-form YAML without external dependencies. A general YAML document requires the approved parser. The plan grants no permission.

Version 1 accepts these fields:

| Field | Meaning |
|---|---|
| `kind`, `schema_version`, `wave_id`, `action` | `omni_migration_wave`, `1`, a stable wave ID, and one of `build`, `merge`, `regress`, `maintenance`, `cleanup`. Each action produces a distinct request digest. |
| `target` | Exact HTTPS `instance_url`, shared `model_id`, development `branch_id`. |
| `baseline` | Full main readback captured when the branch was cut. Supply `instance_url`, `model_id`, `branch_id: null`, `revision`, and `authored`, `resolved`, `schema` maps from native file path to original YAML text. `authored` covers this model's own files. `resolved` includes inherited definitions. |
| `changes`, `resolved_changes`, `new_files` | Exact authored and expected effective YAML for each proposed file, and the exact newly introduced paths. Existing files must preserve every parsed key/value. A root relationships array can reorder intact entries or add relationships. |
| `portfolio` | Cumulative `wave_ids`, `dashboard_ids`, and `cases`. Each case carries `case_id`, `wave_id`, `dashboard_id`, `query_sha256`, `state_sha256`, and independent `expected_sha256`. Include every migrated dashboard across every wave, with filter and access populations represented. |

For maintenance also supply `removals: [{id,file,key_path}]` and `use_before_definition: [[use_id,definition_id]]`. Every changed byte must parse to exactly the selected deletions. A protected dependency inventory must attest that the set is complete before any main change. Remove uses before definitions and restore in reverse.

## Scope existing Looker dashboard regression

For Looker dashboard migrations use OAA's `omni_wave_parity.migration_portfolio(groups)` by default. Keep all waves, filter states and access populations. Pass the registration intact to `looker_workbook_plan.prepare_branch`. When assembling a standalone Looker migration request, move its `looker_regression` member to the top level beside the remaining three-key `portfolio`. Preserve the same registration on build and merge. A saved untyped wave retains its original checks. Never relabel mixed portfolios or switch a failed scoped run to an untyped request.

1. Inspect `looker_selection` from `wave-plan`. It compares the resolved baseline to the proposed complete effective model. The executor verifies the authored and effective readback and recomputes selection on the actual branch. For pre-existing edits to SQL, joins or filters, use a separate read-only `regress` request with the exact proposed files. Only additive builds and merges are authorized through this workflow.
2. A safe addition has no regression candidates. The default sample compares plans for up to three existing tiles per edited Topic. Set `sample_size=0` to disable sampling. Only an explicit `full_sweep=True` selects every tile. An unknown dependency widens planning. A changed sample holds the change for review.
3. Compare generated SQL and parameters for the same workbook, identity, filters, connection and timezone on main and branch. Keep `same_sql` and `sql_changed_same_rows`. Review `DIFFERS`, `noise_unstable_today`, `plan_failed` and `FAIL_BRANCH` before proceeding. A changed plan requires rows from main, branch and a repeat of main. Preserve duplicate counts, declared ordering and exact identifiers. Round measures only to six significant digits. The shared time budget defaults to 3,600 seconds.
4. Keep the JSON `regression` report with the receipt. It lists classifications, selected cases, reasons, exclusions, sample IDs, call counts and evidence hashes. Check `initial_parity` separately for first-time Looker comparisons. An exclusion does not establish new source parity.

For a read-only pilot, give `wave-assess` a JSON object with `plan` (the archived merge plan with only the Looker registration added) and `looker_archive_receipt` (the original cumulative merge receipt). The request digest must match the original after removing the new registration. The offline report lists historical exceptions and identifies which of them would have skipped data comparison in `excluded_for_review`. Any exception returns a nonzero exit code. Investigate source drift and incomplete comparisons before enabling the new route. An archive review grants no approval and cannot replace live evidence.

The same qualified host supplies these additional methods for scoped requests. A missing capability blocks the check.

- `looker_checks(context, scope, impact)` independently verifies the Looker migration, complete inventory, bound queries, current access populations and prior source parity. Check every new name against all migrated workbook layers and verify generated SQL predicates for new governed fields. Return `context_sha256` equal to `context.sha256`, an authenticated `evidence_sha256`, integer zero counts for `errors`, `warnings` and `shadows`, and true values for `all_workbooks`, `access_verified`, `bindings_verified` and `prior_parity_verified`. List every new case without prior parity in `initial_case_ids` for the current wave. Supply whole tiles and preserve the full prior population. Hold any stale or unexplained gap.
- `looker_query(request, timeout_seconds=remaining)` checks the exact case, revision, subject and target. Honor the deadline and `planOnly`. Return `request_sha256`, `http_status`, `complete` and `evidence_sha256`. Plans supply all nonempty SQL `statements` in order and bound `parameters`. Data responses supply complete `rows`, declared measure names in `numeric_fields` and a boolean `ordered`. The `repeat` phase requires a fresh main observation. Partial results cannot pass. Keep raw evidence private.
- `save_looker_report(operation_id, report)` durably binds the evidence to the exact approved merge intent and returns its digest. `load_looker_report(operation_id)` restores it on readback after a prior merge. Verify that intent independently, including the exact branch snapshot and main preconditions. No receipt grants write authority.

## Execute through the authorized host

Use `omni_migration_wave.execute(plan, host, yaml_parser=approved_loader)` only through a qualified deployment host. The shipped CLI prepares and assesses local evidence. It has no default merge, delete or maintenance sender. Without an independently authorized adapter, retain the prepared request and record the missing operator route. A shell loop which posts the files would bypass the concurrency and recovery guarantees.

The host contract is deliberately small:

- `authorize(phase,binding)` verifies external approval for the exact request, phase and destination. Return `{phase,binding_sha256,reference}` only after verification. Maintenance requires separate advance authorization of both the exact deletions and exact rollback. Cleanup requires the lead's explicit approval for the selected branch.
- `read_snapshot(target, branch_or_none)` returns a fresh complete scope-bound capture in baseline format. `validate_model(target,branch_or_none)` returns `{target,status,evidence_sha256}`. Keep the raw observations in operator-controlled storage.
- `perform_once(operation_id,command)` must durably record intent before a side effect, serialize concurrent workers, and enforce the exact snapshot and main preconditions at the write. Reusing a submitted or uncertain intent reads back without resubmitting. `has_intent(operation_id)` reads that same durable record. The host must refuse operations for which its provider cannot guarantee these properties. The five typed commands are branch YAML write, branch merge, an approved main file replacement, its exact rollback, and deletion of an owned merged branch. Build only supplies the first command.
- `portfolio_inventory(target)` independently returns `{target,complete,evidence_sha256,portfolio}` for main. `compare_main(main_target,case,model_revision)` executes the exact pinned query/state under the correct subject and independently checks the observed main revision. For a typed row comparator, the expected digest binds the independent source and comparison policy. A matching actual digest represents a verified comparison under that policy, including approved numeric tolerance and row order semantics. Preserve both raw result hashes in the case evidence. Return `{target,model_revision,case_sha256,http_status,actual_sha256,evidence_sha256}`. A 429 can supply `retry_after_seconds`. The harness allows four workers, three total attempts per case, and waits up to 30 seconds per retry. Other statuses and longer waits leave the case unverified. Never resubmit a mutation through this read-only retry route.
- `branch_inventory(target)` returns `{target,complete,evidence_sha256,branches}` scoped to main. Each branch supplies its ID and merged state. Cleanup also requires the exact wave owner, creation and merge evidence SHA-256. Unowned branches are logged. `maintenance_dependencies(target,removals)` returns `{complete,evidence_sha256,main_sha256,removals_sha256,edges_sha256}`. Derive those values independently from the destination and reviewed dependency graph.

A build submits only to its named branch. At build and merge the shared main revision and inventories must still match the captured baseline. An uncertain write, including a synchronization error after application, always leads to an independent readback. A prior exact merge intent can resume readback after main has advanced. Merge compares authored and resolved main and validates it. Scoped Looker waves check existing content before merge and run first-time parity on main. All other waves retain complete cumulative regression. A blocked or mismatched case keeps acceptance pending. A failed maintenance validation restores each confirmed original file while the snapshot still matches, then checks the restored model. A concurrent change or unknown write stays blocked for reconciliation.

Each receipt retains timestamps, action, scope, request digest, approval references, attempted operation IDs, validation captures, readback findings and per-case regression results as applicable. Use `wave-assess` with `{"plan": original_plan, "snapshot": captured_snapshot}` to inspect the files for the expected action scope, or with `{"plan": original_plan, "receipt": wave_receipt}` to verify evidence bindings. The supplied report alone cannot authenticate its origin, prove business acceptance or grant publication permission. Keep source captures and receipts private.

## Check platform observations on the actual destination

These behaviors have been observed in migrations. Qualify them against the target version, authored files, effective model, compiled SQL and independent dashboard results before relying on them.

| Observation | Required check |
|---|---|
| A branch merge can preserve omitted keys. An extension can still inherit a base value after a local key is removed. | Read both layers. Use the maintenance lane for an authorized main key removal. An explicit extension override such as an empty required-grants list can weaken access and needs separate access-owner approval and real allow/deny checks. |
| Extension branch file reads can be overlay-only. | Bind complete resolved/base evidence independently. Omitting a file from an overlay does not establish absence. |
| A Git synchronization or HTTP error can follow a persisted change. | Independently read the target before any retry. Preserve the response and readback separately. |
| The service can flag unused query-view columns as ignored, omit inherited schema-equal values or an explicit false ignored flag, or reserialize a boolean predicate. | Compare typed values and resolved readback, verify inferred columns against schema evidence, retain the original YAML. Unknown differences block qualification. Compare nullable boolean filter populations and generated SQL separately. |
| A YAML parser can coerce bare Yes/No. | Quote intended display strings and compare typed parse plus exact output. A changed string-to-boolean is a semantic difference. |
| The query API might omit a Topic default from an individual request. | Capture the default, exact dashboard state and effective compiled SQL/filter behavior. Run the rendered dashboard and independent query on the same context. |
| Different filter encodings, including an unfiltered sentinel, may keep null-key rows. | Test the null population explicitly. For an intended non-null guard, verify compiled SQL and actual source/target counts for the `always_where_filters` non-null predicate. |
| A reverse traversal may duplicate an existing relationship. | Review validator warnings and the exact relationship type and reversible flag. Reconcile fanout on independent measures. |
| The comparison endpoint can rate-limit the portfolio. | Keep previous waves in the manifest, use bounded retries and preserve pending cases. |

See [Omni shared model extensions](https://docs.omni.co/guides/modeling/scaled-deployments-shared-model-extensions) and [relationship parameters](https://docs.omni.co/modeling/relationships/parameters/parameters).

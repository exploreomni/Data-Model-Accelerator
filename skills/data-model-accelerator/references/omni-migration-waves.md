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

### Check a saved branch in chat

Use [Start Omni](start-omni.md#saved-branch-check) for “Check this branch against main”.
This pilot checks a saved, confirmed Looker dashboard migration with an existing
development branch. It cannot build, merge, publish or clean up a branch.
If the signed-in host lacks an independent record or permission, pause that
check. The analyst does not need a console, a script or a key in chat.

**Host integration**

1. Bind the reviewed OAA `omni_wave_parity` module and saved dashboard groups in
   memory. Authenticate the registered prior outcomes and all query states.
   Call `looker_branch_check.GuidedBranchCheck.from_host(vault, parity, groups,
   authenticate=authenticate, yaml_parser=approved_parser)` once per signed-in
   project. Use the same session for `accelerator_start.branch_check_step(entry,
   session, action)`. A substituted transport always selects simulation.
2. The host owns the protected journal. Its `read(kind, key)` returns a current
   record or nothing. Its `record(kind, key, value)` persists private evidence
   for authenticated readback. Allow only the independent review service to
   issue approvals. Bind `project/active` to the saved migration route, confirmed
   API choice, existing target, wave, account, environment, private profile
   revision, lead, validity window and baseline, roster and policy digests.
   Keep credentials in the local private profile. Never copy them into records.
3. The trusted capture service calls `capture_roster` with the OAA registration,
   the original main snapshot, folder ID, complete document observations and
   principal populations. Include each document's dashboard ID, target,
   `updatedAt`, workbook revision, workbook names and all case bindings. Supply
   each case's population and reviewed limit when needed. Refresh mismatched
   versions before retrying. Use the returned digest in the active project.
4. Bind the policy's `limits` to seconds, metadata requests, plans and data
   executions (`rows`). Provide explicit `cases`, `new_names` and `access` rules.
   Only approved cases and new names can be marked `ungoverned`. Resolve each
   other rule from the private probe keyed by the digest of the context hash,
   category, subject and rule reference. Changed access filters require AC-1
   and separate AC-2 evidence. For multiple cases use `cases` keyed by every
   protected case with main and branch fingerprints for restricted and control
   plans. A manual sign-off remains labeled manual.
5. Present the precise scope through `vault.review(scope)` when the analyst
   chooses review. Verify the lead's authenticated `approval` record keyed
   by `scope_sha256`, including `reviewer_ref`, `reference`, `decision`,
   `issued_at` and `expires_at` (UTC epoch seconds). Separate metadata GETs,
   plan-only POSTs and actual data comparisons. The latter require a matching
   branch snapshot and room for main, branch and repeat-main reads. Reuse
   only current matching approvals. A journal decision pointer grants no access.
6. Return the redacted result to chat. Keep plans, rows, grants, raw probes
   and authenticated receipts out of chat and `decisions.md`. A missing service,
   expired decision or incomplete observation holds the check. Preserve past
   receipts. Retire local `impact_check.py` copies only after the guided pilot
   reproduces the four comparison cases and verifies restricted access.

### Use the packaged host for a checked Looker migration

The operator integration uses `looker_wave_client.LookerWaveClient` and
`looker_wave_host.LookerWaveHost`. Keep the private input and operator objects in
the trusted process. No CLI argument, credential, prior receipt or agent-written
file self-authorizes a live operation. Hold for the operator when a required
capability is unavailable. Do not build an engagement-specific classifier or
ask an analyst to run a shell script.

1. Reuse OAA's exact registered portfolio and its in-memory
   `private_regression_inputs`. Check the main target, saved populations,
   query and state hashes and independent prior parity. Indicate a first-time
   wave explicitly. Its tiles still need independent source acceptance.
2. Bind the client to the approved private Omni API profile, HTTPS instance,
   principal and connection. Bind `environment_connection_id` for delegated
   queries to keep both identities on the approved environment. An injected
   test transport always runs in
   simulation. An authorized read session can only make GET requests. The
   operator's request authorizer verifies each exact operation, identity,
   body, query parameters and context against independent authority. A plan
   POST, fresh CSV execution, branch creation, YAML staging and cleanup each
   require their own grant. Use an independently verified effective row limit
   when the query omits one. Missing limits, clipped or ambiguous CSV and
   incomplete plans hold the comparison.
3. From the reviewed integration call
   `host = LookerWaveHost(plan, client, operator, inputs)` and
   `omni_migration_wave.execute(plan, host, yaml_parser=approved_parser)`.
   Use `regress` on a pre-provisioned branch for existing edits. Use a new
   host for each action. An additive `build` requires a durable reservation,
   fresh snapshots and a provider-backed exclusive edit lease. Provisioning
   via `client.create_branch` and deletion via `client.delete_branch` are
   separate lifecycle operations under approved journal control. Check
   exact branch identity, owner, merge and draft evidence and verify readback.
   Do not repeat an uncertain write. The client has no merge endpoint.
   Only an independently qualified release adapter may be provided via
   `release_host=` for a separately approved merge and initial parity.
4. Inspect the redacted `governance` proof with the candidate verdicts.
   Pure presentation uses a fresh metadata witness twice with zero document
   reads and zero queries unless a full sweep was explicitly requested.
   Missing evidence must hold the run. Governance plans are counted separately
   from tile regression. A stale, altered or incomplete proof blocks recovery.

**Operator contract.** Keep these services outside agent control. Bind the
environment, signed-in identity, revision and approved scope to every result.
The synthetic implementation in `tests/test_looker_wave_host.py` exercises
the protocol and confers no live permissions.

- `inventory(main, inputs_sha256, metadata_only=...)` authenticates an independent,
  complete population against the OAA handoff on each read. Return the bound
  main target, revision, inputs digest, evidence digest and document read count.
  Supply `workbooks` keyed by every registered dashboard ID with all workbook
  view and qualified field names for shadow checks outside the display path.
  `resolve_population(binding)` verifies the case, principal and access digest,
  returning the exact binding digest, evidence digest, user ID (null only for
  the verified caller) and any reviewed effective limit.
- `policy(context, impact)` resolves the trusted context digest, every new name
  and each Topic with added, edited or removed access filters. Each name needs
  an independent ungoverned determination or reviewed, paired plan probes.
  Compare exact approved SQL and parameter fingerprints for the bound
  cases. Keep the original raw validation, shadow results and per-probe
  evidence private with `retain` and `recall` keyed by the governance digest.
- For AC-2 use an organization key with distinct approved control and restricted
  identities through the [query parameter](https://docs.omni.co/api/queries/run-query).
  Both plans on each side must match independent expected fingerprints that
  demonstrate the allowed and denied populations. Require `verify_plan` against
  the private evidence. Matching unrestricted plans never suffice. If the API
  cannot prove access, use an independently verified manual observation for
  that Topic and exact revision pair with restricted user, reviewer, date,
  expiration, observed and expected scope, and evidence digest. `verify_manual`
  authenticates the recorded decision. Never turn an automated failure into
  a manual pass. A changed policy needs a new assessment.
- `authorize`, `has_intent` and `reserve_once` enforce exact build approval and
  durable exclusivity before any mutation. An existing release adapter owns
  merge intents, saved reports, reconciliation and first-time comparisons.

### Targeted workbook promotions and optional Topic coverage

These options apply only to a Looker dashboard migration. Leave them out for
ordinary impact-scoped regression. Pass them as named options to OAA
`migration_portfolio` or `regression_scope` before preparing the wave. Keep
saved queries, approval notes and workbook identities private.

- **SM-4.** Use `promotions` keyed by case ID, covering all prior states of
  each affected physical tile. Each entry contains positive integer
  `source_limit`, `target_limit`, `comparison_limit` in nondecreasing order
  and `approval_sha256`. A lower destination cap needs separate review.
  The operator's `promotion_approval(approval_sha256)` returns the matching
  private record. Include the three limits, `case_sha256`, `document_id`,
  `query_id`, `workbook_model_id`, `updated_at`, `ordered`, `approver_ref`
  and `signoff_note`. Include `cut_sha256` for the independently reviewed
  original cut when the caps differ. For an implicit target limit, the
  approved `effective_limit` and population resolver must agree on that limit.
  Record the intentional departure for sign-off.
- The client verifies the [saved query](https://docs.omni.co/api/documents/list-document-queries)
  under a separate `read_promotion` GET grant and checks the [workbook model](https://docs.omni.co/api/models/list-models)
  identity, base, connection and update stamp. Confirm the query is actually
  bound to the tile and state before approval. Qualify these shapes on the
  tenant first. A missing explicit source limit, a different saved query or
  an unverifiable workbook blocks the comparison.
  Compare main on that workbook with the shared branch, using the same
  approved comparison limit. Even equal plans need complete data on both
  sides and a repeat of main. Caps, drift, mismatched totals, unstable
  results and lost duplicates hold release. Rank-sensitive bindings retain
  order. Successful comparisons record `promotion_same_rows` or
  `row_limit_lifted` with the limit and approval evidence.
- **SM-5.** To request supplemental checks, set `topic_regression` with a
  `topics` list and `prior` map. Use an empty map for a fresh run. For
  each Topic with prior evidence supply its complete verified `case_ids`,
  `main_sha256` and `branch_sha256` of the exact snapshots, `portfolio_sha256`
  and `evidence_sha256`. The operator's `workbook_cases(case_ids)` resolves
  each requested non-promotion case to the private case, document, query,
  workbook and update pins above. Test that same workbook with and without
  top-level `branchId`. Only a verified share **above** 85% on that Topic
  permits skipping supplemental work. Count a physical tile once and require
  all its states. The report distinguishes eligible, previously verified,
  newly checked and total verified tiles. All impacted tiles, governance
  probes and initial parity remain mandatory.
- For either option, `verify_supplement(evidence)` must independently check
  the context and private input digests, promotion approvals, current
  workbook mappings and same-revision prior pass records. Return the exact
  evidence digest only on success. The host rechecks this approval against
  retained evidence before merge and during recovery.
- Each scoped execution gets one monotonic deadline of at most 3,600 seconds,
  starting before preparation and inventory. The host propagates that
  deadline to the network client and any operator or release adapter
  implementing `set_wave_deadline(deadline)`. Those services must honor it
  inside their own blocking calls. A timeout prevents acceptance and
  records `wave.looker_time_budget` and `wave_elapsed_ms`. Reconcile any
  outstanding intent before a retry.

### Reuse the Looker inventory within one wave

For a versioned manifest, each host reuses the trusted operator session's
`wave_index` and creates it automatically on a writable operator. For a
read-only operator, pass the same `looker_wave_index.LookerWaveIndex()`
as `index=` to each new host.
Use it serially and discard it when the operator session ends. Reuse the
private OAA handoff only while its bindings and independent evidence are current.
No global cache or agent-owned disk file is involved. Hosts with only the
original complete `inventory` method retain full verification without caching.

For a dedicated migration folder, implement the following trusted hooks.

1. `manifest_scope(target, wave_id, inputs_sha256)` authenticates all three
   inputs and returns them with the authorized `folder_id`, main `revision`,
   `identity_sha256` for the current caller, roles, permissions and environment,
   a stable `population_sha256` for the source scope, and a `mapping` from Omni
   identifiers to source `dashboard_id`, current integer `workbook_revision`
   and `version_sha256` for each binding and permission version. Obtain these
   independently of the plan. A missing freshness signal blocks reuse.
2. The client obtains each [document list page](https://docs.omni.co/api/documents/list-documents)
   under a separate `list_wave_documents` GET grant. It requests the approved folder,
   follows the cursor, checks the connection and counts all identifiers, including
   records with equal timestamps. Treat extra, unmapped, missing or inaccessible
   documents as a reconciliation task. The list alone cannot establish workbook revision.
3. `document_bindings(target, row)` reads only a new or changed document and checks
   the same version and destination. Return `target`, the exact `document` row,
   the independently derived case `bindings`, all `workbook_names` and a private
   `evidence_sha256`. Include view names and qualified field names. Never filter
   the workbook population to the sampled tiles.

For multiple folders, an operator may instead implement
`manifest_page(target, wave_id, inputs_sha256, cursor)` and the same
`document_bindings` hook. Supply the same identity, population and revision
fields, a consistent `snapshot_sha256`, `cursor`, `next_cursor`, `total`,
`complete` on the last page and `documents` with `document_id`, `dashboard_id`,
timezone-aware `updatedAt`, `workbook_revision` and `version_sha256`.
The host repeats the manifest after assessment and records page count, reads,
hits, refreshes and elapsed milliseconds on each `portfolio_bound` step.
The index carries no SQL, data rows or grants. Model reachability is recomputed
from the current revisions. Both readers verify the selection without a cache.

### Check governed paths

The operator's current `policy` must cover the exact candidate IDs in `cases`
and every bound state on Topics with changed access filters. Mark independently
verified ungoverned candidates with `ungoverned`. Every affected access path
needs a paired probe. Each governed `new_names` entry needs a list of probes
covering the registered states that reference it.

A probe binds `case_id`, `user_id` and two objects, `main` and `branch`.
Each contains a reviewed `plan_sha256` for the complete plan and parameters,
and `predicates`, an ordered list per statement with one exact required
predicate per SELECT in source order. For a new column, a separate reviewed
`baseline_case_id` can supply an existing control on main with identical
population, Topic, timezone and non-field query options. Missing controls hold
the comparison. A predicate must be an independent WHERE conjunct in the
supported equality or IN form. A null entry is permitted only on a wrapper
that reads one already-checked derived SELECT. Unrecognized SQL, incomplete
coverage and ambiguous restrictions hold for review. A different predicate
or parameter set requires `verify_predicate_delta` to authenticate the exact
observation, context and probe against a separately approved change and return
its digest. Recheck that authorization on recovery. Keep AC-2 independent.

The paired readers replay earlier receipts with their original rules.
New qualified runs require `looker_governance.v2` and matching private
evidence on assessment, release and recovery. The [read-only branch audit](../../../docs/looker-branch-audit.md)
has a separate scope and never authorizes cleanup.

### Register and review the complete portfolio

For Looker dashboard migrations use OAA's `omni_wave_parity.migration_portfolio(groups)` by default. Keep all waves, filter states and access populations. Pass the registration intact to `looker_workbook_plan.prepare_branch`. When assembling a standalone Looker migration request, move its `looker_regression` member to the top level beside the remaining three-key `portfolio`. Preserve the same registration on build and merge. A saved untyped wave retains its original checks. Never relabel mixed portfolios or switch a failed scoped run to an untyped request.

1. Inspect `looker_selection` from `wave-plan`. It compares the resolved baseline to the proposed complete effective model. The executor verifies the authored and effective readback and recomputes selection on the actual branch. For pre-existing edits to SQL, joins or filters, use a separate read-only `regress` request with the exact proposed files. Only additive builds and merges are authorized through this workflow.
2. A safe addition has no regression candidates. The default sample compares plans for up to three distinct existing tiles per edited Topic and per Topic using an added view or field through its base, joins, aliases or inheritance. Review `topic_samples` for eligible and sampled counts and zero-sample reasons. Plan every selected state once. Set `sample_size=0` to disable sampling. Only an explicit `full_sweep=True` selects every tile. An unknown dependency widens planning. A changed sample holds the change for review without running a data query.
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

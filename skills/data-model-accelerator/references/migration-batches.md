# Run a migration batch

Use this path when a migration lead scopes work from a sign-off table or needs cross-platform result parity. The model owner manages the target semantic model. The artifact owner checks each selected query, dashboard control and visual. The lead reconciles both sets of evidence before updating the tracker. One accelerator can run the intake and tracker tools independently.

## 1. Check the environment once per batch

These are internal instructions for the agent. Keep user choices in chat and use [private setup](api-setup.md) for credentials. Never delegate commands, setting variables or installing tools to the user.

The agent finds the existing supported Python first. From the skill directory on Windows, the host runs `py -3.12 -I -S -B scripts/migration_preflight.py --request <private-request.json> --clone <source-checkout>`. On **macOS or Linux**, use `python3 -I -S -B` with the same arguments. Always use an absolute path for private inputs outside the accelerator checkout. Invoke packaged scripts with isolated Python. Supply list inputs via JSON arrays or decoded CSV so Windows CRLF never becomes part of a path.

For confirmed [private API profiles](api-setup.md), add only the applicable flags, for example `--source-api-profile sigma=retail` and `--omni-api-profile sales`. Each selected side requires its observed origin to match the request and its profile. Declare only the required names in `credential_names`. The check uses presence only and cannot establish identity or grant access. Keep an approved host secret store or an existing run's `--env-file` workflow when already selected. Do not mix the file flag with profiles or ask for a second file.

The default path uses the standard library. For parser work, the host first runs Start Omni with `--model-parsers` using the intended environment, before requesting access. If this check holds, keep the interview available, explain the missing prerequisite and offer guided setup. Never ask the analyst to run a command. The optional two-parser environment is for work that explicitly calls for PyYAML and SQLGlot. The exact versions and release hashes are in [the parser profile](../scripts/requirements-migration-parsers.txt). Use a single operator-approved Python 3.12 virtual environment for both accelerators. The agent requests approval before creation, package installation or imports. If approved, use the environment's Python with `-I -m pip install --only-binary=:all: --require-hashes -r <absolute-profile-path>`. Then use its Python with `-I -B` and `--model-parsers` to check distribution metadata. This optional profile covers these two parsers only. Other model validation engines retain their own release locks and approvals.

For a live artifact comparison set `source_origin`, `target_origin`, and `target_model_id`. The retained source and target observations must independently report their matching `origin`, and the target observation its `model_id`. A private request declares the credential names needed by the selected connectors. The dotenv reader accepts UTF-8 with or without BOM and literal assignments. It returns selected values in memory. Use a connector's credential store where available. Keep requests and receipts private because user attributes, population fingerprints and principals can be sensitive.

For a LookML repository source, use a dedicated clone with every remote push URL disabled. The operator can set each applicable remote with `git remote set-url --push <remote> disabled://push` inside that clone. Fetch-only updates belong to the operator. Use tracked source files at the recorded commit. The preflight rejects local changes and visible untracked files. Record the source revision alongside the capture. If Git access is unavailable, select `source_mode: retained_capture` and pin the exported source with `source_capture_sha256`. For artifact comparisons provide `source_artifact_sha256s` with the exact baseline dashboard capture for each selected artifact. A single retained dashboard can use its own capture digest for both roles. A LookML clone or a model-only export alone cannot identify which dashboard was compared. Record inherited rules that remain unobserved. A read-only caller that cannot inspect them cannot establish access parity.

Example private request (the two effective sets have been independently observed):

```json
{
  "schema": "migration-preflight-request.v1",
  "source_mode": "read_only_clone",
  "credential_names": [],
  "access_mappings": [{"key":"territory","source":"region_code","target":"region_scope"}],
  "source": {
    "principal_ref":"source-reader","evidence_ref":"source-observation-1","groups":["regional"],
    "attributes":{"region_code":{"value":"north","predicate":"retained source restriction","complete":true,"visible_members":["01"]}}
  },
  "target": {
    "principal_ref":"target-reader","evidence_ref":"target-observation-1",
    "attributes":{"region_scope":{"value":"N","predicate":"retained target restriction","complete":true,"visible_members":["01"]}}
  }
}
```

Use the qualified connector host's `current_principal(role)`, `groups(source_principal)` and `effective_attribute(role, principal, field)` through `migration_preflight.collect(request, host)`, or supply equivalent retained observations. Check the effective populations using the same stable business identifiers on both sides. Include the predicates each identity actually renders. For multiple mappings, each principal's `joint_scope` must include `keys` in sorted logical-key order, `members` as arrays of business IDs in that order, `complete: true`, and the rendered `predicate`. An operator host can supply this via `joint_scope(role, principal, sorted_mappings)`. Equal populations on each separate attribute can conceal different allowed combinations. An unrestricted source and target each need an independent `unrestricted_evidence_ref` with `access_model: confirmed_unrestricted` and an empty mapping list. Capture omissions, mismatched sets and unexpected empty populations block parity. On a qualified Looker read connection, supply `looker_attribute_ids` mapping the selected source attribute names to their native IDs. The packaged collector reads the authenticated `/user` and just those effective attribute values, verifies the observed user ID, and uses the independently measured visible population. Hidden or unset attributes remain unverified. [Looker current user](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/User/me) · [Effective user attributes](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/User/user_attribute_user_values)

For a Git-linked target model, include `model_git.base_branch_present` from the target's repository metadata, or use `--model-git-remote HTTPS_URL --model-git-branch BRANCH` on an approved read-only connection. An inaccessible remote remains unknown. A missing initial branch requires the repository administrator to initialize the configured branch and reconcile Omni readback before retrying a write. For contributors, the optional `--contribution-repository OWNER/REPO` checks the current GitHub CLI account and effective repository permission. If necessary, use the approved account with `gh auth switch` and repeat the check. End-user migrations need no contributor permission.

## 2. Select the batch by header and typed asset ID

Run `scripts/migration_tracker.py scope --csv <sign-off.csv> --spec <scope.json>` with the same isolated interpreter. Select one source instance and one table per invocation. CSV supports UTF-8, UTF-8 BOM, UTF-16 BOM and Windows-1252. Select a non-comma delimiter explicitly. Repeated IDs across different asset types are valid. Duplicate typed IDs or ambiguous headers require correction before scoping.

```json
{
  "columns":{"asset_type":"Kind","asset_id":"Source ID","tier":"Wave","priority":"Sequence","migrated":"Omni link"},
  "tiers":["Launch","Later"],
  "live_topics":["activity"],
  "inventory":[{"asset_type":"dashboard","asset_id":"007","topics":["activity"]}]
}
```

Use numeric priority or specify a `priority_order` list. A nonempty migrated cell counts as tagged unless `tagged_values` is configured. The output explains coverage, overlap and proposed retirement separately. Supply observable freshness/source facts from inventory and an optional marker header with configured values. Retiring an asset is a lead decision.

## 3. Compare and promote

Use the [Looker model workflow](specialists/looker.md) for inherited controls, answered decisions, grant review and grain evidence. Use [model deployment waves](omni-migration-waves.md) to prepare the exact branch request with `omni_native.py wave-plan` and independently recheck a supplied main snapshot or receipt with `wave-assess`. The operator supplies the authorized transport for tenant calls.

Carry the current model target, branch, scope digest, access preflight, source baselines and tile/control IDs into the handoff. Retain each source-query binding in merged results. Apply the source-approved filters, time bounds and access restrictions on both sides. Mark broken sources, stale windows, truncated results and inconclusive comparisons explicitly. A retired or substituted tile retains its original identity.

During branch authoring, extend existing views where appropriate and retain authored, schema and resolved snapshots. The lead checks proposed shared-key additions and current main before approving the exact model operation. After merge, independently read and validate main, then compare all registered waves. Any approved cleanup is a separate operation. Reuse the accepted evidence and the qualified host's direct readback for the final review. No tracker cell is evidence that a merge succeeded.

For delegated work, register child commands before launching them. Retain exit or cancellation evidence for every owned command. Reconcile actual completion before the worker hands off. When recording DMA execution, include the host's `owned_commands` list with each `ref`, terminal `state`, and `evidence_sha256`. For new migration and source-specialist packets, include an explicit empty list when no commands started. The recorder rejects an omitted inventory. An executing or unknown child still owns its work. The coordinator checks the original scope, validation snapshot, diff including removed keys, and counts each tile outcome from the receipts before asking for approval. Include only the applicable design rules, endpoint behaviors and access constraints in each specialist brief. Preserve unknowns explicitly.

## 4. Update and verify the sign-off table

Configure one Excel table on SharePoint or OneDrive. Its four writable roles are the target link, migrated date, correlating Topic and notes. Map whichever roles you need to actual headers. `asset_type` and `asset_id` identify each row. Keep identifier columns as text when leading zeros matter. Use plain-text date cells in ISO format when date readback needs exact text.

To mark migrated assets after release, use `migration_tracker.py plan-after-merge --snapshot <snapshot.json> --request <updates.json> --wave <merge-plan.json> --receipt <merge-receipt.json> --bindings <crosswalk.json>`. The package cross-checks a qualified-host merge, validation, readback and portfolio regression. The `tracker-wave-bindings.v1` crosswalk repeats the tracker target and wave plan digest and maps each typed asset to a dashboard ID and its entire set of registered case IDs in this wave. Review that crosswalk as part of the release. The plan pins all three records for the separately authorized tracker write. A simulated run or an incomplete regression cannot produce a release-tagging proposal.

For ordinary notes or an offline proposal, use `scripts/migration_tracker.py plan-update --snapshot <snapshot.json> --request <updates.json>`. Supply each update as `{"asset_type":"dashboard","asset_id":"007","fields":{"topic":"activity","notes":"Parity reviewed"}}`. The request also needs a `target` with drive, item, worksheet and table identifiers plus the header mapping. A snapshot contains that exact target, `headers` and rectangular `rows` arrays of displayed text. Private plans contain the previous and proposed cell values.

For an actual update, use the existing delegated Graph connection, a persistent workbook session and a host-approved editing window. The operator supplies `authorized_edit(target, plan_sha256)` as a scoped context manager and controls exclusive editing or equivalent concurrency protection. A persistent workbook session alone provides no exclusive lock. Connect the built-in transport and apply only the reviewed plan:

```python
session = GraphSession(delegated_token, workbook_session_id, target, host.authorized_edit, host.write_policy, host.confirm_release)
tracker = GraphTable(session, target)
proposal = tracker.prepare(request)
# The operator reviews this exact proposal and binds its digest in the host.
receipt = tracker.apply(proposal)
```

The host's `write_policy(target)` supplies the independently approved mapping of logical roles to headers and the `release_roles` (for example the migration date, link and Topic). These fields require the evidence-bound route even if a request relabels the header. For a post-merge proposal, `confirm_release(target, plan_sha256, release_evidence)` must independently authenticate the exact original release and asset bindings in the host's trusted record. Recomputing a digest on local JSON establishes integrity only. Each change re-reads the live headers and typed row, verifies the old value, writes one named field, then re-reads the value. On an interrupted write the receipt identifies the cell to reconcile. Resuming the approved proposal skips values already present. Concurrent edits or formula cells stop the update. A missing delegated connector or scoped approval leaves the proposal local. Microsoft documents delegated workbook sessions and range reads/writes. [Workbook sessions](https://learn.microsoft.com/en-us/graph/api/workbook-createsession?view=graph-rest-1.0) · [Read a range](https://learn.microsoft.com/en-us/graph/api/range-get?view=graph-rest-1.0) · [Update a range](https://learn.microsoft.com/en-us/graph/api/range-update?view=graph-rest-1.0)

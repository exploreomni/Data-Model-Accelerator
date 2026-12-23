# Review Looker migration branches

Ask **Review migration branches** on a saved Looker dashboard migration.
Use the [guided entry](../skills/data-model-accelerator/references/start-omni.md#review-migration-branches)
from either accelerator. Confirm the selection and let the authenticated lead
review the read scope. The report is private. Chat shows counts and short
references. An inventory approval grants no cleanup rights.

If the signed-in host is unavailable or its session expires, keep the request
pending. Offer the approved connection for the same account and saved project,
a short handoff for the migration lead, or the option to pause with existing
decisions intact. Draft the handoff in chat only. Leave private identifiers,
branch names, credentials and evidence in the host. A fresh host session must
recheck scope and access before a new comparison or inventory review. Keep
uncertain cleanup on hold for reconciliation. Never repeat the deletion.

### Guided host contract

Use `looker_branch_review.GuidedBranchReview(vault)` in the reviewed host.
An injected transport forces simulation and a matching simulated project.
Reuse the current project, protected profile, authenticated review callback
and private journal used by the saved branch comparison. Supply
`vault.branch_proof(row)` with the evidence below, plus the engagement ID,
current integer UTC `issued_at` and `expires_at` and the exact
`merged_updated_at` revision covered by a merge. Missing or stale evidence
cannot enable cleanup. Keep all working records in the private host.

The host must durably save and read back `branch_report` records by digest,
resolve short references only for the authorized lead and show that lead each
row, owner, age, merge state, drafts and reasons. Merged, idle over seven days,
active, unverified and unrelated counts are exclusive. Keep both reasons
when a merged branch is also idle. Investigate legacy wave names without
trusted ownership. Never infer a merge from a name or from age.

Use a model-wide exclusive `vault.cleanup_lock(model_key)` across every
participating writer and a durable journal shared across sessions. Read the
host's `approval` by exact scope digest. Require a current authenticated lead
decision with a reference. Protect and retain `branch_ticket` and
`branch_attempt` history. Hold invalidates outstanding decisions. After a
fresh review the lead can approve one identity at a time, only if the saved
scope already permits model changes. A report expires after 15 minutes or
when the project expires, whichever comes first.

Run `session.cleanup(reference)` only from the host's separate action after
explicit approval. [Deletion uses the branch name](https://docs.omni.co/api/models/delete-branch).
If exclusive control through readback is unavailable, keep cleanup on hold.
The final check binds the ID, name, current revision and full inventory.
Record intent before sending. After uncertainty, `step('reconcile', reference=...)`
only reads the current inventory. It can confirm absence with all other
branches unchanged. Any other result stays pending for private investigation.
Never automatically retry a request. Refresh the inventory after cleanup.

### Inventory and evidence

A trusted DMA operator can call `LookerWaveClient.audit_branches()` after the
user selects a Looker migration and approves read access to the specific Omni
model. The audit takes no branch or deletion argument. It verifies the profile
identity and connection and requests the selected model with
`include=activeBranches`. It uses GET only. No query, draft action, branch edit
or cleanup runs.

[Omni lists model branches](https://docs.omni.co/api/models/list-models) inside
the parent record. An exact model ID must return one complete record with no
next page or cursor. An unexpected page, duplicate ID or name, foreign branch,
missing inventory or invalid receipt holds the audit. The result covers branches
visible in that response.

## Read the report

Keep the `looker_branch_audit.v1` report and source evidence private. It includes
the model, timestamp, simulation or qualified host mode, counts and a row for
each branch. Share aggregate counts only. Each row records the branch ID and
name, creator ID when available, last change in UTC, wave ID, merge state,
draft count when verified, evidence digest, review reasons and holds.

- A branch enters review only with verified wave ownership and either merge
  evidence or more than seven days since its last change. Exactly seven days
  does not qualify. Missing, invalid and future timestamps cannot establish age.
- A missing ownership receipt leaves the branch unverified, even when its name
  resembles a migration wave. A missing merge state stays unknown. A changed
  name, active drafts or missing draft clearance blocks cleanup.
- No review flag, empty holds list or idle period grants deletion authority.

## Supply evidence and keep cleanup separate

Configure the existing trusted `branch_proof(row)` callback to look up creation
and merge receipts by origin, connection, model and branch ID. Independently
verify provenance, original name and current draft state. Return `None` when
ownership is unknown. For a verified wave return `row_sha256=digest(row)`,
`owner_wave_id`, `creation_evidence_sha256`, `created_name`, optional `creator_id`,
and `merged` as true, false or unknown. A true merge needs
`merge_evidence_sha256`. Supply `draft_count`, `draft_evidence_sha256` and
`drafts_clear` only from a fresh, complete draft check. Digests bind independently
verified evidence. A caller-supplied label or digest alone cannot certify it.

The distinct cleanup operation requires a fresh inventory pin and a separately
authenticated lead grant for the exact branch, including `lead_ref`, operation,
reference and binding digest. The trusted operator must reserve the action once,
hold exclusive control through readback and refuse stale grants. The client
checks ownership, merge, name and draft clearance again. It verifies the exact
branch disappeared and all others remained unchanged. Resolve any uncertain
result through a new read before considering further action.

Run the [offline smoke checks](windows-parity-tests.md#offline-smoke-for-maintainers)
with `GV-2 RT-6` to exercise synthetic inventory, guided decisions and denial cases without contacting Omni.

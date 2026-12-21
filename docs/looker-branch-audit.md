# Review Looker migration branches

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
with `GV-2` to exercise synthetic inventory and denial cases without contacting Omni.

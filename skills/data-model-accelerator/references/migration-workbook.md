# Migration inventory and the first wave

For a [single Sigma pilot](migration-routing.md) coordinated by OAA, keep its existing tracker choice. Let OAA prefill one report on request. Defer any broader inventory and batch planning until review passes or the user asks for a batch.

Reuse the [optional setup choice](start-omni.md#optional-migration-setup). Ask once if the choice is missing. A skip before inventory needs no listing or file. For prefill or an existing tracker, confirm the workspace and approved scope before a read-only source listing or use an approved retained inventory. Capture it once for both teams. Use the coordinator’s normal workbook entry to record the observation and apply the chosen action. Report partial coverage when a connection can open only individual assets.

For a DMA-coordinated run, use `guided_workflow.py migration-workbook --run RUN --action observe` with `--inventory`, `--source-ref` and `--source-evidence read_only_listing` or `approved_retained_inventory`. For a new tracker, use `--action create` and share the private workbook path returned by the helper. For an existing file, use `--action use_existing --tracker EXISTING.xlsx` with the [approved mapping](../../../docs/guided-start.md). Record `--action continue` only if an inventory was already observed. Use `adopt` with the original inputs for a confirmed OAA wave. Send workers only the relevant customer notes for their assigned IDs alongside their reviewed scope.

## What the customer sees

The workbook opens on **Assets**, with a **Start here** guide. The agent fills source platform, asset type, source ID, title, observed usage and known dependencies. The customer fills scope decision, priority tier, order, business owner and optional constraints. Delivery has separate columns for UAT, QA, rework and verified targets. Keep scope decision and QA decision independent. A QA approval does not select an asset for migration.

Return the edited workbook intact. The agent shows the proposed first tier and the held rows, then asks the customer to confirm that specific list. **Migrate** with an accountable owner, a recognized tier and positive order qualifies for consideration. An asset with an existing migration date or ambiguous completion marker is held for review. **Defer**, **Retire**, **Needs review**, blank and unmapped decisions stay out. Retiring a row has no effect on source content. The first wave uses the first configured tier containing eligible assets. Equal ranks stay together and are ordered by typed asset ID for reproducibility. The owner can change ranks before confirming.

## Source and import contract

Keep one register per source platform and instance. Capture only the selected scope using the existing adapter and an approved API, CLI, MCP listing or retained inventory. Follow available pages within scope and record visibility accurately. Keep the native type and exact text ID. Qualify IDs that are local to a parent with that parent’s stable ID. Keep subordinate components for mapping. Omit unavailable usage and dependencies. Use the source capture time. For example:

    {
      "platform": "Tableau", "instance": "example-site", "scope": "Finance project",
      "captured_at": "2026-12-12T12:00:00Z", "coverage": "partial",
      "assets": [{"asset_type": "workbook", "asset_id": "0007", "title": "Weekly demand",
                  "usage": "12 opens in the last 30 days", "dependencies": ["data-source-3"]}]
    }

The standalone tools below are in the skill’s scripts directory. Run them with the isolated Python used for setup and retain their receipts in the engagement. The guided entry does this for you. The commands operate on local files.

    python -I -S migration_register.py create --inventory source.json --output priorities.xlsx
    python -I -S migration_register.py preview --inventory source.json --tracker priorities.xlsx
    python -I -S migration_register.py confirm --inventory source.json --tracker priorities.xlsx --digest <preview_sha256> --confirmation-ref <retained-customer-reply>

The preview lists every held asset and its reason. On confirmation the helper rereads the tracker and checks the exact inventory, customer file and mapping configuration against the reviewed digest. Give workers only the confirmed assets assigned to them. The retained reply records who confirmed the actual list. This scope receipt does not authorize a production write, model change, retirement or UAT acceptance.

For a source refresh use a fresh output filename and pass the generated workbook as `--previous`. The helper retains customer and QA cells, refreshes observed metadata and retains missing assets for review. An existing output file is never replaced. A new scope or a changed decision requires a fresh preview and confirmation for future assignments.

## Adopt a team tracker

Accept a customer’s XLSX, CSV or TSV read-only. Use `--config mapping.json` on preview and confirm. A generated workbook carries its source instance. For an external workbook or text export, explicitly bind the observed source instance. The default XLSX table begins on row 1 of **Assets**. Set `sheet` and `header_row` for another layout. CSV starts with the header record. Headers are matched by text, independent of position, case and extra spaces. For example:

    {
      "instance": "example-site", "sheet": "Inventory", "header_row": 4,
      "columns": {"asset_type": "Type", "asset_id": "Content ID", "decision": "Scope",
                  "owner": "Accountable team", "tier": "Wave", "priority": "Rank",
                  "migrated": "Migration date"},
      "decisions": {"In scope": "Migrate", "Park": "Defer"}, "tiers": ["Pilot", "Next"]
    }

Agree on aliases with the customer. Preserve ID columns as text, especially numeric-looking IDs with leading zeros. An ambiguous header or duplicate typed ID blocks the import. Unmapped formulas and other customer columns stay in the original workbook. When a mapped intake cell contains a formula, use a reviewed values-only copy of that sheet. Use a companion extract if a required scope field is missing. Source-only metadata and QA status can be unknown. The legacy tier scoper remains available for existing trackers. Use the confirmed importer for decision-based workbooks.

## Team updates and handoff

Give each worker the tracker reference, retained source inventory, confirmed wave receipt and assigned typed IDs. DMA supplies model, field and Topic mappings. The Artifact Accelerator supplies document, tile and control mappings. Workers return updates to the coordinator at a material finding, fix, retest or handoff. The coordinator retains them in a private directory shared by the engagement teams. Reuse the same directory and receipt on resume. Each entry is bound to the source instance, typed asset and wave. The coordinator checks current inputs before accepting new updates.

Each JSON update includes `entry_id`, `revision` (begin at 1), `previous_sha256` (null for revision 1), `asset_type`, `asset_id`, `kind`, `team`, `actor`, `at` (an ISO timestamp with offset), a customer-safe `summary` and `evidence_ref`. Reuse a stable entry ID across retries. Link to access-appropriate evidence without embedding credentials or query results.

| Kind | Additional fields | Example use |
| --- | --- | --- |
| note | None | Assumption, decision or handoff note |
| issue | category, status, next_action, candidate_version | Record a bug as open. Record the fix and version as fixed. A different reviewer verifies that version or reopens the issue with retest evidence. Categories are data, formatting, access, behavior and other. |
| mapping | component, target_kind, target_ref, candidate_version, status | Give each source-to-target relationship its own entry ID. Record proposed, mapped, unresolved or superseded. Use an explicit pending reference for an unresolved mapping. |

    python -I -S migration_work_log.py record --directory team-log --wave confirmed.json --inventory source.json --tracker priorities.xlsx --update worker-update.json
    python -I -S migration_work_log.py report --directory team-log --platform Tableau --instance example-site --output qa-handoff.xlsx

Use the same import config for record that was used for confirm. Create the private team directory before recording. Each revision is create-only. A same-content retry returns the retained entry. A conflict keeps the last accepted revision and asks the worker to reconcile. The report produces work history, mappings, open issues and QA summaries. The optional new XLSX is a local companion to the team’s tracker. A source connection grants no tracker write access. The existing release workflow verifies destination URLs and migrated dates, and an attributable business reviewer owns UAT. Shared spreadsheet edits use the existing separate approval and readback rules.

## Optional Looker inventory review

With read access and the customer's agreement, attach a fresh `looker_review` object to the private Looker inventory before preview. Use schema `looker-source-status.v1`, matching `instance`, `scope` and `captured_at`, the target `model_id` and `model_revision`, and an `evidence_sha256` for the retained observation. The collector must verify the source and model captures. Supply `live_topics` only for a complete list and `stale_after_days` only when the customer defines a positive threshold.

In `observations`, identify each row by `asset_type` and exact `asset_id` including leading zeros. Bind the same capture date. Record known `topics`, `source_status` (present, confirmed_missing or unknown), and either `last_used` or a verified `never_seen` flag when known. A distinct `retire_marker` flags an existing recommendation. Use ISO dates in a consistent calendar. Age must exceed the threshold to count as stale.

Review the returned `source_review` with the owner. Missing history stays unknown. Overlap, missing sources and staleness never alter prioritization, authorize retirement or add a row to a wave. Keep the same evidence for resume. Treat a newer capture as a new preview.

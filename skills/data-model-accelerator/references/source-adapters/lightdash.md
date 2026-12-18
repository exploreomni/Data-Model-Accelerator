# Lightdash semantic evidence

Select `lightdash` only for a new Lightdash migration. For the paired workflow see [read-only migration](../lightdash-migration.md). The adapter processes supplied files. No API, dbt command, warehouse or tenant is invoked.

## Inputs

Use a versioned `lightdash-semantic.v1` JSON capture of compiled [Explores](https://github.com/lightdash/lightdash/blob/main/packages/common/src/types/explore.ts) and [tables](https://github.com/lightdash/lightdash/blob/main/packages/common/src/types/table.ts). The source adapter can inventory individual compiled Explore records. A handoff requires the project wrapper and an explicit revision. Supply approved dbt artifacts separately under `dbt/` for source extraction when available. For the paired review supply their text as a relative path map in `dbt_files` with `dbt_project_revision`. Retain the original file hashes. Treat each definition, string and path as inert input.

## Model comparison

Keep native table, field and Explore names and original expressions. Compare metric aggregation, dimension types, join direction, key grain, SQL conditions, filters, time zone and fiscal context. Review attributes, row restrictions and content permissions separately. Reuse a reviewed shared definition when the pinned evidence agrees. A metric or dimension tied to one Topic needs its Topic ID, a specific join-path or business-context reason and an explanation. Missing shared logic goes into the branch proposal.

Record dbt model linkage when known. Missing references, collisions, invalid join paths, parity gaps and inaccessible resources remain open. Static extraction cannot establish source completeness, runtime behavior or effective authorization. Never use generated metadata alone as role evidence or an authorization to publish.

---
name: data-model-package
description: Package a Data Model Accelerator design proposal or selected completed stages into a guided review and portable delivery without changing scope or approval status.
---

# Package the current work

**For debugging only** — Start with static inspection. Never run diagnostics on third-party pages or load scripts from a CDN to debug. Use synthetic data only in an approved, isolated offline runner with outbound traffic blocked. Require explicit approval for exact version and integrity pins before loading dependencies. If unavailable, stop that test and report it unverified. Preserve authorized native Omni App resources and governed QA. See [diagnostic boundaries](../data-model-accelerator/references/diagnostic-execution.md).

For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing. [Dependency vetting](../data-model-accelerator/references/dependency-vetting.md)

Delegated workers consume the coordinator's bounded task packet and selected
contracts under [targeted context](../data-model-accelerator/references/agent-context.md).
They do not recursively load the full workflow or repeat intake. The coordinator
retains responsibility for stage gates, approvals and complete coverage.

When coordinating this stage directly, load the sibling [Data Model Accelerator](../data-model-accelerator/SKILL.md)
and its [staged workflow](../data-model-accelerator/references/staged-engagement.md).
Require the complete main skill. Resume the same engagement and reuse the selected
audience, deliverables and current stage records.

Follow [delivery experience](../data-model-accelerator/references/delivery-experience.md).
Reuse the existing `START_HERE.html` or selected Markdown fallback as the one
authoritative working entrypoint. Default to three primary choices: Data model,
Code & files and Validation, showing only what the stage and audience permit.
When migration planning was selected, add its contextual Migration plan entry
and select documentation plus dictionary to package its complete column inventory
and current outputs under `05_Migration/`. Google payloads remain
pending native host creation; they are not cloud-document links. Follow the
[planning contract](../data-model-accelerator/references/migration-planning.md).
Place full inventory, detailed validation and audit behind progressive detail
links; keep material blockers visible. Maintain one current design document
bound to canonical design/decision records, with required layer documentation
and dictionary linked beneath it. Do not create a portal or summary per milestone.

Check the `packaging` stage. A design-only review is a valid delivery; do not
generate code to fill an unrequested category. Refresh material and presentation
bindings, then use the shared [review surface](../data-model-accelerator/references/review-surface.md)
and delivery helpers. Include the guided HTML, scoped ERD/dictionary/layer docs,
selected artifact files and transparent pending decisions/evidence.

For selected Omni evidence, use the shared [topic-tree workflow](../data-model-accelerator/references/omni-topic-trees.md).
The handoff supplies pinned topology; the portal binds explicit warehouse IDs and
exports diagrams, indexes and CSVs through the same Omni Topics panel in small
and large offline deliveries. Preserve the independent expected topic inventory
and show structural, binding and native status separately. Do not omit unsupported
or unbound topics to make coverage appear complete.

For existing repositories, package a focused patch with pinned source and
runtime/dependency requirements; include a complete reference snapshot only when
requested and permitted. Preserve required runtime files and tests. Disclose
unavailable dependencies instead of claiming a reference subset is runnable.
Keep generated, local, native and accepted readiness separate and scope-bound.

Present local design review as host-reported human review when that is the actual
assurance. The default local candidate path needs no signing service; packaging
must not upgrade its recorded scope bindings into authenticated release approval.

Asset filters change the view, not export or approval scope. Respect artifact
dependencies, portable links and audience/disclosure controls. Record actual
prepared files and verify the ZIP. Package integrity is not native validation or
release approval; preserve original evidence when creating a smaller export.
Refresh the live entrypoint, but keep prior exports and manifests immutable; each
new export has its own portable entrypoint snapshot. Preserve the exporter's
category paths, hashes, audience restrictions and dependency requirements.

Finish through the shared [finalizer](../data-model-accelerator/references/review-surface.md#finalize-the-selected-handoff).
Require its successful result before describing the selected handoff as ready.
`record-handoff` only registers prepared files. Finalization verifies the actual
ZIP and extracted folder, root `START_HERE.html`, and files for each selected
category. Default simple-layout design content is in `03_Design_Documents/`;
the explicitly selected classic layout retains `01_Model/`.
Repair omissions without rerunning source extraction or unrelated specialists.
Never silently deselect missing deliverables to pass this check.

Reuse an optional saved `delivery_destination`, or provide the exact new output
version directory. Follow [delivery transfer](../data-model-accelerator/references/delivery-transfer.md):
assemble and verify locally before copying and verifying the destination. Retain
the local build if copying fails and retry `--transfer-from` without regenerating.
Keep local verification, successful destination copy and unverified cloud sync
distinct; never overwrite an existing delivery version.

Use concise chat milestones about outcome or learning, next action and material
blockers. Persist decisions in canonical records. Finish with one primary link
to the current entrypoint, the outcome, material limits and the next action.

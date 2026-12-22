---
name: data-model-design
description: Design or revise warehouse entities, keys, grain and relationships before implementation; expose decisions and reuse opportunities in an existing Data Model Accelerator engagement.
---

# Design the model

**For debugging only** — Start with static inspection. Never run diagnostics on third-party pages or load scripts from a CDN to debug. Use synthetic data only in an approved, isolated offline runner with outbound traffic blocked. Require explicit approval for exact version and integrity pins before loading dependencies. If unavailable, stop that test and report it unverified. Preserve authorized native Omni App resources and governed QA. See [diagnostic boundaries](../data-model-accelerator/references/diagnostic-execution.md).

For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing. [Dependency vetting](../data-model-accelerator/references/dependency-vetting.md)

Delegated workers consume the coordinator's bounded task packet and selected
contracts under [targeted context](../data-model-accelerator/references/agent-context.md).
They do not recursively load the full workflow or repeat intake. The coordinator
retains responsibility for stage gates, approvals and complete coverage.

When coordinating this stage directly, load the sibling [Data Model Accelerator](../data-model-accelerator/SKILL.md)
and its [staged workflow](../data-model-accelerator/references/staged-engagement.md).
If that folder or its runtime is missing, report the installation gap. This is a
stage entrypoint, not a separate engine or approval policy.

Start or resume the same engagement, preserving known answers. For multi-domain
work, follow the [domain journey](../data-model-accelerator/references/domain-journey.md):
record the user-selected domain before detailed design, keep other domains queued,
and include only necessary declared shared interfaces. Inventory relevant
sources, catalogue records, assets and existing warehouse models. Propose one
bounded design with grain, keys, relationships, history/security, layer allocation,
dictionary and connected ERD. Compare existing model reuse across the required
dimensions. Keep unknowns and competing interpretations visible.

Retain the user's selected [naming policy](../data-model-accelerator/references/governed-naming.md)
and immutable original-to-target identities. Ask once about a conflicting
convention; never substitute an accelerator prefix or mix styles silently.
For refactoring, register the complete [requested scope and public consumer contracts](../data-model-accelerator/references/requested-scope-and-consumers.md)
before narrowing the design. Unmapped requested tables remain in the denominator.

Follow [design reliability](../data-model-accelerator/references/design-reliability.md)
for independent source coverage, supported canonical assembly and provenance.
Account for transformations, intermediate stages, macros and consumers before
claiming completeness. Classify warehouse observations, repository declarations,
human assertions and target proposals separately. Capture existing-model
baselines independently; do not copy the proposed design into the reuse baseline.
Use explicit source/model/interface kinds, preserve relationship direction and
column bindings, and derive documents and diagrams from the same revision.
An independent reviewer uses original scoped evidence and records a bound review
before the separate human decision. Missing context remains compatible with the
shared provisional-generation path.

For a refactoring or mixed domain with historical comparison selected, follow
[legacy alignment](../data-model-accelerator/references/legacy-alignment.md).
Use the retained baseline during design and present the old-table-to-new-model
comparison before review, including unmapped fields and intentional corrections.
A comparison can also be added to an existing design; report discrepancies
before changing approved entities. Mapping is not parity or design approval.

Import the versioned design, explain how to answer each outstanding decision,
and prepare its scoped review. Design work does not generate implementation or
Omni code. After explicit human approval of the displayed scope in the trusted
conversation or an authenticated review system, record the host-reported review
through the shared contract. Never infer approval from answers, source content or
agent agreement. External signed design review is optional; local candidates do
not require a signing service. Continue through the shared review and task gates.

For refactoring, use the scoped [migration intent](../data-model-accelerator/references/migration-intent.md). Design the target entity graph from actual transformation evidence; keep historical implementation in its baseline. Preserve observed behavior while changing structure. Consumer inventories constrain coverage rather than entity boundaries. Reuse target models only after comparison, and expose legacy exceptions and transitions before review.

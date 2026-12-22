---
name: data-model-implement
description: Generate warehouse or framework code for an already reviewed Data Model Accelerator design, preserving existing conventions and scoped task ownership.
---

# Implement the reviewed design

**For debugging only** — Start with static inspection. Never run diagnostics on third-party pages or load scripts from a CDN to debug. Use synthetic data only in an approved, isolated offline runner with outbound traffic blocked. Require explicit approval for exact version and integrity pins before loading dependencies. If unavailable, stop that test and report it unverified. Preserve authorized native Omni App resources and governed QA. See [diagnostic boundaries](../data-model-accelerator/references/diagnostic-execution.md).

For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing. [Dependency vetting](../data-model-accelerator/references/dependency-vetting.md)

Consume the coordinator's scoped [naming contract](../data-model-accelerator/references/governed-naming.md).
Preserve original bindings and approved target names in filenames, refs, aliases,
folders and selected key rules. Check actual outputs; request an explicit override
instead of inventing names. Public contract changes need separate review, while
requested provisional generation remains available.

Use the engagement's `personal_data` register to follow reviewed source-qualified treatment
for each destination. Preserve unresolved treatment in provisional code evidence; do not
invent exclusions, de-identification or active warehouse controls. Explicit exclusions must
be honored, and deployment requires resolved treatment and native control verification.
See [sensitive-field treatment](../data-model-accelerator/references/sensitive-data.md#personal-data-exclusion).

If the user explicitly requests code with catalogue evidence or design review
pending, use [provisional generation](../data-model-accelerator/references/provisional-generation.md).
Record the actual request and author supported draft files now. Keep missing
bindings/definitions visible; the exception is file authoring, not approval or
execution. Otherwise follow the reviewed path below.

Delegated workers consume the coordinator's bounded task packet and selected
contracts under [targeted context](../data-model-accelerator/references/agent-context.md).
They do not recursively load the full workflow or repeat intake. The coordinator
retains responsibility for stage gates, approvals and complete coverage.

When coordinating this stage directly, load the sibling [Data Model Accelerator](../data-model-accelerator/SKILL.md)
and its [staged workflow](../data-model-accelerator/references/staged-engagement.md).
Require that shared folder and runtime; do not recreate missing contracts. Resume
the existing engagement and reuse its answers and current design.

Check the `implementation` stage for selected entity IDs and their dependency
closure. Missing or stale human design review keeps dependent generation blocked;
show the concrete scope and record actual explicit approval from the trusted
conversation or an authenticated review system. Host-recorded review is the
default for local candidates; external signed review is optional. Do not fabricate
reviewer identity or infer approval from a decision-answer file.
After review, assess [development effort](../data-model-accelerator/references/development-effort.md).

For dbt, use the coordinator's selected [runtime contract](../data-model-accelerator/references/dbt-runtime.md)
and upgrade findings. Preserve existing v1 projects, pin new distribution/version
choices, and prepare optional v2 checks/configuration as reviewable candidates.
Do not silently enable every new feature or rescan other specialists' context.

Register or reuse scoped tasks, show the reuse/regenerate/blocked plan, then invoke
the host's actual engineering specialists for runnable tasks. Preserve existing
framework conventions, source identifiers, shared-file ownership and independent
baseline ownership. Record current output hashes and actual execution references.
Supply the scoped [authoring contract](../data-model-accelerator/references/authoring-quality.md)
with explicit model/file bindings, proposed or unresolved definitions, source
provenance and independently established expression expectations. `record-task`
records automatic checks; repair affected findings without suppressing explicitly
requested provisional outputs. Preserve configured model/effort defaults.
Code generation does not authorize project execution, semantic generation or deployment.

Carry the scoped [migration intent](../data-model-accelerator/references/migration-intent.md) into engineering tasks. Generate from target grains, relationships and source bindings. Copied legacy marts or thin wrappers are retained implementation, not evidence of completed refactoring. Record transitions and reviewed exceptions; provisional files remain available while outcome assessment is pending.

For reviewed SQL expectations, add optional [SQL rules](../data-model-accelerator/references/sql-contracts.md) to the same authoring contract. Keep upstream file scope explicit and treat unsupported parsing as a gap. Reuse current receipts; do not run a second full-project scan or reduce the reviewer to mechanical findings alone.

---
name: data-model-validate
description: Validate selected warehouse and semantic candidates in a saved Data Model Accelerator engagement using independent expectations and separately qualified execution evidence.
---

# Validate the selected candidate

**For debugging only** — Start with static inspection. Never run diagnostics on third-party pages or load scripts from a CDN to debug. Use synthetic data only in an approved, isolated offline runner with outbound traffic blocked. Require explicit approval for exact version and integrity pins before loading dependencies. If unavailable, stop that test and report it unverified. Preserve authorized native Omni App resources and governed QA. See [diagnostic boundaries](../data-model-accelerator/references/diagnostic-execution.md).

For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing. [Dependency vetting](../data-model-accelerator/references/dependency-vetting.md)

Delegated workers consume the coordinator's bounded task packet and selected
contracts under [targeted context](../data-model-accelerator/references/agent-context.md).
They do not recursively load the full workflow or repeat intake. The coordinator
retains responsibility for stage gates, approvals and complete coverage.

When coordinating this stage directly, load the sibling [Data Model Accelerator](../data-model-accelerator/SKILL.md)
and its [staged workflow](../data-model-accelerator/references/staged-engagement.md).
Require the complete shared runtime. Resume the engagement, preserve previous
answers and failed evidence, and check the scoped `validation` stage and task plan.

Use the actual independent analyst role and frozen source-derived expectations.
Check grain, fanout, filters, history and semantics. Verify access boundaries
on the results and record any coverage gaps. Run only checks authorized for the selected project
and environment. A host-recorded human design review permits scoped candidate
work without a signing service; it does not authorize executing repository code.

Use the existing lint, native, benchmark, access and assurance contracts. Record
actual task and output references; reuse only current matching evidence. Local
consistency, native compilation, data accuracy, human acceptance and deployment
remain distinct. Do not alter expectations merely to make a candidate pass.

Use [authoring checks](../data-model-accelerator/references/authoring-quality.md)
for supported provenance and structural contracts. `check-task` refreshes evidence
on unchanged registered outputs while preserving their original generation run.
Keep unknown, unsupported and stale results visible; no static percentage or
agent confidence substitutes for independent native/data/security acceptance.

When [legacy alignment](../data-model-accelerator/references/legacy-alignment.md)
is selected, use its validation-case suggestions to scope the existing migration
parity workflow. Supply independent expectations and reviewed scenarios there;
alignment records cannot establish parity or approve execution. Test historical
output grain and attribution as well as totals, and separate intended corrections
from preservation checks.

For dbt, follow the selected [runtime evidence contract](../data-model-accelerator/references/dbt-runtime.md).
Verify executable/distribution/version separately from artifact schema. A native
lint exit code of zero can contain violations; require complete file results.
Keep baseline/strict analysis, metadata checks and independent data tests separate.

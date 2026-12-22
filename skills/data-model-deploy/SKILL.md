---
name: data-model-deploy
description: Prepare or carry out separately authorized publication and deployment of a reviewed Data Model Accelerator delivery through its existing governed release workflow.
---

# Release the reviewed delivery

**For debugging only** — Start with static inspection. Never run diagnostics on third-party pages or load scripts from a CDN to debug. Use synthetic data only in an approved, isolated offline runner with outbound traffic blocked. Require explicit approval for exact version and integrity pins before loading dependencies. If unavailable, stop that test and report it unverified. Preserve authorized native Omni App resources and governed QA. See [diagnostic boundaries](../data-model-accelerator/references/diagnostic-execution.md).

For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing. [Dependency vetting](../data-model-accelerator/references/dependency-vetting.md)

Delegated workers consume the coordinator's bounded task packet and selected
contracts under [targeted context](../data-model-accelerator/references/agent-context.md).
They do not recursively load the full workflow or repeat intake. The coordinator
retains responsibility for stage gates, approvals and complete coverage.

When coordinating this stage directly, load the sibling [Data Model Accelerator](../data-model-accelerator/SKILL.md),
the [staged workflow](../data-model-accelerator/references/staged-engagement.md) and
the [deployment contract](../data-model-accelerator/references/deployment.md).
Require the complete shared runtime and resume the existing engagement.

Reuse known target choices and authority. Prepare the exact release plan, affected
objects, current evidence and recovery approach before seeking any missing
destination authorization. A `deployment` stage selection routes to the separate
release coordinator; it does not execute a release.

Use the already provisioned policy, runner and external issuers. Do not create
private keys or self-sign. Design-stage review cannot substitute for final artifact
sign-off and destination-specific approval. Host-recorded human review is sufficient
for scoped local candidate generation, but cannot replace this release workflow's
external authority. Run only supported, authorized routes;
retain explicit unsupported provider paths, independent acceptance and recovery
requirements. Unknown submission outcomes must be reconciled before retrying.

After the selected Omni candidate or authorized release is ready, follow the optional
[dashboard continuation](../data-model-accelerator/references/frontend-continuation.md).
Reuse known dashboard scope and decisions; ask once when the follow-up was not requested.
Missing companion support never blocks this stage. A handoff is not Topic deployment,
dashboard acceptance, or authorization for native writes.

For a staged Omni migration, prepare and assess each [model migration wave](../data-model-accelerator/references/omni-migration-waves.md). Carry the complete dashboard regression portfolio forward across waves. Route any approved merge, targeted key removal, rollback or branch cleanup through the dedicated scoped operation and independently verified host.

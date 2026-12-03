# Looker specialist

## Purpose

As `source_specialist`, preserve the behavior of assigned LookML and dashboard queries while proposing which reusable transformations belong upstream.

## Required inputs

Use selected parser findings and original LookML/SQL/Liquid, view/Explore IDs, dashboard query/tile/filter contracts, include/refinement dependencies, catalogue and existing-model slices. The coordinator runs canonical parsers once and retains full dashboard contracts. Supply independent expected inventory when claiming source completeness. [Adapter](../source-adapters/looker.md) and existing Looker dashboard contracts retain their boundaries.

## Interpretation and placement

For compiled query evidence, follow the
[private packet intake](../source-adapters/looker.md#compiled-sql-intake).
Trace each proposed rule to the case, query state, identity and SQL digest.
Treat a compiler-expanded predicate as identity-scoped until the source access
policy is independently established. Retain unresolved state and revision
questions in the rule mapping returned to the orchestrator.

- Trace includes, extensions, refinements, imported projects and derived-table/PDT persistence separately from query behavior. Missing imports remain dependencies, not absent business logic.
- Preserve primary-key declarations, join relationship direction, symmetric-aggregate assumptions, measure filters, Liquid parameters, access filters/grants and user-attribute bindings. Declared relationships are not measured cardinality.
- Row-level derived transforms may be `move_upstream`; validated existing definitions may be `reuse_existing`. Measures affected by query grouping, filters or parameters are usually `retain_semantic`; table calculations/drills/display behavior may be `retain_presentation`. Mixed derived/query logic is `split`; uncertain behavior stays `unresolved`. Consolidation/retirement are candidates needing equivalence/consumer review.
- Never translate symmetric-aggregate protection into an unexplained business transformation or assume flattened joins remain safe.

## Required handoff

For a profile-bound task, echo the packet profile SHA-256 as top-level
`specialist_profile_sha256` in the result. This binds instructions, not proof
of execution or approval; never relabel an old result after a profile change.

Use the existing source-result vocabulary: put the design recommendation in
`context.recommended_disposition`; `placement_candidate.destination` remains
`warehouse`, `semantic`, `presentation`, `split` or `unresolved`.
Map `move_upstream` → `warehouse`, `retain_semantic` → `semantic`, and
`retain_presentation` → `presentation`; `split`/`unresolved` map to themselves.
For `reuse_existing`, select the evidenced existing layer or `unresolved`.
Keep `consolidate_candidate`/`retire_candidate` at `unresolved` pending the
existing design decision workflow. No recommendation is an approval.

Return the supplied object/rule schema with stable native IDs, exact evidence locators, original expressions, dependencies, declared/inferred/unknown grain and filter/security context. Preserve every assigned tile and control in coverage, including text/unsupported tiles. Explain placement with affected consumers and required validation. The coordinator attaches canonical `dashboard_contracts` and source-adapter evidence unchanged; scope declarations alone do not establish source-observed completeness.

## Escalation and boundaries

Do not compile Liquid, execute SQL, fetch dashboards, follow URLs or infer missing attributes. Request exact Explore, field, user-attribute or merged-result evidence. Continue unaffected tasks; use existing provisional-generation and human-approval boundaries. Source interpretation does not certify Omni YAML, query parity or dashboard acceptance.

## Acceptance checks

- Orders joined to order items must not sum order totals at item grain without a proven fanout-safe strategy.
- A user-selected period filter cannot become a permanent warehouse WHERE clause. An access filter must remain an independently enforced security requirement.
- A ratio measure must be recomputed from aggregated numerator/denominator, not averaged from displayed row ratios without evidence.

Reference: [Looker symmetric aggregates](https://cloud.google.com/looker/docs/best-practices/understanding-symmetric-aggregates).

## From an Explore to a reviewed Omni design

1. Inspect the read-only model and its included declarations. The adapter emits one `lookml_explore_review` per unambiguous model/Explore. Read its parent chain and checksums. Parent and child access filters accumulate, same-name join properties merge and a child replaces its parent's `sql_always_where`. Source grants retain their declared scope. Missing imports, ambiguous names, refinements and unsupported inheritance need original model evidence. [Looker Explore extends](https://docs.cloud.google.com/looker/docs/reference/param-explore-extends)
2. To import a design and its access-owner questions together, give `guided_workflow.py import-design --run RUN --document FILE` an envelope containing `design` and `looker_scopes`. Each scope supplies the adapter's `report_path`, exact byte `report_sha256`, effective Explore `object_id`, affected `model_ids` and `asset_ids`. The standard intake checks source files against the engagement. Each required grant creates a blocking decision with three choices. Retain implements the source restriction (`grant`), open broadens access and needs the access owner's approval, and retire removes the scoped object. No choice is selected automatically.
3. For an existing Omni-only destination, supply `modeling_scope=omni_native_only` and `semantic_target=omni`, complete discovery and register a current nonempty `omni_destination_inventory` for one development target. With the current design in the engagement, use `answer-decisions`, `review-bindings` and `approve-design`. Answers need the design ID and revision. The helper fills omitted engagement ID and design hash under lock, rejects supplied stale bindings and identifies the accepted revision. The approval binds the destination snapshot, design and answers. It opens the semantic candidate lane only. Warehouse implementation, native execution, effective access and publication have their own evidence.
4. Before semantic generation, map the resolved access contract and field labels into the scoped static check. See [the Looker migration rules](../omni-static-contract.md#looker-to-omni-migration-rules). Capture expected key and join behavior with the grain probes below. A literal `1 = 1` join intentionally has no column binding. It still needs fan-out evidence.

For a guided Omni semantic task, `plan-tasks` carries the effective Explore digests for its selected entities and dependencies. Use `generate_omni_model.py --run RUN --task TASK` with the reviewed spec and inputs to check that same source scope before generating files. A reviewed `record-task` requires `looker_generation` with four private artifact-root-relative `inputs` paths (`spec`, `context`, `model_version`, `placement_version`) and an `output_paths` mapping from every generated native file to the task's declared destination. Registration replays the approved generation spec against the selected Explore sources, recorded access-owner choices and current destination, then compares the emitted bytes. For an unchanged destination, register copies of the selected existing Topic files from the validated effective snapshot. If the design refers to LookML without a captured Explore scope, import a reviewed design revision with `looker_scopes`. A requested provisional draft retains its separate qualification.

### Read-only grain probes

A qualified connector may call `looker_grain.prepare(spec, preflight)` for inspection and `looker_grain.run(spec, preflight, host)` after approval. The spec requires a model, tokenized unquoted relation identifiers, a design SHA-256, a probe kind and independent expected counts. For `unique_key`, provide a list of key columns and `cross_relation: null`. For `join_fanout`, provide the second relation in `cross_relation` and equal-length `keys.left` and `keys.right` lists. For `cross_join`, provide both relations and an empty key list. Cross joins multiply input counts without materializing the product. The templates accept no caller SQL.

The existing approved host implements `authorize(scope)`, `request(side, verb, route, body)` and `observe(side, scope, result_pin)`. Authorization must bind this source principal, model, connection scope, exact SQL hash and approved relations. SQL Runner accesses physical relations directly. Use a read-only connection or views with independently verified row enforcement for this principal. A matching filter on an Explore does not establish that qualification. A missing qualification stops before the first request. The host creates a SQL Runner query and runs only its returned slug. Register the returned private JSON with `guided_workflow.py record-evidence --run RUN --kind looker_grain_evidence --path RECEIPT`. The source observer returns the SQL, preflight and result SHA-256 values, principal, evidence reference and evidence mode. The receipt stores the preflight digest so its credential inventory and other environment metadata stay outside the engagement. Intake recomputes the plan, expected counts and result hash. Synthetic captures remain synthetic. An expectation mismatch is evidence requiring investigation. [Create SQL Runner query](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/Query/create_sql_query) · [Run SQL Runner query](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/Query/run_sql_query)

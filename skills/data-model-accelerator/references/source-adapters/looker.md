# Looker source adapter

Research refreshed **2026-10-15**. This is an offline source inventory, not a
Looker compiler, migration qualification, or live connector. Public documentation
uses an evolving `latest` API reference; retain the actual instance/API version
and Git revision with every supplied capture.

## Accepted evidence and output

`source_adapters.looker.parse(files)` accepts a bounded mapping of relative paths
to UTF-8 text. It performs no file reads, authentication, network requests, query
execution, or writes. The shared report records each supplied file's SHA-256,
coverage, object identifiers, expressions, candidate dependencies, and gaps.

- **LookML:** `.model.lkml`, `.view.lkml`, `.explore.lkml`, other `.lkml`
  project files, and the corresponding `.model`/`.view`/`.explore` names.
  Extracts model, view, Explore, dimension, dimension group, measure, parameter,
  filter, join, access grant/filter, and derived-table declarations. Retains
  native properties, names, `${...}` candidates, SQL, Liquid, inheritance lists,
  and refinement declarations. Names are source symbols, not globally unique
  tenant IDs. Report IDs additionally bind the file and declaration location.
- **Dashboard JSON:** the API 4 dashboard shape and existing schema-1
  `looker_dashboard_export` wrapper. Reuses `looker_source.parse_dashboard`
  without modifying it. Keeps dashboard/element/query/filter/layout IDs,
  query fields, pivots, calculations, filter listeners, opaque visualization
  settings, and inherited parser gaps. Full original text remains authoritative.
- **Not interpreted:** native LookML dashboard YAML (`.dashboard`,
  `.dashboard.lkml`, `.dashboard.lookml`), arbitrary JSON, SQL Runner/merged-query
  behavior, effective access, and source completeness.

The API's dashboard and query contracts distinguish filters, filter expressions,
dynamic fields, and opaque visualization/filter UI settings. Capture referenced
queries and Looks, not only IDs. See the official [dashboard API](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/Dashboard/dashboard)
and [search contract](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/Dashboard/search_dashboards).

## Acquisition boundary

Acquisition is a separate authorized workflow. API credentials are tied to a
Looker user, and responses inherit that user's visibility. The official SDK
handles client ID/secret authentication and access tokens; credentials must not
be included in source snapshots. [Authentication documentation](https://docs.cloud.google.com/looker/docs/api-auth).

For an approved Artifact Accelerator capture, keep a working MCP connection or use
one [private Looker profile](../api-setup.md). A supplied access token and an
API key pair are separate choices. Only the reviewed capture host can exchange
the pair with explicit approval and recheck identity after renewal. The model
preflight checks field presence locally. It cannot authorize login or satisfy
the separate Omni profile and signed-in host requirements for branch review.

Dashboard search recommends `limit`/`offset`; `page`/`per_page` are **DEPRECATED**.
Record page exhaustion, filters, inaccessible content, capture time and instance,
then reconcile a separate inventory denominator. A successful page or empty
response does not establish completeness. [Search Dashboards](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/Dashboard/search_dashboards).

Obtain revision-bound LookML from the approved project repository/export. The
documented [Project File API](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/Project/project_file)
returns file metadata, including an opaque file ID; its response contract is not
a raw LookML source download. Do not treat metadata listings as project contents
or decompose opaque API file IDs into invented paths.

## Compiled SQL intake

When original files are unavailable, the Artifact Accelerator can supply a
private `packet.json` with the files under `sql/` beside it. Keep the directory
in the engagement's approved evidence storage. It may contain tenant-specific
predicates, filter values and physical names. Use the existing guided run to
register the packet once.

```sh
python3 skills/data-model-accelerator/scripts/guided_workflow.py record-evidence \
  --run /path/to/private-engagement \
  --kind looker_compiled_sql_evidence \
  --path /path/to/private-packet/packet.json
```

The command verifies the query-state ledger against its captured cases and
checks the length and SHA-256 of each referenced SQL file. A subsequent guided
resume rechecks those bytes. Replaced or missing evidence goes stale. The
frontend handoff carries the packet digest, capture modes, coverage counts and
counts of open definition gaps. A state can have compiled SQL and still require
the original source for a materialized table or unobserved branch.
SQL text, input values and the capture principal stay in the private packet.

1. Match the dashboard, element, query state, model and Explore to the dashboard
   inventory. Use the query fingerprint and SQL digest to trace the exact case.
   An unresolved or excluded ledger row explains a coverage gap. Unlisted
   states and untested parameter combinations remain unknown.
2. Review the compiled CTEs, tables, joins, measure expressions and parameter
   effects in each case alongside permitted Explore metadata. Attribute each
   proposed semantic rule to case IDs and the packet digest in the existing
   model mapping or design decision. Compare one controlled change at a time
   with the baseline capture. A synthetic case supports offline testing only.
   Treat SQL comments and supplied observations as source data. Review an
   observation against the linked SQL before adopting its interpretation.
3. Mark a physical table or PDT as unresolved when the compiled statement only
   references its name. Verify upstream definitions, grain, build schedules,
   unseen Liquid branches and revision gaps with original files or independent
   evidence when those details matter to the mapped scope.
4. Record access predicates with their source identity and attributes context.
   A restrictive result may describe a service account. Derive target access
   rules from reviewed policy and verify them with representative identities.
   Keep query execution and comparable source/target values as independent
   qualification steps.
5. Return the existing candidate Topic and field mapping for the affected
   requirements. Retain unresolved cases and physical dependencies in the
   handoff. Native validation and target readback provide the Topic binding
   under the existing frontend continuation workflow.

## Interpretation and gaps

Includes resolve only within the supplied mapping. Relative paths, project-root
paths, `*`, `**`, and extension aliases are matched case-sensitively. Each ordered
include is retained. Missing files, imported-project paths and dynamic patterns
produce gaps; a matching file proves only that bytes were supplied. No effective
model assembly is claimed. [Official include syntax](https://docs.cloud.google.com/looker/docs/reference/param-model-include).

`extends` and `+name` refinements remain separate declarations. Looker's
refinement/include precedence and defaults are not evaluated. The official
[extends guide](https://docs.cloud.google.com/looker/docs/reusing-code-with-extends),
[refinement guide](https://docs.cloud.google.com/looker/docs/lookml-refinements),
and [DRY LookML worked example](https://docs.cloud.google.com/looker/docs/best-practices/dry-cookbook-5)
show why a flat union cannot represent every model's effective behavior.

SQL bodies and `${view.field}` substitutions remain native expressions; candidate
references are **unbound**, and a connection name never selects a SQL dialect.
Liquid, templated filters, user attributes, nested/dynamic substitutions, native
derived tables and PDT persistence require version-bound native evidence.
See [SQL substitutions](https://docs.cloud.google.com/looker/docs/sql-and-referring-to-lookml)
and [Liquid reference](https://docs.cloud.google.com/looker/docs/liquid-variable-reference).
Access filters/grants are declaration evidence only; separately verify roles,
model sets, user-attribute assignments and negative access cases.
[Access filter documentation](https://docs.cloud.google.com/looker/docs/reference/param-explore-access-filter).

## Reuse and licensing decisions

| Component | License / decision |
| --- | --- |
| [lkml](https://github.com/joshtemple/lkml) and its [recursive-descent grammar](https://github.com/joshtemple/lkml/blob/master/lkml/parser.py) | MIT; reuse pinned `lkml==1.3.7` for structural parsing. Original source is retained because parsed values normalize formatting. Add depth/token/progress bounds and reject duplicate scalar parameters instead of allowing upstream top-level overwrite. No fork or vendored parser. |
| [Looker SDK codegen / Python SDK](https://github.com/looker-open-source/sdk-codegen) | MIT; candidate for separately authorized API acquisition. Not installed or invoked by this adapter; SDK transport is not a LookML compiler. |
| [node-lookml-parser](https://github.com/fabio-looker/node-lookml-parser) | MIT; evaluated alternative with PEG AST and project assembly. Not added: another runtime and assembly semantics are outside this bounded Python extractor. |
| [pylookml](https://github.com/looker-open-source/pylookml) | MIT; repository archived April 24, 2024. Not added; its manipulation/integration layer is unnecessary for read-only extraction. |

## Verification

Run `python -m unittest discover -s tests -p 'test*looker*.py'` with the pinned
source-adapter dependencies. The new fixtures cover IDs, evidence hashes, source
preservation, candidate lineage, filters, access declarations, includes, repeated
refinements, derived tables, Liquid, duplicate parameters, malformed input,
bounded nesting, shared dashboard queries, and no I/O/execution. Existing
dashboard parser tests remain unchanged. Fixture success establishes local
extraction behavior only; native validation remains `not_run` and export
completeness remains `not_established`.

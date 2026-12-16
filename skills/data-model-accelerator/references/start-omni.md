# Start Omni

Use this same guide from either accelerator. One host assistant owns the conversation. If both entries load, greet once, check once and use one set of answers. This guide applies to accelerator requests only. Leave maintenance, unrelated chat and other projects alone.

## 1. Welcome and understand the goal

For “Start Omni”, “help me get started” or an unclear first visit, show this once.

> Welcome to Omni Accelerators. What would you like to do?
>
> 1. Take a guided tour with sample data
> 2. Lift and shift an existing BI environment to Omni
> 3. Refactor your environment before migrating
> 4. Create a new Omni artifact
>
> Pick a number or describe your goal in your own words.

Show **Resume saved work** only for known prior work (`--saved-work`). Interpret numbers only against the menu the person actually saw. In an older session, choice 3 can mean a standalone refactor and choice 5 can mean resume. When the menu is unknown, clarify the goal in words. Skip the menu for a clear goal. Ask one missing question at a time. Never ask the user to choose an accelerator. Preserve the original request, scope and constraints.

- **Lift and shift** selects `--intent migration` and preservation. Honor an explicit redesign request. For a general migration, resolve the treatment using the existing workflow.
- **Refactor before migrating** selects `--intent pre-migration-refactor`. Start with a read-only review of shared logic and affected reports. Keep the owner and the original behavior baseline. Carry only approved findings into migration under that same project. Do not automatically change a shared definition or begin delivery.
- **Standalone refactor** still uses `--intent refactor`. Keep it out of migration intake. An explicit new model request uses `--intent net-new --focus models`, and a focused repair uses `--intent repair`.

- **Tour** stays in chat. Use a fictional sales report with $900 sales and $100 refunds. For a migration, show the source calculation and a matching Omni result of $800. For a refactor, show two reports reusing one net sales field and compare both with the original. Explain these are illustrative expectations. Offer to try their own example. Do not open customer data, create files, connect, install or treat sample answers as approval.
- **Resume** takes precedence for an existing run, continuation, saved intake or scoped handoff. Read the original run with its pinned copy. Recover its latest valid stage, coordinator, method, scope, destination, wave and decisions. Continue there. Keep the existing continuation and dispatch rules, including prepare-only. Ask for a location only if missing. Never initialize a replacement because setup changed.
- **Build new** follows the existing model or artifact workflow. An existing data source or Topic alone does not imply migration. A focused fix stays with its current owner. Keep the existing surface and design choices. Skip joint assessment, migration workbooks and migration prompts for both paths.

## 2. Check the selected copies

For real work, confirm which trusted files the host is using. Reuse a current check in this session. Run the selected primary skill’s local helper using approved Python, with the actual intent. Example for an approved workspace containing both conventional repository folders, from either primary skill directory on macOS or Linux

```sh
python3 -I -S -B scripts/accelerator_start.py --host codex --intent migration --workspace "/absolute/workspace"
```

On native Windows use PowerShell and the approved local interpreter, for example

```powershell
py -3 -I -S -B .\scripts\accelerator_start.py --host cursor --intent refactor --workspace "C:\OmniWork"
```

When running the selected script by path from the parent of both conventionally named checkouts, the helper can find both there without an extra flag. Use `claude_code`, `codex`, `cursor` or `unknown` for the actual host. For co-installed skills omit `--workspace`. For separate or renamed copies pass `--companion-root` with the approved peer **skills directory** instead. Only use trusted workspace paths selected by the user or host. Use `--reference-root` and optionally `--companion-reference-root` for available trusted release skills directories. Keep reference files separate from candidates. Use `--focus models` or `--focus artifacts` only for an explicit scope.

To diagnose an older or incomplete install, run the helper from a trusted checkout with `--inspect-root "/path/to/installed/skills" --companion-reference-root "/path/to/other/checkout/skills"` and omit intent and workspace. This compares against the trusted checkout and its selected companion without executing the installed files. Recheck from the selected working copies before starting.

Before a long interview, check the whole requested task once. These are assistant steps. Do not ask users to run commands or select a repository.

- Identify the active host and its loaded paths. Compare the returned revisions when available, entry compatibility and exact skill hashes against the approved pair. Use a trusted reference for installed copies or where release identity matters. Matching startup scripts alone only prove entry compatibility. Keep the original pins on resume.
- For new work use the approved workspace as the parent. When permitted, select an existing unsynced local parent automatically and pass `--work-parent`, for example the approved local application data directory on Windows if Desktop is redirected. Never relocate a saved project. The owning workflow creates its own private child. Check the actual workspace with both workflows where relevant.
- Pass `--need` once per required operation in order. Options are `source-read`, `omni-read`, `query`, `render`, `model-update`, `dashboard-write`, `app-write`, `publish` and `engineering-release`. Leave out live source reads for retained files and writes for a review. Use `--route offline` for offline work. Respect any explicit route. Report only observed capabilities with repeated `--observed`, such as `mcp:omni-read`, `cli:query`, `api:source-read` or `runner:render`. Check any required parser, browser, time zone data or signed runtime separately with the owning workflow. Do not activate dependencies to probe them.
- On Windows, record a qualified runner for each required query, model update, dashboard or App write, publication and engineering release. For an explicit connection, report both observations, for example `--route mcp --observed mcp:query --observed runner:query`. An observed connection alone cannot run an operation. Keep the chosen route on retry.
- For managed pairs, supply the host's reviewed `--release-manifest` on new joint work. Retain a separate copy with the engagement. Use its original `--project-manifest` on resume even after a rollback. Keep independent builds, tours and existing unpinned projects on their existing paths. Use `--diagnostic` for a shareable summary without locations or input values.
- Read `setup.task.first_hold` before starting. Explain the first missing prerequisite, what can be produced locally and the single recovery action. Recheck after a fix using existing answers. Observation never establishes access, native support or permission to write. Run the operation's own checks and obtain necessary approvals separately.

- **Ready** means required local files were found. Without a reference, release equality is unknown. Verify the loaded entry against the chosen copy. Follow each selected package's own workspace, dependency, access and operation checks before use. A local result never verifies a native integration.
- **Missing or incomplete** means identify the affected package and missing items. Offer to point the assistant to an existing complete copy or open a separate approved checkout. Continue independent work with available evidence. Mark the missing review pending.
- **Drift or blocked** means show the conflicting paths or differences, preserve edits and retry with the intended compatible copy. Never combine files across releases or silently upgrade an active project.
- If Python, the helper or host access is unavailable, say what could not be checked. Continue the welcome, example or planning in chat. Ask only for the missing prerequisite of the next operation. Never install, activate, change permissions or request secrets as part of welcome.

A missing companion does not block a standalone task or invalidate a saved run. Keep the original coordinator. Never substitute an importer, connection, target or new project to bypass a blocker.

## 3. Identify the source and confirm read access

Only use this section for migrations, including refactoring before migration. Reuse the named source or saved selection. If unknown, ask **“Which BI platform are you moving from?”** Show the entire `interview.choices` catalog and accept free text. Use these groups if the helper is unavailable.

- **BI tools and reports** include SAP BusinessObjects, IBM Cognos Analytics, Crystal Reports, Domo, Hex, Looker, Metabase, MicroStrategy / Strategy, Periscope / Sisense CDT, Power BI, Power BI paginated, Qlik Cloud / Sense, Sigma, SSRS, Tableau, ThoughtSpot and WebFOCUS.
- **Model and data sources** include BigQuery, ClickHouse, Coalesce, Databricks, dbt, Microsoft Fabric, MotherDuck, Redshift, Snowflake and SQL Server / T-SQL.
- **Other or unsure** accepts the person's description. Preserve it in the project and use reviewed evidence until the correct adapter is identified.

The list identifies source types. Some paths require supplied exports or model evidence. Do not limit it to installed connectors, special destination rules or example platforms. Naming a source never selects an importer or destination.

### Host steps

1. Supply `--source PLATFORM` when known. Inspect the host's real MCP tools and nonsecret account labels for both that source and Omni before asking for setup. Check a selected CLI or other approved route where applicable. Never discover accounts through a data call. Identify the exact operations each connection exposes. Report an empty account list for an inspected side without matching tools. An omitted side still needs inspection.
2. Provide account metadata through the host's in-memory `start(..., connections=...)` or pipe one bounded UTF-8 JSON object to `--connections-stdin`. The fictional example below shows the shape. Use short public aliases only. Keep raw tool responses, URLs, emails, credentials and private values out of the input. Use `--diagnostic` for a shareable check.

```json
{
  "source": {
    "accounts": [
      {"id":"s1","platform":"sigma","label":"Retail · Analyst","route":"mcp","operations":["source-read"]}
    ],
    "api_available":["source-sql"]
  },
  "omni": {
    "accounts": [
      {"id":"o1","platform":"omni","label":"Sales sandbox · Builder","route":"mcp","operations":["omni-read"]}
    ]
  }
}
```

3. Present the returned `interview` question, one at a time. Keep the other side's choice when changing one account. For multiple accounts, set the affected side's `selected` map by operation and ID, for example `{"source-read":"s1"}`. Give each distinct account and organization/environment a stable nonsecret ID. Include an optional public `scope` alias when needed to distinguish workspaces. Use the actual host labels. Never substitute the example.

> I found Sigma for Retail · Analyst and Omni for Sales sandbox · Builder. Are these the right accounts, and may I use both for read-only checks?
>
> Use both · Change source · Change Omni · Set up another method

4. Only after explicit consent, retain the real answer in the host and place the corresponding `interview.operations[OPERATION].consent_key` in that side's `consent` map, keyed by each confirmed operation. This hash only detects stale answers. Verify the actual account, organization, environment and scope using the authorized connector before relying on it. Then report account `identity` as `verified`, `unknown` or `mismatch`. Keep unknown access unverified and hold a mismatch for that side. The host must recheck all grants before use. These prompts grant no authority to inventory assets, execute queries, transfer files, import, change a model or publish.
5. Keep `--route` as the default. Use `--source-route` or `--omni-route` for one side and repeat `--operation-route OPERATION=ROUTE` for exact exceptions. Global offline mode stays offline. Request `--need source-definition`, `--need source-lineage` or `--need source-sql` only when required. SQL here means obtaining existing text. Query execution requires its own approval. Record only confirmed alternatives in `api_available`. When MCP covers the requested operation, skip API setup.
6. Explain a missing operation and its impact before offering an API. For example, “I can list these workbooks, but this connection doesn’t expose their underlying SQL. Would you like to add API access for this step, continue with current access, or provide an approved export?” After explicit opt-in, use `--operation-route source-sql=api` and follow [API setup](api-setup.md). Keep the source and Omni MCP selections in place for other reads. If declined, carry `"declined_api":["source-sql"]` on the affected side. Retain the gap and continue independent work. Recheck only after a relevant change.

Once access is confirmed, use the coordinator's inventory and prioritization workflow. Ask separately **before** listing assets or prefilling a tracker. A known asset, an existing tracker or a prior scope decision should not trigger a second interview.

## 4. Work together on migrations and refactors

For these two intents, tell the user **“I’ll check the model and the reports that depend on it together. I’ll show what we can reuse, what might change and what needs your decision.”** Use the same scoped evidence for both reviews. Follow the selected coordinator’s SKILL.md for the actual engagement. Load the companion’s returned review instructions without restarting intake. The startup helper prepares instructions. The host performs the reviews, using the returned references from both ready skills. Follow each skill's data-handling and review requirements. Read only relevant, approved material. Use the same conversation when separate workers are unavailable. If delegated, share minimum permitted context, wait for completion and check the evidence before reporting. File presence and a plan do not count as completed reviews.

- **Migration** — for a report, workbook, dashboard or App, OAA coordinates. For a model migration DMA coordinates. Keep a named coordinator. Preserve the requested method and explicit scope. OAA maps source behavior, controls and expected results. Use the existing `analyst_project.py migration-assess` for a compatible capture, or `analyst_project.py plan --project PROJECT` on an existing artifact project. Follow the source-specific workflow when no capture exists. DMA checks grain, fields, joins, filters, reuse and access. Reuse verified matches immediately. Ask for missing evidence once. For an OAA-owned mismatch, pass its bounded `migration-gap` to DMA's `assess-migration` where available. Return only named gaps to the original run. Model changes require their own scoped decision. Follow both migration-routing references, existing source rules and confirmed wave. An available BI Importer never chooses the method.
- **Refactor** — DMA coordinates shared model work. OAA coordinates explicit artifact-only changes. Compare dependencies and consumer behavior before changing definitions. Use DMA's `joint-assessment --run` on a guided run and OAA's refactor impact review. Return findings to the existing owner. Keep a standalone refactor out of migration intake, trackers and surface selection. For a pre-migration refactor, resume the migration with the approved findings once review is complete. A model-only scope includes downstream impact assessment, with no artifact build. Use the existing `enhancement` mode for approved artifact-only edits.
- For mixed requests retain one owner for the requested outcome and both reviews. Preserve earlier confirmations and reviewed handoffs. Use the existing project plan or guided status to track findings. Present one summary of what matches, affected consumers, missing proof and the next decision. Never open a second intake, widen scope, approve work or dispatch a live write from startup.

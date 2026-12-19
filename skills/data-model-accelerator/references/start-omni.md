# Start Omni

Use this same guide from either accelerator. One host assistant owns the conversation. If both entries load, greet once, check once and use one set of answers. This guide applies to accelerator requests only. Leave maintenance, unrelated chat and other projects alone.

## 1. Welcome and understand the goal

For “Start Omni”, “help me get started” or an unclear first visit, show this once.

> Welcome to Omni Accelerators! I can help you move reports, simplify calculations or build something new. What would you like to do?
>
> 1. Show me around with sample data
> 2. Move my existing reports to Omni
> 3. Clean up my data and reports before moving them
> 4. Build something new in Omni
> 5. I'm not sure. Help me decide.
>
> Pick a number or describe your goal in your own words.

Append **6. Resume saved work** only for known prior work (`--saved-work`). Interpret numbers only against the menu the person saw. In earlier menus, 3 could mean a standalone refactor and 5 could mean resume. When the menu is unknown, clarify the goal in words. Skip the menu for a clear goal. Ask one missing question at a time. Never ask the user to choose an accelerator. Preserve their request, scope and constraints.

- **I'm not sure** (`--intent unsure`) stays in chat. Ask “What would you like to be easier for your team?” Use their answer to recommend one next step. Bringing a report from another tool is a migration. Inconsistent numbers before a move suggest a cleanup review. A new question suggests a new build. If they are exploring, show the sample. If they just want to fix something in Omni, follow the existing repair or refactor path. Confirm an ambiguous recommendation before proceeding. Do not connect, create files, or repeat the menu.
- **Move my reports** selects `--intent migration`. Keep a request to reproduce the original as preservation. Honor explicit redesign. For one report, ask for its name or link **first**, before asking about accounts, formatting or tracking. Reuse any selection the user already gave. If the treatment is still unclear, ask whether to keep the report as it is or improve its design before choosing a delivery path.
- **Refactor before migrating** selects `--intent pre-migration-refactor`. Start with a read-only review of shared logic and affected reports. Keep the owner and the original behavior baseline. Carry only approved findings into migration under that same project. Do not automatically change a shared definition or begin delivery.
- **Standalone refactor** still uses `--intent refactor`. Keep it out of migration intake. An explicit new model request uses `--intent net-new --focus models`, and a focused repair uses `--intent repair`.

- **Tour** stays in chat. For “Show me around” or a sample request, follow the [interactive tour](#interactive-tour) one step at a time.
- **Resume** takes precedence for an existing run, continuation, saved intake or scoped handoff. Read the original run with its pinned copy. Recover its latest valid stage, coordinator, method, scope, destination, wave and decisions. Continue there. Keep the existing continuation and dispatch rules, including prepare-only. Ask for a location only if missing. Never initialize a replacement because setup changed.
- **Build new** follows the existing model or artifact workflow. An existing data source or Topic alone does not imply migration. A focused fix stays with its current owner. Keep the existing surface and design choices. Skip joint assessment, migration workbooks and migration prompts for both paths.

### Interactive tour

Either accelerator folder is enough for the tour, including a single unzipped copy. Start directly in chat when someone says “Show me around”. Skip installation and the welcome menu. Use fictional data only. No sign-in, inventory, setup checks, browser, network, project, file creation, agent dispatch or real approvals.

Start every in-tour reply with **Sample** on its own line, including answers to questions, clarifications, Back and Start over. Keep the existing label when the helper supplies it. Show it once. On Stop, say the sample tour ended and nothing was created. Drop the label when switching to real work.

Show **one** short step with its choices, then wait. Introduce “Back”, “Start over”, “Stop” and “Use my own report” once. For a new question, say “Use my own question” instead. Accept numbers against the **current** choices or a reply in plain language. When someone says “Back, I meant…” apply both the back action and the replacement choice in that turn. Answer questions in place. If a reply is unclear, ask only what is missing.

Use the selected copy’s `accelerator_start.py` tour messages and tables when available. Render `message` as Markdown and number `choices` in order. Hide internal keys and commands. If the person asks for a specific example, start there. Otherwise start with the first question below. The same steps work directly in chat without a runtime.

1. **Try a report.** “Our fictional Weekly Sales report shows $900 in sales and $100 in refunds. That gives us $800 in net sales. What would you like to try?” Offer **1. Move this report to Omni**, **2. Make two reports agree**, **3. Answer a new question**.
2. **Move.** The Data Model Accelerator checks the calculation, reuse and access. The Artifact Accelerator recreates the report and checks its filters. Ask what the team wants to do. Editing the analysis suggests an **Omni workbook**, monitoring shared numbers an **Omni dashboard**, and a guided investigation an **Omni App**. Explain the selected example briefly. These are sample recommendations only.
3. **Prioritize or skip.** Offer an optional in-chat preview of the Excel tracker, separate from the Omni workbook. If accepted, show a small Assets table with prefilled report IDs and titles, 001 Weekly Sales and 002 Store Summary. Mark owner (Alex or Sam), decision and priority as yellow customer columns. Ask which goes first. Show that row as Migrate, Tier 1, order 1, and the other as Defer. A real batch waits for confirmation. Agents track issues, fixes and links. If skipped, check Weekly Sales directly. Include the comparison below in the same reply as the priority result. Ask only the comparison question.
4. **Find the issue.** Show Original and Omni draft side by side for All ($800 / $800), West ($520 / $800) and Reset ($800 / $800). Ask whether to check the filter, the calculation or see the explanation. **Pause before revealing the fix.** Then explain the draft included East’s $280 when West was selected. After connecting the filter, both show $800 → $520 → $800. If the tracker was chosen, show a sample resolution ready for owner review.
5. **Finish.** Offer to try their own work, try another example or finish. Stop immediately on request. A sample ends without creating anything.

For **Make two reports agree**, replace steps 2–4 with one choice. Weekly Sales and Store Summary originally show $800. In a draft, Store Summary drops the $100 refund and shows $900. Ask whether to share one calculation or fix just this copy. Explain the risk of drift and how the accelerators check reuse, access and both reports before and after ($800, West $520, reset $800).

For **Answer a new question**, ask whether the team wants the total or a regional comparison. If they already asked a specific question, answer it directly. For the total, show **$800 in net sales**. For the comparison, show **Net sales by region** with these bars in a fixed-width block. Keep the dollar amounts visible.

```text
West $520  █████████████
East $280  ███████
```

State that West led by **$240** and net sales totaled **$800**. Finish either example with the relevant next step. Neither path asks about migration setup.

**Assistant controls.** With the approved local interpreter, use `scripts/accelerator_start.py --intent tour` from the primary skill. Keep only `tour_choices` in conversation. Append the next offered key and replay the ordered keys with one `--tour-choice` each, for example `--intent tour --tour-choice migration --tour-choice edit`. Use the returned shortened list after `back` or `restart`. Use `stop` to end or `own` to leave for a real request. Do not pass raw replies, account information or links. No install is needed for the chat fallback.

**Leave for real work at any step.** Clear the sample. A handoff suggests an intent and grants no access. Follow the person’s explicit real goal, including a saved project or a different workflow, over the sample path. Continue in this conversation without repeating the welcome. For a real report, ask only for the missing source and report name or link. If they already named both, continue directly to normal setup. For a refactor ask what must stay the same. For a new build ask what question it should answer. Use the regular entry with no tour arguments. Preserve existing real decisions. Never carry across example destinations, template choices, access, findings or approval.

## 2. Check the selected copies

For real work, verify the trusted checkout once for the actual intent. Keep setup in chat on Mac and Windows. Ask for decisions in everyday language. Never ask users to open a console, type commands, change environment variables, paste keys or send diagnostic output. After opt-in open the private .env in Notepad or TextEdit yourself. Keep required host permission dialogs separate. If the user declines, retain progress.

**Assistant only.** Use the approved interpreter and the selected skill’s `scripts/accelerator_start.py` in-process `start` entry with the actual host, intent and workspace. If using a process, use isolated Python with `-I -S -B` and the same arguments. Keep technical details internal. For an unknown or outdated install, select the matching trusted local copies before setup. Keep existing engagements on their original pair.

With standard checkout names the helper can recognize the pair from their shared folder, either repository root or its primary skill directory. Use a trusted local workspace. If discovery cannot verify the pair, ask the user to open the folder containing both copies or identify the missing one. Keep any work you can do independently. Never search unrelated folders. Explicit workspace and companion choices take precedence. Use `claude_code`, `codex`, `cursor` or `unknown` for the actual host. For co-installed skills omit `--workspace`. For separate or renamed copies pass `--companion-root` with the approved peer **skills directory** instead. Only use trusted workspace paths selected by the user or host. Use `--reference-root` and optionally `--companion-reference-root` for available trusted release skills directories. Keep reference files separate from candidates. Use `--focus models` or `--focus artifacts` only for an explicit scope.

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

- **BI tools and reports** include SAP BusinessObjects, IBM Cognos Analytics, Crystal Reports, Domo, Hex, Lightdash, Looker, Metabase, MicroStrategy / Strategy, Periscope / Sisense CDT, Power BI, Power BI paginated, Qlik Cloud / Sense, Sigma, SSRS, Tableau, ThoughtSpot and WebFOCUS.
- **Model and data sources** include BigQuery, ClickHouse, Coalesce, Databricks, dbt, Microsoft Fabric, MotherDuck, Redshift, Snowflake and SQL Server / T-SQL.
- **Other or unsure** accepts the person's description. Preserve it in the project and use reviewed evidence until the correct adapter is identified.

The list identifies source types. Some paths require supplied exports or model evidence. Do not limit it to installed connectors, special destination rules or example platforms. Naming a source never selects an importer or destination.

For a **new Lightdash migration** use the [read-only Lightdash pilot](lightdash-migration.md). Ask which report or project first. Confirm the selected accounts and scope, offer optional browser QA and a prefilled tracker, and keep one coordinator. Have DMA check model and access evidence. Have OAA prepare a private content proposal and check for analyst edits. Offer one authenticated review in chat when ready. Resume the same decision from either accelerator. After acceptance, offer the optional [private comparison](lightdash-migration.md#compare-the-private-pilot) with separate permission to read both reports. Check desktop availability first. Label sample runs and recover [desktop results](lightdash-migration.md#resume-desktop-checks) before repeating a comparison. Stop before building or publishing. Keep any earlier “Other” project on its saved path.

### Start with the report

For “I want to move one Sigma report,” ask **“Which Sigma report would you like to move? Share its name or link.”** Use the actual source name. Accept a private reference or approved export. Never ask a person to find an ID or paste credentials. If they already gave you the report, confirm only what is unclear. Keep an ambiguous name unresolved until they identify the right report. Do not scan a whole workspace to resolve it.

Keep these host steps invisible. For a new report migration with no name or link yet, pass `"selection":"single"` in the connections summary. Sigma defaults to the early `choose_report` question when its scope is unknown. Carry `"batch"` for several reports or `"later"` for someone who wants to set up connections first. Once the report is known, replace this field with the scoped Sigma `report` below for a single 1:1 Sigma report. For other BI platforms use `"selection":"selected"` and bind the actual scope in the host. Use the regular workflow for a redesign or explicit importer request. Never put links into this summary. Do not start a migration interview during refactoring, a new build or resume.

### Host steps

1. Supply `--source PLATFORM` when known. Inspect the host's real MCP tools and nonsecret account labels for both that source and Omni before asking for setup. Check a selected CLI or other approved route where applicable. Never discover accounts through a data call. Identify the exact operations each connection exposes. Report an empty account list for an inspected side without matching tools. An omitted side still needs inspection.
2. Provide account metadata through the host's in-memory `start(..., connections=...)` or pipe one bounded UTF-8 JSON object to `--connections-stdin`. The fictional example below shows the shape. Use short public aliases only. Use the confirmed public API origin only inside a checked profile binding. Keep report URLs, raw responses, emails, credentials and private values out of the input. Use `--diagnostic` for a shareable check.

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

**Private profile handoff.** On Windows qualify each CLI read before account confirmation. Respect a blocked selection, offer a supported alternative in chat and never switch accounts silently. When API access is selected, follow [private setup and handoff](api-setup.md#host-integration). Keep the checked account reference in the same host inventory for both accelerators. Present only supported choices. A declined or invisible editor never calls for manual commands.

### Help when a connection is missing

When the host finds no working connection, lead with **“I can help you connect [tool]. Would you like to do that now or plan without connecting?”** Use the actual tool name. Show only available choices. Keep the working side selected.

- **Help me connect** — guide the person to the named tool in this assistant’s connection settings. Let them sign in privately. Respect any chosen CLI or MCP restriction. Reinspect only the missing capability and confirm account identity. If that connection is unavailable, explain the next supported option once.
- **Check API setup** — an available profile format only means setup can be evaluated. Check the adapter, permitted runtime, operation and endpoint using [private API setup](api-setup.md). Offer **Add API access** only for a verified alternative. Get explicit opt-in before opening a profile. Never collect a secret for an unusable connection.
- **Provide an approved export** — identify the missing report or definition in plain language and accept one scoped export. Keep live access unverified. **Plan without connecting** keeps the conversation offline. Use `--route offline` for retained evidence only. Show what still needs verification and do not keep asking to connect.

### Optional migration setup

For a new BI report migration, after confirming both accounts and resolving required reads, offer these two choices once, independently. Use the coordinator's conversation across both accelerators. Skip them on tours, model-only work, refactors, repairs and new builds. Resume saved decisions without another interview. Keep offline or restricted work within its approved route.

**1. Browser QA**

> Would you like the QA agent to run a read-only comparison of your source report and Omni in your browser? It can check layout, filters and displayed totals. You sign in privately.
>
> Help me set up both · Use existing tabs · Skip for now

- Use the actual BI tool name. Check the host's available browser capability without opening content. Respect CLI/API-only requests and platform restrictions. If unavailable, explain which checks will remain unverified and continue. Never install browser software or switch connection methods to work around a restriction.
- After opt-in, help the user open the two selected sites or identify existing tabs. Let them sign in and complete MFA themselves. Use the host's supported sign-in handoff. Never collect passwords, cookies, browser profiles, tokens or session links. Keep tabs and access inside the authorized host.
- Confirm the source workspace, Omni organization, effective roles and exact report and target with the user. A pending target can wait until a draft exists. Request read-only QA access to each selected tab separately from connector access. Stop on a mismatch or changed session and reconfirm only the affected side. Leave unrelated tabs alone.
- Give QA the scoped report and revision identifiers, intended roles, control states, checks and any missing access. The host must confirm access at use time. When a worker cannot access a tab, the authorized coordinator can observe it or request approved captures. Compare the same population and dates on both sides, including defaults, changed filters, visible totals, tooltips, layout, interactions and reset. Only exercise reversible viewing controls within the approved scope. Never edit, save or publish. Record each result as matched, different or unverified with its evidence. A saved query or a sum of detail rows cannot prove a displayed total.

**2. Excel migration template**

> Would you like me to prefill an Excel migration template from your source reports? Your team can use the yellow cells to set priorities, assign owners and explain business needs.
>
> Prefill the template · Use my tracker · Continue without one

- For a named single report, mention the optional template briefly and keep moving. Only plan a batch on request or after pilot review. A request for a template for one report stays scoped to that report. The Excel tracker is separate from an editable Omni workbook.
- For prefill, confirm the exact folder, project or assets and ask permission to list their metadata read-only. Reuse a current approved listing or export when available. A connection or setup choice alone grants no listing, query, file transfer or migration authority. State any limits on coverage.
- Use the coordinator's [migration workbook workflow](migration-workbook.md) to observe the inventory once, then create a private XLSX or map the supplied tracker. Return the file to the user with the scope and any gaps. In the generated template A–F hold available source details. Yellow G–K are for the customer's decision, tier, order, owner and notes. Leave L–S for delivery and QA. Carry relevant constraints to the assigned agents. Preview the first wave and held rows, then get explicit confirmation before starting any work from the tracker.
- A skip requires no listing, file or workbook command. If an inventory is already registered, record the skip through the existing workflow. Preserve prior decisions, including a confirmed handoff. Avoid duplicate offers.

**Host steps.** Resolve setup holds first. At `scope` or `assess_destination`, present `interview.configuration.offer` when present before the underlying interview question. Ask one at a time. Use `template_note` once for a single pilot. Use `template_next` only for missing scope or file decisions, then continue to the owning workflow. Never repeat a known answer or delay a progress update. The required step stays available if the user prefers to move on. Reuse explicit answers. Copy `configuration.preferences` into the top-level `configuration` of the next connections summary and set the answered field to its choice key. For example, set `browser_qa` to `setup`, `existing`, `skip` or `unavailable` and `template` to `create`, `use_existing` or `continue`. If the host cannot offer browser access, set `unavailable` before presenting any offer. Retain just these preferences and their returned key in private host context. Keep the choices, including skips, for the same accounts and workspaces when a report is named or revised. On a new report or revision, clear prior checks and grants and ask only for the changed access. Changing accounts, environments or workspaces resets the choices. Preferences never grant tab access, inventory reads or writes. Use `qa_handoff` as instructions only. Never pass browser handles or grants. If the helper is unavailable, ask the same questions in chat within these boundaries.

### One Sigma report

For a **new 1:1 Sigma report** from either entry, use the link or named item already supplied. Start here before the generic scope question. Keep the assistant steps below invisible to the user. Skip this shortcut for a redesign, importer, model-only task, refactor or an existing project.

1. **Confirm the report and accounts.** Show the recognized report, the intended audience when known and the two public account labels once. Confirm read-only checks for the listed operations together. If someone says “edit”, distinguish editing a chart from changing stored rows. Keep the link in approved private context. Select one report and its dependencies. Avoid a broad scan or an Excel prerequisite.
2. **Check what is actually accessible.** Use the execution environment of the tools, even in desktop chat. Verify identity and a limited read for each required operation. Check hidden pages, linked sources, input tables and any custom SQL behind the selected elements. If stuck, explain the one missing item and offer a working path. For example, “I can see your report, but I still need the calculation behind it. Would you like to use the approved connection or provide one export?” Avoid repeated attempts or requests to paste SQL element by element.
3. **Confirm the result before building.** Compare existing Omni data and filters. Show the simplest supported choice, who can edit it, what remains unverified and whether a draft can be delivered here. Offer an editable workbook for one verified query, a dashboard for multiple tabs or layout, and an App for editing stored values or a custom workflow. Reuse a compatible explicit choice. Confirm any change. Keep report edits, shared model changes and publication separate.

**Review one report before scaling.** Show one comparison for the agreed destination. Include the initial view, each filter change and reset, the tabs that should stay unchanged and the totals people see. Show how many checks passed, differed or remain unverified. Explain the first issue and a concrete next step. Keep skipped checks unverified. For example, “Five checks passed. After changing the date, the Sales total still showed the full month. I’ll check how the filter reaches that total.”

Keep the Excel tracker optional. After the pilot clears review, offer to plan the next reports. Offer sooner if requested. Reuse the saved choice. Get permission for a named listing before reading other reports. Uploading a tracker, completing a review or planning a batch starts no work.

**Host contract.** For a known selection add a `report` object to the connection summary above. The minimum is `scope_sha256`, a lowercase SHA-256 digest of the stable private source selection and intended destination scope, including revision when available. Compute it in the host. Never ask the user to create it. A changed selection or revision requires fresh checks. Use `--environment auto` unless the execution host is known. Carry `interview.execution.environment` into API planning, preparation and checking. Show `delivery_notice` early when present. For the scoped Sigma dashboard adapter, confirm a named draft and approved delivery method before promising a draft. If unavailable, offer a comparison only.

- Start with the metadata and definition reads. Set `checks` by operation to `checked` only after a successful scoped probe, `unavailable` after a failed one or `export` for reviewed evidence paired with that operation's offline route. Clear stale observations after an account, method, scope or session change. Confirm each `interview.confirm` key together only for the accounts and operations shown. Run internal steps such as `check_read` and `inspect_report` yourself, subject to actual host permissions and setup holds.
- After inspecting the definition, supply booleans `custom_sql` and `hidden_dependencies`, plus `input_tables` as `none`, `unknown`, `read_only` or `editable`. Lineage and SQL checks follow from these observations. For read-only values verify `input_source` as `governed` or `snapshot_with_owner`. Keep editable input tables editable. Pass `delivery` as `unknown`, `review_only` or `draft_available` based on the approved adapter. These observations authorize no operations.
- For a missing capability, keep working connections and offer the specific alternative once. If API setup is chosen, use the actual fields from `api_setup.py plan`. The private template prefills `API_ORIGIN` with the confirmed API host. Never infer it from the report URL. Recheck the missing read after setup. A saved file alone proves no access. If declined, use a single approved export, ask an administrator for that read or pause with the scope intact. To revisit a decline on request, update the side's `declined_api` list.
- Keep the returned `interview.resume` in approved private host storage or hand it back as a small resumable summary before a session switch. Pass it as `report.resume` on return to the same selection. It retains the scope digest, the optional `preference` (`undecided`, `workbook`, `dashboard`, `app`) and declined API operations. Keep the private selection separately. Never transfer consent, checks, credentials or grants. Recheck the local pair and access. A saved project always follows ordinary Resume.
- Track progress from the user's original request. Set `report.requested_at` to the actual time with an offset, including seconds. Preserve that time and `first_blocked_at` on same-scope resume. If unknown, leave the time unmeasured. Use `interview.progress` to show one useful finding or a specific blocker within five minutes, including setup time. Give a progress update if still waiting. Setup and connection checks alone never count as a result. OAA carries those times into the pilot log once the project exists.
- At `assess_destination`, pass the verified behavior into the [migration review](migration-routing.md), including tab count, per-control targets, input usage and SQL status. Use the actual source definition and target evidence. Check the existing model first. If a difference is confirmed, show the specific gap and ask separately about that change. The startup summary cannot substitute for evidence or select a destination.

## 4. Work together on migrations and refactors

For a single report, say “I’ll check this report and the data it uses, then show you what we can reuse.” For a broader review, tell the user **“I’ll check the model and the reports that depend on it together. I’ll show what we can reuse, what might change and what needs your decision.”** Use the same scoped evidence for both reviews. Follow the selected coordinator’s SKILL.md for the actual engagement. Load the companion’s returned review instructions without restarting intake. The startup helper prepares instructions. The host performs the reviews, using the returned references from both ready skills. Follow each skill's data-handling and review requirements. Read only relevant, approved material. Use the same conversation when separate workers are unavailable. If delegated, share minimum permitted context, wait for completion and check the evidence before reporting. File presence and a plan do not count as completed reviews.

- **Migration** — for a report, workbook, dashboard or App, OAA coordinates. For a model migration DMA coordinates. Keep a named coordinator. Preserve the requested method and explicit scope. OAA maps source behavior, controls and expected results. Use the existing `analyst_project.py migration-assess` for a compatible capture, or `analyst_project.py plan --project PROJECT` on an existing artifact project. Follow the source-specific workflow when no capture exists. DMA checks grain, fields, joins, filters, reuse and access. Reuse verified matches immediately. Ask for missing evidence once. For an OAA-owned mismatch, pass its bounded `migration-gap` to DMA's `assess-migration` where available. Return only named gaps to the original run. Model changes require their own scoped decision. Follow both migration-routing references, existing source rules and confirmed wave. An available BI Importer never chooses the method.
- **Refactor** — DMA coordinates shared model work. OAA coordinates explicit artifact-only changes. Compare dependencies and consumer behavior before changing definitions. Use DMA's `joint-assessment --run` on a guided run and OAA's refactor impact review. Return findings to the existing owner. Keep a standalone refactor out of migration intake, trackers and surface selection. For a pre-migration refactor, resume the migration with the approved findings once review is complete. A model-only scope includes downstream impact assessment, with no artifact build. Use the existing `enhancement` mode for approved artifact-only edits.
- For mixed requests retain one owner for the requested outcome and both reviews. Preserve earlier confirmations and reviewed handoffs. Use the existing project plan or guided status to track findings. Present one summary of what matches, affected consumers, missing proof and the next decision. Never open a second intake, widen scope, approve work or dispatch a live write from startup.

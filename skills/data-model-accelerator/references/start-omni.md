# Start Omni

Use this same guide from either accelerator. Read the relevant section once per goal from the selected, verified copy. Keep the latest verified decisions and load only the applicable workflow. Recheck on resume, handoff, or source changes. Never mix installed instructions from a different release into a checkout. Preserve the original project pins. One host assistant owns the conversation. If both entries load, greet once, check once and use one set of answers. This guide applies to accelerator requests only. Leave maintenance, unrelated chat and other projects alone.

## 1. Welcome and understand the goal

If someone accepts a setup fix during a new build, stay with the active conversation. Follow [Continue a new build](#continue-a-new-build) before any live lookup, including after a folder change. Skip the menu and unrelated saved work.

For “Start Omni”, “help me get started” or an unclear first visit, show this once.

> Welcome to Omni Accelerators! What would you like to do?
>
> 1. Show me around with sample data
> 2. Move my existing reports to Omni
> 3. Improve existing data or reports
> 4. Build something new in Omni
> 5. I'm not sure. Help me decide.
>
> Pick a number or describe your goal in your own words.

Append **6. Resume saved work** only for known prior work (`--saved-work`). Interpret numbers only against the menu the person saw. If that menu is unknown, clarify in words. Skip this menu for a clear request. Ask one missing question at a time. Never ask the user to choose an accelerator.

- **Save for later** takes priority over the next question. For a real request to save or pause, follow [the private interview procedure](interview-decisions.md#save-before-a-project-exists) even if the goal, source, scope or format is undecided. Check the local folder with the actual `--host` and `--save-only`. Save with the helper, give the location and stop there. No setup interviews, connections or build.
- **Resume by name** from either entry with [the name lookup and chat correction procedure](interview-decisions.md#resume-by-name). For an explicit request use `--intent resume --work-parent PARENT --resume-stdin` with the current host. Skip setup, verify the matching record and apply clear corrections first. Give a short recap and ask only the next unresolved question. Resolve duplicate names with the user. A continued draft points back to its existing owner.
- **Resume** takes precedence for an existing run, continuation, saved intake or scoped handoff. Read the original run with its pinned copy. Recover its latest valid stage, coordinator, method, scope, destination, wave and decisions. Continue there. Keep the existing continuation and dispatch rules, including prepare-only. Try a supplied name in the approved work parent first. Ask for the original folder only if necessary. Never initialize a replacement because setup changed.
- **“Check this branch against main”** is an explicit request on saved work. Use the [saved branch check](#saved-branch-check) only after confirming the existing project and migration route. Keep this off the welcome menu.
- **Tour** stays in chat. For “Show me around” or a sample request, follow the [interactive tour](#interactive-tour) one step at a time.
- **Move existing reports** (`--intent migration`). For one report, ask for its name or link **first** if missing. Keep a request to reproduce the original as preservation. Honor explicit redesign. If unclear, ask whether to keep the report as it is or improve its design. Establish the source, scope and business constraints before recommending a destination.
- **Improve existing data or reports** (`--intent refactor`). Ask what should change, what must stay the same and who relies on it, one gap at a time. Keep standalone improvements out of migration intake. Use `--intent repair` for a focused fix with its current owner. Ask about a planned move only when it affects the request.
- **Improve before moving** (`--intent pre-migration-refactor`) applies when the user identifies a planned migration. Start with a read-only review of the original behavior, shared logic and affected reports. Keep the named source and owner. Carry only approved findings into migration in the same project. Do not automatically change a shared definition or begin delivery.
- **Build something new** (`--intent net-new`). Ask “What question should this answer?” if missing. Establish who will use it and what decision they need to make. A business question alone does not identify a format. Ask “How will people use the result in their day-to-day work?” before suggesting one unless already answered. Wait for the response. A decision to make is different from how someone needs to see, share or interact with the result. Use `--focus models` for an explicit model request. Existing data alone does not imply migration. Skip joint assessment, migration prompts and trackers for new builds and focused repairs.
- **I'm not sure** (`--intent unsure`) stays in chat. Ask “What would you like to be easier for your team?” Recommend one next step from the answer. If they are exploring, show a sample. Confirm an ambiguous recommendation before proceeding. Keep exploration in chat. Only an explicit request to save real answers starts a draft. Never connect or repeat the menu.

For real work and resume, [review and record the user's decisions](interview-decisions.md). Preserve the request, scope, constraints and explicit choices. Treat a suggested destination as a proposal until the user agrees. Reuse viable answers without asking twice. If a choice cannot work, explain the gap and ask before changing it. Keep tours and casual exploration in chat. Never carry sample answers into a saved interview.

For the host, pass `--report-needed` with a single report migration when both the name and source are missing. Once the user has described the improvement, use `--refactor-next preserve`, `audience` or `review` for the first remaining gap or the review. Keep planning in chat if a companion is missing. Never ask again for something already answered.

### Reading a file someone supplied

Only after a person selects a local, unsigned, non-secret rules file, notes, CSV or tracker for a real task, check its text before import. Skip this step for Excel workbooks, existing confirmed handoffs and source formats with their own readers. For private API files use only the private setup editor. Never preview, transcode or duplicate credentials. For signed or pinned files request a fresh valid export through the original review process.

Use the approved project folder and its existing private evidence directory. The local host calls `accelerator_start.guided_text_input(source, purpose=..., task_id=..., evidence_dir=...)` with a stable task reference and one of `rules`, `notes`, `csv` or `tracker`. Keep paths and evidence local. Use the configured delimiter for a delimited file.

1. Call `check()`. Continue directly for `ready` or `recovered`. For `review_encoding`, explain the file issue once and offer a private preview in chat. For `held`, request a fresh UTF-8 export. Never ask the analyst to run commands.
2. If requested, use `preview(show_private)` on that session. Show the affected line numbers and masked character hints only on the approved local surface. Return true only after display. Ask whether the Windows-1252 interpretation looks right and whether to save a separate UTF-8 copy. If declined, call `cancel()` and stop. If no safe preview is available, keep the original untouched.
3. Only after an explicit yes in chat call `approve(decision_ref=...)` with that answer’s reference. Use `selected_path()` only on a successful check, then resume the normal validation and approval steps. On resume check the original selection again. A changed source needs a new review. The private encoding receipt applies only to that task and file. It grants no migration, access, signing or publishing authority.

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

**Leave for real work at any step.** Discard the sample. An empty `handoff` supplies no goal, source, choices or approval. For “Use my own report” alone, ask **“What would you like to do with your report?”** For a question, ask what they want to find out. If they already gave a real request, skip the exit question and follow that request directly, including a different goal or a saved project. Preserve real decisions. Use the regular entry with no tour arguments and no repeated welcome. Never carry sample choices, destinations, access, findings or approvals into real work.

## 2. Check the selected copies

For real work, verify the trusted checkout once for the actual intent. Keep setup in chat on Mac and Windows. Ask for decisions in everyday language. Never ask users to open a console, type commands, change environment variables, paste keys or send diagnostic output. After opt-in open the private .env in Notepad or TextEdit yourself. Keep required host permission dialogs separate. If the user declines, retain progress.

**Assistant only.** Use the approved interpreter and the selected skill’s `scripts/accelerator_start.py` in-process `start` entry with the actual host, intent and workspace. For standard-library checks in a separate process, use isolated Python with `-I -S -B` and the same arguments. Keep technical details internal. For an unknown or outdated install, select the matching trusted local copies before setup. Keep existing engagements on their original pair.

With standard checkout names the helper can recognize the pair from their shared folder, either repository root or its primary skill directory. Use a trusted local workspace. If discovery cannot verify the pair, ask the user to open the folder containing both copies or identify the missing one. Keep any work you can do independently. Never search unrelated folders. Explicit workspace and companion choices take precedence. Use `claude_code`, `codex`, `cursor` or `unknown` for the actual host. For co-installed skills omit `--workspace`. For separate or renamed copies pass `--companion-root` with the approved peer **skills directory** instead. Only use trusted workspace paths selected by the user or host. Use `--reference-root` and optionally `--companion-reference-root` for available trusted release skills directories. Keep reference files separate from candidates. Use `--focus models` or `--focus artifacts` only for an explicit scope.

To diagnose an older or incomplete install, run the helper from a trusted checkout with `--inspect-root "/path/to/installed/skills" --companion-reference-root "/path/to/other/checkout/skills"` and omit intent and workspace. This compares against the trusted checkout and its selected companion without executing the installed files. Use the verified workspace copies for new work. Keep existing projects on their saved pair. Check each needed DMA stage in `stage_comparison` separately. Presence or a core match alone cannot verify a stage. Keep missing, different or unverified installed stages out of dispatch. Even a match grants no activation. Recheck from the selected working copies before starting.

Before a long interview, check the whole requested task once. These are assistant steps. Do not ask users to run commands or select a repository.

- Identify the active host and its loaded paths. Compare the returned revisions when available, entry compatibility and exact skill hashes against the approved pair. Use a trusted reference for installed copies or where release identity matters. Matching startup scripts alone only prove entry compatibility. Keep the original pins on resume.
- Local availability does not verify a release. If line endings or frozen example bytes differ, stop the affected work. Offer a clean copy of the same reviewed revision beside the existing one. Only on approval, use a separate folder and an approved source with Git line-ending conversion disabled for this copy. Compare raw bytes to the trusted reference, then recheck startup and the original project pins. Never reset a checkout, normalize a failed hash, replace saved work or run scripts from the suspect copy.
- **Before a Windows download or checkout**, use a complete trusted entry's read-only `preflight_windows_checkout(parent)` for the proposed pair. Use a short, private, approved, unsynced local parent outside app storage. If neither entry can open, use the download instructions in the illustrated guide. Never execute an incomplete copy. No terminal commands, elevation or system changes for the user.
- **Windows recovery.** A readable long path can still work. If `setup.windows_path_advice` is advisory, keep the interview and unaffected work available. For `incomplete_windows_checkout` or `windows_path_too_long` offer **Check a shorter private folder** first. For `app_storage_unverified` show the storage warning and offer **Check a private local folder**. Keep saved projects, journals and profiles in place.
- **After a folder choice**, use `review_windows_folder(entry, parent, purpose=...)` from the trusted copy. Use `temporary` for scratch only, `workspace` for new work or drafts and `checkouts` for a fresh pair. Keep new artifact projects beside the approved checkout. If that parent is unsuitable, check a fresh pair together in a different location. A check grants no permission to install, write or replay. Confirm the destination and original reviewed versions before preparing copies. Never copy secrets. Recheck integrity and the original task before retrying. Limit any temporary folder change to the current run.
- When a migration requires model parsing, pass `--model-parsers` at the first Start Omni check for that operation, before requesting credentials. Use the approved isolated Python 3.12 environment with the [pinned parser profile](migration-batches.md). For this check only, launch its interpreter with `-I -B`. Adding `-S` hides the approved packages and their metadata. If unavailable, offer an approved setup or continue planning without that step. Check again after setup. Keep tours, basic intake, refactors and new builds independent of this profile.
- For a new formal artifact project in a checkout, use the parent of the Artifact Accelerator checkout. Check for workspace holds again when continuing a draft. Resolve a blocked location before initialization. For a draft or model work use the approved workspace as the parent. When permitted, select an existing unsynced local parent automatically and pass `--work-parent`. On Windows use a durable local folder outside app storage. If the app and editor may see different locations, hold that step and offer an approved connection, managed secret store or offline work. Never relocate a saved project. The owning workflow creates its own private child. Check the actual workspace with both workflows where relevant.
- Pass `--need` once per required operation in order. Options are `source-read`, `omni-read`, `query`, `render`, `model-update`, `dashboard-write`, `app-write`, `publish` and `engineering-release`. Leave out live source reads for retained files and writes for a review. Use `--route offline` for offline work. Respect any explicit route. Report only observed capabilities with repeated `--observed`, such as `mcp:omni-read`, `cli:query`, `api:source-read` or `runner:render`. Check any required parser, browser, time zone data or signed runtime separately with the owning workflow. Do not activate dependencies to probe them.
- On Windows, record a qualified runner for each required query, model update, dashboard or App write, publication and engineering release. For an explicit connection, report both observations, for example `--route mcp --observed mcp:query --observed runner:query`. An observed connection alone cannot run an operation. Keep the chosen route on retry.
- For managed pairs, supply the host's reviewed `--release-manifest` on new joint work. Retain a separate copy with the engagement. Use its original `--project-manifest` on resume even after a rollback. Keep independent builds, tours and existing unpinned projects on their existing paths. Use `--diagnostic` for a shareable summary without locations or input values.
- Read `setup.task.first_hold` before starting. Explain the first missing prerequisite, what can be produced locally and the single recovery action. Recheck after a fix using existing answers. Observation never establishes access, native support or permission to write. Run the operation's own checks and obtain necessary approvals separately.

- **Ready** means required local files were found. Without a reference, release equality is unknown. Verify the loaded entry against the chosen copy. Follow each selected package's own workspace, dependency, access and operation checks before use. A local result never verifies a native integration.
- **Missing or incomplete** means identify the affected package and missing items. Offer to point the assistant to an existing complete copy or open a separate approved checkout. Continue independent work with available evidence. Mark the missing review pending.
- **Drift or blocked** means show the conflicting paths or differences, preserve edits and retry with the intended compatible copy. Never combine files across releases or silently upgrade an active project.
- If Python, the helper or host access is unavailable, say what could not be checked. Continue the welcome, example or planning in chat. Ask only for the missing prerequisite of the next operation. Never install, activate, change permissions or request secrets as part of welcome.

A missing companion does not block a standalone task or invalidate a saved run. Keep the original coordinator. Never substitute an importer, connection, target or new project to bypass a blocker.

### Continue a new build

Use this only for **net-new** work before project creation. Brainstorm in chat without an installation, a connection or a format decision. Keep one thread. An existing project always resumes with its own coordinator and pins.

1. **Before live discovery**, keep the latest brief, decisions, proposals, unanswered questions and next task together in private chat. Use the [interview items](interview-decisions.md#save-before-a-project-exists) with real turn references. Include confirmed `brief` and `work_type=net-new`, the requested check under `goal` or `scope`, and any suggested concept as `proposed` until chosen. Keep unchosen names and examples open. Exclude account details, credentials, raw chat, results and approvals.
2. From the trusted entry check `--intent net-new` with the actual host, workspace, selected focus and route. Request just the next read, e.g. `--need omni-read` to check available fields. A query needs its own check. A welcome or planning check is insufficient. On `recover` or any task hold, pause the lookup. Never substitute a standalone script, raw API call or different connection. Offer the one relevant fix. Continue independent planning if declined.
3. **Before changing folders**, retain `accelerator_start.build_checkpoint(entry, {"items": items})` privately in the host. For a saved interview pass the latest verified `interview_draft.resume(folder)` instead. For the CLI keep the returned `build_retry` as `retry` alongside `items`. Keep this in the conversation only. If no trusted helper can run, keep the brief and task in chat until the first verified check. If changing sessions would lose the conversation, offer a private interview save first. Only save on request, outside both checkouts. Never run a helper in a suspect copy.
4. **Prepare clean copies** authorizes only the agreed folder operation. Preserve the same release, original files and draft. Verify the replacement against separate trusted reference roots or the original reviewed release manifest. Repeat the same net-new check from the corresponding clean entry. Supply fresh observations and pass the checkpoint as `continue_build` or pipe its JSON privately to `--continue-build-stdin`. If still held, pair the latest `build_retry` with the same conversation. Apply any corrections first and refresh saved answers from the original draft. Never pass answers in arguments, diagnostics or logs. Never replay a query or write.
5. On `verify_build_access`, verify the approved route, account and permission for the pending lookup. Setup alone grants no access. Use `build_context` to continue at the interrupted step. For example, “Your setup is ready. We were exploring a map with a daily summary. I’ll check which fields are available.” On `continue_build`, ask only the next unresolved question. Skip the welcome and answered questions. Keep any approved draft in place, transfer it once when ready and use the resulting project's own folder on later resumes.

## 3. Identify the source and confirm read access

Use this section only for migrations and explicit cleanup before a move. For a single report, [start with its name or link](#start-with-the-report). Reuse a stated source or saved selection. When missing, ask **“Which tool do you use today?”** Accept a free-text answer. Show the full `interview.choices` list only when the person explicitly requests it. Uncertainty alone is not a request for a menu. The [source catalog](source-catalog.md) has the same groups for chat without a helper.

When the source is ambiguous (`clarify_source`), ask **“How do you usually open it?”** For an emailed file or link, ask what service they see. For multiple named sources, ask which one to focus on first. If the answer is still unknown, leave it open and continue offline. Keep all stated needs in the brief. Resolve the ambiguity before inspecting connections, choosing an adapter or reading a source guide. A visible connector cannot supply the answer. For a clearly named but unlisted tool, preserve the description with Other and use reviewed evidence until an adapter is identified.

### Start with the report

For a single report migration with no name or link, ask **“Which report would you like to move? Share its name or link.”** Use the actual source name when known. Accept a private reference or approved export. Never ask a person to find an ID or paste credentials. Reuse any supplied name, link, selection or scope. If a name is ambiguous, ask which report they mean before reading anything. Do not scan a workspace to resolve it.

For a new report migration only, load the selected `interview.guide` or `interview.pilot.guide` once the source and task are clear. Use the [catalog](source-catalog.md#after-the-source-and-task-are-clear) if the helper is unavailable. Respect each guide's scope. For pre-migration cleanup, retain the source as review context without activating a migration pilot. Skip report selection and migration setup for standalone improvements, new builds, repairs and resume.

Keep these host steps invisible. For a report migration only, pass `"selection":"single"` in the connections summary for one missing report, `"batch"` for several or `"later"` for someone who wants to set up connections first. For a known report bind the scope in the host and use `"selection":"selected"` unless the selected guide specifies a scoped object. For an explicitly requested redesign or importer, use the regular workflow and set `workflow` to `redesign` or `importer` respectively. This skips the preservation shortcut and grants no permission to use a tool. Never infer the workflow from an available connector.

For a selected report or batch, send `scope_sha256`, the lowercase SHA-256 of the private selection, revision, and intended destination scope. If a source guide uses a report object, supply its scope there only. Retain the same scope on each turn. Clear previous read confirmations when the selection, revision or workflow changes. If no stable scope can be identified, confirm the selection again before requesting any access. Never put links into this summary.

### Host steps

1. Supply `--source PLATFORM` only for an identified source. Resolve `choose_source` and `clarify_source` before account setup. Inspect the source and Omni tool registries and public account labels. Check for an existing Omni CLI on the intended machine. Honor a selected method and describe unknown availability honestly. Never discover accounts through a data call. Identify the exact operations each connection exposes. Report an empty account list for an inspected side without matching tools. An omitted side still needs inspection.
2. Provide account metadata through the host's in-memory `start(..., connections=...)` or pipe one bounded UTF-8 JSON object to `--connections-stdin`. The example shows the shape. Replace `<identified-source>` with the selected catalog key. Use short public aliases only. Use the confirmed public API origin only inside a checked profile binding. Keep report URLs, raw responses, emails, credentials and private values out of the input. Use `--diagnostic` for a shareable check.

```json
{
  "source": {
    "accounts": [
      {"id":"s1","platform":"<identified-source>","label":"Retail · Analyst","route":"mcp","operations":["source-read"]}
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

> I found [source tool] for Retail · Analyst and Omni for Sales sandbox · Builder. Are these the right accounts, and may I use both for read-only checks?
>
> Use both · Change source · Change Omni · Set up Omni CLI (install if needed) · Set up another method

4. Only after explicit consent, retain the real answer in the host and place the corresponding `interview.operations[OPERATION].consent_key` in that side's `consent` map, keyed by each confirmed operation. This hash only detects stale answers. Verify the actual account, organization, environment and scope using the authorized connector before relying on it. Then report account `identity` as `verified`, `unknown` or `mismatch`. Keep unknown access unverified and hold a mismatch for that side. The host must recheck all grants before use. These prompts grant no authority to inventory assets, execute queries, transfer files, import, change a model or publish.
5. Keep `--route` as the default. Use `--source-route` or `--omni-route` for one side and repeat `--operation-route OPERATION=ROUTE` for exact exceptions. Global offline mode stays offline. Request `--need source-definition`, `--need source-lineage` or `--need source-sql` only when required. SQL here means obtaining existing text. Query execution requires its own approval. Record only confirmed alternatives in `api_available`. When the chosen method covers the requested operation, skip API setup.
6. Explain a missing operation and its impact before offering an API. For example, “I can list these workbooks, but this connection doesn’t expose their underlying SQL. Would you like to add API access for this step, continue with current access, or provide an approved export?” After explicit opt-in, use `--operation-route source-sql=api` and follow [API setup](api-setup.md). Keep the source and Omni selections in place for other reads. If declined, carry `"declined_api":["source-sql"]` on the affected side. Retain the gap and continue independent work. Recheck only after a relevant change.

**Private profile handoff.** If names differ, show the selected provider’s field guide alongside the approved request’s names only. Confirm any mapping before use. Do not infer aliases, copy values, combine files or switch a saved authentication method. On Windows qualify each CLI read before account confirmation. Respect a blocked selection, offer a supported alternative in chat and never switch accounts silently. When API access is selected, follow [private setup and handoff](api-setup.md#host-integration). Keep the checked account reference in the same host inventory for both accelerators. Present only supported choices. A declined or invisible editor never calls for manual commands.

### Choose an Omni connection

Ask when a task first needs Omni access. Honor an explicit or saved choice. Skip this for tours and offline work. If the account question already offers both methods, ask it just once.

> How would you like to connect to Omni? I can help you use the connector in this assistant (MCP), set up the Omni CLI on your computer, or plan without connecting.

- **Omni MCP** — match the exact operation in the assistant’s connector settings. Guide private sign-in if needed. Finding a connector does not select it.
- **Omni CLI** — check for an existing approved installation first. Use the reviewed Omni Artifact Accelerator’s Omni connection setup guide and CLI helper on an approved host, or offer an operator-assisted setup if unavailable. Never run code from an unverified peer. If missing, show the reviewed version, official source, verification and destination. Get separate approval before downloading or installing. Keep sign-in private. The assistant handles the steps without asking the person for commands or credentials in chat.
- **Plan without connecting** — keep the brief and continue offline without a live check or installation.

Keep the source unchanged. Apply `--omni-route cli` or `--omni-route mcp` only after a choice. For multiple accounts show the method and public label together. Confirm the organization, environment and read scope separately. On Windows a CLI operation still needs a qualified runner. If a method is unavailable, explain the gap and ask before switching. Never treat a setup answer as permission to read, write or publish.

### Help when a connection is missing

For Omni, use the connection choices above even if only one method was detected. For a missing source connection, lead with **“I can help you connect [tool]. Would you like to do that now or plan without connecting?”** Use the actual tool name. Show only available choices. Keep the working side selected.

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

Pass the full `qa_handoff` to the QA agent, including `qa_handoff.diagnostics`. If working from chat alone, include the rule below. A browser comparison never authorizes script injection or diagnostic execution.

**For debugging only** — Start with static inspection. Never run diagnostics on third-party pages or load scripts from a CDN to debug. Use synthetic data only in an approved, isolated offline runner with outbound traffic blocked. Require explicit approval for exact version and integrity pins before loading dependencies. If unavailable, stop that test and report it unverified. Preserve authorized native Omni App resources and governed QA. See [diagnostic boundaries](diagnostic-execution.md).

For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing. [Dependency vetting](dependency-vetting.md)

**2. Excel migration template**

> Would you like me to prefill an Excel migration template from your source reports? Your team can use the yellow cells to set priorities, assign owners and explain business needs.
>
> Prefill the template · Use my tracker · Continue without one

- For a named single report, mention the optional template briefly and keep moving. Only plan a batch on request or after pilot review. A request for a template for one report stays scoped to that report. The Excel tracker is separate from an editable Omni workbook.
- For prefill, confirm the exact folder, project or assets and ask permission to list their metadata read-only. Reuse a current approved listing or export when available. A connection or setup choice alone grants no listing, query, file transfer or migration authority. State any limits on coverage.
- Use the coordinator's [migration workbook workflow](migration-workbook.md) to observe the inventory once, then create a private XLSX or map the supplied tracker. Return the file to the user with the scope and any gaps. In the generated template A–F hold available source details. Yellow G–K are for the customer's decision, tier, order, owner and notes. Leave L–S for delivery and QA. Carry relevant constraints to the assigned agents. Preview the first wave and held rows, then get explicit confirmation before starting any work from the tracker.
- A skip requires no listing, file or workbook command. If an inventory is already registered, record the skip through the existing workflow. Preserve prior decisions, including a confirmed handoff. Avoid duplicate offers.

**Host steps.** Resolve setup holds first. At `scope` or `assess_destination`, present `interview.configuration.offer` when present before the underlying interview question. Ask one at a time. Use `template_note` once for a single pilot. Use `template_next` only for missing scope or file decisions, then continue to the owning workflow. In the returned preferences set `template_handled` to `note` after showing a note, or to the chosen `create` or `use_existing` after resolving its follow-up. Clear that marker for a new request. It only suppresses a repeated question and never confirms inventory or access. Never repeat a known answer or delay a progress update. The required step stays available if the user prefers to move on. Reuse explicit answers. Copy `configuration.preferences` into the top-level `configuration` of the next connections summary and set the answered field to its choice key. For example, set `browser_qa` to `setup`, `existing`, `skip` or `unavailable` and `template` to `create`, `use_existing` or `continue`. If the host cannot offer browser access, set `unavailable` before presenting any offer. Retain just these preferences and their returned key in private host context. Keep the choices, including skips, for the same accounts and workspaces when a report is named or revised. On a new report or revision, clear prior checks and grants and ask only for the changed access. Changing accounts, environments or workspaces resets the choices. Preferences never grant tab access, inventory reads or writes. Use `qa_handoff` as instructions only. Never pass browser handles or grants. If the helper is unavailable, ask the same questions in chat within these boundaries.

## 4. Work together on migrations and refactors

For a single report, say “I’ll check this report and the data it uses, then show you what we can reuse.” For a broader review, tell the user **“I’ll check the model and the reports that depend on it together. I’ll show what we can reuse, what might change and what needs your decision.”** Use the same scoped evidence for both reviews. Follow the selected coordinator’s SKILL.md for the actual engagement. Load the companion’s returned review instructions without restarting intake. The startup helper prepares instructions. The host performs the reviews, using the returned references from both ready skills. Follow each skill's data-handling and review requirements. Read only relevant, approved material. Use the same conversation when separate workers are unavailable. If delegated, share minimum permitted context, wait for completion and check the evidence before reporting. File presence and a plan do not count as completed reviews.

- **Migration** — for a report, workbook, dashboard or App, OAA coordinates. For a model migration DMA coordinates. Keep a named coordinator. Preserve the requested method and explicit scope. OAA maps source behavior, controls and expected results. Use the existing `analyst_project.py migration-assess` for a compatible capture, or `analyst_project.py plan --project PROJECT` on an existing artifact project. Follow the source-specific workflow when no capture exists. DMA checks grain, fields, joins, filters, reuse and access. Reuse verified matches immediately. Ask for missing evidence once. For an OAA-owned mismatch, pass its bounded `migration-gap` to DMA's `assess-migration` where available. Return only named gaps to the original run. Model changes require their own scoped decision. Follow both migration-routing references, existing source rules and confirmed wave. An available BI Importer never chooses the method.
- **Refactor** — DMA coordinates shared model work. OAA coordinates explicit artifact-only changes. Compare dependencies and consumer behavior before changing definitions. Use DMA's `joint-assessment --run` on a guided run and OAA's refactor impact review. Return findings to the existing owner. Keep a standalone refactor out of migration intake, trackers and surface selection. For a pre-migration refactor, resume the migration with the approved findings once review is complete. A model-only scope includes downstream impact assessment, with no artifact build. Use the existing `enhancement` mode for approved artifact-only edits.
- For mixed requests retain one owner for the requested outcome and both reviews. Preserve earlier confirmations and reviewed handoffs. Use the existing project plan or guided status to track findings. Present one summary of what matches, affected consumers, missing proof and the next decision. Never open a second intake, widen scope, approve work or dispatch a live write from startup.


### Recover a pending branch operation

For either branch operation, show the choices returned with `review_pending`. Keep the original resume entry and the latest pending result together in the host. Pass the person's choice to `accelerator_start.branch_recovery_step(entry, pending, choice)`. Never forward these choices to the branch session. A pending comparison finding, access restriction or uncertain cleanup keeps its own review instructions.

- **Use an approved connection** opens the approved sign-in flow only on that choice. Supply the trusted host's `reconnect` callback as a keyword argument. It receives only `check_saved_branch` or `review_migration_branches`. The host must independently verify the same saved project, reviewed versions, route, identity, account, model and requested scope, including the selected branch for a comparison. The host retains and returns a fresh matching session in memory or returns `None`. Never substitute a Looker token, switch accounts or accept a session from chat. If a connection cannot be confirmed, offer the remaining choices.
- On `confirm_branch_scope`, ask for confirmation in the approved service. Start a fresh `check` or `audit` only on a new request after rechecking the original resume entry and access. Reconnection grants no permission. Discard expired sessions and approvals. Preserve saved migration decisions. Never replay a previous action, reuse a cleanup reference for a new request or repeat a deletion. Keep uncertain attempts on hold for separate reconciliation.
- **Prepare a lead handoff** displays only the returned `draft` in private chat. Leave identifiers and evidence in the approved service. Send nothing.
- **Save and pause** ends this request with existing saved decisions intact. Discard the pending prompt and session. No new save or connection is needed.

### Review migration branches

Only when asked on saved work, use the reviewed pair with `--intent resume --review-branches`, the same host, work parent and project manifest as the saved branch check. Keep this off the welcome menu. Confirm the saved project once. A confirmed Looker dashboard migration using the accelerators and the chosen private API profile is required. Preserve all other routes and decisions.

1. On `review_migration_branches` pass the entry and the signed-in host’s DMA `GuidedBranchReview` session to `accelerator_start.branch_review_step`. If unavailable, leave the review pending. Never load code from a discovered companion folder. Ask the migration lead to review read access when prompted and use `review` only for that choice.
2. Share the total, verified migration count, merged, idle over seven days, active, unverified and unrelated counts and short references only. Show the lead each branch and its reasons privately. An old name or an idle branch alone proves nothing about ownership or a merge.
3. Offer **Hold** or **Request cleanup review** for one eligible reference at a time. Use `hold` or `request_cleanup` with that reference. This opens a private lead decision only. The audit never deletes. A separate approved host action rechecks the exact branch before cleanup. On an uncertain result use `reconcile` for that reference. Never repeat the deletion or infer success. Respect Stop.

### Optional Windows test coverage

Only for an explicit maintainer smoke coverage request, use `accelerator_start.smoke_profile_step` with the trusted host’s DMA `run_windows_smoke.profile_step` bound to the selected groups and reviewed local wheels. Keep missing coverage pending and explain the dependency, affected checks and approved profile. Offer **Review optional checks** or **Keep pending**. Use `action='review'` with the host’s authenticated approval callback only on explicit choice. A decline, missing runtime or unavailable host leaves the setup unchanged. Never download packages, change the user's Python, request terminal input or accept an approval from a file.

### Saved branch check

Only for a confirmed Looker dashboard migration to Omni. Use the saved scope, coordinator, account and reviewed pair. Other sources, Apps, refactors and new work stay in their existing workflows. If ambiguous, ask for just the missing project or branch. Honor offline choices, prepare-only holds and the host's access and platform checks.

1. Use the current entry's `--intent resume --check-branch` with the approved pair, project manifest when pinned, host and work parent. It prepares a route without connecting. On `check_saved_branch`, pass the result to `accelerator_start.branch_check_step(entry, session)` in the qualified host. Bind the OAA dashboard registration to DMA’s signed-in `GuidedBranchCheck` for this project. Never import a peer from a discovered folder. If unavailable, keep the comparison pending.
2. Confirm the selected organization, identity, connection, model and existing branch in the trusted review. Use [private setup](api-setup.md) if needed. Pass `open_profile` only on an explicit local editor request and `saved` after saving. If the editor does not appear, pass `not_visible` to the same branch check. If the tab is wrong, pass `different_file` and stop local setup. A retry needs a new explicit request and the same saved scope. For an alternative connection, pause the comparison and confirm that route separately. Keep credentials out of chat. Never use an engagement .env or ask anyone to run commands.
3. Offer the exact pending step in chat. `review` opens the host's lead review. Metadata, generated SQL and bounded data comparisons have distinct scopes. Reuse only matching current decisions. Use `stop` to pause. Keep private evidence in the host and only decision references in the project. Never treat chat answers as grants.
4. Share the comparison outcome and counts. Hold missing or inconclusive access evidence. A comparison cannot authorize writes, publication or cleanup. Keep the existing diagnostic and read-only browser QA rules. Do not substitute a local regression script or a full sweep.

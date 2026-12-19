# Interview decisions

Use one conversation and the saved coordinator. The private project’s `decisions.md` is the readable summary for the next session. The agent handles the files, commands and checks. Ask the user one plain-language question at a time in chat.

## When to record

- Keep the welcome, casual exploration and sample tour in chat. A request to save a real brief can still contain uncertainty. Drop sample facts, choices and permissions on exit. Ask about the real goal if it is still unclear.
- Recover an existing project first. For new work, reuse the user's actual words and ask only what changes the next step. A connector, folder, example or source title cannot select a migration or destination.
- For a move, establish the source and scope, what needs to work the same way and what may change. Explain viable outputs based on that behavior. An explicit viable choice is sufficient. Otherwise ask before initializing a destination. Keep a recommendation pending. For improvements, ask what needs fixing and what must stay unchanged. For new work, ask who needs to do what.
- When real project setup starts, retain the original brief privately under the existing workflow. Initialization generates the summary. Apply answers to the existing route, treatment, guided answers and design records first. Record additional material decisions from chat at each interview checkpoint. Never store credentials, raw chat, private links, personal data, account identifiers or grants in interview notes.

## Save before a project exists

For a requested pause or save during a real interview, preserve the answers even when no tool, approach, format or coordinator has been chosen. Never initialize work just to save. A tour stays fictional and file-free. For an existing project use its own interview command below.

1. Use the trusted scripts directory in the open accelerator. Run `accelerator_start.py --host HOST --save-only --intent unsure --work-parent PARENT` for undecided work, or supply the known intent. Always set HOST to the current assistant (`claude_code`, `codex` or `cursor`). For paired checkouts pass the approved absolute parent with `--workspace`. Use an approved durable local parent outside the checkouts. Resolve any hold. No connections, credentials, agent dispatch or source repository are needed. The assistant operates the helpers privately on Mac and Windows.
2. Run `interview_draft.py save --folder DRAFT` with a **new** private folder. Pipe a UTF-8 JSON object on standard input with an `items` array in the format below. Include a concise, confirmed `brief` with its real turn reference, the relevant answers and any open questions. Keep confirmed facts distinct from suggestions. Save only what the user supplied. Do not use a standalone note, sample values, access grants or placeholders. Verify with `interview_draft.py resume --folder DRAFT`. Give the user the location and explain what remains open. Stop for a save-only request.
3. On resume, use `interview_draft.py resume --folder DRAFT` against the named folder. Read the verified decisions, accept corrections, and ask just the first relevant unanswered question. When format is unclear, ask how people will use the result before naming options. For each update run `interview_draft.py update --folder DRAFT` with the current `revision` and changed `items` on standard input. Resolve each answered open item under its original ID, including the usage question when the format becomes clear. Check the new revision. If Markdown differs, preserve manual edits separately and reconcile before `interview_draft.py refresh --folder DRAFT`. Never infer an answer from a file edit.
4. When the user actually wants to proceed, run the ordinary preflight, routing, evidence and review checks again. Use the confirmed native options and append `--from-interview DRAFT --interview-revision REVISION` to **one** normal `analyst_project.py init` or `guided_workflow.py start` command. Use a fresh output outside the draft, beside the checkout for repository-based artifact work. The draft cannot authorize a connection, decide a route or confer permission to build. A saved migration still needs the usual treatment and fit checks. Preserve the original brief under the active workflow.
5. Verify the new project's `decisions.md` with its normal interview command. Resume of the original draft now returns the chosen project location and coordinator. For `starting` or `continued`, inspect that existing project before proceeding. Never create a replacement or dispatch from a draft. Route a second accelerator through the existing scoped handoff.

### Draft choices

Use ordinary interview topics below for goals, constraints, scope, audience, preservation and presentation. Keep questions under `open` in plain language. Only after an explicit choice, confirm these additional draft items with the indicated values. Unneeded fields stay absent. These entries check the choices passed to the project starter. They never apply a default.

| Draft item | When transferring |
|---|---|
| `work_type` | Confirm `migration`, `refactor` or `net-new`. A standalone artifact improvement uses `enhancement` at initialization. A new model uses `new_model`. |
| `destination` | For a selected artifact record the exact native surface. A report title or an existing dashboard name is insufficient. |
| `source_platform` | For a routed migration use the confirmed platform ID as passed to the starter. Keep unresolved source clues under `source_description`. |
| `treatment` | When migrating an artifact record the user's `preserve` or `redesign` choice. |

For a model-only start without a migration route, use `source_description` and `preserve` for relevant source context. A scoped handoff reuses its originating interview.

## Host procedure

Use the active checkout’s trusted interpreter and fixed first-party script. Keep host operations out of user-facing chat.

| Coordinator | Read the current record |
| --- | --- |
| Artifact Accelerator | `analyst_project.py interview --project PROJECT` |
| Data Model Accelerator | `guided_workflow.py interview --run RUN` |

1. On resume and before handing work to another agent, read the current record. The helper checks the summary against the structured project. Reuse settled answers. Keep the same owner, project, method, confirmed output and scope. Review open questions against the latest user message. Ask only about unresolved matters relevant to this task.
2. For a new or corrected answer, supply a private JSON file with `--document PATH` on that same command. Use the returned `revision` and an `items` list. Each item contains `id`, `status`, a short `value`, a nonsecret evidence `ref` such as a turn identifier, and optionally a short `reason`. On a revision conflict, reread and reconcile. Read back the new revision after the update.
3. Use `confirmed` only for what the user actually chose. Put suggestions under `proposed`, unresolved questions under `open`. Correct an answer by updating its ID with a new reference. Earlier answers remain in the structured history. A suggestion cannot replace a confirmed answer. Send any correction to an inherited answer back to the original coordinator. Use the original workflow for scope, route and design changes. Notes cannot set those fields.
4. Save a concise, nonsecret statement of the original request under `brief` with its turn reference. Put the agreed outcome under `goal`. The remaining topics are `scope`, `preserve`, `change`, `success`, `audience`, `constraints`, `presentation`, `connection_preference`, `browser_qa`, `tracker`, `source_description` and `destination_reason`. Keep optional skips scoped to the same project and verified account pair. Capture only decisions useful across the engagement. Keep individual data, report and domain details in approved excerpts.
5. Before dispatch, check the selected decision revision. Pass the scoped interview context with the worker task. Keep proposals, private setup details and unrelated choices out of specialist work. On a change, refresh only affected tasks. For paired work, carry the originating coordinator and existing boundary through the scoped handoff. Return findings to that owner. Do not run a second intake.

If `decisions.md` differs, compare it with the structured answers and ask about any genuine change in intent. Preserve manual edits separately and use `--refresh` to regenerate after reconciliation. Legacy projects keep their original behavior. Use `--refresh` to add the summary from saved evidence only if the name is available. Never overwrite unrelated notes. A summary, hash, recommendation or chat preference supplies no authority to read, write, deploy or publish.

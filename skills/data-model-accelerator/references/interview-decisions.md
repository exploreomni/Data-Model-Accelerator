# Interview decisions

Use one conversation and the saved coordinator. The private project’s `decisions.md` is the readable summary for the next session. The agent handles the files, commands and checks. Ask the user one plain-language question at a time in chat.

## When to record

- Keep the welcome, uncertainty and the sample tour in chat. Drop sample facts, choices and permissions on exit. Ask about the real goal if it is still unclear.
- Recover an existing project first. For new work, reuse the user's actual words and ask only what changes the next step. A connector, folder, example or source title cannot select a migration or destination.
- For a move, establish the source and scope, what needs to work the same way and what may change. Explain viable outputs based on that behavior. An explicit viable choice is sufficient. Otherwise ask before initializing a destination. Keep a recommendation pending. For improvements, ask what needs fixing and what must stay unchanged. For new work, ask who needs to do what.
- When real project setup starts, retain the original brief privately under the existing workflow. Initialization generates the summary. Apply answers to the existing route, treatment, guided answers and design records first. Record additional material decisions from chat at each interview checkpoint. Never store credentials, raw chat, private links, personal data, account identifiers or grants in interview notes.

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

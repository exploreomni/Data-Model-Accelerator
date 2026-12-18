# Connect privately on Windows or Mac

## What you do

1. **Choose the accounts in chat.** Confirm which source and Omni accounts the assistant may check. If the connections already cover the work, you're done.
2. **If a step needs an API, choose how to continue.** The assistant explains what the connection is missing. You can keep the current access, share an approved export, or use an approved secret store. On a private local computer you can choose **Open private .env**.
3. **Fill in the blank fields and save.** The assistant opens Notepad on Windows or TextEdit on Mac. Enter values only in the file. Keep `API_ORIGIN` unchanged. Save in place as plain UTF-8 and reply **Saved** in chat. If the file doesn't appear, say **It didn’t open**. You can skip this connection at any time.

Each file belongs to one service and API address. The file stores plain text outside the project. Prefer your organization's secret store on shared devices. Never send keys, tokens, screenshots of the file or secret values in chat.

## What the assistant handles

Run the [shared interview](start-omni.md) once for a new migration or a refactor before migration. Preserve saved workflows. The tour, standalone refactors and new builds keep their own paths. Keep every choice and recovery step in chat. Never delegate commands, environment changes, file creation, permissions repair or diagnostic output to the user. A host permission dialog belongs to the host. If denied, preserve progress and offer another supported route.

- Inspect both tool registries. Keep a working MCP per operation. Verify the adapter, endpoint, account and runtime before offering API access. On Windows a CLI listing alone is insufficient. An unqualified runner needs operator support. A key cannot fix it.
- Explain the specific gap, once. For example, “I can list the report but can’t read its SQL. Would you like to add API access for this step, use an approved export or continue with the information we have?” Remember a decline. Never ask the person for tool flags, profile names or technical identifiers the host already knows.
- After opt-in, use the approved private editor action. Never open a project editor, inspect the file through a general file tool, copy credentials into an argument, or expose values to either agent. Reopen the same file on request. If the session is remote, restricted or uncertain, use existing connections, an approved host store, an approved export or defer. Never force a local setting to bypass a hold.
- After **Saved**, validate locally. Reopen an incomplete profile without replacing edits. If origin or permissions fail, leave it alone. Changing the selected account or API address invalidates prior consent. Confirm the real account, identity and scope in chat before read-only verification. Setup grants no query, import, write or publication authority.

## Host integration

Use the matching release of both primary skills. Keep the following details internal. Resolve execution locality on the computer that would open the editor. Default to `auto`. Report `local` only with affirmative host evidence of an interactive private desktop. Never infer locality from the client name. Recheck after session changes.

1. Report only verified alternatives in `api_available`. After opt-in, select the API route for just the missing operation. A `prepare_api` step can use `accelerator_start.private_profile_step` with the current startup result and the same private `connections` object. Supply a fresh public account alias, a short nonsecret profile nickname and the confirmed HTTPS API origin. Use action `open` to open or reopen and `saved` after the user saves. Keep the current environment assessment. Present only the message and supported choices. No user-supplied commands or input streams.
2. A successful check registers only the public `api_profile` reference on that API account and selects it for the requested operation. Keep that inventory in protected host state across OAA and DMA. Re-run the interview. Retain the user's real scoped answer and verify identity separately. Never carry a grant across a different account, scope, origin, method, session or credential revision. After a correction, clear stale checks and consent for the affected connection. Keep the rest of the interview intact.
3. For an authorized client call, use `accelerator_start.profile_arguments(result, destinations)` with the current interview and the requested read operations mapped to independently established API origins. Append the returned public options to the approved client invocation. Both [preflight](migration-batches.md) implementations and OAA's visual host accept the source and Omni selections. The source option is `--source-api-profile` with provider and nickname joined by an equals sign. DMA's native model, draft and parity clients and OAA's Omni client use only `--omni-api-profile` and the Omni nickname. Never drop a selected profile or silently substitute ambient credentials. A missing binding blocks only that operation.
4. A managed Omni host must support `bind_selected_api_profile` and verify the selected origin and nickname with `api_profile_verified` true. Check support before collecting a credential. Reuse the existing policy, signed approvals, readback and retry limits. The host's own approved secret store needs no local file. Reconcile an uncertain operation before any retry.

The profile helper `api_setup.setup_action` also supports the individual steps `plan`, `prepare` with `open_local=True`, and `check`. Use the provider's field names from the plan. Sigma uses `SIGMA_CLIENT_ID` and `SIGMA_CLIENT_SECRET`. Omni uses `OMNI_API_TOKEN`. Use distinct profiles for source and Omni. Provider support varies by operation. A recognized profile format alone cannot establish support.

Storage is private to the account under `%LOCALAPPDATA%\.omni-accelerator-credentials` on Windows or `~/Library/Application Support/.omni-accelerator-credentials` on Mac. Keep files outside checkouts, engagement folders, sync and indexing. Never weaken storage protections to resume.

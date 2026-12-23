# Connect privately on Windows or Mac

## What you do

1. **Choose the accounts in chat.** Confirm which source and Omni accounts the assistant may check. If the connections already cover the work, you're done.
2. **If a step needs an API, choose how to continue.** The assistant explains what the connection is missing. You can keep the current access, share an approved export, or use an approved secret store. On a private local computer you can choose **Open private .env**.
3. **Fill in the fields for your chosen method and save.** The assistant opens Notepad on Windows or TextEdit on Mac. Enter values only in the file. Keep `API_ORIGIN` unchanged. Save in place as plain UTF-8 and reply **Saved** in chat. If the file doesn't appear, say **It didn’t open**. You can skip this connection at any time.

Each file belongs to one service and API address. The file stores plain text outside the project. Prefer your organization's secret store on shared devices. Never send keys, tokens, screenshots of the file or secret values in chat.

In Notepad, check the prefilled address before entering anything. If the tab is empty or shows another address, leave it unchanged and choose **The file looks different**. If no window appeared, choose **It didn’t open**. The assistant can offer a retry on the same private computer. You can also continue without connecting.

On Windows, the assistant pauses local file setup if storage appears private to one app or could be redirected. Use an approved connector, an approved secret store or continue offline. Leave existing credentials in place. Do not move, copy or recreate them to work around a storage warning.

## Which fields to use

Keep an existing working connection. If you choose a private profile, use one file per service. The assistant fills in the confirmed API address. If it looks wrong, stop and confirm the account in chat.

| Selected method | Fields in the private file | What happens next |
| --- | --- | --- |
| Looker access token | `API_ORIGIN` and `LOOKER_ACCESS_TOKEN` | Leave both client fields blank. An expired token needs replacement through the approved private route. |
| Looker API key | `API_ORIGIN`, `LOOKER_CLIENT_ID` and `LOOKER_CLIENT_SECRET` | Leave the token blank. Choose this only if the host supports login and you approve exchanging the pair for a temporary token. |
| Omni API | `API_ORIGIN` and `OMNI_API_TOKEN` | Use the separate Omni file. The Looker profile does not grant Omni access. |

**Already using an engagement .env?** Its field names come from the saved engagement request. An existing preflight can still use those names. Keep that file as it is. A private profile has its own exact field names and address. Choose **Compare field names** to see suggestions for Looker or Omni. For example, `LOOKERSDK_CLIENT_ID` may correspond to `LOOKER_CLIENT_ID` and `OMNI_API_KEY` may correspond to `OMNI_API_TOKEN`. Confirm the same service, account and address locally. Leave uncertain matches blank. Never copy a whole engagement file into a profile, combine the files or send their contents in chat.

## What the assistant handles

Run the [shared interview](start-omni.md) once for a new migration or a refactor before migration. Preserve saved workflows. The tour, standalone refactors and new builds keep their own paths. Keep every choice and recovery step in chat. Never delegate commands, environment changes, file creation, permissions repair or diagnostic output to the user. A host permission dialog belongs to the host. If denied, preserve progress and offer another supported route.

- Inspect both tool registries. Keep the selected connection for each operation. When Omni is undecided, [offer MCP and CLI setup](start-omni.md#choose-an-omni-connection) before proposing API access. Verify the adapter, endpoint, account and runtime before offering API access. On Windows a CLI listing alone is insufficient. An unqualified runner needs operator support. A key cannot fix it.
- Explain the specific gap, once. For example, “I can list the report but can’t read its SQL. Would you like to add API access for this step, use an approved export or continue with the information we have?” Remember a decline. Never ask the person for tool flags, profile names or technical identifiers the host already knows.
- After opt-in, use the approved private editor action. Never open a project editor, inspect the file through a general file tool, copy credentials into an argument, or expose values to either agent. Reopen the same file on request. If the session is remote, restricted or uncertain, use existing connections, an approved host store, an approved export or defer. Never force a local setting to bypass a hold.
- After **Saved**, validate locally. Reopen an incomplete profile without replacing edits. If origin or permissions fail, leave it alone. Changing the selected account or API address invalidates prior consent. Confirm the real account, identity and scope in chat before read-only verification. Setup grants no query, import, write or publication authority.

## Host integration

At the selected API step, route **Compare field names** to the `fields` action of the same private profile step. Supply only previously approved request metadata as `credential_names`. Omit it for a general guide. Never inspect an engagement file for names. Show only the returned guide. For ambiguous names, ask the lead to confirm the correct field privately.

Route **It didn’t open** to `not_visible` and **The file looks different** to `different_file`. These replies leave the file and connection alone. Present the returned options. Only an explicit reopen request can call `open` again. Recheck the same local session, account and address first. If storage is uncertain or the tab is wrong, pause file setup and offer an approved alternative. A launched editor never proves a visible file, a save or access.

For a private Looker profile, declare one full group from `options`. Treat the chosen source and target API origins as separate bindings. Do not guess aliases, copy values or turn a name match into proof of identity. The existing generic preflight uses `--env-file` alone. Never pass it alongside either profile flag. See [migration preflight](migration-batches.md).

For Looker, check the actual host and operation **before** offering API key login. Keep working MCP, supplied files and existing token access on their selected routes. The reviewed Artifact Accelerator connected capture can use the pair through its private pipe. A local check or a model preflight cannot log in. Confirm the API origin, intended user and permission for a temporary login and renewal during the scoped read. The operator must enable `--enable-looker-login` with `--enable-looker-capture` and the selected `--source-api-profile looker=NAME` at startup. Keep this option off for a supplied token. The host must separately verify the selected account and read scope. The [Looker login contract](https://docs.cloud.google.com/looker/docs/api-auth) uses short-lived tokens. If the host cannot support this path, offer a working connection, an approved export or a pause. Never ask for a key to fix an unavailable service.

A successful Looker file check reports the chosen `credential_mode` as `access_token` or `client_login`. Confirm any change of method before a read. Never infer consent from the presence of either field group.

Use the matching release of both primary skills. Keep the following details internal. Resolve execution locality on the computer that would open the editor. Default to `auto`. Report `local` only with affirmative host evidence of an interactive private desktop. Never infer locality from the client name. Recheck after session changes.

1. Report only verified alternatives in `api_available`. After opt-in, select the API route for just the missing operation. A `prepare_api` step can use `accelerator_start.private_profile_step` with the current startup result and the same private `connections` object. Supply a fresh public account alias, a short nonsecret profile nickname and the confirmed HTTPS API origin. Use action `open` to open or reopen and `saved` after the user saves. Keep the current environment assessment. Present only the message and supported choices. No user-supplied commands or input streams.
2. A successful check registers only the public `api_profile` reference on that API account and selects it for the requested operation. Keep that inventory in protected host state across OAA and DMA. Re-run the interview. Retain the user's real scoped answer and verify identity separately. Never carry a grant across a different account, scope, origin, method, session or credential revision. After a correction, clear stale checks and consent for the affected connection. Keep the rest of the interview intact.
3. For an authorized client call, use `accelerator_start.profile_arguments(result, destinations)` with the current interview and the requested read operations mapped to independently established API origins. Append the returned public options to the approved client invocation. Both [preflight](migration-batches.md) implementations and OAA's visual host accept the source and Omni selections. The source option is `--source-api-profile` with provider and nickname joined by an equals sign. DMA's native model, draft and parity clients and OAA's Omni client use only `--omni-api-profile` and the Omni nickname. Never drop a selected profile or silently substitute ambient credentials. A missing binding blocks only that operation.
4. A managed Omni host must support `bind_selected_api_profile` and verify the selected origin and nickname with `api_profile_verified` true. Check support before collecting a credential. Reuse the existing policy, signed approvals, readback and retry limits. The host's own approved secret store needs no local file. Reconcile an uncertain operation before any retry.

The profile helper `api_setup.setup_action` also supports the individual steps `plan`, `prepare` with `open_local=True`, and `check`. Use the provider's field names from the plan. Sigma uses `SIGMA_CLIENT_ID` and `SIGMA_CLIENT_SECRET`. Omni uses `OMNI_API_TOKEN`. For a verified Lightdash connection, use `LIGHTDASH_API_KEY` for a personal access token bound to the confirmed HTTPS origin. Keep it in the private editor. Read-only approval must be specific to the project and operations. A supplied export needs no token. Use distinct profiles for source and Omni. Provider support varies by operation. A recognized profile format alone cannot establish support.

Storage is private to the account under `%LOCALAPPDATA%\.omni-accelerator-credentials` on Windows or `~/Library/Application Support/.omni-accelerator-credentials` on Mac. Keep files outside checkouts, engagement folders, sync and indexing. Never weaken storage protections to resume.

# Add an API connection

Use this from [Start Omni](start-omni.md) for a new migration or a refactor before migration. Keep a saved run on its original connections. A tour needs no accounts. Standalone refactors, repairs and new builds keep their own setup.

## 1. Explain the gap

Inspect the host's available tools and public account labels for the source and Omni. Confirm the intended accounts and permission for read-only identity checks. If the approved connections cover the requested work, continue. Keep a working MCP for every operation it covers.

Offer the API when the user requests it or a specific operation is missing. Check for a reviewed adapter, required runtime, permission and matching endpoint first. Describe any missing prerequisite. The platform catalog includes export-only paths. Never collect a credential for a connector that cannot use it.

> I can list these workbooks, but this connection cannot read the SQL for two elements. The source API may provide it. Would you like to add API access for that step, continue with what we have, or provide an approved export?

If declined, record the deferred operation in the host's interview state and keep working on independent steps. If accepted, retain that operation's explicit API route and the other confirmed connections. API setup grants no execution, import, write or publication rights.

## 2. Match credential entry to the running host

Use the environment of the process that would use the credentials. The device displaying the chat can be different. Start with `api_setup.py plan` and pass the interview's `--environment auto|local|cloud|restricted|unknown`. Carry that choice into every subsequent setup command. Use `local` only when the host confirms the helper runs on the user's own machine. The helper checks for cloud or remote signals again before accessing profiles. A local choice cannot override them.

In Claude Code on the web, a remote workspace, a restricted session or an unknown environment, keep existing connections for the operations they cover. For the missing step, offer an approved host secret store if available, an approved export, or defer that step. Never create, open, check or prompt for a private profile there. A CLI name, operating system or terminal alone cannot establish that the user controls the machine. If the user switches sessions, check again.

Offer an existing approved host secret store first. The host can supply only the selected connector's expected environment variables at launch. This path needs no file or profile flag.

Only for a confirmed interactive local machine, offer **Open private .env** or **Masked local prompt**. Both store plaintext readable by processes running as that user. Prefer the secret store on a shared, managed or synchronized machine. Never ask for secrets in chat, tool arguments, a migration file or a recorded terminal. Never read the file into the conversation, source it in a shell or open it in an indexed project editor.

Use the trusted primary skill directory from the selected release. These examples assume the host confirmed local execution and the user chose the editor. Substitute the confirmed provider, a public profile nickname and the approved lowercase HTTPS origin without a path or trailing slash. Use a separate profile for each account and origin. The sample address is fictional.

**macOS** opens TextEdit after the user chooses the file option.

```sh
python3 -I -S -B scripts/api_setup.py plan --environment local --provider sigma --profile retail --origin https://api.example.invalid
python3 -I -S -B scripts/api_setup.py prepare --environment local --provider sigma --profile retail --origin https://api.example.invalid --open-local
```

**Windows** opens Notepad after the same choice.

```powershell
py -3.12 -I -S -B .\scripts\api_setup.py plan --environment local --provider sigma --profile retail --origin https://api.example.invalid
py -3.12 -I -S -B .\scripts\api_setup.py prepare --environment local --provider sigma --profile retail --origin https://api.example.invalid --open-local
```

Confirm the editor appeared before asking the user to save. A successful launch request can still leave the window invisible. If the editor fails or never appears, offer to reopen it or use a masked prompt. On the user's computer, close any open template and repeat the same `prepare` command with `--prompt-local` in place of `--open-local` in a private, unrecorded terminal.

The prompt can create a new profile or fill the original blank template. It preserves existing values and edits. If the file is partially filled, or changes during the prompt, review it in the local editor before retrying. Always run `check` after saving. Never simulate typing, request a screenshot or redirect a secret through the agent.

Ask the user to fill the relevant blank entries with raw values, leave `API_ORIGIN` unchanged, and save the file in place as plain UTF-8. Profiles are named `<provider>-<profile>.env` under `~/Library/Application Support/.omni-accelerator-credentials` on Mac or `%LOCALAPPDATA%\.omni-accelerator-credentials` on Windows. Keep this directory outside checkouts, engagement folders, indexing and sync. If policy or storage checks fail, use the approved host store. Never weaken file permissions to continue.

Windows checks both the long and short (8.3) directory names against known sync locations. If it reports `local_unsynced_storage_required`, use the approved secret store or a local profile outside those folders. Changing the spelling of the path does not change where the file is stored.

## 3. Verify and resume

After the user saves, run the matching local check.

```sh
python3 -I -S -B scripts/api_setup.py check --environment local --provider sigma --profile retail --origin https://api.example.invalid
```

```powershell
py -3.12 -I -S -B .\scripts\api_setup.py check --environment local --provider sigma --profile retail --origin https://api.example.invalid
```

The check revalidates ownership, file protections, origin and expected keys. It reports local readiness only. Correct an incomplete file in place. For a different account or origin, choose a new nickname. Retain only public labels and redacted status.

- For a configured source in the Artifact Accelerator, add `--source-api-profile sigma=retail` to the existing approved `scripts/visual_mcp.py` startup. Substitute the configured provider. Use its standard credential field names. Sigma requires the reviewed source operations runtime, pinned requests and separate grants. Its local doctor can check pins before any credential is entered.
- Other source profiles are `domo`, `hex`, `looker`, `metabase`, `microstrategy`, `periscope`, `powerbi`, `qlik`, `tableau`, `thoughtspot` and `webfocus`. The pinned request determines the origin. Power BI uses `https://api.powerbi.com` and Periscope uses `https://app.periscopedata.com`. Supply only tokens needed for the operation. Use the existing qualified source host for connected BI work from either accelerator.
- For Omni, repeat setup with `--provider omni` and the confirmed Omni origin. Pass only the nickname via `--omni-api-profile` on the approved Artifact Accelerator visual host or native client, or the Data Model Accelerator native Omni, draft or parity client. Keep the existing authority and target checks. A source API never requires replacing a working Omni MCP.

The [batch preflight](migration-batches.md) accepts the same two profile flags for the required credentials. Reuse those selections without copying values into the request.

When Omni delivery uses a managed host, including Windows, the host retains the credential. The host must support `bind_selected_api_profile`, resolve the public `scope.api_profile` with its approved credential mechanism, verify the selected profile and origin and return `api_profile_verified: true` during qualification. It must use that same binding for execution. Check this support before proposing a local profile. If unavailable, offer the host's own approved credential setup. Never bypass the managed runner.

Refresh only the affected client. Check identity, tenant, environment and scope once through its approved read operation after a real change. If a connection changes, invalidate its prior verification. Retain other selections, request budgets and journals. For bounded pre-project discovery use the host's changed nonsecret connection revision only after a verified correction. Never invent a revision to bypass a retry limit. An unresolved mismatch, missing capability or expired token holds only the work that needs it. Do not retry a query or publish automatically. Return to the same interview and ask separately before reading inventory.

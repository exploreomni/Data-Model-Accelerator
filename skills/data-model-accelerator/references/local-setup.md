# Use an existing checkout with no installation

For a first visit, open the approved workspace and say **Start Omni**. Follow the [shared guide](start-omni.md) once. The assistant checks the requested operations, uses a permitted local parent outside both checkouts and preserves prior decisions. The commands below are assistant diagnostics.

## Recover existing work

Open the folder that contains the approved accelerator checkout in your coding assistant. A complete skill folder also works. The same prompt applies on Windows, macOS and Linux:

> Use the Data Model Accelerator and Omni Artifact Accelerator from my local copies. Nothing can be installed. Continue from my saved answers, model decisions and existing source captures. Check which operations work in this workspace, use the normal review gates and tell me the exact next step if something is blocked.

## Agent entry and recovery

1. Locate the selected checkout, the user's existing input folder and any existing engagement. An installation check confirms which code is present. The read-only `workspace-check` tests the interpreter and filesystem for this operation. Verify the exact script selection on resume. A separate checkout containing a fix may be used for a start that never wrote a revision.
2. Use an existing approved Python interpreter. On Windows, check the running agent's interpreter or an existing `py -3` or `python.exe`. A Microsoft Store alias by itself is insufficient. Run the local helper directly, without package activation, admin rights, WSL or a vendor connection. Use the selected parent with `guided_workflow.py workspace-check` and `--workspace` internally. Handle any [API setup](api-setup.md) in chat and the local editor.

   On Windows 11 x64, use a fixed local NTFS workspace and an approved 64-bit x64 Python. The tour and basic interview can use Python 3.9 or later. Use Python 3.12 for migrations. Check the [isolated parser environment](migration-batches.md) only when the operation needs it, before requesting credentials. Existing source files can be read in their approved location. Choose a new run folder beside the source and let the helper create it with a private ACL. Keep private captures out of the checkout. For an existing run, add `--run "$run"` to the workspace check. On macOS/Linux, the same helper and arguments can be called with the existing `python3`.

3. **Choose start or resume from the files.** If a committed `state.json` or a recoverable revision exists, use `resume --run "$run"`. If the previous start stopped before its first revision, supply the existing nonsecret answers file to `start --repo "$source" --run "$run" --answers "$answers"`. Use the actual paths from the workspace. Preserve any nonempty folder of uncertain origin. Do not restart a registered engagement or move evidence to get around a failing check.
4. Inventory existing captures by their original path and hash. Raw SQL files, screenshots or API exports can support discovery. A generated-SQL evidence packet can also be registered via `record-evidence --kind looker_compiled_sql_evidence --path ...`. Keep unknown source queries, filter states, identities and parity in the outstanding work. Reuse intact evidence before requesting any new source activity. Hand the reviewed Topic and original source IDs to the Artifact Accelerator through the normal continuation protocol.
5. **When an operation is unavailable**, report the operation, the reason and what the agent preserved. On a machine without an approved interpreter or suitable private storage, the agent can still conduct the interview, reconcile supplied metadata, and organize a draft inventory of evidence references in the approved workspace. Leave executable gates pending. Keep separate authorization for live access, grants, warehouse execution and publishing. A local capture or transport that requires another runtime can wait while local design work continues.

For an Omni development model change, resume the same engagement, complete the design review, and use the [Windows development-branch workflow](omni-native-validation.md#windows-development-branch-workflow). The workspace check lists this operation as requiring an approved runner. It verifies local filesystem capability only. The model helper checks the exact destination, remote state and approval separately. Optional validation engines, live transports and release helpers each have their own requirements.

After the workspace check passes, continue in the original project or start intake. Use [Start Omni](start-omni.md#choose-the-right-read) for published-data questions through the chosen read-only connector. Keep App and dashboard drafts with the verified Artifact Accelerator and reuse the existing draft choice.

For a managed Windows project, use the [paired guide](start-omni.md) to check the selected release and recover the original pair on resume. Development-branch query plans, execution and mutations have separate runner permissions. Preserve the signed evidence with its original branch and destination. Use [migration parity](migration-parity.md), [linting](linting.md) and [deployment](deployment.md) for their individual execution requirements.

## Maintainer verification

Run the portable routing tests from the DMA checkout with `python -I -S -B -m unittest discover -s tests -p "test_windows*.py" -v`. On Windows 11 x64 with a fixed local NTFS temporary directory, also run `py -3 -I -S -B tests/native_windows_guided_smoke.py -v`. The native test exercises Windows locks, private state and recovery in the real filesystem. The [model helper guide](omni-native-validation.md#windows-development-branch-workflow) covers the separate signed model-change smoke test.

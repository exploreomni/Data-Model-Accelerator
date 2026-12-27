# Check the desktop handoff from DMA

For the first visit, open the Data Model Accelerator folder, say **Start Omni**
and use chat. Use the private editor only if you choose API setup. The QA operator
handles the test runner and records the evidence.

Follow the shared [desktop handoff checks](https://github.com/exploreomni/Omni-Artifact-Accelerator/blob/main/docs/windows-parity-tests.md#check-the-desktop-handoff)
from the paired Artifact Accelerator checkout. Repeat with each starting folder.
On a DMA start, resume in OAA with the same engagement. Verify one authenticated
review and a separate local preparation action. Preserve the saved decision
without requesting it again.

The offline rehearsal cannot verify a desktop session. Use the [paired release
guide](https://github.com/exploreomni/Omni-Artifact-Accelerator/blob/main/docs/windows-parity-tests.md)
for the full Windows qualification process and separate release checks.

## Check short and nested folders

Use the same reviewed pair and Python 3.12 in the offline test workspace. Start with a short private local parent such as `C:\Work` if approved. Repeat with checkout roots of 105 and 125 UTF-16 units, using the same revisions and content. Count each checkout name in its root. Confirm every tracked file is present and unchanged before running tests. Separately vary only the temporary location. Use ordinary folders on local NTFS. Keep links, synced storage and existing projects out of the test. Never change system settings or Git defaults.

Check an intentionally incomplete companion under a long path in a disposable copy. A trusted entry should offer a shorter private folder before asking for another checkout. Test a synced root and the app-data root without writing to either. Confirm folder review and setup both refuse them, show the reason in chat and preserve the originals. The tour and the undecided choice should still work without a parser runtime.

Run `python -I -S -B tests/run_windows_smoke.py PATHS` from the Data Model Accelerator checkout. Include `IR SM WB DMA PHASE2 EN-2 EN-5` for regression coverage. Keep optional runtime holds visible. Repeat the managed dashboard check from the paired Artifact Accelerator checkout.

Both entries should make the same routing decision. Long paths that work may have an advisory. An actual Windows path refusal must identify the affected step and offer a shorter location, with no write approval. Verify that the same revision succeeds there. A changed pin or line ending must still stop the check at either depth. Keep the final native Windows result separate from portable or simulated checks.

## Paired release checks

Run the paired PowerShell test in the Artifact Accelerator with `-MeasureDashboards` and a short `-WorkRoot` outside the checkouts. Record both shell editions and the two DMA checkout lengths above. Measure one or both Windows runs plus the Mac baseline. The timing check runs each dashboard case separately, then alongside the full DMA smoke selection above. Review actual overlap and pending optional coverage. No dependency installation or service sign-in is part of this run.

The paired test also runs `tests/branch_recovery_journey.py` in DMA with `--oaa-checkout` pointing to the selected Artifact Accelerator root. This uses synthetic read-only replies for both a saved branch check and branch review from each starting folder. Missing or expired sessions must prompt for a fresh request and scope review. A failed reconnection or changed scope must keep the operation on hold. The private handoff remains unsent.

Keep the two desktop worksheets and individual event records with the paired release matrix. A Windows event needs its own synthetic storage probe before saving, after saving and after restart, inside and outside the host. Use the paired guide for the complete record format. Signed-in branch reads and optional runtime coverage require separate approved checks.

## Offline smoke for maintainers

Run from the DMA checkout with the approved Python interpreter and local Git.
Use a standard Windows 11 x64 account on local NTFS. Repeat on Mac with the same
Python patch version. Users following Start Omni do not need these commands.

```text
python -I -S -B tests/run_windows_smoke.py
```

The default runs the 12 distinct modules in IR, SM, WB and DMA. Each runs in a
fresh isolated process with synthetic fixtures, a temporary home and no inherited
API settings. One Git test creates a local disposable repository. Keep the complete
run below ten minutes on the target laptop. Keep the full suite, optional dependency
checks, desktop workflow and paired qualification separate.

Use these selectors to repeat one group, combine groups or inspect the versioned
`dma_windows_smoke.v1` map. The map names tests to run for investigation. No
selector alone establishes that a requirement is complete.

```text
python -I -S -B tests/run_windows_smoke.py --list
python -I -S -B tests/run_windows_smoke.py IR SM
python -I -S -B tests/run_windows_smoke.py WB DMA
python -I -S -B tests/run_windows_smoke.py PHASE2
python -I -S -B tests/run_windows_smoke.py IR-7 GV-2 WT-7 WT-8
```

| Group | Checks |
| --- | --- |
| IR | Impact classification, candidate selection, scoped regression and wave execution |
| SM | Promotion, branch sequencing, regression and wave receipts |
| WB | Workbook plans, placement, overrides and promotion |
| DMA | Engagement stages, intake, register, work log, assurance, compiled evidence and modeling lint. Each DMA ID selects the shared seven-module investigation set. |
| PHASE2 | Client, host, index, predicates, [read-only branch audit](looker-branch-audit.md) and smoke runner controls |

Each module prints its elapsed time, exit code, counts, failing method names and
skip reasons. Save the output and `--list` together with revision and machine
details. The final summary identifies omitted mapped modules. The map also
lists tests outside the smoke set. An interrupt or expired ten-minute budget
marks unfinished modules separately from those never started. Rerun affected
selectors after investigating. A hard process kill may leave only progress lines.

- Exit 0 with `PASSED` covers the selected checks only. Only the two recognized
  link creation skips on native Windows with WinError 1314 can accompany it.
  Their methods remain unverified under `platform_holds`. Keep Windows
  unelevated and rerun them on a capable worker. Credential denial still runs.
- Exit 0 with `PENDING` means known checks still need an optional runtime.
  Review `dependency_holds` for affected test IDs, pinned versions, availability
  and the next action. Isolated Python can hide installed packages. A pending
  method cannot qualify that capability for release.
- Exit 1 means an assertion, test or launcher error. Exit 2 covers incomplete
  runs, unexpected skips, timeouts and invalid selectors. Review the individual
  results for any additional failures before rerunning.

### Optional signing and YAML checks

In chat ask to review optional smoke coverage. The paired host can offer
`dma-smoke-cpython312.v1` on an isolated CPython 3.12 virtual environment.
Keep the default run dependency-free. For maintainers these checks inspect
metadata only and never activate a profile.

```sh
python -I -S -B tests/run_windows_smoke.py --dependency-status DMA
python -I -S -B tests/run_windows_smoke.py --dependency-status --profile-wheels FOLDER DMA
```

The host supplies one local directory with exactly one compatible, locked wheel
each for cryptography, cffi, pycparser, PyYAML and sqlglot. The signed-off
distribution must cover this Python and platform. The deployment and migration parser locks pin the versions and hashes.
The Ubuntu signing lock covers Linux x64. The smoke profile separately pins
the reviewed CPython 3.12 compatible signing wheels for Windows x64, macOS
Arm64 and Linux Arm64. An unavailable wheel stays pending.
There is no automatic download, system install or fallback to site packages.

Bind `run_windows_smoke.profile_step` to the selectors and folder in the
approved host. On explicit opt-in pass a trusted approval callback that reviews
the exact runtime, wheels, hashes, source, lock and modules. It returns the
approved decision, scope digest, reference and expiry. Include the authenticated
`review` and its `review_sha256` for this exact scope, following the
[dependency vetting contract](../skills/data-model-accelerator/references/dependency-vetting.md). Keep that decision
outside the project and CLI. The isolated worker verifies the bytes again.
Only the two affected test modules receive the private dependencies.
Windows cleans up native libraries after the worker exits. A declined,
expired or mismatched review leaves coverage pending. Run `RT-3 RT-6 EN-3 EN-9`
for the focused synthetic regression checks.

## Check app storage on a disposable Windows account

Use a standard Windows 11 x64 test account on fixed local NTFS, with a disposable installation, synthetic data and a network-isolated worker. The QA operator handles this test. Keep the analyst in chat. Never open, copy or relocate an existing profile or engagement.

1. After test approval, run [the marker probe](../tests/native_windows_storage_probe.py) under the approved Python 3.12 with isolation enabled from each desktop host. Use **--create-disposable-marker** once per host. It creates an owner-only synthetic file in a new folder under local app data. Keep the returned random marker, location and identity digests in the private test log.
2. Run **--inspect-marker** with that marker in the same host and in a separate unpackaged process. Both location and file identity must match the original. Stop on any difference.
3. Open only the disposable synthetic.txt in Notepad under local app data in the folder named OmniStorageTest- followed by the marker. Check that the visible text ends with that marker. Stop if it is missing or different. Add a second line containing only **OK**, save as UTF-8 in place and close the tab.
4. In both processes run **--verify-editor-save** with that marker and **--expected-location** with the original location digest. Require editor_save_verified and matching post-save file identities. Repeat after restart. The original folder and resolved path must stay the same even if the editor replaced the file.
5. Hold qualification on any missing marker or mismatch. Only a separately approved disposable app removal test can establish behavior on uninstall. Dispose of the temporary test account afterwards. An observed match never authorizes a profile move or relaxes the private storage checks.

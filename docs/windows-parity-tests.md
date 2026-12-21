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
for the complete Windows preview qualification and the separate release checks.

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

- Exit 0 with `PASSED` covers the selected checks only.
- Exit 0 with `PENDING` means a known method still needs a supported runtime or
  host. Isolated checks omit optional signing and YAML dependencies. WinError
  1314 during link creation skips only the two link checks. The synthetic
  credential-file denial still runs. Keep Windows unelevated and verify actual
  link rejection separately on a capable host. A pending result cannot qualify
  that capability for release.
- Exit 1 means an assertion, test or launcher error. Exit 2 covers incomplete
  runs, unexpected skips, timeouts and invalid selectors. Review the individual
  results for any additional failures before rerunning.

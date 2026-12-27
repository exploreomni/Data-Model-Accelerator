# Windows text qualification

This is a maintainer check. Analysts stay in chat. For an unreadable file, follow the [guided intake procedure](../skills/data-model-accelerator/references/start-omni.md#reading-a-file-someone-supplied).

## Portable checks

Use `tests/text_fixtures.py` for synthetic text. It uses UTF-8 and disables
platform newline translation. Keep malformed inputs and exact byte fixtures
binary. Add newly converted modules to the required scope in
`scripts/check_text_encoding.py`. The isolated Windows test workers use
`-X utf8` as a fallback. Keep the portable probe on the default system codec
without that flag. Missing explicit codecs still fail the lint.

The separate manual `windows-encoding.yml` job runs only these standard-library checks on `windows-latest`. It uses the runner’s preinstalled CPython 3.12.10 x64 and stops if it is missing or mismatched. Review the checkout action and runner image before dispatch. Pass the full reviewed SHA for the selected ref. The workflow compares it to the actual checkout. Keep existing Ubuntu checks, platform locks and release criteria in force.

Use a disposable worker, the reviewed source commit, and an approved Python 3.12 x64 runtime. Keep the system code page unchanged. Use no tenant credentials, package installs, external services or caches. Record the exact commit, image, Python patch, system codec, UTF-8 mode and probe digest. Run the same probes on Mac. Require identical digests. The suite tests synthetic Windows-1252 bytes even when the host defaults to UTF-8.

```sh
python -I -S -B tests/windows_encoding_probe.py
python -I -S -B scripts/check_text_encoding.py
python -I -S -B tests/test_text_encoding.py
```

The lint checks product sources and converted tests. `--review` also inventories remaining test code. Missing, invalid and unreviewed dynamic codecs fail. An inline `# encoding-review: ...` can document a dynamic codec derived from an explicit source format. The reason must explain the contract on that call. Keep signed bytes intact. Use LF for canonical generated text and preserve CSV field newlines. The negative test removes the explicit encoding in memory and requires a line-specific failure.

## Windows 11 release gate

Hosted Windows Server cannot qualify secure desktop file handling. Until there is an approved disposable desktop worker, a maintainer must also test a clean pair of reviewed commits on Windows 11 x64 under a standard user on local NTFS, using Python 3.12 x64. Record both full commit IDs before and after testing. Use a clean offline environment, approved dependencies and synthetic inputs only. Never override host, ACL, isolation or runtime checks. Run the portable steps above, then the following from this checkout.

```powershell
python -I -S -B tests/test_text_recovery.py
if ($LASTEXITCODE -ne 0) { throw 'Guided intake checks failed.' }
python -I -S -B -m unittest discover -s tests -p "test_product_encoding.py" -v
if ($LASTEXITCODE -ne 0) { throw 'Product text checks failed.' }
python -I -S -B tests/run_windows_smoke.py IR SM WB DMA PHASE2
if ($LASTEXITCODE -ne 0) { throw 'Smoke checks failed.' }
```

Keep sanitized summaries for both repos. A nonzero exit, timeout or unexpected skip blocks sign-off. Record named platform exclusions and pending runtime coverage separately. A successful portable check or pending suite alone cannot qualify the desktop experience. Recheck saved work, unchanged original bytes, cancellation, reapproval after edits and editor-only credential recovery. Re-run on runtime or runner changes.

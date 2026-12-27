# Contributing

Use a focused branch and pull request. Keep user-facing behavior, security boundaries, independent expectations and documentation consistent. Public CI uses synthetic inputs and no customer credentials.

Submit original contributions you are authorized to license under the [project terms](LICENSE). When reusing code or documentation, identify its source and retain the applicable license, including the [historical MIT notice](LICENSE-MIT) for earlier DMA material. A separate commercial agreement can cover only the rights its signers control. [Notices](NOTICE.md)

## Run checks

Start with the standard-library checks. No dependency installation or customer data is needed.

```sh
python3.12 -I -S -B scripts/check_dependency_changes.py
python3.12 -I -S -B -m unittest discover -s tests -p 'test_dependency_profiles.py'
```

Select only the profile needed for the task. The input files describe the scope for review. They do not authorize package installation. Follow [dependency vetting](skills/data-model-accelerator/references/dependency-vetting.md) for the exact platform, artifact bytes, dependency tree and action before using any packages. Use a fresh isolated Python 3.12 environment per approved profile.

| Purpose | Review input | Linux CI lock |
| --- | --- | --- |
| Development and metadata contracts | `requirements-dev.txt` | `.github/requirements/development.txt` |
| Full maintainer qualification | `requirements-qualification.txt` | `.github/requirements/qualification.txt` |

The development profile includes metadata SQL tests, lint, signed contracts, source parsing and YAML generation. Full qualification adds native local dbt, BI simulations, document readers and their test fixtures. The Hex, Tableau and Power BI simulation profiles also require NumPy independently of image scanning. Use full qualification only for a separately approved regression run. It is unnecessary for onboarding or scanning a single document.

An approved full run uses the checksum-pinned Hex schema and runs `python -m unittest discover -s tests -v`. The Hex bootstrap requires a separate publisher download or an approved offline copy. Skips represent coverage gaps. The full CI job rejects every skip. See [reproduction commands and limits](docs/qualification.md).

For changes to file handling, run the [portable and desktop Windows text checks](docs/windows-encoding.md).

## Approve optional hosted test packages

The `hex`, `tableau`, `powerbi` and `qualification` jobs check for a scoped approval before installing anything with pip. Approval covers the specified synthetic job only. A maintainer can reuse it while the review and decision remain current and unchanged. Users starting an accelerator never go through this process.

1. In a trusted Linux checkout of the reviewed revision, run `python3.12 -I -S -B .github/scripts/optional_ci.py` to list the scopes and their digests. Inspect the job, runtime, installer, provenance and every locked artifact. The command never creates approvals.
2. Have the authorized operator verify the evidence and human decision under the [dependency policy](skills/data-model-accelerator/references/dependency-vetting.md). For each approved job, supply its key above in a JSON object. The value contains the authenticated `review` record, `scope_sha256`, `review_sha256` (canonical digest of that record), `decision`, opaque `reference` and timezone-aware `expires_at`. Both records must cover the same scope. Include only non-sensitive metadata and evidence digests.
3. Publish this object as the `DMA_OPTIONAL_CI_REVIEWS` environment variable in the dedicated GitHub Actions environment `dma-optional-ci`. Only administrators may manage that environment. Keep it free of credentials. The workflows reject a matching repository or organization variable to prevent fallback. Protect the workflows and the approval check independently. Variables are visible to workflows and the checker cannot authenticate the person who set one. Leave the jobs blocked if that boundary is unavailable. Never store real approvals in a pull request or test fixture.
4. Remove a revoked entry immediately, cancel affected runs and re-review new advisories or changes to the scope. Missing, expired, blocked, or mismatched evidence stops the affected job. The advisory audits and full regression checks still apply.

## Reproduce the hardened Linux CI environment

CI uses Ubuntu 24.04 x86_64 and Python 3.12. After approval of the installer and selected closure, reproduce the development environment in a fresh Linux virtual environment. For approved full qualification, substitute `qualification.txt` for `development.txt` in the final install command in a separate environment.

```sh
python -I -S -B scripts/check_dependency_changes.py
python -I -S -B .github/scripts/update_locks.py --check
python -I -S -B .github/scripts/offline_wheels.py .github/requirements/bootstrap.txt
python -I -S -B .github/scripts/offline_wheels.py .github/requirements/development.txt
python -m pip check
```

The complete locks include transitive dependencies. Native dbt wheels use exact
publisher URLs and hashes instead of executing downloader source distributions.
Keep the `dbt-v2` and `dbt-oss` locks in separate virtual environments from Core.
The locks target Linux x86_64, not macOS or customer deployment platforms.

## Prepare a dependency update

Dependabot groups routine Python updates by dependency across directories.
Use **Actions → Prepare dependency review** after reviewing the proposed
version and approving the resolver. Select a trusted clean revision, enter its
full commit SHA, reviewed Linux wheel SHA-256 and one exact `package==version`. The Ubuntu job finds the
matching source pins, updates any pinned release hashes and follows nested
requirements to regenerate just the affected environments. Conflicting versions,
native packages, installer changes and missing direct pins require a separate
source review. Keep bot-generated lock edits out of the starting revision.

For a transitive fix, add an exact pin to the owning inputs, review the source
inventory entries and include the target wheel digest in a
`Reviewed-Wheel-SHA256: <digest>` commit trailer. For an already reviewed batch, repeat the trailer once per
distinct Linux wheel. Each new wheel must still match an approved digest,
the canonical package name and the exact requested version. Push the reviewed commit to
`codex/lock-refresh/<full-commit-sha>` to start the same read-only job. Normal CI remains active and may report stale locks
on the input-only commit. Use the completed proposal for the release PR.

On the same clean revision, check the job succeeded and extract its patch from
the log. Use a new file outside the checkout. Inspect the displayed changes,
including package origins, version changes and every new digest, before applying.

~~~sh
gh run view "$RUN_ID" --log | python3.12 -I -S -B .github/scripts/refresh_locks.py --extract > ../review.patch
git apply --stat ../review.patch
git apply --check ../review.patch
~~~

After review, apply with `git apply ../review.patch`. The log checksum detects
truncation and revision mix-ups. It does not authenticate the operator or approve
the diff. The job cannot commit, change review records or merge. Verify the
updated inventory and locks, renew affected optional reviews independently and
require passing advisory audits and regression checks on the final revision.
If the log reports a desktop review, independently check the changed requirements,
platform wheels and dependency markers for CPython 3.12 before updating the matching
pins in [the smoke profile](tests/windows_smoke_profile.py). The proposal leaves
these pins untouched. Run the offline checks before pushing the release branch.

~~~sh
python3.12 -I -S -B -m unittest discover -s tests -p 'test_windows_smoke*.py'
~~~

For an approved Linux worker, the equivalent command is
`python3.12 -I -S -B .github/scripts/refresh_locks.py --update package==version --wheel-sha256 "$DIGEST"`.
Omit `--update` for prepared source edits. Use a disposable checkout.

To update dependencies, change the owning source requirements. Resolve on an
isolated Ubuntu 24.04 x86_64 worker with CPython 3.12 so environment markers
match CI. Only the universal bootstrap lane is portable. Offline verification
works without the resolver. The tool is separate from the CI installer.

Follow the [dependency review](skills/data-model-accelerator/references/dependency-vetting.md)
before acquiring or loading the exact [PyPA pip wheel](https://pypi.org/project/pip/26.3.1/#files)
pinned in [lock metadata](.github/requirements/lock-metadata.json). Check the
publisher attestation, bundled components, trust roots and current advisories.
Use a credential-free worker with network access limited to reviewed publishers.
After scoped approval, provide the local wheel explicitly.

~~~sh
python3.12 -I -S -B .github/scripts/update_locks.py --pip-wheel /approved/pip-26.3.1-py3-none-any.whl --wheel-sha256 "$DIGEST"
~~~

The generator verifies a private copy before use. The standard-library downloader fetches the pinned
artifacts. Pip resolves local wheels offline and installs nothing during generation.
Pin new transitive versions explicitly and supply one reviewed wheel digest per change. Use one or more `--lane NAME` options for a
scoped change. Existing transitive pins constrain resolution. If they conflict,
review and explicitly pin the required changes in the owning inputs. Unchanged
locks retain their original generator comments and exact approved bytes. New
selections carry the selected target wheel's SHA-256. Review every package, URL
and hash change. Run the advisory audit and qualification checks before merging.
Rebuild both development and qualification when their shared inputs change.
Keep the development lock free of document readers and simulation-only packages.
Check the affected deployment and simulation locks when their inputs also change.
Do not hand-edit lock digests to make stale locks pass. Native wheel updates also
require reviewed publisher provenance in `native-wheels.json`; the generator
checks the downloaded wheel identity and digest. For the complete advisory audit,
install the `security.txt` lock in a separate environment and run:

```sh
python .github/scripts/audit_locks.py
```

This audits every locked package, including direct wheels. URL requirements must
not be silently skipped. Security update proposals never auto-merge; the weekly
cooldown applies to routine version updates, not an approval to postpone urgent
security remediation.

## What belongs in Git

Keep runnable code, user/operator documentation, schema and license provenance, templates, regression tests and the smallest synthetic inputs/independent expectations needed to reproduce behavior. JSON is appropriate when it is a runtime contract, schema, fixture or integrity pin.

Keep generated execution reports, native dbt manifests, logs, databases, delivery ZIPs, temporary agent prompts, one-off audit output and internal implementation plans outside the checkout. Store run evidence in the engagement's governed output location or the relevant CI run. Do not commit customer exports or credentials.

Fixture pins protect reviewed executable inputs before macros or helper code run. When updating a fixture, review the actual changed bytes, preserve unrelated expected results, and update only the affected inventory deliberately. Never derive an independent expected result from the candidate merely to make a check pass.

Historical development records remain in Git history. Current docs should explain how to use or maintain the tool; durable architecture decisions belong in `docs/adr/`.

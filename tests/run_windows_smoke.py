"""Versioned, synthetic DMA check groups. Run with python -I -S -B."""
import argparse
from contextlib import nullcontext, redirect_stderr, redirect_stdout
import errno
from hashlib import sha256
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
from time import monotonic
import unittest


TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / 'skills/data-model-accelerator/scripts'
_spec = importlib.util.spec_from_file_location('_dma_smoke_profile', TESTS / 'windows_smoke_profile.py')
profile = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(profile)
LINK_REASON = runpy.run_path(str(TESTS / 'windows_test_support.py'))['LINK_REASON']
VERSION = 'dma_windows_smoke.v1'
DEFAULT = ('IR', 'SM', 'WB', 'DMA')
# Test selectors describe candidate evidence, not a declaration of coverage.
GROUPS = {
    'IR': ('test_looker_model_impact', 'test_looker_regression', 'test_omni_migration_wave'),
    'SM': ('test_omni_migration_wave', 'test_looker_promotion', 'test_looker_regression'),
    'WB': ('test_looker_promotion', 'test_looker_workbook_plan'),
    'DMA': ('test_engagement_stages', 'test_migration_batch_intake', 'test_migration_register',
            'test_migration_work_log', 'test_looker_migration_assurance', 'test_looker_compiled_evidence',
            'test_modeling_lints'),
    'PHASE2': ('test_looker_wave_client', 'test_looker_wave_host', 'test_looker_wave_index',
               'test_looker_predicates', 'test_looker_branch_audit', 'test_looker_branch_check', 'test_looker_branch_review',
               'test_windows_smoke', 'test_windows_smoke_profile'),
    'PATHS': ('test_windows_paths',),
}
REQUIREMENTS = {
    **{f'IR-{i}': ('test_looker_model_impact',) for i in (1, 2, 3)},
    **{f'IR-{i}': ('test_looker_regression',) for i in (4, 5, 6, 7)},
    'IR-8': ('test_looker_regression', 'test_looker_predicates', 'test_looker_wave_host'),
    **{f'IR-{i}': ('test_looker_regression', 'test_omni_migration_wave') for i in (9, 10)},
    **{f'SM-{i}': ('test_omni_migration_wave',) for i in (1, 6)},
    **{f'SM-{i}': ('test_looker_promotion',) for i in (2, 3)},
    **{f'SM-{i}': ('test_looker_regression', 'test_omni_migration_wave') for i in (4, 5)},
    **{f'WB-{i}': ('test_looker_workbook_plan',) for i in (1, 2, 3, 4)},
    **{f'WB-{i}': ('test_looker_promotion',) for i in (5, 6)},
    **{f'DMA-{i}': GROUPS['DMA'] for i in range(1, 11)},
    'RG-1': ('test_looker_wave_client', 'test_looker_wave_host'),
    'RG-2': ('test_looker_wave_index', 'test_looker_regression'),
    'RG-3': ('test_looker_wave_index',),
    'RG-4': ('test_looker_predicates', 'test_looker_wave_host'),
    'GV-1': ('test_looker_wave_host', 'test_looker_predicates'),
    'GV-2': ('test_looker_branch_audit', 'test_looker_wave_client'),
    'WT-7': ('test_engagement_stages', 'test_looker_compiled_evidence', 'test_windows_smoke'),
    'RT-1': ('test_looker_branch_check',),
    'RT-3': ('test_windows_smoke', 'test_windows_smoke_profile', 'test_engagement_stages', 'test_modeling_lints'),
    'RT-6': ('test_looker_branch_review', 'test_looker_branch_audit', 'test_looker_wave_client'),
    'EN-9': ('test_windows_smoke',),
    'RT-5': ('test_looker_branch_check', 'test_looker_wave_host', 'test_looker_wave_client', 'test_looker_predicates'),
    'WT-8': ('test_windows_smoke',),
    'EN-3': ('test_text_encoding',),
    'EN-5': ('test_text_encoding',),
    'EN-2': ('test_product_encoding',),
    'EN-7': ('test_text_recovery',),
    'EN-8': ('test_text_recovery',),
}
SUITES = {**GROUPS, **REQUIREMENTS}
KNOWN = tuple(dict.fromkeys(module for group in SUITES.values() for module in group))
BUDGET = 600
SIGNING = 'Optional cryptography dependency is required for signed review tests'
YAML = 'Optional YAML parser unavailable'
SIGNING_CASES = {
    'test_component_changes_and_per_plan_source_cache', 'test_cosmetic_change_keeps_approval',
    'test_decision_roundtrip_stale_rejected_and_answer_not_approval', 'test_effort_binding_and_stale_reassessment',
    'test_end_to_end_plan_preserves_original_runs_and_tamper_invalidates_children',
    'test_scoped_source_and_definition_changes_keep_unrelated_scope',
    'test_semantic_entrypoint_requires_actual_physical_outputs_and_current_guidance',
    'test_semantic_only_decision_does_not_block_warehouse_design',
}
YAML_CASES = {
    'test_clean_page_passes', 'test_command_line_reports_and_exits_non_zero_on_a_failed_gate',
    'test_malformed_unsupported_and_wrong_shape_yaml_leave_the_gate_unverified',
    'test_native_and_packaged_semantic_files_are_checked_in_any_layout',
    'test_placement_flags_stored_ratios_and_query_time_fixed_rules',
    'test_semantic_descriptions_reject_migration_language', 'test_semantic_placement_uses_the_canonical_view_id',
}
LINK_CASES = {
    'test_engagement_stages.StageTests.test_source_symlink_rejected',
    'test_looker_compiled_evidence.LookerCompiledEvidenceTests.test_sidecar_symlink_rejected',
}
PATH_DIAGNOSTIC = dict(
    diagnostic='windows_path_too_long',
    recovery='Windows rejected a long path. Retry with the reviewed test copy and temporary files '
             'in shorter, private local folders. Leave saved work and system settings unchanged.')


def _long_path(error):
    # A launcher can wrap the OS error. Never infer a cause from exception text.
    if sys.platform != 'win32':
        return False
    for _ in range(8):
        if isinstance(error, OSError):
            code = getattr(error, 'winerror', None)
            return code == 206 or (code is None and error.errno == errno.ENAMETOOLONG)
        if error is None:
            break
        error = error.__cause__ or error.__context__
    return False


class SmokeResult(unittest.TestResult):
    path_error = False

    def _exc_info_to_string(self, err, test):
        # Includes setup, teardown and subtest errors before unittest flattens them.
        if _long_path(err[1]):
            self.path_error = True
            return PATH_DIAGNOSTIC['recovery']
        return super()._exc_info_to_string(err, test)


def selection(groups):
    return list(dict.fromkeys(module for key in groups for module in SUITES[key]))


def skip_status(key, reason):
    module, _, name = key.rpartition('.')
    if ((module == 'test_engagement_stages.StageTests' and reason == SIGNING and name in SIGNING_CASES)
            or (module == 'test_modeling_lints.ModelingLintTests' and reason == YAML and name in YAML_CASES)):
        return 'runtime_pending'
    if sys.platform == 'win32' and reason == LINK_REASON and key in LINK_CASES:
        return 'platform_skipped'
    return 'unexpected_skip'


def run_module(name):
    """One isolated process, returning only known test identifiers and counts."""
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        suite = unittest.TestLoader().discover(str(TESTS), pattern=name + '.py')
        count = suite.countTestCases()
        result = SmokeResult()
        suite.run(result)
    skipped = []
    for case, reason in result.skipped:
        status = skip_status(case.id(), reason)
        skipped.append(dict(case=case.id(), status=status, reason=reason if status != 'unexpected_skip' else 'unexpected'))
    failures = [getattr(test, 'test_case', test).id() for test, _ in result.failures]
    failures += [test.id() for test in result.unexpectedSuccesses]
    errors = [getattr(test, 'test_case', test).id() for test, _ in result.errors]
    failed, errored = sorted(set(failures)), sorted(set(errors))
    executed = max(0, result.testsRun - len(skipped))
    incomplete = (not executed or count != result.testsRun or result.expectedFailures
                  or any(s['status'] == 'unexpected_skip' for s in skipped))
    passed = executed - len(set(failed + errored)) - len(result.expectedFailures)
    status = ('ERROR' if errors else 'FAILED' if failures else 'INCOMPLETE' if incomplete
              else 'PENDING' if any(s['status'] == 'runtime_pending' for s in skipped) else 'PASSED')
    return dict(module=name, status=status, discovered=count, executed=executed,
                passed=max(0, passed), failed=failed, errors=errored, skipped=skipped,
                **(PATH_DIAGNOSTIC if result.path_error else {}))


def _windows(args, env, root, timeout, activation=None):
    sys.path.insert(0, str(SCRIPTS))
    import windows_files
    import windows_process
    work = root / 'private'
    windows_files.mkdir_private(work)
    git = shutil.which('git.exe')
    system = Path(os.environ['SYSTEMROOT']) / 'System32'
    env.update(PATH=os.pathsep.join(dict.fromkeys([str(system)] + ([str(Path(git).parent)] if git else []))),
               WINDIR=str(system.parent), USERPROFILE=str(work), TEMP=str(work), TMP=str(work),
               HOME=str(work), LOCALAPPDATA=str(work), TMPDIR=str(work))
    try:
        pin = (activation['scope']['runtime']['executable_sha256'] if activation
               else sha256(Path(args[0]).read_bytes()).hexdigest())
        return windows_process.run(args, env=env, cwd=work, timeout=timeout, max_stdout=1024*1024,
                                   max_stderr=1024*1024, expected_sha256=pin, input_bytes=_payload(activation))
    except windows_process.ProcessError as exc:
        if str(exc) == 'windows_process.timeout':
            raise subprocess.TimeoutExpired(args, timeout) from None
        raise


def _payload(activation):
    return json.dumps(activation, allow_nan=False).encode('utf-8') if activation else None


def _profile_child(name):
    # Invoked only by the trusted parent's approved run. There is no CLI
    # switch to load a profile, no startup hook, and no shared site path.
    packet = json.loads(sys.stdin.buffer.read(65537))
    scope = packet['scope']
    profile.need(name in profile.MODULES and name in scope['modules'] and
                 set(scope['modules']) <= set(KNOWN), 'profile_scope')
    return _module_exit(name, profile.verified(packet['directory'], scope, packet['grant']))


def _module_exit(name, context):
    try:
        with context:
            report = run_module(name)
    except OSError as error:
        if not _long_path(error):
            raise
        report = dict(module=name, status='ERROR', **PATH_DIAGNOSTIC)
    print(json.dumps(report))
    return exit_code(report['status'])


def _arguments(name, approved):
    prefix = [sys.executable, '-I', '-S', '-B']
    if sys.platform == 'win32':
        prefix += ['-X', 'utf8']
    runner = str(Path(__file__).resolve())
    if approved:
        child = 'import runpy,sys; sys.exit(runpy.run_path(sys.argv[1])["_profile_child"](sys.argv[2]))'
        return prefix + ['-c', child, runner, name]
    return prefix + [runner, '--module', name]


def isolated(name, timeout):
    return _isolated(name, timeout, None)


def _isolated(name, timeout, activation):
    args = _arguments(name, activation is not None)
    with tempfile.TemporaryDirectory(prefix='d-' if sys.platform == 'win32' else 'dma-') as td:
        root = Path(td).resolve()
        env = dict(HOME=str(root), TMPDIR=str(root), PATH=os.defpath, GIT_CONFIG_NOSYSTEM='1',
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0')
        if sys.platform == 'win32':
            result = _windows(args, env, root, timeout, activation)
        else:
            with subprocess.Popen(args, env=env, cwd=root, start_new_session=True, stdin=subprocess.PIPE if activation else subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
                try:
                    stdout, _ = child.communicate(input=_payload(activation), timeout=timeout)
                except (KeyboardInterrupt, subprocess.TimeoutExpired):
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    raise
                result = subprocess.CompletedProcess(args, child.returncode, stdout)
    try:
        report = json.loads(result.stdout)
        if (type(report) is dict and report['module'] == name
                and result.returncode == exit_code(report['status'])):
            return dict(report, exit_code=result.returncode)
    except (ValueError, KeyError, TypeError):
        pass
    return dict(module=name, status='ERROR', exit_code=result.returncode, reason='invalid_module_result')


def exit_code(status):
    return {'PASSED': 0, 'PENDING': 0, 'INCOMPLETE': 2, 'ERROR': 1, 'FAILED': 1}[status]


def _pending(modules):
    return {
        dep: sorted(prefix + '.' + method for method in methods)
        for dep, prefix, methods in (
            ('cryptography', 'test_engagement_stages.StageTests', SIGNING_CASES),
            ('pyyaml', 'test_modeling_lints.ModelingLintTests', YAML_CASES))
        if prefix.partition('.')[0] in modules
    }


def _holds(pending, reason, action, scope=None):
    try:
        pins = profile.locks()
    except (OSError, ValueError):
        pins = {}
    closure = {'cryptography': ('cryptography', 'cffi', 'pycparser'), 'pyyaml': ('pyyaml', 'sqlglot')}
    return [dict(dependency=name, version=pins.get(name, (None,))[0], profile=profile.PROFILE,
                 required_versions={dep: pins.get(dep, (None,))[0] for dep in closure[name]},
                 availability=profile.visibility(name), reason=reason, next_action=action,
                 wheel_sha256=scope['wheels'][name]['sha256'] if scope else None, tests=cases)
            for name, cases in pending.items() if cases]


def _coverage(results):
    pending, platform = {}, []
    for result in results:
        for row in result.get('skipped', []):
            if row['status'] == 'runtime_pending':
                name = 'cryptography' if row['reason'] == SIGNING else 'pyyaml'
                pending.setdefault(name, []).append(row['case'])
            elif row['status'] == 'platform_skipped':
                platform.append(dict(**row, verified=False, next_action='rerun_on_link_capable_worker'))
    return dict(dependency_holds=_holds(pending, 'runtime_pending', 'review_smoke_profile'),
                platform_holds=platform)


def _checked_report(name, report):
    """Reconcile child evidence before counting a module toward smoke coverage."""
    invalid = dict(module=name, status='INCOMPLETE', reason='invalid_module_result')
    if type(report) is not dict or report.get('module') != name:
        return invalid
    status = report.get('status')
    if status not in ('PASSED', 'PENDING', 'INCOMPLETE', 'FAILED', 'ERROR'):
        return invalid
    if 'diagnostic' in report or 'recovery' in report:
        if (sys.platform != 'win32' or status in ('PASSED', 'PENDING')
                or report.get('diagnostic') != PATH_DIAGNOSTIC['diagnostic']):
            return invalid
        report = dict(report, **PATH_DIAGNOSTIC)
    if status == 'ERROR' and 'discovered' not in report:
        if 'diagnostic' in report:
            return dict(module=name, status='ERROR', exit_code=1, **PATH_DIAGNOSTIC)
        return dict(module=name, status='ERROR', reason='invalid_module_result', exit_code=report.get('exit_code'))
    if (any(type(report.get(k)) is not int or report[k] < 0 for k in ('discovered', 'executed', 'passed'))
            or any(type(report.get(k, [])) is not list for k in ('failed', 'errors', 'skipped'))):
        return invalid
    skipped = []
    seen = set()
    for row in report.get('skipped', []):
        if (type(row) is not dict or set(row) != {'case', 'status', 'reason'}
                or type(row['case']) is not str or row['case'] in seen):
            return invalid
        seen.add(row['case'])
        expected = skip_status(row['case'], row['reason'])
        if (expected == 'unexpected_skip' or row['status'] != expected
                or not row['case'].startswith(name + '.')):
            row = dict(case=row['case'], reason='unexpected', status='unexpected_skip')
        skipped.append(row)
    if not report['passed'] <= report['executed'] <= report['discovered']:
        return invalid
    if status in ('PASSED', 'PENDING'):
        pending = any(row['status'] == 'runtime_pending' for row in skipped)
        if (report['discovered'] != report['executed'] + len(skipped)
                or report['passed'] != report['executed'] or report.get('failed') or report.get('errors')
                or report.get('exit_code', 0) != 0 or (status == 'PENDING') != pending):
            return invalid
        if not report['executed'] or any(row['status'] == 'unexpected_skip' for row in skipped):
            status = 'INCOMPLETE'
    return dict(report, status=status, skipped=skipped)


def run(groups, *, launch=isolated, emit=print):
    modules = selection(groups)
    results = []
    started = monotonic()
    for index, name in enumerate(modules):
        before = monotonic()
        remaining = BUDGET - (before - started)
        if remaining <= 0:
            break
        emit(f'[{index + 1}/{len(modules)}] {name}', flush=True)
        try:
            report = _checked_report(name, launch(name, remaining))
        except KeyboardInterrupt:
            report = dict(module=name, status='INTERRUPTED')
        except subprocess.TimeoutExpired:
            report = dict(module=name, status='TIMEOUT')
        except (OSError, ValueError, KeyError, RuntimeError) as error:
            report = dict(module=name, status='ERROR', reason='launcher_or_cleanup_error')
            if _long_path(error):
                report.update(PATH_DIAGNOSTIC)
        report['seconds'] = round(monotonic() - before, 3)
        results.append(report)
        emit(json.dumps(report, sort_keys=True), flush=True)
        if report['status'] in ('INTERRUPTED', 'TIMEOUT'):
            break
    elapsed = monotonic() - started
    statuses = {result['status'] for result in results}
    unrun = modules[len(results):]
    incomplete_modules = [r['module'] for r in results if 'discovered' not in r or r['status'] == 'INCOMPLETE']
    summary = dict(version=VERSION, groups=groups, seconds=round(elapsed, 3), under_ten_minutes=elapsed < BUDGET,
                   completed=len(results) - len(incomplete_modules), incomplete=incomplete_modules, unrun=unrun,
                   omitted=[m for m in KNOWN if m not in modules],
                   discovered=sum(r.get('discovered', 0) for r in results),
                   executed=sum(r.get('executed', 0) for r in results),
                   passed=sum(r.get('passed', 0) for r in results),
                   failures=sum(len(r.get('failed', [])) for r in results),
                   errors=sum(len(r.get('errors', [])) or int(r['status'] == 'ERROR') for r in results),
                   runtime_pending=sum(item['status'] == 'runtime_pending' for r in results for item in r.get('skipped', [])),
                   platform_skipped=sum(item['status'] == 'platform_skipped' for r in results for item in r.get('skipped', [])),
                   skipped=sum(len(r.get('skipped', [])) for r in results))
    summary.update(_coverage(results))
    if any(r.get('diagnostic') == PATH_DIAGNOSTIC['diagnostic'] for r in results):
        summary.update(PATH_DIAGNOSTIC)
    if unrun or elapsed >= BUDGET or statuses & {'INCOMPLETE', 'INTERRUPTED', 'TIMEOUT'}:
        summary['status'] = 'INCOMPLETE'
    elif statuses & {'FAILED', 'ERROR'}:
        summary['status'] = 'FAILED'
    elif incomplete_modules or not summary['executed']:
        summary['status'] = 'INCOMPLETE'
    else:
        summary['status'] = 'PENDING' if summary['runtime_pending'] else 'PASSED'
    emit(json.dumps(summary, sort_keys=True), flush=True)
    return summary


def approved_run(groups, wheelhouse, approve):
    """Host API only. The trusted operator authenticates the exact scope and worker."""
    groups = tuple(groups)
    modules = selection(groups)
    profile.need(set(modules).intersection(profile.MODULES) and callable(approve), 'approval_required')
    scope = profile.review(wheelhouse, modules)[0]
    try:
        grant = approve(json.loads(json.dumps(scope)))
    except Exception:
        raise profile.Hold('approval_unavailable') from None
    if grant is None or type(grant) is dict and grant.get('decision') == 'declined':
        raise profile.Hold('approval_declined')
    profile.check_grant(scope, grant)
    if not runpy.run_path(str(TESTS.parent / 'scripts/check_text_encoding.py'))['scan']()['passed']:
        raise profile.Hold('encoding_gate_failed')
    if not runpy.run_path(str(TESTS.parent / 'scripts/check_dependency_changes.py'))['scan']()['passed']:
        raise profile.Hold('dependency_inventory_changed')
    profile.need(profile.review(wheelhouse, modules)[0] == scope, 'profile_changed')
    packet = dict(directory=str(Path(wheelhouse).absolute()), scope=scope,
                  grant={k: grant[k] for k in ('reference', 'decision', 'scope_sha256', 'expires_at', 'review', 'review_sha256')})
    def launch(module, timeout):
        if module not in profile.MODULES:
            return isolated(module, timeout)
        profile.check_grant(scope, grant)
        return _isolated(module, timeout, packet)
    return run(groups, launch=launch, emit=lambda *args, **kwargs: None)


def profile_step(groups, *, wheelhouse=None, approve=None):
    """Chat-safe status. Never call a credential, package manager or shared interpreter."""
    groups = tuple(groups)
    modules = selection(groups)
    pending = _pending(modules)
    base = dict(profile=profile.PROFILE, authorizes_write=False, platform_holds=[], choices=['Continue without optional coverage'])
    if not pending:
        return dict(base, status='PENDING', dependency_holds=[], next_action='select_dma',
                    message='Select the signing and YAML checks to review this profile.')
    reason = 'missing_wheel_folder'
    try:
        profile.runtime()
        profile.locks()
        if wheelhouse is not None:
            if approve is not None:
                summary = approved_run(groups, wheelhouse, approve)
                passed = summary['status'] == 'PASSED'
                return dict(base, status=summary['status'], dependency_holds=summary['dependency_holds'],
                            platform_holds=summary['platform_holds'], passed=summary['passed'],
                            executed=summary['executed'], skipped=summary['skipped'],
                            next_action='review_results' if passed else 'review_remaining_checks',
                            message=summary.get('recovery', 'Review the smoke results. Skipped capabilities remain unverified.'))
            scope = profile.review(wheelhouse, modules)[0]
            return dict(base, status='REVIEW', next_action='request_exact_profile_approval',
                        dependency_holds=_holds(pending, 'approval_required', 'review_profile', scope),
                        wheels=scope['wheels'], scope_sha256=profile.digest(scope),
                        choices=['Review the isolated profile', *base['choices']],
                        message='The local signing and YAML packages match the reviewed pins. Review them before use.')
    except profile.Hold as exc:
        reason = str(exc)
    except (OSError, ValueError, KeyError, TypeError, profile.BadZipFile) as error:
        if _long_path(error):
            return dict(base, status='PENDING', next_action='review_remaining_checks',
                        dependency_holds=_holds(pending, 'profile_unverified', 'review_remaining_checks'),
                        message=PATH_DIAGNOSTIC['recovery'], **PATH_DIAGNOSTIC)
        reason = 'profile_unverified'
    if reason in ('python312_required', 'private_venv_required', 'isolated_runner_required'):
        action, message = 'prepare_isolated_python312', 'These checks need an isolated Python 3.12 virtual environment.'
    elif reason.startswith('approval'):
        action, message = 'keep_pending', 'The optional checks remain pending without current approval.'
    elif reason.startswith('dependency_'):
        action, message = 'review_dependencies', 'The operator must verify the exact packages and their current security review.'
    elif reason == 'encoding_gate_failed':
        action, message = 'review_encoding_checks', 'Resolve the text encoding checks before using this profile.'
    else:
        action, message = 'review_local_wheels', 'Ask the operator to verify the complete local package set.'
    return dict(base, status='PENDING', reason=reason, next_action=action,
                dependency_holds=_holds(pending, reason, action), message=message)


def checked_run(groups):
    # Run once in the parent. EN-5 already checks the tree inside its conformance suite.
    if 'test_text_encoding' not in selection(groups):
        lint = runpy.run_path(str(TESTS.parent / 'scripts/check_text_encoding.py'))
        report = lint['scan']()
        print(json.dumps(dict(check='EN-5', status='PASSED' if report['passed'] else 'FAILED', **report)), flush=True)
        if not report['passed']:
            return 1
    inventory = runpy.run_path(str(TESTS.parent / 'scripts/check_dependency_changes.py'))['scan']()
    if not inventory['passed']:
        print(json.dumps(dict(check='dependency_inventory', status='FAILED', **inventory)), flush=True)
        return 1
    return exit_code(run(groups)['status'])


def main():
    parser = argparse.ArgumentParser(description='DMA Windows offline smoke, ' + VERSION)
    parser.add_argument('groups', nargs='*', help='IR SM WB DMA (default), PHASE2, PATHS, or selected requirement IDs')
    parser.add_argument('--list', action='store_true', help='print the versioned test map')
    parser.add_argument('--dependency-status', action='store_true', help='review optional runtime requirements only')
    parser.add_argument('--profile-wheels', type=Path, help='inspect local wheels only, requires --dependency-status')
    parser.add_argument('--module', choices=KNOWN, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.list:
        outside = sorted(p.stem for p in TESTS.glob('test_*.py') if p.stem not in KNOWN)
        print(json.dumps(dict(version=VERSION, groups=GROUPS, requirements=REQUIREMENTS, outside_map=outside), indent=2))
        return 0
    if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
        parser.error('use python -I -S -B tests/run_windows_smoke.py')
    if args.module and (args.dependency_status or args.profile_wheels) or args.profile_wheels and not args.dependency_status:
        parser.error('profile inspection requires --dependency-status only')
    if args.module:
        return _module_exit(args.module, nullcontext())
    if any(group not in SUITES for group in args.groups):
        parser.error('unknown selector, use --list')
    if args.dependency_status:
        print(json.dumps(profile_step(args.groups or DEFAULT, wheelhouse=args.profile_wheels), sort_keys=True))
        return 0
    try:
        return checked_run(args.groups or DEFAULT)
    except OSError as error:
        if not _long_path(error):
            raise
        print(json.dumps(dict(status='ERROR', **PATH_DIAGNOSTIC)))
        return 1


if __name__ == '__main__':
    sys.exit(main())

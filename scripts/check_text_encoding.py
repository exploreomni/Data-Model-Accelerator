"""Check Python text file encodings without importing or executing the scanned source."""
import argparse
import ast
import codecs
from collections import Counter
import io
import json
import os
from pathlib import Path
import re
import tokenize


ROOT = Path(__file__).resolve().parents[1]
COMMON = ('test_accelerator_interview.py', 'test_accelerator_start.py', 'test_migration_batch_intake.py',
          'test_windows_paths.py', 'test_text_encoding.py', 'test_text_recovery.py', 'text_fixtures.py', 'windows_encoding_probe.py')
CONVERTED = {
    'omni-artifact-accelerator': (
        'private_project.py', 'stage_gate_fixture.py', 'test_custom_chart_inventory.py',
        'test_custom_chart_publication.py', 'test_custom_chart_repair.py', 'test_custom_chart_rules.py',
        'test_dashboard_rebuild.py', 'test_dashboard_render.py', 'test_dashboard_render_custom.py',
        'test_dashboard_visual_native.py', 'test_experience_contract.py', 'test_looker_capture.py',
        'test_looker_maps.py', 'test_looker_parity.py', 'test_looker_presentation.py', 'test_looker_row_limits.py',
        'test_looker_workbook_audit.py', 'test_native_stage_gate.py', 'test_source_runner.py',
        'test_wave_parity_bridge.py'),
    'data-model-accelerator': (
        'disclosure_fixtures.py', 'run_windows_smoke.py', 'test_data_dictionary_v2.py', 'test_delivery_portal.py',
        'test_engagement_stages.py', 'test_guided_migration_workbook.py', 'test_guided_workflow.py',
        'test_looker_branch_audit.py', 'test_looker_branch_check.py', 'test_looker_branch_review.py',
        'test_looker_compiled_evidence.py', 'test_looker_migration_assurance.py', 'test_looker_model_impact.py',
        'test_looker_predicates.py', 'test_looker_promotion.py', 'test_looker_regression.py',
        'test_looker_wave_client.py', 'test_looker_wave_host.py', 'test_looker_wave_index.py',
        'test_looker_workbook_plan.py', 'test_metadata_contract.py', 'test_metadata_intake.py',
        'test_migration_register.py', 'test_migration_work_log.py', 'test_modeling_lints.py',
        'test_omni_contract.py', 'test_omni_destination.py', 'test_omni_filter_handoff.py',
        'test_omni_migration_wave.py', 'test_omni_native_independent.py', 'test_prepare_agent_input.py',
        'test_privacy_contract.py', 'test_product_encoding.py', 'test_windows_guided.py',
        'test_windows_smoke.py', 'test_windows_smoke_profile.py', 'windows_smoke_profile.py', 'windows_test_support.py'),
}
FIX = "Use encoding='utf-8' or the explicit codec required by the source format."
# These interfaces open streams, URLs, descriptors, images or archive entries.
OTHER_OPEN = {'os', 'tarfile', 'zipfile', 'gzip', 'bz2', 'lzma', 'webbrowser', 'Image', 'archive',
              'ZipFile', 'TarFile', 'opener', '_opener', 'build_opener', 'client', 'connection', 'session'}
REVIEW = re.compile(r'#\s*encoding-review:\s*(\S.+\S)\s*$')


def argument(call, name, index):
    for item in call.keywords:
        if item.arg == name:
            return item.value
    if len(call.args) > index and not any(isinstance(arg, ast.Starred) for arg in call.args[:index + 1]):
        return call.args[index]
    return None


def receiver(node):
    if isinstance(node, ast.Call):
        return receiver(node.func)
    return getattr(node, 'id', getattr(node, 'attr', ''))


def binary(mode):
    if isinstance(mode, ast.IfExp):
        return binary(mode.body) and binary(mode.orelse)
    return (isinstance(mode, ast.Constant) and isinstance(mode.value, str)
            and 'b' in mode.value and set(mode.value) <= set('rawxb+'))


def text_call(call, aliases):
    """Return the file API and its encoding argument, or None for a different API."""
    fn = call.func
    if isinstance(fn, ast.Name):
        if aliases.get(fn.id, fn.id) not in ('open', 'builtins.open', 'io.open'):
            return None
        method, offset = 'open', 1
    elif isinstance(fn, ast.Attribute) and fn.attr in ('read_text', 'write_text', 'open'):
        method = fn.attr
        obj = receiver(fn.value)
        owner = aliases.get(obj, obj).split('.')[-1]
        # Account for unbound Path methods as well as calls on path instances.
        offset = int(not isinstance(fn.value, ast.Call) and owner in ('Path', 'WindowsPath', 'PosixPath'))
        if method == 'open':
            if owner in OTHER_OPEN or any(kw.arg in ('timeout', 'pwd', 'force_zip64') for kw in call.keywords):
                return None
            if owner in ('io', 'builtins'):
                offset = 1
    else:
        return None
    if method == 'open':
        mode = argument(call, 'mode', offset)
        if binary(mode):
            return None
    index = {'open': 2, 'read_text': 0, 'write_text': 1}[method] + offset
    return method, argument(call, 'encoding', index)


def problem(encoding):
    if encoding is None:
        return 'missing_encoding'
    if not isinstance(encoding, ast.Constant):
        return 'unresolved_encoding'
    value = encoding.value
    if (not isinstance(value, str) or not value.strip()
            or value.lower() in ('locale', 'mbcs', 'oem')):
        return 'invalid_encoding'
    try:
        codecs.lookup(value)
    except (LookupError, ValueError):
        return 'invalid_encoding'
    return None


def inspect_source(source, filename):
    tree = ast.parse(source, filename=filename)
    aliases = {}
    calls = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            aliases.update((item.asname, item.name) for item in node.names if item.asname)
        elif isinstance(node, ast.ImportFrom):
            aliases.update((item.asname or item.name, f'{node.module}.{item.name}') for item in node.names
                           if item.name == 'open' or item.asname)
        elif isinstance(node, ast.withitem) and isinstance(node.optional_vars, ast.Name):
            owner = receiver(node.context_expr)
            if owner in ('ZipFile', 'TarFile'):
                aliases[node.optional_vars.id] = owner
        elif isinstance(node, ast.Call):
            calls.append(node)
    comments = {}
    if 'encoding-review:' in source:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            match = REVIEW.fullmatch(token.string) if token.type == tokenize.COMMENT else None
            if match:
                comments[token.start[0]] = match[1]
    checked = [(call, info) for call in calls if (info := text_call(call, aliases))]
    per_line = Counter(call.end_lineno for call, _ in checked)
    for call, (method, encoding) in checked:
        reason = problem(encoding)
        if not reason:
            continue
        row = dict(file=filename, line=call.lineno, call=method, reason=reason, fix=FIX)
        # A trailing reason may explain one dynamic codec. Never waive a missing or invalid one.
        comment = comments.get(call.end_lineno, '')
        if reason == 'unresolved_encoding' and per_line[call.end_lineno] == 1 and len(comment.split()) >= 3:
            row['exemption'] = comment
        yield row


def paths(root, review):
    kinds = [key for key in CONVERTED if (root / 'skills' / key).is_dir()]
    if len(kinds) != 1:
        raise ValueError('expected one accelerator checkout')
    selected = {'scripts/check_text_encoding.py'}
    required_tests = {'tests/' + name for name in COMMON + CONVERTED[kinds[0]]}
    selected.update(required_tests)
    def fail(error):
        raise error
    for part in ('scripts', 'skills', 'tests'):
        base = root / part
        if base.is_symlink() or not base.is_dir():
            raise ValueError('missing or linked source directory')
        if part == 'tests' and not review:
            continue
        for folder, dirs, files in os.walk(base, onerror=fail):
            if any((Path(folder) / child).is_symlink() for child in dirs):
                raise ValueError('linked source directory')
            selected.update((Path(folder) / f).relative_to(root).as_posix() for f in files if f.endswith('.py'))
    if not any(name.startswith('skills/') for name in selected):
        raise ValueError('missing product sources')
    for name in sorted(selected):
        yield name, name.startswith('tests/') and name not in required_tests


def scan(root=ROOT, review=False):
    result = dict(scanned=0, findings=[], exemptions=[], legacy=[])
    try:
        for name, legacy in paths(root, review):
            path = root / name
            try:
                if path.is_symlink() or not path.is_file():
                    raise ValueError('expected regular file')
                source = path.read_text(encoding='utf-8-sig')
                for row in inspect_source(source, name):
                    key = 'exemptions' if 'exemption' in row else 'legacy' if legacy else 'findings'
                    result[key].append(row)
                result['scanned'] += 1
            except (OSError, SyntaxError, ValueError, tokenize.TokenError, RecursionError) as exc:
                result['findings'].append(dict(file=name, line=getattr(exc, 'lineno', None), reason='scan_failed',
                                               fix='Restore readable, syntactically valid UTF-8 Python source.'))
    except (OSError, ValueError):
        result['findings'].append(dict(file='.', line=None, reason='scope_unavailable',
                                       fix='Check the complete scripts, skills and tests directories.'))
    result['passed'] = bool(result['scanned'] and not result['findings'])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--review', action='store_true', help='Also list legacy test findings for later conversion')
    result = scan(review=parser.parse_args().review)
    print(json.dumps(result, indent=2))
    return int(not result['passed'])


if __name__ == '__main__':
    raise SystemExit(main())

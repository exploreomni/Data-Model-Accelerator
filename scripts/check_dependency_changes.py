"""Compare dependency manifests with the reviewed inventory. No installer or Git needed.

Run from a source checkout or an unpacked source archive. Inventory and guard
changes require independent review. A matching digest only establishes drift
status and never grants permission to install or load a dependency.
"""
import argparse
import ast
import sys
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import unicodedata


ROOT = Path(__file__).resolve().parents[1]
INVENTORY = 'dependency-inventory.json'
# Explicit pruning keeps private work and generated environments out of the scan.
# Never trust a changed .gitignore to decide which source paths to review.
SKIP = {
    '.git', '.venv', 'venv', '.tox', '.nox', '__pycache__', '.pytest_cache',
    '.ruff_cache', '.mypy_cache', 'node_modules', 'site-packages',
    'engagements', 'outputs', 'output', 'artifacts', 'plans', '.plans', 'dist', 'build',
}
SKIP_ROOT = {'coverage', 'htmlcov', 'validation', 'workspaces'}
NAMES = {
    'pyproject.toml', 'setup.cfg', 'setup.py', 'pipfile', 'pip.conf', 'pip.ini',
    'uv.toml', 'pixi.toml', 'environment.yml', 'environment.yaml',
    'package.json', 'npm-shrinkwrap.json', 'pnpm-workspace.yaml',
    '.npmrc', '.yarnrc', '.yarnrc.yml', 'deno.json', 'deno.jsonc',
}


def _manifest(path):
    name = path.name.casefold()
    if path.parts[:2] in (('.github', 'actions'), ('.github', 'workflows')):
        return name.endswith(('.yml', '.yaml'))
    if path.as_posix() == '.github/scripts/prepare_runner.sh':
        return True
    if name in NAMES or name.endswith(('.lock', '.lockb', '-lock.json', '-lock.yaml', '-lock.yml')):
        return True
    if name == 'pylock.toml' or name.startswith('pylock.') and name.endswith('.toml'):
        return True
    parts = {part.casefold() for part in path.parts[:-1]}
    if parts & {'requirements', 'constraints'} and name.endswith(('.in', '.txt', '.json', '.pip')):
        return True
    return bool(re.fullmatch(r'(?:.*[._-])?(?:requirements?|constraints?)(?:[._-].*)?', name)
                and ('.' not in name or name.endswith(('.txt', '.in', '.pip'))))


def _safe_mode(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('linked source entry')
    return info.st_mode


def _unique_paths(paths):
    folded = {unicodedata.normalize('NFC', name).casefold() for name in paths}
    if len(folded) != len(paths):
        raise ValueError('ambiguous path')


def _imports(path):
    # Static inspection only. Include literal dynamic imports. Never resolve,
    # install or import project or third-party modules to identify a package.
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(item.name.split('.')[0] for item in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            roots.add(node.module.split('.')[0])
        elif isinstance(node, ast.Call) and node.args:
            fn = node.func
            name = getattr(fn, 'id', None) or getattr(fn, 'attr', None)
            arg = node.args[0]
            if name in {'import_module', '__import__'} and isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                roots.add(arg.value.split('.')[0])
    # Local helper imports are included too. Creating a local file with the
    # same name must never remove a package from the review set.
    return roots - sys.stdlib_module_names - {''}


def _discover(root):
    found, imports = {}, {}
    todo = [root]
    while todo:
        folder = todo.pop()
        for path in folder.iterdir():
            if path.name in SKIP or (folder == root and path.name in SKIP_ROOT):
                continue
            mode = _safe_mode(path)
            relative = path.relative_to(root)
            if stat.S_ISDIR(mode):
                todo.append(path)
            elif _manifest(relative):
                if not stat.S_ISREG(mode):
                    raise ValueError('nonregular manifest')
                found[relative.as_posix()] = path
            elif path.suffix == '.py' and (relative.parts[0] in {'skills', 'scripts'}
                                            or relative.parts[:2] == ('.github', 'scripts')):
                if not stat.S_ISREG(mode):
                    raise ValueError('nonregular source')
                names = _imports(path)
                if names:
                    imports[relative.as_posix()] = sorted(names)
    _unique_paths(found)
    _unique_paths(imports)
    return found, imports


def _digest(path):
    data = path.read_bytes()
    if path.suffix.casefold() != '.lockb':
        data = data.replace(b'\r\n', b'\n')
    return hashlib.sha256(data).hexdigest()


def _object(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError('duplicate key')
    return values


def _load(root):
    path = root / INVENTORY
    if not stat.S_ISDIR(_safe_mode(root)) or not stat.S_ISREG(_safe_mode(path)):
        raise ValueError('invalid inventory path')
    doc = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_object)
    if (type(doc) is not dict or doc.keys() != {'schema_version', 'manifests', 'imports'}
            or type(doc['schema_version']) is not int or doc['schema_version'] != 1
            or type(doc['manifests']) is not dict or not doc['manifests']):
        raise ValueError('invalid inventory')
    expected = doc['manifests']
    _unique_paths(expected)
    for name, pin in expected.items():
        relative = PurePosixPath(name)
        if (relative.is_absolute() or relative.as_posix() != name or '..' in relative.parts
                or '\\' in name or ':' in name or not _manifest(relative)
                or type(pin) is not str or not re.fullmatch('[a-f0-9]{64}', pin)):
            raise ValueError('invalid inventory entry')
    if type(doc['imports']) is not dict:
        raise ValueError('invalid source inventory')
    return expected, doc['imports']


def scan(root=ROOT):
    """Return only relative manifest paths and fixed diagnostic codes."""
    root = Path(root)
    report = dict(passed=False, checked=0, added=[], removed=[], changed=[], imports_changed=[], errors=[])
    try:
        expected, expected_imports = _load(root)
    except (OSError, ValueError, RecursionError):
        report['errors'].append('inventory_invalid_or_unreadable')
        return report
    try:
        current, imports = _discover(root)
        report['imports_changed'] = sorted(name for name in imports.keys() | expected_imports.keys()
                                           if imports.get(name) != expected_imports.get(name))
        report['added'] = sorted(current.keys() - expected.keys())
        report['removed'] = sorted(expected.keys() - current.keys())
        # Never open a new, unreviewed manifest or resolve a path from the inventory.
        for name in sorted(current.keys() & expected.keys()):
            if _digest(current[name]) != expected[name]:
                report['changed'].append(name)
            report['checked'] += 1
    except (OSError, ValueError, SyntaxError, RecursionError):
        report['errors'].append('source_linked_ambiguous_or_unreadable')
    report['passed'] = not any(report[key] for key in ('added', 'removed', 'changed', 'imports_changed', 'errors'))
    return report


if __name__ == '__main__':
    argparse.ArgumentParser(description='Check the reviewed dependency inventory.').parse_args()
    result = scan()
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(0 if result['passed'] else 1)

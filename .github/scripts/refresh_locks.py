"""Prepare a reviewable dependency patch in a disposable, trusted checkout. No publishing."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
gen = SimpleNamespace(**runpy.run_path(str(HERE / 'update_locks.py')))
guard = SimpleNamespace(**runpy.run_path(str(gen.ROOT / 'scripts/check_dependency_changes.py')))
INVENTORY = gen.ROOT / guard.INVENTORY
METADATA = gen.LOCKS / 'lock-metadata.json'
PARSER = gen.SCRIPTS + 'requirements-migration-parsers.txt'
TOOLS = {path.relative_to(gen.ROOT).as_posix() for path in (HERE / 'update_locks.py', gen.HELPER)}
PIN = re.compile(r'^([\w.-]+)(\[[\w,.-]+\])?==([\w.+!-]+)((?: \\\n    --hash=sha256:[a-f0-9]{64})*)$',
                 re.MULTILINE | re.ASCII)


def sources():
    return {k for k in gen.input_hashes() if k.endswith(('.in', '.txt'))} | {PARSER}


def update_source_pins(request, paths):
    match = re.fullmatch(r'([a-zA-Z0-9][\w.-]*)==([0-9][\w.+!-]*)', request, re.ASCII)
    if not match:
        raise ValueError('Provide exactly one package==version')
    name, version = gen.canonical(match[1]), match[2]
    if name in {*gen.NATIVE.values(), 'pip'}:
        raise ValueError('Review native and installer updates separately')
    matches, versions = {}, set()
    for path in paths:
        content = path.read_text(encoding='utf-8')
        for row in PIN.finditer(content):
            if gen.canonical(row[1]) == name:
                if path in matches:
                    raise ValueError('Duplicate input pins')
                matches[path] = (content, row)
                versions.add(row[3])
    if len(versions) != 1 or version in versions:
        raise ValueError('Missing, conflicting or unchanged pins. Review owning source inputs.')
    hashes = None
    for path, (content, row) in matches.items():
        suffix = ''
        if row[4]:
            if hashes is None:
                hashes = sorted({item['digests']['sha256'] for item in gen.wheels.release(name, version)})
                if not hashes or any(not re.fullmatch('[0-9a-f]{64}', h) for h in hashes):
                    raise ValueError('Incomplete release hashes')
            suffix = ''.join(' \\\n    --hash=sha256:' + h for h in hashes)
        path.write_text(content[:row.start(3)] + version + suffix + content[row.end():],
                        encoding='utf-8', newline='\n')
    return {path.relative_to(gen.ROOT).as_posix() for path in matches if path.is_relative_to(gen.ROOT)}


def affected(before):
    changed = {k for k, v in gen.input_hashes().items() if k not in TOOLS and before['inputs'].get(k) != v}
    return sorted(name for name, paths in gen.LANES.items() if changed & gen.input_hashes({name: paths}).keys())


def check_scope(report, allowed):
    if (any(report[k] for k in ('errors', 'added', 'removed', 'imports_changed'))
            or set(report['changed']) - allowed):
        raise ValueError('Unexpected dependency drift. Review the inventory independently.')


def reviewed_wheels(values):
    if (not values or len(values) != len(set(values))
            or any(not re.fullmatch('[0-9a-f]{64}', v) for v in values)):
        raise ValueError('Supply one distinct reviewed SHA-256 per target wheel')
    return values


def refresh(request, pip_wheel, wheel_sha256):
    # Only the explicit pin edit made here may change inventory inputs. A pre-edited
    # branch has to carry the independently reviewed source inventory already.
    check_scope(guard.scan(), set())
    allowed = set()
    before = json.loads(METADATA.read_bytes())
    if request:
        if gen.input_hashes() != before['inputs']:
            raise ValueError('Start a grouped update on a clean, verified release')
        gen.check()
        allowed = update_source_pins(request, [gen.ROOT / p for p in sorted(sources())])
    lanes = affected(before)
    if not lanes:
        gen.check()
        if not guard.scan()['passed']:
            raise ValueError('No affected CI environment. Review standalone manifests manually.')
        print('Already current')
        return
    digests = reviewed_wheels(wheel_sha256)
    if request and len(digests) != 1:
        raise ValueError('One package update requires one reviewed digest')
    print('Regenerating ' + ', '.join(lanes))
    with tempfile.TemporaryDirectory(prefix='dma-review-') as temp:
        if pip_wheel is None:
            url, sha = gen.wheels.select('pip', gen.PIP_VERSION, {gen.PIP_SHA256}, {'py3-none-any': 0})
            pip_wheel = Path(temp) / 'resolver.whl'
            pip_wheel.write_bytes(gen.wheels.fetch(url, 8 * gen.wheels.MIB, sha))
        gen.generate(pip_wheel, None, lanes, digests)
    outputs = [METADATA] + [gen.LOCKS / (name + '.txt') for name in lanes]
    report = guard.scan()
    check_scope(report, allowed | {p.relative_to(gen.ROOT).as_posix() for p in outputs})
    original = INVENTORY.read_text(encoding='utf-8')
    manifests = json.loads(original)['manifests']
    for name in report['changed']:
        key = json.dumps(name) + ': '
        old = key + json.dumps(manifests[name])
        if original.count(old) != 1:
            raise ValueError('Ambiguous dependency inventory entry')
        new = guard._digest(gen.ROOT / name)
        print(f'Inventory review {name} {manifests[name]} -> {new}')
        original = original.replace(old, key + json.dumps(new))
    INVENTORY.write_text(original, encoding='utf-8', newline='\n')
    if not guard.scan()['passed']:
        raise ValueError('Result failed dependency inventory verification')
    gen.check()


def review_smoke_locks(locks):
    """Surface desktop changes without rewriting independently reviewed pins."""
    changes = {}
    for path, expected in locks.items():
        actual = hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
        if actual != expected:
            changes[path] = actual
    return changes


def proposal():
    # Keep workflow permissions read-only. The review patch never contains approval records.
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    diff = subprocess.check_output(['git', 'diff', '--no-color', '--no-ext-diff', '--', guard.INVENTORY,
                                    '.github/requirements', *sorted(sources())])
    profile = runpy.run_path(str(gen.ROOT / 'tests/windows_smoke_profile.py'))
    changed = review_smoke_locks(profile['LOCKS'])
    if changed:
        print('::warning::Review desktop wheel hashes, markers and smoke profile pins before release.')
        for path, checksum in changed.items():
            print('Desktop review', path.relative_to(gen.ROOT).as_posix(), checksum)
    else:
        profile['locks']()
    print('DMA-BASE ' + head)
    for line in diff.decode('utf-8').splitlines():
        print('DMA-PATCH ' + line)
    print('DMA-SHA256 ' + hashlib.sha256(diff).hexdigest())


def read_proposal(lines, head):
    """Extract only the bounded diff from an Actions log for operator review."""
    rows, bases, sums = [], [], []
    for line in lines:
        match = re.search(r'(?:^|\s)DMA-(BASE|PATCH|SHA256) (.*)$', line.rstrip('\r\n'))
        if match:
            {'BASE': bases, 'SHA256': sums, 'PATCH': rows}[match[1]].append(match[2])
    data = ''.join(line + '\n' for line in rows).encode('utf-8')
    if bases != [head] or sums != [hashlib.sha256(data).hexdigest()]:
        raise ValueError('Stale, truncated or ambiguous proposal. Check the run and checkout.')
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--update', help='Group matching source pins, e.g. package==version')
    parser.add_argument('--pip-wheel', type=Path, help='Previously approved resolver wheel')
    parser.add_argument('--wheel-sha256', action='append', help='Reviewed Linux wheel digest, repeat for a batch')
    parser.add_argument('--proposal', action='store_true', help='Print a revision-bound review patch')
    parser.add_argument('--extract', action='store_true', help='Read a successful run log on stdin and print the patch')
    args = parser.parse_args()
    if args.extract:
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
        sys.stdout.buffer.write(read_proposal(sys.stdin, head))
        sys.exit(0)
    refresh(args.update, args.pip_wheel, args.wheel_sha256)
    if args.proposal:
        proposal()

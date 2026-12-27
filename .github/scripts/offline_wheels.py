"""Acquire publisher wheels separately. Give pip only local files, with network access denied."""
from concurrent.futures import ThreadPoolExecutor
from email.parser import BytesParser
import hashlib
from itertools import product
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
import urllib.request
import zipfile

LOCKS = Path(__file__).resolve().parents[1] / 'requirements'
NATIVE = json.loads((LOCKS / 'native-wheels.json').read_bytes())['packages']
MIB = 1024 * 1024
# In addition to --no-index, refuse network requests even from direct requirements.
DENY_NETWORK = """
import sys
def offline(event, args):
    if event in ('socket.connect', 'socket.sendto', 'socket.getaddrinfo'):
        raise PermissionError('pip network access is disabled')
sys.addaudithook(offline)
"""


def canonical(name):
    return re.sub(r'[-_.]+', '-', name).lower()


class PublisherRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if (urlsplit(req.full_url).netloc != 'github.com' or target.scheme != 'https'
                or target.netloc != 'release-assets.githubusercontent.com'):
            raise ValueError('Unapproved publisher redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit, sha=None):
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or parsed.query or parsed.fragment or parsed.netloc not in
            {'files.pythonhosted.org', 'pypi.org', 'github.com', 'public.cdn.getdbt.com'}):
        raise ValueError('Invalid publisher URL')
    request = urllib.request.Request(url, headers={'User-Agent': 'dma-ci-locks'})
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), PublisherRedirect())
    with client.open(request, timeout=90) as response:
        data = response.read(limit + 1)
    if len(data) > limit or (sha is not None and hashlib.sha256(data).hexdigest() != sha):
        raise ValueError('Publisher size or SHA-256 mismatch')
    return data


def release(name, version):
    if not re.fullmatch('[a-z0-9][a-z0-9.-]*', name) or not re.fullmatch(r'[0-9][\w.+!-]*', version, re.ASCII):
        raise ValueError('Expected an exact package and version')
    data = json.loads(fetch(f'https://pypi.org/pypi/{name}/{version}/json', 8 * MIB))
    if canonical(data['info']['name']) != name or data['info']['version'] != version:
        raise ValueError('Publisher release mismatch')
    return [item for item in data['urls'] if not item['yanked']]


def select(name, version, hashes, tags):
    if not hashes or any(not re.fullmatch('[a-f0-9]{64}', h) for h in hashes):
        raise ValueError('Provide the reviewed wheel SHA-256 before acquisition')
    candidates = []
    for item in release(name, version):
        filename, sha, url = item['filename'], item['digests']['sha256'], item['url']
        if not filename.endswith('.whl') or sha not in hashes:
            continue
        if (not re.fullmatch(r'[\w.+!-]+\.whl', filename, re.ASCII)
                or not re.fullmatch('[0-9a-f]{64}', sha)
                or not url.startswith('https://files.pythonhosted.org/packages/')
                or not url.endswith('/' + filename)):
            raise ValueError('Unexpected PyPI wheel')
        parts = filename[:-4].split('-')
        if len(parts) not in (5, 6) or canonical(parts[0]) != name or parts[1] != version:
            continue
        ranks = [tags[tag] for tag in map('-'.join, product(*(v.split('.') for v in parts[-3:]))) if tag in tags]
        if ranks:
            candidates.append((min(ranks), url, sha))
    if not candidates:
        raise ValueError('No compatible approved wheel for ' + name + '==' + version)
    return min(candidates)[1:]


def supported_tags(wheel=None):
    # Use the verified pip wheel's own platform ordering, never checkout packages.
    command = DENY_NETWORK + """
if len(sys.argv) == 2:
    sys.path.insert(0, sys.argv[1])
from pip._vendor.packaging.tags import sys_tags
for tag in sys_tags():
    print(tag)
"""
    args = [sys.executable, '-I', '-B']
    args.extend(['-S', '-c', command, str(wheel)] if wheel else ['-c', command])
    values = subprocess.check_output(args, text=True, timeout=30)
    return {tag: rank for rank, tag in enumerate(values.splitlines())}


def verify_identity(path, name, version):
    with zipfile.ZipFile(path) as archive:
        members = [m for m in archive.infolist() if m.filename.endswith('.dist-info/METADATA')]
        if len(members) != 1 or members[0].file_size > 4 * MIB:
            raise ValueError('Invalid distribution metadata')
        meta = BytesParser().parsebytes(archive.read(members[0]))
    if (len(meta.get_all('Name', [])) != 1 or canonical(meta['Name']) != name
            or meta.get_all('Version') != [version]
            or any('@' in req for req in meta.get_all('Requires-Dist', []))):
        raise ValueError('Unexpected wheel identity or direct dependency for ' + name)


def stage(directory, pins, tags, verified=None):
    """pins maps canonical names to (version, allowed hashes)."""
    directory.mkdir()
    native = {p['name']: p for p in NATIVE}

    def acquire(name):
        version, hashes = pins[name]
        if name in native:
            spec = native[name]
            url, sha = spec['wheel_url'], spec['wheel_sha256']
            if (version != spec['version'] or hashes != {sha}
                    or not url.startswith(('https://public.cdn.getdbt.com/fs/wheels/',
                                           'https://github.com/dbt-labs/dbt/releases/download/'))):
                raise ValueError('Native wheel outside reviewed scope')
        else:
            url, sha = select(name, version, hashes, tags)
        filename = url.rsplit('/', 1)[1]
        if not re.fullmatch(r'[\w.+!-]+\.whl', filename, re.ASCII):
            raise ValueError('Invalid wheel filename')
        path = directory / filename
        if name in native and verified:
            data = (verified / sha).read_bytes()
            if hashlib.sha256(data).hexdigest() != sha:
                raise ValueError('Native wheel cache mismatch')
        else:
            data = fetch(url, 200 * MIB, sha)
        with path.open('xb') as stream:
            stream.write(data)
        verify_identity(path, name, version)
        return path.as_uri(), (name, url, sha)

    with ThreadPoolExecutor(max_workers=5) as executor:
        return dict(executor.map(acquire, pins))


def locked_pins(path):
    native = {p['name']: p for p in NATIVE}
    pins = {}
    for raw in path.read_text(encoding='utf-8').replace('\\\n', ' ').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        match = re.fullmatch(r'([a-z0-9.-]+)(==| @ )(\S+)((?:\s+--hash=sha256:[0-9a-f]{64})+)', line)
        if not match or match[1] in pins:
            raise ValueError('Unrecognized or duplicate locked requirement')
        name, kind, version, entries = match.groups()
        hashes = set(re.findall('[a-f0-9]{64}', entries))
        if kind == ' @ ':
            spec = native.get(name)
            if not spec or version != spec['wheel_url'] + '#sha256=' + spec['wheel_sha256']:
                raise ValueError('Unrecognized native binding')
            version = spec['version']
        pins[name] = version, hashes
    if not pins:
        raise ValueError('Empty lock')
    return pins


def install(path):
    path = path.resolve(strict=True)
    metadata = json.loads((LOCKS / 'lock-metadata.json').read_bytes())
    if path.parent != LOCKS or metadata['locks'].get(path.name) != hashlib.sha256(path.read_bytes()).hexdigest():
        raise ValueError('Select an unchanged, reviewed CI lock')
    pins = locked_pins(path)
    with tempfile.TemporaryDirectory(prefix='dma-wheels-') as folder:
        root = Path(folder)
        # The installer is a universal wheel. All later lanes use the installed, pinned pip.
        tags = {'py3-none-any': 0} if path.name == 'bootstrap.txt' else supported_tags()
        wheels = stage(root / 'wheels', pins, tags)
        local = root / 'requirements.txt'
        local.write_text(''.join(f'{name}=={pins[name][0]} --hash=sha256:{sha}\n'
                                 for name, _, sha in wheels.values()), encoding='utf-8')
        command = DENY_NETWORK + "\nimport runpy\nrunpy.run_module('pip', run_name='__main__')"
        subprocess.run([sys.executable, '-I', '-B', '-c', command, '--isolated', '--disable-pip-version-check',
                        '--no-cache-dir', '--no-input', 'install', '--no-index', '--find-links', str(root / 'wheels'),
                        '--require-hashes', '--force-reinstall', '--only-binary=:all:', '--keyring-provider=disabled', '-r', str(local)],
                       cwd=root, check=True, timeout=600,
                       env={'HOME': folder, 'NETRC': os.devnull, 'PIP_CONFIG_FILE': os.devnull, 'PATH': os.defpath})


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Supply one reviewed CI lock')
    install(Path(sys.argv[1]))

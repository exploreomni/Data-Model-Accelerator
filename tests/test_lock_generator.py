"""Maintainer lock generation and offline verification. No downloads or installs."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
GEN = runpy.run_path(str(ROOT / '.github/scripts/update_locks.py'))
LOCKS = GEN['LOCKS']
HASH = 'a' * 64


def report(name='example', version='1.0', sha=HASH, url=None):
    source = url or f'https://files.pythonhosted.org/packages/{name}-{version}-py3-none-any.whl'
    return {'version': '1', 'pip_version': GEN['PIP_VERSION'], 'install': [{
        'metadata': {'name': name, 'version': version}, 'is_direct': url is not None,
        'is_yanked': False, 'download_info': {'url': source, 'archive_info': {'hashes': {'sha256': sha}}}
    }]}


class LockGenerator(unittest.TestCase):
    def test_check_is_offline_and_rejects_an_old_resolver(self):
        data = json.loads((LOCKS / 'lock-metadata.json').read_text(encoding='utf-8'))
        with patch.object(subprocess, 'run') as run, patch('urllib.request.urlopen') as urlopen:
            GEN['check']()
            for field in ('version', 'wheel_sha256'):
                changed = dict(data, resolver={**data['resolver'], field: 'unexpected'})
                with patch.object(Path, 'read_text', return_value=json.dumps(changed)):
                    with self.assertRaisesRegex(ValueError, 'generator'):
                        GEN['check']()
            run.assert_not_called()
            urlopen.assert_not_called()

    def test_untrusted_resolver_is_never_invoked(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(subprocess, 'run') as run:
            root = Path(folder)
            fake = root / 'wrong.whl'
            fake.write_bytes(b'fake wheel')
            for path in (None, fake):
                with self.assertRaises(ValueError):
                    GEN['stage_resolver'](path, root)
            self.assertFalse((root / 'resolver.whl').exists())
            run.assert_not_called()

    def test_resolver_uses_private_configuration_and_dry_run(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(subprocess, 'run') as run:
            root = Path(folder)
            inputs = GEN['LANES']['bootstrap']
            version = (ROOT / inputs[0]).read_text(encoding='utf-8').strip().split('==')[1]
            sample = report('pip', version)
            origin = sample['install'][0]['download_info']['url']
            local = (root / 'wheels/pip.whl').as_uri()
            sample['install'][0]['download_info']['url'] = local
            (root / 'report.json').write_text(json.dumps(sample), encoding='utf-8')
            staged = {local: ('pip', origin, HASH)}
            self.enterContext(patch.object(GEN['wheels'], 'stage', return_value=staged))
            self.enterContext(patch.object(GEN['wheels'], 'supported_tags', return_value={}))
            with patch.dict(os.environ, {'PIP_TRUSTED_HOST': 'other.invalid', 'PYTHONPATH': 'untrusted'}):
                GEN['resolve'](root / 'resolver.whl', root, GEN['LANES']['bootstrap'], {}, '')
            command = run.call_args.args[0]
            self.assertNotIn('--index-url=https://pypi.org/simple', command)
            for flag in ('-I', '-S', '--no-index', '--find-links', '--isolated', '--dry-run', '--ignore-installed', '--only-binary=:all:',
                         '--disable-pip-version-check', '--no-cache-dir', '--keyring-provider=disabled'):
                self.assertIn(flag, command)
            env = run.call_args.kwargs['env']
            self.assertEqual(env['PIP_CONFIG_FILE'], os.devnull)
            self.assertEqual(env['HOME'], folder)
            self.assertFalse({'PIP_TRUSTED_HOST', 'PYTHONPATH'} & env.keys())
            (root / 'report.json').write_text(json.dumps(report('pip', '0.1')), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'changed a requested package'):
                GEN['resolve'](root / 'resolver.whl', root, inputs, {}, '')

    def test_native_sources_are_checked_before_cache_access(self):
        with tempfile.TemporaryDirectory() as folder, patch('urllib.request.urlopen') as download:
            bad = {'source_url': 'https://files.pythonhosted.org/packages/source.tar.gz',
                   'source_sha256': '../unreviewed'}
            with self.assertRaisesRegex(ValueError, 'publisher SHA-256'):
                GEN['verify_native_wheels'](Path(folder), [bad], 'unused')
            download.assert_not_called()

    def test_unrelated_lane_does_not_download_native_wheels_or_write_on_failure(self):
        namespace = GEN['generate'].__globals__
        with patch.dict(namespace, stage_resolver=lambda _, temp: temp / 'synthetic.whl'), \
                patch.object(namespace['platform'], 'machine', return_value='x86_64'), \
                patch.object(namespace['platform'], 'libc_ver', return_value=('glibc', '2.39')), \
                patch.object(namespace['sys'], 'version_info', (3, 12)), \
                patch.object(namespace['sys'], 'platform', 'linux'), \
                patch('urllib.request.urlopen') as download, patch.object(subprocess, 'run') as run, \
                patch.object(Path, 'write_bytes') as write:
            self.enterContext(patch.object(GEN['wheels'], 'stage', return_value={}))
            self.enterContext(patch.object(GEN['wheels'], 'supported_tags', return_value={}))
            run.side_effect = subprocess.CalledProcessError(1, 'synthetic')
            with self.assertRaises(subprocess.CalledProcessError):
                GEN['generate'](None, None, ['training'])
            download.assert_not_called()
            write.assert_not_called()

    def test_input_cannot_change_index_or_execute_a_build(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(subprocess, 'run') as run:
            for text in ('--extra-index-url https://other.invalid', '-e .', 'demo @ file:///source.tar.gz'):
                with patch.object(Path, 'read_text', return_value=text):
                    with self.assertRaisesRegex(ValueError, 'Unsupported CI requirement'):
                        GEN['resolve'](None, Path(folder), GEN['LANES']['bootstrap'], {}, '')
            run.assert_not_called()

    def test_reviewed_hash_sets_round_trip_for_all_lanes(self):
        native = json.loads((LOCKS / 'native-wheels.json').read_text(encoding='utf-8'))['packages']
        native = {entry['name']: entry for entry in native}
        for lane in GEN['LANES']:
            with self.subTest(lane=lane):
                old = GEN['previous_blocks'](LOCKS / (lane + '.txt'))
                sample = dict(report(), install=[])
                for name, entry in old.items():
                    if name in native:
                        pkg = native[name]
                        wheel = report(name, pkg['version'], pkg['wheel_sha256'], pkg['wheel_url'])
                    else:
                        wheel = report(name, entry.split()[0].split('==')[1], entry.split('--hash=sha256:')[1][:64])
                    sample['install'].extend(wheel['install'])
                body = GEN['render'](sample, old, native)
                self.assertEqual(body, ''.join(old.values()))

    def test_rejects_reissued_wheel_and_unapproved_origins(self):
        old = GEN['render'](report(), {}, {})
        with self.assertRaisesRegex(ValueError, 'reviewed hashes'):
            GEN['render'](report(sha='b' * 64), {'example': old}, {})
        for url in ('https://other.invalid/a.whl', 'https://files.pythonhosted.org/a.tar.gz',
                    'http://files.pythonhosted.org/a.whl', 'file:///a.whl'):
            with self.assertRaises(ValueError):
                GEN['render'](report(url=url), {}, {})
        native = json.loads((LOCKS / 'native-wheels.json').read_text(encoding='utf-8'))['packages'][0]
        with self.assertRaisesRegex(ValueError, 'publisher'):
            GEN['render'](report(native['name'], native['version'], HASH, native['wheel_url']),
                          {}, {native['name']: native})

    def test_cannot_publish_an_incomplete_or_ambiguous_report(self):
        sample = report()
        for bad in (dict(sample, version='2'), dict(sample, install=[]),
                    dict(sample, install=sample['install'] * 2), dict(sample, pip_version='wrong')):
            with self.assertRaises(ValueError):
                GEN['render'](bad, {}, {})

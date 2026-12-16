"""Shared NTFS delivery expectations. POSIX substitutes file calls only."""
from contextlib import contextmanager, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'))
import delivery_portal as portal
import delivery_transfer as transfer
import finalize_delivery
import workflow_files
from test_delivery_portal import fixture
from test_windows_guided import WindowsRoutingDouble


class DeliveryDouble(WindowsRoutingDouble):
    """Track simulated private objects by identity, including across publication."""
    def __init__(self):
        super().__init__()
        self.private = set()

    def mkdir_private(self, path):
        super().mkdir_private(path)
        self.private.add(path.stat().st_ino)

    def check_private_project(self, path):
        super().check_private_project(path)
        if path.stat().st_ino not in self.private:
            raise ValueError('private_windows_dacl_required')

    @contextmanager
    def pinned_directory(self, path, *, private_root=False):
        if private_root:
            self.check_private_project(path)
        self.check_workspace(path)
        yield SimpleNamespace(path=path)

    def directory_identity(self, root):
        return root.path.stat().st_ino

    @contextmanager
    def pinned_private_file(self, root, name):
        path = self.no_links(root.path / name)
        if path.stat().st_ino not in self.private or path.stat().st_nlink != 1:
            raise ValueError('private_windows_file_required')
        yield

    def read(self, root, relative, maximum, *, private=False):
        if not private:
            raise AssertionError('Delivery copy must use checked private input')
        with self.pinned_private_file(root, relative):
            return super().read(root, relative, maximum)

    def atomic_write(self, root, name, data, *, replace):
        if replace:
            raise AssertionError('Delivery must never replace an existing file')
        self.check_private_project(root.path)
        super().atomic_write(root, name, data, replace=replace)
        self.private.add((root.path / name).stat().st_ino)

    def publish_directory(self, staged, destination, *, expected_identity):
        self.check_private_project(staged)
        if staged.stat().st_ino != expected_identity:
            raise ValueError('windows_publication_directory_changed')
        super().publish_directory(staged, destination)

    def remove_private_tree(self, staged, identity):
        self.check_private_project(staged)
        if staged.stat().st_ino == identity:
            shutil.rmtree(staged)


class WindowsDeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'Review café'
        self.root.mkdir()
        self.artifacts = self.root / 'candidate'
        self.artifacts.mkdir()
        self.work = self.root / 'cache' / 'private'
        self.output = self.root / 'deliveries' / 'version 1'
        self.state, self.review = fixture(self.artifacts)
        self.state['answers']['deliverables'] = ['documentation', 'diagrams', 'dictionary', 'implementation']
        self.review['handoff'] = {'design_artifact_id': '0'}
        self.review['package_layout_version'] = 2
        if os.name != 'nt':
            route = patch.object(workflow_files, 'windows', DeliveryDouble())
            route.start()
            self.addCleanup(route.stop)
        self.win = workflow_files.windows

    def finalize(self):
        return finalize_delivery.finalize_delivery(self.state, self.review, self.artifacts,
                                                    self.output, working_dir=self.work)

    def check_package(self, result):
        self.assertEqual(result['status'], 'handoff_verified')
        self.assertEqual(result['transfer']['status'], 'verified')
        self.assertEqual(result['transfer']['cloud_sync'], 'not_verified')
        self.assertEqual({p.name for p in self.output.iterdir()}, {'handoff.zip', 'handoff'})
        local = Path(result['local_build'])
        receipt = json.loads(Path(result['local_receipt']).read_bytes())
        self.assertEqual(Path(result['zip']).read_bytes(), Path(result['local_zip']).read_bytes())
        for path in (self.work, local, self.output):
            self.win.check_private_project(path)
        for path in (local, self.output):
            transfer.verify_local_package(path, receipt['package'])
        with zipfile.ZipFile(result['zip']) as archive:
            manifest = json.loads(archive.read('DELIVERY_MANIFEST.json'))
            self.assertEqual(set(archive.namelist()), {r['path'] for r in manifest['files']} | {'DELIVERY_MANIFEST.json'})
            for row in manifest['files']:
                body = (self.output / 'handoff' / row['path']).read_bytes()
                self.assertEqual(body, archive.read(row['path']))
                self.assertEqual(hashlib.sha256(body).hexdigest(), row['sha256'])

    def test_finalize_verify_extract_and_refuse_existing_version(self):
        result = self.finalize()
        self.check_package(result)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            transfer.transfer_delivery(result['local_build'])
        self.check_package(result)

    def test_interrupted_copy_retries_without_sources(self):
        with patch.object(transfer, '_copy_file', side_effect=OSError('offline')), self.assertRaises(OSError) as failure:
            self.finalize()
        result = failure.exception.delivery_result
        self.assertEqual(result['status'], 'local_verified_transfer_failed')
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.output.parent.iterdir()), [])
        local = Path(result['local_build'])
        digest = hashlib.sha256((local / 'handoff.zip').read_bytes()).hexdigest()
        shutil.rmtree(self.artifacts)
        out = io.StringIO()
        with patch.object(portal, 'package_delivery', side_effect=AssertionError('Unexpected regeneration')), \
                redirect_stdout(out):
            self.assertEqual(finalize_delivery.main(['--transfer-from', str(local)]), 0)
        copied = json.loads(out.getvalue())
        self.check_package(copied)
        self.assertEqual(copied['transfer']['archive']['sha256'], digest)

    def test_unprotected_work_folder_refused(self):
        self.work.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'dacl|acl'):
            self.finalize()
        self.assertEqual(list(self.work.iterdir()), [])
        self.assertFalse(self.output.exists())

    def test_default_cache_and_modified_extraction(self):
        with patch.object(tempfile, 'gettempdir', return_value=str(self.root)):
            result = finalize_delivery.finalize_delivery(self.state, self.review, self.artifacts, self.output)
        local = Path(result['local_build'])
        self.assertEqual(local.parent.parent, self.root)
        self.win.check_private_project(local.parent)
        Path(result['local_entrypoint']).write_bytes(b'changed')
        retry = self.output.parent / 'version 2'
        with self.assertRaisesRegex(ValueError, 'bytes differ'):
            transfer.transfer_delivery(local, retry)
        self.assertFalse(retry.exists())

    def test_destination_race_never_overwrites_or_removes_winner(self):
        publish = self.win.publish_directory
        def compete(staged, destination, **kwargs):
            destination.mkdir()
            (destination / 'keep.txt').write_bytes(b'other version')
            publish(staged, destination, **kwargs)
        with patch.object(self.win, 'publish_directory', side_effect=compete), self.assertRaises(OSError) as failure:
            self.finalize()
        self.assertEqual((self.output / 'keep.txt').read_bytes(), b'other version')
        transfer.verify_local_package(failure.exception.delivery_result['local_build'])

    def test_replaced_private_stage_is_not_published(self):
        publish = self.win.publish_directory
        def replace(staged, destination, **kwargs):
            staged.rename(staged.with_name('retained'))
            self.win.mkdir_private(staged)
            publish(staged, destination, **kwargs)
        with patch.object(self.win, 'publish_directory', side_effect=replace), \
                self.assertRaisesRegex(ValueError, 'directory_changed'):
            self.finalize()
        self.assertFalse(self.output.exists())

    def test_permissive_stage_replacement_is_refused_before_publication(self):
        publish = self.win.publish_directory
        def replace(staged, destination, **kwargs):
            staged.rename(staged.with_name('retained'))
            staged.mkdir()
            (staged / 'keep.txt').write_bytes(b'unrelated')
            publish(staged, destination, **kwargs)
        with patch.object(self.win, 'publish_directory', side_effect=replace), \
                self.assertRaisesRegex(ValueError, 'dacl|acl'):
            self.finalize()
        self.assertFalse(self.output.exists())
        self.assertEqual(next(self.output.parent.glob('.dma-transfer-*/keep.txt')).read_bytes(), b'unrelated')

    def test_linked_destination_is_refused(self):
        external = self.root / 'other'
        external.mkdir()
        if os.name == 'nt':
            import _winapi
            if not hasattr(_winapi, 'CreateJunction'):
                self.skipTest('junction fixture unavailable')
            _winapi.CreateJunction(str(external), str(self.output.parent))
        else:
            self.output.parent.symlink_to(external, target_is_directory=True)
        with self.assertRaises((OSError, ValueError)):
            self.finalize()
        self.assertEqual(list(external.iterdir()), [])
        self.assertFalse(self.work.exists())

    def test_retained_receipt_with_an_extra_link_fails_before_retry(self):
        result = self.finalize()
        os.link(result['local_receipt'], self.root / 'linked')
        retry = self.output.parent / 'version 2'
        with self.assertRaises((OSError, ValueError)):
            transfer.transfer_delivery(result['local_build'], retry)
        self.assertFalse(retry.exists())


if __name__ == '__main__':
    unittest.main()

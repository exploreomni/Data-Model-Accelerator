"""Private local file policy. All data are inert test bytes in disposable folders."""
from contextlib import nullcontext
import ctypes as C
import importlib.util
import os
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts/windows_files.py'
spec = importlib.util.spec_from_file_location('windows_file_policy', SCRIPT)
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)


spec = importlib.util.spec_from_file_location('profile_api_setup', SCRIPT.with_name('api_setup.py'))
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class WindowsSyncPaths(unittest.TestCase):
    def test_package_directory_alias_and_packaged_process_hold_without_relocating(self):
        app = PureWindowsPath(r'C:\Users\local\AppData\Local')
        expanded = app / 'Packages/Example_abc/LocalCache/private'
        short = app / 'PACKAG~1/EXAMPL~1/LOCALC~1/private'
        ordinary = app / '.omni-accelerator-credentials'
        with patch.object(W, '_api') as api, patch.dict(os.environ, {'LOCALAPPDATA': str(app)}):
            with self.assertRaisesRegex(ValueError, 'app_storage_unverified'):
                W.check_durable_location(short, expanded, short)
            api.assert_not_called()
            api.return_value.GetCurrentPackageFullName.return_value = 15700
            W.check_durable_location(ordinary, ordinary, ordinary)
            for code in (122, 5):
                api.return_value.GetCurrentPackageFullName.return_value = code
                with self.assertRaisesRegex(ValueError, 'app_storage_unverified'):
                    W.check_durable_location(ordinary, ordinary, ordinary)
                safe = PureWindowsPath(r'C:\Approved Work')
                W.check_durable_location(safe, safe, safe)

    def test_ambiguous_profile_offers_alternatives_before_any_editor_or_write(self):
        with patch.object(setup, '_safe_location', side_effect=setup.SetupError('app_storage_unverified')), \
                patch.object(setup, '_create') as create, patch.object(setup, '_open_editor') as editor, \
                patch.object(setup, '_local'), patch.object(setup, 'migration_environment', return_value={'environment':'local'}):
            result = setup.setup_action('prepare', 'looker', 'example', 'https://example.invalid',
                                        environment='local', open_local=True)
            self.assertEqual(result['status'], 'app_storage_unverified')
            self.assertIn('Use approved secret store', result['choices'])
            self.assertFalse(result['credentials_checked'] or result['write_authorized'])
            create.assert_not_called()
            editor.assert_not_called()

    def test_expand_verified_ancestor_and_keep_missing_profile_leaf(self):
        root = PureWindowsPath(r'C:\WORKIN~1\ONEDRI~1\private')
        expanded = PureWindowsPath(r'C:\Working folder\OneDrive - Test\private')
        api = Mock()
        def final(handle, buffer, size, mode):
            self.assertEqual(handle, 3)
            buffer.value = '\\\\?\\' + str(expanded.parent)
            return len(buffer.value)

        def short(name, buffer, size):
            self.assertEqual(name, '\\\\?\\' + str(expanded.parent))
            buffer.value = '\\\\?\\' + str(root.parent)
            return len(buffer.value)

        api.GetFinalPathNameByHandleW.side_effect = final
        api.GetShortPathNameW.side_effect = short
        with patch.object(W, '_api', return_value=api), \
                patch.object(W, 'canonical_path', return_value=root), \
                patch.object(W, '_volume', return_value=nullcontext(1)), \
                patch.object(W, '_child', side_effect=[nullcontext(2), nullcontext(3), FileNotFoundError]):
            self.assertEqual(W.directory_spellings(root), (expanded, root))

        # No declared sync variables. The expanded parent name alone must block.
        with patch.object(setup, 'os') as platform, \
                patch.object(setup, '_win', return_value=W), \
                patch.object(W, 'directory_spellings', return_value=(expanded, root)), \
                patch.object(PureWindowsPath, 'is_dir', return_value=True, create=True), \
                patch.object(PureWindowsPath, 'is_symlink', return_value=False, create=True), \
                patch.object(PureWindowsPath, 'exists', return_value=False, create=True):
            platform.name, platform.environ = 'nt', {}
            with self.assertRaisesRegex(setup.SetupError, 'local_unsynced_storage_required'):
                setup._safe_location(root)

    def test_declared_sync_ancestor_may_mix_long_short_and_case(self):
        expanded = PureWindowsPath(r'C:\Working folder\Team library\Nested folder\private')
        short = PureWindowsPath(r'C:\WORKIN~1\TEAMLI~1\NESTED~1\PRIVATE')
        with patch.object(setup, '_win') as native:
            inspect = native.return_value.directory_spellings
            inspect.return_value = (expanded, short)
            for declared in (expanded, expanded.parent.parent, short.parent,
                             r'c:\Working FOLDER\TEAMLI~1', r'\\?\C:\WORKIN~1\Team library'):
                with self.subTest(synced=declared), self.assertRaisesRegex(
                        setup.SetupError, 'local_unsynced_storage_required'):
                    setup._windows_profile_location(expanded, [str(declared)])
            other = [r'D:\WORKIN~1', r'C:\WORKIN~1\TEAMLI~11', r'\\remote.invalid\sync']
            self.assertEqual(setup._windows_profile_location(expanded, other), expanded)
            self.assertTrue(all(item == call(expanded) for item in inspect.call_args_list))


class WindowsPrivateReadPolicy(unittest.TestCase):
    def test_only_the_current_owner_can_have_one_full_control_ace(self):
        # Supply synthetic descriptor information to the real ACL verifier.
        api = Mock()
        ace = W.AllowedAce(0, 0x10, C.sizeof(W.AllowedAce), W.FULL_ACCESS, 0)
        def descriptor(handle, kind, flags, owner, group, acl, sacl, sd):
            C.cast(owner, C.POINTER(W.PTR))[0] = 1
            C.cast(acl, C.POINTER(W.PTR))[0] = 2
            return 0
        def control(sd, value, revision):
            C.cast(value, C.POINTER(W.U16))[0] = protection
            return True
        def entries(acl, info, length, kind):
            C.cast(info, C.POINTER(W.AclInfo))[0].count = count
            return True
        def entry(acl, index, address):
            C.cast(address, C.POINTER(W.PTR))[0] = C.addressof(ace)
            return True

        api.GetSecurityInfo.side_effect = descriptor
        api.GetSecurityDescriptorControl.side_effect = control
        api.GetAclInformation.side_effect = entries
        api.GetAce.side_effect = entry
        api.EqualSid.return_value = True
        count, protection = 1, 4
        with patch.object(W, '_api', return_value=api), patch.object(W, '_current_sid', return_value=nullcontext(1)):
            W._private(1, False, editor_save=True)
            with self.assertRaises(ValueError):
                W._private(1, False)  # Other private readers still require a protected DACL.
            ace.flags = 3
            with self.assertRaises(ValueError):
                W._private(1, True, editor_save=True)
            protection = 0x1004
            W._private(1, True)
            ace.flags = 0
            W._private(1, False)
            count = 2
            with self.assertRaises(ValueError):
                W._private(1, False, editor_save=True)
            count = 1
            for same in ([False], [True, False]):
                api.EqualSid.side_effect = same
                with self.assertRaises(ValueError):
                    W._private(1, False, editor_save=True)
            api.EqualSid.side_effect = None
            for attr, bad in [('type', 1), ('flags', 8), ('rights', 1)]:
                with self.subTest(attr=attr):
                    old = getattr(ace, attr)
                    setattr(ace, attr, bad)
                    with self.assertRaises(ValueError):
                        W._private(1, False, editor_save=True)
                    setattr(ace, attr, old)

    def test_pins_the_verified_parent_and_rechecks_both_handles_before_return(self):
        path = PureWindowsPath(r'C:\fixture\private\local.env')
        parent = W.Directory(path.parent, 1)
        with patch.object(W, 'canonical_path', return_value=path), \
                patch.object(W, 'pinned_directory', return_value=nullcontext(parent)) as pin, \
                patch.object(W, '_child', return_value=nullcontext(2)) as child, \
                patch.object(W, '_private', side_effect=[None, None, ValueError('parent changed')]) as check, \
                patch.object(W, '_read_handle', return_value=b'fixture') as read:
            with self.assertRaisesRegex(ValueError, 'parent changed'):
                W.read_private(path, 7)
            pin.assert_called_once_with(path.parent, private_root=True)
            child.assert_called_once_with(1, path.name, W.READ_DATA | W.READ_ATTR | W.READ_CONTROL,
                                          directory=False, share=W.SHARE_READ)
            read.assert_called_once_with(2, 7)
            self.assertEqual(check.call_args_list, [call(2, False, editor_save=True),
                                                    call(2, False, editor_save=True), call(1, True)])


# Register the integration tests only where NTFS is available.
if os.name == 'nt':
    class NativePrivateRead(unittest.TestCase):
        def setUp(self):
            folder = TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            self.root = Path(folder.name) / 'private folder'
            W.mkdir_private(self.root)
            self.path = self.root / 'local.env'

        def test_native_profile_and_declared_sync_ancestor_share_ntfs_aliases(self):
            sync = self.root / 'Shared library with long names'
            sync.mkdir()
            folder = sync / 'User profile'
            folder.mkdir()
            short_name = C.create_unicode_buffer(32768)
            length = W._api().GetShortPathNameW(str(folder), short_name, len(short_name))
            self.assertTrue(0 < length < len(short_name))
            # NTFS may disable 8.3 creation. Always run the real handle checks.
            short = Path(short_name.value)
            profile = folder.resolve(strict=True) / 'new profile'
            aliases = W.directory_spellings(short / profile.name)
            self.assertEqual(aliases, (profile, short / profile.name))
            for target, synced in ((profile, short.parent), (short / profile.name, sync)):
                with self.assertRaisesRegex(setup.SetupError, 'local_unsynced_storage_required'):
                    setup._windows_profile_location(target, [str(synced)])
            self.assertFalse(profile.exists())

        def test_create_once_read_and_editor_replacement(self):
            self.assertEqual(W.check_private_project(self.root), self.root)
            with W.pinned_directory(self.root, private_root=True) as parent:
                W.atomic_write(parent, self.path.name, b'original', replace=False)
                with self.assertRaises(FileExistsError):
                    W.atomic_write(parent, self.path.name, b'other', replace=False)
            self.assertEqual(W.read_private(self.path, 8), b'original')
            with self.assertRaises(ValueError):
                W.read_private(self.path, 7)
            replacement = self.root / 'editor.tmp'
            replacement.write_bytes(b'edited')
            os.replace(replacement, self.path)
            self.assertEqual(W.read_private(self.path, 6), b'edited')

        def test_reject_editor_replacement_with_an_additional_grant(self):
            # Give LocalSystem read access to an inert test fixture. Even an
            # otherwise valid replacement with just this extra ACE must fail.
            W.private_write(self.path, b'original')
            replacement = self.root / 'editor.tmp'
            W.private_write(replacement, b'edited')
            api, user, descriptor = W._api(), W.PTR(), W.PTR()
            with W._current_sid() as sid:
                W._ok(api.ConvertSidToStringSidW(sid, C.byref(user)))
                try:
                    acl = 'D:P(A;;FA;;;' + C.wstring_at(user) + ')(A;;FR;;;SY)'
                finally:
                    api.LocalFree(user)
            W._ok(api.ConvertStringSecurityDescriptorToSecurityDescriptorW(acl, 1, C.byref(descriptor), None))
            try:
                set_acl = C.WinDLL('advapi32.dll', use_last_error=True, winmode=0x800).SetFileSecurityW
                set_acl.argtypes, set_acl.restype = [W.WP, W.U32, W.PTR], W.L32
                W._ok(set_acl(str(replacement), 4, descriptor))
            finally:
                api.LocalFree(descriptor)
            os.replace(replacement, self.path)
            with self.assertRaisesRegex(ValueError, 'current_user_only_windows_acl_required'):
                W.read_private(self.path, 8)

        def test_reject_hardlink_stream_and_unprotected_parent(self):
            W.private_write(self.path, b'sample')
            os.link(self.path, self.root / 'alias')
            with self.assertRaises(ValueError):
                W.read_private(self.path, 8)
            with self.assertRaises(ValueError):
                W.read_private(str(self.path) + ':stream', 8)
            other = self.root.parent / 'outside'
            W.private_write(other, b'sample')
            with self.assertRaises(ValueError):
                W.read_private(other, 8)

        def test_reject_junction_to_otherwise_valid_private_folder(self):
            import _winapi
            if not hasattr(_winapi, 'CreateJunction'):
                self.skipTest('junction fixture unavailable')
            W.private_write(self.path, b'sample')
            alias = self.root.parent / 'junction'
            _winapi.CreateJunction(str(self.root), str(alias))
            self.addCleanup(os.rmdir, alias)
            with self.assertRaises((ValueError, OSError)):
                W.read_private(alias / self.path.name, 8)

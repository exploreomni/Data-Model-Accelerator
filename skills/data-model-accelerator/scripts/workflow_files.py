"""Select native Windows file handling only on the Windows host."""
from contextlib import contextmanager
import os
import stat
from pathlib import Path

if os.name == 'nt':
    import windows_files as windows
else:
    windows = None


def run_directory(path, *, parents=False):
    if windows is None:
        path.mkdir(parents=parents, exist_ok=True)
        return
    if path.exists():
        windows.check_private_project(path)
        return
    if parents and not path.parent.exists():
        run_directory(path.parent, parents=True)
    try:
        windows.mkdir_private(path)
    except FileExistsError:
        pass
    windows.check_private_project(path)


def workspace_check(workspace, run=None):
    workspace = Path(workspace).expanduser()
    if windows is not None:
        platform = windows.check_workspace(workspace)
        if run is not None:
            windows.check_private_project(run)
        local = 'windows_supported'
    else:
        if not workspace.is_dir() or (run is not None and not Path(run).is_dir()):
            raise ValueError('Select existing local workspace and engagement directories.')
        platform = {'scope': 'existing_local_directory', 'status': 'posix'}
        local = 'existing_posix_workflow'
    operations = {key: local for key in ('guided_start', 'source_readiness', 'evidence_intake',
                                         'status_and_resume', 'frontend_continuation')}
    if windows is not None:
        operations['omni_development_model_change'] = 'windows_supported_requires_approved_runner'
    return {'kind': 'dma_workspace_check', 'schema_version': 1, 'platform': platform,
            'existing_run_checked': run is not None,
            'operations': operations,
            'native_validation': 'requires_separate_qualification', 'publication': 'requires_separate_authorization',
            'qualification': 'Read-only host capability check. No write, lock, dependency or native-target test ran.'}


def _open_root(repo):
    """Open every absolute path component without following symlinks (POSIX)."""
    path = Path(repo).absolute()
    if '..' in path.parts or not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_DIRECTORY'):
        raise ValueError('A canonical repository path and POSIX no-follow filesystem support are required')
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except OSError:
        os.close(fd)
        raise ValueError('Repository must be a readable directory without symlink components') from None


@contextmanager
def scan_directory(path, parent=None):
    if windows is not None:
        with windows.pinned_directory(path) as directory:
            yield directory
        return
    fd = (_open_root(path) if parent is None else
          os.open(Path(path).name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent))
    try:
        yield fd
    finally:
        os.close(fd)


def scandir(directory):
    return os.scandir(directory if windows is None else directory.path)


def entry_stat(directory, name):
    if windows is None:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    return os.stat(directory.path / name, follow_symlinks=False)


def is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)

"""Bounded Windows transport for reviewed tools. Callers own authorization and env selection.

The process joins a kill-on-close Job at creation. Only its three pipe ends
are inherited. No shell, implicit environment, PATH lookup or detached child.
This is lifecycle control for trusted code, not a sandbox.
"""
from contextlib import ExitStack
import ctypes as C
import hashlib
import importlib.util
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time


class ProcessError(ValueError):
    pass


def _check(value, code):
    if not value:
        raise ProcessError('windows_process.' + code)


def _validate(argv, env, timeout, out, err, pin, data):
    _check(isinstance(argv, (list, tuple)) and 0 < len(argv) <= 1024
           and all(type(v) is str and '\0' not in v for v in argv)
           and len(subprocess.list2cmdline(argv).encode('utf-16le')) < 65534, 'arguments')
    _check(isinstance(pin, str) and re.fullmatch('[a-f0-9]{64}', pin), 'executable_pin')
    _check(type(timeout) in (int, float) and math.isfinite(timeout) and 0 < timeout <= 3600
           and all(type(v) is int and 0 <= v <= 128 * 1024**2 for v in (out, err))
           and (data is None or type(data) is bytes and len(data) <= 64 * 1024**2), 'bounds')
    _check(type(env) is dict and len(env) <= 96, 'environment')
    result = {}
    for key, value in env.items():
        _check(type(key) is str and re.fullmatch('[a-zA-Z_][a-zA-Z0-9_]*', key)
               and type(value) is str and '\0' not in value, 'environment')
        name = key.upper()
        _check(name not in result and name not in {
            'PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP', 'PYTHONINSPECT', 'COMSPEC',
            'PATHEXT', 'LD_PRELOAD', 'NODE_OPTIONS', 'NODE_PATH', 'RUBYOPT',
            'PSMODULEPATH', 'GIT_EXEC_PATH', 'GIT_CONFIG_PARAMETERS', 'GIT_SSH_COMMAND',
        }, 'environment')
        result[name] = value
    _check(sum(len(k)+len(v)+2 for k,v in result.items()) <= 32000, 'environment')
    return result


def _files():
    spec = importlib.util.spec_from_file_location('_bounded_win_files', Path(__file__).with_name('windows_files.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _image(files, stack, path, expected):
    path = files.canonical_path(path)
    _check(path.suffix.lower() == '.exe', 'native_executable')
    directory = stack.enter_context(files.pinned_directory(path.parent))
    # Deny writes, replacement and deletion until the whole job has exited.
    stack.enter_context(files._child(directory.handle, path.name, files.READ_DATA | files.READ_ATTR,
                                     directory=False, share=files.SHARE_READ))
    raw = files.read_path(path, 256 * 1024**2)
    pe = int.from_bytes(raw[60:64], 'little')
    _check(raw[:2] == b'MZ' and pe >= 64 and raw[pe:pe+6] == b'PE\0\0\x64\x86'
           and hashlib.sha256(raw).hexdigest() == expected, 'image_mismatch')


D, H, P, W = C.c_uint32, C.c_void_p, C.c_size_t, C.c_wchar_p


class _Startup(C.Structure):
    _fields_ = [('cb', D), ('reserved', H), ('desktop', W), ('title', W),
                ('geometry', D * 7), ('flags', D), ('show', C.c_uint16),
                ('reserved_size', C.c_uint16), ('reserved_data', H),
                ('stdin', H), ('stdout', H), ('stderr', H), ('attributes', H)]


class _Info(C.Structure):
    _fields_ = [('process', H), ('thread', H), ('pid', D), ('tid', D)]


class _Accounting(C.Structure):
    _fields_ = [('times', C.c_int64 * 4), ('faults', D), ('total', D), ('active', D), ('terminated', D)]


class _Limits(C.Structure):
    _fields_ = [('user', C.c_int64), ('job', C.c_int64), ('flags', D),
                ('minimum', P), ('maximum', P), ('active', D), ('affinity', P),
                ('priority', D), ('scheduling', D), ('io', C.c_uint64 * 6), ('memory', P * 4)]


def _kernel():
    kernel = C.WinDLL('kernel32', use_last_error=True)
    def bind(name, result, *args):
        f = getattr(kernel, name)
        f.restype, f.argtypes = result, list(args)
    bind('GetSystemWindowsDirectoryW', D, W, D)
    bind('CreateJobObjectW', H, H, W)
    bind('SetInformationJobObject', D, H, D, H, D)
    bind('TerminateJobObject', D, H, D)
    bind('QueryInformationJobObject', D, H, D, H, D, H)
    bind('InitializeProcThreadAttributeList', D, H, D, D, H)
    bind('UpdateProcThreadAttribute', D, H, D, P, H, P, H, H)
    bind('DeleteProcThreadAttributeList', None, H)
    bind('CreateProcessW', D, W, W, H, H, D, D, H, W, H, H)
    bind('CloseHandle', D, H)
    bind('GetExitCodeProcess', D, H, H)
    bind('WaitForSingleObject', D, H, D)
    return kernel


def _start(kernel, job, argv, cwd, env, streams):
    import msvcrt
    # PROC_THREAD_ATTRIBUTE_HANDLE_LIST and PROC_THREAD_ATTRIBUTE_JOB_LIST.
    handles = (H * 3)(*(msvcrt.get_osfhandle(fd) for fd in streams))
    size = P()
    kernel.InitializeProcThreadAttributeList(None, 2, 0, C.byref(size))
    _check(0 < size.value <= 65536, 'attribute_size')
    buf = C.create_string_buffer(size.value)
    si, result = _Startup(), _Info()
    si.cb, si.flags = C.sizeof(si), 0x100  # STARTF_USESTDHANDLES
    si.stdin, si.stdout, si.stderr = handles
    si.attributes = C.addressof(buf)
    jobs = (H * 1)(job)
    environment = C.create_unicode_buffer('\0'.join(k+'='+env[k] for k in sorted(env)) + '\0')
    command = C.create_unicode_buffer(subprocess.list2cmdline(argv))
    _check(kernel.InitializeProcThreadAttributeList(buf, 2, 0, C.byref(size)), 'attributes')
    try:
        for code, array in ((0x20002, handles), (0x2000D, jobs)):
            _check(kernel.UpdateProcThreadAttribute(buf, 0, code, array, C.sizeof(array), None, None),
                   'job_or_handle_list')
        for handle in handles:
            os.set_handle_inheritable(handle, True)
        # EXTENDED_STARTUPINFO_PRESENT, CREATE_UNICODE_ENVIRONMENT, CREATE_NO_WINDOW.
        _check(kernel.CreateProcessW(argv[0], command, None, None, True, 0x08080400,
                                      environment, str(cwd), C.byref(si), C.byref(result)), 'launch')
    finally:
        kernel.DeleteProcThreadAttributeList(buf)
    kernel.CloseHandle(result.thread)
    return result.process


def _communicate(kernel, job, process, streams, data, limits, deadline):
    failed = threading.Event()
    captured = [bytearray(), bytearray()]

    def read(index, pipe):
        try:
            result = captured[index]
            while True:
                chunk = pipe.read(min(65536, limits[index] + 1 - len(result)))
                if not chunk:
                    break
                result.extend(chunk)
                if len(result) > limits[index]:
                    failed.set()
                    break
        except (ValueError, OSError):
            failed.set()

    def feed(pipe):
        try:
            remaining = memoryview(data or b'')
            while remaining:
                count = pipe.write(remaining[:65536])
                if not count:
                    failed.set()
                    break
                remaining = remaining[count:]
        except (ValueError, OSError):
            failed.set()
        finally:
            pipe.close()

    threads = []
    try:
        for target, args in ((read, (0, streams[1])), (read, (1, streams[2])), (feed, (streams[0],))):
            task = threading.Thread(target=target, args=args, daemon=True)
            task.start()
            threads.append(task)
        while True:
            _check(not failed.is_set(), 'pipe_or_output_limit')
            _check(time.monotonic() < deadline, 'timeout')
            status = kernel.WaitForSingleObject(process, 25)
            if status == 0:
                break
            _check(status == 258, 'wait_failed')
        code = D()
        _check(kernel.GetExitCodeProcess(process, C.byref(code)), 'exit_code')
    finally:
        # Descendants may still have inherited pipe handles after the parent exits.
        terminated = kernel.TerminateJobObject(job, 1)
        limit = time.monotonic() + 3
        for thread in threads:
            thread.join(max(0, limit - time.monotonic()))
        _check(terminated, 'cleanup_failed')
        # Termination can complete asynchronously. Confirm no descendant survived.
        counts = _Accounting()
        while True:
            _check(kernel.QueryInformationJobObject(job, 1, C.byref(counts), C.sizeof(counts), None),
                   'cleanup_failed')
            if not counts.active:
                break
            _check(time.monotonic() < limit, 'cleanup_timeout')
            time.sleep(.01)
    _check(not failed.is_set() and not any(t.is_alive() for t in threads), 'pipe_or_output_limit')
    return code.value, bytes(captured[0]), bytes(captured[1])


def run(argv, *, env, cwd, timeout, max_stdout, max_stderr, expected_sha256, input_bytes=None):
    """Execute only after the calling adapter has verified operation-specific permission."""
    _check(sys.platform == 'win32' and os.name == 'nt', 'native_windows_required')
    try:
        args = list(argv) if isinstance(argv, (list, tuple)) else None
        environment = _validate(args, env, timeout, max_stdout, max_stderr, expected_sha256, input_bytes)
        files, kernel = _files(), _kernel()
        _check(Path(args[0]).is_absolute() and Path(cwd).is_absolute(), 'absolute_paths')
        system = C.create_unicode_buffer(32768)
        _check(0 < kernel.GetSystemWindowsDirectoryW(system, len(system)) < len(system), 'system_root')
        environment['SYSTEMROOT'] = system.value
        deadline = time.monotonic() + timeout
        with ExitStack() as stack:
            stack.enter_context(files.pinned_directory(cwd, private_root=True))
            _image(files, stack, Path(args[0]), expected_sha256)
            if 'PATH' in environment:
                for directory in environment['PATH'].split(';'):
                    _check(Path(directory).is_absolute(), 'absolute_search_path')
                    stack.enter_context(files.pinned_directory(directory))
            job = kernel.CreateJobObjectW(None, None)
            _check(job, 'job')
            stack.callback(kernel.CloseHandle, job)
            limits = _Limits()
            limits.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            _check(kernel.SetInformationJobObject(job, 9, C.byref(limits), C.sizeof(limits)), 'job_limits')
            with ExitStack() as child:
                ends, streams = [], []
                for i in range(3):
                    a, b = os.pipe()
                    parent, remote = (b, a) if i == 0 else (a, b)
                    child.callback(os.close, remote)
                    ends.append(remote)
                    streams.append(stack.enter_context(os.fdopen(parent, 'wb' if i == 0 else 'rb', buffering=0)))
                process = _start(kernel, job, args, cwd, environment, ends)
                stack.callback(kernel.CloseHandle, process)
            code, stdout, stderr = _communicate(kernel, job, process, streams, input_bytes,
                                                 (max_stdout, max_stderr), deadline)
            return subprocess.CompletedProcess(args, code, stdout, stderr)
    except ProcessError:
        raise
    except (OSError, ValueError, TypeError, OverflowError, C.ArgumentError):
        raise ProcessError('windows_process.invalid_runtime_or_path') from None

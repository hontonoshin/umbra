"""Start and stop LaTeX with a memory limit, on Linux, Windows and macOS."""
import os
import shutil
import signal
import subprocess
import sys
import time

WINDOWS = sys.platform == "win32"
MEMORY = 2 * 1024 ** 3      # bytes for one run
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}

if sys.platform == "darwin":      # programs started from the Finder do not know where LaTeX is
    os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", ""), "/Library/TeX/texbin", "/opt/homebrew/bin", "/usr/local/bin"])

if WINDOWS:
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"      # never start a program from the paper's folder
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [("ProcessTime", ctypes.c_int64), ("JobTime", ctypes.c_int64), ("Flags", wintypes.DWORD),
                    ("MinSet", ctypes.c_size_t), ("MaxSet", ctypes.c_size_t), ("Processes", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("Priority", wintypes.DWORD), ("Scheduling", wintypes.DWORD)]

    class Limits(ctypes.Structure):
        _fields_ = [("Basic", BasicLimits), ("Io", ctypes.c_uint64 * 6), ("ProcessMemory", ctypes.c_size_t),
                    ("JobMemory", ctypes.c_size_t), ("PeakProcess", ctypes.c_size_t), ("PeakJob", ctypes.c_size_t)]

    JOB_MEMORY, KILL_ON_CLOSE, EXTENDED = 0x200, 0x2000, 9
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]


def find(program):
    path = shutil.which(program)
    if not path:
        raise FileNotFoundError(f"{program} was not found; install TeX Live or MiKTeX")
    return path


class Run:
    """A running program together with everything it starts."""

    def __init__(self, command, folder, env, errors):
        self.scope = self.job = None
        options = {"cwd": folder, "env": {**os.environ, **env}, "stdin": subprocess.DEVNULL,
                   "stdout": subprocess.DEVNULL, "stderr": errors}
        if WINDOWS:
            flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
            self.process = subprocess.Popen([find(command[0]), *command[1:]], creationflags=flags, **options)
            self.limit()
            return
        if sys.platform == "linux" and shutil.which("systemd-run"):
            self.scope = f"umbra-{os.getpid()}-{time.monotonic_ns()}.scope"
            command = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={self.scope}",
                       "-p", f"MemoryMax={MEMORY}", "-p", "MemorySwapMax=0", "nice", "-n", "10", "ionice", "-c", "3", *command]
        else:
            command = ["nice", "-n", "10", find(command[0]), *command[1:]]
        self.process = subprocess.Popen(command, start_new_session=True, **options)

    def limit(self):
        self.job = kernel.CreateJobObjectW(None, None)
        limits = Limits()
        limits.Basic.Flags = JOB_MEMORY | KILL_ON_CLOSE
        limits.JobMemory = MEMORY
        kernel.SetInformationJobObject(self.job, EXTENDED, ctypes.byref(limits), ctypes.sizeof(limits))
        kernel.AssignProcessToJobObject(self.job, int(self.process._handle))

    def wait(self):
        code = self.process.wait()
        if self.job:
            job, self.job = self.job, None
            kernel.CloseHandle(job)
        return code

    def kill(self):
        if self.process.poll() is not None:
            return
        if WINDOWS:
            if self.job:
                kernel.TerminateJobObject(self.job, 1)
            self.process.kill()
            return
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        if self.scope:      # helpers that left the process group
            subprocess.Popen(["systemctl", "--user", "kill", "--signal=KILL", self.scope], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

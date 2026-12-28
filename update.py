"""Look for a newer release on GitHub and install it. Runs only when the user asks for it."""
import hashlib
import json
import os
import re
import subprocess
import urllib.request
from collections import namedtuple
from pathlib import Path

import runner

HERE = Path(__file__).resolve().parent
VERSION = (HERE / "VERSION").read_text(encoding="utf-8").strip()
PROJECT = "https://github.com/hontonoshin/umbra"
LATEST = "https://api.github.com/repos/hontonoshin/umbra/releases/latest"
LARGEST = 300_000_000

Release = namedtuple("Release", "version page setup size sha256")


def numbers(version):
    return tuple(int(n) for n in re.findall(r"\d+", version))


def fetch(address):
    request = urllib.request.Request(address, headers={"User-Agent": "Umbra"})
    return urllib.request.urlopen(request, timeout=20)


def newer(data):
    """The release described by GitHub's answer, or None if it is not newer than this version."""
    tag = data["tag_name"]
    if not re.fullmatch(r"v\d+(\.\d+)*", tag) or numbers(tag) <= numbers(VERSION):
        return None
    setup = next((a for a in data["assets"] if a["name"].endswith("-setup.exe")), None) or {}
    address, digest = setup.get("browser_download_url", ""), setup.get("digest") or ""
    if not address.startswith(PROJECT + "/releases/download/") or not digest.startswith("sha256:"):
        address = None
    return Release(tag[1:], f"{PROJECT}/releases/tag/{tag}", address, setup.get("size", 0), digest[7:])


def check():
    with fetch(LATEST) as answer:
        return newer(json.loads(answer.read(5_000_000)))


def way(release):
    """How this copy can be updated: "setup", "git" or "page" (by hand)."""
    if runner.WINDOWS:
        return "setup" if release.setup else "page"
    return "git" if (HERE / ".git").exists() else "page"


def download(release, folder, progress=lambda percent: None):
    """Download the installer and compare it with the checksum given by GitHub."""
    path = Path(folder) / f"Umbra-{release.version}-setup.exe"
    total, h = 0, hashlib.sha256()
    try:
        with fetch(release.setup) as source, open(path, "wb") as f:
            while block := source.read(1 << 18):
                total += len(block)
                if total > LARGEST:
                    raise OSError("the installer is larger than expected")
                h.update(block)
                f.write(block)
                progress(min(100, 100 * total // max(1, release.size)))
        if h.hexdigest() != release.sha256:
            raise OSError("the downloaded installer is damaged; nothing was changed")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def install(setup):
    """Start the installer, which waits for Umbra to close and opens the new version."""
    subprocess.Popen([str(setup), "/SILENT", "/NORESTART"], close_fds=True)


def pull(release):
    """Move a git copy to the release. Git refuses if that would touch local changes."""
    quiet = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    for command in (["fetch", "--quiet", PROJECT, f"refs/tags/v{release.version}"], ["merge", "--quiet", "--ff-only", "FETCH_HEAD"]):
        done = subprocess.run(["git", "-C", str(HERE), *command], capture_output=True, text=True, errors="replace",
                              stdin=subprocess.DEVNULL, env=quiet, timeout=120)
        if done.returncode:
            raise OSError((done.stderr.strip().splitlines() or ["git failed"])[0])

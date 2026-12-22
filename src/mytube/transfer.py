"""Copy files into (possibly remote) library directories using rsync."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

_REMOTE = re.compile(r"^(?P<host>[^/:]+):(?P<path>.*)$")


@dataclass(frozen=True)
class Dest:
    """A directory, local or ``host:path`` on a remote machine."""

    host: str | None
    path: str

    @classmethod
    def parse(cls, spec: str) -> "Dest":
        m = _REMOTE.match(spec)
        if m:
            return cls(m["host"], m["path"] or ".")
        return cls(None, os.path.expanduser(spec))

    def join(self, rel: PurePosixPath | str) -> "Dest":
        return Dest(self.host, str(PurePosixPath(self.path) / rel))

    def __str__(self) -> str:
        return f"{self.host}:{self.path}" if self.host else self.path


def rsync_command(sources: list[Path], target: Dest, move: bool = False,
                  extra: list[str] | None = None, into: bool = True) -> list[str]:
    """rsync command copying sources to target, creating missing directories.

    With into, target is a directory receiving the sources.  Otherwise
    target is the full destination path of a single source, which lets
    the copy also rename it.
    """
    cmd = ["rsync", "-a", "--partial", "--mkpath", "-s"]
    if move:
        cmd.append("--remove-source-files")
    cmd += extra or []
    cmd += [str(s) for s in sources]
    cmd.append(str(target).rstrip("/") + "/" if into else str(target))
    return cmd


def copy(sources: list[Path], target: Dest, move: bool = False,
         extra: list[str] | None = None, into: bool = True,
         dry_run: bool = False) -> list[str]:
    """Copy sources to target (see rsync_command); return the command."""
    cmd = rsync_command(sources, target, move, extra, into)
    if not dry_run:
        subprocess.run(cmd, check=True)
    return cmd


def run_on(host: str | None, argv: list[str], **kw) -> subprocess.CompletedProcess:
    """Run argv locally or, given host, on that host over ssh."""
    if host:
        argv = ["ssh", host, shlex.join(argv)]
    return subprocess.run(argv, **kw)


def check_dir(dest: Dest, timeout: int = 20) -> tuple[bool, str]:
    """Check that dest exists and is writable."""
    test = ["sh", "-c", 'test -d "$1" && test -w "$1"', "sh", dest.path]
    try:
        res = run_on(dest.host, test, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "timeout"
    except OSError as err:
        return False, str(err)
    if res.returncode == 0:
        return True, "ok"
    if res.returncode == 255 and dest.host:
        return False, "ssh failed: " + res.stderr.strip()
    return False, "missing or not writable"

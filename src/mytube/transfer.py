"""Copy files into (possibly remote) library directories using rsync."""

from __future__ import annotations

import errno
import grp
import os
import re
import shlex
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

_REMOTE = re.compile(r"^(?P<host>[^/:]+):(?P<path>.*)$")


def local_hostname(environ=os.environ) -> str:
    """This machine's name (``$MYTUBE_HOSTNAME`` overrides)."""
    return environ.get("MYTUBE_HOSTNAME") or socket.gethostname()


def is_local_host(host: str | None, environ=os.environ) -> bool:
    """True if host (possibly ``user@host``) names this machine.

    Names compare case-insensitively, by their first component, so
    ``yobox`` matches ``yobox.example.org``.
    """
    if not host:
        return True
    want = host.rpartition("@")[2].lower().split(".")[0]
    return want in ("localhost", local_hostname(environ).lower().split(".")[0])


@dataclass(frozen=True)
class Dest:
    """A directory, local or ``host:path`` on a remote machine.

    A host naming this machine is dropped so the path is used directly,
    which lets one config work from every host it is synced to.
    """

    host: str | None
    path: str

    @classmethod
    def at(cls, host: str | None, path: str) -> "Dest":
        if is_local_host(host):
            return cls(None, os.path.expanduser(path))
        return cls(host, path or ".")

    @classmethod
    def parse(cls, spec: str) -> "Dest":
        m = _REMOTE.match(spec)
        if m:
            return cls.at(m["host"], m["path"])
        return cls.at(None, spec)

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


DEFAULT_SHARED_CHMOD = "D2775,F664"

_FIX_DIRS = (
    'g=$1; shift; for d in "$@"; do '
    'if [ -d "$d" ] && [ -O "$d" ]; then chgrp "$g" "$d" && chmod g+rwxs "$d"; fi; done'
)


def sharing_args(group: str | None, chmod: str | None = None) -> list[str]:
    """rsync arguments making copied files owned by and writable for group.

    Files land with group ``group`` (the copying user must be a member)
    and, by default, mode 664 so that e.g. Jellyfin in that group can
    manage them.
    """
    args = []
    if group:
        args.append(f"--chown=:{group}")
    chmod = chmod or (DEFAULT_SHARED_CHMOD if group else None)
    if chmod:
        args.append(f"--chmod={chmod}")
    return args


_NUMERIC_CHMOD = re.compile(r"^([DF]?)([0-7]{3,4})$")


def parse_chmod(spec: str | None) -> tuple[int | None, int | None] | None:
    """(dir mode, file mode) of a numeric rsync --chmod spec like "D2775,F664".

    Returns (None, None) for no spec and None for a symbolic spec,
    which only rsync can apply.
    """
    dmode = fmode = None
    for part in filter(None, (spec or "").split(",")):
        m = _NUMERIC_CHMOD.match(part.strip())
        if not m:
            return None
        mode = int(m[2], 8)
        if m[1] in ("", "D"):
            dmode = mode
        if m[1] in ("", "F"):
            fmode = mode
    return dmode, fmode


def _existing_ancestor(path: Path) -> Path:
    while not path.exists():
        path = path.parent
    return path


def can_rename(src: Path, dst: Path, chmod: str | None) -> bool:
    """True if src can be moved to dst by a rename (same filesystem)."""
    if parse_chmod(chmod) is None:
        return False
    try:
        return src.stat().st_dev == _existing_ancestor(dst.parent).stat().st_dev
    except OSError:
        return False


def local_move(src: Path, dst: Path, group: str | None = None, chmod: str | None = None) -> bool:
    """Move src to dst with a rename, then set group and file mode.

    Much faster than copying when both are on one filesystem.  Returns
    False (having done nothing) when a rename cannot do it.  Refuses to
    replace an existing dst.
    """
    chmod = chmod or (DEFAULT_SHARED_CHMOD if group else None)
    if not can_rename(src, dst, chmod):
        return False
    if dst.exists():
        raise FileExistsError(f"{dst} exists")
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(src, dst)
    except OSError as err:
        if err.errno == errno.EXDEV:
            return False
        raise
    if group:
        os.chown(dst, -1, grp.getgrnam(group).gr_gid)
    fmode = parse_chmod(chmod)[1]
    if fmode is not None:
        os.chmod(dst, fmode)
    return True


def parent_dirs(top: Dest, rel: PurePosixPath) -> list[str]:
    """Directories strictly below top on the way to rel, outermost first."""
    parts = PurePosixPath(rel).parent.parts
    return [top.join(PurePosixPath(*parts[:i])).path for i in range(1, len(parts) + 1)]


def fix_dirs_command(host: str | None, dirs: list[str], group: str) -> list[str]:
    """Command giving group write and setgid on dirs the user owns.

    rsync's --mkpath creates missing directories with the umask rather
    than --chmod, so a group could not delete files in them.  Dirs not
    owned by the user (made by someone else) are left alone.
    """
    argv = ["sh", "-c", _FIX_DIRS, "sh", group, *dirs]
    return ["ssh", host, shlex.join(argv)] if host else argv


def fix_dirs(host: str | None, dirs: list[str], group: str, dry_run: bool = False) -> list[str]:
    """Run fix_dirs_command; return the command."""
    cmd = fix_dirs_command(host, dirs, group)
    if not dry_run:
        subprocess.run(cmd, check=True)
    return cmd


def run_on(host: str | None, argv: list[str], **kw) -> subprocess.CompletedProcess:
    """Run argv locally or, given host, on that host over ssh."""
    if host:
        argv = ["ssh", host, shlex.join(argv)]
    return subprocess.run(argv, **kw)


_DIR_PROBE = (
    'd=$1; '
    'if [ ! -e "$d" ]; then echo missing; '
    'elif [ ! -d "$d" ]; then echo "not a directory"; '
    'elif [ ! -w "$d" ]; then echo "not writable by $(id -un)" '
    '"(owner $(stat -c "%U:%G mode %a" "$d"); groups $(id -nG))"; '
    'else echo ok; fi'
)


def check_dir(dest: Dest, timeout: int = 20) -> tuple[bool, str]:
    """Check that dest is a writable directory, over ssh if remote.

    Returns (ok, detail) where detail says what is wrong.
    """
    argv = ["sh", "-c", _DIR_PROBE, "sh", dest.path]
    via = f" (via ssh {dest.host})" if dest.host else ""
    try:
        res = run_on(dest.host, argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "timeout" + via
    except OSError as err:
        return False, str(err)
    if res.returncode == 255 and dest.host:
        return False, f"ssh {dest.host} failed: {res.stderr.strip()}"
    out = res.stdout.strip().splitlines()
    status = out[-1] if out else (res.stderr.strip() or f"probe exited {res.returncode}")
    return status == "ok", status + via

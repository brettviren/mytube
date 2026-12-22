"""Run mytube itself on another machine."""

from __future__ import annotations

import shlex


def strip_option(argv: list[str], names: tuple[str, ...]) -> list[str]:
    """Remove an option and its value (``--on X`` or ``--on=X``) from argv."""
    out = []
    skip = False
    for arg in argv:
        if skip:
            skip = False
            continue
        if arg in names:
            skip = True
            continue
        if any(arg.startswith(n + "=") for n in names if n.startswith("--")):
            continue
        out.append(arg)
    return out


def ssh_argv(host: str, argv: list[str], command: str = "mytube",
             tty: bool = True) -> list[str]:
    """ssh command line running ``command argv...`` on host."""
    ssh = ["ssh"] + (["-t"] if tty else []) + [host]
    return ssh + [command + " " + shlex.join(argv)]

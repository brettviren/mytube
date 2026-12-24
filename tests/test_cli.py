import os

import pytest

from click.testing import CliRunner

from mytube.cli import cli
from mytube.config import EXAMPLE
from mytube.remote import ssh_argv, strip_option

from conftest import touch


def invoke(*args, **kw):
    return CliRunner().invoke(cli, list(args), catch_exceptions=False, **kw)


def test_no_args_shows_help():
    res = invoke()
    assert "Usage:" in res.output


def test_auto_dry_run(tmp_path):
    cfg = tmp_path / "c.toml"
    cfg.write_text(EXAMPLE.replace("lookup = true", "lookup = false"))
    touch(tmp_path / "The.Matrix.1999.1080p.mkv")
    res = invoke("-c", str(cfg), "-n", str(tmp_path / "The.Matrix.1999.1080p.mkv"))
    assert res.exit_code == 0
    assert "detected movie: 1 item(s)" in res.output
    assert "jellyfin:/srv/media/movies/The Matrix (1999)/The Matrix (1999).mkv" in res.output
    assert (tmp_path / "The.Matrix.1999.1080p.mkv").exists()


def test_do_classify(tmp_path):
    f = touch(tmp_path / "Show.S02E05.mkv")
    res = invoke("-c", str(tmp_path / "missing.toml"), "do", "classify", str(f))
    assert res.exit_code != 0  # explicit config must exist
    res = invoke("do", "classify", str(f), env={"XDG_CONFIG_HOME": str(tmp_path)})
    assert res.output.startswith("episode  Show S02E05")


def test_remote_argv():
    argv = strip_option(["-n", "--on", "jf", "x y.mkv", "--on=jf"], ("--on",))
    assert argv == ["-n", "x y.mkv"]
    assert ssh_argv("jf", argv, tty=False) == ["ssh", "jf", "mytube -n 'x y.mkv'"]


@pytest.fixture
def fake_ssh(tmp_path, monkeypatch):
    """Put an ssh on PATH that only records its arguments."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    log = tmp_path / "ssh.log"
    (bin_ / "ssh").write_text(f'#!/bin/sh\necho "$*" >> {log}\n')
    (bin_ / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_), prepend=os.pathsep)
    monkeypatch.setenv("MYTUBE_HOSTNAME", "hokum")
    return log


@pytest.mark.parametrize("argv", [
    ["--on", "yobox", "do", "classify", "F"],
    ["do", "--on", "yobox", "classify", "F"],
    ["do", "classify", "--on", "yobox", "F"],
    ["do", "classify", "F", "--on=yobox"],
])
def test_on_anywhere(fake_ssh, argv):
    from mytube.cli import main

    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 0
    assert fake_ssh.read_text().split() == ["yobox", "mytube", "do", "classify", "F"]


def test_on_this_host_runs_locally(fake_ssh, tmp_path):
    f = touch(tmp_path / "Show.S01E01.mkv")
    res = invoke("do", "classify", "--on", "hokum", str(f))
    assert res.output.startswith("episode")
    assert not fake_ssh.exists()


@pytest.mark.parametrize("argv", [
    ["-n", "do", "rename", "--no-lookup", "{f}"], ["do", "-n", "rename", "--no-lookup", "{f}"],
    ["do", "rename", "--no-lookup", "{f}", "-n"],
])
def test_dry_run_anywhere(tmp_path, argv):
    f = touch(tmp_path / "Show.S01E01.mkv")
    res = invoke(*[a.format(f=f) for a in argv], env={"XDG_CONFIG_HOME": str(tmp_path)})
    assert "[dry-run] rename" in res.output
    assert f.exists()


def test_check_dir_details(tmp_path):
    from mytube.transfer import Dest, check_dir

    ro = tmp_path / "ro"
    ro.mkdir(mode=0o555)
    touch(tmp_path / "file")
    assert check_dir(Dest(None, str(tmp_path))) == (True, "ok")
    assert check_dir(Dest(None, str(tmp_path / "nope"))) == (False, "missing")
    assert check_dir(Dest(None, str(tmp_path / "file"))) == (False, "not a directory")
    ok, msg = check_dir(Dest(None, str(ro)))
    assert not ok and msg.startswith("not writable by ") and "mode 555" in msg


def test_completions_command(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "conf"))
    # A broken config must not stop completions from being generated.
    bad = tmp_path / "bad.toml"
    bad.write_text("not [valid toml")

    res = invoke("-c", str(bad), "completions", "-s", "bash")
    assert res.exit_code == 0, res.output
    assert "_MYTUBE_COMPLETE=bash_complete" in res.output

    out = tmp_path / "x" / "_mytube"
    assert invoke("completions", "-s", "zsh", "-o", str(out)).exit_code == 0
    assert out.read_text().startswith("#compdef mytube")
    res = invoke("completions", "-s", "zsh", "-o", str(out))
    assert res.exit_code != 0 and "--force" in res.output
    assert invoke("completions", "-s", "zsh", "-o", str(out), "-f").exit_code == 0

    res = invoke("completions", "-s", "fish", "-i")
    path = tmp_path / "conf" / "fish" / "completions" / "mytube.fish"
    assert res.exit_code == 0 and res.output.strip() == str(path)
    assert "fish_complete" in path.read_text()

    res = invoke("completions", "-s", "bash", "-i")
    assert res.output.strip() == str(tmp_path / "data" / "bash-completion" / "completions" / "mytube")
    assert invoke("completions", "-s", "zsh", "-i").exit_code != 0


@pytest.mark.parametrize("words, expected", [
    ("mytube comp", "completions"), ("mytube completions --sh", "--shell"),
])
def test_completing(monkeypatch, capsys, words, expected):
    """The entry point answers the shell's requests, without guessing a pipeline."""
    from mytube import main

    monkeypatch.setattr("sys.argv", ["mytube"])
    monkeypatch.setenv("_MYTUBE_COMPLETE", "bash_complete")
    monkeypatch.setenv("COMP_WORDS", words)
    monkeypatch.setenv("COMP_CWORD", str(len(words.split()) - 1))
    with pytest.raises(SystemExit):
        main()
    assert capsys.readouterr().out.splitlines() == [f"plain,{expected}"]

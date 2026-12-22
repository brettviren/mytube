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

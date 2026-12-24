import pytest
from click.shell_completion import ShellComplete

from mytube.cli import cli
from mytube.completers import BROWSERS

from conftest import touch

CONFIG = """
[subtitles]
langs = ["pt-BR"]
[subtitles.provider_configs.opensubtitlescom]
username = "me"
password = "hunter2"
[cookies]
push = ["yobox:/c.txt"]
[libraries.films]
type = "movies"
host = "yobox"
path = "/srv/films"
group = "jellyfin"
[libraries.home]
type = "videos"
path = "/srv/home"
[pipelines.grab]
help = "Grab it"
steps = ["download", "transfer"]
"""


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "conf"))
    monkeypatch.delenv("MYTUBE_CONFIG", raising=False)
    touch(tmp_path / "conf/mytube/config.toml", CONFIG)
    return tmp_path


def items(line):
    """What completes the last word of LINE."""
    *args, incomplete = line.split(" ")
    return ShellComplete(cli, {}, "mytube", "").get_completions(args, incomplete)


def values(line):
    return [i.value for i in items(line)]


@pytest.mark.parametrize("line, expected", [
    ("do transfer -L ", ["films", "home"]),
    ("run movie --library=f", ["films"]),
    ("-L h", ["home"]),
    ("admin setup-library ", ["films"]),
    ("admin setup-library films ", []),
    ("--on ", ["yobox"]),
    ("do rename --on y", ["yobox"]),
    ("run g", ["grab"]),
    ("do rename -a ", ["audio", "episode", "movie", "series", "video"]),
    ("auto --as g", ["grab"]),
    ("run grab -O transfer.m", ["transfer.move=false", "transfer.move=true"]),
    ("run grab -O transfer.l", ["transfer.library=films", "transfer.library=home"]),
    ("run grab -O name", []),
    ("auto -O name.t", ["name.template=", "name.title="]),
    ("plan -l pt", ["pt", "pt-BR"]),
    ("plan -l pt -l pt", ["pt-BR"]),
    ("admin cookies -b w", ["waterfox", "whale"]),
    ("admin cookies --domain g", ["google.com"]),
    ("admin cookies --push ", ["yobox:/c.txt"]),
])
def test_values(line, expected):
    assert values(line) == expected


def test_help():
    assert [i.help for i in items("do transfer -L ")] == ["movies yobox:/srv/films", "videos /srv/home"]
    assert [i.help for i in items("do download -l en")] == ["English"]


def test_paths():
    for line in ("auto x", "./x", "do name x", "run grab x"):
        assert [(i.type, i.value) for i in items(line)] == [("file", line.split()[-1])]
    assert [i.type for i in items("do transfer --dest ")] == ["dir"]


def test_profiles(home):
    root = home / ".waterfox"
    touch(root / "profiles.ini", "[Profile0]\nName=my tv\nIsRelative=1\nPath=ab12.tv\n")
    (root / "ab12.tv").mkdir()
    found = items("admin cookies -b waterfox -p ")
    assert [(i.value, i.help) for i in found] == [("ab12.tv", "my tv")]
    assert values("admin cookies -p ") == []        # no firefox here
    assert values("admin cookies -b chrome -p ") == []


def test_browsers_are_those_of_yt_dlp():
    from yt_dlp.cookies import SUPPORTED_BROWSERS

    assert set(BROWSERS) == SUPPORTED_BROWSERS


def test_given_config(home, monkeypatch):
    other = touch(home / "other.toml", '[libraries.other]\npath = "/o"\n')
    assert values(f"-c {other} do transfer -L ") == ["other"]
    assert values(f"do transfer -c {other} -L ") == ["other"]
    monkeypatch.setenv("MYTUBE_CONFIG", str(other))
    assert values("do transfer -L ") == ["other"]


@pytest.mark.parametrize("text", [None, "not [valid", "libraries = 3\npipelines = 3\n"])
def test_unusable_config(home, capfd, text):
    path = home / "conf/mytube/config.toml"
    path.unlink()
    path.parent.rmdir()
    if text:
        touch(path, text)
    before = sorted(home.rglob("*"))
    for line in ("do transfer -L ", "--on ", "admin setup-library ", "-c /no/such do transfer -L "):
        assert values(line) == []
    values("run ")
    values("run movie -O ")
    assert sorted(home.rglob("*")) == before
    assert capfd.readouterr() == ("", "")

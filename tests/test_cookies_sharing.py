import grp
import os
import time
from pathlib import Path, PurePosixPath

import pytest

from mytube import cookies as cookies_mod
from mytube.cookies import firefox_profile_dir, resolve_browser
from mytube.media import Item
from mytube.transfer import Dest, parent_dirs, sharing_args

from conftest import touch


@pytest.fixture
def waterfox(tmp_path):
    root = tmp_path / ".waterfox"
    for d in ("akrg2jkj.default-release", "56z571cs.tv", "lxiv8vg7.vanilla"):
        touch(root / d / "cookies.sqlite")
    (root / "profiles.ini").write_text(
        "[Profile0]\nName=fb\nIsRelative=1\nPath=akrg2jkj.default-release\n\n"
        "[Profile1]\nName=gone\nIsRelative=1\nPath=zzzz.gone\n")
    later = time.time() + 10
    os.utime(root / "56z571cs.tv/cookies.sqlite", (later, later))
    return root


def test_profile_by_ini_name_suffix_and_dir(waterfox):
    assert firefox_profile_dir(waterfox, "fb").name == "akrg2jkj.default-release"
    assert firefox_profile_dir(waterfox, "vanilla").name == "lxiv8vg7.vanilla"
    assert firefox_profile_dir(waterfox, "56z571cs.tv").name == "56z571cs.tv"
    assert firefox_profile_dir(waterfox, str(waterfox / "x")) == waterfox / "x"


def test_profile_default_is_newest_cookies(waterfox):
    assert firefox_profile_dir(waterfox).name == "56z571cs.tv"


def test_profile_unknown(waterfox):
    with pytest.raises(FileNotFoundError, match="known: .*tv"):
        firefox_profile_dir(waterfox, "gone")


def test_resolve_browser(monkeypatch, waterfox):
    monkeypatch.setitem(cookies_mod.FIREFOX_FORKS, "waterfox", str(waterfox))
    assert resolve_browser("Waterfox", "tv") == ("firefox", str(waterfox / "56z571cs.tv"))
    assert resolve_browser("chrome", "Default") == ("chrome", "Default")


def test_sharing_args_and_parent_dirs():
    assert sharing_args(None) == []
    assert sharing_args("jellyfin") == ["--chown=:jellyfin", "--chmod=D2775,F664"]
    assert sharing_args("jf", "F660") == ["--chown=:jf", "--chmod=F660"]
    top = Dest.parse("jf:/srv/tv")
    assert parent_dirs(top, PurePosixPath("Show/Season 01/x.mkv")) == ["/srv/tv/Show", "/srv/tv/Show/Season 01"]
    assert parent_dirs(top, PurePosixPath("x.mkv")) == []


def test_transfer_shares_with_group(tmp_path, ctx):
    from mytube.actions import transfer

    group = grp.getgrgid(os.getgid()).gr_name
    lib = tmp_path / "lib"
    lib.mkdir()
    ctx.config.data["libraries"]["series"]["dest"] = str(lib)
    ctx.config.data["libraries"]["series"]["group"] = group
    src = touch(tmp_path / "in/ep.mkv", "x")
    os.chmod(src, 0o600)
    it = Item(source=str(src), path=src, kind="episode", relpath=PurePosixPath("Show/Season 01/ep.mkv"))
    old = os.umask(0o022)
    try:
        transfer([it], ctx, library="series")
    finally:
        os.umask(old)
    assert (lib / "Show").stat().st_mode & 0o7777 == 0o2775
    assert (lib / "Show/Season 01").stat().st_mode & 0o7777 == 0o2775
    assert (lib / "Show/Season 01/ep.mkv").stat().st_mode & 0o777 == 0o664

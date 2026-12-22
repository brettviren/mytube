import pytest

from mytube.actions import Context
from mytube.config import Config


@pytest.fixture
def lib(tmp_path):
    """A config whose libraries are local directories under tmp_path."""
    data = {
        "naming": {"lookup": False},
        "libraries": {
            "movies": {"type": "movies", "path": str(tmp_path / "lib/movies")},
            "series": {"type": "series", "path": str(tmp_path / "lib/series")},
            "home": {"type": "videos", "path": str(tmp_path / "lib/home")},
        },
    }
    return Config.load(environ={"XDG_CONFIG_HOME": str(tmp_path)}, overrides=data)


@pytest.fixture
def ctx(lib):
    msgs = []
    c = Context(config=lib, interactive=False, say=msgs.append)
    c.msgs = msgs
    return c


def touch(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path

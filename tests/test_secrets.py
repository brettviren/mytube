import pytest

from mytube.config import SecretError, redact, resolve_secrets


@pytest.fixture
def fakepass(tmp_path):
    """A pass-like script printing a password line then extra lines."""
    script = tmp_path / "fakepass"
    script.write_text('#!/bin/sh\n[ "$1" = "-x" ] && shift\n'
                      '[ "$1" = "missing" ] && { echo "not in store" >&2; exit 1; }\n'
                      'printf "pw-for-%s\\nlogin: me\\n" "$1"\n')
    script.chmod(0o755)
    return str(script)


def test_passname_resolves_first_line(fakepass):
    cfg = {"osc": {"username": "me", "passname": "web/osc", "passcommand": fakepass}}
    assert resolve_secrets(cfg) == {"osc": {"username": "me", "password": "pw-for-web/osc"}}


def test_passcommand_with_arguments(fakepass):
    cfg = {"passname": "x", "passcommand": f"{fakepass} -x"}
    assert resolve_secrets(cfg) == {"password": "pw-for-x"}


def test_password_wins(fakepass):
    cfg = {"password": "plain", "passname": "x", "passcommand": "/nonexistent"}
    assert resolve_secrets(cfg) == {"password": "plain"}


def test_default_passcommand(monkeypatch, fakepass, tmp_path):
    (tmp_path / "pass").symlink_to(fakepass)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    assert resolve_secrets({"passname": "a"}) == {"password": "pw-for-a"}


def test_failure_reported(fakepass):
    with pytest.raises(SecretError, match="not in store"):
        resolve_secrets({"passname": "missing", "passcommand": fakepass})
    with pytest.raises(SecretError):
        resolve_secrets({"passname": "a", "passcommand": "/nonexistent/pass"})


def test_redact():
    assert redact({"a": {"password": "s", "user": "u"}, "b": [{"password": ""}]}) == \
        {"a": {"password": "********", "user": "u"}, "b": [{"password": ""}]}

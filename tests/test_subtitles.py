from babelfish import Language
from subliminal.exceptions import DownloadLimitExceeded
from subliminal.providers.opensubtitlescom import NoSession
from subliminal.subtitle import Subtitle

from mytube.subtitles import _pool_class, explain, reason


class FakeSubtitle(Subtitle):
    provider_name = "fake"


class FakeProvider:
    def __init__(self, error=None, infos=None):
        self.error = error
        self.infos = infos

    def download_subtitle(self, subtitle):
        if self.error:
            raise self.error
        subtitle.content = b"1\n00:00:01,000 --> 00:00:02,000\nhello\n"

    def terminate(self):
        pass


def make_pool(provider):
    pool = _pool_class()(providers=["fake"])
    pool.initialized_providers["fake"] = provider
    return pool


def test_download_ok():
    pool = make_pool(FakeProvider())
    assert pool.download_subtitle(FakeSubtitle(Language("eng"), "1"))
    assert pool.problems == {}


def test_download_limit_recorded_and_discarded():
    pool = make_pool(FakeProvider(DownloadLimitExceeded()))
    assert not pool.download_subtitle(FakeSubtitle(Language("eng"), "1"))
    assert pool.problems == {"fake": "download quota exceeded"}
    assert "fake" in pool.discarded_providers


def test_other_error_keeps_provider():
    pool = make_pool(FakeProvider(ValueError("boom")))
    assert not pool.download_subtitle(FakeSubtitle(Language("eng"), "1"))
    assert pool.problems == {"fake": "ValueError: boom"}
    assert "fake" not in pool.discarded_providers


class AccountProvider:
    def __init__(self, data):
        self.data = data

    def user_infos(self):
        return {"data": self.data}


def test_explain_quota_from_account():
    p = AccountProvider({"remaining_downloads": 0, "downloads_count": 20,
                         "reset_time_utc": "2026-12-22T23:59:59.000Z"})
    assert explain(p, NoSession()) == \
        "download quota exceeded (20 used), resets 2026-12-22T23:59:59.000Z"


def test_explain_no_quota_problem():
    assert explain(AccountProvider({"remaining_downloads": 5}), NoSession()) == "NoSession"


def test_unsupported_languages_recorded():
    from subliminal.providers.podnapisi import PodnapisiProvider
    from subliminal.video import Movie

    klingon = Language("tlh")
    assert klingon not in PodnapisiProvider.languages
    pool = _pool_class()(providers=["podnapisi"])
    assert pool.list_subtitles(Movie("x.mkv", "X", year=2000), {klingon}) == []
    assert pool.skipped == {"podnapisi": "offers none of the languages"}
    assert pool.problems == {}


def test_reason_names_unreachable_host():
    import requests

    req = requests.Request("GET", "https://www.example.invalid/x").prepare()
    assert reason(requests.ConnectionError("dns", request=req)) == \
        "cannot reach www.example.invalid"

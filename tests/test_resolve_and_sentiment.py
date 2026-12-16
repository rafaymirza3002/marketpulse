from datetime import datetime, timezone

import pytest

from conftest import load

rd = load("src/lambdas/resolve_date/app.py", "resolve_date_app")
ss = load("src/lambdas/score_sentiment/app.py", "score_sentiment_app")


# ---------- resolve_date ----------
def test_empty_input_gives_yesterday_utc():
    now = datetime(2026, 12, 9, 0, 30, tzinfo=timezone.utc)
    assert rd.resolve({}, now) == "2026-12-08"


def test_explicit_date_passes_through_and_is_in_qc_sql():
    out = rd.handler({"process_date": "2026-12-08"}, None)
    assert out["process_date"] == "2026-12-08"
    assert "ingest_date = '2026-12-08'" in out["qc_sql"]
    assert out["qc_sql"].startswith("SELECT CASE WHEN count(*) > 0")


@pytest.mark.parametrize("bad", ["2026-13-40", "08-12-2026", "2026-12-08'; DROP TABLE x; --"])
def test_bad_dates_rejected(bad):
    with pytest.raises(ValueError):
        rd.resolve({"process_date": bad})


# ---------- score_sentiment: parser ----------
def test_parser_keeps_sent_ids_and_allowed_labels_and_clamps():
    reply = """Here you go:
    [{"id": 1, "sentiment": "positive", "score": 3.5},
     {"id": 2, "sentiment": "NEGATIVE", "score": -0.7},
     {"id": 3, "sentiment": "bullish", "score": 0.4},
     {"id": 99, "sentiment": "neutral", "score": 0},
     {"id": 4, "sentiment": "neutral", "score": "n/a"}]"""
    out = ss.parse_reply(reply, {1, 2, 3, 4})
    assert out == {1: ("positive", 1.0), 2: ("negative", -0.7), 4: ("neutral", None)}


def test_parser_raises_without_json_list():
    with pytest.raises(ValueError):
        ss.parse_reply("sorry, I can't", {1})


# ---------- score_sentiment: lexicon fallback ----------
@pytest.mark.parametrize("headline,label", [
    ("Apple beats estimates as iPhone sales surge", "positive"),
    ("Tesla shares plunge after recall and lawsuit", "negative"),
    ("Microsoft to hold annual meeting on Tuesday", "neutral"),
])
def test_lexicon(headline, label):
    got, score = ss.lexicon_score(headline)
    assert got == label and -1 <= score <= 1


ROWS = [{"news_id": i, "ticker": "AAPL", "headline": h, "published_date": "2026-12-08"}
        for i, h in enumerate(["Apple beats estimates", "Apple faces probe", "Apple event"], start=1)]


class ThrottledClient:
    def converse(self, **kw):
        err = Exception("Too many tokens per day")
        err.response = {"Error": {"Code": "ThrottlingException"}}
        raise err


class GoodClient:
    def __init__(self):
        self.calls = 0

    def converse(self, **kw):
        self.calls += 1
        assert kw["inferenceConfig"]["temperature"] == 0
        text = '[{"id": 1, "sentiment": "positive", "score": 0.8}, {"id": 2, "sentiment": "negative", "score": -0.6}]'
        return {"output": {"message": {"content": [{"text": text}]}}, "usage": {"inputTokens": 10, "outputTokens": 5}}


def test_auto_mode_falls_back_to_lexicon_when_bedrock_throttles():
    res, methods = ss.score_rows(ROWS, "auto", "m", ThrottledClient)
    assert methods == {"lexicon"} and [r["sentiment"] for r in res] == ["positive", "negative", "neutral"]


def test_bedrock_only_mode_raises_when_unavailable():
    with pytest.raises(ss.BedrockUnavailable):
        ss.score_rows(ROWS, "bedrock", "m", ThrottledClient)


def test_bedrock_scores_and_missing_ids_become_neutral():
    client = GoodClient()
    res, methods = ss.score_rows(ROWS, "auto", "m", lambda: client)
    assert methods == {"bedrock"} and client.calls == 1
    assert [(r["sentiment"], r["score"]) for r in res] == [("positive", 0.8), ("negative", -0.6), ("neutral", None)]


def test_batches_of_50():
    rows = [{"news_id": i, "ticker": "A", "headline": "h", "published_date": "d"} for i in range(120)]
    client = GoodClient()
    ss.score_rows(rows, "bedrock", "m", lambda: client)
    assert client.calls == 3

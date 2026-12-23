"""Unit tests for the pure strategy helpers in bot.py (no network)."""
from datetime import datetime, timezone

import bot


def test_momentum_score_positive_trend():
    closes = [100.0 * (1.01 ** i) for i in range(30)]
    score, vol = bot.momentum_score(closes)
    assert score > 0.15
    assert vol < 0.001


def test_momentum_score_downtrend_negative():
    closes = [100.0 * (0.99 ** i) for i in range(30)]
    score, _ = bot.momentum_score(closes)
    assert score < 0


def test_basket_weights_positive_only_and_capped():
    rows = [{"symbol": s, "price": 100.0, "score": sc, "vol": v}
            for s, sc, v in [("A", 0.2, 0.005), ("B", 0.1, 0.02),
                             ("C", 0.05, 0.01), ("D", -0.1, 0.01)]]
    picks = bot.basket_weights(rows)
    assert [p["symbol"] for p in picks] == ["A", "B", "C"]
    assert abs(sum(p["weight"] for p in picks) - 1.0) < 1e-9
    assert all(p["weight"] <= 0.55 for p in picks)


def test_basket_empty_when_all_negative():
    rows = [{"symbol": "A", "price": 1.0, "score": -0.01, "vol": 0.01}]
    assert bot.basket_weights(rows) == []


def test_session_calendar():
    # Wed 23 Dec 2026 15:00 UTC = regular; 04:00 UTC = closed.
    assert bot.session(datetime(2026, 12, 23, 15, 0,
                                tzinfo=timezone.utc)) == "regular"
    assert bot.session(datetime(2026, 12, 23, 4, 0,
                                tzinfo=timezone.utc)) == "closed"
    # Thu 24 Dec early close 18:00 UTC.
    assert bot.session(datetime(2026, 12, 24, 17, 0,
                                tzinfo=timezone.utc)) == "regular"
    assert bot.session(datetime(2026, 12, 24, 18, 30,
                                tzinfo=timezone.utc)) == "closed"
    # Fri 25 Dec closed, Sat 26 Dec weekend.
    assert bot.session(datetime(2026, 12, 25, 15, 0,
                                tzinfo=timezone.utc)) == "closed"
    assert bot.session(datetime(2026, 12, 26, 15, 0,
                                tzinfo=timezone.utc)) == "closed"
    # Mon 28 Dec regular again.
    assert bot.session(datetime(2026, 12, 28, 15, 0,
                                tzinfo=timezone.utc)) == "regular"

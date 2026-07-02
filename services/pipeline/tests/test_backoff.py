from app.config import Settings
from app.queue.backoff import compute_backoff_ms


def _settings(**kw) -> Settings:
    base = dict(backoff_base_ms=500, max_backoff_ms=30_000, backoff_jitter_pct=0.0)
    base.update(kw)
    return Settings(**base)


def test_schedule_is_exponential_and_capped():
    s = _settings()
    vals = [compute_backoff_ms(a, s) for a in range(1, 8)]
    assert vals[:6] == [500, 1000, 2000, 4000, 8000, 16000]
    assert vals[6] == 30_000  # capped
    assert all(b >= a for a, b in zip(vals, vals[1:]))  # monotonic non-decreasing


def test_jitter_stays_within_bounds():
    s = _settings(backoff_jitter_pct=0.2)
    for _ in range(200):
        d = compute_backoff_ms(3, s)  # base 2000, ±20% → [1600, 2400]
        assert 1600 <= d <= 2400


def test_retry_after_is_a_floor():
    s = _settings()
    assert compute_backoff_ms(1, s, retry_after_ms=5000) >= 5000

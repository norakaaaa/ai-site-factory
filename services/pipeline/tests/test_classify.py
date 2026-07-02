from app.errors import (
    Action,
    ErrorClass,
    PermanentProviderError,
    RateLimitError,
    TransientProviderError,
    classify,
)


def test_permanent_goes_to_dlq():
    d = classify(PermanentProviderError("bad request"))
    assert d.action is Action.DEAD_LETTER
    assert d.error_class is ErrorClass.PERMANENT


def test_transient_retries():
    d = classify(TransientProviderError("timeout"))
    assert d.action is Action.RETRY
    assert d.error_class is ErrorClass.TRANSIENT


def test_rate_limit_retries_with_retry_after():
    d = classify(RateLimitError("429", retry_after_ms=1500))
    assert d.action is Action.RETRY
    assert d.error_class is ErrorClass.RATE_LIMIT
    assert d.retry_after_ms == 1500


def test_unknown_is_treated_as_transient():
    d = classify(ValueError("boom"))
    assert d.action is Action.RETRY
    assert d.error_class is ErrorClass.TRANSIENT

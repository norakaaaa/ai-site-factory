from app.webhooks.signing import sign, verify_signature

SECRET = "whsec_demo"
TS = "1000"
BODY = '{"event":"task.completed","task_id":"abc"}'


def test_roundtrip_accepts_valid_signature():
    sig = sign(SECRET, TS, BODY)
    assert verify_signature(SECRET, TS, BODY, sig, tolerance_s=300, now=1000)


def test_rejects_tampered_body():
    sig = sign(SECRET, TS, BODY)
    assert not verify_signature(SECRET, TS, BODY + " ", sig, tolerance_s=300, now=1000)


def test_rejects_wrong_secret():
    sig = sign("other", TS, BODY)
    assert not verify_signature(SECRET, TS, BODY, sig, tolerance_s=300, now=1000)


def test_rejects_stale_timestamp():
    sig = sign(SECRET, TS, BODY)
    # now is 10 minutes past the signed timestamp, tolerance is 5 minutes
    assert not verify_signature(SECRET, TS, BODY, sig, tolerance_s=300, now=1000 + 600)

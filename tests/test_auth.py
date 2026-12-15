import pytest

from harness.frontdoor.auth import AuthError, SignatureVerifier

# Published example from the Standard Webhooks libraries
SECRET = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"
MSG_ID = "msg_p5jXN8AQM9LWM0D4loKWxJek"
T = 1614265330
BODY = b'{"test": 2432232314}'
GOOD_SIG = "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE="


def headers(sig=GOOD_SIG, t=T, msg_id=MSG_ID):
    return {"webhook-id": msg_id, "webhook-timestamp": str(t), "webhook-signature": sig}


def test_accepts_a_fresh_correctly_signed_call_and_names_its_message():
    assert SignatureVerifier(SECRET).verify(headers(), BODY, now=T + 10) == MSG_ID


def test_accepts_when_one_of_several_signatures_matches():
    assert SignatureVerifier(SECRET).verify(headers(sig=f"v1,AAAA {GOOD_SIG}"), BODY, now=T) == MSG_ID


@pytest.mark.parametrize(
    "bad_headers, body, now",
    [
        (headers(), b'{"test": 1}', T),
        (headers(msg_id="msg_other"), BODY, T),
        (headers(), BODY, T + 301),
        (headers(), BODY, T - 301),
        (headers(sig="v1,AAAA"), BODY, T),
        (headers(sig=GOOD_SIG.removeprefix("v1,")), BODY, T),
        (headers(t="soon"), BODY, T),
        ({}, BODY, T),
    ],
    ids=["body", "id", "stale", "future", "signature", "no version", "timestamp", "no headers"],
)
def test_refuses_a_call_that_is_altered_stale_or_malformed(bad_headers, body, now):
    with pytest.raises(AuthError):
        SignatureVerifier(SECRET).verify(bad_headers, body, now=now)


def test_refuses_everything_until_a_secret_is_set():
    with pytest.raises(AuthError):
        SignatureVerifier("").verify(headers(), BODY, now=T)

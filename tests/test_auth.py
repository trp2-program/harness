import pytest

from harness.frontdoor.auth import AuthError, SignatureVerifier

SECRET = "s3cret"
T = 1_700_000_000
BODY = b'{"a":1}'
# HMAC-SHA256("s3cret", '1700000000.{"a":1}'), computed once as a fixed vector
GOOD_SIG = "1698a50bc74d1ff1db85c4e0a5297c2ad9fdba245d5737cdb789e4cc6e098940"


def headers(sig=GOOD_SIG, t=T, bearer=SECRET):
    return {"authorization": f"Bearer {bearer}", "x-simhours-signature": f"t={t},v1={sig}"}


def test_accepts_a_fresh_correctly_signed_call():
    SignatureVerifier(SECRET).verify(headers(), BODY, now=T + 10)


def test_refuses_a_wrong_bearer_secret():
    with pytest.raises(AuthError):
        SignatureVerifier(SECRET).verify(headers(bearer="other"), BODY, now=T + 10)


def test_refuses_a_tampered_body():
    with pytest.raises(AuthError):
        SignatureVerifier(SECRET).verify(headers(), b'{"a":2}', now=T + 10)


def test_refuses_a_call_older_than_five_minutes():
    with pytest.raises(AuthError):
        SignatureVerifier(SECRET).verify(headers(), BODY, now=T + 301)


def test_refuses_the_same_signed_call_twice():
    verifier = SignatureVerifier(SECRET)
    verifier.verify(headers(), BODY, now=T + 10)
    with pytest.raises(AuthError):
        verifier.verify(headers(), BODY, now=T + 20)


def test_refuses_a_call_without_a_signature_header():
    with pytest.raises(AuthError):
        SignatureVerifier(SECRET).verify({"authorization": f"Bearer {SECRET}"}, BODY, now=T)


def test_refuses_everything_until_a_secret_is_set():
    # a call signed with an empty key, which would pass if an empty secret were accepted
    empty_key_sig = "948a8d0246d330f02787f96de7c4dcbc70dc8ddf91d6e6147820a754e78dc36c"
    with pytest.raises(AuthError):
        SignatureVerifier("").verify(headers(sig=empty_key_sig, bearer=""), BODY, now=T)

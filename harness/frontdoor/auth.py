import base64
import binascii
import hashlib
import hmac
from collections.abc import Mapping


class AuthError(Exception):
    pass


def decode_secret(secret: str) -> bytes:
    try:
        return base64.b64decode(secret.removeprefix("whsec_"), validate=True)
    except binascii.Error as e:
        raise ValueError("signing secret is not whsec_<base64>") from e


def sign(secret: str, msg_id: str, t: int, raw_body: bytes) -> str:
    mac = hmac.new(decode_secret(secret), f"{msg_id}.{t}.".encode() + raw_body, hashlib.sha256)
    return "v1," + base64.b64encode(mac.digest()).decode()


class SignatureVerifier:
    """Standard Webhooks signatures, as Sim Hours sends them over HTTPS."""

    def __init__(self, secret: str, window_s: int = 300):
        self._secret = secret
        self._window = window_s
        if secret:
            decode_secret(secret)

    def verify(self, headers: Mapping[str, str], raw_body: bytes, now: int) -> str:
        """Return the webhook-id of a genuine call. A repeated id is the caller's to deduplicate."""
        if not self._secret:
            raise AuthError("no signing secret set yet")
        msg_id = headers.get("webhook-id", "")
        try:
            t = int(headers.get("webhook-timestamp", ""))
        except ValueError as e:
            raise AuthError("malformed webhook-timestamp") from e
        if not msg_id:
            raise AuthError("missing webhook-id")
        if abs(now - t) > self._window:
            raise AuthError("stale timestamp")
        expected = sign(self._secret, msg_id, t, raw_body).encode()
        given = headers.get("webhook-signature", "").encode().split()
        if not any(hmac.compare_digest(expected, g) for g in given):
            raise AuthError("bad signature")
        return msg_id

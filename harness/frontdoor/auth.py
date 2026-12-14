import hashlib
import hmac
from collections.abc import Mapping


class AuthError(Exception):
    pass


class SignatureVerifier:
    def __init__(self, secret: str, window_s: int = 300):
        self._secret = secret.encode()
        self._bearer = secret
        self._window = window_s
        self._seen: dict[str, int] = {}

    def verify(self, headers: Mapping[str, str], raw_body: bytes, now: int) -> None:
        if not self._bearer:
            raise AuthError("no registration secret set yet")
        if not hmac.compare_digest(headers.get("authorization", ""), f"Bearer {self._bearer}"):
            raise AuthError("bad bearer")
        t, sig = _parse(headers.get("x-simhours-signature", ""))
        if abs(now - t) > self._window:
            raise AuthError("stale signature")
        expected = hmac.new(self._secret, f"{t}.".encode() + raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            raise AuthError("bad signature")
        self._seen = {k: v for k, v in self._seen.items() if now - v <= self._window}
        if sig in self._seen:
            raise AuthError("replayed signature")
        self._seen[sig] = t


def _parse(header: str) -> tuple[int, str]:
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    try:
        return int(parts["t"]), parts["v1"]
    except (KeyError, ValueError) as e:
        raise AuthError("malformed signature header") from e

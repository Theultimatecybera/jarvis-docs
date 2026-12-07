"""Ed25519 envelope signing and device public-key verification (SECURITY_DESIGN / LLD section 8)."""

from __future__ import annotations

import base64
import hashlib
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from jarvis.config import Settings
from jarvis.errors import ErrorCode, JarvisError
from jarvis.security.rfc8785 import canonicalize_json


def decode_b64_bytes(value: str) -> bytes:
    """Decode standard or URL-safe base64 (with optional missing padding)."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Empty base64 key material.")
    pad = "=" * ((4 - len(cleaned) % 4) % 4)
    if "-" in cleaned or "_" in cleaned:
        return base64.urlsafe_b64decode(cleaned + pad)
    return base64.b64decode(cleaned + pad)


def validate_ed25519_public_key(public_key_b64: str) -> tuple[str, str]:
    """Validate a raw 32-byte base64 Ed25519 public key and return (norm_b64, sha256_fp)."""
    try:
        raw = decode_b64_bytes(public_key_b64)
        pub = Ed25519PublicKey.from_public_bytes(raw)
    except Exception as exc:
        raise JarvisError(ErrorCode.VALIDATION_ERROR, "Invalid Ed25519 public key.") from exc
    pub_bytes = pub.public_bytes(Encoding.Raw, PublicFormat.Raw)
    norm_b64 = base64.b64encode(pub_bytes).decode("ascii")
    fp = f"sha256:{hashlib.sha256(pub_bytes).hexdigest()}"
    return norm_b64, fp


def compute_key_fingerprint(public_key_b64: str) -> str:
    _, fp = validate_ed25519_public_key(public_key_b64)
    return fp


def verify_raw_signature(message: bytes, sig_b64: str, public_key_b64: str) -> bool:
    """Verify Ed25519 signature over raw UTF-8/binary message bytes."""
    try:
        raw_pub = decode_b64_bytes(public_key_b64)
        pub = Ed25519PublicKey.from_public_bytes(raw_pub)
        sig = decode_b64_bytes(sig_b64)
        pub.verify(sig, message)
        return True
    except (ValueError, TypeError, InvalidSignature):
        return False


def verify_canonical_signature(payload: dict[str, Any], sig_b64: str, public_key_b64: str) -> bool:
    """Verify Ed25519 signature over RFC 8785 canonical JSON of payload (excluding 'sig')."""
    try:
        signable = {k: v for k, v in payload.items() if k != "sig"}
        msg = canonicalize_json(signable).encode("utf-8")
        return verify_raw_signature(msg, sig_b64, public_key_b64)
    except (ValueError, TypeError):
        return False


class ServerKeyset:
    """Server Ed25519 signing identity for outbound bridge tool envelopes."""

    def __init__(self, *, private_key: Ed25519PrivateKey, key_id: str) -> None:
        self._private_key = private_key
        self.key_id = key_id
        raw_pub = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.public_key_b64 = base64.b64encode(raw_pub).decode("ascii")
        self.key_fingerprint = f"sha256:{hashlib.sha256(raw_pub).hexdigest()}"

    @classmethod
    def from_settings(cls, settings: Settings) -> ServerKeyset:
        raw_priv = (settings.envelope_signing_private_key_b64 or "").strip()
        if raw_priv and raw_priv != "replace-me":
            try:
                priv_bytes = decode_b64_bytes(raw_priv)
                priv = Ed25519PrivateKey.from_private_bytes(priv_bytes)
            except Exception as exc:
                raise RuntimeError("Invalid ENVELOPE_SIGNING_PRIVATE_KEY_B64.") from exc
            return cls(private_key=priv, key_id=settings.server_key_id)
        if settings.app_env not in {"local", "test"}:
            raise RuntimeError(
                "ENVELOPE_SIGNING_PRIVATE_KEY_B64 must be set in non-local environments."
            )
        return cls(private_key=Ed25519PrivateKey.generate(), key_id=settings.server_key_id)

    def sign_envelope(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """Return a shallow copy of envelope with `server_key_id` and base64 Ed25519 `sig`."""
        signable = {k: v for k, v in envelope.items() if k != "sig"}
        signable["server_key_id"] = self.key_id
        msg = canonicalize_json(signable).encode("utf-8")
        sig = base64.b64encode(self._private_key.sign(msg)).decode("ascii")
        signed = dict(signable)
        signed["sig"] = sig
        return signed

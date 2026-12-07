"""Pure-Python RFC 8032 Ed25519 signing/verification and OS secret protection."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import hashlib
import os
import secrets
from typing import Any

from jarvis_bridge.rfc8785 import canonicalize_json

# Curve25519 / Ed25519 domain constants (RFC 8032 section 5.1)
_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, -1, _P) % _P
_I = pow(2, (_P - 1) // 4, _P)
_BY = 4 * pow(5, -1, _P) % _P


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * pow(_D * y * y + 1, -1, _P)
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BX = _xrecover(_BY)
_B = (_BX % _P, _BY % _P, 1, (_BX * _BY) % _P)


def _point_add(
    p: tuple[int, int, int, int], q: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * _D * t1 * t2) % _P
    d = (2 * z1 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _scalar_mult(s: int, pt: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    res = (0, 1, 1, 0)
    addend = pt
    k = s
    while k > 0:
        if k & 1:
            res = _point_add(res, addend)
        addend = _point_add(addend, addend)
        k >>= 1
    return res


def _encode_point(pt: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = pt
    inv_z = pow(z, -1, _P)
    nx = (x * inv_z) % _P
    ny = (y * inv_z) % _P
    encoded = bytearray(ny.to_bytes(32, "little"))
    if nx & 1:
        encoded[31] |= 0x80
    return bytes(encoded)


def _decode_point(data: bytes) -> tuple[int, int, int, int] | None:
    if len(data) != 32:
        return None
    y_bytes = bytearray(data)
    sign_bit = (y_bytes[31] >> 7) & 1
    y_bytes[31] &= 0x7F
    y = int.from_bytes(y_bytes, "little")
    if y >= _P:
        return None
    denom = (_D * y * y + 1) % _P
    if denom == 0:
        return None
    xx = ((y * y - 1) * pow(denom, -1, _P)) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if (x * x - xx) % _P != 0:
        return None
    if x == 0 and sign_bit == 1:
        return None
    if (x & 1) != sign_bit:
        x = _P - x
    return (x, y, 1, (x * y) % _P)


def _clamp_scalar(digest_low: bytes) -> int:
    buf = bytearray(digest_low[:32])
    buf[0] &= 248
    buf[31] &= 127
    buf[31] |= 64
    return int.from_bytes(buf, "little")


def generate_keypair() -> tuple[bytes, bytes]:
    """Generate a fresh 32-byte Ed25519 private seed and 32-byte public key."""
    seed = secrets.token_bytes(32)
    return seed, ed25519_public_from_seed(seed)


def ed25519_public_from_seed(seed: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes.")
    h = hashlib.sha512(seed).digest()
    a = _clamp_scalar(h)
    return _encode_point(_scalar_mult(a, _B))


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes.")
    h = hashlib.sha512(seed).digest()
    a = _clamp_scalar(h)
    prefix = h[32:]
    pub = _encode_point(_scalar_mult(a, _B))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _L
    r_point = _encode_point(_scalar_mult(r, _B))
    k = int.from_bytes(hashlib.sha512(r_point + pub + message).digest(), "little") % _L
    s = (r + k * a) % _L
    return r_point + s.to_bytes(32, "little")


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a_pt = _decode_point(public_key)
    r_pt = _decode_point(signature[:32])
    if a_pt is None or r_pt is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = (
        int.from_bytes(hashlib.sha512(signature[:32] + public_key + message).digest(), "little")
        % _L
    )
    left = _scalar_mult(s, _B)
    right = _point_add(r_pt, _scalar_mult(k, a_pt))
    return _encode_point(left) == _encode_point(right)


def decode_b64_bytes(value: str) -> bytes:
    cleaned = value.strip()
    pad = "=" * ((4 - len(cleaned) % 4) % 4)
    if "-" in cleaned or "_" in cleaned:
        return base64.urlsafe_b64decode(cleaned + pad)
    return base64.b64decode(cleaned + pad)


def sign_canonical_frame(frame: dict[str, Any], seed: bytes) -> dict[str, Any]:
    signable = {k: v for k, v in frame.items() if k != "sig"}
    msg = canonicalize_json(signable).encode("utf-8")
    sig_b64 = base64.b64encode(ed25519_sign(seed, msg)).decode("ascii")
    out = dict(signable)
    out["sig"] = sig_b64
    return out


def verify_canonical_frame(frame: dict[str, Any], public_key_b64: str) -> bool:
    sig_raw = frame.get("sig")
    if not isinstance(sig_raw, str) or not sig_raw:
        return False
    try:
        pub = decode_b64_bytes(public_key_b64)
        sig = decode_b64_bytes(sig_raw)
    except Exception:
        return False
    signable = {k: v for k, v in frame.items() if k != "sig"}
    msg = canonicalize_json(signable).encode("utf-8")
    return ed25519_verify(pub, msg, sig)


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def protect_secret_bytes(raw: bytes) -> tuple[str, str]:
    """Protect Ed25519 private seed using Windows DPAPI when running on Windows."""
    windll = getattr(ctypes, "windll", None)
    if os.name == "nt" and windll is not None:
        crypt32 = windll.crypt32
        kernel32 = windll.kernel32
        in_buf = (ctypes.c_byte * len(raw)).from_buffer_copy(raw)
        blob_in = _DataBlob(len(raw), in_buf)
        blob_out = _DataBlob()
        ok = crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            "JARVIS Bridge Key",
            None,
            None,
            None,
            0x01,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(blob_out),
        )
        if ok:
            try:
                protected = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                return "dpapi", base64.b64encode(protected).decode("ascii")
            finally:
                kernel32.LocalFree(blob_out.pbData)
    return "raw_b64", base64.b64encode(raw).decode("ascii")


def unprotect_secret_bytes(scheme: str, payload_b64: str) -> bytes:
    """Restore Ed25519 private seed protected by protect_secret_bytes."""
    raw = decode_b64_bytes(payload_b64)
    if scheme == "dpapi":
        windll = getattr(ctypes, "windll", None)
        if os.name != "nt" or windll is None:
            raise RuntimeError("DPAPI-protected bridge key cannot be decrypted off Windows.")
        crypt32 = windll.crypt32
        kernel32 = windll.kernel32
        in_buf = (ctypes.c_byte * len(raw)).from_buffer_copy(raw)
        blob_in = _DataBlob(len(raw), in_buf)
        blob_out = _DataBlob()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            None,
            None,
            None,
            None,
            0x01,
            ctypes.byref(blob_out),
        )
        if not ok:
            raise RuntimeError("CryptUnprotectData failed for bridge key.")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)
    if scheme == "raw_b64":
        return raw
    raise ValueError(f"Unsupported key protection scheme: {scheme}")

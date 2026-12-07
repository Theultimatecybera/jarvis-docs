"""Pure-Python stdlib asyncio RFC 6455 WebSocket client (zero compiled dependencies)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import os
import ssl
import struct
from urllib.parse import urlparse

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WebSocketClosed(Exception):
    def __init__(self, code: int = 1000, reason: str = "") -> None:
        super().__init__(f"WebSocket closed ({code}): {reason}")
        self.code = code
        self.reason = reason


class StdlibWebSocket:
    """Minimal asyncio RFC 6455 client supporting ws://, wss://, and custom headers."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._closed = False
        self._write_lock = asyncio.Lock()

    @classmethod
    async def connect(
        cls,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        ssl_context: ssl.SSLContext | None = None,
        timeout: float = 10.0,
    ) -> StdlibWebSocket:
        parsed = urlparse(url)
        if parsed.scheme not in {"ws", "wss"} or not parsed.hostname:
            raise ValueError(f"Unsupported WebSocket URL: {url}")

        use_tls = parsed.scheme == "wss"
        host = parsed.hostname
        port = parsed.port or (443 if use_tls else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        ctx = ssl_context or (ssl.create_default_context() if use_tls else None)
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=ctx),
            timeout=timeout,
        )
        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_header = f"{host}:{port}" if parsed.port else host
        req_headers = {
            "Host": host_header,
            "Upgrade": "websocket",
            "Connection": "Upgrade",
            "Sec-WebSocket-Key": ws_key,
            "Sec-WebSocket-Version": "13",
            "User-Agent": "jarvis-bridge/0.1.0",
        }
        if headers:
            req_headers.update(headers)

        lines = [f"GET {path} HTTP/1.1"]
        lines.extend(f"{k}: {v}" for k, v in req_headers.items())
        raw_req = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
        writer.write(raw_req)
        await writer.drain()

        status_line = (await asyncio.wait_for(reader.readline(), timeout=timeout)).decode("latin1")
        if " 101 " not in status_line:
            writer.close()
            raise ConnectionError(f"WebSocket handshake rejected: {status_line.strip()}")

        resp_headers: dict[str, str] = {}
        while True:
            hdr_line = await asyncio.wait_for(reader.readline(), timeout=timeout)
            if hdr_line in {b"\r\n", b"\n", b""}:
                break
            decoded = hdr_line.decode("latin1").strip()
            if ":" in decoded:
                k, v = decoded.split(":", 1)
                resp_headers[k.strip().lower()] = v.strip()

        expected_accept = base64.b64encode(
            hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()  # noqa: S324
        ).decode("ascii")
        if resp_headers.get("sec-websocket-accept") != expected_accept:
            writer.close()
            raise ConnectionError("Invalid Sec-WebSocket-Accept header.")

        return cls(reader, writer)

    async def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._closed:
            raise WebSocketClosed(1000, "Already closed")
        mask = os.urandom(4)
        length = len(payload)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[idx & 3] for idx, b in enumerate(payload))
        async with self._write_lock:
            self._writer.write(bytes(header) + masked)
            await self._writer.drain()

    async def send_text(self, text: str) -> None:
        await self._send_frame(0x1, text.encode("utf-8"))

    async def recv_text(self) -> str:
        fragments: list[bytes] = []
        while True:
            first_two = await self._reader.readexactly(2)
            b1, b2 = first_two[0], first_two[1]
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", await self._reader.readexactly(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", await self._reader.readexactly(8))[0]

            mask_key = await self._reader.readexactly(4) if masked else b""
            payload = await self._reader.readexactly(length)
            if masked:
                payload = bytes(b ^ mask_key[idx & 3] for idx, b in enumerate(payload))

            if opcode == 0x8:
                code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else 1000
                reason = payload[2:].decode("utf-8", errors="replace") if len(payload) > 2 else ""
                self._closed = True
                self._writer.close()
                raise WebSocketClosed(code, reason)
            if opcode == 0x9:
                await self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue

            if opcode in {0x1, 0x2, 0x0}:
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8")

    async def close(self, code: int = 1000) -> None:
        if self._closed:
            return
        with contextlib.suppress(Exception):
            await self._send_frame(0x8, struct.pack("!H", code))
        self._closed = True
        self._writer.close()

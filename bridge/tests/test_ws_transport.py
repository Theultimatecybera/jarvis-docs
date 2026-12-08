"""RFC 6455 wire framing tests for StdlibWebSocket (masking, fragmentation, ping/pong, close)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import struct
from collections.abc import Awaitable, Callable

import pytest

from jarvis_bridge.ws_transport import StdlibWebSocket, WebSocketClosed, WebSocketProtocolError

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _encode_server_frame(
    *, fin: bool, opcode: int, payload: bytes, length_override: int | None = None
) -> bytes:
    header = bytearray([(0x80 if fin else 0x00) | (opcode & 0x0F)])
    length = len(payload) if length_override is None else length_override
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


async def _read_client_frame(reader: asyncio.StreamReader) -> tuple[bool, int, bool, bytes]:
    b1, b2 = await reader.readexactly(2)
    fin = bool(b1 & 0x80)
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    mask = await reader.readexactly(4) if masked else b""
    payload = await reader.readexactly(length)
    if masked:
        payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    return fin, opcode, masked, payload


async def _run_raw_ws_test(
    handler: Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]],
    client_coro: Callable[[str], Awaitable[None]],
) -> None:
    async def _on_conn(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        key = ""
        while True:
            line = await reader.readline()
            if line in {b"\r\n", b"\n", b""}:
                break
            dec = line.decode("latin1").strip()
            if dec.lower().startswith("sec-websocket-key:"):
                key = dec.split(":", 1)[1].strip()
        digest = hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()  # noqa: S324
        accept = base64.b64encode(digest).decode("ascii")
        writer.write(
            (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("ascii")
        )
        await writer.drain()
        try:
            await handler(reader, writer)
        finally:
            writer.close()

    server = await asyncio.start_server(_on_conn, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        await asyncio.wait_for(client_coro(f"ws://127.0.0.1:{port}/ws/v1/bridge"), timeout=5.0)


async def test_ws_client_masking_fragmentation_and_ping_pong() -> None:
    received_on_server: list[tuple[bool, int, bool, bytes]] = []

    async def server_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        # Read masked text message from client
        received_on_server.append(await _read_client_frame(reader))

        # Send fragmented text message with an interleaved PING mid-stream
        writer.write(_encode_server_frame(fin=False, opcode=0x1, payload=b"hello "))
        writer.write(_encode_server_frame(fin=True, opcode=0x9, payload=b"hb-1"))
        writer.write(_encode_server_frame(fin=False, opcode=0x0, payload=b"fragmented "))
        writer.write(_encode_server_frame(fin=True, opcode=0x0, payload=b"world"))
        await writer.drain()

        # Verify client replies with masked PONG frame carrying "hb-1"
        received_on_server.append(await _read_client_frame(reader))
        # Read client close frame
        received_on_server.append(await _read_client_frame(reader))

    async def client_fn(url: str) -> None:
        ws = await StdlibWebSocket.connect(url)
        await ws.send_text("client-masked-msg")
        msg = await ws.recv_text()
        assert msg == "hello fragmented world"
        await ws.close(1000)

    await _run_raw_ws_test(server_handler, client_fn)

    assert len(received_on_server) == 3
    # 1. Text frame must have MASK=True
    assert received_on_server[0] == (True, 0x1, True, b"client-masked-msg")
    # 2. Pong reply must have MASK=True and exact ping payload
    assert received_on_server[1] == (True, 0xA, True, b"hb-1")
    # 3. Close frame must be masked with code 1000
    fin, op, masked, close_payload = received_on_server[2]
    assert (fin, op, masked) == (True, 0x8, True)
    assert struct.unpack("!H", close_payload[:2])[0] == 1000


async def test_ws_rejects_oversized_frame_without_reading_payload() -> None:
    server_frames: list[tuple[bool, int, bool, bytes]] = []

    async def server_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        # Advertise 2048-byte frame (no payload even sent) -> exceeds max_frame_bytes=128
        writer.write(_encode_server_frame(fin=True, opcode=0x1, payload=b"", length_override=2048))
        await writer.drain()
        server_frames.append(await _read_client_frame(reader))

    async def client_fn(url: str) -> None:
        ws = await StdlibWebSocket.connect(url, max_frame_bytes=128)
        with pytest.raises(WebSocketProtocolError) as exc_info:
            await ws.recv_text()
        assert exc_info.value.close_code == 1009

    await _run_raw_ws_test(server_handler, client_fn)
    assert len(server_frames) == 1
    assert server_frames[0][1] == 0x8
    assert struct.unpack("!H", server_frames[0][3][:2])[0] == 1009


async def test_ws_handles_server_close_frame_cleanly() -> None:
    async def server_handler(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        close_payload = struct.pack("!H", 1008) + b"policy-violation"
        writer.write(_encode_server_frame(fin=True, opcode=0x8, payload=close_payload))
        await writer.drain()

    async def client_fn(url: str) -> None:
        ws = await StdlibWebSocket.connect(url)
        with pytest.raises(WebSocketClosed) as exc_info:
            await ws.recv_text()
        assert exc_info.value.code == 1008
        assert exc_info.value.reason == "policy-violation"

    await _run_raw_ws_test(server_handler, client_fn)

#!/usr/bin/env python3
"""Lightweight room-based asyncio TCP Mini Relay server for PokeSoulLink.

Anchor-style stateless packet forwarder:
  - Clients join a room by sending `SL_PKT_HANDSHAKE` (roomCode defaults to "default").
  - Enforces `--max-room-size` (default 2) per room; reconnecting with the same
    non-zero `trainerId` cleanly replaces the stale connection.
  - Broadcasts `SL_PKT_RELAY_STATUS` whenever room membership changes.
  - Forwards all room packets (`HANDSHAKE`, `FULL_SNAPSHOT`, `PARTY_UPDATE`,
    `MON_EVENT`, `ACK`, `HEARTBEAT`) to every other peer in the same room.

Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, field
import logging
import signal
import socket
import ssl
import sys
from typing import Optional

try:
    from .config import ConfigError, load_config
    from .protocol import (
        HandshakePayload,
        PacketType,
        ProtocolError,
        RelayStatusPayload,
        SL_PKT_ACK,
        SL_PKT_ENCOUNTER_SYNC,
        SL_PKT_FULL_SNAPSHOT,
        SL_PKT_HANDSHAKE,
        SL_PKT_HEADER_SIZE,
        SL_PKT_HEARTBEAT,
        SL_PKT_LINK_SYNC,
        SL_PKT_MON_EVENT,
        SL_PKT_PARTY_SYNC,
        SL_PKT_PARTY_UPDATE,
        SL_PKT_RANDOMIZER_SYNC,
        SL_PKT_RELAY_STATUS,
        SoulLinkPacketHeader,
        decode_trainer_name,
        pack_packet,
    )
except ImportError:
    from config import ConfigError, load_config  # type: ignore[no-redef]
    from protocol import (  # type: ignore[no-redef]
        HandshakePayload,
        PacketType,
        ProtocolError,
        RelayStatusPayload,
        SL_PKT_ACK,
        SL_PKT_ENCOUNTER_SYNC,
        SL_PKT_FULL_SNAPSHOT,
        SL_PKT_HANDSHAKE,
        SL_PKT_HEADER_SIZE,
        SL_PKT_HEARTBEAT,
        SL_PKT_LINK_SYNC,
        SL_PKT_MON_EVENT,
        SL_PKT_PARTY_SYNC,
        SL_PKT_PARTY_UPDATE,
        SL_PKT_RANDOMIZER_SYNC,
        SL_PKT_RELAY_STATUS,
        SoulLinkPacketHeader,
        decode_trainer_name,
        pack_packet,
    )

logger = logging.getLogger("soullink.relay")

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 43383
MIN_MAX_ROOM_SIZE = 2
DEFAULT_MAX_ROOM_SIZE = 2
DEFAULT_SEND_QUEUE_SIZE = 256
DEFAULT_WRITE_TIMEOUT = 10.0
DEFAULT_CLOSE_TIMEOUT = 1.0
MAX_CONNECTIONS = 256


def validate_max_room_size(max_room_size: int) -> int:
    """Validate that `max_room_size` is an integer >= `MIN_MAX_ROOM_SIZE`."""
    if isinstance(max_room_size, bool):
        raise ValueError(
            f"max_room_size must be an integer >= {MIN_MAX_ROOM_SIZE}, got {max_room_size!r}"
        )
    try:
        parsed = int(max_room_size)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"max_room_size must be an integer >= {MIN_MAX_ROOM_SIZE}, got {max_room_size!r}"
        ) from exc
    if parsed < MIN_MAX_ROOM_SIZE:
        raise ValueError(
            f"max_room_size must be at least {MIN_MAX_ROOM_SIZE}, got {parsed}"
        )
    return parsed

FORWARDABLE_PACKET_TYPES = frozenset(
    {
        int(SL_PKT_HANDSHAKE),
        int(SL_PKT_FULL_SNAPSHOT),
        int(SL_PKT_PARTY_UPDATE),
        int(SL_PKT_MON_EVENT),
        int(SL_PKT_ACK),
        int(SL_PKT_HEARTBEAT),
        int(SL_PKT_LINK_SYNC),
        int(SL_PKT_ENCOUNTER_SYNC),
        int(SL_PKT_PARTY_SYNC),
        int(SL_PKT_RANDOMIZER_SYNC),
    }
)


@dataclass(eq=False)
class RelayClient:
    client_id: int
    peer_addr: str
    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    send_queue: asyncio.Queue[Optional[bytes]] = field(
        default_factory=lambda: asyncio.Queue(maxsize=DEFAULT_SEND_QUEUE_SIZE)
    )
    room_code: Optional[str] = None
    trainer_id: int = 0
    trainer_name: str = ""
    replaced: bool = False
    closed: bool = False
    writer_task: Optional[asyncio.Task[None]] = None
    status_seq: int = 0

    def enqueue(self, frame: bytes) -> bool:
        """Queue a framed packet for asynchronous TCP delivery.

        If the outbound queue fills up, disconnect the slow client cleanly
        instead of silently discarding older frames (which would corrupt
        multi-chunk FULL_SNAPSHOT transfers).
        """
        if self.closed:
            return False
        try:
            self.send_queue.put_nowait(frame)
            return True
        except asyncio.QueueFull:
            logger.warning(
                "Send queue full (%d) for client #%d (%s); disconnecting slow client for clean resync",
                self.send_queue.maxsize,
                self.client_id,
                self.peer_addr,
            )
            self.request_close(abort=True)
            return False

    def next_status_seq(self) -> int:
        self.status_seq = (self.status_seq + 1) & 0xFFFF
        return self.status_seq

    def request_close(self, abort: bool = False) -> None:
        if self.closed and not abort:
            return
        self.closed = True
        try:
            current_task = asyncio.current_task()
        except RuntimeError:
            current_task = None
        if (
            abort
            and self.writer_task is not None
            and self.writer_task is not current_task
            and not self.writer_task.done()
        ):
            self.writer_task.cancel()
        elif not abort:
            try:
                self.send_queue.put_nowait(None)
            except asyncio.QueueFull:
                if (
                    self.writer_task is not None
                    and self.writer_task is not current_task
                    and not self.writer_task.done()
                ):
                    self.writer_task.cancel()
        try:
            self.writer.close()
        except Exception:
            pass
        if abort:
            transport = self.writer.transport
            if transport is not None:
                try:
                    transport.abort()
                except Exception:
                    pass


def enable_dead_peer_detection(writer: asyncio.StreamWriter) -> None:
    """Make the OS close the socket about 30s after the other side silently vanishes.

    Uses TCP probes instead of an idle timeout, which would drop players who
    pause the emulator. Keepalive covers an idle socket; TCP_USER_TIMEOUT covers
    one with unacknowledged data, where keepalive does not run.
    """
    # shortcut: TCP_USER_TIMEOUT is Linux-only; elsewhere the OS retransmission limit applies
    sock = writer.get_extra_info("socket")
    if sock is None:
        return
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for name, value in (
            ("TCP_KEEPIDLE", 15),
            ("TCP_KEEPALIVE", 15),  # macOS name for TCP_KEEPIDLE
            ("TCP_KEEPINTVL", 5),
            ("TCP_KEEPCNT", 3),
            ("TCP_USER_TIMEOUT", 30_000),
        ):
            if hasattr(socket, name):
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
    except OSError as exc:
        logger.debug("Could not enable dead peer detection: %s", exc)


async def read_framed_packet(
    reader: asyncio.StreamReader,
) -> Optional[tuple[SoulLinkPacketHeader, bytes, bytes]]:
    """Read a single `SoulLinkPacketHeader + payload` frame from a TCP stream.

    Returns `(header, payload_bytes, full_frame_bytes)` or `None` on clean EOF.
    Raises `ProtocolError` on malformed magic, oversized payload, or truncated frame.
    """
    try:
        hdr_bytes = await reader.readexactly(SL_PKT_HEADER_SIZE)
    except asyncio.IncompleteReadError as exc:
        if len(exc.partial) == 0:
            return None
        raise ProtocolError(
            f"Truncated header before EOF ({len(exc.partial)}/{SL_PKT_HEADER_SIZE} bytes)"
        ) from exc

    header = SoulLinkPacketHeader.unpack(hdr_bytes)
    if header.payload_len > 0:
        try:
            payload_bytes = await reader.readexactly(header.payload_len)
        except asyncio.IncompleteReadError as exc:
            raise ProtocolError(
                f"Truncated payload before EOF ({len(exc.partial)}/{header.payload_len} bytes)"
            ) from exc
    else:
        payload_bytes = b""

    return header, payload_bytes, hdr_bytes + payload_bytes


class SoulLinkRelayServer:
    """Asyncio TCP Mini Relay server organizing peers into named rooms."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        max_room_size: int = DEFAULT_MAX_ROOM_SIZE,
        write_timeout: float = DEFAULT_WRITE_TIMEOUT,
        close_timeout: float = DEFAULT_CLOSE_TIMEOUT,
        send_queue_size: int = DEFAULT_SEND_QUEUE_SIZE,
        rooms: frozenset[str] = frozenset(),
        ssl_context: Optional[ssl.SSLContext] = None,
    ) -> None:
        self.host = host
        self.port = port
        self.max_room_size = validate_max_room_size(max_room_size)
        self.write_timeout = write_timeout
        self.close_timeout = close_timeout
        self.send_queue_size = max(1, int(send_queue_size))
        self.rooms = rooms
        self.ssl_context = ssl_context

        self._server: Optional[asyncio.AbstractServer] = None
        self._rooms: dict[str, list[RelayClient]] = {}
        self._clients: set[RelayClient] = set()
        self._client_tasks: set[asyncio.Task[None]] = set()
        self._next_client_id = 1
        self._running = False

    @property
    def bound_port(self) -> int:
        if self._server is None or not self._server.sockets:
            return self.port
        return int(self._server.sockets[0].getsockname()[1])

    @property
    def rooms_snapshot(self) -> dict[str, int]:
        return {room: len(peers) for room, peers in self._rooms.items()}

    async def __aenter__(self) -> SoulLinkRelayServer:
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.stop()

    async def start(self) -> None:
        if self._running:
            return
        self._server = await asyncio.start_server(
            self._handle_connection,
            host=self.host,
            port=self.port,
        )
        self._running = True
        logger.info(
            "SoulLink Relay listening on %s:%d (max_room_size=%d, rooms=%s, tls=%s)",
            self.host,
            self.bound_port,
            self.max_room_size,
            len(self.rooms) or "any",
            "on" if self.ssl_context else "off",
        )

    async def stop(self) -> None:
        if not self._running:
            return
        self._running = False

        if self._server is not None:
            self._server.close()

        # Close all connected clients
        for client in list(self._clients):
            client.request_close()

        tasks = list(self._client_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        if self._server is not None:
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=self.close_timeout)
            except asyncio.TimeoutError:
                pass
            self._server = None

        self._rooms.clear()
        self._clients.clear()
        self._client_tasks.clear()
        logger.info("SoulLink Relay stopped")

    async def serve_forever(self) -> None:
        await self.start()
        assert self._server is not None
        async with self._server:
            await self._server.serve_forever()

    def _make_room_for_connection(self) -> bool:
        """At the cap, drop the oldest client that has not joined a room; never drop a player."""
        open_clients = [c for c in self._clients if not c.closed]
        if len(open_clients) < MAX_CONNECTIONS:
            return True
        waiting = [c for c in open_clients if c.room_code is None]
        if not waiting:
            return False
        min(waiting, key=lambda c: c.client_id).request_close(abort=True)
        return True

    def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        if self.ssl_context is not None:
            # Leave the client's first TLS bytes in the socket until start_tls reads them.
            writer.transport.pause_reading()
        task = asyncio.create_task(self._client_loop(reader, writer))
        self._client_tasks.add(task)
        task.add_done_callback(self._client_tasks.discard)

    async def _writer_loop(self, client: RelayClient) -> None:
        abort_transport = False
        try:
            while True:
                frame = await client.send_queue.get()
                if frame is None:
                    break
                client.writer.write(frame)
                await asyncio.wait_for(client.writer.drain(), timeout=self.write_timeout)
        except (asyncio.TimeoutError, ConnectionError, OSError):
            abort_transport = True
        except asyncio.CancelledError:
            pass
        finally:
            if abort_transport:
                client.request_close(abort=True)
            else:
                client.closed = True
                try:
                    client.writer.close()
                except Exception:
                    pass

    def _broadcast_room_status(self, room_code: str) -> None:
        peers = self._rooms.get(room_code, [])
        peer_count = len(peers)
        partner_online = 1 if peer_count >= 2 else 0
        payload = RelayStatusPayload(
            connected_to_relay=1,
            partner_online=partner_online,
            peer_count=peer_count,
        )
        for peer in peers:
            frame = pack_packet(
                payload,
                pkt_type=SL_PKT_RELAY_STATUS,
                seq=peer.next_status_seq(),
                flags=0,
            )
            peer.enqueue(frame)

    def _join_room(
        self,
        client: RelayClient,
        handshake: HandshakePayload,
        raw_frame: bytes,
    ) -> bool:
        room_code = handshake.room_code.strip() or "default"
        trainer_id = handshake.trainer_id
        trainer_name = decode_trainer_name(handshake.trainer_name)

        if self.rooms and room_code not in self.rooms:
            logger.warning(
                "Rejecting client #%d (%s): room is not in the relay's allowed rooms",
                client.client_id,
                client.peer_addr,
            )
            # peer_count=0 tells the bridge "room not allowed"; a full room reports >= 2.
            client.enqueue(
                pack_packet(
                    RelayStatusPayload(connected_to_relay=0, partner_online=0, peer_count=0),
                    pkt_type=SL_PKT_RELAY_STATUS,
                    seq=client.next_status_seq(),
                )
            )
            return False

        # Already in the same room? Just update metadata and forward the handshake.
        if client.room_code == room_code:
            client.trainer_id = trainer_id
            client.trainer_name = trainer_name
            self._forward_to_others(client, raw_frame)
            return True

        # Switching rooms: detach from previous room first.
        if client.room_code is not None:
            self._remove_from_room(client, notify=True)

        peers = self._rooms.setdefault(room_code, [])

        # Reconnect replacement: if same non-zero trainerId already exists, replace cleanly.
        replaced_stale = False
        if trainer_id != 0:
            stale_peers = [p for p in peers if p.trainer_id == trainer_id and p is not client]
            for stale in stale_peers:
                logger.info(
                    "Replacing stale client #%d (tid=0x%08X) with client #%d",
                    stale.client_id,
                    trainer_id,
                    client.client_id,
                )
                stale.replaced = True
                peers.remove(stale)
                stale.room_code = None
                stale.request_close()
                replaced_stale = True

        if len(peers) >= self.max_room_size:
            logger.warning(
                "Room is full (%d/%d); rejecting client #%d (%s)",
                len(peers),
                self.max_room_size,
                client.client_id,
                client.peer_addr,
            )
            reject_payload = RelayStatusPayload(
                connected_to_relay=0,
                partner_online=0,
                peer_count=len(peers),
            )
            client.enqueue(
                pack_packet(
                    reject_payload,
                    pkt_type=SL_PKT_RELAY_STATUS,
                    seq=client.next_status_seq(),
                )
            )
            return False

        # Pulse partnerOnline=0 to surviving peer(s) before broadcasting the new
        # partnerOnline=1 status so surviving ROMs perform a clean full resync.
        if replaced_stale and peers:
            pulse_payload = RelayStatusPayload(
                connected_to_relay=1,
                partner_online=0,
                peer_count=len(peers),
            )
            for surviving in list(peers):
                if not surviving.closed:
                    surviving.enqueue(
                        pack_packet(
                            pulse_payload,
                            pkt_type=SL_PKT_RELAY_STATUS,
                            seq=surviving.next_status_seq(),
                            flags=0,
                        )
                    )

        client.room_code = room_code
        client.trainer_id = trainer_id
        client.trainer_name = trainer_name
        peers.append(client)

        # The room code is the relay's password: never log it.
        logger.info(
            "Client #%d joined its room (trainer='%s', tid=0x%08X, peers=%d/%d)",
            client.client_id,
            trainer_name or "<unnamed>",
            trainer_id,
            len(peers),
            self.max_room_size,
        )

        # Immediately notify all peers in room of membership change, then forward handshake.
        self._broadcast_room_status(room_code)
        self._forward_to_others(client, raw_frame)
        return True

    def _forward_to_others(self, sender: RelayClient, raw_frame: bytes) -> None:
        if sender.room_code is None:
            return
        peers = self._rooms.get(sender.room_code, [])
        for peer in peers:
            if peer is not sender and not peer.closed:
                peer.enqueue(raw_frame)

    def _remove_from_room(self, client: RelayClient, notify: bool = True) -> None:
        room_code = client.room_code
        if room_code is None:
            return
        client.room_code = None
        peers = self._rooms.get(room_code)
        if not peers:
            return
        if client in peers:
            peers.remove(client)
            logger.info(
                "Client #%d left its room (remaining=%d)",
                client.client_id,
                len(peers),
            )
            if not peers:
                self._rooms.pop(room_code, None)
            elif notify:
                self._broadcast_room_status(room_code)

    async def _client_loop(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        peername = writer.get_extra_info("peername")
        peer_addr = f"{peername[0]}:{peername[1]}" if peername else "unknown"
        if not self._make_room_for_connection():
            logger.warning("Connection limit (%d) reached; refusing %s", MAX_CONNECTIONS, peer_addr)
            writer.transport.abort()
            return
        enable_dead_peer_detection(writer)
        cid = self._next_client_id
        self._next_client_id += 1

        client = RelayClient(
            client_id=cid,
            peer_addr=peer_addr,
            reader=reader,
            writer=writer,
            send_queue=asyncio.Queue(maxsize=self.send_queue_size),
        )
        self._clients.add(client)
        client.writer_task = asyncio.create_task(self._writer_loop(client))
        logger.debug("Client #%d connected from %s", cid, peer_addr)

        try:
            if self.ssl_context is not None:
                # Not start_server(ssl=...): that hides sockets from the connection
                # cap until their handshake ends.
                await writer.start_tls(self.ssl_context, ssl_handshake_timeout=10.0)
            while not client.closed and not client.replaced:
                result = await read_framed_packet(reader)
                if result is None or client.closed or client.replaced:
                    break
                header, payload_bytes, raw_frame = result

                if header.pkt_type == SL_PKT_HANDSHAKE:
                    handshake = HandshakePayload.unpack(payload_bytes)
                    joined = self._join_room(client, handshake, raw_frame)
                    if not joined:
                        # Give writer a brief chance to flush reject status before closing
                        await asyncio.sleep(0.05)
                        break
                elif header.pkt_type in FORWARDABLE_PACKET_TYPES:
                    if client.room_code is None:
                        logger.warning(
                            "Client #%d sent %s before HANDSHAKE; ignoring",
                            cid,
                            PacketType(header.pkt_type).name,
                        )
                        continue
                    self._forward_to_others(client, raw_frame)
                elif header.pkt_type == SL_PKT_RELAY_STATUS:
                    # Clients do not dictate relay status; ignore quietly.
                    continue
                else:
                    logger.warning(
                        "Client #%d sent unknown packet type %d; closing",
                        cid,
                        header.pkt_type,
                    )
                    break
        except ProtocolError as exc:
            logger.warning("Client #%d (%s) protocol error: %s", cid, peer_addr, exc)
        except (ConnectionError, OSError, asyncio.CancelledError) as exc:
            logger.debug("Client #%d (%s) connection ended: %r", cid, peer_addr, exc)
        finally:
            if not client.replaced:
                self._remove_from_room(client, notify=True)
            client.request_close()
            if client.writer_task is not None:
                try:
                    await asyncio.wait_for(client.writer_task, timeout=self.close_timeout)
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    client.writer_task.cancel()
                    try:
                        await client.writer_task
                    except (asyncio.CancelledError, Exception):
                        pass
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=self.close_timeout)
            except asyncio.TimeoutError:
                transport = writer.transport
                if transport is not None:
                    try:
                        transport.abort()
                    except Exception:
                        pass
            except Exception:
                pass
            self._clients.discard(client)
            logger.debug("Client #%d (%s) disconnected", cid, peer_addr)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="PokeSoulLink lightweight room-based TCP Mini Relay server"
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Path to TOML configuration file (default: auto-detect soullink.toml)",
    )
    parser.add_argument(
        "--no-config",
        action="store_true",
        help="Ignore any local soullink.toml or SOULLINK_CONFIG file",
    )
    parser.add_argument(
        "--host",
        default=None,
        help=f"Bind address (default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"Bind TCP port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--max-room-size",
        type=int,
        default=None,
        help=f"Maximum peers per room (minimum: {MIN_MAX_ROOM_SIZE}, default: {DEFAULT_MAX_ROOM_SIZE})",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=None,
        help="Enable debug logging",
    )
    args = parser.parse_args(argv)
    if args.config is not None and args.no_config:
        parser.error("Cannot combine --config with --no-config")
    try:
        loaded = load_config(args.config, no_config=args.no_config, section="relay")
    except ConfigError as exc:
        parser.error(f"Invalid config: {exc}")

    relay_cfg = loaded.relay
    args.config = str(loaded.source_path) if loaded.source_path is not None else None
    args.host = args.host if args.host is not None else relay_cfg.host
    args.port = args.port if args.port is not None else relay_cfg.port
    args.max_room_size = (
        args.max_room_size if args.max_room_size is not None else relay_cfg.max_room_size
    )
    args.verbose = args.verbose if args.verbose is not None else relay_cfg.verbose
    args.write_timeout = relay_cfg.write_timeout
    args.close_timeout = relay_cfg.close_timeout
    args.send_queue_size = relay_cfg.send_queue_size
    args.rooms = relay_cfg.rooms
    args.ssl_context = None
    if relay_cfg.tls_cert is not None:
        args.ssl_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        try:
            args.ssl_context.load_cert_chain(relay_cfg.tls_cert, relay_cfg.tls_key)
        except OSError as exc:
            parser.error(f"Cannot load relay.tls_cert/relay.tls_key: {exc}")

    try:
        args.max_room_size = validate_max_room_size(args.max_room_size)
    except ValueError as exc:
        parser.error(f"Invalid --max-room-size: {exc}")
    return args


async def _run_cli(args: argparse.Namespace) -> None:
    if args.config:
        logger.info("Loaded configuration from %s", args.config)
    server = SoulLinkRelayServer(
        host=args.host,
        port=args.port,
        max_room_size=args.max_room_size,
        write_timeout=args.write_timeout,
        close_timeout=args.close_timeout,
        send_queue_size=args.send_queue_size,
        rooms=args.rooms,
        ssl_context=args.ssl_context,
    )
    await server.start()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    try:
        await stop_event.wait()
    finally:
        await server.stop()


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    try:
        asyncio.run(_run_cli(args))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

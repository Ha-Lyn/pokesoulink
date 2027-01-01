#!/usr/bin/env python3
"""Comprehensive unit and end-to-end test suite for PokeSoulLink PC stack.

Simulates two DS ROM instances (PC A and PC B) communicating through their
respective ARM9 RAM Mailboxes (`MmapFileBackend`), two `SoulLinkBridge`
instances, and a real localhost `SoulLinkRelayServer`.

Run with:
    python3 -m unittest discover -s tools/soullink -v
"""

from __future__ import annotations

import asyncio
import json
import mmap
import os
from pathlib import Path
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import unittest
from typing import Callable, Optional
from unittest import mock

try:
    from .bridge import BridgeStateTracker, MmapFileBackend, ProcMemBackend, SoulLinkBridge, parse_args as parse_bridge_args
    from .protocol import (
        AckPayload,
        FullSnapshotPayload,
        HandshakePayload,
        HeartbeatPayload,
        LinkSyncPayload,
        MailboxHeader,
        MonEventPayload,
        PartyUpdatePayload,
        ProtocolError,
        RelayStatusPayload,
        SL_ACK_SIZE,
        SL_BRIDGE_FLAG_PARTNER_ONLINE,
        SL_BRIDGE_FLAG_RELAY_CONNECTED,
        SL_EVENT_BOXED,
        SL_EVENT_CAUGHT,
        SL_EVENT_EVOLVED,
        SL_EVENT_FAINTED,
        SL_EVENT_RELEASED,
        SL_EVENT_UPDATED,
        SL_EVENT_WITHDRAWN,
        SL_FULL_SNAPSHOT_HDR_SIZE,
        SL_HANDSHAKE_SIZE,
        SL_HEARTBEAT_SIZE,
        SL_LOC_DAYCARE,
        SL_LOC_FAINTED_DEAD,
        SL_LOC_NONE,
        SL_LOC_PARTY,
        SL_LOC_PC_BOX,
        SL_LOC_RELEASED,
        SL_MAILBOX_HEADER_SIZE,
        SL_MAILBOX_MAGIC0,
        SL_MAILBOX_MAGIC1,
        SL_MAILBOX_RING_SIZE,
        SL_MAILBOX_RX_OFFSET,
        SL_MAILBOX_SIGNATURE,
        SL_MAILBOX_TOTAL_SIZE,
        SL_MAILBOX_TX_OFFSET,
        SL_MAILBOX_VERSION,
        SL_MAX_PAYLOAD_LEN,
        SL_MB_OFF_BRIDGE_ACK_GEN,
        SL_MB_OFF_BRIDGE_FLAGS,
        SL_MB_OFF_BRIDGE_HEARTBEAT,
        SL_MB_OFF_CONFIRMED_ROOM_TAG,
        SL_MB_OFF_LOCAL_MON_COUNT,
        SL_MB_OFF_LOCAL_REVISION,
        SL_MB_OFF_LOCAL_TRAINER_ID,
        SL_MB_OFF_MAGIC0,
        SL_MB_OFF_MAGIC1,
        SL_MB_OFF_PARTNER_MON_COUNT,
        SL_MB_OFF_PARTNER_REVISION,
        SL_MB_OFF_PARTNER_STATE_PTR,
        SL_MB_OFF_PARTNER_TRAINER_ID,
        SL_MB_OFF_RESERVED,
        SL_MB_OFF_RING_SIZE,
        SL_MB_OFF_ROM_FLAGS,
        SL_MB_OFF_ROM_HEARTBEAT,
        SL_MB_OFF_ROOM_CODE,
        SL_MB_OFF_RX_READ_IDX,
        SL_MB_OFF_RX_WRITE_IDX,
        SL_MB_OFF_SESSION_GEN,
        SL_MB_OFF_TX_READ_IDX,
        SL_MB_OFF_TX_WRITE_IDX,
        SL_MB_OFF_VERSION,
        SL_MON_EVENT_SIZE,
        SL_MON_FLAG_FORM_MASK,
        SL_MON_FLAG_GENDER_MASK,
        SL_MON_FLAG_GENDER_SHIFT,
        SL_MON_FLAG_IS_DEAD,
        SL_MON_FLAG_IS_EGG,
        SL_MON_FLAG_IS_SHINY,
        SL_MON_RECORD_SIZE,
        SL_PARTY_UPDATE_SIZE,
        SL_PKT_ACK,
        SL_PKT_FLAG_NEEDS_ACK,
        SL_PKT_FULL_SNAPSHOT,
        SL_PKT_HANDSHAKE,
        SL_PKT_HEADER_SIZE,
        SL_PKT_HEARTBEAT,
        SL_PKT_LINK_SYNC,
        SL_PKT_MAGIC,
        SL_PKT_MON_EVENT,
        SL_PKT_PARTY_UPDATE,
        SL_PKT_RELAY_STATUS,
        SL_PROTO_VERSION,
        SL_RELAY_STATUS_SIZE,
        SL_ROM_FLAG_SAVE_FLUSH_FAILED,
        SL_ROM_FLAG_SAVE_LOADED,
        SL_ROM_FLAG_TRACKING_ACTIVE,
        SL_ROOM_CODE_LEN,
        SL_ROOM_CODE_MAX_CHARS,
        SL_SNAPSHOT_FLAG_IS_LAST_CHUNK,
        SL_SNAPSHOT_MAX_COUNT,
        SL_LINK_SYNC_FLAG_INITIAL_LINK,
        SL_LINK_SYNC_FLAG_LAST_CHUNK,
        SL_PAIR_ACTIVE,
        SL_PAIR_EXCESS_RELEASE,
        SoulLinkMonRecord,
        SoulLinkPacketHeader,
        SoulLinkPair,
        advance_ring_idx,
        decode_trainer_name,
        encode_room_code,
        encode_trainer_name_ascii,
        format_packet_summary,
        pack_packet,
        ring_free,
        ring_read_bytes,
        ring_used,
        ring_write_slices,
        room_confirm_tag,
        unpack_packet,
        validate_room_code,
    )
    from .relay_server import (
        SoulLinkRelayServer,
        parse_args as parse_relay_args,
        read_framed_packet,
        validate_max_room_size,
    )
except ImportError:
    from bridge import BridgeStateTracker, MmapFileBackend, ProcMemBackend, SoulLinkBridge, parse_args as parse_bridge_args  # type: ignore[no-redef]
    from protocol import (  # type: ignore[no-redef]
        AckPayload,
        FullSnapshotPayload,
        HandshakePayload,
        HeartbeatPayload,
        LinkSyncPayload,
        MailboxHeader,
        MonEventPayload,
        PartyUpdatePayload,
        ProtocolError,
        RelayStatusPayload,
        SL_ACK_SIZE,
        SL_BRIDGE_FLAG_PARTNER_ONLINE,
        SL_BRIDGE_FLAG_RELAY_CONNECTED,
        SL_EVENT_BOXED,
        SL_EVENT_CAUGHT,
        SL_EVENT_EVOLVED,
        SL_EVENT_FAINTED,
        SL_EVENT_RELEASED,
        SL_EVENT_UPDATED,
        SL_EVENT_WITHDRAWN,
        SL_FULL_SNAPSHOT_HDR_SIZE,
        SL_HANDSHAKE_SIZE,
        SL_HEARTBEAT_SIZE,
        SL_LOC_DAYCARE,
        SL_LOC_FAINTED_DEAD,
        SL_LOC_NONE,
        SL_LOC_PARTY,
        SL_LOC_PC_BOX,
        SL_LOC_RELEASED,
        SL_MAILBOX_HEADER_SIZE,
        SL_MAILBOX_MAGIC0,
        SL_MAILBOX_MAGIC1,
        SL_MAILBOX_RING_SIZE,
        SL_MAILBOX_RX_OFFSET,
        SL_MAILBOX_SIGNATURE,
        SL_MAILBOX_TOTAL_SIZE,
        SL_MAILBOX_TX_OFFSET,
        SL_MAILBOX_VERSION,
        SL_MAX_PAYLOAD_LEN,
        SL_MB_OFF_BRIDGE_ACK_GEN,
        SL_MB_OFF_BRIDGE_FLAGS,
        SL_MB_OFF_BRIDGE_HEARTBEAT,
        SL_MB_OFF_CONFIRMED_ROOM_TAG,
        SL_MB_OFF_LOCAL_MON_COUNT,
        SL_MB_OFF_LOCAL_REVISION,
        SL_MB_OFF_LOCAL_TRAINER_ID,
        SL_MB_OFF_MAGIC0,
        SL_MB_OFF_MAGIC1,
        SL_MB_OFF_PARTNER_MON_COUNT,
        SL_MB_OFF_PARTNER_REVISION,
        SL_MB_OFF_PARTNER_STATE_PTR,
        SL_MB_OFF_PARTNER_TRAINER_ID,
        SL_MB_OFF_RESERVED,
        SL_MB_OFF_RING_SIZE,
        SL_MB_OFF_ROM_FLAGS,
        SL_MB_OFF_ROM_HEARTBEAT,
        SL_MB_OFF_ROOM_CODE,
        SL_MB_OFF_RX_READ_IDX,
        SL_MB_OFF_RX_WRITE_IDX,
        SL_MB_OFF_SESSION_GEN,
        SL_MB_OFF_TX_READ_IDX,
        SL_MB_OFF_TX_WRITE_IDX,
        SL_MB_OFF_VERSION,
        SL_MON_EVENT_SIZE,
        SL_MON_FLAG_FORM_MASK,
        SL_MON_FLAG_GENDER_MASK,
        SL_MON_FLAG_GENDER_SHIFT,
        SL_MON_FLAG_IS_DEAD,
        SL_MON_FLAG_IS_EGG,
        SL_MON_FLAG_IS_SHINY,
        SL_MON_RECORD_SIZE,
        SL_PARTY_UPDATE_SIZE,
        SL_PKT_ACK,
        SL_PKT_FLAG_NEEDS_ACK,
        SL_PKT_FULL_SNAPSHOT,
        SL_PKT_HANDSHAKE,
        SL_PKT_HEADER_SIZE,
        SL_PKT_HEARTBEAT,
        SL_PKT_LINK_SYNC,
        SL_PKT_MAGIC,
        SL_PKT_MON_EVENT,
        SL_PKT_PARTY_UPDATE,
        SL_PKT_RELAY_STATUS,
        SL_PROTO_VERSION,
        SL_RELAY_STATUS_SIZE,
        SL_ROM_FLAG_SAVE_FLUSH_FAILED,
        SL_ROM_FLAG_SAVE_LOADED,
        SL_ROM_FLAG_TRACKING_ACTIVE,
        SL_ROOM_CODE_LEN,
        SL_ROOM_CODE_MAX_CHARS,
        SL_SNAPSHOT_FLAG_IS_LAST_CHUNK,
        SL_SNAPSHOT_MAX_COUNT,
        SL_LINK_SYNC_FLAG_INITIAL_LINK,
        SL_LINK_SYNC_FLAG_LAST_CHUNK,
        SL_PAIR_ACTIVE,
        SL_PAIR_EXCESS_RELEASE,
        SoulLinkMonRecord,
        SoulLinkPacketHeader,
        SoulLinkPair,
        advance_ring_idx,
        decode_trainer_name,
        encode_room_code,
        encode_trainer_name_ascii,
        format_packet_summary,
        pack_packet,
        ring_free,
        ring_read_bytes,
        ring_used,
        ring_write_slices,
        room_confirm_tag,
        unpack_packet,
        validate_room_code,
    )
    from relay_server import (  # type: ignore[no-redef]
        SoulLinkRelayServer,
        parse_args as parse_relay_args,
        read_framed_packet,
        validate_max_room_size,
    )


# ---------------------------------------------------------------------------
# Faithful Simulated DS ROM Instance
# ---------------------------------------------------------------------------


class SimulatedRomInstance:
    """Faithful Python simulation of the DS ROM SoulLink subsystem.

    Owns the ROM side of `SoulLinkMailbox` (writes `txBuf`/`txWriteIdx`, reads
    `rxBuf`/`rxReadIdx`, updates ROM header fields), maintains local roster +
    party + persistent unacknowledged event outbox + partner awareness, and
    persists/reloads state from a local save file (simulating `.sav`).
    """

    def __init__(
        self,
        mailbox_path: Path,
        save_path: Path,
        trainer_id: int,
        trainer_name: str,
        room_code: str = "",
        load_existing_save: bool = False,
    ) -> None:
        self.mailbox_path = Path(mailbox_path)
        self.save_path = Path(save_path)
        self.trainer_id = trainer_id
        self.trainer_name_str = trainer_name
        self.trainer_name_words = encode_trainer_name_ascii(trainer_name)
        self.room_code = room_code

        # Local persistent state
        self.local_revision: int = 0
        self.local_next_event_seq: int = 1
        self.local_roster: dict[int, SoulLinkMonRecord] = {}
        self.local_party_pids: list[int] = []
        self.outbox: list[MonEventPayload] = []

        # Partner awareness (persisted in local .sav too!)
        self.partner_trainer_id: int = 0
        self.partner_trainer_name: str = ""
        self.partner_revision: int = 0
        self.partner_last_recv_seq: int = 0
        self.partner_party: list[SoulLinkMonRecord] = []
        self.partner_roster: dict[int, SoulLinkMonRecord] = {}

        # Transient runtime session state
        self.save_loaded: bool = True
        self.save_flush_failed: bool = False
        self.relay_connected: bool = False
        self.partner_online: bool = False
        self.peer_count: int = 0
        self.received_packets: list[tuple[SoulLinkPacketHeader, object]] = []
        self._tx_seq: int = 0
        self._rom_heartbeat: int = 0
        self._last_bridge_flags: int = 0
        self.session_gen: int = 1
        self._polled_ack_gen: int = 0
        self._handshaked_this_link: bool = False
        self._sent_handshake_to_partner: bool = False
        self._handshake_pending: bool = False
        self._tick_counter: int = 0
        self.handshakes_sent: int = 0
        self.full_snapshots_sent: int = 0

        if load_existing_save and self.save_path.exists():
            self.load_save()

        # Open/map shared 8288-byte mailbox file
        self.mailbox_path.parent.mkdir(parents=True, exist_ok=True)
        self._fd = os.open(self.mailbox_path, os.O_RDWR | os.O_CREAT, 0o664)
        os.ftruncate(self._fd, SL_MAILBOX_TOTAL_SIZE)
        self._mm = mmap.mmap(self._fd, SL_MAILBOX_TOTAL_SIZE, access=mmap.ACCESS_WRITE)
        self._init_mailbox()

    def _init_mailbox(self) -> None:
        hdr = MailboxHeader(
            magic0=SL_MAILBOX_MAGIC0,
            magic1=SL_MAILBOX_MAGIC1,
            version=SL_MAILBOX_VERSION,
            ring_size=SL_MAILBOX_RING_SIZE,
            rom_heartbeat=1,
            bridge_heartbeat=0,
            bridge_flags=0,
            rom_flags=SL_ROM_FLAG_SAVE_LOADED | SL_ROM_FLAG_TRACKING_ACTIVE,
            room_code=self.room_code,
            tx_write_idx=0,
            tx_read_idx=0,
            rx_write_idx=0,
            rx_read_idx=0,
            local_revision=self.local_revision,
            partner_revision=self.partner_revision,
            local_trainer_id=self.trainer_id,
            partner_trainer_id=self.partner_trainer_id,
            local_mon_count=len(self.local_roster),
            partner_mon_count=len(self.partner_roster),
            partner_state_ptr=0x02200000,
            session_gen=self.session_gen,
        )
        self._mm[:SL_MAILBOX_TOTAL_SIZE] = b"\x00" * SL_MAILBOX_TOTAL_SIZE
        self._mm[:SL_MAILBOX_HEADER_SIZE] = hdr.pack()

    def soft_reset(self, preserve_bridge_fields: bool = False) -> None:
        """Simulate a ROM soft-reset bumping `sessionGen` and zeroing ROM rings."""
        self.session_gen = (self.session_gen + 1) & 0xFFFFFFFF or 1
        self._polled_ack_gen = 0
        self._rom_heartbeat = 1
        self._tx_seq = 0
        self._last_bridge_flags = 0
        self.relay_connected = False
        self.partner_online = False
        self.peer_count = 0
        self._handshaked_this_link = False
        self._sent_handshake_to_partner = False
        self._handshake_pending = False
        if preserve_bridge_fields:
            # Mirror Lua adapter behavior: preserve Bridge-owned fields in file,
            # reset ONLY ROM-owned fields + txBuf.
            self._mm[SL_MAILBOX_TX_OFFSET : SL_MAILBOX_TX_OFFSET + SL_MAILBOX_RING_SIZE] = (
                b"\x00" * SL_MAILBOX_RING_SIZE
            )
            self._write_u32(SL_MB_OFF_ROM_HEARTBEAT, self._rom_heartbeat)
            self._write_u32(SL_MB_OFF_TX_WRITE_IDX, 0)
            self._write_u32(SL_MB_OFF_RX_READ_IDX, 0)
            self._write_u32(SL_MB_OFF_SESSION_GEN, self.session_gen)
        else:
            self._init_mailbox()

    def reset_partner_session_state(self) -> None:
        """Mirror C ROM `SoulLink_ResetPartnerSessionState()` on room switch."""
        self.partner_trainer_id = 0
        self.partner_trainer_name = ""
        self.partner_revision = 0
        self.partner_last_recv_seq = 0
        self.partner_party = []
        self.partner_roster = {}
        self.partner_online = False
        self._handshaked_this_link = False
        self._sent_handshake_to_partner = False
        self._handshake_pending = False

    def flush_rx(self) -> None:
        """Mirror C ROM `SoulLinkTransport_FlushRx()`: advance rxReadIdx = rxWriteIdx once synced."""
        if self._read_u32(SL_MB_OFF_BRIDGE_ACK_GEN) != self._read_u32(SL_MB_OFF_SESSION_GEN):
            return
        rx_write = self._read_u32(SL_MB_OFF_RX_WRITE_IDX)
        self._write_u32(SL_MB_OFF_RX_READ_IDX, rx_write)

    def start_new_game(self, preserve_bridge_fields: bool = True) -> None:
        """Mirror C ROM `SoulLink_OnNewGame()`: bump sessionGen, clear save/partner state, set save_loaded=False."""
        self.save_loaded = False
        self.local_revision = 0
        self.local_next_event_seq = 1
        self.local_roster = {}
        self.local_party_pids = []
        self.outbox = []
        self.reset_partner_session_state()
        self.soft_reset(preserve_bridge_fields=preserve_bridge_fields)
        self._write_u32(SL_MB_OFF_ROM_FLAGS, 0)

    def close(self) -> None:
        if self._mm is not None:
            self._mm.close()
            self._mm = None  # type: ignore[assignment]
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None  # type: ignore[assignment]

    # --- Persistence (.sav simulation) ---

    def save_local(self) -> None:
        data = {
            "trainer_id": self.trainer_id,
            "trainer_name": self.trainer_name_str,
            "room_code": self.room_code,
            "local_revision": self.local_revision,
            "local_next_event_seq": self.local_next_event_seq,
            "local_roster": [m.to_dict() for m in self.local_roster.values()],
            "local_party_pids": list(self.local_party_pids),
            "outbox": [
                {
                    "event_seq": ev.event_seq,
                    "event_type": int(ev.event_type),
                    "revision": ev.revision,
                    "mon": ev.mon.to_dict(),
                }
                for ev in self.outbox
            ],
            "partner_trainer_id": self.partner_trainer_id,
            "partner_trainer_name": self.partner_trainer_name,
            "partner_revision": self.partner_revision,
            "partner_last_recv_seq": self.partner_last_recv_seq,
            "partner_party": [m.to_dict() for m in self.partner_party],
            "partner_roster": [m.to_dict() for m in self.partner_roster.values()],
        }
        self.save_path.parent.mkdir(parents=True, exist_ok=True)
        self.save_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def load_save(self) -> None:
        raw = json.loads(self.save_path.read_text(encoding="utf-8"))
        self.trainer_id = int(raw["trainer_id"])
        self.trainer_name_str = str(raw["trainer_name"])
        self.trainer_name_words = encode_trainer_name_ascii(self.trainer_name_str)
        self.room_code = str(raw.get("room_code", self.room_code))
        self.local_revision = int(raw["local_revision"])
        self.local_next_event_seq = int(raw["local_next_event_seq"])
        self.local_roster = {
            m.personality: m for m in (SoulLinkMonRecord.from_dict(d) for d in raw["local_roster"])
        }
        self.local_party_pids = [int(p) for p in raw["local_party_pids"]]
        self.outbox = [
            MonEventPayload(
                event_seq=int(e["event_seq"]),
                event_type=int(e["event_type"]),
                revision=int(e["revision"]),
                mon=SoulLinkMonRecord.from_dict(e["mon"]),
            )
            for e in raw["outbox"]
        ]
        self.partner_trainer_id = int(raw["partner_trainer_id"])
        self.partner_trainer_name = str(raw["partner_trainer_name"])
        self.partner_revision = int(raw["partner_revision"])
        self.partner_last_recv_seq = int(raw["partner_last_recv_seq"])
        self.partner_party = [SoulLinkMonRecord.from_dict(d) for d in raw["partner_party"]]
        self.partner_roster = {
            m.personality: m
            for m in (SoulLinkMonRecord.from_dict(d) for d in raw["partner_roster"])
        }

    # --- Low-level ROM Mailbox Ring Buffer I/O ---

    def _read_u32(self, offset: int) -> int:
        return struct.unpack_from("<I", self._mm, offset)[0]

    def _write_u32(self, offset: int, val: int) -> None:
        struct.pack_into("<I", self._mm, offset, val & 0xFFFFFFFF)

    def _write_u16(self, offset: int, val: int) -> None:
        struct.pack_into("<H", self._mm, offset, val & 0xFFFF)

    def _effective_room_code(self) -> str:
        hdr = MailboxHeader.unpack(self._mm[:SL_MAILBOX_HEADER_SIZE])
        return hdr.room_code or self.room_code

    def _send_packet(self, payload: object, pkt_type: int, flags: int = 0) -> bool:
        self._tx_seq = (self._tx_seq + 1) & 0xFFFF
        frame = pack_packet(payload, pkt_type=pkt_type, seq=self._tx_seq, flags=flags)  # type: ignore[arg-type]

        tx_write = self._read_u32(SL_MB_OFF_TX_WRITE_IDX)
        tx_read = self._read_u32(SL_MB_OFF_TX_READ_IDX)
        if ring_free(tx_write, tx_read, SL_MAILBOX_RING_SIZE) < len(frame):
            return False

        for rel_off, chunk in ring_write_slices(tx_write, frame, SL_MAILBOX_RING_SIZE):
            start = SL_MAILBOX_TX_OFFSET + rel_off
            self._mm[start : start + len(chunk)] = chunk

        tx_write = advance_ring_idx(
            tx_write, len(frame), peer_idx=tx_read, ring_size=SL_MAILBOX_RING_SIZE
        )
        self._write_u32(SL_MB_OFF_TX_WRITE_IDX, tx_write)
        return True

    def _drain_rx_frames(self) -> list[bytes]:
        frames: list[bytes] = []
        session_gen = self._read_u32(SL_MB_OFF_SESSION_GEN)
        if (
            self._read_u32(SL_MB_OFF_BRIDGE_ACK_GEN) != session_gen
            or self._polled_ack_gen != session_gen
        ):
            return frames
        rx_write = self._read_u32(SL_MB_OFF_RX_WRITE_IDX)
        rx_read = self._read_u32(SL_MB_OFF_RX_READ_IDX)
        avail = ring_used(rx_write, rx_read, SL_MAILBOX_RING_SIZE)
        rx_view = memoryview(self._mm)[
            SL_MAILBOX_RX_OFFSET : SL_MAILBOX_RX_OFFSET + SL_MAILBOX_RING_SIZE
        ]

        try:
            while avail >= SL_PKT_HEADER_SIZE:
                hdr_bytes = ring_read_bytes(rx_view, rx_read, SL_PKT_HEADER_SIZE, SL_MAILBOX_RING_SIZE)
                header = SoulLinkPacketHeader.unpack(hdr_bytes)
                frame_len = SL_PKT_HEADER_SIZE + header.payload_len
                if avail < frame_len:
                    break
                frame = ring_read_bytes(rx_view, rx_read, frame_len, SL_MAILBOX_RING_SIZE)
                rx_read = advance_ring_idx(
                    rx_read, frame_len, peer_idx=rx_write, ring_size=SL_MAILBOX_RING_SIZE
                )
                self._write_u32(SL_MB_OFF_RX_READ_IDX, rx_read)
                avail -= frame_len
                frames.append(frame)
        finally:
            rx_view.release()

        return frames

    # --- High-level SoulLink Protocol Actions ---

    def _send_handshake(self) -> bool:
        hs = HandshakePayload(
            proto_version=SL_PROTO_VERSION,
            trainer_name=self.trainer_name_words,
            local_next_event_seq=self.local_next_event_seq,
            trainer_id=self.trainer_id,
            local_revision=self.local_revision,
            partner_last_recv_seq=self.partner_last_recv_seq,
            room_code=self._effective_room_code(),
        )
        sent = self._send_packet(hs, SL_PKT_HANDSHAKE)
        self._handshake_pending = not sent
        if sent:
            self.handshakes_sent += 1
        return sent

    def _send_party_update(self) -> None:
        party_records = [self.local_roster[pid] for pid in self.local_party_pids if pid in self.local_roster]
        payload = PartyUpdatePayload(
            revision=self.local_revision,
            party_count=len(party_records),
            party=party_records,
        )
        self._send_packet(payload, SL_PKT_PARTY_UPDATE)

    def _send_full_snapshot(self) -> None:
        self.full_snapshots_sent += 1
        all_mons = list(self.local_roster.values())
        total = len(all_mons)
        if total == 0:
            snap = FullSnapshotPayload(
                revision=self.local_revision,
                total_mons=0,
                start_index=0,
                count=0,
                flags=SL_SNAPSHOT_FLAG_IS_LAST_CHUNK,
                mons=[],
            )
            self._send_packet(snap, SL_PKT_FULL_SNAPSHOT)
            return

        for start in range(0, total, SL_SNAPSHOT_MAX_COUNT):
            chunk = all_mons[start : start + SL_SNAPSHOT_MAX_COUNT]
            is_last = (start + len(chunk)) >= total
            snap = FullSnapshotPayload(
                revision=self.local_revision,
                total_mons=total,
                start_index=start,
                count=len(chunk),
                flags=SL_SNAPSHOT_FLAG_IS_LAST_CHUNK if is_last else 0,
                mons=chunk,
            )
            self._send_packet(snap, SL_PKT_FULL_SNAPSHOT)

    def _replay_outbox(self, partner_last_recv_seq: int) -> None:
        # Prune already acknowledged events
        self.outbox = [ev for ev in self.outbox if ev.event_seq > partner_last_recv_seq]
        for ev in self.outbox:
            self._send_packet(ev, SL_PKT_MON_EVENT, flags=SL_PKT_FLAG_NEEDS_ACK)

    def _enqueue_and_maybe_send_event(self, event_type: int, mon: SoulLinkMonRecord) -> MonEventPayload:
        self.local_revision += 1
        ev = MonEventPayload(
            event_seq=self.local_next_event_seq,
            event_type=event_type,
            revision=self.local_revision,
            mon=SoulLinkMonRecord(**mon.__dict__),
        )
        self.local_next_event_seq += 1
        self.outbox.append(ev)
        self.save_local()
        if self.relay_connected and self.partner_online:
            self._send_packet(ev, SL_PKT_MON_EVENT, flags=SL_PKT_FLAG_NEEDS_ACK)
        return ev

    # --- Simulated Gameplay Actions ---

    def add_initial_starter(self, mon: SoulLinkMonRecord) -> None:
        self._tick_counter += 1
        mon.last_update_tick = self._tick_counter
        mon.location = SL_LOC_PARTY
        mon.slot_idx = len(self.local_party_pids)
        self.local_roster[mon.personality] = mon
        self.local_party_pids.append(mon.personality)
        self.local_revision += 1
        self.save_local()

    def catch_mon(self, mon: SoulLinkMonRecord) -> MonEventPayload:
        self._tick_counter += 1
        mon.last_update_tick = self._tick_counter
        if len(self.local_party_pids) < 6:
            mon.location = SL_LOC_PARTY
            mon.box_idx = 0
            mon.slot_idx = len(self.local_party_pids)
            self.local_party_pids.append(mon.personality)
        else:
            mon.location = SL_LOC_PC_BOX
            mon.box_idx = 0
            mon.slot_idx = len(self.local_roster) % 30
        self.local_roster[mon.personality] = mon
        ev = self._enqueue_and_maybe_send_event(SL_EVENT_CAUGHT, mon)
        if self.relay_connected and self.partner_online:
            self._send_party_update()
        return ev

    def damage_or_faint_mon(self, pid: int, new_hp: int, dead: bool = False) -> MonEventPayload:
        self._tick_counter += 1
        mon = self.local_roster[pid]
        mon.hp = max(0, new_hp)
        mon.last_update_tick = self._tick_counter
        if dead or mon.hp == 0:
            mon.hp = 0
            mon.flags |= SL_MON_FLAG_IS_DEAD
            mon.location = SL_LOC_FAINTED_DEAD
            ev_type = SL_EVENT_FAINTED
        else:
            ev_type = SL_EVENT_UPDATED
        ev = self._enqueue_and_maybe_send_event(ev_type, mon)
        if self.relay_connected and self.partner_online:
            self._send_party_update()
        return ev

    def box_mon(self, pid: int, box_idx: int = 0, slot_idx: int = 0) -> MonEventPayload:
        self._tick_counter += 1
        mon = self.local_roster[pid]
        mon.location = SL_LOC_PC_BOX
        mon.box_idx = box_idx
        mon.slot_idx = slot_idx
        mon.last_update_tick = self._tick_counter
        if pid in self.local_party_pids:
            self.local_party_pids.remove(pid)
            for idx, remaining_pid in enumerate(self.local_party_pids):
                self.local_roster[remaining_pid].slot_idx = idx
        ev = self._enqueue_and_maybe_send_event(SL_EVENT_BOXED, mon)
        if self.relay_connected and self.partner_online:
            self._send_party_update()
        return ev

    # --- Per-Frame ROM Poll ---

    def _apply_partner_mon(self, mon: SoulLinkMonRecord) -> None:
        if mon.is_empty():
            return
        self.partner_roster[mon.personality] = SoulLinkMonRecord(**mon.__dict__)
        # Also refresh partner party slot if this PID is currently in partner_party
        for idx, pmon in enumerate(self.partner_party):
            if pmon.personality == mon.personality:
                self.partner_party[idx] = SoulLinkMonRecord(**mon.__dict__)
                break

    def tick(self) -> None:
        self._rom_heartbeat = (self._rom_heartbeat + 1) & 0xFFFFFFFF
        self._write_u32(SL_MB_OFF_ROM_HEARTBEAT, self._rom_heartbeat)
        rom_flags = (
            SL_ROM_FLAG_SAVE_LOADED | SL_ROM_FLAG_TRACKING_ACTIVE
            if self.save_loaded
            else 0
        )
        if self.save_loaded and self.save_flush_failed:
            rom_flags |= SL_ROM_FLAG_SAVE_FLUSH_FAILED
        self._write_u32(SL_MB_OFF_ROM_FLAGS, rom_flags)
        self._write_u32(SL_MB_OFF_LOCAL_REVISION, self.local_revision)
        self._write_u32(SL_MB_OFF_PARTNER_REVISION, self.partner_revision)
        self._write_u32(SL_MB_OFF_PARTNER_TRAINER_ID, self.partner_trainer_id)
        self._write_u16(SL_MB_OFF_LOCAL_MON_COUNT, len(self.local_roster))
        self._write_u16(SL_MB_OFF_PARTNER_MON_COUNT, len(self.partner_roster))

        if not self.save_loaded:
            self.relay_connected = False
            self.partner_online = False
            self._last_bridge_flags = 0
            self._handshake_pending = False
            return

        hdr = MailboxHeader.unpack(self._mm[:SL_MAILBOX_HEADER_SIZE])
        bridge_synced = hdr.bridge_ack_gen == hdr.session_gen
        self._polled_ack_gen = hdr.session_gen if bridge_synced else 0
        eff_bridge_flags = hdr.bridge_flags if bridge_synced else 0
        eff_room_code = hdr.room_code if bridge_synced else ""

        # Mirror C ROM SoulLink_FrameUpdate room-change detection:
        # reset partner state, flush RX via SoulLinkTransport_FlushRx(), and
        # emit a fresh HANDSHAKE once bridgeFlags reports RELAY_CONNECTED.
        room_changed = False
        if eff_room_code and eff_room_code != self.room_code:
            room_changed = True
            if self.room_code:
                self.reset_partner_session_state()
                self.flush_rx()
            self.room_code = eff_room_code

        if eff_bridge_flags != self._last_bridge_flags:
            prev_relay = self.relay_connected
            prev_partner = self.partner_online
            self.relay_connected = bool(eff_bridge_flags & SL_BRIDGE_FLAG_RELAY_CONNECTED)
            self.partner_online = bool(eff_bridge_flags & SL_BRIDGE_FLAG_PARTNER_ONLINE)
            self._last_bridge_flags = eff_bridge_flags
            if not self.relay_connected:
                self._handshaked_this_link = False
                self._sent_handshake_to_partner = False
                self._handshake_pending = False
            if not prev_partner and self.partner_online:
                self._handshaked_this_link = True
                self._sent_handshake_to_partner = True
                self._send_handshake()
                if len(self.local_roster) > 0:
                    self._send_full_snapshot()
                    self._send_party_update()
            elif (not prev_relay or room_changed or self._handshake_pending) and self.relay_connected:
                self._handshaked_this_link = True
                self._sent_handshake_to_partner = False
                self._send_handshake()
        elif (room_changed or self._handshake_pending) and self.relay_connected:
            self._handshaked_this_link = True
            self._sent_handshake_to_partner = False
            self._send_handshake()

        for frame in self._drain_rx_frames():
            header, payload = unpack_packet(frame)
            self.received_packets.append((header, payload))
            self._handle_packet(header, payload)

    def _handle_packet(self, header: SoulLinkPacketHeader, payload: object) -> None:
        if isinstance(payload, RelayStatusPayload):
            was_online = self.partner_online
            self.relay_connected = bool(payload.connected_to_relay)
            self.partner_online = bool(payload.partner_online)
            self.peer_count = payload.peer_count

            if not self.relay_connected:
                self._handshaked_this_link = False
                self._sent_handshake_to_partner = False
                return

            if not self.partner_online:
                # Mirror ROM SoulLink_HandleRelayStatus: always send HANDSHAKE
                # on RELAY_STATUS(connected=1, partnerOnline=0) so a ROM paused
                # across a disconnect/reconnect still rejoins the room.
                self._handshaked_this_link = True
                self._sent_handshake_to_partner = False
                self._send_handshake()
            elif not self._handshaked_this_link:
                self._handshaked_this_link = True
                self._sent_handshake_to_partner = True
                self._send_handshake()
                if len(self.local_roster) > 0:
                    self._send_full_snapshot()
                    self._send_party_update()
            elif not was_online:
                # Partner just joined/reconnected (0 -> 1 edge) -> fresh handshake + full sync
                self._sent_handshake_to_partner = True
                self._send_handshake()
                if len(self.local_roster) > 0:
                    self._send_full_snapshot()
                    self._send_party_update()

        elif isinstance(payload, HandshakePayload):
            self.partner_trainer_id = payload.trainer_id
            self.partner_trainer_name = decode_trainer_name(payload.trainer_name)
            self.partner_online = True

            if not self._sent_handshake_to_partner:
                self._sent_handshake_to_partner = True
                self._send_handshake()

            # If partner has not received anything from us yet, send full snapshot + party
            if payload.partner_last_recv_seq == 0 and len(self.local_roster) > 0:
                self._send_full_snapshot()
                self._send_party_update()

            # Replay any queued outbox events newer than partner's last acked seq
            self._replay_outbox(payload.partner_last_recv_seq)
            self.save_local()

        elif isinstance(payload, FullSnapshotPayload):
            if payload.start_index == 0:
                self.partner_roster = {}
            for mon in payload.mons:
                self._apply_partner_mon(mon)
            self.partner_revision = max(self.partner_revision, payload.revision)
            self.save_local()

        elif isinstance(payload, PartyUpdatePayload):
            self.partner_party = [
                SoulLinkMonRecord(**m.__dict__)
                for m in payload.party[: payload.party_count]
                if not m.is_empty()
            ]
            for mon in self.partner_party:
                self._apply_partner_mon(mon)
            self.partner_revision = max(self.partner_revision, payload.revision)
            self.save_local()

        elif isinstance(payload, MonEventPayload):
            if payload.event_seq > self.partner_last_recv_seq:
                self._apply_partner_mon(payload.mon)
                self.partner_last_recv_seq = payload.event_seq
                self.partner_revision = max(self.partner_revision, payload.revision)
                self.save_local()
            # Always ACK so partner can prune outbox even on retransmission
            ack = AckPayload(
                acked_event_seq=payload.event_seq,
                partner_revision=self.partner_revision,
            )
            self._send_packet(ack, SL_PKT_ACK)

        elif isinstance(payload, AckPayload):
            before = len(self.outbox)
            self.outbox = [ev for ev in self.outbox if ev.event_seq > payload.acked_event_seq]
            if len(self.outbox) != before:
                self.save_local()


async def tick_until(
    roms: list[SimulatedRomInstance],
    predicate: Callable[[], bool],
    timeout: float = 5.0,
    step: float = 0.01,
) -> None:
    """Tick simulated ROM instances until `predicate()` becomes True or timeout."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        for rom in roms:
            rom.tick()
        if predicate():
            return
        await asyncio.sleep(step)
    raise AssertionError(f"Condition not met within {timeout:.2f}s")


# ---------------------------------------------------------------------------
# Unit Tests: Binary Protocol & Mailbox Layout
# ---------------------------------------------------------------------------


class TestProtocolAndMailbox(unittest.TestCase):
    """Verifies exact byte sizes, offsets, endianness, and codec roundtrips."""

    def test_packet_header_exact_layout(self) -> None:
        self.assertEqual(SL_PKT_HEADER_SIZE, 8)
        hdr = SoulLinkPacketHeader(
            magic=SL_PKT_MAGIC,
            pkt_type=SL_PKT_MON_EVENT,
            flags=SL_PKT_FLAG_NEEDS_ACK,
            seq=0x1234,
            payload_len=40,
        )
        raw = hdr.pack()
        self.assertEqual(len(raw), 8)
        # Little-endian magic 0x534C => bytes 0x4C, 0x53
        self.assertEqual(raw[0:2], b"\x4c\x53")
        self.assertEqual(raw[2], 4)
        self.assertEqual(raw[3], 1)
        self.assertEqual(struct.unpack_from("<H", raw, 4)[0], 0x1234)
        self.assertEqual(struct.unpack_from("<H", raw, 6)[0], 40)
        self.assertEqual(SoulLinkPacketHeader.unpack(raw), hdr)

    def test_packet_header_validation(self) -> None:
        bad_magic = struct.pack("<HBBHH", 0xBEEF, 1, 0, 1, 0)
        with self.assertRaises(ProtocolError):
            SoulLinkPacketHeader.unpack(bad_magic)

        oversized = struct.pack("<HBBHH", SL_PKT_MAGIC, 1, 0, 1, SL_MAX_PAYLOAD_LEN + 1)
        with self.assertRaises(ProtocolError):
            SoulLinkPacketHeader.unpack(oversized)

        with self.assertRaises(ProtocolError):
            SoulLinkPacketHeader.unpack(b"\x4c\x53\x01")

    def test_mon_record_exact_offsets_and_flags(self) -> None:
        self.assertEqual(SL_MON_RECORD_SIZE, 32)
        flags = (
            (3 & SL_MON_FLAG_FORM_MASK)
            | ((2 << SL_MON_FLAG_GENDER_SHIFT) & SL_MON_FLAG_GENDER_MASK)
            | SL_MON_FLAG_IS_SHINY
            | SL_MON_FLAG_IS_DEAD
        )
        mon = SoulLinkMonRecord(
            personality=0xAABBCCDD,
            ot_id=0x11223344,
            species=155,  # Cyndaquil
            held_item=155,
            met_location=126,
            hp=0,
            max_hp=24,
            flags=flags,
            status=0x00000008,
            level=7,
            location=SL_LOC_FAINTED_DEAD,
            box_idx=2,
            slot_idx=4,
            last_update_tick=0xDEADBEEF,
        )
        raw = mon.pack()
        self.assertEqual(len(raw), 32)
        self.assertEqual(struct.unpack_from("<I", raw, 0x00)[0], 0xAABBCCDD)
        self.assertEqual(struct.unpack_from("<I", raw, 0x04)[0], 0x11223344)
        self.assertEqual(struct.unpack_from("<H", raw, 0x08)[0], 155)
        self.assertEqual(struct.unpack_from("<H", raw, 0x0A)[0], 155)
        self.assertEqual(struct.unpack_from("<H", raw, 0x0C)[0], 126)
        self.assertEqual(struct.unpack_from("<H", raw, 0x0E)[0], 0)
        self.assertEqual(struct.unpack_from("<H", raw, 0x10)[0], 24)
        self.assertEqual(struct.unpack_from("<H", raw, 0x12)[0], flags)
        self.assertEqual(struct.unpack_from("<I", raw, 0x14)[0], 0x00000008)
        self.assertEqual(raw[0x18], 7)
        self.assertEqual(raw[0x19], SL_LOC_FAINTED_DEAD)
        self.assertEqual(raw[0x1A], 2)
        self.assertEqual(raw[0x1B], 4)
        self.assertEqual(struct.unpack_from("<I", raw, 0x1C)[0], 0xDEADBEEF)

        decoded = SoulLinkMonRecord.unpack(raw)
        self.assertEqual(decoded, mon)
        self.assertEqual(decoded.form, 3)
        self.assertEqual(decoded.gender, 2)
        self.assertTrue(decoded.is_shiny)
        self.assertTrue(decoded.is_dead)
        self.assertFalse(decoded.is_egg)

    def test_all_payload_sizes_offsets_and_roundtrips(self) -> None:
        # 1. HANDSHAKE (48 bytes)
        self.assertEqual(SL_HANDSHAKE_SIZE, 48)
        hs = HandshakePayload(
            proto_version=1,
            trainer_name=encode_trainer_name_ascii("GOLD"),
            local_next_event_seq=5,
            trainer_id=0xCAFEBABE,
            local_revision=42,
            partner_last_recv_seq=3,
            pad=0,
            room_code="johto-duo",
        )
        raw_hs = hs.pack()
        self.assertEqual(len(raw_hs), 48)
        self.assertEqual(struct.unpack_from("<H", raw_hs, 0x00)[0], 1)
        self.assertEqual(struct.unpack_from("<H", raw_hs, 0x12)[0], 5)
        self.assertEqual(struct.unpack_from("<I", raw_hs, 0x14)[0], 0xCAFEBABE)
        self.assertEqual(struct.unpack_from("<I", raw_hs, 0x18)[0], 42)
        self.assertEqual(struct.unpack_from("<H", raw_hs, 0x1C)[0], 3)
        self.assertEqual(raw_hs[0x20:0x30], encode_room_code("johto-duo"))
        hdr, dec = unpack_packet(pack_packet(hs, seq=1))
        self.assertEqual(hdr.pkt_type, SL_PKT_HANDSHAKE)
        self.assertEqual(hdr.payload_len, 48)
        self.assertEqual(dec, hs)

        # 2. PARTY_UPDATE (200 bytes)
        self.assertEqual(SL_PARTY_UPDATE_SIZE, 200)
        mon1 = SoulLinkMonRecord(personality=0x1001, species=158, level=5, hp=20, max_hp=20, location=SL_LOC_PARTY)
        pu = PartyUpdatePayload(revision=7, party_count=1, party=[mon1])
        raw_pu = pu.pack()
        self.assertEqual(len(raw_pu), 200)
        self.assertEqual(struct.unpack_from("<I", raw_pu, 0x00)[0], 7)
        self.assertEqual(raw_pu[0x04], 1)
        self.assertEqual(SoulLinkMonRecord.unpack(raw_pu, 0x08), mon1)
        hdr, dec_pu = unpack_packet(pack_packet(pu, seq=2))
        self.assertEqual(hdr.pkt_type, SL_PKT_PARTY_UPDATE)
        self.assertEqual(hdr.payload_len, 200)
        self.assertEqual(dec_pu.party_count, 1)
        self.assertEqual(len(dec_pu.party), 6)
        self.assertEqual(dec_pu.party[0], mon1)

        # 3. FULL_SNAPSHOT (12 + count * 32 bytes)
        self.assertEqual(SL_FULL_SNAPSHOT_HDR_SIZE, 12)
        mons = [SoulLinkMonRecord(personality=0x2000 + i, species=16 + i, level=3 + i) for i in range(12)]
        snap = FullSnapshotPayload(
            revision=99,
            total_mons=12,
            start_index=0,
            count=12,
            flags=SL_SNAPSHOT_FLAG_IS_LAST_CHUNK,
            mons=mons,
        )
        raw_snap = snap.pack()
        self.assertEqual(len(raw_snap), 12 + 12 * 32)
        self.assertEqual(struct.unpack_from("<I", raw_snap, 0x00)[0], 99)
        self.assertEqual(struct.unpack_from("<H", raw_snap, 0x04)[0], 12)
        self.assertEqual(struct.unpack_from("<H", raw_snap, 0x06)[0], 0)
        self.assertEqual(raw_snap[0x08], 12)
        self.assertEqual(raw_snap[0x09], SL_SNAPSHOT_FLAG_IS_LAST_CHUNK)
        hdr, dec_snap = unpack_packet(pack_packet(snap, seq=3))
        self.assertEqual(hdr.pkt_type, SL_PKT_FULL_SNAPSHOT)
        self.assertEqual(dec_snap, snap)

        # 4. MON_EVENT (40 bytes)
        self.assertEqual(SL_MON_EVENT_SIZE, 40)
        ev = MonEventPayload(event_seq=11, event_type=SL_EVENT_CAUGHT, revision=15, mon=mon1)
        raw_ev = ev.pack()
        self.assertEqual(len(raw_ev), 40)
        self.assertEqual(struct.unpack_from("<H", raw_ev, 0x00)[0], 11)
        self.assertEqual(raw_ev[0x02], SL_EVENT_CAUGHT)
        self.assertEqual(struct.unpack_from("<I", raw_ev, 0x04)[0], 15)
        self.assertEqual(SoulLinkMonRecord.unpack(raw_ev, 0x08), mon1)
        hdr, dec_ev = unpack_packet(pack_packet(ev, seq=4, flags=SL_PKT_FLAG_NEEDS_ACK))
        self.assertEqual(hdr.pkt_type, SL_PKT_MON_EVENT)
        self.assertEqual(hdr.flags, SL_PKT_FLAG_NEEDS_ACK)
        self.assertEqual(dec_ev, ev)

        # 5. ACK (8 bytes)
        self.assertEqual(SL_ACK_SIZE, 8)
        ack = AckPayload(acked_event_seq=11, partner_revision=15)
        raw_ack = ack.pack()
        self.assertEqual(len(raw_ack), 8)
        self.assertEqual(struct.unpack_from("<H", raw_ack, 0x00)[0], 11)
        self.assertEqual(struct.unpack_from("<I", raw_ack, 0x04)[0], 15)
        _, dec_ack = unpack_packet(pack_packet(ack, seq=5))
        self.assertEqual(dec_ack, ack)

        # 6. HEARTBEAT (8 bytes)
        self.assertEqual(SL_HEARTBEAT_SIZE, 8)
        hb = HeartbeatPayload(revision=22, local_mon_count=8)
        raw_hb = hb.pack()
        self.assertEqual(len(raw_hb), 8)
        self.assertEqual(struct.unpack_from("<I", raw_hb, 0x00)[0], 22)
        self.assertEqual(struct.unpack_from("<H", raw_hb, 0x04)[0], 8)
        _, dec_hb = unpack_packet(pack_packet(hb, seq=6))
        self.assertEqual(dec_hb, hb)

        # 7. RELAY_STATUS (4 bytes)
        self.assertEqual(SL_RELAY_STATUS_SIZE, 4)
        rs = RelayStatusPayload(connected_to_relay=1, partner_online=1, peer_count=2)
        raw_rs = rs.pack()
        self.assertEqual(len(raw_rs), 4)
        self.assertEqual(raw_rs[0x00], 1)
        self.assertEqual(raw_rs[0x01], 1)
        self.assertEqual(struct.unpack_from("<H", raw_rs, 0x02)[0], 2)
        _, dec_rs = unpack_packet(pack_packet(rs, seq=7))
        self.assertEqual(dec_rs, rs)

    def test_mailbox_exact_offsets_and_signature(self) -> None:
        self.assertEqual(SL_MAILBOX_HEADER_SIZE, 0x0060)
        self.assertEqual(SL_MAILBOX_TX_OFFSET, 0x0060)
        self.assertEqual(SL_MAILBOX_RX_OFFSET, 0x1060)
        self.assertEqual(SL_MAILBOX_TOTAL_SIZE, 0x2060)
        self.assertEqual(SL_MAILBOX_TOTAL_SIZE, 8288)

        mb = MailboxHeader(
            rom_heartbeat=0x01020304,
            bridge_heartbeat=0x05060708,
            bridge_flags=SL_BRIDGE_FLAG_RELAY_CONNECTED | SL_BRIDGE_FLAG_PARTNER_ONLINE,
            rom_flags=SL_ROM_FLAG_SAVE_LOADED | SL_ROM_FLAG_TRACKING_ACTIVE,
            room_code="soullink-42",
            tx_write_idx=120,
            tx_read_idx=40,
            rx_write_idx=200,
            rx_read_idx=80,
            local_revision=17,
            partner_revision=19,
            local_trainer_id=0x11112222,
            partner_trainer_id=0x33334444,
            local_mon_count=6,
            partner_mon_count=5,
            partner_state_ptr=0x021A0000,
            session_gen=0x00000007,
            bridge_ack_gen=2,
            reserved=3,
        )
        raw = mb.pack()
        self.assertEqual(len(raw), 0x0060)
        self.assertEqual(raw[0:8], SL_MAILBOX_SIGNATURE)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_MAGIC0)[0], 0x424D4C53)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_MAGIC1)[0], 0x3130584F)
        self.assertEqual(struct.unpack_from("<H", raw, SL_MB_OFF_VERSION)[0], 1)
        self.assertEqual(struct.unpack_from("<H", raw, SL_MB_OFF_RING_SIZE)[0], 4096)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_ROM_HEARTBEAT)[0], 0x01020304)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_BRIDGE_HEARTBEAT)[0], 0x05060708)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_BRIDGE_FLAGS)[0], 0x03)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_ROM_FLAGS)[0], 0x03)
        self.assertEqual(raw[SL_MB_OFF_ROOM_CODE : SL_MB_OFF_ROOM_CODE + 16], encode_room_code("soullink-42"))
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_TX_WRITE_IDX)[0], 120)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_TX_READ_IDX)[0], 40)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_RX_WRITE_IDX)[0], 200)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_RX_READ_IDX)[0], 80)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_LOCAL_REVISION)[0], 17)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_PARTNER_REVISION)[0], 19)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_LOCAL_TRAINER_ID)[0], 0x11112222)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_PARTNER_TRAINER_ID)[0], 0x33334444)
        self.assertEqual(struct.unpack_from("<H", raw, SL_MB_OFF_LOCAL_MON_COUNT)[0], 6)
        self.assertEqual(struct.unpack_from("<H", raw, SL_MB_OFF_PARTNER_MON_COUNT)[0], 5)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_PARTNER_STATE_PTR)[0], 0x021A0000)
        self.assertEqual(SL_MB_OFF_SESSION_GEN, 0x0054)
        self.assertEqual(SL_MB_OFF_BRIDGE_ACK_GEN, 0x0058)
        self.assertEqual(SL_MB_OFF_RESERVED, 0x005C)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_SESSION_GEN)[0], 7)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_BRIDGE_ACK_GEN)[0], 2)
        self.assertEqual(struct.unpack_from("<I", raw, SL_MB_OFF_RESERVED)[0], 3)

        decoded = MailboxHeader.unpack(raw)
        self.assertEqual(decoded, mb)
        self.assertTrue(decoded.is_valid())

    def test_room_code_max_15_chars_validation(self) -> None:
        """Thread #16: room codes longer than 15 ASCII chars (or non-ASCII) are rejected."""
        self.assertEqual(SL_ROOM_CODE_MAX_CHARS, 15)
        room15 = "a" * 15
        encoded = encode_room_code(room15)
        self.assertEqual(len(encoded), 16)
        self.assertEqual(encoded[:15], b"a" * 15)
        self.assertEqual(encoded[15], 0)
        self.assertEqual(validate_room_code(f"  {room15}  "), room15)

        room16 = "a" * 16
        with self.assertRaises(ProtocolError):
            encode_room_code(room16)
        with self.assertRaises(ValueError):
            validate_room_code(room16)
        with self.assertRaises(ProtocolError):
            HandshakePayload(room_code=room16).pack()
        with self.assertRaises(ProtocolError):
            encode_room_code("sala-é")
        with self.assertRaises(ProtocolError):
            encode_room_code("bad\x00room")

        with tempfile.TemporaryDirectory() as tmpdir:
            mb_path = Path(tmpdir) / "mb.bin"
            with self.assertRaises(ProtocolError):
                SoulLinkBridge(
                    backend=MmapFileBackend(mb_path),
                    relay_host="127.0.0.1",
                    relay_port=43383,
                    room=room16,
                )

        # CLI parse_args must also reject 16-char --room
        with self.assertRaises(SystemExit) as ctx:
            parse_bridge_args(["--room", room16])
        self.assertEqual(ctx.exception.code, 2)
        parsed_ok = parse_bridge_args(["--room", room15])
        self.assertEqual(parsed_ok.room, room15)

    def test_relay_max_room_size_validation(self) -> None:
        """Issue #22: relay_server rejects max_room_size < 2 instead of silently clamping to 2."""
        for invalid in (1, 0, -1, -10):
            with self.assertRaises(ValueError):
                validate_max_room_size(invalid)
            with self.assertRaises(ValueError):
                SoulLinkRelayServer(host="127.0.0.1", port=0, max_room_size=invalid)
            with self.assertRaises(SystemExit) as ctx:
                parse_relay_args(["--max-room-size", str(invalid)])
            self.assertEqual(ctx.exception.code, 2)

        with self.assertRaises(ValueError):
            validate_max_room_size(True)  # type: ignore[arg-type]

        for valid in (2, 3, 4):
            self.assertEqual(validate_max_room_size(valid), valid)
            server = SoulLinkRelayServer(host="127.0.0.1", port=0, max_room_size=valid)
            self.assertEqual(server.max_room_size, valid)
            parsed = parse_relay_args(["--max-room-size", str(valid)])
            self.assertEqual(parsed.max_room_size, valid)

    def test_ring_buffer_wraparound_helpers(self) -> None:
        buf = bytearray(4096)
        payload = bytes(range(200))
        write_idx = 4000
        read_idx = 4000

        slices = ring_write_slices(write_idx, payload, 4096)
        self.assertEqual(len(slices), 2)
        self.assertEqual(slices[0][0], 4000)
        self.assertEqual(len(slices[0][1]), 96)
        self.assertEqual(slices[1][0], 0)
        self.assertEqual(len(slices[1][1]), 104)
        for off, chunk in slices:
            buf[off : off + len(chunk)] = chunk

        write_idx = advance_ring_idx(write_idx, len(payload), peer_idx=read_idx, ring_size=4096)
        self.assertEqual(write_idx, 104)
        self.assertEqual(ring_used(write_idx, read_idx, 4096), 200)
        self.assertEqual(ring_free(write_idx, read_idx, 4096), 4095 - 200)
        self.assertEqual(ring_read_bytes(buf, read_idx, 200, 4096), payload)

        # Also verify monotonic u32 mode
        self.assertEqual(ring_used(4200, 4000, 4096), 200)
        self.assertEqual(advance_ring_idx(4000, 200, peer_idx=4200, ring_size=4096), 4200)

    def test_gen4_trainer_name_decoding(self) -> None:
        # HGSS charmap: A=0x012B, S=0x013D, H=0x0132, EOS=0xFFFF
        words = (0x012B, 0x013D, 0x0132, 0xFFFF, 0, 0, 0, 0)
        self.assertEqual(decode_trainer_name(words), "ASH")

    def test_procmem_backend_self_scan(self) -> None:
        """Verify ProcMemBackend finds an anonymous mmap mailbox in a real Linux process."""
        if not Path("/proc/self/mem").exists():
            self.skipTest("/proc/self/mem not available")
        # Allocate an anonymous writable mapping containing a valid SoulLinkMailbox
        anon = mmap.mmap(-1, SL_MAILBOX_TOTAL_SIZE * 2, access=mmap.ACCESS_WRITE)
        try:
            hdr = MailboxHeader(rom_heartbeat=77, rom_flags=SL_ROM_FLAG_SAVE_LOADED, room_code="scan-test")
            anon[:SL_MAILBOX_HEADER_SIZE] = hdr.pack()
            backend = ProcMemBackend(pid=os.getpid())
            self.addCleanup(backend.detach)
            attached = backend.attach()
            if not attached:
                self.skipTest("ProcMemBackend attach skipped due to OS ptrace restrictions")
            try:
                read_hdr = backend.read_header()
                self.assertTrue(read_hdr.is_valid())
                self.assertEqual(read_hdr.room_code, "scan-test")
                backend.write_u32(SL_MB_OFF_BRIDGE_HEARTBEAT, 999)
                self.assertEqual(struct.unpack_from("<I", anon, SL_MB_OFF_BRIDGE_HEARTBEAT)[0], 999)
            finally:
                backend.detach()
        finally:
            anon.close()

    def test_procmem_backend_tries_subsequent_matching_pids(self) -> None:
        """Issue #21: ProcMemBackend tries all matching PIDs when earlier ones lack a mailbox or cannot be opened."""
        # 1) _find_process_pids() collects all matching PIDs in sorted order, skipping self.
        with tempfile.TemporaryDirectory(prefix="soullink_fake_proc_") as tmpdir:
            fake_proc = Path(tmpdir)
            for pid, comm, cmdline in (
                (400, "melonDS", b"/usr/bin/melonDS\x00game2.nds"),
                (150, "bash", b"/bin/bash\x00"),
                (200, "melonDS", b"/usr/bin/melonDS\x00game1.nds"),
                (os.getpid(), "melonDS", b"melonDS"),
                (350, "desmume-cli", b"desmume-cli\x00rom.nds"),
            ):
                pdir = fake_proc / str(pid)
                pdir.mkdir(exist_ok=True)
                (pdir / "comm").write_text(comm + "\n", encoding="utf-8")
                (pdir / "cmdline").write_bytes(cmdline)

            backend = ProcMemBackend(process_name="melonDS,desmume")
            real_path = Path

            def _fake_path(arg: str | os.PathLike[str]) -> Path:
                if str(arg) == "/proc":
                    return fake_proc
                return real_path(arg)

            with mock.patch("tools.soullink.bridge.Path" if ProcMemBackend.__module__.startswith("tools.") else "bridge.Path", side_effect=_fake_path):
                self.assertEqual(backend._find_process_pids(), [200, 350, 400])

        # 2) First PID has no mailbox, second PID has valid mailbox -> closes first fd and attaches to second.
        backend = ProcMemBackend(process_name="melonDS")
        closed_fds: list[int] = []
        opened_paths: list[str] = []

        def _open_two(path: str, flags: int) -> int:
            opened_paths.append(path)
            return 101 if path == "/proc/200/mem" else 102

        def _scan_two(pid: int, mem_fd: int) -> Optional[int]:
            return None if pid == 200 else 0x7F0000100000

        with (
            mock.patch.object(backend, "_find_process_pids", return_value=[200, 400]),
            mock.patch("os.open", side_effect=_open_two),
            mock.patch("os.close", side_effect=closed_fds.append),
            mock.patch.object(backend, "_scan_for_mailbox", side_effect=_scan_two),
            self.assertNoLogs("soullink.bridge", level="INFO"),
        ):
            self.assertTrue(backend.attach())
            self.assertEqual(opened_paths, ["/proc/200/mem", "/proc/400/mem"])
            self.assertEqual(closed_fds, [101])
            self.assertEqual(backend.pid, 400)
            self.assertEqual(backend.base_addr, 0x7F0000100000)
            self.assertEqual(backend.attach_description, "PID 400 mailbox at 0x00007F0000100000")
            backend.detach()
            self.assertEqual(closed_fds, [101, 102])

        # 3) Earlier PIDs fail with PermissionError / FileNotFoundError; later PID succeeds without error log.
        backend = ProcMemBackend(process_name="melonDS")
        closed_fds.clear()

        def _open_mixed(path: str, flags: int) -> int:
            if path == "/proc/100/mem":
                raise PermissionError("denied")
            if path == "/proc/200/mem":
                raise FileNotFoundError("exited")
            return 103

        with (
            mock.patch.object(backend, "_find_process_pids", return_value=[100, 200, 300]),
            mock.patch("os.open", side_effect=_open_mixed),
            mock.patch("os.close", side_effect=closed_fds.append),
            mock.patch.object(backend, "_scan_for_mailbox", return_value=0x2000),
            self.assertNoLogs("soullink.bridge", level="INFO"),
        ):
            self.assertTrue(backend.attach())
            self.assertEqual(backend.pid, 300)
            backend.detach()
            self.assertEqual(closed_fds, [103])

        # 4) When no candidate succeeds and one raised PermissionError, log ERROR and return False.
        backend = ProcMemBackend(process_name="melonDS")
        closed_fds.clear()

        def _open_all_fail(path: str, flags: int) -> int:
            if path == "/proc/100/mem":
                raise PermissionError("denied")
            return 104

        with (
            mock.patch.object(backend, "_find_process_pids", return_value=[100, 200]),
            mock.patch("os.open", side_effect=_open_all_fail),
            mock.patch("os.close", side_effect=closed_fds.append),
            mock.patch.object(backend, "_scan_for_mailbox", return_value=None),
            self.assertLogs("soullink.bridge", level="ERROR") as logs,
        ):
            self.assertFalse(backend.attach())
            self.assertEqual(closed_fds, [104])
            self.assertTrue(any("/proc/100/mem" in msg for msg in logs.output))


# ---------------------------------------------------------------------------
# End-to-End Tests: Two Simulated ROMs + Two Bridges + Real TCP Relay
# ---------------------------------------------------------------------------


class TestSoulLinkEndToEnd(unittest.IsolatedAsyncioTestCase):
    """End-to-end integration tests over real localhost TCP & mmap mailboxes."""

    async def asyncSetUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="soullink_e2e_")
        self.tmp = Path(self._tmpdir.name)
        self.server = SoulLinkRelayServer(host="127.0.0.1", port=0, max_room_size=2)
        await self.server.start()
        self.port = self.server.bound_port

    async def asyncTearDown(self) -> None:
        await self.server.stop()
        self._tmpdir.cleanup()

    def _make_pair(
        self,
        room: str = "johto-link",
        load_saves: bool = False,
        inspect_lines_a: Optional[list[str]] = None,
        state_file_a: Optional[Path] = None,
    ) -> tuple[SimulatedRomInstance, SimulatedRomInstance, SoulLinkBridge, SoulLinkBridge]:
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "mb_a.bin",
            save_path=self.tmp / "save_a.json",
            trainer_id=0x1000AAAA,
            trainer_name="GOLD",
            room_code=room,
            load_existing_save=load_saves,
        )
        rom_b = SimulatedRomInstance(
            mailbox_path=self.tmp / "mb_b.bin",
            save_path=self.tmp / "save_b.json",
            trainer_id=0x2000BBBB,
            trainer_name="SILVER",
            room_code=room,
            load_existing_save=load_saves,
        )
        bridge_a = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "mb_a.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room=room,
            poll_interval=0.005,
            inspect=inspect_lines_a is not None,
            inspect_callback=inspect_lines_a.append if inspect_lines_a is not None else None,
            state_file=state_file_a,
            reconnect_base=0.05,
            reconnect_max=0.2,
        )
        bridge_b = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "mb_b.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room=room,
            poll_interval=0.005,
            reconnect_base=0.05,
            reconnect_max=0.2,
        )
        return rom_a, rom_b, bridge_a, bridge_b

    async def test_full_lifecycle_catch_faint_offline_replay_persistence_and_isolation(self) -> None:
        """Exercises scenarios 1 through 6 end-to-end across two bridges and one relay."""
        inspect_lines: list[str] = []
        state_file_a = self.tmp / "state_a.json"
        rom_a, rom_b, bridge_a, bridge_b = self._make_pair(
            room="johto-link",
            inspect_lines_a=inspect_lines,
            state_file_a=state_file_a,
        )

        # Give each player their starter before connecting
        cyndaquil_pid = 0xAA000001
        totodile_pid = 0xBB000001
        rom_a.add_initial_starter(
            SoulLinkMonRecord(
                personality=cyndaquil_pid,
                ot_id=rom_a.trainer_id,
                species=155,  # Cyndaquil
                met_location=126,  # New Bark Town
                hp=20,
                max_hp=20,
                level=5,
                location=SL_LOC_PARTY,
            )
        )
        rom_b.add_initial_starter(
            SoulLinkMonRecord(
                personality=totodile_pid,
                ot_id=rom_b.trainer_id,
                species=158,  # Totodile
                met_location=126,
                hp=21,
                max_hp=21,
                level=5,
                location=SL_LOC_PARTY,
            )
        )

        # Third client in an isolated room ("other-room")
        rom_c = SimulatedRomInstance(
            mailbox_path=self.tmp / "mb_c.bin",
            save_path=self.tmp / "save_c.json",
            trainer_id=0x3000CCCC,
            trainer_name="KRIS",
            room_code="other-room",
        )
        bridge_c = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "mb_c.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="other-room",
            poll_interval=0.005,
        )

        try:
            await bridge_a.start()
            await bridge_b.start()
            await bridge_c.start()

            # ------------------------------------------------------------------
            # Scenario 1: Both connect to same room -> RELAY_STATUS(partnerOnline=1)
            # + HANDSHAKE + FULL_SNAPSHOT exchanged; PC C isolated in "other-room"
            # ------------------------------------------------------------------
            await tick_until(
                [rom_a, rom_b, rom_c],
                lambda: (
                    rom_a.partner_online
                    and rom_b.partner_online
                    and rom_a.partner_trainer_id == rom_b.trainer_id
                    and rom_b.partner_trainer_id == rom_a.trainer_id
                    and totodile_pid in rom_a.partner_roster
                    and cyndaquil_pid in rom_b.partner_roster
                    and rom_c.relay_connected
                ),
            )
            self.assertEqual(rom_a.partner_trainer_name, "SILVER")
            self.assertEqual(rom_b.partner_trainer_name, "GOLD")
            self.assertEqual(rom_b.partner_roster[cyndaquil_pid].species, 155)
            self.assertEqual(rom_a.partner_roster[totodile_pid].species, 158)
            self.assertFalse(rom_c.partner_online)
            self.assertEqual(rom_c.partner_roster, {})

            # Verify bridge flags in mailbox header match live status
            hdr_a = MailboxHeader.unpack(rom_a._mm[:SL_MAILBOX_HEADER_SIZE])
            self.assertEqual(
                hdr_a.bridge_flags,
                SL_BRIDGE_FLAG_RELAY_CONNECTED | SL_BRIDGE_FLAG_PARTNER_ONLINE,
            )
            self.assertGreater(hdr_a.bridge_heartbeat, 0)

            # ------------------------------------------------------------------
            # Scenario 2: PC A catches Pidgey on Route 29 -> PC B receives
            # MON_EVENT(CAUGHT) + sends ACK -> PC A clears outbox
            # ------------------------------------------------------------------
            pidgey_pid = 0xAA000002
            rom_a.catch_mon(
                SoulLinkMonRecord(
                    personality=pidgey_pid,
                    ot_id=rom_a.trainer_id,
                    species=16,  # Pidgey
                    met_location=29,  # Route 29
                    hp=16,
                    max_hp=16,
                    level=3,
                )
            )
            self.assertEqual(len(rom_a.outbox), 1)

            await tick_until(
                [rom_a, rom_b, rom_c],
                lambda: pidgey_pid in rom_b.partner_roster and len(rom_a.outbox) == 0,
            )
            partner_pidgey = rom_b.partner_roster[pidgey_pid]
            self.assertEqual(partner_pidgey.species, 16)
            self.assertEqual(partner_pidgey.met_location, 29)
            self.assertEqual(partner_pidgey.level, 3)
            self.assertEqual(partner_pidgey.location, SL_LOC_PARTY)

            # ------------------------------------------------------------------
            # Scenario 3: PC A's starter takes damage and faints (hp=0, IS_DEAD)
            # -> PC B immediately updates partner party HP and marks PID dead
            # ------------------------------------------------------------------
            rom_a.damage_or_faint_mon(cyndaquil_pid, new_hp=0, dead=True)

            await tick_until(
                [rom_a, rom_b, rom_c],
                lambda: (
                    rom_b.partner_roster[cyndaquil_pid].is_dead
                    and rom_b.partner_roster[cyndaquil_pid].hp == 0
                    and len(rom_a.outbox) == 0
                ),
            )
            dead_starter = rom_b.partner_roster[cyndaquil_pid]
            self.assertTrue(dead_starter.is_dead)
            self.assertEqual(dead_starter.hp, 0)
            self.assertEqual(dead_starter.location, SL_LOC_FAINTED_DEAD)
            # Party entry also updated to hp=0 & IS_DEAD
            party_matches = [m for m in rom_b.partner_party if m.personality == cyndaquil_pid]
            self.assertEqual(len(party_matches), 1)
            self.assertEqual(party_matches[0].hp, 0)
            self.assertTrue(party_matches[0].is_dead)

            # ------------------------------------------------------------------
            # Scenario 4: PC B disconnects; PC A catches Sentret and boxes Pidgey
            # while PC B is offline -> PC B reconnects -> PC A replays queued
            # outbox events -> PC B converges & PC A outbox empties
            # ------------------------------------------------------------------
            await bridge_b.stop()
            await tick_until([rom_a, rom_b], lambda: not rom_a.partner_online)

            sentret_pid = 0xAA000003
            rom_a.catch_mon(
                SoulLinkMonRecord(
                    personality=sentret_pid,
                    ot_id=rom_a.trainer_id,
                    species=161,  # Sentret
                    met_location=30,  # Route 30
                    hp=18,
                    max_hp=18,
                    level=4,
                )
            )
            rom_a.box_mon(pidgey_pid, box_idx=1, slot_idx=7)

            # Both events must remain queued in PC A's outbox while PC B is offline
            self.assertEqual(len(rom_a.outbox), 2)
            self.assertEqual([ev.event_type for ev in rom_a.outbox], [SL_EVENT_CAUGHT, SL_EVENT_BOXED])
            self.assertNotIn(sentret_pid, rom_b.partner_roster)

            # Reconnect PC B using a new bridge over the same mailbox
            bridge_b = SoulLinkBridge(
                backend=MmapFileBackend(self.tmp / "mb_b.bin"),
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="johto-link",
                poll_interval=0.005,
            )
            await bridge_b.start()

            await tick_until(
                [rom_a, rom_b, rom_c],
                lambda: (
                    rom_a.partner_online
                    and rom_b.partner_online
                    and sentret_pid in rom_b.partner_roster
                    and rom_b.partner_roster[pidgey_pid].location == SL_LOC_PC_BOX
                    and len(rom_a.outbox) == 0
                ),
            )
            self.assertEqual(rom_b.partner_roster[sentret_pid].species, 161)
            self.assertEqual(rom_b.partner_roster[sentret_pid].met_location, 30)
            self.assertEqual(rom_b.partner_roster[pidgey_pid].box_idx, 1)
            self.assertEqual(rom_b.partner_roster[pidgey_pid].slot_idx, 7)

            # ------------------------------------------------------------------
            # Scenario 6: Verify room isolation — PC C saw zero packets from A/B
            # ------------------------------------------------------------------
            non_status_c = [
                (h, p) for (h, p) in rom_c.received_packets if h.pkt_type != SL_PKT_RELAY_STATUS
            ]
            self.assertEqual(non_status_c, [])
            self.assertEqual(rom_c.partner_roster, {})

            # Verify --inspect output and --state-file JSON mirror on Bridge A
            self.assertTrue(any("MON_EVENT" in line and "CAUGHT" in line for line in inspect_lines))
            self.assertTrue(any("FAINTED" in line and "DEAD" in line for line in inspect_lines))
            self.assertTrue(state_file_a.exists())
            saved_mirror = json.loads(state_file_a.read_text(encoding="utf-8"))
            self.assertEqual(saved_mirror["room"], "johto-link")
            self.assertTrue(saved_mirror["partner_online"])
            self.assertIn(f"0x{sentret_pid:08X}:0x{rom_a.trainer_id:08X}", saved_mirror["local"]["roster"])
            self.assertIn(f"0x{totodile_pid:08X}:0x{rom_b.trainer_id:08X}", saved_mirror["partner"]["roster"])

        finally:
            await bridge_a.stop()
            await bridge_b.stop()
            await bridge_c.stop()
            rom_a.close()
            rom_b.close()
            rom_c.close()

        # ------------------------------------------------------------------
        # Scenario 5: Reload both simulated instances from persisted .sav
        # files -> partner awareness is preserved EVEN BEFORE reconnecting!
        # ------------------------------------------------------------------
        reloaded_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "mb_a_reloaded.bin",
            save_path=self.tmp / "save_a.json",
            trainer_id=0,
            trainer_name="",
            load_existing_save=True,
        )
        reloaded_b = SimulatedRomInstance(
            mailbox_path=self.tmp / "mb_b_reloaded.bin",
            save_path=self.tmp / "save_b.json",
            trainer_id=0,
            trainer_name="",
            load_existing_save=True,
        )
        try:
            self.assertFalse(reloaded_a.relay_connected)
            self.assertFalse(reloaded_b.relay_connected)
            self.assertEqual(reloaded_a.partner_trainer_name, "SILVER")
            self.assertEqual(reloaded_b.partner_trainer_name, "GOLD")
            self.assertIn(totodile_pid, reloaded_a.partner_roster)
            self.assertIn(cyndaquil_pid, reloaded_b.partner_roster)
            self.assertTrue(reloaded_b.partner_roster[cyndaquil_pid].is_dead)
            self.assertIn(sentret_pid, reloaded_b.partner_roster)
            self.assertEqual(reloaded_b.partner_roster[pidgey_pid].location, SL_LOC_PC_BOX)
            self.assertEqual(len(reloaded_a.outbox), 0)
        finally:
            reloaded_a.close()
            reloaded_b.close()

    async def test_ring_buffer_wraparound_under_burst_traffic(self) -> None:
        """Send > 6 KB of MON_EVENT + PARTY_UPDATE frames to wrap 4096-byte rings."""
        rom_a, rom_b, bridge_a, bridge_b = self._make_pair(room="wrap-room")
        try:
            await bridge_a.start()
            await bridge_b.start()
            await tick_until(
                [rom_a, rom_b],
                lambda: rom_a.partner_online and rom_b.partner_online,
            )

            # 30 catches × (48B MON_EVENT + 208B PARTY_UPDATE) ≈ 7.6 KB > 4096B ring!
            expected_pids: list[int] = []
            for i in range(30):
                pid = 0x55000000 + i
                expected_pids.append(pid)
                rom_a.catch_mon(
                    SoulLinkMonRecord(
                        personality=pid,
                        ot_id=rom_a.trainer_id,
                        species=10 + i,
                        met_location=29 + (i % 5),
                        hp=15 + i,
                        max_hp=15 + i,
                        level=2 + (i % 10),
                    )
                )
                # Tick periodically so ring drains continuously across wrap boundaries
                for _ in range(3):
                    rom_a.tick()
                    rom_b.tick()
                    await asyncio.sleep(0.005)

            await tick_until(
                [rom_a, rom_b],
                lambda: len(rom_b.partner_roster) == 30 and len(rom_a.outbox) == 0,
                timeout=8.0,
            )
            for pid in expected_pids:
                self.assertIn(pid, rom_b.partner_roster)
        finally:
            await bridge_a.stop()
            await bridge_b.stop()
            rom_a.close()
            rom_b.close()

    async def test_relay_replaces_stale_trainer_and_enforces_max_room_size(self) -> None:
        """Same trainerId reconnect replaces stale socket; 3rd unique peer is rejected."""
        async def open_raw_client(trainer_id: int, room: str):
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            hs = HandshakePayload(trainer_id=trainer_id, room_code=room)
            writer.write(pack_packet(hs, seq=1))
            await writer.drain()
            return reader, writer

        r1, w1 = await open_raw_client(0x00000001, "cap-room")
        r2, w2 = await open_raw_client(0x00000002, "cap-room")
        try:
            await asyncio.sleep(0.05)
            self.assertEqual(self.server.rooms_snapshot.get("cap-room"), 2)

            # 3rd unique trainerId must be rejected when max_room_size=2
            r3, w3 = await open_raw_client(0x00000003, "cap-room")
            try:
                raw = await asyncio.wait_for(r3.readexactly(SL_PKT_HEADER_SIZE + SL_RELAY_STATUS_SIZE), timeout=1.0)
                _, status = unpack_packet(raw)
                self.assertIsInstance(status, RelayStatusPayload)
                self.assertEqual(status.connected_to_relay, 0)
            finally:
                w3.close()
                await w3.wait_closed()

            # Reconnecting with trainerId 0x00000001 cleanly replaces stale w1
            r1_new, w1_new = await open_raw_client(0x00000001, "cap-room")
            try:
                await asyncio.sleep(0.05)
                self.assertEqual(self.server.rooms_snapshot.get("cap-room"), 2)
                raw = await asyncio.wait_for(
                    r1_new.readexactly(SL_PKT_HEADER_SIZE + SL_RELAY_STATUS_SIZE),
                    timeout=1.0,
                )
                _, status = unpack_packet(raw)
                self.assertIsInstance(status, RelayStatusPayload)
                self.assertEqual(status.connected_to_relay, 1)
                self.assertEqual(status.partner_online, 1)
                self.assertEqual(status.peer_count, 2)
            finally:
                w1_new.close()
                await w1_new.wait_closed()
        finally:
            for w in (w1, w2):
                w.close()
                try:
                    await w.wait_closed()
                except Exception:
                    pass

    async def test_relay_rooms_allowlist_rejects_unlisted_and_empty_rooms(self) -> None:
        async with SoulLinkRelayServer(
            host="127.0.0.1", port=0, rooms=frozenset({"secret-room"})
        ) as relay:
            for room, accepted in (("secret-room", 1), ("other-room", 0), ("", 0)):
                with self.subTest(room=room):
                    reader, writer = await asyncio.open_connection("127.0.0.1", relay.bound_port)
                    try:
                        writer.write(pack_packet(HandshakePayload(trainer_id=1, room_code=room), seq=1))
                        raw = await asyncio.wait_for(
                            reader.readexactly(SL_PKT_HEADER_SIZE + SL_RELAY_STATUS_SIZE), timeout=1.0
                        )
                        _, status = unpack_packet(raw)
                        self.assertEqual(status.connected_to_relay, accepted)
                        self.assertEqual(status.peer_count, accepted)
                        if not accepted:
                            self.assertEqual(await asyncio.wait_for(reader.read(), timeout=1.0), b"")
                    finally:
                        writer.close()

    async def test_relay_logs_never_contain_the_room_code(self) -> None:
        with self.assertLogs("soullink.relay", "DEBUG") as logs:
            async with SoulLinkRelayServer(host="127.0.0.1", port=0) as relay:
                writers = []
                # Join, second player, room full, stale replacement; closing covers leaving.
                for trainer_id in (1, 2, 3, 1):
                    reader, writer = await asyncio.open_connection("127.0.0.1", relay.bound_port)
                    writers.append(writer)
                    writer.write(
                        pack_packet(HandshakePayload(trainer_id=trainer_id, room_code="secret-room"), seq=1)
                    )
                    await asyncio.wait_for(reader.readexactly(SL_PKT_HEADER_SIZE), timeout=1.0)
                for writer in writers:
                    writer.close()
                await tick_until([], lambda: not relay.rooms_snapshot)
        output = "\n".join(logs.output)
        for event in ("joined", "Room is full", "Replacing stale", "left"):
            self.assertIn(event, output)
        self.assertNotIn("secret-room", output)

    async def test_relay_connection_cap_drops_waiting_clients_but_never_players(self) -> None:
        async def connect(trainer_id: int = 0):
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            self.addCleanup(writer.close)
            if trainer_id:
                writer.write(pack_packet(HandshakePayload(trainer_id=trainer_id, room_code="cap"), seq=1))
                await asyncio.wait_for(reader.readexactly(SL_PKT_HEADER_SIZE), timeout=1.0)
            return reader, writer

        async def assert_dropped(reader: asyncio.StreamReader) -> None:
            try:
                self.assertEqual(await asyncio.wait_for(reader.read(), timeout=1.0), b"")
            except ConnectionError:
                pass

        with mock.patch.object(sys.modules[SoulLinkRelayServer.__module__], "MAX_CONNECTIONS", 2):
            await connect(1)
            waiting_reader, _ = await connect()
            await connect(2)
            await assert_dropped(waiting_reader)
            self.assertEqual(self.server.rooms_snapshot, {"cap": 2})

            refused_reader, _ = await connect()
            await assert_dropped(refused_reader)
            self.assertEqual(self.server.rooms_snapshot, {"cap": 2})

    async def test_dead_peer_detection_enabled_on_both_ends(self) -> None:
        rom_a, rom_b, bridge_a, _ = self._make_pair()
        try:
            await bridge_a.start()
            for _ in range(200):
                if bridge_a._writer is not None and self.server._clients:
                    break
                await asyncio.sleep(0.01)
            relay_client = next(iter(self.server._clients))
            for writer in (bridge_a._writer, relay_client.writer):
                sock = writer.get_extra_info("socket")
                self.assertNotEqual(sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE), 0)
                self.assertEqual(sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT), 3)
        finally:
            await bridge_a.stop()
            rom_a.close()
            rom_b.close()

    @unittest.skipUnless(shutil.which("openssl"), "needs the openssl CLI to create a certificate")
    async def test_bridges_sync_over_tls_and_untrusted_certificate_is_refused(self) -> None:
        cert, key = self.tmp / "cert.pem", self.tmp / "key.pem"
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                "-subj", "/CN=soullink-test", "-addext", "subjectAltName=IP:127.0.0.1",
                "-keyout", str(key), "-out", str(cert),
            ],
            check=True,
            capture_output=True,
        )
        server_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        server_context.load_cert_chain(cert, key)
        async with SoulLinkRelayServer(host="127.0.0.1", port=0, ssl_context=server_context) as relay:
            rom_a, rom_b, bridge_a, bridge_b = self._make_pair(room="tls-room")
            bridge_a.relay_port = bridge_b.relay_port = relay.bound_port
            bridge_a.ssl_context = ssl.create_default_context(cafile=str(cert))
            bridge_b.ssl_context = ssl.create_default_context()  # does not trust the certificate
            try:
                await bridge_a.start()
                await bridge_b.start()
                await tick_until([rom_a, rom_b], lambda: rom_a.relay_connected and relay.rooms_snapshot)
                await asyncio.sleep(0.3)
                self.assertFalse(bridge_b.relay_connected)
                self.assertEqual(relay.rooms_snapshot.get("tls-room"), 1)

                # Sockets that never start the TLS handshake count towards the cap.
                await bridge_b.stop()
                with mock.patch.object(sys.modules[SoulLinkRelayServer.__module__], "MAX_CONNECTIONS", 3):
                    silent = [
                        await asyncio.open_connection("127.0.0.1", relay.bound_port) for _ in range(6)
                    ]
                    await tick_until(
                        [rom_a, rom_b],
                        lambda: len([c for c in relay._clients if not c.closed]) == 3,
                    )
                    self.assertEqual(relay.rooms_snapshot.get("tls-room"), 1)
                    for _, writer in silent:
                        writer.close()
                await bridge_b.start()

                bridge_b.ssl_context = bridge_a.ssl_context
                await tick_until(
                    [rom_a, rom_b],
                    lambda: rom_a.partner_trainer_id == rom_b.trainer_id
                    and rom_b.partner_trainer_id == rom_a.trainer_id,
                )
            finally:
                await bridge_a.stop()
                await bridge_b.stop()
                rom_a.close()
                rom_b.close()

    async def test_refused_bridge_logs_reason_and_backs_off(self) -> None:
        async with SoulLinkRelayServer(
            host="127.0.0.1", port=0, rooms=frozenset({"secret-room"})
        ) as relay:
            rom_a, rom_b, bridge_a, _ = self._make_pair(room="wrong-room")
            bridge_a.relay_port = relay.bound_port
            bridge_a.reconnect_max = 10.0
            try:
                with self.assertLogs("soullink.bridge", "INFO") as logs:
                    await bridge_a.start()
                    # The delay doubles only if a refusal does not reset it.
                    await tick_until(
                        [rom_a],
                        lambda: any("Reconnecting to relay in 0.40s" in line for line in logs.output),
                    )
                self.assertTrue(any("room code is not allowed" in line for line in logs.output))
            finally:
                await bridge_a.stop()
                rom_a.close()
                rom_b.close()

    async def test_unwritable_state_file_does_not_drop_frames_or_break_loops(self) -> None:
        """Thread #10: --state-file I/O errors never drop frames or terminate bridge loops."""
        # Create a regular file where the state-file's parent directory would be -> mkdir raises OSError
        blocker = self.tmp / "not_a_dir"
        blocker.write_text("blocker", encoding="utf-8")
        state_file = blocker / "mirror.json"

        rom_a, rom_b, bridge_a, bridge_b = self._make_pair(
            room="state-io",
            state_file_a=state_file,
        )
        try:
            await bridge_a.start()
            await bridge_b.start()
            await tick_until(
                [rom_a, rom_b],
                lambda: rom_a.partner_online and rom_b.partner_online,
            )

            # Catch while state_file is unwritable -> frame still delivered and ACKed
            pid1 = 0x71000001
            rom_a.catch_mon(
                SoulLinkMonRecord(
                    personality=pid1,
                    ot_id=rom_a.trainer_id,
                    species=16,
                    met_location=29,
                    hp=16,
                    max_hp=16,
                    level=3,
                )
            )
            await tick_until(
                [rom_a, rom_b],
                lambda: pid1 in rom_b.partner_roster and len(rom_a.outbox) == 0,
            )
            # Both bridge tasks must still be running and attached
            self.assertTrue(bridge_a.backend.is_attached)
            self.assertTrue(all(not t.done() for t in bridge_a._tasks))

            # Now make the path writable; subsequent writes must succeed normally
            blocker.unlink()
            pid2 = 0x71000002
            rom_a.catch_mon(
                SoulLinkMonRecord(
                    personality=pid2,
                    ot_id=rom_a.trainer_id,
                    species=161,
                    met_location=30,
                    hp=18,
                    max_hp=18,
                    level=4,
                )
            )
            await tick_until(
                [rom_a, rom_b],
                lambda: pid2 in rom_b.partner_roster and state_file.exists(),
            )
            saved = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertIn(f"0x{pid2:08X}:0x{rom_a.trainer_id:08X}", saved["local"]["roster"])
        finally:
            await bridge_a.stop()
            await bridge_b.stop()
            rom_a.close()
            rom_b.close()

    async def test_rx_pending_backpressure_without_eviction_and_stall_resync(self) -> None:
        """Thread #11: _rx_pending applies backpressure without silent eviction; prolonged stall triggers clean resync."""
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "bp_mb_a.bin",
            save_path=self.tmp / "bp_save_a.json",
            trainer_id=0x11110001,
            trainer_name="GOLD",
            room_code="bp-room",
        )
        rom_b = SimulatedRomInstance(
            mailbox_path=self.tmp / "bp_mb_b.bin",
            save_path=self.tmp / "bp_save_b.json",
            trainer_id=0x22220002,
            trainer_name="SILVER",
            room_code="bp-room",
        )
        bridge_a = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "bp_mb_a.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="bp-room",
            poll_interval=0.005,
        )
        # Small max_rx_pending so we deterministically exercise backpressure
        bridge_b = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "bp_mb_b.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="bp-room",
            poll_interval=0.005,
            max_rx_pending=3,
            rx_stall_timeout=5.0,
        )
        try:
            await bridge_a.start()
            await bridge_b.start()
            await tick_until(
                [rom_a, rom_b],
                lambda: rom_a.partner_online and rom_b.partner_online,
            )

            # Part A: Pause ROM B while ROM A sends > 4096B + > max_rx_pending frames
            # Each catch emits MON_EVENT (48B) + PARTY_UPDATE (208B) = 256B.
            # 22 catches = 5632B > 4096B rxBuf + 3 pending frames!
            pids: list[int] = []
            for i in range(22):
                pid = 0x66000000 + i
                pids.append(pid)
                rom_a.catch_mon(
                    SoulLinkMonRecord(
                        personality=pid,
                        ot_id=rom_a.trainer_id,
                        species=10 + i,
                        met_location=29,
                        hp=20,
                        max_hp=20,
                        level=5,
                    )
                )
                # Tick ONLY ROM A (keep ROM B paused so rxBuf + _rx_pending fill up)
                rom_a.tick()
                await asyncio.sleep(0.01)

            # Wait briefly for bridge_b's _rx_pending to saturate at max_rx_pending (3)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 2.0
            while len(bridge_b._rx_pending) < 3 and loop.time() < deadline:
                rom_a.tick()
                await asyncio.sleep(0.01)
            self.assertEqual(len(bridge_b._rx_pending), 3)
            self.assertIsNone(bridge_b._rx_pending.maxlen)

            # Unpause ROM B -> ALL 22 mons must arrive intact with zero silent eviction!
            await tick_until(
                [rom_a, rom_b],
                lambda: all(pid in rom_b.partner_roster for pid in pids) and len(rom_a.outbox) == 0,
                timeout=6.0,
            )

            # Part B: Prolonged stall beyond rx_stall_timeout disconnects and triggers clean resync
            bridge_b.rx_stall_timeout = 0.15
            bridge_b.reconnect_base = 0.05
            snapshots_before = rom_a.full_snapshots_sent

            extra_pids: list[int] = []
            for i in range(22, 44):
                pid = 0x66000000 + i
                extra_pids.append(pid)
                rom_a.catch_mon(
                    SoulLinkMonRecord(
                        personality=pid,
                        ot_id=rom_a.trainer_id,
                        species=10 + i,
                        met_location=30,
                        hp=20,
                        max_hp=20,
                        level=6,
                    )
                )
                rom_a.tick()
                await asyncio.sleep(0.015)

            # Wait until stall timeout disconnects bridge_b (partner_online drops on rom_a)
            await tick_until(
                [rom_a],
                lambda: not rom_a.partner_online,
                timeout=3.0,
            )

            # Unpause ROM B -> bridge_b reconnects and receives clean FULL_SNAPSHOT resync
            await tick_until(
                [rom_a, rom_b],
                lambda: (
                    rom_a.partner_online
                    and rom_b.partner_online
                    and rom_a.full_snapshots_sent > snapshots_before
                    and all(pid in rom_b.partner_roster for pid in extra_pids)
                ),
                timeout=6.0,
            )
        finally:
            await bridge_a.stop()
            await bridge_b.stop()
            rom_a.close()
            rom_b.close()

    async def test_stalled_tcp_send_timeout_aborts_and_retries_tx(self) -> None:
        """Thread #12: stalled writer.drain() times out, aborts transport, leaves TX unread, and bounds wait_closed()."""
        class _FakeTransport:
            def __init__(self) -> None:
                self.aborted = False

            def abort(self) -> None:
                self.aborted = True

        class _StalledWriter:
            def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
                self.transport = _FakeTransport()
                self.closed = False
                self.written = bytearray()
                self._hang_drain: asyncio.Future[None] = loop.create_future()
                self._hang_close: asyncio.Future[None] = loop.create_future()

            def get_extra_info(self, name: str, default=None):
                return default

            def is_closing(self) -> bool:
                return self.closed

            def write(self, data: bytes) -> None:
                self.written.extend(data)

            async def drain(self) -> None:
                await self._hang_drain

            def close(self) -> None:
                self.closed = True

            async def wait_closed(self) -> None:
                await self._hang_close

        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "stall_tx_a.bin",
            save_path=self.tmp / "stall_tx_save_a.json",
            trainer_id=0x33330001,
            trainer_name="GOLD",
            room_code="stall-tx",
        )
        backend_a = MmapFileBackend(self.tmp / "stall_tx_a.bin")
        self.addCleanup(backend_a.detach)
        bridge_a = SoulLinkBridge(
            backend=backend_a,
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="stall-tx",
            poll_interval=0.005,
            send_timeout=0.12,
            close_timeout=0.12,
        )
        try:
            self.assertTrue(backend_a.attach())
            bridge_a._on_attach()

            loop = asyncio.get_running_loop()
            stalled_writer = _StalledWriter(loop)
            bridge_a._writer = stalled_writer  # type: ignore[assignment]
            bridge_a._relay_connected = True

            # Queue a TX packet in ROM A's txBuf
            rom_a._send_handshake()
            tx_write_before = backend_a.read_u32(SL_MB_OFF_TX_WRITE_IDX)
            tx_read_before = backend_a.read_u32(SL_MB_OFF_TX_READ_IDX)
            self.assertGreater(tx_write_before, 0)
            self.assertEqual(tx_read_before, 0)

            t0 = loop.time()
            forwarded = await bridge_a._drain_tx_from_mailbox()
            elapsed = loop.time() - t0

            self.assertEqual(forwarded, 0)
            self.assertLess(elapsed, 0.8)
            self.assertFalse(bridge_a.relay_connected)
            self.assertTrue(stalled_writer.closed)
            self.assertTrue(stalled_writer.transport.aborted)
            # Crucial: txReadIdx was NOT advanced, so the frame stays queued for retry!
            self.assertEqual(backend_a.read_u32(SL_MB_OFF_TX_READ_IDX), 0)

            # Now connect to the real relay and verify the unread TX frame is retried & delivered
            await bridge_a.start()
            await tick_until(
                [rom_a],
                lambda: (
                    bridge_a.relay_connected
                    and backend_a.read_u32(SL_MB_OFF_TX_READ_IDX) >= tx_write_before
                    and self.server.rooms_snapshot.get("stall-tx") == 1
                ),
                timeout=3.0,
            )
            await bridge_a.stop()

            # Also verify _relay_loop's finally cleanup bounds writer.wait_closed()
            # with close_timeout and aborts a stalled transport promptly.
            stalled_close_writer = _StalledWriter(loop)
            eof_reader = asyncio.StreamReader()
            eof_reader.feed_eof()

            async def _fake_open_connection(_host: str, _port: int, **_kwargs):
                bridge_a._stop_event.set()
                return eof_reader, stalled_close_writer

            bridge_a._stop_event.clear()
            with mock.patch("asyncio.open_connection", side_effect=_fake_open_connection):
                t0 = loop.time()
                await bridge_a._relay_loop()
                elapsed = loop.time() - t0
            self.assertLess(elapsed, 0.8)
            self.assertTrue(stalled_close_writer.closed)
            self.assertTrue(stalled_close_writer.transport.aborted)
            self.assertFalse(bridge_a.relay_connected)
        finally:
            await bridge_a.stop()
            rom_a.close()

    async def test_on_attach_oserror_recovers_and_keeps_mailbox_loop_alive(self) -> None:
        """Thread #13: OSError during _on_attach() detaches cleanly and keeps _mailbox_loop scanning."""
        class _FlakyOnAttachBackend(MmapFileBackend):
            def __init__(self, path: Path) -> None:
                super().__init__(path)
                self.attach_attempts = 0
                self.detach_calls = 0
                self._fail_next_room_write = True

            def attach(self) -> bool:
                self.attach_attempts += 1
                return super().attach()

            def detach(self) -> None:
                self.detach_calls += 1
                super().detach()

            def write_room_code(self, room: str) -> None:
                if self._fail_next_room_write:
                    self._fail_next_room_write = False
                    raise OSError("Simulated emulator exit immediately after attach")
                super().write_room_code(room)

        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "flaky_mb_a.bin",
            save_path=self.tmp / "flaky_save_a.json",
            trainer_id=0x44440001,
            trainer_name="GOLD",
            room_code="flaky-room",
        )
        backend = _FlakyOnAttachBackend(self.tmp / "flaky_mb_a.bin")
        bridge_a = SoulLinkBridge(
            backend=backend,
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="flaky-room",
            poll_interval=0.01,
        )
        try:
            await bridge_a.start()
            await tick_until(
                [rom_a],
                lambda: (
                    backend.attach_attempts >= 2
                    and backend.detach_calls >= 1
                    and backend.is_attached
                    and rom_a.relay_connected
                    and self.server.rooms_snapshot.get("flaky-room") == 1
                ),
                timeout=3.0,
            )
            self.assertTrue(all(not t.done() for t in bridge_a._tasks))
        finally:
            await bridge_a.stop()
            rom_a.close()

    async def test_on_attach_failure_logs_attached_only_after_init_succeeds(self) -> None:
        """Issue #21: 'Attached to PID ...' is logged only after _on_attach() succeeds."""
        class _FlakyProcLikeBackend(MmapFileBackend):
            def __init__(self, path: Path) -> None:
                super().__init__(path)
                self.attach_attempts = 0
                self._fail_first_room_write = True

            @property
            def attach_description(self) -> str:
                return "PID 4242 mailbox at 0x0000123400000000"

            def attach(self) -> bool:
                self.attach_attempts += 1
                return super().attach()

            def write_room_code(self, room: str) -> None:
                if self._fail_first_room_write:
                    self._fail_first_room_write = False
                    raise OSError("Simulated emulator exit during _on_attach")
                super().write_room_code(room)

        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "attach_log_mb.bin",
            save_path=self.tmp / "attach_log_save.json",
            trainer_id=0x44440002,
            trainer_name="GOLD",
            room_code="log-room",
        )
        backend = _FlakyProcLikeBackend(self.tmp / "attach_log_mb.bin")
        bridge_a = SoulLinkBridge(
            backend=backend,
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="log-room",
            poll_interval=0.01,
        )
        try:
            with self.assertLogs("soullink.bridge", level="INFO") as logs:
                await bridge_a.start()
                await tick_until(
                    [rom_a],
                    lambda: (
                        backend.attach_attempts >= 2
                        and backend.is_attached
                        and rom_a.relay_connected
                        and self.server.rooms_snapshot.get("log-room") == 1
                    ),
                    timeout=3.0,
                )
            attach_msgs = [
                idx for idx, msg in enumerate(logs.output)
                if "Attached to PID 4242 mailbox at 0x0000123400000000" in msg
            ]
            fail_msgs = [
                idx for idx, msg in enumerate(logs.output)
                if "Post-attach initialization failed" in msg
            ]
            self.assertEqual(len(fail_msgs), 1)
            self.assertEqual(len(attach_msgs), 1)
            self.assertGreater(attach_msgs[0], fail_msgs[0])
        finally:
            await bridge_a.stop()
            rom_a.close()

    async def test_rom_save_flush_failure_flag_is_logged_once_and_clears(self) -> None:
        """Issue #9: SL_ROM_FLAG_SAVE_FLUSH_FAILED makes the bridge warn once, and log again when it clears."""
        self.assertEqual(SL_ROM_FLAG_SAVE_FLUSH_FAILED, 0x04)
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "flush_fail_mb.bin",
            save_path=self.tmp / "flush_fail_save.json",
            trainer_id=0x44440003,
            trainer_name="GOLD",
            room_code="flush-room",
        )
        bridge_a = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "flush_fail_mb.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="flush-room",
            poll_interval=0.01,
        )
        warning_text = "could not write the SoulLink checkpoint (ExtraSaveChunk #6)"
        recovered_text = "no longer reports a SoulLink checkpoint (ExtraSaveChunk #6) write failure"
        try:
            with self.assertLogs("soullink.bridge", level="INFO") as logs:
                await bridge_a.start()
                await tick_until([rom_a], lambda: rom_a.relay_connected, timeout=3.0)
                self.assertFalse(any(warning_text in msg for msg in logs.output))

                rom_a.save_flush_failed = True
                await tick_until(
                    [rom_a], lambda: bridge_a._rom_save_flush_failed, timeout=3.0
                )
                # Flag stays set for many polls: the warning must not repeat.
                for _ in range(10):
                    rom_a.tick()
                    await asyncio.sleep(0.02)

                rom_a.save_flush_failed = False
                await tick_until(
                    [rom_a], lambda: not bridge_a._rom_save_flush_failed, timeout=3.0
                )

            warnings = [msg for msg in logs.output if warning_text in msg]
            recovered = [msg for msg in logs.output if recovered_text in msg]
            self.assertEqual(len(warnings), 1)
            self.assertTrue(warnings[0].startswith("WARNING:"))
            self.assertEqual(len(recovered), 1)
            self.assertGreater(logs.output.index(recovered[0]), logs.output.index(warnings[0]))
            # The bridge only reports the flag; the link itself keeps working.
            self.assertTrue(rom_a.relay_connected)
        finally:
            await bridge_a.stop()
            rom_a.close()

    async def test_rom_reset_after_flush_failure_does_not_report_recovery(self) -> None:
        """Issue #9 review: a ROM reset after a failed write warns that progress may be lost, never 'written'."""
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "flush_reset_mb.bin",
            save_path=self.tmp / "flush_reset_save.json",
            trainer_id=0x44440004,
            trainer_name="GOLD",
            room_code="flush-reset",
        )
        bridge_a = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "flush_reset_mb.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="flush-reset",
            poll_interval=0.01,
        )
        failed_text = "could not write the SoulLink checkpoint (ExtraSaveChunk #6)"
        discarded_text = "progress that never reached Flash may have been lost"
        cleared_text = "no longer reports a SoulLink checkpoint (ExtraSaveChunk #6) write failure"
        try:
            with self.assertLogs("soullink.bridge", level="INFO") as logs:
                await bridge_a.start()
                await tick_until([rom_a], lambda: rom_a.relay_connected, timeout=3.0)

                rom_a.save_flush_failed = True
                await tick_until(
                    [rom_a], lambda: bridge_a._rom_save_flush_failed, timeout=3.0
                )

                # Soft reset before a successful retry: the fresh ROM clears the bit
                # without writing anything.
                rom_a.save_flush_failed = False
                rom_a.soft_reset()
                new_gen = rom_a.session_gen
                await tick_until(
                    [rom_a],
                    lambda: (
                        bridge_a._last_session_gen == new_gen
                        and rom_a.relay_connected
                        and not bridge_a._rom_save_flush_failed
                    ),
                    timeout=3.0,
                )
                for _ in range(10):
                    rom_a.tick()
                    await asyncio.sleep(0.02)

            self.assertEqual(sum(failed_text in msg for msg in logs.output), 1)
            discarded = [msg for msg in logs.output if discarded_text in msg]
            self.assertEqual(len(discarded), 1)
            self.assertTrue(discarded[0].startswith("WARNING:"))
            # The bit is gone after the reset: only the neutral line may follow,
            # after the reset warning, and nothing claims the checkpoint was written.
            cleared = [msg for msg in logs.output if cleared_text in msg]
            self.assertEqual(len(cleared), 1)
            self.assertGreater(logs.output.index(cleared[0]), logs.output.index(discarded[0]))
            self.assertFalse(any("to Flash again" in msg for msg in logs.output))
        finally:
            await bridge_a.stop()
            rom_a.close()

    async def test_paused_rom_across_disconnect_reconnect_still_handshakes(self) -> None:
        """Thread #14: ROM paused across TCP disconnect & reconnect still sends HANDSHAKE on RELAY_STATUS(1,0)."""
        rom_a, rom_b, bridge_a, bridge_b = self._make_pair(room="pause-room")
        try:
            await bridge_a.start()
            await bridge_b.start()
            await tick_until(
                [rom_a, rom_b],
                lambda: rom_a.partner_online and rom_b.partner_online,
            )

            # Pause ROM A completely (do NOT call rom_a.tick()).
            # Force-disconnect Bridge A's TCP client on the relay side so Bridge A
            # disconnects and reconnects while ROM A is paused and never sees bridgeFlags==0.
            handshakes_before = rom_a.handshakes_sent
            target_client = next(
                c for c in list(self.server._clients) if c.trainer_id == rom_a.trainer_id
            )
            target_client.request_close(abort=True)

            # Wait until ROM B observes ROM A leaving and Bridge A has reconnected to TCP
            await tick_until([rom_b], lambda: not rom_b.partner_online, timeout=3.0)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 3.0
            while not bridge_a.relay_connected and loop.time() < deadline:
                await asyncio.sleep(0.01)
            self.assertTrue(bridge_a.relay_connected)

            # Even if ROM A never observed offline RELAY_STATUS(0,0,0), verify
            # directly that RELAY_STATUS(1,0,1) causes ROM A to send a fresh HANDSHAKE
            # and rejoin the room when unpaused!
            new_pid = 0x88000001
            rom_b.catch_mon(
                SoulLinkMonRecord(
                    personality=new_pid,
                    ot_id=rom_b.trainer_id,
                    species=25,
                    met_location=31,
                    hp=22,
                    max_hp=22,
                    level=5,
                )
            )

            await tick_until(
                [rom_a, rom_b],
                lambda: (
                    rom_a.handshakes_sent > handshakes_before
                    and rom_a.partner_online
                    and rom_b.partner_online
                    and new_pid in rom_a.partner_roster
                ),
                timeout=4.0,
            )

            # Also verify SimulatedRomInstance directly handles RELAY_STATUS(1,0,1)
            # without an intervening (0,0,0) (exact paused-ROM edge case):
            hs_count = rom_a.handshakes_sent
            rom_a._handle_packet(
                SoulLinkPacketHeader(pkt_type=SL_PKT_RELAY_STATUS, payload_len=SL_RELAY_STATUS_SIZE),
                RelayStatusPayload(connected_to_relay=1, partner_online=0, peer_count=1),
            )
            self.assertEqual(rom_a.handshakes_sent, hs_count + 1)
        finally:
            await bridge_a.stop()
            await bridge_b.stop()
            rom_a.close()
            rom_b.close()

    async def test_relay_slow_client_queue_overflow_disconnects_instead_of_dropping(self) -> None:
        """Thread #17: Relay disconnects slow client on send_queue overflow instead of dropping snapshot chunks."""
        small_relay = SoulLinkRelayServer(
            host="127.0.0.1",
            port=0,
            max_room_size=2,
            send_queue_size=3,
            close_timeout=0.2,
        )
        await small_relay.start()
        try:
            port = small_relay.bound_port
            r_a, w_a = await asyncio.open_connection("127.0.0.1", port)
            r_b, w_b = await asyncio.open_connection("127.0.0.1", port)
            try:
                w_a.write(pack_packet(HandshakePayload(trainer_id=0xA1, room_code="slow-q"), seq=1))
                w_b.write(pack_packet(HandshakePayload(trainer_id=0xB2, room_code="slow-q"), seq=1))
                await w_a.drain()
                await w_b.drain()

                # Wait until both clients are in room
                loop = asyncio.get_running_loop()
                deadline = loop.time() + 2.0
                while small_relay.rooms_snapshot.get("slow-q") != 2 and loop.time() < deadline:
                    await asyncio.sleep(0.01)
                self.assertEqual(small_relay.rooms_snapshot.get("slow-q"), 2)

                # Pause client B's writer_task so its send_queue cannot drain
                client_b = next(c for c in list(small_relay._clients) if c.trainer_id == 0xB2)
                assert client_b.writer_task is not None
                client_b.writer_task.cancel()
                try:
                    await client_b.writer_task
                except asyncio.CancelledError:
                    pass
                # Re-open closed flag so we isolate enqueue() overflow behavior cleanly
                client_b.closed = False

                # Enqueue 3 snapshot chunks (fills queue of size 3)
                chunk_frames = [
                    pack_packet(
                        FullSnapshotPayload(
                            revision=1,
                            total_mons=4,
                            start_index=i,
                            count=1,
                            flags=SL_SNAPSHOT_FLAG_IS_LAST_CHUNK if i == 3 else 0,
                            mons=[SoulLinkMonRecord(personality=0x9000 + i, species=16 + i, level=5)],
                        ),
                        seq=10 + i,
                    )
                    for i in range(4)
                ]
                self.assertTrue(client_b.enqueue(chunk_frames[0]))
                self.assertTrue(client_b.enqueue(chunk_frames[1]))
                self.assertTrue(client_b.enqueue(chunk_frames[2]))
                # 4th chunk overflows -> must NOT drop chunk 0; must return False and disconnect client_b!
                self.assertFalse(client_b.enqueue(chunk_frames[3]))
                self.assertTrue(client_b.closed)
                # Verify chunk 0 was NOT silently evicted from send_queue
                self.assertEqual(client_b.send_queue.get_nowait(), chunk_frames[0])

                # Wait for client_b to be removed from room cleanly
                deadline = loop.time() + 2.0
                while small_relay.rooms_snapshot.get("slow-q", 0) != 1 and loop.time() < deadline:
                    await asyncio.sleep(0.01)
                self.assertEqual(small_relay.rooms_snapshot.get("slow-q"), 1)
            finally:
                for w in (w_a, w_b):
                    w.close()
                    try:
                        await w.wait_closed()
                    except Exception:
                        pass
        finally:
            await small_relay.stop()

    async def test_stale_trainer_replacement_pulses_offline_online_and_triggers_fresh_sync(self) -> None:
        """Thread #18: Replacing a stale trainerId pulses partnerOnline 1->0->1 on surviving peer and triggers fresh sync."""
        # Part A: Verify exact RELAY_STATUS(1,0,1) -> RELAY_STATUS(1,1,2) pulse on surviving raw TCP peer
        r_a, w_a = await asyncio.open_connection("127.0.0.1", self.port)
        r_b1, w_b1 = await asyncio.open_connection("127.0.0.1", self.port)
        try:
            w_a.write(pack_packet(HandshakePayload(trainer_id=0xAAA1, room_code="pulse-room"), seq=1))
            await w_a.drain()
            # Consume A's initial solo RELAY_STATUS(1,0,1)
            res = await asyncio.wait_for(read_framed_packet(r_a), timeout=1.0)
            self.assertIsNotNone(res)

            w_b1.write(pack_packet(HandshakePayload(trainer_id=0xBBB2, room_code="pulse-room"), seq=1))
            await w_b1.drain()
            # Consume A's RELAY_STATUS(1,1,2) + B1's HANDSHAKE
            for _ in range(2):
                res = await asyncio.wait_for(read_framed_packet(r_a), timeout=1.0)
                self.assertIsNotNone(res)

            # Now B2 reconnects with the SAME trainerId=0xBBB2 while B1's TCP socket is still open (stale)
            r_b2, w_b2 = await asyncio.open_connection("127.0.0.1", self.port)
            try:
                w_b2.write(pack_packet(HandshakePayload(trainer_id=0xBBB2, room_code="pulse-room"), seq=2))
                await w_b2.drain()

                # Surviving peer A MUST receive RELAY_STATUS(1,0,1), then RELAY_STATUS(1,1,2), then B2's HANDSHAKE!
                pkt1 = await asyncio.wait_for(read_framed_packet(r_a), timeout=1.0)
                pkt2 = await asyncio.wait_for(read_framed_packet(r_a), timeout=1.0)
                pkt3 = await asyncio.wait_for(read_framed_packet(r_a), timeout=1.0)
                assert pkt1 is not None and pkt2 is not None and pkt3 is not None

                _, status_off = unpack_packet(pkt1[2])
                _, status_on = unpack_packet(pkt2[2])
                _, hs_b2 = unpack_packet(pkt3[2])

                self.assertIsInstance(status_off, RelayStatusPayload)
                self.assertEqual(status_off.connected_to_relay, 1)
                self.assertEqual(status_off.partner_online, 0)
                self.assertEqual(status_off.peer_count, 1)

                self.assertIsInstance(status_on, RelayStatusPayload)
                self.assertEqual(status_on.connected_to_relay, 1)
                self.assertEqual(status_on.partner_online, 1)
                self.assertEqual(status_on.peer_count, 2)

                self.assertIsInstance(hs_b2, HandshakePayload)
                self.assertEqual(hs_b2.trainer_id, 0xBBB2)
            finally:
                w_b2.close()
                await w_b2.wait_closed()
        finally:
            for w in (w_a, w_b1):
                w.close()
                try:
                    await w.wait_closed()
                except Exception:
                    pass

        # Part B: E2E with SimulatedRomInstance + SoulLinkBridge verifying surviving ROM A sends fresh FULL_SNAPSHOT
        rom_a, rom_b1, bridge_a, bridge_b1 = self._make_pair(room="pulse-e2e")
        starter_a_pid = 0xAA111111
        rom_a.add_initial_starter(
            SoulLinkMonRecord(
                personality=starter_a_pid,
                ot_id=rom_a.trainer_id,
                species=155,
                met_location=126,
                hp=20,
                max_hp=20,
                level=5,
                location=SL_LOC_PARTY,
            )
        )
        rom_b2 = SimulatedRomInstance(
            mailbox_path=self.tmp / "mb_b2.bin",
            save_path=self.tmp / "save_b2.json",
            trainer_id=rom_b1.trainer_id,  # SAME trainer_id replacing stale B1
            trainer_name="SILVER",
            room_code="pulse-e2e",
        )
        bridge_b2 = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "mb_b2.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="pulse-e2e",
            poll_interval=0.005,
        )
        try:
            await bridge_a.start()
            await bridge_b1.start()
            await tick_until(
                [rom_a, rom_b1],
                lambda: rom_a.partner_online and starter_a_pid in rom_b1.partner_roster,
            )

            # Leave bridge_b1 open/stale and connect bridge_b2 with same trainer_id
            snaps_before = rom_a.full_snapshots_sent
            await bridge_b2.start()
            await tick_until(
                [rom_a, rom_b2],
                lambda: (
                    rom_a.full_snapshots_sent > snaps_before
                    and starter_a_pid in rom_b2.partner_roster
                ),
                timeout=4.0,
            )
        finally:
            await bridge_a.stop()
            await bridge_b1.stop()
            await bridge_b2.stop()
            rom_a.close()
            rom_b1.close()
            rom_b2.close()

    async def test_relay_wait_closed_timeout_aborts_stalled_transport(self) -> None:
        """Thread #19: Relay _client_loop bounds wait_closed() with close_timeout and aborts stalled transport."""
        class _HangingTransport:
            def __init__(self) -> None:
                self.aborted = False

            def abort(self) -> None:
                self.aborted = True

        class _HangingWriter:
            def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
                self.transport = _HangingTransport()
                self.closed = False
                self._never: asyncio.Future[None] = loop.create_future()

            def get_extra_info(self, name: str, default=None):
                if name == "peername":
                    return ("127.0.0.1", 55555)
                return default

            def write(self, data: bytes) -> None:
                pass

            async def drain(self) -> None:
                pass

            def close(self) -> None:
                self.closed = True

            async def wait_closed(self) -> None:
                await self._never

        relay = SoulLinkRelayServer(host="127.0.0.1", port=0, close_timeout=0.1)
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader()
        reader.feed_eof()
        writer = _HangingWriter(loop)

        t0 = loop.time()
        await relay._client_loop(reader, writer)  # type: ignore[arg-type]
        elapsed = loop.time() - t0

        self.assertLess(elapsed, 0.8)
        self.assertTrue(writer.closed)
        self.assertTrue(writer.transport.aborted)
        self.assertEqual(len(relay._clients), 0)

    async def test_rom_reset_during_inflight_tcp_send_does_not_corrupt_tx_read_idx(self) -> None:
        """Threads #15 & #20: ROM sessionGen reset during in-flight _send_tcp_frame does not overwrite txReadIdx."""
        rom_a, rom_b, bridge_a, bridge_b = self._make_pair(room="reset-gen")
        starter_b_pid = 0xBB222222
        rom_b.add_initial_starter(
            SoulLinkMonRecord(
                personality=starter_b_pid,
                ot_id=rom_b.trainer_id,
                species=158,
                met_location=126,
                hp=21,
                max_hp=21,
                level=5,
                location=SL_LOC_PARTY,
            )
        )
        try:
            await bridge_a.start()
            await bridge_b.start()
            await tick_until(
                [rom_a, rom_b],
                lambda: rom_a.partner_online and rom_b.partner_online and starter_b_pid in rom_a.partner_roster,
            )

            # Intercept bridge_a._send_tcp_frame once so that WHILE it is awaiting,
            # ROM A performs a soft-reset preserving Bridge-owned fields (Lua #15 semantics)
            # and bumping sessionGen from 1 -> 2.
            orig_send = bridge_a._send_tcp_frame
            reset_triggered = False

            async def _send_with_midflight_reset(frame: bytes) -> bool:
                nonlocal reset_triggered
                if not reset_triggered:
                    reset_triggered = True
                    # Simulate ROM soft-reset right before TCP send returns:
                    # sessionGen bumps 1->2, txWriteIdx->0, rxReadIdx->0, romHeartbeat->1,
                    # while Bridge-owned fields (txReadIdx/rxWriteIdx/roomCode) remain intact!
                    rom_a.soft_reset(preserve_bridge_fields=True)
                    # Also simulate ROM clearing its own txReadIdx to 0 on reboot
                    rom_a._write_u32(SL_MB_OFF_TX_READ_IDX, 0)
                    # Clear partner roster to prove post-reset resync repopulates it
                    rom_a.partner_roster.clear()
                return await orig_send(frame)

            bridge_a._send_tcp_frame = _send_with_midflight_reset  # type: ignore[method-assign]

            # Trigger an outbound TX frame from ROM A
            rom_a.catch_mon(
                SoulLinkMonRecord(
                    personality=0xAA999999,
                    ot_id=rom_a.trainer_id,
                    species=16,
                    met_location=29,
                    hp=16,
                    max_hp=16,
                    level=3,
                )
            )

            # Wait for the intercepted send + reset to occur and for Bridge A to detect
            # sessionGen=2, reset indices cleanly (without writing stale txReadIdx!),
            # re-inject RELAY_STATUS(1,0,1), and resync ROM A with ROM B!
            await tick_until(
                [rom_a, rom_b],
                lambda: (
                    reset_triggered
                    and bridge_a._last_session_gen == 2
                    and rom_a.partner_online
                    and starter_b_pid in rom_a.partner_roster
                ),
                timeout=4.0,
            )

            # Wait with a bounded deadline for Bridge A to finish draining any TX
            # packets enqueued during the final resync tick (without ticking ROM A
            # into producing more TX), and log pending indices/bytes on timeout.
            drain_deadline = asyncio.get_running_loop().time() + 2.0
            tx_read_after = rom_a._read_u32(SL_MB_OFF_TX_READ_IDX)
            tx_write_after = rom_a._read_u32(SL_MB_OFF_TX_WRITE_IDX)
            while tx_read_after != tx_write_after:
                if asyncio.get_running_loop().time() >= drain_deadline:
                    break
                await asyncio.sleep(0.01)
                tx_read_after = rom_a._read_u32(SL_MB_OFF_TX_READ_IDX)
                tx_write_after = rom_a._read_u32(SL_MB_OFF_TX_WRITE_IDX)

            # Verify txReadIdx is consistent with post-reset txWriteIdx (never corrupted to pre-reset offset)
            self.assertEqual(
                tx_read_after,
                tx_write_after,
                f"TX ring did not drain within 2.0s after resync: "
                f"tx_read={tx_read_after}, tx_write={tx_write_after}, "
                f"pending_bytes={ring_used(tx_write_after, tx_read_after)}, "
                f"session_gen={rom_a._read_u32(SL_MB_OFF_SESSION_GEN)}, "
                f"bridge_ack_gen={rom_a._read_u32(SL_MB_OFF_BRIDGE_ACK_GEN)}",
            )

            # Also unit-test the exact guard inside _drain_tx_from_mailbox directly:
            # write a 48-byte frame at txBuf[0..48], bump sessionGen mid-send, assert txReadIdx stays 0!
            rom_c = SimulatedRomInstance(
                mailbox_path=self.tmp / "reset_direct.bin",
                save_path=self.tmp / "reset_direct_save.json",
                trainer_id=0x55550001,
                trainer_name="RED",
                room_code="reset-dir",
            )
            backend_c = MmapFileBackend(self.tmp / "reset_direct.bin")
            self.addCleanup(backend_c.detach)
            bridge_c = SoulLinkBridge(
                backend=backend_c,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="reset-dir",
            )
            try:
                self.assertTrue(backend_c.attach())
                bridge_c._on_attach()
                bridge_c._relay_connected = True
                rom_c._send_handshake()
                self.assertGreater(backend_c.read_u32(SL_MB_OFF_TX_WRITE_IDX), 0)
                self.assertEqual(backend_c.read_u32(SL_MB_OFF_TX_READ_IDX), 0)

                async def _reset_during_send(_frame: bytes) -> bool:
                    rom_c.soft_reset(preserve_bridge_fields=False)
                    return True

                bridge_c._send_tcp_frame = _reset_during_send  # type: ignore[method-assign]
                forwarded = await bridge_c._drain_tx_from_mailbox()
                self.assertEqual(forwarded, 0)
                # Stale txReadIdx MUST NOT have been written over the freshly reset mailbox!
                self.assertEqual(backend_c.read_u32(SL_MB_OFF_TX_READ_IDX), 0)
                self.assertEqual(backend_c.read_u32(SL_MB_OFF_SESSION_GEN), 2)
            finally:
                backend_c.detach()
                rom_c.close()
        finally:
            await bridge_a.stop()
            await bridge_b.stop()
            rom_a.close()
            rom_b.close()

    def test_emu_bridge_lua_preserves_bridge_fields_on_soft_reset(self) -> None:
        """Thread #15: emu_bridge.lua never overwrites Bridge-owned fields on ROM reset and coordinates rxBuf sync."""
        lua_bin = shutil.which("lua")
        if lua_bin is None:
            self.skipTest("lua interpreter not available")

        lua_script = Path(__file__).resolve().parent / "emu_bridge.lua"
        mb_file = self.tmp / "lua_mb.bin"

        # Pre-populate mmap file as if Python bridge is already running on sessionGen=1
        initial_hdr = MailboxHeader(
            rom_heartbeat=50,
            bridge_heartbeat=42,
            bridge_flags=SL_BRIDGE_FLAG_RELAY_CONNECTED | SL_BRIDGE_FLAG_PARTNER_ONLINE,
            rom_flags=SL_ROM_FLAG_SAVE_LOADED,
            room_code="johto",
            tx_write_idx=128,
            tx_read_idx=128,
            rx_write_idx=256,
            rx_read_idx=256,
            session_gen=1,
            bridge_ack_gen=1,
        )
        blob = bytearray(SL_MAILBOX_TOTAL_SIZE)
        blob[:SL_MAILBOX_HEADER_SIZE] = initial_hdr.pack()
        # Fill old rxBuf bytes with 0xAA to prove stale bytes are NOT copied to freshly reset ROM
        blob[SL_MAILBOX_RX_OFFSET : SL_MAILBOX_RX_OFFSET + 256] = b"\xAA" * 256
        mb_file.write_bytes(bytes(blob))

        harness = r"""
local script_path = arg[1]
local mb_path = arg[2]

-- Simulate BizHawk Main RAM containing a freshly soft-reset ROM mailbox at offset 0x0000
local ram = {}
for i = 0, 0x3000 do ram[i] = 0 end

local function write_u32_ram(addr, v)
    ram[addr] = v % 256
    ram[addr + 1] = math.floor(v / 256) % 256
    ram[addr + 2] = math.floor(v / 65536) % 256
    ram[addr + 3] = math.floor(v / 16777216) % 256
end

local function write_u16_ram(addr, v)
    ram[addr] = v % 256
    ram[addr + 1] = math.floor(v / 256) % 256
end

local function read_u32_ram(addr)
    return (ram[addr] or 0)
        + (ram[addr + 1] or 0) * 256
        + (ram[addr + 2] or 0) * 65536
        + (ram[addr + 3] or 0) * 16777216
end

-- Freshly reset ROM mailbox at addr=0: sessionGen=2, romHeartbeat=1, indices=0
write_u32_ram(0x0000, 0x424D4C53)
write_u32_ram(0x0004, 0x3130584F)
write_u16_ram(0x0008, 1)
write_u16_ram(0x000A, 4096)
write_u32_ram(0x000C, 1)    -- romHeartbeat
write_u32_ram(0x0018, 1)    -- romFlags
write_u32_ram(0x0054, 2)    -- sessionGen = 2 (reset!)

memory = {
    usememorydomain = function(_) end,
    read_u8 = function(addr) return ram[addr] or 0 end,
    write_u8 = function(addr, val) ram[addr] = val % 256 end,
    read_u16_le = function(addr) return (ram[addr] or 0) + (ram[addr + 1] or 0) * 256 end,
    read_u32_le = function(addr) return read_u32_ram(addr) end,
    write_u32_le = function(addr, val) write_u32_ram(addr, val) end,
}

console = { log = function(_) end }

local frames = 0
local function read_file_u32(offset)
    local f = assert(io.open(mb_path, "rb"))
    f:seek("set", offset)
    local s = f:read(4)
    f:close()
    local b1, b2, b3, b4 = string.byte(s, 1, 4)
    return b1 + b2 * 256 + b3 * 65536 + b4 * 16777216
end

local function write_file_bytes(offset, data)
    local f = assert(io.open(mb_path, "r+b"))
    f:seek("set", offset)
    f:write(data)
    f:flush()
    f:close()
end

local function pack_u32(v)
    local b1 = v % 256; v = math.floor(v / 256)
    local b2 = v % 256; v = math.floor(v / 256)
    local b3 = v % 256; v = math.floor(v / 256)
    local b4 = v % 256
    return string.char(b1, b2, b3, b4)
end

emu = {
    frameadvance = function()
        frames = frames + 1
        if frames == 1 then
            -- Frame 1: Lua just rediscovered freshly reset ROM while file had old Bridge fields.
            -- Bridge-owned fields MUST NOT be clobbered!
            assert(read_file_u32(0x0010) == 42, "bridgeHeartbeat clobbered!")
            assert(read_file_u32(0x0014) == 3, "bridgeFlags clobbered!")
            assert(read_file_u32(0x0030) == 128, "txReadIdx clobbered!")
            assert(read_file_u32(0x0034) == 256, "rxWriteIdx clobbered!")
            -- ROM-owned sessionGen=2 MUST be published to file!
            assert(read_file_u32(0x0054) == 2, "sessionGen not synced to file!")
        elseif frames == 2 then
            -- Frame 2: Bridge has not reset indices yet -> ROM MUST NOT receive stale txReadIdx/rxWriteIdx!
            assert(read_u32_ram(0x0030) == 0, "stale txReadIdx leaked into reset ROM!")
            assert(read_u32_ram(0x0034) == 0, "stale rxWriteIdx leaked into reset ROM!")
            assert(ram[0x1060] == 0, "stale rxBuf bytes leaked into reset ROM!")
            -- Now simulate Python bridge detecting sessionGen=2: resets txReadIdx=0, rxWriteIdx=0,
            -- writes fresh 4-byte marker into rxBuf[0..4], sets rxWriteIdx=4, ticks bridgeHeartbeat=44,
            -- and publishes bridgeAckGen=2.
            write_file_bytes(0x0030, pack_u32(0))
            write_file_bytes(0x1060, "\x4C\x53\x07\x00")
            write_file_bytes(0x0034, pack_u32(4))
            write_file_bytes(0x0010, pack_u32(44))
            write_file_bytes(0x0058, pack_u32(2))
        elseif frames == 3 then
            -- Frame 3: Bridge acked reset -> Lua MUST copy fresh rxBuf[0..4] and rxWriteIdx=4 to ROM!
            assert(read_u32_ram(0x0030) == 0, "txReadIdx mismatch after bridge reset!")
            assert(read_u32_ram(0x0034) == 4, "rxWriteIdx not updated after bridge reset!")
            assert(read_u32_ram(0x0058) == 2, "bridgeAckGen not synced to ROM!")
            assert(ram[0x1060] == 0x4C and ram[0x1061] == 0x53 and ram[0x1062] == 0x07, "fresh rxBuf not copied!")
            os.exit(0)
        end
    end
}

dofile(script_path)
"""
        harness_path = self.tmp / "lua_harness.lua"
        harness_path.write_text(harness, encoding="utf-8")
        env = dict(os.environ)
        env["SOULLINK_MAILBOX_FILE"] = str(mb_file)
        proc = subprocess.run(
            [lua_bin, str(harness_path), str(lua_script), str(mb_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=5.0,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"emu_bridge.lua harness failed (rc={proc.returncode}):\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}",
        )

    async def test_room_change_on_attach_discards_stale_rx_while_same_room_preserves_queues(self) -> None:
        """Round 2 Thread #10: changing --room on attach discards unread RX from old room; same room preserves queues."""
        # --- Part A: Bridge restarts with a different --room B while room A's event 1 is unread in RX ---
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "r2_t10_mb_a.bin",
            save_path=self.tmp / "r2_t10_save_a.json",
            trainer_id=0xA1000001,
            trainer_name="GOLD",
            room_code="room-A",
        )
        rom_partner_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "r2_t10_mb_pa.bin",
            save_path=self.tmp / "r2_t10_save_pa.json",
            trainer_id=0xA2000002,
            trainer_name="SILVER",
            room_code="room-A",
        )
        rom_partner_b = SimulatedRomInstance(
            mailbox_path=self.tmp / "r2_t10_mb_pb.bin",
            save_path=self.tmp / "r2_t10_save_pb.json",
            trainer_id=0xB2000002,
            trainer_name="KRIS",
            room_code="room-B",
        )
        pid_b_starter = 0xBB100001
        rom_partner_b.add_initial_starter(
            SoulLinkMonRecord(
                personality=pid_b_starter,
                ot_id=rom_partner_b.trainer_id,
                species=152,
                met_location=126,
                hp=20,
                max_hp=20,
                level=5,
                location=SL_LOC_PARTY,
            )
        )

        bridge_a1 = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "r2_t10_mb_a.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="room-A",
            poll_interval=0.005,
        )
        bridge_pa = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "r2_t10_mb_pa.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="room-A",
            poll_interval=0.005,
        )
        bridge_pb = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "r2_t10_mb_pb.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="room-B",
            poll_interval=0.005,
        )
        bridge_a2: Optional[SoulLinkBridge] = None
        try:
            await bridge_a1.start()
            await bridge_pa.start()
            await tick_until(
                [rom_a, rom_partner_a],
                lambda: rom_a.partner_online and rom_partner_a.partner_online,
            )

            # Confirm bridgeAckGen == sessionGen before pausing ROM A
            hdr_before = MailboxHeader.unpack(rom_a._mm[:SL_MAILBOX_HEADER_SIZE])
            self.assertEqual(hdr_before.bridge_ack_gen, hdr_before.session_gen)
            self.assertEqual(hdr_before.room_code, "room-A")

            # Pause ROM A (stop ticking it). Partner A emits event 1 (MON_EVENT + PARTY_UPDATE).
            rx_write_before = rom_a._read_u32(SL_MB_OFF_RX_WRITE_IDX)
            rx_read_before = rom_a._read_u32(SL_MB_OFF_RX_READ_IDX)
            self.assertEqual(rx_write_before, rx_read_before)

            pid_room_a_ev1 = 0xAA100001
            rom_partner_a.catch_mon(
                SoulLinkMonRecord(
                    personality=pid_room_a_ev1,
                    ot_id=rom_partner_a.trainer_id,
                    species=16,
                    met_location=29,
                    hp=16,
                    max_hp=16,
                    level=3,
                )
            )
            # Tick only partner A until bridge_a1 writes room A's event 1 into ROM A's rxBuf
            await tick_until(
                [rom_partner_a],
                lambda: rom_a._read_u32(SL_MB_OFF_RX_WRITE_IDX) != rx_read_before,
                timeout=3.0,
            )
            self.assertGreater(
                ring_used(
                    rom_a._read_u32(SL_MB_OFF_RX_WRITE_IDX),
                    rom_a._read_u32(SL_MB_OFF_RX_READ_IDX),
                ),
                0,
            )

            # Stop bridge_a1 while ROM A is STILL paused (event 1 from room A remains unread in rxBuf!)
            await bridge_a1.stop()
            await bridge_pa.stop()

            # Directly verify _on_attach() on a new bridge with --room room-B NEVER rewinds
            # rxWriteIdx backwards and instead fences TX/RX until ROM A handshakes room-B.
            backend_a2 = MmapFileBackend(self.tmp / "r2_t10_mb_a.bin")
            self.addCleanup(backend_a2.detach)
            bridge_a2 = SoulLinkBridge(
                backend=backend_a2,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="room-B",
                poll_interval=0.005,
            )
            self.assertTrue(backend_a2.attach())
            rx_write_before_switch = backend_a2.read_u32(SL_MB_OFF_RX_WRITE_IDX)
            bridge_a2._on_attach()

            # rxWriteIdx MUST stay forward-only (never rewound to rxReadIdx), roomCode == "room-B",
            # and _awaiting_room_handshake fences TX/RX until ROM A flushes RX & handshakes room-B.
            self.assertEqual(
                backend_a2.read_u32(SL_MB_OFF_RX_WRITE_IDX),
                rx_write_before_switch,
            )
            self.assertEqual(bridge_a2._awaiting_room_handshake, "room-B")
            self.assertEqual(backend_a2.read_header().room_code, "room-B")

            # Now start bridge_a2 and bridge_pb, unpause ROM A, and verify room-B syncs cleanly
            # with ZERO leakage of room-A's event 1!
            await bridge_pb.start()
            await bridge_a2.start()
            await tick_until(
                [rom_a, rom_partner_b],
                lambda: (
                    rom_a.partner_online
                    and rom_a.partner_trainer_id == rom_partner_b.trainer_id
                    and pid_b_starter in rom_a.partner_roster
                ),
                timeout=4.0,
            )
            self.assertNotIn(pid_room_a_ev1, rom_a.partner_roster)
            leaked_events = [
                p
                for _, p in rom_a.received_packets
                if isinstance(p, MonEventPayload) and p.mon.personality == pid_room_a_ev1
            ]
            self.assertEqual(leaked_events, [])
        finally:
            await bridge_a1.stop()
            if bridge_a2 is not None:
                await bridge_a2.stop()
            await bridge_pa.stop()
            await bridge_pb.stop()
            rom_a.close()
            rom_partner_a.close()
            rom_partner_b.close()

        # --- Part B: Same-room reconnect preserves existing ring indices & unread RX queue ---
        rom_c = SimulatedRomInstance(
            mailbox_path=self.tmp / "r2_t10_mb_c.bin",
            save_path=self.tmp / "r2_t10_save_c.json",
            trainer_id=0xC1000001,
            trainer_name="ETHAN",
            room_code="same-room",
        )
        rom_d = SimulatedRomInstance(
            mailbox_path=self.tmp / "r2_t10_mb_d.bin",
            save_path=self.tmp / "r2_t10_save_d.json",
            trainer_id=0xD2000002,
            trainer_name="LYRA",
            room_code="same-room",
        )
        bridge_c1 = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "r2_t10_mb_c.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="same-room",
            poll_interval=0.005,
        )
        bridge_d = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "r2_t10_mb_d.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="same-room",
            poll_interval=0.005,
        )
        bridge_c2: Optional[SoulLinkBridge] = None
        try:
            await bridge_c1.start()
            await bridge_d.start()
            await tick_until(
                [rom_c, rom_d],
                lambda: rom_c.partner_online and rom_d.partner_online,
            )

            # Pause ROM C while partner D sends an event into ROM C's rxBuf
            rx_read_c = rom_c._read_u32(SL_MB_OFF_RX_READ_IDX)
            pid_preserve = 0xDD100001
            rom_d.catch_mon(
                SoulLinkMonRecord(
                    personality=pid_preserve,
                    ot_id=rom_d.trainer_id,
                    species=161,
                    met_location=30,
                    hp=18,
                    max_hp=18,
                    level=4,
                )
            )
            await tick_until(
                [rom_d],
                lambda: rom_c._read_u32(SL_MB_OFF_RX_WRITE_IDX) != rx_read_c,
                timeout=3.0,
            )

            # Stop both bridges so partner D cannot re-send; the ONLY source of pid_preserve is ROM C's rxBuf!
            await bridge_c1.stop()
            await bridge_d.stop()
            rx_write_before_reattach = rom_c._read_u32(SL_MB_OFF_RX_WRITE_IDX)
            self.assertNotEqual(rx_write_before_reattach, rx_read_c)

            # Attach a new bridge with the SAME room -> ring indices and unread RX queue MUST be preserved!
            backend_c2 = MmapFileBackend(self.tmp / "r2_t10_mb_c.bin")
            self.addCleanup(backend_c2.detach)
            bridge_c2 = SoulLinkBridge(
                backend=backend_c2,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="same-room",
                poll_interval=0.005,
            )
            self.assertTrue(backend_c2.attach())
            bridge_c2._on_attach()
            self.assertIsNone(bridge_c2._awaiting_room_handshake)
            self.assertEqual(backend_c2.read_u32(SL_MB_OFF_RX_WRITE_IDX), rx_write_before_reattach)

            # Now tick ROM C -> it MUST still receive pid_preserve from the preserved RX buffer!
            rom_c.tick()
            self.assertIn(pid_preserve, rom_c.partner_roster)
        finally:
            await bridge_c1.stop()
            if bridge_c2 is not None:
                await bridge_c2.stop()
                bridge_c2.backend.detach()
            await bridge_d.stop()
            rom_c.close()
            rom_d.close()

    def test_emu_bridge_lua_blocks_stale_room_code_until_bridge_ack_gen(self) -> None:
        """Round 2 Thread #11: emu_bridge.lua never applies stale roomCode until file.bridgeAckGen == rom.sessionGen."""
        lua_bin = shutil.which("lua")
        if lua_bin is None:
            self.skipTest("lua interpreter not available")

        lua_script = Path(__file__).resolve().parent / "emu_bridge.lua"
        mb_file = self.tmp / "lua_t11_mb.bin"

        # Existing mmap file left behind by a previous bridge for "room-old" (sessionGen=1, bridgeAckGen=1)
        stale_hdr = MailboxHeader(
            rom_heartbeat=80,
            bridge_heartbeat=50,
            bridge_flags=SL_BRIDGE_FLAG_RELAY_CONNECTED | SL_BRIDGE_FLAG_PARTNER_ONLINE,
            rom_flags=SL_ROM_FLAG_SAVE_LOADED,
            room_code="room-old",
            tx_write_idx=120,
            tx_read_idx=120,
            rx_write_idx=200,
            rx_read_idx=200,
            session_gen=1,
            bridge_ack_gen=1,
        )
        blob = bytearray(SL_MAILBOX_TOTAL_SIZE)
        blob[:SL_MAILBOX_HEADER_SIZE] = stale_hdr.pack()
        blob[SL_MAILBOX_RX_OFFSET : SL_MAILBOX_RX_OFFSET + 200] = b"\xBB" * 200
        mb_file.write_bytes(bytes(blob))

        harness = r"""
local script_path = arg[1]
local mb_path = arg[2]

local ram = {}
for i = 0, 0x3000 do ram[i] = 0 end

local function write_u32_ram(addr, v)
    ram[addr] = v % 256
    ram[addr + 1] = math.floor(v / 256) % 256
    ram[addr + 2] = math.floor(v / 65536) % 256
    ram[addr + 3] = math.floor(v / 16777216) % 256
end

local function write_u16_ram(addr, v)
    ram[addr] = v % 256
    ram[addr + 1] = math.floor(v / 256) % 256
end

local function read_u32_ram(addr)
    return (ram[addr] or 0)
        + (ram[addr + 1] or 0) * 256
        + (ram[addr + 2] or 0) * 65536
        + (ram[addr + 3] or 0) * 16777216
end

local function read_cstr_ram(addr, maxlen)
    local out = {}
    for i = 0, maxlen - 1 do
        local b = ram[addr + i] or 0
        if b == 0 then break end
        out[#out + 1] = string.char(b)
    end
    return table.concat(out)
end

local function write_file_bytes(offset, data)
    local f = assert(io.open(mb_path, "r+b"))
    f:seek("set", offset)
    f:write(data)
    f:flush()
    f:close()
end

local function read_file_u32(offset)
    local f = assert(io.open(mb_path, "rb"))
    f:seek("set", offset)
    local s = f:read(4)
    f:close()
    local b1, b2, b3, b4 = string.byte(s, 1, 4)
    return b1 + b2 * 256 + b3 * 65536 + b4 * 16777216
end

local function pack_u32(v)
    local b1 = v % 256; v = math.floor(v / 256)
    local b2 = v % 256; v = math.floor(v / 256)
    local b3 = v % 256; v = math.floor(v / 256)
    local b4 = v % 256
    return string.char(b1, b2, b3, b4)
end

local function pack_room(s)
    return s .. string.rep("\0", 16 - #s)
end

-- Newly loaded ROM at addr=0: sessionGen=2, empty roomCode, zeroed indices/flags
write_u32_ram(0x0000, 0x424D4C53)
write_u32_ram(0x0004, 0x3130584F)
write_u16_ram(0x0008, 1)
write_u16_ram(0x000A, 4096)
write_u32_ram(0x000C, 1)    -- romHeartbeat
write_u32_ram(0x0018, 1)    -- romFlags
write_u32_ram(0x0054, 2)    -- sessionGen = 2

memory = {
    usememorydomain = function(_) end,
    read_u8 = function(addr) return ram[addr] or 0 end,
    write_u8 = function(addr, val) ram[addr] = val % 256 end,
    read_u16_le = function(addr) return (ram[addr] or 0) + (ram[addr + 1] or 0) * 256 end,
    read_u32_le = function(addr) return read_u32_ram(addr) end,
    write_u32_le = function(addr, val) write_u32_ram(addr, val) end,
}

console = { log = function(_) end }

local frames = 0
emu = {
    frameadvance = function()
        frames = frames + 1
        if frames == 1 then
            -- Frame 1: Discovery publishes sessionGen=2 to file; MUST NOT apply "room-old" or stale flags to ROM!
            assert(read_file_u32(0x0054) == 2, "sessionGen=2 not published to file!")
            assert(read_file_u32(0x0058) == 1, "bridgeAckGen in file was clobbered by ROM sync!")
            assert(read_cstr_ram(0x001C, 16) == "", "stale room-old leaked on frame 1!")
            assert(read_u32_ram(0x0014) == 0, "stale bridgeFlags leaked on frame 1!")
            -- Simulate bridgeHeartbeat advancing WITHOUT bridgeAckGen matching sessionGen (must NOT unlock!)
            write_file_bytes(0x0010, pack_u32(55))
        elseif frames == 2 then
            -- Frame 2: bridgeHeartbeat changed (50->55), but bridgeAckGen is still 1 ~= 2 -> MUST stay blocked!
            assert(read_cstr_ram(0x001C, 16) == "", "stale room-old leaked after heartbeat tick without bridgeAckGen!")
            assert(read_u32_ram(0x0014) == 0, "stale bridgeFlags leaked without bridgeAckGen!")
            assert(read_u32_ram(0x0030) == 0, "stale txReadIdx leaked without bridgeAckGen!")
            assert(read_u32_ram(0x0034) == 0, "stale rxWriteIdx leaked without bridgeAckGen!")
            assert(ram[0x1060] == 0, "stale rxBuf leaked without bridgeAckGen!")

            -- Now Python bridge attaches for "room-new": resets indices, writes "room-new", bridgeFlags=1,
            -- bridgeHeartbeat=56, and publishes bridgeAckGen=2!
            write_file_bytes(0x0030, pack_u32(0))
            write_file_bytes(0x0034, pack_u32(0))
            write_file_bytes(0x001C, pack_room("room-new"))
            write_file_bytes(0x0014, pack_u32(1))
            write_file_bytes(0x0010, pack_u32(56))
            write_file_bytes(0x0058, pack_u32(2))
        elseif frames == 3 then
            -- Frame 3: file.bridgeAckGen == rom.sessionGen (2 == 2) -> Lua resumes syncing & applies "room-new"!
            assert(read_cstr_ram(0x001C, 16) == "room-new", "room-new not applied after bridgeAckGen == sessionGen!")
            assert(read_u32_ram(0x0014) == 1, "bridgeFlags not applied after bridgeAckGen!")
            assert(read_u32_ram(0x0058) == 2, "bridgeAckGen not copied to ROM!")
            assert(ram[0x1060] == 0, "stale 0xBB rxBuf leaked after ack!")

            -- Verify deliberate room change keeps working cleanly once bridgeAckGen == sessionGen
            write_file_bytes(0x001C, pack_room("room-swap"))
        elseif frames == 4 then
            assert(read_cstr_ram(0x001C, 16) == "room-swap", "deliberate room change failed after ack!")
            os.exit(0)
        end
    end
}

dofile(script_path)
"""
        harness_path = self.tmp / "lua_t11_harness.lua"
        harness_path.write_text(harness, encoding="utf-8")
        env = dict(os.environ)
        env["SOULLINK_MAILBOX_FILE"] = str(mb_file)
        proc = subprocess.run(
            [lua_bin, str(harness_path), str(lua_script), str(mb_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=5.0,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Thread #11 Lua harness failed (rc={proc.returncode}):\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}",
        )

    async def test_rom_reset_while_bridge_stopped_fresh_bridge_acks_session_gen_zero_stale_rx_leak(self) -> None:
        """Round 2 Thread #12: ROM resets while Python is stopped -> fresh Python bridge resets indices & acks sessionGen; zero old RX leaks."""
        lua_bin = shutil.which("lua")
        if lua_bin is None:
            self.skipTest("lua interpreter not available")

        lua_script = Path(__file__).resolve().parent / "emu_bridge.lua"
        mb_file = self.tmp / "lua_t12_mb.bin"
        stage1_done = self.tmp / "t12_stage1.ready"
        bridge_ready = self.tmp / "t12_bridge.ready"

        # Pre-populate mmap file left behind after previous session (sessionGen=1, bridgeAckGen=1)
        # while Python bridge is STOPPED. Fill old rxBuf[0..256] with sentinel 0xDE.
        old_hdr = MailboxHeader(
            rom_heartbeat=120,
            bridge_heartbeat=99,
            bridge_flags=SL_BRIDGE_FLAG_RELAY_CONNECTED | SL_BRIDGE_FLAG_PARTNER_ONLINE,
            rom_flags=SL_ROM_FLAG_SAVE_LOADED,
            room_code="old-room",
            tx_write_idx=128,
            tx_read_idx=128,
            rx_write_idx=256,
            rx_read_idx=64,
            session_gen=1,
            bridge_ack_gen=1,
        )
        blob = bytearray(SL_MAILBOX_TOTAL_SIZE)
        blob[:SL_MAILBOX_HEADER_SIZE] = old_hdr.pack()
        blob[SL_MAILBOX_RX_OFFSET : SL_MAILBOX_RX_OFFSET + 256] = b"\xDE" * 256
        mb_file.write_bytes(bytes(blob))

        harness = r"""
local script_path = arg[1]
local mb_path = arg[2]
local stage1_path = arg[3]
local bridge_ready_path = arg[4]

local ram = {}
for i = 0, 0x3000 do ram[i] = 0 end

local function write_u32_ram(addr, v)
    ram[addr] = v % 256
    ram[addr + 1] = math.floor(v / 256) % 256
    ram[addr + 2] = math.floor(v / 65536) % 256
    ram[addr + 3] = math.floor(v / 16777216) % 256
end

local function write_u16_ram(addr, v)
    ram[addr] = v % 256
    ram[addr + 1] = math.floor(v / 256) % 256
end

local function read_u32_ram(addr)
    return (ram[addr] or 0)
        + (ram[addr + 1] or 0) * 256
        + (ram[addr + 2] or 0) * 65536
        + (ram[addr + 3] or 0) * 16777216
end

local function read_cstr_ram(addr, maxlen)
    local out = {}
    for i = 0, maxlen - 1 do
        local b = ram[addr + i] or 0
        if b == 0 then break end
        out[#out + 1] = string.char(b)
    end
    return table.concat(out)
end

local function file_exists(path)
    local f = io.open(path, "rb")
    if f then f:close(); return true end
    return false
end

-- Reset ROM at addr=0: sessionGen=2, romHeartbeat=1, txWriteIdx=0, rxReadIdx=0, rxWriteIdx=0, rxBuf=0
write_u32_ram(0x0000, 0x424D4C53)
write_u32_ram(0x0004, 0x3130584F)
write_u16_ram(0x0008, 1)
write_u16_ram(0x000A, 4096)
write_u32_ram(0x000C, 1)    -- romHeartbeat
write_u32_ram(0x0018, 1)    -- romFlags
write_u32_ram(0x0054, 2)    -- sessionGen = 2 (reset while Python was stopped!)

memory = {
    usememorydomain = function(_) end,
    read_u8 = function(addr) return ram[addr] or 0 end,
    write_u8 = function(addr, val) ram[addr] = val % 256 end,
    read_u16_le = function(addr) return (ram[addr] or 0) + (ram[addr + 1] or 0) * 256 end,
    read_u32_le = function(addr) return read_u32_ram(addr) end,
    write_u32_le = function(addr, val) write_u32_ram(addr, val) end,
}

console = { log = function(_) end }

local frames = 0
local start_time = os.time()
local signaled_stage1 = false
emu = {
    frameadvance = function()
        frames = frames + 1
        if frames == 2 then
            -- While Python is stopped, ZERO stale RX bytes or stale roomCode may leak into reset ROM!
            assert(read_u32_ram(0x0030) == 0, "stale txReadIdx leaked while bridge stopped!")
            assert(read_u32_ram(0x0034) == 0, "stale rxWriteIdx leaked while bridge stopped!")
            assert(read_cstr_ram(0x001C, 16) == "", "stale roomCode leaked while bridge stopped!")
            for i = 0, 255 do
                assert(ram[0x1060 + i] == 0, "stale 0xDE rxBuf byte leaked while bridge stopped at " .. i)
            end
            if not signaled_stage1 then
                local f = assert(io.open(stage1_path, "wb"))
                f:write("ok")
                f:close()
                signaled_stage1 = true
            end
        elseif frames > 2 then
            if file_exists(bridge_ready_path) then
                -- After fresh Python bridge attaches, resets indices, writes RELAY_STATUS(1,0,1), and acks sessionGen=2:
                local rx_w = read_u32_ram(0x0034)
                if rx_w > 0 then
                    assert(read_u32_ram(0x0058) == 2, "bridgeAckGen ~= 2 in ROM!")
                    assert(read_cstr_ram(0x001C, 16) == "fresh-room", "roomCode ~= fresh-room in ROM!")
                    assert(read_u32_ram(0x0030) == 0, "txReadIdx ~= 0 in ROM!")
                    -- First frame at rxBuf[0..12] must be fresh SL_PKT_RELAY_STATUS (magic 0x4C, 0x53, type 7)
                    assert(rx_w == 12, "expected exact 12-byte RELAY_STATUS frame, got rxWriteIdx=" .. rx_w)
                    assert(ram[0x1060] == 0x4C and ram[0x1061] == 0x53 and ram[0x1062] == 7, "fresh RELAY_STATUS missing!")
                    -- Remaining rxBuf[12..255] MUST still be 0 (ZERO 0xDE stale bytes leaked!)
                    for i = 12, 255 do
                        assert(ram[0x1060 + i] == 0, "stale 0xDE rxBuf leaked into reset ROM at offset " .. i)
                    end
                    os.exit(0)
                end
            end
            -- Keep verifying no stale 0xDE byte ever appears before ack!
            for i = 12, 255 do
                assert(ram[0x1060 + i] == 0, "stale 0xDE byte leaked at frame " .. frames)
            end
            if (os.time() - start_time) >= 5 then
                error("Timed out waiting for fresh Python bridge ack")
            end
        end
    end
}

dofile(script_path)
"""
        harness_path = self.tmp / "lua_t12_harness.lua"
        harness_path.write_text(harness, encoding="utf-8")
        env = dict(os.environ)
        env["SOULLINK_MAILBOX_FILE"] = str(mb_file)

        proc = await asyncio.create_subprocess_exec(
            lua_bin,
            str(harness_path),
            str(lua_script),
            str(mb_file),
            str(stage1_done),
            str(bridge_ready),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        fresh_bridge: Optional[SoulLinkBridge] = None
        try:
            # Wait for Lua to publish sessionGen=2 and verify zero stale leaks while Python is stopped
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 3.0
            while not stage1_done.exists() and loop.time() < deadline:
                if proc.returncode is not None:
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(stage1_done.exists(), "Lua did not reach stage1")

            # Confirm file now has sessionGen=2 while bridgeAckGen is still 1 and stale indices are 128/256
            hdr_before = MailboxHeader.unpack(mb_file.read_bytes()[:SL_MAILBOX_HEADER_SIZE])
            self.assertEqual(hdr_before.session_gen, 2)
            self.assertEqual(hdr_before.bridge_ack_gen, 1)
            self.assertEqual(hdr_before.tx_read_idx, 128)
            self.assertEqual(hdr_before.rx_write_idx, 256)

            # Now launch a BRAND-NEW Python bridge (never saw sessionGen=1!) attaching for the first time
            fresh_bridge = SoulLinkBridge(
                backend=MmapFileBackend(mb_file),
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="fresh-room",
                poll_interval=0.005,
            )
            await fresh_bridge.start()

            # Wait for fresh_bridge to attach, reset both indices, publish bridgeAckGen=2, and flush RELAY_STATUS(1,0,1)
            deadline = loop.time() + 3.0
            while loop.time() < deadline:
                hdr_now = MailboxHeader.unpack(mb_file.read_bytes()[:SL_MAILBOX_HEADER_SIZE])
                if hdr_now.bridge_ack_gen == 2 and hdr_now.rx_write_idx == 12:
                    break
                await asyncio.sleep(0.01)

            hdr_after = MailboxHeader.unpack(mb_file.read_bytes()[:SL_MAILBOX_HEADER_SIZE])
            self.assertEqual(hdr_after.bridge_ack_gen, 2)
            self.assertEqual(hdr_after.tx_read_idx, 0)
            self.assertEqual(hdr_after.rx_write_idx, 12)
            self.assertEqual(hdr_after.room_code, "fresh-room")

            # Signal Lua to check that ONLY the 12-byte fresh frame was copied and ZERO 0xDE bytes leaked!
            bridge_ready.write_text("go", encoding="utf-8")
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            self.assertEqual(
                proc.returncode,
                0,
                f"Thread #12 Lua harness failed (rc={proc.returncode}):\nstdout:\n{stdout.decode()}\nstderr:\n{stderr.decode()}",
            )
        finally:
            if fresh_bridge is not None:
                await fresh_bridge.stop()
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    async def test_relay_writer_drain_timeout_aborts_transport_and_releases_room_slot(self) -> None:
        """Round 2 Thread #13: _writer_loop drain() timeout calls transport.abort(), unblocking reader & freeing room slot."""
        class _AbortWakingTransport:
            def __init__(self, reader: asyncio.StreamReader) -> None:
                self.aborted = False
                self._reader = reader

            def abort(self) -> None:
                self.aborted = True
                # Mirror asyncio socket transport.abort(): immediately unblock pending reads!
                if not self._reader.at_eof():
                    self._reader.feed_eof()

        class _StalledDrainWriter:
            def __init__(self, loop: asyncio.AbstractEventLoop, reader: asyncio.StreamReader) -> None:
                self.transport = _AbortWakingTransport(reader)
                self.closed = False
                self._hang_drain: asyncio.Future[None] = loop.create_future()

            def get_extra_info(self, name: str, default=None):
                if name == "peername":
                    return ("127.0.0.1", 54321)
                return default

            def write(self, data: bytes) -> None:
                pass

            async def drain(self) -> None:
                await self._hang_drain

            def close(self) -> None:
                # Deliberately do NOT feed_eof() on graceful close() — simulating a half-open peer
                # whose read side stays blocked unless transport.abort() is called!
                self.closed = True

            async def wait_closed(self) -> None:
                return None

        relay = SoulLinkRelayServer(
            host="127.0.0.1",
            port=0,
            max_room_size=2,
            write_timeout=0.1,
            close_timeout=0.1,
        )
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader()
        # Feed initial HANDSHAKE so client joins "timeout-room" (which triggers _broadcast_room_status -> drain()),
        # then leave reader open without EOF so _client_loop blocks in read_framed_packet()!
        reader.feed_data(pack_packet(HandshakePayload(trainer_id=0x77770001, room_code="timeout-room"), seq=1))
        writer = _StalledDrainWriter(loop, reader)

        t0 = loop.time()
        await asyncio.wait_for(
            relay._client_loop(reader, writer),  # type: ignore[arg-type]
            timeout=2.0,
        )
        elapsed = loop.time() - t0

        self.assertLess(elapsed, 0.8)
        self.assertTrue(writer.closed)
        self.assertTrue(writer.transport.aborted)
        # Room slot MUST be released promptly!
        self.assertNotIn("timeout-room", relay.rooms_snapshot)
        self.assertEqual(len(relay._clients), 0)

    async def test_replaced_client_with_buffered_handshake_never_leaks_ghost_occupant(self) -> None:
        """Round 2 Thread #14: replaced client with buffered HANDSHAKE breaks immediately after read_framed_packet()."""
        class _ControlledReader:
            """StreamReader-like double yielding frame 1, then gating frame 2 until replacement occurs."""

            def __init__(self, first_frame: bytes, second_frame: bytes) -> None:
                self._buf = bytearray(first_frame)
                self._second_frame = second_frame
                self.waiting_second = asyncio.Event()
                self.release_second = asyncio.Event()
                self._fed_second = False

            async def readexactly(self, n: int) -> bytes:
                while len(self._buf) < n:
                    if not self._fed_second:
                        self.waiting_second.set()
                        await self.release_second.wait()
                        self._buf.extend(self._second_frame)
                        self._fed_second = True
                    else:
                        partial = bytes(self._buf)
                        self._buf.clear()
                        raise asyncio.IncompleteReadError(partial, n)
                out = bytes(self._buf[:n])
                del self._buf[:n]
                return out

        class _SimpleTransport:
            def __init__(self) -> None:
                self.aborted = False

            def abort(self) -> None:
                self.aborted = True

        class _SimpleWriter:
            def __init__(self, port: int) -> None:
                self._port = port
                self.transport = _SimpleTransport()
                self.closed = False

            def get_extra_info(self, name: str, default=None):
                if name == "peername":
                    return ("127.0.0.1", self._port)
                return default

            def write(self, data: bytes) -> None:
                pass

            async def drain(self) -> None:
                pass

            def close(self) -> None:
                self.closed = True

            async def wait_closed(self) -> None:
                return None

        relay = SoulLinkRelayServer(host="127.0.0.1", port=0, max_room_size=2, close_timeout=0.1)

        hs_orig = pack_packet(HandshakePayload(trainer_id=0xDEAD0001, room_code="orig-room"), seq=1)
        hs_ghost = pack_packet(HandshakePayload(trainer_id=0xDEAD0001, room_code="ghost-room"), seq=2)

        reader_stale = _ControlledReader(hs_orig, hs_ghost)
        writer_stale = _SimpleWriter(50001)
        stale_task = asyncio.create_task(relay._client_loop(reader_stale, writer_stale))  # type: ignore[arg-type]

        # Wait until stale client joined "orig-room" and is suspended inside read_framed_packet() for frame 2
        await asyncio.wait_for(reader_stale.waiting_second.wait(), timeout=1.0)
        self.assertEqual(relay.rooms_snapshot.get("orig-room"), 1)

        # Now a replacement client with the SAME trainerId joins "orig-room"
        reader_new = asyncio.StreamReader()
        reader_new.feed_data(pack_packet(HandshakePayload(trainer_id=0xDEAD0001, room_code="orig-room"), seq=1))
        writer_new = _SimpleWriter(50002)
        new_task = asyncio.create_task(relay._client_loop(reader_new, writer_new))  # type: ignore[arg-type]

        try:
            # Wait for replacement to mark stale.replaced = True and stale.closed = True
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 1.0
            while not writer_stale.closed and loop.time() < deadline:
                await asyncio.sleep(0.005)
            self.assertTrue(writer_stale.closed)

            # Now release the buffered HANDSHAKE("ghost-room") from reader_stale!
            reader_stale.release_second.set()
            await asyncio.wait_for(stale_task, timeout=1.0)

            # Stale client MUST have exited immediately without joining "ghost-room"!
            self.assertNotIn("ghost-room", relay.rooms_snapshot)
            self.assertEqual(relay.rooms_snapshot.get("orig-room"), 1)
            self.assertEqual(len(relay._clients), 1)
        finally:
            reader_new.feed_eof()
            await asyncio.wait_for(new_task, timeout=1.0)
            if not stale_task.done():
                stale_task.cancel()
                try:
                    await stale_task
                except asyncio.CancelledError:
                    pass

    async def test_rom_new_game_session_gen_reset_tears_down_old_relay_tcp_connection(self) -> None:
        """Round 3 Thread #8: ROM bumping sessionGen (New Game) tears down old relay TCP socket so old-partner frames never leak."""
        rom_a, rom_b, bridge_a, bridge_b = self._make_pair(room="r3-t8-old")
        try:
            await bridge_a.start()
            await bridge_b.start()
            await tick_until(
                [rom_a, rom_b],
                lambda: rom_a.partner_online and rom_b.partner_online,
            )
            self.assertEqual(self.server.rooms_snapshot.get("r3-t8-old"), 2)
            orig_writer = bridge_a._writer
            self.assertIsNotNone(orig_writer)

            # ROM A starts a New Game (SoulLink_OnNewGame): bumps sessionGen 1->2 and sets save_loaded=False
            rom_a.start_new_game(preserve_bridge_fields=True)
            rom_a.received_packets.clear()

            # Wait for Bridge A to detect sessionGen=2, ack bridgeAckGen=2, tear down orig_writer,
            # reconnect on a fresh un-handshaked TCP socket, and for ROM B to see partner offline!
            await tick_until(
                [rom_a, rom_b],
                lambda: (
                    rom_a._read_u32(SL_MB_OFF_BRIDGE_ACK_GEN) == 2
                    and bridge_a._writer is not None
                    and bridge_a._writer is not orig_writer
                    and bridge_a.relay_connected
                    and not bridge_a.partner_online
                    and not rom_b.partner_online
                    and self.server.rooms_snapshot.get("r3-t8-old") == 1
                ),
                timeout=4.0,
            )

            # While ROM A is STILL in the New Game intro (save_loaded=False), old Partner B emits catches!
            pid_old_partner_intro = 0xB8000001
            rom_b.catch_mon(
                SoulLinkMonRecord(
                    personality=pid_old_partner_intro,
                    ot_id=rom_b.trainer_id,
                    species=16,
                    met_location=29,
                    hp=16,
                    max_hp=16,
                    level=3,
                )
            )
            # Tick both ROMs for a while so any mistakenly forwarded frames would arrive
            for _ in range(20):
                rom_a.tick()
                rom_b.tick()
                await asyncio.sleep(0.01)

            # Inspect every unread frame in ROM A's rxBuf AND bridge_a._rx_pending:
            # ZERO partner packets (MON_EVENT / PARTY_UPDATE / HANDSHAKE / FULL_SNAPSHOT) may exist!
            rx_frames = rom_a._drain_rx_frames() + list(bridge_a._rx_pending)
            for frame in rx_frames:
                hdr, payload = unpack_packet(frame)
                self.assertEqual(
                    hdr.pkt_type,
                    SL_PKT_RELAY_STATUS,
                    f"Old-partner packet leaked into New Game session: {hdr} {payload}",
                )
                self.assertIsInstance(payload, RelayStatusPayload)
                assert isinstance(payload, RelayStatusPayload)
                self.assertEqual(payload.partner_online, 0)
            self.assertNotIn(pid_old_partner_intro, rom_a.partner_roster)
        finally:
            await bridge_a.stop()
            await bridge_b.stop()
            rom_a.close()
            rom_b.close()

    async def test_bridge_without_room_clears_stale_mmap_room_code_on_reset(self) -> None:
        """Round 3 Thread #9: bridge without --room clears stale mmap roomCode BEFORE bridgeAckGen so ROM's save room stays intact."""
        # --- Part A: Direct write-order verification + same-session preservation ---
        mb_path = self.tmp / "r3_t9_direct.bin"
        stale_hdr = MailboxHeader(
            rom_heartbeat=50,
            bridge_heartbeat=40,
            bridge_flags=SL_BRIDGE_FLAG_RELAY_CONNECTED,
            rom_flags=SL_ROM_FLAG_SAVE_LOADED,
            room_code="room-A",
            tx_write_idx=0,
            tx_read_idx=64,
            rx_write_idx=128,
            rx_read_idx=0,
            session_gen=2,       # ROM reset to sessionGen=2
            bridge_ack_gen=1,    # File still has old bridgeAckGen=1 + stale "room-A"
        )
        blob = bytearray(SL_MAILBOX_TOTAL_SIZE)
        blob[:SL_MAILBOX_HEADER_SIZE] = stale_hdr.pack()
        mb_path.write_bytes(bytes(blob))

        class _RecordingMmapBackend(MmapFileBackend):
            def __init__(self, path: Path) -> None:
                super().__init__(path)
                self.writes: list[tuple[int, bytes]] = []

            def write_bytes(self, offset: int, data: bytes) -> None:
                self.writes.append((offset, data))
                super().write_bytes(offset, data)

        backend = _RecordingMmapBackend(mb_path)
        self.addCleanup(backend.detach)
        bridge = SoulLinkBridge(
            backend=backend,
            relay_host="127.0.0.1",
            relay_port=self.port,
            room=None,  # --room NOT supplied!
            poll_interval=0.005,
        )
        self.assertTrue(backend.attach())
        self.assertTrue(bridge._on_attach())

        # roomCode MUST be cleared to 16 NUL bytes STRICTLY BEFORE bridgeAckGen=2 was written!
        room_clear_indices = [
            i
            for i, (off, data) in enumerate(backend.writes)
            if off == SL_MB_OFF_ROOM_CODE and data == b"\x00" * SL_ROOM_CODE_LEN
        ]
        ack_gen_indices = [
            i
            for i, (off, data) in enumerate(backend.writes)
            if off == SL_MB_OFF_BRIDGE_ACK_GEN and struct.unpack("<I", data)[0] == 2
        ]
        self.assertEqual(len(room_clear_indices), 1)
        self.assertEqual(len(ack_gen_indices), 1)
        self.assertLess(room_clear_indices[0], ack_gen_indices[0])

        hdr_after_reset = backend.read_header()
        self.assertEqual(hdr_after_reset.room_code, "")
        self.assertEqual(hdr_after_reset.bridge_ack_gen, 2)
        self.assertEqual(hdr_after_reset.tx_read_idx, 0)
        self.assertEqual(hdr_after_reset.rx_write_idx, 0)

        # Same-session reattachment (bridgeAckGen == sessionGen) without --room MUST leave roomCode unchanged!
        backend.write_room_code("room-B")
        backend.detach()

        backend_same = MmapFileBackend(mb_path)
        self.addCleanup(backend_same.detach)
        bridge_same = SoulLinkBridge(
            backend=backend_same,
            relay_host="127.0.0.1",
            relay_port=self.port,
            room=None,
            poll_interval=0.005,
        )
        self.assertTrue(backend_same.attach())
        self.assertFalse(bridge_same._on_attach())
        self.assertEqual(backend_same.read_header().room_code, "room-B")
        backend_same.detach()

        # --- Part B: Full emu_bridge.lua + live bridge integration (room-B save preserved) ---
        lua_bin = shutil.which("lua")
        if lua_bin is None:
            return

        lua_script = Path(__file__).resolve().parent / "emu_bridge.lua"
        lua_mb_file = self.tmp / "r3_t9_lua_mb.bin"
        stage1_done = self.tmp / "r3_t9_stage1.ready"
        bridge_ready = self.tmp / "r3_t9_bridge.ready"

        old_file_hdr = MailboxHeader(
            rom_heartbeat=90,
            bridge_heartbeat=70,
            bridge_flags=SL_BRIDGE_FLAG_RELAY_CONNECTED,
            rom_flags=SL_ROM_FLAG_SAVE_LOADED,
            room_code="room-A",
            tx_write_idx=64,
            tx_read_idx=64,
            rx_write_idx=128,
            rx_read_idx=128,
            session_gen=1,
            bridge_ack_gen=1,
        )
        lua_blob = bytearray(SL_MAILBOX_TOTAL_SIZE)
        lua_blob[:SL_MAILBOX_HEADER_SIZE] = old_file_hdr.pack()
        lua_mb_file.write_bytes(bytes(lua_blob))

        harness = r"""
local script_path = arg[1]
local mb_path = arg[2]
local stage1_path = arg[3]
local bridge_ready_path = arg[4]

local ram = {}
for i = 0, 0x3000 do ram[i] = 0 end

local function write_u32_ram(addr, v)
    ram[addr] = v % 256
    ram[addr + 1] = math.floor(v / 256) % 256
    ram[addr + 2] = math.floor(v / 65536) % 256
    ram[addr + 3] = math.floor(v / 16777216) % 256
end

local function write_u16_ram(addr, v)
    ram[addr] = v % 256
    ram[addr + 1] = math.floor(v / 256) % 256
end

local function write_cstr_ram(addr, s, maxlen)
    for i = 0, maxlen - 1 do
        ram[addr + i] = (i < #s) and string.byte(s, i + 1) or 0
    end
end

local function read_u32_ram(addr)
    return (ram[addr] or 0)
        + (ram[addr + 1] or 0) * 256
        + (ram[addr + 2] or 0) * 65536
        + (ram[addr + 3] or 0) * 16777216
end

local function read_cstr_ram(addr, maxlen)
    local out = {}
    for i = 0, maxlen - 1 do
        local b = ram[addr + i] or 0
        if b == 0 then break end
        out[#out + 1] = string.char(b)
    end
    return table.concat(out)
end

local function file_exists(path)
    local f = io.open(path, "rb")
    if f then f:close(); return true end
    return false
end

-- Fresh ROM save belonging to "room-B" at sessionGen=2!
write_u32_ram(0x0000, 0x424D4C53)
write_u32_ram(0x0004, 0x3130584F)
write_u16_ram(0x0008, 1)
write_u16_ram(0x000A, 4096)
write_u32_ram(0x000C, 1)
write_u32_ram(0x0018, 1)
write_cstr_ram(0x001C, "room-B", 16)
write_u32_ram(0x0054, 2)

memory = {
    usememorydomain = function(_) end,
    read_u8 = function(addr) return ram[addr] or 0 end,
    write_u8 = function(addr, val) ram[addr] = val % 256 end,
    read_u16_le = function(addr) return (ram[addr] or 0) + (ram[addr + 1] or 0) * 256 end,
    read_u32_le = function(addr) return read_u32_ram(addr) end,
    write_u32_le = function(addr, val) write_u32_ram(addr, val) end,
}

console = { log = function(_) end }

local frames = 0
local start_time = os.time()
local signaled = false
emu = {
    frameadvance = function()
        frames = frames + 1
        assert(read_cstr_ram(0x001C, 16) == "room-B", "ROM room-B was clobbered to: " .. read_cstr_ram(0x001C, 16))
        if frames == 2 and not signaled then
            local f = assert(io.open(stage1_path, "wb"))
            f:write("ok")
            f:close()
            signaled = true
        elseif frames > 2 and file_exists(bridge_ready_path) then
            if read_u32_ram(0x0058) == 2 then
                assert(read_cstr_ram(0x001C, 16) == "room-B", "ROM room-B overwritten after ack!")
                os.exit(0)
            end
        end
        if (os.time() - start_time) >= 5 then
            error("Timed out waiting for bridgeAckGen=2")
        end
    end
}

dofile(script_path)
"""
        harness_path = self.tmp / "r3_t9_harness.lua"
        harness_path.write_text(harness, encoding="utf-8")
        env = dict(os.environ)
        env["SOULLINK_MAILBOX_FILE"] = str(lua_mb_file)

        proc = await asyncio.create_subprocess_exec(
            lua_bin,
            str(harness_path),
            str(lua_script),
            str(lua_mb_file),
            str(stage1_done),
            str(bridge_ready),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        no_room_bridge: Optional[SoulLinkBridge] = None
        try:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 3.0
            while not stage1_done.exists() and loop.time() < deadline:
                if proc.returncode is not None:
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(stage1_done.exists(), "Lua did not reach stage1")

            no_room_bridge = SoulLinkBridge(
                backend=MmapFileBackend(lua_mb_file),
                relay_host="127.0.0.1",
                relay_port=self.port,
                room=None,
                poll_interval=0.005,
            )
            await no_room_bridge.start()

            deadline = loop.time() + 3.0
            while loop.time() < deadline:
                hdr_now = MailboxHeader.unpack(lua_mb_file.read_bytes()[:SL_MAILBOX_HEADER_SIZE])
                if hdr_now.bridge_ack_gen == 2:
                    break
                await asyncio.sleep(0.01)

            hdr_final = MailboxHeader.unpack(lua_mb_file.read_bytes()[:SL_MAILBOX_HEADER_SIZE])
            self.assertEqual(hdr_final.bridge_ack_gen, 2)
            self.assertEqual(hdr_final.room_code, "")

            bridge_ready.write_text("go", encoding="utf-8")
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            self.assertEqual(
                proc.returncode,
                0,
                f"Thread #9 Lua harness failed (rc={proc.returncode}):\nstdout:\n{stdout.decode()}\nstderr:\n{stderr.decode()}",
            )
        finally:
            if no_room_bridge is not None:
                await no_room_bridge.stop()
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    async def test_room_change_fences_and_discards_stale_old_room_tx_until_new_handshake(self) -> None:
        """Round 3 Thread #10: paused ROM with queued room-A TX + bridge --room B discards stale TX and waits for fresh room-B HANDSHAKE."""
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "r3_t10_mb_a.bin",
            save_path=self.tmp / "r3_t10_save_a.json",
            trainer_id=0xA3000001,
            trainer_name="GOLD",
            room_code="room-A",
        )
        rom_pa = SimulatedRomInstance(
            mailbox_path=self.tmp / "r3_t10_mb_pa.bin",
            save_path=self.tmp / "r3_t10_save_pa.json",
            trainer_id=0xA3000002,
            trainer_name="SILVER",
            room_code="room-A",
        )
        rom_pb = SimulatedRomInstance(
            mailbox_path=self.tmp / "r3_t10_mb_pb.bin",
            save_path=self.tmp / "r3_t10_save_pb.json",
            trainer_id=0xB3000002,
            trainer_name="KRIS",
            room_code="room-B",
        )
        pid_b_starter = 0xBB300001
        rom_pb.add_initial_starter(
            SoulLinkMonRecord(
                personality=pid_b_starter,
                ot_id=rom_pb.trainer_id,
                species=155,
                met_location=126,
                hp=20,
                max_hp=20,
                level=5,
                location=SL_LOC_PARTY,
            )
        )

        bridge_a1 = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "r3_t10_mb_a.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="room-A",
            poll_interval=0.005,
        )
        bridge_pa = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "r3_t10_mb_pa.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="room-A",
            poll_interval=0.005,
        )
        bridge_pb = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "r3_t10_mb_pb.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="room-B",
            poll_interval=0.005,
        )
        bridge_a2: Optional[SoulLinkBridge] = None
        try:
            await bridge_a1.start()
            await bridge_pa.start()
            await bridge_pb.start()
            await tick_until(
                [rom_a, rom_pa, rom_pb],
                lambda: (
                    rom_a.partner_online
                    and rom_pa.partner_online
                    and self.server.rooms_snapshot.get("room-B") == 1
                ),
            )

            # Stop bridge_a1 while Partner A stays online in room-A.
            await bridge_a1.stop()
            await tick_until([rom_pa], lambda: not rom_pa.partner_online, timeout=3.0)
            self.assertEqual(self.server.rooms_snapshot.get("room-A"), 1)

            # ROM A is paused (still on room-A) with a stale room-A HANDSHAKE + room-A MON_EVENT queued in txBuf!
            pid_stale_tx = 0xAA300099
            rom_a._send_handshake()
            rom_a.catch_mon(
                SoulLinkMonRecord(
                    personality=pid_stale_tx,
                    ot_id=rom_a.trainer_id,
                    species=19,
                    met_location=29,
                    hp=14,
                    max_hp=14,
                    level=2,
                )
            )
            tx_write_stale = rom_a._read_u32(SL_MB_OFF_TX_WRITE_IDX)
            self.assertGreater(
                ring_used(tx_write_stale, rom_a._read_u32(SL_MB_OFF_TX_READ_IDX)),
                0,
            )

            # Start bridge_a2 with --room room-B while ROM A is STILL paused!
            bridge_a2 = SoulLinkBridge(
                backend=MmapFileBackend(self.tmp / "r3_t10_mb_a.bin"),
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="room-B",
                poll_interval=0.005,
            )
            await bridge_a2.start()

            # Wait for bridge_a2 to connect to relay and discard ALL stale room-A TX frames!
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 3.0
            while loop.time() < deadline:
                rom_pa.tick()
                if (
                    bridge_a2.relay_connected
                    and rom_a._read_u32(SL_MB_OFF_TX_READ_IDX) == tx_write_stale
                ):
                    break
                await asyncio.sleep(0.01)

            self.assertEqual(rom_a._read_u32(SL_MB_OFF_TX_READ_IDX), tx_write_stale)
            # Bridge A2 MUST still be fenced awaiting fresh room-B HANDSHAKE and MUST NEVER have joined room-A!
            self.assertEqual(bridge_a2._awaiting_room_handshake, "room-B")
            self.assertEqual(self.server.rooms_snapshot.get("room-A"), 1)
            self.assertFalse(rom_pa.partner_online)
            self.assertNotIn(pid_stale_tx, rom_pa.partner_roster)

            # Now unpause ROM A -> it observes room-B, flushes RX, sends fresh HANDSHAKE("room-B"),
            # lifts the fence, and syncs cleanly with Partner B!
            await tick_until(
                [rom_a, rom_pa, rom_pb],
                lambda: (
                    bridge_a2._awaiting_room_handshake is None
                    and rom_a.partner_online
                    and rom_a.partner_trainer_id == rom_pb.trainer_id
                    and pid_b_starter in rom_a.partner_roster
                ),
                timeout=4.0,
            )
            self.assertFalse(rom_pa.partner_online)
            self.assertNotIn(pid_stale_tx, rom_pa.partner_roster)
            self.assertEqual(self.server.rooms_snapshot.get("room-A"), 1)
            self.assertEqual(self.server.rooms_snapshot.get("room-B"), 2)
        finally:
            await bridge_a1.stop()
            if bridge_a2 is not None:
                await bridge_a2.stop()
            await bridge_pa.stop()
            await bridge_pb.stop()
            rom_a.close()
            rom_pa.close()
            rom_pb.close()

        # --- Part B: Fresh target-room HANDSHAKE is preserved (NOT discarded) while _relay_connected is False ---
        rom_off = SimulatedRomInstance(
            mailbox_path=self.tmp / "r3_t10_off_mb.bin",
            save_path=self.tmp / "r3_t10_off_save.json",
            trainer_id=0xA3100001,
            trainer_name="ETHAN",
            room_code="room-A",
        )
        backend_off = MmapFileBackend(self.tmp / "r3_t10_off_mb.bin")
        self.addCleanup(backend_off.detach)
        try:
            # Mark bridgeAckGen == sessionGen so _on_attach treats this as a room switch on active session
            rom_off._write_u32(SL_MB_OFF_BRIDGE_ACK_GEN, rom_off.session_gen)
            # Queue stale room-A HANDSHAKE, stale MON_EVENT, AND then a fresh room-B HANDSHAKE!
            rom_off._send_handshake()
            rom_off._send_packet(
                MonEventPayload(
                    event_seq=1,
                    event_type=SL_EVENT_CAUGHT,
                    revision=1,
                    mon=SoulLinkMonRecord(personality=0x12345678, ot_id=rom_off.trainer_id, species=16),
                ),
                SL_PKT_MON_EVENT,
            )
            tx_after_stale = rom_off._read_u32(SL_MB_OFF_TX_WRITE_IDX)
            rom_off._send_packet(
                HandshakePayload(trainer_id=rom_off.trainer_id, room_code="room-B"),
                SL_PKT_HANDSHAKE,
            )
            tx_after_fresh = rom_off._read_u32(SL_MB_OFF_TX_WRITE_IDX)
            self.assertGreater(tx_after_fresh, tx_after_stale)

            bridge_off = SoulLinkBridge(
                backend=backend_off,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="room-B",
            )
            self.assertTrue(backend_off.attach())
            bridge_off._on_attach()
            self.assertEqual(bridge_off._awaiting_room_handshake, "room-B")
            self.assertFalse(bridge_off.relay_connected)

            # Drain while disconnected: MUST discard stale room-A frames up to tx_after_stale,
            # and MUST stop before (preserve!) the fresh room-B HANDSHAKE!
            forwarded = await bridge_off._drain_tx_from_mailbox()
            self.assertEqual(forwarded, 0)
            self.assertEqual(backend_off.read_u32(SL_MB_OFF_TX_READ_IDX), tx_after_stale)
            self.assertEqual(bridge_off._awaiting_room_handshake, "room-B")
        finally:
            backend_off.detach()
            rom_off.close()

    async def test_running_rom_room_switch_never_rewinds_rx_write_idx_and_holds_new_rx(self) -> None:
        """Round 3 Thread #11: running ROM advancing rxReadIdx during room switch never sees rxWriteIdx rewound or premature new RX."""
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "r3_t11_mb_a.bin",
            save_path=self.tmp / "r3_t11_save_a.json",
            trainer_id=0xA4000001,
            trainer_name="GOLD",
            room_code="room-A",
        )
        backend = MmapFileBackend(self.tmp / "r3_t11_mb_a.bin")
        self.addCleanup(backend.detach)
        try:
            # Simulate active session on room-A with 160 bytes of unread old-room RX data (rxRead=40, rxWrite=200)
            rom_a._write_u32(SL_MB_OFF_BRIDGE_ACK_GEN, rom_a.session_gen)
            rom_a._write_u32(SL_MB_OFF_RX_READ_IDX, 40)
            rom_a._write_u32(SL_MB_OFF_RX_WRITE_IDX, 200)

            # Wrap backend to simulate a RUNNING ROM concurrently advancing rxReadIdx from 40 -> 120
            # right during _on_attach()!
            class _ConcurrentRomBackend(MmapFileBackend):
                def __init__(self, path: Path, rom: SimulatedRomInstance) -> None:
                    super().__init__(path)
                    self._rom = rom
                    self.rx_write_history: list[int] = []

                def write_bytes(self, offset: int, data: bytes) -> None:
                    if offset == SL_MB_OFF_ROOM_CODE:
                        # Running ROM consumes more old RX right as bridge switches roomCode!
                        self._rom._write_u32(SL_MB_OFF_RX_READ_IDX, 120)
                    elif offset == SL_MB_OFF_RX_WRITE_IDX:
                        self.rx_write_history.append(struct.unpack("<I", data)[0])
                    super().write_bytes(offset, data)

            conc_backend = _ConcurrentRomBackend(self.tmp / "r3_t11_mb_a.bin", rom_a)
            self.addCleanup(conc_backend.detach)
            bridge = SoulLinkBridge(
                backend=conc_backend,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="room-B",
                poll_interval=0.005,
            )
            self.assertTrue(conc_backend.attach())
            bridge._on_attach()

            # 1) rxWriteIdx MUST NEVER have been written or rewound backwards!
            self.assertEqual(conc_backend.rx_write_history, [])
            self.assertEqual(conc_backend.read_u32(SL_MB_OFF_RX_WRITE_IDX), 200)
            self.assertEqual(conc_backend.read_u32(SL_MB_OFF_RX_READ_IDX), 120)
            # Ring used MUST be valid (80 bytes), NOT a ~4016-byte wrap corruption!
            self.assertEqual(ring_used(200, 120), 80)
            self.assertEqual(bridge._awaiting_room_handshake, "room-B")

            # 2) While awaiting room-B HANDSHAKE, new-room RX frames MUST be held in _rx_pending!
            staged_frame = pack_packet(
                RelayStatusPayload(connected_to_relay=1, partner_online=1, peer_count=2),
                pkt_type=SL_PKT_RELAY_STATUS,
                seq=1,
            )
            bridge._queue_rx_frame(staged_frame)
            self.assertEqual(bridge._flush_rx_to_mailbox(), 0)
            self.assertEqual(conc_backend.read_u32(SL_MB_OFF_RX_WRITE_IDX), 200)
            self.assertEqual(len(bridge._rx_pending), 1)

            # 3) Running ROM ticks: observes room-B, flushes RX (rxReadIdx -> 200), emits HANDSHAKE("room-B")!
            conc_backend.write_u32(SL_MB_OFF_BRIDGE_FLAGS, SL_BRIDGE_FLAG_RELAY_CONNECTED)
            rom_a.tick()
            self.assertEqual(rom_a.room_code, "room-B")
            self.assertEqual(rom_a._read_u32(SL_MB_OFF_RX_READ_IDX), 200)

            # Simulate relay accepting the fresh room-B HANDSHAKE -> fence lifts and RX flushes forward from 200!
            sent_frames: list[bytes] = []

            async def _capture_send(frame: bytes) -> bool:
                sent_frames.append(frame)
                return True

            bridge._relay_connected = True
            bridge._send_tcp_frame = _capture_send  # type: ignore[method-assign]
            forwarded = await bridge._drain_tx_from_mailbox()
            self.assertEqual(forwarded, 1)
            self.assertIsNone(bridge._awaiting_room_handshake)
            self.assertEqual(len(sent_frames), 1)
            sent_hdr, sent_payload = unpack_packet(sent_frames[0])
            self.assertEqual(sent_hdr.pkt_type, SL_PKT_HANDSHAKE)
            assert isinstance(sent_payload, HandshakePayload)
            self.assertEqual(sent_payload.room_code, "room-B")

            # Now _flush_rx_to_mailbox() writes the held new-room frame strictly forward from 200 -> 200 + len!
            flushed = bridge._flush_rx_to_mailbox()
            self.assertEqual(flushed, 1)
            self.assertEqual(conc_backend.read_u32(SL_MB_OFF_RX_WRITE_IDX), 200 + len(staged_frame))
            conc_backend.detach()
        finally:
            backend.detach()
            rom_a.close()

    async def test_room_change_retried_handshake_lifts_bridge_fence(self) -> None:
        """M1: full TX ring on room change retries HANDSHAKE after drain, clearing _awaiting_room_handshake and resuming RX."""
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "m1_mb_a.bin",
            save_path=self.tmp / "m1_save_a.json",
            trainer_id=0xA5000001,
            trainer_name="GOLD",
            room_code="room-A",
        )
        backend = MmapFileBackend(self.tmp / "m1_mb_a.bin")
        self.addCleanup(backend.detach)
        try:
            # Active synced session on room-A with relay connected
            rom_a._write_u32(SL_MB_OFF_BRIDGE_ACK_GEN, rom_a.session_gen)
            rom_a._write_u32(SL_MB_OFF_BRIDGE_FLAGS, SL_BRIDGE_FLAG_RELAY_CONNECTED)
            rom_a.tick()
            self.assertEqual(rom_a.handshakes_sent, 1)

            # Fill TX ring with stale room-A frames so a 56-byte HANDSHAKE cannot fit
            filler = MonEventPayload(
                event_seq=1,
                event_type=SL_EVENT_UPDATED,
                revision=1,
                mon=SoulLinkMonRecord(personality=0x1111, ot_id=rom_a.trainer_id, species=25),
            )
            while rom_a._send_packet(filler, SL_PKT_MON_EVENT):
                pass
            tx_w = rom_a._read_u32(SL_MB_OFF_TX_WRITE_IDX)
            tx_r = rom_a._read_u32(SL_MB_OFF_TX_READ_IDX)
            self.assertLess(ring_free(tx_w, tx_r, SL_MAILBOX_RING_SIZE), SL_PKT_HEADER_SIZE + 48)

            # Reattach bridge on room-B: sets roomCode="room-B" and fences TX/RX
            bridge = SoulLinkBridge(
                backend=backend,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="room-B",
                poll_interval=0.005,
            )
            self.assertTrue(backend.attach())
            bridge._on_attach()
            self.assertEqual(bridge._awaiting_room_handshake, "room-B")

            # Stage a new-room RX frame that must stay held while fenced
            staged_rx = pack_packet(
                RelayStatusPayload(connected_to_relay=1, partner_online=1, peer_count=2),
                pkt_type=SL_PKT_RELAY_STATUS,
                seq=1,
            )
            bridge._queue_rx_frame(staged_rx)

            # Keep bridgeFlags identical (RELAY_CONNECTED) so flags do NOT change across ticks
            backend.write_u32(SL_MB_OFF_BRIDGE_FLAGS, SL_BRIDGE_FLAG_RELAY_CONNECTED)

            # Tick 1: ROM sees room-B, resets partner state, tries HANDSHAKE -> fails (TX full!), sets _handshake_pending
            rom_a.tick()
            self.assertEqual(rom_a.room_code, "room-B")
            self.assertTrue(rom_a._handshake_pending)
            self.assertEqual(rom_a.handshakes_sent, 1)
            self.assertEqual(bridge._flush_rx_to_mailbox(), 0)

            # Bridge drains and discards stale pre-switch TX frames, freeing TX ring space
            sent_frames: list[bytes] = []

            async def _capture_send(frame: bytes) -> bool:
                sent_frames.append(frame)
                return True

            bridge._relay_connected = True
            bridge._send_tcp_frame = _capture_send  # type: ignore[method-assign]
            self.assertEqual(await bridge._drain_tx_from_mailbox(), 0)
            self.assertEqual(bridge._awaiting_room_handshake, "room-B")
            self.assertEqual(sent_frames, [])

            # Tick 2: bridgeFlags and roomCode are UNCHANGED, yet ROM retries pending HANDSHAKE!
            rom_a.tick()
            self.assertFalse(rom_a._handshake_pending)
            self.assertEqual(rom_a.handshakes_sent, 2)

            # Bridge drains the retried room-B HANDSHAKE -> fence lifts and held RX flushes!
            forwarded = await bridge._drain_tx_from_mailbox()
            self.assertEqual(forwarded, 1)
            self.assertIsNone(bridge._awaiting_room_handshake)
            self.assertEqual(len(sent_frames), 1)
            hdr, payload = unpack_packet(sent_frames[0])
            self.assertEqual(hdr.pkt_type, SL_PKT_HANDSHAKE)
            assert isinstance(payload, HandshakePayload)
            self.assertEqual(payload.room_code, "room-B")

            flushed = bridge._flush_rx_to_mailbox()
            self.assertEqual(flushed, 1)
            rom_a.tick()
            self.assertTrue(rom_a.partner_online)
        finally:
            backend.detach()
            rom_a.close()

    async def test_new_game_first_save_before_bridge_ack_gen_blocks_stale_rx(self) -> None:
        """C4: New Game reaching first save before bridge ACKs new sessionGen refuses stale RX bytes."""
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "c4_mb_a.bin",
            save_path=self.tmp / "c4_save_a.json",
            trainer_id=0xA6000001,
            trainer_name="GOLD",
            room_code="room-old",
        )
        backend = MmapFileBackend(self.tmp / "c4_mb_a.bin")
        self.addCleanup(backend.detach)
        try:
            # Old session active: bridgeAckGen == sessionGen (1) and stale partner MON_EVENT sitting in rxBuf
            self.assertTrue(backend.attach())
            backend.write_u32(SL_MB_OFF_BRIDGE_ACK_GEN, rom_a.session_gen)
            backend.write_u32(
                SL_MB_OFF_BRIDGE_FLAGS,
                SL_BRIDGE_FLAG_RELAY_CONNECTED | SL_BRIDGE_FLAG_PARTNER_ONLINE,
            )
            stale_pid = 0xDEADBEEF
            stale_frame = pack_packet(
                MonEventPayload(
                    event_seq=1,
                    event_type=SL_EVENT_CAUGHT,
                    revision=1,
                    mon=SoulLinkMonRecord(personality=stale_pid, ot_id=0xBBBB0001, species=150),
                ),
                pkt_type=SL_PKT_MON_EVENT,
                seq=1,
            )
            backend.write_rx_bytes(0, stale_frame, SL_MAILBOX_RING_SIZE)
            backend.write_u32(SL_MB_OFF_RX_WRITE_IDX, len(stale_frame))

            # ROM starts New Game (bumps sessionGen 1 -> 2, zeroes rxReadIdx) while bridge is STOPPED
            rom_a.start_new_game(preserve_bridge_fields=True)
            self.assertEqual(rom_a._read_u32(SL_MB_OFF_SESSION_GEN), 2)
            self.assertEqual(rom_a._read_u32(SL_MB_OFF_BRIDGE_ACK_GEN), 1)
            self.assertEqual(rom_a._read_u32(SL_MB_OFF_RX_WRITE_IDX), len(stale_frame))

            # Player reaches FIRST SAVE before bridge restarts/ACKs sessionGen=2!
            rom_a.save_loaded = True
            rom_a.trainer_id = 0xA6000002
            rom_a.tick()
            rom_a.tick()

            # Stale RX frame MUST NOT have been consumed, and stale bridgeFlags/partner must be masked!
            self.assertEqual(rom_a._read_u32(SL_MB_OFF_RX_READ_IDX), 0)
            self.assertNotIn(stale_pid, rom_a.partner_roster)
            self.assertFalse(rom_a.relay_connected)
            self.assertFalse(rom_a.partner_online)

            # Now bridge starts up, detects sessionGen=2 != bridgeAckGen=1, clears rxWriteIdx=0, and publishes bridgeAckGen=2
            bridge = SoulLinkBridge(
                backend=backend,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="room-new",
            )
            bridge._on_attach()
            self.assertEqual(backend.read_u32(SL_MB_OFF_RX_WRITE_IDX), 0)
            self.assertEqual(backend.read_u32(SL_MB_OFF_BRIDGE_ACK_GEN), 2)
            rom_a.tick()
            self.assertEqual(rom_a.room_code, "room-new")
            self.assertNotIn(stale_pid, rom_a.partner_roster)
        finally:
            backend.detach()
            rom_a.close()

    async def test_empty_room_override_to_explicit_room_fences_stale_saved_room_tx(self) -> None:
        """Major #5: bridge with --room B after a no-room bridge (empty mailbox.roomCode) fences stale saved room-A TX."""
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "m5_mb_a.bin",
            save_path=self.tmp / "m5_save_a.json",
            trainer_id=0xA7000001,
            trainer_name="GOLD",
            room_code="room-A",
        )
        backend = MmapFileBackend(self.tmp / "m5_mb_a.bin")
        self.addCleanup(backend.detach)
        try:
            self.assertTrue(backend.attach())
            # Bridge 1 ran WITHOUT --room: bridgeAckGen == sessionGen, mailbox.roomCode == ""
            bridge_no_room = SoulLinkBridge(
                backend=backend,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room=None,
            )
            bridge_no_room._on_attach()
            self.assertEqual(backend.read_header().room_code, "")
            self.assertEqual(backend.read_header().bridge_ack_gen, rom_a.session_gen)

            # ROM queued a HANDSHAKE("room-A") + room-A MON_EVENT while mailbox.roomCode is empty
            rom_a._send_handshake()
            rom_a._send_packet(
                MonEventPayload(
                    event_seq=1,
                    event_type=SL_EVENT_CAUGHT,
                    revision=1,
                    mon=SoulLinkMonRecord(personality=0xA5001111, ot_id=rom_a.trainer_id, species=16),
                ),
                SL_PKT_MON_EVENT,
            )

            # User now starts Bridge 2 WITH --room room-B (same sessionGen, hdr.room_code == "")
            bridge_b = SoulLinkBridge(
                backend=backend,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="room-B",
            )
            bridge_b._on_attach()
            self.assertEqual(bridge_b._awaiting_room_handshake, "room-B")
            self.assertEqual(backend.read_header().room_code, "room-B")

            sent_frames: list[bytes] = []

            async def _capture_send(frame: bytes) -> bool:
                sent_frames.append(frame)
                return True

            bridge_b._relay_connected = True
            bridge_b._send_tcp_frame = _capture_send  # type: ignore[method-assign]

            # Draining MUST discard BOTH stale room-A HANDSHAKE and MON_EVENT (0 forwarded!)
            self.assertEqual(await bridge_b._drain_tx_from_mailbox(), 0)
            self.assertEqual(sent_frames, [])
            self.assertEqual(bridge_b._awaiting_room_handshake, "room-B")

            # ROM applies room-B and emits fresh HANDSHAKE("room-B") -> forwarded & confirmed!
            backend.write_u32(SL_MB_OFF_BRIDGE_FLAGS, SL_BRIDGE_FLAG_RELAY_CONNECTED)
            rom_a.tick()
            self.assertEqual(rom_a.room_code, "room-B")
            self.assertEqual(await bridge_b._drain_tx_from_mailbox(), 1)
            self.assertIsNone(bridge_b._awaiting_room_handshake)
            self.assertEqual(
                backend.read_u32(SL_MB_OFF_CONFIRMED_ROOM_TAG),
                room_confirm_tag("room-B"),
            )
            hdr, payload = unpack_packet(sent_frames[0])
            self.assertEqual(hdr.pkt_type, SL_PKT_HANDSHAKE)
            assert isinstance(payload, HandshakePayload)
            self.assertEqual(payload.room_code, "room-B")
        finally:
            backend.detach()
            rom_a.close()

    async def test_unfinished_room_switch_stays_fenced_across_bridge_restart(self) -> None:
        """Major #6: an unfinished room-A -> room-B switch keeps TX fenced across bridge restarts until ROM confirms room-B."""
        rom_a = SimulatedRomInstance(
            mailbox_path=self.tmp / "m6_mb_a.bin",
            save_path=self.tmp / "m6_save_a.json",
            trainer_id=0xA8000001,
            trainer_name="GOLD",
            room_code="room-A",
        )
        backend = MmapFileBackend(self.tmp / "m6_mb_a.bin")
        self.addCleanup(backend.detach)
        try:
            self.assertTrue(backend.attach())
            # Previous session confirmed room-A
            backend.write_u32(SL_MB_OFF_BRIDGE_ACK_GEN, rom_a.session_gen)
            backend.write_room_code("room-A")
            backend.write_u32(SL_MB_OFF_CONFIRMED_ROOM_TAG, room_confirm_tag("room-A"))

            # Bridge 1 starts with --room room-B while emulator is PAUSED:
            # writes roomCode="room-B", clears confirmedRoomTag=0, arms fence, then stops!
            bridge_1 = SoulLinkBridge(
                backend=backend,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="room-B",
            )
            bridge_1._on_attach()
            self.assertEqual(bridge_1._awaiting_room_handshake, "room-B")
            self.assertEqual(backend.read_header().room_code, "room-B")
            self.assertEqual(backend.read_u32(SL_MB_OFF_CONFIRMED_ROOM_TAG), 0)

            # Bridge 2 starts with --room room-B BEFORE emulator resumes:
            # hdr.room_code is already "room-B", but confirmedRoomTag == 0 -> MUST still fence!
            bridge_2 = SoulLinkBridge(
                backend=backend,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="room-B",
            )
            bridge_2._on_attach()
            self.assertEqual(bridge_2._awaiting_room_handshake, "room-B")

            # Emulator resumes: Lua copies pre-pause room-A HANDSHAKE + MON_EVENT to file before ROM switches
            rom_a._send_packet(
                HandshakePayload(trainer_id=rom_a.trainer_id, room_code="room-A"),
                SL_PKT_HANDSHAKE,
            )
            rom_a._send_packet(
                MonEventPayload(
                    event_seq=1,
                    event_type=SL_EVENT_CAUGHT,
                    revision=1,
                    mon=SoulLinkMonRecord(personality=0xA6001111, ot_id=rom_a.trainer_id, species=19),
                ),
                SL_PKT_MON_EVENT,
            )

            sent_frames: list[bytes] = []

            async def _capture_send(frame: bytes) -> bool:
                sent_frames.append(frame)
                return True

            bridge_2._relay_connected = True
            bridge_2._send_tcp_frame = _capture_send  # type: ignore[method-assign]
            self.assertEqual(await bridge_2._drain_tx_from_mailbox(), 0)
            self.assertEqual(sent_frames, [])
            self.assertEqual(bridge_2._awaiting_room_handshake, "room-B")

            # ROM applies room-B and emits fresh HANDSHAKE("room-B") -> forwarded & confirmed
            backend.write_u32(SL_MB_OFF_BRIDGE_FLAGS, SL_BRIDGE_FLAG_RELAY_CONNECTED)
            rom_a.tick()
            self.assertEqual(await bridge_2._drain_tx_from_mailbox(), 1)
            self.assertIsNone(bridge_2._awaiting_room_handshake)
            self.assertEqual(
                backend.read_u32(SL_MB_OFF_CONFIRMED_ROOM_TAG),
                room_confirm_tag("room-B"),
            )

            # Bridge 3 restarts with --room room-B AFTER confirmation -> legitimate same-room reattach (no fence!)
            bridge_3 = SoulLinkBridge(
                backend=backend,
                relay_host="127.0.0.1",
                relay_port=self.port,
                room="room-B",
            )
            bridge_3._on_attach()
            self.assertIsNone(bridge_3._awaiting_room_handshake)
        finally:
            backend.detach()
            rom_a.close()

    async def test_link_sync_packet_roundtrip_relay_forward_and_state_file(self) -> None:
        """Verify SL_PKT_LINK_SYNC packs, forwards through relay, and mirrors to --state-file."""
        pair = SoulLinkPair(
            local_personality=0x11112222,
            local_ot_id=0x00000064,
            partner_personality=0x33334444,
            partner_ot_id=0x000000C8,
            link_id=1,
            state=SL_PAIR_ACTIVE,
            flags=0,
        )
        excess = SoulLinkPair(
            local_personality=0,
            local_ot_id=0,
            partner_personality=0x55556666,
            partner_ot_id=0x000000C8,
            link_id=0,
            state=SL_PAIR_EXCESS_RELEASE,
            flags=0,
        )
        pkt = LinkSyncPayload(
            link_revision=3,
            leader_trainer_id=0x00000064,
            total_entries=2,
            start_index=0,
            count=2,
            flags=SL_LINK_SYNC_FLAG_INITIAL_LINK | SL_LINK_SYNC_FLAG_LAST_CHUNK,
            entries=[pair, excess],
        )
        raw = pack_packet(pkt, pkt_type=SL_PKT_LINK_SYNC, seq=7)
        hdr, decoded = unpack_packet(raw)
        self.assertEqual(hdr.pkt_type, SL_PKT_LINK_SYNC)
        self.assertIsInstance(decoded, LinkSyncPayload)
        assert isinstance(decoded, LinkSyncPayload)
        self.assertEqual(decoded.link_revision, 3)
        self.assertEqual(decoded.leader_trainer_id, 0x00000064)
        self.assertEqual(len(decoded.entries), 2)
        self.assertEqual(decoded.entries[0].local_personality, 0x11112222)
        self.assertEqual(decoded.entries[1].state, SL_PAIR_EXCESS_RELEASE)
        self.assertIn("LINK_SYNC", format_packet_summary(hdr, decoded, direction="TX"))

        # Forward through real localhost relay between two bridges and verify state_file mirror
        tmpdir = Path(self._tmpdir.name)
        state_b = tmpdir / "state_b_links.json"
        rom_a = SimulatedRomInstance(tmpdir / "link_a.bin", tmpdir / "link_a.sav", trainer_id=100, trainer_name="A")
        rom_b = SimulatedRomInstance(tmpdir / "link_b.bin", tmpdir / "link_b.sav", trainer_id=200, trainer_name="B")
        bridge_a = SoulLinkBridge(
            backend=MmapFileBackend(rom_a.mailbox_path),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="link-sync-room",
            poll_interval=0.01,
        )
        bridge_b = SoulLinkBridge(
            backend=MmapFileBackend(rom_b.mailbox_path),
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="link-sync-room",
            poll_interval=0.01,
            state_file=state_b,
        )
        await bridge_a.start()
        await bridge_b.start()
        try:
            for _ in range(150):
                rom_a.tick()
                rom_b.tick()
                if rom_a.partner_online and rom_b.partner_online:
                    break
                await asyncio.sleep(0.02)
            self.assertTrue(rom_a.partner_online and rom_b.partner_online)
            rom_a._send_packet(pkt, SL_PKT_LINK_SYNC)

            mirrored: dict = {}
            for _ in range(150):
                rom_a.tick()
                rom_b.tick()
                if state_b.exists():
                    mirrored = json.loads(state_b.read_text())
                    if mirrored.get("link_revision") == 3:
                        break
                await asyncio.sleep(0.02)
            self.assertEqual(mirrored.get("link_revision"), 3)
            self.assertEqual(len(mirrored.get("links", [])), 2)
            self.assertEqual(mirrored["links"][0]["state_name"], "ACTIVE")
            self.assertEqual(mirrored["links"][1]["state_name"], "EXCESS_RELEASE")

            # #14: Partial multi-chunk LinkSync (start=0, no LAST) must NOT overwrite committed state_b
            partial_pkt = LinkSyncPayload(
                link_revision=4,
                leader_trainer_id=0x00000064,
                total_entries=2,
                start_index=0,
                count=1,
                flags=0,  # NOT LAST!
                entries=[pair],
            )
            bridge_b.tracker.observe("RX", SoulLinkPacketHeader(pkt_type=SL_PKT_LINK_SYNC, seq=8), partial_pkt)
            after_partial = json.loads(state_b.read_text())
            self.assertEqual(after_partial["link_revision"], 3)
            self.assertEqual(len(after_partial["links"]), 2)

            # Complete chunk 2 (start=1, LAST) -> commits rev=4 atomically!
            final_pkt = LinkSyncPayload(
                link_revision=4,
                leader_trainer_id=0x00000064,
                total_entries=2,
                start_index=1,
                count=1,
                flags=SL_LINK_SYNC_FLAG_LAST_CHUNK,
                entries=[excess],
            )
            bridge_b.tracker.observe("RX", SoulLinkPacketHeader(pkt_type=SL_PKT_LINK_SYNC, seq=9), final_pkt)
            after_complete = json.loads(state_b.read_text())
            self.assertEqual(after_complete["link_revision"], 4)
            self.assertEqual(len(after_complete["links"]), 2)

            # #15: ROM reset clears link mirror cleanly
            bridge_b.tracker.reset_link_state()
            after_reset = json.loads(state_b.read_text())
            self.assertEqual(after_reset["link_revision"], 0)
            self.assertEqual(after_reset["links"], [])

            # R3-#8: Partner trainer change resets link watermark so new leader's rev=1 is accepted
            bridge_b.tracker.observe(
                "RX",
                SoulLinkPacketHeader(pkt_type=SL_PKT_HANDSHAKE, seq=10),
                HandshakePayload(trainer_id=0x00000064, local_revision=5, room_code="link-sync-room"),
            )
            bridge_b.tracker.observe("RX", SoulLinkPacketHeader(pkt_type=SL_PKT_LINK_SYNC, seq=11), pkt)
            self.assertEqual(json.loads(state_b.read_text())["link_revision"], 3)
            bridge_b.tracker.observe(
                "RX",
                SoulLinkPacketHeader(pkt_type=SL_PKT_HANDSHAKE, seq=12),
                HandshakePayload(trainer_id=0x00000099, local_revision=1, room_code="link-sync-room"),
            )
            self.assertEqual(json.loads(state_b.read_text())["link_revision"], 0)
            new_leader_pkt = LinkSyncPayload(
                link_revision=1,
                leader_trainer_id=0x00000099,
                total_entries=1,
                start_index=0,
                count=1,
                flags=SL_LINK_SYNC_FLAG_LAST_CHUNK,
                entries=[pair],
            )
            bridge_b.tracker.observe("RX", SoulLinkPacketHeader(pkt_type=SL_PKT_LINK_SYNC, seq=13), new_leader_pkt)
            self.assertEqual(json.loads(state_b.read_text())["link_revision"], 1)
        finally:
            await bridge_a.stop()
            await bridge_b.stop()
            rom_a.close()
            rom_b.close()

    async def test_issue19_reset_during_tx_copy_aborts_before_send(self) -> None:
        """Issue #19: ROM reset occurring during TX frame copy aborts before TCP send and preserves txReadIdx=0."""
        rom = SimulatedRomInstance(
            mailbox_path=self.tmp / "issue19_copy_mb.bin",
            save_path=self.tmp / "issue19_copy_save.json",
            trainer_id=0x19000001,
            trainer_name="GOLD",
            room_code="issue19-copy",
        )
        backend = MmapFileBackend(self.tmp / "issue19_copy_mb.bin")
        self.addCleanup(backend.detach)
        bridge = SoulLinkBridge(
            backend=backend,
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="issue19-copy",
        )
        try:
            self.assertTrue(backend.attach())
            bridge._on_attach()
            bridge._relay_connected = True
            rom._send_handshake()
            self.assertGreater(backend.read_u32(SL_MB_OFF_TX_WRITE_IDX), 0)

            orig_read_tx = backend.read_tx_bytes
            read_calls = 0

            def _read_tx_with_reset(read_idx: int, count: int, ring_size: int = SL_MAILBOX_RING_SIZE) -> bytes:
                nonlocal read_calls
                data = orig_read_tx(read_idx, count, ring_size)
                read_calls += 1
                # Trigger ROM reset right after full frame is copied, BEFORE TCP send
                if read_calls == 2:
                    rom.soft_reset(preserve_bridge_fields=False)
                return data

            sent_frames: list[bytes] = []

            async def _record_send(frame: bytes) -> bool:
                sent_frames.append(frame)
                return True

            backend.read_tx_bytes = _read_tx_with_reset  # type: ignore[method-assign]
            bridge._send_tcp_frame = _record_send  # type: ignore[method-assign]

            forwarded = await bridge._drain_tx_from_mailbox()
            self.assertEqual(forwarded, 0)
            self.assertEqual(sent_frames, [])
            self.assertEqual(backend.read_u32(SL_MB_OFF_TX_READ_IDX), 0)
            self.assertEqual(backend.read_u32(SL_MB_OFF_SESSION_GEN), 2)
        finally:
            backend.detach()
            rom.close()

    async def test_issue19_tx_ring_wrap_to_zero_commits_normally(self) -> None:
        """Issue #19: normal TX ring wrap where txWriteIdx lands on 0 must NOT be treated as a ROM reset."""
        rom = SimulatedRomInstance(
            mailbox_path=self.tmp / "issue19_wrap_mb.bin",
            save_path=self.tmp / "issue19_wrap_save.json",
            trainer_id=0x19000002,
            trainer_name="GOLD",
            room_code="issue19-wrap",
        )
        backend = MmapFileBackend(self.tmp / "issue19_wrap_mb.bin")
        self.addCleanup(backend.detach)
        bridge = SoulLinkBridge(
            backend=backend,
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="issue19-wrap",
        )
        try:
            self.assertTrue(backend.attach())
            bridge._on_attach()
            bridge._relay_connected = True

            # Build a 56-byte HANDSHAKE frame (8-byte header + 48-byte payload) and position
            # the TX ring at (4096 - 56) so writing a second frame wraps txWriteIdx exactly to 0!
            frame1 = pack_packet(
                HandshakePayload(trainer_id=rom.trainer_id, local_revision=1, room_code="issue19-wrap"),
                pkt_type=SL_PKT_HANDSHAKE,
                seq=1,
            )
            frame_len = len(frame1)
            start_idx = SL_MAILBOX_RING_SIZE - (2 * frame_len)
            mid_idx = SL_MAILBOX_RING_SIZE - frame_len

            # Put frame1 at [start_idx .. mid_idx)
            backend.write_bytes(SL_MAILBOX_TX_OFFSET + start_idx, frame1)
            backend.write_u32(SL_MB_OFF_TX_READ_IDX, start_idx)
            backend.write_u32(SL_MB_OFF_TX_WRITE_IDX, mid_idx)

            sent_frames: list[bytes] = []

            async def _send_and_wrap(frame: bytes) -> bool:
                sent_frames.append(frame)
                # While frame1 is in flight, ROM writes frame2 at [mid_idx .. 4096),
                # wrapping txWriteIdx cleanly from mid_idx -> 0!
                if len(sent_frames) == 1:
                    backend.write_bytes(SL_MAILBOX_TX_OFFSET + mid_idx, frame1)
                    backend.write_u32(SL_MB_OFF_TX_WRITE_IDX, 0)
                return True

            bridge._send_tcp_frame = _send_and_wrap  # type: ignore[method-assign]

            forwarded = await bridge._drain_tx_from_mailbox()
            self.assertEqual(forwarded, 1)
            self.assertEqual(len(sent_frames), 1)
            # txReadIdx MUST advance to mid_idx (NOT stay stuck at start_idx!)
            self.assertEqual(backend.read_u32(SL_MB_OFF_TX_READ_IDX), mid_idx)

            # Second drain forwards frame2 and advances txReadIdx to 0 (matching txWriteIdx=0)
            forwarded2 = await bridge._drain_tx_from_mailbox()
            self.assertEqual(forwarded2, 1)
            self.assertEqual(len(sent_frames), 2)
            self.assertEqual(backend.read_u32(SL_MB_OFF_TX_READ_IDX), 0)
            self.assertEqual(backend.read_u32(SL_MB_OFF_TX_WRITE_IDX), 0)
        finally:
            backend.detach()
            rom.close()

    async def test_issue20_silent_disconnect_updates_state_file(self) -> None:
        """Issue #20: silent disconnect on ROM reset updates --state-file to offline even if reconnect fails."""
        state_file = self.tmp / "issue20_silent.json"
        rom = SimulatedRomInstance(
            mailbox_path=self.tmp / "issue20_silent_mb.bin",
            save_path=self.tmp / "issue20_silent_save.json",
            trainer_id=0x20000001,
            trainer_name="GOLD",
            room_code="issue20-silent",
        )
        backend = MmapFileBackend(self.tmp / "issue20_silent_mb.bin")
        self.addCleanup(backend.detach)
        bridge = SoulLinkBridge(
            backend=backend,
            relay_host="127.0.0.1",
            relay_port=self.port,
            room="issue20-silent",
            state_file=state_file,
        )
        try:
            self.assertTrue(backend.attach())
            bridge._on_attach()
            # Simulate partner coming online and persisting to state_file
            bridge._inject_relay_status(connected_to_relay=1, partner_online=1, peer_count=2)
            saved_online = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertTrue(saved_online["relay_connected"])
            self.assertTrue(saved_online["partner_online"])
            self.assertEqual(saved_online["peer_count"], 2)

            # Trigger ROM reset -> _handle_rom_reset calls _disconnect_relay_connection(suppress_status=True)
            rom.soft_reset(preserve_bridge_fields=True)
            hdr = backend.read_header()
            self.assertTrue(bridge._detect_rom_reset(hdr))
            bridge._handle_rom_reset(hdr)

            saved_offline = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertFalse(saved_offline["relay_connected"])
            self.assertFalse(saved_offline["partner_online"])
            self.assertEqual(saved_offline["peer_count"], 0)
        finally:
            backend.detach()
            rom.close()

    async def test_issue20_restart_with_relay_down_clears_stale_online_state_file(self) -> None:
        """Issue #20: a state file left online by a crashed bridge goes offline when the relay is unreachable."""
        state_file = self.tmp / "issue20_restart.json"
        BridgeStateTracker(state_file=state_file).set_connection_status(True, True, 2)
        bridge = SoulLinkBridge(
            backend=MmapFileBackend(self.tmp / "issue20_missing_mb.bin"),
            relay_host="127.0.0.1",
            relay_port=self.port,
            state_file=state_file,
        )
        with mock.patch("asyncio.open_connection", side_effect=ConnectionRefusedError):
            await bridge.start()
            try:
                await tick_until(
                    [],
                    lambda: not json.loads(state_file.read_text(encoding="utf-8"))["partner_online"],
                )
            finally:
                await bridge.stop()
        saved = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertFalse(saved["relay_connected"])
        self.assertEqual(saved["peer_count"], 0)

    def test_issue20_offline_status_is_retried_after_failed_write(self) -> None:
        """Issue #20: a failed offline write must not suppress the next identical status write."""
        state_file = self.tmp / "issue20_retry.json"
        tracker = BridgeStateTracker(state_file=state_file)
        tracker.set_connection_status(True, True, 2)
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            tracker.set_connection_status(False, False, 0)
        self.assertTrue(json.loads(state_file.read_text(encoding="utf-8"))["partner_online"])
        tracker.set_connection_status(False, False, 0)
        self.assertFalse(json.loads(state_file.read_text(encoding="utf-8"))["partner_online"])

    def test_issue20_roster_and_party_distinguish_same_personality_different_ot(self) -> None:
        """Issue #20: BridgeStateTracker keys roster and matches party entries by (personality, ot_id)."""
        state_file = self.tmp / "issue20_roster.json"
        tracker = BridgeStateTracker(state_file=state_file)
        shared_pid = 0xCAFEBABE
        mon_ot1 = SoulLinkMonRecord(
            personality=shared_pid,
            ot_id=0x00010001,
            species=25,
            hp=30,
            max_hp=30,
            level=10,
            location=SL_LOC_PARTY,
        )
        mon_ot2 = SoulLinkMonRecord(
            personality=shared_pid,
            ot_id=0x00020002,
            species=133,
            hp=25,
            max_hp=25,
            level=10,
            location=SL_LOC_PARTY,
        )

        # PartyUpdatePayload with both mons sharing personality but distinct ot_id
        tracker.observe(
            "TX",
            SoulLinkPacketHeader(pkt_type=SL_PKT_PARTY_UPDATE, seq=1),
            PartyUpdatePayload(revision=1, party_count=2, party=[mon_ot1, mon_ot2]),
        )
        key1 = f"0x{shared_pid:08X}:0x{mon_ot1.ot_id:08X}"
        key2 = f"0x{shared_pid:08X}:0x{mon_ot2.ot_id:08X}"
        self.assertIn(key1, tracker.local["roster"])
        self.assertIn(key2, tracker.local["roster"])
        self.assertEqual(tracker.local["roster"][key1]["species"], 25)
        self.assertEqual(tracker.local["roster"][key2]["species"], 133)

        # MonEventPayload updating only mon_ot2 must NOT overwrite mon_ot1 in party or roster
        mon_ot2_damaged = SoulLinkMonRecord(
            personality=shared_pid,
            ot_id=0x00020002,
            species=133,
            hp=5,
            max_hp=25,
            level=11,
            location=SL_LOC_PARTY,
        )
        tracker.observe(
            "TX",
            SoulLinkPacketHeader(pkt_type=SL_PKT_MON_EVENT, seq=2),
            MonEventPayload(event_type=SL_EVENT_UPDATED, revision=2, mon=mon_ot2_damaged),
        )
        self.assertEqual(tracker.local["roster"][key1]["hp"], 30)
        self.assertEqual(tracker.local["roster"][key2]["hp"], 5)
        self.assertEqual(tracker.local["party"][0]["ot_id"], 0x00010001)
        self.assertEqual(tracker.local["party"][0]["hp"], 30)
        self.assertEqual(tracker.local["party"][1]["ot_id"], 0x00020002)
        self.assertEqual(tracker.local["party"][1]["hp"], 5)

        # FullSnapshotPayload preserves both entries under composite keys
        tracker.observe(
            "RX",
            SoulLinkPacketHeader(pkt_type=SL_PKT_FULL_SNAPSHOT, seq=3),
            FullSnapshotPayload(
                revision=1,
                total_mons=2,
                start_index=0,
                count=2,
                flags=SL_SNAPSHOT_FLAG_IS_LAST_CHUNK,
                mons=[mon_ot1, mon_ot2_damaged],
            ),
        )
        saved = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertIn(key1, saved["partner"]["roster"])
        self.assertIn(key2, saved["partner"]["roster"])
        self.assertEqual(saved["partner"]["roster"][key1]["species"], 25)
        self.assertEqual(saved["partner"]["roster"][key2]["species"], 133)

    def test_link_mirror_survives_leader_rewind_until_replacement_completes(self) -> None:
        """A same-partner rewind keeps the committed table until a whole replacement commits."""
        state_file = self.tmp / "rewind_state.json"
        tracker = BridgeStateTracker(state_file=state_file)

        def handshake(trainer_id: int, revision: int) -> None:
            tracker.observe(
                "RX",
                SoulLinkPacketHeader(pkt_type=SL_PKT_HANDSHAKE, seq=1),
                HandshakePayload(trainer_id=trainer_id, local_revision=revision, room_code="rewind-room"),
            )

        def chunk(revision: int, link_id: int, start: int = 0, total: int = 1, last: bool = True) -> None:
            tracker.observe(
                "RX",
                SoulLinkPacketHeader(pkt_type=SL_PKT_LINK_SYNC, seq=2),
                LinkSyncPayload(
                    link_revision=revision,
                    leader_trainer_id=100,
                    total_entries=total,
                    start_index=start,
                    count=1,
                    flags=SL_LINK_SYNC_FLAG_LAST_CHUNK if last else 0,
                    entries=[SoulLinkPair(link_id=link_id)],
                ),
            )

        def mirror() -> tuple[int, list[int]]:
            saved = json.loads(state_file.read_text(encoding="utf-8"))
            return saved["link_revision"], [entry["link_id"] for entry in saved["links"]]

        handshake(100, 10)
        chunk(5, link_id=1)
        self.assertEqual(mirror(), (5, [1]))

        # Ordinary same-partner reconnect: the revision guard still applies.
        handshake(100, 10)
        chunk(4, link_id=2)
        self.assertEqual(mirror(), (5, [1]))

        # A transfer staged before the rewind cannot be finished after it.
        chunk(6, link_id=2, total=2, last=False)
        handshake(100, 7)
        self.assertEqual(mirror(), (5, [1]))
        chunk(6, link_id=3, start=1, total=2)
        self.assertEqual(mirror(), (5, [1]))

        # Interrupted, out-of-order, inconsistent and short transfers.
        chunk(2, link_id=4, total=2, last=False)
        handshake(100, 7)
        self.assertEqual(mirror(), (5, [1]))
        chunk(2, link_id=5, start=1, total=3)
        chunk(2, link_id=4, total=3, last=False)
        chunk(2, link_id=5, start=2, total=3)
        chunk(2, link_id=4, total=2, last=False)
        chunk(3, link_id=5, start=1, total=2)
        chunk(2, link_id=4, total=2)
        self.assertEqual(mirror(), (5, [1]))

        # A complete replacement commits entries and lower revision together.
        chunk(2, link_id=6, total=2, last=False)
        self.assertEqual(mirror(), (5, [1]))
        chunk(2, link_id=7, start=1, total=2)
        self.assertEqual(mirror(), (2, [6, 7]))

        # The rewind is consumed: the revision guard is back.
        chunk(1, link_id=8)
        self.assertEqual(mirror(), (2, [6, 7]))

        # A partner change still clears the table at once.
        handshake(100, 6)
        handshake(200, 1)
        self.assertEqual(mirror(), (0, []))

    def test_issue20_state_file_pointing_to_directory_does_not_crash(self) -> None:
        """Issue #20: --state-file pointing to '.', '/' or an existing directory logs warning and returns False."""
        for dir_path in (".", "/", self.tmp):
            tracker = BridgeStateTracker(state_file=dir_path)
            self.assertFalse(tracker.save_json())
            # Also verify observe() handles directory state_file without raising ValueError/OSError
            tracker.observe(
                "RX",
                SoulLinkPacketHeader(pkt_type=SL_PKT_RELAY_STATUS, seq=1),
                RelayStatusPayload(connected_to_relay=1, partner_online=1, peer_count=2),
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)

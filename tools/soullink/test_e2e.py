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
import struct
import tempfile
import unittest
from typing import Callable, Optional

try:
    from .bridge import MmapFileBackend, ProcMemBackend, SoulLinkBridge
    from .protocol import (
        AckPayload,
        FullSnapshotPayload,
        HandshakePayload,
        HeartbeatPayload,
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
        SL_MB_OFF_BRIDGE_FLAGS,
        SL_MB_OFF_BRIDGE_HEARTBEAT,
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
        SL_PKT_MAGIC,
        SL_PKT_MON_EVENT,
        SL_PKT_PARTY_UPDATE,
        SL_PKT_RELAY_STATUS,
        SL_PROTO_VERSION,
        SL_RELAY_STATUS_SIZE,
        SL_ROM_FLAG_SAVE_LOADED,
        SL_ROM_FLAG_TRACKING_ACTIVE,
        SL_SNAPSHOT_FLAG_IS_LAST_CHUNK,
        SL_SNAPSHOT_MAX_COUNT,
        SoulLinkMonRecord,
        SoulLinkPacketHeader,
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
        unpack_packet,
    )
    from .relay_server import SoulLinkRelayServer
except ImportError:
    from bridge import MmapFileBackend, ProcMemBackend, SoulLinkBridge  # type: ignore[no-redef]
    from protocol import (  # type: ignore[no-redef]
        AckPayload,
        FullSnapshotPayload,
        HandshakePayload,
        HeartbeatPayload,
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
        SL_MB_OFF_BRIDGE_FLAGS,
        SL_MB_OFF_BRIDGE_HEARTBEAT,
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
        SL_PKT_MAGIC,
        SL_PKT_MON_EVENT,
        SL_PKT_PARTY_UPDATE,
        SL_PKT_RELAY_STATUS,
        SL_PROTO_VERSION,
        SL_RELAY_STATUS_SIZE,
        SL_ROM_FLAG_SAVE_LOADED,
        SL_ROM_FLAG_TRACKING_ACTIVE,
        SL_SNAPSHOT_FLAG_IS_LAST_CHUNK,
        SL_SNAPSHOT_MAX_COUNT,
        SoulLinkMonRecord,
        SoulLinkPacketHeader,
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
        unpack_packet,
    )
    from relay_server import SoulLinkRelayServer  # type: ignore[no-redef]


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
        self.relay_connected: bool = False
        self.partner_online: bool = False
        self.peer_count: int = 0
        self.received_packets: list[tuple[SoulLinkPacketHeader, object]] = []
        self._tx_seq: int = 0
        self._rom_heartbeat: int = 0
        self._handshaked_this_link: bool = False
        self._sent_handshake_to_partner: bool = False
        self._tick_counter: int = 0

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
        )
        self._mm[:SL_MAILBOX_TOTAL_SIZE] = b"\x00" * SL_MAILBOX_TOTAL_SIZE
        self._mm[:SL_MAILBOX_HEADER_SIZE] = hdr.pack()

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

    def _send_handshake(self) -> None:
        hs = HandshakePayload(
            proto_version=SL_PROTO_VERSION,
            trainer_name=self.trainer_name_words,
            local_next_event_seq=self.local_next_event_seq,
            trainer_id=self.trainer_id,
            local_revision=self.local_revision,
            partner_last_recv_seq=self.partner_last_recv_seq,
            room_code=self._effective_room_code(),
        )
        self._send_packet(hs, SL_PKT_HANDSHAKE)

    def _send_party_update(self) -> None:
        party_records = [self.local_roster[pid] for pid in self.local_party_pids if pid in self.local_roster]
        payload = PartyUpdatePayload(
            revision=self.local_revision,
            party_count=len(party_records),
            party=party_records,
        )
        self._send_packet(payload, SL_PKT_PARTY_UPDATE)

    def _send_full_snapshot(self) -> None:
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
        self._write_u32(SL_MB_OFF_LOCAL_REVISION, self.local_revision)
        self._write_u32(SL_MB_OFF_PARTNER_REVISION, self.partner_revision)
        self._write_u32(SL_MB_OFF_PARTNER_TRAINER_ID, self.partner_trainer_id)
        self._write_u16(SL_MB_OFF_LOCAL_MON_COUNT, len(self.local_roster))
        self._write_u16(SL_MB_OFF_PARTNER_MON_COUNT, len(self.partner_roster))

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

            if not self._handshaked_this_link:
                self._handshaked_this_link = True
                self._send_handshake()
            elif self.partner_online and not was_online:
                # Partner just joined/reconnected -> send fresh handshake with latest state
                self._sent_handshake_to_partner = True
                self._send_handshake()
            elif not self.partner_online:
                self._sent_handshake_to_partner = False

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
            reserved=(1, 2, 3),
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
        self.assertEqual(struct.unpack_from("<3I", raw, SL_MB_OFF_RESERVED), (1, 2, 3))

        decoded = MailboxHeader.unpack(raw)
        self.assertEqual(decoded, mb)
        self.assertTrue(decoded.is_valid())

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
            self.assertIn(f"0x{sentret_pid:08X}", saved_mirror["local"]["roster"])
            self.assertIn(f"0x{totodile_pid:08X}", saved_mirror["partner"]["roster"])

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


if __name__ == "__main__":
    unittest.main(verbosity=2)

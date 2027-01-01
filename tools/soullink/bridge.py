#!/usr/bin/env python3
"""PC RAM Mailbox Bridge & Live Inspector for PokeSoulLink.

Connects a Nintendo DS emulator's ARM9 RAM Mailbox (`SoulLinkMailbox`) to the
PokeSoulLink TCP Mini Relay server using either:
  - `ProcMemBackend`: Linux `/proc/<pid>/maps` + `/proc/<pid>/mem` auto-scan
    for melonDS / DeSmuME.
  - `MmapFileBackend`: Shared 8288-byte memory-mapped file (for BizHawk /
    DeSmuME Lua adapter `emu_bridge.lua` and deterministic automated E2E tests).

Python 3 standard library only.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import argparse
import asyncio
from collections import deque
import json
import logging
import mmap
import os
from pathlib import Path
import signal
import ssl
import struct
import sys
import time
from typing import Any, Callable, Optional

try:
    from .config import ConfigError, load_config, parse_randomizer_seed
    from .protocol import (
        FullSnapshotPayload,
        HandshakePayload,
        LinkSyncPayload,
        MailboxHeader,
        MonEventPayload,
        PartyUpdatePayload,
        ProtocolError,
        RandomizerSyncPayload,
        RelayStatusPayload,
        SL_BRIDGE_FLAG_PARTNER_ONLINE,
        SL_BRIDGE_FLAG_RAND_BAN_EARLY_HAZARDS,
        SL_BRIDGE_FLAG_RAND_BAN_LEGENDARIES,
        SL_BRIDGE_FLAG_RAND_CONFIG_PRESENT,
        SL_BRIDGE_FLAG_RAND_ITEMS,
        SL_BRIDGE_FLAG_RAND_MIN_CATCH_RATE,
        SL_BRIDGE_FLAG_RAND_SIMILAR_STRENGTH,
        SL_BRIDGE_FLAG_RAND_SYNC_SEED,
        SL_BRIDGE_FLAG_RELAY_CONNECTED,
        SL_BRIDGE_FLAG_RULE_DELETE_EXTRA,
        SL_BRIDGE_FLAG_RULE_LINKED_ENCOUNTERS,
        SL_BRIDGE_FLAG_RULE_LINKED_PARTY,
        SL_LINK_SYNC_FLAG_LAST_CHUNK,
        SL_MAILBOX_HEADER_SIZE,
        SL_MAILBOX_RING_SIZE,
        SL_MAILBOX_RX_OFFSET,
        SL_MAILBOX_SIGNATURE,
        SL_MAILBOX_TOTAL_SIZE,
        SL_MAILBOX_TX_OFFSET,
        SL_MB_OFF_BRIDGE_ACK_GEN,
        SL_MB_OFF_BRIDGE_FLAGS,
        SL_MB_OFF_BRIDGE_HEARTBEAT,
        SL_MB_OFF_CONFIRMED_ROOM_TAG,
        SL_MB_OFF_ROM_HEARTBEAT,
        SL_MB_OFF_ROOM_CODE,
        SL_MB_OFF_RX_READ_IDX,
        SL_MB_OFF_RX_WRITE_IDX,
        SL_MB_OFF_SESSION_GEN,
        SL_MB_OFF_TX_READ_IDX,
        SL_MB_OFF_TX_WRITE_IDX,
        SL_PKT_HANDSHAKE,
        SL_PKT_HEADER_SIZE,
        SL_PKT_RANDOMIZER_SYNC,
        SL_PKT_RELAY_STATUS,
        SL_RAND_FLAG_BAN_EARLY_HAZARDS,
        SL_RAND_FLAG_BAN_LEGENDARIES,
        SL_RAND_FLAG_ITEMS,
        SL_RAND_FLAG_MIN_CATCH_RATE,
        SL_RAND_FLAG_SIMILAR_STRENGTH,
        SL_RAND_FLAG_SYNC_SEED,
        SL_ROM_FLAG_SAVE_FLUSH_FAILED,
        SL_ROOM_CODE_LEN,
        SL_ROOM_CODE_MAX_CHARS,
        SoulLinkMonRecord,
        SoulLinkPacketHeader,
        advance_ring_idx,
        decode_trainer_name,
        encode_room_code,
        format_packet_summary,
        pack_packet,
        ring_free,
        ring_used,
        ring_write_slices,
        room_confirm_tag,
        unpack_packet,
        validate_room_code,
    )
    from .relay_server import enable_dead_peer_detection, read_framed_packet
except ImportError:
    from config import ConfigError, load_config, parse_randomizer_seed  # type: ignore[no-redef]
    from protocol import (  # type: ignore[no-redef]
        FullSnapshotPayload,
        HandshakePayload,
        LinkSyncPayload,
        MailboxHeader,
        MonEventPayload,
        PartyUpdatePayload,
        ProtocolError,
        RandomizerSyncPayload,
        RelayStatusPayload,
        SL_BRIDGE_FLAG_PARTNER_ONLINE,
        SL_BRIDGE_FLAG_RAND_BAN_EARLY_HAZARDS,
        SL_BRIDGE_FLAG_RAND_BAN_LEGENDARIES,
        SL_BRIDGE_FLAG_RAND_CONFIG_PRESENT,
        SL_BRIDGE_FLAG_RAND_ITEMS,
        SL_BRIDGE_FLAG_RAND_MIN_CATCH_RATE,
        SL_BRIDGE_FLAG_RAND_SIMILAR_STRENGTH,
        SL_BRIDGE_FLAG_RAND_SYNC_SEED,
        SL_BRIDGE_FLAG_RELAY_CONNECTED,
        SL_BRIDGE_FLAG_RULE_DELETE_EXTRA,
        SL_BRIDGE_FLAG_RULE_LINKED_ENCOUNTERS,
        SL_BRIDGE_FLAG_RULE_LINKED_PARTY,
        SL_LINK_SYNC_FLAG_LAST_CHUNK,
        SL_MAILBOX_HEADER_SIZE,
        SL_MAILBOX_RING_SIZE,
        SL_MAILBOX_RX_OFFSET,
        SL_MAILBOX_SIGNATURE,
        SL_MAILBOX_TOTAL_SIZE,
        SL_MAILBOX_TX_OFFSET,
        SL_MB_OFF_BRIDGE_ACK_GEN,
        SL_MB_OFF_BRIDGE_FLAGS,
        SL_MB_OFF_BRIDGE_HEARTBEAT,
        SL_MB_OFF_CONFIRMED_ROOM_TAG,
        SL_MB_OFF_ROM_HEARTBEAT,
        SL_MB_OFF_ROOM_CODE,
        SL_MB_OFF_RX_READ_IDX,
        SL_MB_OFF_RX_WRITE_IDX,
        SL_MB_OFF_SESSION_GEN,
        SL_MB_OFF_TX_READ_IDX,
        SL_MB_OFF_TX_WRITE_IDX,
        SL_PKT_HANDSHAKE,
        SL_PKT_HEADER_SIZE,
        SL_PKT_RANDOMIZER_SYNC,
        SL_PKT_RELAY_STATUS,
        SL_RAND_FLAG_BAN_EARLY_HAZARDS,
        SL_RAND_FLAG_BAN_LEGENDARIES,
        SL_RAND_FLAG_ITEMS,
        SL_RAND_FLAG_MIN_CATCH_RATE,
        SL_RAND_FLAG_SIMILAR_STRENGTH,
        SL_RAND_FLAG_SYNC_SEED,
        SL_ROM_FLAG_SAVE_FLUSH_FAILED,
        SL_ROOM_CODE_LEN,
        SL_ROOM_CODE_MAX_CHARS,
        SoulLinkMonRecord,
        SoulLinkPacketHeader,
        advance_ring_idx,
        decode_trainer_name,
        encode_room_code,
        format_packet_summary,
        pack_packet,
        ring_free,
        ring_used,
        ring_write_slices,
        room_confirm_tag,
        unpack_packet,
        validate_room_code,
    )
    from relay_server import enable_dead_peer_detection, read_framed_packet  # type: ignore[no-redef]

logger = logging.getLogger("soullink.bridge")

MAX_RX_PENDING = 512
DEFAULT_RX_STALL_TIMEOUT = 15.0
DEFAULT_SEND_TIMEOUT = 5.0
DEFAULT_CLOSE_TIMEOUT = 1.0


# ---------------------------------------------------------------------------
# Mailbox Memory Backends
# ---------------------------------------------------------------------------


class MailboxBackend(ABC):
    """Abstract interface for reading/writing the 8288-byte `SoulLinkMailbox`."""

    @property
    @abstractmethod
    def is_attached(self) -> bool:
        """True when connected to a valid `SoulLinkMailbox` memory region."""

    @property
    def attach_description(self) -> str:
        """Human-readable description of the attached mailbox target for logging."""
        return type(self).__name__

    @abstractmethod
    def attach(self) -> bool:
        """Attempt to locate and validate the mailbox. Returns True on success."""

    @abstractmethod
    def detach(self) -> None:
        """Release any open OS handles / mappings."""

    @abstractmethod
    def read_bytes(self, offset: int, length: int) -> bytes:
        """Read `length` bytes starting at `offset` within the mailbox."""

    @abstractmethod
    def write_bytes(self, offset: int, data: bytes) -> None:
        """Write `data` starting at `offset` within the mailbox."""

    def read_header(self) -> MailboxHeader:
        return MailboxHeader.unpack(self.read_bytes(0, SL_MAILBOX_HEADER_SIZE))

    def read_u32(self, offset: int) -> int:
        return struct.unpack("<I", self.read_bytes(offset, 4))[0]

    def write_u32(self, offset: int, value: int) -> None:
        self.write_bytes(offset, struct.pack("<I", value & 0xFFFFFFFF))

    def write_room_code(self, room: str) -> None:
        self.write_bytes(SL_MB_OFF_ROOM_CODE, encode_room_code(room))

    def read_tx_bytes(
        self,
        read_idx: int,
        count: int,
        ring_size: int = SL_MAILBOX_RING_SIZE,
    ) -> bytes:
        """Read `count` bytes from `txBuf` handling wrap-around with minimal I/O."""
        if count <= 0:
            return b""
        start = read_idx % ring_size
        first_len = min(count, ring_size - start)
        second_len = count - first_len
        chunk1 = self.read_bytes(SL_MAILBOX_TX_OFFSET + start, first_len)
        if second_len == 0:
            return chunk1
        chunk2 = self.read_bytes(SL_MAILBOX_TX_OFFSET, second_len)
        return chunk1 + chunk2

    def write_rx_bytes(
        self,
        write_idx: int,
        data: bytes,
        ring_size: int = SL_MAILBOX_RING_SIZE,
    ) -> None:
        """Write `data` into `rxBuf` handling wrap-around with minimal I/O."""
        for rel_offset, chunk in ring_write_slices(write_idx, data, ring_size):
            self.write_bytes(SL_MAILBOX_RX_OFFSET + rel_offset, chunk)


class MmapFileBackend(MailboxBackend):
    """Memory-mapped file backend (8288 bytes) for Lua IPC and E2E testing."""

    def __init__(self, path: str | Path, initialize: bool = False) -> None:
        self.path = Path(path)
        self.initialize = initialize
        self._fd: Optional[int] = None
        self._mm: Optional[mmap.mmap] = None
        self._attached = False

    @property
    def is_attached(self) -> bool:
        return self._attached and self._mm is not None

    @property
    def attach_description(self) -> str:
        return f"mmap mailbox '{self.path}'"

    def _ensure_mapped(self) -> None:
        if self._mm is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o664)
        try:
            size = os.fstat(fd).st_size
            if size < SL_MAILBOX_TOTAL_SIZE:
                os.ftruncate(fd, SL_MAILBOX_TOTAL_SIZE)
            mm = mmap.mmap(fd, SL_MAILBOX_TOTAL_SIZE, access=mmap.ACCESS_WRITE)
        except Exception:
            os.close(fd)
            raise

        self._fd = fd
        self._mm = mm

        if self.initialize:
            try:
                hdr = MailboxHeader.unpack(self._mm[:SL_MAILBOX_HEADER_SIZE])
                if not hdr.is_valid():
                    self._mm[:SL_MAILBOX_HEADER_SIZE] = MailboxHeader().pack()
            except ProtocolError:
                self._mm[:SL_MAILBOX_HEADER_SIZE] = MailboxHeader().pack()

    def attach(self) -> bool:
        self._ensure_mapped()
        assert self._mm is not None
        try:
            hdr = MailboxHeader.unpack(self._mm[:SL_MAILBOX_HEADER_SIZE])
        except ProtocolError:
            self._attached = False
            return False
        self._attached = hdr.is_valid()
        return self._attached

    def detach(self) -> None:
        self._attached = False
        if self._mm is not None:
            try:
                self._mm.close()
            except Exception:
                pass
            self._mm = None
        if self._fd is not None:
            try:
                os.close(self._fd)
            except Exception:
                pass
            self._fd = None

    def read_bytes(self, offset: int, length: int) -> bytes:
        if self._mm is None:
            raise RuntimeError("MmapFileBackend is not mapped")
        if offset < 0 or offset + length > SL_MAILBOX_TOTAL_SIZE:
            raise ValueError(f"Out of bounds mailbox read: offset={offset}, length={length}")
        return bytes(self._mm[offset : offset + length])

    def write_bytes(self, offset: int, data: bytes) -> None:
        if self._mm is None:
            raise RuntimeError("MmapFileBackend is not mapped")
        end = offset + len(data)
        if offset < 0 or end > SL_MAILBOX_TOTAL_SIZE:
            raise ValueError(f"Out of bounds mailbox write: offset={offset}, length={len(data)}")
        self._mm[offset:end] = data


class ProcMemBackend(MailboxBackend):
    """Linux `/proc/<pid>/mem` backend auto-scanning emulator RAM for `SLMBOX01`."""

    SCAN_CHUNK_SIZE = 1024 * 1024  # 1 MiB

    def __init__(
        self,
        pid: Optional[int] = None,
        process_name: str = "melonDS",
        poll_interval: float = 0.05,
    ) -> None:
        self.configured_pid = pid
        self.process_names = [
            name.strip().lower() for name in process_name.split(",") if name.strip()
        ] or ["melonds"]
        self.poll_interval = poll_interval

        self._pid: Optional[int] = None
        self._mem_fd: Optional[int] = None
        self._base_addr: Optional[int] = None
        self._attached = False

    @property
    def pid(self) -> Optional[int]:
        return self._pid

    @property
    def base_addr(self) -> Optional[int]:
        return self._base_addr

    @property
    def is_attached(self) -> bool:
        return (
            self._attached
            and self._mem_fd is not None
            and self._base_addr is not None
        )

    @property
    def attach_description(self) -> str:
        if self._pid is not None and self._base_addr is not None:
            return f"PID {self._pid} mailbox at 0x{self._base_addr:016X}"
        return "ProcMemBackend"

    def _find_process_pids(self) -> list[int]:
        if self.configured_pid is not None:
            return [self.configured_pid] if Path(f"/proc/{self.configured_pid}").exists() else []

        my_pid = os.getpid()
        proc_root = Path("/proc")
        if not proc_root.is_dir():
            return []

        matched_pids: list[int] = []
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            cand_pid = int(entry.name)
            if cand_pid == my_pid:
                continue
            try:
                comm = (entry / "comm").read_text(errors="ignore").strip().lower()
                cmdline_raw = (entry / "cmdline").read_bytes()
                cmdline = cmdline_raw.replace(b"\x00", b" ").decode("utf-8", errors="ignore").lower()
            except OSError:
                continue

            if any(target in comm or target in cmdline for target in self.process_names):
                matched_pids.append(cand_pid)

        matched_pids.sort()
        return matched_pids

    @staticmethod
    def _parse_writable_anon_regions(pid: int) -> list[tuple[int, int]]:
        regions: list[tuple[int, int]] = []
        maps_path = Path(f"/proc/{pid}/maps")
        try:
            lines = maps_path.read_text(errors="ignore").splitlines()
        except OSError:
            return regions

        for line in lines:
            parts = line.split(None, 5)
            if len(parts) < 5:
                continue
            addr_range, perms = parts[0], parts[1]
            pathname = parts[5].strip() if len(parts) >= 6 else ""

            if not perms.startswith("rw"):
                continue
            # Scan anonymous mappings, heap, and shared memory (where emulators map DS Main RAM).
            is_candidate = (
                pathname == ""
                or pathname == "[heap]"
                or pathname.startswith("/dev/shm")
                or pathname.startswith("/dev/zero")
                or pathname.startswith("/memfd:")
                or pathname.startswith("[anon")
            )
            if not is_candidate:
                continue
            try:
                start_s, end_s = addr_range.split("-", 1)
                start = int(start_s, 16)
                end = int(end_s, 16)
            except ValueError:
                continue
            if end - start >= SL_MAILBOX_TOTAL_SIZE:
                regions.append((start, end))
        return regions

    def _scan_for_mailbox(self, pid: int, mem_fd: int) -> Optional[int]:
        regions = self._parse_writable_anon_regions(pid)
        best_addr: Optional[int] = None
        best_score = -1

        for start, end in regions:
            cursor = start
            while cursor < end:
                read_len = min(self.SCAN_CHUNK_SIZE, end - cursor)
                if read_len < SL_MAILBOX_HEADER_SIZE:
                    break
                try:
                    chunk = os.pread(mem_fd, read_len, cursor)
                except OSError:
                    break
                if not chunk:
                    break

                search_pos = 0
                while True:
                    idx = chunk.find(SL_MAILBOX_SIGNATURE, search_pos)
                    if idx == -1:
                        break
                    cand_addr = cursor + idx
                    search_pos = idx + 8
                    if cand_addr + SL_MAILBOX_TOTAL_SIZE > end:
                        continue
                    try:
                        hdr_bytes = os.pread(mem_fd, SL_MAILBOX_HEADER_SIZE, cand_addr)
                        hdr = MailboxHeader.unpack(hdr_bytes)
                    except (OSError, ProtocolError):
                        continue
                    if not hdr.is_valid():
                        continue
                    score = (2 if hdr.rom_heartbeat > 0 else 0) + (1 if hdr.rom_flags > 0 else 0)
                    if score > best_score:
                        best_score = score
                        best_addr = cand_addr
                        if best_score >= 3:
                            return best_addr

                if cursor + read_len >= end:
                    break
                # Overlap by header size so signature never splits across chunk boundary.
                cursor += read_len - SL_MAILBOX_HEADER_SIZE

        return best_addr

    def attach(self) -> bool:
        self.detach()
        pids = self._find_process_pids()
        if not pids:
            return False

        denied_paths: list[str] = []
        for pid in pids:
            mem_path = f"/proc/{pid}/mem"
            try:
                mem_fd = os.open(mem_path, os.O_RDWR)
            except PermissionError:
                denied_paths.append(mem_path)
                logger.debug("Permission denied opening %s", mem_path)
                continue
            except OSError as exc:
                logger.debug("Could not open %s: %s", mem_path, exc)
                continue

            try:
                base_addr = self._scan_for_mailbox(pid, mem_fd)
            except Exception:
                os.close(mem_fd)
                raise

            if base_addr is None:
                os.close(mem_fd)
                logger.debug("No SoulLink mailbox found in PID %d", pid)
                continue

            self._pid = pid
            self._mem_fd = mem_fd
            self._base_addr = base_addr
            self._attached = True
            logger.debug(
                "Located mailbox in PID %d at 0x%016X",
                self._pid,
                self._base_addr,
            )
            return True

        for mem_path in denied_paths:
            logger.error(
                "Permission denied opening %s. Try setting ptrace_scope=0 or running with matching permissions.",
                mem_path,
            )
        return False

    def detach(self) -> None:
        self._attached = False
        self._base_addr = None
        self._pid = None
        if self._mem_fd is not None:
            try:
                os.close(self._mem_fd)
            except OSError:
                pass
            self._mem_fd = None

    def read_bytes(self, offset: int, length: int) -> bytes:
        if not self.is_attached or self._mem_fd is None or self._base_addr is None:
            raise RuntimeError("ProcMemBackend is not attached")
        if offset < 0 or offset + length > SL_MAILBOX_TOTAL_SIZE:
            raise ValueError(f"Out of bounds mailbox read: offset={offset}, length={length}")
        data = os.pread(self._mem_fd, length, self._base_addr + offset)
        if len(data) != length:
            raise OSError(f"Short pread from emulator memory ({len(data)}/{length})")
        return data

    def write_bytes(self, offset: int, data: bytes) -> None:
        if not self.is_attached or self._mem_fd is None or self._base_addr is None:
            raise RuntimeError("ProcMemBackend is not attached")
        if offset < 0 or offset + len(data) > SL_MAILBOX_TOTAL_SIZE:
            raise ValueError(f"Out of bounds mailbox write: offset={offset}, length={len(data)}")
        written = os.pwrite(self._mem_fd, data, self._base_addr + offset)
        if written != len(data):
            raise OSError(f"Short pwrite to emulator memory ({written}/{len(data)})")


# ---------------------------------------------------------------------------
# Live Inspector & Optional Local JSON State Mirror
# ---------------------------------------------------------------------------


class BridgeStateTracker:
    """Tracks decoded local/partner state for `--inspect` and `--state-file`."""

    def __init__(self, state_file: Optional[str | Path] = None) -> None:
        self.state_file = Path(state_file) if state_file is not None else None
        self.room: str = ""
        self.relay_connected: bool = False
        self.partner_online: bool = False
        self.peer_count: int = 0
        self.local: dict[str, Any] = {
            "trainer_id": 0,
            "trainer_name": "",
            "revision": 0,
            "party": [],
            "roster": {},
        }
        self.partner: dict[str, Any] = {
            "trainer_id": 0,
            "trainer_name": "",
            "revision": 0,
            "party": [],
            "roster": {},
        }
        self.link_revision: int = 0
        self.links: list[dict[str, Any]] = []
        self._link_leader_tid: int = 0
        self._link_stage: Optional[dict[str, Any]] = None
        self._link_rewind_pending: bool = False

    @staticmethod
    def _mon_key(mon: SoulLinkMonRecord) -> str:
        return f"0x{mon.personality:08X}:0x{mon.ot_id:08X}"

    def set_connection_status(
        self,
        relay_connected: bool,
        partner_online: bool,
        peer_count: int = 0,
    ) -> None:
        """Update connection status directly (e.g., on silent disconnects) and persist it."""
        self.relay_connected = bool(relay_connected)
        self.partner_online = bool(partner_online)
        self.peer_count = int(peer_count)
        # Always write: the file may be stale after a crash or a failed write.
        if self.state_file is not None:
            self.save_json()

    def reset_link_state(self) -> None:
        """Clear committed and staged link state on a new ROM session or partner change."""
        had_state = bool(self.links or self.link_revision != 0 or self._link_stage is not None or self._link_leader_tid != 0)
        self.link_revision = 0
        self.links = []
        self._link_leader_tid = 0
        self._link_stage = None
        self._link_rewind_pending = False
        if had_state and self.state_file is not None:
            self.save_json()

    def observe(self, direction: str, header: SoulLinkPacketHeader, payload: Any) -> bool:
        """Update tracked mirror state. Returns True if persistent mirror changed."""
        target = self.local if direction == "TX" else self.partner
        changed = False

        if isinstance(payload, RelayStatusPayload):
            self.relay_connected = bool(payload.connected_to_relay)
            self.partner_online = bool(payload.partner_online)
            self.peer_count = int(payload.peer_count)
            changed = True
        elif isinstance(payload, HandshakePayload):
            if payload.room_code:
                self.room = payload.room_code
            prev_tid = target["trainer_id"]
            prev_rev = target["revision"]
            if direction == "RX" and prev_tid != 0 and payload.trainer_id != 0:
                if payload.trainer_id != prev_tid:
                    self.link_revision = 0
                    self.links = []
                    self._link_leader_tid = 0
                    self._link_stage = None
                    self._link_rewind_pending = False
                elif payload.local_revision < prev_rev:
                    # Keep the committed table until its replacement arrives whole.
                    self._link_stage = None
                    self._link_rewind_pending = True
            target["trainer_id"] = payload.trainer_id
            target["trainer_name"] = decode_trainer_name(payload.trainer_name)
            target["revision"] = payload.local_revision
            changed = True
        elif isinstance(payload, PartyUpdatePayload):
            target["revision"] = max(target["revision"], payload.revision)
            party_list = [
                m.to_dict() for m in payload.party[: payload.party_count] if not m.is_empty()
            ]
            target["party"] = party_list
            for m in payload.party[: payload.party_count]:
                if not m.is_empty():
                    target["roster"][self._mon_key(m)] = m.to_dict()
            changed = True
        elif isinstance(payload, FullSnapshotPayload):
            target["revision"] = max(target["revision"], payload.revision)
            if payload.start_index == 0:
                target["roster"] = {}
            for m in payload.mons:
                if not m.is_empty():
                    target["roster"][self._mon_key(m)] = m.to_dict()
            changed = True
        elif isinstance(payload, MonEventPayload):
            target["revision"] = max(target["revision"], payload.revision)
            if not payload.mon.is_empty():
                mon_dict = payload.mon.to_dict()
                target["roster"][self._mon_key(payload.mon)] = mon_dict
                # Keep party mirror updated if (personality, ot_id) is already in party
                for idx, entry in enumerate(target["party"]):
                    if (
                        entry.get("personality") == payload.mon.personality
                        and entry.get("ot_id") == payload.mon.ot_id
                    ):
                        target["party"][idx] = mon_dict
            changed = True

        elif isinstance(payload, LinkSyncPayload):
            if payload.start_index == 0:
                self._link_stage = {
                    "link_revision": payload.link_revision,
                    "leader_trainer_id": payload.leader_trainer_id,
                    "total_entries": payload.total_entries,
                    "next_index": 0,
                    "entries": [],
                }
            elif (
                self._link_stage is None
                or self._link_stage["link_revision"] != payload.link_revision
                or self._link_stage["leader_trainer_id"] != payload.leader_trainer_id
                or self._link_stage["total_entries"] != payload.total_entries
                or self._link_stage["next_index"] != payload.start_index
            ):
                self._link_stage = None
            if self._link_stage is not None:
                for entry in payload.entries:
                    self._link_stage["entries"].append(entry.to_dict())
                self._link_stage["next_index"] += len(payload.entries)
                if (payload.flags & SL_LINK_SYNC_FLAG_LAST_CHUNK) != 0:
                    leader_changed = (
                        self._link_leader_tid != 0
                        and payload.leader_trainer_id != 0
                        and payload.leader_trainer_id != self._link_leader_tid
                    )
                    if (
                        self._link_stage["next_index"] == self._link_stage["total_entries"]
                        and (
                            leader_changed
                            or self._link_rewind_pending
                            or payload.link_revision >= self.link_revision
                        )
                    ):
                        self.link_revision = payload.link_revision
                        self._link_leader_tid = payload.leader_trainer_id
                        self.links = self._link_stage["entries"]
                        self._link_rewind_pending = False
                        changed = True
                    self._link_stage = None

        if changed and self.state_file is not None:
            self.save_json()
        return changed

    def to_dict(self) -> dict[str, Any]:
        return {
            "updated_at": time.time(),
            "room": self.room,
            "relay_connected": self.relay_connected,
            "partner_online": self.partner_online,
            "peer_count": self.peer_count,
            "local": self.local,
            "partner": self.partner,
            "link_revision": self.link_revision,
            "links": self.links,
        }

    def save_json(self) -> bool:
        if self.state_file is None:
            return False
        tmp_path: Optional[Path] = None
        try:
            if not self.state_file.name or self.state_file.is_dir():
                logger.warning(
                    "Failed to write state mirror '%s': path is a directory or has no filename",
                    self.state_file,
                )
                return False
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.state_file.with_suffix(self.state_file.suffix + ".tmp")
            tmp_path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
            os.replace(tmp_path, self.state_file)
            return True
        except (OSError, ValueError) as exc:
            logger.warning("Failed to write state mirror '%s': %s", self.state_file, exc)
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            return False


# ---------------------------------------------------------------------------
# SoulLink Bridge
# ---------------------------------------------------------------------------


class SoulLinkBridge:
    """Bridges an emulator's `SoulLinkMailbox` to the TCP Mini Relay server."""

    def __init__(
        self,
        backend: MailboxBackend,
        relay_host: str,
        relay_port: int,
        room: Optional[str] = None,
        poll_interval: float = 0.015,
        inspect: bool = False,
        inspect_callback: Optional[Callable[[str], None]] = None,
        state_file: Optional[str | Path] = None,
        reconnect_base: float = 0.25,
        reconnect_max: float = 10.0,
        max_rx_pending: int = MAX_RX_PENDING,
        rx_stall_timeout: float = DEFAULT_RX_STALL_TIMEOUT,
        send_timeout: float = DEFAULT_SEND_TIMEOUT,
        close_timeout: float = DEFAULT_CLOSE_TIMEOUT,
        linked_encounters: bool = False,
        delete_extra_route_catches: bool = False,
        linked_party: bool = False,
        randomizer_configured: bool = False,
        randomizer_seed: int = 0,
        randomizer_similar_strength: bool = True,
        randomizer_ban_legendaries: bool = False,
        randomizer_min_catch_rate: bool = True,
        randomizer_ban_early_hazards: bool = False,
        randomizer_sync_seed: bool = True,
        randomizer_items: bool = True,
        ssl_context: Optional[ssl.SSLContext] = None,
    ) -> None:
        self.backend = backend
        self.ssl_context = ssl_context
        self.relay_host = relay_host
        self.relay_port = relay_port
        self.room = validate_room_code(room) if room is not None else None
        self.poll_interval = max(0.002, poll_interval)
        self.inspect = inspect
        self.inspect_callback = inspect_callback
        self.tracker = BridgeStateTracker(state_file=state_file)
        self.reconnect_base = reconnect_base
        self.reconnect_max = reconnect_max
        self.max_rx_pending = max(1, int(max_rx_pending))
        self.rx_stall_timeout = max(0.05, float(rx_stall_timeout))
        self.send_timeout = max(0.05, float(send_timeout))
        self.close_timeout = max(0.05, float(close_timeout))
        self.linked_encounters = bool(linked_encounters)
        self.delete_extra_route_catches = bool(delete_extra_route_catches)
        self.linked_party = bool(linked_party)
        self.randomizer_configured = bool(randomizer_configured)
        self.randomizer_seed = int(randomizer_seed) & 0xFFFFFFFF
        self.randomizer_similar_strength = bool(randomizer_similar_strength)
        self.randomizer_ban_legendaries = bool(randomizer_ban_legendaries)
        self.randomizer_min_catch_rate = bool(randomizer_min_catch_rate)
        self.randomizer_ban_early_hazards = bool(randomizer_ban_early_hazards)
        self.randomizer_sync_seed = bool(randomizer_sync_seed)
        self.randomizer_items = bool(randomizer_items)

        self._running = False
        self._stop_event = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._relay_connected = False
        self._partner_online = False
        self._bridge_heartbeat = 0
        self._synth_status_seq = 0
        self._rx_pending: deque[bytes] = deque()
        self._tx_lock = asyncio.Lock()
        self._last_session_gen: Optional[int] = None
        self._last_rom_heartbeat: Optional[int] = None
        self._rom_save_flush_failed = False
        self._awaiting_room_handshake: Optional[str] = None
        self._randomizer_config_pending: bool = False
        self._silent_close_writer: Optional[asyncio.StreamWriter] = None
        self._fast_reconnect_writer: Optional[asyncio.StreamWriter] = None

    @property
    def relay_connected(self) -> bool:
        return self._relay_connected

    @property
    def partner_online(self) -> bool:
        return self._partner_online

    def _emit_inspect(self, line: str) -> None:
        if not self.inspect and self.inspect_callback is None:
            return
        if self.inspect_callback is not None:
            self.inspect_callback(line)
        else:
            print(line, flush=True)

    def _inspect_frame(self, direction: str, frame: bytes) -> None:
        if not self.inspect and self.inspect_callback is None and self.tracker.state_file is None:
            return
        try:
            header, payload = unpack_packet(frame)
        except ProtocolError as exc:
            self._emit_inspect(f"[{direction}] <malformed packet: {exc}>")
            return
        self.tracker.observe(direction, header, payload)
        if self.inspect or self.inspect_callback is not None:
            self._emit_inspect(format_packet_summary(header, payload, direction=direction))

    def _current_randomizer_flags(self) -> int:
        flags = 0
        if self.randomizer_similar_strength:
            flags |= SL_RAND_FLAG_SIMILAR_STRENGTH
        if self.randomizer_ban_legendaries:
            flags |= SL_RAND_FLAG_BAN_LEGENDARIES
        if self.randomizer_min_catch_rate:
            flags |= SL_RAND_FLAG_MIN_CATCH_RATE
        if self.randomizer_ban_early_hazards:
            flags |= SL_RAND_FLAG_BAN_EARLY_HAZARDS
        if self.randomizer_sync_seed:
            flags |= SL_RAND_FLAG_SYNC_SEED
        if self.randomizer_items:
            flags |= SL_RAND_FLAG_ITEMS
        return flags

    def _current_bridge_flags(self) -> int:
        flags = 0
        if self._relay_connected:
            flags |= SL_BRIDGE_FLAG_RELAY_CONNECTED
        if self._partner_online:
            flags |= SL_BRIDGE_FLAG_PARTNER_ONLINE
        if self.linked_encounters:
            flags |= SL_BRIDGE_FLAG_RULE_LINKED_ENCOUNTERS
        if self.delete_extra_route_catches:
            flags |= SL_BRIDGE_FLAG_RULE_DELETE_EXTRA
        if self.linked_party:
            flags |= SL_BRIDGE_FLAG_RULE_LINKED_PARTY
        if self.randomizer_configured:
            flags |= SL_BRIDGE_FLAG_RAND_CONFIG_PRESENT
            if self.randomizer_similar_strength:
                flags |= SL_BRIDGE_FLAG_RAND_SIMILAR_STRENGTH
            if self.randomizer_ban_legendaries:
                flags |= SL_BRIDGE_FLAG_RAND_BAN_LEGENDARIES
            if self.randomizer_min_catch_rate:
                flags |= SL_BRIDGE_FLAG_RAND_MIN_CATCH_RATE
            if self.randomizer_ban_early_hazards:
                flags |= SL_BRIDGE_FLAG_RAND_BAN_EARLY_HAZARDS
            if self.randomizer_sync_seed:
                flags |= SL_BRIDGE_FLAG_RAND_SYNC_SEED
            if self.randomizer_items:
                flags |= SL_BRIDGE_FLAG_RAND_ITEMS
        return flags

    def _inject_randomizer_config(self) -> None:
        if not self.randomizer_configured:
            return
        self._randomizer_config_pending = True

    def _build_randomizer_config_frame(self) -> bytes:
        self._synth_status_seq = (self._synth_status_seq + 1) & 0xFFFF
        return pack_packet(
            RandomizerSyncPayload(
                randomizer_seed=self.randomizer_seed,
                randomizer_flags=self._current_randomizer_flags(),
                origin_trainer_id=0,
            ),
            pkt_type=SL_PKT_RANDOMIZER_SYNC,
            seq=self._synth_status_seq,
            flags=0,
        )

    def _sync_bridge_flags(self) -> None:
        if not self.backend.is_attached:
            return
        try:
            self.backend.write_u32(SL_MB_OFF_BRIDGE_FLAGS, self._current_bridge_flags())
        except (OSError, RuntimeError):
            pass

    def _queue_rx_frame(self, frame: bytes, is_status: bool = False) -> None:
        if is_status and self._rx_pending:
            tail = self._rx_pending[-1]
            # Coalesce only identical consecutive RELAY_STATUS payloads so edge
            # transitions like partnerOnline 1 -> 0 -> 1 are always preserved.
            if (
                len(tail) == len(frame)
                and len(tail) > SL_PKT_HEADER_SIZE
                and tail[2] == int(SL_PKT_RELAY_STATUS)
                and tail[SL_PKT_HEADER_SIZE:] == frame[SL_PKT_HEADER_SIZE:]
            ):
                self._rx_pending[-1] = frame
                return
        self._rx_pending.append(frame)

    def _inject_relay_status(
        self,
        connected_to_relay: int,
        partner_online: int,
        peer_count: int,
    ) -> None:
        self._relay_connected = bool(connected_to_relay)
        self._partner_online = bool(partner_online)
        self._sync_bridge_flags()

        self._synth_status_seq = (self._synth_status_seq + 1) & 0xFFFF
        frame = pack_packet(
            RelayStatusPayload(
                connected_to_relay=connected_to_relay,
                partner_online=partner_online,
                peer_count=peer_count,
            ),
            pkt_type=SL_PKT_RELAY_STATUS,
            seq=self._synth_status_seq,
            flags=0,
        )
        self._inspect_frame("RX", frame)
        self._queue_rx_frame(frame, is_status=True)

    def _disconnect_relay_connection(
        self,
        *,
        fast_reconnect: bool = True,
        suppress_status: bool = True,
    ) -> None:
        """Close and abort the active relay TCP connection so `_relay_loop` opens a fresh session."""
        writer = self._writer
        self._relay_connected = False
        self._partner_online = False
        self._sync_bridge_flags()
        self.tracker.set_connection_status(False, False, 0)
        if writer is not None:
            if fast_reconnect:
                self._fast_reconnect_writer = writer
            if suppress_status:
                self._silent_close_writer = writer
            transport = writer.transport
            try:
                writer.close()
            except Exception:
                pass
            if transport is not None:
                try:
                    transport.abort()
                except Exception:
                    pass

    def _flush_rx_to_mailbox(self, ring_size: int = SL_MAILBOX_RING_SIZE) -> int:
        """Write pending RX frames into `mailbox.rxBuf`, advancing `rxWriteIdx`."""
        if (
            not self.backend.is_attached
            or self._awaiting_room_handshake is not None
        ):
            return 0
        if self._randomizer_config_pending:
            self._rx_pending.appendleft(self._build_randomizer_config_frame())
            self._randomizer_config_pending = False
        if not self._rx_pending:
            return 0
        written_count = 0
        rx_write = self.backend.read_u32(SL_MB_OFF_RX_WRITE_IDX)
        rx_read = self.backend.read_u32(SL_MB_OFF_RX_READ_IDX)

        while self._rx_pending:
            frame = self._rx_pending[0]
            if ring_free(rx_write, rx_read, ring_size) < len(frame):
                break
            self.backend.write_rx_bytes(rx_write, frame, ring_size)
            rx_write = advance_ring_idx(rx_write, len(frame), peer_idx=rx_read, ring_size=ring_size)
            self.backend.write_u32(SL_MB_OFF_RX_WRITE_IDX, rx_write)
            self._rx_pending.popleft()
            written_count += 1
        return written_count

    @staticmethod
    def _heartbeat_regressed(prev_hb: int, curr_hb: int) -> bool:
        """Return True if romHeartbeat decreased (excluding u32 wrap-around)."""
        if curr_hb >= prev_hb:
            return False
        return (prev_hb - curr_hb) < 0x80000000

    def _report_rom_save_status(self, hdr: MailboxHeader) -> None:
        """Log when the ROM reports (or clears) a failed SoulLink Flash checkpoint write."""
        failed = bool(hdr.rom_flags & SL_ROM_FLAG_SAVE_FLUSH_FAILED)
        if failed == self._rom_save_flush_failed:
            return
        self._rom_save_flush_failed = failed
        if failed:
            logger.warning(
                "ROM could not write the SoulLink checkpoint (ExtraSaveChunk #6) to Flash. "
                "The main save is intact, but SoulLink progress since the last "
                "good checkpoint is only in RAM; save again in-game to retry."
            )
        else:
            # The ROM also clears the bit on a save reload or New Game without
            # writing anything, so a clear bit is not proof of a successful write.
            logger.info(
                "ROM no longer reports a SoulLink checkpoint (ExtraSaveChunk #6) write failure"
            )

    def _detect_rom_reset(self, hdr: MailboxHeader) -> bool:
        if hdr.session_gen != 0 and hdr.bridge_ack_gen != hdr.session_gen:
            return True
        if (
            hdr.session_gen != 0
            and self._last_session_gen is not None
            and hdr.session_gen != self._last_session_gen
        ):
            return True
        if (
            self._last_rom_heartbeat is not None
            and self._heartbeat_regressed(self._last_rom_heartbeat, hdr.rom_heartbeat)
        ):
            return True
        return False

    def _handle_rom_reset(self, hdr: MailboxHeader) -> None:
        logger.info(
            "ROM reset/new session detected (sessionGen %s -> %d, bridgeAckGen=%d, "
            "romHeartbeat %s -> %d); resetting mailbox indices",
            self._last_session_gen,
            hdr.session_gen,
            hdr.bridge_ack_gen,
            self._last_rom_heartbeat,
            hdr.rom_heartbeat,
        )
        self._rx_pending.clear()
        self._awaiting_room_handshake = None
        if self._rom_save_flush_failed:
            # Keep _rom_save_flush_failed: if the ROM kept its loaded save across
            # the reset it still reports the failure; otherwise the next poll logs
            # the neutral "no longer reports" line.
            logger.warning(
                "ROM reset while its last SoulLink checkpoint (ExtraSaveChunk #6) write had "
                "failed; SoulLink progress that never reached Flash may have been lost"
            )
        self.tracker.reset_link_state()
        self.backend.write_u32(SL_MB_OFF_TX_READ_IDX, 0)
        self.backend.write_u32(SL_MB_OFF_RX_WRITE_IDX, 0)
        self.backend.write_u32(SL_MB_OFF_CONFIRMED_ROOM_TAG, 0)
        if self.room:
            self.backend.write_room_code(self.room)
        else:
            # Clear any stale roomCode left in the mmap file before publishing
            # bridgeAckGen so emu_bridge.lua does not overwrite the ROM's save.
            self.backend.write_bytes(SL_MB_OFF_ROOM_CODE, b"\x00" * SL_ROOM_CODE_LEN)
        self._last_session_gen = hdr.session_gen
        self._last_rom_heartbeat = hdr.rom_heartbeat
        if self._writer is not None or self._relay_connected:
            logger.info(
                "Tearing down relay TCP connection on ROM reset (sessionGen=%d)",
                hdr.session_gen,
            )
            self._disconnect_relay_connection(fast_reconnect=True, suppress_status=True)
        else:
            self._sync_bridge_flags()
        self._bridge_heartbeat = (self._bridge_heartbeat + 1) & 0xFFFFFFFF
        self.backend.write_u32(SL_MB_OFF_BRIDGE_HEARTBEAT, self._bridge_heartbeat)
        if hdr.session_gen != 0:
            # Publish bridgeAckGen LAST so emu_bridge.lua releases its reset barrier
            # only after txReadIdx, rxWriteIdx, roomCode, bridgeFlags, and
            # bridgeHeartbeat are all consistent for this sessionGen.
            self.backend.write_u32(SL_MB_OFF_BRIDGE_ACK_GEN, hdr.session_gen)
        self._inject_randomizer_config()

    async def _send_tcp_frame(self, frame: bytes) -> bool:
        async with self._tx_lock:
            writer = self._writer
            if writer is None or writer.is_closing() or not self._relay_connected:
                return False
            try:
                writer.write(frame)
                await asyncio.wait_for(writer.drain(), timeout=self.send_timeout)
                return True
            except (asyncio.TimeoutError, ConnectionError, OSError) as exc:
                logger.warning("Relay TCP send failed/timed out (%s); closing connection", exc)
                self._relay_connected = False
                self._partner_online = False
                self._sync_bridge_flags()
                self.tracker.set_connection_status(False, False, 0)
                transport = writer.transport
                try:
                    writer.close()
                except Exception:
                    pass
                if transport is not None:
                    try:
                        transport.abort()
                    except Exception:
                        pass
                return False

    def _sample_rom_session(self) -> tuple[int, int, int]:
        """Read `(sessionGen, bridgeAckGen, romHeartbeat)` from the attached mailbox."""
        return (
            self.backend.read_u32(SL_MB_OFF_SESSION_GEN),
            self.backend.read_u32(SL_MB_OFF_BRIDGE_ACK_GEN),
            self.backend.read_u32(SL_MB_OFF_ROM_HEARTBEAT),
        )

    def _check_rom_session(self, gen_before: int, hb_before: int) -> Optional[int]:
        """Return updated heartbeat if the ROM session is unchanged, else None."""
        if not self.backend.is_attached:
            return None
        gen_after, ack_gen_after, hb_after = self._sample_rom_session()
        if gen_after != gen_before:
            return None
        if gen_before != 0 and ack_gen_after != gen_before:
            return None
        if self._heartbeat_regressed(hb_before, hb_after):
            return None
        return hb_after

    async def _drain_tx_from_mailbox(self, ring_size: int = SL_MAILBOX_RING_SIZE) -> int:
        """Read complete frames from `mailbox.txBuf` and forward over TCP."""
        if not self.backend.is_attached:
            return 0
        if not self._relay_connected and self._awaiting_room_handshake is None:
            return 0

        gen_before, ack_gen_before, hb_before = self._sample_rom_session()
        if gen_before != 0 and ack_gen_before != gen_before:
            return 0

        tx_write = self.backend.read_u32(SL_MB_OFF_TX_WRITE_IDX)
        tx_read = self.backend.read_u32(SL_MB_OFF_TX_READ_IDX)
        avail = ring_used(tx_write, tx_read, ring_size)
        forwarded = 0

        while avail >= SL_PKT_HEADER_SIZE and (
            self._relay_connected or self._awaiting_room_handshake is not None
        ):
            hdr_bytes = self.backend.read_tx_bytes(tx_read, SL_PKT_HEADER_SIZE, ring_size)
            try:
                header = SoulLinkPacketHeader.unpack(hdr_bytes)
            except ProtocolError:
                hb_now = self._check_rom_session(gen_before, hb_before)
                if hb_now is None:
                    logger.info(
                        "ROM reset detected while resyncing TX header (gen=%d, hb=%d); "
                        "skipping stale txReadIdx commit",
                        gen_before,
                        hb_before,
                    )
                    break
                hb_before = hb_now
                # Resynchronize one byte forward if ring stream was corrupted.
                tx_read = advance_ring_idx(tx_read, 1, peer_idx=tx_write, ring_size=ring_size)
                self.backend.write_u32(SL_MB_OFF_TX_READ_IDX, tx_read)
                avail -= 1
                continue

            frame_len = SL_PKT_HEADER_SIZE + header.payload_len
            if avail < frame_len:
                # Wait for ROM to finish writing the remainder of this frame.
                break

            frame = self.backend.read_tx_bytes(tx_read, frame_len, ring_size)

            hb_mid = self._check_rom_session(gen_before, hb_before)
            if hb_mid is None:
                logger.info(
                    "ROM reset detected while reading TX frame (gen=%d, hb=%d); "
                    "aborting drain before send",
                    gen_before,
                    hb_before,
                )
                break
            hb_before = hb_mid

            # While awaiting the ROM's acknowledgement of a room switch, discard
            # stale pre-switch TX frames (including old-room HANDSHAKE/MON_EVENT)
            # without forwarding them to the relay until a fresh HANDSHAKE for
            # the target room arrives.
            fenced_room = self._awaiting_room_handshake
            if fenced_room is not None:
                matched_handshake = False
                if header.pkt_type == SL_PKT_HANDSHAKE:
                    try:
                        hs = HandshakePayload.unpack(frame[SL_PKT_HEADER_SIZE:])
                        if hs.room_code == fenced_room:
                            matched_handshake = True
                    except ProtocolError:
                        pass

                if not matched_handshake:
                    logger.info(
                        "Discarding stale pre-room-switch TX frame (type=%d, seq=%d) "
                        "while awaiting HANDSHAKE for room '%s'",
                        int(header.pkt_type),
                        header.seq,
                        fenced_room,
                    )
                    hb_now = self._check_rom_session(gen_before, hb_before)
                    if hb_now is None:
                        break
                    hb_before = hb_now
                    tx_read = advance_ring_idx(tx_read, frame_len, peer_idx=tx_write, ring_size=ring_size)
                    self.backend.write_u32(SL_MB_OFF_TX_READ_IDX, tx_read)
                    avail -= frame_len
                    continue

                if not self._relay_connected:
                    # Preserve the fresh new-room HANDSHAKE until the relay connects.
                    break

            # If bridge has an explicit --room, guard against mismatched-room
            # HANDSHAKEs and fill empty roomCode from --room.
            effective_hs_room: Optional[str] = None
            if header.pkt_type == SL_PKT_HANDSHAKE:
                try:
                    hs = HandshakePayload.unpack(frame[SL_PKT_HEADER_SIZE:])
                    if self.room:
                        if hs.room_code and hs.room_code != self.room:
                            logger.info(
                                "Discarding mismatched-room HANDSHAKE ('%s' != '%s'); "
                                "fencing TX/RX until ROM handshakes '%s'",
                                hs.room_code,
                                self.room,
                                self.room,
                            )
                            hb_now = self._check_rom_session(gen_before, hb_before)
                            if hb_now is None:
                                break
                            hb_before = hb_now
                            self._awaiting_room_handshake = self.room
                            self._rx_pending.clear()
                            self.backend.write_u32(SL_MB_OFF_CONFIRMED_ROOM_TAG, 0)
                            tx_read = advance_ring_idx(
                                tx_read, frame_len, peer_idx=tx_write, ring_size=ring_size
                            )
                            self.backend.write_u32(SL_MB_OFF_TX_READ_IDX, tx_read)
                            avail -= frame_len
                            continue
                        if not hs.room_code:
                            hs.room_code = self.room
                            frame = pack_packet(
                                hs,
                                pkt_type=SL_PKT_HANDSHAKE,
                                seq=header.seq,
                                flags=header.flags,
                            )
                    effective_hs_room = hs.room_code
                except ProtocolError:
                    pass

            sent = await self._send_tcp_frame(frame)
            if not sent:
                # Do not advance txReadIdx so the frame is retried upon reconnect.
                break

            hb_after = self._check_rom_session(gen_before, hb_before)
            if hb_after is None:
                logger.info(
                    "ROM reset occurred during TCP send (gen=%d, hb=%d); "
                    "skipping stale txReadIdx commit",
                    gen_before,
                    hb_before,
                )
                break
            hb_before = hb_after

            if effective_hs_room:
                self.backend.write_u32(
                    SL_MB_OFF_CONFIRMED_ROOM_TAG,
                    room_confirm_tag(effective_hs_room),
                )

            if fenced_room is not None and self._awaiting_room_handshake == fenced_room:
                logger.info(
                    "ROM acknowledged room switch with HANDSHAKE for '%s'; lifting TX/RX fence",
                    fenced_room,
                )
                self._awaiting_room_handshake = None

            tx_read = advance_ring_idx(tx_read, frame_len, peer_idx=tx_write, ring_size=ring_size)
            self.backend.write_u32(SL_MB_OFF_TX_READ_IDX, tx_read)
            avail -= frame_len
            forwarded += 1
            self._inspect_frame("TX", frame)

        return forwarded

    def _on_attach(self) -> bool:
        """Initialize mailbox header on attach. Returns True if a ROM reset was handled."""
        hdr = self.backend.read_header()
        if not hdr.is_valid():
            raise ProtocolError("Mailbox header became invalid during attach initialization")
        reset_handled = False
        if self._detect_rom_reset(hdr):
            self._handle_rom_reset(hdr)
            reset_handled = True
        else:
            if (
                hdr.bridge_ack_gen == hdr.session_gen
                and self.room
                and (
                    hdr.confirmed_room_tag != room_confirm_tag(self.room)
                    or (hdr.room_code and hdr.room_code != self.room)
                )
            ):
                logger.info(
                    "Room '%s' not yet confirmed by ROM (mailbox room='%s', confirmedTag=0x%08X); "
                    "fencing TX/RX until ROM handshakes new room",
                    self.room,
                    hdr.room_code,
                    hdr.confirmed_room_tag,
                )
                self._rx_pending.clear()
                self._awaiting_room_handshake = self.room
                self.backend.write_u32(SL_MB_OFF_CONFIRMED_ROOM_TAG, 0)
                if self._writer is not None or self._relay_connected:
                    self._disconnect_relay_connection(fast_reconnect=True, suppress_status=True)
            self._last_session_gen = hdr.session_gen
            self._last_rom_heartbeat = hdr.rom_heartbeat
            if self.room:
                self.backend.write_room_code(self.room)
            self._sync_bridge_flags()
            self._inject_randomizer_config()
            # Tick heartbeat immediately so ROM sees bridge presence right away.
            self._bridge_heartbeat = (self._bridge_heartbeat + 1) & 0xFFFFFFFF
            self.backend.write_u32(SL_MB_OFF_BRIDGE_HEARTBEAT, self._bridge_heartbeat)
        return reset_handled

    async def _mailbox_loop(self) -> None:
        while not self._stop_event.is_set():
            if not self.backend.is_attached:
                try:
                    attached = self.backend.attach()
                except Exception as exc:
                    logger.debug("Backend attach failed: %s", exc)
                    attached = False
                if not attached:
                    await asyncio.sleep(max(self.poll_interval, 0.05))
                    continue

                try:
                    reset_handled = self._on_attach()
                except (OSError, RuntimeError, ProtocolError) as exc:
                    logger.warning(
                        "Post-attach initialization failed (%s); detaching to rescan",
                        exc,
                    )
                    self.backend.detach()
                    await asyncio.sleep(max(self.poll_interval, 0.05))
                    continue

                logger.info("Attached to %s", self.backend.attach_description)

                if self._relay_connected and not reset_handled:
                    # Notify freshly attached ROM that relay is already up; send
                    # (1, 0, 1) first so ROM always triggers a fresh HANDSHAKE.
                    was_partner_online = self._partner_online
                    self._inject_relay_status(
                        connected_to_relay=1,
                        partner_online=0,
                        peer_count=1,
                    )
                    if was_partner_online:
                        self._inject_relay_status(
                            connected_to_relay=1,
                            partner_online=1,
                            peer_count=2,
                        )

            try:
                hdr = self.backend.read_header()
                if not hdr.is_valid():
                    logger.warning("Mailbox signature lost (emulator reset?); detaching to rescan")
                    self.backend.detach()
                    await asyncio.sleep(0.1)
                    continue

                if self._detect_rom_reset(hdr):
                    self._handle_rom_reset(hdr)
                else:
                    self._last_session_gen = hdr.session_gen
                    self._last_rom_heartbeat = hdr.rom_heartbeat
                self._report_rom_save_status(hdr)

                # Keep roomCode updated if configured and empty in mailbox.
                if self.room and not hdr.room_code:
                    self.backend.write_room_code(self.room)

                # Tick bridgeHeartbeat and refresh bridgeFlags.
                self._bridge_heartbeat = (self._bridge_heartbeat + 1) & 0xFFFFFFFF
                self.backend.write_u32(SL_MB_OFF_BRIDGE_HEARTBEAT, self._bridge_heartbeat)
                self.backend.write_u32(SL_MB_OFF_BRIDGE_FLAGS, self._current_bridge_flags())

                # Flush inbound frames to ROM and drain outbound frames to relay.
                self._flush_rx_to_mailbox(hdr.ring_size)
                was_awaiting_room = self._awaiting_room_handshake is not None
                await self._drain_tx_from_mailbox(hdr.ring_size)
                if was_awaiting_room and self._awaiting_room_handshake is None:
                    self._flush_rx_to_mailbox(hdr.ring_size)
            except (OSError, RuntimeError, ProtocolError) as exc:
                logger.warning("Mailbox I/O error (%s); detaching to rescan", exc)
                self.backend.detach()

            await asyncio.sleep(self.poll_interval)

    async def _relay_loop(self) -> None:
        backoff = self.reconnect_base
        while not self._stop_event.is_set():
            reader: Optional[asyncio.StreamReader] = None
            writer: Optional[asyncio.StreamWriter] = None
            connected_this_attempt = False
            try:
                logger.info("Connecting to relay %s:%d...", self.relay_host, self.relay_port)
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(
                        self.relay_host, self.relay_port, ssl=self.ssl_context
                    ),
                    timeout=5.0,
                )
                enable_dead_peer_detection(writer)
                self._reader = reader
                self._writer = writer
                connected_this_attempt = True
                logger.info("Connected to relay %s:%d", self.relay_host, self.relay_port)

                # Discard any stale frames from a prior TCP session and always
                # enqueue RELAY_STATUS(1, 0, 1) so the ROM performs a fresh HANDSHAKE.
                self._rx_pending.clear()
                self._inject_relay_status(connected_to_relay=1, partner_online=0, peer_count=1)

                while not self._stop_event.is_set() and self._relay_connected:
                    # Apply natural TCP backpressure when ROM falls behind instead of
                    # silently evicting queued partner frames.
                    if len(self._rx_pending) >= self.max_rx_pending:
                        stall_deadline = asyncio.get_running_loop().time() + self.rx_stall_timeout
                        stalled = False
                        while (
                            len(self._rx_pending) >= self.max_rx_pending
                            and not self._stop_event.is_set()
                            and self._relay_connected
                        ):
                            if asyncio.get_running_loop().time() >= stall_deadline:
                                logger.warning(
                                    "RX queue remained full (%d frames) for %.1fs; "
                                    "disconnecting relay for clean FULL_SNAPSHOT resync",
                                    len(self._rx_pending),
                                    self.rx_stall_timeout,
                                )
                                stalled = True
                                break
                            await asyncio.sleep(0.02)
                        if stalled or self._stop_event.is_set() or not self._relay_connected:
                            break

                    result = await read_framed_packet(reader)
                    if result is None:
                        logger.info("Relay closed TCP connection")
                        break
                    if (
                        not self._relay_connected
                        or self._writer is not writer
                        or self._stop_event.is_set()
                    ):
                        break
                    header, payload_bytes, raw_frame = result

                    if header.pkt_type == SL_PKT_RELAY_STATUS:
                        try:
                            status = RelayStatusPayload.unpack(payload_bytes)
                            self._relay_connected = bool(status.connected_to_relay)
                            self._partner_online = bool(status.partner_online)
                            self._sync_bridge_flags()
                            if status.connected_to_relay:
                                # Only an accepted room ends the backoff; a refused
                                # bridge would otherwise retry at full speed forever.
                                backoff = self.reconnect_base
                            elif status.peer_count:
                                logger.warning("Relay refused the connection: the room is full")
                            else:
                                logger.warning(
                                    "Relay refused the connection: this room code is not allowed there"
                                )
                        except ProtocolError:
                            pass

                    self._inspect_frame("RX", raw_frame)
                    self._queue_rx_frame(raw_frame)
            except asyncio.CancelledError:
                break
            except (ConnectionError, OSError, asyncio.TimeoutError, ProtocolError) as exc:
                logger.warning("Relay connection error: %s", exc)
            finally:
                is_silent = writer is not None and self._silent_close_writer is writer
                if is_silent:
                    self._silent_close_writer = None
                is_fast_reconnect = writer is not None and self._fast_reconnect_writer is writer
                if is_fast_reconnect:
                    self._fast_reconnect_writer = None
                was_connected = connected_this_attempt or self._relay_connected
                self._reader = None
                self._writer = None
                if writer is not None:
                    try:
                        writer.close()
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
                self._rx_pending.clear()
                if was_connected and not is_silent:
                    self._inject_relay_status(connected_to_relay=0, partner_online=0, peer_count=0)
                else:
                    self._relay_connected = False
                    self._partner_online = False
                    self._sync_bridge_flags()
                    self.tracker.set_connection_status(False, False, 0)

            if self._stop_event.is_set():
                break

            if is_fast_reconnect:
                backoff = self.reconnect_base
                continue

            logger.info("Reconnecting to relay in %.2fs...", backoff)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
            except asyncio.TimeoutError:
                pass
            backoff = min(self.reconnect_max, backoff * 2.0)

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._stop_event.clear()
        self._tasks = [
            asyncio.create_task(self._mailbox_loop(), name="soullink-mailbox-loop"),
            asyncio.create_task(self._relay_loop(), name="soullink-relay-loop"),
        ]

    async def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception:
                pass
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        if self.backend.is_attached:
            self._inject_relay_status(connected_to_relay=0, partner_online=0, peer_count=0)
            try:
                self._flush_rx_to_mailbox()
            except (OSError, RuntimeError):
                pass
        else:
            self._relay_connected = False
            self._partner_online = False
            self.tracker.set_connection_status(False, False, 0)
        self._awaiting_room_handshake = None
        self._silent_close_writer = None
        self._fast_reconnect_writer = None
        self.backend.detach()

    async def __aenter__(self) -> SoulLinkBridge:
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.stop()


def parse_relay_endpoint(endpoint: str) -> tuple[str, int]:
    if endpoint.startswith("[") and "]" in endpoint:
        host, rest = endpoint[1:].split("]", 1)
        if rest.startswith(":"):
            return host or "127.0.0.1", int(rest[1:])
        return host or "127.0.0.1", 43383
    if ":" not in endpoint:
        return endpoint, 43383
    host, port_s = endpoint.rsplit(":", 1)
    return host or "127.0.0.1", int(port_s)


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="PokeSoulLink Emulator RAM Mailbox Bridge & Live Inspector"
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
        "--relay",
        default=None,
        help="Relay server host:port, or tls://host:port for a relay with a certificate (default: 127.0.0.1:43383)",
    )
    parser.add_argument(
        "--room",
        default=None,
        help=f"Room code written to mailbox.roomCode on attach (max {SL_ROOM_CODE_MAX_CHARS} ASCII chars)",
    )
    parser.add_argument(
        "--backend",
        choices=("procmem", "mmap"),
        default=None,
        help="Memory backend: 'procmem' (Linux /proc/<pid>/mem) or 'mmap' (shared file)",
    )
    parser.add_argument(
        "--pid",
        type=int,
        default=None,
        help="Explicit emulator PID for --backend procmem (auto-detected if omitted)",
    )
    parser.add_argument(
        "--process",
        default=None,
        help="Process name(s) to match for --backend procmem (default: melonDS,desmume)",
    )
    parser.add_argument(
        "--file",
        dest="mmap_file",
        default=None,
        help="Shared mailbox file path for --backend mmap",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=None,
        help="Mailbox polling interval in seconds (default: 0.02)",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        default=None,
        help="Print live decoded SoulLink packets to stdout",
    )
    parser.add_argument(
        "--state-file",
        default=None,
        help="Optional path to write a live JSON mirror of local/partner state",
    )
    parser.add_argument(
        "--linked-encounters",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Link first wild encounter per route/location (deletes partner catch on fail)",
    )
    parser.add_argument(
        "--delete-extra-route-catches",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Automatically delete extra catches on an already-used route when --linked-encounters is enabled",
    )
    parser.add_argument(
        "--linked-party",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Keep linked Pokemon pairs synchronized in both players' parties",
    )
    parser.add_argument(
        "--randomizer-seed",
        default=None,
        help="Randomizer seed (32-bit integer, 0x hex, or text string; 0/empty = auto Trainer ID)",
    )
    parser.add_argument(
        "--randomizer-similar-strength",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Balance randomized species by similar Base Stat Total (default: enabled)",
    )
    parser.add_argument(
        "--randomizer-ban-legendaries",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Ban legendary/mythical species from normal encounters (legendary->legendary on statics/roamers)",
    )
    parser.add_argument(
        "--randomizer-min-catch-rate",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Apply minimum catch rate floor in battle when randomizer is active (default: enabled)",
    )
    parser.add_argument(
        "--randomizer-ban-early-hazards",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Ban Shedinja, Ditto, Unown, Smeargle, and Wobbuffet from randomized pools",
    )
    parser.add_argument(
        "--randomizer-sync-seed",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Sync the leader's randomizer seed to the partner (default: enabled)",
    )
    parser.add_argument(
        "--randomizer-items",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Randomize field items (item balls and hidden items) on ROMs built with RANDOMIZER_ITEMS=1 (default: enabled)",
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
        loaded = load_config(args.config, no_config=args.no_config, section="bridge")
    except ConfigError as exc:
        parser.error(f"Invalid config: {exc}")

    bridge_cfg = loaded.bridge
    rules_cfg = loaded.rules
    rand_cfg = loaded.randomizer
    cli_rand_set = any(
        val is not None
        for val in (
            args.randomizer_seed,
            args.randomizer_similar_strength,
            args.randomizer_ban_legendaries,
            args.randomizer_min_catch_rate,
            args.randomizer_ban_early_hazards,
            args.randomizer_sync_seed,
            args.randomizer_items,
        )
    )
    args.randomizer_configured = rand_cfg.configured or cli_rand_set
    if args.randomizer_seed is not None:
        try:
            args.randomizer_seed = parse_randomizer_seed(args.randomizer_seed, "--randomizer-seed")
        except ConfigError as exc:
            parser.error(f"Invalid --randomizer-seed: {exc}")
    else:
        args.randomizer_seed = rand_cfg.seed
    args.randomizer_similar_strength = (
        args.randomizer_similar_strength
        if args.randomizer_similar_strength is not None
        else rand_cfg.similar_strength
    )
    args.randomizer_ban_legendaries = (
        args.randomizer_ban_legendaries
        if args.randomizer_ban_legendaries is not None
        else rand_cfg.ban_legendaries
    )
    args.randomizer_min_catch_rate = (
        args.randomizer_min_catch_rate
        if args.randomizer_min_catch_rate is not None
        else rand_cfg.min_catch_rate
    )
    args.randomizer_ban_early_hazards = (
        args.randomizer_ban_early_hazards
        if args.randomizer_ban_early_hazards is not None
        else rand_cfg.ban_early_hazards
    )
    args.randomizer_sync_seed = (
        args.randomizer_sync_seed
        if args.randomizer_sync_seed is not None
        else rand_cfg.sync_seed
    )
    args.randomizer_items = (
        args.randomizer_items
        if args.randomizer_items is not None
        else rand_cfg.randomize_items
    )
    args.config = str(loaded.source_path) if loaded.source_path is not None else None
    args.relay = args.relay if args.relay is not None else bridge_cfg.relay
    args.room = args.room if args.room is not None else bridge_cfg.room
    args.backend = args.backend if args.backend is not None else bridge_cfg.backend
    args.pid = args.pid if args.pid is not None else bridge_cfg.pid
    args.process = args.process if args.process is not None else bridge_cfg.process
    args.mmap_file = args.mmap_file if args.mmap_file is not None else bridge_cfg.mmap_file
    args.poll_interval = (
        args.poll_interval if args.poll_interval is not None else bridge_cfg.poll_interval
    )
    args.inspect = args.inspect if args.inspect is not None else bridge_cfg.inspect
    args.state_file = args.state_file if args.state_file is not None else bridge_cfg.state_file
    args.verbose = args.verbose if args.verbose is not None else bridge_cfg.verbose
    args.reconnect_base = bridge_cfg.reconnect_base
    args.reconnect_max = bridge_cfg.reconnect_max
    args.max_rx_pending = bridge_cfg.max_rx_pending
    args.rx_stall_timeout = bridge_cfg.rx_stall_timeout
    args.send_timeout = bridge_cfg.send_timeout
    args.close_timeout = bridge_cfg.close_timeout
    args.linked_encounters = (
        args.linked_encounters
        if args.linked_encounters is not None
        else rules_cfg.linked_encounters
    )
    args.delete_extra_route_catches = (
        args.delete_extra_route_catches
        if args.delete_extra_route_catches is not None
        else rules_cfg.delete_extra_route_catches
    )
    args.linked_party = (
        args.linked_party if args.linked_party is not None else rules_cfg.linked_party
    )

    if args.room is not None:
        try:
            args.room = validate_room_code(args.room)
        except ValueError as exc:
            parser.error(f"Invalid --room: {exc}")
    return args


async def _run_cli(args: argparse.Namespace) -> None:
    if args.config:
        logger.info("Loaded configuration from %s", args.config)
    ssl_context = ssl.create_default_context() if args.relay.startswith("tls://") else None
    relay_host, relay_port = parse_relay_endpoint(args.relay.removeprefix("tls://"))
    if args.backend == "mmap":
        backend: MailboxBackend = MmapFileBackend(args.mmap_file)
    else:
        backend = ProcMemBackend(
            pid=args.pid,
            process_name=args.process,
            poll_interval=args.poll_interval,
        )

    bridge = SoulLinkBridge(
        backend=backend,
        relay_host=relay_host,
        relay_port=relay_port,
        room=args.room,
        poll_interval=args.poll_interval,
        inspect=args.inspect,
        state_file=args.state_file,
        reconnect_base=args.reconnect_base,
        reconnect_max=args.reconnect_max,
        max_rx_pending=args.max_rx_pending,
        rx_stall_timeout=args.rx_stall_timeout,
        send_timeout=args.send_timeout,
        close_timeout=args.close_timeout,
        linked_encounters=args.linked_encounters,
        delete_extra_route_catches=args.delete_extra_route_catches,
        linked_party=args.linked_party,
        randomizer_configured=args.randomizer_configured,
        randomizer_seed=args.randomizer_seed,
        randomizer_similar_strength=args.randomizer_similar_strength,
        randomizer_ban_legendaries=args.randomizer_ban_legendaries,
        randomizer_min_catch_rate=args.randomizer_min_catch_rate,
        randomizer_ban_early_hazards=args.randomizer_ban_early_hazards,
        randomizer_sync_seed=args.randomizer_sync_seed,
        randomizer_items=args.randomizer_items,
        ssl_context=ssl_context,
    )
    await bridge.start()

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
        await bridge.stop()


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

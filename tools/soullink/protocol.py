"""Binary wire protocol codec and ARM9 RAM Mailbox layout for PokeSoulLink.

All wire integers and mailbox fields are little-endian (`<`) and match the DS
ROM C structs byte-for-byte. Uses Python 3 standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
import struct
from typing import Any, Sequence

# ---------------------------------------------------------------------------
# Wire Packet Constants
# ---------------------------------------------------------------------------

SL_PKT_MAGIC = 0x534C  # Little-endian bytes: 0x4C, 0x53
SL_PROTO_VERSION = 1
SL_MAX_PAYLOAD_LEN = 512

SL_PKT_HEADER_FMT = "<HBBHH"
SL_PKT_HEADER_SIZE = struct.calcsize(SL_PKT_HEADER_FMT)  # 8 bytes

SL_PKT_FLAG_NEEDS_ACK = 0x01


class PacketType(IntEnum):
    HANDSHAKE = 1
    FULL_SNAPSHOT = 2
    PARTY_UPDATE = 3
    MON_EVENT = 4
    ACK = 5
    HEARTBEAT = 6
    RELAY_STATUS = 7
    LINK_SYNC = 8
    ENCOUNTER_SYNC = 9
    PARTY_SYNC = 10
    RANDOMIZER_SYNC = 11


# Aliases matching C enum names
SL_PKT_HANDSHAKE = PacketType.HANDSHAKE
SL_PKT_FULL_SNAPSHOT = PacketType.FULL_SNAPSHOT
SL_PKT_PARTY_UPDATE = PacketType.PARTY_UPDATE
SL_PKT_MON_EVENT = PacketType.MON_EVENT
SL_PKT_ACK = PacketType.ACK
SL_PKT_HEARTBEAT = PacketType.HEARTBEAT
SL_PKT_RELAY_STATUS = PacketType.RELAY_STATUS
SL_PKT_LINK_SYNC = PacketType.LINK_SYNC
SL_PKT_ENCOUNTER_SYNC = PacketType.ENCOUNTER_SYNC
SL_PKT_PARTY_SYNC = PacketType.PARTY_SYNC
SL_PKT_RANDOMIZER_SYNC = PacketType.RANDOMIZER_SYNC

# ---------------------------------------------------------------------------
# Pokemon Record Constants
# ---------------------------------------------------------------------------

SL_MON_RECORD_FMT = "<IIHHHHHHIBBBBI"
SL_MON_RECORD_SIZE = struct.calcsize(SL_MON_RECORD_FMT)  # 32 bytes

SL_MON_FLAG_FORM_MASK = 0x001F
SL_MON_FLAG_GENDER_SHIFT = 5
SL_MON_FLAG_GENDER_MASK = 0x0060
SL_MON_FLAG_IS_EGG = 0x0080
SL_MON_FLAG_IS_SHINY = 0x0100
SL_MON_FLAG_IS_DEAD = 0x0200
SL_MON_FLAG_PENDING_DEATH = 0x0400
SL_MON_FLAG_PENDING_RELEASE = 0x0800
SL_MON_FLAG_LOCAL_FAINT = 0x1000
SL_MON_FLAG_EXTRA_ROUTE_CATCH = 0x2000
SL_MON_FLAG_WILD_ENCOUNTER = 0x4000


class PairState(IntEnum):
    NONE = 0
    ACTIVE = 1
    DEAD = 2
    RELEASED = 3
    EXCESS_RELEASE = 4


SL_PAIR_NONE = PairState.NONE
SL_PAIR_ACTIVE = PairState.ACTIVE
SL_PAIR_DEAD = PairState.DEAD
SL_PAIR_RELEASED = PairState.RELEASED
SL_PAIR_EXCESS_RELEASE = PairState.EXCESS_RELEASE

SL_PAIR_FMT = "<IIIIHBB"
SL_PAIR_SIZE = struct.calcsize(SL_PAIR_FMT)  # 20 bytes
SL_LINK_SYNC_MAX_COUNT = 20
SL_LINK_SYNC_FLAG_LAST_CHUNK = 0x01
SL_LINK_SYNC_FLAG_INITIAL_LINK = 0x02


class MonLocation(IntEnum):
    NONE = 0
    PARTY = 1
    PC_BOX = 2
    DAYCARE = 3
    FAINTED_DEAD = 4
    RELEASED = 5


SL_LOC_NONE = MonLocation.NONE
SL_LOC_PARTY = MonLocation.PARTY
SL_LOC_PC_BOX = MonLocation.PC_BOX
SL_LOC_DAYCARE = MonLocation.DAYCARE
SL_LOC_FAINTED_DEAD = MonLocation.FAINTED_DEAD
SL_LOC_RELEASED = MonLocation.RELEASED


class MonEventType(IntEnum):
    CAUGHT = 1
    FAINTED = 2
    BOXED = 3
    WITHDRAWN = 4
    RELEASED = 5
    EVOLVED = 6
    UPDATED = 7
    ENCOUNTER_FAILED = 8


SL_EVENT_CAUGHT = MonEventType.CAUGHT
SL_EVENT_FAINTED = MonEventType.FAINTED
SL_EVENT_BOXED = MonEventType.BOXED
SL_EVENT_WITHDRAWN = MonEventType.WITHDRAWN
SL_EVENT_RELEASED = MonEventType.RELEASED
SL_EVENT_EVOLVED = MonEventType.EVOLVED
SL_EVENT_UPDATED = MonEventType.UPDATED
SL_EVENT_ENCOUNTER_FAILED = MonEventType.ENCOUNTER_FAILED

SL_ENCOUNTER_MAPSEC_BASE = 126
SL_ENCOUNTER_MAPSEC_COUNT = 109
SL_ENCOUNTER_BYTES = 32


class EncounterState(IntEnum):
    UNVISITED = 0
    CAUGHT = 1
    FAILED = 2


SL_ENC_UNVISITED = EncounterState.UNVISITED
SL_ENC_CAUGHT = EncounterState.CAUGHT
SL_ENC_FAILED = EncounterState.FAILED

SL_RULE_LINKED_ENCOUNTERS = 0x01
SL_RULE_DELETE_EXTRA = 0x02
SL_RULE_LINKED_PARTY = 0x04

SL_RAND_FLAG_SIMILAR_STRENGTH = 0x0001
SL_RAND_FLAG_BAN_LEGENDARIES = 0x0002
SL_RAND_FLAG_MIN_CATCH_RATE = 0x0004
SL_RAND_FLAG_BAN_EARLY_HAZARDS = 0x0008
SL_RAND_FLAG_SYNC_SEED = 0x0010
SL_RAND_FLAG_ITEMS = 0x0020
SL_RAND_FLAGS_MASK = (
    SL_RAND_FLAG_SIMILAR_STRENGTH
    | SL_RAND_FLAG_BAN_LEGENDARIES
    | SL_RAND_FLAG_MIN_CATCH_RATE
    | SL_RAND_FLAG_BAN_EARLY_HAZARDS
    | SL_RAND_FLAG_SYNC_SEED
    | SL_RAND_FLAG_ITEMS
)
SL_RAND_FLAGS_DEFAULT = (
    SL_RAND_FLAG_SIMILAR_STRENGTH
    | SL_RAND_FLAG_MIN_CATCH_RATE
    | SL_RAND_FLAG_SYNC_SEED
    | SL_RAND_FLAG_ITEMS
)

# ---------------------------------------------------------------------------
# Payload Formats & Sizes
# ---------------------------------------------------------------------------

SL_ROOM_CODE_LEN = 16
SL_ROOM_CODE_MAX_CHARS = SL_ROOM_CODE_LEN - 1  # 15 ASCII chars + NUL terminator
SL_PARTY_SIZE = 6
SL_SNAPSHOT_MAX_COUNT = 12
SL_SNAPSHOT_FLAG_IS_LAST_CHUNK = 0x01

SL_HANDSHAKE_FMT = "<H8HHIIHH16s"
SL_HANDSHAKE_SIZE = struct.calcsize(SL_HANDSHAKE_FMT)  # 48 bytes

SL_PARTY_UPDATE_HDR_FMT = "<IB3x"
SL_PARTY_UPDATE_HDR_SIZE = struct.calcsize(SL_PARTY_UPDATE_HDR_FMT)  # 8 bytes
SL_PARTY_UPDATE_SIZE = SL_PARTY_UPDATE_HDR_SIZE + SL_PARTY_SIZE * SL_MON_RECORD_SIZE  # 200 bytes

SL_FULL_SNAPSHOT_HDR_FMT = "<IHHBBH"
SL_FULL_SNAPSHOT_HDR_SIZE = struct.calcsize(SL_FULL_SNAPSHOT_HDR_FMT)  # 12 bytes

SL_MON_EVENT_HDR_FMT = "<HBxI"
SL_MON_EVENT_HDR_SIZE = struct.calcsize(SL_MON_EVENT_HDR_FMT)  # 8 bytes
SL_MON_EVENT_SIZE = SL_MON_EVENT_HDR_SIZE + SL_MON_RECORD_SIZE  # 40 bytes

SL_ACK_FMT = "<HHI"
SL_ACK_SIZE = struct.calcsize(SL_ACK_FMT)  # 8 bytes

SL_HEARTBEAT_FMT = "<IHH"
SL_HEARTBEAT_SIZE = struct.calcsize(SL_HEARTBEAT_FMT)  # 8 bytes

SL_RELAY_STATUS_FMT = "<BBH"
SL_RELAY_STATUS_SIZE = struct.calcsize(SL_RELAY_STATUS_FMT)  # 4 bytes

SL_LINK_SYNC_HDR_FMT = "<IIHHBBH"
SL_LINK_SYNC_HDR_SIZE = struct.calcsize(SL_LINK_SYNC_HDR_FMT)  # 16 bytes

SL_ENCOUNTER_SYNC_FMT = "<IHH32s"
SL_ENCOUNTER_SYNC_SIZE = struct.calcsize(SL_ENCOUNTER_SYNC_FMT)  # 40 bytes

SL_PARTY_SYNC_FMT = "<IIB3x6H"
SL_PARTY_SYNC_SIZE = struct.calcsize(SL_PARTY_SYNC_FMT)  # 24 bytes

SL_RANDOMIZER_SYNC_FMT = "<IH2xI"
SL_RANDOMIZER_SYNC_SIZE = struct.calcsize(SL_RANDOMIZER_SYNC_FMT)  # 12 bytes

# ---------------------------------------------------------------------------
# RAM Mailbox Constants & Field Offsets (Total: 0x2060 = 8288 bytes)
# ---------------------------------------------------------------------------

SL_MAILBOX_MAGIC0 = 0x424D4C53  # b"SLMB"
SL_MAILBOX_MAGIC1 = 0x3130584F  # b"OX01"
SL_MAILBOX_SIGNATURE = b"SLMBOX01"
SL_MAILBOX_VERSION = 1
SL_MAILBOX_RING_SIZE = 4096

SL_MAILBOX_HEADER_FMT = "<IIHHIIII16sIIIIIIIIHHIIII"
SL_MAILBOX_HEADER_SIZE = struct.calcsize(SL_MAILBOX_HEADER_FMT)  # 0x0060 (96 bytes)
SL_MAILBOX_TX_OFFSET = 0x0060
SL_MAILBOX_RX_OFFSET = 0x1060
SL_MAILBOX_TOTAL_SIZE = 0x2060  # 8288 bytes

# Exact field offsets inside SoulLinkMailbox
SL_MB_OFF_MAGIC0 = 0x0000
SL_MB_OFF_MAGIC1 = 0x0004
SL_MB_OFF_VERSION = 0x0008
SL_MB_OFF_RING_SIZE = 0x000A
SL_MB_OFF_ROM_HEARTBEAT = 0x000C
SL_MB_OFF_BRIDGE_HEARTBEAT = 0x0010
SL_MB_OFF_BRIDGE_FLAGS = 0x0014
SL_MB_OFF_ROM_FLAGS = 0x0018
SL_MB_OFF_ROOM_CODE = 0x001C
SL_MB_OFF_TX_WRITE_IDX = 0x002C
SL_MB_OFF_TX_READ_IDX = 0x0030
SL_MB_OFF_RX_WRITE_IDX = 0x0034
SL_MB_OFF_RX_READ_IDX = 0x0038
SL_MB_OFF_LOCAL_REVISION = 0x003C
SL_MB_OFF_PARTNER_REVISION = 0x0040
SL_MB_OFF_LOCAL_TRAINER_ID = 0x0044
SL_MB_OFF_PARTNER_TRAINER_ID = 0x0048
SL_MB_OFF_LOCAL_MON_COUNT = 0x004C
SL_MB_OFF_PARTNER_MON_COUNT = 0x004E
SL_MB_OFF_PARTNER_STATE_PTR = 0x0050
SL_MB_OFF_SESSION_GEN = 0x0054
SL_MB_OFF_BRIDGE_ACK_GEN = 0x0058
SL_MB_OFF_RESERVED = 0x005C
SL_MB_OFF_CONFIRMED_ROOM_TAG = SL_MB_OFF_RESERVED
SL_MB_OFF_TX_BUF = SL_MAILBOX_TX_OFFSET
SL_MB_OFF_RX_BUF = SL_MAILBOX_RX_OFFSET

SL_BRIDGE_FLAG_RELAY_CONNECTED = 0x01
SL_BRIDGE_FLAG_PARTNER_ONLINE = 0x02
SL_BRIDGE_FLAG_RULE_LINKED_ENCOUNTERS = 0x0100
SL_BRIDGE_FLAG_RULE_DELETE_EXTRA = 0x0200
SL_BRIDGE_FLAG_RULE_LINKED_PARTY = 0x0400
SL_BRIDGE_FLAG_RAND_CONFIG_PRESENT = 0x00010000
SL_BRIDGE_FLAG_RAND_SIMILAR_STRENGTH = 0x00020000
SL_BRIDGE_FLAG_RAND_BAN_LEGENDARIES = 0x00040000
SL_BRIDGE_FLAG_RAND_MIN_CATCH_RATE = 0x00080000
SL_BRIDGE_FLAG_RAND_BAN_EARLY_HAZARDS = 0x00100000
SL_BRIDGE_FLAG_RAND_SYNC_SEED = 0x00200000
SL_BRIDGE_FLAG_RAND_ITEMS = 0x00400000

SL_ROM_FLAG_SAVE_LOADED = 0x01
SL_ROM_FLAG_TRACKING_ACTIVE = 0x02
# Last ExtraSaveChunk #6 write reached no Flash mirror (non-fatal; main save is intact).
SL_ROM_FLAG_SAVE_FLUSH_FAILED = 0x04

# Sanity assertions evaluated on module import
assert SL_PKT_HEADER_SIZE == 8
assert SL_MON_RECORD_SIZE == 32
assert SL_HANDSHAKE_SIZE == 48
assert SL_PARTY_UPDATE_SIZE == 200
assert SL_FULL_SNAPSHOT_HDR_SIZE == 12
assert SL_MON_EVENT_SIZE == 40
assert SL_ACK_SIZE == 8
assert SL_HEARTBEAT_SIZE == 8
assert SL_RELAY_STATUS_SIZE == 4
assert SL_PAIR_SIZE == 20
assert SL_LINK_SYNC_HDR_SIZE == 16
assert SL_ENCOUNTER_SYNC_SIZE == 40
assert SL_PARTY_SYNC_SIZE == 24
assert SL_RANDOMIZER_SYNC_SIZE == 12
assert SL_MAILBOX_HEADER_SIZE == 0x0060
assert SL_MAILBOX_TX_OFFSET + SL_MAILBOX_RING_SIZE == SL_MAILBOX_RX_OFFSET
assert SL_MAILBOX_RX_OFFSET + SL_MAILBOX_RING_SIZE == SL_MAILBOX_TOTAL_SIZE
assert struct.pack("<II", SL_MAILBOX_MAGIC0, SL_MAILBOX_MAGIC1) == SL_MAILBOX_SIGNATURE


class ProtocolError(ValueError):
    """Raised when wire bytes violate the SoulLink binary specification."""


# ---------------------------------------------------------------------------
# Helper Functions for Strings & Ring Buffers
# ---------------------------------------------------------------------------


def validate_room_code(room_code: str) -> str:
    """Validate and normalize a room code (max 15 ASCII chars + NUL terminator)."""
    cleaned = room_code.strip()
    try:
        raw = cleaned.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ProtocolError(
            f"Room code must contain only ASCII characters: {room_code!r}"
        ) from exc
    if b"\x00" in raw:
        raise ProtocolError("Room code must not contain NUL bytes")
    if len(raw) > SL_ROOM_CODE_MAX_CHARS:
        raise ProtocolError(
            f"Room code length {len(raw)} exceeds maximum of "
            f"{SL_ROOM_CODE_MAX_CHARS} ASCII characters"
        )
    return cleaned


def encode_room_code(room_code: str) -> bytes:
    """Encode a room code (<= 15 ASCII chars) into 16 NUL-terminated bytes."""
    cleaned = validate_room_code(room_code)
    return cleaned.encode("ascii").ljust(SL_ROOM_CODE_LEN, b"\x00")


def room_confirm_tag(room_code: str) -> int:
    """Return a deterministic non-zero u32 tag for a ROM-confirmed room code (0 = unconfirmed)."""
    if not room_code:
        return 0
    cleaned = validate_room_code(room_code)
    h = 0x811C9DC5
    for b in cleaned.encode("ascii"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h or 1


def decode_room_code(raw: bytes) -> str:
    """Decode a 16-byte null-padded ASCII room code."""
    nul = raw.find(b"\x00")
    if nul != -1:
        raw = raw[:nul]
    return raw.decode("ascii", errors="replace").strip()


def encode_trainer_name_ascii(name: str) -> tuple[int, ...]:
    """Encode up to 7 ASCII characters into 8 u16 code points (NUL terminated)."""
    codes = [ord(ch) & 0xFFFF for ch in name[:7]]
    while len(codes) < 8:
        codes.append(0)
    return tuple(codes)


def decode_trainer_name(words: Sequence[int]) -> str:
    """Decode trainerName[8] from either Gen 4 HGSS charcodes or plain ASCII."""
    chars: list[str] = []
    for w in words:
        if w == 0 or w == 0xFFFF:
            break
        if 0x0121 <= w <= 0x012A:
            chars.append(chr(ord("0") + (w - 0x0121)))
        elif 0x012B <= w <= 0x0144:
            chars.append(chr(ord("A") + (w - 0x012B)))
        elif 0x0145 <= w <= 0x015E:
            chars.append(chr(ord("a") + (w - 0x0145)))
        elif w == 0x01DE:
            chars.append(" ")
        elif 0x20 <= w <= 0x7E:
            chars.append(chr(w))
        else:
            chars.append("?")
    return "".join(chars)


def ring_used(write_idx: int, read_idx: int, ring_size: int = SL_MAILBOX_RING_SIZE) -> int:
    """Return number of unread bytes currently in a ring buffer.

    Works consistently for both wrapped (`0..ring_size-1`) and free-running
    32-bit monotonic indices.
    """
    diff = (write_idx - read_idx) & 0xFFFFFFFF
    if diff == ring_size:
        return ring_size
    return diff % ring_size


def ring_free(write_idx: int, read_idx: int, ring_size: int = SL_MAILBOX_RING_SIZE) -> int:
    """Return writable free bytes (leaves 1 sentinel byte to prevent full==empty)."""
    used = ring_used(write_idx, read_idx, ring_size)
    return max(0, ring_size - 1 - used)


def ring_read_bytes(
    buf: bytes | bytearray | memoryview,
    read_idx: int,
    count: int,
    ring_size: int = SL_MAILBOX_RING_SIZE,
) -> bytes:
    """Read `count` bytes from circular buffer `buf` starting at `read_idx % ring_size`."""
    if count <= 0:
        return b""
    start = read_idx % ring_size
    first_len = min(count, ring_size - start)
    second_len = count - first_len
    if second_len == 0:
        return bytes(buf[start : start + first_len])
    return bytes(buf[start : start + first_len]) + bytes(buf[0:second_len])


def ring_write_slices(
    write_idx: int,
    data: bytes,
    ring_size: int = SL_MAILBOX_RING_SIZE,
) -> list[tuple[int, bytes]]:
    """Split `data` into 1 or 2 `(offset, chunk)` segments handling wrap-around."""
    if not data:
        return []
    start = write_idx % ring_size
    first_len = min(len(data), ring_size - start)
    slices = [(start, data[:first_len])]
    if first_len < len(data):
        slices.append((0, data[first_len:]))
    return slices


def advance_ring_idx(
    idx: int,
    delta: int,
    peer_idx: int | None = None,
    ring_size: int = SL_MAILBOX_RING_SIZE,
) -> int:
    """Advance a ring index by `delta`, preserving wrapped or monotonic u32 mode."""
    if idx < ring_size and (peer_idx is None or peer_idx < ring_size):
        return (idx + delta) % ring_size
    return (idx + delta) & 0xFFFFFFFF


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class SoulLinkPacketHeader:
    magic: int = SL_PKT_MAGIC
    pkt_type: int = 0
    flags: int = 0
    seq: int = 0
    payload_len: int = 0

    def pack(self) -> bytes:
        if self.payload_len < 0 or self.payload_len > SL_MAX_PAYLOAD_LEN:
            raise ProtocolError(f"payload_len out of range: {self.payload_len}")
        return struct.pack(
            SL_PKT_HEADER_FMT,
            self.magic & 0xFFFF,
            int(self.pkt_type) & 0xFF,
            self.flags & 0xFF,
            self.seq & 0xFFFF,
            self.payload_len & 0xFFFF,
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> SoulLinkPacketHeader:
        if len(data) < SL_PKT_HEADER_SIZE:
            raise ProtocolError(
                f"Header truncated: expected {SL_PKT_HEADER_SIZE} bytes, got {len(data)}"
            )
        magic, pkt_type, flags, seq, payload_len = struct.unpack_from(SL_PKT_HEADER_FMT, data, 0)
        if magic != SL_PKT_MAGIC:
            raise ProtocolError(f"Invalid packet magic: 0x{magic:04X} (expected 0x{SL_PKT_MAGIC:04X})")
        if payload_len > SL_MAX_PAYLOAD_LEN:
            raise ProtocolError(
                f"Payload length {payload_len} exceeds maximum {SL_MAX_PAYLOAD_LEN}"
            )
        return cls(
            magic=magic,
            pkt_type=pkt_type,
            flags=flags,
            seq=seq,
            payload_len=payload_len,
        )


@dataclass
class SoulLinkMonRecord:
    personality: int = 0
    ot_id: int = 0
    species: int = 0
    held_item: int = 0
    met_location: int = 0
    hp: int = 0
    max_hp: int = 0
    flags: int = 0
    status: int = 0
    level: int = 0
    location: int = SL_LOC_NONE
    box_idx: int = 0
    slot_idx: int = 0
    last_update_tick: int = 0

    @property
    def form(self) -> int:
        return self.flags & SL_MON_FLAG_FORM_MASK

    @property
    def gender(self) -> int:
        return (self.flags & SL_MON_FLAG_GENDER_MASK) >> SL_MON_FLAG_GENDER_SHIFT

    @property
    def is_egg(self) -> bool:
        return bool(self.flags & SL_MON_FLAG_IS_EGG)

    @property
    def is_shiny(self) -> bool:
        return bool(self.flags & SL_MON_FLAG_IS_SHINY)

    @property
    def is_dead(self) -> bool:
        return bool(self.flags & SL_MON_FLAG_IS_DEAD)

    def is_empty(self) -> bool:
        return self.personality == 0 and self.species == 0

    def pack(self) -> bytes:
        return struct.pack(
            SL_MON_RECORD_FMT,
            self.personality & 0xFFFFFFFF,
            self.ot_id & 0xFFFFFFFF,
            self.species & 0xFFFF,
            self.held_item & 0xFFFF,
            self.met_location & 0xFFFF,
            self.hp & 0xFFFF,
            self.max_hp & 0xFFFF,
            self.flags & 0xFFFF,
            self.status & 0xFFFFFFFF,
            self.level & 0xFF,
            int(self.location) & 0xFF,
            self.box_idx & 0xFF,
            self.slot_idx & 0xFF,
            self.last_update_tick & 0xFFFFFFFF,
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview, offset: int = 0) -> SoulLinkMonRecord:
        if len(data) - offset < SL_MON_RECORD_SIZE:
            raise ProtocolError("Truncated SoulLinkMonRecord")
        vals = struct.unpack_from(SL_MON_RECORD_FMT, data, offset)
        return cls(*vals)

    def to_dict(self) -> dict[str, Any]:
        try:
            loc_name = MonLocation(self.location).name
        except ValueError:
            loc_name = str(self.location)
        return {
            "personality": self.personality,
            "ot_id": self.ot_id,
            "species": self.species,
            "held_item": self.held_item,
            "met_location": self.met_location,
            "hp": self.hp,
            "max_hp": self.max_hp,
            "flags": self.flags,
            "is_dead": self.is_dead,
            "is_shiny": self.is_shiny,
            "is_egg": self.is_egg,
            "status": self.status,
            "level": self.level,
            "location": self.location,
            "location_name": loc_name,
            "box_idx": self.box_idx,
            "slot_idx": self.slot_idx,
            "last_update_tick": self.last_update_tick,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> SoulLinkMonRecord:
        return cls(
            personality=int(d["personality"]),
            ot_id=int(d["ot_id"]),
            species=int(d["species"]),
            held_item=int(d["held_item"]),
            met_location=int(d["met_location"]),
            hp=int(d["hp"]),
            max_hp=int(d["max_hp"]),
            flags=int(d["flags"]),
            status=int(d["status"]),
            level=int(d["level"]),
            location=int(d["location"]),
            box_idx=int(d["box_idx"]),
            slot_idx=int(d["slot_idx"]),
            last_update_tick=int(d["last_update_tick"]),
        )


@dataclass
class HandshakePayload:
    proto_version: int = SL_PROTO_VERSION
    trainer_name: tuple[int, ...] = (0, 0, 0, 0, 0, 0, 0, 0)
    local_next_event_seq: int = 1
    trainer_id: int = 0
    local_revision: int = 0
    partner_last_recv_seq: int = 0
    pad: int = 0
    room_code: str = ""

    def pack(self) -> bytes:
        name_words = list(self.trainer_name[:8])
        while len(name_words) < 8:
            name_words.append(0)
        return struct.pack(
            SL_HANDSHAKE_FMT,
            self.proto_version & 0xFFFF,
            *(w & 0xFFFF for w in name_words),
            self.local_next_event_seq & 0xFFFF,
            self.trainer_id & 0xFFFFFFFF,
            self.local_revision & 0xFFFFFFFF,
            self.partner_last_recv_seq & 0xFFFF,
            self.pad & 0xFFFF,
            encode_room_code(self.room_code),
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> HandshakePayload:
        if len(data) != SL_HANDSHAKE_SIZE:
            raise ProtocolError(
                f"HandshakePayload must be {SL_HANDSHAKE_SIZE} bytes, got {len(data)}"
            )
        vals = struct.unpack(SL_HANDSHAKE_FMT, data)
        return cls(
            proto_version=vals[0],
            trainer_name=tuple(vals[1:9]),
            local_next_event_seq=vals[9],
            trainer_id=vals[10],
            local_revision=vals[11],
            partner_last_recv_seq=vals[12],
            pad=vals[13],
            room_code=decode_room_code(vals[14]),
        )


@dataclass
class PartyUpdatePayload:
    revision: int = 0
    party_count: int = 0
    party: list[SoulLinkMonRecord] = field(default_factory=list)

    def pack(self) -> bytes:
        records = list(self.party[:SL_PARTY_SIZE])
        while len(records) < SL_PARTY_SIZE:
            records.append(SoulLinkMonRecord())
        hdr = struct.pack(
            SL_PARTY_UPDATE_HDR_FMT,
            self.revision & 0xFFFFFFFF,
            self.party_count & 0xFF,
        )
        return hdr + b"".join(r.pack() for r in records)

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> PartyUpdatePayload:
        if len(data) != SL_PARTY_UPDATE_SIZE:
            raise ProtocolError(
                f"PartyUpdatePayload must be {SL_PARTY_UPDATE_SIZE} bytes, got {len(data)}"
            )
        revision, party_count = struct.unpack_from(SL_PARTY_UPDATE_HDR_FMT, data, 0)
        party = [
            SoulLinkMonRecord.unpack(data, SL_PARTY_UPDATE_HDR_SIZE + i * SL_MON_RECORD_SIZE)
            for i in range(SL_PARTY_SIZE)
        ]
        return cls(revision=revision, party_count=party_count, party=party)


@dataclass
class FullSnapshotPayload:
    revision: int = 0
    total_mons: int = 0
    start_index: int = 0
    count: int = 0
    flags: int = 0
    pad: int = 0  # ROM nextEventSeq at 0x0A, zero for legacy snapshots
    mons: list[SoulLinkMonRecord] = field(default_factory=list)

    def pack(self) -> bytes:
        count = len(self.mons) if self.count == 0 and self.mons else self.count
        if count != len(self.mons):
            raise ProtocolError(f"FullSnapshot count ({count}) != len(mons) ({len(self.mons)})")
        if count > SL_SNAPSHOT_MAX_COUNT:
            raise ProtocolError(
                f"FullSnapshot count {count} exceeds max {SL_SNAPSHOT_MAX_COUNT}"
            )
        hdr = struct.pack(
            SL_FULL_SNAPSHOT_HDR_FMT,
            self.revision & 0xFFFFFFFF,
            self.total_mons & 0xFFFF,
            self.start_index & 0xFFFF,
            count & 0xFF,
            self.flags & 0xFF,
            self.pad & 0xFFFF,
        )
        return hdr + b"".join(m.pack() for m in self.mons)

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> FullSnapshotPayload:
        if len(data) < SL_FULL_SNAPSHOT_HDR_SIZE:
            raise ProtocolError("FullSnapshotPayload header truncated")
        revision, total_mons, start_index, count, flags, pad = struct.unpack_from(
            SL_FULL_SNAPSHOT_HDR_FMT, data, 0
        )
        if count > SL_SNAPSHOT_MAX_COUNT:
            raise ProtocolError(f"FullSnapshot count {count} exceeds max {SL_SNAPSHOT_MAX_COUNT}")
        expected_len = SL_FULL_SNAPSHOT_HDR_SIZE + count * SL_MON_RECORD_SIZE
        if len(data) != expected_len:
            raise ProtocolError(
                f"FullSnapshotPayload size mismatch: expected {expected_len}, got {len(data)}"
            )
        mons = [
            SoulLinkMonRecord.unpack(data, SL_FULL_SNAPSHOT_HDR_SIZE + i * SL_MON_RECORD_SIZE)
            for i in range(count)
        ]
        return cls(
            revision=revision,
            total_mons=total_mons,
            start_index=start_index,
            count=count,
            flags=flags,
            pad=pad,
            mons=mons,
        )


@dataclass
class MonEventPayload:
    event_seq: int = 0
    event_type: int = SL_EVENT_UPDATED
    revision: int = 0
    mon: SoulLinkMonRecord = field(default_factory=SoulLinkMonRecord)

    def pack(self) -> bytes:
        hdr = struct.pack(
            SL_MON_EVENT_HDR_FMT,
            self.event_seq & 0xFFFF,
            int(self.event_type) & 0xFF,
            self.revision & 0xFFFFFFFF,
        )
        return hdr + self.mon.pack()

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> MonEventPayload:
        if len(data) != SL_MON_EVENT_SIZE:
            raise ProtocolError(
                f"MonEventPayload must be {SL_MON_EVENT_SIZE} bytes, got {len(data)}"
            )
        event_seq, event_type, revision = struct.unpack_from(SL_MON_EVENT_HDR_FMT, data, 0)
        mon = SoulLinkMonRecord.unpack(data, SL_MON_EVENT_HDR_SIZE)
        return cls(
            event_seq=event_seq,
            event_type=event_type,
            revision=revision,
            mon=mon,
        )


@dataclass
class AckPayload:
    acked_event_seq: int = 0
    pad: int = 0
    partner_revision: int = 0

    def pack(self) -> bytes:
        return struct.pack(
            SL_ACK_FMT,
            self.acked_event_seq & 0xFFFF,
            self.pad & 0xFFFF,
            self.partner_revision & 0xFFFFFFFF,
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> AckPayload:
        if len(data) != SL_ACK_SIZE:
            raise ProtocolError(f"AckPayload must be {SL_ACK_SIZE} bytes, got {len(data)}")
        acked_event_seq, pad, partner_revision = struct.unpack(SL_ACK_FMT, data)
        return cls(acked_event_seq=acked_event_seq, pad=pad, partner_revision=partner_revision)


@dataclass
class HeartbeatPayload:
    revision: int = 0
    local_mon_count: int = 0
    pad: int = 0

    def pack(self) -> bytes:
        return struct.pack(
            SL_HEARTBEAT_FMT,
            self.revision & 0xFFFFFFFF,
            self.local_mon_count & 0xFFFF,
            self.pad & 0xFFFF,
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> HeartbeatPayload:
        if len(data) != SL_HEARTBEAT_SIZE:
            raise ProtocolError(
                f"HeartbeatPayload must be {SL_HEARTBEAT_SIZE} bytes, got {len(data)}"
            )
        revision, local_mon_count, pad = struct.unpack(SL_HEARTBEAT_FMT, data)
        return cls(revision=revision, local_mon_count=local_mon_count, pad=pad)


@dataclass
class RelayStatusPayload:
    connected_to_relay: int = 0
    partner_online: int = 0
    peer_count: int = 0

    def pack(self) -> bytes:
        return struct.pack(
            SL_RELAY_STATUS_FMT,
            self.connected_to_relay & 0xFF,
            self.partner_online & 0xFF,
            self.peer_count & 0xFFFF,
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> RelayStatusPayload:
        if len(data) != SL_RELAY_STATUS_SIZE:
            raise ProtocolError(
                f"RelayStatusPayload must be {SL_RELAY_STATUS_SIZE} bytes, got {len(data)}"
            )
        connected_to_relay, partner_online, peer_count = struct.unpack(SL_RELAY_STATUS_FMT, data)
        return cls(
            connected_to_relay=connected_to_relay,
            partner_online=partner_online,
            peer_count=peer_count,
        )


@dataclass
class SoulLinkPair:
    local_personality: int = 0
    local_ot_id: int = 0
    partner_personality: int = 0
    partner_ot_id: int = 0
    link_id: int = 0
    state: int = SL_PAIR_NONE
    flags: int = 0

    def pack(self) -> bytes:
        return struct.pack(
            SL_PAIR_FMT,
            self.local_personality & 0xFFFFFFFF,
            self.local_ot_id & 0xFFFFFFFF,
            self.partner_personality & 0xFFFFFFFF,
            self.partner_ot_id & 0xFFFFFFFF,
            self.link_id & 0xFFFF,
            int(self.state) & 0xFF,
            self.flags & 0xFF,
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview, offset: int = 0) -> SoulLinkPair:
        if len(data) - offset < SL_PAIR_SIZE:
            raise ProtocolError("Truncated SoulLinkPair")
        vals = struct.unpack_from(SL_PAIR_FMT, data, offset)
        return cls(*vals)

    def to_dict(self) -> dict[str, Any]:
        try:
            state_name = PairState(self.state).name
        except ValueError:
            state_name = str(self.state)
        return {
            "local_personality": self.local_personality,
            "local_ot_id": self.local_ot_id,
            "partner_personality": self.partner_personality,
            "partner_ot_id": self.partner_ot_id,
            "link_id": self.link_id,
            "state": self.state,
            "state_name": state_name,
            "flags": self.flags,
        }


@dataclass
class LinkSyncPayload:
    link_revision: int = 0
    leader_trainer_id: int = 0
    total_entries: int = 0
    start_index: int = 0
    count: int = 0
    flags: int = 0
    pad: int = 0
    entries: list[SoulLinkPair] = field(default_factory=list)

    def pack(self) -> bytes:
        count = len(self.entries) if self.count == 0 and self.entries else self.count
        if count != len(self.entries):
            raise ProtocolError(f"LinkSync count ({count}) != len(entries) ({len(self.entries)})")
        if count > SL_LINK_SYNC_MAX_COUNT:
            raise ProtocolError(
                f"LinkSync count {count} exceeds max {SL_LINK_SYNC_MAX_COUNT}"
            )
        hdr = struct.pack(
            SL_LINK_SYNC_HDR_FMT,
            self.link_revision & 0xFFFFFFFF,
            self.leader_trainer_id & 0xFFFFFFFF,
            self.total_entries & 0xFFFF,
            self.start_index & 0xFFFF,
            count & 0xFF,
            self.flags & 0xFF,
            self.pad & 0xFFFF,
        )
        return hdr + b"".join(e.pack() for e in self.entries)

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> LinkSyncPayload:
        if len(data) < SL_LINK_SYNC_HDR_SIZE:
            raise ProtocolError("LinkSyncPayload header truncated")
        link_rev, leader_tid, total_entries, start_idx, count, flags, pad = struct.unpack_from(
            SL_LINK_SYNC_HDR_FMT, data, 0
        )
        if count > SL_LINK_SYNC_MAX_COUNT:
            raise ProtocolError(f"LinkSync count {count} exceeds max {SL_LINK_SYNC_MAX_COUNT}")
        expected_len = SL_LINK_SYNC_HDR_SIZE + count * SL_PAIR_SIZE
        if len(data) != expected_len:
            raise ProtocolError(
                f"LinkSyncPayload size mismatch: expected {expected_len}, got {len(data)}"
            )
        entries = [
            SoulLinkPair.unpack(data, SL_LINK_SYNC_HDR_SIZE + i * SL_PAIR_SIZE)
            for i in range(count)
        ]
        return cls(
            link_revision=link_rev,
            leader_trainer_id=leader_tid,
            total_entries=total_entries,
            start_index=start_idx,
            count=count,
            flags=flags,
            pad=pad,
            entries=entries,
        )


@dataclass
class EncounterSyncPayload:
    encounter_revision: int = 0
    rule_flags: int = 0
    pad: int = 0
    encounters: bytes = b"\x00" * SL_ENCOUNTER_BYTES

    def pack(self) -> bytes:
        raw = bytes(self.encounters[:SL_ENCOUNTER_BYTES]).ljust(SL_ENCOUNTER_BYTES, b"\x00")
        return struct.pack(
            SL_ENCOUNTER_SYNC_FMT,
            self.encounter_revision & 0xFFFFFFFF,
            self.rule_flags & 0xFFFF,
            self.pad & 0xFFFF,
            raw,
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> EncounterSyncPayload:
        if len(data) != SL_ENCOUNTER_SYNC_SIZE:
            raise ProtocolError(
                f"EncounterSyncPayload must be {SL_ENCOUNTER_SYNC_SIZE} bytes, got {len(data)}"
            )
        enc_rev, rule_flags, pad, raw = struct.unpack(SL_ENCOUNTER_SYNC_FMT, data)
        return cls(
            encounter_revision=enc_rev,
            rule_flags=rule_flags,
            pad=pad,
            encounters=raw,
        )


@dataclass
class PartySyncPayload:
    party_sync_revision: int = 0
    origin_trainer_id: int = 0
    active_link_count: int = 0
    active_link_ids: tuple[int, ...] = (0, 0, 0, 0, 0, 0)

    def pack(self) -> bytes:
        ids = list(self.active_link_ids[:SL_PARTY_SIZE])
        while len(ids) < SL_PARTY_SIZE:
            ids.append(0)
        return struct.pack(
            SL_PARTY_SYNC_FMT,
            self.party_sync_revision & 0xFFFFFFFF,
            self.origin_trainer_id & 0xFFFFFFFF,
            self.active_link_count & 0xFF,
            *(i & 0xFFFF for i in ids),
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> PartySyncPayload:
        if len(data) != SL_PARTY_SYNC_SIZE:
            raise ProtocolError(
                f"PartySyncPayload must be {SL_PARTY_SYNC_SIZE} bytes, got {len(data)}"
            )
        vals = struct.unpack(SL_PARTY_SYNC_FMT, data)
        return cls(
            party_sync_revision=vals[0],
            origin_trainer_id=vals[1],
            active_link_count=vals[2],
            active_link_ids=tuple(vals[3:9]),
        )


@dataclass
class RandomizerSyncPayload:
    randomizer_seed: int = 0
    randomizer_flags: int = SL_RAND_FLAGS_DEFAULT
    origin_trainer_id: int = 0

    def pack(self) -> bytes:
        return struct.pack(
            SL_RANDOMIZER_SYNC_FMT,
            self.randomizer_seed & 0xFFFFFFFF,
            self.randomizer_flags & 0xFFFF,
            self.origin_trainer_id & 0xFFFFFFFF,
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> RandomizerSyncPayload:
        if len(data) != SL_RANDOMIZER_SYNC_SIZE:
            raise ProtocolError(
                f"RandomizerSyncPayload must be {SL_RANDOMIZER_SYNC_SIZE} bytes, got {len(data)}"
            )
        vals = struct.unpack(SL_RANDOMIZER_SYNC_FMT, data)
        return cls(
            randomizer_seed=vals[0],
            randomizer_flags=vals[1],
            origin_trainer_id=vals[2],
        )


@dataclass
class MailboxHeader:
    magic0: int = SL_MAILBOX_MAGIC0
    magic1: int = SL_MAILBOX_MAGIC1
    version: int = SL_MAILBOX_VERSION
    ring_size: int = SL_MAILBOX_RING_SIZE
    rom_heartbeat: int = 0
    bridge_heartbeat: int = 0
    bridge_flags: int = 0
    rom_flags: int = 0
    room_code: str = ""
    tx_write_idx: int = 0
    tx_read_idx: int = 0
    rx_write_idx: int = 0
    rx_read_idx: int = 0
    local_revision: int = 0
    partner_revision: int = 0
    local_trainer_id: int = 0
    partner_trainer_id: int = 0
    local_mon_count: int = 0
    partner_mon_count: int = 0
    partner_state_ptr: int = 0
    session_gen: int = 0
    bridge_ack_gen: int = 0
    reserved: int = 0

    @property
    def confirmed_room_tag(self) -> int:
        return self.reserved & 0xFFFFFFFF

    def pack(self) -> bytes:
        return struct.pack(
            SL_MAILBOX_HEADER_FMT,
            self.magic0 & 0xFFFFFFFF,
            self.magic1 & 0xFFFFFFFF,
            self.version & 0xFFFF,
            self.ring_size & 0xFFFF,
            self.rom_heartbeat & 0xFFFFFFFF,
            self.bridge_heartbeat & 0xFFFFFFFF,
            self.bridge_flags & 0xFFFFFFFF,
            self.rom_flags & 0xFFFFFFFF,
            encode_room_code(self.room_code),
            self.tx_write_idx & 0xFFFFFFFF,
            self.tx_read_idx & 0xFFFFFFFF,
            self.rx_write_idx & 0xFFFFFFFF,
            self.rx_read_idx & 0xFFFFFFFF,
            self.local_revision & 0xFFFFFFFF,
            self.partner_revision & 0xFFFFFFFF,
            self.local_trainer_id & 0xFFFFFFFF,
            self.partner_trainer_id & 0xFFFFFFFF,
            self.local_mon_count & 0xFFFF,
            self.partner_mon_count & 0xFFFF,
            self.partner_state_ptr & 0xFFFFFFFF,
            self.session_gen & 0xFFFFFFFF,
            self.bridge_ack_gen & 0xFFFFFFFF,
            self.reserved & 0xFFFFFFFF,
        )

    @classmethod
    def unpack(cls, data: bytes | memoryview) -> MailboxHeader:
        if len(data) < SL_MAILBOX_HEADER_SIZE:
            raise ProtocolError(
                f"Mailbox header truncated: expected {SL_MAILBOX_HEADER_SIZE}, got {len(data)}"
            )
        vals = struct.unpack_from(SL_MAILBOX_HEADER_FMT, data, 0)
        return cls(
            magic0=vals[0],
            magic1=vals[1],
            version=vals[2],
            ring_size=vals[3],
            rom_heartbeat=vals[4],
            bridge_heartbeat=vals[5],
            bridge_flags=vals[6],
            rom_flags=vals[7],
            room_code=decode_room_code(vals[8]),
            tx_write_idx=vals[9],
            tx_read_idx=vals[10],
            rx_write_idx=vals[11],
            rx_read_idx=vals[12],
            local_revision=vals[13],
            partner_revision=vals[14],
            local_trainer_id=vals[15],
            partner_trainer_id=vals[16],
            local_mon_count=vals[17],
            partner_mon_count=vals[18],
            partner_state_ptr=vals[19],
            session_gen=vals[20],
            bridge_ack_gen=vals[21],
            reserved=vals[22],
        )

    def is_valid(self) -> bool:
        return (
            self.magic0 == SL_MAILBOX_MAGIC0
            and self.magic1 == SL_MAILBOX_MAGIC1
            and self.version == SL_MAILBOX_VERSION
            and self.ring_size == SL_MAILBOX_RING_SIZE
        )


# ---------------------------------------------------------------------------
# Packet Encode / Decode Dispatch
# ---------------------------------------------------------------------------

PayloadType = (
    HandshakePayload
    | PartyUpdatePayload
    | FullSnapshotPayload
    | MonEventPayload
    | AckPayload
    | HeartbeatPayload
    | RelayStatusPayload
    | LinkSyncPayload
    | EncounterSyncPayload
    | PartySyncPayload
    | RandomizerSyncPayload
)

_PAYLOAD_DECODERS: dict[int, type] = {
    SL_PKT_HANDSHAKE: HandshakePayload,
    SL_PKT_FULL_SNAPSHOT: FullSnapshotPayload,
    SL_PKT_PARTY_UPDATE: PartyUpdatePayload,
    SL_PKT_MON_EVENT: MonEventPayload,
    SL_PKT_ACK: AckPayload,
    SL_PKT_HEARTBEAT: HeartbeatPayload,
    SL_PKT_RELAY_STATUS: RelayStatusPayload,
    SL_PKT_LINK_SYNC: LinkSyncPayload,
    SL_PKT_ENCOUNTER_SYNC: EncounterSyncPayload,
    SL_PKT_PARTY_SYNC: PartySyncPayload,
    SL_PKT_RANDOMIZER_SYNC: RandomizerSyncPayload,
}

_PAYLOAD_TO_PKT_TYPE: dict[type, PacketType] = {
    v: PacketType(k) for k, v in _PAYLOAD_DECODERS.items()
}


def pack_packet(
    payload: PayloadType | bytes,
    pkt_type: int | None = None,
    seq: int = 0,
    flags: int = 0,
) -> bytes:
    """Pack a packet header + payload into a binary frame."""
    if isinstance(payload, (bytes, bytearray, memoryview)):
        if pkt_type is None:
            raise ProtocolError("pkt_type is required when packing raw bytes")
        raw_payload = bytes(payload)
    else:
        if pkt_type is None:
            inferred = _PAYLOAD_TO_PKT_TYPE.get(type(payload))
            if inferred is None:
                raise ProtocolError(f"Unsupported payload type: {type(payload)!r}")
            pkt_type = int(inferred)
        raw_payload = payload.pack()

    header = SoulLinkPacketHeader(
        magic=SL_PKT_MAGIC,
        pkt_type=int(pkt_type),
        flags=flags,
        seq=seq,
        payload_len=len(raw_payload),
    )
    return header.pack() + raw_payload


def decode_payload(pkt_type: int, raw_payload: bytes | memoryview) -> PayloadType:
    """Decode raw payload bytes based on `pkt_type`."""
    cls = _PAYLOAD_DECODERS.get(int(pkt_type))
    if cls is None:
        raise ProtocolError(f"Unknown packet type: {pkt_type}")
    return cls.unpack(raw_payload)


def unpack_packet(frame: bytes | memoryview) -> tuple[SoulLinkPacketHeader, PayloadType]:
    """Decode a complete binary frame `(header + payload)`."""
    header = SoulLinkPacketHeader.unpack(frame)
    expected_len = SL_PKT_HEADER_SIZE + header.payload_len
    if len(frame) != expected_len:
        raise ProtocolError(
            f"Frame length mismatch: expected {expected_len}, got {len(frame)}"
        )
    payload_bytes = frame[SL_PKT_HEADER_SIZE:expected_len]
    return header, decode_payload(header.pkt_type, payload_bytes)


# ---------------------------------------------------------------------------
# Human-Readable Formatting (for --inspect)
# ---------------------------------------------------------------------------


def format_mon_summary(mon: SoulLinkMonRecord) -> str:
    """Return a concise single-line summary of a Pokemon record."""
    try:
        loc_name = MonLocation(mon.location).name
    except ValueError:
        loc_name = f"LOC({mon.location})"
    tags: list[str] = []
    if mon.is_dead:
        tags.append("DEAD")
    if mon.is_shiny:
        tags.append("SHINY")
    if mon.is_egg:
        tags.append("EGG")
    if mon.status:
        tags.append(f"STATUS=0x{mon.status:X}")
    tag_str = f" [{' '.join(tags)}]" if tags else ""
    loc_extra = f" box={mon.box_idx} slot={mon.slot_idx}" if mon.location == SL_LOC_PC_BOX else f" slot={mon.slot_idx}"
    return (
        f"species=#{mon.species} Lv.{mon.level} HP={mon.hp}/{mon.max_hp} "
        f"loc={loc_name}{loc_extra} met={mon.met_location} pid=0x{mon.personality:08X}{tag_str}"
    )


def format_packet_summary(
    header: SoulLinkPacketHeader,
    payload: PayloadType,
    direction: str = "",
) -> str:
    """Format a decoded SoulLink packet for live terminal inspection."""
    prefix = f"[{direction}] " if direction else ""
    try:
        pkt_name = PacketType(header.pkt_type).name
    except ValueError:
        pkt_name = f"PKT({header.pkt_type})"

    base = f"{prefix}{pkt_name} seq={header.seq}"
    if isinstance(payload, HandshakePayload):
        tname = decode_trainer_name(payload.trainer_name) or "<unnamed>"
        return (
            f"{base} room='{payload.room_code}' trainer='{tname}' "
            f"tid=0x{payload.trainer_id:08X} rev={payload.local_revision} "
            f"nextEventSeq={payload.local_next_event_seq} partnerLastSeq={payload.partner_last_recv_seq}"
        )
    if isinstance(payload, PartyUpdatePayload):
        active = [
            format_mon_summary(m)
            for m in payload.party[: payload.party_count]
            if not m.is_empty()
        ]
        summary = " | ".join(active) if active else "<empty>"
        return f"{base} rev={payload.revision} count={payload.party_count}: {summary}"
    if isinstance(payload, FullSnapshotPayload):
        last = " LAST" if (payload.flags & SL_SNAPSHOT_FLAG_IS_LAST_CHUNK) else ""
        mons_str = "; ".join(format_mon_summary(m) for m in payload.mons)
        return (
            f"{base} rev={payload.revision} range={payload.start_index}..{payload.start_index + payload.count - 1}/"
            f"{payload.total_mons}{last}: {mons_str or '<empty>'}"
        )
    if isinstance(payload, MonEventPayload):
        try:
            ev_name = MonEventType(payload.event_type).name
        except ValueError:
            ev_name = f"EVENT({payload.event_type})"
        return (
            f"{base} event={ev_name} evSeq={payload.event_seq} rev={payload.revision} "
            f"{format_mon_summary(payload.mon)}"
        )
    if isinstance(payload, AckPayload):
        return f"{base} ackedEventSeq={payload.acked_event_seq} partnerRev={payload.partner_revision}"
    if isinstance(payload, HeartbeatPayload):
        return f"{base} rev={payload.revision} localMons={payload.local_mon_count}"
    if isinstance(payload, RelayStatusPayload):
        return (
            f"{base} relay={payload.connected_to_relay} "
            f"partnerOnline={payload.partner_online} peers={payload.peer_count}"
        )
    if isinstance(payload, LinkSyncPayload):
        last = " LAST" if (payload.flags & SL_LINK_SYNC_FLAG_LAST_CHUNK) else ""
        init = " INITIAL" if (payload.flags & SL_LINK_SYNC_FLAG_INITIAL_LINK) else ""
        return (
            f"{base} linkRev={payload.link_revision} leader=0x{payload.leader_trainer_id:08X} "
            f"entries={payload.start_index}+{payload.count}/{payload.total_entries} "
            f"rules=0x{payload.pad:04X}{init}{last}"
        )
    if isinstance(payload, EncounterSyncPayload):
        return f"{base} encRev={payload.encounter_revision} rules=0x{payload.rule_flags:04X}"
    if isinstance(payload, PartySyncPayload):
        ids = [str(i) for i in payload.active_link_ids[: payload.active_link_count]]
        return (
            f"{base} partyRev={payload.party_sync_revision} "
            f"origin=0x{payload.origin_trainer_id:08X} linkIds=[{','.join(ids)}]"
        )
    if isinstance(payload, RandomizerSyncPayload):
        return (
            f"{base} seed=0x{payload.randomizer_seed:08X} "
            f"flags=0x{payload.randomizer_flags:04X} "
            f"origin=0x{payload.origin_trainer_id:08X}"
        )
    return f"{base} payload={payload!r}"

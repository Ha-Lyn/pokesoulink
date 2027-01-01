# PokéSoulLink — Mini TCP Relay & Emulator RAM Mailbox Bridge

PC-side tools (100% Python 3 standard library, **zero pip dependencies**) for connecting two instances of the modified Pokémon HeartGold/SoulSilver ROM in real-time **SoulLink** mode.

```text
[DS ROM - Player A] <== RAM Mailbox (0x2060B) ==> [bridge.py A]
                                                       |
                                                      TCP
                                                       v
                                               [relay_server.py]
                                                       ^
                                                      TCP
                                                       |
[DS ROM - Player B] <== RAM Mailbox (0x2060B) ==> [bridge.py B]
```

## Files

| File | Purpose |
| --- | --- |
| `protocol.py` | Binary wire protocol codec (little-endian) and exact `SoulLinkMailbox` layout (8288 bytes), matching the ROM's C structs byte-for-byte. |
| `config.py` | Unified TOML configuration loader and validator (`soullink.toml`) using only stdlib `tomllib`. |
| `soullink.example.toml` | Documented TOML configuration template for `relay_server.py` and `bridge.py`. |
| `soullink-relay.service` | systemd service unit for hosting the relay on a Linux server. |
| `relay_server.py` | Lightweight room-based TCP relay (`asyncio`), with automatic reconnection replacement by `trainerId` and per-room peer limits. |
| `bridge.py` | PC bridge connecting the emulator's RAM Mailbox to the TCP relay, with exponential reconnect backoff, live packet inspector (`--inspect`), and optional JSON state mirror (`--state-file`). |
| `emu_bridge.lua` | Lightweight Lua script for **BizHawk** and **DeSmuME** that mirrors `SoulLinkMailbox` from ARM9 Main RAM to a shared file used by `bridge.py --backend mmap`. |
| `test_e2e.py` | Automated unit and end-to-end test suite (simulating 2 ROMs, 2 bridges, and the real TCP relay). |
| `test_rom_sync.py` | Host-compiled C tests exercising the ROM's `src/soullink.c` handlers, Flash migration, and mailbox transport directly. |
| `test_config.py` | Unit tests for TOML config loading, validation, and CLI precedence. |

---

## Requirements

- **Python 3.11+** (no external packages required; stdlib `tomllib` is used to read `.toml`).
- Nintendo DS emulator:
  - **Linux (melonDS / DeSmuME)**: direct memory access via `/proc/<pid>/mem` (`--backend procmem`).
  - **Windows / macOS / Linux (BizHawk / DeSmuME)**: via Lua script `emu_bridge.lua` + `--backend mmap`.

---

## Usage

### 0. TOML Configuration (Optional)

Instead of passing every flag on the command line each time, copy `tools/soullink/soullink.example.toml` to `soullink.toml` (in the repo root or in `tools/soullink/soullink.toml` — already gitignored) and edit the `[relay]`, `[bridge]`, `[rules]`, and `[randomizer]` sections:

```bash
cp tools/soullink/soullink.example.toml tools/soullink/soullink.toml
python3 tools/soullink/relay_server.py
python3 tools/soullink/bridge.py
```

- **Precedence:** CLI flags > TOML file > default values.
- **Auto-discovery:** without `--config`, the scripts check `SOULLINK_CONFIG`, then `./soullink.toml`, and finally `tools/soullink/soullink.toml`.
- **Dedicated flags:** use `--config path/to/file.toml` to load a specific file, or `--no-config` to ignore any local `soullink.toml`.

#### `[randomizer]` Section (ROMs built with `RANDOMIZER=1` and/or `RANDOMIZER_ITEMS=1`)

```toml
[randomizer]
seed = 0                  # 32-bit int, "0x..." hex, text string (FNV-1a hash), or 0 / "" (auto Trainer ID)
sync_seed = true          # Sync the leader's seed to the partner (false = independent seeds)
similar_strength = true   # Balance randomized species by similar Base Stat Total (BST)
min_catch_rate = true     # Apply a minimum catch rate floor (45) in battle
ban_legendaries = false   # Ban legendaries/mythicals in normal encounters (legendary->legendary on statics/roamers)
ban_early_hazards = false # Ban Shedinja, Ditto, Unown, Smeargle, and Wobbuffet
randomize_items = true    # Randomize overworld Item Balls and Hidden Items on RANDOMIZER_ITEMS=1 ROMs
```

All keys above also have matching `bridge.py` CLI flags: `--randomizer-seed`, `--[no-]randomizer-sync-seed`, `--[no-]randomizer-similar-strength`, `--[no-]randomizer-min-catch-rate`, `--[no-]randomizer-ban-legendaries`, and `--[no-]randomizer-ban-early-hazards`. The resolved seed and flags are persisted inside the SoulLink save chunk.

### 1. Start the Mini TCP Relay

Run on a machine reachable by both players (localhost, LAN, VPS, or a tunnel such as Tailscale/ZeroTier/ngrok):

```bash
python3 tools/soullink/relay_server.py --host 0.0.0.0 --port 43383
```

Main options:
- `--host`: bind address (default: `0.0.0.0`)
- `--port`: TCP port (default: `43383`)
- `--max-room-size`: maximum peers per room (default: `2`)
- `-v / --verbose`: verbose connection logs

TOML-only options under `[relay]`:
- `rooms`: allowed room codes; the room code acts as a password. **Always set this when the relay is exposed to the internet** (default: any room allowed).
- `tls_cert` / `tls_key`: **optional** TLS; without them the relay uses plain TCP. With them, bridges connect using `--relay tls://domain:43383`.

For hosting on a VPS, see [the connection and monitoring tutorial](../../docs/soulink/connection-and-monitoring-tutorial.md).

---

### 2. Connect the Emulator via Bridge

#### Option A: Linux Direct Emulator Memory (`--backend procmem`)

Open the ROM in **melonDS** (or **DeSmuME**) and run:

```bash
python3 tools/soullink/bridge.py \
  --relay 127.0.0.1:43383 \
  --room johto-duo \
  --backend procmem \
  --process melonDS \
  --inspect
```

The bridge automatically finds the emulator process, scans writable regions in `/proc/<pid>/maps` + `/proc/<pid>/mem` for the `SLMBOX01` signature (`version=1`, `ringSize=4096`), and starts syncing as soon as the ROM initializes the mailbox.

> **Linux permission note (Yama ptrace):** If you get a permission error opening `/proc/<pid>/mem`, check `/proc/sys/kernel/yama/ptrace_scope` or use **Option B (Lua + mmap)**, which does not require `ptrace`.

#### Option B: BizHawk / DeSmuME with Lua Script (`--backend mmap`)

1. In your emulator (BizHawk or DeSmuME), load the ROM and open `tools/soullink/emu_bridge.lua` in the Lua Console.
   - Optionally set the `SOULLINK_MAILBOX_FILE` environment variable before launching the emulator (default: `/tmp/pokesoullink_mailbox.bin` on Linux/macOS or `pokesoullink_mailbox.bin` on Windows).
2. In a terminal, start the bridge pointing at the same file:

```bash
python3 tools/soullink/bridge.py \
  --relay YOUR_IP:43383 \
  --room johto-duo \
  --backend mmap \
  --file /tmp/pokesoullink_mailbox.bin \
  --inspect
```

---

### 3. Live Inspector and JSON Mirror

- `--inspect`: prints every decoded packet to stdout in real time (`HANDSHAKE`, `PARTY_UPDATE`, `MON_EVENT`, `FULL_SNAPSHOT`, `ACK`, `RELAY_STATUS`, `LINK_SYNC`, `ENCOUNTER_SYNC`, `PARTY_SYNC`, `RANDOMIZER_SYNC`), including species, level, HP/maxHP, status, location, `metLocation`, and `DEAD` flag.
- `--state-file path/to/state.json`: continuously writes an atomic JSON mirror of local and partner state (useful for stream/OBS overlays), while keeping the ROM's `.sav` as the primary persistence store.

Full example:

```bash
python3 tools/soullink/bridge.py \
  --relay 127.0.0.1:43383 \
  --room johto-duo \
  --backend procmem \
  --inspect \
  --state-file /tmp/soullink_overlay.json
```

---

## Binary Contract Summary

All fields are **little-endian (`<`)**:

- **Packet Header (`8 bytes`, `<HBBHH`)**: `magic=0x534C` (`4C 53`), `type (u8)`, `flags (u8)`, `seq (u16)`, `payloadLen (u16, 0..512)`.
- **Packet Types**:
  1. `SL_PKT_HANDSHAKE` (`48 B`)
  2. `SL_PKT_FULL_SNAPSHOT` (`12 + count*32 B`, max `12` records per chunk)
  3. `SL_PKT_PARTY_UPDATE` (`200 B`, header + 6× `SoulLinkMonRecord`)
  4. `SL_PKT_MON_EVENT` (`40 B`, header + 1× `SoulLinkMonRecord`)
  5. `SL_PKT_ACK` (`8 B`)
  6. `SL_PKT_HEARTBEAT` (`8 B`)
  7. `SL_PKT_RELAY_STATUS` (`4 B`)
  8. `SL_PKT_LINK_SYNC` (`16 + count*20 B`, max `20` pairs per chunk)
  9. `SL_PKT_ENCOUNTER_SYNC` (`40 B`)
  10. `SL_PKT_PARTY_SYNC` (`24 B`)
  11. `SL_PKT_RANDOMIZER_SYNC` (`12 B`)
- **Pokémon Record (`SoulLinkMonRecord`, `32 bytes`, `<IIHHHHHHIBBBBI`)**: PID, OT ID, species, heldItem, metLocation, hp, maxHp, flags (`FORM`, `GENDER`, `IS_EGG`, `IS_SHINY`, `IS_DEAD`), status, level, location, boxIdx, slotIdx, lastUpdateTick.
- **RAM Mailbox (`SoulLinkMailbox`, `0x2060` = `8288 bytes`)**:
  - `0x0000..0x005F`: header (`SLMBOX01`, `version=1`, `ringSize=4096`, heartbeats, flags, `roomCode[16]` with up to 15 ASCII chars + NUL, single-writer ring pointers `txWriteIdx`/`txReadIdx`/`rxWriteIdx`/`rxReadIdx`, revisions, `partnerStatePtr`, `sessionGen` at `0x0054`, `bridgeAckGen` at `0x0058`, and `confirmedRoomTag` at `0x005C`).
  - `0x0060..0x105F`: `txBuf[4096]` (ROM -> Bridge).
  - `0x1060..0x205F`: `rxBuf[4096]` (Bridge -> ROM).

---

## Running the Tests

From the repository root:

```bash
python3 -m unittest discover -s tools/soullink -v
```

The test suite verifies:
1. Exact sizes, field offsets, and binary roundtrips for all protocol structs and the RAM Mailbox.
2. Two instances connecting in the same room (`RELAY_STATUS`, `HANDSHAKE`, `FULL_SNAPSHOT`).
3. Real-time catches (`MON_EVENT(CAUGHT)` + `ACK` clearing the outbox).
4. Damage and faints/deaths (`hp=0`, `SL_MON_FLAG_IS_DEAD`) reflected immediately in the partner's party and roster.
5. Partner disconnect, offline outbox queuing, and automatic replay on reconnect until full convergence.
6. `.sav` persistence (including V1/V2/V3 -> V4 migration) preserving partner state and randomizer config across restarts.
7. Room isolation, 4096-byte ring buffer wrap-around, and clean replacement when reconnecting with the same `trainerId`.

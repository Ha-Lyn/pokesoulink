# Tutorial — Setting Up the SoulLink Connection and Live Monitoring

> **Language:** English | [Português](tutorial-conexao-e-monitoramento.md)

This guide walks through connecting **two Pokémon HeartGold instances** running the `pokesoulink` ROM (PC A ↔ PC B) via the **TCP Mini Relay** and **RAM Mailbox Bridge**, monitoring your partner's Pokémon and states in real time, and verifying local persistence in each player's save file (`.sav` / `.dsv`).

---

## Connection Overview

```mermaid
flowchart LR
    subgraph PCA["PC A"]
        EmuA["DS Emulator\n(pokeheartgold.us.nds ROM)"]
        MBoxA["RAM Mailbox\n(SLMBOX01 / 0x2060 B)"]
        BridgeA["bridge.py\n(--inspect / --state-file)"]
        SaveA[(".sav / .dsv\nExtraSaveChunk #6")]
        EmuA <--> MBoxA
        MBoxA <--> BridgeA
        EmuA <--> SaveA
    end

    Relay["relay_server.py\n(TCP :43383, room-based)"]

    subgraph PCB["PC B"]
        BridgeB["bridge.py\n(--inspect / --state-file)"]
        MBoxB["RAM Mailbox\n(SLMBOX01 / 0x2060 B)"]
        EmuB["DS Emulator\n(pokeheartgold.us.nds ROM)"]
        SaveB[(".sav / .dsv\nExtraSaveChunk #6")]
        BridgeB <--> MBoxB
        MBoxB <--> EmuB
        EmuB <--> SaveB
    end

    BridgeA <-->|Binary TCP| Relay
    Relay <-->|Binary TCP| BridgeB
```

Under the hood:
- The ROM exposes an `0x2060`-byte (8288 B) **RAM Mailbox (`SLMBOX01`)** in ARM9 memory and persists both local tracking and the partner's cached roster in free pages `47..49` of the 512 KB Flash save (`ExtraSaveChunk #6`).
- **`bridge.py`** reads/writes the Mailbox ring buffers in the emulator and forwards binary frames over TCP to **`relay_server.py`**.
- **`relay_server.py`** groups both players by matching room code (`--room`) and relays packets between them.

---

## Prerequisites

1. **Python 3.10+** on the machines running the relay and bridges (**no `pip install` needed** — Python standard library only).
2. **Built ROM** on both machines: `build/heartgold.us/pokeheartgold.us.nds` (built with `make COMPARE=0`).
3. **Nintendo DS emulator** on each machine:
   - **Linux:** `melonDS` or `DeSmuME` (works directly via `/proc/<pid>/mem` or via Lua + `mmap`).
   - **Windows / macOS:** `BizHawk` or `DeSmuME` with Lua scripting support (via `tools/soullink/emu_bridge.lua` + `--backend mmap`).
4. **Two saves with distinct `Trainer ID`s:**
   - The relay identifies each peer in a room by its save's `trainerId`. If PC A and PC B load the **exact same cloned save file** (identical `trainerId`), the relay treats the second client as a reconnect of the first and replaces the previous socket. When testing solo with two windows, use two separate saves (or start a New Game on the second instance).

---

## Step 1 — Start the TCP Mini Relay

Pick **one machine reachable by both PCs** (same LAN, a private network like **Tailscale** / **ZeroTier**, or a public server) and run:

```bash
python3 tools/soullink/relay_server.py --host 0.0.0.0 --port 43383
```

Available flags:

| Flag | Default | Description |
|---|---|---|
| `--host` | `0.0.0.0` | TCP bind address |
| `--port` | `43383` | TCP listening port |
| `--max-room-size` | `2` | Maximum simultaneous peers per room |
| `-v` / `--verbose` | off | Verbose logging of connections, rooms, and packets |

> **Which setup to pick:**
> - **Same LAN:** use the relay host's local IP (e.g. `192.168.1.50:43383`). No extra configuration.
> - **Self-hosted over the internet:** connect both PCs on a private **Tailscale** or **ZeroTier** network and use the relay host's virtual IP. No open ports and no certificate needed.
> - **Public server (VPS) or a forwarded router port:** follow the section below. Never open the port to the internet without setting `rooms`: by default the relay accepts any room.

### Hosting the relay on a public Linux server

Neither player hosts anything: both bridges connect out to the server. It needs Python 3.11+ and systemd 247+ (Debian 12, Ubuntu 24.04 or newer).

```bash
# From this repository: copy the relay (it needs only these files)
ssh root@VPS 'mkdir -p /opt/soullink /etc/soullink'
scp tools/soullink/{relay_server,config,protocol}.py root@VPS:/opt/soullink/
scp tools/soullink/soullink-relay.service root@VPS:/etc/systemd/system/

# Generate a random room code (15 characters)
python3 -c "import secrets; print(secrets.token_urlsafe(11))"
```

On the server, create `/etc/soullink/soullink.toml`. The room code is the password, so share it only with your partner:

```toml
[relay]
rooms = ["YOUR_ROOM_CODE"]
```

Then, on the server:

```bash
chmod 600 /etc/soullink/soullink.toml
ufw allow 43383/tcp
systemctl daemon-reload
systemctl enable --now soullink-relay
journalctl -u soullink-relay -f
```

Both players connect with `--relay <VPS_IP>:43383 --room=YOUR_ROOM_CODE` (keep the `=`: a generated code can start with `-`). The bridge's terminal output and the `--state-file` JSON can contain the room code: hide them on stream.

#### Optional: encrypt with TLS

Without a certificate everything works, but traffic (including the room code) crosses the internet unencrypted. If you have a domain pointing at the server:

1. Issue a certificate, e.g. `certbot certonly --standalone -d soullink.example.com` (port 80 must be reachable).
2. Uncomment the two `LoadCredential` lines in the service file, using your domain, and add to `[relay]` in the TOML:

   ```toml
   tls_cert = "/run/credentials/soullink-relay.service/cert.pem"
   tls_key = "/run/credentials/soullink-relay.service/key.pem"
   ```

3. Run `systemctl daemon-reload && systemctl restart soullink-relay`. The relay reads the certificate only at startup, so save a restart hook for renewals (this renews once now and remembers the hook):

   ```bash
   certbot renew --force-renewal --deploy-hook "systemctl restart soullink-relay"
   ```

4. Both players switch to `--relay tls://soullink.example.com:43383`. A relay with TLS on no longer accepts plain `host:port` connections.

Without a domain, a self-signed certificate also works if each player sets the `SSL_CERT_FILE` environment variable to a copy of the certificate, and it lists the server address as a `subjectAltName`.

---

## Step 2 — Connect PC A and PC B to the Relay

Pick a shared **room code** (up to **15 ASCII characters**, no spaces/NUL — e.g. `johto-duo`). Both players must pass the exact same `--room`.

### Mode A — Direct Linux Emulator RAM (`--backend procmem`)

Best for **melonDS** or **DeSmuME** on Linux without loading any Lua script.

1. Open `pokeheartgold.us.nds` in your emulator (melonDS or DeSmuME) and load your save.
2. In a terminal, start the bridge pointing at your relay:

```bash
python3 tools/soullink/bridge.py \
  --backend procmem \
  --process melonDS \
  --relay <RELAY_IP>:43383 \
  --room johto-duo \
  --inspect \
  --state-file /tmp/soullink_state.json
```

If using **DeSmuME**, replace `--process melonDS` with `--process desmume` (or pass `--pid <PID>` explicitly if multiple emulator instances are open on the same machine).

#### Linux memory-read permission (`ptrace_scope`)
Many Linux distributions default `cat /proc/sys/kernel/yama/ptrace_scope` to `1`, which restricts `/proc/<pid>/mem` access to a parent process inspecting its own child. If the bridge reports a permission error when attaching:
- **Option 1 (temporary until reboot, easiest for local dev):**
  ```bash
  sudo sysctl -w kernel.yama.ptrace_scope=0
  ```
- **Option 2 (no `sudo` required):** use **Mode B** below (`emu_bridge.lua` + `--backend mmap`).

---

### Mode B — Cross-Platform Lua + `mmap` File (`--backend mmap`)

Works on **Windows, Linux, and macOS** (BizHawk / DeSmuME) and does not depend on `ptrace_scope`.

1. **Inside the emulator (PC A and PC B):**
   - Load `pokeheartgold.us.nds`.
   - Open the emulator's Lua Console (*Tools → Lua Console* in BizHawk, or *Tools → Lua Scripting → New Lua Script Window* in DeSmuME) and load:
     ```text
     tools/soullink/emu_bridge.lua
     ```
   - By default, the Lua script creates/syncs the shared mailbox file at:
     - Linux/macOS: `/tmp/pokesoullink_mailbox.bin`
     - Windows: `pokesoullink_mailbox.bin` (current working directory)
   - *(Optional)* To use a custom path (e.g. two instances on the same PC), set the `SOULLINK_MAILBOX_FILE` environment variable before launching the emulator.

2. **In a terminal (on each PC):**
   ```bash
   python3 tools/soullink/bridge.py \
     --backend mmap \
     --file /tmp/pokesoullink_mailbox.bin \
     --relay <RELAY_IP>:43383 \
     --room johto-duo \
     --inspect \
     --state-file /tmp/soullink_state.json
   ```
   *(On Windows, pass `--file pokesoullink_mailbox.bin` or whatever path you set in `SOULLINK_MAILBOX_FILE`.)*

---

## Step 3 — Monitoring the Connection and Partner Pokémon

### 1. Live packet stream in the terminal (`--inspect`)

With `--inspect` enabled, `bridge.py` prints every decoded packet in real time (`[TX]` = sent by your ROM, `[RX]` = received from your partner):

```text
[RX] RELAY_STATUS seq=1 relay=1 partnerOnline=0 peers=1
[TX] HANDSHAKE seq=2 room='johto-duo' trainer='ALEX' tid=0xD6EA7AE6 rev=0 nextEventSeq=1 partnerLastSeq=0
[RX] RELAY_STATUS seq=2 relay=1 partnerOnline=1 peers=2
[RX] HANDSHAKE seq=2 room='johto-duo' trainer='GOLD' tid=0xBEEF1337 rev=0 nextEventSeq=1 partnerLastSeq=0
[TX] PARTY_UPDATE seq=4 rev=0 count=6: species=#383 Lv.100 HP=354/354 loc=PARTY slot=0 met=232 pid=0xCB0DA008 | ...
[RX] FULL_SNAPSHOT seq=5 rev=0 range=0..11/34: ...
[RX] FULL_SNAPSHOT seq=6 rev=0 range=12..23/34: ...
[RX] FULL_SNAPSHOT seq=7 rev=0 range=24..33/34 LAST: ...
[RX] MON_EVENT seq=17 event=FAINTED evSeq=1 rev=1 species=#383 Lv.100 HP=0/354 loc=FAINTED_DEAD slot=0 met=232 pid=0xCB0DA008 [DEAD]
[TX] ACK seq=15 ackedEventSeq=1 partnerRev=0
[TX] HEARTBEAT seq=18 rev=0 localMons=34
```

What confirms a healthy link:
- **`RELAY_STATUS ... partnerOnline=1 peers=2`**: both PCs are online in the same room.
- **`HANDSHAKE` (TX and RX)**: both exchanged trainer name, `tid`, and `room`.
- **`FULL_SNAPSHOT ... LAST`**: the full roster (Party + PC Boxes) synced and was atomically published into the partner's RAM.
- **`MON_EVENT` + `ACK`**: semantic events (`CAUGHT`, `FAINTED`, `BOXED`, `WITHDRAWN`, `RELEASED`, `EVOLVED`) are arriving and being acknowledged.
- **`HEARTBEAT` every ~3s**: confirms the ROM main loop (`NitroMain`), RAM Mailbox, and TCP socket are all alive.

---

### 2. Live dashboard via `--state-file` (JSON mirror)

When `--state-file /tmp/soullink_state.json` is passed, the bridge atomically writes a live JSON mirror on every state change:

```json
{
  "room": "johto-duo",
  "relay_connected": true,
  "partner_online": true,
  "peer_count": 2,
  "local": {
    "trainer_id": 3605691110,
    "trainer_name": "ALEX",
    "revision": 0,
    "party": [ ... ],
    "roster": { "0xCB0DA008:0xD6EABEE6": { ... } }
  },
  "partner": {
    "trainer_id": 3203339063,
    "trainer_name": "GOLD",
    "revision": 2,
    "party": [
      {
        "personality": 3406667784,
        "species": 383,
        "level": 100,
        "hp": 0,
        "max_hp": 354,
        "met_location": 232,
        "location_name": "FAINTED_DEAD",
        "is_dead": true,
        "is_shiny": false
      }
    ],
    "roster": { ... }
  }
}
```

You can open a second terminal to watch your partner's live party refresh every second:

```bash
python3 - <<'PY'
import json, time

STATE_FILE = "/tmp/soullink_state.json"

try:
    while True:
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            # The bridge only creates the file on its first state change (e.g. relay down at startup).
            print("\033[H\033[J", end="")
            print(f"Waiting for the first bridge update in {STATE_FILE}...")
            time.sleep(1)
            continue
        p = d["partner"]
        print("\033[H\033[J", end="")
        print(f"Room: {d['room']} | Relay: {d['relay_connected']} | Partner online: {d['partner_online']} ({p['trainer_name']})")
        print(f"Partner roster: {len(p['roster'])} Pokemon")
        for i, m in enumerate(p["party"], 1):
            dead = " [DEAD]" if m.get("is_dead") else ""
            print(f"  #{i} species={m['species']:>3} Lv.{m['level']:<3} HP {m['hp']:>3}/{m['max_hp']:<3} loc={m['location_name']} area={m['met_location']}{dead}")
        time.sleep(1)
except KeyboardInterrupt:
    pass
PY
```

*(The file only appears after the first state change the bridge records. If the relay is down when the bridge starts, the panel shows a waiting message and retries every second until the file exists.)*

*(Note: if `--state-file` becomes temporarily unwritable, the bridge logs a warning and keeps forwarding packets without dropping the connection.)*

---

### 3. Verifying Local Save Persistence (`.sav` / `.dsv`)

Whenever you **save the game normally via the in-game SAVE menu**, the ROM automatically persists the SoulLink state (your local tracking + partner's latest known roster + pending outbox) to **`ExtraSaveChunk #6`** (pages `47..49` in both mirrored banks of the 512 KB Flash chip, without breaking existing saves).

If that SoulLink write fails on the Flash chip, the main save is still kept and the game goes on, but the ROM raises the `SL_ROM_FLAG_SAVE_FLUSH_FAILED` (`0x04`) bit in the mailbox `romFlags` and `bridge.py` logs a warning: `ROM could not write the SoulLink checkpoint (ExtraSaveChunk #6) to Flash`. Until then, SoulLink progress since the last good checkpoint lives only in RAM. Save again in-game to retry. When the bit turns off, the bridge logs `ROM no longer reports a SoulLink checkpoint (ExtraSaveChunk #6) write failure`; the bit also turns off when you load a save or start a New Game, so that line alone does not prove the retry worked. If the game is reset before a successful retry, the bridge logs a warning that the progress that never reached Flash may have been lost.

To inspect your `.sav` or `.dsv` on disk and confirm the partner data is stored locally:

```bash
python3 - /path/to/pokeheartgold.us.dsv <<'PY'
import struct, sys

def crc16_ccitt(buf):
    crc = 0xFFFF
    for b in buf:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc

def is_newer_saveno(a, b):
    if a == 0xFFFFFFFF and b == 0:
        return False
    if a == 0 and b == 0xFFFFFFFF:
        return True
    return a > b

CHUNK_MAGIC = struct.pack("<I", 0x20060623)
BANK_SIZE = 0x40000
PROFILE_ID_OFFSET = 0x74  # SysInfo + CRC (0x60) + Options (4) + trainer name (16 bytes)

def main_save_trainer_id(data):
    """Trainer ID from the newest general block of the main save, the one the ROM compares."""
    best = None
    for base in (0, BANK_SIZE):
        pos = data.find(CHUNK_MAGIC, base + 8, base + BANK_SIZE)
        while pos != -1:
            start = pos - 8  # footer: count, size, magic, slot, crc
            count, size = struct.unpack_from("<II", data, start)
            slot, crc = struct.unpack_from("<HH", data, start + 12)
            if slot == 0 and size == start + 16 - base and crc == crc16_ccitt(data[base:start]):
                tid = struct.unpack_from("<I", data, base + PROFILE_ID_OFFSET)[0]
                if best is None or is_newer_saveno(count, best[0]):
                    best = (count, tid)
                break
            pos = data.find(CHUNK_MAGIC, pos + 4, base + BANK_SIZE)
    return None if best is None else best[1]

with open(sys.argv[1], "rb") as f:
    data = f.read()

SIZES = (0x2D18, 0x26D0)  # current v2, legacy v1
best = None
for bank, off in ((0, 47 * 0x1000), (1, 0x40000 + 47 * 0x1000)):
    matched = None
    for sz in SIZES:
        if len(data) < off + sz + 16:
            continue
        fmagic, saveno, size, idx, crc = struct.unpack_from("<IIIHH", data, off + sz)
        calc = crc16_ccitt(data[off : off + sz + 14])
        if fmagic == 0x20060623 and idx == 6 and size == sz and crc == calc:
            matched = (saveno, sz, fmagic, idx, crc, calc)
            break
    if matched is None:
        print(f"Mirror {bank} (0x{off:05X}): INVALID FOOTER")
        continue
    saveno, sz, fmagic, idx, crc, calc = matched
    magic, ver, flags = struct.unpack_from("<IHH", data, off)
    print(f"Mirror {bank} (0x{off:05X}): FOOTER OK saveno={saveno} magic=0x{magic:08X} ver={ver} size=0x{sz:X} crc=0x{crc:04X}/0x{calc:04X}")
    if best is None or is_newer_saveno(saveno, best[0]):
        best = (saveno, bank, off, magic, ver, sz)

if not best:
    sys.exit("No valid ExtraSaveChunk #6 mirror found.")

saveno, bank, off, magic, ver, sz = best
if magic != 0x534C5356 or ver not in (1, 2) or (ver == 2 and sz != 0x2D18) or (ver == 1 and sz != 0x26D0):
    sys.exit(f"Active mirror #{bank} (saveno={saveno}) has invalid SoulLink payload (magic=0x{magic:08X}, ver={ver}, size=0x{sz:X}); ROM will reject it.")

room = data[off + 8 : off + 24].split(b"\x00", 1)[0].decode("ascii", "replace")
ltid, ptid = struct.unpack_from("<II", data, off + 0x18)
lmons, pmons = struct.unpack_from("<HH", data, off + 0x3C)
main_tid = main_save_trainer_id(data)
if main_tid is None:
    label = "Selected mirror (raw inspection; main save Trainer ID not found)"
elif ltid != 0 and main_tid != 0 and ltid != main_tid:
    label = "Selected mirror (raw inspection; the ROM will NOT load this chunk)"
else:
    label = "Active mirror"
print(f"{label}: #{bank} (saveno={saveno}, v{ver}) | Room: {room!r}")
print(f"Local TID: 0x{ltid:08X} ({lmons} mons) | Partner TID: 0x{ptid:08X} ({pmons} mons)")
if main_tid is None:
    print("Could not read the main save Trainer ID; cannot confirm whether the ROM accepts this chunk.")
elif label == "Active mirror":
    print(f"Main save Trainer ID: 0x{main_tid:08X} (the ROM accepts this mirror).")
else:
    sys.exit(f"Main save Trainer ID (0x{main_tid:08X}) differs from the mirror's Local TID (0x{ltid:08X}); the ROM rejects this chunk and starts an empty SoulLink state.")
PY
```

The ROM only loads the chunk when the `Local TID` stored in it is zero or matches the main save's Trainer ID. The script reads that Trainer ID from the newest general block of the save and only prints **Active mirror** when both match; if they differ, the output becomes a raw chunk inspection and the script exits with an error, because the ROM will ignore that data.

---

## Real-World Scenarios

- **Partner disconnects / loses internet:** keep playing normally. New events (`CAUGHT`, `FAINTED`, `BOXED`, `RELEASED`, etc.) queue in your local `outbox` (up to 32 events) and persist when you save. Once your partner reconnects, a `FULL_SNAPSHOT` + ordered `outbox` replay brings both instances back in sync until acknowledged (`ACK`).
- **ROM soft-reset or emulator restart:** the ROM generates a new `sessionGen` (`0x0054`) on boot; `bridge.py` (and `emu_bridge.lua`) detect the reset, clear stale ring indices, and automatically trigger a fresh `HANDSHAKE` + `FULL_SNAPSHOT`.
- **Switching rooms (`--room` changed):** the ROM clears the previous partner's state, ACK watermarks, and outbox before joining the new room so runs never bleed into each other.
- **Mid-battle fainting even if revived:** the hook in `BtlCmd_TryFaintMon` records `FAINTED` immediately when a player Pokémon hits `0 HP` in battle (excluding Link, Battle Frontier, Safari Zone, Pal Park, and Tutorial battles), while the 20-frame periodic scan handles out-of-battle changes (overworld poison, healing, evolutions, held items).

---

## Quick Troubleshooting

| Symptom | Likely Cause | Fix |
|---|---|---|
| `bridge.py` stays on `Waiting for emulator...` on Linux | `ptrace_scope=1` blocking `/proc/<pid>/mem` or non-matching process name | Check `ps aux \| grep -iE 'melonds\|desmume'`, pass `--pid <PID>`, run `sudo sysctl -w kernel.yama.ptrace_scope=0`, or switch to `--backend mmap` + `emu_bridge.lua` |
| `Invalid --room: Room code length ... exceeds maximum of 15` | Room code longer than 15 ASCII characters | Use at most 15 ASCII characters (e.g. `johto-duo`) |
| One player joins and the other disconnects immediately | Both loaded a clone of the exact same save (`trainerId` collision) | Use saves with distinct `Trainer ID`s on each instance |
| `Relay refused the connection: this room code is not allowed there` | The relay sets `rooms` and `--room` is not on that list | Use the exact room code configured on the relay |
| Bridge connects and drops repeatedly, or logs a certificate/SSL error | Only one side is using TLS, or the certificate is not trusted | Use `tls://` only when the relay has `tls_cert` set, with the hostname the certificate was issued for |
| `partnerOnline=0` even though both are running | Mismatched `--room` between PC A and PC B, or TCP port `43383` blocked | Verify identical `--room` on both PCs and test reachability with `nc -zv <RELAY_IP> 43383` |
| Emulator is running, but `SLMBOX01` is never found | Emulator loaded a vanilla ROM instead of this repo's built ROM | Open `build/heartgold.us/pokeheartgold.us.nds` built from this branch |

---

## Environment Verification (Automated Tests)

Before playing, you can verify the protocol, relay, bridge, and Lua adapter in under 3 seconds:

```bash
python3 -m unittest discover -s tools/soullink -v
```

Expected output: all discovered tests pass (`OK`).

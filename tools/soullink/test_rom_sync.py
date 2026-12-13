"""Exercise the ROM SoulLink C handlers and mailbox transport with host cc."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


def _extract_static_fn(source: str, name: str) -> str:
    start = source.index(" SoulLink_" + name + "(")
    start = source.rindex("\nstatic ", 0, start)
    return source[start : source.index("\n}", start) + 2] + "\n"


def _extract_public_fn(source: str, signature: str) -> str:
    start = source.index("\n" + signature)
    return source[start : source.index("\n}", start) + 2] + "\n"


def _compile_and_run(code: str, name: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / name
        subprocess.run(
            [
                "cc",
                "-std=c99",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wno-unused-function",
                "-Wno-unused-parameter",
                "-Wno-unused-but-set-variable",
                "-Wno-pointer-to-int-cast",
                "-x",
                "c",
                "-",
                "-o",
                str(exe),
            ],
            input=code,
            text=True,
            check=True,
        )
        subprocess.run([str(exe)], check=True)


@unittest.skipUnless(shutil.which("cc"), "requires a host C compiler")
class RomSyncTest(unittest.TestCase):
    def _soullink_base_harness(self) -> tuple[str, str, str]:
        header = (ROOT / "include/soullink.h").read_text()
        source = (ROOT / "src/soullink.c").read_text()
        types = header[header.index("#define SOULLINK_EXTRA") : header.index("void SoulLinkSave_Init")]
        runtime = source[source.index("typedef struct SoulLinkRuntimeState") : source.index("} SoulLinkRuntimeState;")]
        return source, types, runtime

    def test_snapshot_and_replacement(self) -> None:
        source, types, runtime = self._soullink_base_harness()
        code = (
            r"""
#include <assert.h>
#include <string.h>
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
typedef int BOOL, SaveData;
enum {FALSE, TRUE, PLAYER_NAME_LENGTH=7, PARTY_SIZE=6, SPECIES_NONE=0};
#define MI_CpuClear8(dst,n) memset(dst,0,n)
#define MI_CpuCopy8(src,dst,n) memcpy(dst,src,n)
#define SoulLink_MarkDirty()
#define SoulLink_SendHandshake(x)
#define SoulLink_SendPartyUpdate()
#define SoulLink_ReplayOutbox(x)
"""
            + types
            + runtime
            + r"""
} SoulLinkRuntimeState;
static SoulLinkRuntimeState sSoulLinkState;
static u16 ack;
static void SoulLink_SendAck(u16 seq) { ack = seq; }
#define SoulLinkTransport_SendPacket(a,b,c,d,e) TRUE
"""
        )
        for name in (
            "AllocTxSeq",
            "PrevEventSeq",
            "FindMonIndex",
            "UpsertMon",
            "ResetReceiveHistory",
            "OutboxPush",
            "OutboxAckUpTo",
            "BeginFullSync",
            "StepSnapshotTransfer",
            "UpdatePartnerPartyFromEvent",
            "HandleFullSnapshot",
            "HandleMonEvent",
            "HandleHandshake",
        ):
            code += _extract_static_fn(source, name)

        code += r"""
#define state sSoulLinkState
static void release(u16 seq, u32 rev) {
    SoulLinkPayloadMonEvent event = {0};
    event.eventSeq = seq;
    event.revision = rev;
    event.eventType = SL_EV_RELEASED;
    event.mon.species = 1;
    SoulLink_HandleMonEvent((u8 *)&event, sizeof(event));
    assert(ack == seq && state.save.partnerLastRecvSeq == seq);
    assert(state.save.partnerMons[0].location == SL_LOC_RELEASED);
}
int main(void) {
    SoulLinkPayloadHandshake hs = {0};
    SoulLinkPayloadMonEvent event = {0};
    SoulLinkPayloadSnapshotHeader snap = {0};
    for (int i = 1; i <= 33; ++i) {
        event.eventSeq = (u16)i;
        SoulLink_OutboxPush(&event);
    }
    assert(state.outboxOverflowed);
    state.save.localNextEventSeq = 34;
    state.save.localMonCount = 13;
    state.save.localMons[0].species = 1;
    state.save.localRevision = 33;
    state.partnerOnline = TRUE;
    SoulLink_BeginFullSync(NULL);
    state.save.localNextEventSeq = 35; // new event while snapshot is in flight
    SoulLink_StepSnapshotTransfer();
    SoulLink_HandleFullSnapshot(state.txScratch, sizeof(state.txScratch));
    assert(state.snapshotStageActive && !ack && !state.save.partnerLastRecvSeq);
    SoulLink_StepSnapshotTransfer();
    SoulLink_HandleFullSnapshot(state.txScratch, sizeof(state.txScratch));
    assert(ack == 33);
    SoulLink_OutboxAckUpTo(ack);
    assert(!state.save.outboxCount);
    release(34, 34);

    state.save.partnerTrainerId = 2;
    state.save.partnerLastRecvSeq = 10;
    hs.protoVersion = SOULLINK_PROTO_VERSION;
    hs.trainerId = 3;
    hs.localNextEventSeq = 1;
    hs.partnerLastRecvSeq = 10;
    event.eventSeq = 1;
    SoulLink_OutboxPush(&event);
    SoulLink_HandleHandshake((u8 *)&hs, sizeof(hs));
    assert(!state.save.partnerMonCount && !state.save.partnerLastRecvSeq);
    assert(state.save.outboxCount == 1);
    snap.flags = SL_SNAPSHOT_FLAG_LAST_CHUNK;
    snap.nextEventSeq = 1;
    SoulLink_HandleFullSnapshot((u8 *)&snap, sizeof(snap));
    release(1, 1);
    return 0;
}
"""
        _compile_and_run(code, "sync")

    def test_rewind_survives_save_restart_and_seq_wrap_65535_to_1(self) -> None:
        """C3: rewind survives save+restart between handshake & snapshot, and 65535->1 wrap never stalls."""
        source, types, runtime = self._soullink_base_harness()
        code = (
            r"""
#include <assert.h>
#include <string.h>
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
typedef int BOOL, SaveData;
enum {FALSE, TRUE, PLAYER_NAME_LENGTH=7, PARTY_SIZE=6, SPECIES_NONE=0};
#define MI_CpuClear8(dst,n) memset(dst,0,n)
#define MI_CpuCopy8(src,dst,n) memcpy(dst,src,n)
#define SoulLink_MarkDirty()
#define SoulLink_SendHandshake(x)
#define SoulLink_SendPartyUpdate()
#define SoulLink_ReplayOutbox(x)
"""
            + types
            + runtime
            + r"""
} SoulLinkRuntimeState;
static SoulLinkRuntimeState sSoulLinkState;
static u16 lastAck;
static void SoulLink_SendAck(u16 seq) { lastAck = seq; }
#define SoulLinkTransport_SendPacket(a,b,c,d,e) TRUE
"""
        )
        for name in (
            "AllocTxSeq",
            "AllocEventSeq",
            "PrevEventSeq",
            "FindMonIndex",
            "UpsertMon",
            "ResetReceiveHistory",
            "OutboxPush",
            "OutboxAckUpTo",
            "UpdatePartnerPartyFromEvent",
            "HandleFullSnapshot",
            "HandleMonEvent",
            "HandleHandshake",
        ):
            code += _extract_static_fn(source, name)

        code += r"""
int main(void) {
    /* Part 1: Rewind handshake -> save & restart BEFORE snapshot commits -> reconnect -> snapshot commits */
    SoulLinkSaveData savedFlash;
    SoulLinkPayloadHandshake hs = {0};
    u8 snapBuf[sizeof(SoulLinkPayloadSnapshotHeader) + sizeof(SoulLinkMonRecord)];
    SoulLinkPayloadSnapshotHeader snapHdr = {0};
    SoulLinkMonRecord starter = {0};
    SoulLinkMonRecord futureMon = {0};

    sSoulLinkState.save.partnerTrainerId = 0x11223344u;
    sSoulLinkState.save.partnerRevision = 10u;
    sSoulLinkState.save.partnerLastRecvSeq = 10u;
    sSoulLinkState.committedSnapshotRev = 10u;

    starter.personality = 0xAAA1u;
    starter.otId = 0x11223344u;
    starter.species = 155u;
    starter.lastUpdateTick = 2u;
    SoulLink_UpsertMon(sSoulLinkState.save.partnerMons, &sSoulLinkState.save.partnerMonCount, &starter);

    futureMon.personality = 0xBBB2u;
    futureMon.otId = 0x11223344u;
    futureMon.species = 16u;
    futureMon.lastUpdateTick = 10u;
    SoulLink_UpsertMon(sSoulLinkState.save.partnerMons, &sSoulLinkState.save.partnerMonCount, &futureMon);
    assert(sSoulLinkState.save.partnerMonCount == 2u);

    /* Partner restored an older save (rev=3, nextEventSeq=4) */
    hs.protoVersion = SOULLINK_PROTO_VERSION;
    hs.trainerId = 0x11223344u;
    hs.localRevision = 3u;
    hs.localNextEventSeq = 4u;
    SoulLink_HandleHandshake((const u8 *)&hs, sizeof(hs));
    assert(sSoulLinkState.partnerHistoryRewound == TRUE);
    /* Must NOT lower persisted partnerRevision or partnerLastRecvSeq before snapshot commits */
    assert(sSoulLinkState.save.partnerRevision == 10u);
    assert(sSoulLinkState.save.partnerLastRecvSeq == 10u);

    /* Simulate saving to flash and cold-restarting (losing runtime partnerHistoryRewound) */
    savedFlash = sSoulLinkState.save;
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    sSoulLinkState.save = savedFlash;
    assert(sSoulLinkState.partnerHistoryRewound == FALSE);

    /* Reconnect: partner sends the same rewound handshake + snapshot containing only starter */
    SoulLink_HandleHandshake((const u8 *)&hs, sizeof(hs));
    assert(sSoulLinkState.partnerHistoryRewound == TRUE);

    snapHdr.revision = 3u;
    snapHdr.totalMons = 1u;
    snapHdr.startIndex = 0u;
    snapHdr.count = 1u;
    snapHdr.flags = SL_SNAPSHOT_FLAG_LAST_CHUNK;
    snapHdr.nextEventSeq = 4u;
    memcpy(snapBuf, &snapHdr, sizeof(snapHdr));
    memcpy(snapBuf + sizeof(snapHdr), &starter, sizeof(starter));
    SoulLink_HandleFullSnapshot(snapBuf, sizeof(snapBuf));

    /* Snapshot commit atomically purged abandoned futureMon and updated rev/seq together */
    assert(sSoulLinkState.partnerHistoryRewound == FALSE);
    assert(sSoulLinkState.save.partnerMonCount == 1u);
    assert(sSoulLinkState.save.partnerMons[0].personality == 0xAAA1u);
    assert(sSoulLinkState.save.partnerRevision == 3u);
    assert(sSoulLinkState.committedSnapshotRev == 3u);
    assert(sSoulLinkState.save.partnerLastRecvSeq == 3u);
    assert(lastAck == 3u);

    /* Part 2: Sequence wrap 65535 -> 1 with 4 pending events (65532..65535) in outbox */
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    lastAck = 0u;
    sSoulLinkState.save.localRevision = 65531u;
    sSoulLinkState.save.localNextEventSeq = 65532u;
    for (int i = 0; i < 4; ++i) {
        SoulLinkPayloadMonEvent ev = {0};
        sSoulLinkState.save.localRevision++;
        ev.eventSeq = SoulLink_AllocEventSeq();
        ev.eventType = SL_EV_UPDATED;
        ev.revision = sSoulLinkState.save.localRevision;
        ev.mon.species = 25u;
        SoulLink_OutboxPush(&ev);
    }
    /* After allocating 65532, 65533, 65534, 65535, localNextEventSeq wrapped to 1 */
    assert(sSoulLinkState.save.localNextEventSeq == 1u);
    assert(sSoulLinkState.save.outboxCount == 4u);

    /* Receiver is at 65531 (behind by 4 events): handshake with localNextEventSeq=1 must NOT falsely rewind */
    sSoulLinkState.save.partnerTrainerId = 0x55667788u;
    sSoulLinkState.save.partnerRevision = 65531u;
    sSoulLinkState.save.partnerLastRecvSeq = 65531u;
    memset(&hs, 0, sizeof(hs));
    hs.protoVersion = SOULLINK_PROTO_VERSION;
    hs.trainerId = 0x55667788u;
    hs.localRevision = 65535u;
    hs.localNextEventSeq = 1u;
    SoulLink_HandleHandshake((const u8 *)&hs, sizeof(hs));
    assert(sSoulLinkState.partnerHistoryRewound == FALSE);
    assert(sSoulLinkState.save.partnerLastRecvSeq == 65531u);

    /* Emit event 1 while snapshot captured nextEventSeq=1 (covering up to 65535) */
    {
        SoulLinkPayloadMonEvent evWrap = {0};
        evWrap.eventSeq = SoulLink_AllocEventSeq();
        assert(evWrap.eventSeq == 1u);
        evWrap.eventType = SL_EV_RELEASED;
        evWrap.revision = 65536u;
        evWrap.mon.personality = 0xCAFEu;
        evWrap.mon.otId = 0x55667788u;
        evWrap.mon.species = 25u;
        SoulLink_OutboxPush(&evWrap);
        assert(sSoulLinkState.save.outboxCount == 5u);

        memset(&snapHdr, 0, sizeof(snapHdr));
        snapHdr.revision = 65535u;
        snapHdr.totalMons = 0u;
        snapHdr.startIndex = 0u;
        snapHdr.count = 0u;
        snapHdr.flags = SL_SNAPSHOT_FLAG_LAST_CHUNK;
        snapHdr.nextEventSeq = 1u;
        SoulLink_HandleFullSnapshot((const u8 *)&snapHdr, sizeof(snapHdr));
        assert(sSoulLinkState.save.partnerLastRecvSeq == 0xFFFFu);
        assert(lastAck == 0xFFFFu);

        /* ACK 0xFFFF drains 65532..65535 and preserves event 1 */
        SoulLink_OutboxAckUpTo(lastAck);
        assert(sSoulLinkState.save.outboxCount == 1u);
        assert(sSoulLinkState.save.outbox[sSoulLinkState.save.outboxHead].eventSeq == 1u);

        /* Event 1 is accepted right after partnerLastRecvSeq=0xFFFF and ACKed as 1 */
        SoulLink_HandleMonEvent((const u8 *)&evWrap, sizeof(evWrap));
        assert(sSoulLinkState.save.partnerLastRecvSeq == 1u);
        assert(lastAck == 1u);
        SoulLink_OutboxAckUpTo(lastAck);
        assert(sSoulLinkState.save.outboxCount == 0u);
    }

    return 0;
}
"""
        _compile_and_run(code, "rewind_wrap")

    def test_room_change_handshake_retries_after_tx_full_and_preserves_battle_catch(self) -> None:
        """M1 + C2: full TX retries room-change HANDSHAKE on next frame; room switch keeps pendingBattleCatchCount."""
        source, types, runtime = self._soullink_base_harness()
        code = (
            r"""
#include <assert.h>
#include <string.h>
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
typedef int BOOL;
enum {
    FALSE = 0,
    TRUE = 1,
    PLAYER_NAME_LENGTH = 7,
    PARTY_SIZE = 6,
    SPECIES_NONE = 0
};
#define SL_ROM_FLAG_SAVE_LOADED     (1u << 0)
#define SL_ROM_FLAG_TRACKING_ACTIVE (1u << 1)
#define SL_BRIDGE_FLAG_RELAY_CONNECTED (1u << 0)
#define SL_BRIDGE_FLAG_PARTNER_ONLINE  (1u << 1)
#define SOULLINK_SCAN_INTERVAL_FRAMES      20u
#define SOULLINK_HEARTBEAT_INTERVAL_FRAMES 180u
#define SOULLINK_OUTBOX_RETRY_FRAMES       90u
#define SOULLINK_MAX_RX_PER_FRAME          8u
#define SOULLINK_MAX_OUTBOX_REPLAY_BURST   4u
#define MI_CpuClear8(dst,n) memset(dst,0,n)
#define MI_CpuCopy8(src,dst,n) memcpy(dst,src,n)

typedef struct { int waitingAsync; } AsyncWriteMan;
typedef struct {
    int isNewGame;
    AsyncWriteMan asyncWriteMan;
} SaveData;
typedef struct { int dummy; } PlayerProfile;
typedef struct { int count; } Party;
typedef struct { int dummy; } Pokemon;

static int Save_FileExists(SaveData *s) { (void)s; return TRUE; }
static PlayerProfile *Save_PlayerData_GetProfile(SaveData *s) { (void)s; return NULL; }
static u32 PlayerProfile_GetTrainerID(PlayerProfile *p) { (void)p; return 0; }
static const u16 *PlayerProfile_GetNamePtr(PlayerProfile *p) { (void)p; return NULL; }
static Party *SaveArray_Party_Get(SaveData *s) { (void)s; static Party p; return &p; }
static int gStubPartyCount = 1;
static int Party_GetCount(Party *p) { (void)p; return gStubPartyCount; }
static Pokemon *Party_GetMonByIndex(Party *p, int i) { (void)p; (void)i; static Pokemon mon; return &mon; }
static u32 GetMonData(Pokemon *m, int field, void *buf) { (void)m; (void)field; (void)buf; return 0; }
enum { MON_DATA_PERSONALITY = 1, MON_DATA_OT_ID = 2 };
"""
            + types
            + runtime
            + r"""
} SoulLinkRuntimeState;
static SoulLinkRuntimeState sSoulLinkState;

static u32 gPollBridgeFlags = 0u;
static char gPollBridgeRoom[SOULLINK_ROOM_CODE_LEN];
static int gTxAllowSend = 1;
static int gHandshakeSentCount = 0;
static int gNonHandshakeSentCount = 0;
static char gLastHandshakeRoom[SOULLINK_ROOM_CODE_LEN];
static int gFlushRxCount = 0;
static int gPartyScanRanPastGuard = 0;

static void SoulLink_MarkDirty(void) {
    sSoulLinkState.saveDirty = TRUE;
    sSoulLinkState.ramStateDirty = TRUE;
}
static void SoulLink_FlushRamStateIfDirty(void) { sSoulLinkState.ramStateDirty = FALSE; }
static void SoulLink_OnNewGame(void) {}
static void SoulLink_OnSaveLoaded(SaveData *s) { (void)s; }
static void SoulLinkTransport_FlushRx(void) { gFlushRxCount++; }
static void SoulLinkTransport_Poll(
    u32 romFlags, u32 localRev, u32 partnerRev, u32 localTid, u32 partnerTid,
    u16 localCount, u16 partnerCount, const void *ptr, u32 *flagsOut, char *roomOut
) {
    (void)romFlags; (void)localRev; (void)partnerRev; (void)localTid; (void)partnerTid;
    (void)localCount; (void)partnerCount; (void)ptr;
    *flagsOut = gPollBridgeFlags;
    memcpy(roomOut, gPollBridgeRoom, SOULLINK_ROOM_CODE_LEN);
}
static BOOL SoulLinkTransport_SendPacket(u8 type, u8 flags, u16 seq, const void *payload, u16 len) {
    (void)flags; (void)seq;
    if (!gTxAllowSend) {
        return FALSE;
    }
    if (type == SL_PKT_HANDSHAKE && len == sizeof(SoulLinkPayloadHandshake)) {
        SoulLinkPayloadHandshake hs;
        memcpy(&hs, payload, sizeof(hs));
        memcpy(gLastHandshakeRoom, hs.roomCode, SOULLINK_ROOM_CODE_LEN);
        gHandshakeSentCount++;
    } else {
        gNonHandshakeSentCount++;
    }
    return TRUE;
}
static void SoulLink_ProcessIncoming(SaveData *s) { (void)s; }
static void SoulLink_ScanOnePCBox(SaveData *s) { (void)s; }
static BOOL SoulLink_MonRecordDiffers(const SoulLinkMonRecord *a, const SoulLinkMonRecord *b) {
    return memcmp(a, b, sizeof(*a)) != 0;
}
static BOOL SoulLink_RecordFromPartyMon(
    Pokemon *m, u8 slot, const SoulLinkMonRecord *ex, BOOL narc, SoulLinkMonRecord *out
) {
    (void)m; (void)slot; (void)ex; (void)narc; (void)out;
    gPartyScanRanPastGuard++;
    return FALSE;
}
static void SoulLink_EmitLocalEvent(u8 t, const SoulLinkMonRecord *m) { (void)t; (void)m; }
"""
        )
        for name in (
            "AllocTxSeq",
            "FindMonIndex",
            "UpsertMon",
            "ResetReceiveHistory",
            "ResetPartnerSessionState",
            "ReplayOutbox",
            "SendHandshake",
            "SendPartyUpdate",
            "BeginFullSync",
            "StepSnapshotTransfer",
            "SendHeartbeat",
            "ScanLocalParty",
        ):
            code += _extract_static_fn(source, name)
        code += _extract_public_fn(source, "void SoulLink_FrameUpdate(SaveData *saveData) {")

        code += r"""
int main(void) {
    SaveData saveData = {0};
    sSoulLinkState.initialized = TRUE;
    sSoulLinkState.saveLoaded = TRUE;
    sSoulLinkState.save.localTrainerId = 0x10203040u;
    sSoulLinkState.save.localPartyCount = 2u;
    sSoulLinkState.save.localParty[0].species = 155u;
    sSoulLinkState.save.localParty[1].species = 16u;
    /* Simulate post-catch fade before battle copyback finishes: partyCount in RAM is still 1 */
    sSoulLinkState.pendingBattleCatchCount = 2u;
    gStubPartyCount = 1;

    strcpy(sSoulLinkState.save.roomCode, "room-A");
    sSoulLinkState.relayConnected = 1u;
    sSoulLinkState.partnerOnline = 1u;
    sSoulLinkState.lastBridgeFlags = SL_BRIDGE_FLAG_RELAY_CONNECTED | SL_BRIDGE_FLAG_PARTNER_ONLINE;

    /* Room switches to room-B while bridgeFlags stay identical and TX ring is FULL */
    gPollBridgeFlags = SL_BRIDGE_FLAG_RELAY_CONNECTED | SL_BRIDGE_FLAG_PARTNER_ONLINE;
    strcpy(gPollBridgeRoom, "room-B");
    gTxAllowSend = 0;

    /* Frame 1: room changes to room-B, ResetPartnerSessionState runs, SendHandshake fails (TX full) */
    SoulLink_FrameUpdate(&saveData);
    assert(strcmp(sSoulLinkState.save.roomCode, "room-B") == 0);
    assert(gFlushRxCount == 1);
    assert(gHandshakeSentCount == 0);
    assert(sSoulLinkState.handshakePending == TRUE);
    /* C2 check: pendingBattleCatchCount MUST survive room switch! */
    assert(sSoulLinkState.pendingBattleCatchCount == 2u);

    /* Advance 20 frames while TX is still full and battle copyback hasn't completed */
    for (int f = 0; f < 20; ++f) {
        SoulLink_FrameUpdate(&saveData);
    }
    /* Pre-copyback party scan must NOT overwrite newly caught slot 2! */
    assert(sSoulLinkState.save.localPartyCount == 2u);
    assert(sSoulLinkState.save.localParty[1].species == 16u);
    assert(sSoulLinkState.pendingBattleCatchCount == 2u);
    assert(sSoulLinkState.handshakePending == TRUE);
    assert(gHandshakeSentCount == 0);
    assert(gNonHandshakeSentCount == 0);

    /* Now TX space frees up with bridgeFlags & roomCode UNCHANGED */
    gTxAllowSend = 1;
    SoulLink_FrameUpdate(&saveData);
    assert(sSoulLinkState.handshakePending == FALSE);
    assert(gHandshakeSentCount == 1);
    assert(strcmp(gLastHandshakeRoom, "room-B") == 0);

    /* Subsequent frame does not spam extra handshakes */
    SoulLink_FrameUpdate(&saveData);
    assert(gHandshakeSentCount == 1);

    /* Once battle copyback completes (partyCount reaches 2), pendingBattleCatchCount clears */
    gStubPartyCount = 2;
    sSoulLinkState.lastScanTick = 0u;
    sSoulLinkState.frameTick = SOULLINK_SCAN_INTERVAL_FRAMES;
    SoulLink_ScanLocalParty(&saveData);
    assert(sSoulLinkState.pendingBattleCatchCount == 0u);
    assert(gPartyScanRanPastGuard == 2);
    return 0;
}
"""
        _compile_and_run(code, "m1_c2")

    def test_transport_gates_rx_and_poll_until_bridge_ack_gen(self) -> None:
        """C4: SoulLinkTransport_RecvPacket/Poll/FlushRx block stale RX & bridge fields until bridgeAckGen == sessionGen."""
        sl_hdr = (ROOT / "include/soullink.h").read_text()
        tr_hdr = (ROOT / "include/soullink_transport.h").read_text()
        tr_src = (ROOT / "src/soullink_transport_mailbox.c").read_text()

        sl_types = sl_hdr[sl_hdr.index("#define SOULLINK_EXTRA") : sl_hdr.index("void SoulLinkSave_Init")]
        tr_types = tr_hdr[tr_hdr.index("#define SOULLINK_MAILBOX_MAGIC_0") : tr_hdr.index("#endif")]
        # Strip #include lines from soullink_transport_mailbox.c
        tr_body = "\n".join(
            line for line in tr_src.splitlines() if not line.startswith("#include")
        )

        code = (
            r"""
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int BOOL;
enum { FALSE = 0, TRUE = 1, PLAYER_NAME_LENGTH = 7, PARTY_SIZE = 6, SPECIES_NONE = 0 };
#define MI_CpuClear8(dst,n) memset(dst,0,n)
#define MI_CpuCopy8(src,dst,n) memcpy(dst,src,n)
static void DC_InvalidateRange(void *p, u32 n) { (void)p; (void)n; }
static void DC_FlushRange(void *p, u32 n) { (void)p; (void)n; }
static u32 OS_GetTick(void) { return 0x1234u; }
"""
            + sl_types
            + "\n"
            + tr_types
            + "\n"
            + tr_body
            + r"""
int main(void) {
    SoulLinkPacketHeader pktHdr = {0};
    SoulLinkPacketHeader outHdr = {0};
    u8 payloadOut[64] = {0};
    u32 bridgeFlags = 0xFFFFFFFFu;
    char roomCode[SOULLINK_ROOM_CODE_LEN];
    u32 gen1;

    SoulLinkTransport_Init();
    gen1 = gSoulLinkMailbox.sessionGen;
    assert(gen1 != 0u);

    /* Simulate active old session where bridge acked gen1 and wrote RX bytes + bridgeFlags + roomCode */
    gSoulLinkMailbox.bridgeAckGen = gen1;
    gSoulLinkMailbox.bridgeFlags = SL_BRIDGE_FLAG_RELAY_CONNECTED | SL_BRIDGE_FLAG_PARTNER_ONLINE;
    strcpy(gSoulLinkMailbox.roomCode, "old-room");

    pktHdr.magic = SOULLINK_PKT_MAGIC;
    pktHdr.type = SL_PKT_HEARTBEAT;
    pktHdr.flags = 0u;
    pktHdr.seq = 7u;
    pktHdr.payloadLen = 4u;
    memcpy(gSoulLinkMailbox.rxBuf, &pktHdr, sizeof(pktHdr));
    memset(gSoulLinkMailbox.rxBuf + sizeof(pktHdr), 0x5Au, 4u);
    gSoulLinkMailbox.rxWriteIdx = sizeof(pktHdr) + 4u;
    gSoulLinkMailbox.rxReadIdx = 0u;

    /* New Game bumps sessionGen while bridge is stopped/delayed (bridgeAckGen still == gen1) */
    SoulLinkTransport_BumpSessionGen();
    assert(gSoulLinkMailbox.sessionGen != gen1);
    assert(gSoulLinkMailbox.bridgeAckGen == gen1);
    assert(gSoulLinkMailbox.rxWriteIdx == sizeof(pktHdr) + 4u); /* stale old-session rxWriteIdx! */
    assert(gSoulLinkMailbox.rxReadIdx == 0u);

    /* RecvPacket MUST refuse to read stale old-session RX bytes before bridgeAckGen catches up */
    assert(SoulLinkTransport_RecvPacket(&outHdr, payloadOut, sizeof(payloadOut)) == FALSE);
    assert(gSoulLinkMailbox.rxReadIdx == 0u);

    /* FlushRx must also keep rxReadIdx at 0 while bridgeAckGen != sessionGen */
    SoulLinkTransport_FlushRx();
    assert(gSoulLinkMailbox.rxReadIdx == 0u);

    /* Poll and GetBridgeFlags MUST mask stale bridgeFlags and roomCode until bridgeAckGen catches up */
    memset(roomCode, 'X', sizeof(roomCode));
    SoulLinkTransport_Poll(0u, 0u, 0u, 0u, 0u, 0u, 0u, NULL, &bridgeFlags, roomCode);
    assert(bridgeFlags == 0u);
    assert(roomCode[0] == '\0');
    assert(SoulLinkTransport_GetBridgeFlags() == 0u);

    /* Now bridge catches up: resets rxWriteIdx=0, updates roomCode/bridgeFlags, writes bridgeAckGen=sessionGen */
    gSoulLinkMailbox.rxWriteIdx = 0u;
    gSoulLinkMailbox.bridgeFlags = SL_BRIDGE_FLAG_RELAY_CONNECTED;
    strcpy(gSoulLinkMailbox.roomCode, "new-room");
    gSoulLinkMailbox.bridgeAckGen = gSoulLinkMailbox.sessionGen;

    SoulLinkTransport_Poll(0u, 0u, 0u, 0u, 0u, 0u, 0u, NULL, &bridgeFlags, roomCode);
    assert(bridgeFlags == SL_BRIDGE_FLAG_RELAY_CONNECTED);
    assert(strcmp(roomCode, "new-room") == 0);
    assert(SoulLinkTransport_RecvPacket(&outHdr, payloadOut, sizeof(payloadOut)) == FALSE);

    /* Fresh packet written after bridgeAckGen == sessionGen IS delivered */
    pktHdr.seq = 99u;
    memcpy(gSoulLinkMailbox.rxBuf, &pktHdr, sizeof(pktHdr));
    memset(gSoulLinkMailbox.rxBuf + sizeof(pktHdr), 0xA5u, 4u);
    gSoulLinkMailbox.rxWriteIdx = sizeof(pktHdr) + 4u;
    assert(SoulLinkTransport_RecvPacket(&outHdr, payloadOut, sizeof(payloadOut)) == TRUE);
    assert(outHdr.seq == 99u);
    assert(payloadOut[0] == 0xA5u);
    return 0;
}
"""
        )
        _compile_and_run(code, "transport_gate")

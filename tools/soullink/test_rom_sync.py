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
                "-iquote",
                str(ROOT / "include"),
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
#include "constants/map_sections.h"
#include "constants/battle.h"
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
            "NextRand",
            "IsMonLinkEligible",
            "FindPairByLocal",
            "FindPairByPartner",
            "FindPairByLinkId",
            "IsLinkLeader",
            "GetEffectiveRuleFlags",
            "IsLinkedEncountersEnabled",
            "IsDeleteExtraRouteCatchesEnabled",
            "IsLinkedPartyEnabled",
            "IsTrackableEncounterMapSec",
            "GetEncounterState",
            "SetEncounterState",
            "AllocLinkId",
            "MarkLocalMonPendingDeath",
            "OnPartnerMonDied",
            "OnLocalMonDied",
            "BeginLinkSync",
            "StepLinkSyncTransfer",
            "SortPoolByCatchSeq",
            "EvaluateLinks",
            "HandleLinkSync",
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
#include "constants/map_sections.h"
#include "constants/battle.h"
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
            "NextRand",
            "IsMonLinkEligible",
            "FindPairByLocal",
            "FindPairByPartner",
            "FindPairByLinkId",
            "IsLinkLeader",
            "GetEffectiveRuleFlags",
            "IsLinkedEncountersEnabled",
            "IsDeleteExtraRouteCatchesEnabled",
            "IsLinkedPartyEnabled",
            "IsTrackableEncounterMapSec",
            "GetEncounterState",
            "SetEncounterState",
            "AllocLinkId",
            "MarkLocalMonPendingDeath",
            "OnPartnerMonDied",
            "OnLocalMonDied",
            "BeginLinkSync",
            "StepLinkSyncTransfer",
            "SortPoolByCatchSeq",
            "EvaluateLinks",
            "HandleLinkSync",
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

    /* Partner restored an older save (rev=10, nextEventSeq=11) while receiver had dead mon at rev=20, seq=20 */
    sSoulLinkState.save.partnerRevision = 20u;
    sSoulLinkState.save.partnerLastRecvSeq = 20u;
    sSoulLinkState.committedSnapshotRev = 20u;
    sSoulLinkState.save.partnerMons[0].flags |= SL_MON_FLAG_IS_DEAD;
    sSoulLinkState.save.partnerMons[0].location = SL_LOC_FAINTED_DEAD;
    sSoulLinkState.save.partnerMons[0].lastUpdateTick = 20u;

    hs.protoVersion = SOULLINK_PROTO_VERSION;
    hs.trainerId = 0x11223344u;
    hs.localRevision = 10u;
    hs.localNextEventSeq = 11u;
    SoulLink_HandleHandshake((const u8 *)&hs, sizeof(hs));
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_PARTNER_REWIND_PENDING) != 0u);
    /* Must NOT lower persisted partnerRevision or partnerLastRecvSeq before snapshot commits */
    assert(sSoulLinkState.save.partnerRevision == 20u);
    assert(sSoulLinkState.save.partnerLastRecvSeq == 20u);

    /* Simulate saving to flash and cold-restarting (losing all runtime-only state) */
    savedFlash = sSoulLinkState.save;
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    sSoulLinkState.save = savedFlash;
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_PARTNER_REWIND_PENDING) != 0u);

    /* While receiver was offline, sender progressed back to the EXACT SAME rev=20, seq=20
     * on the new timeline with starter ALIVE and without futureMon! */
    hs.localRevision = 20u;
    hs.localNextEventSeq = 21u;
    SoulLink_HandleHandshake((const u8 *)&hs, sizeof(hs));
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_PARTNER_REWIND_PENDING) != 0u);

    starter.flags = 0u;
    starter.location = SL_LOC_PARTY;
    snapHdr.revision = 20u;
    snapHdr.totalMons = 1u;
    snapHdr.startIndex = 0u;
    snapHdr.count = 1u;
    snapHdr.flags = SL_SNAPSHOT_FLAG_LAST_CHUNK;
    snapHdr.nextEventSeq = 21u;
    memcpy(snapBuf, &snapHdr, sizeof(snapHdr));
    memcpy(snapBuf + sizeof(snapHdr), &starter, sizeof(starter));
    SoulLink_HandleFullSnapshot(snapBuf, sizeof(snapBuf));

    /* Persisted rewind made replacement snapshot authoritative: abandoned futureMon & old death are gone */
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_PARTNER_REWIND_PENDING) == 0u);
    assert(sSoulLinkState.save.partnerMonCount == 1u);
    assert(sSoulLinkState.save.partnerMons[0].personality == 0xAAA1u);
    assert((sSoulLinkState.save.partnerMons[0].flags & SL_MON_FLAG_IS_DEAD) == 0u);
    assert(sSoulLinkState.save.partnerRevision == 20u);
    assert(sSoulLinkState.committedSnapshotRev == 20u);
    assert(sSoulLinkState.save.partnerLastRecvSeq == 20u);
    assert(lastAck == 20u);

    /* Same-history reconnect (no rewind pending) STILL preserves sticky death at equal revision */
    sSoulLinkState.save.partnerMons[0].flags |= SL_MON_FLAG_IS_DEAD;
    sSoulLinkState.save.partnerMons[0].lastUpdateTick = 20u;
    SoulLink_HandleHandshake((const u8 *)&hs, sizeof(hs));
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_PARTNER_REWIND_PENDING) == 0u);
    SoulLink_HandleFullSnapshot(snapBuf, sizeof(snapBuf));
    assert((sSoulLinkState.save.partnerMons[0].flags & SL_MON_FLAG_IS_DEAD) != 0u);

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
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_PARTNER_REWIND_PENDING) == 0u);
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
#include "constants/map_sections.h"
#include "constants/battle.h"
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
#define SL_ROM_FLAG_SAVE_FLUSH_FAILED (1u << 2)
#define SL_BRIDGE_FLAG_RELAY_CONNECTED (1u << 0)
#define SL_BRIDGE_FLAG_PARTNER_ONLINE  (1u << 1)
#define SL_BRIDGE_FLAG_RULE_LINKED_ENCOUNTERS 0x0100u
#define SL_BRIDGE_FLAG_RULE_DELETE_EXTRA      0x0200u
#define SL_BRIDGE_FLAG_RULE_LINKED_PARTY      0x0400u
#define SL_BRIDGE_FLAG_RAND_CONFIG_PRESENT    0x00010000u
#define SL_BRIDGE_FLAG_RAND_SIMILAR_STRENGTH  0x00020000u
#define SL_BRIDGE_FLAG_RAND_BAN_LEGENDARIES   0x00040000u
#define SL_BRIDGE_FLAG_RAND_MIN_CATCH_RATE    0x00080000u
#define SL_BRIDGE_FLAG_RAND_BAN_EARLY_HAZARDS 0x00100000u
#define SL_BRIDGE_FLAG_RAND_SYNC_SEED         0x00200000u
#define SL_BRIDGE_FLAG_RAND_ITEMS             0x00400000u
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
static void SoulLink_RefreshLocalPartySnapshot(SaveData *s) { (void)s; }
static void SoulLink_ProcessPendingActions(SaveData *s) { (void)s; }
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
            "NextRand",
            "IsMonLinkEligible",
            "FindPairByLocal",
            "FindPairByPartner",
            "FindPairByLinkId",
            "RuleFlagsFromBridge",
            "RandomizerFlagsFromBridge",
            "IsLinkLeader",
            "GetEffectiveRuleFlags",
            "IsLinkedEncountersEnabled",
            "IsDeleteExtraRouteCatchesEnabled",
            "IsLinkedPartyEnabled",
            "IsTrackableEncounterMapSec",
            "GetEncounterState",
            "SetEncounterState",
            "SendEncounterSync",
            "SendPartySync",
            "SendRandomizerSync",
            "AllocLinkId",
            "MarkLocalMonPendingDeath",
            "OnPartnerMonDied",
            "OnLocalMonDied",
            "BeginLinkSync",
            "StepLinkSyncTransfer",
            "SortPoolByCatchSeq",
            "EvaluateLinks",
            "ScanLocalParty",
        ):
            code += _extract_static_fn(source, name)
        code += _extract_static_fn(source, "GetRomFlags")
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
    /* Verify bridge-flag partner disconnect clears partnerSnapshotCommitted even before RELAY_STATUS */
    sSoulLinkState.partnerOnline = 1u;
    sSoulLinkState.lastBridgeFlags = SL_BRIDGE_FLAG_RELAY_CONNECTED | SL_BRIDGE_FLAG_PARTNER_ONLINE;
    sSoulLinkState.partnerSnapshotCommitted = TRUE;
    gPollBridgeFlags = SL_BRIDGE_FLAG_RELAY_CONNECTED;
    SoulLink_FrameUpdate(&saveData);
    assert(sSoulLinkState.partnerOnline == 0u);
    assert(sSoulLinkState.partnerSnapshotCommitted == FALSE);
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

    /* Major #1: bridge catches up MID-FRAME (after Poll saw unacked gen, before next Poll applies room) */
    gSoulLinkMailbox.rxWriteIdx = 0u;
    gSoulLinkMailbox.bridgeFlags = SL_BRIDGE_FLAG_RELAY_CONNECTED;
    strcpy(gSoulLinkMailbox.roomCode, "new-room");
    gSoulLinkMailbox.bridgeAckGen = gSoulLinkMailbox.sessionGen;
    pktHdr.seq = 88u;
    memcpy(gSoulLinkMailbox.rxBuf, &pktHdr, sizeof(pktHdr));
    memset(gSoulLinkMailbox.rxBuf + sizeof(pktHdr), 0xB4u, 4u);
    gSoulLinkMailbox.rxWriteIdx = sizeof(pktHdr) + 4u;

    /* RecvPacket MUST remain closed for the rest of this frame until the next Poll observes the ACK & room! */
    assert(SoulLinkTransport_RecvPacket(&outHdr, payloadOut, sizeof(payloadOut)) == FALSE);
    assert(gSoulLinkMailbox.rxReadIdx == 0u);

    /* Next frame: Poll observes bridgeAckGen == sessionGen and delivers "new-room" + bridgeFlags */
    SoulLinkTransport_Poll(0u, 0u, 0u, 0u, 0u, 0u, 0u, NULL, &bridgeFlags, roomCode);
    assert(bridgeFlags == SL_BRIDGE_FLAG_RELAY_CONNECTED);
    assert(strcmp(roomCode, "new-room") == 0);

    /* Now RX opens and delivers the queued packet after the frame has applied "new-room"! */
    assert(SoulLinkTransport_RecvPacket(&outHdr, payloadOut, sizeof(payloadOut)) == TRUE);
    assert(outHdr.seq == 88u);
    assert(payloadOut[0] == 0xB4u);
    assert(SoulLinkTransport_RecvPacket(&outHdr, payloadOut, sizeof(payloadOut)) == FALSE);

    /* Issue #19: SendPacket MUST ignore stale txReadIdx while bridgeAckGen != sessionGen */
    SoulLinkTransport_BumpSessionGen();
    assert(gSoulLinkMailbox.bridgeAckGen != gSoulLinkMailbox.sessionGen);
    assert(gSoulLinkMailbox.txWriteIdx == 0u);
    /* Simulate bridge racing a stale txReadIdx=16 into the freshly reset mailbox */
    gSoulLinkMailbox.txReadIdx = 16u;
    /* Without the bridgeAckGen guard, used=(0-16)&4095=4080 => freeSpace=15 < 24 => SendPacket would fail! */
    {
        u8 txPayload[16];
        memset(txPayload, 0x3Cu, sizeof(txPayload));
        assert(SoulLinkTransport_SendPacket(SL_PKT_HEARTBEAT, 0u, 99u, txPayload, sizeof(txPayload)) == TRUE);
        assert(gSoulLinkMailbox.txWriteIdx == sizeof(SoulLinkPacketHeader) + sizeof(txPayload));
    }
    /* Once bridge resets txReadIdx=0 and publishes bridgeAckGen=sessionGen, SendPacket honors txReadIdx again */
    gSoulLinkMailbox.txReadIdx = gSoulLinkMailbox.txWriteIdx;
    gSoulLinkMailbox.bridgeAckGen = gSoulLinkMailbox.sessionGen;
    {
        u8 txPayload[16];
        memset(txPayload, 0x7Au, sizeof(txPayload));
        assert(SoulLinkTransport_SendPacket(SL_PKT_HEARTBEAT, 0u, 100u, txPayload, sizeof(txPayload)) == TRUE);
        assert(gSoulLinkMailbox.txWriteIdx == 2u * (sizeof(SoulLinkPacketHeader) + sizeof(txPayload)));
    }
    return 0;
}
"""
        )
        _compile_and_run(code, "transport_gate")

    def test_full_roster_catch_during_snapshot_converges(self) -> None:
        """Major #2: eviction/catch during a full snapshot restarts transfer so both rosters converge identically."""
        source, types, runtime = self._soullink_base_harness()
        code = (
            r"""
#include <assert.h>
#include <string.h>
#include <stdint.h>
#include "constants/map_sections.h"
#include "constants/battle.h"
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
static u16 lastTxLen;
static u8 lastTxType;
static void SoulLink_SendAck(u16 seq) { lastAck = seq; }
static BOOL SoulLinkTransport_SendPacket(u8 type, u8 flags, u16 seq, const void *payload, u16 len) {
    (void)flags; (void)seq; (void)payload;
    lastTxType = type;
    lastTxLen = len;
    return TRUE;
}
"""
        )
        for name in (
            "AllocTxSeq",
            "AllocEventSeq",
            "PrevEventSeq",
            "FindMonIndex",
            "UpsertMon",
            "OutboxPush",
            "OutboxAckUpTo",
            "EmitLocalEvent",
            "BeginFullSync",
            "StepSnapshotTransfer",
            "UpdatePartnerPartyFromEvent",
            "NextRand",
            "IsMonLinkEligible",
            "FindPairByLocal",
            "FindPairByPartner",
            "FindPairByLinkId",
            "IsLinkLeader",
            "GetEffectiveRuleFlags",
            "IsLinkedEncountersEnabled",
            "IsDeleteExtraRouteCatchesEnabled",
            "IsLinkedPartyEnabled",
            "IsTrackableEncounterMapSec",
            "GetEncounterState",
            "SetEncounterState",
            "AllocLinkId",
            "MarkLocalMonPendingDeath",
            "OnPartnerMonDied",
            "OnLocalMonDied",
            "BeginLinkSync",
            "StepLinkSyncTransfer",
            "SortPoolByCatchSeq",
            "EvaluateLinks",
            "HandleLinkSync",
            "HandleFullSnapshot",
            "HandleMonEvent",
        ):
            code += _extract_static_fn(source, name)

        code += r"""
int main(void) {
    /* Fill localMons to full 128 capacity: C at idx 0 (tick=100), older A at idx 1 (tick=1), rest ticks 200+ */
    sSoulLinkState.save.localNextEventSeq = 50u;
    sSoulLinkState.save.localRevision = 50u;
    sSoulLinkState.partnerOnline = TRUE;
    for (u16 i = 0u; i < SOULLINK_MAX_TRACKED_MONS; i++) {
        SoulLinkMonRecord r = {0};
        r.personality = 0x1000u + i;
        r.otId = 0x42u;
        r.species = (u16)(1u + (i % 150u));
        r.location = SL_LOC_PC_BOX;
        r.lastUpdateTick = (i == 0u) ? 100u : ((i == 1u) ? 1u : (200u + i));
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &r);
    }
    assert(sSoulLinkState.save.localMonCount == SOULLINK_MAX_TRACKED_MONS);

    /* Start full sync and stream chunk 0 (contains both C=0x1000 and A=0x1001) */
    SoulLink_BeginFullSync(NULL);
    SoulLink_StepSnapshotTransfer();
    assert(lastTxType == SL_PKT_FULL_SNAPSHOT);
    SoulLink_HandleFullSnapshot(sSoulLinkState.txScratch, lastTxLen);
    assert(sSoulLinkState.snapshotStageActive == TRUE);
    assert(sSoulLinkState.snapshotNextIdx == SOULLINK_SNAPSHOT_CHUNK_MAX);

    /* Mid-snapshot catch of B=0x9999 evicts oldest A=0x1001 and queues event 50 */
    {
        SoulLinkMonRecord monB = {0};
        monB.personality = 0x9999u;
        monB.otId = 0x42u;
        monB.species = 25u;
        monB.location = SL_LOC_PC_BOX;
        monB.lastUpdateTick = 500u;
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &monB);
        assert(sSoulLinkState.snapshotRestartNeeded == TRUE);
        SoulLink_EmitLocalEvent(SL_EV_CAUGHT, &monB);
    }

    /* Next StepSnapshotTransfer MUST restart from startIndex=0 with updated roster, rev=51, nextSeq=51 */
    SoulLink_StepSnapshotTransfer();
    assert(sSoulLinkState.snapshotRestartNeeded == FALSE);
    assert(sSoulLinkState.snapshotNextIdx == SOULLINK_SNAPSHOT_CHUNK_MAX);
    assert(sSoulLinkState.snapshotTxRevision == 51u);
    assert(sSoulLinkState.snapshotTxNextSeq == 51u);
    SoulLink_HandleFullSnapshot(sSoulLinkState.txScratch, lastTxLen);

    /* Finish streaming all remaining chunks of the restarted snapshot */
    while (sSoulLinkState.snapshotInProgress) {
        SoulLink_StepSnapshotTransfer();
        SoulLink_HandleFullSnapshot(sSoulLinkState.txScratch, lastTxLen);
    }

    /* Receiver MUST converge to the exact same 128 identities: C and B present, evicted A absent! */
    assert(sSoulLinkState.save.partnerMonCount == SOULLINK_MAX_TRACKED_MONS);
    assert(SoulLink_FindMonIndex(sSoulLinkState.save.partnerMons, sSoulLinkState.save.partnerMonCount, 0x1000u, 0x42u) >= 0);
    assert(SoulLink_FindMonIndex(sSoulLinkState.save.partnerMons, sSoulLinkState.save.partnerMonCount, 0x9999u, 0x42u) >= 0);
    assert(SoulLink_FindMonIndex(sSoulLinkState.save.partnerMons, sSoulLinkState.save.partnerMonCount, 0x1001u, 0x42u) < 0);
    assert(lastAck == 50u);
    SoulLink_OutboxAckUpTo(lastAck);
    assert(sSoulLinkState.save.outboxCount == 0u);

    /* A catch older than the snapshot must be ACKed without re-adding evicted A to the full roster */
    {
        SoulLinkPayloadMonEvent ev = {0};
        SoulLinkSaveData before;
        ev.eventSeq = 51u;
        ev.eventType = SL_EV_CAUGHT;
        ev.revision = 50u;
        ev.mon.personality = 0x1001u;
        ev.mon.otId = 0x42u;
        ev.mon.species = 2u;
        ev.mon.location = SL_LOC_PC_BOX;
        ev.mon.metLocation = MAPSEC_ROUTE_29;
        ev.mon.flags = SL_MON_FLAG_WILD_ENCOUNTER;
        before = sSoulLinkState.save;
        before.partnerLastRecvSeq = 51u;
        SoulLink_HandleMonEvent((const u8 *)&ev, sizeof(ev));
        assert(lastAck == 51u);
        assert(memcmp(&before, &sSoulLinkState.save, sizeof(before)) == 0);
    }

    /* Eviction outside an active snapshot must set fullSyncNeeded so FrameUpdate triggers BeginFullSync */
    {
        SoulLinkMonRecord monD = {0};
        monD.personality = 0x8888u;
        monD.otId = 0x42u;
        monD.species = 133u;
        monD.location = SL_LOC_PC_BOX;
        monD.lastUpdateTick = 600u;
        assert(sSoulLinkState.snapshotInProgress == FALSE);
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &monD);
        assert(sSoulLinkState.fullSyncNeeded == TRUE);
    }
    return 0;
}
"""
        _compile_and_run(code, "full_roster_converge")

    def _flash_save_harness(self) -> str:
        source, types, runtime = self._soullink_base_harness()
        code = (
            r"""
#include <assert.h>
#include <string.h>
#include <stdint.h>
#include "constants/map_sections.h"
#include "constants/battle.h"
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
    SPECIES_NONE = 0,
    LOAD_STATUS_NOT_EXIST = 0,
    LOAD_STATUS_IS_GOOD = 1,
    LOAD_STATUS_TOTAL_FAIL = 3,
    WRITE_STATUS_SUCCESS = 2,
    WRITE_STATUS_NEXT = 1,
    WRITE_STATUS_TOTAL_FAIL = 3
};
#define MI_CpuClear8(dst,n) memset(dst,0,n)
#define MI_CpuCopy8(src,dst,n) memcpy(dst,src,n)
#define SL_ROM_FLAG_SAVE_LOADED       0x01u
#define SL_ROM_FLAG_TRACKING_ACTIVE   0x02u
#define SL_ROM_FLAG_SAVE_FLUSH_FAILED 0x04u

typedef struct { int waitingAsync; } AsyncWriteMan;
typedef struct {
    int isNewGame;
    AsyncWriteMan asyncWriteMan;
} SaveData;
typedef struct { u32 tid; } PlayerProfile;
struct SaveArrayFooter { u32 magic; u32 saveno; u32 size; u16 idx; u16 crc; };
#define SOULLINK_FLASH_BUF_SIZE    (sizeof(SoulLinkSaveData) + sizeof(struct SaveArrayFooter))
#define SOULLINK_FLASH_V1_BUF_SIZE (SOULLINK_SAVE_V1_SIZE + sizeof(struct SaveArrayFooter))
"""
            + types
            + runtime
            + r"""
} SoulLinkRuntimeState;
static SoulLinkRuntimeState sSoulLinkState;
static u8 sSoulLinkFlashBuf[SOULLINK_FLASH_BUF_SIZE];
static u8 sSoulLinkFlashScratch[SOULLINK_FLASH_BUF_SIZE];

static PlayerProfile gProfile = { 0x12345678u };
static SoulLinkSaveData gFlashCheckpoint;
static int gMockReadMode = 0; /* 0=TOTAL_FAIL, 1=IS_GOOD, 2=NOT_EXIST */
static int gReadCalls = 0;
static int gWriteCalls = 0;
static int gMockWriteStatus = WRITE_STATUS_SUCCESS;
static SoulLinkSaveData gLastWritten;

static PlayerProfile *Save_PlayerData_GetProfile(SaveData *s) { (void)s; return &gProfile; }
static u32 PlayerProfile_GetTrainerID(PlayerProfile *p) { return p->tid; }
static BOOL Save_FlashChipIsDetected(SaveData *s) { (void)s; return TRUE; }
static BOOL Save_FileExists(SaveData *s) { (void)s; return TRUE; }
static void SoulLink_FlushRamStateIfDirty(void) { sSoulLinkState.ramStateDirty = FALSE; }
static void SoulLink_HydrateLocalBaseline(SaveData *s) {
    (void)s;
    sSoulLinkState.save.localTrainerId = gProfile.tid;
}
static void SoulLink_BeginFullSync(SaveData *s) { (void)s; }
static BOOL SoulLink_SendHandshake(SaveData *s) { (void)s; return TRUE; }

static BOOL ReadExtraSaveChunkNonFatal(
    SaveData *s, int idx, void *outBuf, void *tmpBuf, u32 bufSize, int *ret_p
) {
    (void)s; (void)idx; (void)tmpBuf; (void)bufSize;
    gReadCalls++;
    if (gMockReadMode == 1) {
        memcpy(outBuf, &gFlashCheckpoint, sizeof(gFlashCheckpoint));
        *ret_p = LOAD_STATUS_IS_GOOD;
        return TRUE;
    }
    if (gMockReadMode == 2) {
        *ret_p = LOAD_STATUS_NOT_EXIST;
        return FALSE;
    }
    *ret_p = LOAD_STATUS_TOTAL_FAIL;
    return FALSE;
}

static int WriteExtraSaveChunkNonFatal(
    SaveData *s, int idx, void *inBuf, void *tmpBuf, u32 bufSize
) {
    (void)s; (void)idx; (void)tmpBuf; (void)bufSize;
    gWriteCalls++;
    if (gMockWriteStatus != WRITE_STATUS_TOTAL_FAIL) {
        memcpy(&gLastWritten, inBuf, sizeof(gLastWritten));
    }
    return gMockWriteStatus;
}
"""
        )
        code += _extract_public_fn(source, "void SoulLinkSave_Init(SoulLinkSaveData *data) {")
        for name in ("CopyValidatedSave", "ReadFlashSave"):
            code += _extract_static_fn(source, name)
        code += _extract_public_fn(source, "void SoulLink_OnSaveLoaded(SaveData *saveData) {")
        code += _extract_public_fn(source, "BOOL SoulLink_FlushSave(SaveData *saveData) {")
        code += _extract_public_fn(source, "void SoulLink_OnSaveWritten(SaveData *saveData) {")
        code += _extract_static_fn(source, "GetRomFlags")
        code += "static void SoulLinkTransport_Init(void) {}\n"
        code += _extract_public_fn(source, "void SoulLink_Init(SaveData *saveData) {")
        return code

    def test_transient_flash_read_fail_preserves_unread_checkpoint(self) -> None:
        """Major #4: LOAD_STATUS_TOTAL_FAIL keeps load pending, blocks baseline overwrite, and recovers when reads succeed."""
        code = self._flash_save_harness()
        code += r"""
int main(void) {
    SaveData saveData = {0};

    /* Prepare an intact Flash checkpoint with partner data and a pending outbox entry */
    SoulLinkSave_Init(&gFlashCheckpoint);
    gFlashCheckpoint.localTrainerId = 0x12345678u;
    gFlashCheckpoint.partnerTrainerId = 0xAABBCCDDu;
    gFlashCheckpoint.partnerMonCount = 5u;
    gFlashCheckpoint.outboxCount = 2u;
    strcpy(gFlashCheckpoint.roomCode, "johto-ok");

    /* 1) Boot encounters transient LOAD_STATUS_TOTAL_FAIL */
    sSoulLinkState.initialized = TRUE;
    gMockReadMode = 0;
    SoulLink_OnSaveLoaded(&saveData);
    assert(sSoulLinkState.saveLoaded == TRUE);
    assert(sSoulLinkState.flashLoadPending == TRUE);
    assert(sSoulLinkState.saveDirty == FALSE);
    assert(gReadCalls == 1);

    /* 2) Normal SAVE while reads are STILL failing MUST NOT overwrite Flash with baseline! */
    SoulLink_OnSaveWritten(&saveData);
    assert(gReadCalls == 2);
    assert(gWriteCalls == 0);
    assert(sSoulLinkState.flashLoadPending == TRUE);

    /* 3) Reads recover by Continue -> same-trainer path MUST retry Flash load & restore checkpoint! */
    gMockReadMode = 1;
    SoulLink_OnSaveLoaded(&saveData);
    assert(gReadCalls >= 3);
    assert(sSoulLinkState.flashLoadPending == FALSE);
    assert(sSoulLinkState.save.partnerTrainerId == 0xAABBCCDDu);
    assert(sSoulLinkState.save.partnerMonCount == 5u);
    assert(sSoulLinkState.save.outboxCount == 2u);
    assert(strcmp(sSoulLinkState.save.roomCode, "johto-ok") == 0);

    /* 4) Recovery directly at SAVE (when boot+Continue failed, then SAVE succeeds reading Flash) */
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    sSoulLinkState.initialized = TRUE;
    gMockReadMode = 0;
    SoulLink_OnSaveLoaded(&saveData);
    assert(sSoulLinkState.flashLoadPending == TRUE);
    gMockReadMode = 1;
    SoulLink_OnSaveWritten(&saveData);
    assert(sSoulLinkState.flashLoadPending == FALSE);
    assert(gWriteCalls == 1);
    assert(gLastWritten.partnerTrainerId == 0xAABBCCDDu);
    assert(gLastWritten.partnerMonCount == 5u);
    assert(gLastWritten.outboxCount == 2u);

    /* 5) Confirmed absent chunk (LOAD_STATUS_NOT_EXIST) initializes baseline and writes cleanly */
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    sSoulLinkState.initialized = TRUE;
    gWriteCalls = 0;
    gMockReadMode = 2;
    SoulLink_OnSaveLoaded(&saveData);
    assert(sSoulLinkState.flashLoadPending == FALSE);
    assert(sSoulLinkState.saveDirty == TRUE);
    SoulLink_OnSaveWritten(&saveData);
    assert(gWriteCalls == 1);
    return 0;
}
"""
        _compile_and_run(code, "flash_recovery")

    def test_chunk6_write_failure_is_reported_and_retried(self) -> None:
        """Issue #9: a chunk #6 write that reaches no mirror is exposed via romFlags, stays dirty and clears on retry."""
        code = self._flash_save_harness()
        code += r"""
int main(void) {
    SaveData saveData = {0};
    const u32 okFlags = SL_ROM_FLAG_SAVE_LOADED | SL_ROM_FLAG_TRACKING_ACTIVE;

    /* Fresh save: chunk absent, baseline dirty, no failure reported yet */
    sSoulLinkState.initialized = TRUE;
    gMockReadMode = 2;
    SoulLink_OnSaveLoaded(&saveData);
    assert(sSoulLinkState.saveDirty == TRUE);
    assert(SoulLink_GetRomFlags(TRUE) == okFlags);
    assert(SoulLink_GetRomFlags(FALSE) == 0u);

    /* 1) SAVE whose chunk #6 write reaches no mirror: main save completes, failure is published */
    gMockWriteStatus = WRITE_STATUS_TOTAL_FAIL;
    SoulLink_OnSaveWritten(&saveData);
    assert(gWriteCalls == 1);
    assert(sSoulLinkState.flashWriteFailed == TRUE);
    assert(sSoulLinkState.saveDirty == TRUE);
    assert(SoulLink_GetRomFlags(TRUE) == (okFlags | SL_ROM_FLAG_SAVE_FLUSH_FAILED));
    assert(SoulLink_GetRomFlags(FALSE) == 0u);

    /* 2) Next SAVE retries; a degraded write (first mirror only) clears the failure but stays dirty */
    gMockWriteStatus = WRITE_STATUS_NEXT;
    SoulLink_OnSaveWritten(&saveData);
    assert(gWriteCalls == 2);
    assert(sSoulLinkState.flashWriteFailed == FALSE);
    assert(sSoulLinkState.saveDirty == TRUE);
    assert(SoulLink_GetRomFlags(TRUE) == okFlags);

    /* 3) Fail again, then a full success clears both the failure and saveDirty */
    gMockWriteStatus = WRITE_STATUS_TOTAL_FAIL;
    SoulLink_OnSaveWritten(&saveData);
    assert(sSoulLinkState.flashWriteFailed == TRUE);
    gMockWriteStatus = WRITE_STATUS_SUCCESS;
    SoulLink_OnSaveWritten(&saveData);
    assert(gWriteCalls == 4);
    assert(sSoulLinkState.flashWriteFailed == FALSE);
    assert(sSoulLinkState.saveDirty == FALSE);
    assert(SoulLink_GetRomFlags(TRUE) == okFlags);

    /* 4) Recovered pending load whose write then fails keeps saveDirty so the next SAVE retries */
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    sSoulLinkState.initialized = TRUE;
    gMockReadMode = 0;
    SoulLink_OnSaveLoaded(&saveData);
    assert(sSoulLinkState.flashLoadPending == TRUE);
    assert(sSoulLinkState.saveDirty == FALSE);
    SoulLinkSave_Init(&gFlashCheckpoint);
    gFlashCheckpoint.localTrainerId = 0x12345678u;
    gMockReadMode = 1;
    gMockWriteStatus = WRITE_STATUS_TOTAL_FAIL;
    SoulLink_OnSaveWritten(&saveData);
    assert(sSoulLinkState.flashLoadPending == FALSE);
    assert(sSoulLinkState.flashWriteFailed == TRUE);
    assert(sSoulLinkState.saveDirty == TRUE);
    gMockWriteStatus = WRITE_STATUS_SUCCESS;
    SoulLink_OnSaveWritten(&saveData);
    assert(sSoulLinkState.flashWriteFailed == FALSE);
    assert(sSoulLinkState.saveDirty == FALSE);

    /* 5) Loading a different save from Flash clears a stale failure report */
    gMockWriteStatus = WRITE_STATUS_TOTAL_FAIL;
    SoulLink_OnSaveWritten(&saveData); /* not dirty: no write attempted */
    assert(sSoulLinkState.flashWriteFailed == FALSE);
    sSoulLinkState.saveDirty = TRUE;
    SoulLink_OnSaveWritten(&saveData);
    assert(sSoulLinkState.flashWriteFailed == TRUE);
    sSoulLinkState.flashLoadPending = TRUE; /* forces the full reload path */
    SoulLink_OnSaveLoaded(&saveData);
    assert(sSoulLinkState.flashWriteFailed == FALSE);
    assert(SoulLink_GetRomFlags(TRUE) == okFlags);

    /* 6) Re-init that keeps the loaded (dirty) save keeps the failure report */
    sSoulLinkState.saveDirty = TRUE;
    SoulLink_OnSaveWritten(&saveData);
    assert(sSoulLinkState.flashWriteFailed == TRUE);
    SoulLink_Init(&saveData);
    assert(sSoulLinkState.saveLoaded == TRUE);
    assert(sSoulLinkState.saveDirty == TRUE);
    assert(sSoulLinkState.flashWriteFailed == TRUE);
    assert(SoulLink_GetRomFlags(TRUE) == (okFlags | SL_ROM_FLAG_SAVE_FLUSH_FAILED));

    /* 7) Cold init (no save loaded yet) starts with no failure report */
    sSoulLinkState.saveLoaded = FALSE;
    gMockReadMode = 1;
    SoulLink_Init(&saveData);
    assert(sSoulLinkState.flashWriteFailed == FALSE);
    assert(SoulLink_GetRomFlags(TRUE) == okFlags);
    return 0;
}
"""
        _compile_and_run(code, "flash_write_failure")

    def _linking_and_actions_harness(self) -> str:
        source, types, runtime = self._soullink_base_harness()
        code = (
            r"""
#include <assert.h>
#include <string.h>
#include <stdint.h>
#include "constants/map_sections.h"
#include "constants/battle.h"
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
    NUM_BOXES = 2,
    MONS_PER_BOX = 4,
    SPECIES_NONE = 0,
    MON_DATA_SPECIES = 1,
    MON_DATA_PERSONALITY = 2,
    MON_DATA_OT_ID = 3,
    MON_DATA_HELD_ITEM = 4,
    MON_DATA_MET_LOCATION = 5,
    MON_DATA_HP = 6,
    MON_DATA_MAX_HP = 7,
    MON_DATA_STATUS = 8,
    MON_DATA_LEVEL = 9,
    MON_DATA_FORM = 10,
    MON_DATA_IS_EGG = 11,
    MON_DATA_GENDER = 12
};
typedef struct BoxPokemon {
    u32 personality;
    u32 otId;
    u16 species;
    u8 level;
    u8 isEgg;
} BoxPokemon;
typedef struct Pokemon {
    BoxPokemon box;
    u16 hp;
    u16 maxHp;
    u32 status;
} Pokemon;
typedef struct Party {
    int count;
    Pokemon mons[PARTY_SIZE];
} Party;
typedef struct PCStorage {
    BoxPokemon boxes[NUM_BOXES][MONS_PER_BOX];
} PCStorage;
typedef struct SaveData {
    int isNewGame;
    struct { BOOL waitingAsync; } asyncWriteMan;
    Party party;
    PCStorage pc;
} SaveData;
#define MI_CpuClear8(dst,n) memset(dst,0,n)
#define MI_CpuCopy8(src,dst,n) memcpy(dst,src,n)
static Party *SaveArray_Party_Get(SaveData *s) { return &s->party; }
static PCStorage *SaveArray_PCStorage_Get(SaveData *s) { return &s->pc; }
static int Party_GetCount(const Party *p) { return p->count; }
static Pokemon *Party_GetMonByIndex(Party *p, int i) { return (i >= 0 && i < p->count) ? &p->mons[i] : NULL; }
static BOOL Party_AddMon(Party *p, const Pokemon *m) {
    if (p->count >= PARTY_SIZE) return FALSE;
    p->mons[p->count++] = *m;
    return TRUE;
}
static BOOL Party_RemoveMon(Party *p, int slot) {
    int i;
    if (slot < 0 || slot >= p->count) return FALSE;
    for (i = slot; i < p->count - 1; i++) p->mons[i] = p->mons[i + 1];
    memset(&p->mons[p->count - 1], 0, sizeof(Pokemon));
    p->count--;
    return TRUE;
}
static BoxPokemon *PCStorage_GetMonByIndexPair(PCStorage *pc, u32 b, u32 s) {
    return (b < NUM_BOXES && s < MONS_PER_BOX) ? &pc->boxes[b][s] : NULL;
}
static void PCStorage_DeleteBoxMonByIndexPair(PCStorage *pc, u32 b, u32 s) {
    if (b < NUM_BOXES && s < MONS_PER_BOX) memset(&pc->boxes[b][s], 0, sizeof(BoxPokemon));
}
static BOOL PCStorage_PlaceMonInBoxByIndexPair(PCStorage *pc, u32 b, u32 s, BoxPokemon *m) {
    if (b >= NUM_BOXES || s >= MONS_PER_BOX || m == NULL) return FALSE;
    pc->boxes[b][s] = *m;
    return TRUE;
}
static BOOL PCStorage_PlaceMonInFirstEmptySlotInAnyBox(PCStorage *pc, BoxPokemon *m) {
    u32 b, s;
    for (b = 0; b < NUM_BOXES; b++) {
        for (s = 0; s < MONS_PER_BOX; s++) {
            if (pc->boxes[b][s].species == SPECIES_NONE) {
                pc->boxes[b][s] = *m;
                return TRUE;
            }
        }
    }
    return FALSE;
}
static BoxPokemon *Mon_GetBoxMon(Pokemon *m) { return &m->box; }
static void Party_SafeCopyMonToSlot_ResetAprijuiceModifiers(Party *p, int slot, Pokemon *src) {
    if (p != NULL && slot >= 0 && slot < p->count && src != NULL) {
        p->mons[slot] = *src;
    }
}
static void ZeroMonData(Pokemon *m) { memset(m, 0, sizeof(Pokemon)); }
static void CopyBoxPokemonToPokemon(const BoxPokemon *src, Pokemon *dst) {
    memset(dst, 0, sizeof(Pokemon));
    dst->box = *src;
    dst->hp = 20;
    dst->maxHp = 20;
}
static BOOL AcquireMonLock(Pokemon *m) { (void)m; return FALSE; }
static void ReleaseMonLock(Pokemon *m, BOOL l) { (void)m; (void)l; }
static u32 CalcShininessByOtIdAndPersonality(u32 o, u32 p) { (void)o; (void)p; return 0; }
static u32 GetBoxMonData(const BoxPokemon *m, int attr, void *unused) {
    (void)unused;
    switch (attr) {
    case MON_DATA_SPECIES: return m->species;
    case MON_DATA_PERSONALITY: return m->personality;
    case MON_DATA_OT_ID: return m->otId;
    case MON_DATA_LEVEL: return m->level;
    case MON_DATA_IS_EGG: return m->isEgg;
    default: return 0u;
    }
}
static u32 GetMonData(const Pokemon *m, int attr, void *unused) {
    (void)unused;
    switch (attr) {
    case MON_DATA_HP: return m->hp;
    case MON_DATA_MAX_HP: return m->maxHp;
    case MON_DATA_STATUS: return m->status;
    default: return GetBoxMonData(&m->box, attr, NULL);
    }
}
static void SetMonData(Pokemon *m, int attr, const void *val) {
    if (attr == MON_DATA_HP) m->hp = (u16)(*(const u32 *)val);
    else if (attr == MON_DATA_STATUS) m->status = *(const u32 *)val;
}
"""
            + types
            + runtime
            + r"""
} SoulLinkRuntimeState;
static SoulLinkRuntimeState sSoulLinkState;
static Pokemon sSoulLinkScratchMon;
static BoxPokemon sSoulLinkScratchBoxMon;
static u8 gTxLogType[32];
static u16 gTxLogLen[32];
static u8 gTxLogBuf[32][SOULLINK_MAX_PAYLOAD];
static int gTxCount = 0;
static void SoulLink_MarkDirty(void) { sSoulLinkState.saveDirty = TRUE; }
static void SoulLink_FlushRamStateIfDirty(void) {}
static BOOL SoulLink_SendPartyUpdate(void) { return TRUE; }
static void SoulLink_SendAck(u16 seq) { (void)seq; }
static BOOL SoulLinkTransport_SendPacket(u8 type, u8 flags, u16 seq, const void *payload, u16 len) {
    (void)flags; (void)seq;
    if (gTxCount < 32 && len <= SOULLINK_MAX_PAYLOAD) {
        gTxLogType[gTxCount] = type;
        gTxLogLen[gTxCount] = len;
        memcpy(gTxLogBuf[gTxCount], payload, len);
        gTxCount++;
    }
    return TRUE;
}
"""
        )
        for name in (
            "AllocTxSeq",
            "AllocEventSeq",
            "PrevEventSeq",
            "FindMonIndex",
            "UpsertMon",
            "RecordFromPartyMon",
            "OutboxPush",
            "EmitLocalEvent",
            "UpdatePartnerPartyFromEvent",
            "NextRand",
            "IsMonLinkEligible",
            "FindPairByLocal",
            "FindPairByPartner",
            "FindPairByLinkId",
            "IsLinkLeader",
            "GetEffectiveRuleFlags",
            "IsLinkedEncountersEnabled",
            "IsDeleteExtraRouteCatchesEnabled",
            "IsLinkedPartyEnabled",
            "IsTrackableEncounterMapSec",
            "GetEncounterState",
            "SetEncounterState",
            "AllocLinkId",
            "MarkLocalMonPendingDeath",
            "OnPartnerMonDied",
            "OnLocalMonDied",
            "BeginLinkSync",
            "StepLinkSyncTransfer",
            "SortPoolByCatchSeq",
            "EvaluateLinks",
            "HandleLinkSync",
            "HandleMonEvent",
            "HandleEncounterSync",
            "HandlePartySync",
            "TryPromoteAlivePCMonToParty",
            "DeleteLocalMonFromGame",
            "RefreshLocalPartySnapshot",
            "IsLinkIdInList",
            "FindLocalMonInParty",
            "FindLocalMonInPC",
            "CountUsablePartyMons",
            "ApplyLinkedPartySync",
            "ProcessPendingActions",
            "CopyValidatedSave",
        ):
            code += _extract_static_fn(source, name)
        for sig in (
            "void SoulLinkSave_Init(SoulLinkSaveData *data) {",
            "void SoulLink_OnContinueLoaded(SaveData *saveData) {",
            "void SoulLink_SetBattleActive(BOOL active) {",
            "void SoulLink_OnBattleEnded(SaveData *saveData) {",
            "void SoulLink_SetPCBoxActive(BOOL active) {",
        ):
            code += _extract_public_fn(source, sig)
        return code

    def test_starter_link_and_subsequent_catch_autolink(self) -> None:
        code = self._linking_and_actions_harness() + r"""
static SoulLinkMonRecord make_mon(u32 pid, u32 ot, u16 species, u8 loc, u16 flags) {
    SoulLinkMonRecord r = {0};
    r.personality = pid; r.otId = ot; r.species = species;
    r.hp = 20; r.maxHp = 20; r.level = 5; r.location = loc; r.flags = flags;
    return r;
}
int main(void) {
    SoulLinkRuntimeState leader = {0}, follower = {0};
    SoulLinkSave_Init(&leader.save);
    SoulLinkSave_Init(&follower.save);
    leader.initialized = leader.saveLoaded = leader.partnerOnline = leader.partnerSnapshotCommitted = TRUE;
    follower.initialized = follower.saveLoaded = follower.partnerOnline = follower.partnerSnapshotCommitted = TRUE;
    leader.partnerCapFlags = follower.partnerCapFlags = SL_CAP_LINK_SYNC;
    leader.committedSnapshotRev = follower.committedSnapshotRev = 1u;
    leader.save.localTrainerId = 100u; leader.save.partnerTrainerId = 200u;
    follower.save.localTrainerId = 200u; follower.save.partnerTrainerId = 100u;

    /* Leader has 1 starter + 1 egg (egg must be ignored!); Follower has 1 starter */
    leader.save.localMons[0] = make_mon(0xA1u, 100u, 155u, SL_LOC_PARTY, 0u);
    leader.save.localMons[1] = make_mon(0xA9u, 100u, 175u, SL_LOC_PARTY, SL_MON_FLAG_IS_EGG);
    leader.save.localMonCount = 2u;
    leader.save.partnerMons[0] = make_mon(0xB1u, 200u, 158u, SL_LOC_PARTY, 0u);
    leader.save.partnerMonCount = 1u;

    follower.save.localMons[0] = make_mon(0xB1u, 200u, 158u, SL_LOC_PARTY, 0u);
    follower.save.localMonCount = 1u;
    follower.save.partnerMons[0] = make_mon(0xA1u, 100u, 155u, SL_LOC_PARTY, 0u);
    follower.save.partnerMonCount = 1u;

    /* 1) Initial 1v1 link on Leader -> sync to Follower */
    sSoulLinkState = leader;
    gTxCount = 0;
    SoulLink_EvaluateLinks();
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_INITIAL_LINK_DONE) != 0u);
    assert(sSoulLinkState.save.pairCount == 1u);
    assert(sSoulLinkState.save.pairs[0].localPersonality == 0xA1u);
    assert(sSoulLinkState.save.pairs[0].partnerPersonality == 0xB1u);
    assert((sSoulLinkState.save.localMons[1].flags & SL_MON_FLAG_PENDING_RELEASE) == 0u);
    SoulLink_StepLinkSyncTransfer();
    assert(gTxCount == 1 && gTxLogType[0] == SL_PKT_LINK_SYNC);
    leader = sSoulLinkState;

    sSoulLinkState = follower;
    SoulLink_HandleLinkSync(gTxLogBuf[0], gTxLogLen[0]);
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_INITIAL_LINK_DONE) != 0u);
    assert(sSoulLinkState.save.pairCount == 1u);
    assert(sSoulLinkState.save.pairs[0].localPersonality == 0xB1u);
    assert(sSoulLinkState.save.pairs[0].partnerPersonality == 0xA1u);
    follower = sSoulLinkState;

    /* 2) Leader catches a 2nd mon before Follower -> stays pending (NOT released!) */
    sSoulLinkState = leader;
    sSoulLinkState.save.localMons[2] = make_mon(0xA2u, 100u, 16u, SL_LOC_PARTY, 0u);
    sSoulLinkState.save.localMonCount = 3u;
    gTxCount = 0;
    SoulLink_EvaluateLinks();
    assert(sSoulLinkState.save.pairCount == 1u);
    assert((sSoulLinkState.save.localMons[2].flags & SL_MON_FLAG_PENDING_RELEASE) == 0u);

    /* 3) Follower catches a 2nd mon -> auto-linked in FIFO order! */
    sSoulLinkState.save.partnerMons[1] = make_mon(0xB2u, 200u, 19u, SL_LOC_PARTY, 0u);
    sSoulLinkState.save.partnerMonCount = 2u;
    SoulLink_EvaluateLinks();
    assert(sSoulLinkState.save.pairCount == 2u);
    assert(sSoulLinkState.save.pairs[1].localPersonality == 0xA2u);
    assert(sSoulLinkState.save.pairs[1].partnerPersonality == 0xB2u);
    SoulLink_StepLinkSyncTransfer();
    assert(gTxCount == 1 && gTxLogType[0] == SL_PKT_LINK_SYNC);

    sSoulLinkState = follower;
    sSoulLinkState.save.localMons[1] = make_mon(0xB2u, 200u, 19u, SL_LOC_PARTY, 0u);
    sSoulLinkState.save.localMonCount = 2u;
    SoulLink_HandleLinkSync(gTxLogBuf[0], gTxLogLen[0]);
    assert(sSoulLinkState.save.pairCount == 2u);
    assert(sSoulLinkState.save.pairs[1].localPersonality == 0xB2u);
    assert(sSoulLinkState.save.pairs[1].partnerPersonality == 0xA2u);
    return 0;
}
"""
        _compile_and_run(code, "starter_autolink")

    def test_initial_multi_mon_random_link_and_excess_release_with_party_protection(self) -> None:
        code = self._linking_and_actions_harness() + r"""
static SoulLinkMonRecord make_mon(u32 pid, u32 ot, u16 species, u8 loc) {
    SoulLinkMonRecord r = {0};
    r.personality = pid; r.otId = ot; r.species = species;
    r.hp = 20; r.maxHp = 20; r.level = 10; r.location = loc;
    return r;
}
static BoxPokemon make_box_mon(u32 pid, u32 ot, u16 species) {
    BoxPokemon b = {0};
    b.personality = pid; b.otId = ot; b.species = species; b.level = 10;
    return b;
}
int main(void) {
    SaveData save = {0};
    int i, pendingRel = 0;

    /* Follower (TID=200) has 4 mons (2 in party, 2 in PC), Leader (TID=100) has 2 mons */
    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.initialized = sSoulLinkState.saveLoaded = sSoulLinkState.partnerOnline = TRUE;
    sSoulLinkState.partnerSnapshotCommitted = TRUE;
    sSoulLinkState.partnerCapFlags = SL_CAP_LINK_SYNC;
    sSoulLinkState.gameplayActive = TRUE;
    sSoulLinkState.committedSnapshotRev = 1u;
    sSoulLinkState.save.localTrainerId = 100u;
    sSoulLinkState.save.partnerTrainerId = 200u;
    sSoulLinkState.save.localMons[0] = make_mon(0x101u, 100u, 155u, SL_LOC_PARTY);
    sSoulLinkState.save.localMons[1] = make_mon(0x102u, 100u, 16u, SL_LOC_PARTY);
    sSoulLinkState.save.localMonCount = 2u;
    for (i = 0; i < 4; i++) {
        sSoulLinkState.save.partnerMons[i] = make_mon(0x201u + (u32)i, 200u, (u16)(158 + i), i < 2 ? SL_LOC_PARTY : SL_LOC_PC_BOX);
    }
    sSoulLinkState.save.partnerMonCount = 4u;

    gTxCount = 0;
    SoulLink_EvaluateLinks();
    assert(sSoulLinkState.save.pairCount == 2u);
    SoulLink_StepLinkSyncTransfer();
    assert(gTxCount == 1 && gTxLogType[0] == SL_PKT_LINK_SYNC);

    /* Apply LINK_SYNC on Follower */
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.initialized = sSoulLinkState.saveLoaded = sSoulLinkState.partnerOnline = TRUE;
    sSoulLinkState.partnerSnapshotCommitted = TRUE;
    sSoulLinkState.partnerCapFlags = SL_CAP_LINK_SYNC;
    sSoulLinkState.gameplayActive = TRUE;
    sSoulLinkState.save.localTrainerId = 200u;
    sSoulLinkState.save.partnerTrainerId = 100u;
    for (i = 0; i < 4; i++) {
        sSoulLinkState.save.localMons[i] = make_mon(0x201u + (u32)i, 200u, (u16)(158 + i), i < 2 ? SL_LOC_PARTY : SL_LOC_PC_BOX);
    }
    sSoulLinkState.save.localMonCount = 4u;
    SoulLink_HandleLinkSync(gTxLogBuf[0], gTxLogLen[0]);
    assert(sSoulLinkState.save.pairCount == 2u);

    for (i = 0; i < 4; i++) {
        if ((sSoulLinkState.save.localMons[i].flags & SL_MON_FLAG_PENDING_RELEASE) != 0u) pendingRel++;
    }
    assert(pendingRel == 2);

    /* Worst-case layout: put BOTH excess mons in Party and BOTH linked mons in PC Box! */
    save.party.count = 0;
    int boxSlot = 0;
    for (i = 0; i < 4; i++) {
        SoulLinkMonRecord *r = &sSoulLinkState.save.localMons[i];
        if ((r->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u) {
            Pokemon p = {0};
            p.box = make_box_mon(r->personality, r->otId, r->species);
            p.hp = 20; p.maxHp = 20;
            Party_AddMon(&save.party, &p);
        } else {
            save.pc.boxes[0][boxSlot++] = make_box_mon(r->personality, r->otId, r->species);
        }
    }
    assert(save.party.count == 2);

    /* Execute pending releases: must promote a linked PC mon so party is NEVER empty! */
    SoulLink_ProcessPendingActions(&save);
    assert(save.party.count == 1);
    assert(SoulLink_FindPairByLocal(save.party.mons[0].box.personality, save.party.mons[0].box.otId) >= 0);
    /* Remaining linked mon stays in PC, total alive mons in game == 2 */
    int pcRemaining = 0;
    for (i = 0; i < MONS_PER_BOX; i++) {
        if (save.pc.boxes[0][i].species != SPECIES_NONE) pcRemaining++;
    }
    assert(pcRemaining == 1);
    return 0;
}
"""
        _compile_and_run(code, "multi_mon_excess")

    def test_partner_faint_triggers_release_or_forced_hp0_and_defers_in_battle(self) -> None:
        code = self._linking_and_actions_harness() + r"""
static SoulLinkMonRecord make_mon(u32 pid, u32 ot, u16 species, u8 loc) {
    SoulLinkMonRecord r = {0};
    r.personality = pid; r.otId = ot; r.species = species;
    r.hp = 35; r.maxHp = 35; r.level = 12; r.location = loc;
    return r;
}
int main(void) {
    SaveData save = {0};
    SoulLinkPayloadMonEvent ev = {0};

    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.initialized = sSoulLinkState.saveLoaded = sSoulLinkState.partnerOnline = TRUE;
    sSoulLinkState.partnerSnapshotCommitted = TRUE;
    sSoulLinkState.partnerCapFlags = SL_CAP_LINK_SYNC;
    sSoulLinkState.gameplayActive = TRUE;
    sSoulLinkState.save.localTrainerId = 100u;
    sSoulLinkState.save.partnerTrainerId = 200u;
    sSoulLinkState.save.flags |= SL_SAVE_FLAG_INITIAL_LINK_DONE;

    /* Setup 3 linked pairs: A1 (party), A2 (PC box), A3 (party) */
    sSoulLinkState.save.localMons[0] = make_mon(0xA1u, 100u, 155u, SL_LOC_PARTY);
    sSoulLinkState.save.localMons[1] = make_mon(0xA2u, 100u, 16u, SL_LOC_PC_BOX);
    sSoulLinkState.save.localMons[2] = make_mon(0xA3u, 100u, 19u, SL_LOC_PARTY);
    sSoulLinkState.save.localMonCount = 3u;

    sSoulLinkState.save.pairs[0] = (SoulLinkPair){ 0xA1u, 100u, 0xB1u, 200u, 1u, SL_PAIR_ACTIVE, 0u };
    sSoulLinkState.save.pairs[1] = (SoulLinkPair){ 0xA2u, 100u, 0xB2u, 200u, 2u, SL_PAIR_ACTIVE, 0u };
    sSoulLinkState.save.pairs[2] = (SoulLinkPair){ 0xA3u, 100u, 0xB3u, 200u, 3u, SL_PAIR_ACTIVE, 0u };
    sSoulLinkState.save.pairCount = 3u;

    save.party.mons[0] = (Pokemon){ .box = { 0xA1u, 100u, 155u, 12, 0 }, .hp = 35, .maxHp = 35 };
    save.party.mons[1] = (Pokemon){ .box = { 0xA3u, 100u, 19u, 12, 0 }, .hp = 35, .maxHp = 35 };
    save.party.count = 2;
    save.pc.boxes[0][0] = (BoxPokemon){ 0xA2u, 100u, 16u, 12, 0 };

    /* 1) Partner's B1 faints while local player is IN BATTLE -> must defer! */
    SoulLink_SetBattleActive(TRUE);
    ev.eventSeq = 1u; ev.eventType = SL_EV_FAINTED; ev.revision = 10u;
    ev.mon = make_mon(0xB1u, 200u, 158u, SL_LOC_FAINTED_DEAD);
    ev.mon.hp = 0u; ev.mon.flags = SL_MON_FLAG_IS_DEAD;
    SoulLink_HandleMonEvent((const u8 *)&ev, sizeof(ev));
    assert(sSoulLinkState.save.pairs[0].state == SL_PAIR_DEAD);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_PENDING_DEATH) != 0u);
    SoulLink_ProcessPendingActions(&save);
    assert(save.party.count == 2 && save.party.mons[0].hp == 35);

    /* Battle ends -> A1 is permanently released from Party (since A3 is still in Party)! */
    SoulLink_OnBattleEnded(&save);
    assert(save.party.count == 1);
    assert(save.party.mons[0].box.personality == 0xA3u);
    assert(sSoulLinkState.save.localMons[0].location == SL_LOC_RELEASED);

    /* 2) Partner's B2 faints while PC Box UI is open -> defers until PC Box closes, then deletes from PC! */
    SoulLink_SetPCBoxActive(TRUE);
    ev.eventSeq = 2u; ev.revision = 11u;
    ev.mon = make_mon(0xB2u, 200u, 161u, SL_LOC_FAINTED_DEAD);
    ev.mon.hp = 0u; ev.mon.flags = SL_MON_FLAG_IS_DEAD;
    SoulLink_HandleMonEvent((const u8 *)&ev, sizeof(ev));
    SoulLink_ProcessPendingActions(&save);
    assert(save.pc.boxes[0][0].species == 16u);
    SoulLink_SetPCBoxActive(FALSE);
    SoulLink_ProcessPendingActions(&save);
    assert(save.pc.boxes[0][0].species == SPECIES_NONE);
    assert(sSoulLinkState.save.localMons[1].location == SL_LOC_RELEASED);

    /* 3) Partner's B3 faints when A3 is the SOLE remaining Pokemon -> cannot empty party; forces HP=0 + IS_DEAD! */
    ev.eventSeq = 3u; ev.revision = 12u;
    ev.mon = make_mon(0xB3u, 200u, 163u, SL_LOC_FAINTED_DEAD);
    ev.mon.hp = 0u; ev.mon.flags = SL_MON_FLAG_IS_DEAD;
    SoulLink_HandleMonEvent((const u8 *)&ev, sizeof(ev));
    SoulLink_ProcessPendingActions(&save);
    assert(save.party.count == 1);
    assert(save.party.mons[0].box.personality == 0xA3u);
    assert(save.party.mons[0].hp == 0u);
    assert((sSoulLinkState.save.localMons[2].flags & SL_MON_FLAG_IS_DEAD) != 0u);

    /* Simulate PokeCenter heal -> enforcer immediately forces HP back to 0! */
    save.party.mons[0].hp = 35u;
    SoulLink_ProcessPendingActions(&save);
    assert(save.party.mons[0].hp == 0u);
    return 0;
}
"""
        _compile_and_run(code, "faint_actions")

    def test_leader_rewind_keeps_local_battle_faint_and_cancels_abandoned_linked_death(self) -> None:
        """Issue #7: a leader rewind cancels the abandoned linked death but keeps a real local faint."""
        source = (ROOT / "src/soullink.c").read_text()
        code = self._linking_and_actions_harness()
        for name in ("ResetReceiveHistory", "HandleHandshake"):
            code += _extract_static_fn(source, name)
        code += _extract_public_fn(source, "void SoulLink_OnBattleMonFainted(SaveData *saveData, Pokemon *battleMon) {")
        code += r"""
#define X_PID 0x201u
#define Y_PID 0x101u
#define LOCAL_TID 200u   /* Follower */
#define LEADER_TID 100u
static SoulLinkMonRecord make_mon(u32 pid, u32 ot, u16 species, u8 loc) {
    SoulLinkMonRecord r = {0};
    r.personality = pid; r.otId = ot; r.species = species;
    r.hp = 30; r.maxHp = 30; r.level = 10; r.location = loc; r.boxIdx = 0xFFu;
    return r;
}
static void send_link_sync(u16 linkRevision, u8 pairState) {
    u8 buf[sizeof(SoulLinkPayloadLinkSyncHeader) + sizeof(SoulLinkPair)];
    SoulLinkPayloadLinkSyncHeader hdr = {0};
    /* Leader perspective: local = leader's Y, partner = follower's X. */
    SoulLinkPair p = { Y_PID, LEADER_TID, X_PID, LOCAL_TID, 1u, pairState, 0u };
    hdr.linkRevision = linkRevision;
    hdr.leaderTrainerId = LEADER_TID;
    hdr.totalEntries = 1u;
    hdr.startIndex = 0u;
    hdr.count = 1u;
    hdr.flags = SL_LINK_SYNC_FLAG_LAST_CHUNK;
    memcpy(buf, &hdr, sizeof(hdr));
    memcpy(buf + sizeof(hdr), &p, sizeof(p));
    SoulLink_HandleLinkSync(buf, sizeof(buf));
}
/* Follower with X linked to the leader's Y, X and a spare mon in the party, then Y faints mid-battle. */
static void setup_pending_linked_death(SaveData *save) {
    SoulLinkPayloadMonEvent ev = {0};
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    memset(save, 0, sizeof(*save));
    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.initialized = sSoulLinkState.saveLoaded = sSoulLinkState.partnerOnline = TRUE;
    sSoulLinkState.gameplayActive = TRUE;
    sSoulLinkState.partnerSnapshotCommitted = TRUE;
    sSoulLinkState.partnerCapFlags = SL_CAP_LINK_SYNC;
    sSoulLinkState.save.localTrainerId = LOCAL_TID;
    sSoulLinkState.save.partnerTrainerId = LEADER_TID;
    sSoulLinkState.save.flags |= SL_SAVE_FLAG_INITIAL_LINK_DONE;
    sSoulLinkState.save.linkRevision = 5u;
    sSoulLinkState.save.partnerRevision = 10u;

    sSoulLinkState.save.localMons[0] = make_mon(X_PID, LOCAL_TID, 158u, SL_LOC_PARTY);
    sSoulLinkState.save.localMons[0].slotIdx = 0u;
    sSoulLinkState.save.localMons[1] = make_mon(0x202u, LOCAL_TID, 16u, SL_LOC_PARTY);
    sSoulLinkState.save.localMons[1].slotIdx = 1u;
    sSoulLinkState.save.localMonCount = 2u;
    sSoulLinkState.save.partnerMons[0] = make_mon(Y_PID, LEADER_TID, 155u, SL_LOC_PARTY);
    sSoulLinkState.save.partnerMonCount = 1u;
    sSoulLinkState.save.pairs[0] = (SoulLinkPair){ X_PID, LOCAL_TID, Y_PID, LEADER_TID, 1u, SL_PAIR_ACTIVE, 0u };
    sSoulLinkState.save.pairCount = 1u;
    sSoulLinkState.save.nextLinkId = 2u;

    save->party.mons[0] = (Pokemon){ .box = { X_PID, LOCAL_TID, 158u, 10, 0 }, .hp = 30, .maxHp = 30 };
    save->party.mons[1] = (Pokemon){ .box = { 0x202u, LOCAL_TID, 16u, 10, 0 }, .hp = 30, .maxHp = 30 };
    save->party.count = 2;

    /* 1. The leader's Y faints while the follower is in battle: X's linked death is deferred. */
    SoulLink_SetBattleActive(TRUE);
    ev.eventSeq = 1u; ev.eventType = SL_EV_FAINTED; ev.revision = 11u;
    ev.mon = make_mon(Y_PID, LEADER_TID, 155u, SL_LOC_FAINTED_DEAD);
    ev.mon.hp = 0u; ev.mon.flags = SL_MON_FLAG_IS_DEAD;
    SoulLink_HandleMonEvent((const u8 *)&ev, sizeof(ev));
    assert(sSoulLinkState.save.pairs[0].state == SL_PAIR_DEAD);
    assert((sSoulLinkState.save.pairs[0].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) != 0u);
    assert((sSoulLinkState.save.localMons[0].flags & (SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH))
           == (SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH));
    /* A death copied from the partner is never recorded as a local faint. */
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_LOCAL_FAINT) == 0u);
    SoulLink_ProcessPendingActions(save);
    assert(save->party.count == 2);
}
/* 3. The leader restored a save where Y is alive: rewind handshake, then a reconnect on the same history. */
static void leader_rewinds(void) {
    SoulLinkPayloadHandshake hs = {0};
    hs.protoVersion = SOULLINK_PROTO_VERSION;
    hs.trainerId = LEADER_TID;
    hs.localRevision = 8u; /* below partnerRevision 11 */
    SoulLink_HandleHandshake((const u8 *)&hs, sizeof(hs));
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_LINK_REWIND_PENDING) != 0u);
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_PARTNER_REWIND_PENDING) != 0u);

    /* Reconnecting before the replacement commits keeps the rewind indication. */
    hs.localRevision = 11u;
    SoulLink_HandleHandshake((const u8 *)&hs, sizeof(hs));
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_LINK_REWIND_PENDING) != 0u);

    /* An incomplete replacement pair stream does not commit and does not cancel anything yet. */
    {
        u8 buf[sizeof(SoulLinkPayloadLinkSyncHeader) + sizeof(SoulLinkPair)];
        SoulLinkPayloadLinkSyncHeader hdr = {0};
        SoulLinkPair p = { Y_PID, LEADER_TID, X_PID, LOCAL_TID, 1u, SL_PAIR_ACTIVE, 0u };
        hdr.linkRevision = 1u; hdr.leaderTrainerId = LEADER_TID;
        hdr.totalEntries = 2u; hdr.startIndex = 0u; hdr.count = 1u; hdr.flags = 0u;
        memcpy(buf, &hdr, sizeof(hdr));
        memcpy(buf + sizeof(hdr), &p, sizeof(p));
        SoulLink_HandleLinkSync(buf, sizeof(buf));
        assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_LINK_REWIND_PENDING) != 0u);
        assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_PENDING_DEATH) != 0u);
    }
}
int main(void) {
    SaveData save;

    /* A) X really faints in battle after its linked death was marked pending. */
    setup_pending_linked_death(&save);
    save.party.mons[0].hp = 0u;
    SoulLink_OnBattleMonFainted(&save, &save.party.mons[0]);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_LOCAL_FAINT) != 0u);
    leader_rewinds();
    /* partnerMons still shows Y dead (old roster not replaced yet); the active replacement pair commits. */
    send_link_sync(1u, SL_PAIR_ACTIVE);
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_LINK_REWIND_PENDING) == 0u);
    assert(sSoulLinkState.save.linkRevision == 1u);
    assert(sSoulLinkState.save.pairCount == 1u);
    /* The local faint and the dead pair survive; the abandoned linked death does not. */
    assert(sSoulLinkState.save.pairs[0].state == SL_PAIR_DEAD);
    assert((sSoulLinkState.save.pairs[0].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) == 0u);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_IS_DEAD) != 0u);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_LOCAL_FAINT) != 0u);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_PENDING_DEATH) == 0u);
    assert(sSoulLinkState.save.localMons[0].location == SL_LOC_FAINTED_DEAD);
    /* Battle ends: X stays in the party as fainted, it is not released. */
    SoulLink_OnBattleEnded(&save);
    assert(save.party.count == 2);
    assert(save.party.mons[0].box.personality == X_PID);
    assert(sSoulLinkState.save.localMons[0].location == SL_LOC_FAINTED_DEAD);

    /* B) No real faint: the abandoned linked death is canceled and X is not released. */
    setup_pending_linked_death(&save);
    leader_rewinds();
    send_link_sync(1u, SL_PAIR_ACTIVE);
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_LINK_REWIND_PENDING) == 0u);
    assert(sSoulLinkState.save.pairs[0].state == SL_PAIR_ACTIVE);
    assert((sSoulLinkState.save.pairs[0].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) == 0u);
    assert((sSoulLinkState.save.localMons[0].flags
            & (SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH | SL_MON_FLAG_LOCAL_FAINT)) == 0u);
    assert(sSoulLinkState.save.localMons[0].location == SL_LOC_PARTY);
    SoulLink_OnBattleEnded(&save);
    assert(save.party.count == 2);
    assert(save.party.mons[0].box.personality == X_PID && save.party.mons[0].hp == 30u);

    /* B2) After a rewind, if Y also died in the new history, X's linked death is marked again. */
    setup_pending_linked_death(&save);
    leader_rewinds();
    send_link_sync(1u, SL_PAIR_DEAD);
    assert(sSoulLinkState.save.pairs[0].state == SL_PAIR_DEAD);
    assert((sSoulLinkState.save.pairs[0].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) != 0u);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_PENDING_DEATH) != 0u);

    /* A2) Real faint, and Y also died in the new history: the linked death had not run yet, so it is
     * marked again and runs after the battle, as it would have without the rewind. */
    setup_pending_linked_death(&save);
    save.party.mons[0].hp = 0u;
    SoulLink_OnBattleMonFainted(&save, &save.party.mons[0]);
    leader_rewinds();
    send_link_sync(1u, SL_PAIR_DEAD);
    assert(sSoulLinkState.save.pairs[0].state == SL_PAIR_DEAD);
    assert((sSoulLinkState.save.pairs[0].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) != 0u);
    assert((sSoulLinkState.save.localMons[0].flags
            & (SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH | SL_MON_FLAG_LOCAL_FAINT))
           == (SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH | SL_MON_FLAG_LOCAL_FAINT));
    SoulLink_OnBattleEnded(&save);
    assert(save.party.count == 1);
    assert(sSoulLinkState.save.localMons[0].location == SL_LOC_RELEASED);

    /* A3) A linked death that already ran is not canceled or repeated by a rewind. */
    {
        u16 flagsBefore = sSoulLinkState.save.localMons[0].flags;
        sSoulLinkState.save.flags |= SL_SAVE_FLAG_LINK_REWIND_PENDING;
        send_link_sync(2u, SL_PAIR_DEAD);
        assert(sSoulLinkState.save.localMons[0].flags == flagsBefore);
        assert((sSoulLinkState.save.pairs[0].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) == 0u);
    }

    /* D) A linked death that forces the only party mon to 0 HP is not recorded as a local faint. */
    setup_pending_linked_death(&save);
    save.party.mons[1] = save.party.mons[2];
    save.party.count = 1;
    SoulLink_OnBattleEnded(&save);
    assert(save.party.count == 1 && save.party.mons[0].hp == 0u);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_PENDING_DEATH) == 0u);
    {
        SoulLinkMonRecord rec;
        assert(SoulLink_RecordFromPartyMon(&save.party.mons[0], 0u, &sSoulLinkState.save.localMons[0], TRUE, &rec));
        assert((rec.flags & SL_MON_FLAG_IS_DEAD) != 0u);
        assert((rec.flags & SL_MON_FLAG_LOCAL_FAINT) == 0u);
    }

    /* C) Same-history reconnect (no rewind): the pending linked death is kept. */
    setup_pending_linked_death(&save);
    send_link_sync(5u, SL_PAIR_ACTIVE); /* leader's view may lag; partner roster still shows Y dead */
    assert(sSoulLinkState.save.pairs[0].state == SL_PAIR_DEAD);
    assert((sSoulLinkState.save.pairs[0].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) != 0u);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_PENDING_DEATH) != 0u);
    send_link_sync(6u, SL_PAIR_DEAD);
    assert((sSoulLinkState.save.pairs[0].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) != 0u);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_PENDING_DEATH) != 0u);
    SoulLink_OnBattleEnded(&save);
    assert(save.party.count == 1);
    assert(sSoulLinkState.save.localMons[0].location == SL_LOC_RELEASED);
    return 0;
}
"""
        _compile_and_run(code, "issue7_rewind_faint")

    def test_save_v1_to_v2_migration(self) -> None:
        code = self._linking_and_actions_harness() + r"""
int main(void) {
    SoulLinkSaveData v1 = {0};
    v1.magic = SOULLINK_SAVE_MAGIC;
    v1.version = SOULLINK_SAVE_VERSION_V1;
    v1.localTrainerId = 0x11223344u;
    v1.partnerTrainerId = 0x55667788u;
    v1.localMonCount = 1u;
    v1.localMons[0].species = 155u;
    v1.localMons[0].personality = 0xCAFEu;
    v1.pairCount = 99u; /* garbage beyond v1 payload should be cleared */

    SoulLink_CopyValidatedSave(&v1);
    assert(sSoulLinkState.save.version == SOULLINK_SAVE_VERSION);
    assert(sSoulLinkState.save.localTrainerId == 0x11223344u);
    assert(sSoulLinkState.save.partnerTrainerId == 0x55667788u);
    assert(sSoulLinkState.save.localMonCount == 1u);
    assert(sSoulLinkState.save.localMons[0].personality == 0xCAFEu);
    assert(sSoulLinkState.save.pairCount == 0u);
    assert(sSoulLinkState.save.nextLinkId == 1u);
    return 0;
}
"""
        _compile_and_run(code, "save_v1_migration")

    def test_coderabbit_review_regressions(self) -> None:
        code = self._linking_and_actions_harness() + r"""
static SoulLinkMonRecord make_mon(u32 pid, u32 ot, u16 species, u8 loc) {
    SoulLinkMonRecord r = {0};
    r.personality = pid; r.otId = ot; r.species = species;
    r.hp = 30; r.maxHp = 30; r.level = 10; r.location = loc;
    return r;
}
int main(void) {
    SaveData save = {0};
    SoulLinkPayloadMonEvent ev = {0};
    int i;

    /* 1) #5 & R3-#5: EvaluateLinks must NOT pair before partnerSnapshotCommitted or without SL_CAP_LINK_SYNC */
    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.initialized = sSoulLinkState.saveLoaded = sSoulLinkState.partnerOnline = TRUE;
    sSoulLinkState.partnerSnapshotCommitted = FALSE;
    sSoulLinkState.partnerCapFlags = SL_CAP_LINK_SYNC;
    sSoulLinkState.save.localTrainerId = 100u;
    sSoulLinkState.save.partnerTrainerId = 200u;
    sSoulLinkState.save.localMons[0] = make_mon(0x101u, 100u, 155u, SL_LOC_PARTY);
    sSoulLinkState.save.localMonCount = 1u;
    sSoulLinkState.save.partnerMons[0] = make_mon(0x201u, 200u, 158u, SL_LOC_PARTY);
    sSoulLinkState.save.partnerMonCount = 1u;
    SoulLink_EvaluateLinks();
    assert(sSoulLinkState.save.pairCount == 0u);
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_INITIAL_LINK_DONE) == 0u);

    /* Legacy peer (partnerCapFlags == 0) must NOT trigger pairing or excess release */
    sSoulLinkState.partnerSnapshotCommitted = TRUE;
    sSoulLinkState.partnerCapFlags = 0u;
    SoulLink_EvaluateLinks();
    assert(sSoulLinkState.save.pairCount == 0u);
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_INITIAL_LINK_DONE) == 0u);
    sSoulLinkState.partnerCapFlags = SL_CAP_LINK_SYNC;

    /* 2) #7: Oversized initial link (81 vs 81) is cleanly rejected before shuffling or scheduling releases */
    sSoulLinkState.partnerSnapshotCommitted = TRUE;
    for (i = 0; i < 81; i++) {
        sSoulLinkState.save.localMons[i] = make_mon(0x1000u + (u32)i, 100u, 155u, SL_LOC_PC_BOX);
        sSoulLinkState.save.partnerMons[i] = make_mon(0x2000u + (u32)i, 200u, 158u, SL_LOC_PC_BOX);
    }
    sSoulLinkState.save.localMonCount = 81u;
    sSoulLinkState.save.partnerMonCount = 81u;
    SoulLink_EvaluateLinks();
    assert(sSoulLinkState.save.pairCount == 0u);
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_INITIAL_LINK_DONE) == 0u);
    for (i = 0; i < 81; i++) {
        assert((sSoulLinkState.save.localMons[i].flags & SL_MON_FLAG_PENDING_RELEASE) == 0u);
        assert((sSoulLinkState.save.partnerMons[i].flags & SL_MON_FLAG_PENDING_RELEASE) == 0u);
    }

    /* 3) #8: 80 vs 81 initial link + full 128-entry partner roster eviction preserves PENDING_RELEASE on reconnect */
    sSoulLinkState.save.localMonCount = 80u;
    SoulLink_EvaluateLinks();
    assert(sSoulLinkState.save.pairCount == SOULLINK_MAX_PAIRS);
    assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_INITIAL_LINK_DONE) != 0u);
    /* Fill partnerMons to 128 capacity and add 2 more catches -> pending release entry must NOT be evicted! */
    for (i = 81; i < 130; i++) {
        SoulLinkMonRecord extra = make_mon(0x3000u + (u32)i, 200u, 16u, SL_LOC_PC_BOX);
        extra.lastUpdateTick = (u32)(500 + i);
        SoulLink_UpsertMon(sSoulLinkState.save.partnerMons, &sSoulLinkState.save.partnerMonCount, &extra);
    }
    gTxCount = 0;
    SoulLink_BeginLinkSync();
    assert(sSoulLinkState.linkTxTotal == 81u);
    assert((sSoulLinkState.linkTxFlags & SL_LINK_SYNC_FLAG_INITIAL_LINK) != 0u);
    assert(sSoulLinkState.linkTxBuf[80].state == SL_PAIR_EXCESS_RELEASE);

    /* 3b) #6: FIFO catch order survives save reload even when a new catch evicts an earlier released slot */
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.initialized = sSoulLinkState.saveLoaded = sSoulLinkState.partnerOnline = TRUE;
    sSoulLinkState.partnerSnapshotCommitted = TRUE;
    sSoulLinkState.partnerCapFlags = SL_CAP_LINK_SYNC;
    sSoulLinkState.save.localTrainerId = 100u;
    sSoulLinkState.save.partnerTrainerId = 200u;
    sSoulLinkState.save.flags |= SL_SAVE_FLAG_INITIAL_LINK_DONE;
    /* Fill 128 slots: slot 0 is RELEASED, slots 1..126 are DEAD, slot 127 is older waiting catch 0xC1 */
    sSoulLinkState.save.localMons[0] = make_mon(0x9000u, 100u, 16u, SL_LOC_RELEASED);
    for (i = 1; i < 127; i++) {
        sSoulLinkState.save.localMons[i] = make_mon(0x9000u + (u32)i, 100u, 16u, SL_LOC_FAINTED_DEAD);
        sSoulLinkState.save.localMons[i].flags |= SL_MON_FLAG_IS_DEAD;
    }
    sSoulLinkState.save.localMons[127] = make_mon(0xC1u, 100u, 155u, SL_LOC_PC_BOX);
    sSoulLinkState.save.localMonCount = 128u;
    /* Newer catch 0xC2 evicts slot 0 -> must shift to tail (slot 127), keeping 0xC1 ahead of 0xC2! */
    {
        SoulLinkMonRecord newer = make_mon(0xC2u, 100u, 158u, SL_LOC_PC_BOX);
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &newer);
    }
    /* Simulate save reload clearing runtime catchSeq tables */
    memset(sSoulLinkState.localCatchSeq, 0, sizeof(sSoulLinkState.localCatchSeq));
    sSoulLinkState.save.partnerMons[0] = make_mon(0xD1u, 200u, 152u, SL_LOC_PARTY);
    sSoulLinkState.save.partnerMonCount = 1u;
    SoulLink_EvaluateLinks();
    assert(sSoulLinkState.save.pairCount == 1u);
    assert(sSoulLinkState.save.pairs[0].localPersonality == 0xC1u);
    assert(sSoulLinkState.save.pairs[0].partnerPersonality == 0xD1u);

    /* 4) #4, #11, #12, #13: Title-screen guard, Day Care retry, and evicted-roster pair death */
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.initialized = sSoulLinkState.saveLoaded = sSoulLinkState.partnerOnline = TRUE;
    sSoulLinkState.gameplayActive = FALSE; /* Title screen before Continue! */
    sSoulLinkState.save.localTrainerId = 100u;
    sSoulLinkState.save.partnerTrainerId = 200u;
    sSoulLinkState.save.flags |= SL_SAVE_FLAG_INITIAL_LINK_DONE;
    /* Pair 0 has local mon 0xE1 in PC Box, NOT in localMons (evicted from 128 roster!) */
    sSoulLinkState.save.pairs[0] = (SoulLinkPair){ 0xE1u, 100u, 0xF1u, 200u, 1u, SL_PAIR_ACTIVE, 0u };
    /* Pair 1 has local mon 0xE2 currently in Day Care (absent from Party & PC) */
    sSoulLinkState.save.localMons[0] = make_mon(0xE2u, 100u, 16u, SL_LOC_DAYCARE);
    sSoulLinkState.save.localMonCount = 1u;
    sSoulLinkState.save.pairs[1] = (SoulLinkPair){ 0xE2u, 100u, 0xF2u, 200u, 2u, SL_PAIR_ACTIVE, 0u };
    sSoulLinkState.save.pairCount = 2u;

    save.party.mons[0] = (Pokemon){ .box = { 0xA0u, 100u, 155u, 10, 0 }, .hp = 30, .maxHp = 30 };
    save.party.count = 1;
    save.pc.boxes[0][0] = (BoxPokemon){ 0xE1u, 100u, 19u, 10, 0 };

    /* Partner's 0xF1 and 0xF2 faint while on Title Screen */
    ev.eventSeq = 1u; ev.eventType = SL_EV_FAINTED; ev.revision = 5u;
    ev.mon = make_mon(0xF1u, 200u, 158u, SL_LOC_FAINTED_DEAD); ev.mon.hp = 0u; ev.mon.flags = SL_MON_FLAG_IS_DEAD;
    SoulLink_HandleMonEvent((const u8 *)&ev, sizeof(ev));
    ev.eventSeq = 2u; ev.revision = 6u;
    ev.mon = make_mon(0xF2u, 200u, 161u, SL_LOC_FAINTED_DEAD); ev.mon.hp = 0u; ev.mon.flags = SL_MON_FLAG_IS_DEAD;
    SoulLink_HandleMonEvent((const u8 *)&ev, sizeof(ev));

    /* #13: On Title Screen, ProcessPendingActions must NOT touch PC/Party yet! */
    SoulLink_ProcessPendingActions(&save);
    assert(save.pc.boxes[0][0].species == 19u);
    assert((sSoulLinkState.save.pairs[0].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) != 0u);

    /* Player presses Continue -> SoulLink_OnContinueLoaded deletes evicted 0xE1 from PC,
       and keeps 0xE2 pending because it is still in Day Care! */
    gTxCount = 0;
    SoulLink_OnContinueLoaded(&save);
    assert(save.pc.boxes[0][0].species == SPECIES_NONE);
    assert((sSoulLinkState.save.pairs[0].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) == 0u);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_PENDING_DEATH) != 0u);
    assert(sSoulLinkState.save.localMons[0].location == SL_LOC_DAYCARE);

    /* 0xE2 returns from Day Care to PC Box -> next ProcessPendingActions deletes it! */
    save.pc.boxes[0][1] = (BoxPokemon){ 0xE2u, 100u, 16u, 10, 0 };
    SoulLink_ProcessPendingActions(&save);
    assert(save.pc.boxes[0][1].species == SPECIES_NONE);
    assert((sSoulLinkState.save.localMons[0].flags & SL_MON_FLAG_PENDING_DEATH) == 0u);
    assert(sSoulLinkState.save.localMons[0].location == SL_LOC_RELEASED);

    /* 5) #9 & #10: Rewound leader linkRevision accepted with LINK_REWIND_PENDING; local death preserved on same-rev sync */
    memset(&sSoulLinkState, 0, sizeof(sSoulLinkState));
    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.initialized = sSoulLinkState.saveLoaded = sSoulLinkState.partnerOnline = TRUE;
    sSoulLinkState.save.localTrainerId = 200u; /* Follower */
    sSoulLinkState.save.partnerTrainerId = 100u;
    sSoulLinkState.save.linkRevision = 5u;
    sSoulLinkState.save.flags |= SL_SAVE_FLAG_LINK_REWIND_PENDING;
    {
        u8 buf[sizeof(SoulLinkPayloadLinkSyncHeader) + sizeof(SoulLinkPair)];
        SoulLinkPayloadLinkSyncHeader hdr = {0};
        SoulLinkPair p = { 0x101u, 100u, 0x201u, 200u, 1u, SL_PAIR_ACTIVE, 0u };
        hdr.linkRevision = 1u; /* Lower than 5, allowed because LINK_REWIND_PENDING! */
        hdr.leaderTrainerId = 100u;
        hdr.totalEntries = 1u;
        hdr.startIndex = 0u;
        hdr.count = 1u;
        hdr.flags = SL_LINK_SYNC_FLAG_LAST_CHUNK | SL_LINK_SYNC_FLAG_INITIAL_LINK;
        memcpy(buf, &hdr, sizeof(hdr));
        memcpy(buf + sizeof(hdr), &p, sizeof(p));
        SoulLink_HandleLinkSync(buf, sizeof(buf));
        assert(sSoulLinkState.save.linkRevision == 1u);
        assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_LINK_REWIND_PENDING) == 0u);
        assert(sSoulLinkState.save.pairCount == 1u);

        /* Now Follower's local mon 0x201 dies locally, and same-revision sync arrives with SL_PAIR_ACTIVE -> must preserve SL_PAIR_DEAD! */
        sSoulLinkState.save.localMons[0] = make_mon(0x201u, 200u, 158u, SL_LOC_FAINTED_DEAD);
        sSoulLinkState.save.localMons[0].flags |= SL_MON_FLAG_IS_DEAD;
        sSoulLinkState.save.localMonCount = 1u;
        SoulLink_HandleLinkSync(buf, sizeof(buf));
        assert(sSoulLinkState.save.pairs[0].state == SL_PAIR_DEAD);

        /* R3-#6: Rewind cancels unexecuted partner-linked PENDING_DEATH when replacement pair is ACTIVE */
        sSoulLinkState.save.localMons[0].flags |= SL_MON_FLAG_PENDING_DEATH;
        sSoulLinkState.save.flags |= SL_SAVE_FLAG_LINK_REWIND_PENDING;
        SoulLink_HandleLinkSync(buf, sizeof(buf));
        assert(sSoulLinkState.save.pairs[0].state == SL_PAIR_ACTIVE);
        assert((sSoulLinkState.save.localMons[0].flags & (SL_MON_FLAG_PENDING_DEATH | SL_MON_FLAG_IS_DEAD)) == 0u);

        /* R3-#10: Follower excess directive for a mon evicted from localMons is queued in pendingExcess and executed by identity */
        {
            u8 exBuf[sizeof(SoulLinkPayloadLinkSyncHeader) + sizeof(SoulLinkPair)];
            SoulLinkPayloadLinkSyncHeader exHdr = {0};
            SoulLinkPair exP = { 0u, 0u, 0x7777u, 200u, 0u, SL_PAIR_EXCESS_RELEASE, 0u };
            exHdr.linkRevision = 2u; exHdr.leaderTrainerId = 100u;
            exHdr.totalEntries = 1u; exHdr.startIndex = 0u; exHdr.count = 1u;
            exHdr.flags = SL_LINK_SYNC_FLAG_LAST_CHUNK | SL_LINK_SYNC_FLAG_INITIAL_LINK;
            memcpy(exBuf, &exHdr, sizeof(exHdr));
            memcpy(exBuf + sizeof(exHdr), &exP, sizeof(exP));
            SoulLink_HandleLinkSync(exBuf, sizeof(exBuf));
            assert(sSoulLinkState.pendingExcessCount == 1u);
            save.pc.boxes[0][2] = (BoxPokemon){ 0x7777u, 200u, 19u, 5, 0 };
            sSoulLinkState.gameplayActive = TRUE;
            sSoulLinkState.pendingBattleCatchCount = 2u;
            SoulLink_OnBattleEnded(&save);
            assert(sSoulLinkState.pendingBattleCatchCount == 0u);
            assert(save.pc.boxes[0][2].species == SPECIES_NONE);
            assert(sSoulLinkState.pendingExcessCount == 0u);
        }
    }
    return 0;
}
"""
        _compile_and_run(code, "cr_regressions")

    def test_flash_v1_mirror_migration_and_write_selection(self) -> None:
        """Exercise real ValidateExtraChunkWithLegacy + Read/WriteExtraSaveChunkNonFatal from src/save.c."""
        save_src = (ROOT / "src/save.c").read_text()
        soullink_src = (ROOT / "src/soullink.c").read_text()
        header = (ROOT / "include/soullink.h").read_text()
        types = header[header.index("#define SOULLINK_EXTRA") : header.index("void SoulLinkSave_Init")]
        runtime = soullink_src[soullink_src.index("typedef struct SoulLinkRuntimeState") : soullink_src.index("} SoulLinkRuntimeState;")]

        def _extract_fn(src: str, sig: str) -> str:
            start = src.index("\n" + sig)
            return src[start : src.index("\n}", start) + 2] + "\n"

        code = (
            r"""
#include <assert.h>
#include <string.h>
#include <stdint.h>
#include "constants/map_sections.h"
#include "constants/battle.h"
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int BOOL;
enum {
    FALSE = 0, TRUE = 1, PLAYER_NAME_LENGTH = 7, PARTY_SIZE = 6,
    SAVE_SECTOR_SIZE = 0x1000,
    LOAD_STATUS_IS_GOOD = 1, LOAD_STATUS_NOT_EXIST = 2, LOAD_STATUS_TOTAL_FAIL = 3,
    WRITE_STATUS_SUCCESS = 2, WRITE_STATUS_NEXT = 1, WRITE_STATUS_TOTAL_FAIL = 3
};
#define MI_CpuClear8(dst,n) memset(dst,0,n)
#define MI_CpuCopy8(src,dst,n) memcpy(dst,src,n)
#define Sys_SetSleepDisableFlag(x) ((void)(x))
#define Sys_ClearSleepDisableFlag(x) ((void)(x))
struct SaveArrayFooter { u32 magic; u32 saveno; u32 size; u16 idx; u16 crc; };
typedef struct SaveData { int dummy; } SaveData;
typedef u32 (*SAVESIZEFN)(void);
typedef struct ExtraSaveChunkHeader { int id; int sector; SAVESIZEFN sizeFunc; } ExtraSaveChunkHeader;
"""
            + types
            + runtime
            + r"""
} SoulLinkRuntimeState;
static SoulLinkRuntimeState sSoulLinkState;
u32 SoulLinkSave_sizeof(void) { return sizeof(SoulLinkSaveData); }
static const ExtraSaveChunkHeader gExtraSaveChunkHeaders[7] = {
    {0, 0, NULL}, {1, 0, NULL}, {2, 0, NULL}, {3, 0, NULL}, {4, 0, NULL}, {5, 0, NULL},
    { SOULLINK_EXTRA_SAVE_CHUNK_ID, 47, SoulLinkSave_sizeof }
};
static const int gNumExtraSaveChunkHeaders = 7;

static u8 gFlash[128 * SAVE_SECTOR_SIZE];
static int gWriteOrder[4];
static int gWriteOrderCount = 0;

static u16 simple_crc(const u8 *buf, u32 len) {
    u16 c = 0x1234u;
    u32 i;
    for (i = 0u; i < len; i++) c = (u16)((c * 33u) ^ buf[i]);
    return c;
}
static BOOL ValidateChunk(SaveData *s, void *buf, int idx, u32 dataSize) {
    struct SaveArrayFooter *f = (struct SaveArrayFooter *)((u8 *)buf + dataSize);
    (void)s;
    return f->magic == 0x20060623u && f->size == dataSize && f->idx == (u16)idx
        && f->crc == simple_crc((const u8 *)buf, dataSize);
}
static u32 SaveArray_GetFooterSaveNo(void *buf, u32 dataSize) {
    return ((struct SaveArrayFooter *)((u8 *)buf + dataSize))->saveno;
}
static void CreateChunkFooterWithSaveNo(void *buf, int idx, u32 dataSize, u32 saveno) {
    struct SaveArrayFooter *f = (struct SaveArrayFooter *)((u8 *)buf + dataSize);
    f->magic = 0x20060623u;
    f->saveno = saveno;
    f->size = dataSize;
    f->idx = (u16)idx;
    f->crc = simple_crc((const u8 *)buf, dataSize);
}
static int SaveCounterCompare(u32 a, u32 b) { return (a == b) ? 0 : ((a > b) ? 1 : -1); }
static BOOL FlashLoadChunkNonFatal(u32 offset, void *dst, u32 size) {
    memcpy(dst, gFlash + offset, size);
    return TRUE;
}
static BOOL FlashWriteChunkNonFatal(u32 offset, void *src, u32 size) {
    if (gWriteOrderCount < 4) gWriteOrder[gWriteOrderCount++] = (int)(offset / SAVE_SECTOR_SIZE);
    memcpy(gFlash + offset, src, size);
    return TRUE;
}
"""
            + _extract_fn(save_src, "static BOOL ValidateExtraChunkWithLegacy(")
            + _extract_fn(save_src, "int WriteExtraSaveChunkNonFatal(")
            + _extract_fn(save_src, "BOOL ReadExtraSaveChunkNonFatal(")
            + _extract_static_fn(soullink_src, "CopyValidatedSave")
            + r"""
int main(void) {
    SaveData save = {0};
    u8 outBuf[sizeof(SoulLinkSaveData) + sizeof(struct SaveArrayFooter)];
    u8 tmpBuf[sizeof(SoulLinkSaveData) + sizeof(struct SaveArrayFooter)];
    SoulLinkSaveData v1 = {0};
    int status = 0;

    memset(gFlash, 0xFF, sizeof(gFlash));
    v1.magic = SOULLINK_SAVE_MAGIC;
    v1.version = SOULLINK_SAVE_VERSION_V1;
    v1.localTrainerId = 0x11223344u;
    v1.partnerTrainerId = 0x55667788u;
    v1.localMonCount = 2u;

    /* Place a valid v1 chunk ONLY in mirror 0 (sector 47) with saveno=7; mirror 1 (sector 111) is blank */
    memcpy(gFlash + 47 * SAVE_SECTOR_SIZE, &v1, SOULLINK_SAVE_V1_SIZE);
    CreateChunkFooterWithSaveNo(gFlash + 47 * SAVE_SECTOR_SIZE, SOULLINK_EXTRA_SAVE_CHUNK_ID, SOULLINK_SAVE_V1_SIZE, 7u);

    /* ReadExtraSaveChunkNonFatal MUST validate the v1 footer on mirror 0, and CopyValidatedSave MUST migrate it to v2! */
    assert(ReadExtraSaveChunkNonFatal(&save, SOULLINK_EXTRA_SAVE_CHUNK_ID, outBuf, tmpBuf, sizeof(outBuf), &status));
    assert(status == LOAD_STATUS_IS_GOOD);
    SoulLink_CopyValidatedSave((const SoulLinkSaveData *)outBuf);
    assert(sSoulLinkState.save.version == SOULLINK_SAVE_VERSION);
    assert(sSoulLinkState.save.partnerTrainerId == 0x55667788u);
    assert(sSoulLinkState.save.localMonCount == 2u);
    assert(sSoulLinkState.save.pairCount == 0u);
    assert(sSoulLinkState.save.nextLinkId == 1u);

    /* First v2 WriteExtraSaveChunkNonFatal MUST write to mirror 1 (sector 111) FIRST, preserving v1 mirror 0! */
    memcpy(outBuf, &sSoulLinkState.save, sizeof(SoulLinkSaveData));
    assert(WriteExtraSaveChunkNonFatal(&save, SOULLINK_EXTRA_SAVE_CHUNK_ID, outBuf, tmpBuf, sizeof(outBuf)) == WRITE_STATUS_SUCCESS);
    assert(gWriteOrderCount == 2);
    assert(gWriteOrder[0] == 111 && gWriteOrder[1] == 47);
    assert(SaveArray_GetFooterSaveNo(gFlash + 111 * SAVE_SECTOR_SIZE, sizeof(SoulLinkSaveData)) == 8u);
    return 0;
}
"""
        )
        _compile_and_run(code, "flash_v1_migration")

    def test_linked_encounters_failed_deletes_partner_catch_and_extra_route_catches(self) -> None:
        source, _, _ = self._soullink_base_harness()
        code = (
            self._linking_and_actions_harness()
            + _extract_public_fn(
                source,
                "void SoulLink_OnWildBattleResult(SaveData *saveData, u16 mapSection, u32 battleType, int winFlag) {",
            )
            + r"""
int main(void) {
    SaveData save = {0};
    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.initialized = TRUE;
    sSoulLinkState.saveLoaded = TRUE;
    sSoulLinkState.gameplayActive = TRUE;
    sSoulLinkState.partnerOnline = TRUE;
    sSoulLinkState.partnerSnapshotCommitted = TRUE;
    sSoulLinkState.partnerEncounterSyncCommitted = TRUE;
    sSoulLinkState.partnerCapFlags = SL_CAP_LINK_SYNC | SL_CAP_ENCOUNTER_SYNC | SL_CAP_PARTY_SYNC;
    sSoulLinkState.save.localTrainerId = 100u;   /* Leader */
    sSoulLinkState.save.partnerTrainerId = 200u; /* Follower */
    sSoulLinkState.localRuleFlags = SL_RULE_LINKED_ENCOUNTERS;
    sSoulLinkState.save.effectiveRuleFlags = SL_RULE_LINKED_ENCOUNTERS;

    /* 0. Bug-Catching Contest must NOT mark MAPSEC_NATIONAL_PARK at battle copyback */
    SoulLink_OnWildBattleResult(&save, MAPSEC_NATIONAL_PARK, BATTLE_TYPE_BUG_CONTEST, BATTLE_OUTCOME_MON_CAUGHT);
    assert(SoulLink_GetEncounterState(sSoulLinkState.save.localEncounters, MAPSEC_NATIONAL_PARK) == SL_ENC_UNVISITED);

    /* 1. Starters (non-wild, localEncounters stays UNVISITED) pair normally! */
    {
        Pokemon p = {0};
        SoulLinkMonRecord lm = {0}, pm = {0};
        p.box.personality = 0x101u; p.box.otId = 100u; p.box.species = 152u; p.box.level = 5u;
        p.hp = 20u; p.maxHp = 20u;
        Party_AddMon(&save.party, &p);
        lm.personality = 0x101u; lm.otId = 100u; lm.species = 152u; lm.metLocation = MAPSEC_NEW_BARK_TOWN;
        lm.hp = 20u; lm.maxHp = 20u; lm.level = 5u; lm.location = SL_LOC_PARTY;
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &lm);

        pm.personality = 0x201u; pm.otId = 200u; pm.species = 155u; pm.metLocation = MAPSEC_NEW_BARK_TOWN;
        pm.hp = 20u; pm.maxHp = 20u; pm.level = 5u; pm.location = SL_LOC_PARTY;
        SoulLink_UpsertMon(sSoulLinkState.save.partnerMons, &sSoulLinkState.save.partnerMonCount, &pm);

        SoulLink_EvaluateLinks();
        assert(sSoulLinkState.save.pairCount == 1u);
        assert(sSoulLinkState.save.pairs[0].localPersonality == 0x101u);
        assert(sSoulLinkState.save.pairs[0].partnerPersonality == 0x201u);
    }

    /* 2. Local catches on Route 29; partner catches on Route 30 -> must NOT cross-pair! */
    {
        Pokemon p = {0};
        SoulLinkMonRecord lm = {0}, pm = {0};
        p.box.personality = 0x129u; p.box.otId = 100u; p.box.species = 16u; p.box.level = 3u;
        p.hp = 15u; p.maxHp = 15u;
        Party_AddMon(&save.party, &p);
        lm.personality = 0x129u; lm.otId = 100u; lm.species = 16u; lm.metLocation = MAPSEC_ROUTE_29;
        lm.hp = 15u; lm.maxHp = 15u; lm.level = 3u; lm.location = SL_LOC_PARTY;
        lm.flags = SL_MON_FLAG_WILD_ENCOUNTER;
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &lm);
        SoulLink_OnWildBattleResult(&save, MAPSEC_ROUTE_29, BATTLE_TYPE_NONE, BATTLE_OUTCOME_MON_CAUGHT);
        assert(SoulLink_GetEncounterState(sSoulLinkState.save.localEncounters, MAPSEC_ROUTE_29) == SL_ENC_CAUGHT);

        pm.personality = 0x230u; pm.otId = 200u; pm.species = 19u; pm.metLocation = MAPSEC_ROUTE_30;
        pm.hp = 15u; pm.maxHp = 15u; pm.level = 3u; pm.location = SL_LOC_PARTY;
        pm.flags = SL_MON_FLAG_WILD_ENCOUNTER;
        SoulLink_UpsertMon(sSoulLinkState.save.partnerMons, &sSoulLinkState.save.partnerMonCount, &pm);
        SoulLink_SetEncounterState(sSoulLinkState.save.partnerEncounters, MAPSEC_ROUTE_30, SL_ENC_CAUGHT);

        SoulLink_EvaluateLinks();
        assert(sSoulLinkState.save.pairCount == 1u); /* Still only starters! */
    }

    /* 2b. Traded/gift mon with Route 29 metLocation (no SL_MON_FLAG_WILD_ENCOUNTER) must NOT be deleted on Route 29 fail */
    {
        Pokemon p = {0};
        SoulLinkMonRecord gift = {0};
        p.box.personality = 0x929u; p.box.otId = 999u; p.box.species = 175u; p.box.level = 5u;
        p.hp = 20u; p.maxHp = 20u;
        Party_AddMon(&save.party, &p);
        gift.personality = 0x929u; gift.otId = 999u; gift.species = 175u; gift.metLocation = MAPSEC_ROUTE_29;
        gift.hp = 20u; gift.maxHp = 20u; gift.level = 5u; gift.location = SL_LOC_PARTY;
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &gift);
    }

    /* 3. Partner fails Route 29 (fled/KO) -> SL_EV_ENCOUNTER_FAILED deletes ONLY the wild Route 29 catch, not gift! */
    {
        SoulLinkPayloadMonEvent ev = {0};
        ev.eventSeq = 1u;
        ev.eventType = SL_EV_ENCOUNTER_FAILED;
        ev.revision = 10u;
        ev.mon.metLocation = MAPSEC_ROUTE_29;
        SoulLink_HandleMonEvent((const u8 *)&ev, sizeof(ev));
        assert(SoulLink_GetEncounterState(sSoulLinkState.save.partnerEncounters, MAPSEC_ROUTE_29) == SL_ENC_FAILED);
        assert((sSoulLinkState.save.localMons[1].flags & SL_MON_FLAG_PENDING_RELEASE) != 0u);
        assert((sSoulLinkState.save.localMons[2].flags & SL_MON_FLAG_PENDING_RELEASE) == 0u);

        SoulLink_ProcessPendingActions(&save);
        assert(Party_GetCount(&save.party) == 2); /* Starter + gift survive; Route 29 Pidgey deleted! */
        assert(save.party.mons[0].box.personality == 0x101u);
        assert(save.party.mons[1].box.personality == 0x929u);
    }

    /* 4. Local catches on Route 30 -> now both caught Route 30 -> paired! */
    {
        Pokemon p = {0};
        SoulLinkMonRecord lm = {0};
        p.box.personality = 0x130u; p.box.otId = 100u; p.box.species = 161u; p.box.level = 4u;
        p.hp = 16u; p.maxHp = 16u;
        Party_AddMon(&save.party, &p);
        lm.personality = 0x130u; lm.otId = 100u; lm.species = 161u; lm.metLocation = MAPSEC_ROUTE_30;
        lm.hp = 16u; lm.maxHp = 16u; lm.level = 4u; lm.location = SL_LOC_PARTY;
        lm.flags = SL_MON_FLAG_WILD_ENCOUNTER;
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &lm);
        SoulLink_OnWildBattleResult(&save, MAPSEC_ROUTE_30, BATTLE_TYPE_NONE, BATTLE_OUTCOME_MON_CAUGHT);

        assert(sSoulLinkState.save.pairCount == 2u);
        assert(sSoulLinkState.save.pairs[1].localPersonality == 0x130u);
        assert(sSoulLinkState.save.pairs[1].partnerPersonality == 0x230u);
    }

    /* 5. Extra catch on Route 30 with delete_extra_route_catches = OFF -> pairs via queue (with gift already in queue first)! */
    {
        SoulLinkMonRecord lm = {0}, pm = {0};
        lm.personality = 0x131u; lm.otId = 100u; lm.species = 163u; lm.metLocation = MAPSEC_ROUTE_30;
        lm.hp = 18u; lm.maxHp = 18u; lm.level = 4u; lm.location = SL_LOC_PC_BOX;
        lm.flags = SL_MON_FLAG_EXTRA_ROUTE_CATCH;
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &lm);

        pm.personality = 0x231u; pm.otId = 200u; pm.species = 165u; pm.metLocation = MAPSEC_ROUTE_31;
        pm.hp = 18u; pm.maxHp = 18u; pm.level = 4u; pm.location = SL_LOC_PC_BOX;
        pm.flags = SL_MON_FLAG_EXTRA_ROUTE_CATCH;
        SoulLink_UpsertMon(sSoulLinkState.save.partnerMons, &sSoulLinkState.save.partnerMonCount, &pm);

        SoulLink_EvaluateLinks();
        assert(sSoulLinkState.save.pairCount == 3u);
    }

    /* 6. Extra catch on Route 30 with delete_extra_route_catches = ON -> auto-deleted! */
    {
        Pokemon p = {0};
        SoulLinkMonRecord lm = {0};
        sSoulLinkState.localRuleFlags = SL_RULE_LINKED_ENCOUNTERS | SL_RULE_DELETE_EXTRA;
        sSoulLinkState.save.effectiveRuleFlags = sSoulLinkState.localRuleFlags;

        p.box.personality = 0x132u; p.box.otId = 100u; p.box.species = 10u; p.box.level = 3u;
        p.hp = 14u; p.maxHp = 14u;
        Party_AddMon(&save.party, &p);
        lm.personality = 0x132u; lm.otId = 100u; lm.species = 10u; lm.metLocation = MAPSEC_ROUTE_30;
        lm.hp = 14u; lm.maxHp = 14u; lm.level = 3u; lm.location = SL_LOC_PARTY;
        lm.flags = SL_MON_FLAG_EXTRA_ROUTE_CATCH;
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &lm);

        SoulLink_EvaluateLinks();
        SoulLink_ProcessPendingActions(&save);
        assert(Party_GetCount(&save.party) == 3); /* 0x132u deleted; starter, gift, Route 30 remain! */
    }

    /* 7. Encounter rewind flag replaces partner FAILED with UNVISITED AND cancels deferred PENDING_RELEASE */
    {
        SoulLinkPayloadEncounterSync enc = {0};
        SoulLinkMonRecord deferred = {0};
        deferred.personality = 0x777u; deferred.otId = 100u; deferred.species = 21u;
        deferred.metLocation = MAPSEC_ROUTE_29; deferred.hp = 15u; deferred.maxHp = 15u;
        deferred.level = 4u; deferred.location = SL_LOC_PC_BOX;
        deferred.flags = SL_MON_FLAG_WILD_ENCOUNTER | SL_MON_FLAG_PENDING_RELEASE;
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &deferred);

        sSoulLinkState.save.flags |= SL_SAVE_FLAG_ENCOUNTER_REWIND_PENDING;
        sSoulLinkState.save.flags &= (u16)~SL_SAVE_FLAG_PARTNER_REWIND_PENDING;
        enc.encounterRevision = 1u;
        enc.ruleFlags = sSoulLinkState.save.effectiveRuleFlags;
        SoulLink_HandleEncounterSync((const u8 *)&enc, sizeof(enc));
        assert((sSoulLinkState.save.flags & SL_SAVE_FLAG_ENCOUNTER_REWIND_PENDING) == 0u);
        assert(SoulLink_GetEncounterState(sSoulLinkState.save.partnerEncounters, MAPSEC_ROUTE_29) == SL_ENC_UNVISITED);
        {
            int idx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, 0x777u, 100u);
            assert(idx >= 0);
            assert((sSoulLinkState.save.localMons[idx].flags & SL_MON_FLAG_PENDING_RELEASE) == 0u);
        }
    }

    /* 8. Partner lacking SL_CAP_ENCOUNTER_SYNC must NOT run linked-encounter pairing */
    {
        u16 prevPairs = sSoulLinkState.save.pairCount;
        SoulLinkMonRecord pm = {0};
        sSoulLinkState.partnerCapFlags = SL_CAP_LINK_SYNC; /* No SL_CAP_ENCOUNTER_SYNC */
        pm.personality = 0x888u; pm.otId = 200u; pm.species = 25u; pm.metLocation = MAPSEC_ROUTE_29;
        pm.hp = 15u; pm.maxHp = 15u; pm.level = 4u; pm.location = SL_LOC_PC_BOX;
        SoulLink_UpsertMon(sSoulLinkState.save.partnerMons, &sSoulLinkState.save.partnerMonCount, &pm);
        SoulLink_EvaluateLinks();
        assert(sSoulLinkState.save.pairCount == prevPairs);
    }
    return 0;
}
"""
        )
        _compile_and_run(code, "linked_encounters")

    def test_linked_party_sync_withdraw_deposit_and_full_party_swap(self) -> None:
        code = (
            self._linking_and_actions_harness()
            + r"""
int main(void) {
    SaveData save = {0};
    u32 i;
    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.initialized = TRUE;
    sSoulLinkState.saveLoaded = TRUE;
    sSoulLinkState.gameplayActive = TRUE;
    sSoulLinkState.partnerOnline = TRUE;
    sSoulLinkState.partnerSnapshotCommitted = TRUE;
    sSoulLinkState.partnerCapFlags = SL_CAP_LINK_SYNC | SL_CAP_PARTY_SYNC;
    sSoulLinkState.save.localTrainerId = 200u;   /* Follower */
    sSoulLinkState.save.partnerTrainerId = 100u; /* Leader */
    sSoulLinkState.localRuleFlags = SL_RULE_LINKED_PARTY;
    sSoulLinkState.save.effectiveRuleFlags = SL_RULE_LINKED_PARTY;

    /* Put 7 linked pairs: linkId 1..6 in Party, linkId 7 in PC Box 0 slot 0 */
    for (i = 0u; i < 7u; i++) {
        SoulLinkPair *pair = &sSoulLinkState.save.pairs[sSoulLinkState.save.pairCount++];
        SoulLinkMonRecord rec = {0};
        pair->localPersonality = 0x500u + i;
        pair->localOtId = 200u;
        pair->partnerPersonality = 0x600u + i;
        pair->partnerOtId = 100u;
        pair->linkId = (u16)(i + 1u);
        pair->state = SL_PAIR_ACTIVE;

        rec.personality = pair->localPersonality;
        rec.otId = 200u;
        rec.species = (u16)(10u + i);
        rec.hp = 20u; rec.maxHp = 20u; rec.level = 10u;

        if (i < 6u) {
            Pokemon p = {0};
            p.box.personality = rec.personality; p.box.otId = 200u; p.box.species = rec.species; p.box.level = 10u;
            p.hp = 20u; p.maxHp = 20u;
            Party_AddMon(&save.party, &p);
            rec.location = SL_LOC_PARTY;
            rec.slotIdx = (u8)i;
        } else {
            BoxPokemon bp = {0};
            bp.personality = rec.personality; bp.otId = 200u; bp.species = rec.species; bp.level = 10u;
            PCStorage_PlaceMonInBoxByIndexPair(&save.pc, 0u, 0u, &bp);
            rec.location = SL_LOC_PC_BOX;
            rec.boxIdx = 0u;
            rec.slotIdx = 0u;
        }
        SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
    }
    assert(Party_GetCount(&save.party) == 6);

    /* 1. Partner swaps linkId 6 out for linkId 7 in a full 6/6 party! */
    {
        SoulLinkPayloadPartySync pkt = {0};
        pkt.partySyncRevision = 1u;
        pkt.originTrainerId = 100u;
        pkt.activeLinkCount = 6u;
        pkt.activeLinkIds[0] = 1u;
        pkt.activeLinkIds[1] = 2u;
        pkt.activeLinkIds[2] = 3u;
        pkt.activeLinkIds[3] = 4u;
        pkt.activeLinkIds[4] = 5u;
        pkt.activeLinkIds[5] = 7u;
        SoulLink_HandlePartySync((const u8 *)&pkt, sizeof(pkt));
        SoulLink_ProcessPendingActions(&save);

        assert(Party_GetCount(&save.party) == 6);
        assert(SoulLink_FindLocalMonInParty(&save.party, 0x506u, 200u, NULL)); /* linkId 7 in Party */
        assert(!SoulLink_FindLocalMonInParty(&save.party, 0x505u, 200u, NULL)); /* linkId 6 moved to PC */
        assert(SoulLink_FindLocalMonInPC(&save.pc, 0x505u, 200u, NULL, NULL));
        assert(!sSoulLinkState.desiredPartyApplyPending);
    }

    /* 2. Partner deposits linkIds 2..5 and 7, leaving only linkId 1 in Party */
    {
        SoulLinkPayloadPartySync pkt = {0};
        pkt.partySyncRevision = 2u;
        pkt.originTrainerId = 100u;
        pkt.activeLinkCount = 1u;
        pkt.activeLinkIds[0] = 1u;
        SoulLink_HandlePartySync((const u8 *)&pkt, sizeof(pkt));
        SoulLink_ProcessPendingActions(&save);

        assert(Party_GetCount(&save.party) == 1);
        assert(save.party.mons[0].box.personality == 0x500u);
    }

    /* 3. Partner withdraws linkId 6 from PC -> Follower automatically withdraws linkId 6! */
    {
        SoulLinkPayloadPartySync pkt = {0};
        pkt.partySyncRevision = 3u;
        pkt.originTrainerId = 100u;
        pkt.activeLinkCount = 2u;
        pkt.activeLinkIds[0] = 1u;
        pkt.activeLinkIds[1] = 6u;
        SoulLink_HandlePartySync((const u8 *)&pkt, sizeof(pkt));
        SoulLink_ProcessPendingActions(&save);

        assert(Party_GetCount(&save.party) == 2);
        assert(SoulLink_FindLocalMonInParty(&save.party, 0x505u, 200u, NULL));
        assert(!SoulLink_FindLocalMonInPC(&save.pc, 0x505u, 200u, NULL, NULL));
    }

    /* 4. Empty activeLinkCount with 1 usable mon + 1 egg must NEVER deposit the last usable mon! */
    {
        Pokemon egg = {0};
        SoulLinkPayloadPartySync pkt = {0};
        egg.box.personality = 0x999u; egg.box.otId = 200u; egg.box.species = 175u; egg.box.level = 1u; egg.box.isEgg = 1u;
        egg.hp = 10u; egg.maxHp = 10u;
        Party_AddMon(&save.party, &egg);
        assert(Party_GetCount(&save.party) == 3);

        pkt.partySyncRevision = 4u;
        pkt.originTrainerId = 100u;
        pkt.activeLinkCount = 0u;
        SoulLink_HandlePartySync((const u8 *)&pkt, sizeof(pkt));
        SoulLink_ProcessPendingActions(&save);

        /* linkId 6 deposited, linkId 1 kept as last usable mon alongside the egg, and stays pending! */
        assert(Party_GetCount(&save.party) == 2);
        assert(SoulLink_CountUsablePartyMons(&save.party, -1) == 1);
        assert(sSoulLinkState.desiredPartyApplyPending);

        /* Adding another unpaired usable mon unblocks the deferred deposit of linkId 1! */
        {
            Pokemon unlinked = {0};
            unlinked.box.personality = 0xAAAu; unlinked.box.otId = 200u; unlinked.box.species = 16u; unlinked.box.level = 5u;
            unlinked.hp = 20u; unlinked.maxHp = 20u;
            Party_AddMon(&save.party, &unlinked);
            SoulLink_ProcessPendingActions(&save);
            assert(!SoulLink_FindLocalMonInParty(&save.party, 0x500u, 200u, NULL));
            assert(SoulLink_FindLocalMonInPC(&save.pc, 0x500u, 200u, NULL, NULL));
            assert(!sSoulLinkState.desiredPartyApplyPending);
        }
    }

    /* 5. Unknown linkId in PARTY_SYNC stays pending and does NOT deposit existing mons */
    {
        SoulLinkPayloadPartySync pkt = {0};
        pkt.partySyncRevision = 5u;
        pkt.originTrainerId = 100u;
        pkt.activeLinkCount = 1u;
        pkt.activeLinkIds[0] = 99u; /* Not yet in save.pairs */
        SoulLink_HandlePartySync((const u8 *)&pkt, sizeof(pkt));
        SoulLink_ProcessPendingActions(&save);

        assert(sSoulLinkState.desiredPartyApplyPending);
        assert(Party_GetCount(&save.party) == 2);
    }

    /* 6. Superseded desiredPartySyncRev is discarded without mutating party */
    {
        sSoulLinkState.save.partySyncRevision = 6u;
        SoulLink_ProcessPendingActions(&save);
        assert(!sSoulLinkState.desiredPartyApplyPending);
    }
    return 0;
}
"""
        )
        _compile_and_run(code, "linked_party_sync")

    def test_save_v3_to_v4_migration_and_randomizer_sync(self) -> None:
        """V3->V4 save migration (including Flash footer validation) and RANDOMIZER_SYNC edge cases."""
        source, types, runtime = self._soullink_base_harness()
        save_c = (ROOT / "src/save.c").read_text()
        validate_fn = save_c[
            save_c.index("static BOOL ValidateExtraChunkWithLegacy(") : save_c.index(
                "\n}\n", save_c.index("static BOOL ValidateExtraChunkWithLegacy(")
            )
            + 3
        ]
        code = (
            r"""
#include <assert.h>
#include <string.h>
#include <stdint.h>
#include "constants/map_sections.h"
#include "constants/battle.h"
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
typedef int BOOL, SaveData;
enum {FALSE, TRUE, PLAYER_NAME_LENGTH=7, PARTY_SIZE=6, SPECIES_NONE=0};
#define MI_CpuClear8(dst,n) memset(dst,0,n)
#define MI_CpuCopy8(src,dst,n) memcpy(dst,src,n)
#define SoulLink_MarkDirty() do { sSoulLinkState.saveDirty = TRUE; } while (0)
"""
            + types
            + runtime
            + r"""
} SoulLinkRuntimeState;
static SoulLinkRuntimeState sSoulLinkState;
static u8 gLastSentType = 0;
static SoulLinkPayloadRandomizerSync gLastRandPkt;
static int gRandSentCount = 0;
static u32 gMockValidChunkSize = 0u;
static u32 gMockValidSaveNo = 0u;

static BOOL ValidateChunk(SaveData *saveData, void *buf, int idx, u32 size) {
    (void)saveData; (void)buf; (void)idx;
    return size == gMockValidChunkSize;
}

static u32 SaveArray_GetFooterSaveNo(void *buf, u32 size) {
    (void)buf; (void)size;
    return gMockValidSaveNo;
}

static BOOL SoulLinkTransport_SendPacket(u8 type, u8 flags, u16 seq, const void *payload, u16 len) {
    (void)flags; (void)seq;
    gLastSentType = type;
    if (type == SL_PKT_RANDOMIZER_SYNC && len == sizeof(SoulLinkPayloadRandomizerSync)) {
        memcpy(&gLastRandPkt, payload, sizeof(gLastRandPkt));
        gRandSentCount++;
    }
    return TRUE;
}
"""
            + validate_fn
            + "\n"
        )
        for name in (
            "AllocTxSeq",
            "IsLinkLeader",
            "SendRandomizerSync",
            "HandleRandomizerSync",
            "CopyValidatedSave",
        ):
            code += _extract_static_fn(source, name)
        code += _extract_public_fn(source, "void SoulLinkSave_Init(SoulLinkSaveData *data)")
        code += _extract_public_fn(source, "u32 SoulLink_GetRandomizerSeed(void)")
        code += _extract_public_fn(source, "u16 SoulLink_GetRandomizerFlags(void)")
        code += r"""
int main(void) {
    /* 1. Flash footer validation accepts V3-sized SoulLink chunks under V4 currentSize */
    {
        u8 dummyBuf[16] = {0};
        u32 saveno = 0u;
        gMockValidChunkSize = SOULLINK_SAVE_V3_SIZE;
        gMockValidSaveNo = 42u;
        assert(ValidateExtraChunkWithLegacy(NULL, dummyBuf, SOULLINK_EXTRA_SAVE_CHUNK_ID, sizeof(SoulLinkSaveData), &saveno) == TRUE);
        assert(saveno == 42u);
    }

    /* 2. V3 -> V4 migration initializes default randomizer flags and zero seed */
    {
        SoulLinkSaveData v3 = {0};
        v3.magic = SOULLINK_SAVE_MAGIC;
        v3.version = SOULLINK_SAVE_VERSION_V3;
        v3.localTrainerId = 100u;
        v3.localNextEventSeq = 5u;
        v3.nextLinkId = 3u;
        v3.effectiveRuleFlags = SL_RULE_LINKED_ENCOUNTERS;
        SoulLink_CopyValidatedSave(&v3);
        assert(sSoulLinkState.save.version == SOULLINK_SAVE_VERSION);
        assert(sSoulLinkState.save.randomizerSeed == 0u);
        assert(sSoulLinkState.save.randomizerFlags == RAND_FLAGS_DEFAULT);
        assert((sSoulLinkState.save.reservedV4 & SL_SAVE_V4_FLAG_ITEMS_INIT) != 0u);
        assert(sSoulLinkState.save.effectiveRuleFlags == SL_RULE_LINKED_ENCOUNTERS);
    }

    /* 2b. Pre-feature V4 save upgrades to enable RAND_FLAG_ITEMS; explicit opt-out is preserved */
    {
        SoulLinkSaveData preV4 = {0};
        SoulLinkSaveData optOutV4 = {0};

        preV4.magic = SOULLINK_SAVE_MAGIC;
        preV4.version = SOULLINK_SAVE_VERSION;
        preV4.localTrainerId = 100u;
        preV4.randomizerFlags = (u16)(RAND_FLAG_SIMILAR_STRENGTH | RAND_FLAG_MIN_CATCH_RATE | RAND_FLAG_SYNC_SEED);
        preV4.reservedV4 = 0u;
        SoulLink_CopyValidatedSave(&preV4);
        assert((sSoulLinkState.save.randomizerFlags & RAND_FLAG_ITEMS) != 0u);
        assert((sSoulLinkState.save.reservedV4 & SL_SAVE_V4_FLAG_ITEMS_INIT) != 0u);

        optOutV4 = preV4;
        optOutV4.reservedV4 = SL_SAVE_V4_FLAG_ITEMS_INIT;
        SoulLink_CopyValidatedSave(&optOutV4);
        assert((sSoulLinkState.save.randomizerFlags & RAND_FLAG_ITEMS) == 0u);
        assert((sSoulLinkState.save.reservedV4 & SL_SAVE_V4_FLAG_ITEMS_INIT) != 0u);
    }

    /* 3. Bridge local config (originTrainerId == 0) updates leader seed/flags and triggers sync */
    {
        SoulLinkPayloadRandomizerSync bridgeCfg = {0};
        sSoulLinkState.initialized = TRUE;
        sSoulLinkState.partnerOnline = 1u;
        sSoulLinkState.save.localTrainerId = 100u;
        sSoulLinkState.save.partnerTrainerId = 200u; /* local < partner => leader */
        bridgeCfg.randomizerSeed = 0x1234ABCDu;
        bridgeCfg.randomizerFlags = (u16)(RAND_FLAG_SIMILAR_STRENGTH | RAND_FLAG_BAN_LEGENDARIES | RAND_FLAG_SYNC_SEED);
        bridgeCfg.originTrainerId = 0u;
        SoulLink_HandleRandomizerSync((const u8 *)&bridgeCfg, sizeof(bridgeCfg));

        assert(SoulLink_GetRandomizerSeed() == 0x1234ABCDu);
        assert(SoulLink_GetRandomizerFlags() == bridgeCfg.randomizerFlags);
        assert(sSoulLinkState.randomizerSyncPending == TRUE);

        assert(SoulLink_SendRandomizerSync() == TRUE);
        assert(gRandSentCount == 1);
        assert(gLastSentType == SL_PKT_RANDOMIZER_SYNC);
        assert(gLastRandPkt.randomizerSeed == 0x1234ABCDu);
        assert(gLastRandPkt.randomizerFlags == bridgeCfg.randomizerFlags);
        assert(gLastRandPkt.originTrainerId == 100u);

        /* Explicit seed = 0 from bridge clears persisted seed to restore Trainer ID fallback */
        bridgeCfg.randomizerSeed = 0u;
        SoulLink_HandleRandomizerSync((const u8 *)&bridgeCfg, sizeof(bridgeCfg));
        assert(SoulLink_GetRandomizerSeed() == 0u);
    }

    /* 4. Partner caches local seed 999, adopts leader seed, then restores 999 when sync_seed turns OFF */
    {
        SoulLinkPayloadRandomizerSync localBridge = {0};
        SoulLinkPayloadRandomizerSync indep = {0};
        SoulLinkSave_Init(&sSoulLinkState.save);
        sSoulLinkState.localRandomizerConfigured = FALSE;
        sSoulLinkState.localRandomizerSeed = 0u;
        sSoulLinkState.save.localTrainerId = 200u;
        sSoulLinkState.save.partnerTrainerId = 100u; /* local > partner => non-leader */

        /* Bridge sets local seed 999 while partner is online */
        localBridge.randomizerSeed = 999u;
        localBridge.randomizerFlags = RAND_FLAGS_DEFAULT;
        localBridge.originTrainerId = 0u;
        SoulLink_HandleRandomizerSync((const u8 *)&localBridge, sizeof(localBridge));
        assert(sSoulLinkState.localRandomizerSeed == 999u);

        /* Leader syncs seed 0x1234ABCD with SYNC_SEED enabled */
        SoulLink_HandleRandomizerSync((const u8 *)&gLastRandPkt, sizeof(gLastRandPkt));
        assert(SoulLink_GetRandomizerSeed() == 0x1234ABCDu);
        assert(SoulLink_GetRandomizerFlags() == gLastRandPkt.randomizerFlags);

        /* Leader disables SYNC_SEED -> follower restores cached local seed 999 */
        indep.randomizerSeed = 0x11112222u;
        indep.randomizerFlags = RAND_FLAG_MIN_CATCH_RATE; /* sync_seed OFF */
        indep.originTrainerId = 100u;
        SoulLink_HandleRandomizerSync((const u8 *)&indep, sizeof(indep));
        assert(SoulLink_GetRandomizerSeed() == 999u);
        assert(SoulLink_GetRandomizerFlags() == RAND_FLAG_MIN_CATCH_RATE);
    }
    return 0;
}
"""
        _compile_and_run(code, "save_v3_v4_randomizer_sync")

    def test_field_item_randomizer(self) -> None:
        rand_header = (ROOT / "include/randomizer.h").read_text()
        rand_source = (ROOT / "src/randomizer.c").read_text()
        ctx_enum = rand_header[
            rand_header.index("typedef enum RandomizerContext") : rand_header.index("#define RAND_MIN_CATCH_RATE_FLOOR")
        ]

        def extract_rand(signature: str) -> str:
            start = rand_source.index("\n" + signature)
            return rand_source[start : rand_source.index("\n}", start) + 2] + "\n"

        rand_fns = (
            extract_rand("static u32 Randomizer_Hash32(")
            + extract_rand("static u32 Randomizer_ComputeHash(")
            + extract_rand("BOOL Randomizer_IsItemsEnabled(")
            + extract_rand("static BOOL Randomizer_IsFieldItemProtected(")
            + extract_rand("static BOOL Randomizer_IsFieldItemCandidateAllowed(")
            + extract_rand("static void Randomizer_EnsureFieldItemPool(")
            + extract_rand("u16 Randomizer_MapFieldItem(")
        )

        # 1. With SOULLINK_RANDOMIZER_ITEMS enabled
        code_on = (
            r"""
#include <assert.h>
#include <stdint.h>
#include "constants/items.h"
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int BOOL;
enum { FALSE = 0, TRUE = 1 };
#define RAND_FLAG_ITEMS 0x0020u
#define SOULLINK_RANDOMIZER_ITEMS 1
static u16 gFlags = RAND_FLAG_ITEMS;
static u16 Randomizer_GetFlags(void) { return gFlags; }
static u16 sFieldItemPool[ITEMS_COUNT];
static u16 sFieldItemPoolCount = 0u;
static BOOL sFieldItemPoolReady = FALSE;
"""
            + ctx_enum
            + rand_fns
            + r"""
int main(void) {
    u32 idx;
    u16 firstRoll;
    u16 diffCount = 0u;

    /* Respects runtime RAND_FLAG_ITEMS */
    assert(Randomizer_IsItemsEnabled() == TRUE);
    gFlags = 0u;
    assert(Randomizer_IsItemsEnabled() == FALSE);
    assert(Randomizer_MapFieldItem(0x12345678u, RAND_CTX_ITEM_BALL, 0u, ITEM_POTION) == ITEM_POTION);
    gFlags = RAND_FLAG_ITEMS;
    assert(Randomizer_IsItemsEnabled() == TRUE);

    /* Never randomizes HMs (including HM07 Waterfall) or Key Items (including Coin Case) */
    for (idx = ITEM_HM01; idx <= ITEM_HM08; idx++) {
        assert(Randomizer_MapFieldItem(0x12345678u, RAND_CTX_ITEM_BALL, idx, (u16)idx) == (u16)idx);
    }
    assert(Randomizer_MapFieldItem(0x12345678u, RAND_CTX_ITEM_BALL, 58u, ITEM_COIN_CASE) == ITEM_COIN_CASE);
    assert(Randomizer_MapFieldItem(0x12345678u, RAND_CTX_HIDDEN_ITEM, 10u, ITEM_EXPLORER_KIT) == ITEM_EXPLORER_KIT);
    assert(Randomizer_MapFieldItem(0x12345678u, RAND_CTX_ITEM_BALL, 0u, ITEM_NONE) == ITEM_NONE);

    /* Deterministic for identical inputs */
    firstRoll = Randomizer_MapFieldItem(0xCAFEBABEu, RAND_CTX_ITEM_BALL, 0u, ITEM_POTION);
    assert(firstRoll == Randomizer_MapFieldItem(0xCAFEBABEu, RAND_CTX_ITEM_BALL, 0u, ITEM_POTION));

    /* All rolled items across item balls and hidden items are valid, safe, and exclude Mail/unused/HM/Key/minigame balls */
    for (idx = 0u; idx < 300u; idx++) {
        u16 ballItem = Randomizer_MapFieldItem(0xCAFEBABEu, RAND_CTX_ITEM_BALL, idx, ITEM_POTION);
        u16 hiddenItem = Randomizer_MapFieldItem(0xCAFEBABEu, RAND_CTX_HIDDEN_ITEM, idx, ITEM_NUGGET);
        u16 pair[2] = { ballItem, hiddenItem };
        int k;
        if (ballItem != firstRoll) {
            diffCount++;
        }
        for (k = 0; k < 2; k++) {
            u16 it = pair[k];
            assert(it >= ITEM_MIN && it <= ITEM_MAX);
            assert(it != ITEM_SAFARI_BALL && it != ITEM_CHERISH_BALL);
            assert(it != ITEM_SPORT_BALL && it != ITEM_PARK_BALL);
            assert(it != ITEM_ODD_KEYSTONE && it != ITEM_GRISEOUS_ORB);
            assert(!(it >= ITEM_UNUSED_113 && it <= ITEM_UNUSED_134));
            assert(!(it >= ITEM_GRASS_MAIL && it <= ITEM_BRICK_MAIL));
            assert(!(it >= ITEM_HM01 && it <= ITEM_HM08));
            if (it >= ITEM_EXPLORER_KIT) {
                assert((it >= ITEM_FAST_BALL && it <= ITEM_MOON_BALL) || it == ITEM_RAGECANDYBAR);
            }
        }
    }
    assert(diffCount > 100u);
    assert(sFieldItemPoolCount == 389u);
    return 0;
}
"""
        )
        _compile_and_run(code_on, "field_item_randomizer_on")

        # 2. Without SOULLINK_RANDOMIZER_ITEMS, always disabled even when RAND_FLAG_ITEMS is set
        code_off = (
            r"""
#include <assert.h>
#include <stdint.h>
#include "constants/items.h"
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int BOOL;
enum { FALSE = 0, TRUE = 1 };
#define RAND_FLAG_ITEMS 0x0020u
static u16 Randomizer_GetFlags(void) { return RAND_FLAG_ITEMS; }
static u16 sFieldItemPool[ITEMS_COUNT];
static u16 sFieldItemPoolCount = 0u;
static BOOL sFieldItemPoolReady = FALSE;
"""
            + ctx_enum
            + rand_fns
            + r"""
int main(void) {
    assert(Randomizer_IsItemsEnabled() == FALSE);
    assert(Randomizer_MapFieldItem(0xCAFEBABEu, RAND_CTX_ITEM_BALL, 0u, ITEM_POTION) == ITEM_POTION);
    assert(Randomizer_MapFieldItem(0xCAFEBABEu, RAND_CTX_HIDDEN_ITEM, 1u, ITEM_NUGGET) == ITEM_NUGGET);
    return 0;
}
"""
        )
        _compile_and_run(code_off, "field_item_randomizer_off")

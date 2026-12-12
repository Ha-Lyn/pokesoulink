"""Exercise the ROM sequence handlers with host cc and an in-memory transport."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("cc"), "requires a host C compiler")
class RomSyncTest(unittest.TestCase):
    def test_snapshot_and_replacement(self):
        header = (ROOT / "include/soullink.h").read_text()
        source = (ROOT / "src/soullink.c").read_text()
        types = header[header.index("#define SOULLINK_EXTRA"):header.index("void SoulLinkSave_Init")]
        runtime = source[source.index("typedef struct SoulLinkRuntimeState"):source.index("} SoulLinkRuntimeState;")]
        code = r"""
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
""" + types + runtime + r"""
} SoulLinkRuntimeState;
static SoulLinkRuntimeState sSoulLinkState;
static u16 ack;
static void SoulLink_SendAck(u16 seq) { ack = seq; }
#define SoulLinkTransport_SendPacket(a,b,c,d,e) TRUE
"""
        for name in (
            "FindMonIndex", "UpsertMon", "ResetReceiveHistory", "OutboxPush",
            "OutboxAckUpTo", "BeginFullSync", "StepSnapshotTransfer",
            "UpdatePartnerPartyFromEvent", "HandleFullSnapshot", "HandleMonEvent",
            "HandleHandshake",
        ):
            start = source.index(" SoulLink_" + name + "(")
            start = source.rindex("\nstatic ", 0, start)
            code += source[start:source.index("\n}", start) + 2] + "\n"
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
        event.eventSeq = i;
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
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "sync"
            subprocess.run(["cc", "-std=c99", "-x", "c", "-", "-o", str(exe)],
                           input=code, text=True, check=True)
            subprocess.run([str(exe)], check=True)

#include "soullink_transport.h"

#include "global.h"

typedef char sl_assert_mailbox_size[(sizeof(SoulLinkMailbox) == 0x2060) ? 1 : -1];
typedef char sl_assert_mailbox_session_gen_off[(offsetof(SoulLinkMailbox, sessionGen) == 0x0054) ? 1 : -1];
typedef char sl_assert_mailbox_bridge_ack_gen_off[(offsetof(SoulLinkMailbox, bridgeAckGen) == 0x0058) ? 1 : -1];
typedef char sl_assert_mailbox_tx_off[(offsetof(SoulLinkMailbox, txBuf) == 0x0060) ? 1 : -1];
typedef char sl_assert_mailbox_rx_off[(offsetof(SoulLinkMailbox, rxBuf) == 0x1060) ? 1 : -1];
typedef char sl_assert_mailbox_ring_pow2[((SOULLINK_RING_SIZE & (SOULLINK_RING_SIZE - 1u)) == 0u) ? 1 : -1];
typedef char sl_assert_room_code_max[(SOULLINK_ROOM_CODE_MAX_CHARS == (SOULLINK_ROOM_CODE_LEN - 1u)) ? 1 : -1];

#define SOULLINK_MAILBOX_HDR_SIZE 0x60u
#define SOULLINK_RING_MASK        (SOULLINK_RING_SIZE - 1u)

SoulLinkMailbox gSoulLinkMailbox __attribute__((aligned(32)));
static u32 sPolledAckGen = 0u;

static void RingWriteBytes(u8 *ring, u32 writeIdx, const u8 *src, u32 len) {
    u32 firstChunk;

    if (len == 0u) {
        return;
    }

    writeIdx &= SOULLINK_RING_MASK;
    firstChunk = SOULLINK_RING_SIZE - writeIdx;
    if (firstChunk > len) {
        firstChunk = len;
    }

    MI_CpuCopy8(src, &ring[writeIdx], firstChunk);
    if (len > firstChunk) {
        MI_CpuCopy8(src + firstChunk, &ring[0], len - firstChunk);
    }
}

static void RingReadBytes(const u8 *ring, u32 readIdx, u8 *dst, u32 len) {
    u32 firstChunk;

    if (len == 0u) {
        return;
    }

    readIdx &= SOULLINK_RING_MASK;
    firstChunk = SOULLINK_RING_SIZE - readIdx;
    if (firstChunk > len) {
        firstChunk = len;
    }

    MI_CpuCopy8(&ring[readIdx], dst, firstChunk);
    if (len > firstChunk) {
        MI_CpuCopy8(&ring[0], dst + firstChunk, len - firstChunk);
    }
}

void SoulLinkTransport_Init(void) {
    MI_CpuClear8(&gSoulLinkMailbox, sizeof(gSoulLinkMailbox));
    gSoulLinkMailbox.magic0 = SOULLINK_MAILBOX_MAGIC_0;
    gSoulLinkMailbox.magic1 = SOULLINK_MAILBOX_MAGIC_1;
    gSoulLinkMailbox.version = SOULLINK_MAILBOX_VERSION;
    gSoulLinkMailbox.ringSize = SOULLINK_RING_SIZE;
    gSoulLinkMailbox.sessionGen = ((u32)OS_GetTick() ^ 0xA55A1337u) | 1u;
    sPolledAckGen = 0u;
    DC_FlushRange(&gSoulLinkMailbox, sizeof(gSoulLinkMailbox));
}

void SoulLinkTransport_FlushRx(void) {
    DC_InvalidateRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
    if (gSoulLinkMailbox.bridgeAckGen != gSoulLinkMailbox.sessionGen
        || sPolledAckGen != gSoulLinkMailbox.sessionGen) {
        return;
    }
    gSoulLinkMailbox.rxReadIdx = gSoulLinkMailbox.rxWriteIdx & SOULLINK_RING_MASK;
    DC_FlushRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
}

void SoulLinkTransport_BumpSessionGen(void) {
    u32 nextGen;

    DC_InvalidateRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
    nextGen = gSoulLinkMailbox.sessionGen + 1u;
    if (nextGen == 0u) {
        nextGen = 1u;
    }
    gSoulLinkMailbox.sessionGen = nextGen;
    gSoulLinkMailbox.txWriteIdx = 0u;
    gSoulLinkMailbox.rxReadIdx = 0u;
    sPolledAckGen = 0u;
    DC_FlushRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
}

void SoulLinkTransport_Poll(
    u32 romFlags,
    u32 localRevision,
    u32 partnerRevision,
    u32 localTrainerId,
    u32 partnerTrainerId,
    u16 localMonCount,
    u16 partnerMonCount,
    const void *partnerStatePtr,
    u32 *bridgeFlagsOut,
    char *roomCodeOut
) {
    u32 i;
    BOOL bridgeSynced;

    DC_InvalidateRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
    bridgeSynced = (gSoulLinkMailbox.bridgeAckGen == gSoulLinkMailbox.sessionGen);
    sPolledAckGen = bridgeSynced ? gSoulLinkMailbox.sessionGen : 0u;

    if (bridgeFlagsOut != NULL) {
        *bridgeFlagsOut = bridgeSynced ? gSoulLinkMailbox.bridgeFlags : 0u;
    }

    if (roomCodeOut != NULL) {
        if (bridgeSynced) {
            for (i = 0u; i < SOULLINK_ROOM_CODE_LEN; i++) {
                roomCodeOut[i] = gSoulLinkMailbox.roomCode[i];
            }
            roomCodeOut[SOULLINK_ROOM_CODE_LEN - 1u] = '\0';
        } else {
            for (i = 0u; i < SOULLINK_ROOM_CODE_LEN; i++) {
                roomCodeOut[i] = '\0';
            }
        }
    }

    gSoulLinkMailbox.romHeartbeat++;
    gSoulLinkMailbox.romFlags = romFlags;
    gSoulLinkMailbox.localRevision = localRevision;
    gSoulLinkMailbox.partnerRevision = partnerRevision;
    gSoulLinkMailbox.localTrainerId = localTrainerId;
    gSoulLinkMailbox.partnerTrainerId = partnerTrainerId;
    gSoulLinkMailbox.localMonCount = localMonCount;
    gSoulLinkMailbox.partnerMonCount = partnerMonCount;
    gSoulLinkMailbox.partnerStatePtr = (u32)partnerStatePtr;

    DC_FlushRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
}

BOOL SoulLinkTransport_SendPacket(u8 type, u8 flags, u16 seq, const void *payload, u16 payloadLen) {
    SoulLinkPacketHeader hdr;
    u32 writeIdx;
    u32 readIdx;
    u32 used;
    u32 freeSpace;
    u32 totalLen;

    if (payloadLen > SOULLINK_MAX_PAYLOAD) {
        return FALSE;
    }
    if (payloadLen > 0u && payload == NULL) {
        return FALSE;
    }

    DC_InvalidateRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);

    writeIdx = gSoulLinkMailbox.txWriteIdx & SOULLINK_RING_MASK;
    if (gSoulLinkMailbox.bridgeAckGen == gSoulLinkMailbox.sessionGen) {
        readIdx = gSoulLinkMailbox.txReadIdx & SOULLINK_RING_MASK;
    } else {
        readIdx = 0u;
    }
    used = (writeIdx - readIdx) & SOULLINK_RING_MASK;
    freeSpace = (SOULLINK_RING_SIZE - 1u) - used;
    totalLen = (u32)sizeof(SoulLinkPacketHeader) + (u32)payloadLen;

    if (totalLen > freeSpace) {
        return FALSE;
    }

    hdr.magic = SOULLINK_PKT_MAGIC;
    hdr.type = type;
    hdr.flags = flags;
    hdr.seq = seq;
    hdr.payloadLen = payloadLen;

    RingWriteBytes(gSoulLinkMailbox.txBuf, writeIdx, (const u8 *)&hdr, sizeof(SoulLinkPacketHeader));
    if (payloadLen > 0u) {
        RingWriteBytes(gSoulLinkMailbox.txBuf, writeIdx + sizeof(SoulLinkPacketHeader), (const u8 *)payload, payloadLen);
    }

    DC_FlushRange(gSoulLinkMailbox.txBuf, SOULLINK_RING_SIZE);

    gSoulLinkMailbox.txWriteIdx = (writeIdx + totalLen) & SOULLINK_RING_MASK;
    DC_FlushRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
    return TRUE;
}

BOOL SoulLinkTransport_RecvPacket(SoulLinkPacketHeader *hdrOut, void *payloadOut, u16 maxPayloadLen) {
    SoulLinkPacketHeader hdr;
    u32 writeIdx;
    u32 readIdx;
    u32 avail;
    u32 totalLen;
    u32 copyLen;

    if (hdrOut == NULL) {
        return FALSE;
    }

    DC_InvalidateRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);

    if (gSoulLinkMailbox.bridgeAckGen != gSoulLinkMailbox.sessionGen
        || sPolledAckGen != gSoulLinkMailbox.sessionGen) {
        return FALSE;
    }

    writeIdx = gSoulLinkMailbox.rxWriteIdx & SOULLINK_RING_MASK;
    readIdx = gSoulLinkMailbox.rxReadIdx & SOULLINK_RING_MASK;
    avail = (writeIdx - readIdx) & SOULLINK_RING_MASK;

    if (avail < sizeof(SoulLinkPacketHeader)) {
        return FALSE;
    }

    DC_InvalidateRange(gSoulLinkMailbox.rxBuf, SOULLINK_RING_SIZE);

    while (avail >= sizeof(SoulLinkPacketHeader)) {
        RingReadBytes(gSoulLinkMailbox.rxBuf, readIdx, (u8 *)&hdr, sizeof(SoulLinkPacketHeader));
        if (hdr.magic == SOULLINK_PKT_MAGIC && hdr.payloadLen <= SOULLINK_MAX_PAYLOAD) {
            totalLen = (u32)sizeof(SoulLinkPacketHeader) + (u32)hdr.payloadLen;
            if (avail < totalLen) {
                if (gSoulLinkMailbox.rxReadIdx != readIdx) {
                    gSoulLinkMailbox.rxReadIdx = readIdx;
                    DC_FlushRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
                }
                return FALSE;
            }

            *hdrOut = hdr;
            if (hdr.payloadLen > 0u && payloadOut != NULL && maxPayloadLen > 0u) {
                copyLen = hdr.payloadLen;
                if (copyLen > maxPayloadLen) {
                    copyLen = maxPayloadLen;
                }
                RingReadBytes(gSoulLinkMailbox.rxBuf, readIdx + sizeof(SoulLinkPacketHeader), (u8 *)payloadOut, copyLen);
            }

            gSoulLinkMailbox.rxReadIdx = (readIdx + totalLen) & SOULLINK_RING_MASK;
            DC_FlushRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
            return TRUE;
        }

        // Resync past corrupted/unaligned byte
        readIdx = (readIdx + 1u) & SOULLINK_RING_MASK;
        avail--;
    }

    if (gSoulLinkMailbox.rxReadIdx != readIdx) {
        gSoulLinkMailbox.rxReadIdx = readIdx;
        DC_FlushRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
    }
    return FALSE;
}

u32 SoulLinkTransport_GetBridgeFlags(void) {
    DC_InvalidateRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
    if (gSoulLinkMailbox.bridgeAckGen != gSoulLinkMailbox.sessionGen) {
        return 0u;
    }
    return gSoulLinkMailbox.bridgeFlags;
}

u32 SoulLinkTransport_GetBridgeHeartbeat(void) {
    DC_InvalidateRange(&gSoulLinkMailbox, SOULLINK_MAILBOX_HDR_SIZE);
    return gSoulLinkMailbox.bridgeHeartbeat;
}

u32 SoulLinkTransport_GetRomHeartbeat(void) {
    return gSoulLinkMailbox.romHeartbeat;
}

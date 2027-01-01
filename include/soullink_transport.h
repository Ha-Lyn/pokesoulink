#ifndef POKEHEARTGOLD_SOULLINK_TRANSPORT_H
#define POKEHEARTGOLD_SOULLINK_TRANSPORT_H

#include "global.h"

#include "soullink.h"

#define SOULLINK_MAILBOX_MAGIC_0       0x424D4C53u // "SLMB"
#define SOULLINK_MAILBOX_MAGIC_1       0x3130584Fu // "OX01" -> "SLMBOX01"
#define SOULLINK_MAILBOX_VERSION       1u
#define SOULLINK_RING_SIZE             4096u

#define SL_BRIDGE_FLAG_RELAY_CONNECTED       0x0001u
#define SL_BRIDGE_FLAG_PARTNER_ONLINE        0x0002u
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

#define SL_ROM_FLAG_SAVE_LOADED        0x01u
#define SL_ROM_FLAG_TRACKING_ACTIVE    0x02u
/*
 * Set while the last attempt to write the SoulLink ExtraSaveChunk #6 failed
 * (WRITE_STATUS_TOTAL_FAIL: the new copy reached no Flash mirror, so Flash still
 * holds the previous checkpoint). Non-fatal: the main save is still complete; the ROM keeps
 * saveDirty and retries on the next in-game SAVE. Cleared once a write lands
 * on at least one mirror, or when a save is reloaded from Flash / a New Game
 * starts. A re-init that keeps the loaded save keeps the flag too.
 */
#define SL_ROM_FLAG_SAVE_FLUSH_FAILED  0x04u

/*
 * RAM Mailbox transport shared with the external emulator bridge.
 *
 * Ring buffer convention (txBuf: ROM -> Bridge, rxBuf: Bridge -> ROM):
 *   - Indices txWriteIdx, txReadIdx, rxWriteIdx, rxReadIdx are modular byte
 *     offsets in [0, SOULLINK_RING_SIZE - 1] (wrapping modulo 4096).
 *   - Used bytes  = (writeIdx - readIdx) & (SOULLINK_RING_SIZE - 1).
 *   - Free bytes  = (SOULLINK_RING_SIZE - 1) - used.
 *   - Framing     = SoulLinkPacketHeader (8 bytes, LE) followed immediately by
 *                   payloadLen bytes of payload.
 */
typedef struct SoulLinkMailbox {
    /* 0x0000 */ u32 magic0;
    /* 0x0004 */ u32 magic1;
    /* 0x0008 */ u16 version;
    /* 0x000A */ u16 ringSize;
    /* 0x000C */ u32 romHeartbeat;
    /* 0x0010 */ u32 bridgeHeartbeat;
    /* 0x0014 */ u32 bridgeFlags;
    /* 0x0018 */ u32 romFlags;
    /* 0x001C */ char roomCode[SOULLINK_ROOM_CODE_LEN];
    /* 0x002C */ volatile u32 txWriteIdx;
    /* 0x0030 */ volatile u32 txReadIdx;
    /* 0x0034 */ volatile u32 rxWriteIdx;
    /* 0x0038 */ volatile u32 rxReadIdx;
    /* 0x003C */ u32 localRevision;
    /* 0x0040 */ u32 partnerRevision;
    /* 0x0044 */ u32 localTrainerId;
    /* 0x0048 */ u32 partnerTrainerId;
    /* 0x004C */ u16 localMonCount;
    /* 0x004E */ u16 partnerMonCount;
    /* 0x0050 */ u32 partnerStatePtr;
    /* 0x0054 */ u32 sessionGen;
    /* 0x0058 */ u32 bridgeAckGen;
    /* 0x005C */ u32 reserved[1];
    /* 0x0060 */ u8  txBuf[SOULLINK_RING_SIZE];
    /* 0x1060 */ u8  rxBuf[SOULLINK_RING_SIZE];
} SoulLinkMailbox; // 0x2060 (8288) bytes

extern SoulLinkMailbox gSoulLinkMailbox;

void SoulLinkTransport_Init(void);
void SoulLinkTransport_FlushRx(void);
void SoulLinkTransport_BumpSessionGen(void);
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
);
BOOL SoulLinkTransport_SendPacket(u8 type, u8 flags, u16 seq, const void *payload, u16 payloadLen);
BOOL SoulLinkTransport_RecvPacket(SoulLinkPacketHeader *hdrOut, void *payloadOut, u16 maxPayloadLen);
u32 SoulLinkTransport_GetBridgeFlags(void);
u32 SoulLinkTransport_GetBridgeHeartbeat(void);
u32 SoulLinkTransport_GetRomHeartbeat(void);

#endif // POKEHEARTGOLD_SOULLINK_TRANSPORT_H

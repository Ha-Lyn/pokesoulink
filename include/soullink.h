#ifndef POKEHEARTGOLD_SOULLINK_H
#define POKEHEARTGOLD_SOULLINK_H

#include "global.h"

#include "pokemon_types_def.h"
#include "save.h"

#define SOULLINK_EXTRA_SAVE_CHUNK_ID 6

#define SOULLINK_PKT_MAGIC          0x534Cu // bytes 0x4C, 0x53
#define SOULLINK_PROTO_VERSION      1u
#define SOULLINK_MAX_PAYLOAD        512u
#define SOULLINK_ROOM_CODE_LEN       16u
#define SOULLINK_ROOM_CODE_MAX_CHARS 15u
#define SOULLINK_MAX_TRACKED_MONS    128u
#define SOULLINK_OUTBOX_CAPACITY     32u
#define SOULLINK_SNAPSHOT_CHUNK_MAX  12u
#define SOULLINK_MAX_PAIRS           80u
#define SOULLINK_LINK_SYNC_CHUNK_MAX 20u

#define SOULLINK_SAVE_MAGIC          0x534C5356u // "SLSV"
#define SOULLINK_SAVE_VERSION_V1     1u
#define SOULLINK_SAVE_VERSION_V2     2u
#define SOULLINK_SAVE_VERSION_V3     3u
#define SOULLINK_SAVE_VERSION        4u
#define SOULLINK_SAVE_V1_SIZE        0x26D0u
#define SOULLINK_SAVE_V2_SIZE        0x2D18u
#define SOULLINK_SAVE_V3_SIZE        0x2D64u

#define SOULLINK_ENCOUNTER_MAPSEC_BASE  126u // MAPSEC_NEW_BARK_TOWN
#define SOULLINK_ENCOUNTER_MAPSEC_COUNT 109u // MAPSEC_NEW_BARK_TOWN..MAPSEC_CLIFF_EDGE_GATE
#define SOULLINK_ENCOUNTER_BYTES        32u  // 128 slots * 2 bits

#define SL_SAVE_FLAG_PARTNER_REWIND_PENDING   0x0001u
#define SL_SAVE_FLAG_INITIAL_LINK_DONE        0x0002u
#define SL_SAVE_FLAG_LINK_REWIND_PENDING      0x0004u
#define SL_SAVE_FLAG_ENCOUNTER_REWIND_PENDING 0x0008u

enum SoulLinkPacketType {
    SL_PKT_HANDSHAKE = 1,
    SL_PKT_FULL_SNAPSHOT = 2,
    SL_PKT_PARTY_UPDATE = 3,
    SL_PKT_MON_EVENT = 4,
    SL_PKT_ACK = 5,
    SL_PKT_HEARTBEAT = 6,
    SL_PKT_RELAY_STATUS = 7,
    SL_PKT_LINK_SYNC = 8,
    SL_PKT_ENCOUNTER_SYNC = 9,
    SL_PKT_PARTY_SYNC = 10,
    SL_PKT_RANDOMIZER_SYNC = 11
};

#define SL_PKT_FLAG_NEEDS_ACK          0x01u
#define SL_SNAPSHOT_FLAG_LAST_CHUNK    0x01u
#define SL_LINK_SYNC_FLAG_LAST_CHUNK   0x01u
#define SL_LINK_SYNC_FLAG_INITIAL_LINK 0x02u
#define SL_CAP_LINK_SYNC               0x0001u
#define SL_CAP_ENCOUNTER_SYNC          0x0002u
#define SL_CAP_PARTY_SYNC              0x0004u
#define SL_CAP_RANDOMIZER_SYNC         0x0008u

#define SL_RULE_LINKED_ENCOUNTERS      0x0001u
#define SL_RULE_DELETE_EXTRA           0x0002u
#define SL_RULE_LINKED_PARTY           0x0004u

#define RAND_FLAG_SIMILAR_STRENGTH  0x0001u
#define RAND_FLAG_BAN_LEGENDARIES   0x0002u
#define RAND_FLAG_MIN_CATCH_RATE    0x0004u
#define RAND_FLAG_BAN_EARLY_HAZARDS 0x0008u
#define RAND_FLAG_SYNC_SEED         0x0010u
#define RAND_FLAG_ITEMS             0x0020u
#define RAND_FLAGS_MASK \
    (RAND_FLAG_SIMILAR_STRENGTH | RAND_FLAG_BAN_LEGENDARIES | RAND_FLAG_MIN_CATCH_RATE | RAND_FLAG_BAN_EARLY_HAZARDS | RAND_FLAG_SYNC_SEED | RAND_FLAG_ITEMS)
#define RAND_FLAGS_DEFAULT         (RAND_FLAG_SIMILAR_STRENGTH | RAND_FLAG_MIN_CATCH_RATE | RAND_FLAG_SYNC_SEED | RAND_FLAG_ITEMS)
#define SL_SAVE_V4_FLAG_ITEMS_INIT 0x0001u

typedef struct SoulLinkPacketHeader {
    /* 0x00 */ u16 magic;
    /* 0x02 */ u8  type;
    /* 0x03 */ u8  flags;
    /* 0x04 */ u16 seq;
    /* 0x06 */ u16 payloadLen;
} SoulLinkPacketHeader; // 8 bytes

enum SoulLinkMonLocation {
    SL_LOC_NONE         = 0,
    SL_LOC_PARTY        = 1,
    SL_LOC_PC_BOX       = 2,
    SL_LOC_DAYCARE      = 3,
    SL_LOC_FAINTED_DEAD = 4,
    SL_LOC_RELEASED     = 5
};

enum SoulLinkMonEventType {
    SL_EV_CAUGHT           = 1,
    SL_EV_FAINTED          = 2,
    SL_EV_BOXED            = 3,
    SL_EV_WITHDRAWN        = 4,
    SL_EV_RELEASED         = 5,
    SL_EV_EVOLVED          = 6,
    SL_EV_UPDATED          = 7,
    SL_EV_ENCOUNTER_FAILED = 8
};

enum SoulLinkEncounterState {
    SL_ENC_UNVISITED = 0,
    SL_ENC_CAUGHT    = 1,
    SL_ENC_FAILED    = 2
};

#define SL_MON_FLAG_FORM_MASK    0x001Fu
#define SL_MON_FLAG_GENDER_SHIFT 5u
#define SL_MON_FLAG_GENDER_MASK  0x0060u
#define SL_MON_FLAG_IS_EGG       0x0080u
#define SL_MON_FLAG_IS_SHINY        0x0100u
#define SL_MON_FLAG_IS_DEAD         0x0200u
#define SL_MON_FLAG_PENDING_DEATH   0x0400u
#define SL_MON_FLAG_PENDING_RELEASE 0x0800u
// Set only when the mon's HP reached 0 in this game (a real faint). A death
// copied from the partner's linked mon never sets it, so a leader rewind can
// cancel an abandoned linked death without erasing a real local faint.
#define SL_MON_FLAG_LOCAL_FAINT       0x1000u
#define SL_MON_FLAG_EXTRA_ROUTE_CATCH 0x2000u
#define SL_MON_FLAG_WILD_ENCOUNTER    0x4000u

enum SoulLinkPairState {
    SL_PAIR_NONE           = 0,
    SL_PAIR_ACTIVE         = 1,
    SL_PAIR_DEAD           = 2,
    SL_PAIR_RELEASED       = 3,
    SL_PAIR_EXCESS_RELEASE = 4
};

#define SL_PAIR_FLAG_LOCAL_DEATH_PENDING 0x01u

typedef struct SoulLinkPair {
    /* 0x00 */ u32 localPersonality;
    /* 0x04 */ u32 localOtId;
    /* 0x08 */ u32 partnerPersonality;
    /* 0x0C */ u32 partnerOtId;
    /* 0x10 */ u16 linkId;
    /* 0x12 */ u8  state;
    /* 0x13 */ u8  flags;
} SoulLinkPair; // 20 bytes

typedef struct SoulLinkMonRecord {
    /* 0x00 */ u32 personality;
    /* 0x04 */ u32 otId;
    /* 0x08 */ u16 species;
    /* 0x0A */ u16 heldItem;
    /* 0x0C */ u16 metLocation;
    /* 0x0E */ u16 hp;
    /* 0x10 */ u16 maxHp;
    /* 0x12 */ u16 flags;
    /* 0x14 */ u32 status;
    /* 0x18 */ u8  level;
    /* 0x19 */ u8  location;
    /* 0x1A */ u8  boxIdx;
    /* 0x1B */ u8  slotIdx;
    /* 0x1C */ u32 lastUpdateTick;
} SoulLinkMonRecord; // 32 bytes

typedef struct SoulLinkPayloadHandshake {
    /* 0x00 */ u16  protoVersion;
    /* 0x02 */ u16  trainerName[PLAYER_NAME_LENGTH + 1];
    /* 0x12 */ u16  localNextEventSeq;
    /* 0x14 */ u32  trainerId;
    /* 0x18 */ u32  localRevision;
    /* 0x1C */ u16  partnerLastRecvSeq;
    /* 0x1E */ u16  capFlags;
    /* 0x20 */ char roomCode[SOULLINK_ROOM_CODE_LEN];
} SoulLinkPayloadHandshake; // 48 bytes

typedef struct SoulLinkPayloadPartyUpdate {
    /* 0x00 */ u32 revision;
    /* 0x04 */ u8  partyCount;
    /* 0x05 */ u8  pad[3];
    /* 0x08 */ SoulLinkMonRecord party[PARTY_SIZE];
} SoulLinkPayloadPartyUpdate; // 200 bytes

typedef struct SoulLinkPayloadSnapshotHeader {
    /* 0x00 */ u32 revision;
    /* 0x04 */ u16 totalMons;
    /* 0x06 */ u16 startIndex;
    /* 0x08 */ u8  count;
    /* 0x09 */ u8  flags;
    /* 0x0A */ u16 nextEventSeq; // First event after snapshot, zero for legacy senders
} SoulLinkPayloadSnapshotHeader; // 12 bytes

typedef struct SoulLinkPayloadMonEvent {
    /* 0x00 */ u16 eventSeq;
    /* 0x02 */ u8  eventType;
    /* 0x03 */ u8  pad;
    /* 0x04 */ u32 revision;
    /* 0x08 */ SoulLinkMonRecord mon;
} SoulLinkPayloadMonEvent; // 40 bytes

typedef struct SoulLinkPayloadAck {
    /* 0x00 */ u16 ackedEventSeq;
    /* 0x02 */ u16 pad;
    /* 0x04 */ u32 partnerRevision;
} SoulLinkPayloadAck; // 8 bytes

typedef struct SoulLinkPayloadHeartbeat {
    /* 0x00 */ u32 revision;
    /* 0x04 */ u16 localMonCount;
    /* 0x06 */ u16 pad;
} SoulLinkPayloadHeartbeat; // 8 bytes

typedef struct SoulLinkPayloadRelayStatus {
    /* 0x00 */ u8  connectedToRelay;
    /* 0x01 */ u8  partnerOnline;
    /* 0x02 */ u16 peerCount;
} SoulLinkPayloadRelayStatus; // 4 bytes

typedef struct SoulLinkPayloadLinkSyncHeader {
    /* 0x00 */ u32 linkRevision;
    /* 0x04 */ u32 leaderTrainerId;
    /* 0x08 */ u16 totalEntries;
    /* 0x0A */ u16 startIndex;
    /* 0x0C */ u8  count;
    /* 0x0D */ u8  flags;
    /* 0x0E */ u16 ruleFlags;
} SoulLinkPayloadLinkSyncHeader; // 16 bytes

typedef struct SoulLinkPayloadEncounterSync {
    /* 0x00 */ u32 encounterRevision;
    /* 0x04 */ u16 ruleFlags;
    /* 0x06 */ u16 pad;
    /* 0x08 */ u8  encounters[SOULLINK_ENCOUNTER_BYTES];
} SoulLinkPayloadEncounterSync; // 40 bytes

typedef struct SoulLinkPayloadPartySync {
    /* 0x00 */ u32 partySyncRevision;
    /* 0x04 */ u32 originTrainerId;
    /* 0x08 */ u8  activeLinkCount;
    /* 0x09 */ u8  pad[3];
    /* 0x0C */ u16 activeLinkIds[PARTY_SIZE];
} SoulLinkPayloadPartySync; // 24 bytes

typedef struct SoulLinkPayloadRandomizerSync {
    /* 0x00 */ u32 randomizerSeed;
    /* 0x04 */ u16 randomizerFlags;
    /* 0x06 */ u16 pad;
    /* 0x08 */ u32 originTrainerId;
} SoulLinkPayloadRandomizerSync; // 12 bytes

typedef struct SoulLinkSaveData {
    /* 0x0000 */ u32  magic;
    /* 0x0004 */ u16  version;
    /* 0x0006 */ u16  flags;
    /* 0x0008 */ char roomCode[SOULLINK_ROOM_CODE_LEN];
    /* 0x0018 */ u32  localTrainerId;
    /* 0x001C */ u32  partnerTrainerId;
    /* 0x0020 */ u16  partnerTrainerName[PLAYER_NAME_LENGTH + 1];
    /* 0x0030 */ u32  localRevision;
    /* 0x0034 */ u32  partnerRevision;
    /* 0x0038 */ u16  localNextEventSeq;
    /* 0x003A */ u16  partnerLastRecvSeq;
    /* 0x003C */ u16  localMonCount;
    /* 0x003E */ u16  partnerMonCount;
    /* 0x0040 */ u8   localPartyCount;
    /* 0x0041 */ u8   partnerPartyCount;
    /* 0x0042 */ u8   outboxHead;
    /* 0x0043 */ u8   outboxCount;
    /* 0x0044 */ u32  reserved[3];
    /* 0x0050 */ SoulLinkMonRecord localParty[PARTY_SIZE];
    /* 0x0110 */ SoulLinkMonRecord partnerParty[PARTY_SIZE];
    /* 0x01D0 */ SoulLinkMonRecord localMons[SOULLINK_MAX_TRACKED_MONS];
    /* 0x11D0 */ SoulLinkMonRecord partnerMons[SOULLINK_MAX_TRACKED_MONS];
    /* 0x21D0 */ SoulLinkPayloadMonEvent outbox[SOULLINK_OUTBOX_CAPACITY];
    /* 0x26D0 */ u16  pairCount;
    /* 0x26D2 */ u16  nextLinkId;
    /* 0x26D4 */ u32  linkRevision;
    /* 0x26D8 */ SoulLinkPair pairs[SOULLINK_MAX_PAIRS];
    /* 0x2D18 */ u32  encounterRevision;
    /* 0x2D1C */ u32  partySyncRevision;
    /* 0x2D20 */ u16  effectiveRuleFlags;
    /* 0x2D22 */ u16  reservedV3;
    /* 0x2D24 */ u8   localEncounters[SOULLINK_ENCOUNTER_BYTES];
    /* 0x2D44 */ u8   partnerEncounters[SOULLINK_ENCOUNTER_BYTES];
    /* 0x2D64 */ u32 randomizerSeed;
    /* 0x2D68 */ u16 randomizerFlags;
    /* 0x2D6A */ u16 reservedV4;
} SoulLinkSaveData; // 0x2D6C (11628) bytes <= 0x2F00

u32 SoulLinkSave_sizeof(void);
void SoulLinkSave_Init(SoulLinkSaveData *data);

void SoulLink_Init(SaveData *saveData);
void SoulLink_OnNewGame(void);
void SoulLink_OnSaveLoaded(SaveData *saveData);
void SoulLink_OnContinueLoaded(SaveData *saveData);
void SoulLink_OnSaveWritten(SaveData *saveData);
BOOL SoulLink_FlushSave(SaveData *saveData);
void SoulLink_FrameUpdate(SaveData *saveData);

void SoulLink_OnMonCaught(SaveData *saveData, Pokemon *mon, BOOL sentToBox, u8 partySlot);
void SoulLink_OnBattleMonFainted(SaveData *saveData, Pokemon *battleMon);
void SoulLink_OnMonReleased(SaveData *saveData, BoxPokemon *boxMon);
void SoulLink_OnMonMovedPC(SaveData *saveData, BoxPokemon *boxMon, BOOL toParty, u8 boxIdx, u8 slotIdx);
void SoulLink_SetBattleActive(BOOL active);
void SoulLink_OnBattleEnded(SaveData *saveData);
void SoulLink_OnWildBattleResult(SaveData *saveData, u16 mapSection, u32 battleType, int winFlag);
void SoulLink_SetPCBoxActive(BOOL active);

const SoulLinkSaveData *SoulLink_GetSaveData(void);
BOOL SoulLink_IsRelayConnected(void);
BOOL SoulLink_IsPartnerOnline(void);
u32 SoulLink_GetRandomizerSeed(void);
u16 SoulLink_GetRandomizerFlags(void);

#endif // POKEHEARTGOLD_SOULLINK_H

#include "soullink.h"

#include "global.h"

#include "constants/battle.h"
#include "constants/map_sections.h"
#include "constants/pokemon.h"
#include "constants/species.h"

#include "party.h"
#include "player_data.h"
#include "pokemon.h"
#include "pokemon_storage_system.h"
#include "randomizer.h"
#include "save_arrays.h"
#include "soullink_transport.h"

typedef char sl_assert_pkt_hdr_size[(sizeof(SoulLinkPacketHeader) == 8) ? 1 : -1];
typedef char sl_assert_mon_rec_size[(sizeof(SoulLinkMonRecord) == 32) ? 1 : -1];
typedef char sl_assert_handshake_size[(sizeof(SoulLinkPayloadHandshake) == 48) ? 1 : -1];
typedef char sl_assert_party_upd_size[(sizeof(SoulLinkPayloadPartyUpdate) == 200) ? 1 : -1];
typedef char sl_assert_snap_hdr_size[(sizeof(SoulLinkPayloadSnapshotHeader) == 12) ? 1 : -1];
typedef char sl_assert_mon_event_size[(sizeof(SoulLinkPayloadMonEvent) == 40) ? 1 : -1];
typedef char sl_assert_ack_size[(sizeof(SoulLinkPayloadAck) == 8) ? 1 : -1];
typedef char sl_assert_heartbeat_size[(sizeof(SoulLinkPayloadHeartbeat) == 8) ? 1 : -1];
typedef char sl_assert_relay_stat_size[(sizeof(SoulLinkPayloadRelayStatus) == 4) ? 1 : -1];
typedef char sl_assert_pair_size[(sizeof(SoulLinkPair) == 20) ? 1 : -1];
typedef char sl_assert_link_sync_hdr_size[(sizeof(SoulLinkPayloadLinkSyncHeader) == 16) ? 1 : -1];
typedef char sl_assert_enc_sync_size[(sizeof(SoulLinkPayloadEncounterSync) == 40) ? 1 : -1];
typedef char sl_assert_party_sync_size[(sizeof(SoulLinkPayloadPartySync) == 24) ? 1 : -1];
typedef char sl_assert_rand_sync_size[(sizeof(SoulLinkPayloadRandomizerSync) == 12) ? 1 : -1];
typedef char sl_assert_save_data_limit[(sizeof(SoulLinkSaveData) <= 0x2F00) ? 1 : -1];

#define SOULLINK_SCAN_INTERVAL_FRAMES      20u
#define SOULLINK_HEARTBEAT_INTERVAL_FRAMES 180u
#define SOULLINK_OUTBOX_RETRY_FRAMES       90u
#define SOULLINK_MAX_RX_PER_FRAME          8u
#define SOULLINK_MAX_OUTBOX_REPLAY_BURST   4u

#define SOULLINK_SAVE_FLUSH_SIZE   ((sizeof(SoulLinkSaveData) + 31u) & ~31u)
#define SOULLINK_FLASH_BUF_SIZE    (sizeof(SoulLinkSaveData) + sizeof(struct SaveArrayFooter))
#define SOULLINK_FLASH_V1_BUF_SIZE (SOULLINK_SAVE_V1_SIZE + sizeof(struct SaveArrayFooter))

typedef struct SoulLinkRuntimeState {
    SoulLinkSaveData  save;
    u8                saveAlignPad[32];
    SoulLinkMonRecord snapshotStage[SOULLINK_MAX_TRACKED_MONS];
    SoulLinkPair      linkTxBuf[SOULLINK_MAX_TRACKED_MONS];
    SoulLinkPair      linkStage[SOULLINK_MAX_TRACKED_MONS];
    SoulLinkPair      pendingExcess[SOULLINK_MAX_TRACKED_MONS];
    u16               pendingExcessCount;
    u16               partnerCapFlags;
    u32               localCatchSeq[SOULLINK_MAX_TRACKED_MONS];
    u32               partnerCatchSeq[SOULLINK_MAX_TRACKED_MONS];
    u32               nextCatchSeq;
    u32               linkTxRevision;
    u16               linkTxTotal;
    u16               linkTxNextIdx;
    u8                linkTxFlags;
    BOOL              linkSyncInProgress;
    BOOL              linkSyncNeeded;
    u32               linkStageRevision;
    u32               linkStageLeaderTid;
    u16               linkStageTotal;
    u16               linkStageNextIdx;
    u8                linkStageFlags;
    BOOL              linkStageActive;
    BOOL              partnerSnapshotCommitted;
    BOOL              gameplayActive;
    BOOL              inBattle;
    BOOL              inPCBox;
    u32               snapshotStageRevision;
    u16               snapshotStageTotal;
    u16               snapshotStageNextIndex;
    BOOL              snapshotStageActive;
    u32               committedSnapshotRev;
    u32               snapshotTxRevision;
    u16               snapshotTxTotal;
    u16               snapshotTxNextSeq;
    u16               snapshotStageNextSeq;
    BOOL              snapshotRestartNeeded;
    BOOL              fullSyncNeeded;
    BOOL              flashLoadPending;
    BOOL              flashWriteFailed;
    BOOL              handshakePending;
    BOOL              partyUpdatePending;
    BOOL              outboxOverflowed;
    u8                pendingBattleCatchCount;
    BOOL              initialized;
    BOOL              saveLoaded;
    BOOL              saveDirty;
    BOOL              ramStateDirty;
    BOOL              isProcessingIncoming;
    BOOL              snapshotInProgress;
    u16               snapshotNextIdx;
    u32               frameTick;
    u32               lastScanTick;
    u32               lastHeartbeatTick;
    u32               lastOutboxRetryTick;
    u8                nextBoxScanIdx;
    u32               lastBridgeFlags;
    u8                relayConnected;
    u8                partnerOnline;
    u16               peerCount;
    u16               nextTxSeq;
    u16               localRuleFlags;
    BOOL              encounterSyncPending;
    BOOL              partnerEncounterSyncCommitted;
    BOOL              partySyncPending;
    BOOL              localPartySyncDirty;
    BOOL              desiredPartyApplyPending;
    BOOL              isApplyingPartySync;
    u8                desiredPartyLinkCount;
    u16               desiredPartyLinkIds[PARTY_SIZE];
    u32               desiredPartySyncRev;
    u32               desiredPartyOriginTid;
    u16 localRandomizerFlags;
    u32 localRandomizerSeed;
    BOOL localRandomizerConfigured;
    BOOL randomizerSyncPending;
    u8                txScratch[SOULLINK_MAX_PAYLOAD];
    u8                rxScratch[SOULLINK_MAX_PAYLOAD];
} SoulLinkRuntimeState;

static SoulLinkRuntimeState sSoulLinkState __attribute__((aligned(32)));
static Pokemon sSoulLinkScratchMon;
static BoxPokemon sSoulLinkScratchBoxMon;
static u8 sSoulLinkFlashBuf[SOULLINK_FLASH_BUF_SIZE] __attribute__((aligned(32)));
static u8 sSoulLinkFlashScratch[SOULLINK_FLASH_BUF_SIZE] __attribute__((aligned(32)));

static u16 SoulLink_AllocTxSeq(void) {
    sSoulLinkState.nextTxSeq++;
    if (sSoulLinkState.nextTxSeq == 0u) {
        sSoulLinkState.nextTxSeq = 1u;
    }
    return sSoulLinkState.nextTxSeq;
}

static u16 SoulLink_AllocEventSeq(void) {
    u16 seq = sSoulLinkState.save.localNextEventSeq;
    if (seq == 0u) {
        seq = 1u;
    }
    sSoulLinkState.save.localNextEventSeq = (u16)(seq + 1u);
    if (sSoulLinkState.save.localNextEventSeq == 0u) {
        sSoulLinkState.save.localNextEventSeq = 1u;
    }
    return seq;
}

static u16 SoulLink_PrevEventSeq(u16 nextSeq) {
    return (nextSeq == 1u) ? 0xFFFFu : (u16)(nextSeq - 1u);
}

static void SoulLink_MarkDirty(void) {
    sSoulLinkState.saveDirty = TRUE;
    sSoulLinkState.ramStateDirty = TRUE;
}

static void SoulLink_FlushRamStateIfDirty(void) {
    if (sSoulLinkState.ramStateDirty) {
        DC_FlushRange(&sSoulLinkState.save, SOULLINK_SAVE_FLUSH_SIZE);
        sSoulLinkState.ramStateDirty = FALSE;
    }
}

static int SoulLink_FindMonIndex(const SoulLinkMonRecord *list, u16 count, u32 personality, u32 otId) {
    u16 i;

    for (i = 0u; i < count; i++) {
        if (list[i].species != SPECIES_NONE && list[i].personality == personality && list[i].otId == otId) {
            return (int)i;
        }
    }
    return -1;
}

static int SoulLink_UpsertMon(SoulLinkMonRecord *list, u16 *countPtr, const SoulLinkMonRecord *rec) {
    int idx;
    u16 i;
    int evictIdx;
    u32 oldestTick;

    if (rec->species == SPECIES_NONE) {
        return -1;
    }

    idx = SoulLink_FindMonIndex(list, *countPtr, rec->personality, rec->otId);
    if (idx >= 0) {
        list[idx] = *rec;
        return idx;
    }

    if (*countPtr < SOULLINK_MAX_TRACKED_MONS) {
        idx = (int)(*countPtr);
        list[idx] = *rec;
        (*countPtr)++;
        if (list == sSoulLinkState.save.localMons) {
            sSoulLinkState.localCatchSeq[idx] = ++sSoulLinkState.nextCatchSeq;
            if (sSoulLinkState.snapshotInProgress) {
                sSoulLinkState.snapshotRestartNeeded = TRUE;
            }
        } else if (list == sSoulLinkState.save.partnerMons) {
            sSoulLinkState.partnerCatchSeq[idx] = ++sSoulLinkState.nextCatchSeq;
        }
        return idx;
    }

    // Array full: prefer evicting an already-released mon without pending directives,
    // otherwise oldest non-party entry without pending directives.
    evictIdx = -1;
    oldestTick = 0u;
    for (i = 0u; i < SOULLINK_MAX_TRACKED_MONS; i++) {
        if (list[i].location == SL_LOC_RELEASED
            && (list[i].flags & (SL_MON_FLAG_PENDING_RELEASE | SL_MON_FLAG_PENDING_DEATH)) == 0u) {
            evictIdx = (int)i;
            break;
        }
    }
    if (evictIdx < 0) {
        for (i = 0u; i < SOULLINK_MAX_TRACKED_MONS; i++) {
            if (list[i].location == SL_LOC_PARTY
                || (list[i].flags & (SL_MON_FLAG_PENDING_RELEASE | SL_MON_FLAG_PENDING_DEATH)) != 0u
                || (list[i].location == SL_LOC_FAINTED_DEAD
                    && list[i].boxIdx == 0xFFu
                    && list[i].slotIdx < PARTY_SIZE)) {
                continue;
            }
            if (evictIdx < 0 || list[i].lastUpdateTick < oldestTick) {
                oldestTick = list[i].lastUpdateTick;
                evictIdx = (int)i;
            }
        }
    }
    if (evictIdx < 0) {
        for (i = 0u; i < SOULLINK_MAX_TRACKED_MONS; i++) {
            if ((list[i].flags & (SL_MON_FLAG_PENDING_RELEASE | SL_MON_FLAG_PENDING_DEATH)) != 0u) {
                continue;
            }
            if (evictIdx < 0 || list[i].lastUpdateTick < oldestTick) {
                oldestTick = list[i].lastUpdateTick;
                evictIdx = (int)i;
            }
        }
    }
    if (evictIdx < 0) {
        evictIdx = 0;
        oldestTick = list[0].lastUpdateTick;
        for (i = 1u; i < SOULLINK_MAX_TRACKED_MONS; i++) {
            if (list[i].lastUpdateTick < oldestTick) {
                oldestTick = list[i].lastUpdateTick;
                evictIdx = (int)i;
            }
        }
    }

    // Shift trailing entries left and append the new catch at the tail so
    // array order preserves FIFO catch order across save loads and full snapshots.
    for (i = (u16)evictIdx; i + 1u < SOULLINK_MAX_TRACKED_MONS; i++) {
        list[i] = list[i + 1u];
        if (list == sSoulLinkState.save.localMons) {
            sSoulLinkState.localCatchSeq[i] = sSoulLinkState.localCatchSeq[i + 1u];
        } else if (list == sSoulLinkState.save.partnerMons) {
            sSoulLinkState.partnerCatchSeq[i] = sSoulLinkState.partnerCatchSeq[i + 1u];
        }
    }
    evictIdx = (int)(SOULLINK_MAX_TRACKED_MONS - 1u);
    list[evictIdx] = *rec;
    if (list == sSoulLinkState.save.localMons) {
        sSoulLinkState.localCatchSeq[evictIdx] = ++sSoulLinkState.nextCatchSeq;
        if (sSoulLinkState.snapshotInProgress) {
            sSoulLinkState.snapshotRestartNeeded = TRUE;
        } else {
            sSoulLinkState.fullSyncNeeded = TRUE;
        }
    } else if (list == sSoulLinkState.save.partnerMons) {
        sSoulLinkState.partnerCatchSeq[evictIdx] = ++sSoulLinkState.nextCatchSeq;
    }
    return evictIdx;
}

static BOOL SoulLink_MonRecordDiffers(const SoulLinkMonRecord *a, const SoulLinkMonRecord *b) {
    if (a->personality != b->personality) {
        return TRUE;
    }
    if (a->otId != b->otId) {
        return TRUE;
    }
    if (a->species != b->species) {
        return TRUE;
    }
    if (a->heldItem != b->heldItem) {
        return TRUE;
    }
    if (a->metLocation != b->metLocation) {
        return TRUE;
    }
    if (a->hp != b->hp) {
        return TRUE;
    }
    if (a->maxHp != b->maxHp) {
        return TRUE;
    }
    if (a->flags != b->flags) {
        return TRUE;
    }
    if (a->status != b->status) {
        return TRUE;
    }
    if (a->level != b->level) {
        return TRUE;
    }
    if (a->location != b->location) {
        return TRUE;
    }
    if (a->boxIdx != b->boxIdx) {
        return TRUE;
    }
    if (a->slotIdx != b->slotIdx) {
        return TRUE;
    }
    return FALSE;
}

static BOOL SoulLink_RecordFromPartyMon(
    Pokemon *mon,
    u8 slotIdx,
    const SoulLinkMonRecord *existing,
    BOOL allowNarcLookup,
    SoulLinkMonRecord *out
) {
    BOOL lock;
    u16 species;
    u32 personality;
    u32 otId;
    u16 heldItem;
    u16 metLocation;
    u16 hp;
    u16 maxHp;
    u32 status;
    u8 level;
    u8 form;
    u8 gender;
    BOOL isEgg;
    BOOL isShiny;
    u16 flags;

    MI_CpuClear8(out, sizeof(SoulLinkMonRecord));
    if (mon == NULL) {
        return FALSE;
    }

    lock = AcquireMonLock(mon);
    species = (u16)GetMonData(mon, MON_DATA_SPECIES, NULL);
    if (species == SPECIES_NONE) {
        ReleaseMonLock(mon, lock);
        return FALSE;
    }

    personality = GetMonData(mon, MON_DATA_PERSONALITY, NULL);
    otId = GetMonData(mon, MON_DATA_OT_ID, NULL);
    heldItem = (u16)GetMonData(mon, MON_DATA_HELD_ITEM, NULL);
    metLocation = (u16)GetMonData(mon, MON_DATA_MET_LOCATION, NULL);
    hp = (u16)GetMonData(mon, MON_DATA_HP, NULL);
    maxHp = (u16)GetMonData(mon, MON_DATA_MAX_HP, NULL);
    status = GetMonData(mon, MON_DATA_STATUS, NULL);
    level = (u8)GetMonData(mon, MON_DATA_LEVEL, NULL);
    form = (u8)GetMonData(mon, MON_DATA_FORM, NULL);
    isEgg = GetMonData(mon, MON_DATA_IS_EGG, NULL) != 0u;

    if (existing != NULL && existing->species == species) {
        gender = (u8)((existing->flags & SL_MON_FLAG_GENDER_MASK) >> SL_MON_FLAG_GENDER_SHIFT);
    } else if (allowNarcLookup) {
        gender = (u8)GetMonData(mon, MON_DATA_GENDER, NULL);
    } else {
        gender = 0u;
    }

    ReleaseMonLock(mon, lock);

    isShiny = CalcShininessByOtIdAndPersonality(otId, personality) != 0u;
    flags = (u16)(form & SL_MON_FLAG_FORM_MASK);
    flags |= (u16)(((u16)(gender & 0x03u)) << SL_MON_FLAG_GENDER_SHIFT);
    if (isEgg) {
        flags |= SL_MON_FLAG_IS_EGG;
    }
    if (isShiny) {
        flags |= SL_MON_FLAG_IS_SHINY;
    }
    if (existing != NULL) {
        if ((existing->flags & SL_MON_FLAG_IS_DEAD) != 0u) {
            flags |= SL_MON_FLAG_IS_DEAD;
        }
        if ((existing->flags & SL_MON_FLAG_PENDING_DEATH) != 0u) {
            flags |= SL_MON_FLAG_PENDING_DEATH;
        }
        if ((existing->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u) {
            flags |= SL_MON_FLAG_PENDING_RELEASE;
        }
        if ((existing->flags & SL_MON_FLAG_LOCAL_FAINT) != 0u) {
            flags |= SL_MON_FLAG_LOCAL_FAINT;
        }
        if ((existing->flags & SL_MON_FLAG_EXTRA_ROUTE_CATCH) != 0u) {
            flags |= SL_MON_FLAG_EXTRA_ROUTE_CATCH;
        }
        if ((existing->flags & SL_MON_FLAG_WILD_ENCOUNTER) != 0u) {
            flags |= SL_MON_FLAG_WILD_ENCOUNTER;
        }
    }
    if (!isEgg && hp == 0u && maxHp > 0u) {
        flags |= SL_MON_FLAG_IS_DEAD;
        // A linked death that already ran (no PENDING_DEATH left) may force HP to 0 when the
        // mon cannot be released; that is not a local faint.
        if (existing == NULL
            || (existing->flags & (SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH)) != SL_MON_FLAG_IS_DEAD
            || (existing->flags & SL_MON_FLAG_LOCAL_FAINT) != 0u) {
            flags |= SL_MON_FLAG_LOCAL_FAINT;
        }
    }

    out->personality = personality;
    out->otId = otId;
    out->species = species;
    out->heldItem = heldItem;
    out->metLocation = metLocation;
    out->hp = hp;
    out->maxHp = maxHp;
    out->flags = flags;
    out->status = status;
    out->level = level;
    out->location = (u8)(((flags & SL_MON_FLAG_IS_DEAD) != 0u) ? SL_LOC_FAINTED_DEAD : SL_LOC_PARTY);
    out->boxIdx = 0xFFu;
    out->slotIdx = slotIdx;
    out->lastUpdateTick = sSoulLinkState.frameTick;
    return TRUE;
}

static BOOL SoulLink_RecordFromBoxMon(
    BoxPokemon *boxMon,
    u8 boxIdx,
    u8 slotIdx,
    const SoulLinkMonRecord *existing,
    BOOL allowNarcLookup,
    SoulLinkMonRecord *out
) {
    BOOL lock;
    u16 species;
    u32 personality;
    u32 otId;
    u16 heldItem;
    u16 metLocation;
    u8 level;
    u8 form;
    u8 gender;
    BOOL isEgg;
    BOOL isShiny;
    u16 flags;

    MI_CpuClear8(out, sizeof(SoulLinkMonRecord));
    if (boxMon == NULL) {
        return FALSE;
    }

    lock = AcquireBoxMonLock(boxMon);
    species = (u16)GetBoxMonData(boxMon, MON_DATA_SPECIES, NULL);
    if (species == SPECIES_NONE) {
        ReleaseBoxMonLock(boxMon, lock);
        return FALSE;
    }

    personality = GetBoxMonData(boxMon, MON_DATA_PERSONALITY, NULL);
    otId = GetBoxMonData(boxMon, MON_DATA_OT_ID, NULL);
    heldItem = (u16)GetBoxMonData(boxMon, MON_DATA_HELD_ITEM, NULL);
    metLocation = (u16)GetBoxMonData(boxMon, MON_DATA_MET_LOCATION, NULL);
    form = (u8)GetBoxMonData(boxMon, MON_DATA_FORM, NULL);
    isEgg = GetBoxMonData(boxMon, MON_DATA_IS_EGG, NULL) != 0u;

    if (existing != NULL && existing->level > 0u) {
        level = existing->level;
    } else if (allowNarcLookup) {
        level = (u8)GetBoxMonData(boxMon, MON_DATA_LEVEL, NULL);
    } else {
        level = (u8)GetBoxMonData(boxMon, MON_DATA_MET_LEVEL, NULL);
    }

    if (existing != NULL && existing->species == species) {
        gender = (u8)((existing->flags & SL_MON_FLAG_GENDER_MASK) >> SL_MON_FLAG_GENDER_SHIFT);
    } else if (allowNarcLookup) {
        gender = (u8)GetBoxMonData(boxMon, MON_DATA_GENDER, NULL);
    } else {
        gender = 0u;
    }

    ReleaseBoxMonLock(boxMon, lock);

    isShiny = CalcShininessByOtIdAndPersonality(otId, personality) != 0u;
    flags = (u16)(form & SL_MON_FLAG_FORM_MASK);
    flags |= (u16)(((u16)(gender & 0x03u)) << SL_MON_FLAG_GENDER_SHIFT);
    if (isEgg) {
        flags |= SL_MON_FLAG_IS_EGG;
    }
    if (isShiny) {
        flags |= SL_MON_FLAG_IS_SHINY;
    }
    if (existing != NULL) {
        if ((existing->flags & SL_MON_FLAG_IS_DEAD) != 0u) {
            flags |= SL_MON_FLAG_IS_DEAD;
        }
        if ((existing->flags & SL_MON_FLAG_PENDING_DEATH) != 0u) {
            flags |= SL_MON_FLAG_PENDING_DEATH;
        }
        if ((existing->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u) {
            flags |= SL_MON_FLAG_PENDING_RELEASE;
        }
        if ((existing->flags & SL_MON_FLAG_LOCAL_FAINT) != 0u) {
            flags |= SL_MON_FLAG_LOCAL_FAINT;
        }
        if ((existing->flags & SL_MON_FLAG_EXTRA_ROUTE_CATCH) != 0u) {
            flags |= SL_MON_FLAG_EXTRA_ROUTE_CATCH;
        }
        if ((existing->flags & SL_MON_FLAG_WILD_ENCOUNTER) != 0u) {
            flags |= SL_MON_FLAG_WILD_ENCOUNTER;
        }
    }

    out->personality = personality;
    out->otId = otId;
    out->species = species;
    out->heldItem = heldItem;
    out->metLocation = metLocation;
    out->hp = (existing != NULL) ? existing->hp : 0u;
    out->maxHp = (existing != NULL) ? existing->maxHp : 0u;
    out->flags = flags;
    out->status = 0u;
    out->level = level;
    out->location = (u8)(((flags & SL_MON_FLAG_IS_DEAD) != 0u) ? SL_LOC_FAINTED_DEAD : SL_LOC_PC_BOX);
    out->boxIdx = boxIdx;
    out->slotIdx = slotIdx;
    out->lastUpdateTick = sSoulLinkState.frameTick;
    return TRUE;
}

static void SoulLink_ResetReceiveHistory(void) {
    sSoulLinkState.save.partnerTrainerId = 0u;
    MI_CpuClear8(sSoulLinkState.save.partnerTrainerName, sizeof(sSoulLinkState.save.partnerTrainerName));
    MI_CpuClear8(sSoulLinkState.save.partnerParty, sizeof(sSoulLinkState.save.partnerParty));
    MI_CpuClear8(sSoulLinkState.save.partnerMons, sizeof(sSoulLinkState.save.partnerMons));
    MI_CpuClear8(sSoulLinkState.save.partnerEncounters, sizeof(sSoulLinkState.save.partnerEncounters));

    sSoulLinkState.save.partnerPartyCount = 0u;
    sSoulLinkState.save.partnerMonCount = 0u;
    sSoulLinkState.save.partnerRevision = 0u;
    sSoulLinkState.save.partnerLastRecvSeq = 0u;
    sSoulLinkState.save.flags &= (u16)~(SL_SAVE_FLAG_PARTNER_REWIND_PENDING
                                        | SL_SAVE_FLAG_LINK_REWIND_PENDING
                                        | SL_SAVE_FLAG_ENCOUNTER_REWIND_PENDING);
    sSoulLinkState.committedSnapshotRev = 0u;
    sSoulLinkState.partnerSnapshotCommitted = FALSE;
    sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
    sSoulLinkState.desiredPartyApplyPending = FALSE;
    sSoulLinkState.partnerCapFlags = 0u;
    sSoulLinkState.pendingExcessCount = 0u;
    MI_CpuClear8(sSoulLinkState.partnerCatchSeq, sizeof(sSoulLinkState.partnerCatchSeq));
    sSoulLinkState.snapshotStageActive = FALSE;
    sSoulLinkState.snapshotStageRevision = 0u;
    sSoulLinkState.snapshotStageTotal = 0u;
    sSoulLinkState.snapshotStageNextIndex = 0u;
    sSoulLinkState.linkStageActive = FALSE;
    sSoulLinkState.linkStageRevision = 0u;
    sSoulLinkState.linkStageLeaderTid = 0u;
    sSoulLinkState.linkStageTotal = 0u;
    sSoulLinkState.linkStageNextIdx = 0u;
    sSoulLinkState.linkStageFlags = 0u;
}

static void SoulLink_ResetPartnerSessionState(void) {
    SoulLink_ResetReceiveHistory();
    MI_CpuClear8(sSoulLinkState.save.outbox, sizeof(sSoulLinkState.save.outbox));
    MI_CpuClear8(sSoulLinkState.save.pairs, sizeof(sSoulLinkState.save.pairs));
    sSoulLinkState.save.pairCount = 0u;
    sSoulLinkState.save.nextLinkId = 1u;
    sSoulLinkState.save.linkRevision = 0u;
    sSoulLinkState.save.flags &= (u16)~SL_SAVE_FLAG_INITIAL_LINK_DONE;
    sSoulLinkState.save.outboxHead = 0u;
    sSoulLinkState.save.outboxCount = 0u;
    sSoulLinkState.save.localNextEventSeq = 1u;
    sSoulLinkState.snapshotInProgress = FALSE;
    sSoulLinkState.snapshotNextIdx = 0u;
    sSoulLinkState.snapshotTxRevision = 0u;
    sSoulLinkState.snapshotTxTotal = 0u;
    sSoulLinkState.snapshotRestartNeeded = FALSE;
    sSoulLinkState.fullSyncNeeded = FALSE;
    sSoulLinkState.handshakePending = FALSE;
    sSoulLinkState.partyUpdatePending = FALSE;
    sSoulLinkState.outboxOverflowed = FALSE;
    sSoulLinkState.linkSyncInProgress = FALSE;
    sSoulLinkState.linkSyncNeeded = FALSE;
    sSoulLinkState.linkTxTotal = 0u;
    sSoulLinkState.linkTxNextIdx = 0u;
}

static void SoulLink_OutboxPush(const SoulLinkPayloadMonEvent *ev) {
    u8 tailIdx;

    if (sSoulLinkState.save.outboxCount >= SOULLINK_OUTBOX_CAPACITY) {
        sSoulLinkState.save.outboxHead = (u8)((sSoulLinkState.save.outboxHead + 1u) % SOULLINK_OUTBOX_CAPACITY);
        sSoulLinkState.save.outboxCount = (u8)(SOULLINK_OUTBOX_CAPACITY - 1u);
        sSoulLinkState.outboxOverflowed = TRUE;
    }

    tailIdx = (u8)((sSoulLinkState.save.outboxHead + sSoulLinkState.save.outboxCount) % SOULLINK_OUTBOX_CAPACITY);
    sSoulLinkState.save.outbox[tailIdx] = *ev;
    sSoulLinkState.save.outboxCount++;
}

static void SoulLink_OutboxAckUpTo(u16 ackedSeq) {
    BOOL popped = FALSE;

    if (ackedSeq == 0u) {
        return;
    }

    while (sSoulLinkState.save.outboxCount > 0u) {
        SoulLinkPayloadMonEvent *head = &sSoulLinkState.save.outbox[sSoulLinkState.save.outboxHead];
        s16 diff = (s16)(head->eventSeq - ackedSeq);
        if (diff <= 0) {
            sSoulLinkState.save.outboxHead = (u8)((sSoulLinkState.save.outboxHead + 1u) % SOULLINK_OUTBOX_CAPACITY);
            sSoulLinkState.save.outboxCount--;
            popped = TRUE;
        } else {
            break;
        }
    }

    if (popped) {
        SoulLink_MarkDirty();
    }
}

static void SoulLink_ReplayOutbox(u8 maxCount) {
    u8 i;
    u8 sent = 0u;

    if (!sSoulLinkState.partnerOnline || sSoulLinkState.save.outboxCount == 0u) {
        return;
    }

    for (i = 0u; i < sSoulLinkState.save.outboxCount && sent < maxCount; i++) {
        u8 idx = (u8)((sSoulLinkState.save.outboxHead + i) % SOULLINK_OUTBOX_CAPACITY);
        const SoulLinkPayloadMonEvent *ev = &sSoulLinkState.save.outbox[idx];
        if (!SoulLinkTransport_SendPacket(
                SL_PKT_MON_EVENT,
                SL_PKT_FLAG_NEEDS_ACK,
                SoulLink_AllocTxSeq(),
                ev,
                sizeof(SoulLinkPayloadMonEvent))) {
            break;
        }
        sent++;
    }
}

static void SoulLink_EmitLocalEvent(u8 eventType, const SoulLinkMonRecord *mon) {
    SoulLinkPayloadMonEvent ev;

    if (sSoulLinkState.isProcessingIncoming
        || mon == NULL
        || (eventType != SL_EV_ENCOUNTER_FAILED && mon->species == SPECIES_NONE)) {
        return;
    }

    sSoulLinkState.save.localRevision++;

    MI_CpuClear8(&ev, sizeof(ev));
    ev.eventSeq = SoulLink_AllocEventSeq();
    ev.eventType = eventType;
    ev.pad = 0u;
    ev.revision = sSoulLinkState.save.localRevision;
    ev.mon = *mon;

    SoulLink_OutboxPush(&ev);
    SoulLink_MarkDirty();

    if (sSoulLinkState.partnerOnline
        && !sSoulLinkState.handshakePending
        && !sSoulLinkState.snapshotInProgress
        && !sSoulLinkState.fullSyncNeeded
        && sSoulLinkState.save.outboxCount == 1u) {
        SoulLinkTransport_SendPacket(
            SL_PKT_MON_EVENT,
            SL_PKT_FLAG_NEEDS_ACK,
            SoulLink_AllocTxSeq(),
            &ev,
            sizeof(SoulLinkPayloadMonEvent)
        );
    }
}

static BOOL SoulLink_SendHandshake(SaveData *saveData) {
    SoulLinkPayloadHandshake hs;
    PlayerProfile *profile;
    const u16 *namePtr;
    u32 i;
    BOOL sent;

    MI_CpuClear8(&hs, sizeof(hs));
    hs.protoVersion = SOULLINK_PROTO_VERSION;
    hs.localNextEventSeq = sSoulLinkState.save.localNextEventSeq;
    hs.localRevision = sSoulLinkState.save.localRevision;
    // The relay may forward this before we know who joined. Only explicit
    // ACKs after synchronization can retire the recipient's events.
    hs.partnerLastRecvSeq = 0u;
    hs.capFlags = (u16)(SL_CAP_LINK_SYNC | SL_CAP_ENCOUNTER_SYNC | SL_CAP_PARTY_SYNC | SL_CAP_RANDOMIZER_SYNC);

    if (saveData != NULL) {
        profile = Save_PlayerData_GetProfile(saveData);
        if (profile != NULL) {
            hs.trainerId = PlayerProfile_GetTrainerID(profile);
            sSoulLinkState.save.localTrainerId = hs.trainerId;
            namePtr = PlayerProfile_GetNamePtr(profile);
            if (namePtr != NULL) {
                for (i = 0u; i < PLAYER_NAME_LENGTH + 1u; i++) {
                    hs.trainerName[i] = namePtr[i];
                }
            }
        }
    } else {
        hs.trainerId = sSoulLinkState.save.localTrainerId;
    }

    for (i = 0u; i < SOULLINK_ROOM_CODE_LEN; i++) {
        hs.roomCode[i] = sSoulLinkState.save.roomCode[i];
    }

    sent = SoulLinkTransport_SendPacket(
        SL_PKT_HANDSHAKE,
        0u,
        SoulLink_AllocTxSeq(),
        &hs,
        sizeof(SoulLinkPayloadHandshake)
    );
    sSoulLinkState.handshakePending = !sent;
    return sent;
}

static BOOL SoulLink_SendPartyUpdate(void) {
    SoulLinkPayloadPartyUpdate pkt;
    u8 i;
    BOOL sent;

    MI_CpuClear8(&pkt, sizeof(pkt));
    pkt.revision = sSoulLinkState.save.localRevision;
    pkt.partyCount = sSoulLinkState.save.localPartyCount;
    if (pkt.partyCount > PARTY_SIZE) {
        pkt.partyCount = PARTY_SIZE;
    }

    for (i = 0u; i < pkt.partyCount; i++) {
        pkt.party[i] = sSoulLinkState.save.localParty[i];
    }

    sent = SoulLinkTransport_SendPacket(
        SL_PKT_PARTY_UPDATE,
        0u,
        SoulLink_AllocTxSeq(),
        &pkt,
        sizeof(SoulLinkPayloadPartyUpdate)
    );
    sSoulLinkState.partyUpdatePending = !sent;
    return sent;
}

static void SoulLink_BeginFullSync(SaveData *saveData) {
    u16 total = sSoulLinkState.save.localMonCount;
    if (total > SOULLINK_MAX_TRACKED_MONS) {
        total = SOULLINK_MAX_TRACKED_MONS;
    }
    SoulLink_SendHandshake(saveData);
    SoulLink_SendPartyUpdate();
    sSoulLinkState.snapshotInProgress = TRUE;
    sSoulLinkState.snapshotRestartNeeded = FALSE;
    sSoulLinkState.fullSyncNeeded = FALSE;
    sSoulLinkState.snapshotNextIdx = 0u;
    sSoulLinkState.snapshotTxRevision = sSoulLinkState.save.localRevision;
    sSoulLinkState.snapshotTxTotal = total;
    sSoulLinkState.snapshotTxNextSeq = sSoulLinkState.save.localNextEventSeq;
    sSoulLinkState.outboxOverflowed = FALSE;
    if (sSoulLinkState.save.pairCount > 0u || (sSoulLinkState.save.flags & SL_SAVE_FLAG_INITIAL_LINK_DONE) != 0u) {
        sSoulLinkState.linkSyncNeeded = TRUE;
    }
    sSoulLinkState.encounterSyncPending = TRUE;
    sSoulLinkState.randomizerSyncPending = TRUE;
    if ((sSoulLinkState.localRuleFlags & SL_RULE_LINKED_PARTY) != 0u
        || (sSoulLinkState.save.effectiveRuleFlags & SL_RULE_LINKED_PARTY) != 0u) {
        sSoulLinkState.partySyncPending = TRUE;
    }
}

static void SoulLink_StepSnapshotTransfer(void) {
    SoulLinkPayloadSnapshotHeader hdr;
    u16 total;
    u16 start;
    u16 remaining;
    u8 count;
    u16 payloadLen;

    if (!sSoulLinkState.snapshotInProgress || !sSoulLinkState.partnerOnline) {
        return;
    }

    if (sSoulLinkState.snapshotRestartNeeded) {
        sSoulLinkState.snapshotRestartNeeded = FALSE;
        sSoulLinkState.snapshotNextIdx = 0u;
        sSoulLinkState.snapshotTxRevision = sSoulLinkState.save.localRevision;
        sSoulLinkState.snapshotTxTotal = sSoulLinkState.save.localMonCount;
        if (sSoulLinkState.snapshotTxTotal > SOULLINK_MAX_TRACKED_MONS) {
            sSoulLinkState.snapshotTxTotal = SOULLINK_MAX_TRACKED_MONS;
        }
        sSoulLinkState.snapshotTxNextSeq = sSoulLinkState.save.localNextEventSeq;
    }

    total = sSoulLinkState.snapshotTxTotal;
    if (total > sSoulLinkState.save.localMonCount) {
        total = sSoulLinkState.save.localMonCount;
    }
    if (total > SOULLINK_MAX_TRACKED_MONS) {
        total = SOULLINK_MAX_TRACKED_MONS;
    }

    start = sSoulLinkState.snapshotNextIdx;
    if (start > total) {
        start = total;
    }

    remaining = (u16)(total - start);
    if (remaining > SOULLINK_SNAPSHOT_CHUNK_MAX) {
        count = SOULLINK_SNAPSHOT_CHUNK_MAX;
    } else {
        count = (u8)remaining;
    }

    MI_CpuClear8(&hdr, sizeof(hdr));
    hdr.revision = sSoulLinkState.snapshotTxRevision;
    hdr.totalMons = total;
    hdr.startIndex = start;
    hdr.count = count;
    hdr.flags = (u8)(((u16)(start + count) >= total) ? SL_SNAPSHOT_FLAG_LAST_CHUNK : 0u);
    hdr.nextEventSeq = sSoulLinkState.snapshotTxNextSeq;

    MI_CpuCopy8(&hdr, sSoulLinkState.txScratch, sizeof(hdr));
    if (count > 0u) {
        MI_CpuCopy8(
            &sSoulLinkState.save.localMons[start],
            sSoulLinkState.txScratch + sizeof(hdr),
            (u32)count * sizeof(SoulLinkMonRecord)
        );
    }

    payloadLen = (u16)(sizeof(hdr) + (u32)count * sizeof(SoulLinkMonRecord));
    if (!SoulLinkTransport_SendPacket(
            SL_PKT_FULL_SNAPSHOT,
            0u,
            SoulLink_AllocTxSeq(),
            sSoulLinkState.txScratch,
            payloadLen)) {
        return;
    }

    sSoulLinkState.snapshotNextIdx = (u16)(start + count);
    if ((hdr.flags & SL_SNAPSHOT_FLAG_LAST_CHUNK) != 0u) {
        sSoulLinkState.snapshotInProgress = FALSE;
        SoulLink_ReplayOutbox(SOULLINK_MAX_OUTBOX_REPLAY_BURST);
    }
}

static void SoulLink_SendHeartbeat(void) {
    SoulLinkPayloadHeartbeat hb;

    hb.revision = sSoulLinkState.save.localRevision;
    hb.localMonCount = sSoulLinkState.save.localMonCount;
    hb.pad = 0u;

    SoulLinkTransport_SendPacket(
        SL_PKT_HEARTBEAT,
        0u,
        SoulLink_AllocTxSeq(),
        &hb,
        sizeof(SoulLinkPayloadHeartbeat)
    );
}

static void SoulLink_SendAck(u16 ackedSeq) {
    SoulLinkPayloadAck ack;

    ack.ackedEventSeq = ackedSeq;
    ack.pad = 0u;
    ack.partnerRevision = sSoulLinkState.save.localRevision;

    SoulLinkTransport_SendPacket(
        SL_PKT_ACK,
        0u,
        SoulLink_AllocTxSeq(),
        &ack,
        sizeof(SoulLinkPayloadAck)
    );
}

static void SoulLink_UpdatePartnerPartyFromEvent(const SoulLinkMonRecord *mon) {
    u8 i;

    for (i = 0u; i < PARTY_SIZE; i++) {
        if (sSoulLinkState.save.partnerParty[i].species != SPECIES_NONE
            && sSoulLinkState.save.partnerParty[i].personality == mon->personality
            && sSoulLinkState.save.partnerParty[i].otId == mon->otId) {
            if (mon->location == SL_LOC_PARTY || mon->location == SL_LOC_FAINTED_DEAD) {
                sSoulLinkState.save.partnerParty[i] = *mon;
            } else {
                MI_CpuClear8(&sSoulLinkState.save.partnerParty[i], sizeof(SoulLinkMonRecord));
            }
            return;
        }
    }

    if (mon->location == SL_LOC_PARTY && mon->slotIdx < PARTY_SIZE) {
        sSoulLinkState.save.partnerParty[mon->slotIdx] = *mon;
        if (sSoulLinkState.save.partnerPartyCount <= mon->slotIdx) {
            sSoulLinkState.save.partnerPartyCount = (u8)(mon->slotIdx + 1u);
        }
    }
}

static u32 SoulLink_NextRand(u32 *seed) {
    *seed = (*seed * 1103515245u) + 12345u;
    return (*seed >> 16u) & 0x7FFFu;
}

static BOOL SoulLink_IsMonLinkEligible(const SoulLinkMonRecord *mon) {
    if (mon == NULL || mon->species == SPECIES_NONE) {
        return FALSE;
    }
    if ((mon->flags & (SL_MON_FLAG_IS_EGG | SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH | SL_MON_FLAG_PENDING_RELEASE)) != 0u) {
        return FALSE;
    }
    if (mon->location == SL_LOC_NONE || mon->location == SL_LOC_FAINTED_DEAD || mon->location == SL_LOC_RELEASED) {
        return FALSE;
    }
    return TRUE;
}

static int SoulLink_FindPairByLocal(u32 personality, u32 otId) {
    u16 i;

    for (i = 0u; i < sSoulLinkState.save.pairCount; i++) {
        const SoulLinkPair *p = &sSoulLinkState.save.pairs[i];
        if (p->state != SL_PAIR_NONE
            && p->state != SL_PAIR_EXCESS_RELEASE
            && p->localPersonality == personality
            && p->localOtId == otId) {
            return (int)i;
        }
    }
    return -1;
}

static int SoulLink_FindPairByPartner(u32 personality, u32 otId) {
    u16 i;

    for (i = 0u; i < sSoulLinkState.save.pairCount; i++) {
        const SoulLinkPair *p = &sSoulLinkState.save.pairs[i];
        if (p->state != SL_PAIR_NONE
            && p->state != SL_PAIR_EXCESS_RELEASE
            && p->partnerPersonality == personality
            && p->partnerOtId == otId) {
            return (int)i;
        }
    }
    return -1;
}

static int SoulLink_FindPairByLinkId(u16 linkId) {
    u16 i;

    if (linkId == 0u) {
        return -1;
    }
    for (i = 0u; i < sSoulLinkState.save.pairCount; i++) {
        const SoulLinkPair *p = &sSoulLinkState.save.pairs[i];
        if (p->state != SL_PAIR_NONE
            && p->state != SL_PAIR_EXCESS_RELEASE
            && p->linkId == linkId) {
            return (int)i;
        }
    }
    return -1;
}

static u16 SoulLink_RuleFlagsFromBridge(u32 bridgeFlags) {
    u16 rules = 0u;

    if ((bridgeFlags & SL_BRIDGE_FLAG_RULE_LINKED_ENCOUNTERS) != 0u) {
        rules |= SL_RULE_LINKED_ENCOUNTERS;
    }
    if ((bridgeFlags & SL_BRIDGE_FLAG_RULE_DELETE_EXTRA) != 0u) {
        rules |= SL_RULE_DELETE_EXTRA;
    }
    if ((bridgeFlags & SL_BRIDGE_FLAG_RULE_LINKED_PARTY) != 0u) {
        rules |= SL_RULE_LINKED_PARTY;
    }
    return rules;
}

static u16 SoulLink_RandomizerFlagsFromBridge(u32 bridgeFlags) {
    u16 flags = 0u;

    if ((bridgeFlags & SL_BRIDGE_FLAG_RAND_SIMILAR_STRENGTH) != 0u) {
        flags |= RAND_FLAG_SIMILAR_STRENGTH;
    }
    if ((bridgeFlags & SL_BRIDGE_FLAG_RAND_BAN_LEGENDARIES) != 0u) {
        flags |= RAND_FLAG_BAN_LEGENDARIES;
    }
    if ((bridgeFlags & SL_BRIDGE_FLAG_RAND_MIN_CATCH_RATE) != 0u) {
        flags |= RAND_FLAG_MIN_CATCH_RATE;
    }
    if ((bridgeFlags & SL_BRIDGE_FLAG_RAND_BAN_EARLY_HAZARDS) != 0u) {
        flags |= RAND_FLAG_BAN_EARLY_HAZARDS;
    }
    if ((bridgeFlags & SL_BRIDGE_FLAG_RAND_SYNC_SEED) != 0u) {
        flags |= RAND_FLAG_SYNC_SEED;
    }
    if ((bridgeFlags & SL_BRIDGE_FLAG_RAND_ITEMS) != 0u) {
        flags |= RAND_FLAG_ITEMS;
    }
    return flags;
}

static BOOL SoulLink_IsLinkLeader(void) {
    u32 localTid = sSoulLinkState.save.localTrainerId;
    u32 partnerTid = sSoulLinkState.save.partnerTrainerId;
    u16 i;
    u32 minLocalPid = 0xFFFFFFFFu;
    u32 minLocalOt = 0xFFFFFFFFu;
    u32 minPartnerPid = 0xFFFFFFFFu;
    u32 minPartnerOt = 0xFFFFFFFFu;
    BOOL hasLocal = FALSE;
    BOOL hasPartner = FALSE;

    if (localTid == 0u || partnerTid == 0u) {
        return FALSE;
    }
    if (localTid != partnerTid) {
        return localTid < partnerTid;
    }

    for (i = 0u; i < sSoulLinkState.save.localMonCount; i++) {
        const SoulLinkMonRecord *m = &sSoulLinkState.save.localMons[i];
        if (m->species != SPECIES_NONE && m->location != SL_LOC_RELEASED) {
            if (!hasLocal || m->personality < minLocalPid || (m->personality == minLocalPid && m->otId < minLocalOt)) {
                minLocalPid = m->personality;
                minLocalOt = m->otId;
                hasLocal = TRUE;
            }
        }
    }
    for (i = 0u; i < sSoulLinkState.save.partnerMonCount; i++) {
        const SoulLinkMonRecord *m = &sSoulLinkState.save.partnerMons[i];
        if (m->species != SPECIES_NONE && m->location != SL_LOC_RELEASED) {
            if (!hasPartner || m->personality < minPartnerPid || (m->personality == minPartnerPid && m->otId < minPartnerOt)) {
                minPartnerPid = m->personality;
                minPartnerOt = m->otId;
                hasPartner = TRUE;
            }
        }
    }
    if (hasLocal && hasPartner) {
        if (minLocalPid != minPartnerPid) {
            return minLocalPid < minPartnerPid;
        }
        return minLocalOt < minPartnerOt;
    }
    return FALSE;
}

static u16 SoulLink_GetEffectiveRuleFlags(void) {
    if (sSoulLinkState.partnerOnline
        && !SoulLink_IsLinkLeader()
        && (sSoulLinkState.partnerCapFlags & (SL_CAP_ENCOUNTER_SYNC | SL_CAP_PARTY_SYNC)) != 0u) {
        return sSoulLinkState.save.effectiveRuleFlags;
    }
    return sSoulLinkState.localRuleFlags;
}

static BOOL SoulLink_IsLinkedEncountersEnabled(void) {
    return (SoulLink_GetEffectiveRuleFlags() & SL_RULE_LINKED_ENCOUNTERS) != 0u;
}

static BOOL SoulLink_IsDeleteExtraRouteCatchesEnabled(void) {
    u16 rules = SoulLink_GetEffectiveRuleFlags();
    return (rules & (SL_RULE_LINKED_ENCOUNTERS | SL_RULE_DELETE_EXTRA))
        == (SL_RULE_LINKED_ENCOUNTERS | SL_RULE_DELETE_EXTRA);
}

static BOOL SoulLink_IsLinkedPartyEnabled(void) {
    return (SoulLink_GetEffectiveRuleFlags() & SL_RULE_LINKED_PARTY) != 0u;
}

static BOOL SoulLink_IsTrackableEncounterMapSec(u16 mapSec) {
    if (mapSec < SOULLINK_ENCOUNTER_MAPSEC_BASE
        || mapSec >= (SOULLINK_ENCOUNTER_MAPSEC_BASE + SOULLINK_ENCOUNTER_MAPSEC_COUNT)) {
        return FALSE;
    }
    switch (mapSec) {
    case MAPSEC_GOLDENROD_CITY:
    case MAPSEC_LAVENDER_TOWN:
    case MAPSEC_INDIGO_PLATEAU:
    case MAPSEC_SAFFRON_CITY:
    case MAPSEC_POWER_PLANT:
    case MAPSEC_RADIO_TOWER:
    case MAPSEC_LIGHTHOUSE:
    case MAPSEC_GOLDENROD_TUNNEL:
    case MAPSEC_POKEATHLON_DOME:
    case MAPSEC_SS_AQUA:
    case MAPSEC_SAFARI_ZONE_GATE:
    case MAPSEC_FRONTIER_ACCESS:
    case MAPSEC_BELLCHIME_TRAIL:
    case MAPSEC_SINJOH_RUINS:
    case MAPSEC_POKEWALKER:
    case MAPSEC_CLIFF_EDGE_GATE:
        return FALSE;
    default:
        return TRUE;
    }
}

static u8 SoulLink_GetEncounterState(const u8 *buf, u16 mapSec) {
    u32 idx;
    u32 byteIdx;
    u32 shift;

    if (buf == NULL || !SoulLink_IsTrackableEncounterMapSec(mapSec)) {
        return SL_ENC_UNVISITED;
    }
    idx = (u32)(mapSec - SOULLINK_ENCOUNTER_MAPSEC_BASE);
    byteIdx = idx >> 2u;
    shift = (idx & 3u) * 2u;
    if (byteIdx >= SOULLINK_ENCOUNTER_BYTES) {
        return SL_ENC_UNVISITED;
    }
    return (u8)((buf[byteIdx] >> shift) & 0x03u);
}

static void SoulLink_SetEncounterState(u8 *buf, u16 mapSec, u8 state) {
    u32 idx;
    u32 byteIdx;
    u32 shift;

    if (buf == NULL || !SoulLink_IsTrackableEncounterMapSec(mapSec)) {
        return;
    }
    idx = (u32)(mapSec - SOULLINK_ENCOUNTER_MAPSEC_BASE);
    byteIdx = idx >> 2u;
    shift = (idx & 3u) * 2u;
    if (byteIdx >= SOULLINK_ENCOUNTER_BYTES) {
        return;
    }
    buf[byteIdx] = (u8)((buf[byteIdx] & ~(0x03u << shift)) | ((state & 0x03u) << shift));
}

static BOOL SoulLink_SendEncounterSync(void) {
    SoulLinkPayloadEncounterSync pkt;
    BOOL sent;

    MI_CpuClear8(&pkt, sizeof(pkt));
    pkt.encounterRevision = sSoulLinkState.save.encounterRevision;
    pkt.ruleFlags = SoulLink_GetEffectiveRuleFlags();
    pkt.pad = 0u;
    MI_CpuCopy8(sSoulLinkState.save.localEncounters, pkt.encounters, SOULLINK_ENCOUNTER_BYTES);

    sent = SoulLinkTransport_SendPacket(
        SL_PKT_ENCOUNTER_SYNC,
        0u,
        SoulLink_AllocTxSeq(),
        &pkt,
        sizeof(SoulLinkPayloadEncounterSync)
    );
    sSoulLinkState.encounterSyncPending = !sent;
    return sent;
}

static BOOL SoulLink_SendPartySync(BOOL bumpRevision) {
    SoulLinkPayloadPartySync pkt;
    u8 i;
    u8 outCount = 0u;
    BOOL sent;

    if (!SoulLink_IsLinkedPartyEnabled()) {
        sSoulLinkState.partySyncPending = FALSE;
        return FALSE;
    }

    if (bumpRevision) {
        sSoulLinkState.save.partySyncRevision++;
        SoulLink_MarkDirty();
    }

    MI_CpuClear8(&pkt, sizeof(pkt));
    pkt.partySyncRevision = sSoulLinkState.save.partySyncRevision;
    pkt.originTrainerId = sSoulLinkState.save.localTrainerId;

    for (i = 0u; i < sSoulLinkState.save.localPartyCount && i < PARTY_SIZE; i++) {
        const SoulLinkMonRecord *m = &sSoulLinkState.save.localParty[i];
        int pairIdx;
        if (m->species == SPECIES_NONE
            || (m->flags & (SL_MON_FLAG_IS_EGG | SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH | SL_MON_FLAG_PENDING_RELEASE)) != 0u) {
            continue;
        }
        pairIdx = SoulLink_FindPairByLocal(m->personality, m->otId);
        if (pairIdx >= 0 && sSoulLinkState.save.pairs[pairIdx].state == SL_PAIR_ACTIVE) {
            u16 lid = sSoulLinkState.save.pairs[pairIdx].linkId;
            if (lid != 0u && outCount < PARTY_SIZE) {
                pkt.activeLinkIds[outCount++] = lid;
            }
        }
    }
    pkt.activeLinkCount = outCount;

    sent = SoulLinkTransport_SendPacket(
        SL_PKT_PARTY_SYNC,
        0u,
        SoulLink_AllocTxSeq(),
        &pkt,
        sizeof(SoulLinkPayloadPartySync)
    );
    sSoulLinkState.partySyncPending = !sent;
    return sent;
}

static u16 SoulLink_AllocLinkId(void) {
    u16 id = sSoulLinkState.save.nextLinkId;
    if (id == 0u) {
        id = 1u;
    }
    sSoulLinkState.save.nextLinkId = (u16)(id + 1u);
    if (sSoulLinkState.save.nextLinkId == 0u) {
        sSoulLinkState.save.nextLinkId = 1u;
    }
    return id;
}

static void SoulLink_MarkLocalMonPendingDeath(u32 personality, u32 otId) {
    int idx = SoulLink_FindMonIndex(
        sSoulLinkState.save.localMons,
        sSoulLinkState.save.localMonCount,
        personality,
        otId
    );
    if (idx < 0) {
        return;
    }
    if (sSoulLinkState.save.localMons[idx].location == SL_LOC_RELEASED) {
        sSoulLinkState.save.localMons[idx].flags |= SL_MON_FLAG_IS_DEAD;
        return;
    }
    if ((sSoulLinkState.save.localMons[idx].flags & SL_MON_FLAG_PENDING_DEATH) == 0u
        || (sSoulLinkState.save.localMons[idx].flags & SL_MON_FLAG_IS_DEAD) == 0u) {
        sSoulLinkState.save.localMons[idx].flags |= (u16)(SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH);
        SoulLink_MarkDirty();
    }
}

static void SoulLink_OnPartnerMonDied(u32 partnerPersonality, u32 partnerOtId) {
    int pairIdx = SoulLink_FindPairByPartner(partnerPersonality, partnerOtId);
    SoulLinkPair *pair;

    if (pairIdx < 0) {
        return;
    }
    pair = &sSoulLinkState.save.pairs[pairIdx];
    if (pair->state == SL_PAIR_DEAD) {
        return;
    }
    pair->state = SL_PAIR_DEAD;
    pair->flags |= SL_PAIR_FLAG_LOCAL_DEATH_PENDING;
    SoulLink_MarkLocalMonPendingDeath(pair->localPersonality, pair->localOtId);
    SoulLink_MarkDirty();
}

static void SoulLink_OnLocalMonDied(u32 localPersonality, u32 localOtId) {
    int pairIdx = SoulLink_FindPairByLocal(localPersonality, localOtId);

    if (pairIdx < 0) {
        return;
    }
    if (sSoulLinkState.save.pairs[pairIdx].state != SL_PAIR_DEAD) {
        sSoulLinkState.save.pairs[pairIdx].state = SL_PAIR_DEAD;
        SoulLink_MarkDirty();
    }
}

static void SoulLink_BeginLinkSync(void) {
    u16 total = 0u;
    u16 i;

    if (!SoulLink_IsLinkLeader()) {
        return;
    }

    for (i = 0u; i < sSoulLinkState.save.pairCount && total < SOULLINK_MAX_TRACKED_MONS; i++) {
        SoulLinkPair wirePair = sSoulLinkState.save.pairs[i];
        wirePair.flags &= (u8)~SL_PAIR_FLAG_LOCAL_DEATH_PENDING;
        sSoulLinkState.linkTxBuf[total++] = wirePair;
    }
    for (i = 0u; i < sSoulLinkState.save.partnerMonCount && total < SOULLINK_MAX_TRACKED_MONS; i++) {
        const SoulLinkMonRecord *pm = &sSoulLinkState.save.partnerMons[i];
        if (pm->species != SPECIES_NONE
            && pm->location != SL_LOC_RELEASED
            && (pm->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u) {
            SoulLinkPair *ex = &sSoulLinkState.linkTxBuf[total++];
            MI_CpuClear8(ex, sizeof(SoulLinkPair));
            ex->partnerPersonality = pm->personality;
            ex->partnerOtId = pm->otId;
            ex->state = SL_PAIR_EXCESS_RELEASE;
        }
    }

    sSoulLinkState.linkTxRevision = sSoulLinkState.save.linkRevision;
    sSoulLinkState.linkTxTotal = total;
    sSoulLinkState.linkTxNextIdx = 0u;
    sSoulLinkState.linkTxFlags = (u8)(((sSoulLinkState.save.flags & SL_SAVE_FLAG_INITIAL_LINK_DONE) != 0u)
                                      ? SL_LINK_SYNC_FLAG_INITIAL_LINK
                                      : 0u);
    sSoulLinkState.linkSyncInProgress = TRUE;
    sSoulLinkState.linkSyncNeeded = FALSE;
}

static void SoulLink_StepLinkSyncTransfer(void) {
    SoulLinkPayloadLinkSyncHeader hdr;
    u16 total;
    u16 start;
    u16 remaining;
    u8 count;
    u16 payloadLen;

    if (!sSoulLinkState.linkSyncInProgress || !sSoulLinkState.partnerOnline) {
        return;
    }

    total = sSoulLinkState.linkTxTotal;
    if (total > SOULLINK_MAX_TRACKED_MONS) {
        total = SOULLINK_MAX_TRACKED_MONS;
    }
    start = sSoulLinkState.linkTxNextIdx;
    if (start > total) {
        start = total;
    }

    remaining = (u16)(total - start);
    if (remaining > SOULLINK_LINK_SYNC_CHUNK_MAX) {
        count = SOULLINK_LINK_SYNC_CHUNK_MAX;
    } else {
        count = (u8)remaining;
    }

    MI_CpuClear8(&hdr, sizeof(hdr));
    hdr.linkRevision = sSoulLinkState.linkTxRevision;
    hdr.leaderTrainerId = sSoulLinkState.save.localTrainerId;
    hdr.totalEntries = total;
    hdr.startIndex = start;
    hdr.count = count;
    hdr.flags = sSoulLinkState.linkTxFlags;
    if ((u16)(start + count) >= total) {
        hdr.flags |= SL_LINK_SYNC_FLAG_LAST_CHUNK;
    }
    hdr.ruleFlags = SoulLink_GetEffectiveRuleFlags();

    MI_CpuCopy8(&hdr, sSoulLinkState.txScratch, sizeof(hdr));
    if (count > 0u) {
        MI_CpuCopy8(
            &sSoulLinkState.linkTxBuf[start],
            sSoulLinkState.txScratch + sizeof(hdr),
            (u32)count * sizeof(SoulLinkPair)
        );
    }

    payloadLen = (u16)(sizeof(hdr) + (u32)count * sizeof(SoulLinkPair));
    if (!SoulLinkTransport_SendPacket(
            SL_PKT_LINK_SYNC,
            0u,
            SoulLink_AllocTxSeq(),
            sSoulLinkState.txScratch,
            payloadLen)) {
        return;
    }

    sSoulLinkState.linkTxNextIdx = (u16)(start + count);
    if ((hdr.flags & SL_LINK_SYNC_FLAG_LAST_CHUNK) != 0u) {
        sSoulLinkState.linkSyncInProgress = FALSE;
    }
}

static void SoulLink_SortPoolByCatchSeq(u16 *pool, u16 count, const u32 *seqTable) {
    u16 i;
    u16 j;

    for (i = 1u; i < count; i++) {
        u16 key = pool[i];
        u32 keySeq = seqTable[key];
        j = i;
        while (j > 0u && seqTable[pool[j - 1u]] > keySeq) {
            pool[j] = pool[j - 1u];
            j--;
        }
        pool[j] = key;
    }
}

static void SoulLink_EvaluateLinks(void) {
    u16 localPool[SOULLINK_MAX_TRACKED_MONS];
    u16 partnerPool[SOULLINK_MAX_TRACKED_MONS];
    u16 localCount = 0u;
    u16 partnerCount = 0u;
    u16 i;
    BOOL initialLinkDone;

    if (!sSoulLinkState.partnerOnline
        || sSoulLinkState.snapshotInProgress
        || sSoulLinkState.snapshotStageActive
        || !sSoulLinkState.partnerSnapshotCommitted
        || (sSoulLinkState.partnerCapFlags & SL_CAP_LINK_SYNC) == 0u) {
        return;
    }
    if (!SoulLink_IsLinkLeader()) {
        return;
    }

    for (i = 0u; i < sSoulLinkState.save.localMonCount; i++) {
        const SoulLinkMonRecord *m = &sSoulLinkState.save.localMons[i];
        if (SoulLink_IsMonLinkEligible(m) && SoulLink_FindPairByLocal(m->personality, m->otId) < 0) {
            localPool[localCount++] = i;
        }
    }
    for (i = 0u; i < sSoulLinkState.save.partnerMonCount; i++) {
        const SoulLinkMonRecord *m = &sSoulLinkState.save.partnerMons[i];
        if (SoulLink_IsMonLinkEligible(m) && SoulLink_FindPairByPartner(m->personality, m->otId) < 0) {
            partnerPool[partnerCount++] = i;
        }
    }

    initialLinkDone = (sSoulLinkState.save.flags & SL_SAVE_FLAG_INITIAL_LINK_DONE) != 0u;
    if (SoulLink_IsLinkedEncountersEnabled()) {
        u16 localQueue[SOULLINK_MAX_TRACKED_MONS];
        u16 partnerQueue[SOULLINK_MAX_TRACKED_MONS];
        u16 localQueueCount = 0u;
        u16 partnerQueueCount = 0u;
        u16 mapSec;
        BOOL changed = FALSE;
        BOOL deleteExtra = SoulLink_IsDeleteExtraRouteCatchesEnabled();

        // Wait for partner's encounter bitmap; refuse linked-encounter pairing if partner lacks capability.
        if ((sSoulLinkState.partnerCapFlags & SL_CAP_ENCOUNTER_SYNC) == 0u
            || !sSoulLinkState.partnerEncounterSyncCommitted) {
            return;
        }

        // 1. Enforce failed encounters and pair first wild catches per trackable HGSS location.
        for (mapSec = SOULLINK_ENCOUNTER_MAPSEC_BASE;
             mapSec < (SOULLINK_ENCOUNTER_MAPSEC_BASE + SOULLINK_ENCOUNTER_MAPSEC_COUNT);
             mapSec++) {
            u8 localEnc;
            u8 partnerEnc;
            int localMonIdx = -1;
            int partnerMonIdx = -1;

            if (!SoulLink_IsTrackableEncounterMapSec(mapSec)) {
                continue;
            }
            localEnc = SoulLink_GetEncounterState(sSoulLinkState.save.localEncounters, mapSec);
            partnerEnc = SoulLink_GetEncounterState(sSoulLinkState.save.partnerEncounters, mapSec);

            for (i = 0u; i < localCount; i++) {
                u16 idx = localPool[i];
                const SoulLinkMonRecord *m = &sSoulLinkState.save.localMons[idx];
                if (m->metLocation == mapSec
                    && (m->flags & SL_MON_FLAG_WILD_ENCOUNTER) != 0u
                    && (m->flags & SL_MON_FLAG_EXTRA_ROUTE_CATCH) == 0u) {
                    if (localMonIdx < 0
                        || sSoulLinkState.localCatchSeq[idx] < sSoulLinkState.localCatchSeq[localMonIdx]) {
                        localMonIdx = (int)idx;
                    }
                }
            }
            for (i = 0u; i < partnerCount; i++) {
                u16 idx = partnerPool[i];
                const SoulLinkMonRecord *m = &sSoulLinkState.save.partnerMons[idx];
                if (m->metLocation == mapSec
                    && (m->flags & SL_MON_FLAG_WILD_ENCOUNTER) != 0u
                    && (m->flags & SL_MON_FLAG_EXTRA_ROUTE_CATCH) == 0u) {
                    if (partnerMonIdx < 0
                        || sSoulLinkState.partnerCatchSeq[idx] < sSoulLinkState.partnerCatchSeq[partnerMonIdx]) {
                        partnerMonIdx = (int)idx;
                    }
                }
            }

            if (localEnc == SL_ENC_CAUGHT && partnerEnc == SL_ENC_FAILED) {
                if (localMonIdx >= 0) {
                    sSoulLinkState.save.localMons[localMonIdx].flags |= SL_MON_FLAG_PENDING_RELEASE;
                    changed = TRUE;
                }
            } else if (partnerEnc == SL_ENC_CAUGHT && localEnc == SL_ENC_FAILED) {
                if (partnerMonIdx >= 0) {
                    sSoulLinkState.save.partnerMons[partnerMonIdx].flags |= SL_MON_FLAG_PENDING_RELEASE;
                    changed = TRUE;
                }
            } else if (localEnc == SL_ENC_CAUGHT && partnerEnc == SL_ENC_CAUGHT) {
                if (localMonIdx >= 0
                    && partnerMonIdx >= 0
                    && sSoulLinkState.save.pairCount < SOULLINK_MAX_PAIRS) {
                    const SoulLinkMonRecord *lm = &sSoulLinkState.save.localMons[localMonIdx];
                    const SoulLinkMonRecord *pm = &sSoulLinkState.save.partnerMons[partnerMonIdx];
                    SoulLinkPair *p = &sSoulLinkState.save.pairs[sSoulLinkState.save.pairCount++];
                    MI_CpuClear8(p, sizeof(SoulLinkPair));
                    p->localPersonality = lm->personality;
                    p->localOtId = lm->otId;
                    p->partnerPersonality = pm->personality;
                    p->partnerOtId = pm->otId;
                    p->linkId = SoulLink_AllocLinkId();
                    p->state = SL_PAIR_ACTIVE;
                    p->flags = 0u;
                    changed = TRUE;
                }
            }
        }

        // 2. Collect non-route-bound mons (starters, gifts, trades, and extra route catches).
        for (i = 0u; i < localCount; i++) {
            SoulLinkMonRecord *m = &sSoulLinkState.save.localMons[localPool[i]];
            BOOL isExtra = (m->flags & SL_MON_FLAG_EXTRA_ROUTE_CATCH) != 0u;
            BOOL isRouteBound = SoulLink_IsTrackableEncounterMapSec(m->metLocation)
                && (m->flags & SL_MON_FLAG_WILD_ENCOUNTER) != 0u
                && !isExtra
                && SoulLink_GetEncounterState(sSoulLinkState.save.localEncounters, m->metLocation) != SL_ENC_UNVISITED;
            if (!SoulLink_IsMonLinkEligible(m) || SoulLink_FindPairByLocal(m->personality, m->otId) >= 0) {
                continue;
            }
            if (isExtra && deleteExtra) {
                m->flags |= SL_MON_FLAG_PENDING_RELEASE;
                changed = TRUE;
                continue;
            }
            if (!isRouteBound) {
                localQueue[localQueueCount++] = localPool[i];
            }
        }
        for (i = 0u; i < partnerCount; i++) {
            SoulLinkMonRecord *m = &sSoulLinkState.save.partnerMons[partnerPool[i]];
            BOOL isExtra = (m->flags & SL_MON_FLAG_EXTRA_ROUTE_CATCH) != 0u;
            BOOL isRouteBound = SoulLink_IsTrackableEncounterMapSec(m->metLocation)
                && (m->flags & SL_MON_FLAG_WILD_ENCOUNTER) != 0u
                && !isExtra
                && SoulLink_GetEncounterState(sSoulLinkState.save.partnerEncounters, m->metLocation) != SL_ENC_UNVISITED;
            if (!SoulLink_IsMonLinkEligible(m) || SoulLink_FindPairByPartner(m->personality, m->otId) >= 0) {
                continue;
            }
            if (isExtra && deleteExtra) {
                m->flags |= SL_MON_FLAG_PENDING_RELEASE;
                changed = TRUE;
                continue;
            }
            if (!isRouteBound) {
                partnerQueue[partnerQueueCount++] = partnerPool[i];
            }
        }

        // 3. Pair starters, gifts, and (when delete_extra_route_catches is OFF) extra catches by queue order.
        if (localQueueCount > 0u && partnerQueueCount > 0u) {
            u16 pairNum;
            SoulLink_SortPoolByCatchSeq(localQueue, localQueueCount, sSoulLinkState.localCatchSeq);
            SoulLink_SortPoolByCatchSeq(partnerQueue, partnerQueueCount, sSoulLinkState.partnerCatchSeq);
            pairNum = (localQueueCount < partnerQueueCount) ? localQueueCount : partnerQueueCount;
            for (i = 0u; i < pairNum && sSoulLinkState.save.pairCount < SOULLINK_MAX_PAIRS; i++) {
                const SoulLinkMonRecord *lm = &sSoulLinkState.save.localMons[localQueue[i]];
                const SoulLinkMonRecord *pm = &sSoulLinkState.save.partnerMons[partnerQueue[i]];
                SoulLinkPair *p = &sSoulLinkState.save.pairs[sSoulLinkState.save.pairCount++];
                MI_CpuClear8(p, sizeof(SoulLinkPair));
                p->localPersonality = lm->personality;
                p->localOtId = lm->otId;
                p->partnerPersonality = pm->personality;
                p->partnerOtId = pm->otId;
                p->linkId = SoulLink_AllocLinkId();
                p->state = SL_PAIR_ACTIVE;
                p->flags = 0u;
                changed = TRUE;
            }
        }

        if (changed) {
            sSoulLinkState.save.flags |= SL_SAVE_FLAG_INITIAL_LINK_DONE;
            sSoulLinkState.save.linkRevision++;
            if (SoulLink_IsLinkedPartyEnabled() && !sSoulLinkState.isApplyingPartySync) {
                sSoulLinkState.localPartySyncDirty = TRUE;
            }
            SoulLink_MarkDirty();
            SoulLink_BeginLinkSync();
        }
        return;
    }

    if (!initialLinkDone) {
        u16 pairNum;
        if (localCount == 0u || partnerCount == 0u) {
            return;
        }

        pairNum = (localCount < partnerCount) ? localCount : partnerCount;
        // Reject oversized initial links before shuffling or scheduling any releases
        // so neither roster loses non-excess Pokemon due to pair table capacity.
        if (pairNum > SOULLINK_MAX_PAIRS) {
            return;
        }

        // If either trainer already has >1 Pokemon at initial link, shuffle both pools randomly.
        if (localCount > 1u || partnerCount > 1u) {
            u32 seed = sSoulLinkState.frameTick
                ^ sSoulLinkState.save.localTrainerId
                ^ (sSoulLinkState.save.partnerTrainerId << 1u)
                ^ 0xA5A55A5Au;
            for (i = localCount; i > 1u; i--) {
                u16 j = (u16)(SoulLink_NextRand(&seed) % i);
                u16 tmp = localPool[i - 1u];
                localPool[i - 1u] = localPool[j];
                localPool[j] = tmp;
            }
            for (i = partnerCount; i > 1u; i--) {
                u16 j = (u16)(SoulLink_NextRand(&seed) % i);
                u16 tmp = partnerPool[i - 1u];
                partnerPool[i - 1u] = partnerPool[j];
                partnerPool[j] = tmp;
            }
        }

        for (i = 0u; i < pairNum && sSoulLinkState.save.pairCount < SOULLINK_MAX_PAIRS; i++) {
            const SoulLinkMonRecord *lm = &sSoulLinkState.save.localMons[localPool[i]];
            const SoulLinkMonRecord *pm = &sSoulLinkState.save.partnerMons[partnerPool[i]];
            SoulLinkPair *p = &sSoulLinkState.save.pairs[sSoulLinkState.save.pairCount++];
            MI_CpuClear8(p, sizeof(SoulLinkPair));
            p->localPersonality = lm->personality;
            p->localOtId = lm->otId;
            p->partnerPersonality = pm->personality;
            p->partnerOtId = pm->otId;
            p->linkId = SoulLink_AllocLinkId();
            p->state = SL_PAIR_ACTIVE;
            p->flags = 0u;
        }

        // Permanently release any excess unlinked Pokemon beyond the created pairs.
        for (i = pairNum; i < localCount; i++) {
            sSoulLinkState.save.localMons[localPool[i]].flags |= SL_MON_FLAG_PENDING_RELEASE;
        }
        for (i = pairNum; i < partnerCount; i++) {
            sSoulLinkState.save.partnerMons[partnerPool[i]].flags |= SL_MON_FLAG_PENDING_RELEASE;
        }

        sSoulLinkState.save.flags |= SL_SAVE_FLAG_INITIAL_LINK_DONE;
        sSoulLinkState.save.linkRevision++;
        if (SoulLink_IsLinkedPartyEnabled() && !sSoulLinkState.isApplyingPartySync) {
            sSoulLinkState.localPartySyncDirty = TRUE;
        }
        SoulLink_MarkDirty();
        SoulLink_BeginLinkSync();
        return;
    }

    // Subsequent catches: auto-link in stable catch order without releasing waiting catches.
    if (localCount > 0u && partnerCount > 0u) {
        u16 pairNum;
        BOOL added = FALSE;
        SoulLink_SortPoolByCatchSeq(localPool, localCount, sSoulLinkState.localCatchSeq);
        SoulLink_SortPoolByCatchSeq(partnerPool, partnerCount, sSoulLinkState.partnerCatchSeq);
        pairNum = (localCount < partnerCount) ? localCount : partnerCount;
        for (i = 0u; i < pairNum && sSoulLinkState.save.pairCount < SOULLINK_MAX_PAIRS; i++) {
            const SoulLinkMonRecord *lm = &sSoulLinkState.save.localMons[localPool[i]];
            const SoulLinkMonRecord *pm = &sSoulLinkState.save.partnerMons[partnerPool[i]];
            SoulLinkPair *p = &sSoulLinkState.save.pairs[sSoulLinkState.save.pairCount++];
            MI_CpuClear8(p, sizeof(SoulLinkPair));
            p->localPersonality = lm->personality;
            p->localOtId = lm->otId;
            p->partnerPersonality = pm->personality;
            p->partnerOtId = pm->otId;
            p->linkId = SoulLink_AllocLinkId();
            p->state = SL_PAIR_ACTIVE;
            p->flags = 0u;
            added = TRUE;
        }
        if (added) {
            sSoulLinkState.save.linkRevision++;
            if (SoulLink_IsLinkedPartyEnabled() && !sSoulLinkState.isApplyingPartySync) {
                sSoulLinkState.localPartySyncDirty = TRUE;
            }
            SoulLink_MarkDirty();
            SoulLink_BeginLinkSync();
        }
    }
}

static void SoulLink_HandleLinkSync(const u8 *payload, u16 payloadLen) {
    SoulLinkPayloadLinkSyncHeader sh;
    u32 neededBytes;
    u16 i;

    if (payloadLen < sizeof(SoulLinkPayloadLinkSyncHeader)) {
        return;
    }
    MI_CpuCopy8(payload, &sh, sizeof(sh));
    if (sh.totalEntries > SOULLINK_MAX_TRACKED_MONS
        || sh.count > SOULLINK_LINK_SYNC_CHUNK_MAX
        || ((u32)sh.startIndex + (u32)sh.count) > (u32)sh.totalEntries) {
        sSoulLinkState.linkStageActive = FALSE;
        return;
    }

    neededBytes = sizeof(SoulLinkPayloadLinkSyncHeader) + (u32)sh.count * sizeof(SoulLinkPair);
    if ((u32)payloadLen < neededBytes) {
        sSoulLinkState.linkStageActive = FALSE;
        return;
    }

    // Only accept link sync from the partner (non-leader side).
    if (SoulLink_IsLinkLeader()) {
        return;
    }

    if (sh.startIndex == 0u) {
        MI_CpuClear8(sSoulLinkState.linkStage, sizeof(sSoulLinkState.linkStage));
        sSoulLinkState.linkStageActive = TRUE;
        sSoulLinkState.linkStageRevision = sh.linkRevision;
        sSoulLinkState.linkStageLeaderTid = sh.leaderTrainerId;
        sSoulLinkState.linkStageTotal = sh.totalEntries;
        sSoulLinkState.linkStageNextIdx = 0u;
        sSoulLinkState.linkStageFlags = sh.flags;
    } else if (!sSoulLinkState.linkStageActive
               || sh.linkRevision != sSoulLinkState.linkStageRevision
               || sh.leaderTrainerId != sSoulLinkState.linkStageLeaderTid
               || sh.totalEntries != sSoulLinkState.linkStageTotal
               || sh.startIndex != sSoulLinkState.linkStageNextIdx) {
        sSoulLinkState.linkStageActive = FALSE;
        return;
    }

    for (i = 0u; i < sh.count; i++) {
        MI_CpuCopy8(
            payload + sizeof(SoulLinkPayloadLinkSyncHeader) + (u32)i * sizeof(SoulLinkPair),
            &sSoulLinkState.linkStage[sh.startIndex + i],
            sizeof(SoulLinkPair)
        );
    }
    sSoulLinkState.linkStageNextIdx = (u16)(sh.startIndex + sh.count);

    if ((sh.flags & SL_LINK_SYNC_FLAG_LAST_CHUNK) != 0u) {
        BOOL linkRewindPending = (sSoulLinkState.save.flags & SL_SAVE_FLAG_LINK_REWIND_PENDING) != 0u;
        // Until the leader's replacement roster commits, partnerMons still describes the
        // abandoned history, so only the pair state sent by the leader says whether its mon died.
        BOOL partnerRosterStale = (sSoulLinkState.save.flags & SL_SAVE_FLAG_PARTNER_REWIND_PENDING) != 0u;
        if (sSoulLinkState.linkStageNextIdx == sSoulLinkState.linkStageTotal
            && (linkRewindPending || sh.linkRevision >= sSoulLinkState.save.linkRevision)) {
            SoulLinkPair prevPairs[SOULLINK_MAX_PAIRS];
            // Local roster entries whose unexecuted linked death was canceled by the rewind below.
            u32 rewindCanceledDeath[(SOULLINK_MAX_TRACKED_MONS + 31u) / 32u];
            u16 prevPairCount = sSoulLinkState.save.pairCount;
            if (prevPairCount > SOULLINK_MAX_PAIRS) {
                prevPairCount = SOULLINK_MAX_PAIRS;
            }
            if (!linkRewindPending && prevPairCount > 0u) {
                MI_CpuCopy8(sSoulLinkState.save.pairs, prevPairs, (u32)prevPairCount * sizeof(SoulLinkPair));
            } else {
                prevPairCount = 0u;
            }

            MI_CpuClear8(rewindCanceledDeath, sizeof(rewindCanceledDeath));
            if (linkRewindPending) {
                u16 m;
                // The leader rewound, so unexecuted partner-linked deaths and leader-issued
                // releases came from the abandoned link history. Cancel them here; the replacement
                // entries below re-mark any that the new history still calls for. A real local faint
                // (SL_MON_FLAG_LOCAL_FAINT) happened in this game and is kept.
                sSoulLinkState.pendingExcessCount = 0u;
                for (m = 0u; m < sSoulLinkState.save.localMonCount; m++) {
                    SoulLinkMonRecord *lm = &sSoulLinkState.save.localMons[m];
                    if ((lm->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u
                        && ((lm->flags & SL_MON_FLAG_EXTRA_ROUTE_CATCH) == 0u
                            || !SoulLink_IsDeleteExtraRouteCatchesEnabled())) {
                        lm->flags &= (u16)~SL_MON_FLAG_PENDING_RELEASE;
                    }
                    if ((lm->flags & SL_MON_FLAG_PENDING_DEATH) == 0u) {
                        continue;
                    }
                    lm->flags &= (u16)~SL_MON_FLAG_PENDING_DEATH;
                    rewindCanceledDeath[m / 32u] |= (u32)1u << (m % 32u);
                    if ((lm->flags & SL_MON_FLAG_LOCAL_FAINT) == 0u) {
                        lm->flags &= (u16)~SL_MON_FLAG_IS_DEAD;
                        if (lm->location == SL_LOC_FAINTED_DEAD) {
                            lm->location = (u8)((lm->boxIdx == 0xFFu) ? SL_LOC_PARTY : SL_LOC_PC_BOX);
                        }
                    }
                }
            }

            MI_CpuClear8(sSoulLinkState.save.pairs, sizeof(sSoulLinkState.save.pairs));
            sSoulLinkState.save.pairCount = 0u;

            for (i = 0u; i < sSoulLinkState.linkStageTotal; i++) {
                const SoulLinkPair *src = &sSoulLinkState.linkStage[i];
                if (src->state == SL_PAIR_EXCESS_RELEASE) {
                    // Leader's partner* fields identify the Follower's local excess mon.
                    if (src->partnerPersonality != 0u || src->partnerOtId != 0u) {
                        int localIdx = SoulLink_FindMonIndex(
                            sSoulLinkState.save.localMons,
                            sSoulLinkState.save.localMonCount,
                            src->partnerPersonality,
                            src->partnerOtId
                        );
                        if (localIdx >= 0) {
                            if (sSoulLinkState.save.localMons[localIdx].location != SL_LOC_RELEASED) {
                                sSoulLinkState.save.localMons[localIdx].flags |= SL_MON_FLAG_PENDING_RELEASE;
                            }
                        } else {
                            u16 k;
                            BOOL alreadyQueued = FALSE;
                            for (k = 0u; k < sSoulLinkState.pendingExcessCount; k++) {
                                if (sSoulLinkState.pendingExcess[k].localPersonality == src->partnerPersonality
                                    && sSoulLinkState.pendingExcess[k].localOtId == src->partnerOtId) {
                                    alreadyQueued = TRUE;
                                    break;
                                }
                            }
                            if (!alreadyQueued && sSoulLinkState.pendingExcessCount < SOULLINK_MAX_TRACKED_MONS) {
                                SoulLinkPair *pe = &sSoulLinkState.pendingExcess[sSoulLinkState.pendingExcessCount++];
                                MI_CpuClear8(pe, sizeof(SoulLinkPair));
                                pe->localPersonality = src->partnerPersonality;
                                pe->localOtId = src->partnerOtId;
                                pe->state = SL_PAIR_EXCESS_RELEASE;
                            }
                        }
                    }
                } else if (src->state != SL_PAIR_NONE && sSoulLinkState.save.pairCount < SOULLINK_MAX_PAIRS) {
                    SoulLinkPair *dst = &sSoulLinkState.save.pairs[sSoulLinkState.save.pairCount++];
                    int partnerIdx;
                    int localIdx;
                    u16 prevIdx;
                    BOOL partnerDead = FALSE;
                    BOOL localDead = FALSE;
                    BOOL prevPendingDeath = FALSE;
                    BOOL linkedDeathUnexecuted = FALSE;

                    // Swap leader perspective (local/partner) into follower perspective.
                    dst->localPersonality = src->partnerPersonality;
                    dst->localOtId = src->partnerOtId;
                    dst->partnerPersonality = src->localPersonality;
                    dst->partnerOtId = src->localOtId;
                    dst->linkId = src->linkId;
                    dst->state = src->state;
                    dst->flags = (u8)(src->flags & (u8)~SL_PAIR_FLAG_LOCAL_DEATH_PENDING);

                    if (dst->linkId >= sSoulLinkState.save.nextLinkId) {
                        sSoulLinkState.save.nextLinkId = (u16)(dst->linkId + 1u);
                        if (sSoulLinkState.save.nextLinkId == 0u) {
                            sSoulLinkState.save.nextLinkId = 1u;
                        }
                    }

                    for (prevIdx = 0u; prevIdx < prevPairCount; prevIdx++) {
                        if (prevPairs[prevIdx].localPersonality == dst->localPersonality
                            && prevPairs[prevIdx].localOtId == dst->localOtId
                            && prevPairs[prevIdx].partnerPersonality == dst->partnerPersonality
                            && prevPairs[prevIdx].partnerOtId == dst->partnerOtId) {
                            if (prevPairs[prevIdx].state == SL_PAIR_DEAD) {
                                localDead = TRUE;
                            }
                            if ((prevPairs[prevIdx].flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) != 0u) {
                                prevPendingDeath = TRUE;
                            }
                            break;
                        }
                    }

                    partnerIdx = SoulLink_FindMonIndex(
                        sSoulLinkState.save.partnerMons,
                        sSoulLinkState.save.partnerMonCount,
                        dst->partnerPersonality,
                        dst->partnerOtId
                    );
                    if (partnerIdx >= 0 && !partnerRosterStale) {
                        const SoulLinkMonRecord *pm = &sSoulLinkState.save.partnerMons[partnerIdx];
                        if ((pm->flags & SL_MON_FLAG_IS_DEAD) != 0u || pm->location == SL_LOC_FAINTED_DEAD) {
                            partnerDead = TRUE;
                        }
                    }

                    localIdx = SoulLink_FindMonIndex(
                        sSoulLinkState.save.localMons,
                        sSoulLinkState.save.localMonCount,
                        dst->localPersonality,
                        dst->localOtId
                    );
                    // After a rewind, abandoned linked deaths were canceled above, so a death still
                    // recorded here really happened in this game (a faint or an executed release).
                    if (localIdx >= 0) {
                        const SoulLinkMonRecord *lm = &sSoulLinkState.save.localMons[localIdx];
                        if ((lm->flags & SL_MON_FLAG_IS_DEAD) != 0u || lm->location == SL_LOC_FAINTED_DEAD) {
                            localDead = TRUE;
                        }
                        // The linked death had not run yet when the rewind canceled it. If the
                        // replacement pair is dead too, it runs again even after a real local faint,
                        // as it would have in the same history.
                        if ((rewindCanceledDeath[(u32)localIdx / 32u] & ((u32)1u << ((u32)localIdx % 32u))) != 0u) {
                            linkedDeathUnexecuted = TRUE;
                        }
                    }

                    if (dst->state == SL_PAIR_DEAD || partnerDead) {
                        dst->state = SL_PAIR_DEAD;
                        if (!localDead || prevPendingDeath || linkedDeathUnexecuted) {
                            dst->flags |= SL_PAIR_FLAG_LOCAL_DEATH_PENDING;
                            SoulLink_MarkLocalMonPendingDeath(dst->localPersonality, dst->localOtId);
                        }
                    } else if (localDead) {
                        dst->state = SL_PAIR_DEAD;
                        if (prevPendingDeath) {
                            dst->flags |= SL_PAIR_FLAG_LOCAL_DEATH_PENDING;
                        }
                    }
                }
            }

            if ((sSoulLinkState.linkStageFlags & SL_LINK_SYNC_FLAG_INITIAL_LINK) != 0u) {
                sSoulLinkState.save.flags |= SL_SAVE_FLAG_INITIAL_LINK_DONE;
            }
            sSoulLinkState.save.effectiveRuleFlags = sh.ruleFlags;
            sSoulLinkState.save.flags &= (u16)~SL_SAVE_FLAG_LINK_REWIND_PENDING;
            sSoulLinkState.save.linkRevision = sh.linkRevision;
            SoulLink_MarkDirty();
        }
        sSoulLinkState.linkStageActive = FALSE;
    }
}

static void SoulLink_HandleFullSnapshot(const u8 *payload, u16 payloadLen) {
    SoulLinkPayloadSnapshotHeader sh;
    u32 neededBytes;
    u32 i;

    if (payloadLen < sizeof(SoulLinkPayloadSnapshotHeader)) {
        return;
    }

    MI_CpuCopy8(payload, &sh, sizeof(sh));
    if (sh.totalMons > SOULLINK_MAX_TRACKED_MONS
        || sh.count > SOULLINK_SNAPSHOT_CHUNK_MAX
        || ((u32)sh.startIndex + (u32)sh.count) > (u32)sh.totalMons) {
        sSoulLinkState.snapshotStageActive = FALSE;
        return;
    }

    neededBytes = sizeof(SoulLinkPayloadSnapshotHeader) + (u32)sh.count * sizeof(SoulLinkMonRecord);
    if ((u32)payloadLen < neededBytes) {
        sSoulLinkState.snapshotStageActive = FALSE;
        return;
    }

    if (sh.startIndex == 0u) {
        MI_CpuClear8(sSoulLinkState.snapshotStage, sizeof(sSoulLinkState.snapshotStage));
        sSoulLinkState.snapshotStageActive = TRUE;
        sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
        sSoulLinkState.snapshotStageRevision = sh.revision;
        sSoulLinkState.snapshotStageTotal = sh.totalMons;
        sSoulLinkState.snapshotStageNextSeq = sh.nextEventSeq;
        sSoulLinkState.snapshotStageNextIndex = 0u;
    } else if (!sSoulLinkState.snapshotStageActive
               || sh.revision != sSoulLinkState.snapshotStageRevision
               || sh.nextEventSeq != sSoulLinkState.snapshotStageNextSeq
               || sh.totalMons != sSoulLinkState.snapshotStageTotal
               || sh.startIndex != sSoulLinkState.snapshotStageNextIndex) {
        sSoulLinkState.snapshotStageActive = FALSE;
        return;
    }

    for (i = 0u; i < sh.count; i++) {
        SoulLinkMonRecord rec;
        MI_CpuCopy8(
            payload + sizeof(SoulLinkPayloadSnapshotHeader) + i * sizeof(SoulLinkMonRecord),
            &rec,
            sizeof(rec)
        );
        rec.lastUpdateTick = sh.revision;
        sSoulLinkState.snapshotStage[sh.startIndex + i] = rec;
    }
    sSoulLinkState.snapshotStageNextIndex = (u16)(sh.startIndex + sh.count);

    if ((sh.flags & SL_SNAPSHOT_FLAG_LAST_CHUNK) != 0u) {
        if (sSoulLinkState.snapshotStageNextIndex == sSoulLinkState.snapshotStageTotal) {
            u16 stageCount = sSoulLinkState.snapshotStageTotal;
            BOOL rewindPending = (sSoulLinkState.save.flags & SL_SAVE_FLAG_PARTNER_REWIND_PENDING) != 0u;

            if (!rewindPending) {
                // Preserve any newer update or sticky death that arrived while the snapshot was in flight.
                for (i = 0u; i < stageCount; i++) {
                    SoulLinkMonRecord *staged = &sSoulLinkState.snapshotStage[i];
                    if (staged->species != SPECIES_NONE) {
                        int existingIdx = SoulLink_FindMonIndex(
                            sSoulLinkState.save.partnerMons,
                            sSoulLinkState.save.partnerMonCount,
                            staged->personality,
                            staged->otId
                        );
                        if (existingIdx >= 0) {
                            const SoulLinkMonRecord *existing = &sSoulLinkState.save.partnerMons[existingIdx];
                            if (existing->lastUpdateTick > staged->lastUpdateTick
                                || ((existing->flags & SL_MON_FLAG_IS_DEAD) != 0u
                                    && (staged->flags & SL_MON_FLAG_IS_DEAD) == 0u
                                    && existing->lastUpdateTick >= staged->lastUpdateTick)) {
                                *staged = *existing;
                            }
                            if ((existing->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u
                                && staged->location != SL_LOC_RELEASED) {
                                staged->flags |= SL_MON_FLAG_PENDING_RELEASE;
                            }
                        }
                    }
                }

                // Also preserve any newer existing record caught/added mid-snapshot,
                // or any unconfirmed pending excess-release directive omitted by an evicted follower roster.
                for (i = 0u; i < sSoulLinkState.save.partnerMonCount; i++) {
                    const SoulLinkMonRecord *existing = &sSoulLinkState.save.partnerMons[i];
                    BOOL keepPendingRelease = ((existing->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u
                                               && existing->location != SL_LOC_RELEASED);
                    if (existing->species != SPECIES_NONE
                        && (existing->lastUpdateTick > sSoulLinkState.snapshotStageRevision || keepPendingRelease)
                        && SoulLink_FindMonIndex(
                               sSoulLinkState.snapshotStage,
                               stageCount,
                               existing->personality,
                               existing->otId)
                               < 0) {
                        SoulLink_UpsertMon(sSoulLinkState.snapshotStage, &stageCount, existing);
                    }
                }
            }

            MI_CpuClear8(sSoulLinkState.save.partnerMons, sizeof(sSoulLinkState.save.partnerMons));
            sSoulLinkState.save.partnerMonCount = 0u;
            for (i = 0u; i < stageCount; i++) {
                if (sSoulLinkState.snapshotStage[i].species != SPECIES_NONE) {
                    SoulLink_UpsertMon(
                        sSoulLinkState.save.partnerMons,
                        &sSoulLinkState.save.partnerMonCount,
                        &sSoulLinkState.snapshotStage[i]
                    );
                }
            }
            if (rewindPending) {
                sSoulLinkState.committedSnapshotRev = sSoulLinkState.snapshotStageRevision;
                sSoulLinkState.save.partnerRevision = sSoulLinkState.snapshotStageRevision;
                sSoulLinkState.save.flags &= (u16)~SL_SAVE_FLAG_PARTNER_REWIND_PENDING;
            } else {
                if (sSoulLinkState.snapshotStageRevision > sSoulLinkState.committedSnapshotRev) {
                    sSoulLinkState.committedSnapshotRev = sSoulLinkState.snapshotStageRevision;
                }
                if (sSoulLinkState.snapshotStageRevision > sSoulLinkState.save.partnerRevision) {
                    sSoulLinkState.save.partnerRevision = sSoulLinkState.snapshotStageRevision;
                }
            }
            // Only a complete snapshot supersedes missing events. Sequence
            // zero is reserved, so the predecessor of 1 wraps to 65535.
            if (sh.nextEventSeq != 0u) {
                sSoulLinkState.save.partnerLastRecvSeq = SoulLink_PrevEventSeq(sh.nextEventSeq);
                SoulLink_SendAck(sSoulLinkState.save.partnerLastRecvSeq);
            }
            sSoulLinkState.snapshotStageActive = FALSE;
            sSoulLinkState.partnerSnapshotCommitted = TRUE;
            for (i = 0u; i < sSoulLinkState.save.partnerMonCount; i++) {
                const SoulLinkMonRecord *pm = &sSoulLinkState.save.partnerMons[i];
                if (pm->species != SPECIES_NONE
                    && ((pm->flags & SL_MON_FLAG_IS_DEAD) != 0u
                        || pm->location == SL_LOC_FAINTED_DEAD
                        || ((pm->flags & SL_MON_FLAG_IS_EGG) == 0u && pm->hp == 0u && pm->maxHp > 0u))) {
                    SoulLink_OnPartnerMonDied(pm->personality, pm->otId);
                }
            }
            SoulLink_EvaluateLinks();
            SoulLink_MarkDirty();
        } else {
            sSoulLinkState.snapshotStageActive = FALSE;
        }
    }
}

static void SoulLink_HandleMonEvent(const u8 *payload, u16 payloadLen) {
    SoulLinkPayloadMonEvent ev;
    u16 expectedSeq;
    BOOL shouldApply = TRUE;
    int existingIdx;
    const SoulLinkMonRecord *existing = NULL;

    if (payloadLen < sizeof(SoulLinkPayloadMonEvent)) {
        return;
    }

    MI_CpuCopy8(payload, &ev, sizeof(ev));
    if (ev.eventSeq == 0u) {
        return;
    }

    expectedSeq = (u16)(sSoulLinkState.save.partnerLastRecvSeq + 1u);
    if (expectedSeq == 0u) {
        expectedSeq = 1u;
    }

    if (ev.eventSeq != expectedSeq) {
        // Duplicate replay (<= partnerLastRecvSeq) or gap (> expectedSeq):
        // never advance watermark across gaps or re-apply duplicates; reply with
        // the highest contiguous sequence received so sender drains or replays.
        SoulLink_SendAck(sSoulLinkState.save.partnerLastRecvSeq);
        return;
    }

    sSoulLinkState.save.partnerLastRecvSeq = ev.eventSeq;

    if (ev.eventType == SL_EV_ENCOUNTER_FAILED) {
        if (SoulLink_IsTrackableEncounterMapSec(ev.mon.metLocation)) {
            if (SoulLink_GetEncounterState(sSoulLinkState.save.partnerEncounters, ev.mon.metLocation) == SL_ENC_UNVISITED) {
                SoulLink_SetEncounterState(sSoulLinkState.save.partnerEncounters, ev.mon.metLocation, SL_ENC_FAILED);
                SoulLink_EvaluateLinks();
            }
        }
        if (ev.revision > sSoulLinkState.save.partnerRevision) {
            sSoulLinkState.save.partnerRevision = ev.revision;
        }
        SoulLink_MarkDirty();
        SoulLink_SendAck(sSoulLinkState.save.partnerLastRecvSeq);
        return;
    }

    if (ev.eventType == SL_EV_FAINTED) {
        ev.mon.flags |= SL_MON_FLAG_IS_DEAD;
        ev.mon.location = SL_LOC_FAINTED_DEAD;
    } else if (ev.eventType == SL_EV_RELEASED) {
        ev.mon.location = SL_LOC_RELEASED;
    }

    if (ev.mon.species != SPECIES_NONE) {
        existingIdx = SoulLink_FindMonIndex(
            sSoulLinkState.save.partnerMons,
            sSoulLinkState.save.partnerMonCount,
            ev.mon.personality,
            ev.mon.otId
        );
        if (existingIdx >= 0) {
            existing = &sSoulLinkState.save.partnerMons[existingIdx];
        }

        // Checked even for unknown mons: re-adding one the snapshot dropped could evict a valid record.
        if (ev.revision <= sSoulLinkState.committedSnapshotRev) {
            shouldApply = FALSE;
        } else if (existing != NULL) {
            if (ev.revision < existing->lastUpdateTick) {
                shouldApply = FALSE;
            } else if ((existing->flags & SL_MON_FLAG_IS_DEAD) != 0u
                && (ev.mon.flags & SL_MON_FLAG_IS_DEAD) == 0u
                && ev.revision <= existing->lastUpdateTick) {
                shouldApply = FALSE;
            }
        }

        if (shouldApply) {
            if (existing != NULL
                && (existing->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u
                && ev.mon.location != SL_LOC_RELEASED) {
                ev.mon.flags |= SL_MON_FLAG_PENDING_RELEASE;
            }
            ev.mon.lastUpdateTick = ev.revision;
            SoulLink_UpsertMon(
                sSoulLinkState.save.partnerMons,
                &sSoulLinkState.save.partnerMonCount,
                &ev.mon
            );
            SoulLink_UpdatePartnerPartyFromEvent(&ev.mon);
            if (ev.eventType == SL_EV_FAINTED
                || (ev.mon.flags & SL_MON_FLAG_IS_DEAD) != 0u
                || ev.mon.location == SL_LOC_FAINTED_DEAD
                || ((ev.mon.flags & SL_MON_FLAG_IS_EGG) == 0u && ev.mon.hp == 0u && ev.mon.maxHp > 0u)) {
                SoulLink_OnPartnerMonDied(ev.mon.personality, ev.mon.otId);
            } else if (ev.eventType == SL_EV_CAUGHT) {
                if (SoulLink_IsTrackableEncounterMapSec(ev.mon.metLocation)
                    && (ev.mon.flags & SL_MON_FLAG_WILD_ENCOUNTER) != 0u
                    && (ev.mon.flags & SL_MON_FLAG_EXTRA_ROUTE_CATCH) == 0u
                    && SoulLink_GetEncounterState(sSoulLinkState.save.partnerEncounters, ev.mon.metLocation) == SL_ENC_UNVISITED) {
                    SoulLink_SetEncounterState(sSoulLinkState.save.partnerEncounters, ev.mon.metLocation, SL_ENC_CAUGHT);
                }
                SoulLink_EvaluateLinks();
            }
        }
    }

    if (ev.revision > sSoulLinkState.save.partnerRevision) {
        sSoulLinkState.save.partnerRevision = ev.revision;
    }
    SoulLink_MarkDirty();
    SoulLink_SendAck(sSoulLinkState.save.partnerLastRecvSeq);
}

static void SoulLink_HandleEncounterSync(const u8 *payload, u16 payloadLen) {
    SoulLinkPayloadEncounterSync pkt;
    u16 mapSec;
    BOOL rewindPending;

    if (payloadLen < sizeof(SoulLinkPayloadEncounterSync)) {
        return;
    }

    MI_CpuCopy8(payload, &pkt, sizeof(pkt));
    rewindPending = (sSoulLinkState.save.flags & SL_SAVE_FLAG_ENCOUNTER_REWIND_PENDING) != 0u;

    if (rewindPending) {
        u16 m;
        MI_CpuCopy8(pkt.encounters, sSoulLinkState.save.partnerEncounters, SOULLINK_ENCOUNTER_BYTES);
        sSoulLinkState.save.flags &= (u16)~SL_SAVE_FLAG_ENCOUNTER_REWIND_PENDING;
        // Cancel any deferred wild-encounter release on local catches whose partner route
        // is no longer FAILED in the replacement history.
        for (m = 0u; m < sSoulLinkState.save.localMonCount; m++) {
            SoulLinkMonRecord *lm = &sSoulLinkState.save.localMons[m];
            if ((lm->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u
                && (lm->flags & SL_MON_FLAG_WILD_ENCOUNTER) != 0u
                && (lm->flags & SL_MON_FLAG_EXTRA_ROUTE_CATCH) == 0u
                && SoulLink_GetEncounterState(sSoulLinkState.save.partnerEncounters, lm->metLocation) != SL_ENC_FAILED) {
                lm->flags &= (u16)~SL_MON_FLAG_PENDING_RELEASE;
            }
        }
        for (m = 0u; m < sSoulLinkState.save.partnerMonCount; m++) {
            SoulLinkMonRecord *pm = &sSoulLinkState.save.partnerMons[m];
            if ((pm->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u
                && (pm->flags & SL_MON_FLAG_WILD_ENCOUNTER) != 0u
                && (pm->flags & SL_MON_FLAG_EXTRA_ROUTE_CATCH) == 0u
                && SoulLink_GetEncounterState(sSoulLinkState.save.localEncounters, pm->metLocation) != SL_ENC_FAILED) {
                pm->flags &= (u16)~SL_MON_FLAG_PENDING_RELEASE;
            }
        }
    } else {
        for (mapSec = SOULLINK_ENCOUNTER_MAPSEC_BASE;
             mapSec < (SOULLINK_ENCOUNTER_MAPSEC_BASE + SOULLINK_ENCOUNTER_MAPSEC_COUNT);
             mapSec++) {
            u8 incoming;
            u8 existing;
            if (!SoulLink_IsTrackableEncounterMapSec(mapSec)) {
                continue;
            }
            incoming = SoulLink_GetEncounterState(pkt.encounters, mapSec);
            existing = SoulLink_GetEncounterState(sSoulLinkState.save.partnerEncounters, mapSec);
            if (incoming != SL_ENC_UNVISITED && existing == SL_ENC_UNVISITED) {
                SoulLink_SetEncounterState(sSoulLinkState.save.partnerEncounters, mapSec, incoming);
            }
        }
    }

    sSoulLinkState.partnerEncounterSyncCommitted = TRUE;
    if (!SoulLink_IsLinkLeader()) {
        sSoulLinkState.save.effectiveRuleFlags = pkt.ruleFlags;
    }
    SoulLink_MarkDirty();
    SoulLink_EvaluateLinks();
}

static void SoulLink_HandlePartySync(const u8 *payload, u16 payloadLen) {
    SoulLinkPayloadPartySync pkt;
    u8 i;
    BOOL accept = FALSE;

    if (payloadLen < sizeof(SoulLinkPayloadPartySync) || !SoulLink_IsLinkedPartyEnabled()) {
        return;
    }

    MI_CpuCopy8(payload, &pkt, sizeof(pkt));
    if (pkt.activeLinkCount > PARTY_SIZE) {
        pkt.activeLinkCount = PARTY_SIZE;
    }

    if (pkt.partySyncRevision > sSoulLinkState.save.partySyncRevision) {
        accept = TRUE;
    } else if (pkt.partySyncRevision == sSoulLinkState.save.partySyncRevision
               && !SoulLink_IsLinkLeader()
               && pkt.originTrainerId != sSoulLinkState.save.localTrainerId) {
        accept = TRUE;
    }

    if (!accept) {
        return;
    }

    sSoulLinkState.save.partySyncRevision = pkt.partySyncRevision;
    sSoulLinkState.desiredPartySyncRev = pkt.partySyncRevision;
    sSoulLinkState.desiredPartyOriginTid = pkt.originTrainerId;
    sSoulLinkState.desiredPartyLinkCount = pkt.activeLinkCount;
    for (i = 0u; i < PARTY_SIZE; i++) {
        sSoulLinkState.desiredPartyLinkIds[i] = (i < pkt.activeLinkCount) ? pkt.activeLinkIds[i] : 0u;
    }
    sSoulLinkState.desiredPartyApplyPending = TRUE;
    SoulLink_MarkDirty();
}

static void SoulLink_HandleRelayStatus(SaveData *saveData, const u8 *payload, u16 payloadLen) {
    SoulLinkPayloadRelayStatus rs;
    u8 prevPartnerOnline;

    if (payloadLen < sizeof(SoulLinkPayloadRelayStatus)) {
        return;
    }

    prevPartnerOnline = sSoulLinkState.partnerOnline;
    MI_CpuCopy8(payload, &rs, sizeof(rs));
    sSoulLinkState.relayConnected = (u8)(rs.connectedToRelay != 0u ? 1u : 0u);
    sSoulLinkState.partnerOnline = (u8)(rs.partnerOnline != 0u ? 1u : 0u);
    sSoulLinkState.peerCount = rs.peerCount;

    if (!sSoulLinkState.relayConnected) {
        sSoulLinkState.handshakePending = FALSE;
    }
    if (prevPartnerOnline && !sSoulLinkState.partnerOnline) {
        sSoulLinkState.snapshotStageActive = FALSE;
        sSoulLinkState.snapshotInProgress = FALSE;
        sSoulLinkState.snapshotRestartNeeded = FALSE;
        sSoulLinkState.partyUpdatePending = FALSE;
        sSoulLinkState.linkStageActive = FALSE;
        sSoulLinkState.linkSyncInProgress = FALSE;
        sSoulLinkState.partnerSnapshotCommitted = FALSE;
        sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
    }

    if (sSoulLinkState.saveLoaded) {
        if (sSoulLinkState.relayConnected && !sSoulLinkState.partnerOnline) {
            SoulLink_SendHandshake(saveData);
        } else if (!prevPartnerOnline && sSoulLinkState.partnerOnline) {
            SoulLink_BeginFullSync(saveData);
        }
    }
}

static void SoulLink_HandleHandshake(const u8 *payload, u16 payloadLen) {
    SoulLinkPayloadHandshake hs;
    u32 i;
    BOOL samePartner;
    BOOL historyRewound = FALSE;

    if (payloadLen < sizeof(SoulLinkPayloadHandshake)) {
        return;
    }

    MI_CpuCopy8(payload, &hs, sizeof(hs));
    if (hs.protoVersion != SOULLINK_PROTO_VERSION) {
        return;
    }

    samePartner = (sSoulLinkState.save.partnerTrainerId == hs.trainerId);
    if (!samePartner) {
        BOOL hadPartner = (sSoulLinkState.save.partnerTrainerId != 0u);
        // Keep our in-flight snapshot and local sequence intact.
        SoulLink_ResetReceiveHistory();
        if (hadPartner) {
            MI_CpuClear8(sSoulLinkState.save.pairs, sizeof(sSoulLinkState.save.pairs));
            sSoulLinkState.save.pairCount = 0u;
            sSoulLinkState.save.nextLinkId = 1u;
            sSoulLinkState.save.linkRevision = 0u;
            sSoulLinkState.save.flags &= (u16)~SL_SAVE_FLAG_INITIAL_LINK_DONE;
            sSoulLinkState.linkSyncInProgress = FALSE;
            sSoulLinkState.linkSyncNeeded = FALSE;
        }
    } else {
        BOOL revRewound = (hs.localRevision < sSoulLinkState.save.partnerRevision);
        BOOL seqRewound = FALSE;

        if (sSoulLinkState.save.partnerLastRecvSeq != 0u && hs.localNextEventSeq != 0u) {
            u16 partnerTipSeq = SoulLink_PrevEventSeq(hs.localNextEventSeq);
            u16 seqDelta = (u16)(sSoulLinkState.save.partnerLastRecvSeq - partnerTipSeq);
            if (seqDelta > 0u && seqDelta < 0x8000u) {
                seqRewound = TRUE;
            }
        }
        historyRewound = revRewound || seqRewound;
    }

    sSoulLinkState.save.partnerTrainerId = hs.trainerId;
    sSoulLinkState.partnerCapFlags = hs.capFlags;
    for (i = 0u; i < PLAYER_NAME_LENGTH + 1u; i++) {
        sSoulLinkState.save.partnerTrainerName[i] = hs.trainerName[i];
    }

    if (historyRewound) {
        sSoulLinkState.save.flags |= (u16)(SL_SAVE_FLAG_PARTNER_REWIND_PENDING
                                           | SL_SAVE_FLAG_LINK_REWIND_PENDING
                                           | SL_SAVE_FLAG_ENCOUNTER_REWIND_PENDING);
        sSoulLinkState.committedSnapshotRev = 0u;
        sSoulLinkState.partnerSnapshotCommitted = FALSE;
        sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
        sSoulLinkState.snapshotStageActive = FALSE;
        // Persist SL_SAVE_FLAG_PARTNER_REWIND_PENDING and defer lowering
        // partnerRevision/partnerLastRecvSeq until the replacement
        // FULL_SNAPSHOT commits so saving mid-resync stays authoritative
        // even if the sender later reaches the same revision/sequence.
    } else if ((sSoulLinkState.save.flags & SL_SAVE_FLAG_PARTNER_REWIND_PENDING) == 0u
               && hs.localRevision > sSoulLinkState.save.partnerRevision) {
        sSoulLinkState.save.partnerRevision = hs.localRevision;
    }

    if (hs.roomCode[0] != '\0' && sSoulLinkState.save.roomCode[0] == '\0') {
        for (i = 0u; i < SOULLINK_ROOM_CODE_LEN; i++) {
            sSoulLinkState.save.roomCode[i] = hs.roomCode[i];
        }
        sSoulLinkState.save.roomCode[SOULLINK_ROOM_CODE_LEN - 1u] = '\0';
    }

    if (SoulLink_IsLinkLeader()) {
        sSoulLinkState.randomizerSyncPending = TRUE;
    }

    SoulLink_MarkDirty();
}

static BOOL SoulLink_SendRandomizerSync(void) {
    SoulLinkPayloadRandomizerSync pkt;
    u32 effectiveSeed;
    BOOL sent;

    if (!sSoulLinkState.partnerOnline) {
        sSoulLinkState.randomizerSyncPending = FALSE;
        return FALSE;
    }
    if (!SoulLink_IsLinkLeader()) {
        sSoulLinkState.randomizerSyncPending = FALSE;
        return FALSE;
    }

    effectiveSeed = sSoulLinkState.save.randomizerSeed;
    if (effectiveSeed == 0u) {
        effectiveSeed = sSoulLinkState.save.localTrainerId;
        if (effectiveSeed != 0u && (sSoulLinkState.save.randomizerFlags & RAND_FLAG_SYNC_SEED) != 0u) {
            sSoulLinkState.save.randomizerSeed = effectiveSeed;
            SoulLink_MarkDirty();
        }
    }

    MI_CpuClear8(&pkt, sizeof(pkt));
    pkt.randomizerSeed = effectiveSeed;
    pkt.randomizerFlags = (u16)(sSoulLinkState.save.randomizerFlags & RAND_FLAGS_MASK);
    pkt.originTrainerId = sSoulLinkState.save.localTrainerId;

    sent = SoulLinkTransport_SendPacket(
        SL_PKT_RANDOMIZER_SYNC,
        0u,
        SoulLink_AllocTxSeq(),
        &pkt,
        sizeof(SoulLinkPayloadRandomizerSync));
    sSoulLinkState.randomizerSyncPending = !sent;
    return sent;
}

static void SoulLink_HandleRandomizerSync(const u8 *payload, u16 payloadLen) {
    SoulLinkPayloadRandomizerSync pkt;
    u16 newFlags;
    BOOL changed = FALSE;

    if (payloadLen < sizeof(SoulLinkPayloadRandomizerSync)) {
        return;
    }

    MI_CpuCopy8(payload, &pkt, sizeof(pkt));
    newFlags = (u16)(pkt.randomizerFlags & RAND_FLAGS_MASK);

    // originTrainerId == 0 indicates local configuration injected by the bridge.
    if (pkt.originTrainerId == 0u) {
        sSoulLinkState.localRandomizerConfigured = TRUE;
        sSoulLinkState.localRandomizerFlags = newFlags;
        sSoulLinkState.localRandomizerSeed = pkt.randomizerSeed;

        if (!sSoulLinkState.partnerOnline || SoulLink_IsLinkLeader()) {
            if (sSoulLinkState.save.randomizerFlags != newFlags) {
                sSoulLinkState.save.randomizerFlags = newFlags;
                changed = TRUE;
            }
            if ((sSoulLinkState.save.reservedV4 & SL_SAVE_V4_FLAG_ITEMS_INIT) == 0u) {
                sSoulLinkState.save.reservedV4 |= SL_SAVE_V4_FLAG_ITEMS_INIT;
                changed = TRUE;
            }
            if (sSoulLinkState.save.randomizerSeed != pkt.randomizerSeed) {
                sSoulLinkState.save.randomizerSeed = pkt.randomizerSeed;
                changed = TRUE;
            }
            if (changed) {
                SoulLink_MarkDirty();
                if (sSoulLinkState.partnerOnline) {
                    sSoulLinkState.randomizerSyncPending = TRUE;
                }
            }
        } else if ((sSoulLinkState.save.randomizerFlags & RAND_FLAG_SYNC_SEED) == 0u
            && sSoulLinkState.save.randomizerSeed != pkt.randomizerSeed) {
            sSoulLinkState.save.randomizerSeed = pkt.randomizerSeed;
            SoulLink_MarkDirty();
        }
        return;
    }

    if (SoulLink_IsLinkLeader()) {
        return;
    }

    if (sSoulLinkState.save.randomizerFlags != newFlags) {
        sSoulLinkState.save.randomizerFlags = newFlags;
        changed = TRUE;
    }
    if ((sSoulLinkState.save.reservedV4 & SL_SAVE_V4_FLAG_ITEMS_INIT) == 0u) {
        sSoulLinkState.save.reservedV4 |= SL_SAVE_V4_FLAG_ITEMS_INIT;
        changed = TRUE;
    }
    if ((newFlags & RAND_FLAG_SYNC_SEED) != 0u) {
        if (pkt.randomizerSeed != 0u
            && sSoulLinkState.save.randomizerSeed != pkt.randomizerSeed) {
            sSoulLinkState.save.randomizerSeed = pkt.randomizerSeed;
            changed = TRUE;
        }
    } else if (sSoulLinkState.localRandomizerConfigured
        && sSoulLinkState.save.randomizerSeed != sSoulLinkState.localRandomizerSeed) {
        sSoulLinkState.save.randomizerSeed = sSoulLinkState.localRandomizerSeed;
        changed = TRUE;
    }

    if (changed) {
        SoulLink_MarkDirty();
    }
}

static void SoulLink_ProcessIncoming(SaveData *saveData) {
    SoulLinkPacketHeader hdr;
    u32 processed = 0u;
    u32 i;

    sSoulLinkState.isProcessingIncoming = TRUE;

    while (processed < SOULLINK_MAX_RX_PER_FRAME) {
        if (!SoulLinkTransport_RecvPacket(&hdr, sSoulLinkState.rxScratch, SOULLINK_MAX_PAYLOAD)) {
            break;
        }
        processed++;

        switch (hdr.type) {
        case SL_PKT_HANDSHAKE:
            SoulLink_HandleHandshake(sSoulLinkState.rxScratch, hdr.payloadLen);
            break;

        case SL_PKT_PARTY_UPDATE:
            if (hdr.payloadLen >= sizeof(SoulLinkPayloadPartyUpdate)) {
                SoulLinkPayloadPartyUpdate pkt;
                u8 count;
                MI_CpuCopy8(sSoulLinkState.rxScratch, &pkt, sizeof(pkt));
                count = pkt.partyCount;
                if (count > PARTY_SIZE) {
                    count = PARTY_SIZE;
                }
                MI_CpuClear8(sSoulLinkState.save.partnerParty, sizeof(sSoulLinkState.save.partnerParty));
                sSoulLinkState.save.partnerPartyCount = count;
                for (i = 0u; i < count; i++) {
                    SoulLinkMonRecord rec = pkt.party[i];
                    rec.lastUpdateTick = pkt.revision;
                    sSoulLinkState.save.partnerParty[i] = rec;
                    if (rec.species != SPECIES_NONE) {
                        int existingIdx = SoulLink_FindMonIndex(
                            sSoulLinkState.save.partnerMons,
                            sSoulLinkState.save.partnerMonCount,
                            rec.personality,
                            rec.otId
                        );
                        BOOL shouldUpsert = TRUE;
                        if (existingIdx >= 0) {
                            const SoulLinkMonRecord *existing = &sSoulLinkState.save.partnerMons[existingIdx];
                            if (pkt.revision < existing->lastUpdateTick) {
                                shouldUpsert = FALSE;
                            } else if ((existing->flags & SL_MON_FLAG_IS_DEAD) != 0u
                                       && (rec.flags & SL_MON_FLAG_IS_DEAD) == 0u
                                       && pkt.revision <= existing->lastUpdateTick) {
                                shouldUpsert = FALSE;
                            }
                        }
                        if (shouldUpsert) {
                            if (existingIdx >= 0
                                && (sSoulLinkState.save.partnerMons[existingIdx].flags & SL_MON_FLAG_PENDING_RELEASE) != 0u
                                && rec.location != SL_LOC_RELEASED) {
                                rec.flags |= SL_MON_FLAG_PENDING_RELEASE;
                            }
                            SoulLink_UpsertMon(
                                sSoulLinkState.save.partnerMons,
                                &sSoulLinkState.save.partnerMonCount,
                                &rec
                            );
                        }
                        if ((rec.flags & SL_MON_FLAG_IS_DEAD) != 0u
                            || rec.location == SL_LOC_FAINTED_DEAD
                            || ((rec.flags & SL_MON_FLAG_IS_EGG) == 0u && rec.hp == 0u && rec.maxHp > 0u)) {
                            SoulLink_OnPartnerMonDied(rec.personality, rec.otId);
                        }
                    }
                }
                if (pkt.revision > sSoulLinkState.save.partnerRevision) {
                    sSoulLinkState.save.partnerRevision = pkt.revision;
                }
                SoulLink_MarkDirty();
            }
            break;

        case SL_PKT_FULL_SNAPSHOT:
            SoulLink_HandleFullSnapshot(sSoulLinkState.rxScratch, hdr.payloadLen);
            break;

        case SL_PKT_MON_EVENT:
            SoulLink_HandleMonEvent(sSoulLinkState.rxScratch, hdr.payloadLen);
            break;

        case SL_PKT_ACK:
            if (hdr.payloadLen >= sizeof(SoulLinkPayloadAck)) {
                SoulLinkPayloadAck ack;
                MI_CpuCopy8(sSoulLinkState.rxScratch, &ack, sizeof(ack));
                SoulLink_OutboxAckUpTo(ack.ackedEventSeq);
                if (ack.partnerRevision > sSoulLinkState.save.partnerRevision) {
                    sSoulLinkState.save.partnerRevision = ack.partnerRevision;
                    SoulLink_MarkDirty();
                }
            }
            break;

        case SL_PKT_HEARTBEAT:
            if (hdr.payloadLen >= sizeof(SoulLinkPayloadHeartbeat)) {
                SoulLinkPayloadHeartbeat hb;
                MI_CpuCopy8(sSoulLinkState.rxScratch, &hb, sizeof(hb));
                if (hb.revision > sSoulLinkState.save.partnerRevision) {
                    sSoulLinkState.save.partnerRevision = hb.revision;
                    SoulLink_MarkDirty();
                }
            }
            break;

        case SL_PKT_RELAY_STATUS:
            SoulLink_HandleRelayStatus(saveData, sSoulLinkState.rxScratch, hdr.payloadLen);
            break;

        case SL_PKT_LINK_SYNC:
            SoulLink_HandleLinkSync(sSoulLinkState.rxScratch, hdr.payloadLen);
            break;

        case SL_PKT_ENCOUNTER_SYNC:
            SoulLink_HandleEncounterSync(sSoulLinkState.rxScratch, hdr.payloadLen);
            break;

        case SL_PKT_PARTY_SYNC:
            SoulLink_HandlePartySync(sSoulLinkState.rxScratch, hdr.payloadLen);
            break;

        case SL_PKT_RANDOMIZER_SYNC:
            SoulLink_HandleRandomizerSync(sSoulLinkState.rxScratch, hdr.payloadLen);
            break;

        default:
            break;
        }
    }

    sSoulLinkState.isProcessingIncoming = FALSE;
}

static void SoulLink_HydrateLocalBaseline(SaveData *saveData) {
    Party *party;
    PCStorage *pcStorage;
    PlayerProfile *profile;
    int partyCount;
    int i;
    u32 box;
    u32 slot;
    SoulLinkMonRecord rec;

    if (saveData == NULL) {
        return;
    }

    profile = Save_PlayerData_GetProfile(saveData);
    if (profile != NULL) {
        sSoulLinkState.save.localTrainerId = PlayerProfile_GetTrainerID(profile);
    }

    party = SaveArray_Party_Get(saveData);
    if (party != NULL) {
        partyCount = Party_GetCount(party);
        if (partyCount < 0) {
            partyCount = 0;
        }
        if (partyCount > PARTY_SIZE) {
            partyCount = PARTY_SIZE;
        }

        MI_CpuClear8(sSoulLinkState.save.localParty, sizeof(sSoulLinkState.save.localParty));
        sSoulLinkState.save.localPartyCount = (u8)partyCount;

        for (i = 0; i < partyCount; i++) {
            Pokemon *mon = Party_GetMonByIndex(party, i);
            u32 pid;
            u32 otId;
            int existingIdx;
            const SoulLinkMonRecord *existingPtr = NULL;

            if (mon == NULL) {
                continue;
            }

            pid = GetMonData(mon, MON_DATA_PERSONALITY, NULL);
            otId = GetMonData(mon, MON_DATA_OT_ID, NULL);
            existingIdx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
            if (existingIdx >= 0) {
                existingPtr = &sSoulLinkState.save.localMons[existingIdx];
            }

            if (SoulLink_RecordFromPartyMon(mon, (u8)i, existingPtr, FALSE, &rec)) {
                sSoulLinkState.save.localParty[i] = rec;
                SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
            }
        }
    }

    pcStorage = SaveArray_PCStorage_Get(saveData);
    if (pcStorage != NULL) {
        for (box = 0u; box < NUM_BOXES; box++) {
            for (slot = 0u; slot < MONS_PER_BOX; slot++) {
                BoxPokemon *boxMon = PCStorage_GetMonByIndexPair(pcStorage, box, slot);
                u16 species;
                u32 pid;
                u32 otId;
                int existingIdx;
                const SoulLinkMonRecord *existingPtr = NULL;

                if (boxMon == NULL) {
                    continue;
                }

                species = (u16)GetBoxMonData(boxMon, MON_DATA_SPECIES, NULL);
                if (species == SPECIES_NONE) {
                    continue;
                }

                pid = GetBoxMonData(boxMon, MON_DATA_PERSONALITY, NULL);
                otId = GetBoxMonData(boxMon, MON_DATA_OT_ID, NULL);
                existingIdx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
                if (existingIdx >= 0) {
                    existingPtr = &sSoulLinkState.save.localMons[existingIdx];
                }

                if (SoulLink_RecordFromBoxMon(boxMon, (u8)box, (u8)slot, existingPtr, FALSE, &rec)) {
                    SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
                }
            }
        }
    }

    sSoulLinkState.ramStateDirty = TRUE;
}

static void SoulLink_ScanLocalParty(SaveData *saveData) {
    Party *party;
    int partyCount;
    int i;
    BOOL partyChanged = FALSE;
    SoulLinkMonRecord newParty[PARTY_SIZE];

    party = SaveArray_Party_Get(saveData);
    if (party == NULL) {
        return;
    }

    partyCount = Party_GetCount(party);
    if (partyCount < 0) {
        partyCount = 0;
    }
    if (partyCount > PARTY_SIZE) {
        partyCount = PARTY_SIZE;
    }

    if (sSoulLinkState.pendingBattleCatchCount != 0u) {
        if ((u8)partyCount >= sSoulLinkState.pendingBattleCatchCount) {
            sSoulLinkState.pendingBattleCatchCount = 0u;
        } else {
            return;
        }
    }

    MI_CpuClear8(newParty, sizeof(newParty));
    if ((u8)partyCount != sSoulLinkState.save.localPartyCount) {
        partyChanged = TRUE;
    }

    for (i = 0; i < partyCount; i++) {
        Pokemon *mon = Party_GetMonByIndex(party, i);
        u32 pid;
        u32 otId;
        int existingIdx;
        SoulLinkMonRecord prevRec;
        BOOL hadExisting = FALSE;
        SoulLinkMonRecord rec;

        if (mon == NULL) {
            continue;
        }

        pid = GetMonData(mon, MON_DATA_PERSONALITY, NULL);
        otId = GetMonData(mon, MON_DATA_OT_ID, NULL);
        existingIdx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
        if (existingIdx >= 0) {
            prevRec = sSoulLinkState.save.localMons[existingIdx];
            hadExisting = TRUE;
        }

        if (!SoulLink_RecordFromPartyMon(mon, (u8)i, hadExisting ? &prevRec : NULL, TRUE, &rec)) {
            continue;
        }

        newParty[i] = rec;
        if (SoulLink_MonRecordDiffers(&sSoulLinkState.save.localParty[i], &rec)) {
            partyChanged = TRUE;
        }

        if (!hadExisting) {
            BOOL rosterWasFull = (sSoulLinkState.save.localMonCount >= SOULLINK_MAX_TRACKED_MONS);
            SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
            SoulLink_EmitLocalEvent((u8)(rosterWasFull ? SL_EV_UPDATED : SL_EV_CAUGHT), &rec);
            SoulLink_EvaluateLinks();
        } else {
            BOOL becameDead = ((prevRec.flags & SL_MON_FLAG_IS_DEAD) == 0u) && ((rec.flags & SL_MON_FLAG_IS_DEAD) != 0u);
            BOOL evolved = (prevRec.species != rec.species);
            BOOL withdrawn = (prevRec.location == SL_LOC_PC_BOX);
            BOOL meaningfulUpdate = (prevRec.level != rec.level) || (prevRec.heldItem != rec.heldItem);

            if (SoulLink_MonRecordDiffers(&prevRec, &rec)) {
                SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
                SoulLink_MarkDirty();
            }

            if (becameDead) {
                SoulLink_OnLocalMonDied(rec.personality, rec.otId);
                SoulLink_EmitLocalEvent(SL_EV_FAINTED, &rec);
            } else if (evolved) {
                SoulLink_EmitLocalEvent(SL_EV_EVOLVED, &rec);
            } else if (withdrawn) {
                SoulLink_EmitLocalEvent(SL_EV_WITHDRAWN, &rec);
            } else if (meaningfulUpdate) {
                SoulLink_EmitLocalEvent(SL_EV_UPDATED, &rec);
            }
        }
    }

    if (partyChanged) {
        sSoulLinkState.save.localPartyCount = (u8)partyCount;
        MI_CpuCopy8(newParty, sSoulLinkState.save.localParty, sizeof(newParty));
        sSoulLinkState.save.localRevision++;
        SoulLink_MarkDirty();
        if (sSoulLinkState.partnerOnline) {
            SoulLink_SendPartyUpdate();
        }
    }
}

static void SoulLink_ScanOnePCBox(SaveData *saveData) {
    PCStorage *pcStorage;
    u32 boxIdx;
    u32 slot;
    u32 modFlags;
    u32 i;

    pcStorage = SaveArray_PCStorage_Get(saveData);
    if (pcStorage == NULL) {
        return;
    }

    // Prioritize modified boxes if any are flagged, else round-robin across all 18 boxes
    boxIdx = sSoulLinkState.nextBoxScanIdx;
    modFlags = PCStorage_GetBoxModifiedFlags(pcStorage);
    if (modFlags != 0u) {
        for (i = 0u; i < NUM_BOXES; i++) {
            u32 candidate = (sSoulLinkState.nextBoxScanIdx + i) % NUM_BOXES;
            if ((modFlags & (1u << candidate)) != 0u) {
                boxIdx = candidate;
                break;
            }
        }
    }
    sSoulLinkState.nextBoxScanIdx = (u8)((boxIdx + 1u) % NUM_BOXES);

    for (slot = 0u; slot < MONS_PER_BOX; slot++) {
        BoxPokemon *boxMon = PCStorage_GetMonByIndexPair(pcStorage, boxIdx, slot);
        u16 species;
        u32 pid;
        u32 otId;
        int existingIdx;
        SoulLinkMonRecord prevRec;
        BOOL hadExisting = FALSE;
        SoulLinkMonRecord rec;

        if (boxMon == NULL) {
            continue;
        }

        species = (u16)GetBoxMonData(boxMon, MON_DATA_SPECIES, NULL);
        if (species == SPECIES_NONE) {
            continue;
        }

        pid = GetBoxMonData(boxMon, MON_DATA_PERSONALITY, NULL);
        otId = GetBoxMonData(boxMon, MON_DATA_OT_ID, NULL);
        existingIdx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
        if (existingIdx >= 0) {
            prevRec = sSoulLinkState.save.localMons[existingIdx];
            hadExisting = TRUE;
        }

        if (!SoulLink_RecordFromBoxMon(boxMon, (u8)boxIdx, (u8)slot, hadExisting ? &prevRec : NULL, !hadExisting, &rec)) {
            continue;
        }

        if (!hadExisting) {
            BOOL rosterWasFull = (sSoulLinkState.save.localMonCount >= SOULLINK_MAX_TRACKED_MONS);
            SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
            SoulLink_EmitLocalEvent((u8)(rosterWasFull ? SL_EV_UPDATED : SL_EV_CAUGHT), &rec);
            SoulLink_EvaluateLinks();
        } else if (prevRec.location == SL_LOC_PARTY) {
            SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
            SoulLink_EmitLocalEvent(SL_EV_BOXED, &rec);
        } else if (SoulLink_MonRecordDiffers(&prevRec, &rec)) {
            SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
            SoulLink_MarkDirty();
        }
    }
}

static BOOL SoulLink_TryPromoteAlivePCMonToParty(
    Party *party,
    PCStorage *pcStorage,
    u32 excludePid,
    u32 excludeOtId
) {
    u32 box;
    u32 slot;
    u32 bestBox = NUM_BOXES;
    u32 bestSlot = MONS_PER_BOX;
    BOOL bestIsLinked = FALSE;
    BoxPokemon *chosen;

    if (party == NULL || pcStorage == NULL || Party_GetCount(party) >= PARTY_SIZE) {
        return FALSE;
    }

    for (box = 0u; box < NUM_BOXES; box++) {
        for (slot = 0u; slot < MONS_PER_BOX; slot++) {
            BoxPokemon *boxMon = PCStorage_GetMonByIndexPair(pcStorage, box, slot);
            u16 species;
            u32 pid;
            u32 otId;
            int idx;
            BOOL isLinked;

            if (boxMon == NULL) {
                continue;
            }
            species = (u16)GetBoxMonData(boxMon, MON_DATA_SPECIES, NULL);
            if (species == SPECIES_NONE || GetBoxMonData(boxMon, MON_DATA_IS_EGG, NULL) != 0u) {
                continue;
            }
            pid = GetBoxMonData(boxMon, MON_DATA_PERSONALITY, NULL);
            otId = GetBoxMonData(boxMon, MON_DATA_OT_ID, NULL);
            if (pid == excludePid && otId == excludeOtId) {
                continue;
            }
            idx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
            if (idx >= 0) {
                const SoulLinkMonRecord *rec = &sSoulLinkState.save.localMons[idx];
                if ((rec->flags & (SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH | SL_MON_FLAG_PENDING_RELEASE)) != 0u
                    || rec->location == SL_LOC_FAINTED_DEAD
                    || rec->location == SL_LOC_RELEASED) {
                    continue;
                }
            }

            isLinked = (SoulLink_FindPairByLocal(pid, otId) >= 0);
            if (bestBox == NUM_BOXES || (isLinked && !bestIsLinked)) {
                bestBox = box;
                bestSlot = slot;
                bestIsLinked = isLinked;
                if (bestIsLinked) {
                    break;
                }
            }
        }
        if (bestIsLinked) {
            break;
        }
    }

    if (bestBox >= NUM_BOXES) {
        return FALSE;
    }

    chosen = PCStorage_GetMonByIndexPair(pcStorage, bestBox, bestSlot);
    if (chosen == NULL) {
        return FALSE;
    }

    ZeroMonData(&sSoulLinkScratchMon);
    CopyBoxPokemonToPokemon(chosen, &sSoulLinkScratchMon);
    if (!Party_AddMon(party, &sSoulLinkScratchMon)) {
        return FALSE;
    }
    PCStorage_DeleteBoxMonByIndexPair(pcStorage, bestBox, bestSlot);
    return TRUE;
}

static BOOL SoulLink_DeleteLocalMonFromGame(
    SaveData *saveData,
    u32 pid,
    u32 otId,
    BOOL *releasedOut,
    BOOL *keptDeadInPartyOut
) {
    Party *party = SaveArray_Party_Get(saveData);
    PCStorage *pcStorage = SaveArray_PCStorage_Get(saveData);
    int partyCount;
    int i;
    u32 box;
    u32 slot;

    *releasedOut = FALSE;
    *keptDeadInPartyOut = FALSE;

    if (party != NULL) {
        partyCount = Party_GetCount(party);
        if (partyCount > PARTY_SIZE) {
            partyCount = PARTY_SIZE;
        }
        for (i = 0; i < partyCount; i++) {
            Pokemon *mon = Party_GetMonByIndex(party, i);
            if (mon != NULL
                && GetMonData(mon, MON_DATA_SPECIES, NULL) != SPECIES_NONE
                && GetMonData(mon, MON_DATA_PERSONALITY, NULL) == pid
                && GetMonData(mon, MON_DATA_OT_ID, NULL) == otId) {
                if (partyCount > 1 || SoulLink_TryPromoteAlivePCMonToParty(party, pcStorage, pid, otId)) {
                    Party_RemoveMon(party, i);
                    *releasedOut = TRUE;
                } else {
                    u32 zero = 0u;
                    SetMonData(mon, MON_DATA_HP, &zero);
                    SetMonData(mon, MON_DATA_STATUS, &zero);
                    *keptDeadInPartyOut = TRUE;
                }
                return TRUE;
            }
        }
    }

    if (pcStorage != NULL) {
        for (box = 0u; box < NUM_BOXES; box++) {
            for (slot = 0u; slot < MONS_PER_BOX; slot++) {
                BoxPokemon *boxMon = PCStorage_GetMonByIndexPair(pcStorage, box, slot);
                if (boxMon != NULL
                    && GetBoxMonData(boxMon, MON_DATA_SPECIES, NULL) != SPECIES_NONE
                    && GetBoxMonData(boxMon, MON_DATA_PERSONALITY, NULL) == pid
                    && GetBoxMonData(boxMon, MON_DATA_OT_ID, NULL) == otId) {
                    PCStorage_DeleteBoxMonByIndexPair(pcStorage, box, slot);
                    *releasedOut = TRUE;
                    return TRUE;
                }
            }
        }
    }

    return FALSE;
}

static void SoulLink_RefreshLocalPartySnapshot(SaveData *saveData) {
    Party *party = SaveArray_Party_Get(saveData);
    int partyCount;
    int i;
    SoulLinkMonRecord rec;

    if (party == NULL) {
        return;
    }
    partyCount = Party_GetCount(party);
    if (partyCount < 0) {
        partyCount = 0;
    }
    if (partyCount > PARTY_SIZE) {
        partyCount = PARTY_SIZE;
    }

    MI_CpuClear8(sSoulLinkState.save.localParty, sizeof(sSoulLinkState.save.localParty));
    sSoulLinkState.save.localPartyCount = (u8)partyCount;
    for (i = 0; i < partyCount; i++) {
        Pokemon *mon = Party_GetMonByIndex(party, i);
        u32 pid;
        u32 otId;
        int idx;
        const SoulLinkMonRecord *existingPtr = NULL;

        if (mon == NULL) {
            continue;
        }
        pid = GetMonData(mon, MON_DATA_PERSONALITY, NULL);
        otId = GetMonData(mon, MON_DATA_OT_ID, NULL);
        idx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
        if (idx >= 0) {
            existingPtr = &sSoulLinkState.save.localMons[idx];
        }
        if (SoulLink_RecordFromPartyMon(mon, (u8)i, existingPtr, FALSE, &rec)) {
            sSoulLinkState.save.localParty[i] = rec;
            SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
        }
    }
}

static BOOL SoulLink_IsLinkIdInList(u16 linkId, const u16 *list, u8 count) {
    u8 i;

    for (i = 0u; i < count; i++) {
        if (list[i] == linkId) {
            return TRUE;
        }
    }
    return FALSE;
}

static BOOL SoulLink_FindLocalMonInParty(Party *party, u32 pid, u32 otId, int *slotOut) {
    int count;
    int i;

    if (party == NULL) {
        return FALSE;
    }
    count = Party_GetCount(party);
    if (count > PARTY_SIZE) {
        count = PARTY_SIZE;
    }
    for (i = 0; i < count; i++) {
        Pokemon *mon = Party_GetMonByIndex(party, i);
        if (mon != NULL
            && GetMonData(mon, MON_DATA_SPECIES, NULL) != SPECIES_NONE
            && GetMonData(mon, MON_DATA_PERSONALITY, NULL) == pid
            && GetMonData(mon, MON_DATA_OT_ID, NULL) == otId) {
            if (slotOut != NULL) {
                *slotOut = i;
            }
            return TRUE;
        }
    }
    return FALSE;
}

static BOOL SoulLink_FindLocalMonInPC(PCStorage *pcStorage, u32 pid, u32 otId, u32 *boxOut, u32 *slotOut) {
    u32 box;
    u32 slot;

    if (pcStorage == NULL) {
        return FALSE;
    }
    for (box = 0u; box < NUM_BOXES; box++) {
        for (slot = 0u; slot < MONS_PER_BOX; slot++) {
            BoxPokemon *boxMon = PCStorage_GetMonByIndexPair(pcStorage, box, slot);
            if (boxMon != NULL
                && GetBoxMonData(boxMon, MON_DATA_SPECIES, NULL) != SPECIES_NONE
                && GetBoxMonData(boxMon, MON_DATA_PERSONALITY, NULL) == pid
                && GetBoxMonData(boxMon, MON_DATA_OT_ID, NULL) == otId) {
                if (boxOut != NULL) {
                    *boxOut = box;
                }
                if (slotOut != NULL) {
                    *slotOut = slot;
                }
                return TRUE;
            }
        }
    }
    return FALSE;
}

static int SoulLink_CountUsablePartyMons(Party *party, int excludeSlot) {
    int count;
    int usable = 0;
    int i;

    if (party == NULL) {
        return 0;
    }
    count = Party_GetCount(party);
    if (count > PARTY_SIZE) {
        count = PARTY_SIZE;
    }
    for (i = 0; i < count; i++) {
        Pokemon *mon;
        u32 pid;
        u32 otId;
        int idx;
        if (i == excludeSlot) {
            continue;
        }
        mon = Party_GetMonByIndex(party, i);
        if (mon == NULL
            || GetMonData(mon, MON_DATA_SPECIES, NULL) == SPECIES_NONE
            || GetMonData(mon, MON_DATA_IS_EGG, NULL) != 0u
            || GetMonData(mon, MON_DATA_HP, NULL) == 0u) {
            continue;
        }
        pid = GetMonData(mon, MON_DATA_PERSONALITY, NULL);
        otId = GetMonData(mon, MON_DATA_OT_ID, NULL);
        idx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
        if (idx >= 0
            && (sSoulLinkState.save.localMons[idx].flags
                   & (SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_PENDING_DEATH | SL_MON_FLAG_PENDING_RELEASE))
                != 0u) {
            continue;
        }
        usable++;
    }
    return usable;
}

static BOOL SoulLink_ApplyLinkedPartySync(SaveData *saveData) {
    Party *party;
    PCStorage *pcStorage;
    u8 i;
    BOOL mutated = FALSE;
    BOOL unresolved = FALSE;
    BOOL hasUnknownLinkId = FALSE;

    if (!SoulLink_IsLinkedPartyEnabled() || !sSoulLinkState.desiredPartyApplyPending) {
        return FALSE;
    }

    // Discard superseded remote request if a newer local move already bumped partySyncRevision.
    if (sSoulLinkState.desiredPartySyncRev != sSoulLinkState.save.partySyncRevision) {
        sSoulLinkState.desiredPartyApplyPending = FALSE;
        return FALSE;
    }

    party = SaveArray_Party_Get(saveData);
    pcStorage = SaveArray_PCStorage_Get(saveData);
    if (party == NULL || pcStorage == NULL) {
        return FALSE;
    }

    sSoulLinkState.isApplyingPartySync = TRUE;

    // 1. Bring every desired linked mon from PC into Party (or swap with an undesired linked mon if Party is full).
    for (i = 0u; i < sSoulLinkState.desiredPartyLinkCount && i < PARTY_SIZE; i++) {
        u16 linkId = sSoulLinkState.desiredPartyLinkIds[i];
        int pairIdx = SoulLink_FindPairByLinkId(linkId);
        const SoulLinkPair *pair;
        u32 box = 0u;
        u32 slot = 0u;

        if (pairIdx < 0) {
            // Link ID may belong to an in-flight LINK_SYNC; wait for roster commit before clearing/depositing.
            unresolved = TRUE;
            hasUnknownLinkId = TRUE;
            continue;
        }
        pair = &sSoulLinkState.save.pairs[pairIdx];
        if (pair->state != SL_PAIR_ACTIVE) {
            continue;
        }
        if (SoulLink_FindLocalMonInParty(party, pair->localPersonality, pair->localOtId, NULL)) {
            continue;
        }
        if (!SoulLink_FindLocalMonInPC(pcStorage, pair->localPersonality, pair->localOtId, &box, &slot)) {
            // Mon might currently be in Day Care; retry later.
            unresolved = TRUE;
            continue;
        }

        if (Party_GetCount(party) < PARTY_SIZE) {
            BoxPokemon *pcMon = PCStorage_GetMonByIndexPair(pcStorage, box, slot);
            if (pcMon != NULL) {
                ZeroMonData(&sSoulLinkScratchMon);
                CopyBoxPokemonToPokemon(pcMon, &sSoulLinkScratchMon);
                if (Party_AddMon(party, &sSoulLinkScratchMon)) {
                    PCStorage_DeleteBoxMonByIndexPair(pcStorage, box, slot);
                    mutated = TRUE;
                }
            }
        } else {
            // Party is full (6/6): find an undesired linked mon in Party to swap with this PC slot.
            int pSlot;
            int swapSlot = -1;
            int pCount = Party_GetCount(party);
            if (pCount > PARTY_SIZE) {
                pCount = PARTY_SIZE;
            }
            for (pSlot = 0; pSlot < pCount; pSlot++) {
                Pokemon *pMon = Party_GetMonByIndex(party, pSlot);
                if (pMon != NULL && GetMonData(pMon, MON_DATA_SPECIES, NULL) != SPECIES_NONE) {
                    u32 pPid = GetMonData(pMon, MON_DATA_PERSONALITY, NULL);
                    u32 pOt = GetMonData(pMon, MON_DATA_OT_ID, NULL);
                    int pPairIdx = SoulLink_FindPairByLocal(pPid, pOt);
                    if (pPairIdx >= 0
                        && sSoulLinkState.save.pairs[pPairIdx].state == SL_PAIR_ACTIVE
                        && !SoulLink_IsLinkIdInList(
                            sSoulLinkState.save.pairs[pPairIdx].linkId,
                            sSoulLinkState.desiredPartyLinkIds,
                            sSoulLinkState.desiredPartyLinkCount)) {
                        swapSlot = pSlot;
                        break;
                    }
                }
            }
            if (swapSlot >= 0) {
                Pokemon *partyMon = Party_GetMonByIndex(party, swapSlot);
                BoxPokemon *pcMon = PCStorage_GetMonByIndexPair(pcStorage, box, slot);
                if (partyMon != NULL && pcMon != NULL) {
                    ZeroMonData(&sSoulLinkScratchMon);
                    CopyBoxPokemonToPokemon(pcMon, &sSoulLinkScratchMon);
                    MI_CpuCopy8(Mon_GetBoxMon(partyMon), &sSoulLinkScratchBoxMon, sizeof(BoxPokemon));
                    PCStorage_PlaceMonInBoxByIndexPair(pcStorage, box, slot, &sSoulLinkScratchBoxMon);
                    Party_SafeCopyMonToSlot_ResetAprijuiceModifiers(party, swapSlot, &sSoulLinkScratchMon);
                    mutated = TRUE;
                }
            } else {
                unresolved = TRUE;
            }
        }
    }

    // 2. Deposit any remaining undesired linked mons from Party into PC (never leaving Party without a usable mon).
    if (!hasUnknownLinkId) {
        int pSlot = 0;
        while (pSlot < Party_GetCount(party)) {
            Pokemon *pMon = Party_GetMonByIndex(party, pSlot);
            BOOL moved = FALSE;
            if (pMon != NULL && GetMonData(pMon, MON_DATA_SPECIES, NULL) != SPECIES_NONE) {
                u32 pPid = GetMonData(pMon, MON_DATA_PERSONALITY, NULL);
                u32 pOt = GetMonData(pMon, MON_DATA_OT_ID, NULL);
                int pPairIdx = SoulLink_FindPairByLocal(pPid, pOt);
                if (pPairIdx >= 0
                    && sSoulLinkState.save.pairs[pPairIdx].state == SL_PAIR_ACTIVE
                    && !SoulLink_IsLinkIdInList(
                        sSoulLinkState.save.pairs[pPairIdx].linkId,
                        sSoulLinkState.desiredPartyLinkIds,
                        sSoulLinkState.desiredPartyLinkCount)) {
                    if (SoulLink_CountUsablePartyMons(party, pSlot) > 0) {
                        MI_CpuCopy8(Mon_GetBoxMon(pMon), &sSoulLinkScratchBoxMon, sizeof(BoxPokemon));
                        if (PCStorage_PlaceMonInFirstEmptySlotInAnyBox(pcStorage, &sSoulLinkScratchBoxMon)) {
                            Party_RemoveMon(party, pSlot);
                            mutated = TRUE;
                            moved = TRUE;
                        } else {
                            unresolved = TRUE;
                        }
                    } else {
                        unresolved = TRUE;
                    }
                }
            }
            if (!moved) {
                pSlot++;
            }
        }
    }

    sSoulLinkState.isApplyingPartySync = FALSE;
    if (!unresolved) {
        sSoulLinkState.desiredPartyApplyPending = FALSE;
    }
    return mutated;
}

static void SoulLink_ProcessPendingActions(SaveData *saveData) {
    u16 i;
    Party *party;
    BOOL mutated = FALSE;

    if (!sSoulLinkState.initialized
        || !sSoulLinkState.saveLoaded
        || !sSoulLinkState.gameplayActive
        || saveData == NULL
        || sSoulLinkState.inBattle
        || sSoulLinkState.inPCBox
        || saveData->asyncWriteMan.waitingAsync) {
        return;
    }

    // 1. Execute pending permanent releases (excess mons from initial >1 link) and pending linked deaths.
    for (i = 0u; i < sSoulLinkState.save.localMonCount; i++) {
        SoulLinkMonRecord *rec = &sSoulLinkState.save.localMons[i];
        BOOL found = FALSE;
        BOOL released = FALSE;
        BOOL keptDead = FALSE;

        if (rec->species == SPECIES_NONE) {
            continue;
        }

        if ((rec->flags & SL_MON_FLAG_PENDING_RELEASE) != 0u) {
            found = SoulLink_DeleteLocalMonFromGame(saveData, rec->personality, rec->otId, &released, &keptDead);
            if (!found) {
                // Keep pending (e.g. mon is currently in Day Care) and retry once it returns to Party/PC.
                continue;
            }
            rec->flags &= (u16)~SL_MON_FLAG_PENDING_RELEASE;
            if (keptDead) {
                rec->flags |= SL_MON_FLAG_IS_DEAD;
                rec->hp = 0u;
                rec->status = 0u;
                rec->location = SL_LOC_FAINTED_DEAD;
            } else if (released) {
                rec->location = SL_LOC_RELEASED;
                rec->hp = 0u;
                rec->status = 0u;
                rec->boxIdx = 0xFFu;
                rec->slotIdx = 0xFFu;
                SoulLink_EmitLocalEvent(SL_EV_RELEASED, rec);
            }
            mutated = TRUE;
        } else if ((rec->flags & SL_MON_FLAG_PENDING_DEATH) != 0u) {
            int pairIdx;
            found = SoulLink_DeleteLocalMonFromGame(saveData, rec->personality, rec->otId, &released, &keptDead);
            if (!found) {
                // Keep pending (e.g. mon is currently in Day Care) and retry once it returns to Party/PC.
                continue;
            }
            rec->flags &= (u16)~SL_MON_FLAG_PENDING_DEATH;
            rec->flags |= SL_MON_FLAG_IS_DEAD;
            rec->hp = 0u;
            rec->status = 0u;
            if (released) {
                rec->location = SL_LOC_RELEASED;
                rec->boxIdx = 0xFFu;
                rec->slotIdx = 0xFFu;
                SoulLink_EmitLocalEvent(SL_EV_RELEASED, rec);
            } else {
                rec->location = SL_LOC_FAINTED_DEAD;
            }
            pairIdx = SoulLink_FindPairByLocal(rec->personality, rec->otId);
            if (pairIdx >= 0) {
                sSoulLinkState.save.pairs[pairIdx].flags &= (u8)~SL_PAIR_FLAG_LOCAL_DEATH_PENDING;
            }
            mutated = TRUE;
        }
    }

    // 1b. Execute pending linked deaths tracked by pair identity (even if evicted from the 128-entry roster).
    for (i = 0u; i < sSoulLinkState.save.pairCount; i++) {
        SoulLinkPair *pair = &sSoulLinkState.save.pairs[i];
        BOOL found = FALSE;
        BOOL released = FALSE;
        BOOL keptDead = FALSE;
        int localIdx;

        if (pair->state == SL_PAIR_NONE || (pair->flags & SL_PAIR_FLAG_LOCAL_DEATH_PENDING) == 0u) {
            continue;
        }

        found = SoulLink_DeleteLocalMonFromGame(
            saveData,
            pair->localPersonality,
            pair->localOtId,
            &released,
            &keptDead
        );
        if (!found) {
            continue;
        }

        pair->flags &= (u8)~SL_PAIR_FLAG_LOCAL_DEATH_PENDING;
        localIdx = SoulLink_FindMonIndex(
            sSoulLinkState.save.localMons,
            sSoulLinkState.save.localMonCount,
            pair->localPersonality,
            pair->localOtId
        );
        if (localIdx >= 0) {
            SoulLinkMonRecord *rec = &sSoulLinkState.save.localMons[localIdx];
            rec->flags &= (u16)~SL_MON_FLAG_PENDING_DEATH;
            rec->flags |= SL_MON_FLAG_IS_DEAD;
            rec->hp = 0u;
            rec->status = 0u;
            if (released) {
                rec->location = SL_LOC_RELEASED;
                rec->boxIdx = 0xFFu;
                rec->slotIdx = 0xFFu;
                SoulLink_EmitLocalEvent(SL_EV_RELEASED, rec);
            } else {
                rec->location = SL_LOC_FAINTED_DEAD;
            }
        }
        mutated = TRUE;
    }

    // 1c. Execute pending excess releases tracked by identity (even if evicted from follower's 128-entry roster).
    for (i = 0u; i < sSoulLinkState.pendingExcessCount; ) {
        SoulLinkPair *pe = &sSoulLinkState.pendingExcess[i];
        BOOL found = FALSE;
        BOOL released = FALSE;
        BOOL keptDead = FALSE;

        found = SoulLink_DeleteLocalMonFromGame(
            saveData,
            pe->localPersonality,
            pe->localOtId,
            &released,
            &keptDead
        );
        if (!found) {
            i++;
            continue;
        }
        if (released || keptDead) {
            u16 k;
            for (k = i; k + 1u < sSoulLinkState.pendingExcessCount; k++) {
                sSoulLinkState.pendingExcess[k] = sSoulLinkState.pendingExcess[k + 1u];
            }
            sSoulLinkState.pendingExcessCount--;
            mutated = TRUE;
        } else {
            i++;
        }
    }

    // 2. Continuously enforce HP=0 on any dead mon that remained in Party (e.g. sole remaining mon healed at PokeCenter).
    party = SaveArray_Party_Get(saveData);
    if (party != NULL) {
        int partyCount = Party_GetCount(party);
        int slot;
        if (partyCount > PARTY_SIZE) {
            partyCount = PARTY_SIZE;
        }
        for (slot = 0; slot < partyCount; slot++) {
            Pokemon *mon = Party_GetMonByIndex(party, slot);
            u32 pid;
            u32 otId;
            int idx;

            if (mon == NULL || GetMonData(mon, MON_DATA_SPECIES, NULL) == SPECIES_NONE) {
                continue;
            }
            pid = GetMonData(mon, MON_DATA_PERSONALITY, NULL);
            otId = GetMonData(mon, MON_DATA_OT_ID, NULL);
            idx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
            if (idx >= 0 && (sSoulLinkState.save.localMons[idx].flags & SL_MON_FLAG_IS_DEAD) != 0u) {
                if (GetMonData(mon, MON_DATA_HP, NULL) != 0u || GetMonData(mon, MON_DATA_STATUS, NULL) != 0u) {
                    u32 zero = 0u;
                    SetMonData(mon, MON_DATA_HP, &zero);
                    SetMonData(mon, MON_DATA_STATUS, &zero);
                    sSoulLinkState.save.localMons[idx].hp = 0u;
                    sSoulLinkState.save.localMons[idx].status = 0u;
                    sSoulLinkState.save.localMons[idx].location = SL_LOC_FAINTED_DEAD;
                    mutated = TRUE;
                }
            }
        }
    }

    // 3. Synchronize linked party membership (Party <-> PC Box) when linked_party rule is active.
    if (SoulLink_ApplyLinkedPartySync(saveData)) {
        mutated = TRUE;
    }

    if (mutated) {
        SoulLink_RefreshLocalPartySnapshot(saveData);
        sSoulLinkState.save.localRevision++;
        SoulLink_MarkDirty();
        if (sSoulLinkState.partnerOnline) {
            SoulLink_SendPartyUpdate();
        }
        SoulLink_FlushRamStateIfDirty();
    }
}

u32 SoulLinkSave_sizeof(void) {
    return sizeof(SoulLinkSaveData);
}

void SoulLinkSave_Init(SoulLinkSaveData *data) {
    if (data == NULL) {
        return;
    }
    MI_CpuClear8(data, sizeof(SoulLinkSaveData));
    data->magic = SOULLINK_SAVE_MAGIC;
    data->version = SOULLINK_SAVE_VERSION;
    data->localNextEventSeq = 1u;
    data->nextLinkId = 1u;
    data->randomizerSeed = 0u;
    data->randomizerFlags = RAND_FLAGS_DEFAULT;
    data->reservedV4 = SL_SAVE_V4_FLAG_ITEMS_INIT;
}

void SoulLink_Init(SaveData *saveData) {
    BOOL alreadyLoaded = sSoulLinkState.saveLoaded;

    SoulLinkTransport_Init();

    if (!alreadyLoaded) {
        sSoulLinkState.saveDirty = FALSE;
        // A loaded save keeps its dirty state across re-init, so it keeps the
        // matching chunk #6 write-failure report too.
        sSoulLinkState.flashWriteFailed = FALSE;
    }
    sSoulLinkState.ramStateDirty = TRUE;
    sSoulLinkState.isProcessingIncoming = FALSE;
    sSoulLinkState.snapshotInProgress = FALSE;
    sSoulLinkState.snapshotNextIdx = 0u;
    sSoulLinkState.snapshotTxRevision = 0u;
    sSoulLinkState.snapshotTxTotal = 0u;
    sSoulLinkState.snapshotStageActive = FALSE;
    sSoulLinkState.snapshotStageRevision = 0u;
    sSoulLinkState.snapshotStageTotal = 0u;
    sSoulLinkState.snapshotStageNextIndex = 0u;
    sSoulLinkState.committedSnapshotRev = 0u;
    sSoulLinkState.snapshotRestartNeeded = FALSE;
    sSoulLinkState.fullSyncNeeded = FALSE;
    sSoulLinkState.linkSyncInProgress = FALSE;
    sSoulLinkState.linkSyncNeeded = FALSE;
    sSoulLinkState.linkTxTotal = 0u;
    sSoulLinkState.linkTxNextIdx = 0u;
    sSoulLinkState.linkStageActive = FALSE;
    sSoulLinkState.linkStageTotal = 0u;
    sSoulLinkState.linkStageNextIdx = 0u;
    sSoulLinkState.partnerSnapshotCommitted = FALSE;
    sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
    sSoulLinkState.partnerCapFlags = 0u;
    sSoulLinkState.pendingExcessCount = 0u;
    sSoulLinkState.gameplayActive = FALSE;
    sSoulLinkState.inBattle = FALSE;
    sSoulLinkState.inPCBox = FALSE;
    MI_CpuClear8(sSoulLinkState.localCatchSeq, sizeof(sSoulLinkState.localCatchSeq));
    MI_CpuClear8(sSoulLinkState.partnerCatchSeq, sizeof(sSoulLinkState.partnerCatchSeq));
    sSoulLinkState.nextCatchSeq = 0u;
    sSoulLinkState.flashLoadPending = FALSE;
    sSoulLinkState.handshakePending = FALSE;
    sSoulLinkState.partyUpdatePending = FALSE;
    sSoulLinkState.outboxOverflowed = FALSE;
    sSoulLinkState.pendingBattleCatchCount = 0u;
    sSoulLinkState.frameTick = 0u;
    sSoulLinkState.lastScanTick = 0u;
    sSoulLinkState.lastHeartbeatTick = 0u;
    sSoulLinkState.lastOutboxRetryTick = 0u;
    sSoulLinkState.nextBoxScanIdx = 0u;
    sSoulLinkState.lastBridgeFlags = 0u;
    sSoulLinkState.relayConnected = 0u;
    sSoulLinkState.partnerOnline = 0u;
    sSoulLinkState.peerCount = 0u;
    sSoulLinkState.nextTxSeq = 1u;
    sSoulLinkState.localRuleFlags = 0u;
    sSoulLinkState.encounterSyncPending = FALSE;
    sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
    sSoulLinkState.partySyncPending = FALSE;
    sSoulLinkState.localPartySyncDirty = FALSE;
    sSoulLinkState.desiredPartyApplyPending = FALSE;
    sSoulLinkState.isApplyingPartySync = FALSE;
    sSoulLinkState.desiredPartyLinkCount = 0u;
    MI_CpuClear8(sSoulLinkState.desiredPartyLinkIds, sizeof(sSoulLinkState.desiredPartyLinkIds));
    sSoulLinkState.desiredPartySyncRev = 0u;
    sSoulLinkState.desiredPartyOriginTid = 0u;
    sSoulLinkState.localRandomizerFlags = RAND_FLAGS_DEFAULT;
    sSoulLinkState.localRandomizerSeed = 0u;
    sSoulLinkState.localRandomizerConfigured = FALSE;
    sSoulLinkState.randomizerSyncPending = FALSE;
    sSoulLinkState.initialized = TRUE;

    if (!alreadyLoaded) {
        if (saveData != NULL && Save_FileExists(saveData) && !saveData->isNewGame) {
            SoulLink_OnSaveLoaded(saveData);
        } else {
            SoulLinkSave_Init(&sSoulLinkState.save);
            sSoulLinkState.saveLoaded = FALSE;
        }
    }

    SoulLink_FlushRamStateIfDirty();
}

void SoulLink_OnNewGame(void) {
    SoulLinkSave_Init(&sSoulLinkState.save);
    sSoulLinkState.saveLoaded = FALSE;
    sSoulLinkState.saveDirty = FALSE;
    sSoulLinkState.relayConnected = 0u;
    sSoulLinkState.partnerOnline = 0u;
    sSoulLinkState.peerCount = 0u;
    sSoulLinkState.lastBridgeFlags = 0u;
    sSoulLinkState.committedSnapshotRev = 0u;
    sSoulLinkState.snapshotStageActive = FALSE;
    sSoulLinkState.snapshotStageRevision = 0u;
    sSoulLinkState.snapshotStageTotal = 0u;
    sSoulLinkState.snapshotStageNextIndex = 0u;
    sSoulLinkState.snapshotInProgress = FALSE;
    sSoulLinkState.snapshotNextIdx = 0u;
    sSoulLinkState.snapshotTxRevision = 0u;
    sSoulLinkState.snapshotTxTotal = 0u;
    sSoulLinkState.snapshotRestartNeeded = FALSE;
    sSoulLinkState.fullSyncNeeded = FALSE;
    sSoulLinkState.linkSyncInProgress = FALSE;
    sSoulLinkState.linkSyncNeeded = FALSE;
    sSoulLinkState.linkTxTotal = 0u;
    sSoulLinkState.linkTxNextIdx = 0u;
    sSoulLinkState.linkStageActive = FALSE;
    sSoulLinkState.linkStageTotal = 0u;
    sSoulLinkState.linkStageNextIdx = 0u;
    sSoulLinkState.partnerSnapshotCommitted = FALSE;
    sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
    sSoulLinkState.partnerCapFlags = 0u;
    sSoulLinkState.pendingExcessCount = 0u;
    sSoulLinkState.gameplayActive = FALSE;
    sSoulLinkState.inBattle = FALSE;
    sSoulLinkState.inPCBox = FALSE;
    MI_CpuClear8(sSoulLinkState.localCatchSeq, sizeof(sSoulLinkState.localCatchSeq));
    MI_CpuClear8(sSoulLinkState.partnerCatchSeq, sizeof(sSoulLinkState.partnerCatchSeq));
    sSoulLinkState.nextCatchSeq = 0u;
    sSoulLinkState.flashLoadPending = FALSE;
    sSoulLinkState.flashWriteFailed = FALSE;
    sSoulLinkState.handshakePending = FALSE;
    sSoulLinkState.partyUpdatePending = FALSE;
    sSoulLinkState.outboxOverflowed = FALSE;
    sSoulLinkState.pendingBattleCatchCount = 0u;
    sSoulLinkState.linkSyncInProgress = FALSE;
    sSoulLinkState.linkSyncNeeded = FALSE;
    sSoulLinkState.linkTxTotal = 0u;
    sSoulLinkState.linkTxNextIdx = 0u;
    sSoulLinkState.linkStageActive = FALSE;
    sSoulLinkState.linkStageTotal = 0u;
    sSoulLinkState.linkStageNextIdx = 0u;
    sSoulLinkState.partnerSnapshotCommitted = FALSE;
    sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
    sSoulLinkState.partnerCapFlags = 0u;
    sSoulLinkState.pendingExcessCount = 0u;
    sSoulLinkState.gameplayActive = FALSE;
    sSoulLinkState.inBattle = FALSE;
    sSoulLinkState.inPCBox = FALSE;
    MI_CpuClear8(sSoulLinkState.localCatchSeq, sizeof(sSoulLinkState.localCatchSeq));
    MI_CpuClear8(sSoulLinkState.partnerCatchSeq, sizeof(sSoulLinkState.partnerCatchSeq));
    sSoulLinkState.nextCatchSeq = 0u;
    sSoulLinkState.localRuleFlags = 0u;
    sSoulLinkState.encounterSyncPending = FALSE;
    sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
    sSoulLinkState.partySyncPending = FALSE;
    sSoulLinkState.localPartySyncDirty = FALSE;
    sSoulLinkState.desiredPartyApplyPending = FALSE;
    sSoulLinkState.isApplyingPartySync = FALSE;
    sSoulLinkState.desiredPartyLinkCount = 0u;
    MI_CpuClear8(sSoulLinkState.desiredPartyLinkIds, sizeof(sSoulLinkState.desiredPartyLinkIds));
    sSoulLinkState.desiredPartySyncRev = 0u;
    sSoulLinkState.desiredPartyOriginTid = 0u;
    sSoulLinkState.localRandomizerFlags = RAND_FLAGS_DEFAULT;
    sSoulLinkState.localRandomizerSeed = 0u;
    sSoulLinkState.localRandomizerConfigured = FALSE;
    sSoulLinkState.randomizerSyncPending = FALSE;
    if (sSoulLinkState.initialized) {
        SoulLinkTransport_BumpSessionGen();
        sSoulLinkState.ramStateDirty = TRUE;
        SoulLink_FlushRamStateIfDirty();
    }
}

static void SoulLink_CopyValidatedSave(const SoulLinkSaveData *loadedBuf) {
    if (loadedBuf->version == SOULLINK_SAVE_VERSION_V1) {
        MI_CpuClear8(&sSoulLinkState.save, sizeof(SoulLinkSaveData));
        MI_CpuCopy8(loadedBuf, &sSoulLinkState.save, SOULLINK_SAVE_V1_SIZE);
        sSoulLinkState.save.version = SOULLINK_SAVE_VERSION;
        sSoulLinkState.save.nextLinkId = 1u;
        sSoulLinkState.save.randomizerSeed = 0u;
        sSoulLinkState.save.randomizerFlags = RAND_FLAGS_DEFAULT;
        sSoulLinkState.save.reservedV4 = SL_SAVE_V4_FLAG_ITEMS_INIT;
    } else if (loadedBuf->version == SOULLINK_SAVE_VERSION_V2) {
        MI_CpuClear8(&sSoulLinkState.save, sizeof(SoulLinkSaveData));
        MI_CpuCopy8(loadedBuf, &sSoulLinkState.save, SOULLINK_SAVE_V2_SIZE);
        sSoulLinkState.save.version = SOULLINK_SAVE_VERSION;
        sSoulLinkState.save.randomizerSeed = 0u;
        sSoulLinkState.save.randomizerFlags = RAND_FLAGS_DEFAULT;
        sSoulLinkState.save.reservedV4 = SL_SAVE_V4_FLAG_ITEMS_INIT;
    } else if (loadedBuf->version == SOULLINK_SAVE_VERSION_V3) {
        MI_CpuClear8(&sSoulLinkState.save, sizeof(SoulLinkSaveData));
        MI_CpuCopy8(loadedBuf, &sSoulLinkState.save, SOULLINK_SAVE_V3_SIZE);
        sSoulLinkState.save.version = SOULLINK_SAVE_VERSION;
        sSoulLinkState.save.randomizerSeed = 0u;
        sSoulLinkState.save.randomizerFlags = RAND_FLAGS_DEFAULT;
        sSoulLinkState.save.reservedV4 = SL_SAVE_V4_FLAG_ITEMS_INIT;
    } else {
        MI_CpuCopy8(loadedBuf, &sSoulLinkState.save, sizeof(SoulLinkSaveData));
        sSoulLinkState.save.randomizerFlags &= RAND_FLAGS_MASK;
        if ((sSoulLinkState.save.reservedV4 & SL_SAVE_V4_FLAG_ITEMS_INIT) == 0u) {
            sSoulLinkState.save.randomizerFlags |= RAND_FLAG_ITEMS;
            sSoulLinkState.save.reservedV4 |= SL_SAVE_V4_FLAG_ITEMS_INIT;
        }
    }
    sSoulLinkState.save.roomCode[SOULLINK_ROOM_CODE_LEN - 1u] = '\0';
    if (sSoulLinkState.save.localNextEventSeq == 0u) {
        sSoulLinkState.save.localNextEventSeq = 1u;
    }
    if (sSoulLinkState.save.nextLinkId == 0u) {
        sSoulLinkState.save.nextLinkId = 1u;
    }
    if (sSoulLinkState.save.pairCount > SOULLINK_MAX_PAIRS) {
        sSoulLinkState.save.pairCount = SOULLINK_MAX_PAIRS;
    }
    if (sSoulLinkState.save.localMonCount > SOULLINK_MAX_TRACKED_MONS) {
        sSoulLinkState.save.localMonCount = SOULLINK_MAX_TRACKED_MONS;
    }
    if (sSoulLinkState.save.partnerMonCount > SOULLINK_MAX_TRACKED_MONS) {
        sSoulLinkState.save.partnerMonCount = SOULLINK_MAX_TRACKED_MONS;
    }
    if (sSoulLinkState.save.localPartyCount > PARTY_SIZE) {
        sSoulLinkState.save.localPartyCount = PARTY_SIZE;
    }
    if (sSoulLinkState.save.partnerPartyCount > PARTY_SIZE) {
        sSoulLinkState.save.partnerPartyCount = PARTY_SIZE;
    }
    if (sSoulLinkState.save.outboxCount > SOULLINK_OUTBOX_CAPACITY
        || sSoulLinkState.save.outboxHead >= SOULLINK_OUTBOX_CAPACITY) {
        sSoulLinkState.save.outboxCount = 0u;
        sSoulLinkState.save.outboxHead = 0u;
    }
}

static BOOL SoulLink_ReadFlashSave(SaveData *saveData, u32 curTid, int *readStatusOut) {
    int status = LOAD_STATUS_NOT_EXIST;
    BOOL readOk;

    readOk = ReadExtraSaveChunkNonFatal(
        saveData,
        SOULLINK_EXTRA_SAVE_CHUNK_ID,
        sSoulLinkFlashBuf,
        sSoulLinkFlashScratch,
        sizeof(sSoulLinkFlashBuf),
        &status
    );
    *readStatusOut = status;
    if (readOk && status == LOAD_STATUS_IS_GOOD) {
        const SoulLinkSaveData *loadedBuf = (const SoulLinkSaveData *)sSoulLinkFlashBuf;
        if (loadedBuf->magic == SOULLINK_SAVE_MAGIC
            && (loadedBuf->version == SOULLINK_SAVE_VERSION
                || loadedBuf->version == SOULLINK_SAVE_VERSION_V3
                || loadedBuf->version == SOULLINK_SAVE_VERSION_V2
                || loadedBuf->version == SOULLINK_SAVE_VERSION_V1)
            && (loadedBuf->localTrainerId == 0u || curTid == 0u || loadedBuf->localTrainerId == curTid)) {
            SoulLink_CopyValidatedSave(loadedBuf);
            return TRUE;
        }
    }
    return FALSE;
}

void SoulLink_OnSaveLoaded(SaveData *saveData) {
    int readStatus = LOAD_STATUS_NOT_EXIST;
    u32 curTid = 0u;
    PlayerProfile *profile;
    BOOL loadedFromFlash = FALSE;

    if (saveData == NULL || saveData->isNewGame) {
        return;
    }

    sSoulLinkState.pendingBattleCatchCount = 0u;

    profile = Save_PlayerData_GetProfile(saveData);
    if (profile != NULL) {
        curTid = PlayerProfile_GetTrainerID(profile);
    }

    // Preserve live in-RAM SoulLink updates when SaveData_TryLoadOnContinue() reloads
    // the same save file (e.g. partner updates received & ACKed at the title screen),
    // unless a previous Flash read failed temporarily and must be retried.
    if (sSoulLinkState.saveLoaded
        && !sSoulLinkState.flashLoadPending
        && sSoulLinkState.save.localTrainerId == curTid) {
        SoulLink_HydrateLocalBaseline(saveData);
        sSoulLinkState.ramStateDirty = TRUE;
        SoulLink_FlushRamStateIfDirty();

        if (sSoulLinkState.partnerOnline) {
            SoulLink_BeginFullSync(saveData);
        } else if (sSoulLinkState.relayConnected) {
            SoulLink_SendHandshake(saveData);
        }
        return;
    }

    sSoulLinkState.committedSnapshotRev = 0u;
    sSoulLinkState.snapshotStageActive = FALSE;
    sSoulLinkState.snapshotStageRevision = 0u;
    sSoulLinkState.snapshotStageTotal = 0u;
    sSoulLinkState.snapshotStageNextIndex = 0u;
    sSoulLinkState.snapshotInProgress = FALSE;
    sSoulLinkState.snapshotNextIdx = 0u;
    sSoulLinkState.snapshotTxRevision = 0u;
    sSoulLinkState.snapshotTxTotal = 0u;
    sSoulLinkState.snapshotRestartNeeded = FALSE;
    sSoulLinkState.fullSyncNeeded = FALSE;
    sSoulLinkState.linkSyncInProgress = FALSE;
    sSoulLinkState.linkSyncNeeded = FALSE;
    sSoulLinkState.linkTxTotal = 0u;
    sSoulLinkState.linkTxNextIdx = 0u;
    sSoulLinkState.linkStageActive = FALSE;
    sSoulLinkState.linkStageTotal = 0u;
    sSoulLinkState.linkStageNextIdx = 0u;
    sSoulLinkState.partnerSnapshotCommitted = FALSE;
    sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
    sSoulLinkState.partnerCapFlags = 0u;
    sSoulLinkState.pendingExcessCount = 0u;
    sSoulLinkState.gameplayActive = FALSE;
    sSoulLinkState.inBattle = FALSE;
    sSoulLinkState.inPCBox = FALSE;
    MI_CpuClear8(sSoulLinkState.localCatchSeq, sizeof(sSoulLinkState.localCatchSeq));
    MI_CpuClear8(sSoulLinkState.partnerCatchSeq, sizeof(sSoulLinkState.partnerCatchSeq));
    sSoulLinkState.nextCatchSeq = 0u;
    sSoulLinkState.flashLoadPending = FALSE;
    sSoulLinkState.flashWriteFailed = FALSE;
    sSoulLinkState.handshakePending = FALSE;
    sSoulLinkState.partyUpdatePending = FALSE;
    sSoulLinkState.outboxOverflowed = FALSE;

    if (Save_FlashChipIsDetected(saveData)) {
        if (SoulLink_ReadFlashSave(saveData, curTid, &readStatus)) {
            loadedFromFlash = TRUE;
        } else if (readStatus == LOAD_STATUS_TOTAL_FAIL) {
            // Both mirrors failed to read temporarily: allow the main game to
            // continue with an in-RAM baseline, but keep loading pending so a
            // normal SAVE never overwrites an intact unread Flash checkpoint.
            sSoulLinkState.flashLoadPending = TRUE;
        }
    }

    if (!loadedFromFlash) {
        SoulLinkSave_Init(&sSoulLinkState.save);
    }

    SoulLink_HydrateLocalBaseline(saveData);
    sSoulLinkState.saveLoaded = TRUE;
    sSoulLinkState.saveDirty = (!loadedFromFlash && !sSoulLinkState.flashLoadPending);
    sSoulLinkState.ramStateDirty = TRUE;
    SoulLink_FlushRamStateIfDirty();

    if (!sSoulLinkState.flashLoadPending) {
        if (sSoulLinkState.partnerOnline) {
            SoulLink_BeginFullSync(saveData);
        } else if (sSoulLinkState.relayConnected) {
            SoulLink_SendHandshake(saveData);
        }
    }
}

BOOL SoulLink_FlushSave(SaveData *saveData) {
    int writeRes;

    if (saveData == NULL
        || !Save_FlashChipIsDetected(saveData)
        || !Save_FileExists(saveData)
        || saveData->isNewGame) {
        return FALSE;
    }
    if (saveData->asyncWriteMan.waitingAsync) {
        return FALSE;
    }

    if (sSoulLinkState.flashLoadPending) {
        int readStatus = LOAD_STATUS_TOTAL_FAIL;
        u32 curTid = 0u;
        PlayerProfile *profile = Save_PlayerData_GetProfile(saveData);
        BOOL loadedOk;

        if (profile != NULL) {
            curTid = PlayerProfile_GetTrainerID(profile);
        }
        loadedOk = SoulLink_ReadFlashSave(saveData, curTid, &readStatus);
        if (!loadedOk && readStatus == LOAD_STATUS_TOTAL_FAIL) {
            return FALSE;
        }
        sSoulLinkState.flashLoadPending = FALSE;
        if (loadedOk) {
            SoulLink_HydrateLocalBaseline(saveData);
            sSoulLinkState.ramStateDirty = TRUE;
            SoulLink_FlushRamStateIfDirty();
        }
    }

    sSoulLinkState.save.magic = SOULLINK_SAVE_MAGIC;
    sSoulLinkState.save.version = SOULLINK_SAVE_VERSION;
    MI_CpuCopy8(&sSoulLinkState.save, sSoulLinkFlashBuf, sizeof(SoulLinkSaveData));
    writeRes = WriteExtraSaveChunkNonFatal(
        saveData,
        SOULLINK_EXTRA_SAVE_CHUNK_ID,
        sSoulLinkFlashBuf,
        sSoulLinkFlashScratch,
        sizeof(sSoulLinkFlashBuf)
    );

    if (writeRes == WRITE_STATUS_SUCCESS) {
        sSoulLinkState.saveDirty = FALSE;
        sSoulLinkState.flashWriteFailed = FALSE;
        return TRUE;
    }
    if (writeRes == WRITE_STATUS_NEXT) {
        // First mirror succeeded with the newest copy, but the second mirror write failed.
        // Keep saveDirty TRUE so the next normal save repairs the degraded mirror.
        sSoulLinkState.saveDirty = TRUE;
        sSoulLinkState.flashWriteFailed = FALSE;
        return TRUE;
    }
    // The new copy reached no mirror: the main save is still complete, but the
    // SoulLink checkpoint on Flash is stale. Keep saveDirty so the next SAVE retries,
    // and expose the failure via SL_ROM_FLAG_SAVE_FLUSH_FAILED.
    sSoulLinkState.saveDirty = TRUE;
    sSoulLinkState.flashWriteFailed = TRUE;
    return FALSE;
}

void SoulLink_OnContinueLoaded(SaveData *saveData) {
    if (!sSoulLinkState.initialized || saveData == NULL || saveData->isNewGame) {
        return;
    }
    sSoulLinkState.gameplayActive = TRUE;
    SoulLink_ProcessPendingActions(saveData);
}

void SoulLink_OnSaveWritten(SaveData *saveData) {
    if (!sSoulLinkState.initialized) {
        return;
    }
    if (saveData == NULL || !Save_FileExists(saveData) || saveData->isNewGame) {
        return;
    }
    sSoulLinkState.gameplayActive = TRUE;
    if (!sSoulLinkState.saveLoaded) {
        SoulLinkSave_Init(&sSoulLinkState.save);
        SoulLink_HydrateLocalBaseline(saveData);
        sSoulLinkState.saveLoaded = TRUE;
        sSoulLinkState.saveDirty = TRUE;
        sSoulLinkState.ramStateDirty = TRUE;
        SoulLink_FlushRamStateIfDirty();
    }
    if (sSoulLinkState.saveDirty || sSoulLinkState.flashLoadPending) {
        // Non-fatal: the main save already completed. A chunk #6 write that
        // reached no mirror is recorded in flashWriteFailed by FlushSave and
        // published to the bridge through romFlags (see SoulLink_GetRomFlags).
        (void)SoulLink_FlushSave(saveData);
    }
}

static u32 SoulLink_GetRomFlags(BOOL hasSave) {
    u32 romFlags;

    if (!hasSave) {
        return 0u;
    }
    romFlags = SL_ROM_FLAG_SAVE_LOADED | SL_ROM_FLAG_TRACKING_ACTIVE;
    if (sSoulLinkState.flashWriteFailed) {
        romFlags |= SL_ROM_FLAG_SAVE_FLUSH_FAILED;
    }
    return romFlags;
}

void SoulLink_FrameUpdate(SaveData *saveData) {
    u32 bridgeFlags = 0u;
    char bridgeRoom[SOULLINK_ROOM_CODE_LEN];
    u32 romFlags = 0u;
    BOOL hasSave;
    u32 i;
    BOOL roomChanged = FALSE;

    if (!sSoulLinkState.initialized) {
        return;
    }

    sSoulLinkState.frameTick++;
    hasSave = (saveData != NULL && Save_FileExists(saveData) && !saveData->isNewGame);
    if (!hasSave && sSoulLinkState.saveLoaded) {
        SoulLink_OnNewGame();
    }
    romFlags = SoulLink_GetRomFlags(hasSave);

    SoulLink_FlushRamStateIfDirty();

    SoulLinkTransport_Poll(
        romFlags,
        sSoulLinkState.save.localRevision,
        sSoulLinkState.save.partnerRevision,
        sSoulLinkState.save.localTrainerId,
        sSoulLinkState.save.partnerTrainerId,
        sSoulLinkState.save.localMonCount,
        sSoulLinkState.save.partnerMonCount,
        &sSoulLinkState.save,
        &bridgeFlags,
        bridgeRoom
    );

    if (!hasSave) {
        sSoulLinkState.saveLoaded = FALSE;
        sSoulLinkState.relayConnected = 0u;
        sSoulLinkState.partnerOnline = 0u;
        sSoulLinkState.lastBridgeFlags = 0u;
        sSoulLinkState.snapshotStageActive = FALSE;
        sSoulLinkState.snapshotInProgress = FALSE;
        sSoulLinkState.snapshotRestartNeeded = FALSE;
        sSoulLinkState.fullSyncNeeded = FALSE;
        sSoulLinkState.handshakePending = FALSE;
        sSoulLinkState.partyUpdatePending = FALSE;
        sSoulLinkState.partnerSnapshotCommitted = FALSE;
        sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
        sSoulLinkState.linkStageActive = FALSE;
        sSoulLinkState.linkSyncInProgress = FALSE;
        return;
    }

    if (!sSoulLinkState.saveLoaded) {
        SoulLink_OnSaveLoaded(saveData);
    }

    if (bridgeRoom[0] != '\0') {
        for (i = 0u; i < SOULLINK_ROOM_CODE_LEN; i++) {
            if (sSoulLinkState.save.roomCode[i] != bridgeRoom[i]) {
                roomChanged = TRUE;
                break;
            }
        }
        if (roomChanged) {
            if (sSoulLinkState.save.roomCode[0] != '\0') {
                SoulLink_ResetPartnerSessionState();
                SoulLinkTransport_FlushRx();
            }
            for (i = 0u; i < SOULLINK_ROOM_CODE_LEN; i++) {
                sSoulLinkState.save.roomCode[i] = bridgeRoom[i];
            }
            sSoulLinkState.save.roomCode[SOULLINK_ROOM_CODE_LEN - 1u] = '\0';
            SoulLink_MarkDirty();
        }
    }

    if (bridgeFlags != sSoulLinkState.lastBridgeFlags) {
        u8 prevRelay = sSoulLinkState.relayConnected;
        u8 prevPartner = sSoulLinkState.partnerOnline;
        u16 prevRules = sSoulLinkState.localRuleFlags;

        sSoulLinkState.relayConnected = (u8)((bridgeFlags & SL_BRIDGE_FLAG_RELAY_CONNECTED) != 0u ? 1u : 0u);
        sSoulLinkState.partnerOnline = (u8)((bridgeFlags & SL_BRIDGE_FLAG_PARTNER_ONLINE) != 0u ? 1u : 0u);
        sSoulLinkState.localRuleFlags = SoulLink_RuleFlagsFromBridge(bridgeFlags);
        sSoulLinkState.lastBridgeFlags = bridgeFlags;

        if (sSoulLinkState.localRuleFlags != prevRules) {
            if (!sSoulLinkState.partnerOnline || SoulLink_IsLinkLeader()) {
                sSoulLinkState.save.effectiveRuleFlags = sSoulLinkState.localRuleFlags;
                SoulLink_MarkDirty();
                if (sSoulLinkState.partnerOnline) {
                    sSoulLinkState.encounterSyncPending = TRUE;
                    sSoulLinkState.linkSyncNeeded = TRUE;
                    if ((sSoulLinkState.localRuleFlags & SL_RULE_LINKED_PARTY) != 0u) {
                        sSoulLinkState.partySyncPending = TRUE;
                    }
                }
            }
        }

        if (!sSoulLinkState.relayConnected) {
            sSoulLinkState.handshakePending = FALSE;
        }
        if (prevPartner && !sSoulLinkState.partnerOnline) {
            sSoulLinkState.snapshotStageActive = FALSE;
            sSoulLinkState.snapshotInProgress = FALSE;
            sSoulLinkState.snapshotRestartNeeded = FALSE;
            sSoulLinkState.partyUpdatePending = FALSE;
            sSoulLinkState.linkStageActive = FALSE;
            sSoulLinkState.linkSyncInProgress = FALSE;
            sSoulLinkState.partnerSnapshotCommitted = FALSE;
            sSoulLinkState.partnerEncounterSyncCommitted = FALSE;
        }
        if (!prevPartner && sSoulLinkState.partnerOnline) {
            SoulLink_BeginFullSync(saveData);
        } else if ((!prevRelay || roomChanged || sSoulLinkState.handshakePending) && sSoulLinkState.relayConnected) {
            SoulLink_SendHandshake(saveData);
        }
    } else if ((roomChanged || sSoulLinkState.handshakePending) && sSoulLinkState.relayConnected) {
        SoulLink_SendHandshake(saveData);
    }

    if ((bridgeFlags & SL_BRIDGE_FLAG_RAND_CONFIG_PRESENT) != 0u) {
        u16 newRandFlags = SoulLink_RandomizerFlagsFromBridge(bridgeFlags);
        BOOL randFlagsChanged = (!sSoulLinkState.localRandomizerConfigured
            || newRandFlags != sSoulLinkState.localRandomizerFlags);

        sSoulLinkState.localRandomizerConfigured = TRUE;
        sSoulLinkState.localRandomizerFlags = newRandFlags;

        if (randFlagsChanged) {
            if (!sSoulLinkState.partnerOnline || SoulLink_IsLinkLeader()) {
                sSoulLinkState.save.randomizerFlags = newRandFlags;
                SoulLink_MarkDirty();
                if (sSoulLinkState.partnerOnline) {
                    sSoulLinkState.randomizerSyncPending = TRUE;
                }
            }
        }
    }

    SoulLink_ProcessIncoming(saveData);

    if (sSoulLinkState.partnerOnline
        && !sSoulLinkState.handshakePending
        && (sSoulLinkState.outboxOverflowed || sSoulLinkState.fullSyncNeeded)
        && !sSoulLinkState.snapshotInProgress) {
        SoulLink_BeginFullSync(saveData);
    }

    if (sSoulLinkState.partnerOnline && !sSoulLinkState.handshakePending && sSoulLinkState.partyUpdatePending) {
        SoulLink_SendPartyUpdate();
    }

    if (sSoulLinkState.snapshotInProgress && !sSoulLinkState.handshakePending) {
        SoulLink_StepSnapshotTransfer();
    }

    if (sSoulLinkState.localPartySyncDirty
        && !sSoulLinkState.inPCBox
        && !sSoulLinkState.inBattle
        && !sSoulLinkState.isApplyingPartySync
        && SoulLink_IsLinkedPartyEnabled()) {
        SoulLink_RefreshLocalPartySnapshot(saveData);
        sSoulLinkState.localPartySyncDirty = FALSE;
        sSoulLinkState.desiredPartyApplyPending = FALSE;
        sSoulLinkState.save.partySyncRevision++;
        sSoulLinkState.partySyncPending = TRUE;
        SoulLink_MarkDirty();
    }

    if (sSoulLinkState.partnerOnline && !sSoulLinkState.handshakePending && !sSoulLinkState.snapshotInProgress) {
        if (sSoulLinkState.randomizerSyncPending) {
            SoulLink_SendRandomizerSync();
        }
        if (sSoulLinkState.encounterSyncPending) {
            SoulLink_SendEncounterSync();
        }
        if (sSoulLinkState.linkSyncNeeded && !sSoulLinkState.linkSyncInProgress) {
            SoulLink_BeginLinkSync();
        }
        if (sSoulLinkState.linkSyncInProgress) {
            SoulLink_StepLinkSyncTransfer();
        } else {
            SoulLink_EvaluateLinks();
        }
        if (sSoulLinkState.partySyncPending && !sSoulLinkState.linkSyncInProgress) {
            SoulLink_SendPartySync(FALSE);
        }
    }

    SoulLink_ProcessPendingActions(saveData);

    if (!saveData->asyncWriteMan.waitingAsync
        && (u32)(sSoulLinkState.frameTick - sSoulLinkState.lastScanTick) >= SOULLINK_SCAN_INTERVAL_FRAMES) {
        sSoulLinkState.lastScanTick = sSoulLinkState.frameTick;
        SoulLink_ScanLocalParty(saveData);
        SoulLink_ScanOnePCBox(saveData);
    }

    if (sSoulLinkState.partnerOnline
        && !sSoulLinkState.handshakePending
        && !sSoulLinkState.snapshotInProgress
        && sSoulLinkState.save.outboxCount > 0u
        && (u32)(sSoulLinkState.frameTick - sSoulLinkState.lastOutboxRetryTick) >= SOULLINK_OUTBOX_RETRY_FRAMES) {
        sSoulLinkState.lastOutboxRetryTick = sSoulLinkState.frameTick;
        SoulLink_ReplayOutbox(SOULLINK_MAX_OUTBOX_REPLAY_BURST);
    }

    if ((sSoulLinkState.relayConnected || sSoulLinkState.partnerOnline)
        && !sSoulLinkState.handshakePending
        && (u32)(sSoulLinkState.frameTick - sSoulLinkState.lastHeartbeatTick) >= SOULLINK_HEARTBEAT_INTERVAL_FRAMES) {
        sSoulLinkState.lastHeartbeatTick = sSoulLinkState.frameTick;
        SoulLink_SendHeartbeat();
    }

    SoulLink_FlushRamStateIfDirty();
}

void SoulLink_OnMonCaught(SaveData *saveData, Pokemon *mon, BOOL sentToBox, u8 partySlot) {
    SoulLinkMonRecord rec;
    u8 slotIdx = 0xFFu;
    u8 boxIdx = 0xFFu;

    if (!sSoulLinkState.initialized
        || !sSoulLinkState.saveLoaded
        || sSoulLinkState.isProcessingIncoming
        || saveData == NULL
        || mon == NULL) {
        return;
    }

    if (sentToBox) {
        PCStorage *pcStorage = SaveArray_PCStorage_Get(saveData);
        if (pcStorage != NULL) {
            boxIdx = (u8)PCStorage_GetActiveBox(pcStorage);
        }
    } else if (partySlot < PARTY_SIZE) {
        slotIdx = partySlot;
    }

    if (!SoulLink_RecordFromPartyMon(mon, slotIdx, NULL, TRUE, &rec)) {
        return;
    }

    if (sentToBox) {
        rec.location = SL_LOC_PC_BOX;
        rec.boxIdx = boxIdx;
        rec.slotIdx = 0xFFu;
    } else {
        rec.location = SL_LOC_PARTY;
        rec.boxIdx = 0xFFu;
        rec.slotIdx = slotIdx;
    }

    if (SoulLink_IsTrackableEncounterMapSec(rec.metLocation)) {
        u8 encState = SoulLink_GetEncounterState(sSoulLinkState.save.localEncounters, rec.metLocation);
        if (encState == SL_ENC_UNVISITED) {
            SoulLink_SetEncounterState(sSoulLinkState.save.localEncounters, rec.metLocation, SL_ENC_CAUGHT);
            rec.flags |= SL_MON_FLAG_WILD_ENCOUNTER;
            sSoulLinkState.save.encounterRevision++;
            sSoulLinkState.encounterSyncPending = TRUE;
        } else {
            rec.flags |= SL_MON_FLAG_EXTRA_ROUTE_CATCH;
            if (SoulLink_IsDeleteExtraRouteCatchesEnabled()) {
                rec.flags |= SL_MON_FLAG_PENDING_RELEASE;
            }
        }
    }

    SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
    SoulLink_EmitLocalEvent(SL_EV_CAUGHT, &rec);
    SoulLink_EvaluateLinks();

    if (!sentToBox && slotIdx < PARTY_SIZE) {
        sSoulLinkState.save.localParty[slotIdx] = rec;
        if ((u8)(slotIdx + 1u) > sSoulLinkState.save.localPartyCount) {
            sSoulLinkState.save.localPartyCount = (u8)(slotIdx + 1u);
        }
        sSoulLinkState.pendingBattleCatchCount = sSoulLinkState.save.localPartyCount;
        if (sSoulLinkState.partnerOnline) {
            SoulLink_SendPartyUpdate();
        }
    }

    SoulLink_FlushRamStateIfDirty();
}

void SoulLink_OnBattleMonFainted(SaveData *saveData, Pokemon *battleMon) {
    Party *party;
    int partyCount;
    int i;
    int partySlot = -1;
    u16 species;
    u32 pid;
    u32 otId;
    int existingIdx;
    BOOL wasDead = FALSE;
    const SoulLinkMonRecord *existingPtr = NULL;
    SoulLinkMonRecord rec;

    if (!sSoulLinkState.initialized
        || !sSoulLinkState.saveLoaded
        || sSoulLinkState.isProcessingIncoming
        || saveData == NULL
        || battleMon == NULL) {
        return;
    }

    species = (u16)GetMonData(battleMon, MON_DATA_SPECIES, NULL);
    if (species == SPECIES_NONE) {
        return;
    }

    pid = GetMonData(battleMon, MON_DATA_PERSONALITY, NULL);
    otId = GetMonData(battleMon, MON_DATA_OT_ID, NULL);

    party = SaveArray_Party_Get(saveData);
    if (party == NULL) {
        return;
    }

    partyCount = Party_GetCount(party);
    if (partyCount < 0) {
        partyCount = 0;
    }
    if (partyCount > PARTY_SIZE) {
        partyCount = PARTY_SIZE;
    }

    for (i = 0; i < partyCount; i++) {
        Pokemon *partyMon = Party_GetMonByIndex(party, i);
        if (partyMon != NULL
            && GetMonData(partyMon, MON_DATA_SPECIES, NULL) != SPECIES_NONE
            && GetMonData(partyMon, MON_DATA_PERSONALITY, NULL) == pid
            && GetMonData(partyMon, MON_DATA_OT_ID, NULL) == otId) {
            partySlot = i;
            break;
        }
    }

    // Exclude non-player party Pokemon (e.g. AI multi-battle partners)
    if (partySlot < 0) {
        return;
    }

    existingIdx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
    if (existingIdx >= 0) {
        existingPtr = &sSoulLinkState.save.localMons[existingIdx];
        wasDead = (existingPtr->flags & SL_MON_FLAG_IS_DEAD) != 0u;
    }

    if (!SoulLink_RecordFromPartyMon(battleMon, (u8)partySlot, existingPtr, TRUE, &rec)) {
        return;
    }

    rec.hp = 0u;
    rec.location = SL_LOC_FAINTED_DEAD;
    rec.flags |= (u16)(SL_MON_FLAG_IS_DEAD | SL_MON_FLAG_LOCAL_FAINT);
    rec.boxIdx = 0xFFu;
    rec.slotIdx = (u8)partySlot;

    SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
    sSoulLinkState.save.localParty[partySlot] = rec;
    if (sSoulLinkState.save.localPartyCount < (u8)partyCount) {
        sSoulLinkState.save.localPartyCount = (u8)partyCount;
    }

    if (!wasDead) {
        SoulLink_OnLocalMonDied(rec.personality, rec.otId);
        SoulLink_EmitLocalEvent(SL_EV_FAINTED, &rec);
        if (sSoulLinkState.partnerOnline) {
            SoulLink_SendPartyUpdate();
        }
    } else {
        SoulLink_MarkDirty();
    }

    SoulLink_FlushRamStateIfDirty();
}

void SoulLink_OnMonReleased(SaveData *saveData, BoxPokemon *boxMon) {
    SoulLinkMonRecord rec;
    u32 pid;
    u32 otId;
    int existingIdx;
    const SoulLinkMonRecord *existingPtr = NULL;

    if (!sSoulLinkState.initialized
        || !sSoulLinkState.saveLoaded
        || sSoulLinkState.isProcessingIncoming
        || saveData == NULL
        || boxMon == NULL) {
        return;
    }

    if (GetBoxMonData(boxMon, MON_DATA_SPECIES, NULL) == SPECIES_NONE) {
        return;
    }

    pid = GetBoxMonData(boxMon, MON_DATA_PERSONALITY, NULL);
    otId = GetBoxMonData(boxMon, MON_DATA_OT_ID, NULL);
    existingIdx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
    if (existingIdx >= 0) {
        existingPtr = &sSoulLinkState.save.localMons[existingIdx];
    }

    if (!SoulLink_RecordFromBoxMon(boxMon, 0xFFu, 0xFFu, existingPtr, FALSE, &rec)) {
        return;
    }

    rec.flags &= (u16)~(SL_MON_FLAG_PENDING_RELEASE | SL_MON_FLAG_PENDING_DEATH);
    rec.location = SL_LOC_RELEASED;
    rec.boxIdx = 0xFFu;
    rec.slotIdx = 0xFFu;

    {
        int pairIdx = SoulLink_FindPairByLocal(pid, otId);
        u16 k;
        if (pairIdx >= 0) {
            sSoulLinkState.save.pairs[pairIdx].flags &= (u8)~SL_PAIR_FLAG_LOCAL_DEATH_PENDING;
        }
        for (k = 0u; k < sSoulLinkState.pendingExcessCount; ) {
            if (sSoulLinkState.pendingExcess[k].localPersonality == pid
                && sSoulLinkState.pendingExcess[k].localOtId == otId) {
                u16 j;
                for (j = k; j + 1u < sSoulLinkState.pendingExcessCount; j++) {
                    sSoulLinkState.pendingExcess[j] = sSoulLinkState.pendingExcess[j + 1u];
                }
                sSoulLinkState.pendingExcessCount--;
            } else {
                k++;
            }
        }
    }

    SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
    SoulLink_EmitLocalEvent(SL_EV_RELEASED, &rec);
    SoulLink_FlushRamStateIfDirty();
}

void SoulLink_OnMonMovedPC(SaveData *saveData, BoxPokemon *boxMon, BOOL toParty, u8 boxIdx, u8 slotIdx) {
    SoulLinkMonRecord rec;
    u32 pid;
    u32 otId;
    int existingIdx;
    SoulLinkMonRecord prevRec;
    BOOL hadExisting = FALSE;

    if (!sSoulLinkState.initialized
        || !sSoulLinkState.saveLoaded
        || sSoulLinkState.isProcessingIncoming
        || saveData == NULL
        || boxMon == NULL) {
        return;
    }

    if (GetBoxMonData(boxMon, MON_DATA_SPECIES, NULL) == SPECIES_NONE) {
        return;
    }

    pid = GetBoxMonData(boxMon, MON_DATA_PERSONALITY, NULL);
    otId = GetBoxMonData(boxMon, MON_DATA_OT_ID, NULL);
    existingIdx = SoulLink_FindMonIndex(sSoulLinkState.save.localMons, sSoulLinkState.save.localMonCount, pid, otId);
    if (existingIdx >= 0) {
        prevRec = sSoulLinkState.save.localMons[existingIdx];
        hadExisting = TRUE;
    }

    if (!SoulLink_RecordFromBoxMon(boxMon, toParty ? 0xFFu : boxIdx, slotIdx, hadExisting ? &prevRec : NULL, !hadExisting, &rec)) {
        return;
    }

    if (toParty) {
        rec.location = (u8)(((rec.flags & SL_MON_FLAG_IS_DEAD) != 0u) ? SL_LOC_FAINTED_DEAD : SL_LOC_PARTY);
        rec.boxIdx = 0xFFu;
        rec.slotIdx = slotIdx;
    } else {
        rec.location = (u8)(((rec.flags & SL_MON_FLAG_IS_DEAD) != 0u) ? SL_LOC_FAINTED_DEAD : SL_LOC_PC_BOX);
        rec.boxIdx = boxIdx;
        rec.slotIdx = slotIdx;
    }

    SoulLink_UpsertMon(sSoulLinkState.save.localMons, &sSoulLinkState.save.localMonCount, &rec);
    if (toParty) {
        if (!hadExisting || prevRec.location != SL_LOC_PARTY) {
            SoulLink_EmitLocalEvent(SL_EV_WITHDRAWN, &rec);
        } else {
            SoulLink_MarkDirty();
        }
    } else {
        if (hadExisting && prevRec.location == SL_LOC_PARTY) {
            SoulLink_EmitLocalEvent(SL_EV_BOXED, &rec);
        } else {
            SoulLink_MarkDirty();
        }
    }

    if (!sSoulLinkState.isApplyingPartySync && SoulLink_IsLinkedPartyEnabled()) {
        // pc_box.c invokes SoulLink_OnMonMovedPC before removing deposited slots from Party.
        // Mark dirty and publish once the move commits (when PC Box closes / next overworld frame).
        sSoulLinkState.localPartySyncDirty = TRUE;
        sSoulLinkState.desiredPartyApplyPending = FALSE;
        SoulLink_MarkDirty();
    }

    SoulLink_FlushRamStateIfDirty();
}

void SoulLink_OnWildBattleResult(SaveData *saveData, u16 mapSection, u32 battleType, int winFlag) {
    u8 curState;

    if (!sSoulLinkState.initialized
        || !sSoulLinkState.saveLoaded
        || sSoulLinkState.isProcessingIncoming
        || saveData == NULL) {
        return;
    }

    if ((battleType
            & (BATTLE_TYPE_TRAINER | BATTLE_TYPE_LINK | BATTLE_TYPE_FRONTIER | BATTLE_TYPE_PAL_PARK
                | BATTLE_TYPE_TUTORIAL | BATTLE_TYPE_BUG_CONTEST | BATTLE_TYPE_DEBUG))
        != 0u) {
        return;
    }

    if (!SoulLink_IsTrackableEncounterMapSec(mapSection)) {
        return;
    }

    curState = SoulLink_GetEncounterState(sSoulLinkState.save.localEncounters, mapSection);
    if (curState != SL_ENC_UNVISITED) {
        return;
    }

    if (winFlag == BATTLE_OUTCOME_MON_CAUGHT) {
        SoulLink_SetEncounterState(sSoulLinkState.save.localEncounters, mapSection, SL_ENC_CAUGHT);
        sSoulLinkState.save.encounterRevision++;
        sSoulLinkState.encounterSyncPending = TRUE;
        SoulLink_MarkDirty();
        SoulLink_EvaluateLinks();
    } else if (winFlag == BATTLE_OUTCOME_WIN
               || winFlag == BATTLE_OUTCOME_LOSE
               || winFlag == BATTLE_OUTCOME_DRAW
               || winFlag == BATTLE_OUTCOME_PLAYER_FLED
               || winFlag == BATTLE_OUTCOME_FOE_FLED) {
        SoulLinkMonRecord evMon;
        MI_CpuClear8(&evMon, sizeof(evMon));
        evMon.metLocation = mapSection;
        SoulLink_SetEncounterState(sSoulLinkState.save.localEncounters, mapSection, SL_ENC_FAILED);
        sSoulLinkState.save.encounterRevision++;
        sSoulLinkState.encounterSyncPending = TRUE;
        SoulLink_EmitLocalEvent(SL_EV_ENCOUNTER_FAILED, &evMon);
        SoulLink_EvaluateLinks();
    }

    SoulLink_FlushRamStateIfDirty();
}

void SoulLink_SetBattleActive(BOOL active) {
    if (active) {
        sSoulLinkState.gameplayActive = TRUE;
    }
    sSoulLinkState.inBattle = active ? TRUE : FALSE;
}

void SoulLink_OnBattleEnded(SaveData *saveData) {
    sSoulLinkState.gameplayActive = TRUE;
    sSoulLinkState.inBattle = FALSE;
    sSoulLinkState.pendingBattleCatchCount = 0u;
    SoulLink_ProcessPendingActions(saveData);
}

void SoulLink_SetPCBoxActive(BOOL active) {
    if (active) {
        sSoulLinkState.gameplayActive = TRUE;
    }
    sSoulLinkState.inPCBox = active ? TRUE : FALSE;
}

const SoulLinkSaveData *SoulLink_GetSaveData(void) {
    return &sSoulLinkState.save;
}

BOOL SoulLink_IsRelayConnected(void) {
    return sSoulLinkState.relayConnected != 0u;
}

BOOL SoulLink_IsPartnerOnline(void) {
    return sSoulLinkState.partnerOnline != 0u;
}

u32 SoulLink_GetRandomizerSeed(void) {
    if (!sSoulLinkState.initialized) {
        return 0u;
    }
    return sSoulLinkState.save.randomizerSeed;
}

u16 SoulLink_GetRandomizerFlags(void) {
    if (!sSoulLinkState.initialized) {
        return RAND_FLAGS_DEFAULT;
    }
    return (u16)(sSoulLinkState.save.randomizerFlags & RAND_FLAGS_MASK);
}

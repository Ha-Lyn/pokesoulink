#include "randomizer.h"

#include "constants/items.h"
#include "constants/species.h"

#include "filesystem.h"
#include "player_data.h"
#include "pokemon.h"
#include "pokemon_types_def.h"
#include "soullink.h"

static u16 sBstCache[MAX_SPECIES + 1];
static BOOL sBstCacheReady = FALSE;
static u16 sCandidatePool[MAX_SPECIES];
static u16 sFieldItemPool[ITEMS_COUNT];
static u16 sFieldItemPoolCount = 0u;
static BOOL sFieldItemPoolReady = FALSE;

static u32 Randomizer_Hash32(u32 x) {
    x += 0x9E3779B9u;
    x = (x ^ (x >> 16)) * 0x85EBCA6Bu;
    x = (x ^ (x >> 13)) * 0xC2B2AE35u;
    return x ^ (x >> 16);
}

static u32 Randomizer_ComputeHash(u32 seed, RandomizerContext ctx, u32 contextId, u8 slot, u16 origSpecies, u32 attempt) {
    u32 h = Randomizer_Hash32(seed ^ 0xA5A55A5Au);
    h = Randomizer_Hash32(h ^ ((u32)ctx * 0x27D4EB2Du));
    h = Randomizer_Hash32(h ^ contextId);
    h = Randomizer_Hash32(h ^ (((u32)slot << 16) | (u32)origSpecies));
    h = Randomizer_Hash32(h ^ (attempt * 0x165667B1u));
    return h;
}

static BOOL Randomizer_IsLegendary(u16 species) {
    switch (species) {
    case SPECIES_ARTICUNO:
    case SPECIES_ZAPDOS:
    case SPECIES_MOLTRES:
    case SPECIES_MEWTWO:
    case SPECIES_MEW:
    case SPECIES_RAIKOU:
    case SPECIES_ENTEI:
    case SPECIES_SUICUNE:
    case SPECIES_LUGIA:
    case SPECIES_HO_OH:
    case SPECIES_CELEBI:
    case SPECIES_REGIROCK:
    case SPECIES_REGICE:
    case SPECIES_REGISTEEL:
    case SPECIES_LATIAS:
    case SPECIES_LATIOS:
    case SPECIES_KYOGRE:
    case SPECIES_GROUDON:
    case SPECIES_RAYQUAZA:
    case SPECIES_JIRACHI:
    case SPECIES_DEOXYS:
    case SPECIES_UXIE:
    case SPECIES_MESPRIT:
    case SPECIES_AZELF:
    case SPECIES_DIALGA:
    case SPECIES_PALKIA:
    case SPECIES_HEATRAN:
    case SPECIES_REGIGIGAS:
    case SPECIES_GIRATINA:
    case SPECIES_CRESSELIA:
    case SPECIES_PHIONE:
    case SPECIES_MANAPHY:
    case SPECIES_DARKRAI:
    case SPECIES_SHAYMIN:
    case SPECIES_ARCEUS:
        return TRUE;
    default:
        return FALSE;
    }
}

static BOOL Randomizer_IsEarlyHazard(u16 species) {
    switch (species) {
    case SPECIES_SHEDINJA:
    case SPECIES_DITTO:
    case SPECIES_UNOWN:
    case SPECIES_SMEARGLE:
    case SPECIES_WOBBUFFET:
        return TRUE;
    default:
        return FALSE;
    }
}

static void Randomizer_EnsureBstCache(void) {
    NARC *narc;
    BASE_STATS stats;
    u16 s;

    if (sBstCacheReady) {
        return;
    }

    narc = NARC_New(NARC_poketool_personal_personal, HEAP_ID_DEFAULT);
    sBstCache[0] = 0u;
    for (s = 1u; s <= MAX_SPECIES; s++) {
        if (narc != NULL) {
            NARC_ReadWholeMember(narc, s, &stats);
        } else {
            LoadMonPersonal(s, &stats);
        }
        sBstCache[s] = (u16)((u32)stats.hp + (u32)stats.atk + (u32)stats.def + (u32)stats.speed + (u32)stats.spatk + (u32)stats.spdef);
    }
    if (narc != NULL) {
        NARC_Delete(narc);
    }
    sBstCacheReady = TRUE;
}

static BOOL Randomizer_IsCandidateAllowed(u16 candidate, u16 origSpecies, u16 flags) {
    if ((flags & RAND_FLAG_BAN_LEGENDARIES) != 0u) {
        BOOL origLeg = Randomizer_IsLegendary(origSpecies);
        BOOL candLeg = Randomizer_IsLegendary(candidate);
        if (origLeg != candLeg) {
            return FALSE;
        }
    }
    if ((flags & RAND_FLAG_BAN_EARLY_HAZARDS) != 0u && !Randomizer_IsLegendary(origSpecies)) {
        if (Randomizer_IsEarlyHazard(candidate)) {
            return FALSE;
        }
    }
    return TRUE;
}

static u16 Randomizer_BuildCandidatePool(u16 origSpecies, u16 flags, u16 bstTolerance) {
    u16 count = 0u;
    u16 origBst = 0u;
    u16 s;

    if (bstTolerance != 0xFFFFu) {
        Randomizer_EnsureBstCache();
        origBst = sBstCache[origSpecies];
    }

    for (s = 1u; s <= MAX_SPECIES; s++) {
        if (!Randomizer_IsCandidateAllowed(s, origSpecies, flags)) {
            continue;
        }
        if (bstTolerance != 0xFFFFu) {
            u16 candBst = sBstCache[s];
            u16 diff = (candBst >= origBst) ? (u16)(candBst - origBst) : (u16)(origBst - candBst);
            if (diff > bstTolerance) {
                continue;
            }
        }
        sCandidatePool[count++] = s;
    }

    return count;
}

static u16 Randomizer_SelectPool(u16 origSpecies, u16 flags) {
    u16 count;

    if ((flags & RAND_FLAG_SIMILAR_STRENGTH) != 0u) {
        u16 origBst;
        u16 tol1;
        u16 tol2;

        Randomizer_EnsureBstCache();
        origBst = sBstCache[origSpecies];

        tol1 = (u16)(origBst / 10u);
        if (tol1 < 50u) {
            tol1 = 50u;
        }
        count = Randomizer_BuildCandidatePool(origSpecies, flags, tol1);
        if (count >= 5u) {
            return count;
        }

        tol2 = (u16)(origBst / 5u);
        if (tol2 < 100u) {
            tol2 = 100u;
        }
        count = Randomizer_BuildCandidatePool(origSpecies, flags, tol2);
        if (count >= 3u) {
            return count;
        }

        count = Randomizer_BuildCandidatePool(origSpecies, flags, 200u);
        if (count >= 1u) {
            return count;
        }
    }

    count = Randomizer_BuildCandidatePool(origSpecies, flags, 0xFFFFu);
    return count;
}

static u16 Randomizer_RollFromPool(u32 seed, RandomizerContext ctx, u32 contextId, u8 slot, u16 origSpecies, u32 attempt, u16 poolCount) {
    u32 h = Randomizer_ComputeHash(seed, ctx, contextId, slot, origSpecies, attempt);
    if (poolCount == 0u) {
        return (u16)(1u + (h % (u32)MAX_SPECIES));
    }
    return sCandidatePool[h % (u32)poolCount];
}

BOOL Randomizer_IsEnabled(void) {
#ifdef SOULLINK_RANDOMIZER
    return TRUE;
#else
    return FALSE;
#endif
}

BOOL Randomizer_IsItemsEnabled(void) {
#ifdef SOULLINK_RANDOMIZER_ITEMS
    return (Randomizer_GetFlags() & RAND_FLAG_ITEMS) != 0u;
#else
    return FALSE;
#endif
}

static BOOL Randomizer_IsFieldItemProtected(u16 itemId) {
    if (itemId >= ITEM_HM01 && itemId <= ITEM_HM08) {
        return TRUE;
    }
    if (itemId >= ITEM_EXPLORER_KIT) {
        if ((itemId >= ITEM_FAST_BALL && itemId <= ITEM_MOON_BALL) || itemId == ITEM_RAGECANDYBAR) {
            return FALSE;
        }
        return TRUE;
    }
    return FALSE;
}

static BOOL Randomizer_IsFieldItemCandidateAllowed(u16 itemId) {
    if (itemId >= ITEM_FAST_BALL && itemId <= ITEM_MOON_BALL) {
        return TRUE;
    }
    if (itemId == ITEM_RAGECANDYBAR) {
        return TRUE;
    }
    if (itemId < ITEM_MIN || itemId > ITEM_TM92) {
        return FALSE;
    }
    if (itemId == ITEM_SAFARI_BALL || itemId == ITEM_CHERISH_BALL) {
        return FALSE;
    }
    if (itemId == ITEM_ODD_KEYSTONE || itemId == ITEM_GRISEOUS_ORB) {
        return FALSE;
    }
    if (itemId >= ITEM_UNUSED_113 && itemId <= ITEM_UNUSED_134) {
        return FALSE;
    }
    if (itemId >= ITEM_GRASS_MAIL && itemId <= ITEM_BRICK_MAIL) {
        return FALSE;
    }
    return TRUE;
}

static void Randomizer_EnsureFieldItemPool(void) {
    u16 itemId;

    if (sFieldItemPoolReady) {
        return;
    }

    sFieldItemPoolCount = 0u;
    for (itemId = ITEM_MIN; itemId <= ITEM_MAX; itemId++) {
        if (Randomizer_IsFieldItemCandidateAllowed(itemId)) {
            sFieldItemPool[sFieldItemPoolCount++] = itemId;
        }
    }
    sFieldItemPoolReady = TRUE;
}

u16 Randomizer_MapFieldItem(u32 seed, RandomizerContext ctx, u32 itemIndex, u16 origItem) {
    u32 h;

    if (!Randomizer_IsItemsEnabled() || origItem == ITEM_NONE || origItem > ITEM_MAX) {
        return origItem;
    }
    if (Randomizer_IsFieldItemProtected(origItem)) {
        return origItem;
    }

    Randomizer_EnsureFieldItemPool();
    if (sFieldItemPoolCount == 0u) {
        return origItem;
    }

    h = Randomizer_ComputeHash(seed, ctx, itemIndex, 0u, origItem, 0u);
    return sFieldItemPool[h % (u32)sFieldItemPoolCount];
}

u32 Randomizer_GetSeed(SaveData *saveData) {
    u32 persisted = SoulLink_GetRandomizerSeed();
    if (persisted != 0u) {
        return persisted;
    }
    if (saveData == NULL) {
        return 0u;
    }
    return PlayerProfile_GetTrainerID(Save_PlayerData_GetProfile(saveData));
}

u16 Randomizer_GetFlags(void) {
    return SoulLink_GetRandomizerFlags();
}

s32 Randomizer_AdjustCatchRate(s32 catchRate) {
    if (!Randomizer_IsEnabled()) {
        return catchRate;
    }
    if ((Randomizer_GetFlags() & RAND_FLAG_MIN_CATCH_RATE) == 0u) {
        return catchRate;
    }
    if (catchRate < RAND_MIN_CATCH_RATE_FLOOR) {
        return RAND_MIN_CATCH_RATE_FLOOR;
    }
    return catchRate;
}

u16 Randomizer_MapSpecies(u32 seed, RandomizerContext ctx, u32 contextId, u8 slot, u16 origSpecies) {
    u16 flags;

    if (!Randomizer_IsEnabled() || origSpecies == SPECIES_NONE || origSpecies > MAX_SPECIES) {
        return origSpecies;
    }

    flags = Randomizer_GetFlags();

    if (ctx == RAND_CTX_STARTER && slot < 3) {
        static const u16 sOrigStarters[3] = {
            SPECIES_CHIKORITA,
            SPECIES_CYNDAQUIL,
            SPECIES_TOTODILE,
        };
        u16 chosen[3];
        u8 i;
        for (i = 0; i <= slot; i++) {
            u16 poolCount = Randomizer_SelectPool(sOrigStarters[i], flags);
            u32 attempt = 0u;
            u16 candidate;
            for (;;) {
                BOOL duplicate = FALSE;
                u8 j;
                candidate = Randomizer_RollFromPool(seed, ctx, contextId, i, sOrigStarters[i], attempt, poolCount);
                for (j = 0; j < i; j++) {
                    if (chosen[j] == candidate) {
                        duplicate = TRUE;
                        break;
                    }
                }
                if (!duplicate || attempt >= 64u) {
                    break;
                }
                attempt++;
            }
            chosen[i] = candidate;
        }
        return chosen[slot];
    }

    if ((flags & (RAND_FLAG_SIMILAR_STRENGTH | RAND_FLAG_BAN_LEGENDARIES | RAND_FLAG_BAN_EARLY_HAZARDS)) == 0u) {
        u32 h = Randomizer_ComputeHash(seed, ctx, contextId, slot, origSpecies, 0u);
        return (u16)(1u + (h % (u32)MAX_SPECIES));
    }

    {
        u16 poolCount = Randomizer_SelectPool(origSpecies, flags);
        return Randomizer_RollFromPool(seed, ctx, contextId, slot, origSpecies, 0u, poolCount);
    }
}

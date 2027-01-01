#include "randomizer.h"

#include "constants/species.h"

#include "player_data.h"

static u32 Randomizer_Hash32(u32 x) {
    x += 0x9E3779B9u;
    x = (x ^ (x >> 16)) * 0x85EBCA6Bu;
    x = (x ^ (x >> 13)) * 0xC2B2AE35u;
    return x ^ (x >> 16);
}

static u16 Randomizer_RollSpecies(u32 seed, RandomizerContext ctx, u32 contextId, u8 slot, u16 origSpecies, u32 attempt) {
    u32 h = Randomizer_Hash32(seed ^ 0xA5A55A5Au);
    h = Randomizer_Hash32(h ^ ((u32)ctx * 0x27D4EB2Du));
    h = Randomizer_Hash32(h ^ contextId);
    h = Randomizer_Hash32(h ^ (((u32)slot << 16) | (u32)origSpecies));
    h = Randomizer_Hash32(h ^ (attempt * 0x165667B1u));
    return (u16)(1u + (h % (u32)MAX_SPECIES));
}

BOOL Randomizer_IsEnabled(void) {
#ifdef SOULLINK_RANDOMIZER
    return TRUE;
#else
    return FALSE;
#endif
}

u32 Randomizer_GetSeed(SaveData *saveData) {
    if (saveData == NULL) {
        return 0;
    }
    return PlayerProfile_GetTrainerID(Save_PlayerData_GetProfile(saveData));
}

u16 Randomizer_MapSpecies(u32 seed, RandomizerContext ctx, u32 contextId, u8 slot, u16 origSpecies) {
    if (!Randomizer_IsEnabled() || origSpecies == SPECIES_NONE || origSpecies > MAX_SPECIES) {
        return origSpecies;
    }

    if (ctx == RAND_CTX_STARTER && slot < 3) {
        static const u16 sOrigStarters[3] = {
            SPECIES_CHIKORITA,
            SPECIES_CYNDAQUIL,
            SPECIES_TOTODILE,
        };
        u16 chosen[3];
        u8 i;
        for (i = 0; i <= slot; i++) {
            u32 attempt = 0;
            u16 candidate;
            for (;;) {
                BOOL duplicate = FALSE;
                u8 j;
                candidate = Randomizer_RollSpecies(seed, ctx, contextId, i, sOrigStarters[i], attempt);
                for (j = 0; j < i; j++) {
                    if (chosen[j] == candidate) {
                        duplicate = TRUE;
                        break;
                    }
                }
                if (!duplicate) {
                    break;
                }
                attempt++;
            }
            chosen[i] = candidate;
        }
        return chosen[slot];
    }

    return Randomizer_RollSpecies(seed, ctx, contextId, slot, origSpecies, 0);
}

#ifndef POKEHEARTGOLD_RANDOMIZER_H
#define POKEHEARTGOLD_RANDOMIZER_H

#include "global.h"

#include "save.h"
#include "soullink.h"

typedef enum RandomizerContext {
    RAND_CTX_WILD = 1,
    RAND_CTX_TRAINER,
    RAND_CTX_STARTER,
    RAND_CTX_STATIC,
    RAND_CTX_GIFT,
    RAND_CTX_SAFARI,
    RAND_CTX_BUG_CONTEST,
    RAND_CTX_ROAMER,
    RAND_CTX_ITEM_BALL,
    RAND_CTX_HIDDEN_ITEM,
} RandomizerContext;

#define RAND_MIN_CATCH_RATE_FLOOR 45

BOOL Randomizer_IsEnabled(void);
BOOL Randomizer_IsItemsEnabled(void);
u32 Randomizer_GetSeed(SaveData *saveData);
u16 Randomizer_GetFlags(void);
u16 Randomizer_MapSpecies(u32 seed, RandomizerContext ctx, u32 contextId, u8 slot, u16 origSpecies);
u16 Randomizer_MapFieldItem(u32 seed, RandomizerContext ctx, u32 itemIndex, u16 origItem);
s32 Randomizer_AdjustCatchRate(s32 catchRate);

#endif // POKEHEARTGOLD_RANDOMIZER_H

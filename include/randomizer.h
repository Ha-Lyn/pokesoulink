#ifndef POKEHEARTGOLD_RANDOMIZER_H
#define POKEHEARTGOLD_RANDOMIZER_H

#include "global.h"

#include "save.h"

typedef enum RandomizerContext {
    RAND_CTX_WILD = 1,
    RAND_CTX_TRAINER,
    RAND_CTX_STARTER,
    RAND_CTX_STATIC,
    RAND_CTX_GIFT,
} RandomizerContext;

BOOL Randomizer_IsEnabled(void);
u32 Randomizer_GetSeed(SaveData *saveData);
u16 Randomizer_MapSpecies(u32 seed, RandomizerContext ctx, u32 contextId, u8 slot, u16 origSpecies);

#endif // POKEHEARTGOLD_RANDOMIZER_H

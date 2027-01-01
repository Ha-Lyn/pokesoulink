#include "constants/items.h"
#include "constants/std_script.h"

#include "bag.h"
#include "field_system.h"
#include "randomizer.h"
#include "scrcmd.h"
#include "script_manager.h"

extern BOOL ItemIsTMOrHM(u16 item_id);

BOOL ScrCmd_GiveItem(ScriptContext *ctx) {
    FieldSystem *sav_ptr = ctx->fieldSystem;
    u16 item_id = ScriptGetVar(ctx);
    u16 quantity = ScriptGetVar(ctx);
    u16 *ret_ptr = ScriptGetVarPointer(ctx);

    Bag *bag = Save_Bag_Get(sav_ptr->saveData);
    *ret_ptr = Bag_AddItem(bag, item_id, quantity, HEAP_ID_FIELD1);

    return FALSE;
}

BOOL ScrCmd_TakeItem(ScriptContext *ctx) {
    FieldSystem *sav_ptr = ctx->fieldSystem;
    u16 item_id = ScriptGetVar(ctx);
    u16 quantity = ScriptGetVar(ctx);
    u16 *ret_ptr = ScriptGetVarPointer(ctx);

    Bag *bag = Save_Bag_Get(sav_ptr->saveData);
    *ret_ptr = Bag_TakeItem(bag, item_id, quantity, HEAP_ID_FIELD1);

    return FALSE;
}

BOOL ScrCmd_HasSpaceForItem(ScriptContext *ctx) {
    FieldSystem *sav_ptr = ctx->fieldSystem;
    u16 item_id = ScriptGetVar(ctx);
    u16 quantity = ScriptGetVar(ctx);
    u16 *ret_ptr = ScriptGetVarPointer(ctx);
    Bag *bag;

    if (Randomizer_IsItemsEnabled()) {
        u16 *activeScript = FieldSysGetAttrAddr(sav_ptr, SCRIPTENV_ACTIVE_SCRIPT_NUMBER);
        if (activeScript != NULL && *activeScript >= _std_item_ball && *activeScript < _std_hidden_item) {
            u16 *var8004 = FieldSysGetAttrAddr(sav_ptr, SCRIPTENV_SPECIAL_VAR_8004);
            u32 seed = Randomizer_GetSeed(sav_ptr->saveData);
            item_id = Randomizer_MapFieldItem(seed, RAND_CTX_ITEM_BALL, (u32)(*activeScript - _std_item_ball), item_id);
            if (var8004 != NULL) {
                *var8004 = item_id;
            }
        }
    }

    bag = Save_Bag_Get(sav_ptr->saveData);
    *ret_ptr = Bag_HasSpaceForItem(bag, item_id, quantity, HEAP_ID_FIELD1);

    return FALSE;
}

BOOL ScrCmd_HasItem(ScriptContext *ctx) {
    FieldSystem *sav_ptr = ctx->fieldSystem;
    u16 item_id = ScriptGetVar(ctx);
    u16 quantity = ScriptGetVar(ctx);
    u16 *ret_ptr = ScriptGetVarPointer(ctx);

    Bag *bag = Save_Bag_Get(sav_ptr->saveData);
    *ret_ptr = Bag_HasItem(bag, item_id, quantity, HEAP_ID_FIELD2);

    return FALSE;
}

BOOL ScrCmd_GetItemQuantity(ScriptContext *ctx) {
    FieldSystem *sav_ptr = ctx->fieldSystem;
    u16 item_id = ScriptGetVar(ctx);
    u16 *ret_ptr = ScriptGetVarPointer(ctx);

    Bag *bag = Save_Bag_Get(sav_ptr->saveData);
    *ret_ptr = Bag_GetQuantity(bag, item_id, HEAP_ID_FIELD2);

    return FALSE;
}

BOOL ScrCmd_ItemIsTMOrHM(ScriptContext *ctx) {
    u16 item_id = ScriptGetVar(ctx);
    u16 *ret_ptr = ScriptGetVarPointer(ctx);

    *ret_ptr = ItemIsTMOrHM(item_id);

    return FALSE;
}

BOOL ScrCmd_GetItemPocket(ScriptContext *ctx) {
    u16 item_id = ScriptGetVar(ctx);
    u16 *ret_ptr = ScriptGetVarPointer(ctx);

    *ret_ptr = GetItemAttr(item_id, ITEMATTR_FIELD_POCKET, HEAP_ID_FIELD2);

    return FALSE;
}

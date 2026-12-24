// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// For more information, see LICENCE in the main folder

/**
 * Custom Script Commands
 * Place the body of custom script commands in this file.
 * Format:
 *	BUILDIN_FUNC(command_name)
 *	{
 *		<code>;
 *	}
 **/

// NPC-held page. The operands are a product/friend ordinal or grid choices,
// never an amount to debit, an account id, a piece id or an invitation token.
static int32 cz_home_return(script_state* st, int32 code) {
	if (code == cz_map::desk_wait) st->state = RERUNLINE;
	else {
		st->state = RUN;
		script_pushint(st,code);
	}
	return SCRIPT_CMD_SUCCESS;
}
BUILDIN_FUNC(cz_home_page) {
	return cz_home_return(st,cz_map::home_page(*st,script_getnum64(st,2),script_getnum64(st,3)));
}
BUILDIN_FUNC(cz_home_friends) {
	script_pushint(st,cz_map::home_friends(*st));
	return SCRIPT_CMD_SUCCESS;
}
BUILDIN_FUNC(cz_home_do) {
	return cz_home_return(st,cz_map::home_do(*st,script_getnum64(st,2),script_getnum64(st,3),
		script_getnum64(st,4),script_getnum64(st,5)));
}

// One numeric filter and a page action, never an actor/character or an order ID.
BUILDIN_FUNC(cz_market_page) {
	const auto code = cz_map::desk_call(*st, script_getnum64(st,2), script_getnum64(st,3), script_getnum64(st,4));
	if (code == cz_map::desk_wait) st->state = RERUNLINE;
	else {
		st->state = RUN;
		script_pushint(st,code);
	}
	return SCRIPT_CMD_SUCCESS;
}

// The preview is read-only; confirm consumes the server-held quote and takes no price or row.
BUILDIN_FUNC(cz_market_quote) {
	script_pushint(st,cz_map::market_quote(*st,script_getnum64(st,2),script_getnum64(st,3),script_getnum64(st,4),
		script_getnum64(st,5),script_getnum64(st,6),script_getnum64(st,7),script_getnum64(st,8)));
	return SCRIPT_CMD_SUCCESS;
}
BUILDIN_FUNC(cz_market_confirm) {
	const auto code = cz_map::market_confirm(*st);
	if (code == cz_map::desk_wait) st->state = RERUNLINE;
	else {
		st->state = RUN;
		script_pushint(st,code);
	}
	return SCRIPT_CMD_SUCCESS;
}

// The last two arguments echo the displayed terms, never an amount to award.
BUILDIN_FUNC(cz_market_payout) {
	const auto code = cz_map::payout_call(*st, script_getnum64(st,2), script_getnum64(st,3), script_getnum64(st,4));
	if (code == cz_map::desk_wait) st->state = RERUNLINE;
	else {
		st->state = RUN;
		script_pushint(st,code);
	}
	return SCRIPT_CMD_SUCCESS;
}

BUILDIN_FUNC(cz_market_material) {
	const auto id = script_getnum64(st,5);
	const auto code = id > 0 ? cz_map::payout_call(*st,script_getnum64(st,2),script_getnum64(st,3),script_getnum64(st,4),id) : -3;
	if (code == cz_map::desk_wait) st->state = RERUNLINE;
	else {
		st->state = RUN;
		script_pushint(st,code);
	}
	return SCRIPT_CMD_SUCCESS;
}

// Check full-width script arguments before narrowing them to the wire format.
static int32 cz_farm_command(script_state* st, cz_save::FarmAction action, int64 slot, int64 choice = 0) {
	using cz_save::FarmAction;
	const bool all = action == FarmAction::status || action == FarmAction::harvest;
	const bool valid = (all ? slot == 0 : slot >= 1 && slot <= 3) &&
		(action == FarmAction::start ? choice >= 1 && choice <= 9 : choice == 0);
	const int32 code = valid ? cz_map::farm_call(*st, action, static_cast<uint8>(slot), static_cast<uint8>(choice)) : -1;
	if (code == cz_map::farm_wait) {
		st->state = RERUNLINE; // Keep the builtin's arguments on the VM stack.
	} else {
		st->state = RUN;
		script_pushint(st, code);
	}
	return SCRIPT_CMD_SUCCESS;
}

BUILDIN_FUNC(cz_farm_status) {
	return cz_farm_command(st, cz_save::FarmAction::status, script_getnum64(st,2));
}
BUILDIN_FUNC(cz_farm_start) {
	return cz_farm_command(st, cz_save::FarmAction::start, script_getnum64(st,2), script_getnum64(st,3));
}
BUILDIN_FUNC(cz_farm_care) {
	const auto care = script_getnum64(st,3);
	return cz_farm_command(st, care == 1 ? cz_save::FarmAction::water : cz_save::FarmAction::uproot,
		care == 1 || care == 2 ? script_getnum64(st,2) : 0);
}
BUILDIN_FUNC(cz_farm_claim) {
	return cz_farm_command(st, cz_save::FarmAction::claim, script_getnum64(st,2));
}
BUILDIN_FUNC(cz_farm_harvest) {
	return cz_farm_command(st, cz_save::FarmAction::harvest, 0);
}

// cz_wear("<uid>:<equip mask>:<item id>,..."): put on exactly this set and take everything else off.
// Ammunition has no uid and is matched by item id. Nothing changes unless every piece is in the bag
// and may be worn. Returns 1 worn, 0 not possible right now, -(n+1) piece n is not in the bag,
// -(100+n) piece n may not be worn by this character.
BUILDIN_FUNC(cz_wear) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	std::vector<cz_map::SetPiece> pieces;
	if (!cz_map::read_set(script_getstr(st,2),pieces)) { script_pushint(st,0); return SCRIPT_CMD_SUCCESS; }
	std::vector<std::pair<int16,int32>> set;
	for (const auto& piece : pieces) {
		const int32 n = static_cast<int32>(set.size());
		int16 found = -1;
		for (int16 i = 0; i < MAX_INVENTORY && found < 0; ++i) {
			const auto& it = sd->inventory.u.items_inventory[i];
			if (it.nameid == piece.id && it.amount > 0 && it.unique_id == piece.uid) found = i;
		}
		if (found < 0) { script_pushint(st,-(n+1)); return SCRIPT_CMD_SUCCESS; }
		// Ammunition is only wearable once its weapon is in hand: equip it last, unchecked here.
		if (piece.mask != EQP_AMMO && pc_isequip(sd,found) != ITEM_EQUIP_ACK_OK) { script_pushint(st,-(100+n)); return SCRIPT_CMD_SUCCESS; }
		set.emplace_back(found,piece.mask);
	}
	if (sd->checkpoint.frozen() || pc_isdead(sd) || DIFF_TICK(sd->canequip_tick,gettick()) > 0) {
		script_pushint(st,0);
		return SCRIPT_CMD_SUCCESS;
	}
	for (int16 i = 0; i < MAX_INVENTORY; ++i) {
		const int32 worn = sd->inventory.u.items_inventory[i].equip;
		if (worn && std::find(set.begin(),set.end(),std::make_pair(i,worn)) == set.end()) pc_unequipitem(sd,i,2);
	}
	bool all = true;
	std::stable_partition(set.begin(),set.end(),[](const auto& piece) { return piece.second != EQP_AMMO; });
	for (const auto& [i, mask] : set)
		if (!sd->inventory.u.items_inventory[i].equip && !pc_equipitem(sd,i,mask,false)) all = false;
	status_calc_pc(sd,SCO_FORCE);
	script_pushint(st,all ? 1 : 0);
	return SCRIPT_CMD_SUCCESS;
}

// cz_set_find("<the same list as cz_wear>",<take>): where every piece is, in .@cz_at[] (0..15 a warehouse,
// 100 the cart, 101 the bag, 102 worn, -1 nowhere) and .@cz_refine[]. With take = 1 it first brings what it can from
// the cart and the account's warehouses to the bag; .@cz_why[] says why a piece stayed (9 weight, 10 space).
// Waits for the char-server. Returns 1, or 0 when the warehouses cannot be read right now.
BUILDIN_FUNC(cz_set_find) {
	const int32 code = cz_map::fetch_set(*st,script_getstr(st,2),script_getnum(st,3) != 0);
	if (code == cz_map::desk_wait) st->state = RERUNLINE;
	else {
		st->state = RUN;
		script_pushint(st,code);
	}
	return SCRIPT_CMD_SUCCESS;
}

// cz_look(<LOOK_HEAD_TOP|MID|BOTTOM|ROBE>,<view id>): show this look over the worn gear; 0 shows the gear again.
// cz_look(LOOK_WEAPON,0): show weapon and shield again after cz_lk[] changed (src/map/cz_look.inc).
BUILDIN_FUNC(cz_look) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	const int32 view = script_getnum(st,3);
	switch (script_getnum(st,2)) {
		case LOOK_HEAD_TOP: sd->setlook_head_top = view; break;
		case LOOK_HEAD_MID: sd->setlook_head_mid = view; break;
		case LOOK_HEAD_BOTTOM: sd->setlook_head_bottom = view; break;
		case LOOK_ROBE: sd->setlook_robe = view; break;
		case LOOK_WEAPON: clif_changelook(sd,LOOK_WEAPON,0); return SCRIPT_CMD_SUCCESS;
		default: return SCRIPT_CMD_FAILURE;
	}
	pc_set_costume_view(sd);
	return SCRIPT_CMD_SUCCESS;
}

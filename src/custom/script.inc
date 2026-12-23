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

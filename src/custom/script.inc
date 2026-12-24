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

// The market counter (cz_market_desk.txt). A page or a deal answers after the char server
// did; the script line simply runs again then.
static int32 cz_market_result(script_state* st, int32 code) {
	if (code == cz_map::desk_wait) st->state = RERUNLINE;
	else {
		st->state = RUN;
		script_pushint(st,code);
	}
	return SCRIPT_CMD_SUCCESS;
}
// cz_market_page(<mode>, <action>, <side>, <group>, <item id>, "<part of a name>")
BUILDIN_FUNC(cz_market_page) {
	return cz_market_result(st,cz_map::desk_call(*st,script_getnum64(st,2),script_getnum64(st,3),
		script_getnum64(st,4),script_getnum64(st,5),script_getnum64(st,6),script_getstr(st,7)));
}
// cz_market_bag(<group>, <page>, "<part of a name>"): what the visitor can sell (group 5: by name), or with group 0 cannot
BUILDIN_FUNC(cz_market_bag) {
	script_pushint(st,cz_map::market_bag(*st,script_getnum64(st,2),script_getnum64(st,3),script_getstr(st,4)));
	return SCRIPT_CMD_SUCCESS;
}
// cz_market_find("<part of a name>", <page>): what a buy request can ask for
BUILDIN_FUNC(cz_market_find) {
	script_pushint(st,cz_map::market_find(*st,script_getstr(st,2),script_getnum64(st,3)));
	return SCRIPT_CMD_SUCCESS;
}
// cz_market_quote(<kind>, <row>, <bag slot or item id>, <amount>, <price>, <step>, <hours>)
// The preview is read-only; confirm consumes the server-held quote and takes no price or row.
BUILDIN_FUNC(cz_market_quote) {
	script_pushint(st,cz_map::market_quote(*st,script_getnum64(st,2),script_getnum64(st,3),script_getnum64(st,4),
		script_getnum64(st,5),script_getnum64(st,6),script_getnum64(st,7),script_getnum64(st,8)));
	return SCRIPT_CMD_SUCCESS;
}
BUILDIN_FUNC(cz_market_confirm) {
	return cz_market_result(st,cz_map::market_confirm(*st));
}
// cz_market_claim(<row>, <amount>)
BUILDIN_FUNC(cz_market_claim) {
	return cz_market_result(st,cz_map::market_claim(*st,script_getnum64(st,2),script_getnum64(st,3)));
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

// cz_instance_mode(<instance>{,1}): 0 no friends mode for you, 1 you may switch it on, 2 it is on, 3 ask again after the map has loaded, 4 the leader may.
// With 1 as the second argument: switch it on, returns whether that worked.
BUILDIN_FUNC(cz_instance_mode) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	const int32 id = script_getnum(st,2);
	script_pushint(st,script_hasdata(st,3) ? cz_instance::enable(*sd,id) : static_cast<int32>(cz_instance::offer(*sd,id)));
	return SCRIPT_CMD_SUCCESS;
}

// cz_instance_status(): the dungeon run the player stands in. 0 none, 1 original, 2 friends mode with
// .@cz_members (0 = no monster on this map yet), .@cz_hp and .@cz_normal in percent.
BUILDIN_FUNC(cz_instance_status) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	const auto now = cz_instance::report(*sd);
	const auto rate = cz_instance::rates(now.members);
	setd_sub_num(st,nullptr,".@cz_members",0,now.members,nullptr);
	setd_sub_num(st,nullptr,".@cz_hp",0,rate.hp,nullptr);
	setd_sub_num(st,nullptr,".@cz_normal",0,rate.damage,nullptr);
	script_pushint(st,static_cast<int32>(now.mode));
	return SCRIPT_CMD_SUCCESS;
}

// cz_instance_people(): for a script inside a dungeon, how many players are in this run. Always 0 without friends mode.
BUILDIN_FUNC(cz_instance_people) {
	const auto* nd = map_id2nd(st->oid);
	script_pushint(st,nd ? cz_instance::people(nd->instance_id) : 0);
	return SCRIPT_CMD_SUCCESS;
}

// Mercenaries of the city guide, see src/map/cz_mercenary.hpp for the numbers.
// cz_merc_hire(<role>,<grade>,<minutes>,<zeny>): the price is taken when the contract arrives.
BUILDIN_FUNC(cz_merc_hire) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	script_pushint(st,cz_merc::hire(*sd,script_getnum(st,2),script_getnum(st,3),script_getnum(st,4),script_getnum(st,5)));
	return SCRIPT_CMD_SUCCESS;
}
// cz_merc_extend(<minutes>,<zeny>)
BUILDIN_FUNC(cz_merc_extend) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	script_pushint(st,cz_merc::extend(*sd,script_getnum(st,2),script_getnum(st,3)));
	return SCRIPT_CMD_SUCCESS;
}
// cz_merc_order(<1 assist, 2 guard, 3 stay>)
BUILDIN_FUNC(cz_merc_order) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	script_pushint(st,cz_merc::set_tactic(*sd,script_getnum(st,2)));
	return SCRIPT_CMD_SUCCESS;
}
// cz_merc_info(<0 role, 1 grade, 2 tactic, 3 why it is away, 4 seconds until it is back, 5 HP%, 6 SP%>)
BUILDIN_FUNC(cz_merc_info) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	script_pushint(st,cz_merc::info(*sd,script_getnum(st,2)));
	return SCRIPT_CMD_SUCCESS;
}

// cz_pet_eggs(): lists the pets that can be sent on an expedition in @cz_egg_id[] (pet id) and @cz_egg_at[]
// (0 at the player's side, 1 bag, 2 warehouse, 2+n numbered warehouse n). Returns how many.
BUILDIN_FUNC(cz_pet_eggs) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	int32 n = 0;
	for (const auto& [id, place] : cz_map::pet_list(*sd)) {
		pc_setreg(sd,reference_uid(add_str("@cz_egg_id"),n),id);
		pc_setreg(sd,reference_uid(add_str("@cz_egg_at"),n),place);
		++n;
	}
	script_pushint(st,n);
	return SCRIPT_CMD_SUCCESS;
}
// cz_pet_take(<pet id>): moves this pet into cz_petexp_egg[]. Returns 1 done, 0 not possible now, 2 its
// numbered warehouse is being read: cz_petexp_egg[1] holds the pet id within seconds, or stays 0.
BUILDIN_FUNC(cz_pet_take) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	script_pushint(st,cz_map::pet_take(*sd,script_getnum64(st,2)));
	return SCRIPT_CMD_SUCCESS;
}
// cz_pet_back(): gives the pet in cz_petexp_egg[] back. Returns 1 egg in the bag, 2 also at the player's side again,
// 0 no room, -1 not possible now.
BUILDIN_FUNC(cz_pet_back) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	script_pushint(st,cz_map::pet_back(*sd));
	return SCRIPT_CMD_SUCCESS;
}

// cz_guild_tidy(): merge equal piles of the guild storage and put it in order. Returns the slots freed,
// -1 somebody has it open, -2 it is being loaded: ask again in a moment.
BUILDIN_FUNC(cz_guild_tidy) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	script_pushint(st,cz_guild::tidy_store(*sd));
	return SCRIPT_CMD_SUCCESS;
}
// cz_guild_store(<level>): the player's guild gets the guild storage skill up to this level, free of skill points.
BUILDIN_FUNC(cz_guild_store) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	if (sd->guild) cz_guild::grant_store(sd->status.guild_id,cap_value(script_getnum(st,2),1,5));
	return SCRIPT_CMD_SUCCESS;
}
// cz_achievement(<id>): the name of an achievement, empty when there is none.
BUILDIN_FUNC(cz_achievement) {
	const auto entry = achievement_db.find(script_getnum(st,2));
	script_pushstrcopy(st,entry ? entry->name.c_str() : "");
	return SCRIPT_CMD_SUCCESS;
}
// cz_save(): save the character now. For payments whose other half is already in the database.
BUILDIN_FUNC(cz_save) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	chrif_save(sd,CSAVE_INVENTORY|CSAVE_CART);
	return SCRIPT_CMD_SUCCESS;
}

// cz_track(<stage>) for the race track: 1 holds the rider on the grid, 2 lets go, 0 ends it. Everybody
// moves at the same pace and may not fight, cast or use items; who has no mount is lent one.
BUILDIN_FUNC(cz_track) {
	map_session_data* sd;
	if (!script_rid2sd(sd)) return SCRIPT_CMD_FAILURE;
	cz_ride::track(*sd, script_getnum(st,2));
	return SCRIPT_CMD_SUCCESS;
}

// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included by pc.cpp just before map_session_data::update_look.
// Fixed weapon and shield looks (npc/custom/cz/cz_sets.txt) are item ids in the character variable cz_lk:
// [4] shield, [10 + weapon type] right hand, [40 + weapon type] left hand. A look stands in for the
// held piece only while both are of the same weapon type, so the attack motion always matches.
static const item_data& cz_fixed_look(const map_session_data& sd, const item_data& held, bool left) {
	if (!sd.vars_ok) return held;
	const bool weapon = held.type == IT_WEAPON;
	const int32 at = weapon ? (left ? 40 : 10) + held.subtype : 4;
	const auto look = item_db.find(static_cast<t_itemid>(pc_readglobalreg(&sd, reference_uid(add_str("cz_lk"), at))));
	if (!look || look->type != held.type || (weapon ? look->subtype != held.subtype : !(look->equip & EQP_HAND_L))) return held;
	return *look; // owned by item_db
}

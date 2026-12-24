// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included in pc.cpp. The track state lives in the session only: changing map or leaving
// the game always ends it, so no speed, block or lent mount is carried away.
namespace cz_ride {
constexpr int32 held = PCBLOCK_ATTACK | PCBLOCK_SKILL | PCBLOCK_USEITEM;

// Halters and tamed animals stay outside battlefields and instances.
bool allowed(const map_data& field) {
	return field.instance_id <= 0 && !field.getMapFlag(MF_BATTLEGROUND) && !mapdata_flag_gvg(&field);
}

void track(map_session_data& sd, int32 stage) {
	auto& state = sd.race_track;
	if (stage <= 0) {
		if (!state.speed) return;
		state.speed = 0;
		sd.state.block_action &= ~(held | PCBLOCK_MOVE);
		if (state.lent) status_change_end(&sd, SC_ALL_RIDING);
		state.lent = false;
		status_calc_bl(&sd, { SCB_SPEED });
		return;
	}
	if (!state.speed) {
		state.speed = pace;
		// Refused by itself for anyone on a class mount, who keeps that one
		state.lent = !sd.sc.getSCE(SC_ALL_RIDING) && sc_start(nullptr, &sd, SC_ALL_RIDING, 10000, 1, INFINITE_TICK);
	}
	sd.state.block_action |= held | PCBLOCK_MOVE;
	if (stage == 1) {
		unit_stop_walking(&sd, USW_FIXPOS);
		if (pc_issit(&sd)) {
			pc_setstand(&sd, true);
			clif_standing(sd);
		}
	} else
		sd.state.block_action &= ~PCBLOCK_MOVE;
	status_calc_bl(&sd, { SCB_SPEED });
}

void entering(map_session_data& sd, const map_data* field) {
	track(sd, 0);
	if (field && !allowed(*field)) status_change_end(&sd, SC_ALL_RIDING);
}
}

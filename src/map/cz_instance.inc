// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// For more information, see LICENCE in the main folder

// Friends mode. Included by instance.cpp.
namespace cz_instance {

constexpr t_tick grace_ms = 60000; // a lost connection keeps its place, a late arrival still counts
constexpr t_tick quiet_ms = 30000; // no fight for this long: count anew

// Stories, a home, the guild hall and score games: no question on opening. Reasons in tools/cz-qol/instance_guide.json
constexpr int32 excluded[] = { 13, 15, 22, 23, 31, 79, 900, 901 };

struct Run {
	struct Count {
		unsigned members;
		t_tick since, sized, busy; // taken, last monster sized, last blow
	};
	std::unordered_map<int16, Count> maps; // the head count in force on each map
	std::unordered_map<uint32, t_tick> lost; // char id -> until when it still counts
};

static std::shared_ptr<s_instance_data> find(int32 instance_id) {
	auto data = instance_id > 0 ? util::umap_find(instances, instance_id) : nullptr;
	if (!data || data->mode != IM_PARTY || data->state != INSTANCE_BUSY || data->nonpc)
		return nullptr;
	return std::find(std::begin(excluded), std::end(excluded), data->id) == std::end(excluded) ? data : nullptr;
}

static int32 live_id(int16 m) {
	const auto* mapdata = map_getmapdata(m);
	return mapdata ? mapdata->instance_id : 0;
}

static bool has_client(const map_session_data& sd) {
	return sd.state.active && !sd.state.autotrade && session_isActive(sd.fd) && session[sd.fd]->session_data == &sd;
}

// Party members inside, also while they change maps.
static unsigned count_members(s_instance_data& data, int32 instance_id) {
	const auto* party = party_search(data.owner_id);
	if (!party || party->instance_id != instance_id)
		return 0;
	auto& lost = data.friends->lost;
	const t_tick now = gettick();
	unsigned count = 0;
	for (int32 i = 0; i < MAX_PARTY; ++i) {
		const uint32 char_id = party->party.member[i].char_id;
		if (!char_id)
			continue;
		if (const auto* sd = party->data[i].sd) {
			const bool inside = live_id(sd->m) == instance_id && !sd->state.autotrade;
			if (has_client(*sd)) {
				lost.erase(char_id);
				count += inside;
				continue;
			}
			if (auto& until = lost[char_id]; inside && DIFF_TICK(until, now) <= 0)
				until = now + grace_ms;
		}
		const auto it = lost.find(char_id);
		count += it != lost.end() && DIFF_TICK(it->second, now) > 0;
	}
	return count;
}

static int32 sized_sub(block_list* bl, va_list) {
	const auto& md = *static_cast<mob_data*>(bl);
	return md.cz_rate.hp && md.status.hp;
}

// The head count for one more monster on this map. It is taken when a fight begins and kept until that
// wave is dead or the map was quiet for a while, so people coming and going never change a running fight.
static unsigned take_count(s_instance_data& data, int32 instance_id, int16 m) {
	const unsigned inside = count_members(data, instance_id);
	auto& maps = data.friends->maps;
	const t_tick now = gettick();
	auto& count = maps[m]; // zero: no fight here yet
	// A script spawns a whole wave within a moment: look for survivors only once for it.
	if (!count.members || DIFF_TICK(now, count.busy) > quiet_ms ||
		(DIFF_TICK(now, count.sized) > 1000 && !map_foreachinmap(sized_sub, m, BL_MOB)))
		count = {inside, now}; // still zero if nobody has come in
	else if (DIFF_TICK(now, count.since) < grace_ms)
		count.members = std::max(count.members, inside);
	count.sized = count.busy = now;
	return count.members;
}

static void apply(mob_data& md) {
	if (md.cz_rate.hp == 100)
		return;
	// Never write through status_get_base_status: its default is shared mob DB data.
	if (!md.base_status) {
		md.base_status = static_cast<status_data*>(aCalloc(1, sizeof(status_data)));
		*md.base_status = md.db->status;
	}
	md.status.max_hp = static_cast<uint32>(scale(md.status.max_hp, md.cz_rate.hp));
	md.status.hp = static_cast<uint32>(scale(md.status.hp, md.cz_rate.hp));
	md.base_status->max_hp = md.status.max_hp;
	md.base_status->hp = md.status.hp;
}

static void size_monster(mob_data& md) {
	const int32 instance_id = live_id(md.m);
	const auto data = find(instance_id);
	if (!data || !data->friends || !md.db || !md.status.hp || md.special_state.ai != AI_NONE || md.special_state.clone ||
		md.guardian_data || md.bg_id)
		return;
	if (const unsigned members = take_count(*data, instance_id, md.m)) {
		md.cz_rate = rates(members);
		apply(md);
	}
}

void on_spawn(mob_data& md) {
	md.cz_rate = {};
	size_monster(md);
}

void on_recalc(mob_data& md) {
	if (md.cz_rate.hp)
		apply(md);
}

void on_contact(mob_data& md) {
	const int32 instance_id = live_id(md.m);
	if (instance_id <= 0)
		return;
	if (!md.cz_rate.hp)
		return size_monster(md);
	const auto data = util::umap_find(instances, instance_id);
	if (!data || !data->friends)
		return;
	const auto it = data->friends->maps.find(md.m);
	if (it != data->friends->maps.end())
		it->second.busy = gettick();
}

std::int64_t normal_damage(mob_data& md, std::int64_t damage) {
	on_contact(md);
	return md.cz_rate.hp ? scale(damage, md.cz_rate.damage) : damage;
}

// The NPC stands in the same dungeon run as the monster.
static bool own_script(int32 npc_id, const mob_data& md) {
	const auto* nd = map_id2nd(npc_id);
	return nd && nd->instance_id > 0 && nd->instance_id == live_id(md.m);
}

std::int64_t hp_to_script(int32 npc_id, const mob_data& md, std::int64_t hp) {
	return own_script(npc_id, md) ? unscale(hp, md.cz_rate.hp) : hp;
}

std::int64_t hp_from_script(int32 npc_id, const mob_data& md, std::int64_t hp) {
	return md.cz_rate.hp && own_script(npc_id, md) ? scale(hp, md.cz_rate.hp) : hp;
}

const char* monster_name(int16 m, const char* name) {
	if (live_id(m) <= 0 || battle_config.override_mob_names != 2)
		return name;
	bool letters = false;
	for (const char* c = name; *c && *c != '#'; ++c) { // the client hides the rest
		if (*c & 0x80)
			return name;
		letters |= ISALPHA(*c) != 0;
	}
	return letters ? "--ja--" : name;
}

Offer offer(const map_session_data& sd, int32 instance_id) {
	const auto data = find(instance_id);
	if (!data || data->owner_id != sd.status.party_id)
		return Offer::No;
	if (data->friends)
		return Offer::Active;
	if (battle_get_value("feature.cz_instance_friends") != 1)
		return Offer::No;
	if (!party_isleader(&sd) && data->opener != static_cast<int32>(sd.status.char_id))
		return Offer::AskLeader;
	return sd.prev && !sd.state.warping && has_client(sd) ? Offer::Yes : Offer::Loading;
}

bool enable(const map_session_data& sd, int32 instance_id) {
	if (offer(sd, instance_id) != Offer::Yes)
		return false;
	find(instance_id)->friends = std::make_shared<Run>();
	return true;
}

void ask(int32 char_owner, int32 instance_id) {
	auto* sd = map_id2sd(char_owner);
	const auto data = find(instance_id);
	if (!sd || !data)
		return;
	data->opener = sd->status.char_id;
	if (offer(*sd, instance_id) != Offer::No)
		pc_addeventtimer(sd, 100, "cz_instance_check::OnOpened"); // waits for the current dialogue
}

Report report(const map_session_data& sd) {
	const int32 instance_id = live_id(sd.m);
	const auto data = find(instance_id);
	if (!data || data->owner_id != sd.status.party_id)
		return {};
	if (!data->friends)
		return {Mode::Original};
	const auto it = data->friends->maps.find(sd.m);
	return {Mode::Friends, it == data->friends->maps.end() ? 0 : it->second.members};
}

unsigned people(int32 instance_id) {
	const auto data = find(instance_id);
	return data && data->friends ? count_members(*data, instance_id) : 0;
}

} // namespace cz_instance

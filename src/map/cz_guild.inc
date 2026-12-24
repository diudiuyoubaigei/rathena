// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included at the end of guild.cpp.
namespace cz_guild {

void leave_hall(map_session_data& sd) {
	const auto* map = map_getmapdata(sd.m);
	if (!map || !map->instance_id) return;
	const auto data = util::umap_find(instances,map->instance_id);
	if (data && data->id == hall_instance) pc_setpos(&sd,mapindex_name2id("prontera"),174,183,CLR_OUTSIGHT);
}

// The monster whose death ends each instance. Stories and daily errands without a last boss have none.
struct Final { int32 instance, mob; };
static constexpr Final finals[] = {
	{1,1956}, {2,1929}, {3,1087}, {4,2022}, {5,2131}, {6,2187}, {6,2188}, {6,2189}, {6,2190}, {7,2194}, {8,2317},
	{9,2319}, {10,2322}, {11,1646}, {11,1647}, {11,1648}, {11,1649}, {11,1650}, {11,1651}, {11,2235}, {11,2236},
	{11,2237}, {11,2238}, {11,2239}, {11,2240}, {11,2241}, {12,2476}, {14,2542}, {16,2996}, {17,2529}, {17,2532},
	{18,2961}, {19,2942}, {20,3181}, {21,3190}, {24,3073}, {25,3029}, {26,3000}, {27,3097}, {29,3254}, {30,3124},
	{33,3473}, {34,3628}, {35,3628}, {36,3621}, {37,3621}, {38,3430}, {39,20353}, {44,3526}, {46,3658}, {46,3659},
	{47,3810}, {54,20642}, {55,20659}, {56,20667}, {57,20668}, {59,20620}, {60,20621}, {71,21315}, {72,21317},
	{73,21361},
};
static bool is_final(int32 instance, const mob_data& md) {
	if (instance == 28) { // Central Laboratory: any of 20 monsters, called by the third machine
		const auto* npc = npc_name2id(std::string(md.npc_event,strcspn(md.npc_event,":")).c_str());
		const auto* source = npc ? map_id2nd(npc->src_id) : nullptr;
		return source && !strcmp(source->exname,"#npc_con10");
	}
	return std::any_of(std::begin(finals),std::end(finals),[&](const Final& f) { return f.instance == instance && f.mob == md.mob_id; });
}

void on_kill(const mob_data& md, map_session_data* mvp) {
	if (mvp && mvp->guild && md.get_bosstype() == BOSSTYPE_MVP) {
		pc_setreg(mvp,add_str("@cz_gh_kill"),md.mob_id);
		npc_event_do_id("cz_gh_data::OnBoss",mvp->id);
	}
	const auto* map = map_getmapdata(md.m);
	if (!map || !map->instance_id) return;
	const auto data = util::umap_find(instances,map->instance_id);
	if (!data || !is_final(data->id,md)) return;
	// Once for each guild that has somebody in there
	std::vector<std::pair<int32,int32>> guilds;
	auto* iter = mapit_getallusers();
	for (auto* sd = (TBL_PC*)mapit_first(iter); mapit_exists(iter); sd = (TBL_PC*)mapit_next(iter)) {
		if (sd->m == md.m && sd->guild && std::none_of(guilds.begin(),guilds.end(),[&](const auto& g) { return g.first == sd->status.guild_id; }))
			guilds.emplace_back(sd->status.guild_id,sd->id);
	}
	mapit_free(iter);
	for (const auto& [id, account] : guilds) {
		auto* sd = map_id2sd(account);
		if (!sd) continue;
		pc_setreg(sd,add_str("@cz_gh_clear"),data->id);
		pc_setreg(sd,add_str("@cz_gh_room"),map->instance_id);
		npc_event_do_id("cz_gh_data::OnClear",account);
	}
}

static int32 kind(t_itemid id) {
	switch (itemdb_type(id)) {
		case IT_HEALING: return 0;
		case IT_USABLE: case IT_DELAYCONSUME: case IT_CASH: return 1;
		case IT_WEAPON: return 2;
		case IT_ARMOR: return 3;
		case IT_SHADOWGEAR: return 4;
		case IT_AMMO: return 5;
		case IT_CARD: return 6;
		case IT_ETC: return 7;
		default: return 8;
	}
}
void sort_store(s_storage& store) {
	auto* rows = store.u.items_guild;
	std::stable_sort(rows,rows+MAX_GUILD_STORAGE,[](const item& a, const item& b) {
		if (!a.nameid || !b.nameid) return a.nameid && !b.nameid;
		const int32 x = kind(a.nameid), y = kind(b.nameid);
		if (x != y) return x < y;
		if (a.nameid != b.nameid) return a.nameid < b.nameid;
		return a.refine != b.refine ? a.refine > b.refine : a.amount > b.amount;
	});
}

// Only rows that are the same in every field, and only for plain stackable items.
static bool mergeable(const item& a, const item& b) {
	return a.nameid && a.nameid == b.nameid && !a.unique_id && !b.unique_id && !a.expire_time && !b.expire_time &&
		!a.equip && !b.equip && !a.equipSwitch && !b.equipSwitch && a.identify == b.identify && a.refine == b.refine &&
		a.attribute == b.attribute && a.bound == b.bound && a.enchantgrade == b.enchantgrade &&
		!std::memcmp(a.card,b.card,sizeof(a.card)) && !std::memcmp(a.option,b.option,sizeof(a.option));
}
static std::map<t_itemid,int64> totals(const s_storage& store) {
	std::map<t_itemid,int64> sum;
	for (const auto& it : store.u.items_guild) if (it.nameid) sum[it.nameid] += it.amount;
	return sum;
}
int32 tidy_store(map_session_data& sd) {
	auto* store = guild2storage2(sd.status.guild_id);
	if (!sd.guild) return tidy_busy;
	const int32 level = guild_checkskill(sd.guild->guild,GD_GUILD_STORAGE);
	if (!store || (store->max_amount != 100+level*100 && !store->status && !store->dirty)) {
		return intif_request_guild_storage(0,sd.status.guild_id) ? tidy_loading : tidy_busy; // 0: load without opening it
	}
	if (store->status || store->lock) return tidy_busy;
	s_storage next = *store;
	auto* rows = next.u.items_guild;
	int32 freed = 0;
	for (int32 i = 0; i < MAX_GUILD_STORAGE; ++i) {
		const auto data = rows[i].nameid ? item_db.find(rows[i].nameid) : nullptr;
		if (!data || !itemdb_isstackable2(data.get()) || data->flag.guid) continue;
		const int32 most = data->stack.guild_storage ? std::min<int32>(MAX_AMOUNT,data->stack.amount) : MAX_AMOUNT;
		for (int32 j = i+1; j < MAX_GUILD_STORAGE && rows[i].amount < most; ++j) {
			if (!mergeable(rows[i],rows[j])) continue;
			const int32 n = std::min<int32>(rows[j].amount,most-rows[i].amount);
			rows[i].amount += n;
			rows[j].amount -= n;
			if (rows[j].amount) continue;
			rows[j] = {};
			++freed;
		}
	}
	sort_store(next);
	next.amount = static_cast<int32>(std::count_if(rows,rows+MAX_GUILD_STORAGE,[](const item& it) { return it.nameid != 0; }));
	if (next.amount != store->amount-freed || totals(next) != totals(*store)) {
		ShowError("cz_guild: tidying the storage of guild %d would change its contents, nothing done.\n",sd.status.guild_id);
		return tidy_busy;
	}
	next.dirty = store->dirty || freed;
	*store = next;
	if (store->dirty) storage_guild_storagesave(sd.status.account_id,sd.status.guild_id,0);
	return freed;
}

void check_store(map_session_data* sd) {
	if (sd && sd->state.storage_flag == 2 && !guild_has_permission(*sd,GUILD_PERM_STORAGE)) storage_guild_storageclose(sd);
}

static TIMER_FUNC(save_store) {
	storage_guild_storagesave(0,id,0); // Does nothing when it has been saved since
	return 0;
}
void store_failed(int32 guild_id) {
	auto* store = guild2storage2(guild_id);
	if (!store) return;
	store->dirty = true;
	add_timer(gettick()+10000,save_store,guild_id,0);
}

void grant_store(int32 guild_id, int32 level) {
	intif_guild_skillup(guild_id,GD_GUILD_STORAGE,0,level); // account 0: a present, see the char-server
}

} // namespace cz_guild

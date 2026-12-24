// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Guild hall: npc/custom/cz/cz_guild_hall.txt. The tables are in sql-files/cz_updates/30_guild_hall.sql.
#pragma once

#include <common/cbasetypes.hpp>

class map_session_data;
struct mob_data;
struct s_storage;

namespace cz_guild {
constexpr int32 hall_instance = 901; // db/re/instance_db.yml

// No longer a member: out of the hall at once.
void leave_hall(map_session_data& sd);
// Record wall: an MVP killed by a guild member, or the last boss of an instance.
void on_kill(const mob_data& md, map_session_data* mvp);

// Every warehouse row by kind, then item. Merges and changes nothing.
void sort_store(s_storage& store);
enum Tidy : int32 { tidy_loading = -2, tidy_busy = -1 }; // otherwise the number of slots freed
int32 tidy_store(map_session_data& sd);
// The right to use the guild storage may be gone: close it if it is open.
void check_store(map_session_data* sd);
// The char-server could not write the guild storage: try again soon.
void store_failed(int32 guild_id);
// Raise the guild storage skill to at least this level without spending a skill point.
void grant_store(int32 guild_id, int32 level);
} // namespace cz_guild

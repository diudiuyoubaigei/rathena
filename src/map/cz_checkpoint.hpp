// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <memory>
#include <common/cz_checkpoint.hpp>
#include <common/cz_market_desk.hpp>
#include <common/cz_home_desk.hpp>
#include <common/timer.hpp>
#include "cz_life_farm.hpp"

class map_session_data;
namespace cz_map {
struct Pending {
	cz_save::Manifest manifest{};
	cz_save::Bytes bytes;
	uint32 crc{};
	std::array<size_t,cz_save::caches> offset{};
	size_t registry_offset{};
	uint64 registry_stamp{};
	t_tick sent{};
	uint8 attempts{};
	bool checking{};
};
struct Read {
	cz_save::Load request{};
	t_tick sent{};
	uint8 attempts{};
};
// Bounded, per authenticated session. Neither raw identifiers nor cursors reach the browser.
struct Finding {
	cz_save::IndexCursor cursor{};
	std::vector<t_itemid> ids;
	std::vector<cz_save::IndexRow> rows;
	uint32 page{};
	int8 bound{-1};
};
struct Web {
	cz_save::WebRequest current{};
	cz_save::Bytes request, response;
	cz_save::Key searching{}, opening{};
	Finding found;
	uint32 nonce{}; // High water, including requests refused while another intent was pending.
	int16 map{-1};
	t_tick sent{};
	bool pending{};
};
// One wardrobe dialogue looking for the pieces of a saved set (cz_fetch.inc).
struct SetPiece { uint64 uid{}; int32 mask{}; t_itemid id{}; };
constexpr int16 at_nowhere = -1, at_cart = 100, at_bag = 101, at_worn = 102; // 0..15 is a warehouse
struct Fetch {
	struct Piece {
		uint64 uid{};
		t_itemid id{};
		int16 at{at_nowhere};
		uint8 refine{};
		cz_save::Reason why{};
		bool ammo{}, tried{};
	};
	std::vector<Piece> pieces;
	uint32 script_id{};
	int32 pos{}, result{1};
	t_tick started{};
	size_t taking{};
	cz_save::Action asked{}; // zero before the first request
	cz_save::Reason reply{};
	bool take{}, asking{}, done{};
};
struct Moving {
	cz_save::Movement action{};
	std::vector<cz_save::MoveLine> lines;
	std::unique_ptr<s_storage> before;
	std::array<std::unique_ptr<s_storage>,cz_save::caches> received;
	uint8 refresh{};
	bool sent{}, cancelled{};
};
// One page per visitor. No pending market query freezes or owns
// a carried asset. Only a prior owner's cancellation may need a receipt lookup.
struct Desk {
	cz_desk::Request sent{};
	cz_desk::Reply page{};
	std::vector<t_itemid> names; // items the last search asked for
	std::vector<uint64> trail; // cursors of the pages before this one
	cz_save::MarketPayout quote{};
	uint8 quote_row{};
	int16 quote_slot{-1};
	uint64 ticket{}, unclear_order{}, unclear_version{};
	uint32 script_id{};
	int32 oid{}, pos{};
	t_tick started{};
	bool waiting{}, ready{};
};
// A friend number is scoped to this NPC script and its original character list.
// No script variable stores either character id or the ACL generation.
struct HomePage {
	cz_house::Request sent{};
	cz_house::Reply page{};
	std::vector<s_friend> friends;
	uint64 ticket{};
	uint32 script_id{};
	int32 oid{}, pos{}, shown_wallet{}, option{};
	t_tick started{}, read_started{}; // Original page and most recent read, respectively.
	bool waiting{}, ready{};
};
int32 home_friends(script_state& st);
int32 home_page(script_state& st, int64 mode, int64 option);
int32 home_do(script_state& st, int64 action, int64 a, int64 b, int64 c);
// Pre-save and payout share the normal checkpoint transport, never the page timer.
struct Payout {
	cz_save::MarketPayout intent{};
	cz_save::HomeEdit home{}; // exclusive with market intent; never touches pack or cart
	bool housing() const { return home.protocol != 0; }
	std::unique_ptr<s_storage> before;
	cz_save::Key key{};
	uint64 ticket{};
	int32 pos{}, wallet{}, bank{}, result{};
	int16 map{}, x{}, y{};
	int16 slot{-1}; // bag slot the goods leave from or arrive in
	uint8 row{};
	bool sent{}, cancelled{}, timed_out{}, loading{};
};
constexpr int32 desk_wait = INT32_MIN;
int32 market_bag(script_state& st, int64 group, int64 page, const char* text);
int32 market_find(script_state& st, const char* text, int64 page);
int32 desk_call(script_state& st, int64 mode, int64 action, int64 side, int64 group, int64 item_id, const char* name);
int32 market_quote(script_state& st, int64 kind, int64 row, int64 source, int64 quantity, int64 price, int64 step, int64 hours);
int32 market_confirm(script_state& st);
int32 market_claim(script_state& st, int64 row, int64 amount);
// Pet expeditions: where a pet can be, and its way into the captain's care and back.
enum PetPlace : uint8 { pet_walking, pet_bag, pet_warehouse }; // pet_warehouse + n: numbered warehouse n
constexpr int32 pet_fetch_ms = 5000;
std::vector<std::pair<int32,uint8>> pet_list(map_session_data& sd);
int32 pet_take(map_session_data& sd, int64 pet_id);
int32 pet_back(map_session_data& sd);
bool pet_fetched(map_session_data& sd);
struct State {
	cz_save::Session session{};
	int32 hello_timer{INVALID_TIMER};
	bool awaiting_hello{}, web_ready{}, quick_storage{};
	t_tick combat_tick{};
	std::unique_ptr<Web> web;
	std::unique_ptr<Desk> desk;
	std::unique_ptr<HomePage> home;
	std::unique_ptr<Payout> payout;
	std::unique_ptr<Moving> moving;
	std::unique_ptr<Fetch> fetch;
	std::unique_ptr<FarmPending> farm;
	std::array<uint64, cz_save::caches> version{};
	std::array<Read, cz_save::caches> reads{};
	uint64 next{}, registry_stamp{};
	uint8 loaded{}, wanted{}, mode{}, queued_flags{};
	bool queued{}, held{}, reconciling{}, changing{}, sent_handoff{}, selecting{}, ready_select{};
	bool initial_applied{}, applying{}, redirected{}, cart_reload{};
	uint64 final_operation{};
	t_tick redirect_tick{};
	uint32 ip{}, select_ip{};
	uint16 port{};
	int32 pet_fetch{}; // pet to take out of the numbered warehouse being read
	t_tick pet_fetch_tick{};
	int32 deposit{}; // positive = to bank, negative = to wallet; zero = no outstanding movement
	std::unique_ptr<Pending> pending;
	std::unique_ptr<mmo_charstatus> departing;
	bool blocked() const { return held || reconciling; }
	bool busy() const { return blocked() || deposit || moving || farm || payout || selecting || changing; }
	bool frozen() const { return blocked() || deposit || moving || farm || payout || departing != nullptr; }
	bool initialised() const { return (loaded & 7) == 7; }
};
bool save(map_session_data& sd, int32 flags);
bool bank(map_session_data& sd, int32 amount);
void warehouse(int32 fd, map_session_data* sd);
void cancel_view(map_session_data& sd);
bool read_set(const char* text, std::vector<SetPiece>& set);
int32 fetch_set(script_state& st, const char* text, bool take);
bool storage_access(map_session_data& sd);
void recover(map_session_data& sd, bool reconnect);
void recover_online(bool reconnect);
void disconnect_online();
void redirect(map_session_data& sd);
} // namespace cz_map

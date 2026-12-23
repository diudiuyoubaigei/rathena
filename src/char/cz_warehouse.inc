// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included inside cz_char. Only the coordinator owns the pinned connection and COMMIT.
inline Result index_page(int32 fd, const IndexRequest& h, const uint8* ids, cz_directory::Page& page) {
	const auto& k = h.key;
	if (!k.aid || !k.cid || !k.operation || h.count > candidate_limit || h.bound < -1 || h.bound >= BOUND_MAX) return Result::invalid;
	cz_directory::Query query;
	query.bound = h.bound;
	query.candidates.resize(h.count);
	if (h.count) std::memcpy(query.candidates.data(),ids,h.count * sizeof(t_itemid));
	std::memcpy(query.after.versions.data(),h.after.versions,sizeof(h.after.versions));
	query.after.filter = h.after.filter;
	query.after.row_id = h.after.row;
	query.after.storage_id = h.after.storage;
	if (h.after.row) query.after.account_id = k.aid;
	Transaction tx;
	Fence fence;
	int32 wallet;
	if (!tx.active || !lock_account(k.aid,fence)) return Result::retry;
	if (!belongs(fd,k,fence) || k.operation <= fence.last) return Result::stale;
	if (!lock_character(k.aid,k.cid,wallet)) return Result::retry;
	const auto result = cz_directory::search(sql_handle,k.aid,query,page);
	if (result != Result::committed) return result;
	if (page.rows.size() > page_rows || (page.more && page.rows.size() != page_rows)) return Result::invalid;
	return tx.commit() ? Result::committed : Result::retry;
}
inline bool receive_index(int32 fd, uint16 len) {
	if (len < 4 + sizeof(IndexRequest)) return false;
	IndexRequest req{};
	std::memcpy(&req,RFIFOP(fd,4),sizeof(req));
	if (req.count > candidate_limit || len != 4 + sizeof(req) + req.count * sizeof(t_itemid)) return false;
	IndexReply res{};
	res.key = req.key;
	cz_directory::Page page;
	try { res.result = index_page(fd,req,static_cast<const uint8*>(RFIFOP(fd,4+sizeof(req))),page); }
	catch (...) { res.result = Result::retry; }
	if (res.result == Result::committed) {
		res.total = page.total;
		res.count = static_cast<uint8>(page.rows.size());
		res.more = page.more;
		std::memcpy(res.next.versions,page.next.versions.data(),sizeof(res.next.versions));
		res.next.filter = page.next.filter;
		res.next.row = page.next.row_id;
		res.next.storage = page.next.storage_id;
	}
	const uint16 n = static_cast<uint16>(4 + sizeof(res) + res.count * sizeof(IndexRow));
	WFIFOHEAD(fd,n);
	WFIFOW(fd,0) = index_result;
	WFIFOW(fd,2) = n;
	std::memcpy(WFIFOP(fd,4),&res,sizeof(res));
	for (uint8 i=0; i<res.count; ++i) {
		const auto& r = page.rows[i];
		const IndexRow row{r.version,r.digest,r.data,r.storage_id};
		std::memcpy(WFIFOP(fd,4+sizeof(res)+i*sizeof(row)),&row,sizeof(row));
	}
	WFIFOSET(fd,n);
	return true;
}

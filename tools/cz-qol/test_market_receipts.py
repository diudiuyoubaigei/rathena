#!/usr/bin/env python3
"""Offline source contracts and synthetic claim pages; no server or script VM."""
import re
import unittest

from test_market_counter import ENGINE, MAP, NPC, SIZE, SOURCE, WIRE, code, read, section


LIST = section('List', 'Post')
VIEW = LIST.split('可刷新或回首页重查。"; ', 1)[1].split(' .@menu$ = "";', 1)[0]


def summarize(rows, n):
    """Exercise the desk's reason pairs and displayed line numbers on a reused page buffer."""
    money, goods = re.findall(r'\(\.@why == (\d+) \|\| \.@why == (\d+)\)', VIEW)
    offset = int(re.search(r'\.@lines\$\[\.@why\] \+= \(\.@j \+ (\d+)\);', VIEW)[1])
    groups, excluded = {}, []
    for j, (reason, item, plain, qty) in enumerate(rows[:n]):
        if not ((not item and str(reason) in money) or (item and plain and str(reason) in goods)):
            excluded.append(j + offset)
            continue
        parts = groups.setdefault(item, {})
        subtotal, lines = parts.get(reason, (0, []))
        parts[reason] = subtotal + qty, lines + [j + offset]
    return [(item, sum(value for value, _ in parts.values()), parts) for item, parts in groups.items()], excluded


class MarketReceipts(unittest.TestCase):
    def test_personal_claims_only(self):
        browse = code(read('src/char/cz_market_desk.hpp'))
        market = code(read('src/char/cz_market.hpp'))
        self.assertIn('viewer.account_id != q.key.aid || viewer.char_id != q.key.cid', browse)
        self.assertIn('if (q.mode == Mode::claims) { std::vector<cz_market::Claim> claims; '
                      'if (cz_market::list_claims(db,viewer,claims,q.after,page_size+1)', browse)
        self.assertIn('c.balance>0 AND c.account_id=" + to_string(actor.account_id) + " AND c.char_id=" + '
                      'to_string(actor.char_id)', market)
        self.assertIn('Reason : uint8 { purchase = 1, proceeds = 2, refund = 3, returned = 4 }', market)
        self.assertIn('static_cast<uint8>(c.reason),0,0,static_cast<uint8>(c.plain)', browse)
        for var, field in [('kind', 'type'), ('item', 'item_id'), ('plain', 'plain'), ('qty', 'quantity')]:
            self.assertIn(f'setd_sub_num(&st,nullptr,".@mk_{var}",i,r.{field},nullptr);', MAP)
        self.assertTrue(VIEW.startswith('if (.@mode == 3 && .@n) { mes "[待领清单]'))
        self.assertEqual(set(re.findall(r'\.@mk_(\w+)', VIEW)), {'kind', 'item', 'plain', 'qty', 'limit', 'wallet'})
        self.assertIn('合计不代表已到账或都能领', VIEW)
        self.assertNotRegex(VIEW, '撤单|过期退款|超价|流拍|竞拍|求购|寄售')

    def test_grouping_uses_only_fresh_rows(self):
        loop = 'for (.@r = 0; .@r < .@n; .@r++) { '
        self.assertEqual(VIEW.count(loop), 2)
        self.assertIn(loop + '.@asset = .@mk_item[.@r]; .@why = .@mk_kind[.@r]; '
                      '.@pending[.@r] = (!.@asset && (.@why == 2 || .@why == 3)) || '
                      '(.@asset && .@mk_plain[.@r] && (.@why == 1 || .@why == 4)); '
                      'if (!.@pending[.@r]) { mes "第 " + (.@r + 1) + " 行只查不领，不计入合计。"; continue; }', VIEW)
        self.assertIn(loop + 'if (!.@pending[.@r]) continue; .@asset = .@mk_item[.@r]; .@sum = 0; '
                      'cleararray .@part[1], 0, 4; cleararray .@lines$[1], "", 4; '
                      'for (.@j = .@r; .@j < .@n; .@j++) { '
                      'if (!.@pending[.@j] || .@mk_item[.@j] != .@asset) continue; '
                      '.@pending[.@j] = 0; .@why = .@mk_kind[.@j]; '
                      'if (.@part[.@why]) .@lines$[.@why] += "、"; .@lines$[.@why] += (.@j + 1); '
                      '.@part[.@why] += .@mk_qty[.@j]; .@sum += .@mk_qty[.@j]; }', VIEW)
        self.assertIn('.@title$ += " #" + .@asset; } else .@title$ = "金币";', VIEW)
        self.assertIn('callfunc("F_InsertComma", .@sum)', VIEW)
        self.assertIn('for (.@why = 1; .@why <= 4; .@why++) { if (!.@part[.@why]) continue; '
                      '.@summary$ += " " + .@reason$[.@why]; if (.@part[.@why] != .@sum) '
                      '.@summary$ += " " + callfunc("F_InsertComma", .@part[.@why]); '
                      '.@summary$ += "（第 " + .@lines$[.@why] + " 行）"; } mes .@summary$;', VIEW)

    def test_mixed_sources_and_nonplain_rows(self):
        rows = [(2, 0, 0, 1800), (1, 756, 1, 3), (3, 0, 0, 200), (4, 756, 1, 5), (2, 0, 0, 300)]
        self.assertEqual(summarize(rows, SIZE), ([(0, 2300, {2: (2100, [1, 5]), 3: (200, [3])}),
                                                  (756, 8, {1: (3, [2]), 4: (5, [4])})], []))
        rows = [(1, 756, 0, 1), (4, 757, 1, 4), (1, 756, 1, 2), (1, 757, 1, 7), (4, 757, 0, 6)]
        self.assertEqual(summarize(rows, SIZE), ([(757, 11, {4: (4, [2]), 1: (7, [4])}),
                                                  (756, 2, {1: (2, [3])})], [1, 5]))
        self.assertEqual(summarize(rows, 1), ([], [1]))

    def test_maximum_page_then_short_refresh(self):
        self.assertIn('int64 i1, int64 i2', ENGINE)
        self.assertIn('r.quantity > MAX_ZENY', WIRE)
        rows = [(3, 0, 0, 2147483647)] * SIZE
        self.assertEqual(summarize(rows, SIZE), ([(0, 10737418235, {3: (10737418235, [1, 2, 3, 4, 5])})], []))
        rows[0] = (1, 985, 1, 9)
        self.assertEqual(summarize(rows, 1), ([(985, 9, {1: (9, [1])})], []))
        self.assertEqual(summarize(rows, 0), ([], []))

    def test_read_only_original_menu_and_confirmation(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        body = re.sub(r'"[^"]*"', '', VIEW)
        writes = re.findall(r'\.@(\w+\$?)(?:\[[^\]]+\])?\s*(?:[+*/%-]?=(?!=)|\+\+|--)', body)
        self.assertEqual(set(writes), {'r', 'j', 'asset', 'why', 'pending', 'sum', 'part', 'lines$', 'title$', 'summary$'})
        self.assertEqual(VIEW.count('cleararray '), 2)
        commands = re.findall(r'[A-Za-z_]\w*', re.sub(r'\.@\w+\$?', '', body))
        self.assertEqual(set(commands), {'if', 'else', 'for', 'continue', 'mes', 'cleararray', 'getitemname', 'callfunc', 'checkweight'})
        self.assertIn('刷新或换页后请重选', VIEW)
        self.assertIn('if (.@pick < 1) close; clear; if (.@pick <= .@n) goto L_Detail;', LIST)
        self.assertIn('L_Detail: .@i = .@pick - 1; .@k = .@mk_kind[.@i];', NPC)
        for name, args in [('payout', ''), ('material', ', .@mk_item[.@i]')]:
            self.assertEqual(re.findall(r'cz_market_' + name + r'\(([^)]*)\)', NPC), ['.@i + 1, .@mk_qty[.@i], .@k' + args])
        self.assertIn('DIFF_TICK(gettick(),d.started) >= 30000) return -3;', code(read('src/map/cz_market_payout.inc')))


if __name__ == '__main__':
    unittest.main()

#!/usr/bin/env python3
"""Offline single-claim room hints: source contracts and synthetic pages, not a script VM."""
import unittest

from test_market_counter import MAP, SIZE, WIRE, section
from test_market_receipts import VIEW, summarize


def hints(rows, n, limit, wallet, free):
    """Use the receipt eligibility model and a fixed checkweight stub, never reserve space."""
    _, excluded = summarize(rows, n)
    gaps, bags, checks = {}, [], []
    for line, (_, item, _, qty) in enumerate(rows[:n], 1):
        if line in excluded or qty <= 0:
            continue
        if not item:
            if qty > limit - wallet:
                gaps[line] = qty - (limit - wallet)
        else:
            checks.append((item, qty))
            if qty > free[item]:
                bags.append(line)
    return gaps, bags, checks


class MarketPayoutRoom(unittest.TestCase):
    def test_current_claim_rows_only(self):
        self.assertIn('r.plain && (!goods || !cz_market::material(r.item_id))', WIRE)
        self.assertIn('setd_sub_num(&st,nullptr,".@mk_wallet",0,d.shown_wallet,nullptr);', MAP)
        self.assertIn('setd_sub_num(&st,nullptr,".@mk_limit",0,MAX_ZENY,nullptr);', MAP)
        self.assertIn('空间只按单笔估算，不代表整页能同时领，以最终核实为准。', VIEW)
        first = VIEW.split('for (.@r = 0; .@r < .@n; .@r++) { ')[1]
        self.assertEqual(first.split('不计入合计。"; continue; } ')[1],
                         'if (.@mk_qty[.@r] <= 0) continue; if (!.@asset) { '
                         'if (.@mk_qty[.@r] > .@mk_limit - .@mk_wallet) '
                         'mes "第 " + (.@r + 1) + " 行：钱包还差 " + callfunc("F_InsertComma", '
                         '.@mk_qty[.@r] - (.@mk_limit - .@mk_wallet)) + " 金币的空间。"; '
                         '} else if (!checkweight(.@mk_item[.@r], .@mk_qty[.@r])) '
                         'mes "第 " + (.@r + 1) + " 行：请先腾出背包空间。"; } ')
        self.assertEqual(section('List', 'Post').count('checkweight('), 1)
        self.assertNotRegex(VIEW, r'可领|能全部领|getinventorylist|countitem|getarraysize|select|cz_market_')

    def test_wallet_independent_exact_fit_and_shortage(self):
        rows = [(2, 0, 0, 100), (3, 0, 0, 99), (3, 0, 0, 101), (2, 0, 0, 2147483647)]
        self.assertEqual(hints(rows, 4, 150, 50, {}), ({3: 1, 4: 2147483547}, [], []))
        self.assertEqual(hints(rows, 2, 150, 50, {}), ({}, [], []))
        self.assertEqual(hints(rows, 1, 150, 150, {}), ({1: 100}, [], []))

    def test_mixed_rows_and_short_refresh(self):
        rows = [(1, 756, 1, 4), (4, 756, 0, 20), (3, 0, 0, 8), (4, 756, 1, 6), (1, 756, 1, 5)]
        self.assertEqual(hints(rows, SIZE, 100, 95, {756: 5}),
                         ({3: 3}, [4], [(756, 4), (756, 6), (756, 5)]))
        self.assertEqual(hints(rows, 1, 100, 95, {756: 5}), ({}, [], [(756, 4)]))
        self.assertEqual(hints(rows, 0, 100, 95, {}), ({}, [], []))

    def test_no_checks_for_unsupported_or_nonpositive_rows(self):
        rows = [(1, 501, 0, 1), (2, 756, 1, 1), (4, 0, 0, 5), (1, 756, 1, -1), (2, 0, 0, 0)]
        self.assertEqual(hints(rows, SIZE, 10, 10, {}), ({}, [], []))


if __name__ == '__main__':
    unittest.main()

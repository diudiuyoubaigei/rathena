#!/usr/bin/env python3
"""Offline public-page budget hints: source contracts and synthetic rows, not a script VM."""
import re
import unittest

from test_market_counter import MAP, SIZE, SOURCE, WIRE, code, read, section


VIEW = section('CompareView', 'Detail')
DISPLAY = VIEW.split('.@choice = select(', 1)[0]
LIMIT = 2**31 - 1


def hints(rows, n, wallet, held, trial=0):
    """Model a reused page buffer. No row reserves money or materials for the next one."""
    result = {}
    for line, (kind, item, plain, qty, price, bid, step) in enumerate(rows[:n], 1):
        if not plain or item != rows[0][1]:
            continue
        if kind == 2:
            units = min(trial or qty, qty)
            result[line] = (units, units * price, max(0, units - held))
        else:
            cost = bid + step if bid else price
            result[line] = None if cost > LIMIT else (cost, max(0, cost - wallet))
    return result


class MarketCompareBudget(unittest.TestCase):
    def test_public_page_wallet_and_eligible_rows(self):
        self.assertIn('d.sent.mode == M::all) && d.page.status == S::ok) { d.shown_wallet = sd->status.zeny; '
                      'setd_sub_num(&st,nullptr,".@mk_wallet",0,d.shown_wallet,nullptr);', MAP)
        self.assertIn('d.shown_wallet != sd->status.zeny', code(read('src/map/cz_market_payout.inc')))
        self.assertIn('r.plain && (q.mode != Mode::all || r.mine || r.leading || !cz_market::material(r.item_id))', WIRE)
        self.assertIn('setd_sub_num(&st,nullptr,".@mk_plain",i,r.plain,nullptr);', MAP)
        self.assertIn('.@cap = 0; for (.@j = 0; .@j < .@n; .@j++) { '
                      'if (!.@mk_plain[.@j] || .@mk_item[.@j] != .@mk_item[.@i]) continue;', DISPLAY)
        self.assertIn('.@line$ = (.@j + 1) + ". "', DISPLAY)
        rows = [(1, 756, 1, 5, 100, 0, 0), (2, 756, 0, 50, 8, 0, 0),  # own
                (3, 756, 0, 5, 110, 150, 5), (2, 757, 1, 3, 4, 0, 0),  # leading, different item
                (1, 756, 1, 1, 105, 0, 0)]
        self.assertEqual(hints(rows, SIZE, 100, 0), {1: (100, 0), 5: (105, 5)})
        self.assertEqual(hints(rows, 1, 100, 0), {1: (100, 0)})

    def test_whole_batch_and_minimum_bid_not_step(self):
        self.assertIn('#define MAX_ZENY INT_MAX', read('src/common/mmo.hpp'))
        self.assertIn('本角色查页时随身金币：" + callfunc("F_InsertComma", .@mk_wallet)', DISPLAY)
        self.assertIn('.@amount = .@mk_price[.@j];', DISPLAY)
        self.assertIn('.@nextbid = .@amount; if (.@mk_bid[.@j]) {', DISPLAY)
        self.assertIn('.@nextbid = .@mk_bid[.@j] + .@mk_step[.@j];', DISPLAY)
        self.assertIn('if (.@nextbid > MAX_ZENY) mes .@line$ + "，下一口超出金币上限，无法再加价。";', DISPLAY)
        self.assertIn('.@amount = .@nextbid; } if (.@amount > MAX_ZENY) continue; '
                      'if (.@amount > .@mk_wallet) mes "  钱包还差 " + callfunc("F_InsertComma", '
                      '.@amount - .@mk_wallet) + " 金币。"; else mes "  随身金币够这一笔。";', DISPLAY)
        rows = [(1, 756, 1, 30, 130, 0, 0), (3, 756, 1, 5, 100, 0, 10),
                (3, 756, 1, 5, 95, 120, 5), (3, 756, 1, 5, 95, LIMIT - 1, 1),
                (3, 756, 1, 5, 95, LIMIT, 1)]
        self.assertEqual(hints(rows, SIZE, 100, 0), {1: (130, 30), 2: (100, 0), 3: (125, 25),
                                                    4: (LIMIT, LIMIT - 100), 5: None})

    def test_quantity_shortfall_after_clamping(self):
        self.assertIn('if (!.@cap) .@held = countitem(.@mk_item[.@i]) + rentalcountitem(.@mk_item[.@i]); '
                      'if (.@count > .@cap) .@cap = .@count; '
                      '.@units = (.@trial && .@trial < .@count ? .@trial : .@count);', DISPLAY)
        self.assertIn('callfunc("F_InsertComma", .@amount * .@units); '
                      'if (.@units > .@held) mes "  随身合计 " + .@held + " 件，还差 " + (.@units - .@held) + " 件。"; '
                      'else mes "  随身合计 " + .@held + " 件，已达试算件数。"; continue;', DISPLAY)
        rows = [(2, 756, 1, 10, 30, 0, 0), (2, 756, 1, 3, 100, 0, 0)]
        self.assertEqual(hints(rows, 2, 0, 3), {1: (10, 300, 7), 2: (3, 300, 0)})
        self.assertEqual(hints(rows, 2, 0, 3, 5), {1: (5, 150, 2), 2: (3, 300, 0)})
        self.assertEqual(hints(rows, 2, 0, 0, 2), {1: (2, 60, 2), 2: (2, 200, 2)})

    def test_boundaries_and_read_only_display(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        for phrase in ('逐笔独立试算，不保证可交易', '随身合计含受限制物品，不代表可交数量',
                       '不代表全服最低价', '未扣手续费，以交易预览为准', '超时请刷新后重新选单', '自最近一次查询起计时，读单、比价、填写和确认都计入'):
            self.assertIn(phrase, DISPLAY)
        compact = re.sub(r'\s+', ' ', SOURCE)
        self.assertIn('if (.@row) mes "预览未扣款、未扣物。页面有效期 30 秒，超时请重查；自最近一次查询起计时，读单、填写和确认都计入。"; else mes "预览未扣款、未扣物。新发布会在预览前重新查询，30 秒从那次查询起计时；请核对预览后再确认。";', compact)
        body = re.sub(r'"[^"]*"', '', DISPLAY)
        commands = re.findall(r'[A-Za-z_]\w*', re.sub(r'\.@\w+\$?', '', body))
        self.assertEqual(set(commands), {'mes', 'if', 'else', 'for', 'continue', 'getitemname', 'callfunc',
                                         'countitem', 'rentalcountitem', 'MAX_ZENY'})
        self.assertEqual(set(re.findall(r'callfunc\("([^"]+)"', DISPLAY)), {'F_InsertComma'})
        self.assertNotRegex(body, r'\.@(?:mk_\w+|i|pick|trial)(?:\[.*?\])?\s*(?:[+*/%-]?=(?!=)|\+\+|--)')
        self.assertEqual(re.findall(r'goto (\w+);', VIEW), ['L_Detail', 'L_Read', 'L_CompareView', 'L_List'])


if __name__ == '__main__':
    unittest.main()

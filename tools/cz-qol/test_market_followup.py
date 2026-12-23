#!/usr/bin/env python3
"""Offline result-to-list contracts and synthetic picks, not a script VM."""
import re
import unittest

from test_market_counter import ENGINE, MAP, NPC, SOURCE, WIRE, section


TRADE = section('TradeResult', 'Follow')
FOLLOW = section('Follow', 'Invalid')
RESULT = NPC.split('L_Result: ', 1)[1]


class MarketFollowup(unittest.TestCase):
    def test_trade_receipts_and_unknown_results(self):
        refused, rest = TRADE.split(' else { ', 1)
        self.assertTrue(refused.startswith('mes "[托管柜台]"; .@follow = 0; '))
        messages = dict(re.findall(r'if \(\.@result == (-\d+)\) mes "([^"]+)";', refused))
        expected = {'-2': '暂未开放', '-3': '页面过期', '-8': '正忙', '-9': '金币不足',
                    '-10': '背包或材料不符', '-12': '净收入为零'}
        self.assertEqual(messages.keys(), expected.keys())
        for status, phrase in expected.items():
            self.assertIn(phrase, messages[status])
        self.assertEqual(refused.count('.@follow'), 1)
        success, other = rest.split(' } else if (.@result == -11) ')
        self.assertTrue(success.startswith('if (.@result == 1) { if (!.@row) mes "已核实发布'))
        self.assertIn('else if (.@k == 3) mes "已核实出价，尚未成交', success)
        self.assertIn('else if (.@k == 2) mes "已核实交货，成交净款转入我的待领', success)
        self.assertIn('else mes "已核实整批买入，物品转入我的待领', success)
        self.assertIn('挂单上限', other)
        self.assertIn('else mes "交易结果未核实。请先核对钱包、背包', other)
        self.assertIn('不要重复提交', other)
        self.assertNotRegex(other, '已核实|已到账|成功|失败')
        self.assertNotIn('撤单', TRADE + FOLLOW)
        self.assertTrue(other.endswith('if (!.@row || .@result == -11) .@follow = 1; '
                                       'else if (.@k == 3) .@follow = 2; else .@follow = 3; }'))

    def test_cancel_receipt_only(self):
        self.assertIn('uncertain = -5, released = -6, not_released = -7', WIRE)
        self.assertIn('case Status::released: return release_mode(q.mode);', WIRE)
        self.assertIn('if (.@result == -6) mes "已经核实撤单，退回记录已生成。这不是到账通知。'
                      '可查我的待领；若已领取，待领不再显示这笔记录，请核对钱包或背包。";', RESULT)
        self.assertIn('if (.@result == -5) mes "尚有撤单结果未核实。回柜台后不要重复提交，请稍后选核对上次撤单结果。";', RESULT)
        self.assertIn('不要以订单消失判断是否撤回', RESULT)
        self.assertTrue(RESULT.endswith('.@follow = (.@result == -6 ? 3 : 0); goto L_Follow; }'))
        self.assertEqual(NPC.count('cz_market_page(5, 0, 0)'), 1)
        self.assertIn('if (.@mode == 4) { .@result = cz_market_page(5, 0, 0); goto L_Result;', section('Desk', 'First'))

    def test_button_order_bounds_and_cancel(self):
        scopes = re.findall(r'"([^"]+)"', NPC.split('setarray .@scope$[0], ', 1)[1].split(';', 1)[0])
        self.assertEqual(scopes[1:], ['我的挂单', '我领先的竞拍', '我的待领'])
        self.assertEqual(FOLLOW.split(' .@after = ', 1)[0],
                         '.@menu$ = "返回柜台:离开"; if (.@follow) .@menu$ += ":查" + .@scope$[.@follow]; '
                         '.@alsoClaims = .@follow == 2 || (.@follow == 1 && .@result != 1 && .@result != -11); '
                         'if (.@alsoClaims) .@menu$ += ":查我的待领";')
        self.assertIn('.@after = select(.@menu$); clear; if (.@after == 1) goto L_Desk; '
                      'if (.@after == 3 && .@follow) .@mode = .@follow; '
                      'else if (.@after == 4 && .@alsoClaims) .@mode = 3; else close;', FOLLOW)
        select = ENGINE.split('BUILDIN_FUNC(select)', 1)[1].split('\n}', 1)[0]
        self.assertIn('sd->npc_menu == 0xff', select)
        limit = int(re.search(r'StringBuf_Length\(&buf\) >= (\d+)', select)[1])
        for scope, result, expected in [(0, -5, []), (0, -3, []), (1, 1, [1]), (1, -11, [1]),
                                        (1, -1, [1, 3]), (1, 99, [1, 3]), (2, 1, [2, 3]),
                                        (2, -1, [2, 3]), (3, 1, [3]), (3, -1, [3]), (3, -6, [3])]:
            extra = scope == 2 or (scope == 1 and result not in (1, -11))
            menu = '返回柜台:离开' + (':查' + scopes[scope] if scope else '') + (':查我的待领' if extra else '')
            self.assertEqual(menu.split(':'), ['返回柜台', '离开'] + ['查' + scopes[m] for m in expected])
            for enc in ('gbk', 'utf-8'):
                self.assertLess(len(menu.encode(enc)), limit)
            for pick in (0, 1, 2, 3, 4, 5, 255):
                route = scope if pick == 3 and scope else 3 if pick == 4 and extra else None
                self.assertEqual(route, dict(enumerate(expected, 3)).get(pick))

    def test_fresh_first_page_without_writes(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertNotRegex(TRADE + RESULT + FOLLOW, r'cz_market_|\.@(?:mk_|pick\b|i\b|id\b|qty\b|price\b)')
        self.assertEqual(re.findall(r'goto (\w+);', TRADE + RESULT + FOLLOW), ['L_Follow', 'L_Desk', 'L_First'])
        self.assertTrue(FOLLOW.endswith('else close; .@listonly = 0; .@filter = 0; goto L_First;'))
        self.assertEqual(section('First', 'Read'), '.@page = 1; .@action = 0;')
        self.assertEqual(section('Read', 'List'), '.@n = cz_market_page(.@mode, .@filter, .@action); '
                         'if (.@n < 0) { .@result = .@n; goto L_Result; } if (.@n > 5) close;')
        self.assertIn('d.quote = {}; d.quote_row = 0; d.page = {}; d.sent = q;', MAP)
        self.assertIn('if (.@pick < 1) close; clear; if (.@pick <= .@n) goto L_Detail;', section('List', 'Post'))


if __name__ == '__main__':
    unittest.main()

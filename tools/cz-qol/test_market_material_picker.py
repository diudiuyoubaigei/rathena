#!/usr/bin/env python3
"""Offline source contracts and synthetic menus for the public material picker."""
from itertools import product
import re
import unittest

from test_market_counter import ENGINE, MAP, NPC, SOURCE, WIRE, read, section


ENTRY = section('List', 'Post').split('if (.@mode == 3) mes', 1)[0]
CATALOG = section('Catalog', 'PickMaterial')
PICKER = section('PickMaterial', 'PostItems')
ITEMS = list(map(int, re.search(r'setarray \.@items\[0\], ([0-9, ]+);', CATALOG)[1].split(', ')))
SIZE = int(re.search(r'\.@size = (\d+);', CATALOG)[1])
TAIL = re.search(r'\.@choice = select\(\.@menu\$ \+ "([^"]+)"\);', PICKER)[1]


class MarketMaterialPicker(unittest.TestCase):
    def test_public_home_even_when_empty(self):
        self.assertIn('if (.@mode == 0) { if (.@filter) { .@title$ = getitemname(.@filter);', ENTRY)
        self.assertIn('mes "只看 " + .@title$ + " #" + .@filter; } if (.@action == 0 && !.@listonly) {', ENTRY)
        self.assertIn('.@choice = select("查看订单:按材料名找单:返回柜台"); if (.@choice != 1) { '
                      'clear; if (.@choice == 2) goto L_Catalog; goto L_Desk; } } .@listonly = 0;', ENTRY)
        self.assertNotIn('.@n', ENTRY)
        self.assertIn('L_Desk: .@listonly = 0;', NPC)
        self.assertIn('if (.@mode == 0) .@listonly = 1;', section('Detail', 'Confirm'))
        self.assertIn('if (.@pick == .@opts + 2) goto L_First;', section('List', 'Post'))
        self.assertEqual(NPC.count('goto L_Catalog;'), 1)

    def test_same_catalog_as_posting_and_server(self):
        allowed = list(map(int, re.findall(r'case (\d+):', read('src/common/cz_market_material.hpp'))))
        self.assertEqual(len(set(ITEMS)), 13)
        self.assertEqual(ITEMS, allowed)
        self.assertEqual(NPC.count('setarray .@items['), 1)
        self.assertIn('!cz_market::material(r.item_id)', WIRE)
        self.assertIn('(q.filter && r.item_id != q.filter)', WIRE)
        self.assertIn('if (.@mode == 5) goto L_PostItems; if (.@mode != 0) close;', CATALOG)
        self.assertIn('.@id = .@items[.@pick];', section('PostItems', 'Trade'))
        self.assertIn('随身总数含受保护的材料，不等于可出售或可交数量', PICKER)
        self.assertIn('.@menu$ = ""; for (.@j = 0; .@j < .@rows; .@j++) { .@item = .@items[.@start + .@j]; '
                      '.@title$ = getitemname(.@item); .@held$ = ""; '
                      'if (.@title$ == "null" || .@title$ == "") .@title$ = "材料"; '
                      'else .@held$ = "（随身 " + (countitem(.@item) + rentalcountitem(.@item)) + "）"; '
                      '.@menu$ += replacestr(.@title$, ":", "-") + " #" + .@item + .@held$ + ":"; }', PICKER)

    def test_short_last_page_and_controls(self):
        self.assertIn('.@pages = (getarraysize(.@items) + .@size - 1) / .@size; .@sheet = 0;', CATALOG)
        self.assertIn('.@start = .@sheet * .@size; .@rows = min(.@size, getarraysize(.@items) - .@start);', PICKER)
        self.assertEqual(TAIL.split(':'), ['上一页', '下一页', '恢复全场', '取消，保留原筛选'])
        self.assertEqual(PICKER.split('clear; ', 1)[1],
                         'if (.@choice < 1 || .@choice > .@rows + 4) close; '
                         'if (.@choice == .@rows + 1) { .@sheet = (.@sheet + .@pages - 1) % .@pages; goto L_PickMaterial; } '
                         'if (.@choice == .@rows + 2) { .@sheet = (.@sheet + 1) % .@pages; goto L_PickMaterial; } '
                         'if (.@choice <= .@rows) .@filter = .@items[.@start + .@choice - 1]; '
                         'else if (.@choice == .@rows + 3) .@filter = 0; .@listonly = 1; goto L_First;')
        pages = (len(ITEMS) + SIZE - 1) // SIZE
        seen = []
        for sheet in range(pages):
            start = sheet * SIZE
            rows = min(SIZE, len(ITEMS) - start)
            seen.extend(ITEMS[start + choice - 1] for choice in range(1, rows + 1))
            self.assertEqual((sheet + pages - 1) % pages, (2, 0, 1)[sheet])
            self.assertEqual((sheet + 1) % pages, (1, 2, 0)[sheet])
        self.assertEqual(seen, ITEMS)
        self.assertEqual((SIZE, pages, rows), (5, 3, 3))

    def test_requery_only_no_stale_rows_or_trade(self):
        self.assertEqual(section('First', 'Read'), '.@page = 1; .@action = 0;')
        self.assertEqual(section('Read', 'List'), '.@n = cz_market_page(.@mode, .@filter, .@action); '
                         'if (.@n < 0) { .@result = .@n; goto L_Result; } if (.@n > 5) close;')
        self.assertIn('q.filter = static_cast<uint32>(filter); if (action) {', MAP)
        self.assertIn('d.quote = {}; d.quote_row = 0; d.page = {}; d.sent = q;', MAP)
        self.assertIn('d.ticket = st.desk_ticket = q.key.operation;', MAP)
        self.assertIn('for (.@i = 0; .@i < .@n; .@i++)', section('List', 'Post'))
        body = re.sub(r'"[^"]*"', '', ENTRY + ' ' + CATALOG + ' ' + PICKER)
        self.assertNotRegex(body, r'\.@(?:mk_|pick\b|i\b|row\b|id\b|qty\b|price\b)')
        commands = re.findall(r'[a-zA-Z_]\w*', re.sub(r'\.@\w+\$?', '', body))
        self.assertEqual(set(commands), {'if', 'else', 'mes', 'select', 'goto', 'clear', 'close', 'setarray', 'min',
                                         'for', 'getarraysize', 'getitemname', 'countitem', 'rentalcountitem', 'replacestr',
                                         'L_Catalog', 'L_Desk', 'L_PostItems', 'L_PickMaterial', 'L_First'})

    def test_gbk_and_menu_bounds(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        select = ENGINE.split('BUILDIN_FUNC(select)', 1)[1].split('\n}', 1)[0]
        limit = int(re.search(r'StringBuf_Length\(&buf\) >= (\d+)', select)[1])
        self.assertIn('sd->npc_menu >= 0xff', select)
        width = int(re.search(r'#define ITEM_NAME_LENGTH (\d+)', read('src/common/mmo.hpp'))[1]) - 1
        names = ('', 'null', ':' * width, '药' * (width // 2) + ':' * (width % 2))
        for start, name, held in product(range(0, len(ITEMS), SIZE), names, (0, 2147483647)):
            rows = ITEMS[start:start + SIZE]
            title = name.replace(':', '-') if name not in ('', 'null') else '材料'
            count = f'（随身 {held}）' if name not in ('', 'null') else ''
            menu = ''.join(f'{title} #{item}{count}:' for item in rows) + TAIL
            self.assertEqual(len(menu.split(':')), len(rows) + 4)
            self.assertNotIn('', menu.split(':'))
            self.assertLess(len(menu.split(':')), 0xff)
            for encoding in ('gbk', 'utf-8'):
                self.assertLess(len(menu.encode(encoding)), limit)


if __name__ == '__main__':
    unittest.main()

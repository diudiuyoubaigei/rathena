#!/usr/bin/env python3
"""Offline reroll price-gap contracts and synthetic quote checks; no script VM or live data."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_services.txt').read_text(encoding='utf-8')
NATIVE = (ROOT / 'src/char/cz_loadout.hpp').read_text(encoding='utf-8')
ENGINE = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
MMO = (ROOT / 'src/common/mmo.hpp').read_text(encoding='utf-8')
DOCS = (ROOT / 'doc/script_commands.txt').read_text(encoding='utf-8')

NPC = re.sub(r'//.*', '', SOURCE.split('::cz_reroll', 1)[1].split('\n}', 1)[0])
MAIN, TAIL = NPC.split('L_Preview:')
PREVIEW, REST = TAIL.split('L_Price:')
PRICE, REST = REST.split('L_Gear:')
PRICE_CODE = PRICE.split('L_Line:')[0]
SETUP, NORMAL = MAIN.split('if (.@mode != 1 || .@last > 3) close;')

FEE = int(re.search(r'\.@fee = (\d+);', SETUP)[1])
STONE_WEAPON, STONE_OTHER = map(int, re.search(
    r'\.@stone = \.@weapon \? (\d+) : (\d+);', SETUP).groups())
MAX_LOCKS = 4  # potential <= 5 and at least one random slot must stay unlocked
MAX_FEE = FEE * (1 + MAX_LOCKS)
MAX_ZENY = 2_147_483_647  # src/common/mmo.hpp: #define MAX_ZENY INT_MAX


def quote(fee, stone, wallet, amount, preview):
    """Mirror L_Price's read-only arithmetic and output branches."""
    gap = max(0, fee - wallet)
    oregap = max(0, 1 - amount)
    lines = [
        ('假设计费：' if preview else '总价：') + f'{fee:,} Zeny 和 洗练石 #{stone} 1 个。',
        f'持有：{wallet:,} Zeny，矿石 {amount} 个。',
    ]
    if gap:
        after = f'金币缺口 {gap:,} Zeny'
    else:
        after = f'金币余款 {wallet - fee:,} Zeny'
    if oregap:
        after += f'，矿石缺口 {oregap} 个。'
    else:
        after += f'，矿石剩余 {amount - 1} 个。'
    lines.append(('按当前保留方案若办理：' if preview else '普通洗练办理后：') + after)
    ok = not gap and not oregap
    if not ok and not preview:
        lines.append('余额或矿石不足，不能普通洗练，未扣费。')
    return lines, (1 if ok else 0)


def countitem(bag, nameid, rental=False):
    """Mirror script_countitem_sub's non-expanded inventory branch."""
    return sum(amount for item_id, amount, expire in bag
               if item_id == nameid and amount >= 1 and
               ((rental and expire > 0) or (not rental and expire == 0)))


class RerollPriceGap(unittest.TestCase):
    def test_price_source_contract_is_read_only_and_gbk_roundtrips(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        for token in (
            '.@fee = getarg(0);', '.@stone = getarg(1);', '.@preview = getarg(2, 0);',
            '.@wallet = Zeny;', '.@amount = countitem(.@stone);',
            '.@gap = max(0, .@fee - .@wallet);', '.@oregap = max(0, 1 - .@amount);',
            'mes (.@preview ? "假设计费：" : "总价：") + callfunc("F_InsertComma", .@fee) + '
            '" Zeny 和 " + getitemname(.@stone) + " 1 个。";',
            'mes "持有：" + callfunc("F_InsertComma", .@wallet) + " Zeny，矿石 " + .@amount + " 个。";',
            'if (.@gap)', '.@after$ = "金币缺口 " + callfunc("F_InsertComma", .@gap) + " Zeny";',
            '.@after$ = "金币余款 " + callfunc("F_InsertComma", .@wallet - .@fee) + " Zeny";',
            'if (.@oregap)', '.@after$ += "，矿石缺口 " + .@oregap + " 个。";',
            '.@after$ += "，矿石剩余 " + (.@amount - 1) + " 个。";',
            'mes (.@preview ? "按当前保留方案若办理：" : "普通洗练办理后：") + .@after$;',
            'if (.@gap || .@oregap) {',
            'if (!.@preview) mes "余额或矿石不足，不能普通洗练，未扣费。";',
            'return 0;', 'return 1;',
        ):
            self.assertIn(token, PRICE_CODE)
        self.assertEqual(PRICE_CODE.count('countitem(.@stone)'), 1)
        self.assertNotIn('rentalcountitem', PRICE_CODE)
        self.assertNotIn('@inventorylist', PRICE_CODE)
        self.assertNotRegex(
            PRICE_CODE,
            r'\b(?:delitem|getitem|getitem2|radditem|setrandomoption|rand|select|next|close|'
            r'input|query_sql|getinventorylist|copyarray|setarray|sleep2?)\b')
        self.assertNotRegex(PRICE_CODE, r'Zeny\s*[-+*/]?=(?!=)')
        self.assertNotRegex(PRICE_CODE, r'\.@(?:locks|locked)\b')
        self.assertEqual(PRICE_CODE.count('return 0;'), 1)
        self.assertEqual(PRICE_CODE.count('return 1;'), 1)
        self.assertLess(PRICE_CODE.index('if (.@gap || .@oregap) {'), PRICE_CODE.index('return 0;'))
        self.assertLess(PRICE_CODE.index('return 0;'), PRICE_CODE.index('return 1;'))
        self.assertTrue(PRICE_CODE.rstrip().endswith('return 1;'))

    def test_call_sites_distinguish_normal_and_hypothetical_preview(self):
        confirm, _ = NORMAL.split('if (select("取消（不扣费）:确认普通洗练") != 2) close;')
        self.assertIn('if (!callsub(L_Price, .@fee, .@stone)) close;', confirm)
        self.assertIn('callsub L_Price, .@fee * (1 + .@locked), .@stone, 1;', PREVIEW)
        self.assertRegex(PREVIEW, r'(?m)^\t\tcallsub L_Price, \.@fee \* \(1 \+ \.@locked\), \.@stone, 1;$')
        self.assertNotRegex(PREVIEW, r'if\s*\(\s*!?\s*callsub L_Price')
        call_pos = PREVIEW.index('callsub L_Price, .@fee * (1 + .@locked), .@stone, 1;')
        self.assertLess(call_pos, PREVIEW.index('select(.@menu$ + "重选档位（清空选择）:结束试算")'))
        self.assertIn('mes (.@preview ? "假设计费：" : "总价：")', PRICE_CODE)
        self.assertIn('mes (.@preview ? "按当前保留方案若办理：" : "普通洗练办理后：") + .@after$;',
                      PRICE_CODE)

        normal_lines, normal_rc = quote(200000, 984, 100000, 1, preview=False)
        preview_lines, preview_rc = quote(200000, 984, 100000, 1, preview=True)
        self.assertEqual((normal_rc, preview_rc), (0, 0))
        self.assertEqual(normal_lines[0], '总价：200,000 Zeny 和 洗练石 #984 1 个。')
        self.assertEqual(normal_lines[2],
                         '普通洗练办理后：金币缺口 100,000 Zeny，矿石剩余 0 个。')
        self.assertIn('余额或矿石不足，不能普通洗练，未扣费。', normal_lines)
        self.assertEqual(len(normal_lines), 4)
        self.assertEqual(preview_lines[0], '假设计费：200,000 Zeny 和 洗练石 #984 1 个。')
        self.assertEqual(preview_lines[2],
                         '按当前保留方案若办理：金币缺口 100,000 Zeny，矿石剩余 0 个。')
        self.assertEqual(len(preview_lines), 3)
        for line in preview_lines:
            self.assertNotIn('总价：', line)
            self.assertNotIn('普通洗练办理后', line)
            self.assertNotIn('扣费', line)
            self.assertNotIn('确认', line)

    def test_sufficient_balance_and_ore_show_remainders(self):
        cases = [
            (100000, 984, 150000, 2, False, '金币余款 50,000 Zeny，矿石剩余 1 个。'),
            (100000, 985, 250000, 5, False, '金币余款 150,000 Zeny，矿石剩余 4 个。'),
            (300000, 984, 400000, 3, True, '金币余款 100,000 Zeny，矿石剩余 2 个。'),
            (500000, 985, 500001, 2, True, '金币余款 1 Zeny，矿石剩余 1 个。'),
        ]
        for fee, stone, wallet, amount, preview, after in cases:
            lines, rc = quote(fee, stone, wallet, amount, preview)
            self.assertEqual(rc, 1)
            self.assertEqual(len(lines), 3)
            self.assertEqual(lines[0], ('假设计费：' if preview else '总价：') +
                             f'{fee:,} Zeny 和 洗练石 #{stone} 1 个。')
            self.assertEqual(lines[1], f'持有：{wallet:,} Zeny，矿石 {amount} 个。')
            self.assertEqual(lines[2],
                             ('按当前保留方案若办理：' if preview else '普通洗练办理后：') + after)

    def test_gap_in_either_currency_blocks_normal_and_reports_exact_shortfall(self):
        cases = [
            (100000, 99999, 1, '金币缺口 1 Zeny，矿石剩余 0 个。'),
            (100000, 100000, 0, '金币余款 0 Zeny，矿石缺口 1 个。'),
            (100000, 0, 0, '金币缺口 100,000 Zeny，矿石缺口 1 个。'),
            (100000, 40000, 0, '金币缺口 60,000 Zeny，矿石缺口 1 个。'),
            (500000, 0, 0, '金币缺口 500,000 Zeny，矿石缺口 1 个。'),
            (500000, 499999, 1, '金币缺口 1 Zeny，矿石剩余 0 个。'),
        ]
        for fee, wallet, amount, after in cases:
            lines, rc = quote(fee, 985, wallet, amount, preview=False)
            self.assertEqual(rc, 0)
            self.assertEqual(len(lines), 4)
            self.assertEqual(lines[2], '普通洗练办理后：' + after)
            self.assertEqual(lines[3], '余额或矿石不足，不能普通洗练，未扣费。')
            plines, prc = quote(fee, 985, wallet, amount, preview=True)
            self.assertEqual(prc, 0)  # L_Price still reports the gap; preview ignores its return.
            self.assertEqual(len(plines), 3)
            self.assertEqual(plines[2], '按当前保留方案若办理：' + after)
            self.assertFalse(any('扣费' in line or '普通洗练办理后' in line for line in plines))

    def test_exact_equal_balance_and_one_ore_succeeds_at_zero_remaining(self):
        lines, rc = quote(100000, 984, 100000, 1, preview=False)
        self.assertEqual(rc, 1)
        self.assertEqual(lines, [
            '总价：100,000 Zeny 和 洗练石 #984 1 个。',
            '持有：100,000 Zeny，矿石 1 个。',
            '普通洗练办理后：金币余款 0 Zeny，矿石剩余 0 个。',
        ])
        plines, prc = quote(MAX_FEE, 985, MAX_FEE, 1, preview=True)
        self.assertEqual(prc, 1)
        self.assertEqual(plines[2], '按当前保留方案若办理：金币余款 0 Zeny，矿石剩余 0 个。')
        # One unit below either requirement is a non-zero gap and blocks.
        self.assertEqual(quote(100000, 984, 99999, 1, preview=False)[1], 0)
        self.assertEqual(quote(100000, 984, 100000, 0, preview=False)[1], 0)

    def test_max_zeny_and_fee_bounds_do_not_overflow(self):
        self.assertIn('#define MAX_ZENY INT_MAX', MMO)
        self.assertEqual(MAX_ZENY, 2**31 - 1)
        self.assertEqual(FEE, 100000)
        self.assertEqual((STONE_WEAPON, STONE_OTHER), (984, 985))
        self.assertIn('100000u * (1 + locks), weapon ? 984u : 985u, 1', NATIVE)
        self.assertIn('if (quote.request.locks >= (1u << potential) - 1)', NATIVE)
        self.assertIn('if (.@potential < .@min || .@potential > 5) close;', PREVIEW)
        self.assertIn('if (.@open <= 1)', PREVIEW)
        self.assertEqual(MAX_FEE, 500000)
        self.assertLess(MAX_FEE, MAX_ZENY)
        for preview, fee in ((False, FEE), (True, MAX_FEE)):
            lines, rc = quote(fee, 984, MAX_ZENY, 1, preview=preview)
            remain = MAX_ZENY - fee
            self.assertEqual(rc, 1)
            self.assertTrue(0 <= remain <= MAX_ZENY)
            self.assertIn(f'金币余款 {remain:,} Zeny', lines[2])
            self.assertIn('矿石剩余 0 个', lines[2])
            self.assertNotIn('-', ''.join(lines))
            self.assertTrue(-2**31 <= fee - MAX_ZENY <= 2**31 - 1)
        lines, rc = quote(MAX_FEE, 984, 0, 0, preview=False)
        self.assertEqual(rc, 0)
        self.assertIn('金币缺口 500,000 Zeny', lines[2])
        self.assertIn('矿石缺口 1 个', lines[2])

    def test_countitem_excludes_rental_and_insufficient_stacks(self):
        sub = ENGINE.split('static int32 script_countitem_sub', 1)[1].split('\n}', 1)[0]
        builtin_count = ENGINE.split('BUILDIN_FUNC(countitem)', 1)[1].split('\n}', 1)[0]
        self.assertIn('bool rental = false', sub)
        self.assertIn('if (itm == nullptr || itm->nameid == 0 || itm->amount < 1)', sub)
        self.assertIn('if (itm->nameid == nameid && ((rental && itm->expire_time > 0) || '
                      '(!rental && itm->expire_time == 0)))', sub)
        self.assertIn('count += itm->amount;', sub)
        self.assertIn('script_countitem_sub(sd->inventory.u.items_inventory, id, MAX_INVENTORY, '
                      'expanded, st, sd);', builtin_count)
        self.assertIn("'countitem' will not count any item with a rental timer. "
                      "Use 'rentalcountitem' instead.", DOCS)
        self.assertNotIn('rentalcountitem', PRICE_CODE)
        self.assertEqual(PRICE_CODE.count('countitem(.@stone)'), 1)

        empty = []
        self.assertEqual(countitem(empty, 984), 0)
        lines, rc = quote(100000, 984, 150000, countitem(empty, 984), preview=False)
        self.assertEqual(rc, 0)
        self.assertIn('金币余款 50,000 Zeny', lines[2])
        self.assertIn('矿石缺口 1 个', lines[2])
        for bag in ([(501, 10, 0)], [(984, 0, 0)], [(984, 5, 3600)]):
            count = countitem(bag, 984)
            self.assertEqual(count, 0)
            lines, rc = quote(100000, 984, 100000, count, preview=False)
            self.assertEqual(rc, 0)
            self.assertIn('矿石缺口 1 个', lines[2])
        bag = [(984, 1, 0), (984, 3, 3600)]
        count = countitem(bag, 984)
        self.assertEqual(count, 1)
        lines, rc = quote(100000, 984, 100000, count, preview=False)
        self.assertEqual(rc, 1)
        self.assertIn('金币余款 0 Zeny，矿石剩余 0 个。', lines[2])
        count = countitem([(984, 2, 0), (984, 7, 3600)], 984)
        self.assertEqual(count, 2)
        lines, rc = quote(100000, 984, 150000, count, preview=False)
        self.assertEqual(rc, 1)
        self.assertIn('矿石剩余 1 个。', lines[2])

    def test_prices_locks_confirmation_order_and_existing_protections_hold(self):
        self.assertIn('.@fee = 100000;', SETUP)
        self.assertIn('.@stone = .@weapon ? 984 : 985;', SETUP)
        self.assertIn('每保留一条加 " + callfunc("F_InsertComma", .@fee) + " Zeny，矿石仍为 1 个。',
                      PREVIEW)
        self.assertIn('if (.@mode == 2) goto L_Preview;', SETUP)
        order = [
            'callsub(L_Price, .@fee, .@stone)',
            'select("取消（不扣费）:确认普通洗练")',
            'if (Zeny < .@fee || countitem(.@stone) < 1)',
            'delitem .@stone, 1;',
            'countitem(.@stone) != .@before - 1',
            'Zeny -= .@fee;',
            'copyarray @cz_reroll_record$[0], .@record$[0], 7;',
            'goto L_ShowRecord;',
        ]
        pos = 0
        for token in order:
            pos = NORMAL.index(token, pos) + len(token)
        self.assertEqual(NORMAL.count('Zeny -= .@fee;'), 1)
        self.assertEqual(NORMAL.count('delitem .@stone, 1;'), 1)
        self.assertEqual(NORMAL.count('copyarray @cz_reroll_record$[0], .@record$[0], 7;'), 1)
        self.assertNotRegex(NORMAL, r'@cz_reroll_record\$\[[^]]*\]\s*=(?!=)')
        self.assertNotIn('@cz_reroll_record', PRICE_CODE)
        self.assertNotIn('copyarray', PRICE_CODE)
        self.assertIn('只试算，不扣费、不提交', PREVIEW)
        self.assertIn('重选档位（清空选择）:结束试算', PREVIEW)
        self.assertNotIn('确认', PREVIEW)
        self.assertNotRegex(PREVIEW, r'\b(?:delitem|getitem|setrandomoption|F_CzPick|query_sql)\b|'
                                    r'Zeny\s*[-+]?=')
        self.assertNotIn('Zeny -=', PRICE_CODE)

    def test_output_is_concise_and_preview_never_claims_charge(self):
        self.assertEqual(PRICE_CODE.count('mes '), 4)
        for phrase in ('总价：', '假设计费：', '金币余款 ', '金币缺口 ', '矿石剩余 ', '矿石缺口 ',
                       '普通洗练办理后：', '按当前保留方案若办理：'):
            self.assertIn(phrase, PRICE_CODE)
        sufficient, rc = quote(100000, 984, 150000, 2, preview=False)
        self.assertEqual((len(sufficient), rc), (3, 1))
        insufficient, rc = quote(100000, 984, 99999, 1, preview=False)
        self.assertEqual((len(insufficient), rc), (4, 0))
        hypothetical, rc = quote(300000, 984, 100000, 1, preview=True)
        self.assertEqual((len(hypothetical), rc), (3, 0))
        for line in hypothetical:
            self.assertNotIn('扣费', line)
            self.assertNotIn('办理后', line)
            self.assertNotIn('确认', line)
            self.assertNotIn('保证', line)
        self.assertIn('若办理', hypothetical[2])


if __name__ == '__main__':
    unittest.main()

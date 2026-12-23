#!/usr/bin/env python3
"""Offline reroll source contracts and synthetic lock transitions, not a running server."""
from itertools import product
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_services.txt').read_text(encoding='utf-8')
NATIVE = (ROOT / 'src/char/cz_loadout.hpp').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE.split('::cz_reroll', 1)[1].split('\n}', 1)[0])
MAIN, TAIL = NPC.split('L_Preview:')
PREVIEW, HELPERS = TAIL.split('L_Price:')
PRICE, GEAR = HELPERS.split('L_Gear:')
SETUP, NORMAL = MAIN.split('if (.@mode != 1 || .@last > 3) close;')
BUDGET = tuple(map(int, re.search(r'setarray \.@budgets\[0\], ([\d, ]+);', PREVIEW)[1].split(',')))


def pool(text):
    """Expand the NPC's five fixed entries and each appended range of option IDs."""
    rows = []
    for offset, row in re.findall(r'setarray \.@opt\[(\d+)\], ([\d, ]+);', text):
        if int(offset) != len(rows) * 4:
            raise ValueError('non-contiguous option pool')
        rows.append(tuple(map(int, row.split(','))))
    for lo, hi, values in re.findall(r'for \(\.@r = (\d+); \.@r <= (\d+); \.@r\+\+\)\s*'
                                     r'setarray \.@opt\[getarraysize\(\.@opt\)\], \.@r, ([\d, ]+);', text):
        rows.extend((i, *map(int, values.split(','))) for i in range(int(lo), int(hi) + 1))
    return rows


class RerollPreview(unittest.TestCase):
    def test_entry_encoding_and_labels(self):
        self.assertIn('prontera,164,189,4\tscript\t洗练师::cz_reroll', SOURCE)
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        labels = re.findall(r'^(L_\w+):', NPC, re.M)
        self.assertEqual(len(labels), len(set(labels)))
        for target in re.findall(r'\b(?:goto |callsub[ (])(L_\w+)', NPC):
            self.assertIn(target, labels)
        names = 'HAND_R HAND_L ARMOR GARMENT SHOES HEAD_TOP ACC_L ACC_R'.split()
        for kind in ('EQI_', 'EQP_'):
            self.assertIn(', '.join(kind + name for name in names) + ';', SETUP)

    def test_legacy_weights_ranges_and_chances(self):
        sections = SETUP.split('if (.@weapon) {')[1].split('} else {')
        for name, section in zip(('weapons', 'armors'), sections, strict=True):
            native = NATIVE.split('Pool ' + name + ' = {')[1].split('};')[0]
            self.assertEqual(pool(section), [tuple(map(int, row.split(',')))
                                             for row in re.findall(r'\{([\d, ]+)\}', native)])
        self.assertIn('.@w[.@i] = .@opt[.@i * 4 + 3];', SETUP)
        self.assertIn('.@r = rand(100);', NORMAL)
        self.assertIn('.@count = (.@r < 50) ? 1 : ((.@r < 85) ? 2 : 3);', NORMAL)
        self.assertIn('ticket < 50 ? 1 : (ticket < 85 ? 2 : 3)', NATIVE)
        self.assertIn('callfunc("F_CzPick", .@w)', NORMAL)
        self.assertIn('.@w[.@p] = 0;', NORMAL)
        self.assertIn('rand(.@opt[.@p * 4 + 1], .@opt[.@p * 4 + 2])', NORMAL)
        self.assertIn('if (.@last > 3)', SETUP)
        self.assertIn('.@normal$ = "";', SETUP)

    def test_exact_item_and_reused_slot(self):
        menu = SETUP.split('select(')[0]
        self.assertIn('.@uids$[.@i] = getequipuniqueid(.@slots[.@i]);', menu)
        self.assertIn('.@uid$ = .@uids$[.@i];', SETUP)
        self.assertIn('.@uid$ == "" || .@uid$ == "0"', SETUP)
        self.assertNotRegex(NPC, r'atoi\(|@inventorylist_idx|query_sql|attachrid')
        self.assertLess(GEAR.index('getequipid(.@s) != .@id'), GEAR.index('getequipuniqueid(.@s) != .@uid$'))
        self.assertLess(GEAR.index('deletearray @inventorylist_uniqueid$[0];'), GEAR.index('getinventorylist;'))
        for guard in ('.@mask & .@pos', '.@overlap & .@mask', '.@matches != 1',
                      '@inventorylist_uniqueid$[.@row] != .@uid$', '@inventorylist_id[.@row] != .@id',
                      '@inventorylist_amount[.@row] != 1', '@inventorylist_identify[.@row] != 1',
                      '@inventorylist_attribute[.@row]', '.@expires <= gettimetick(2)'):
            self.assertIn(guard, GEAR)
        self.assertLess(GEAR.index('if (.@row < 0)'), GEAR.index('[.@row]'))
        self.assertNotIn('if (getarraysize(@inventorylist_uniqueid$))', GEAR)
        self.assertNotRegex(NPC, r'mes [^;]*\.@uid\$')
        self.assertIn('.@j < 5;', GEAR)
        for field in ('ROA_ID', 'ROA_VALUE', 'ROA_PARAM'):
            self.assertIn('getequiprandomoption(.@s, .@j, ' + field + ')', GEAR)
        self.assertIn('mes .@line$[.@i];', SETUP)
        self.assertIn('if (!getarg(1)) return (getarg(0) + 1) + ". 空";', PRICE)
        self.assertIn('callfunc("F_CzOptText", getarg(1), getarg(2))', PRICE)

    def test_confirmation_and_single_payment(self):
        confirm, draw = NORMAL.split('if (select("取消（不扣费）:确认普通洗练") != 2) close;')
        check = 'callsub(L_Gear, .@slot, .@bit, .@item, .@uid$, .@type) != .@gear$'
        for part in (confirm, draw, PREVIEW):
            self.assertIn(check, part)
        self.assertIn('if (!callsub(L_Price, .@fee, .@stone)) close;', confirm)
        self.assertIn('if (.@gap || .@oregap) {', PRICE)
        self.assertNotRegex(draw, r'\b(?:select|prompt|next|sleep2?|progressbar)\b')
        order = [check, 'Zeny < .@fee || countitem(.@stone) < 1', 'rand(100)', 'F_CzPick',
                 'if (!setrandomoption(', 'getequipid(.@slot) != .@item', 'getequipuniqueid(.@slot) != .@uid$',
                 'ROA_ID) != .@newid[.@i]', 'ROA_VALUE) != .@newval[.@i]', 'ROA_PARAM)) goto L_Interrupted;',
                 'Zeny < .@fee || .@before < 1', 'delitem .@stone, 1;', 'countitem(.@stone) != .@before - 1',
                 'Zeny -= .@fee;', 'specialeffect2 EF_REFINEOK;']
        indices = [draw.index(token) for token in order]
        self.assertEqual(indices, sorted(indices))
        for token in ('setrandomoption(', 'delitem ', 'Zeny -='):
            self.assertEqual(NPC.count(token), 1)

    def test_free_preview_matches_price_contract(self):
        self.assertIn('if (.@mode == 2) goto L_Preview;', SETUP)
        self.assertNotRegex(SETUP + TAIL, r'\b(?:rand|delitem|getitem|setrandomoption|F_CzPick|query_sql)\b|Zeny\s*[-+]?=')
        self.assertNotIn('确认', PREVIEW)
        self.assertIn('只试算，不扣费、不提交', PREVIEW)
        self.assertIn('不代表这件装备的实际潜力', PREVIEW)
        self.assertIn('重选档位（清空选择）:结束试算', PREVIEW)
        self.assertIn('剩余随机位', PREVIEW)
        self.assertEqual(BUDGET, (0, 100, 170, 220, 260, 300))
        self.assertIn('budgets[] = {' + ', '.join(map(str, BUDGET)) + '};', NATIVE)
        self.assertIn('100000u * (1 + locks), weapon ? 984u : 985u, 1', NATIVE)
        self.assertIn('.@fee = 100000;', SETUP)
        self.assertIn('.@stone = .@weapon ? 984 : 985;', SETUP)
        self.assertIn('callsub L_Price, .@fee * (1 + .@locked), .@stone, 1;', PREVIEW)
        self.assertIn('getitemname(.@stone) + " 1 个。"', PRICE)
        self.assertIn('.@param || (!.@id && .@val) || .@id < 0', SETUP)
        self.assertIn('!.@rule[.@id] || .@seen[.@id]', SETUP)
        self.assertIn('.@val < .@low || .@val > .@high', SETUP)
        self.assertIn('else if (.@low == .@high) .@strength[.@i] = 100;', SETUP)
        self.assertIn('else .@strength[.@i] = 20 + 80 * (.@val - .@low) / (.@high - .@low);', SETUP)
        self.assertIn('low == high ? 100 : 20 + 80 * (value - low) / (high - low)', NATIVE)

    def test_toggle_vs_native_all_masks_and_tiers(self):
        for rule in ('.@min = max(1, .@last);', 'if (!.@oid[.@i]) continue;', '.@toggle[.@choices] = .@i;',
                     '.@i = .@toggle[.@pick];', '.@spent += .@strength[.@i];', '.@open = .@potential - .@locked;',
                     'if (.@open <= 1)', '.@spent + .@strength[.@i] + 20 * (.@open - 1) > .@budget',
                     'if (.@warn$ == "") .@locks ^= 1 << .@i;'):
            self.assertIn(rule, PREVIEW)
        self.assertIn('quote.locked_strength + 20 * (potential - locks) > quote.budget', NATIVE)
        for n in range(1, 6):
            # 0 is an empty slot; test holes, minimum, intermediate and fixed/max cost.
            for costs in product((0, 20, 60, 100), repeat=n):
                def valid(mask):
                    lines = [cost for i, cost in enumerate(costs) if mask & (1 << i)]
                    return all(lines) and len(lines) < n and sum(lines) + 20 * (n - len(lines)) <= BUDGET[n]

                for mask in range(1 << n):
                    if not valid(mask):
                        continue
                    spent = sum(cost for i, cost in enumerate(costs) if mask & (1 << i))
                    left = n - mask.bit_count()
                    for i, cost in enumerate(costs):
                        if not cost:
                            continue
                        allowed = bool(mask & (1 << i)) or (left > 1 and spent + cost + 20 * (left - 1) <= BUDGET[n])
                        self.assertEqual(allowed, valid(mask ^ (1 << i)), (costs, mask, i))


if __name__ == '__main__':
    unittest.main()

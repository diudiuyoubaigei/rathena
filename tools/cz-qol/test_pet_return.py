#!/usr/bin/env python3
"""Offline pet return dialogue contracts and synthetic drops; no script VM or players."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE.split('::cz_petexp\t', 1)[1].split('\n}', 1)[0])
ENTRY, PLAN = NPC.split('L_Plan:')
CLAIM, DEPART = PLAN.split('.@pet = getpetinfo(PETINFO_ID);')
REVIEW = DEPART.split('L_Return:')[1].split('S_Check:')[0]
COMMAND = SOURCE.split('OnPetStatus:', 1)[1].split('\n\tend;', 1)[0]
BEFORE, PAY = CLAIM.split('cz_petexp_end = 0;')
DRAW, CHECK = PAY.split('if (.@miss || Zeny != .@cash + .@z)')
FAILED, SAVE = CHECK.split('}', 1)


class PetReturn(unittest.TestCase):
    def test_optional_review_before_pet_and_trip_guards(self):
        self.assertIn('if (@cz_pet_return$[0] != "") {', ENTRY)
        self.assertIn(':上次归队:告辞', ENTRY)
        self.assertIn('if (.@route == 2) goto L_Return;', ENTRY)
        self.assertIn('if (.@route != 1) close;', ENTRY)
        self.assertNotIn('getpetinfo', ENTRY + REVIEW)
        self.assertIn('if (cz_petexp_end) {', CLAIM)
        self.assertIn('if (.@pet <= 0)', DEPART)
        self.assertIn('if (.@bond < 250)', DEPART)
        self.assertIn('本次登录最近一次核实成功的领取', REVIEW)
        self.assertIn('getarraysize(@cz_pet_return$)', REVIEW)
        self.assertIn('mes @cz_pet_return$[.@i];', REVIEW)
        self.assertIn('cz_petexp_end ? "查看当前远征" : "重选出发方案"', REVIEW)
        self.assertRegex(REVIEW, r'!= 1\) close;\s*clear;\s*goto L_Plan;\s*$')
        self.assertIn('.@action = select("返回重选:确认派遣:暂不派遣");', DEPART)
        self.assertIn('if (.@action != 2) close;', DEPART)
        self.assertNotIn('@cz_pet_return', DEPART.replace(REVIEW, ''))

    def test_status_and_review_never_award_or_reconstruct(self):
        self.assertIn('callfunc("F_CzPetStatus")', COMMAND)
        self.assertIn('@cz_pet_return$[0] == "" ? "本次登录尚无核实成功的领取清单。"', COMMAND)
        self.assertIn('普隆德拉 (162,185)', COMMAND)
        self.assertNotRegex(ENTRY + REVIEW + COMMAND, r'\b(?:rand|countitem|getitem|delitem|Zeny|F_CzPick|F_CzGive|'
                            r'copyarray|deletearray|setarray|query_sql|attachrid|setd|cz_petexp_(?!end)\w+)\b|'
                            r'cz_petexp_end\s*=|@cz_pet_return\$\[.*?\]\s*=(?!=)')
        self.assertNotIn('@cz_pet_return', BEFORE + DRAW + FAILED)
        self.assertNotRegex(NPC + COMMAND, r'[$#.]@cz_pet_return|\b(?:attachrid|query_sql|getvar|setd)\b')

    def test_only_publish_after_all_deltas_match(self):
        ordered = ['.@name$ = cz_petexp_name$;', 'select("暂不领取:确认领取战利品")',
                   'cz_petexp_name$ != .@name$', '未更新清单', 'F_CzLootFits', '战利品仍在。']
        self.assertEqual(sorted(ordered, key=BEFORE.index), ordered)
        self.assertEqual(BEFORE.count('未更新清单'), 2)
        self.assertRegex(DRAW, r'countitem\(\.@item\[\.@p\]\) != \.@before \+ \.@n\) \{\s*'
                         r'\.@miss\+\+;\s*continue;\s*\}\s*\.@slot = inarray\(\.@item, \.@item\[\.@p\]\);\s*'
                         r'\.@qty\[\.@slot\] \+= \.@n;')
        self.assertIn('未能核实全部物品和金币', FAILED)
        self.assertIn('本次没有新清单，不重复发放', FAILED)
        self.assertRegex(FAILED, r'close;\s*$')
        self.assertIn('.@list$[0] = .@name$ + " · " + .@h + " 小时 · " + .@rolls + " 抽 · " + .@z + " 金币";', SAVE)
        self.assertIn('.@claimed = gettimetick(2);', SAVE)
        self.assertIn('gettimestr("%m-%d %H:%M", 16, .@claimed)', SAVE)
        self.assertIn('if (!.@qty[.@i]) continue;', SAVE)
        self.assertIn('getitemname(.@item[.@i]) + " #" + .@item[.@i] + " × " + .@qty[.@i]', SAVE)
        # A short replacement must not expose any tail of a previous eight-row list.
        self.assertRegex(SAVE, r'\.@qty\[\.@i\];\s*\}\s*deletearray @cz_pet_return\$\[0\];\s*'
                         r'copyarray @cz_pet_return\$\[0\], \.@list\$\[0\], getarraysize\(\.@list\$\);')
        self.assertEqual(SAVE.count('@cz_pet_return'), 2)
        self.assertNotRegex(SAVE, r'getpetinfo|cz_petexp_|countitem|rand\(|F_CzGive|F_CzPick|Zeny')

    def test_ids_and_repeated_draws(self):
        ids = list(map(int, re.search(r'setarray \.@item\[0\], ([\d, ]+);', BEFORE)[1].split(',')))
        self.assertEqual(ids, [537, 501, 502, 503, 645, 656, 984, 985, 603, 617])
        self.assertIn('setarray .@w[0], 200, 200, 150, 120, 80, 80, 20, 20, 6, 2;', BEFORE)
        # Mirror inarray's first matching index for repeated hits, including slot zero.
        for picks, expected in [([(0, 8)] * 8, [(537, 64)]),
                                ([(9, 1), (1, 3), (9, 1), (1, 8)], [(501, 11), (617, 2)]),
                                ([(4, 1)], [(645, 1)])]:
            qty = [0] * len(ids)
            for pos, amount in picks:
                qty[ids.index(ids[pos])] += amount
            self.assertEqual([(item, n) for item, n in zip(ids, qty) if n], expected)


if __name__ == '__main__':
    unittest.main()

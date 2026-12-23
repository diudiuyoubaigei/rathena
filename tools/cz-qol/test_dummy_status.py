#!/usr/bin/env python3
"""Offline NPC source contracts and synthetic display examples, not gameplay tests."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf-8')
DUMMY = SOURCE.split('-\tscript\tcz_dummy\t', 1)[1].split('\n}', 1)[0]
MENU, STATUS = SOURCE.split('::cz_dummy_info\t', 1)[1].split('\n}', 1)[0].split('L_Status:')


class DummyStatusTest(unittest.TestCase):
    def test_public_splits_stay_separate(self):
        self.assertIn('所有人的合计伤害，并非个人成绩', MENU)
        self.assertIn('小型 (160,170):中型 (163,170):大型 (166,170):我的属性、攻速与移速:个人计时打桩:离开', MENU)
        self.assertRegex(MENU, r'if \(\.@i == 3\)\s+goto L_Status;')
        for sec in (10, 30, 60):
            self.assertIn(f'if (.@secs <= {sec}) .d{sec}[.@i] = .dmg[.@i];', DUMMY)
            self.assertIn(f'.@secs >= {sec} ? callfunc("F_InsertComma", .d{sec}[.@i]) : "-"', DUMMY)
        self.assertNotRegex(STATUS, r'getvariableofnpc|setunitdata|getitem|Zeny|bonus_script|attachrid')

    def test_live_fields_and_units(self):
        self.assertIn('.@i < 8;', STATUS)
        self.assertIn('.@now[.@i] = cz_dummy_status(.@i);', STATUS)
        self.assertIn('setarray .@now[8], readparam(bAspd), readparam(bHit), readparam(bFlee);', STATUS)
        labels = ['力量', '敏捷', '体质', '智力', '灵巧', '幸运', '普攻间隔', '移速（直走）', '攻速 ASPD', '命中', '闪避']
        for i, label in enumerate(labels):
            self.assertIn(f'{label} " + .@value$[{i}]', STATUS)
        self.assertIn('.@value$[6] + " 毫秒"', STATUS)
        self.assertIn('.@value$[7] + " 毫秒/格"', STATUS)
        self.assertIn('毫秒数越小越快', STATUS)
        (DUMMY + MENU + STATUS).encode('gbk')

    def test_map_binding_is_self_only(self):
        source = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
        self.assertEqual(source.count('BUILDIN_DEF(cz_dummy_status,"i")'), 1)
        binding = source.split('BUILDIN_FUNC(cz_dummy_status)', 1)[1].split('\n}', 1)[0]
        self.assertIn('map_id2sd(st->rid)', binding)
        self.assertIn('script_getnum64(st, 2)', binding)
        self.assertIn('index < 0 || index >= 8', binding)
        self.assertIn('script_pushint(st, -1)', binding)
        self.assertIn('const auto& b = sd->battle_status;', binding)
        self.assertIn('b.str, b.agi, b.vit, b.int_, b.dex, b.luk, b.adelay, b.speed', binding)
        self.assertNotIn('st, 3', binding)
        self.assertIn('script_pushint(st, values[index])', binding)

    def test_session_snapshot(self):
        self.assertIn('.@compare = @cz_dummy_base[7] > 0;', STATUS)
        self.assertIn('if (.@action == 1) goto L_Status;', STATUS)
        self.assertRegex(STATUS, r'if \(\.@action == 2\) \{\s+copyarray @cz_dummy_base\[0\], \.@now\[0\], 11;')
        self.assertIn('deletearray @cz_dummy_base[0];', STATUS)
        self.assertNotIn('@cz_dummy_base', DUMMY + MENU)

    def test_delta_direction_and_format(self):
        self.assertIn('if (!.@compare || .@now[.@i] == @cz_dummy_base[.@i]) continue;', STATUS)
        self.assertIn('.@diff = .@now[.@i] - @cz_dummy_base[.@i];', STATUS)
        fmt = re.search(r'sprintf\("([^"]+)", @cz_dummy_base\[\.@i\], \.@now\[\.@i\], \.@diff\)', STATUS)[1]
        self.assertEqual(fmt % (150, 120, -30), '150→120(-30)')
        self.assertEqual(fmt % (0, 5, 5), '0→5(+5)')


if __name__ == '__main__':
    unittest.main()

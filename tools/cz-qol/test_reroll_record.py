#!/usr/bin/env python3
"""Offline reroll record source contracts and synthetic slot menus, not a script VM."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_services.txt').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE.split('::cz_reroll', 1)[1].split('\n}', 1)[0])
MENU, BODY = NPC.split('.@i = .@choice[.@pick];')
BEFORE, AFTER = BODY.split('if (select("取消（不扣费）:确认普通洗练") != 2) close;')
SETTLE, REVIEW = AFTER.split('L_Record:')
REVIEW, REST = REVIEW.split('L_Changed:')
FAIL, PREVIEW = REST.split('L_Preview:')


class RerollRecord(unittest.TestCase):
    def test_append_after_exit_even_when_unequipped(self):
        self.assertNotIn('close;', MENU.split('select(')[0])
        self.assertIn('.@choice[.@num] = .@i;', MENU)
        self.assertIn('.@menu$ += .@slotname$[.@i] + "：" + replacestr(getitemname(.@ids[.@i]), ":", "：") + ":";', MENU)
        self.assertIn('.@brief$ += .@slotname$[.@i] + " #" + .@ids[.@i] + ":";', MENU)
        self.assertRegex(MENU, r'if \(getstrlen\(\.@menu\$ \+ \.@tail\$\) >= 255\) \.@menu\$ = \.@brief\$;\s*'
                         r'\.@pick = select\(\.@menu\$ \+ \.@tail\$\) - 1;\s*'
                         r'if \(\.@pick == \.@num \+ 1\) goto L_Record;\s*'
                         r'if \(\.@pick < 0 \|\| \.@pick >= \.@num\) close;')
        names = re.findall(r'"([^"]+)"', re.search(r'setarray \.@slotname\$\[0\], (.*);', MENU)[1])
        self.assertEqual(names, '右手 左手 铠甲 披肩 鞋子 头饰（上） 左饰品 右饰品'.split())
        tail = re.search(r'\.@tail\$ = "([^"]+)";', MENU)[1]
        self.assertEqual(tail, '离开:上次普通洗练对照')
        # Every sparse equipment layout, including empty, with short and overlong names.
        for mask in range(1 << len(names)):
            slots = [name for i, name in enumerate(names) if mask & (1 << i)]
            brief = ''.join(name + ' #4294967295:' for name in slots) + tail
            for item in ('短:剑', ':' * 49):
                full = ''.join(name + '：' + item.replace(':', '：') + ':' for name in slots) + tail
                for encoding in ('gbk', 'utf-8'):
                    menu = brief if len(full.encode(encoding)) >= 255 else full
                    self.assertLess(len(menu.encode(encoding)), 255)
                    options = menu.split(':')
                    self.assertEqual(options[len(slots):], ['离开', '上次普通洗练对照'])
                    self.assertTrue(all(options[i].startswith(name) for i, name in enumerate(slots)))

    def test_only_verified_ordinary_success_replaces_record(self):
        self.assertIn('select(.@normal$ + ":保留属性试算（免费）:离开:可出属性（免费）")', BEFORE)
        self.assertIn('if (.@mode == 2) goto L_Preview;', BEFORE)
        order = ['callsub(L_Gear, .@slot, .@bit, .@item, .@uid$, .@type) != .@gear$',
                 'setrandomoption(', 'getequipuniqueid(.@slot) != .@uid$',
                 'ROA_ID) != .@newid[.@i]', 'ROA_VALUE) != .@newval[.@i]',
                 'ROA_PARAM)) goto L_Interrupted;', 'delitem .@stone, 1;',
                 'countitem(.@stone) != .@before - 1) goto L_Interrupted;',
                 '.@cash = Zeny;', 'Zeny -= .@fee;', 'if (Zeny != .@cash - .@fee)',
                 'goto L_NoRecord;', '.@record$[0] = .@title$;',
                 'copyarray @cz_reroll_record$[0], .@record$[0], 7;',
                 'specialeffect2 EF_REFINEOK;', 'goto L_ShowRecord;']
        pos = 0
        for token in order:
            pos = SETTLE.index(token, pos) + len(token)
        self.assertEqual(SETTLE.count('@cz_reroll_record'), 1)
        self.assertNotIn('@cz_reroll_record', MENU + BEFORE + FAIL + PREVIEW)
        self.assertRegex(FAIL, r'goto L_NoRecord;\s*L_Interrupted:\s*mes "[^"]+";\s*L_NoRecord:')
        self.assertIn('本次未更新对照。若有旧记录，那是此前成功的洗练。', FAIL)
        self.assertTrue(FAIL.rstrip().endswith('close;'))

    def test_five_pairs_use_checked_values_not_current_gear(self):
        self.assertIn('.@title$ = .@slotname$[.@i] + "：" + getitemname(.@item) + " #" + .@item;', BEFORE)
        self.assertIn('.@line$[.@i] = callsub(L_Line, .@i, .@id, .@val, .@param);', BEFORE)
        self.assertIn('"实付：" + callfunc("F_InsertComma", .@fee) + " Zeny 和 " + getitemname(.@stone) '
                      '+ " #" + .@stone + " 1 个。";', SETTLE)
        # Keep additions, removals and unchanged rolls, and overwrite missing rows with empty strings.
        self.assertRegex(SETTLE, r'for \(\.@i = 0; \.@i < 5; \.@i\+\+\) \{\s*'
                         r'if \(!\.@oid\[\.@i\] && !\.@newid\[\.@i\]\) continue;\s*'
                         r'\.@record\$\[2 \+ \.@i\] = \.@line\$\[\.@i\] \+ " → " \+ '
                         r'callsub\(L_Line, \.@i, \.@newid\[\.@i\], \.@newval\[\.@i\], 0\);\s*\}\s*'
                         r'copyarray @cz_reroll_record\$\[0\], \.@record\$\[0\], 7;')
        self.assertIn('if (@cz_reroll_record$[0] == "")', REVIEW)
        self.assertIn('本次登录还没有核实成功的普通洗练', REVIEW)
        self.assertIn('不代表当前同名装备，不能还原', REVIEW)
        self.assertIn('本角色本次登录最近一次成功', REVIEW)
        self.assertIn('mes @cz_reroll_record$[0];', REVIEW)
        self.assertIn('mes @cz_reroll_record$[1];', REVIEW)
        self.assertIn('for (.@i = 2; .@i < 7; .@i++)', REVIEW)
        self.assertIn('if (@cz_reroll_record$[.@i] != "") mes @cz_reroll_record$[.@i];', REVIEW)
        code = re.sub(r'"[^"]*"', '', REVIEW)
        self.assertEqual(set(re.findall(r'[A-Za-z_]\w*', code)),
                         {'clear', 'mes', 'if', 'cz_reroll_record', 'close', 'L_ShowRecord', 'for', 'i'})
        self.assertNotRegex(code, r'@cz_reroll_record\$\[.*?\]\s*=(?!=)')
        self.assertTrue(REVIEW.rstrip().endswith('close;'))


if __name__ == '__main__':
    unittest.main()

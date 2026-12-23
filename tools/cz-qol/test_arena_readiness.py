#!/usr/bin/env python3
"""Offline 1v1 readiness contracts. No NPC VM, server or player data."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_arena.txt').read_text(encoding='utf-8')
SCRIPT = re.sub(r'//.*', '', SOURCE)
MENU, REST = SCRIPT.split('L_Readiness:')
VIEW, REST = REST.split('OnInit:')
COMMAND, REST = REST.split('L_Accept:')
INFO, CHECKS = REST.split('L_Info:')[1].split('L_Safe:')
CHECKS, PAIR = CHECKS.split('L_PairOK:')


class ArenaReadiness(unittest.TestCase):
    def test_gbk_menu_and_fresh_return(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('约朋友备战:查询原生决斗:拒绝当前原生邀请:投降或退出原生决斗:规则和指令:离开:一对一出发核对', MENU)
        self.assertRegex(MENU, r'L_Menu:\s*\.@me = getcharid\(0\);\s*\.@i = inarray\(\.cid, \.@me\);')
        self.assertRegex(MENU, r'case 6: close;\s*case 7:\s*clear;\s*callsub L_Readiness;\s*'
                         r'if \(select\("返回原菜单:离开"\) != 1\) close;\s*clear;\s*goto L_Menu;')
        self.assertIn('if (inarray(.cid, .@me) >= 0)', VIEW)
        self.assertIn('你已有约战，请返回原菜单查看进度。', VIEW)

    def test_self_only_and_no_actions(self):
        self.assertIn('callsub(L_Here, getcharid(3), .@me, strcharinfo(0), 1)', VIEW)
        self.assertEqual(SCRIPT.count('strcharinfo(0), 1)'), 1)
        code = re.sub(r'"[^"]*"', '', VIEW + CHECKS)
        self.assertNotRegex(code, r'\b(?:input|atcommand|cz_arena_duel|attachrid|dispbottom|getpartymember|'
                            r'getpartyleader|getwaitingroomstate|warp|bg_join|bg_leave|set|setarray|setd|initnpctimer)\b')
        for line in code.splitlines():
            if re.search(r'(?<![=!<>])=(?!=)|\+\+|--', line) and not line.strip().startswith('for '):
                self.assertRegex(line, r'\.@\w+\$?\s*=')
        self.assertEqual(set(re.findall(r'callsub\((\w+)', VIEW)), {'L_Here', 'L_Safe', 'L_FreeSeat'})
        self.assertIn('用 @czarena 查原生房间和邀请', VIEW)
        query = COMMAND.split('if (!.@atcmd_numparameters) {')[1].split('} else if (.@atcmd_numparameters')[0]
        self.assertIn('callsub L_Info;', query)
        self.assertNotRegex(query, r'L_Clear|L_Accept|atcommand')
        self.assertEqual(re.findall(r'atcommand "([^"]+)"', INFO), ['@duel 0'])

    def test_same_eligibility_and_next_step(self):
        for check in ('callsub(L_FreeSeat)', 'callsub(L_Safe)', 'callsub(L_Here, getcharid(3)', '@cz_ar_next'):
            self.assertIn(check, MENU)
            self.assertIn(check, VIEW)
        self.assertIn('for (.@s = 0; .@s < 16 && .cid[.@s]; .@s += 2)', VIEW)
        self.assertIn('(.@wait + 999) / 1000', VIEW)
        self.assertIn('if (.@here && .@wait <= 0 && .@safe && .@slot < 16)', VIEW)
        self.assertIn('返回选“约朋友备战”', VIEW)
        self.assertIn('.@show = getarg(3, 0);', CHECKS)
        self.assertIn('.@x < 171 || .@x > 177 || .@y < 182 || .@y > 188', CHECKS)
        self.assertIn('.@busy = .@dead || .@bg || .@stall || .@chat;', CHECKS)
        self.assertIn('.@cooled = .@elapsed < 0 || .@elapsed >= .@interval;', CHECKS)
        self.assertIn('return !.@away && !.@busy && .@cooled;', CHECKS)
        for token in ('isloggedin(.@aid, .@cid)', 'isdead(.@aid)', 'getcharid(4, .@name$)', 'checkvending(.@name$)',
                      'checkchatting(.@name$)', 'getvar(PC_LAST_DUEL_TIME, .@cid)', 'getbattleflag("duel_time_interval")',
                      '先复活', '战场结束', '先收摊', '先离开聊天室', '还需约'):
            self.assertIn(token, CHECKS)
        self.assertEqual(PAIR.count('callsub(L_Here,'), 2)


if __name__ == '__main__':
    unittest.main()

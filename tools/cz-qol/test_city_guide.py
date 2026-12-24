#!/usr/bin/env python3
"""Offline source contracts for the Prontera guide; no script VM or live accounts."""
from pathlib import Path
import re
import unittest


RATHENA = Path(__file__).resolve().parents[2]
CZ = RATHENA / 'npc/custom/cz'
SOURCE = (CZ / 'cz_functions.txt').read_text(encoding='utf-8')
GUIDE = SOURCE.split('新玩法指南::cz_guide\t', 1)[1].split('\n}', 1)[0]
MAIN, BOOK = GUIDE.split('\nL_Commands:')


def cases(section):
    # Outer cases only: the original administrator's menu has its own nested switch.
    return {int(n): body.strip() for n, body in re.findall(
        r'^\tcase (\d+):(.*?)(?=^\t(?:case |default:|\}))', section, re.M | re.S)}


def commands(section):
    return set(re.findall(r'@([a-z][a-z0-9_]*)', ' '.join(re.findall(r'mes "([^"]*)";', section))))


TOP, PAGES = cases(MAIN), cases(BOOK)
FOLLOW = MAIN.split('\nL_Follow:', 1)[1]

# 逐条从 cz_*.txt 的 NPC 定义核实过的普隆德拉柜台，键为原顶栏菜单序号。
# 第二项是 npc.cpp 写入 npcname_db 的真实 exname（声明里 "显示名::唯一名" 的唯一名）。
DESKS = {
    1: ('一站式服务员', 'cz_service', 'prontera', 162, 189),
    2: ('洗练师', 'cz_reroll', 'prontera', 164, 189),
    3: ('卡片图鉴管理员', 'cz_album', 'prontera', 166, 189),
    4: ('点歌机', 'cz_jukebox', 'prontera', 168, 189),
    5: ('寻宝人', 'cz_treasure', 'prontera', 170, 189),
    6: ('宠物探险队长', 'cz_petexp', 'prontera', 162, 185),
    7: ('农场管理员', 'cz_farm', 'prontera', 164, 185),
    8: ('老饕', 'cz_cook', 'prontera', 166, 185),
    9: ('游戏厅老板', 'cz_games', 'prontera', 168, 185),
    10: ('木桩管理员', 'cz_dummy_info', 'prontera', 169, 170),
    16: ('冒险委托板', 'cz_board', 'prontera', 172, 185),
}
NO_DESK = (11, 12, 13, 14, 15)
VERIFIED_DESKS = {
    '一站式服务员': (162, 189),
    '洗练师': (164, 189),
    '卡片图鉴管理员': (166, 189),
    '点歌机': (168, 189),
    '寻宝人': (170, 189),
    '宠物探险队长': (162, 185),
    '农场管理员': (164, 185),
    '老饕': (166, 185),
    '游戏厅老板': (168, 185),
    '木桩管理员': (169, 170),
    '佣兵向导': (172, 189),
    '托管柜台': (176, 189),
    '家园接待员': (158, 189),
    '冒险委托板': (172, 185),
}


def flat(text):
    return ' '.join(text.split())


def follow_mapping():
    result = {}
    for index, body in TOP.items():
        match = re.search(
            r'\.@npc\$ = "([^"]*)";\s*\.@key\$ = "([^"]*)";\s*\.@loc\$ = "([^"]*)";\s*goto L_Follow;',
            body)
        result[index] = (match[1], match[2], match[3]) if match else None
    return result


class CityGuide(unittest.TestCase):
    def test_legacy_menu_indices_and_guard(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('prontera,160,189,4\tscript\t新玩法指南::cz_guide', SOURCE)
        # Keep the empty admin slot: select counts its index even when it is invisible.
        self.assertIn('一站式服务员:洗练师:卡片图鉴:点歌机:寻宝人:宠物远征:农场:料理与酿酒:游戏厅:伤害木桩:'
                      '钓鱼:采集与挖矿:世界首领:副本人数加成:离线修炼:节日活动:没事了:" + '
                      '(getgroupid() >= 99 ? "（管理员）活动控制" : "") + ":常用指令簿"', MAIN)
        self.assertEqual(list(TOP), list(range(1, 20)))
        self.assertTrue(TOP[17].endswith('close;'))
        self.assertTrue(TOP[18].startswith('if (getgroupid() < 99) close;'))
        self.assertEqual(GUIDE.count('donpcevent '), TOP[18].count('donpcevent '))
        self.assertEqual(TOP[19], 'goto L_Commands;')
        for index, hint in [(3, '设为研究目标'), (4, '@czradiooff'), (5, '@dig'), (6, '@petexp'),
                            (8, '自选套餐'), (9, '个人棋盘成绩册'), (10, '伤害对照'), (13, '@czbossmark'),
                            (14, '亲友选项出现时'), (15, '@rested'), (16, '@czseason')]:
            self.assertIn(hint, TOP[index])

    def test_short_pages_return_without_recursion(self):
        menu = re.search(r'\.@page = select\("([^"]+)"\);', BOOK)[1].split(':')
        self.assertEqual(menu[:4], ['成长委托', '生活图鉴', '战斗副本', '城内社交'])
        self.assertEqual(menu[-2:], ['返回指南', '离开'])
        for i, title in enumerate(menu[:-2], 1):
            self.assertTrue(PAGES[i].startswith(f'mes "[{title}]";'))
            self.assertLessEqual(PAGES[i].count('mes '), 7)
            self.assertTrue(PAGES[i].endswith('break;'))
        self.assertEqual(PAGES[len(menu) - 1], 'goto L_Guide;')
        self.assertIn('L_Guide:', MAIN)
        self.assertIn('default: close; } .@back = select("返回分类:返回指南:离开"); clear; '
                      'if (.@back == 1) goto L_Commands; if (.@back == 2) goto L_Guide; close;',
                      ' '.join(BOOK.split()))

    def test_manual_only_and_real_player_bindings(self):
        for hint in ('公共聊天框', '手动输入', '本人', '不加参数', '不会代发指令'):
            self.assertIn(hint, BOOK)
        # Only local menu choices and dialog flow; no command execution, events, rewards or writes.
        code = re.sub(r'"[^"]*"|\.@(?:page|back)\b', '', BOOK)
        self.assertFalse(set(re.findall(r'[a-zA-Z_@#$][\w$]*', code)) - {
            'mes', 'select', 'clear', 'switch', 'case', 'break', 'goto', 'L_Guide', 'L_Commands',
            'default', 'close', 'if'})
        bindings = set()
        for path in [*CZ.glob('cz_*.txt'), CZ.parent / 'battleground/bg_pvp.txt']:
            src = re.sub(r'//.*', '', path.read_text(encoding='utf-8'))
            bindings.update(re.findall(r'bindatcmd "(\w+)", strnpcinfo\(3\) \+ "::\w+", 0, 100;', src))
        listed = set().union(*(commands(page) for page in PAGES.values()))
        self.assertEqual(listed, bindings)
        self.assertEqual(commands(GUIDE), listed)
        self.assertEqual(commands(PAGES[1]), {'czorders', 'czseason', 'rested'})
        self.assertEqual(commands(PAGES[2]), {'cztrail', 'observe', 'petexp', 'treasure', 'dig'})
        self.assertEqual(commands(PAGES[3]), {'czinstance', 'czboss', 'czbossmark', 'czdummy', 'czmerc'})
        self.assertEqual(commands(PAGES[4]), {'czride', 'czrace', 'czletter', 'czrally', 'czfair'})

    def test_query_and_preview_parameters(self):
        intro = BOOK.split('.@page = select(', 1)[0]
        self.assertNotIn('除约战列出的用法外', intro)
        self.assertRegex(intro, r'@rested 试算[^"\n]*@czarena [^"\n]*不加参数')
        for section in (TOP[15], PAGES[1]):
            self.assertRegex(section, r'@rested 不加参数[^"\n]*本次登录[^"\n]*结算[^"\n]*不重复领取')
            self.assertRegex(section, r'@rested 8 [^"\n]*试算[^"\n]*不领取[^"\n]*1～48 的正整数')

    def test_desk_shortcuts_and_report_limits(self):
        for index, hints in [(1, ('出发前清点', '明细', '确认才扣费')),
                             (3, ('找未收录卡片', '最近 12 组足迹', '普通掉落来源', '交一张卡片',
                                  '只看未收录', '未收录不等于可交', '确认前不扣卡')),
                             (5, ('寻宝足迹', '还差几处', '已点亮但未集齐')),
                             (8, ('现在能点什么', '单点一份', '只看详情')),
                             (11, ('渔获册', '本地码头', '选饵', '确认抛竿才扣次'))]:
            for hint in hints:
                self.assertIn(hint, TOP[index])
        self.assertIn('可出属性（免费）', TOP[2])
        self.assertIn('权重不是单项概率', TOP[2])
        self.assertIn('周章预计经验', TOP[16])
        self.assertIn('只盖章', TOP[16])
        self.assertIn('单笔空间不足', PAGES[7])
        for section in (TOP[10], PAGES[3]):
            self.assertRegex(section, r'@czdummy [^"\n]*累计伤害')
            self.assertRegex(section, r'第 5 项[^"\n]*独立分段')
        for section in (TOP[13], PAGES[3]):
            self.assertRegex(section, r'@czboss [^"\n]*本次登录最近的击退现场[^"\n]*不代表奖励到账')

    def test_action_warnings_and_conditions(self):
        for cmd, effect in [('observe', '记录周围 6 格'), ('dig', '消耗藏宝图'), ('czbossmark', '同图'),
                            ('czradiooff', '不撤候播'), ('czbgexit', '退赛，算出局'),
                            ('czarena cancel', '取消备战'), ('czarena reject', '拒绝正式邀请'),
                            ('czarena accept', '20 秒内应战'), ('czarena leave', '退房')]:
            self.assertRegex(BOOK, rf'\[动作\][^"\n]*@{cmd} [^"\n]*{effect}')
        self.assertIn('@czarena 不加参数查', BOOK)
        self.assertIn('候场时直接离开聊天室', BOOK)

    def test_local_references_and_optional_desks(self):
        for hint in ('流派加点', '属性窗口', '亲自点「＋」', '装备衣柜', '本机参考', '手动换装',
                     '试穿常用搭配', '常用光效', '带齐原件', '标出集合旗', '亲友选项以实际开放为准',
                     '开放时，托管柜台', '本页比价', '仅比本页同款', '家园接待员（158,189）或 @czhome'):
            self.assertIn(hint, BOOK)


    def test_verified_prontera_desks_match_script_definitions(self):
        definitions = {}
        for path in CZ.glob('cz_*.txt'):
            for line in path.read_text(encoding='utf-8').splitlines():
                match = re.match(r'^(\w+),(\d+),(\d+),\d+\t(?:script|shop|npc)\t([^#\t,:]+)::\w+\t', line)
                if match:
                    definitions.setdefault(match[4], []).append((match[1], int(match[2]), int(match[3])))
        for name, (x, y) in VERIFIED_DESKS.items():
            self.assertEqual(definitions.get(name), [('prontera', x, y)], name)
        self.assertEqual(len(set(VERIFIED_DESKS.values())), len(VERIFIED_DESKS))

    def test_guide_pages_map_to_unique_real_desks_with_followup(self):
        mapping = follow_mapping()
        self.assertEqual(set(DESKS) | set(NO_DESK), set(range(1, 17)))
        for index, (name, key, mapname, x, y) in DESKS.items():
            self.assertEqual(mapname, 'prontera')
            self.assertEqual(mapping[index], (name, key, f'普隆德拉（{x},{y}）'), index)
            self.assertIn(name, VERIFIED_DESKS)
            self.assertNotEqual(key, name)
            self.assertIn(f'.@key$ = "{key}";', TOP[index])
        mapped_names = [mapping[i][0] for i in DESKS]
        self.assertEqual(len(mapped_names), len(set(mapped_names)))
        mapped_keys = [mapping[i][1] for i in DESKS]
        self.assertEqual(len(mapped_keys), len(set(mapped_keys)))
        mapped_coords = [VERIFIED_DESKS[name] for name in mapped_names]
        self.assertEqual(len(mapped_coords), len(set(mapped_coords)))
        for index in NO_DESK:
            npc, key, loc = mapping[index]
            self.assertEqual((npc, key), ('', ''))
            self.assertNotRegex(loc, r'\d+\s*[,，]\s*\d+')
        for index in (17, 18, 19):
            self.assertIsNone(mapping[index])
            self.assertNotIn('L_Follow', TOP[index])
        body = flat(FOLLOW)
        self.assertIn('if (.@npc$ == "") { mes .@loc$; .@pick = select("返回指南:离开"); '
                      'if (.@pick == 1) goto L_Guide; close; }', body)
        self.assertIn('.@pick = select("返回指南:在本人小地图标出" + .@npc$ + ":离开");', body)
        self.assertIn('if (.@pick == 1) goto L_Guide; if (.@pick != 2) close;', body)

    def test_mark_uses_live_npc_visibility_and_cross_map_text_only(self):
        self.assertEqual(MAIN.count('viewpoint'), 1)
        self.assertNotIn('viewpoint 2', GUIDE)
        self.assertNotIn('viewpointmap', GUIDE)
        self.assertNotIn('BL_NPC, "', FOLLOW)
        self.assertEqual(re.findall(r'getmapxy\([^)]*\)', FOLLOW),
                         ['getmapxy(.@nmap$, .@nx, .@ny, BL_NPC, .@key$)'])
        self.assertEqual(re.findall(r'isnpccloaked\([^)]*\)', FOLLOW), ['isnpccloaked(.@key$)'])
        self.assertNotRegex(FOLLOW, r'(?:getmapxy|isnpccloaked)\([^)]*\.@npc\$')
        self.assertEqual(re.findall(
            r'viewpoint\s+0\s*,\s*\.@nx\s*,\s*\.@ny\s*,\s*(\d+)\s*,\s*(0x[0-9A-Fa-f]+);',
            FOLLOW), [('221', '0xFFCC00')])
        pattern = (r'if \(getmapxy\(\.@nmap\$, \.@nx, \.@ny, BL_NPC, \.@key\$\) != 0\) \{(.*?)\} '
                   r'else if \(isnpccloaked\(\.@key\$\)\) \{(.*?)\} '
                   r'else if \(strcharinfo\(3\) != \.@nmap\$\) \{(.*?)\} '
                   r'else \{(.*?)\} next;')
        match = re.search(pattern, flat(FOLLOW))
        self.assertIsNotNone(match, flat(FOLLOW))
        missing, cloaked, cross, ok = match.groups()
        for branch in (missing, cloaked):
            self.assertIn('无法在小地图标出', branch)
            self.assertIn('+ .@loc$ +', branch)
            self.assertIn('重开指南查看', branch)
            self.assertNotIn('viewpoint', branch)
        self.assertIn('暂时找不到', missing)
        self.assertIn('没有对本人显示', cloaked)
        self.assertIn('无法在当前地图标出', cross)
        self.assertIn('+ .@nmap$ +', cross)
        self.assertIn('+ .@nx +', cross)
        self.assertIn('+ .@ny +', cross)
        self.assertNotIn('viewpoint', cross)
        self.assertIn('viewpoint 0, .@nx, .@ny, 221, 0xFFCC00;', ok)
        self.assertIn('约 15 秒', ok)
        self.assertIn('不是实时位置', ok)
        self.assertIn('不会自动传送', ok)
        order = ['getmapxy(.@nmap$, .@nx, .@ny, BL_NPC, .@key$)',
                 'isnpccloaked(.@key$)', 'strcharinfo(3) != .@nmap$',
                 'viewpoint 0, .@nx, .@ny, 221, 0xFFCC00;']
        positions = [FOLLOW.index(item) for item in order]
        self.assertEqual(positions, sorted(positions))
        used_elsewhere = set()
        for path in CZ.glob('cz_*.txt'):
            if path.name == 'cz_functions.txt':
                continue
            for point in re.findall(
                    r'viewpoint\s+\d+\s*,[^;\n]*?,\s*(\d+)\s*,\s*0x[0-9A-Fa-f]+',
                    path.read_text(encoding='utf-8')):
                used_elsewhere.add(int(point))
        self.assertNotIn(221, used_elsewhere)

    def test_unique_lookup_keys_match_npc_declarations(self):
        # npc.cpp: npc_parsename puts <Unique> (after "::") into exname, else exname=name;
        # npcname_db is keyed by exname and both script lookups call npc_name2id.
        npc_cpp = (RATHENA / 'src/map/npc.cpp').read_text(encoding='utf-8')
        script_cpp = (RATHENA / 'src/map/script.cpp').read_text(encoding='utf-8')
        self.assertRegex(npc_cpp, r'strdb_put\(\s*npcname_db\s*,\s*nd->exname\s*,\s*nd\s*\)')
        self.assertRegex(npc_cpp, r'safestrncpy\(\s*nd->exname\s*,\s*p\+2\s*,')
        self.assertRegex(npc_cpp, r'npc_name2id\(const char\* name\)\s*\{\s*'
                                  r'return \(npc_data \*\) strdb_get\(npcname_db, name\);')
        self.assertRegex(script_cpp, r'(?s)case BL_NPC:.*?nd = npc_name2id\(script_getstr\(st, 6\)\);')
        self.assertRegex(script_cpp, r'(?s)BUILDIN_FUNC\(isnpccloaked\).*?'
                                     r'npc_name2id\(script_getstr\(st, 2\)\)')

        declarations = {}
        for path in sorted((RATHENA / 'npc').rglob('*.txt')):
            for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
                match = re.match(
                    r'^(?!function\t)[^\t#]*\t(?:script|shop|npc)\t([^\t#,:]+)(?:::([A-Za-z0-9_]+))?\t',
                    line)
                if not match:
                    continue
                display, unique = match[1], match[2]
                exname = unique or display
                declarations.setdefault(display, []).append((exname, unique is not None, path.name))
        mapping = follow_mapping()
        for index, (name, key, _mapname, _x, _y) in DESKS.items():
            found = declarations.get(name, [])
            self.assertEqual(len(found), 1, (name, found))
            exname, has_unique, filename = found[0]
            self.assertTrue(has_unique, (name, filename))
            self.assertEqual(exname, key, (name, filename))
            self.assertNotEqual(exname, name, name)
            self.assertEqual(mapping[index][0], name)
            self.assertEqual(mapping[index][1], exname)
            self.assertIn(f'.@key$ = "{exname}";', TOP[index])

    def test_followup_has_no_chat_execution_movement_rewards_or_admin_changes(self):
        code = re.sub(r'//[^\n]*', '', FOLLOW)
        code = re.sub(r'"[^"]*"', '', code)
        code = re.sub(r'0x[0-9A-Fa-f]+|\d+', '', code)
        code = re.sub(r'\.@(?:npc|key|loc|pick|nmap|nx|ny)\b\$?', '', code)
        tokens = set(re.findall(r'[a-zA-Z_@#$][\w$]*', code))
        self.assertEqual(tokens - {'mes', 'clear', 'select', 'if', 'else', 'goto', 'L_Guide',
                                   'close', 'next', 'getmapxy', 'BL_NPC', 'isnpccloaked',
                                   'strcharinfo', 'viewpoint'}, set())
        self.assertEqual(commands(FOLLOW), set())
        self.assertNotIn('donpcevent', FOLLOW)
        self.assertNotIn('getgroupid', FOLLOW)
        self.assertEqual(GUIDE.count('donpcevent '), 4)
        self.assertEqual(TOP[18].count('donpcevent '), 4)
        self.assertTrue(TOP[18].startswith('if (getgroupid() < 99) close;'))
        for label in ('cz_worldboss::OnClock2030', 'cz_battle_royale::OnOpen',
                      'cz_battle_royale::OnStart', 'cz_holiday::OnClock0000'):
            self.assertIn(label, TOP[18])

    def test_city_guide_sync_reminders(self):
        # Quote/confirm, arena wait, market 30s window, and single-plot farm confirm.
        self.assertRegex(TOP[1], r'报价会列办理后余额或差额[^"\n]*'
                                r'确认时会重核具体目标[^"\n]*变化则不扣费')
        self.assertRegex(PAGES[5], r'在 NPC 处等待可看真实剩余秒数[^"\n]*'
                                   r'过期或信息变化不会代你继续应邀[^"\n]*不自动退房')
        self.assertRegex(PAGES[7], r'托管订单页、本页比价和读取订单后的交易预览，30 秒自最近一次查询起计时[^"\n]*'
                                   r'新发布在预览前重新查询并从那时起算')
        self.assertRegex(TOP[7], r'播种前会先确认单块种子费和当前余额，'
                                 r'确认后只种选中的一块[^"\n]*不扣款')
        self.assertIn('浇过水的地收成更好。', TOP[7])
        self.assertEqual(PAGES[5].encode('gbk').decode('gbk'), PAGES[5])
        self.assertEqual(PAGES[7].encode('gbk').decode('gbk'), PAGES[7])
        # Reroll price quote and farm growth ranges match the live script wording.
        self.assertRegex(TOP[2], r'普通洗练和保留属性免费试算[^"\n]*办理后的金币余款或缺口[^"\n]*'
                                 r'矿石剩余或缺口[^"\n]*普通洗练不足时不能进入确认[^"\n]*不扣费')
        self.assertRegex(TOP[7], r'生长中的地块[^"\n]*已浇或未浇[^"\n]*原始范围[^"\n]*'
                                 r'当前预计区间[^"\n]*成熟前浇一次水后的预计区间[^"\n]*'
                                 r'实际数量以收获时为准[^"\n]*不显示固定随机值[^"\n]*缺作物资料时不给区间')
        self.assertEqual(TOP[2].encode('gbk').decode('gbk'), TOP[2])
        self.assertEqual(TOP[7].encode('gbk').decode('gbk'), TOP[7])


if __name__ == '__main__':
    unittest.main()

#!/usr/bin/env python3
"""Offline checks for Old Glast Heim's literal monster display arguments."""
from collections import Counter
from pathlib import Path
import re
import unittest


SCRIPT = Path(__file__).resolve().parents[2] / 'npc/re/instances/OldGlastHeim.txt'


class OghDisplayNames(unittest.TestCase):
    def test_spawn_names(self):
        text = SCRIPT.read_text(encoding='utf-8')
        rows = re.findall(r'^\s*(monster|areamonster)\s+(.+?);', text, re.M)
        self.assertEqual(Counter(cmd for cmd, _ in rows), {'monster': 100, 'areamonster': 22})
        names = Counter()
        for cmd, args in rows:
            # OGH coordinates are simple expressions without nested commas.
            pos = 3 if cmd == 'monster' else 5
            literal, mob = (arg.strip() for arg in args.split(',')[pos:pos + 2])
            self.assertRegex(literal, r'^"[^"]+"$')
            name = literal[1:-1]
            self.assertRegex(name, r'^[\u4e00-\u9fff]+$')
            self.assertEqual(name.encode('gbk').decode('gbk'), name)
            self.assertLessEqual(max(len(name.encode(codec)) for codec in ('gbk', 'utf-8')), 23)
            names[int(mob), name] += 1
        self.assertEqual(names, {
            (2464, '腐败的管家'): 2, (2464, '腐烂的铁匠'): 2, (2465, '堕落的修道士'): 1,
            (2466, '痛苦的侍从长'): 2, (2466, '暴怒的精炼师'): 2, (2467, '蛆虫'): 2,
            (2468, '饥饿的近卫兵'): 1, (2468, '腐败的近卫兵'): 12,
            (2469, '暴怒的弓箭手'): 1, (2469, '徘徊的弓箭手'): 12, (2469, '死亡弓箭手'): 1,
            (2470, '深渊骑士'): 22, (2470, '堕落的深渊骑士'): 10,
            (2471, '卡利斯格骑士'): 24, (2471, '痛苦的卡利斯格'): 11, (2472, '血腥骑士'): 12,
            (2473, '第一破坏指挥官'): 1, (2474, '第二破坏指挥官'): 1,
            (2475, '堕落之魂'): 1, (2476, '阿姆达莱斯'): 1, (2337, '破坏之焰'): 1,
        })


if __name__ == '__main__':
    unittest.main()

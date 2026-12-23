#!/usr/bin/env python3
"""Offline checks for the Ghost Palace monster display arguments."""
from collections import Counter
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


class PalaceDisplayNames(unittest.TestCase):
    def test_spawn_names(self):
        script = (ROOT / 'npc/re/instances/GhostPalace.txt').read_text(encoding='utf-8')
        names = json.loads((ROOT / 'tools/cz-i18n/data/mob_zh.json').read_text(encoding='utf-8'))
        rows = re.findall(r'''^\s*monster 'map_spa\$,\d+,\d+, *"([^"]+)" *,(\d+),1, ''', script, re.M)
        self.assertEqual(len(rows), len(re.findall(r'^\s*monster\b', script, re.M)))
        self.assertEqual(Counter(int(mid) for _, mid in rows), {
            2948: 4, 2949: 8, 2950: 3, 2951: 4, 2952: 3, 2953: 18, 2954: 18,
            2955: 11, 2956: 5, 2957: 5, 2958: 3, 2959: 1, 2961: 1,
        })
        for name, mid in set(rows):
            self.assertEqual(name, names[mid], mid)
            self.assertRegex(name, r'[\u4e00-\u9fff]')
            encoded = name.encode('gbk')
            self.assertEqual(encoded.decode('gbk'), name)
            self.assertLessEqual(len(encoded), 23)  # NAME_LENGTH - 1


if __name__ == '__main__':
    unittest.main()

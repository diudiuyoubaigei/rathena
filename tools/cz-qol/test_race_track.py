#!/usr/bin/env python3
"""The race track's geometry: the gates in cz_mount.txt against the map and the pace in cz_ride.hpp."""
import re
import struct
import unittest
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_mount.txt').read_text(encoding='utf-8')
PACE = int(re.search(r'pace = (\d+);', (ROOT / 'src/map/cz_ride.hpp').read_text(encoding='utf-8'))[1])
FLOOR = int(re.search(r'\.@fair = \.@ms >= (\d+);', SOURCE)[1])
START = 168


def numbers(name):
    return [int(n) for n in re.search(r'setarray \$@cz_rc_' + name + r'\[1\], ([^;]+);', SOURCE)[1].split(',')]


def cells(name):
    data = (ROOT / 'db/map_cache.dat').read_bytes()
    at = 8
    while at < len(data):
        key, width, height, size = struct.unpack_from('<12shhi', data, at)
        at += 20
        if key.split(b'\0')[0].decode() == name:
            return width, zlib.decompress(data[at:at + size])
        at += size


class RaceTrack(unittest.TestCase):
    def setUp(self):
        found = re.findall(r'^prt_mk,(\d+),(\d+),0\tscript\t#cz_gate(\d)\tHIDDEN_WARP_NPC,(\d+),(\d+),', SOURCE, re.M)
        self.gates = {}
        for x, y, i, xs, ys in (map(int, row) for row in found):
            self.gates[i] = (x - xs, x + xs, y - ys, y + ys)
        self.assertEqual(sorted(self.gates), [1, 2, 3, 4, 5])
        self.width, self.ground = cells('prt_mk')

    def open(self, x, y):
        return self.ground[x + y * self.width] in (0, 3)

    def test_gates_are_apart_and_block_the_road(self):
        boxes = list(self.gates.values())
        for i, a in enumerate(boxes):
            self.assertFalse(a[0] <= START <= a[1], 'the grid is not inside a gate')
            for b in boxes[i + 1:]:
                self.assertTrue(a[1] < b[0] or b[1] < a[0] or a[3] < b[2] or b[3] < a[2])
        left, right, low, high = self.gates[5]
        # Nobody can pass south of the finish without touching it
        self.assertFalse(any(self.open(x, y) for x in range(left, right + 1) for y in range(low - 1)))
        self.assertGreaterEqual(high, 60)

    def test_flags_stand_in_their_gates(self):
        for i, (x, y) in enumerate(zip(numbers('flagx'), numbers('flagy')), 1):
            left, right, low, high = self.gates[i]
            self.assertTrue(left <= x <= right and low <= y <= high)
            self.assertTrue(self.open(x, y))

    def test_shortest_lap_is_not_called_cheating(self):
        g = self.gates
        cells_needed = (g[1][0] - START) + (g[2][2] - g[1][3]) + (g[2][0] - g[3][1]) + (g[3][2] - g[4][3]) + (g[5][0] - g[4][1])
        best = cells_needed * PACE
        self.assertLess(FLOOR, best)
        self.assertGreater(FLOOR, best * 0.95)


if __name__ == '__main__':
    unittest.main()

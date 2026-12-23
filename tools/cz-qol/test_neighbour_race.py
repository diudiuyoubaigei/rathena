#!/usr/bin/env python3
"""Offline NPC source checks and exhaustive five-leg scoring model; no server needed."""
import itertools
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_neighbours.txt').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE.split('居民NPC阿岚::', 1)[0])
JOIN = NPC.split('L_Race:')[1].split('L_Pace:')[0]
PLAY = NPC.split('L_Pace:')[1].split('L_Expired:')[0]
CLOCK = NPC.split('OnTimer1000:')[1].split('OnPass:')[0]


def values(name):
    data = re.search(r'setarray \.' + name + r'\[\d+\], ([\d, ]+);', NPC).group(1)
    return tuple(map(int, data.split(',')))


def run(track, moves, bonus):
    power, steps, missed = 2, 0, False
    for road, action in zip(track, moves):
        steps += 10
        if not action:
            if missed:
                return None
        elif action == 4:
            power = min(2, power + 1)
            steps += 1
        elif not power:
            return None  # not offered by the menu
        else:
            power -= 1
            steps += bonus[road - 1] if road == action else 0
        missed = not action
    return steps


class NeighbourRace(unittest.TestCase):
    def test_encoding_labels_and_scope(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        labels = re.findall(r'^(\w+):', NPC, re.M)
        self.assertEqual(len(labels), len(set(labels)))
        for target in re.findall(r'\b(?:goto |callsub[ (])([LS]_\w+)', NPC):
            self.assertIn(target, labels)
        self.assertNotRegex(JOIN + PLAY + CLOCK, r'\b(?:rand|attachrid|atcommand|warp|sc_start|setunitdata|'
                            r'getitem|delitem|Zeny|setdragon|setriding|heal|kill|unitkill|sleep2?)\b')
        self.assertIn('addtimer 500, "cz_neighbours::OnPass";', NPC)
        self.assertIn('if (@cz_nb_step || inarray(.aid, .@aid) >= 0)', NPC)

    def test_menu_guards_after_selection(self):
        submit = JOIN.split('select(')[-1].split('initnpctimer;')[0]
        for guard in ('.@heat != .heat', '.leg', '.n >= 4', '.@now >= .until', '@cz_nb_step',
                      'inarray(.aid, .@aid)', 'inarray(.cid, .@cid)', 'callsub(S_Here,'):
            self.assertIn(guard, submit)
        commit = PLAY.split('select(')[-1].split('callsub S_Drop')[0]
        for guard in ('.@heat != .heat', '.@leg != .leg', '.@ticket != .ticket[.@i]',
                      '.@cid != .cid[.@i]', '.@aid != .aid[.@i]', 'gettimetick(0) >= .until', 'callsub(S_Here,'):
            self.assertIn(guard, commit)
        self.assertIn('if (!.leg || .move[.@i]', PLAY)
        self.assertIn('.@pick != 4 && !.power[.@i]', PLAY)
        self.assertNotIn('.steps[.@i] +=', PLAY)

    def test_shared_clock_and_exit(self):
        self.assertIn('.until = .start + 30000;', JOIN)
        self.assertIn('.until = .@now + 12000;', CLOCK)
        self.assertIn('.@now - .start >= 100000', CLOCK)
        self.assertIn('if (.n < 2)', CLOCK)
        self.assertIn('.leg && .n < 2', CLOCK)
        self.assertIn('!.move[.@i] && .miss[.@i]', CLOCK)
        self.assertIn('OnPCLogoutEvent:', NPC)
        here = CLOCK.split('S_Here:')[1].split('S_Tell:')[0]
        self.assertLess(here.index('if (!isloggedin(.@a, .@c)) return 0;'), here.index('isdead(.@a)'))
        self.assertIn('getvar(@cz_nb_ticket, .@c) == getarg(2)', here)
        self.assertLess(CLOCK.index('!callsub(S_Here,'), CLOCK.index('callsub S_Scores;'))
        reset = CLOCK.split('S_Reset:')[1]
        for field in ('aid', 'cid', 'ticket', 'steps', 'move', 'miss', 'power'):
            self.assertIn(f'deletearray .{field};', reset)
        self.assertIn('stopnpctimer;', reset)
        self.assertIn('.heat++;', reset)

    def test_equal_ceiling_and_meaningful_choices(self):
        pattern, bonus = values('pattern'), values('bonus')
        self.assertEqual(len(pattern), 5)
        for rule in ('.steps[.@i] += 10;', '.steps[.@i]++;', 'min(2, .power[.@i] + 1)',
                     '.power[.@i]--;', 'if (.@act == .@road) .steps[.@i] += .bonus[.@road];'):
            self.assertIn(rule, CLOCK)
        for start in range(5):
            track = pattern[start:] + pattern[:start]
            scores = (run(track, m, bonus) for m in itertools.product(range(5), repeat=5))
            self.assertEqual(max(s for s in scores if s is not None), 68)
            self.assertEqual(run(track, (4, 4, 4, 4, 4), bonus), 55)
            self.assertEqual(run(track, (4, 0, 4, 0, 4), bonus), 53)
            self.assertIsNone(run(track, (4, 4, 4, 0, 0), bonus))

    def test_ties_and_records_only_at_finish(self):
        scores = CLOCK.split('S_Scores:')[1].split('S_Drop:')[0]
        self.assertIn('if (.steps[.@j] > .steps[.@i]) .@rank++;', scores)
        self.assertIn('if (.steps[.@j] == .steps[.@i]) .@tie = 1;', scores)
        self.assertLess(scores.index('if (.leg < 5)'), scores.index('set cz_nb_last$,'))
        self.assertIn('if (.steps[.@i] > getvar(cz_nb_pbest, .@c))', scores)
        self.assertIn('set cz_nb_pbest, .steps[.@i], .@c;', scores)


if __name__ == '__main__':
    unittest.main()

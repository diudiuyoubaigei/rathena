#!/usr/bin/env python3
"""Resident script contracts and a small scenario oracle, not a running NPC VM."""
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_neighbours.txt').read_text(encoding='utf8')
AHE, OTHER = SOURCE.split('居民NPC阿岚::cz_nb_turn', 1)
ALAN, LETTERS = OTHER.split('F_CzNbLetterBook\t{', 1)
BOOK, DIALOG = LETTERS.split('F_CzNbLetter\t{', 1)
DIALOG, FEED = DIALOG.split('function\tscript\tF_CzNbFeed', 1)
ALAN, FINALE = ALAN.split('F_CzNbPhotoOpen\t{', 1)
UNLOCK, FINALE = FINALE.split('F_CzNbPhotoHint\t{', 1)
HINT, PHOTO = FINALE.split('F_CzNbPhoto\t{', 1)
STORY, PHOTO_CHECK = PHOTO.split('S_PhotoCheck:', 1)
PHOTO_GUARD = 'callsub S_PhotoCheck, .@aid, .@cid, .@guest, .@step, .@who;'
FLOW, CHECK = DIALOG.split('S_LetterCheck:', 1)
QUERY = AHE.split('OnLetter:', 1)[1].split('OnTimer1000:', 1)[0]
GUARD = 'callsub S_LetterCheck, .@aid, .@cid, .@id, .@step, .@alan;'


def phrases(code, field):
    body = code.split('setarray .@' + field + '$[1],', 1)[1].split(';', 1)[0]
    return re.findall(r'"([^"\n]+)"', body)


TITLES = phrases(BOOK, 'title')


def act(state, speaker, action, date, *, choice=0, confirm=True, snapshot=None, here=True):
    """Independent expectations for the persistent tuple (story, step, first dates)."""
    story, step, stamps = state
    if not here or not confirm or (snapshot is not None and snapshot != (story, step)):
        return state
    if action == 'drop':
        return 0, 0, stamps
    valid = 1 <= story <= len(stamps)
    if (story, step, speaker, action) == (0, 0, '禾', 'take') and 1 <= choice <= len(stamps):
        return choice, 1, stamps
    if valid and (step, speaker, action) == (1, '岚', 'relay'):
        return story, 2, stamps
    if valid and (step, speaker, action) == (2, '禾', 'finish'):
        saved = list(stamps)
        saved[story-1] = saved[story-1] or date
        return 0, 0, tuple(saved)
    return state


def photo(state, who, choice=0, *, snapshot=None, ready=True, confirm=True):
    """Expected guest/step/collected poses. 0=禾, 1..3=animals, 4=岚; -1 at 禾 cancels."""
    guest, step, endings = state
    if not ready or not confirm or (snapshot is not None and snapshot != (guest, step)):
        return state
    if who == 0 and choice == -1:
        return 0, 0, endings
    if (guest, step, who) == (0, 0, 0) and 1 <= choice <= 3:
        return choice, 1, endings
    if not 1 <= guest <= 3:
        return state
    if step == 1 and who == guest:
        return guest, 2, endings
    if step == 2 and who == 4 and choice in (1, 2):
        return guest, 2 + choice, endings
    if step in (3, 4) and who == 0:
        saved = list(endings)
        saved[guest-1] |= step - 2
        return 0, 0, tuple(saved)
    return state


class NeighbourLetters(unittest.TestCase):
    def test_handoff_and_old_priority(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        menu = re.search(r'switch \(select\("(坐骑册[^"]+)"\)\)', AHE)[1].split(':')
        self.assertEqual(menu[4:], ['单人赛道练习', '南门口信', '告辞'])
        self.assertNotIn('replacestr(', AHE)
        self.assertIn('case 6:\n\t\tcallfunc "F_CzNbLetter", .@aid, .@cid;', AHE)
        self.assertLess(ALAN.index('if (@cz_nb_step)'), ALAN.index('if (cz_nb_letter || cz_nb_letter_step)'))
        self.assertIn('select("只问路:南门口信") == 2', ALAN)
        self.assertEqual(ALAN.count('callfunc "F_CzNbLetter", .@aid, .@cid;'), 1)
        self.assertIn('strnpcinfo(3) == "cz_nb_turn"', FLOW)
        self.assertIn('if (.@alan) close;', FLOW)

    def test_three_distinct_conversations_and_read_only_replay(self):
        self.assertEqual(TITLES, ['草帽里的苹果', '少了一声的铃', '朝天的路牌'])
        for name in ('ask', 'reply', 'end'):
            self.assertEqual(len(set(phrases(FLOW, name))), 3)
        self.assertIn('if (cz_nb_letter_date[.@story]) {', FLOW)
        self.assertIn('select("取消:翻阅完整故事:重新捎信")', FLOW)
        replay = FLOW.split('if (.@again == 2) {', 1)[1].split('\n\t}', 1)[0]
        self.assertLess(replay.index('if (!cz_nb_letter_date[.@story]) close;'), replay.index('.@reply$[.@story]'))
        self.assertIn('.@end$[.@story]', replay)
        self.assertTrue(replay.strip().endswith('close;'))
        self.assertIn('if (.@op == 3) close;', FLOW)
        self.assertNotRegex(replay, r'cz_nb_letter\w*(?:\[.*?\])?\s*=')
        self.assertNotRegex(DIALOG + BOOK, r'\b(?:Zeny|getitem|delitem|setd|warp|getitembound|attachrid|getexp2?|query_sql)\b')

    def test_no_args_personal_read_only_book(self):
        self.assertIn('bindatcmd "czletter", strnpcinfo(3) + "::OnLetter", 0, 100;', AHE)
        self.assertIn('if (charat(.@atcmd_command$, 0) != "@") end;', QUERY)
        self.assertRegex(QUERY, r'if \(\.@atcmd_numparameters\) \{[^}]*end;\s*\}\s*callfunc "F_CzNbLetterBook", 0;')
        self.assertIn('if (.@stamp) .@count++;', BOOK)
        self.assertIn('cz_nb_letter_date[.@i]', BOOK)
        self.assertEqual(BOOK.count('dispbottom '), 2)
        self.assertIn('仍缺：', BOOK)
        self.assertLess(BOOK.index(' .@id > 3'), BOOK.index('.@title$[.@id]'))
        self.assertNotRegex(BOOK + QUERY, r'cz_nb_letter\w*(?:\[.*?\])?\s*=|\b(?:announce|setd|attachrid|F_CzDailyLeft)\b')

    def test_confirm_each_write_and_snapshot(self):
        for label, write in [('保留进度:确认放弃本次口信', 'cz_nb_letter = cz_nb_letter_step = 0;'),
                             ('取消:替阿禾捎这封口信', 'cz_nb_letter = .@story;'),
                             ('稍后再来:记下答复，亲自带回', 'cz_nb_letter_step = 2;'),
                             ('稍后再来:确认交差', 'if (!cz_nb_letter_date[.@story]) cz_nb_letter_date[.@story] = gettime(DT_YYYYMMDD);')]:
            branch = FLOW.split('if (select("' + label + '") != 2) close;', 1)[1].strip()
            self.assertTrue(branch.startswith(GUARD), label)
            self.assertTrue(branch[len(GUARD):].strip().startswith(write), label)
        self.assertEqual(FLOW.count(GUARD), 6)
        self.assertEqual(FLOW.count('cz_nb_letter = cz_nb_letter_step = 0;'), 2)
        self.assertIn('cz_nb_letter = .@story;\n\t\tcz_nb_letter_step = 1;', FLOW)
        self.assertIn('if (.@story < 1 || .@story > 3) close;', FLOW)
        self.assertIn('if (!.@valid || .@op < 3 || .@op > 4) close;', FLOW)
        self.assertEqual(FLOW.count('if (.@alan && .@step == 1)'), 2)
        self.assertEqual(FLOW.count('if (!.@alan && .@step == 2)'), 2)
        self.assertEqual(len(re.findall(r'cz_nb_letter_date\[[^]]+\]\s*=', SOURCE)), 1)

    def test_identity_proximity_and_both_race_seats(self):
        for guard in ['.@a != getcharid(3)', '.@c != getcharid(0)', '!isloggedin(.@a, .@c)', 'isdead()',
                      'getmapxy(.@map$, .@x, .@y, BL_PC)', '.@map$ != "prontera"', '@cz_nb_step',
                      'cz_nb_letter != getarg(2)', 'cz_nb_letter_step != getarg(3)',
                      'inarray(getvariableofnpc(.aid, "cz_neighbours"), .@a) >= 0',
                      'inarray(getvariableofnpc(.cid, "cz_neighbours"), .@c) >= 0']:
            self.assertIn(guard, CHECK)
        for x, y, person in re.findall(r'prontera,(\d+),(\d+),4\tscript\t居民NPC[^:]+::(\w+)', SOURCE):
            self.assertIn(f'strnpcinfo(3) == "{person}" && distance(.@x,.@y,{x},{y}) <= 3) return;', CHECK)
        self.assertEqual(CHECK.count(') return;'), 2)
        self.assertIn('L_LetterExpired:', CHECK)

    def test_cross_day_replay_and_abandon(self):
        state = (0, 0, (0, 0, 0))
        for i in (3, 1, 2, 3):
            start = act(state, '禾', 'take', 20261231, choice=i)
            self.assertEqual(start[:2], (i, 1))
            answered = act(start, '岚', 'relay', 20270101)
            self.assertEqual(answered[:2], (i, 2))
            for pending in (start, answered):
                self.assertEqual(act(pending, '禾', 'drop', 0, confirm=False), pending)
                self.assertEqual(act(pending, '禾', 'drop', 0), state)
            state = act(answered, '禾', 'finish', 20270102 if all(state[2]) else 20270101)
        self.assertEqual(state, (0, 0, (20270101,)*3))

    def test_invalid_wrong_person_stale_or_cancelled(self):
        for i in (0, -1, 4, 255):
            corrupt = (i, 1, (0, 0, 0))
            self.assertEqual(act(corrupt, '岚', 'relay', 0), corrupt)
            self.assertEqual(act(corrupt, '禾', 'drop', 0)[:2], (0, 0))
        for stage, person, action in [(0, '禾', 'take'), (1, '岚', 'relay'), (2, '禾', 'finish')]:
            state = (int(bool(stage)), stage, (0, 0, 0))
            for rejected in ({'here': False}, {'snapshot': (3, 1)}, {'confirm': False}):
                self.assertEqual(act(state, person, action, 20270101, choice=1, **rejected), state)
            self.assertEqual(act(state, '禾' if person == '岚' else '岚', action, 20270101, choice=1), state)


class SouthGatePhoto(unittest.TestCase):
    def test_unlock_and_resident_priority(self):
        self.assertIn('return !cz_nb_letter && !cz_nb_letter_step && cz_nb_letter_date[1] > 0 && '
                      'cz_nb_letter_date[2] > 0 && cz_nb_letter_date[3] > 0;', ' '.join(UNLOCK.split()))
        self.assertIn('.@open = callfunc("F_CzNbPhotoOpen");', FLOW)
        self.assertIn('if (.@open) .@list$ += ":终章：南门合照";', FLOW)
        self.assertLess(FLOW.index('.@phase = cz_nb_photo_step;'), FLOW.index('select("取消" + .@list$)'))
        self.assertLess(FLOW.index('if (.@open && .@story == 4)'), FLOW.index('if (.@story < 1 || .@story > 3)'))
        self.assertIn('callfunc "F_CzNbPhoto", .@aid, .@cid, .@guest, .@phase, 0;', FLOW)
        self.assertLess(ALAN.index('select("只问路:南门口信")'), ALAN.index('else if (cz_nb_photo_step == 2'))
        self.assertIn('select("只问路:南门合照") == 2', ALAN)
        self.assertIn('callfunc "F_CzNbPhoto", .@aid, .@cid, .@guest, 2, 4;', ALAN)
        self.assertIn('if (.@who != 4 || .@step != 2) close;', STORY)
        self.assertIn('if (.@who == .@guest && .@step == 1)', STORY)

    def test_invite_only_the_chosen_animal_before_feed_or_cooldown(self):
        offer, original = FEED.split('if (!cz_nb_seen[.@i])', 1)
        self.assertIn('if (cz_nb_photo == .@i && cz_nb_photo_step == 1 && callfunc("F_CzNbPhotoOpen"))', offer)
        self.assertIn('select("照常拜访（喂食或应援）:南门合照，请它赴约") == 2', offer)
        self.assertRegex(offer, r'callfunc "F_CzNbPhoto", [.]@aid, [.]@cid, [.]@i, 1, [.]@i;\s+end;')
        self.assertNotRegex(offer, r'cz_nb_(?:seen|next|bond|mate)|delitem')
        for old in ('select("喂一份:只看一看") != 1', 'delitem .@food, 1;', 'cz_nb_bond[.@i]++;',
                    'cz_nb_next[.@i] = gettimetick(2) + 60;', 'select("选为我的应援伙伴:先不换") == 1'):
            self.assertIn(old, original)
        self.assertEqual(original.count('callfunc "F_CzNbFeed",'), 3)
        for i, (name, food) in enumerate(zip(phrases(STORY, 'name'), (512, 515, 513)), 1):
            self.assertIn(f'callfunc "F_CzNbFeed", {i}, "{name}", {food},', original)

    def test_recheck_identity_seats_and_five_exact_stops(self):
        for guard in ('.@a != getcharid(3)', '.@c != getcharid(0)', '!isloggedin(.@a, .@c)', 'isdead()',
                      '!callfunc("F_CzNbPhotoOpen")', 'cz_nb_photo != getarg(2)', 'cz_nb_photo_step != getarg(3)',
                      'getmapxy(.@map$, .@x, .@y, BL_PC)', '@cz_nb_step',
                      'inarray(getvariableofnpc(.aid, "cz_neighbours"), .@a) >= 0',
                      'inarray(getvariableofnpc(.cid, "cz_neighbours"), .@c) >= 0'):
            self.assertIn(guard, PHOTO_CHECK)
        city, field = PHOTO_CHECK.split('else if (.@map$ == "prt_fild08" && .@who == getarg(2) && getarg(3) == 1)', 1)
        self.assertIn('if (.@map$ == "prontera")', city)
        stops = re.findall(r'^(prontera|prt_fild08),(\d+),(\d+),4\tscript\t[^:]+::(\w+)', SOURCE, re.M)
        self.assertEqual(len(stops), 5)
        for who, (zone, x, y, npc) in zip((0, 4, 1, 2, 3), stops):
            self.assertIn(f'.@who == {who} && strnpcinfo(3) == "{npc}" && distance(.@x,.@y,{x},{y}) <= 3) return;',
                          city if zone == 'prontera' else field)
            self.assertIn(f'({x},{y})', HINT)
        self.assertEqual(PHOTO_CHECK.count(') return;'), 5)
        self.assertIn('L_PhotoExpired:', PHOTO_CHECK)

    def test_each_write_confirmed_and_story_only(self):
        for confirm, write in (
                ('if (.@op != 2) close;', 'cz_nb_photo = .@pick;'),
                ('if (select("保留进度:确认取消本次合照") != 2) close;', 'cz_nb_photo = cz_nb_photo_step = 0;'),
                ('if (select("稍后再来:请它去南门赴约") != 2) close;', 'cz_nb_photo_step = 2;'),
                ('if (select("稍后再选:记住这一幕") != 2) close;', 'cz_nb_photo_step = 2 + .@choice;'),
                ('if (select("稍后再来:确认讲给阿禾") != 2) close;',
                 'cz_nb_photo_end[.@guest] = cz_nb_photo_end[.@guest] | .@choice;')):
            self.assertIn(f'{confirm} {PHOTO_GUARD} {write}', ' '.join(STORY.split()))
        self.assertEqual(STORY.count(PHOTO_GUARD), 7)
        self.assertEqual(STORY.count('cz_nb_photo = cz_nb_photo_step = 0;'), 2)
        self.assertIn('if (.@pick < 1 || .@pick > 3) close;', STORY)
        self.assertIn('if (.@choice < 1 || .@choice > 2) close;', STORY)
        self.assertIn('if (!.@ready || .@op != 3) close;', STORY)
        self.assertIn('.@guest >= 1 && .@guest <= 3 && (.@step == 3 || .@step == 4)', STORY)
        self.assertNotRegex(UNLOCK + HINT + PHOTO, r'\b(?:Zeny|getitem\w*|delitem\w*|getexp\w*|setd|attachrid|warp|'
                            r'setriding|setdragon|query_sql|announce|atcommand|cz_nb_(?:seen|next|bond|ride|mate))\b|#')
        writes = re.findall(r'\b(cz_nb_\w+)(?:\[.*?\])?\s*(?:=(?!=)|\+\+|--|[|+-]=)', PHOTO)
        self.assertCountEqual(writes, ['cz_nb_photo'] * 3 + ['cz_nb_photo_step'] * 5 + ['cz_nb_photo_end'])

    def test_hint_and_unlocked_ending_replay_read_only(self):
        self.assertIn('if (.@open) .@note$ += callfunc("F_CzNbPhotoHint");', BOOK)
        self.assertIn('南门合照已暂存', BOOK)
        self.assertLess(HINT.index('.@guest > 3 || .@step < 1 || .@step > 4'), HINT.index('.@name$[.@guest]'))
        self.assertIn('if (cz_nb_photo_end[.@i] & 3) .@count++;', HINT)
        self.assertIn('if (.@step == 1)', HINT)
        self.assertIn('if (.@step == 2)', HINT)
        replay = STORY.split('if (.@op == 3 && .@known) {', 1)[1].split('if (.@op != 2) close;', 1)[0]
        self.assertTrue(replay.strip().startswith(PHOTO_GUARD))
        self.assertIn('if (!(cz_nb_photo_end[.@pick] & .@i)) continue;', replay)
        self.assertIn('.@last$[.@at]', replay)
        self.assertRegex(replay, r'close;\s*\}\s*$')
        self.assertNotRegex(replay + UNLOCK + HINT + BOOK + QUERY, r'cz_nb_\w+(?:\[.*?\])?\s*(?:=(?!=)|\+\+|--|[|+-]=)')

    def test_six_routes_accumulate_and_repeating_does_not_erase(self):
        self.assertEqual(phrases(STORY, 'name'), ['波利', '疯兔', '大嘴鸟'])
        self.assertEqual(len(set(phrases(STORY, 'invite'))), 3)
        for name in ('pose', 'scene', 'last'):
            self.assertEqual(len(set(phrases(STORY, name))), 6)
        self.assertIn('.@first = (.@guest - 1) * 2 + 1;', STORY)
        self.assertIn('.@pose$[.@first] + ":" + .@pose$[.@first + 1]', STORY)
        self.assertIn('.@choice = .@step - 2;', STORY)
        self.assertIn('.@at = (.@guest - 1) * 2 + .@choice;', STORY)
        state = 0, 0, (0, 0, 0)
        for guest in (2, 3, 1, 2):
            for choice in (2, 1):
                start = photo(state, 0, guest)
                accepted = photo(start, guest)
                chosen = photo(accepted, 4, choice)
                self.assertEqual((start[:2], accepted[:2], chosen[:2]), ((guest, 1), (guest, 2), (guest, 2 + choice)))
                for pending in (start, accepted, chosen):
                    self.assertEqual(photo(pending, 0, -1), state)
                state = photo(chosen, 0)
                self.assertTrue(state[2][guest - 1] & choice)
        self.assertEqual(state, (0, 0, (3, 3, 3)))

    def test_wrong_speaker_stale_denied_or_cancelled(self):
        for guest, step, who, pick in ((0, 0, 0, 1), (1, 1, 1, 0), (1, 2, 4, 2), (1, 4, 0, 0)):
            state = guest, step, (0, 1, 2)
            for guard in ({'ready': False}, {'snapshot': (2, step)}, {'snapshot': (guest, step + 1)}, {'confirm': False}):
                self.assertEqual(photo(state, who, pick, **guard), state)
            for wrong in set(range(5)) - {who}:
                self.assertEqual(photo(state, wrong, pick), state)
        for guest, step in ((-1, 1), (0, 1), (4, 2), (1, 0), (1, 5)):
            state = guest, step, (0, 1, 2)
            for speaker in range(5):
                self.assertEqual(photo(state, speaker, 1), state)
            self.assertEqual(photo(state, 0, -1), (0, 0, state[2]))


if __name__ == '__main__':
    unittest.main()

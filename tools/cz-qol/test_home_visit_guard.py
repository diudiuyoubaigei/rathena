#!/usr/bin/env python3
"""Offline visit continuations: NPC routing + real map code with in-memory frames."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from test_home_counter import NPC, ROOT, SOURCE, section


HERE = Path(__file__).resolve().parent
AGE = 'if (gettimetick(0) >= .@expires) goto L_Expired;'
GRANT = 'if (gettimetick(0) >= .@visit_end) goto L_Expired;'


class HomeVisitGuard(unittest.TestCase):
    def test_one_gate_per_guest_display(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertEqual(section('Invite', 'FriendPage'), 'clear; .@view = 0;')
        gate = section('FriendPage', 'Own').split('if (.@mode == 2) mes', 1)[0]
        self.assertTrue(gate.startswith(
            'if (.@mode != 4) .@expires = gettimetick(0) + 30000; '
            '.@result = cz_home_page(.@mode, .@friend); if (.@result != 1) goto L_Error; '
            'if (.@mode == 4) { ' + AGE + ' ' + GRANT + ' .@show = .@view; .@view = 1; '))
        self.assertEqual(re.findall(r'if \(\.@show == (\d)\) goto L_(\w+);', gate),
                         list(zip('12345', ('ShowGrid', 'Rows', 'Columns', 'Detail', 'ShowStep'))))
        self.assertTrue(gate.endswith('close; } '))
        self.assertIn(AGE + ' if (.@mode == 4) { ' + GRANT + ' } else if (.@mode != 0) close; '
                      'if (.@mode == 4) { if (.@view) goto L_FriendPage; .@view = 1; }', section('Grid', 'ShowGrid'))
        self.assertIn('if (.@mode == 4) mes "本次参观已结束。请刷新好友邀请后再试。";', section('Error', 'Return'))
        self.assertNotRegex(section('Error', 'Return'), r'goto|cz_home_|\.@hm_')
        self.assertNotRegex(section('Room', 'Bag') + section('Walk', 'Expired'),
                            r'\.@(?:friend|visit_end|expires)\s*=(?!=)|cz_home_do|sleep|addtimer')

    def test_input_routes_and_cancellation(self):
        for view, label in enumerate(('Rows', 'Columns', 'Detail', 'ShowStep'), 2):
            self.assertIn(f'if (.@mode == 4) {{ .@view = {view}; goto L_Room; }} L_{label}:', NPC)
            self.assertEqual(NPC.count('goto L_' + label + ';'), 1)
        self.assertIn('if (.@row < 1) goto L_Room;', section('Rows', 'Columns'))
        self.assertIn('if (.@column < 1) goto L_Room;', section('Columns', 'Inspect'))
        self.assertIn('if (.@mode != 0) { next; goto L_Room; }', section('Detail', 'Bag'))
        self.assertIn('if (.@dir == 1) goto L_Room;', section('ShowStep', 'Expired'))
        self.assertTrue(section('ShowStep', 'Expired').startswith(
            '.@left = .@walk_end - gettimetick(0); if (.@left <= 0) goto L_Expired; mes '))
        self.assertEqual(NPC.count('goto L_Step;'), 3)  # door, wall, furniture or movement
        self.assertEqual(NPC.count('goto L_FriendPage;'), 1)
        self.assertEqual(NPC.count('goto L_ShowGrid;'), 1)

    def test_map_fences(self):
        # Reuse the existing fake session, clock, VM resume and packet transports.
        fixture, marker, _ = (HERE / 'test_home_map.cpp').read_text(encoding='utf-8').partition('int main() {')
        self.assertTrue(marker)
        includes = ['src/common', 'src', '3rdparty/mysql/include', '3rdparty/libconfig',
                    '3rdparty/rapidyaml/src', '3rdparty/rapidyaml/ext/c4core/src']
        with tempfile.TemporaryDirectory(dir=HERE, prefix='.visit-') as folder:
            exe = Path(folder) / 'visit'
            subprocess.run(['g++', '-std=c++17', '-fsanitize=undefined', '-fno-sanitize-recover=all',
                            *['-I' + str(ROOT / inc) for inc in includes], '-x', 'c++', '-', '-lz', '-o', exe],
                           input=fixture + CASES, text=True, cwd=folder, env=dict(os.environ, TMPDIR=folder), check=True)
            subprocess.run([exe], cwd=folder, check=True)


CASES = r'''
using namespace cz_map;
static h::Reply visit(map_session_data& sd, uint32 left=90) {
    const auto wallet=sd.checkpoint.home->shown_wallet;
    auto p=ask(sd,h::visit,2);
    assert(sd.checkpoint.home->shown_wallet==wallet); // Request timing must not overwrite the quote.
    assert(p.query.peer==33 && p.query.character==44 && p.query.generation==generation);
    p.generation=generation; p.state=2; p.left=left; p.grid[0]=1; p.grid[41]=24;
    return p;
}
static void invitation(map_session_data& sd) {
    setup(sd);
    assert(home_friends(sd.script)==2);
    auto p=ask(sd,h::incoming,2);
    p.generation=generation; p.state=2; p.left=90;
    show(sd,p);
}
static void enter(map_session_data& sd) {
    invitation(sd);
    show(sd,visit(sd));
}
static void stopped(map_session_data& sd) {
    const auto reads=sd.queries;
    assert(sd.checkpoint.home->page.code!=h::ok && home_page(sd.script,h::visit,2)!=desk_wait);
    assert(reads==sd.queries && !sd.saves && !sd.writes && !sd.checkpoint.pending && !sd.checkpoint.payout);
}
int main() {
    {
        map_session_data sd; invitation(sd);
        auto p=visit(sd); ++p.version; show(sd,p,h::stale); // changed since invitation
        assert(sd.script.strings.size()==2); stopped(sd);
    }
    {
        map_session_data sd; enter(sd);
        const auto prior=sd.response;
        const auto start=now;
        now+=9500; home_expire(sd,false); assert(sd.queries==2); // idle, no polling
        assert(home_page(sd.script,h::visit,1)==h::expired && sd.queries==2);
        auto p=visit(sd,80);
        assert(p.query.key.operation!=prior.query.key.operation);
        sd.response=prior; assert(home_received(inter_fd) && sd.checkpoint.home->waiting);
        sd.response=p; ++sd.response.query.character;
        assert(home_received(inter_fd) && sd.checkpoint.home->waiting && sd.queries==3);
        now+=7999; home_expire(sd,false); assert(sd.checkpoint.home->waiting);
        show(sd,p);
        now=start+29999; show(sd,visit(sd,60));
        assert(home_page(sd.script,h::own,0)==h::busy); // ordinary page throttle is per request
        for (auto e:edits) assert(home_do(sd.script,e.op,e.a,e.b,e.c)==h::stale);
        ++now; assert(home_page(sd.script,h::visit,2)==h::stale);
        assert(sd.queries==4 && !sd.saves && !sd.writes);
        home_expire(sd,false);
        assert(!sd.checkpoint.home->page.code && sd.checkpoint.home->friends.empty());
        now+=248; assert(home_page(sd.script,h::shop,4)==h::busy); // 249 ms since the last read
        ++now; ++sd.status.zeny; quote(sd);
        ++sd.status.zeny;
        assert(home_do(sd.script,h::buy,0,0,0)==h::stale && !sd.saves && !sd.writes);
    }
    {
        map_session_data sd; enter(sd);
        const auto wallet=sd.status.zeny;
        now+=9000; ++sd.status.zeny;
        auto p=visit(sd,2);
        now+=1000; show(sd,p);
        assert(sd.checkpoint.home->shown_wallet==wallet);
        now+=1000; // Remaining invitation time runs from the latest send, not its reply.
        assert(home_page(sd.script,h::visit,2)==h::expired && sd.queries==3);
    }
    for (auto code:{h::expired,h::denied,h::closed,h::unknown,h::missing}) {
        map_session_data sd; enter(sd);
        h::Reply p{}; p.query=visit(sd).query; p.code=code;
        show(sd,p,code); stopped(sd);
    }
    for (int test=0; test<12; ++test) {
        map_session_data sd; enter(sd);
        const auto strings=sd.script.strings;
        const auto numbers=sd.script.numbers;
        if (test==10) now+=29999;
        auto p=visit(sd,89);
        int expected=h::stale;
        switch (test) {
            case 0: ++p.version; break; // new version, even if visually identical
            case 1: --p.grid[41]; break; // changed orientation with the same version
            case 2: ++p.generation; expected=h::unknown; break;
            case 3: p.state=1; expected=h::unknown; break;
            case 4: p.bag[0]=1; expected=h::unknown; break;
            case 5: ++sd.checkpoint.session.revision; break;
            case 6: sd.status.friends[2]={}; break;
            case 7: p.left=91; break;
            case 8: p.left=1; now+=1000; expected=h::expired; break;
            case 9: sd.checkpoint.queued=true; break;
            case 10: ++now; break; // reply at the original page deadline
            case 11: now+=8000; expected=h::unknown; break;
        }
        show(sd,p,expected); stopped(sd);
        assert(strings==sd.script.strings && numbers==sd.script.numbers);
    }
    for (int test=0; test<3; ++test) {
        map_session_data sd; enter(sd);
        now+=test==2 ? 29999 : 9000;
        sd.response=visit(sd,60);
        if (!test) { now+=7999; home_expire(sd,false); assert(sd.checkpoint.home->waiting); }
        ++now; home_expire(sd,test==1); // read timeout, link reset or original page cap
        assert(sd.script.result==h::unknown && home_received(inter_fd) && sd.script.resumes==3);
        assert(!sd.checkpoint.home->waiting && !sd.checkpoint.home->ready && !sd.checkpoint.home->page.generation);
        if (test) assert(sd.checkpoint.home->friends.empty()); // reset or original deadline
        stopped(sd);
        permission(sd,h::incoming,2); // A fresh list and invitation must start cleanly.
        show(sd,visit(sd,2));
    }
    {
        map_session_data sd; enter(sd);
        sd.status.friends[2].char_id=45;
        assert(home_page(sd.script,h::visit,2)==h::stale && sd.queries==2 && !sd.saves);
    }
}
'''


if __name__ == '__main__':
    unittest.main()

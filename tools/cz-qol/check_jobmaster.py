#!/usr/bin/env python3
"""Statically check the current Job Master; --patch only backports the old fourth-job fix.

The filter works on bytes. Only the four job-logic blocks are replaced. No
translated dialogue, NPC name or settings are changed. A legacy result is NOT an M2 upgrade.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (ROOT / 'npc/custom/jobmaster.txt').read_bytes().replace(b'\r\n', b'\n')


def one(raw, pattern):
    hits = list(re.finditer(pattern, raw, re.M | re.S))
    if len(hits) != 1:
        raise ValueError('unexpected jobmaster script version: ' + repr(pattern[:45]))
    return hits[0]


def verify_patch_target(text):
    # apply-local-game.py pins the *old* translated output byte for byte. Its
    # already-mapped script is not proof of M2, nor can we splice in English UI.
    if b'lastJob = Class;' in text and b'Confirm_Change(.@class, .@opt_cnt > 1);' in text:
        if any(x in text for x in (b'.@special_job', b'.@recommended', b'Class != .@to_cls')):
            raise ValueError('mixed jobmaster versions')
        verify_mappings(text)
    else:
        verify(text)


def patch(raw):
    nl = b'\r\n' if b'\r\n' in raw else b'\n'
    text = raw.replace(b'\r\n', b'\n')
    if b'Get_Fourth_Job(' in text:
        verify_patch_target(text)
        return raw
    blocks = [
        (rb'^function\s+Can_Change_Fourth\s*\{.*?^\}', rb'^function\s+Get_Fourth_Job\s*\{.*?^\}'),
        (rb'^\s*\.@fourth_possible = Can_Change_Fourth\(\);', rb'^\t\.@fourth_job = Get_Fourth_Job\(\.@eac\);'),
        (rb'^\tif\( \.@fourth_possible \) \{.*?^\t\}', rb'^\tif\( \.@fourth_job > 0 \) \{.*?^\t\}'),
        (rb'^\tif \(\.FourthExpanded && \.@eac == EAJ_REBELLION\) \{.*?^\tif \(\.FourthExpanded && \.@eac == EAJ_SUMMONER\) \{.*?^\t\}', None),
    ]
    for old, new in blocks:
        match = one(text, old)
        if re.search(rb'\b(?:mes|select|next|warp|getitem|jobchange)\b|"', match.group()):
            raise ValueError('unexpected custom code in a job-logic block')
        replacement = one(SCRIPT, new).group() if new else b''
        text = text[:match.start()] + replacement + text[match.end():]
    test = rb'^\tif\( roclass\(eaclass\(\)\|EAJL_THIRD\) < 0 \)'
    pos = one(text, test).start()
    guard = one(SCRIPT, rb'^\tif\( eaclass\(\) == EAJ_REBELLION .*?\n\t\treturn false;\n').group()
    text = text[:pos] + guard + text[pos:]
    verify_patch_target(text)
    return text.replace(b'\n', nl)


def map_ids():
    # Evaluate the actual enum's simple flag ORs and implicit sequential values, without eval.
    header = (ROOT / 'src/map/map.hpp').read_text()
    ids = {k:int(v,16) for k,v in re.findall(r'#define ((?:JOBL|MAPID)_\w+) (0x\w+)', header)}
    part = header[header.index('MAPID_NOVICE ='):].split('};', 1)[0]
    value = -1
    for key, expr in re.findall(r'^\s*(MAPID_\w+)\s*(?:=\s*([\w| ]+))?\s*,',part,re.M):
        if not expr:
            value += 1
        else:
            value = 0
            for item in expr.replace(' ', '').split('|'):
                value |= ids[item] if item in ids else int(item,0)
        ids[key] = value
    return ids


def verify_mappings(s):
    if not __debug__:
        raise RuntimeError('run without Python optimization: script guards use assert')
    assert b'Can_Change_Fourth' not in s and b'EAJ_SHINKIRO_SHIRANUI' not in s
    assert s.count(b'Get_Fourth_Job(.@eac)') == 1
    assert s.count(b'Job_Options(.@job_opt, .@fourth_job)') == 1
    for part in (b'Check_Riding();', b'Check_SkillPoints();', b'Is_Baby(.@eac) || (.@eac&EAJL_FOURTH)',
                 b'(.@eac&(EAJL_THIRD|EAJL_UPPER)) != (EAJL_THIRD|EAJL_UPPER)',
                 b'roclass((.@eac&(~EAJL_UPPER))|EAJL_FOURTH)', b'if( .FourthExpanded )',
                 b'if( !.FourthClass', b'eaclass() == EAJ_REBELLION || eaclass() == EAJ_KAGEROUOBORO',
                 b'if( .@eac == EAJ_SUMMONER )', b'.Req_Fourth[0],200,70;', b'.Req_SHandler[0],200,60;'):
        assert part in s, part
    constants = (ROOT / 'src/map/script_constants.hpp').read_bytes()
    pc = (ROOT / 'src/map/pc.cpp').read_bytes().split(b'int32 pc_mapid2jobid(')[1].split(b'\n}')[0]
    expanded = dict(re.findall(rb'case EAJ_(\w+):\s+return roclass\(EAJ_(\w+)\);', s))
    assert expanded == {b'STAR_EMPEROR':b'SKY_EMPEROR', b'SOUL_REAPER':b'SOUL_ASCETIC',
                        b'KAGEROUOBORO':b'SHINKIROSHIRANUI', b'SUPER_NOVICE_E':b'HYPER_NOVICE',
                        b'REBELLION':b'NIGHT_WATCH', b'SUMMONER':b'SPIRIT_HANDLER'}
    for name in [*expanded, *expanded.values()]:
        assert b'"EAJ_' + name + b'"' in constants and b'case MAPID_' + name + b':' in pc, name
    ids = map_ids()
    regular = ['RUNE_KNIGHT','WARLOCK','RANGER','ARCH_BISHOP','MECHANIC','GUILLOTINE_CROSS',
               'ROYAL_GUARD','SORCERER','MINSTRELWANDERER','SURA','GENETIC','SHADOW_CHASER']
    targets = ['DRAGON_KNIGHT','ARCH_MAGE','WINDHAWK','CARDINAL','MEISTER','SHADOW_CROSS',
               'IMPERIAL_GUARD','ELEMENTAL_MASTER','TROUBADOURTROUVERE','INQUISITOR','BIOLO','ABYSS_CHASER']
    for src, dst in zip(regular, targets):
        non_trans = ids['MAPID_'+src]
        before = ids['MAPID_'+src+'_T']
        assert non_trans | ids['JOBL_UPPER'] == before
        assert ('case MAPID_'+src+'_T:').encode() in pc
        assert (before & ~ids['JOBL_UPPER']) | ids['JOBL_FOURTH'] == ids['MAPID_'+dst]
        assert ('case MAPID_'+dst+':').encode() in pc
    for ids_by_sex in (b'sex?JOB_MINSTREL_T:JOB_WANDERER_T', b'sex?JOB_TROUBADOUR:JOB_TROUVERE',
                       b'sex?JOB_KAGEROU:JOB_OBORO', b'sex?JOB_SHINKIRO:JOB_SHIRANUI'):
        assert ids_by_sex in pc.replace(b' ', b'')


def verify_preview(code):
    # Match only ordinary, non-trans third jobs, before any job-change checks or menus.
    preview = one(code, rb'\.@regular = \.@first_eac >= EAJ_SWORDMAN && \.@first_eac <= EAJ_THIEF;\s*'
                        rb'if \(\.@regular && \(\.@eac&\(EAJL_THIRD\|EAJL_UPPER\|EAJL_BABY\|EAJL_FOURTH\)\) '
                        rb'== EAJL_THIRD\) \{(.*?)\s*close;\s*\}').group(1)
    for part in (b'jobname(Class)', b'.@trans_job = roclass(.@eac|EAJL_UPPER);', b'jobname(.@trans_job)',
                 b'BaseLevel', b'JobLevel', b'Used_Skill_Points()', b'SkillPoint', b'getskilllv("NV_BASIC")'):
        assert part in preview, part
    count = one(code, rb'^function\s+Used_Skill_Points\s*\{(.*?)^\}').group(1)
    assert not re.search(rb'\b(?:jobchange|reset\w*|skillpointcount|skill|set|callfunc|select|Job_Change|'
                         rb'Job_Menu|Check_Riding|Check_SkillPoints|getitem|delitem|attachrid|detachrid)\b',
                         re.sub(rb'"[^"\n]*"', b'', preview + count), re.I)
    for part in (b'getskilllist;', b'.@i < @skilllist_count', b'inarray(.@excluded, @skilllist_id[.@i]) >= 0',
                 b'@skilllist_flag[.@i] == 0', b'.@used += @skilllist_lv[.@i];',
                 b'@skilllist_flag[.@i] >= 10', b'.@used += @skilllist_flag[.@i] - 10;'):
        assert part in count, part
    # getskilllist exposes no quest/wedding/spirit flags: keep the local exclusions in sync.
    db = (ROOT / 'db/re/skill_db.yml').read_bytes()
    skip = {1}  # NV_BASIC is displayed separately.
    for row in db.split(b'\n  - Id: ')[1:]:
        if re.search(rb'^      Is(?:Quest|Wedding|Spirit): true', row, re.M):
            skip.add(int(row.splitlines()[0]))
    excluded = one(count, rb'setarray \.@excluded\[0\],([\d,\s]+);').group(1)
    assert set(map(int, excluded.split(b','))) == skip


def verify(s):
    """M2 source/GBK contract, independent of the words used in dialogue."""
    verify_mappings(s)
    code = re.sub(rb'//[^\n]*', b'', s)
    one(code, rb'^prontera,153,193,6\tscript\tJob Master\t123,\{')
    verify_preview(code)
    fourth = one(code, rb'^function\s+Get_Fourth_Job\s*\{(.*?)^\}').group(1)
    one(fourth, rb'^\s*\.@eac = getarg\(0\);\s*if\( Is_Baby\(\.@eac\) \|\| \(\.@eac&EAJL_FOURTH\) \)\s*return -1;')
    rebirth = one(code, rb'^function\s+Can_Rebirth\s*\{(.*?)^\}').group(1)
    one(rebirth, rb'if\( Is_Baby\(\) \)\s*return false;')
    assert not re.search(rb'\b(?:zeny|delitem|rentitem|cashpoints|kafrapoints)\b', code, re.I)
    for flag in (b'LastJob', b'SkillPointCheck', b'Platinum', b'BabyClass', b'BabyThird',
                 b'BabyExpanded', b'ThirdClass', b'RebirthClass', b'FourthClass', b'FourthExpanded'):
        assert b'.' + flag + b' = true;' in code, flag
    assert b'.GetJobEquip = false;' in code and b'.GetJobEquip = true;' not in code
    for gate, values in ((b'First', b'1,10'), (b'Second', b'1,40'), (b'Rebirth', b'99,50'),
                         (b'Third', b'99,50'), (b'Exp_NJ_GS', b'99,70'), (b'Exp_SNOVI', b'99,99'),
                         (b'Fourth', b'200,70'), (b'SHandler', b'200,60')):
        name = b'.Req_' + gate
        assert b'setarray ' + name + b'[0],' + values + b';' in code, gate
        assert b'Require_Level(' + name + b'[0], ' + name + b'[1]);' in code, gate
    for part in (b'.SNovice = 45;', b'BaseLevel < .SNovice', b'.SkillPointCheck && SkillPoint',
                 b'Class == Job_Novice && .RebirthClass', b'if (.@regular && !Is_Baby(.@eac))',
                 b'if (.@regular && !(.@eac&(EAJL_UPPER|EAJL_BABY)))',
                 b'if (Is_First_Cls(.@eac&(~EAJL_UPPER)))', b'else if (.@third_possible && (.@eac&EAJL_UPPER))',
                 b'checkfalcon()', b'checkcart()', b'checkriding()', b'ismounting()', b'checkdragon()',
                 b'checkmadogear()', b'checkoption(OPTION_WUGRIDER)',
                 b'roclass((eaclass(lastJob)&EAJ_BASEMASK)|EAJL_UPPER)', b'roclass(eaclass(lastJob)|EAJL_UPPER)',
                 b'.@recommended = 50;', b'.@recommended = 70;', b'(.@recommended - JobLevel)',
                 b'.@special_job = roclass(.@eac|EAJL_THIRD);', b'EAJL_THIRD|EAJL_UPPER|EAJL_BABY|EAJL_FOURTH',
                 b'Job_Menu(.@job_opt, .@special_job, .@recommended);', b'if (JobLevel < .@recommended)',
                 b'if (Confirm_Change(.@class, .@has_menu, getarg(2), .@special))'):
        assert part in code, part
    confirm = one(code, rb'^function\s+Confirm_Change\s*\{(.*?)^\}').group(1)
    special = one(confirm, rb'if \(getarg\(3\)\) \{(.*?)^\t\}').group(1)
    two_choices = rb'select\("[^":\n]+:[^":\n]+"\)'
    one(special, rb'if \(' + two_choices + rb' != 2\)\s+return false;\s*clear;.*?return ' + two_choices + rb' == 2;')
    # rascript prefixes a dynamic first menu item with an empty string in GBK output.
    one(confirm, rb'if \(select\((?:"" \+ )?\(\.@back \? "[^":\n]+" : "[^":\n]+"\), "[^":\n]+"\) != 2\)\s+return false;\s*'
                 rb'if \(JobLevel < \.@recommended\) \{.*?if \(' + two_choices + rb' != 2\)\s+close;')
    one(code, rb'^\s*Job_Change\(\.@class\);')
    change = one(code, rb'^function\s+Job_Change\s*\{(.*?)^\}').group(1)
    # Require the failure branch to close before *any* post-change action.
    guarded = one(change, rb'^\s*Check_Riding\(\);\s*Check_SkillPoints\(\);\s*'
                          rb'\.@previous_class = Class;\s*\.@to_cls = getarg\(0\);\s*jobchange \.@to_cls;\s*'
                          rb'if \(Class == \.@previous_class \|\| Class != \.@to_cls\) \{\s*'
                          rb'mes "[^"\n]+";\s*close;\s*\}')
    after = change[guarded.end():]
    one(after, rb'if \(\.@to_cls == Job_Novice_High\) \{\s*if \(\.LastJob\)\s*'
               rb'lastJob = \.@previous_class;\s*resetlvl\(1\);\s*\}')
    assert len(re.findall(rb'\bjobchange\b', code)) == 1
    assert len(re.findall(rb'\blastJob\s*=', code)) == 1
    for action in (b'resetlvl(1);', b'resetstatus;', b'resetskill;', b'set SkillPoint,0;',
                   b'specialeffect2 EF_ANGEL2;', b'specialeffect2 EF_ELECTRIC;',
                   b'callfunc "F_GetPlatinumSkills";', b'Get_Job_Equip();'):
        assert code.count(action) == 1 and action in after, action
    assert b'if (.GetJobEquip)\n\t\tGet_Job_Equip();' in after
    assert b'if (.Platinum)\n\t\tcallfunc "F_GetPlatinumSkills";' in after
    assert code.count(b'jobname(Class)') == 2 and b'jobname(Class)' in after


if __name__ == '__main__':
    verify(SCRIPT)
    if sys.argv[1:] == ['--patch']:
        sys.stdout.buffer.write(patch(sys.stdin.buffer.read()))
    else:
        print('Jobmaster: 13 regular and 7 expanded fourth jobs, level and class guards OK')

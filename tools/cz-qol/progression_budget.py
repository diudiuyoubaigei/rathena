#!/usr/bin/env python3
"""Renewal M2：离线预算；不读服端配置，不写入任何倍率。

默认只列 YAML 需求。--example 输出一份合成 JSON；--samples 从 stdin 读一份
同一路线、同一轮的 JSON，source 仅限 synthetic 或用户明确提供的 anonymous。
只填匿名计量值，不填账号、角色名或时间戳。segments 按顺序，每段至多一次。
从角色可操控起连续分段，含走路、转职等非战斗用时；仅连续前缀报累计时间。
末段 fourth 以实际成功四转为终点，fourth_completed 填 true 才能结算全程。

combat_min、noncombat_min 是分段内战斗、非战斗分钟，target_min 为明确选定的
段总分钟（非战斗按本段原值扣除）；缺目标或缺某条线则不推算相应系数。
base/job 的 levels 为实走的 [起,止,起,止,...]，每次转职 Job 从 1 重算。
carry 可填 [首级已有经验,末级已有经验]，省略表示恰在级界；不清楚就略去该线。
eligible 是当前系数 current 下有效入账的可加速经验；fixed 为同段其他入账，
两者之和必须与 YAML 和起止进度吻合，不能填怪物面板经验或被上限吞掉的量。
active_min 是该线达到门槛前的战斗分钟，省略表示用全段战斗时间。
gates_min 可填从段首到 [Base达标,Job达标] 的经过分钟。仅 fourth 可另填：
extra_grind_min 为先达标后仅为补另一条线空刷的战斗分钟（不含其他活动）；
first_fourth_active_success_min 为成功四转后至首次成功使用有代表性的四转
主动技能的经过分钟，单独记录，不计入全程。学会、尝试、未转均不填；
旧 first_skill_min 不再接收。合成示例仅演示计算，不是正常游玩达标证据。
"""
import argparse
import json
import math
import re
import sys
from decimal import Decimal
from itertools import accumulate
from pathlib import Path
from typing import NamedTuple

import yaml

ROOT = Path(__file__).resolve().parents[2]
LOADER = getattr(yaml, 'CSafeLoader', yaml.SafeLoader)
# Ordinary classes share these curves. Expanded classes have no assumed time budget.
ROUTES = {
    'regular': (('Novice', 'Swordman', 'Knight'), 'Rune_Knight_T', 'Dragon_Knight'),
    'star': (('Novice', 'Taekwon', 'Star_Gladiator'), 'Star_Emperor', 'Sky_Emperor'),
    'soul': (('Novice', 'Taekwon', 'Soul_Linker'), 'Soul_Reaper', 'Soul_Ascetic'),
    'gun': (('Novice', 'Gunslinger'), 'Rebellion', 'Night_Watch'),
    'kagerou': (('Novice', 'Ninja'), 'Kagerou', 'Shinkiro'),
    'oboro': (('Novice', 'Ninja'), 'Oboro', 'Shiranui'),
    'super': (('Novice', 'Super_Novice'), 'Super_Novice_E', 'Hyper_Novice'),
    'summoner': ((), 'Summoner', 'Spirit_Handler'),
}
HIGH = ('Novice_High', 'Swordman_High', 'Lord_Knight')
WINDOWS = {'rebirth': (45, 70), 'trans': (45, 70), 'to145': (70, 100),
           'to175': (90, 130), 'fourth': (110, 170)}


class Leg(NamedTuple):
    name: str
    start: int | None
    end: int | None


class Stage(NamedTuple):
    base: Leg
    jobs: tuple[Leg, ...]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load_curves():
    def body(name):
        with (ROOT / f'db/re/{name}.yml').open(encoding='utf-8') as stream:
            data = yaml.load(stream, Loader=LOADER)
        require(data['Header'] == {'Type': 'JOB_STATS', 'Version': 4}, f'{name} 表结构有变')
        return data['Body']

    stats = {job for row in body('job_stats') for job, enabled in row['Jobs'].items() if enabled}
    curves = {'base': {}, 'job': {}}
    for row in body('job_exp'):
        for axis, table in curves.items():
            field = axis.title() + 'Exp'
            if field not in row:
                continue
            cap = row['Max' + axis.title() + 'Level']
            rows = row[field]
            require([p['Level'] for p in rows] == list(range(1, cap + 1)) and
                    all(type(p['Exp']) is int and p['Exp'] > 0 for p in rows[:-1]), f'{field} 等级或经验异常')
            # Entry L pays for L -> L+1. Exclude the sentinel at cap.
            curve = tuple(accumulate((p['Exp'] for p in rows[:-1]), initial=0))
            for job, enabled in row['Jobs'].items():
                if enabled:
                    require(job not in table, f'{job} 的 {field} 重复')
                    table[job] = curve
    required = set(HIGH)
    for pre, late, fourth in ROUTES.values():
        required.update((*pre, late, fourth))
    for job in required:
        require(job in stats and all(job in t for t in curves.values()), f'缺少 {job} 职业数据')

    # Check the local NPC minima separately from the full-point route below.
    npc = (ROOT / 'npc/custom/jobmaster.txt').read_text(encoding='utf-8')
    gates = {k: (int(b), int(j)) for k, b, j in re.findall(
        r'(?m)^\s*setarray\s+\.Req_(\w+)\[0\],(\d+),(\d+);', npc)}
    expected = {'First': (1, 10), 'Second': (1, 40), 'Rebirth': (99, 50), 'Third': (99, 50),
                'Fourth': (200, 70), 'Exp_NJ_GS': (99, 70), 'Exp_SNOVI': (99, 99), 'SHandler': (200, 60)}
    require(expected.items() <= gates.items() and re.search(r'(?m)^\s*\.SNovice\s*=\s*45;', npc),
            'Job Master 门槛已变，请先复核路线')
    return curves


def stages(curves, route):
    pre, late, fourth = ROUTES[route]
    result = {}

    def full(key, names, caps, lo=1, hi=99):
        base = curves['base'][names[0]]
        require(len(base) == 99 and all(curves['base'][name] == base for name in names),
                f'{key} 的 Base 表不能合并')
        require(tuple(len(curves['job'][name]) for name in names) == caps, f'{key} 满点门槛已变')
        result[key] = Stage(Leg(names[0], lo, hi), tuple(Leg(n, 1, c) for n, c in zip(names, caps)))

    if route == 'regular':
        full('rebirth', pre, (10, 50, 50))
        full('trans', HIGH, (10, 50, 70))
    elif route == 'super':
        full('novice45', pre[:1], (10,), hi=45)
        full('pre99', pre[1:], (99,), lo=45)
    elif pre:
        full('pre99', pre, (10, 50, 50) if len(pre) == 3 else (10, 70))
    else:
        result['pre99'] = Stage(Leg(late, 1, 99), (Leg(late, 1, None),))
    cap = 60 if route == 'summoner' else 70
    require(len(curves['base'][late]) == 200 and len(curves['job'][late]) == cap and
            len(curves['job'][fourth]) >= 2, f'{route} 四转门槛与等级表不符')
    result['to145'] = Stage(Leg(late, 99, 145), (Leg(late, 1 if pre else None, None),))
    result['to175'] = Stage(Leg(late, 145, 175), (Leg(late, None, None),))
    result['fourth'] = Stage(Leg(late, 175, 200), (Leg(late, None, cap),))
    return result


def cost(curve, start, end):
    require(1 <= start <= end <= len(curve), '等级越界或倒退')
    return curve[end - 1] - curve[start - 1]


def budgets(curves):
    print('M2 · db/re/job_exp.yml + job_stats.yml · 目标并非实测；无样本不计算系数')
    print('普通满点：二转 J50（最低 J40），转生 B99/J50，进阶三转 B99/J70（最低 J50）。')
    print('普通从可操控至成功四转 360–540 分钟（6–9h）；仅末段单线先达后另一线空刷 >20 分钟预警。')
    print('成功四转后至首次成功使用有代表性的四转主动技能 ≤15 分钟，另计。')
    print('Base 只在转生重算，Job 每次转职重算。? 由样本提供；扩展线未指定时长。')
    for route, (pre, late, fourth) in ROUTES.items():
        print(f'\n[{route}] {late} → {fourth}')
        for key, (base, jobs) in stages(curves, route).items():
            target = '%d–%d min' % WINDOWS[key] if route == 'regular' else '—'
            b = cost(curves['base'][base.name], base.start, base.end)
            terms = []
            for name, lo, hi in jobs:
                exp = '（待采样）' if None in (lo, hi) else f'={cost(curves["job"][name], lo, hi):,}'
                terms.append(f'{name} J{lo or "?"}→{hi or "?"}{exp}')
            job_text = ' + '.join(terms)
            if len(jobs) > 1:
                job_text += f'（合计 {sum(curves["job"][j.name][-1] for j in jobs):,}）'
            print(f'  {key:9} {target:11} B{base.start}→{base.end}={b:,} | {job_text}')
        jobs = curves['job'][late]
        start = 99 if pre else 1
        print(f'  跨段 B{start}→200={cost(curves["base"][late], start, 200):,}，J1→{len(jobs)}={jobs[-1]:,}；'
              f'转后 J1→2={curves["job"][fourth][1]:,}（不等同成功使用四转主动技能）')


def number(value):
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0, '需非负有限数值')
    return value


def fields(obj, required, optional=()):
    require(isinstance(obj, dict) and set(required) <= obj.keys() <= set(required) | set(optional),
            '缺少必填字段或存在非匿名/未定义字段，参见 --help 和 --example')


def measure(curves, axis, legs, data, combat, target):
    fields(data, ('levels', 'eligible', 'fixed', 'current'), ('carry', 'active_min'))
    levels, carry = data['levels'], data.get('carry', [0, 0])
    require(isinstance(levels, list) and len(levels) == 2 * len(legs) and
            isinstance(carry, list) and len(carry) == 2 and
            all(type(v) is int and v >= 0 for v in levels + carry + [data['eligible'], data['fixed']]),
            f'{axis} 等级、进度、入账须为非负整数且与分段匹配')
    need = 0
    for i, (name, lo, hi) in enumerate(legs):
        start, end = levels[2*i:2*i+2]
        require((lo is None or lo == start) and (hi is None or hi == end), f'{axis} 等级门槛不匹配')
        need += cost(curves[axis][name], start, end)
    for leg, level, value in ((legs[0], levels[0], carry[0]), (legs[-1], levels[-1], carry[1])):
        curve = curves[axis][leg.name]
        require(value == 0 or (level < len(curve) and value < cost(curve, level, level + 1)),
                f'{axis} 级内经验无效')
    require(legs[0].start != 1 or carry[0] == 0, f'{axis} 起步须从零进度开始')
    need += carry[1] - carry[0]
    eligible, fixed = data['eligible'], data['fixed']
    require(need == eligible + fixed, f'{axis} 收支与 YAML 起止进度不符')
    active = number(data.get('active_min', combat))
    current = number(data['current'])
    require(active <= combat and (active > 0 or not eligible) and current >= 1, f'{axis} 战斗分钟或当前系数异常')
    # A fixed level target excludes overflow in its final level. For unknown Job
    # milestones the measured endpoint (including carry) is a reference only.
    if legs[-1].end is not None:
        need -= carry[1]
    info = {'start': (levels[0], carry[0]), 'end': (levels[-1], carry[1]), 'active_min': active,
            'need': need, 'fixed': fixed, 'eligible': eligible, 'current': current}
    if eligible:
        info['per_combat_min'] = number(eligible / active)
    if eligible and target is not None and need > fixed:
        raw = number((need - fixed) / info['per_combat_min'] / target)
        correction = min(3, max(0.5, raw))
        info.update(raw=raw, correction=correction, next=number(max(1, current * correction)))
    return info


def record_gates(row, result):
    gates = row['gates_min']
    require(isinstance(gates, list) and len(gates) == 2, '需要 Base、Job 两个达标时间')
    # Subtract decimal minutes exactly: 110.1 - 90 must allow 20.1, but a
    # 20-minute gap must never allow even slightly more than 20 minutes.
    base, job = (Decimal(str(number(v))) for v in gates)
    combat, other = Decimal(str(result['combat_min'])), Decimal(str(result['noncombat_min']))
    active = {}
    for axis, at in (('base', base), ('job', job)):
        require(at <= combat + other, '达标时间超过分段时长')
        if axis in result:
            line = result[axis]
            require(line['need'] or at == 0, f'{axis} 段首已达标')
            active[axis] = Decimal(str(line['active_min']))
            require(active[axis] <= at <= active[axis] + other, f'{axis} 达标与战斗时间不符')
    lag = abs(job - base)
    result['lag_min'] = float(lag)
    first, last = ('base', 'job') if base <= job else ('job', 'base')
    # With an axis missing, bound possible combat by the stage's time budget.
    start = active.get(first, max(0, min(base, job) - other))
    end = active.get(last, min(max(base, job), combat))
    if len(active) == 2:
        require(0 <= end - start <= lag, '双线战斗时间不一致')
    if 'extra_grind_min' in row:
        grind = number(row['extra_grind_min'])
        require(Decimal(str(grind)) <= min(lag, end - start), '空刷时间超过两次达标之间的可用战斗时间')
        result['extra_grind_min'] = grind
        result['lag_20min'] = (last.title() + ' 滞后') if grind > 20 else '正常'


def calibrate(curves, sample):
    fields(sample, ('source', 'route', 'segments'))
    route, rows = sample['route'], sample['segments']
    require(sample['source'] in ('synthetic', 'anonymous') and isinstance(route, str) and route in ROUTES,
            '只接收指定路线的 synthetic 或 anonymous 样本')
    require(isinstance(rows, list) and rows, '无区间样本')
    path = stages(curves, route)
    report = {'source': '合成示例，非正常游玩达标证据' if sample['source'] == 'synthetic' else '用户提供的匿名记录',
              'route': route, 'segments': {}, 'total_6_9h': '未齐' if route == 'regular' else '未指定目标'}
    previous = -1
    last_progress = {}
    total = 0
    final_fields = ('fourth_completed', 'first_fourth_active_success_min', 'extra_grind_min')
    for row in rows:
        fields(row, ('stage', 'combat_min', 'noncombat_min'),
               ('target_min', 'base', 'job', 'gates_min') + final_fields)
        key = row['stage']
        require(isinstance(key, str) and key in path, '路线与分段不匹配')
        index = list(path).index(key)
        require(index > previous, '分段重复或乱序')
        stage = path[key]
        require(key == 'fourth' or not set(final_fields) & row.keys(), '四转证据仅允许在 fourth 段填写')
        completed = row.get('fourth_completed', key != 'fourth')
        require(type(completed) is bool, 'fourth_completed 只能填 true 或 false')
        combat, other = number(row['combat_min']), number(row['noncombat_min'])
        elapsed = number(combat + other)
        require(elapsed > 0, '区间时长为零')
        total = number(total + elapsed)
        result = {'elapsed_min': elapsed, 'combat_min': combat, 'noncombat_min': other}
        if completed and index == len(report['segments']):
            result['cumulative_min'] = total
        target = None
        if route == 'regular':
            low, high = WINDOWS[key]
            if completed:
                result['in_window'] = low <= elapsed <= high
        if 'target_min' in row:
            goal = number(row['target_min'])
            require(route != 'regular' or low <= goal <= high, '目标分钟不在该段窗口内')
            require(goal > other, '扣除非战斗后没有目标战斗时间')
            if completed:
                target = goal - other
                result['target_combat_min'] = target
        for axis, legs in (('base', (stage.base,)), ('job', stage.jobs)):
            if axis not in row:
                continue
            line = measure(curves, axis, legs, row[axis], combat, target)
            # Only rebirth resets Base. Job resets on every class change.
            if axis in last_progress:
                at, name, end = last_progress[axis]
                if (axis == 'base' and key != 'trans') or (axis == 'job' and name == legs[0].name):
                    if at + 1 == index:
                        require(end == line['start'], f'{axis} 相邻区间进度不连续')
                    else:
                        require(end <= line['start'], f'{axis} 跨段进度倒退')
            last_progress[axis] = (index, legs[-1].name, line['end'])
            if axis == 'job' and any(None in leg for leg in legs):
                line['scope'] = '样本区间，非预设中途 Job 门槛'
            result[axis] = line
        if key == 'fourth':
            result.update(fourth_completed=row.get('fourth_completed', '未记录'),
                          lag_20min='未记录', first_skill_15min='未记录')
            if 'first_fourth_active_success_min' in row:
                require(completed, '成功四转后才能记录首次成功使用四转主动技能')
                minutes = number(row['first_fourth_active_success_min'])
                result.update(first_fourth_active_success_min=minutes, first_skill_15min=minutes <= 15)
            require('extra_grind_min' not in row or 'gates_min' in row, '空刷记录需要双线达标时间')
        if 'gates_min' in row:
            require(stage.jobs[-1].end is not None, '本段没有双门槛或转职')
            record_gates(row, result)
        report['segments'][key] = result
        previous = index
    if 'cumulative_min' in report['segments'].get('fourth', {}):
        report['total_min'] = total
        if route == 'regular':
            report['total_6_9h'] = 360 <= total <= 540
    return report


def example(curves):
    path = stages(curves, 'regular')
    rows = []
    # Example only: J40/J60 are invented observations, not intermediate gates.
    for key, combat, other, base_min, job_min, job_levels in (
            ('rebirth', 50, 10, 50, 30, None), ('trans', 50, 10, 50, 50, None),
            ('to145', 75, 10, 75, 75, (1, 40)), ('to175', 100, 10, 100, 100, (40, 60)),
            ('fourth', 120, 20, 90, 115, (60, 70))):
        stage = path[key]
        jobs = stage.jobs if job_levels is None else (Leg(stage.jobs[0].name, *job_levels),)
        row = {'stage': key, 'combat_min': combat, 'noncombat_min': other}
        for axis, legs, minutes in (('base', (stage.base,), base_min), ('job', jobs, job_min)):
            need = sum(cost(curves[axis][name], lo, hi) for name, lo, hi in legs)
            row[axis] = {'levels': [v for leg in legs for v in leg[1:]], 'eligible': need - 100,
                         'fixed': 100, 'active_min': minutes, 'current': 1}
        rows.append(row)
    rows[0].update(target_min=50, gates_min=[60, 35])
    rows[-1].update(target_min=140, gates_min=[100, 125], extra_grind_min=20.1,
                    fourth_completed=True, first_fourth_active_success_min=15)
    return {'source': 'synthetic', 'route': 'regular', 'segments': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--samples', action='store_true', help='从标准输入读取匿名或合成 JSON 并校准')
    mode.add_argument('--example', action='store_true', help='输出合成输入示例')
    args = parser.parse_args()
    try:
        curves = load_curves()
        if not args.samples and not args.example:
            budgets(curves)
            return
        output = example(curves) if args.example else calibrate(curves, json.load(sys.stdin))
        print(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, KeyError, OSError, ArithmeticError, yaml.YAMLError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()

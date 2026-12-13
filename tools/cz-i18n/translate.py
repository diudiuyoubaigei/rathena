#!/usr/bin/env python3
"""Sends translation units to opencode in batches, checks every answer and keeps the good ones.

  translate.py UNITS.jsonl TM.jsonl GLOSSARY_DIR [--workers N] [--limit N] [--only PATTERN] [--learn OTHER_TM]

UNITS.jsonl comes from `i18n.py extract`. Accepted translations are appended to TM.jsonl, so the
run can be stopped and started again: units already in TM.jsonl are skipped. A unit whose answer
fails the checks is sent again with the problem spelled out, up to MAX_TRIES times.
"""
import argparse, json, os, re, signal, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rascript import FALLBACK  # noqa: E402

OPENCODE = os.environ.get('OPENCODE', str(Path.home() / '.config/ai.opencode.desktop/cli/2.5.1-x64/opencode-cli'))
MODEL = os.environ.get('CZ_MODEL', 'opencode-go/deepseek-v4.1-flash#max')
AGENT = 'rotrans'
AGENT_DIR = os.environ.get('CZ_AGENT_DIR')   # folder whose opencode.json defines the agent
MAX_TRIES = 4
BATCH_CHARS = int(os.environ.get('CZ_BATCH_CHARS', '3000'))
BATCH_UNITS = 60

# translation order: what players meet first comes first
PRIORITY = [
    r'npc/kafras/', r'npc/re/jobs/novice/', r'npc/re/guides/', r'npc/guides/', r'npc/custom/',
    r'npc/re/merchants/', r'npc/merchants/', r'npc/re/cities/', r'npc/cities/', r'npc/re/warps/',
    r'npc/warps/', r'npc/jobs/', r'npc/re/jobs/', r'npc/other/', r'npc/re/other/', r'npc/airports/',
    r'npc/re/airports/', r'npc/events/', r'npc/re/events/', r'npc/quests/first_class/',
    r'npc/quests/skills/', r'npc/re/quests/', r'npc/quests/', r'npc/re/instances/', r'npc/instances/',
]

RULES = """你是资深的《仙境传说》(Ragnarok Online) 中文本地化译者，正在把 rAthena 服务端 NPC 脚本里的英文翻译成简体中文。风格参照国服官方汉化：自然、口语化、贴合角色身份和语气，不要翻译腔；专有名词严格使用下面的术语表。

输入是一个 JSON 数组，每个元素有：id；kind（类型）；npc（说话的 NPC，"名字#后缀" 中 # 后面是内部编号，不显示）；src（英文原文，字符串列表）；ph（占位符对应的脚本代码，帮你理解含义，例如 strcharinfo(0) 是玩家名字，F_InsertComma 是带千分位的数字，getitemname 是物品名）。

规则：
1. {0} {1} 等占位符代表程序生成的内容，必须原样保留，每个占位符恰好出现一次；可以按中文语序调整位置。
2. ^FF0000 这类 ^ 加 6 位十六进制的颜色代码必须原样保留、数量不变，放在对应文字前后（^000000 表示恢复黑色）。<NAVI>、<ITEM>、<INFO>、<URL>、<B> 等尖括号标签原样保留，只翻译标签之间给玩家看的文字，<INFO>…</INFO> 里的内容一字不改。
3. kind=mes：NPC 对话框里的一页。英文原作者为了换行把句子拆成了几行，请理解整页的意思再翻译，输出任意行数，按语义断行，每行最好不超过 26 个汉字。如果第一行是 [名字]（说话人），输出的第一行也必须单独是 [中文名字]。只有占位符的行（如 "{0}"）保持单独一行。
4. kind=menu：菜单选项。输出的选项个数必须与 src 完全相同、一一对应；src 中的空字符串输出也是空字符串；选项文字简短，不要使用英文冒号 ":"。
5. kind=line、frag、data：只输出一个字符串。line 是喊话、公告、提示；frag 是句子里的一个片段；data 是脚本内部存的文本（会被拼接显示或用作菜单、比较），保持简洁，原文里有几个英文冒号 ":" 译文就保留几个。
6. 不要使用英文双引号 " 和反斜杠，引用时用中文引号“”。保留 %s %d %02d 这类格式符。数字照常用阿拉伯数字，Zeny 保留为 Zeny。
7. 标有 "typed": true 的单元所在的脚本会让玩家手动输入答案或密码：原文中要求玩家输入的那个词或句子保留英文原文，不要翻译。
8. kind=name：NPC 头顶显示的名字，只输出一个字符串，最多 11 个汉字，不要加方括号；npc 字段里是完整名字和所在文件，帮你判断身份。职务名意译（Guard 卫兵、Tool Dealer 道具商人），人名音译，术语表里有的照用。
9. 人名、怪物名、物品名、地名、职业名、技能名优先用术语表；术语表里没有的人名按音译，要前后一致。卡普拉职员菜单里的 Save 是“记录重生点”，译为“记录”。GM 保持 GM。

你没有任何工具可用，也不需要查看任何文件：所需信息都在下面。直接输出结果：只输出一个 JSON 对象，形如 {"<id>": ["译文", ...], ...}，包含输入里的每一个 id，不要输出任何解释或代码块标记。"""

PH = re.compile(r'\{(\d+)\}')
COLOR = re.compile(r'\^[0-9A-Fa-f]{6}')
TAG = re.compile(r'</?[A-Z]+(?:\s[^>]*)?>')   # client tags are upper case: <NAVI>, <ITEM>, <INFO>, <B>
INFO = re.compile(r'<INFO>(.*?)</INFO>')
FMT = re.compile(r'%[-+0#]*\d*(?:\.\d+)?[sdiufxXc%](?![A-Za-z])')   # not "50% damage"
CJK = re.compile(r'[㐀-鿿]')
KEEP_EN = re.compile(r'\b(?:Zeny|GM|BGM|MVP|PvP|GvG|WoE|HP|SP|EXP|NPC|OK|VIP)\b', re.I)


# --- glossary --------------------------------------------------------------------------------
class Glossary:
    def __init__(self, gdir, core):
        self.terms = {}
        # single words that are item/monster/skill names but mostly mean something else in
        # dialogue (Guard is a shield, Monster a monster's name): see terms.py
        f = Path(gdir) / 'drop_terms.json'
        drop = set(json.loads(f.read_text(encoding='utf-8'))) if f.exists() else set()
        for name in ('items', 'mobs', 'skills', 'jobs'):
            f = Path(gdir) / f'{name}.json'
            if f.exists():
                for v in json.loads(f.read_text(encoding='utf-8')).values():
                    en = v['en'].strip()
                    if len(en) >= 3 and not re.search(r'[\[\]()_]', en) and en not in drop:
                        self.terms.setdefault(en, v['zh'])
        for line in Path(core).read_text(encoding='utf-8').splitlines():
            if line and not line.startswith('#'):
                en, zh = line.split('\t')[:2]
                self.terms[en] = zh
        self.maxw = max(len(t.split()) for t in self.terms)
        self.learned = {}

    def learn(self, src, zh, kind=None):
        """Speaker names seen in accepted pages, so a name stays the same everywhere."""
        if kind == 'name' and src and zh:
            self.learned.setdefault(src[0].strip(), zh[0].strip())
            return
        if src and zh and re.fullmatch(r'\[[^\[\]{}^]+\]', src[0]) and re.fullmatch(r'\[[^\[\]{}^]+\]', zh[0]):
            name = src[0][1:-1].strip()
            if len(name) > 2 and name not in self.terms:
                self.learned.setdefault(name, zh[0][1:-1].strip())

    def pick(self, text, limit=120):
        words = re.findall(r"[A-Za-z][A-Za-z'\-]*", text)
        found = {}
        for n in range(min(self.maxw, 6), 0, -1):
            for i in range(len(words) - n + 1):
                term = ' '.join(words[i:i + n])
                zh = self.terms.get(term) or self.learned.get(term)
                if zh and term not in found:
                    found[term] = zh
        items = sorted(found.items(), key=lambda kv: -len(kv[0]))[:limit]
        return items


# --- checks ----------------------------------------------------------------------------------
def normalise(s):
    s = s.replace('\\', '')
    out, opening = [], True
    for ch in s:
        if ch == '"':
            out.append('“' if opening else '”')
            opening = not opening
        else:
            out.append(ch)
    return ''.join(out)


def check(unit, zh):
    """Returns (fixed translation, None) or (None, problem in Chinese)."""
    src, kind = unit['src'], unit['kind']
    if not isinstance(zh, list) or not all(isinstance(x, str) for x in zh):
        return None, '输出必须是字符串列表'
    if kind == 'mes':   # line breaks inside a line: make them separate lines
        zh = [part for x in zh for part in re.split(r'\r\n|\r|\n', x)]
    else:
        zh = [re.sub(r'[\r\n\t]+', ' ', x) for x in zh]
    zh = [normalise(x).strip() if kind == 'mes' else normalise(x) for x in zh]
    if kind == 'mes':
        zh = [x for x in zh if x != ''] or ['']
        if src and src[0] == '':
            pass
    elif kind == 'menu':
        if len(zh) != len(src):
            return None, f'菜单选项个数必须是 {len(src)} 个，你给了 {len(zh)} 个'
        zh = [x.replace(':', '：') for x in zh]
        for a, b in zip(src, zh):
            if (a.strip() == '') != (b.strip() == ''):
                return None, '原文为空的选项必须保持为空，非空的选项不能为空'
    else:
        if len(zh) != 1:
            return None, '只能输出一个字符串'
    s_all, z_all = '\n'.join(src), '\n'.join(zh)
    if sorted(PH.findall(s_all)) != sorted(PH.findall(z_all)):
        return None, '占位符 {n} 必须每个恰好出现一次：' + ' '.join(sorted(set(PH.findall(s_all)), key=int))
    if kind == 'menu':
        for a, b in zip(src, zh):
            if sorted(PH.findall(a)) != sorted(PH.findall(b)):
                return None, '每个选项里的占位符要留在对应的选项里'
    if sorted(c.upper() for c in COLOR.findall(s_all)) != sorted(c.upper() for c in COLOR.findall(z_all)):
        return None, '颜色代码 ^XXXXXX 必须原样保留且数量相同：' + ' '.join(COLOR.findall(s_all))
    if sorted(TAG.findall(s_all)) != sorted(TAG.findall(z_all)):
        return None, '尖括号标签必须原样保留：' + ' '.join(TAG.findall(s_all))
    if INFO.findall(s_all) != INFO.findall(z_all):
        return None, '<INFO> 里的内容不能改动'
    if sorted(FMT.findall(s_all)) != sorted(FMT.findall(z_all)):
        return None, '格式符 %s %d 等必须保留：' + ' '.join(FMT.findall(s_all))
    if kind == 'name':
        if not CJK.search(zh[0]) or len(zh[0].encode('gbk', 'replace')) > 23 or re.search(r'[\[\]#:]', zh[0]):
            return None, '名字最多 11 个汉字，要有中文，不要方括号、# 和冒号'
    if kind == 'data' and s_all.count(':') != z_all.count(':'):
        return None, f'英文冒号 ":" 的个数必须与原文相同（{s_all.count(":")} 个）'
    if kind == 'mes' and src and re.fullmatch(r'\[.+\]', src[0].strip()) and not re.fullmatch(r'\[.+\]', zh[0]):
        return None, '第一行是说话人，必须单独一行写成 [中文名字]'
    # something was translated
    plain = COLOR.sub('', PH.sub('', TAG.sub('', s_all)))
    plain = KEEP_EN.sub('', plain)   # words that stay English in Chinese text too
    if re.search(r'[A-Za-z]{3,}', plain) and not CJK.search(z_all):
        if not unit.get('typed'):
            return None, '没有翻译成中文'
    bad = [ch for x in zh for ch in x if not _gbk_ok(ch) and ch not in FALLBACK]
    if bad:
        return None, '含有 GBK 无法显示的字符，请换成普通汉字或标点：' + ''.join(bad[:5])
    if sum(len(x) for x in zh) > 4 * len(s_all) + 60:
        return None, '译文过长'
    return zh, None


def _gbk_ok(ch):
    try:
        ch.encode('gbk')
        return True
    except UnicodeEncodeError:
        return False


# --- talking to opencode ---------------------------------------------------------------------
def ask(prompt, title):
    cmd = [OPENCODE, 'run', '--agent', AGENT, '-m', MODEL, '--format', 'json', '--archived', '--title', title, prompt]
    # own process group: on a timeout the whole tree goes, or its children keep the pipes open
    # and communicate() waits for ever
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=AGENT_DIR,
                         start_new_session=True)
    try:
        out, errout = p.communicate(timeout=900)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        raise RuntimeError('opencode did not answer in 15 minutes')
    texts, err = [], None
    for line in out.splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        part = e.get('part') or {}
        if e.get('type') == 'text' and part.get('text'):
            texts.append(part['text'])
        if e.get('type') == 'error' or 'error' in e:
            err = json.dumps(e, ensure_ascii=False)[:500]
    if not texts:
        raise RuntimeError(f'no answer (exit {p.returncode}): {err or errout[-500:]}')
    text = ''.join(texts)
    a, b = text.find('{'), text.rfind('}')
    if a < 0 or b < a:
        raise RuntimeError('answer has no JSON object: ' + text[:200])
    return json.loads(text[a:b + 1])


def build_prompt(batch, gloss, notes):
    text = '\n'.join('\n'.join(u['src']) for u in batch)
    terms = gloss.pick(text)
    items = []
    for i, u in enumerate(batch):
        d = {'id': str(i), 'kind': u['kind'], 'npc': u['npc'], 'src': u['src']}
        if u['ph']:
            d['ph'] = {str(k): v for k, v in enumerate(u['ph'])}
        if u.get('typed'):
            d['typed'] = True
        if notes.get(u['key']):
            d['上次的问题'] = notes[u['key']]
        items.append(d)
    gl = '\n'.join(f'{en} = {zh}' for en, zh in terms) or '（本批没有命中术语）'
    files = sorted({u['file'] for u in batch})
    return (RULES + '\n\n术语表（本批相关）：\n' + gl + '\n\n来源文件（仅供了解场景，不需要打开）：' + ', '.join(files) +
            '\n\n输入：\n' + json.dumps(items, ensure_ascii=False, indent=0))


def batches(units, limit_chars=BATCH_CHARS):
    cur, size, cur_file = [], 0, None
    for u in units:
        n = sum(len(x) for x in u['src']) + 20
        if cur and (size + n > limit_chars or len(cur) >= BATCH_UNITS or u['file'] != cur_file):
            yield cur
            cur, size = [], 0
        cur.append(u)
        size += n
        cur_file = u['file']
    if cur:
        yield cur


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('units')
    ap.add_argument('tm')
    ap.add_argument('glossary')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--limit', type=int, default=0, help='stop after this many batches')
    ap.add_argument('--only', default='', help='regex on file path')
    ap.add_argument('--log', default=None)
    ap.add_argument('--learn', action='append', default=[], help='another TM to learn speaker names from')
    args = ap.parse_args()

    gloss = Glossary(args.glossary, Path(__file__).with_name('glossary_core.tsv'))
    done = {}
    if os.path.exists(args.tm):
        for line in open(args.tm, encoding='utf-8'):
            if line.strip():
                r = json.loads(line)
                done[r['key']] = r
                gloss.learn(r['src'], r['zh'], r.get('kind'))
    for path in args.learn:
        for line in open(path, encoding='utf-8'):
            if line.strip():
                r = json.loads(line)
                gloss.learn(r['src'], r['zh'], r.get('kind'))
    seen, todo = set(done), []
    for line in open(args.units, encoding='utf-8'):
        u = json.loads(line)
        if u['key'] in seen or (args.only and not re.search(args.only, u['file'])):
            continue
        seen.add(u['key'])
        todo.append(u)

    def rank(u):
        for i, p in enumerate(PRIORITY):
            if u['file'].startswith(p):
                return i
        return len(PRIORITY)
    order = {}
    for u in todo:
        order.setdefault(u['file'], len(order))
    todo.sort(key=lambda u: (rank(u), order[u['file']], u['line']))

    lock = threading.Lock()
    log_lock = threading.Lock()   # log() is called while `lock` is held: it needs a lock of its own
    tm_fh = open(args.tm, 'a', encoding='utf-8')
    log_fh = open(args.log or args.tm + '.log', 'a', encoding='utf-8')
    stats = {'ok': 0, 'retry': 0, 'fail': 0, 'calls': 0, 'errors': 0}
    tries, notes = {}, {}
    t0 = time.time()

    def log(msg):
        with log_lock:
            log_fh.write(time.strftime('%H:%M:%S ') + msg + '\n')
            log_fh.flush()

    def run_batch(batch, n):
        title = f'cz-i18n {n}'
        try:
            ans = ask(build_prompt(batch, gloss, notes), title)
        except Exception as e:  # network, quota, bad JSON: the whole batch goes back
            with lock:
                stats['errors'] += 1
                back = []
                for u in batch:
                    tries[u['key']] = tries.get(u['key'], 0) + 1
                    if tries[u['key']] >= MAX_TRIES + 2:
                        stats['fail'] += 1
                    else:
                        back.append(u)
            log(f'batch {n} error: {e}')
            time.sleep(20)
            return back
        with lock:
            stats['calls'] += 1
        again = []
        for i, u in enumerate(batch):
            zh, problem = check(u, ans.get(str(i)))
            if zh is not None:
                rec = {'key': u['key'], 'kind': u['kind'], 'src': u['src'], 'zh': zh}
                with lock:
                    tm_fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
                    stats['ok'] += 1
                    gloss.learn(u['src'], zh, u['kind'])
            else:
                with lock:
                    tries[u['key']] = tries.get(u['key'], 0) + 1
                    notes[u['key']] = problem
                    if tries[u['key']] >= MAX_TRIES:
                        stats['fail'] += 1
                        log(f'gave up {u["file"]}:{u["line"]} {u["src"][:2]} -> {problem}')
                    else:
                        stats['retry'] += 1
                        again.append(u)
                        log(f'retry {u["file"]}:{u["line"]} -> {problem}')
        with lock:
            tm_fh.flush()
        return again

    total = len(todo)
    log(f'start: {total} units to translate, model {MODEL}')
    queue = list(batches(todo))
    if args.limit:
        queue = queue[:args.limit]
    n = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {}
        while queue or futs:
            while queue and len(futs) < args.workers:
                b = queue.pop(0)
                n += 1
                futs[ex.submit(run_batch, b, n)] = n
            fin = next(as_completed(futs))
            futs.pop(fin)
            back = fin.result()
            if back:
                # failed units are retried in a batch of their own, after a pause if opencode errored
                queue.extend(batches(back, BATCH_CHARS // 2))
            el = time.time() - t0
            log(f"progress ok={stats['ok']}/{total} retry={stats['retry']} fail={stats['fail']} "
                f"calls={stats['calls']} errors={stats['errors']} queued={len(queue)} {el / 60:.1f}min")
    tm_fh.close()
    print(json.dumps(stats))


if __name__ == '__main__':
    main()

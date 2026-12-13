"""Finds the player-visible text in rAthena NPC scripts and writes translations back.

The text is pulled out as translation units:
  mes   - a run of consecutive `mes` statements (one dialogue page); translated as a whole and
          written back as any number of `mes` lines
  menu  - the options of one select()/prompt()/menu; the option count must not change
  line  - one string argument of npctalk, announce, dispbottom, F_Navi() and the like
  frag  - a string inside an expression of one of the above, e.g. (Sex ? "sir" : "madam")

Code inside a unit's text becomes a numbered placeholder {0}, {1}... and is put back unchanged,
so variables, function calls and colour codes survive whatever order the translation uses.
Only strings in these display positions are touched: map names, NPC names used as references,
variable names and comparisons are never extracted.
"""
import hashlib
import re

# statement -> indexes of the arguments that are shown to the player (None: every argument)
STATEMENTS = {
    'mes': None, 'npctalk': [0], 'announce': [0], 'mapannounce': [1], 'areaannounce': [5],
    'dispbottom': [0], 'message': [1], 'unittalk': [1], 'showscript': [0], 'waitingroom': [0],
    'instance_announce': [1], 'mesf': [0],
}
MENU_FUNCS = {'select', 'prompt'}
# function -> argument index shown to the player, when that argument is a plain string.
# sprintf counts only inside a display statement: elsewhere it often builds variable names.
TEXT_FUNCS = {'F_Navi': 0}
FRAG_FUNCS = {'F_Navi': 0, 'sprintf': 0}
COMPARE = {'==', '!=', '<', '>', '<=', '>=', '&&', '||', '!'}
STMT_START = {';', '{', '}', ':'}
OPS = ['==', '!=', '<=', '>=', '&&', '||', '<<', '>>', '+=', '-=', '*=', '/=', '%=', '++', '--', '::']
IDENT_START = re.compile(r"[A-Za-z_.@$'#]")
IDENT_CHAR = re.compile(r"[A-Za-z0-9_.@$'#]")
PH = re.compile(r'\{(\d+)\}')


class Tok:
    __slots__ = ('kind', 'start', 'end', 'text')

    def __init__(self, kind, start, end, text):
        self.kind, self.start, self.end, self.text = kind, start, end, text

    def __repr__(self):
        return f'{self.kind}:{self.text!r}'


def lex(src):
    toks, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c in ' \t\r\n':
            i += 1
        elif src.startswith('//', i):
            j = src.find('\n', i)
            j = n if j < 0 else j
            toks.append(Tok('cmt', i, j, src[i:j]))
            i = j
        elif src.startswith('/*', i):
            j = src.find('*/', i + 2)
            j = n if j < 0 else j + 2
            toks.append(Tok('cmt', i, j, src[i:j]))
            i = j
        elif c == '"':
            j = i + 1
            while j < n and src[j] != '"' and src[j] != '\n':
                j += 2 if src[j] == '\\' else 1
            j = min(j, n - 1)
            toks.append(Tok('str', i, j + 1, src[i:j + 1]))
            i = j + 1
        elif c.isdigit():
            m = re.compile(r'0[xX][0-9a-fA-F]+|\d+').match(src, i)
            toks.append(Tok('num', i, m.end(), m.group()))
            i = m.end()
        elif IDENT_START.match(c):
            j = i + 1
            while j < n and IDENT_CHAR.match(src[j]):
                j += 1
            toks.append(Tok('id', i, j, src[i:j]))
            i = j
        else:
            op = next((o for o in OPS if src.startswith(o, i)), c)
            toks.append(Tok('op', i, i + len(op), op))
            i += len(op)
    return toks


def unescape(lit):
    """Script string literal (with quotes) -> its text."""
    return re.sub(r'\\(.)', r'\1', lit[1:-1])


def escape(text):
    """Text -> body of a script string literal. The map-server does not treat a backslash as an
    escape when it follows a byte above 0x7e, so `\\"` after a Chinese character would end the
    string: ASCII quotes become Chinese quotes and backslashes are dropped instead."""
    out, opening = [], True
    # a line break inside a script string is a syntax error
    text = re.sub(r'[\r\n\t]+', ' ', text)
    for ch in text.replace('\\', ''):
        if ch == '"':
            out.append('\u201c' if opening else '\u201d')
            opening = not opening
        else:
            out.append(ch)
    return ''.join(out)


def looks_like_text(s):
    """False for strings that are identifiers rather than prose (map names, labels, events)."""
    if not re.search(r'[A-Za-z]', s):
        return False
    if re.fullmatch(r'[a-z0-9_@#.-]+', s) or re.fullmatch(r'[A-Z][A-Za-z0-9_]*::On\w+', s) or s.startswith('::'):
        return False
    return True


NEUTRAL_CALLS = {'if', 'while', 'for', 'switch', 'return'}
DISPLAY_CALLS = set(STATEMENTS) | MENU_FUNCS | set(FRAG_FUNCS) | {'menu'}


def looks_like_prose(s, strict=False):
    """Data strings (array values, assignments, function arguments) that read as text."""
    if not re.search(r'[A-Za-z]', s) or '::' in s:
        return False
    core = re.sub(r'\^[0-9A-Fa-f]{6}', '', s).strip()
    if not re.search(r'[A-Za-z]', core):
        return False
    # script code kept in a string, e.g. a questinfo condition
    if re.search(r'[A-Za-z_]\(|==|!=|>=|<=|&&|\|\||\.@|\$@|::', core):
        return False
    if ' ' not in core:
        if strict or '_' in core or '.' in core.rstrip('.!?') or '/' in core:
            return False
        if not core[0].isupper():
            return False
    return True


class Expr:
    """One argument expression, as the list of its code tokens (no comments)."""

    def __init__(self, toks):
        self.toks = toks

    def top_level(self):
        """Yields (index, tok, depth) with depth counting (, [ nesting."""
        d = 0
        for i, t in enumerate(self.toks):
            if t.kind == 'op' and t.text in ')]':
                d -= 1
            yield i, t, d
            if t.kind == 'op' and t.text in '([':
                d += 1

    def terms(self):
        """Splits on top-level '+'. None when another top-level operator makes that unsafe."""
        parts, cur = [], []
        for _, t, d in self.top_level():
            if d == 0 and t.kind == 'op' and t.text == '+':
                parts.append(cur)
                cur = []
                continue
            if d == 0 and t.kind == 'op' and t.text in ('?', ':', '-', '*', '/', '%', '==', '!=', '<', '>', '<=', '>=', '&&', '||', '!', '&', '|', '^', '=', '+=', '-=', '<<', '>>'):
                return None
            cur.append(t)
        parts.append(cur)
        if any(not p for p in parts):
            return None
        return parts


class Unit:
    def __init__(self, kind, src_lines, placeholders, span, npc, line_no, extra=None):
        self.kind = kind                # mes | menu | line | frag
        self.src = src_lines            # list of templates with {n} placeholders
        self.ph = placeholders          # list of (start, end, wrap) source spans, by number
        self.span = span                # (start, end) of the text this unit replaces
        self.npc = npc
        self.line_no = line_no
        self.extra = extra or {}
        self.frags = []                 # nested frag units inside placeholders
        self.key = hashlib.sha1((kind + '\x1f' + '\x1e'.join(src_lines)).encode()).hexdigest()[:16]


class Script:
    """One script file. Files that are not valid UTF-8 hold Korean (EUC-KR) bytes, often in
    client file names such as cutin images: those are read byte for byte (latin-1) so every
    byte outside the translated text is written back unchanged."""

    def __init__(self, path, raw):
        self.path = path
        try:
            self.src, self.mode = raw.decode('utf-8'), 'utf8'
        except UnicodeDecodeError:
            self.src, self.mode = raw.decode('latin-1'), 'bytes'
        src = self.src
        self.toks = lex(src)
        self.code = [t for t in self.toks if t.kind != 'cmt']
        self.units = []
        self._npc_at = self._npc_headers()
        self._extract()

    # --- helpers -----------------------------------------------------------------------------
    def _npc_headers(self):
        heads = []
        for m in re.finditer(r'^[^\t\n/]*\t(?:script|shop|cashshop|itemshop|pointshop|marketshop|duplicate\([^)]*\))\t([^\t\n]+)\t', self.src, re.M):
            heads.append((m.start(), m.group(1)))
        if not heads:
            for m in re.finditer(r'^function\tscript\t([^\t\n]+)\t', self.src, re.M):
                heads.append((m.start(), m.group(1)))
        return heads

    def npc_at(self, pos):
        name = ''
        for start, n in self._npc_at:
            if start > pos:
                break
            name = n
        return name

    def text(self, lit):
        t = unescape(lit)
        if self.mode == 'bytes':
            t = t.encode('latin-1').decode('cp949', errors='replace')
        return t

    def line_of(self, pos):
        return self.src.count('\n', 0, pos) + 1

    def _args(self, i):
        """From code index i (first token of the argument list), split args until ';' or the
        closing paren at depth 0. Returns (list of token lists, index of terminator)."""
        args, cur, d = [], [], 0
        while i < len(self.code):
            t = self.code[i]
            if t.kind == 'op':
                if t.text in '([':
                    d += 1
                elif t.text in ')]':
                    if d == 0:
                        break
                    d -= 1
                elif t.text == ';' and d == 0:
                    break
                elif t.text == ',' and d == 0:
                    args.append(cur)
                    cur = []
                    i += 1
                    continue
                elif t.text in '{}':
                    return None, i
            cur.append(t)
            i += 1
        args.append(cur)
        return args, i

    def _template(self, toks):
        """Token list of one argument -> (template, placeholders, frags) or None if no text."""
        terms = Expr(toks).terms()
        if terms is None:
            terms = [toks]
        # leading non-string terms are evaluated as arithmetic before the first string: keep together
        first_lit = next((k for k, tm in enumerate(terms) if len(tm) == 1 and tm[0].kind == 'str'), None)
        if first_lit is None:
            groups = [terms]
        else:
            groups = ([terms[:first_lit]] if first_lit else []) + [[tm] for tm in terms[first_lit:]]
        tpl, ph, frags, has_text = '', [], [], False
        for g in groups:
            if len(g) == 1 and len(g[0]) == 1 and g[0][0].kind == 'str':
                text = self.text(g[0][0].text)
                tpl += text.replace('{', '｛').replace('}', '｝')
                has_text = has_text or bool(re.search(r'[A-Za-z]', text))
                continue
            flat = [t for term in g for t in term]
            start, end = flat[0].start, flat[-1].end
            wrap = len(g) > 1 or any(d == 0 and t.kind == 'op' and t.text not in '()[]' for _, t, d in Expr(flat).top_level())
            tpl += '{%d}' % len(ph)
            ph.append((start, end, wrap))
            frags += self._frags(flat)
        if not has_text and not frags:
            return None
        return tpl, ph, frags

    def _frags(self, toks):
        """String literals inside a placeholder expression that are shown as text."""
        out, stack = [], []     # stack of (is_call, func name, arg index)
        prev = None
        for k, t in enumerate(toks):
            if t.kind == 'op' and t.text in '([':
                is_call = t.text == '(' and prev is not None and prev.kind == 'id'
                stack.append([is_call, prev.text if is_call else None, 0, t.text])
            elif t.kind == 'op' and t.text in ')]':
                if stack:
                    stack.pop()
            elif t.kind == 'op' and t.text == ',' and stack:
                stack[-1][2] += 1
            elif t.kind == 'str':
                nxt = toks[k + 1] if k + 1 < len(toks) else None
                text = self.text(t.text)
                ok = looks_like_text(text)
                if prev is not None and prev.kind == 'op' and prev.text in COMPARE:
                    ok = False
                if nxt is not None and nxt.kind == 'op' and nxt.text in COMPARE:
                    ok = False
                if ok and stack:
                    is_call, fn, argi, br = stack[-1]
                    if br == '[':
                        ok = False
                    elif is_call:
                        ok = FRAG_FUNCS.get(fn) == argi
                if ok:
                    u = Unit('frag', [text.replace('{', '｛').replace('}', '｝')], [], (t.start, t.end), self.npc_at(t.start), self.line_of(t.start))
                    out.append(u)
            prev = t
        return out

    def _stmt_start(self, i):
        if i == 0:
            return 'plain'
        p = self.code[i - 1]
        if p.kind == 'op' and p.text in STMT_START:
            return 'plain'
        if (p.kind == 'op' and p.text == ')') or (p.kind == 'id' and p.text == 'else'):
            return 'cond'
        return None

    # --- extraction --------------------------------------------------------------------------
    def _extract(self):
        claimed = []
        code, i = self.code, 0
        block = None    # current mes block: dict(lines, ph, frags, start, end, last_idx)
        while i < len(code):
            t = code[i]
            if t.kind == 'id' and t.text in STATEMENTS and self._stmt_start(i) and i + 1 < len(code) and not (code[i + 1].kind == 'op' and code[i + 1].text in ('=', '+=', '-=', ',', ';', '[') ):
                how = self._stmt_start(i)
                j = i + 1
                paren = code[j].kind == 'op' and code[j].text == '('
                args, end = self._args(j + 1 if paren else j)
                if args is None or end >= len(code):
                    i += 1
                    continue
                if paren:
                    if end + 1 >= len(code) or code[end + 1].text != ';':
                        i += 1
                        continue
                    end += 1
                semi = code[end]
                which = STATEMENTS[t.text]
                if t.text == 'mes':
                    lines = []
                    for a in args:
                        if not a:
                            lines = None
                            break
                        r = self._template(a)
                        lines.append((r, a))
                    if lines is None:
                        i = end + 1
                        continue
                    contiguous = (block is not None and how == 'plain' and not block['cond'] and block['last_idx'] == i - 1)
                    if not contiguous:
                        self._flush(block)
                        block = {'items': [], 'start': t.start, 'cond': how == 'cond', 'npc': self.npc_at(t.start), 'line': self.line_of(t.start)}
                    block['items'] += lines
                    block['end'] = semi.end
                    block['last_idx'] = end
                    claimed.append((t.start, semi.end))
                    i = end + 1
                    continue
                self._flush(block)
                block = None
                for k, a in enumerate(args):
                    if (which is None or k in which) and a:
                        r = self._template(a)
                        if r:
                            tpl, ph, frags = r
                            u = Unit('line', [tpl], ph, (a[0].start, a[-1].end), self.npc_at(t.start), self.line_of(t.start), {'stmt': t.text})
                            u.frags = frags
                            self.units.append(u)
                claimed.append((t.start, semi.end))
                i = end + 1
                continue
            if t.kind == 'id' and t.text == 'menu' and self._stmt_start(i):
                self._flush(block)
                block = None
                args, end = self._args(i + 1)
                if args:
                    self._menu(args[0::2], t)
                    claimed.append((t.start, code[min(end, len(code) - 1)].end))
                i = end + 1
                continue
            i += 1
        self._flush(block)
        # function-style text outside the statements above
        for i, t in enumerate(code):
            if t.kind != 'id' or i + 1 >= len(code) or code[i + 1].text != '(':
                continue
            if any(s <= t.start < e for s, e in claimed):
                continue
            if t.text in MENU_FUNCS:
                args, end = self._args(i + 2)
                if args:
                    self._menu(args, t)
            elif t.text in TEXT_FUNCS:
                args, end = self._args(i + 2)
                k = TEXT_FUNCS[t.text]
                if args and len(args) > k and len(args[k]) == 1 and args[k][0].kind == 'str':
                    lit = args[k][0]
                    text = self.text(lit.text)
                    if looks_like_text(text):
                        self.units.append(Unit('line', [text.replace('{', '｛').replace('}', '｝')], [], (lit.start, lit.end), self.npc_at(t.start), self.line_of(t.start), {'stmt': t.text}))
        self.units.sort(key=lambda u: u.span[0])

    def _menu(self, args, t):
        opts, parts = [], []
        for a in args:
            if not a:
                return
            r = self._template(a)
            if r is None:
                parts.append(None)
                continue
            tpl, ph, frags = r
            parts.append((a, tpl, ph, frags))
        if not any(parts):
            return
        # one unit per argument keeps placeholder numbering local to that argument
        for p in parts:
            if p is None:
                continue
            a, tpl, ph, frags = p
            u = Unit('menu', tpl.split(':'), ph, (a[0].start, a[-1].end), self.npc_at(t.start), self.line_of(t.start), {'stmt': t.text})
            u.frags = frags
            self.units.append(u)

    def _flush(self, block):
        if not block or not block['items']:
            return
        lines, ph, frags = [], [], []
        texty = False
        for r, a in block['items']:
            if r is None:
                # no text in this argument: keep it as one placeholder line
                n = len(ph)
                wrap = any(d == 0 and t.kind == 'op' for _, t, d in Expr(a).top_level())
                ph.append((a[0].start, a[-1].end, wrap))
                lines.append('{%d}' % n)
                continue
            tpl, p, f = r
            off = len(ph)
            lines.append(PH.sub(lambda m: '{%d}' % (int(m.group(1)) + off), tpl))
            ph += p
            frags += f
            texty = True
        if not texty and not frags:
            return
        indent = re.match(r'[ \t]*', self.src[self.src.rfind('\n', 0, block['start']) + 1:]).group()
        u = Unit('mes', lines, ph, (block['start'], block['end']), block['npc'], block['line'], {'indent': indent, 'cond': block['cond']})
        u.frags = frags
        if not texty:
            # only fragments carry text: no need to translate the page itself
            u.kind = 'shell'
        self.units.append(u)

    # --- data strings ------------------------------------------------------------------------
    def literal_contexts(self):
        """Yields (text, context) for every string literal; context is 'data', 'data_strict',
        'ident' (an argument that the server reads as a name) or None (display, comparison)."""
        for k, t in enumerate(self.code):
            if t.kind == 'str':
                yield self.text(t.text), self._context(k)

    def _context(self, k):
        code = self.code
        nxt = code[k + 1] if k + 1 < len(code) else None
        if nxt is not None and nxt.kind == 'op' and nxt.text in COMPARE:
            return None
        j, commas = k - 1, 0
        while j >= 0:
            t = code[j]
            if t.kind == 'op':
                if t.text in (')', ']'):
                    d = 0
                    while j >= 0:
                        if code[j].kind == 'op' and code[j].text in (')', ']'):
                            d += 1
                        elif code[j].kind == 'op' and code[j].text in ('(', '['):
                            d -= 1
                            if d == 0:
                                break
                        j -= 1
                    j -= 1
                    continue
                if t.text in COMPARE:
                    return None
                if t.text == ',':
                    commas += 1
                elif t.text in ('=', '+='):
                    if commas:
                        return 'ident'
                    lhs = code[j - 1] if j > 0 else None
                    if lhs is not None and lhs.kind == 'op' and lhs.text == ']':
                        d, i = 0, j - 1
                        while i >= 0:
                            if code[i].text == ']':
                                d += 1
                            elif code[i].text == '[':
                                d -= 1
                                if d == 0:
                                    break
                            i -= 1
                        lhs = code[i - 1] if i > 0 else None
                    return 'data' if lhs is not None and lhs.kind == 'id' and lhs.text.endswith('$') else 'ident'
                elif t.text == '(':
                    fn = code[j - 1] if j > 0 else None
                    if fn is not None and fn.kind == 'id':
                        if fn.text in NEUTRAL_CALLS:
                            return None
                        return self._call_context(fn.text, commas)
                    if commas:
                        return 'ident'
                elif t.text == '[':
                    return 'ident'
                elif t.text in (';', '{', '}'):
                    return 'ident'
            elif t.kind == 'id':
                if t.text == 'return':
                    return 'data' if not commas else 'ident'
                if j == 0 or self._stmt_start(j):
                    return self._call_context(t.text, commas)
            j -= 1
        return 'ident'

    @staticmethod
    def _call_context(name, idx):
        if name in STATEMENTS:
            which = STATEMENTS[name]
            return None if which is None or idx in which else 'ident'
        if name in MENU_FUNCS or name == 'menu':
            return None
        if name in FRAG_FUNCS:
            return None if idx == FRAG_FUNCS[name] else 'ident'
        if name in ('setarray', 'set') and idx >= 1:
            return 'data'
        if name in ('callfunc', 'callsub') and idx >= 1:
            return 'data_strict'
        if name.startswith('F_') and name not in FRAG_FUNCS:
            return 'data_strict'
        return 'ident'

    def add_data_units(self, data):
        """Every literal whose text is in data (a set of texts that are only ever used as text)
        becomes a unit, so arrays and the comparisons against them change together."""
        frag_spans = {f.span for u in self.units for f in u.frags}
        for t in self.code:
            if t.kind != 'str':
                continue
            text = self.text(t.text)
            if text not in data or (t.start, t.end) in frag_spans:
                continue
            owner = next((u for u in self.units if u.span[0] <= t.start < u.span[1]), None)
            u = Unit('data', [text.replace('{', '\uff5b').replace('}', '\uff5d')], [], (t.start, t.end), self.npc_at(t.start), self.line_of(t.start))
            if owner is None:
                self.units.append(u)
            elif any(s <= t.start < e for s, e, _ in owner.ph):
                owner.frags.append(u)
        self.units.sort(key=lambda u: u.span[0])

    # --- writing back ------------------------------------------------------------------------
    def apply(self, tm):
        """tm: key -> list of translated lines. Returns (new source, applied count, missing count)."""
        edits, applied, missing = [], 0, 0
        for u in self.units:
            frag_edits = []
            for f in u.frags:
                tr = tm.get(f.key)
                if tr:
                    frag_edits.append((f.span[0], f.span[1], '"%s"' % escape(_unbrace(tr[0]))))
                    applied += 1
                else:
                    missing += 1
            tr = tm.get(u.key) if u.kind != 'shell' else None
            if tr is not None and u.kind == 'mes':
                # a translated line that holds line breaks becomes several lines
                tr = [part for line in tr for part in re.split(r'\r\n|\r|\n', line)]
            if tr is None:
                if u.kind != 'shell':
                    missing += 1
                edits += frag_edits
                continue
            applied += 1
            edits.append((u.span[0], u.span[1], self._render(u, tr, frag_edits)))
        segs, pos = [], 0
        for s, e, text in sorted(edits):
            if s < pos:
                raise ValueError(f'{self.path}: overlapping edits at {self.line_of(s)}')
            segs.append((self.src[pos:s], False))
            segs.append((text, True))
            pos = e
        segs.append((self.src[pos:], False))
        return segs, applied, missing

    def encode(self, segs, charset='gbk'):
        """Segments from apply() -> bytes for a client using charset. Original bytes of a
        byte-mode file are kept as they are; everything else is converted."""
        out = bytearray()
        for text, new in segs:
            if self.mode == 'bytes' and not new:
                out += text.encode('latin-1')
            else:
                out += to_charset(text, charset)
        return bytes(out)


    def _ph_src(self, u, n, frag_edits):
        s, e, wrap = u.ph[n]
        text, pos = [], s
        for fs, fe, ft in frag_edits:
            if s <= fs and fe <= e:
                text.append(self.src[pos:fs])
                text.append(ft)
                pos = fe
        text.append(self.src[pos:e])
        code = ''.join(text)
        return '(' + code + ')' if wrap else code

    def _expr(self, u, tpl, frag_edits):
        segs = []
        for k, piece in enumerate(PH.split(tpl)):
            if k % 2:
                segs.append(self._ph_src(u, int(piece), frag_edits))
            elif piece:
                segs.append('"%s"' % escape(_unbrace(piece)))
        if not segs:
            return '""'
        if not segs[0].startswith('"'):
            segs.insert(0, '""')
        return ' + '.join(segs)

    def _render(self, u, tr, frag_edits):
        if u.kind == 'mes':
            ind = u.extra['indent']
            body = ('\n' + ind).join('mes %s;' % self._expr(u, line, frag_edits) for line in tr)
            if u.extra['cond']:
                return '{ ' + body + ' }' if len(tr) > 1 else body
            return body
        if u.kind == 'menu':
            return self._expr(u, ':'.join(tr), frag_edits)
        return self._expr(u, tr[0], frag_edits)


def _unbrace(s):
    return s.replace('｛', '{').replace('｝', '}')


def to_charset(text, charset='gbk'):
    try:
        return text.encode(charset)
    except UnicodeEncodeError:
        pass
    out = bytearray()
    for ch in text:
        try:
            out += ch.encode(charset)
        except UnicodeEncodeError:
            out += FALLBACK.get(ch, '?').encode(charset)
    return bytes(out)


# characters GBK lacks -> the nearest it has (every value must be in GBK)
FALLBACK = {'\u2013': '-', '\u00a0': ' ', '\u2665': '\uff5e', '\u2661': '\uff5e',
            '\u25b6': '\u2192', '\u25ba': '\u2192', '\u25c0': '\u2190', '\u25c4': '\u2190'}


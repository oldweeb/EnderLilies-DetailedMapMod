"""Syntax check of a Lua 5.4 script without Lua (none on this PC): python lua_check.py FILE.lua

Parses the whole file like Lua's own parser does (lparser.c grammar) and reports the first syntax
error with its line, plus the limit that broke the mod once: at most 200 local variables active at a
time in one function (numeric for loops add 3 hidden ones, generic for loops 4). Also lists names that
are used where their `local` is not visible yet but that are declared local further down: there Lua
reads a global of that name (nil), a mistake that only shows when that code runs.
"""
import re
import sys

MAXVARS = 200
KEYWORDS = set('and break do else elseif end false for function goto if in local nil not or repeat '
               'return then true until while'.split())
BINARY = {'or': 1, 'and': 2, '<': 3, '>': 3, '<=': 3, '>=': 3, '~=': 3, '==': 3, '|': 4, '~': 5, '&': 6,
          '<<': 7, '>>': 7, '..': 9, '+': 10, '-': 10, '*': 11, '/': 11, '//': 11, '%': 11, '^': 14}
RIGHT = {'..': 8, '^': 13}          # right associative: right priority
UNARY_PRI = 12
SYMBOLS = sorted('... .. == ~= <= >= << >> // :: + - * / % ^ # & ~ | < > = ( ) { } [ ] ; : , .'.split(),
                 key=len, reverse=True)


class LuaError(Exception):
    pass


def tokenize(src):
    toks = []
    i, line, n = 0, 1, len(src)
    while i < n:
        c = src[i]
        if c == '\n':
            line += 1; i += 1; continue
        if c in ' \t\r\f\v':
            i += 1; continue
        if src.startswith('--', i):
            m = re.match(r'--\[(=*)\[', src[i:])
            if m:
                end = src.find(']' + m[1] + ']', i)
                if end < 0:
                    raise LuaError(f'line {line}: unfinished long comment')
                line += src.count('\n', i, end); i = end + len(m[1]) + 2
            else:
                j = src.find('\n', i); i = n if j < 0 else j
            continue
        m = re.match(r'\[(=*)\[', src[i:])
        if m:
            end = src.find(']' + m[1] + ']', i)
            if end < 0:
                raise LuaError(f'line {line}: unfinished long string')
            toks.append(('string', None, line)); line += src.count('\n', i, end); i = end + len(m[1]) + 2
            continue
        if c in '"\'':
            j = i + 1
            while True:
                if j >= n or src[j] == '\n':
                    raise LuaError(f'line {line}: unfinished string')
                if src[j] == '\\':
                    if src[j + 1:j + 2] == '\n':
                        line += 1
                    if src[j + 1:j + 2] == 'z':
                        k = j + 2
                        while k < n and src[k] in ' \t\r\n':
                            line += src[k] == '\n'; k += 1
                        j = k; continue
                    j += 2; continue
                if src[j] == c:
                    break
                j += 1
            toks.append(('string', None, line)); i = j + 1
            continue
        m = re.match(r'0[xX][0-9a-fA-F]*(\.[0-9a-fA-F]*)?([pP][+-]?\d+)?|(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?', src[i:])
        if m and m[0] and m[0] != '.':
            toks.append(('number', None, line)); i += len(m[0])
            continue
        m = re.match(r'[A-Za-z_]\w*', src[i:])
        if m:
            w = m[0]
            toks.append((w, w, line) if w in KEYWORDS else ('name', w, line)); i += len(w)
            continue
        for s in SYMBOLS:
            if src.startswith(s, i):
                toks.append((s, s, line)); i += len(s)
                break
        else:
            raise LuaError(f'line {line}: unexpected symbol {c!r}')
    toks.append(('<eof>', None, line))
    return toks


class Parser:
    def __init__(self, toks):
        self.t, self.p = toks, 0
        self.funcs = [[]]          # per function: stack of block local counts
        self.names = [[set()]]     # per function: stack of block local names
        self.peak = (0, 0)         # most locals active at once: (count, line)
        self.refs = []             # (name, line) of names not visible as locals where used

    # helpers
    def kind(self, k=0):
        return self.t[self.p + k][0]

    def line(self):
        return self.t[self.p][2]

    def err(self, msg):
        tok = self.t[self.p]
        near = tok[1] if tok[1] else tok[0]
        raise LuaError(f'line {tok[2]}: {msg} near {near!r}')

    def check(self, k):
        if self.kind() != k:
            self.err(f"'{k}' expected")

    def take(self, k):
        self.check(k); self.p += 1

    def test(self, k):
        if self.kind() == k:
            self.p += 1; return True
        return False

    # locals
    def active(self):
        return sum(self.funcs[-1])

    def visible(self, name):
        return any(name in b for f in self.names for b in f)

    def ref(self, name):
        if not self.visible(name):
            self.refs.append((name, self.t[self.p - 1][2]))

    def add_locals(self, n, names=()):
        for nm in names:
            self.names[-1][-1].add(nm)
        for _ in range(n):
            if self.active() + 1 > MAXVARS:
                raise LuaError(f'line {self.line()}: too many local variables (limit is {MAXVARS})')
            self.funcs[-1][-1] += 1
        if self.active() > self.peak[0] and len(self.funcs) == 1:
            self.peak = (self.active(), self.line())

    def block(self, new_scope=True):
        if new_scope:
            self.funcs[-1].append(0)
            self.names[-1].append(set())
        while self.kind() not in ('return', 'end', 'else', 'elseif', 'until', '<eof>'):
            self.statement()
        if self.kind() == 'return':
            self.p += 1
            if self.kind() not in ('end', 'else', 'elseif', 'until', '<eof>', ';'):
                self.explist()
            self.test(';')
        if new_scope:
            self.funcs[-1].pop()
            self.names[-1].pop()

    def statement(self):
        k = self.kind()
        if k == ';':
            self.p += 1
        elif k == 'if':
            self.p += 1; self.expr(); self.take('then'); self.block()
            while self.kind() == 'elseif':
                self.p += 1; self.expr(); self.take('then'); self.block()
            if self.test('else'):
                self.block()
            self.take('end')
        elif k == 'while':
            self.p += 1; self.expr(); self.take('do'); self.block(); self.take('end')
        elif k == 'do':
            self.p += 1; self.block(); self.take('end')
        elif k == 'for':
            self.p += 1; self.check('name'); first = self.t[self.p][1]; self.p += 1
            self.funcs[-1].append(0); self.names[-1].append(set())
            if self.test('='):
                self.expr(); self.take(','); self.expr()
                if self.test(','):
                    self.expr()
                self.add_locals(3); self.take('do'); self.add_locals(1, [first])
            else:
                names = [first]
                while self.test(','):
                    self.check('name'); names.append(self.t[self.p][1]); self.p += 1
                self.take('in'); self.explist(); self.add_locals(4); self.take('do')
                self.add_locals(len(names), names)
            self.block(); self.take('end')
            self.funcs[-1].pop(); self.names[-1].pop()
        elif k == 'repeat':
            self.p += 1
            self.funcs[-1].append(0); self.names[-1].append(set())
            self.block(new_scope=False); self.take('until'); self.expr()
            self.funcs[-1].pop(); self.names[-1].pop()
        elif k == 'function':
            self.p += 1; self.check('name'); self.p += 1; self.ref(self.t[self.p - 1][1])
            while self.test('.'):
                self.check('name'); self.p += 1
            method = False
            if self.test(':'):
                self.check('name'); self.p += 1; method = True
            self.funcbody(method)
        elif k == 'local':
            self.p += 1
            if self.test('function'):
                self.check('name'); nm = self.t[self.p][1]; self.p += 1
                self.add_locals(1, [nm]); self.funcbody()
            else:
                names = []
                while True:
                    self.check('name'); names.append(self.t[self.p][1]); self.p += 1
                    if self.test('<'):
                        self.check('name'); self.p += 1; self.take('>')
                    if not self.test(','):
                        break
                if self.test('='):
                    self.explist()
                self.add_locals(len(names), names)
        elif k == '::':
            self.p += 1; self.check('name'); self.p += 1; self.take('::')
        elif k == 'break':
            self.p += 1
        elif k == 'goto':
            self.p += 1; self.check('name'); self.p += 1
        else:
            what = self.suffixedexp()
            if self.kind() in ('=', ','):
                if what not in ('name', 'field'):
                    self.err('syntax error')
                while self.test(','):
                    if self.suffixedexp() not in ('name', 'field'):
                        self.err('syntax error')
                self.take('='); self.explist()
            elif what != 'call':
                self.err('syntax error')

    def funcbody(self, method=False):
        self.funcs.append([0]); self.names.append([set(['self'] if method else [])])
        self.take('(')
        params = []
        if self.kind() != ')':
            while True:
                if self.test('...'):
                    break
                self.check('name'); params.append(self.t[self.p][1]); self.p += 1
                if not self.test(','):
                    break
        self.take(')')
        self.add_locals(len(params), params)
        self.block(new_scope=False)
        self.take('end')
        self.funcs.pop(); self.names.pop()

    def explist(self):
        self.expr()
        while self.test(','):
            self.expr()

    def primaryexp(self):
        if self.kind() == 'name':
            self.p += 1; self.ref(self.t[self.p - 1][1]); return 'name'
        if self.test('('):
            self.expr(); self.take(')'); return 'paren'
        self.err('unexpected symbol')

    def suffixedexp(self):
        what = self.primaryexp()
        while True:
            k = self.kind()
            if k == '.':
                self.p += 1; self.check('name'); self.p += 1; what = 'field'
            elif k == '[':
                self.p += 1; self.expr(); self.take(']'); what = 'field'
            elif k == ':':
                self.p += 1; self.check('name'); self.p += 1; self.args(); what = 'call'
            elif k in ('(', '{', 'string'):
                self.args(); what = 'call'
            else:
                return what

    def args(self):
        k = self.kind()
        if k == 'string':
            self.p += 1
        elif k == '{':
            self.table()
        else:
            self.take('(')
            if self.kind() != ')':
                self.explist()
            self.take(')')

    def table(self):
        self.take('{')
        while self.kind() != '}':
            if self.kind() == '[':
                self.p += 1; self.expr(); self.take(']'); self.take('='); self.expr()
            elif self.kind() == 'name' and self.kind(1) == '=':
                self.p += 2; self.expr()
            else:
                self.expr()
            if not (self.test(',') or self.test(';')):
                break
        self.take('}')

    def simpleexp(self):
        k = self.kind()
        if k in ('number', 'string', 'nil', 'true', 'false', '...'):
            self.p += 1
        elif k == '{':
            self.table()
        elif k == 'function':
            self.p += 1; self.funcbody()
        else:
            self.suffixedexp()

    def expr(self, limit=0):
        if self.kind() in ('not', '-', '#', '~'):
            self.p += 1; self.expr(UNARY_PRI)
        else:
            self.simpleexp()
        while True:
            op = self.kind()
            if op not in BINARY or BINARY[op] <= limit:
                return
            self.p += 1
            self.expr(RIGHT.get(op, BINARY[op]))


def check(path):
    src = open(path, encoding='utf-8').read()
    p = Parser(tokenize(src))
    p.block(new_scope=True)
    if p.kind() != '<eof>':
        p.err("'<eof>' expected")
    # names used before (above) their top-level `local`: Lua reads a global there
    top = set()
    for m in re.finditer(r'(?m)^local\s+(?:function\s+(\w+)|([\w\s,]+?)\s*(?:=|$|--))', src):
        if m[1]:
            top.add(m[1])
        else:
            top.update(x.strip() for x in m[2].split(',') if x.strip())
    early = sorted({(n, ln) for n, ln in p.refs if n in top}, key=lambda x: x[1])
    return p.peak, early


if __name__ == '__main__':
    ok = True
    for f in sys.argv[1:]:
        try:
            (peak, at), early = check(f)
            for n, ln in early:
                ok = False
                print(f'{f}: ERROR line {ln}: {n} is used before its local declaration (reads a global, nil)')
            if not early:
                print(f'{f}: OK (most locals active at the top level: {peak} of {MAXVARS}, at line {at})')
        except LuaError as e:
            ok = False
            print(f'{f}: ERROR {e}')
    sys.exit(0 if ok else 1)

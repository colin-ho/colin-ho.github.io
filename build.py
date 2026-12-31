"""Build a post's index.html from the post.md in its folder.

The title, description, date and preview image are in settings.txt. Charts and blocks are
pulled in by lines like ![caption](charts/x.svg) and ![caption](blocks/x.html).

python3 build.py streamvl                 build once
python3 build.py streamvl --serve 8793    preview; rebuilds each time the page is loaded
"""
import functools, html, http.server, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent
POST = sys.argv[1].strip('/')
HERE = ROOT / POST
ATTRS = re.compile(r'\s*\{((?:[#.][\w-]+\s*)+)\}$')


def quotes(t):
    """Curl straight quotes, leaving tags alone."""
    parts = re.split(r'(<[^>]+>)', t)
    for i in range(0, len(parts), 2):
        p = re.sub(r"(?<=\w)'|'(?=\d)", '’', parts[i])
        p = re.sub(r'(^|[\s(—])"', r'\1“', p)
        parts[i] = p.replace('"', '”')
    return ''.join(parts)


def inline(t):
    t = re.sub(r'`([^`]+)`', r'<code>\1</code>', t)
    t = re.sub(r'\[([^\[\]]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)', r'<a href="\2">\1</a>', t)
    t = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', t)
    t = re.sub(r'(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])', r'<em>\1</em>', t)
    t = t.replace('[TBD]', '<mark>TBD</mark>')  # results still to come
    return quotes(t)


def attrs(t):
    """Split a trailing {#id .class} off a line."""
    m = ATTRS.search(t)
    if not m:
        return t, ''
    names = m[1].split()
    ids, classes = [n[1:] for n in names if n[0] == '#'], [n[1:] for n in names if n[0] == '.']
    return t[:m.start()], (f' id="{ids[0]}"' if ids else '') + (f' class="{" ".join(classes)}"' if classes else '')


def table(lines):
    # Some editors pull the {.class} line under a table into its last row.
    if m := re.fullmatch(r'\|\s*(\{[#.][^}]*\})[\s|]*', lines[-1]):
        lines = [*lines[:-1], m[1]]
    rows = [[c.strip() for c in l.strip().strip('|').split('|')] for l in lines if not ATTRS.fullmatch(l)]
    _, extra = attrs(lines[-1]) if ATTRS.fullmatch(lines[-1]) else ('', '')
    if len(rows) < 3 or any(len(r) != len(rows[0]) for r in rows):
        raise SystemExit(f'Table starting "{lines[0][:60]}": every row needs {len(rows[0])} cells')
    row = lambda r, tag: '<tr>' + ''.join(f'<{tag}>{inline(c)}</{tag}>' for c in r) + '</tr>'
    return (f'<div class="data"><table{extra}><thead>{row(rows[0], "th")}</thead><tbody>\n'
            + '\n'.join(row(r, 'td') for r in rows[2:]) + '</tbody></table></div>')


def block(b):
    lines = b.split('\n')
    if b.startswith('<'):
        return b
    if b.startswith('|'):
        return table(lines)
    for tag, marker in (('ul', r'[-*] '), ('ol', r'\d+\. ')):
        if re.match(marker, b):
            items = [re.sub(r'\s*\n\s*', ' ', re.sub(marker, '', i, count=1)) for i in re.split(rf'\n(?={marker})', b)]
            return f'<{tag}>\n' + '\n'.join(f'<li>{inline(i)}</li>' for i in items) + f'\n</{tag}>'
    text, extra = attrs(' '.join(lines))
    if m := re.fullmatch(r'(#{2,4}) (.+)', text):
        n = len(m[1])
        return f'<h{n}{extra}>{inline(m[2])}</h{n}>'
    if m := re.fullmatch(r'!\[(.*)\]\((charts/[\w-]+\.svg)\)', text):
        file = HERE / m[2]
        if not file.exists():
            raise SystemExit(f'Missing chart: {m[2]}')
        svg = file.read_text(encoding='utf-8').strip().replace(' xmlns="http://www.w3.org/2000/svg"', '', 1)
        return f'<figure{extra}>{svg}<figcaption>{inline(m[1])}</figcaption></figure>'
    if m := re.fullmatch(r'!\[(.*)\]\((blocks/[\w-]+\.html)\)', text):
        file = HERE / m[2]
        if not file.exists():
            raise SystemExit(f'Missing block: {m[2]}')
        return file.read_text(encoding='utf-8').strip().replace('{{caption}}', inline(m[1]))
    if text.startswith('> '):
        return f'<blockquote>{inline(re.sub(r"(^| )> ", r"\1", text))}</blockquote>'
    if text.startswith('Note: '):
        return f'<p class="note"{extra}>{inline(text[6:])}</p>'
    extra = extra.replace('class="center"', 'style="text-align:center"')
    return f'<p{extra}>{inline(text)}</p>'


def build():
    body = (HERE / 'post.md').read_text(encoding='utf-8')
    settings = (HERE / 'settings.txt').read_text(encoding='utf-8')
    meta = dict(l.split(': ', 1) for l in settings.strip().split('\n'))
    body = re.sub(r'<!--.*?-->', '', body, flags=re.S)
    body = re.sub(r'^(#{2,4} .+)$', r'\n\1\n', body, flags=re.M)  # headings don't need blank lines around them
    out = '\n'.join(block(b.strip()) for b in re.split(r'\n\s*\n', body) if b.strip())
    page = (ROOT / 'template.html').read_text(encoding='utf-8').replace('{{body}}', out).replace('{{post}}', POST)
    for k, v in meta.items():
        page = page.replace('{{' + k + '}}', html.escape(v.strip(), quote=True).replace('&#x27;', "'"))
    ids = re.findall(r'\bid="([^"]+)"', page)
    if broken := sorted(set(re.findall(r'href="#([^"]+)"', page)) - set(ids)):
        raise SystemExit('Links to sections that don\'t exist: ' + ', '.join('#' + b for b in broken))
    (HERE / 'index.html').write_text(page, encoding='utf-8')


class Preview(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def do_GET(self):
        if self.path.split('?')[0] in (f'/{POST}/', f'/{POST}/index.html'):
            try:
                build()
            except (SystemExit, Exception) as e:
                body = f'<pre style="font:16px system-ui;padding:2em;white-space:pre-wrap">Can’t build post.md:\n\n{html.escape(str(e))}</pre>'.encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.end_headers()
                return self.wfile.write(body)
        super().do_GET()


if __name__ == '__main__':
    if sys.argv[2:3] == ['--serve']:
        handler = functools.partial(Preview, directory=str(ROOT))
        http.server.ThreadingHTTPServer(('127.0.0.1', int(sys.argv[3])), handler).serve_forever()
    build()
    print(f'Built {POST}/index.html')
    if n := (HERE / 'post.md').read_text(encoding='utf-8').count('[TBD]'):
        print(f'{n} placeholders left: not ready to publish')

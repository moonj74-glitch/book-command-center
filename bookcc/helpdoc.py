"""The README, shown inside the dashboard (0.4.4). A small Markdown reader for what the README uses: headings,
paragraphs, lists (also nested and numbered), tables, code blocks and **bold**, *italic*, `code` and <kbd>. Everything
is escaped first; only these few forms become HTML, so nothing in the file can add a script or a link elsewhere."""
from __future__ import annotations

import html
import re


def _inline(text: str) -> str:
    codes = []

    def keep(m):                                  # code is set aside first, so * and ** inside it stay as typed
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"
    t = re.sub(r"`([^`]+)`", keep, text.replace("\x00", ""))
    t = html.escape(t, quote=True)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"&lt;kbd&gt;(.+?)&lt;/kbd&gt;", r"<kbd>\1</kbd>", t)
    return re.sub(r"\x00(\d+)\x00", lambda m: "<code>" + html.escape(codes[int(m.group(1))], quote=True) + "</code>", t)


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", re.sub(r"\(.*?\)", "", text.lower())).strip("-")
    return s or "section"


def render(md: str):
    """(table of contents [(slug, title)], html) for a Markdown text."""
    lines = md.replace("\r\n", "\n").split("\n")
    out, toc, i = [], [], 0
    para, news, used = [], [], set()

    def flush():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):                      # fenced code
            flush()
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith("```"):
                j += 1
            out.append("<pre>" + html.escape("\n".join(lines[i + 1:j])) + "</pre>")
            i = j + 1
            continue
        m = re.match(r"(#{1,4})\s+(.*)", line)
        if m:                                                    # headings
            flush()
            level, title = len(m.group(1)), m.group(2).strip()
            base = sid = slug(title)
            n = 2
            while sid in used:                           # two headings alike still get their own anchors
                sid, n = f"{base}-{n}", n + 1
            used.add(sid)
            if level == 2:
                toc.append((sid, title))
            out.append(f"<h{level} id='{sid}'>{_inline(title)}</h{level}>")
            i += 1
            continue
        if line.startswith("    ") and not para and (i == 0 or not lines[i - 1].strip()):   # indented code
            j = i
            while j < len(lines) and (lines[j].startswith("    ") or not lines[j].strip()):
                j += 1
            out.append("<pre>" + html.escape("\n".join(x[4:] for x in lines[i:j]).rstrip()) + "</pre>")
            i = j
            continue
        if line.startswith("|"):                                 # tables
            flush()
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            if rows:
                head, body = rows[0], rows[1:]
                out.append("<div class='tablewrap'><table><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr>"
                           + "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in body)
                           + "</table></div>")
            continue
        m = re.match(r"(\s*)(-|\d+\.)\s+(.*)", line)
        if m:                                                    # lists, nested by indentation
            flush()
            stack = []                                           # (indent, tag)
            while i < len(lines):
                m = re.match(r"(\s*)(-|\d+\.)\s+(.*)", lines[i])
                if not m:
                    nxt = lines[i]
                    if nxt.strip() and nxt.startswith(" ") and stack:      # a list item's continued text
                        n = len(nxt) - len(nxt.lstrip())                   # belongs to the item it is indented under
                        while len(stack) > 1 and stack[-1][0] >= n:
                            out.append(f"</li></{stack.pop()[1]}>")
                        out.append("<div class='cont'>" + _inline(nxt.strip()) + "</div>")
                        i += 1
                        continue
                    if not nxt.strip() and i + 1 < len(lines) and (
                            re.match(r"\s+(-|\d+\.)\s+|\s{2,}\S", lines[i + 1] or "")
                            or (stack[0][1] == "ol" and re.match(r"\d+\.\s+", lines[i + 1] or ""))):
                        i += 1                                   # a blank line inside a list (numbered steps go on)
                        continue
                    break
                indent, tag = len(m.group(1)), ("ol" if m.group(2)[0].isdigit() else "ul")
                if not stack or indent > stack[-1][0]:
                    out.append(f"<{tag}>")
                    stack.append((indent, tag))
                else:
                    while stack and indent < stack[-1][0]:
                        out.append(f"</li></{stack.pop()[1]}>")
                    out.append("</li>")
                out.append("<li>" + _inline(m.group(3)))
                i += 1
            while stack:
                out.append(f"</li></{stack.pop()[1]}>")
            continue
        if not line.strip():
            flush()
            i += 1
            continue
        m = re.fullmatch(r"\*\*(New in (\d+\.\d+(?:\.\d+)?)\b.*)\*\*", line.strip())
        if m and not para:                                       # "**New in 0.4.4 (…)**": a section with an anchor
            sid = "new-" + m.group(2).replace(".", "-")
            news.append((tuple(int(x) for x in m.group(2).split(".")), sid, m.group(2)))
            out.append(f"<h3 id='{sid}'>{_inline(m.group(1))}</h3>")
            i += 1
            continue
        para.append(line.strip())
        i += 1
    flush()
    if news:                                                     # the newest release's notes come first in the contents
        _, sid, version = max(news)
        toc.insert(0, (sid, "What's new in " + version))
    return toc, "".join(out)

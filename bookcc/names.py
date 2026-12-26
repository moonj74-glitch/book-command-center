"""Read a book file's name and say what it is.

Understands the Book File Naming Standard (``TEM C4v2 - Title.docx``) and the
older patterns found in Jason's folders (``TEM-Ch04-Title-rev1``,
``ETB_C9v2_Title``, ``WD-Ch02-Title``, ``Chapter-1-Final``,
``Wrong_Size_of_the_World_Ch06_Title_rev1``, ``Ch18_Title_Draft2`` ...).

It never guesses silently: every result carries a ``confidence`` and the
``reasons`` it was derived from.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

TEXT_EXT = {".docx", ".md", ".txt", ".rtf", ".doc", ".odt"}
AUDIO_EXT = {".mp3", ".m4b", ".m4a", ".wav", ".aac", ".flac"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".tif", ".tiff", ".heic", ".svg"}
VIDEO_EXT = {".mp4", ".mov", ".m4v"}
DATA_EXT = {".json", ".csv", ".xlsx", ".xls", ".tsv"}
PACK_EXT = {".zip"}

STANDARD_UNITS = ("C", "M", "INT", "CON", "PRO", "EPI", "AFT", "IL", "FM", "BM",
                  "NOTES", "BIB", "IDX", "COVER", "OUTLINE")
TYPES = ("PROMPT", "RES", "REV", "CHANGES", "AUDIO", "PACKET")
REVIEWERS = {"claude": "Claude", "chatgpt": "ChatGPT", "gpt": "ChatGPT", "perplexity": "Perplexity",
             "deepseek": "DeepSeek", "meta": "Meta", "gemini": "Gemini", "grok": "Grok",
             "copilot": "Copilot", "kimi": "Kimi", "mistral": "Mistral", "consolidated": "Consolidated"}
STATUS_WORDS = {"final", "locked", "corrected", "reviewed", "repaired", "draft", "fresh", "download",
                "clean", "candidate", "revised", "approved", "new", "temp", "stage"}
NUMBER_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
NUMBER_WORDS.update({f"twenty {w}": 20 + i for w, i in list(NUMBER_WORDS.items()) if 0 < i < 10})
NUMBER_WORDS.update({f"twenty-{w}": 20 + i for w, i in list(NUMBER_WORDS.items()) if 0 < i < 10 and " " not in w})
ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}

# Codes that mean different books in different records. The folder a file is in decides;
# without a folder the standard meaning is used and the file is marked for confirmation.
AMBIGUOUS = {"NSH": {"NSHAA": "Not So Human After All (as in the Master Publishing Register)"}}

COPY_SUFFIX = re.compile(r"(?:\s*\((\d{1,2})\)|_(\d{1,2}))$")


def norm(s: str) -> str:
    """Lower-case, accents removed, punctuation/underscores/hyphens -> spaces."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("%20", " ").replace("’", "").replace("'", "")
    s = re.sub(r"[_\-–—.,;:!?()\[\]{}]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def ext_kind(ext: str) -> str:
    ext = ext.lower()
    if ext in TEXT_EXT:
        return "text"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in DATA_EXT:
        return "data"
    if ext in PACK_EXT:
        return "package"
    if ext == ".pdf":
        return "pdf"
    if ext == ".epub":
        return "epub"
    if ext == ".lnk":
        return "shortcut"
    if ext == "":
        return "no-extension"
    return "other"


@dataclass
class BookKey:
    code: str
    names: list  # normalized titles/aliases, longest first


@dataclass
class Parsed:
    filename: str
    ext: str
    kind: str
    book: str | None = None
    book_source: str | None = None        # "code", "title", "folder"
    unit: str | None = None               # C4, M, INT, CON, IL2, FM ...
    version: int | None = None            # explicit version number (v2, rev1, Draft3, Mv2)
    version_label: str | None = None      # the text it came from: "v2", "rev1", "Draft3"
    doc_type: str | None = None           # PROMPT RES REV CHANGES AUDIO PACKET MANUSCRIPT
    reviewer: str | None = None
    type_no: int | None = None            # revision of a dossier/prompt, or review round (RES2, PROMPT2, REV2)
    tags: list = field(default_factory=list)   # legacy status words: final, repaired ...
    copy_no: int | None = None            # (1), _2 ... = repeat download
    title: str | None = None
    standard: bool = False                # follows the naming standard exactly
    confidence: str = "low"               # high / medium / low
    reasons: list = field(default_factory=list)

    @property
    def identifier(self) -> str | None:
        if not self.book or not self.unit:
            return None
        v = f"v{self.version}" if self.version is not None else ""
        t = f" {self.doc_type}" if self.doc_type and self.doc_type not in ("MANUSCRIPT", "MATTER", "SECTION") else ""
        if t and self.type_no and self.type_no > 1:
            t += str(self.type_no)
        r = f" {self.reviewer}" if self.reviewer else ""
        return f"{self.book} {self.unit}{v}{t}{r}"


class NameReader:
    def __init__(self, books: list[dict]):
        self.codes = {}
        self.titles = []  # (normalized title, code)
        for b in books:
            code = b["code"].upper()
            self.codes[code] = code
            for a in b.get("aliases") or []:
                if re.fullmatch(r"[A-Z][A-Z0-9]{1,5}", a):
                    self.codes[a.upper()] = code     # code aliases such as NSH -> NSHAA
            names = [b["title"]] + [a for a in (b.get("aliases") or []) if not re.fullmatch(r"[A-Z][A-Z0-9]{1,5}", a)]
            if b.get("working"):
                names.append(b["working"])
            for n in names:
                nn = norm(n)
                if nn.startswith("the "):
                    self.titles.append((nn[4:], code))
                if len(nn) >= 6:
                    self.titles.append((nn, code))
        self.titles.sort(key=lambda t: -len(t[0]))

    # ------------------------------------------------------------------
    def read(self, filename: str, folder_book: str | None = None, folder_hint: str = "") -> Parsed:
        stem, ext = split_ext(filename)
        p = Parsed(filename=filename, ext=ext.lower(), kind=ext_kind(ext))
        m = COPY_SUFFIX.search(stem)
        if m and not re.search(r"(?:Ch|Chapter|C)[ _-]?\d{1,2}$", stem[: m.start() + 3], re.I) \
                and not (m.group(2) and re.search(r"(?:^|[\s_\-])(?:Interlude|Draft)$", stem[: m.start()], re.I)):
            p.copy_no = int(m.group(1) or m.group(2))
            stem = stem[: m.start()]
            p.reasons.append(f"copy suffix ({p.copy_no})")

        if self._standard(stem, p):
            return self._finish(p, folder_book, folder_hint)
        self._legacy(stem, p)
        return self._finish(p, folder_book, folder_hint)

    # ------------------------------------------------------------------
    def _standard(self, stem: str, p: Parsed) -> bool:
        rx = re.compile(
            r"^(?P<code>[A-Z][A-Z0-9]{1,11}) "
            r"(?P<unit>C\d{1,3}|M|INT|CON|PRO|EPI|AFT|IL\d{1,2}|FM|BM|NOTES|BIB|IDX|COVER|OUTLINE)"
            r"(?:v(?P<v>\d{1,3}))?"
            r"(?: (?P<type>PROMPT|RES|REV|CHANGES|AUDIO|PACKET)(?P<tn>\d{1,2})?(?: (?P<who>[A-Za-z]+))?)?"
            r"(?: - (?P<title>.+))?$")
        m = rx.match(stem)
        if not m or m.group("code") not in self.codes:
            return False
        p.book, p.book_source = self.codes[m.group("code")], "code"
        p.unit = re.sub(r"^(C|IL)0+(?=\d)", r"\1", m.group("unit"))     # "C04" is C4, as the legacy patterns read it
        if m.group("v"):
            p.version = int(m.group("v"))
            p.version_label = f"{p.unit}v{p.version}"                    # "Mv1", "C4v2": never a bare "v1"
        if m.group("type"):
            p.doc_type = m.group("type")
            p.type_no = int(m.group("tn")) if m.group("tn") else 1
            if m.group("who"):
                p.reviewer = REVIEWERS.get(m.group("who").lower(), m.group("who"))
        p.title = m.group("title")
        p.standard = True
        p.confidence = "high"
        p.reasons.append("follows the naming standard")
        return True

    # ------------------------------------------------------------------
    def _legacy(self, stem: str, p: Parsed) -> None:
        raw = stem.replace("%20", " ")
        toks = [t for t in re.split(r"[\s_\-–—]+", raw) if t]
        low = [t.lower() for t in toks]
        n = norm(raw)

        # --- book by code token (first 3 tokens, or "Book - CODE Mv1 ..." review names)
        for i, t in enumerate(toks[:4]):
            if t.isupper() and t in self.codes and t != "WD":
                p.book, p.book_source = self.codes[t.upper()], "code"
                p.reasons.append(f"book code '{t}' in name")
                break
        if not p.book:
            for i, t in enumerate(toks):
                if t.isupper() and t in self.codes and i + 1 < len(toks) and re.fullmatch(r"M?v\d+|Mv\d+|C\d+v\d+", toks[i + 1]):
                    p.book, p.book_source = self.codes[t], "code"
                    p.reasons.append(f"book code '{t}' before version")
                    break
        # --- book by title words anywhere in the name
        if not p.book:
            for title, code in self.titles:
                if re.search(r"(?:^| )" + re.escape(title) + r"(?: |$)", n):
                    p.book, p.book_source = code, "title"
                    p.reasons.append(f"book title '{title}' in name")
                    break

        # --- unit
        unit = None
        mm = re.search(r"(?:^|[\s_\-])C(\d{1,3})v(\d{1,3})(?=$|[\s_\-])", raw, re.I)
        if mm:
            unit = f"C{int(mm.group(1))}"
            p.version, p.version_label = int(mm.group(2)), f"{unit}v{int(mm.group(2))}"
        if not unit:
            mm = re.search(r"(?:^|[\s_\-]|\d)(?:Ch|CH|ch)[\s_\-]?(\d{1,3})(?=$|[\s_\-])", raw)
            if mm:
                unit = f"C{int(mm.group(1))}"
        if not unit:
            mm = re.search(r"(?:^|[\s_\-])Chapter[\s_\-]?(\d{1,3})(?=$|[\s_\-A-Za-z])", raw, re.I)
            if mm:
                unit = f"C{int(mm.group(1))}"
        if not unit:
            # "01-Chapter-The-Mystery-of-Consciousness": the chapter number leads the name
            mm = re.match(r"^(\d{1,3})[\s_\-]+Chapter(?=$|[\s_\-])", raw, re.I)
            if mm and int(mm.group(1)) > 0:
                unit = f"C{int(mm.group(1))}"
        if not unit:
            mm = re.search(r"(?:^|[\s_\-])Chapter[\s_\-]+(twenty[\s_\-](?:one|two|three|four|five|six|seven|eight|nine)|[a-z]+)(?=$|[\s_\-])", raw, re.I)
            word = re.sub(r"[_\-]", " ", mm.group(1).lower()) if mm else ""
            if word in NUMBER_WORDS:
                unit = f"C{NUMBER_WORDS[word]}"
        if not unit:
            mm = re.search(r"(?:^|[\s_\-])Interlude[\s_\-]?([IVXivx]{1,4}|\d{1,2})(?=$|[\s_\-])", raw)
            if mm:
                g = mm.group(1).lower()
                unit = f"IL{ROMAN.get(g) or g.lstrip('0') or g}"
        if not unit:
            for word, u in (("introduction", "INT"), ("intro", "INT"), ("conclusion", "CON"), ("closing", "CON"),
                            ("epilogue", "EPI"), ("prologue", "PRO"), ("afterword", "AFT"),
                            ("front matter", "FM"), ("back matter", "BM"), ("endnotes", "NOTES"),
                            ("bibliography", "BIB"), ("index", "IDX"), ("outline", "OUTLINE"), ("evidence and notes", "NOTES"),
                            ("chapter map", "OUTLINE")):
                if re.search(r"(?:^| )" + word + r"(?: |$)", n):
                    unit = u
                    break
        mv = re.search(r"(?:^|[\s_\-])Mv(\d{1,3})(?=$|[\s_\-.])", raw)
        if mv:
            if not unit or "review" in n:
                unit = "M" if not unit else unit
            p.version, p.version_label = int(mv.group(1)), f"Mv{int(mv.group(1))}"
        n_nolead = re.sub(r"^\d+ ", "", n)
        if not unit and re.search(r"\b(title page|half title|copyright|table of contents|contents|dedication|epigraph|foreword|preface|"
                                  r"authors? note|note on|acknowledg\w*|about the author|back cover|front cover|also by|praise for|glossary|credits)\b", n_nolead) \
                or (not unit and re.match(r"\d+[a-z]? title\b", n)):
            p.doc_type = "MATTER"
        elif not unit and re.match(r"part [ivx]+\b", n_nolead):
            p.doc_type = "MATTER"
        elif not unit and re.search(r"\bpart \d{1,2}$", n):
            p.doc_type = "SECTION"
        if not unit and p.doc_type is None and re.search(r"\b(manuscript|publication master|complete master|complete book|full draft|master manuscript|edition|reading copy|editorial candidate)\b", n):
            unit = "M"
            p.doc_type = p.doc_type or "MANUSCRIPT"
        if "cover" in low and p.kind in ("image", "pdf"):
            unit = unit or "COVER"
        p.unit = unit

        # --- version words
        if p.version is None:
            for rx_, lab in ((r"(?:^|[\s_\-])rev(\d{1,2})(?=$|[\s_\-])", "rev"),
                             (r"(?:^|[\s_\-])Draft[\s_\-]?(\d{1,2})(?=$|[\s_\-])", "Draft"),
                             (r"(?:^|[\s_\-])v(\d{1,2})(?=$|[\s_\-])", "v"),
                             (r"(?:^|[\s_\-])R0?(\d{1,2})(?=$|[\s_\-])", "R"),
                             (r"(?:^|[\s_\-])Stage(\d{1,2})(?=$|[\s_\-])", "Stage")):
                mm = re.search(rx_, raw, re.I)
                if mm:
                    p.version, p.version_label = int(mm.group(1)), f"{lab}{int(mm.group(1))}"
                    break

        # --- status words (kept as tags; never used to decide what is accepted)
        for t in low:
            base = re.sub(r"\d+$", "", t)
            if base in STATUS_WORDS and base not in p.tags:
                p.tags.append(base)

        # --- type
        if re.search(r"\b(research (packet|dossier)|dossier|research)\b", n):
            p.doc_type = "RES"
        elif re.search(r"\bprompt\b", n):
            p.doc_type = "PROMPT"
        elif re.search(r"\breview\b", n) and not re.search(r"\b(audio review|listening review)\b", n) and p.kind in ("text", "pdf"):
            who = next((REVIEWERS[t] for t in low if t in REVIEWERS), None)
            if who or "five ai review" in n or "content review" in n or "review manuscript" in n:
                p.doc_type = "REV" if who else (p.doc_type or "MANUSCRIPT")
                p.reviewer = who
        if re.search(r"\b(audio review|listening review|audio chapter|audiobook)\b", n) and p.kind == "package":
            p.doc_type = "AUDIO"
        if re.search(r"\bchanges\b|\bchange record\b", n):
            p.doc_type = "CHANGES"

        # --- title: words after the unit marker, without version/status words
        if unit:
            mm = None
            if unit.startswith("C"):
                mm = re.search(r"(?:Ch|CH|Chapter|C)[\s_\-]?\d{1,3}(?:v\d+)?[\s_\-]+(.+)$", raw)
            if mm:
                words = [w for w in re.split(r"[\s_\-\u2013\u2014]+", mm.group(1)) if re.search(r"\w", w)]
                keep = []
                for i, w in enumerate(words):
                    wl = w.lower()
                    if wl.isdigit() and i and words[i - 1].lower() == "draft":
                        continue
                    if re.fullmatch(r"(rev|draft|v|r|stage|mv)\d*", wl) or re.sub(r"\d+$", "", wl) in STATUS_WORDS \
                            or wl in REVIEWERS or wl in ("research", "packet", "dossier", "prompt"):
                        if keep:
                            break
                        continue
                    keep.append(w)
                p.title = " ".join(keep) or None

        # --- confidence
        if p.book and p.unit:
            p.confidence = "high" if p.book_source == "code" else "medium"
        elif p.book or p.unit:
            p.confidence = "low"
        if "wd" in low[:2]:
            p.reasons.append("'WD-' prefix ignored (not a book code)")

    # ------------------------------------------------------------------
    def _finish(self, p: Parsed, folder_book: str | None, folder_hint: str) -> Parsed:
        if p.book in AMBIGUOUS and p.book_source == "code":
            alts = AMBIGUOUS[p.book]
            if folder_book in alts:
                p.reasons.append(f"'{p.book}' read as {folder_book} because the file is in that book's folder")
                p.book = folder_book
            elif folder_book != p.book:
                p.reasons.append(f"'{p.book}' can also mean {', '.join(alts.values())}: confirm which book")
                if p.confidence == "high":
                    p.confidence = "medium"
        if folder_book:
            if not p.book:
                p.book, p.book_source = folder_book, "folder"
                p.reasons.append("book taken from the folder it is in")
                if p.unit and p.confidence == "low":
                    p.confidence = "medium"
            elif p.book != folder_book:
                p.reasons.append(f"name says {p.book} but it is in the {folder_book} folder")
        return p


def split_ext(filename: str) -> tuple[str, str]:
    m = re.match(r"^(.*?)(\.[A-Za-z0-9]{1,5})$", filename)
    if not m or " " in m.group(2):
        return filename, ""
    return m.group(1), m.group(2)

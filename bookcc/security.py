"""Shared admission and work budgets for untrusted documents and backups."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_FILE = 25 * 1024 * 1024
MAX_XML = 32 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
MAX_ZIP_TOTAL = 200 * 1024 * 1024
MAX_PARAGRAPHS = 100000
MAX_TEXT = 20 * 1024 * 1024
MAX_RECEIPT = 5 * 1024 * 1024


def filesystem_path(value):
    """Use extended local Windows spelling for I/O, never for comparisons."""
    raw = os.fspath(value)
    if os.name == 'nt' and re.match(r'^[A-Za-z]:[\\/]', raw):
        return Path('\\\\?\\' + os.path.abspath(raw))
    return Path(raw)


def local_path(value):
    raw = os.fspath(value)
    # BCC itself uses the extended local drive spelling for long Windows paths.
    if re.match(r'^\\\\\?\\[A-Za-z]:\\', raw):
        raw = raw[4:]
    win = raw.replace('/', '\\')
    tail = win[2:] if re.match(r'^[A-Za-z]:', win) else win
    if not raw or '\0' in raw or win.startswith('\\\\') or ':' in tail or re.match(r'^[A-Za-z]:(?:$|[^\\])', win):
        raise ValueError('Choose a local filesystem path, not a network, device or URL path.')
    if any(re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', p.rstrip(' .'), re.I) for p in tail.split('\\')):
        raise ValueError('Device paths are not supported.')
    p = Path(os.path.abspath(raw))
    for part in reversed((p, *p.parents)):
        try:
            st = filesystem_path(part).lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_reparse_tag', 0) in (0xA0000003, 0xA000000C):
            raise ValueError('A symbolic link or junction is outside the supported local-file boundary.')
    return p


def relative_path(value):
    raw = os.fspath(value).replace('\\', '/')
    if not raw or raw.startswith('/') or ':' in raw or '\0' in raw or any(p in ('', '.', '..') for p in raw.split('/')):
        raise ValueError('Give a relative folder path without parent traversal or drive names.')
    return Path(*raw.split('/'))


def is_within(path, root) -> bool:
    """path.is_relative_to(root), also on Python 3.8 (is_relative_to arrived in 3.9; the program supports 3.8 and later)."""
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def contained(root, path):
    root, path = local_path(root), local_path(path)
    # (0.4.6) one folder can be spelled two ways on Windows: C:\Users\RUNNER~1\... (its short 8.3 name) and its long
    # name. local_path has refused links and junctions on both, so their real spellings may be compared as well.
    if not is_within(path, root) and not is_within(Path(os.path.realpath(path)), Path(os.path.realpath(root))):
        raise ValueError('The file is outside its authorized folder.')
    return path


def registered_path(con, cfg, row):
    if not cfg:
        raise ValueError('Book Command Center settings are needed to open an original file.')
    base = local_path(row['path'].split('::', 1)[0])
    if row['root_kind'] == 'downloads' and cfg.get('scan_downloads'):
        return contained(cfg['roots']['downloads'], base)
    keys = {'icloud': 'icloud', 'dropbox': 'moonbook'}
    for f in con.execute('SELECT root_kind, rel FROM folders WHERE active=1 AND code=?', (row['folder_book'],)):
        root = local_path(cfg['roots'][keys[f['root_kind']]])
        folder = contained(root, root / relative_path(f['rel']))
        if is_within(base, folder):
            return base
    raise PermissionError('This file is outside the active registered book folders.')


def connection_config(con):
    cfg = getattr(con, 'bcc_config', None)
    if cfg is None:
        raise ValueError('This database connection has no Book Command Center settings.')
    return cfg


def vault_path(con, row, cfg=None):
    cfg = cfg or connection_config(con)
    return contained(Path(cfg['_data']) / 'vault', row['vault_path'])


def bounded_read(path, limit=MAX_FILE):
    path = local_path(path)
    with filesystem_path(path).open('rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
            raise ValueError('The file exceeds the supported size limit or is not a regular file.')
        data = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    if len(data) > limit or len(data) != before.st_size or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
        raise ValueError('The file grew, changed or exceeded its size limit while being read.')
    return data


def zip_admit(z, total=MAX_ZIP_TOTAL, member=MAX_XML, count=MAX_ZIP_ENTRIES):
    infos = z.infolist()
    if len(infos) > count or len({i.filename for i in infos}) != len(infos):
        raise ValueError('Archive has too many or duplicate members.')
    if sum(i.file_size for i in infos) > total:
        raise ValueError('Archive expanded size exceeds the work limit.')
    for info in infos:
        if info.file_size > member or (info.file_size > 1024 * 1024 and info.file_size > max(1, info.compress_size) * 500):
            raise ValueError('Archive member exceeds the size or compression limit.')
    return infos


def zip_read(z, name, limit=MAX_XML):
    info = z.getinfo(name) if isinstance(name, str) else name
    if info.file_size > limit:
        raise ValueError('Archive member is too large.')
    with z.open(info) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit or len(data) != info.file_size:
        raise ValueError('Archive member expanded beyond its admitted size.')
    return data


class _XMLBudget(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = self.nodes = self.chars = 0

    def start(self, tag, attrs):
        self.depth += 1
        self.nodes += 1
        if self.depth > 64 or self.nodes > 300000:
            raise ValueError('XML structure exceeds the supported work limit.')
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)

    def data(self, value):
        self.chars += len(value)
        if self.chars > MAX_TEXT:
            raise ValueError('Document text exceeds the supported size.')
        return super().data(value)

    def doctype(self, *args):
        raise ValueError('Document type declarations and XML entities are not supported.')


def xml_parse(data):
    if len(data) > MAX_XML:
        raise ValueError('XML exceeds the supported size.')
    return ET.fromstring(data, parser=ET.XMLParser(target=_XMLBudget()))


def receipt_admit(data):
    stack, nodes, chars = [(data, 0)], 0, 0
    while stack:
        value, depth = stack.pop()
        nodes += 1
        if nodes > 30000 or depth > 16:
            raise ValueError('Receipt is too deeply nested or has too many entries.')
        if isinstance(value, dict):
            if len(value) > 1000:
                raise ValueError('Receipt object has too many fields.')
            stack.extend((v, depth + 1) for v in value.values())
            chars += sum(len(str(k)) for k in value)
        elif isinstance(value, list):
            if len(value) > 5000:
                raise ValueError('Receipt list has too many entries.')
            stack.extend((v, depth + 1) for v in value)
        elif isinstance(value, str):
            chars += len(value)
        elif value is not None and not isinstance(value, (int, float, bool)):
            raise ValueError('Receipt contains an unsupported value.')
        if chars > MAX_RECEIPT:
            raise ValueError('Receipt exceeds 5 MB.')
    if len(json.dumps(data, ensure_ascii=False).encode('utf-8')) > MAX_RECEIPT:
        raise ValueError('Receipt exceeds 5 MB.')


def accepted_bytes(con, row, cfg=None, limit=MAX_FILE):
    data = bounded_read(vault_path(con, row, cfg), limit)
    if hashlib.sha256(data).hexdigest() != row['sha256']:
        raise PermissionError('The vault file does not match its accepted fingerprint. Run Verify Record.')
    return data


def vault_available(con, row):
    try:
        return filesystem_path(vault_path(con, row)).is_file()
    except (ValueError, OSError):
        return False

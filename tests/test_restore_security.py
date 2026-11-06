"""Restore untrusted backups only into their intended synthetic destinations."""
import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from bookcc import db, install, logic


class RestoreSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.target = self.root / 'app'
        self.target.mkdir()
        self.cfg = {'_data': str(self.target / 'data')}
        con = db.connect(self.cfg)
        con.execute("INSERT INTO books(code,title) VALUES('TEST','Original synthetic record')")
        con.commit()
        con.close()
        self.live = self.target / 'data' / 'bookcc.db'

    def archive(self, members, remove=()):
        path = self.root / 'backup.zip'
        manifest = {'members': {}, 'update_writes': list(remove)}
        with zipfile.ZipFile(path, 'w') as z:
            for name, value in members.items():
                z.writestr(name, value)
                manifest['members'][name] = {'sha256': hashlib.sha256(value).hexdigest(), 'size': len(value)}
            z.writestr('MANIFEST.json', json.dumps(manifest))
        return path

    def test_cleanup_path_cannot_delete_outside_install(self):
        outside = self.root / 'keep.txt'
        outside.write_text('synthetic original')
        z = self.archive({'app/README.md': b'changed'}, ['../keep.txt'])
        try:
            install.restore(z, self.target)
        except (ValueError, RuntimeError):
            pass
        self.assertTrue(outside.exists(), 'Restore deleted a file outside the install')
        self.assertEqual(outside.read_text(), 'synthetic original')
        self.assertFalse((self.target / 'README.md').exists(), 'Must reject before any writes')

    def test_unrelated_sqlite_cannot_replace_live_record(self):
        foreign = self.root / 'foreign.db'
        con = sqlite3.connect(foreign)
        con.execute('CREATE TABLE unrelated(value TEXT)')
        con.commit()
        con.close()
        before = self.live.read_bytes()
        with self.assertRaises((ValueError, sqlite3.Error)):
            logic.restore(self.cfg, str(foreign))
        self.assertEqual(self.live.read_bytes(), before, 'Rejected database replaced the live record')

    def test_late_unsafe_member_is_rejected_before_any_write(self):
        dest = self.target / 'README.md'
        dest.write_bytes(b'original')
        z = self.archive({'app/README.md': b'changed', 'app/../outside.txt': b'bad'})
        with self.assertRaises((ValueError, RuntimeError)):
            install.restore(z, self.target)
        self.assertEqual(dest.read_bytes(), b'original')

    def test_reserved_paths_and_cleanup_data_are_rejected(self):
        for rel in ('../outside', 'C:/outside', '/outside', 'data/bookcc.db',
                    'config.json', 'bookcc/../outside', 'bookcc/CON', 'bookcc/file:stream'):
            with self.subTest(rel=rel):
                before = self.live.read_bytes()
                z = self.archive({}, [rel])
                with self.assertRaises((ValueError, RuntimeError)):
                    install.restore(z, self.target)
                self.assertEqual(self.live.read_bytes(), before)

    def test_database_publication_failure_preserves_live_and_source(self):
        source = self.root / 'source.db'
        con = sqlite3.connect(source)
        live = sqlite3.connect(self.live)
        live.backup(con)
        live.close()
        con.close()
        original, incoming = self.live.read_bytes(), source.read_bytes()
        connect = sqlite3.connect
        class InterruptedCopy(sqlite3.Connection):
            def backup(self, target, **kwargs):
                def interrupt(status, remaining, total):
                    if remaining:
                        raise OSError('synthetic interruption during publication')
                return super().backup(target, pages=1, progress=interrupt)
        def open_db(path, *args, **kwargs):
            if '.restore-' in str(path) and '?mode=ro' in str(path):
                kwargs['factory'] = InterruptedCopy
            return connect(path, *args, **kwargs)
        with patch('bookcc.logic.sqlite3.connect', side_effect=open_db):
            with self.assertRaises(OSError):
                logic.restore(self.cfg, str(source))
        self.assertEqual(self.live.read_bytes(), original)
        self.assertEqual(source.read_bytes(), incoming)
        self.assertFalse(list(self.live.parent.glob('.restore-*')))

    def test_valid_restore_keeps_safety_copy_and_source(self):
        source = self.root / 'source.db'
        con = sqlite3.connect(source)
        live = sqlite3.connect(self.live)
        live.backup(con)
        live.close()
        con.execute("UPDATE books SET title='Restored synthetic title'")
        con.commit()
        con.close()
        incoming = source.read_bytes()
        safety = logic.restore(self.cfg, str(source))
        self.assertTrue(Path(safety).is_file())
        for file, title in ((self.live, 'Restored synthetic title'),
                            (Path(safety), 'Original synthetic record')):
            con = sqlite3.connect(file)
            self.assertEqual(con.execute("SELECT title FROM books WHERE code='TEST'").fetchone()[0], title)
            con.close()
        self.assertEqual(source.read_bytes(), incoming)

    def test_valid_app_cleanup_removes_only_declared_added_file(self):
        (self.target / 'bookcc').mkdir()
        extra = self.target / 'bookcc' / 'added.py'
        extra.write_bytes(b'added')
        notes = self.target / 'notes.txt'
        notes.write_bytes(b'keep')
        z = self.archive({'app/README.md': b'old'}, ['bookcc/added.py'])
        install.restore(z, self.target)
        self.assertFalse(extra.exists())
        self.assertEqual(notes.read_bytes(), b'keep')
        self.assertEqual((self.target / 'README.md').read_bytes(), b'old')

    def test_restore_stages_each_file_beside_its_destination(self):
        external = self.root / 'external-data-volume'
        external.mkdir()
        archive = self.archive({'app/README.md': b'app restore', 'vault/TEST/chapter.txt': b'vault restore'})
        replace = os.replace
        published = []
        def same_volume_only(source, dest):
            self.assertEqual(Path(source).parent.parent, Path(dest).parent,
                             'Staging must be on the destination filesystem')
            published.append(str(dest))
            return replace(source, dest)
        with patch('bookcc.install._settings', return_value={'_data': str(external)}), patch('bookcc.install.os.replace', side_effect=same_volume_only):
            install.restore(archive, self.target)
        self.assertEqual(len(published), 2)
        self.assertEqual((external / 'vault/TEST/chapter.txt').read_bytes(), b'vault restore')

    def test_moved_backup_rebinds_absolute_data_setting_and_keeps_source(self):
        vault = self.target / 'data' / 'vault' / 'TEST' / 'chapter.txt'
        vault.parent.mkdir(parents=True)
        vault.write_bytes(b'Synthetic accepted chapter')
        fingerprint = hashlib.sha256(vault.read_bytes()).hexdigest()
        con = sqlite3.connect(self.live)
        con.execute('INSERT INTO accepted(code,unit,sha256,vault_path) VALUES(?,?,?,?)',
                    ('TEST', 'C1', fingerprint, str(vault)))
        con.commit()
        con.close()
        (self.target / 'config.json').write_text(json.dumps({'data_dir': str(self.live.parent)}))
        source = self.live.read_bytes()
        archive = Path(install.backup(self.target, 'test', 'test')['zip'])
        original_archive = archive.read_bytes()
        destination = self.root / 'moved'
        install.restore(archive, destination)
        cfg = db.load_config(destination)
        self.assertEqual(Path(cfg['_data']), destination / 'data')
        con = db.connect(cfg)
        try:
            row = con.execute('SELECT * FROM accepted').fetchone()
            self.assertEqual(Path(row['vault_path']).resolve(), (destination / 'data/vault/TEST/chapter.txt').resolve())   # long or 8.3 spelling
            self.assertEqual(hashlib.sha256(Path(row['vault_path']).read_bytes()).hexdigest(), fingerprint)
        finally:
            con.close()
        self.assertEqual(self.live.read_bytes(), source)
        self.assertEqual(archive.read_bytes(), original_archive)

    def test_relocation_refuses_paths_without_matching_vault_bytes(self):
        vault = self.target / 'data' / 'vault' / 'TEST' / 'chapter.txt'
        vault.parent.mkdir(parents=True)
        vault.write_bytes(b'Synthetic accepted chapter')
        fingerprint = hashlib.sha256(vault.read_bytes()).hexdigest()
        for label, path, sha in (
            ('outside', str(self.root / 'outside.txt'), fingerprint),
            ('missing', str(vault.with_name('missing.txt')), fingerprint),
            ('mismatch', str(vault), '0' * 64),
        ):
            with self.subTest(label=label):
                con = sqlite3.connect(self.live)
                con.execute('DELETE FROM accepted')
                con.execute('INSERT INTO accepted(code,unit,sha256,vault_path) VALUES(?,?,?,?)',
                            ('TEST', 'C1', sha, path))
                con.commit()
                con.close()
                archive = install.backup(self.target, label, 'test')['zip']
                destination = self.root / label
                destination.mkdir()
                sentinel = destination / 'README.md'
                sentinel.write_bytes(b'keep original')
                with self.assertRaises(ValueError):
                    install.restore(archive, destination)
                self.assertEqual(sentinel.read_bytes(), b'keep original')
                self.assertFalse((destination / 'data' / 'bookcc.db').exists())

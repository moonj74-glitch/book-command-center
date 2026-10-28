"""Adversarial regression cases for the twelve cloud findings; synthetic data only."""
import copy
import hashlib
import http.client
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from bookcc import api, assign, clearance, db, handoff, install, logic, reading, scan, security, web


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = self.root / 'app'
        self.app.mkdir()
        self.cfg = db.load_config(self.app)
        self.cfg['roots'] = {k: str(self.root / k) for k in ('icloud', 'moonbook', 'downloads')}
        for value in self.cfg['roots'].values():
            Path(value).mkdir()
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)
        self.con.executemany('INSERT INTO books(code,title) VALUES(?,?)', [('AAA', 'Alpha'), ('BBB', 'Beta')])
        self.con.commit()

    def assignment(self):
        with patch('bookcc.assign.task_inputs', return_value=[]):
            a = assign.create(self.con, 'AAA', 'research', 'Reviewer', 'Synthetic research task')
        return assign.card(self.con, a['id'])

    def receipt(self, card):
        return {'assignment': card['assignment'], 'ai': card['ai'], 'token': card['receipt']['token'],
                'rules_version': card['rules_version'], 'output': {'name': 'review.txt', 'text': 'Synthetic result'},
                'coverage': [], 'claims': {'complete': True}}

    def accepted(self):
        p = Path(self.cfg['_data']) / 'vault' / 'AAA' / 'chapter.txt'
        p.parent.mkdir(parents=True)
        p.write_bytes(b'Synthetic accepted chapter')
        cur = self.con.execute('INSERT INTO accepted(code,unit,sha256,src_name,vault_path) VALUES(?,?,?,?,?)',
                               ('AAA', 'C1', hashlib.sha256(p.read_bytes()).hexdigest(), p.name, str(p)))
        self.con.commit()
        return p, cur.lastrowid

    def findings(self, code, text='Synthetic finding'):
        return {'schema_version': 3, 'book': code,
                'round': {'key': 'shared-round', 'kind': 'first content review', 'purpose': 'Synthetic review',
                          'manuscript': {'file': code + '.txt', 'sha256': code[0].lower() * 64},
                          'expected_reviewers': ['Reviewer'], 'parts': ['C1']},
                'reviews': [{'key': 'shared-review', 'reviewer': 'Reviewer', 'file': code + '-review.txt', 'coverage': 'complete'}],
                'issues': [{'key': 'shared-issue', 'unit': 'C1', 'category': 'editorial', 'finding': text,
                            'observations': [{'key': 'shared-observation', 'review_key': 'shared-review',
                                              'reviewer': 'Reviewer', 'observation': code + ' observation'}]}]}

    def test_general_assignment_api_never_exposes_submission_token(self):
        card = self.assignment()
        status, result = api.handle(self.con, '/api/assignment/' + str(card['assignment']))
        self.assertEqual(status, 200)
        self.assertNotIn(card['receipt']['token'], json.dumps(result))
        self.assertEqual(assign.card(self.con, card['assignment'])['receipt']['token'], card['receipt']['token'])

    def test_done_assignment_allows_exact_retry_but_no_new_receipt(self):
        card = self.assignment()
        payload = self.receipt(card)
        first = assign.submit(self.con, payload)
        self.assertEqual(first['state'], 'validated')
        self.assertEqual(assign.submit(self.con, payload)['receipt'], first['receipt'])
        changed = copy.deepcopy(payload)
        changed['output']['text'] = 'Different result'
        with self.assertRaises(PermissionError):
            assign.submit(self.con, changed)
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM receipts').fetchone()[0], 1)

    def test_receipts_have_finite_count_and_byte_budget_even_with_null_text(self):
        card = self.assignment()
        for i in range(20):
            self.con.execute("INSERT INTO receipts(receipt_key,assignment_id,notes) VALUES(?,?,?)",
                             (str(i), card['assignment'], 'Synthetic failed attempt'))
        with self.assertRaises(ValueError):
            assign.submit(self.con, self.receipt(card))
        self.con.execute('DELETE FROM receipts')
        self.con.execute('INSERT INTO receipts(receipt_key,assignment_id,notes) VALUES(?,?,?)',
                         ('large', card['assignment'], 'x' * (20 * 1024 * 1024)))
        with self.assertRaises(ValueError):
            assign.submit(self.con, self.receipt(card))

    def test_oversized_and_deep_receipts_rejected(self):
        with patch('bookcc.security.MAX_RECEIPT', 100):
            with self.assertRaises(ValueError):
                assign.submit(self.con, {'notes': 'x' * 101})
        value = {}
        for _ in range(20):
            value = {'nested': value}
        with self.assertRaises(ValueError):
            security.receipt_admit(value)

    def test_synced_receipt_file_admission_precedes_json_parse(self):
        folder = Path(self.cfg['_handoffs']) / 'receipts'
        folder.mkdir(parents=True)
        (folder / 'oversized.json').write_bytes(b'x' * 101)
        with patch('bookcc.security.MAX_RECEIPT', 100), patch('bookcc.assign.submit') as submit:
            result = assign.import_receipts(self.con, self.cfg)
        submit.assert_not_called()
        self.assertEqual(len(result['not_recorded']), 1)
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM receipts').fetchone()[0], 0)

    def test_registered_paths_cannot_escape_or_follow_links(self):
        base = Path(self.cfg['roots']['icloud']) / 'Alpha'
        base.mkdir()
        self.con.execute("INSERT INTO folders(code,root_kind,rel,active) VALUES('AAA','icloud','Alpha',1)")
        inside = base / 'chapter.txt'
        inside.write_bytes(b'allowed')
        row = {'path': str(inside), 'root_kind': 'icloud', 'folder_book': 'AAA'}
        self.assertEqual(security.registered_path(self.con, self.cfg, row), inside)
        outside = self.root / 'outside.txt'
        outside.write_bytes(b'not allowed')
        with self.assertRaises((ValueError, PermissionError)):
            security.registered_path(self.con, self.cfg, dict(row, path=str(base / '..' / '..' / 'outside.txt')))
        with self.assertRaises(ValueError):
            scan.folder_path(self.cfg, 'icloud', '../outside')
        link = base / 'link.txt'
        try:
            link.symlink_to(outside)
        except OSError:
            return  # Traversal was exercised; Windows may lack symbolic-link privilege.
        with self.assertRaises(ValueError):
            security.registered_path(self.con, self.cfg, dict(row, path=str(link)))

    def test_network_and_device_paths_rejected_before_stat(self):
        for value in ('//server/share/file', 'https://example.invalid/file', 'C:', 'C:relative', 'NUL', 'file:stream'):
            with self.subTest(value=value), patch.object(Path, 'lstat', side_effect=AssertionError('filesystem accessed')):
                with self.assertRaises(ValueError):
                    security.local_path(value)

    def test_docx_expansion_depth_and_entities_are_bounded(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('word/document.xml', b'x' * (2 * 1024 * 1024))
        self.assertIsNone(scan.text_from_bytes(out.getvalue(), '.docx'))
        with self.assertRaises(ValueError):
            security.xml_parse(b'<x>' * 70 + b'</x>' * 70)
        for encoding in ('utf-8', 'utf-16'):
            with self.assertRaises(ValueError):
                security.xml_parse('<!DOCTYPE x [<!ENTITY p "payload">]><x>&p;</x>'.encode(encoding))
        self.assertIsNone(scan.text_from_bytes(b'a\n' * 100001, '.txt'))

    def test_archive_entry_and_total_work_budgets(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as z:
            z.writestr('one.txt', b'12345')
            z.writestr('two.txt', b'67890')
        with zipfile.ZipFile(io.BytesIO(out.getvalue())) as z:
            with self.assertRaises(ValueError):
                security.zip_admit(z, total=9)
            with self.assertRaises(ValueError):
                security.zip_admit(z, count=1)

    def test_original_read_rejects_large_file_before_full_allocation(self):
        base = Path(self.cfg['roots']['icloud']) / 'Alpha'
        base.mkdir()
        self.con.execute("INSERT INTO folders(code,root_kind,rel,active) VALUES('AAA','icloud','Alpha',1)")
        large = base / 'large.txt'
        with large.open('wb') as f:
            f.truncate(security.MAX_FILE + 1)
        row = {'path': str(large), 'root_kind': 'icloud', 'folder_book': 'AAA'}
        with self.assertRaises(ValueError):
            handoff._read_bytes(row, con=self.con)

    def test_duplicate_keys_remain_in_their_own_book_and_round(self):
        for code in ('AAA', 'BBB'):
            clearance.import_findings(self.con, code, json.dumps(self.findings(code)))
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM reviews').fetchone()[0], 2)
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM observations').fetchone()[0], 2)
        changed = self.findings('AAA')
        changed['reviews'][0]['file'] = 'Alpha corrected.txt'
        changed['issues'][0]['observations'][0]['observation'] = 'Alpha corrected observation'
        changed['round']['manuscript']['sha256'] = 'c' * 64
        clearance.import_findings(self.con, 'AAA', json.dumps(changed))
        conflicts = clearance.open_conflicts(self.con, 'AAA')
        self.assertEqual({r['kind'] for r in conflicts}, {'round', 'review', 'observation'})
        for conflict in conflicts:
            clearance.resolve_conflict(self.con, conflict['id'], 'correct', 'Synthetic correction')
        beta = self.con.execute("SELECT * FROM rounds WHERE code='BBB'").fetchone()
        self.assertEqual(beta['manuscript_sha'], 'b' * 64)
        self.assertEqual(self.con.execute('SELECT file_name FROM reviews WHERE round_id=?', (beta['id'],)).fetchone()[0], 'BBB-review.txt')
        self.assertEqual(self.con.execute("SELECT observation FROM observations WHERE issue_id='BBB-0001'").fetchone()[0], 'BBB observation')

    def test_vault_text_checks_fingerprint_even_after_cache_hit(self):
        path, aid = self.accepted()
        src = reading.resolve(self.con, 'A' + str(aid))
        self.assertIn('Synthetic', reading.text_of(self.con, src)[0])
        path.write_bytes(b'Changed without acceptance')
        with self.assertRaises(PermissionError):
            reading.text_of(self.con, src)

    def test_vault_path_outside_library_is_never_read(self):
        path, aid = self.accepted()
        outside = self.root / 'private.txt'
        outside.write_bytes(b'synthetic outside sentinel')
        self.con.execute('UPDATE accepted SET vault_path=? WHERE id=?', (str(outside), aid))
        with self.assertRaises(ValueError):
            reading.resolve(self.con, 'A' + str(aid))

    def test_restored_db_cannot_point_vault_outside_destination(self):
        path, aid = self.accepted()
        self.con.commit()
        source = self.root / 'incoming.db'
        with sqlite3.connect(source) as incoming:
            self.con.backup(incoming)
            incoming.execute('UPDATE accepted SET vault_path=?', (str(self.root / 'outside.txt'),))
        incoming.close()
        before = (Path(self.cfg['_data']) / 'bookcc.db').read_bytes()
        with self.assertRaises(ValueError):
            logic.restore(self.cfg, str(source))
        self.assertEqual((Path(self.cfg['_data']) / 'bookcc.db').read_bytes(), before)

    def test_checker_never_receives_unverified_vault_sources(self):
        path, aid = self.accepted()
        self.con.execute("UPDATE accepted SET unit='C1', first_line='Chapter One' WHERE id=?", (aid,))
        path.write_bytes(b'Changed without acceptance')
        manifest = logic.build_manifest(self.con, self.cfg, 'AAA')
        self.assertEqual(manifest['chapters'], 0)
        self.assertTrue(any('could not be verified' in p for p in manifest['problems']))
        outside = self.root / 'private.txt'
        outside.write_bytes(b'synthetic outside sentinel')
        self.con.execute("UPDATE accepted SET unit='M', vault_path=? WHERE id=?", (str(outside), aid))
        with patch('bookcc.logic.subprocess.run') as checker:
            result = logic.run_check(self.con, self.cfg, 'AAA')
        self.assertEqual(result['result'], 'NOT RUN')
        checker.assert_not_called()

    def test_installer_rejects_expansion_before_overwrite(self):
        destination = self.app / 'README.md'
        destination.write_bytes(b'original')
        payload = b'x' * (2 * 1024 * 1024)
        archive = self.root / 'bomb.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('app/README.md', payload)
            z.writestr('MANIFEST.json', json.dumps({'members': {'app/README.md': {'size': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}}}))
        with self.assertRaises(ValueError):
            install.restore(archive, self.app)
        self.assertEqual(destination.read_bytes(), b'original')

    def test_database_reopens_existing_records_from_unrelated_working_directory(self):
        self.con.close()
        old = os.getcwd()
        try:
            os.chdir(self.root)
            reopened = db.connect(db.load_config(self.app))
            try:
                self.assertEqual(reopened.execute("SELECT title FROM books WHERE code='AAA'").fetchone()[0], 'Alpha')
            finally:
                reopened.close()
        finally:
            os.chdir(old)

    def test_database_permission_error_identifies_actual_path(self):
        with patch('bookcc.db.sqlite3.connect', side_effect=sqlite3.OperationalError('unable to open database file')):
            with self.assertRaisesRegex(RuntimeError, 'bookcc.db'):
                db.connect(self.cfg)

    def test_legacy_duplicate_rounds_reopen_without_losing_identity(self):
        self.con.execute('DROP INDEX rounds_scoped_key')
        ids = [self.con.execute("INSERT INTO rounds(code,round_key,purpose) VALUES('AAA','shared',?)", (purpose,)).lastrowid
               for purpose in ('First review', 'Second review')]
        self.con.execute("INSERT INTO reviews(round_id,reviewer,review_key) VALUES(?, 'Synthetic', 'review')", (ids[1],))
        self.con.commit()
        self.con.close()
        reopened = db.connect(self.cfg)
        try:
            rows = reopened.execute("SELECT id,round_key,purpose FROM rounds WHERE code='AAA' ORDER BY id").fetchall()
            self.assertEqual([r['id'] for r in rows], ids)
            self.assertEqual(len({r['round_key'] for r in rows}), 2)
            self.assertEqual(reopened.execute('SELECT round_id FROM reviews').fetchone()[0], ids[1])
            first = clearance.create_round(reopened, 'AAA', 'review', 'Repeated review', ['Synthetic'], manuscript={'file':'same.txt'})
            second = clearance.create_round(reopened, 'AAA', 'review', 'Repeated review', ['Synthetic'], manuscript={'file':'same.txt'})
            self.assertNotEqual(first, second)
        finally:
            reopened.close()

    @unittest.skipUnless(os.name == 'nt', 'Windows extended-length paths')
    def test_long_paths_keep_extended_spelling_for_all_file_io(self):
        long = self.root / ('deep-' + 'x'*80) / ('deep-' + 'y'*80) / ('deep-' + 'z'*80) / 'input.txt'
        security.filesystem_path(long.parent).mkdir(parents=True)
        security.filesystem_path(long).write_bytes(b'synthetic long path')
        original_open, original_lstat = Path.open, Path.lstat
        def checked(method):
            def run(path, *args, **kwargs):
                if len(str(path)) >= 260 and not str(path).startswith('\\\\?\\'):
                    raise OSError('Synthetic Windows ordinary long-path restriction')
                return method(path, *args, **kwargs)
            return run
        with patch.object(Path, 'open', checked(original_open)), patch.object(Path, 'lstat', checked(original_lstat)):
            self.assertEqual(security.bounded_read(long), b'synthetic long path')
            self.assertEqual(security.contained(self.root, security.filesystem_path(long)), long)


class DashboardSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = db.load_config(Path(self.tmp.name))
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)
        self.srv = web.BoundedHTTPServer(('127.0.0.1', 0), web.Handler)
        web._con, web._cfg = self.con, dict(self.cfg, port=self.srv.server_port)
        web.BOOTSTRAP = 'synthetic-one-time-launch-key'
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.srv.shutdown()
        self.srv.server_close()

    def request(self, method, path='/', body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.srv.server_port, timeout=3)
        try:
            c.request(method, path, body=body, headers=headers or {})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read().decode()
        finally:
            c.close()

    def test_anonymous_dashboard_cannot_leak_token_or_mutate(self):
        status, _, body = self.request('GET')
        self.assertEqual(status, 401)
        self.assertNotIn(web.TOKEN, body)
        self.assertNotIn(web.SESSION, body)
        self.assertNotIn(web.BOOTSTRAP, body)
        self.assertEqual(self.request('POST', body='token=' + web.TOKEN)[0], 403)

    def test_launcher_login_works_once_and_gives_private_cookie(self):
        status, headers, _ = self.request('POST', '/session', 'key=' + web.BOOTSTRAP,
                                         {'Origin': f'http://127.0.0.1:{self.srv.server_port}'})
        self.assertEqual(status, 303)
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        self.assertIn('SameSite=Strict', headers['Set-Cookie'])
        self.assertEqual(self.request('GET', headers={'Cookie': headers['Set-Cookie'].split(';')[0]})[0], 200)
        self.assertEqual(self.request('POST', '/session', 'key=synthetic-one-time-launch-key')[0], 403)

    def test_negative_huge_and_chunked_lengths_fail_promptly(self):
        for headers in ({'Content-Length': '-1'}, {'Content-Length': '999999999999999999999'},
                        {'Content-Length': '10000000'}, {'Content-Length': '0', 'Transfer-Encoding': 'chunked'}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request('POST', '/api/receipts', b'', headers)[0], 400)

    def test_cross_origin_login_rejected(self):
        for origin in ('https://unrelated.invalid', 'null', 'http://127.0.0.1:1'):
            with self.subTest(origin=origin):
                self.assertEqual(self.request('POST', '/session', 'key=' + web.BOOTSTRAP,
                                             {'Origin': origin})[0], 403)


if __name__ == '__main__':
    unittest.main()

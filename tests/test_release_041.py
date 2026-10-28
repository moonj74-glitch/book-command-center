"""Release boundary regressions using isolated records and files, never Jason's catalog."""
import contextlib
import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bookcc import api, assign, db, install, reading


class Receipts041(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.con = db.connect({'_data': str(Path(self.tmp.name) / 'data')})
        self.addCleanup(self.con.close)
        self.con.execute("INSERT INTO books(code,title) VALUES('TEST','Synthetic book')")
        self.con.commit()

    def source(self, unit='M', text='A complete synthetic manuscript. ' * 80):
        p = Path(self.tmp.name) / (unit + '.txt')
        p.write_text(text, encoding='utf-8')
        # like a scan, the row records which extractor took its text (0.4.2 refuses text without that binding)
        cur = self.con.execute("INSERT INTO files(path,name,ext,kind,book,unit,role,sha256,fp_method,mtime,text_ver) "
                               "VALUES(?,? ,'.txt','text','TEST',?,?,?,'sha256',1,?)",
                               (str(p), p.name, unit, 'manuscript' if unit == 'M' else 'chapter', reading.digest(text),
                                reading.EXTRACT_VERSION))
        self.con.execute('INSERT INTO file_text(path,name,body) VALUES(?,?,?)', (str(p), p.name, text))
        self.con.commit()
        return 'F' + str(cur.lastrowid)

    def assignment(self, **kw):
        return assign.create(self.con, 'TEST', kw.pop('task', 'review'), 'GPT', kw.pop('prompt', 'Review it'), **kw)

    def payload(self, aid, complete=True):
        card = assign.card(self.con, aid)
        cov = []
        for i in card['inputs']:
            if i.get('ref') and i.get('required'):
                page = reading.read(self.con, i['ref'], max_chars=100000)
                cov.append({k: page[k] for k in ('ref', 'start', 'end', 'chunk_sha256')})
        return {'assignment': aid, 'ai': 'GPT', 'token': card['receipt']['token'],
                'rules_version': card['rules_version'], 'coverage': cov,
                'output': {'name': 'review.txt', 'text': 'Useful findings. ' * 200}, 'claims': {'complete': complete}}

    def result(self, **kw):
        a = self.assignment(**kw)
        return a, assign.submit(self.con, self.payload(a['id']))

    def test_review_without_source_is_failed(self):
        _, r = self.result()
        self.assertEqual(r['state'], 'failed')
        self.assertFalse(r['validation']['coverage']['complete'])

    def test_missing_expected_chapter_is_not_silently_omitted(self):
        self.source('C1')
        self.con.execute("INSERT INTO expected_parts VALUES('TEST','C1',1)")
        self.con.execute("INSERT INTO expected_parts VALUES('TEST','C2',2)")
        self.con.commit()
        a, r = self.result()
        self.assertEqual(r['state'], 'failed')
        self.assertTrue(any(i.get('unit') == 'C2' and i['required'] and not i.get('ref')
                            for i in assign.card(self.con, a['id'])['inputs']))

    def test_reviewer_declaring_incomplete_cannot_validate_full_review(self):
        self.source()
        a = self.assignment()
        r = assign.submit(self.con, self.payload(a['id'], complete=False))
        self.assertEqual(r['state'], 'failed')

    def test_changed_open_prompt_is_a_new_assignment(self):
        self.source()
        a = self.assignment()
        b = self.assignment(prompt='Check citations only')
        self.assertTrue(b['created'])
        self.assertNotEqual(a['id'], b['id'])

    def test_declined_result_is_not_reused(self):
        self.source()
        _, r = self.result()
        assign.decide(self.con, r['receipt'], False, 'Not suitable')
        self.assertTrue(self.assignment()['created'])

    def test_changed_rules_and_purpose_are_new_work(self):
        self.source()
        self.result(workflow_rules='Rule one', purpose='Fact check')
        self.assertTrue(self.assignment(workflow_rules='Rule two', purpose='Fact check')['created'])
        self.assertTrue(self.assignment(workflow_rules='Rule one', purpose='Citation audit')['created'])
        with patch.object(assign, 'RULES_VERSION', 'new-rule-version'):
            self.assertTrue(self.assignment(workflow_rules='Rule one', purpose='Fact check')['created'])

    def test_incomplete_nonreview_result_is_not_reused(self):
        self.source()
        a = self.assignment(task='research')
        r = assign.submit(self.con, self.payload(a['id'], complete=False))
        self.assertEqual(r['state'], 'validated')  # a valid report of partial work is allowed
        self.assertTrue(self.assignment(task='research')['created'])

    def test_stale_or_withdrawn_result_cannot_be_accepted(self):
        ref = self.source()
        a, r = self.result()
        self.con.execute('UPDATE files SET sha256=? WHERE id=?', ('0' * 64, int(ref[1:])))
        self.con.commit()
        with self.assertRaises(ValueError):
            assign.decide(self.con, r['receipt'], True, 'Attempt on changed inputs')
        self.assertEqual(assign.receipt_view(self.con, r['receipt'])['jason']['state'], 'pending')
        self.con.execute('UPDATE files SET sha256=? WHERE id=?',
                         (assign.card(self.con, a['id'])['inputs'][0]['sha256'], int(ref[1:])))
        self.con.commit()
        assign.withdraw(self.con, a['id'], 'No longer wanted')
        with self.assertRaises(ValueError):
            assign.decide(self.con, r['receipt'], True, 'Attempt after withdrawal')

    def test_same_receipt_key_cannot_hide_changed_claims(self):
        self.source()
        a = self.assignment()
        p = self.payload(a['id']); p['receipt_key'] = 'same-key'
        r = assign.submit(self.con, p)
        self.assertFalse(assign.submit(self.con, p)['created'])
        p['claims']['complete'] = False
        with self.assertRaises(ValueError):
            assign.submit(self.con, p)
        self.assertEqual(assign.receipt_view(self.con, r['receipt'])['state'], 'validated')
        # Retries of receipts recorded under the 0.4.0 default key also stay idempotent.
        p['claims']['complete'] = True
        p.pop('receipt_key')
        legacy = reading.digest(json.dumps([a['id'], reading.digest(p['output']['text']),
                                           p['coverage'], p['claims']], sort_keys=True))
        self.con.execute('UPDATE receipts SET receipt_key=? WHERE id=?', (legacy, r['receipt']))
        self.con.commit()
        self.assertEqual(assign.submit(self.con, p)['receipt'], r['receipt'])
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM receipts').fetchone()[0], 1)

    def test_reused_result_can_be_read_in_bounded_pages(self):
        self.source()
        _, r = self.result()
        reuse = self.assignment()
        self.assertEqual(reuse['outcome'], 'reused')
        path = f"/api/receipt/{r['receipt']}/output?max_chars=500"
        chunks = []
        before = self.con.total_changes
        while path:
            status, page = api.handle(self.con, path)
            self.assertEqual(status, 200, page)
            self.assertLessEqual(len(page['text']), 500)
            self.assertEqual(page['chunk_sha256'], reading.digest(page['text']))
            chunks.append(page['text']); path = page['next']
        self.assertEqual(''.join(chunks), 'Useful findings. ' * 200)
        self.assertEqual(self.con.total_changes, before)

    def test_hash_only_output_is_recorded_but_not_automatically_reused(self):
        self.source()
        a = self.assignment()
        p = self.payload(a['id'])
        p['output'] = {'name': 'external-review.txt', 'sha256': 'a' * 64}
        r = assign.submit(self.con, p)
        self.assertEqual(r['state'], 'validated')
        self.assertTrue(self.assignment()['created'])


class Installer041(unittest.TestCase):
    def test_partial_copy_failure_removes_new_modules_and_restores_existing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            release, target = root / 'release', root / 'target'
            for p in (release, target):
                (p / 'bookcc').mkdir(parents=True)
            old = '__version__ = "0.3.1"\n'
            (target / 'bookcc' / '__init__.py').write_text(old)
            (target / 'config.json').write_text('{"port": 0}')
            (release / 'bookcc' / '__init__.py').write_text('__version__ = "0.4.1"\n')
            (release / 'bookcc' / 'aaa_new.py').write_text('new = True\n')
            (release / 'bookcc' / 'zzz_fail.py').write_text('new = True\n')
            copy = shutil.copy2
            def interrupted(src, dest, *a, **kw):
                if Path(src) == release / 'bookcc' / 'zzz_fail.py':
                    Path(dest).write_bytes(b'partial')
                    raise OSError('simulated interrupted program copy')
                return copy(src, dest, *a, **kw)
            with patch.object(install.shutil, 'copy2', interrupted), contextlib.redirect_stdout(io.StringIO()):
                result = install.install(target, release, run_tests=False)
            self.assertFalse(result['ok'])
            self.assertTrue(result['rolled_back'])
            self.assertEqual((target / 'bookcc' / '__init__.py').read_text(), old)
            self.assertEqual(sorted(p.name for p in (target / 'bookcc').iterdir()), ['__init__.py'])
            self.assertEqual((target / 'config.json').read_text(), '{"port": 0}')


if __name__ == '__main__':
    unittest.main()

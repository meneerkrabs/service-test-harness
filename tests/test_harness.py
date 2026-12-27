import os
from pathlib import Path
import sys
import tempfile
import unittest

import service_test_harness as harness


class Execution(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def write(self, name, body):
        (self.root / (name + '.py')).write_text(body, encoding='utf8')

    def test_zero_and_skipped_never_pass(self):
        for name, body, count in [('test_empty', '', 0), ('test_skip',
                'import unittest\nclass T(unittest.TestCase):\n @unittest.skip("skip")\n def test_one(self): pass', 1)]:
            self.write(name, body)
            row = harness.execute_one(name, self.root)
            self.assertEqual((row['status'], row['run'], row['skipped']), ('failure', count, count))

    def test_order_isolation_and_barriers(self):
        names = ['test_slow', 'test_fast', 'test_shared', 'test_tail']
        for index, name in enumerate(names):
            self.write(name, f"""import unittest, os, time, tempfile
from pathlib import Path
class T(unittest.TestCase):
    def test_one(self):
        root = Path(__file__).resolve().parent
        cwd = Path.cwd()
        if {index} == 2:
            self.assertEqual(root, cwd)
            self.assertTrue(all((root / n).exists() for n in ('test_slow', 'test_fast')))
        elif cwd != root:
            self.assertEqual(cwd, Path.home())
            self.assertEqual(cwd, Path(tempfile.gettempdir()))
            Path('unique').touch(exist_ok=False)
            if {index} == 0:
                for _ in range(300):
                    if (root / 'test_fast').exists(): break
                    time.sleep(.01)
                self.assertTrue((root / 'test_fast').exists())
        if {index} == 3: self.assertTrue((root / 'test_shared').exists())
        (root / __name__).write_text(str(cwd))
""")
        serial = harness.run_inventory(names, self.root)
        for n in names:
            self.assertEqual((self.root / n).read_text(), str(self.root.resolve()))
            (self.root / n).unlink()
        parallel = harness.run_inventory(names, self.root, workers=2, isolated=set(names)-{'test_shared'})
        self.assertEqual(serial, parallel)
        self.assertEqual([r['suite'] for r in parallel], names)
        self.assertTrue(all(r['status'] == 'success' for r in parallel), parallel)
        dirs = {Path((self.root / n).read_text()) for n in names}
        self.assertEqual(len(dirs), 4)
        self.assertEqual([d for d in dirs if d.exists()], [self.root.resolve()])

    def test_invalid_limits_and_empty_inventory(self):
        for workers in [0, 9, True, 1.5]:
            with self.assertRaises(ValueError):
                harness.run_inventory(['test_absent'], self.root, workers=workers)
        with self.assertRaises(ValueError):
            harness.run_inventory([], self.root)

    def test_child_errors_do_not_truncate_inventory(self):
        self.write('test_broken', 'raise ImportError("private")')
        self.write('test_exit', 'import os; os._exit(0)')
        self.write('test_bad', 'import unittest\nclass T(unittest.TestCase):\n def test_bad(self): self.fail("private")')
        self.write('test_wait', 'import time; time.sleep(10)')
        names = ['test_broken', 'test_exit', 'test_bad', 'test_wait', 'test_missing']
        rows = harness.run_inventory(names, self.root, 2, workers=2, isolated=names)
        self.assertEqual([r['status'] for r in rows], ['failure','child_error','failure','timeout','missing'])
        self.assertEqual(rows[2]['bad_tests'], [{'kind':'failure', 'id':'test_bad.T.test_bad'}])
        self.assertNotIn('private', str(rows))

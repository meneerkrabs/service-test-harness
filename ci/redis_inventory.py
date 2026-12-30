"""Exercise two independent local Redis processes in the parallel harness."""
from pathlib import Path
from tempfile import TemporaryDirectory
from service_test_harness import run_inventory

SUITE = r"""
import subprocess
import time
import unittest
from pathlib import Path

class Storage(unittest.TestCase):
    def test_namespace(self):
        with subprocess.Popen(['redis-server', '--port', '0', '--unixsocket', 'db.sock',
                               '--unixsocketperm', '700', '--save', '', '--appendonly', 'no'],
                              stdout=subprocess.DEVNULL) as server:
            try:
                def command(*args):
                    return subprocess.check_output(['redis-cli', '-s', 'db.sock', '--raw', *args],
                                                   timeout=3, text=True).strip()
                for _ in range(200):
                    if server.poll() is not None:
                        self.fail('server exited')
                    if Path('db.sock').is_socket():
                        break
                    time.sleep(.01)
                self.assertEqual(command('PING'), 'PONG')
                self.assertEqual(command('DBSIZE'), '0')
                self.assertEqual(command('SET', 'common', __name__, 'NX'), 'OK')
                self.assertEqual(command('GET', 'common'), __name__)
                self.assertEqual(command('INCR', 'count'), '1')
            finally:
                server.terminate()
                server.wait(timeout=5)
"""

with TemporaryDirectory() as path:
    names = ['test_oak', 'test_pine', 'test_elm', 'test_ash']
    for name in names:
        (Path(path) / (name + '.py')).write_text(SUITE)
    rows = run_inventory(names, path, workers=2, isolated=set(names), seconds=25)
    print(rows)
    if [r['suite'] for r in rows] != names or any(r['status'] != 'success' or r['run'] != 1 or r['skipped'] for r in rows):
        raise SystemExit('Redis isolation check failed')

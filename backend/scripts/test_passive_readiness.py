"""Python-only loopback contract tests; no Java or real planner is started."""
import importlib.util
import json
from pathlib import Path
import threading
import subprocess
import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer


spec = importlib.util.spec_from_file_location('passive_driver', Path(__file__).with_name('check-planner-load.py'))
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


class PassiveHealthTest(unittest.TestCase):
    def observe(self, payload, status=200):
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args):
                pass
        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                value = driver.passive_health(server.server_port, 'campus-mm-0.5')
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(['/api/v1/health'], requests)
        return value

    def test_cli_requires_explicit_passive_opt_in_and_records_it_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'missing.json'
            process = subprocess.run([sys.executable, '-B', str(Path(driver.__file__)),
                                      '--passive-readiness', '--jar', 'missing', '--output', str(output)],
                                     capture_output=True, text=True, timeout=5)
            self.assertNotEqual(0, process.returncode)
            self.assertEqual('passive', json.loads(output.read_text())['readiness'])

    def test_observes_real_persistent_handshake_without_sending_query(self):
        data = dict(applicationLive=True, dataReady=True, plannerReady=True,
                    graphVersion='campus-mm-0.5', mode='persistent', state='READY', handshakeMs=123)
        self.assertEqual(data, self.observe(data))

    def test_rejects_malformed_missing_or_untrusted_health_fields(self):
        valid = dict(applicationLive=True, dataReady=True, plannerReady=True,
                     graphVersion='campus-mm-0.5', mode='persistent', state='READY', handshakeMs=0)
        for field in valid:
            with self.subTest(missing=field):
                bad = dict(valid)
                del bad[field]
                with self.assertRaises(ValueError):
                    self.observe(bad)
        for patch in ({'applicationLive': 1}, {'dataReady': 'true'}, {'plannerReady': 1},
                      {'graphVersion': 'campus-mm-0.6'}, {'mode': 'cli'}, {'mode': 'PERSISTENT'},
                      {'state': 'ready'}, {'handshakeMs': True}, {'handshakeMs': -1},
                      {'handshakeMs': 1.5}, {'handshakeMs': None}, {'state': 'STARTING'},
                      {'plannerReady': False}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.observe(dict(valid, **patch))
        with self.assertRaises(ValueError):
            self.observe(valid, status=503)

    def test_starting_is_valid_but_not_ready_and_unknown_fields_are_not_persisted(self):
        data = dict(applicationLive=True, dataReady=True, plannerReady=False,
                    graphVersion='campus-mm-0.5', mode='persistent', state='STARTING', handshakeMs=None)
        self.assertEqual(data, self.observe(dict(data, privatePath='SECRET')))


if __name__ == '__main__':
    unittest.main()

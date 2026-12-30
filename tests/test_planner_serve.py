"""Exercise the resident protocol against the same graph as the one-shot CLI."""
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'planner-cpp/build/planner_cli'
if not CLI.exists():
    CLI = CLI.with_suffix('.exe')
GRAPH = ROOT / 'data/graph.campus-mm.json'


@unittest.skipUnless(CLI.is_file(), 'Build planner_cli first')
class ResidentPlanner(unittest.TestCase):
    def test_bad_lines_do_not_end_session_or_contaminate_next_request(self):
        example = ROOT / 'contract/v0.2/examples/req-03-depart-now-gongda.json'
        request = json.dumps(json.loads(example.read_bytes())).encode()
        lines = [request, b'not-json', b'"\xff"', request]
        run = subprocess.run([CLI, '--serve', GRAPH], input=b'\n'.join(lines) + b'\n',
                             capture_output=True, timeout=30)
        self.assertEqual(0, run.returncode, run.stderr)
        ready, first, malformed, invalid_utf8, last = map(json.loads, run.stdout.splitlines())
        self.assertIs(ready['ready'], True)
        self.assertEqual('0.2', ready['schema_version'])
        for response in (first, last):
            self.assertEqual('OK', response['status'])
            self.assertEqual(ready['graph_version'], response['data_freshness']['graph_version'])
        for error in (malformed, invalid_utf8):
            self.assertIs(error['protocol_error'], True)
            self.assertEqual('INVALID_REQUEST', error['code'])

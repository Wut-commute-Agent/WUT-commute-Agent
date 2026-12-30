"""Local filesystem/CLI/process boundary tests; never start a Java JVM."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from planner_events import collect_events
from test_execution_events import success, trace

spec = importlib.util.spec_from_file_location('events_driver', Path(__file__).with_name('check-planner-load.py'))
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


CLOSED = b'INFO 42 --- [ionShutdownHook] c.e.w.c.planner.execution.PlannerCli  : planner lifecycle=CLOSED close_ms=34\n'


class EventCollectionTest(unittest.TestCase):
    def test_only_fixed_regular_bounded_file_is_accepted_without_leaking_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'planner-events.csv'
            Path(tmp, 'server.log').write_bytes(b'WUT_PLANNER_EVIDENCE_OK,4\n' + CLOSED)
            for kind in ('missing', 'symlink', 'directory', 'fifo', 'malformed', 'oversize', 'valid'):
                with self.subTest(kind=kind):
                    if kind == 'symlink':
                        target.symlink_to('/private/SECRET')
                    elif kind == 'directory':
                        target.mkdir()
                    elif kind == 'fifo':
                        os.mkfifo(target)
                    elif kind == 'malformed':
                        target.write_bytes(b'SECRET /private/path\n')
                    elif kind == 'oversize':
                        with target.open('wb') as stream:
                            stream.truncate(8 * 1024 * 1024 + 1)
                    elif kind == 'valid':
                        target.write_bytes(trace(success(1)))
                    try:
                        if kind == 'valid':
                            self.assertEqual(4, len(collect_events(tmp)))
                        else:
                            with self.assertRaisesRegex(ValueError, '^Invalid execution evidence$'):
                                collect_events(tmp)
                    finally:
                        if target.is_dir():
                            target.rmdir()
                        else:
                            target.unlink(missing_ok=True)

    def test_complete_csv_without_matching_close_acknowledgement_is_not_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, 'planner-events.csv').write_bytes(trace(success(1)))
            ack = b'WUT_PLANNER_EVIDENCE_OK,4\n'
            for log in (b'', b'close failed\n', b'WUT_PLANNER_EVIDENCE_OK,3\n',
                        b'prefix ' + ack, ack[:-1], ack * 2):
                Path(tmp, 'server.log').write_bytes(log + CLOSED)
                with self.subTest(log=log), self.assertRaises(ValueError):
                    collect_events(tmp)
            Path(tmp, 'server.log').write_bytes(b'started\n' + ack + CLOSED + b'exit\n')
            self.assertEqual(4, len(collect_events(tmp)))

    def test_ack_before_failed_or_unconfirmed_return_is_not_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, 'planner-events.csv').write_bytes(trace(success(1)))
            ack = b'WUT_PLANNER_EVIDENCE_OK,4\n'
            for log in (ack, ack + b'Planner execution evidence failed\n', CLOSED + ack,
                        ack + CLOSED * 2, ack + CLOSED[:-1], ack + CLOSED.replace(b'34', b'6000'),
                        ack + CLOSED.replace(b'PlannerCli', b'Other'), ack + CLOSED.replace(b'34', b'-1')):
                Path(tmp, 'server.log').write_bytes(log)
                with self.subTest(log=log), self.assertRaisesRegex(ValueError, '^Invalid execution evidence$'):
                    collect_events(tmp)
            Path(tmp, 'server.log').write_bytes(ack + CLOSED.replace(b'34', b'5999'))
            self.assertEqual(4, len(collect_events(tmp)))

    def test_tool_identity_includes_the_new_core_replayer(self):
        with tempfile.TemporaryDirectory() as tmp:
            java = Path(tmp) / 'version-fixture'
            java.write_text('#!' + sys.executable + '\nprint(\'openjdk version "21.0.9"\')\n')
            java.chmod(0o700)
            identity = driver.environment(java, java, java, 'campus-mm-0.5')
            self.assertEqual(driver.sha256(Path(driver.__file__).with_name('planner_events.py')),
                             identity['tools']['planner_events.py'])
            self.assertEqual(64, len(identity['tool_sha256']))

    def test_cli_requires_passive_and_keeps_opt_in_on_sanitized_failure_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'report.json'
            args = [sys.executable, '-B', driver.__file__, '--jar', 'missing',
                    '--output', str(output), '--execution-events']
            process = subprocess.run(args, capture_output=True, text=True, timeout=5)
            self.assertEqual(2, process.returncode)
            self.assertIn('--passive-readiness', process.stderr)
            self.assertFalse(output.exists())
            process = subprocess.run(args + ['--passive-readiness'], capture_output=True, text=True, timeout=5)
            self.assertEqual(1, process.returncode)
            report = json.loads(output.read_text())
            self.assertIs(report['execution_events'], True)
            self.assertEqual('fail', report['summary']['execution_events']['status'])

    def test_owned_python_process_exports_after_close_in_private_working_directory(self):
        # Python is an OS-boundary fixture, not a replacement for real Java/C++ acceptance.
        with tempfile.TemporaryDirectory() as root:
            fixture = Path(root) / 'fake-java'
            fixture.write_text('#!' + sys.executable + '\n'
                'import os, pathlib, signal, sys, time\n'
                'args = sys.argv[1:]\n'
                'assert args.index("-Dwut.planner.executionEvidence=true") < args.index("-jar")\n'
                'assert "-Djava.io.tmpdir=" + os.getcwd() in args\n'
                'assert pathlib.Path.cwd().stat().st_mode & 0o077 == 0\n'
                'def close(*unused):\n'
                '    pathlib.Path("planner-events.csv").write_bytes('
                + repr(trace(success(1))) + ')\n'
                '    print("WUT_PLANNER_EVIDENCE_OK,4", flush=True)\n'
                '    sys.stdout.buffer.write(' + repr(CLOSED) + ')\n'
                '    sys.exit(0)\n'
                'signal.signal(signal.SIGTERM, close)\n'
                'print("Tomcat started on port 1", flush=True)\n'
                'while True: time.sleep(.01)\n')
            fixture.chmod(0o700)
            report = dict(environment={'graph_version': 'campus-mm-0.5'}, checks={},
                          instances=[], rounds=[], readiness='passive', execution_events=True)
            directories = []
            for number in (1, 2):
                with tempfile.TemporaryDirectory(dir=root) as scratch:
                    directories.append(scratch)
                    with self.assertRaises((OSError, ValueError)):
                        driver.run_instance(report, number, [('cold', 1, None)], str(fixture),
                                            'unused.jar', str(fixture), Path('unused.graph'), scratch, lambda: None)
                    self.assertEqual(4, len(report['instances'][-1]['execution_events']))
                    self.assertTrue(report['checks'][f'execution_events_{number}'])
                    self.assertTrue(Path(scratch, 'planner-events.csv').exists())
                self.assertFalse(Path(scratch).exists())
            self.assertNotEqual(*directories)


if __name__ == '__main__':
    unittest.main()

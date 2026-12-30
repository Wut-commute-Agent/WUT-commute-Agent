import http.client
import importlib.util
import json
import os
import select
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from load_driver import burst, paced, plan
from planner_resources import planner_pids


class InstanceSafetyTest(unittest.TestCase):
    # Only tiny local HTTP exchanges and Python subprocesses; no JVM or load run.
    FAKE_JAVA = r'''
import json, os, signal, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
worker = None
ready_at = time.monotonic() + .35
def ensure_worker():
    global worker
    if worker is None or worker.poll() is not None:
        worker = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
def stop(signum, frame):
    if sys.argv[1] == 'timeout':
        return
    if sys.argv[1] == 'orphan':
        raise SystemExit(0)
    if worker is not None:
        worker.terminate()
        worker.wait()
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        ensure_worker()
        if self.path == '/api/v1/health':
            if sys.argv[1] == 'starting' and time.monotonic() < ready_at:
                self.reply(json.dumps(dict(applicationLive=True, dataReady=True, plannerReady=False,
                                graphVersion='campus-mm-0.5', mode='persistent', state='STARTING',
                                handshakeMs=None)).encode())
                return
            self.reply(json.dumps(dict(applicationLive=True, dataReady=True, plannerReady=True,
                            graphVersion='campus-mm-0.5', mode='persistent', state='READY',
                            handshakeMs=17)).encode())
            return
        self.reply(json.dumps({'graphVersion': 'campus-mm-0.5',
                              'places': [{'id': str(i)} for i in range(78)]}).encode())
    def business_reply(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header('X-Planner-Backend', 'cpp')
        self.send_header('X-Graph-Version', 'campus-mm-0.5')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        crashed = worker is not None and worker.poll() is not None
        ensure_worker()
        if sys.argv[1].startswith('recover'):
            if crashed and sys.argv[1] in ('recover503', 'recover502'):
                status = 503 if sys.argv[1] == 'recover503' else 502
                code = 'PLANNER_UNAVAILABLE' if status == 503 else 'PLANNER_INVALID_RESPONSE'
                self.business_reply(dict(status='ERROR', code=code, message='synthetic', requestId='test',
                                         error=dict(code=code, message='synthetic')), status)
                return
            end = (datetime.fromisoformat(request['timeValue']) if request['timeValue']
                   else datetime.now(timezone.utc) + timedelta(minutes=5)).replace(second=0, microsecond=0)
            journeys = []
            for i in (1, 2):
                start = end - timedelta(minutes=i)
                journeys.append(dict(journey_id=str(i), is_best=i == 1,
                    summary=dict(total_minutes=i, depart_at=start.isoformat(), arrive_at=end.isoformat()),
                    legs=[dict(mode='walk', minutes=i, start_at=start.isoformat(), end_at=end.isoformat(),
                               **{'from': dict(node_id=request['originId']), 'to': dict(node_id=request['destinationId'])})],
                    on_time=dict(level='safe' if request['timeValue'] else 'unknown',
                                 probability=1 if request['timeValue'] else None,
                                 latest_depart_at=start.isoformat(), deadline=end.isoformat())))
            self.business_reply(dict(status='OK', graphVersion='campus-mm-0.5', error=None,
                                     journeys=journeys, best_journey_id='1'))
        else:
            self.reply(b'{}')
        if sys.argv[1] == 'die':
            os._exit(0)
        if sys.argv[1] == 'clean_exit':
            worker.terminate()
            worker.wait()
            os._exit(7)
    def reply(self, body):
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass
server = HTTPServer(('127.0.0.1', 0), Handler)
print('Tomcat started on port', server.server_port, flush=True)
server.serve_forever()
'''

    def setUp(self):
        spec = importlib.util.spec_from_file_location(
            'checked_load', Path(__file__).with_name('check-planner-load.py'))
        self.driver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.driver)

    def test_owned_worker_snapshot_retains_identity_after_exit(self):
        script = ('import subprocess,sys,time; '
                  'p=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"]); '
                  'print(p.pid,flush=True); time.sleep(60)')
        app = subprocess.Popen([sys.executable, '-B', '-c', script], stdout=subprocess.PIPE, text=True)
        workers = self.driver.OwnedWorkers(app, sys.executable)
        try:
            pid = int(app.stdout.readline())
            workers.observe()
            live, seen = workers.snapshot()
            self.assertEqual(1, seen)
            self.assertEqual({pid}, set(live.values()))
            workers.signal(signal.SIGKILL)
            workers.wait(2)
            self.assertEqual(({}, 1), workers.snapshot())
        finally:
            workers.signal(signal.SIGKILL)
            workers.wait(2)
            workers.close()
            app.kill()
            app.wait(timeout=2)
            app.stdout.close()

    def test_directory_slow_headers_have_one_deadline(self):
        import socket
        with socket.socket() as server:
            server.bind(('127.0.0.1', 0))
            server.listen()
            server.settimeout(2)

            def trickle():
                with server.accept()[0] as peer:
                    peer.recv(4096)
                    try:
                        peer.sendall(b'HTTP/1.1 200 OK\r\n')
                        for _ in range(12):
                            time.sleep(.03)
                            peer.sendall(b'X-Header: slow\r\n')
                        peer.sendall(b'Content-Length: 0\r\n\r\n')
                    except (BrokenPipeError, ConnectionResetError):
                        pass

            thread = threading.Thread(target=trickle)
            thread.start()
            try:
                with self.assertRaises(TimeoutError):
                    self.driver.directory(server.getsockname()[1], 'campus-mm-0.5', timeout=.1)
            finally:
                thread.join(3)

    def exercise(self, mode, phases, periodic_failure=False, passive=False):
        report = {'environment': {'graph_version': 'campus-mm-0.5'},
                  'checks': {}, 'instances': [], 'rounds': []}
        if passive:
            report['readiness'] = 'passive'
        processes, worker_fds = [], []
        original_popen = subprocess.Popen
        original_iterdir = Path.iterdir
        original_monotonic = time.monotonic
        original_exists = Path.exists
        original_pidfd_open = os.pidfd_open
        terminating_at = []
        replacement = (original_popen([sys.executable, '-B', '-c', 'import time; time.sleep(60)'])
                       if mode == 'reuse' else None)

        def spawn(command, **kwargs):
            self.assertEqual('java', command[0], 'Only the application may start a fake server')
            process = original_popen([sys.executable, '-B', '-c', self.FAKE_JAVA, mode], **kwargs)
            processes.append(process)
            if mode == 'timeout':
                terminate = process.terminate

                def begin_shutdown():
                    terminating_at.append(original_monotonic())
                    terminate()

                process.terminate = begin_shutdown
            return process

        def remember_workers():
            app = processes[0]
            if app.poll() is not None:
                return
            for pid in planner_pids(app.pid, sys.executable):
                if any(p == pid for p, _ in worker_fds):
                    continue
                try:
                    fd = os.pidfd_open(pid)
                except ProcessLookupError:
                    continue
                if (app.poll() is None and pid in planner_pids(app.pid, sys.executable)
                        and not select.select([fd], [], [], 0)[0]):
                    worker_fds.append((pid, fd))
                else:
                    os.close(fd)

        def checkpoint():
            remember_workers()
            if mode in ('die', 'clean_exit') and report['rounds']:
                processes[0].wait(timeout=2)

        def reused(pid):
            return replacement is not None and any(
                p == pid and select.select([fd], [], [], 0)[0] for p, fd in worker_fds)

        def pidfd_open(pid, flags=0):
            return original_pidfd_open(replacement.pid if reused(pid) else pid, flags)

        def exists(path):
            if replacement is not None and any(path == Path(f'/proc/{p}') and reused(p)
                                               for p, _ in worker_fds):
                return True  # The old numeric PID now names an unrelated live process.
            return original_exists(path)

        def monotonic():
            now = original_monotonic()
            # Advance the OS clock boundary only after the graceful wait begins.
            return now + (20 if terminating_at and now - terminating_at[0] > .1 else 0)

        def iterdir(path):
            if periodic_failure and threading.current_thread().name.endswith('(_run)'):
                raise RuntimeError('synthetic periodic observation failure')
            return original_iterdir(path)

        original_request = http.client.HTTPConnection.request
        posts = []
        self.requests = []

        def request(client, method, *args, **kwargs):
            self.requests.append((method, args[0]))
            if periodic_failure:
                time.sleep(.22)
            if method == 'POST':
                remember_workers()
                posts.append(method)
            return original_request(client, method, *args, **kwargs)

        try:
            # This server is Python, not a JVM. Never start another fake server for jcmd.
            # Real NMT coverage is in test_planner_resources; here memory stays unavailable.
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.object(self.driver, 'jvm_memory', return_value={'complete': False}), \
                    patch.object(subprocess, 'Popen', side_effect=spawn), \
                    patch.object(Path, 'iterdir', iterdir), \
                    patch.object(time, 'monotonic', monotonic), \
                    patch.object(Path, 'exists', exists), \
                    patch.object(os, 'pidfd_open', pidfd_open), \
                    patch.object(http.client.HTTPConnection, 'request', request):
                error = None
                try:
                    self.driver.run_instance(report, 1, phases, 'java', 'fake.jar',
                                             sys.executable, Path(tmp) / 'graph', tmp, checkpoint)
                except RuntimeError as caught:
                    error = caught
            if replacement is not None:
                self.assertIsNone(replacement.poll(), 'unrelated replacement must survive')
            return report, error, posts, [(pid, bool(select.select([fd], [], [], 0)[0]))
                                          for pid, fd in worker_fds]
        finally:
            if replacement is not None:
                replacement.kill()
                replacement.wait(timeout=2)
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=2)
            for _, fd in worker_fds:
                try:
                    signal.pidfd_send_signal(fd, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                os.close(fd)

    def test_passive_startup_observes_handshake_before_first_ten_without_query_probe(self):
        report, error, posts, _ = self.exercise('normal', [('first', 10, None)], passive=True)
        self.assertIsNone(error)
        self.assertEqual(10, len(posts))
        self.assertEqual(17, report['instances'][0]['readiness']['handshakeMs'])
        self.assertGreaterEqual(report['instances'][0]['planner_ready_ms'], report['instances'][0]['listen_ms'])
        self.assertIs(report['checks'].get('passive_ready_1'), True)
        self.assertIs(report['checks'].get('startup_worker_1'), True)

    def test_legacy_mode_never_probes_health(self):
        report, error, posts, _ = self.exercise('normal', [('first', 10, None)])
        self.assertIsNone(error)
        self.assertEqual(10, len(posts))
        self.assertNotIn(('GET', '/api/v1/health'), self.requests)
        self.assertNotIn('readiness', report['instances'][0])

    def test_passive_idle_crash_accepts_direct_or_explicit_503_502_then_observes_new_worker(self):
        for mode, category in [('recover', 'ok'), ('recover503', 'unavailable'), ('recover502', 'planner_error')]:
            with self.subTest(mode=mode):
                report, error, posts, _ = self.exercise(
                    mode, [('first', 10, None), ('fault_recovery', 1, None)], passive=True)
                self.assertIsNone(error)
                self.assertEqual(12, len(posts), 'ten first requests, one crash observation, one real recovery; no retry')
                self.assertEqual(category, report['instances'][0]['after_idle_crash']['category'])
                self.assertEqual('ok', report['rounds'][-1]['results'][0]['category'])
                for key in ('crash_detected', 'crash_old_exited', 'crash_new_ready', 'crash_query_success', 'worker_1_1'):
                    self.assertIs(report['checks'].get(key), True, key)

    def test_passive_sampling_covers_wait_until_ready_before_any_first_route(self):
        report, error, posts, _ = self.exercise('starting', [('first', 10, None)], passive=True)
        self.assertIsNone(error)
        self.assertEqual(10, len(posts))
        first_post = next(i for i, request in enumerate(self.requests) if request[0] == 'POST')
        self.assertGreater(first_post, 1)
        self.assertTrue(all(request == ('GET', '/api/v1/health') for request in self.requests[:first_post]))
        self.assertGreaterEqual(len(report['instances'][0]['startup']['samples']), 3)
        self.assertGreater(report['instances'][0]['planner_ready_ms'] - report['instances'][0]['listen_ms'], 200)

    def test_passive_invalid_crash_or_fake_success_cannot_pass(self):
        report, error, posts, _ = self.exercise(
            'normal', [('first', 1, None), ('fault_recovery', 1, None)], passive=True)
        self.assertIsNone(error)
        self.assertEqual(3, len(posts))
        self.assertIs(report['checks']['crash_detected'], False)
        self.assertIs(report['checks']['crash_query_success'], False)

    def test_legacy_keeps_strict_crash_detection_even_if_query_directly_recovers(self):
        report, error, posts, _ = self.exercise('recover', [('first', 1, None), ('fault_recovery', 1, None)])
        self.assertIsNone(error)
        self.assertEqual(3, len(posts))
        self.assertIs(report['checks']['crash_detected'], False)
        self.assertEqual(('ok', 200), (report['instances'][0]['after_idle_crash']['category'],
                                      report['instances'][0]['after_idle_crash']['http_status']))
        self.assertNotIn(('GET', '/api/v1/health'), self.requests)

    def test_dead_java_stops_before_next_http_send(self):
        report, error, posts, workers = self.exercise('die', [('cold', 1, None), ('cold', 1, None)])
        self.assertIsNotNone(error)
        self.assertEqual(['POST'], posts)
        self.assertTrue(workers)
        self.assertTrue(all(exited for _, exited in workers))
        self.assertIs(report['checks'].get('exit_1'), False)
        self.assertIs(report['checks'].get('cleanup_1'), True)

    def test_java_exit_after_last_request_is_not_graceful_shutdown(self):
        report, error, _, workers = self.exercise('clean_exit', [('cold', 1, None)])
        self.assertIsNone(error)
        self.assertTrue(all(exited for _, exited in workers))
        self.assertIs(report['checks'].get('graceful_1'), False)
        self.assertIs(report['checks'].get('exit_1'), True)

    def test_observed_orphan_fails_shutdown_and_is_safely_cleaned(self):
        report, error, _, workers = self.exercise('orphan', [('cold', 1, None)])
        self.assertIsNone(error)
        self.assertTrue(workers)
        self.assertTrue(all(exited for _, exited in workers))
        self.assertIs(report['checks'].get('exit_1'), False)
        self.assertIs(report['checks'].get('cleanup_1'), True)

    def test_reused_numeric_pid_is_not_reopened_or_signalled(self):
        report, error, _, workers = self.exercise('reuse', [('cold', 1, None)])
        self.assertIsNone(error)
        self.assertTrue(workers)
        self.assertTrue(all(exited for _, exited in workers))
        self.assertIs(report['checks'].get('exit_1'), True)
        self.assertIs(report['checks'].get('cleanup_1'), True)

    def test_shutdown_timeout_fails_and_cleans_observed_worker(self):
        report, error, _, workers = self.exercise('timeout', [('cold', 1, None)])
        self.assertIsNone(error)
        self.assertTrue(workers)
        self.assertTrue(all(exited for _, exited in workers))
        self.assertIs(report['checks'].get('graceful_1'), False)
        self.assertIs(report['checks'].get('exit_1'), False)
        self.assertIs(report['checks'].get('cleanup_1'), True)

    def test_periodic_failures_invalidate_startup_cold_first_and_fault_recovery(self):
        report, error, posts, _ = self.exercise(
            'normal', [('cold', 1, None), ('first', 1, None), ('fault_recovery', 1, None)], True)
        self.assertIsNone(error)
        self.assertEqual(4, len(posts))
        for key in ('startup_periodic_1', 'periodic_1_0', 'periodic_1_1', 'periodic_1_2'):
            self.assertIs(report['checks'].get(key), False, key)


class SendingTest(unittest.TestCase):
    def test_cold_and_first_use_different_instances_and_full_keeps_all_rounds(self):
        for profile, cold, repeats in [('quick', 1, 3), ('full', 5, 20)]:
            instances = plan(profile)
            self.assertEqual([[('cold', 1, None)]] * cold, instances[:-1])
            shared = instances[-1]
            self.assertEqual(('first', 10, None), shared[0])
            for size in (1, 5, 10, 20, 50, 100):
                self.assertEqual(repeats, shared.count(('burst', size, None)))
            self.assertEqual(3, shared.count(('recovery', 1, None)))
            self.assertIn(('steady', 150 if profile == 'quick' else 1500, 5), shared)
            self.assertEqual(profile == 'full', ('soak', 1800, 1) in shared)
            self.assertEqual(('fault_recovery', 1, None), shared[-1])

    def test_missing_dependency_preserves_failure_without_private_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / 'probe.json'
            private = str(Path(tmp) / 'SECRET_marker')
            command = [sys.executable, '-B', str(Path(__file__).with_name('check-planner-load.py')),
                       '--profile', 'quick', '--jar', private, '--output', str(report)]
            result = subprocess.run(command, env=dict(os.environ, WUT_PLANNER_EXE=private),
                                    capture_output=True, text=True, timeout=5)
            self.assertNotEqual(0, result.returncode)
            self.assertFalse(json.loads(report.read_text())['passed'])
            self.assertNotIn('SECRET_marker', result.stderr + result.stdout + report.read_text()
                             + report.with_suffix('.html').read_text())

    def test_real_run_cannot_overwrite_an_earlier_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'probe.json'
            previous = output.with_suffix('.html')
            previous.write_text('first attempt')
            command = [sys.executable, '-B', str(Path(__file__).with_name('check-planner-load.py')),
                       '--jar', 'missing.jar', '--output', str(output)]
            result = subprocess.run(command, capture_output=True, timeout=5)
            self.assertNotEqual(0, result.returncode)
            self.assertEqual('first attempt', previous.read_text())
            self.assertFalse(output.exists())

    def test_sigterm_preserves_completed_rounds_and_stops_owned_jvm(self):
        self.check_interruption(False)

    def test_final_publication_failure_keeps_sidecar_and_historical_file(self):
        self.check_interruption(True)

    def check_interruption(self, publication_failure):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            java_home = root / 'jdk'
            (java_home / 'bin').mkdir(parents=True)
            java = java_home / 'bin/java'
            pidfile = root / 'jvm.pid'
            java.write_text(f'''#!{sys.executable}
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
if '-version' in sys.argv:
    print('openjdk version "21.0.1"')
    raise SystemExit(0)
Path({str(pidfile)!r}).write_text(str(os.getpid()))
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({{'graphVersion': 'campus-mm-0.5',
                            'places': [{{'id': str(i)}} for i in range(78)]}}).encode()
        self.reply(body)
    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']))
        self.reply(b'{{}}')
    def reply(self, body):
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass
server = HTTPServer(('127.0.0.1', 0), Handler)
print('Tomcat started on port', server.server_port, flush=True)
server.serve_forever()
''')
            java.chmod(0o700)
            jar, graph = root / 'SECRET.jar', root / 'SECRET.graph'
            jar.write_bytes(b'fake jar')
            graph.write_text('{"version":"campus-mm-0.5"}')
            output = root / 'probe.json'
            partial = output.with_suffix('.partial.json')
            command = [sys.executable, '-B', str(Path(__file__).with_name('check-planner-load.py')),
                       '--jar', str(jar), '--output', str(output)]
            env = dict(os.environ, JAVA_HOME=str(java_home), WUT_PLANNER_EXE=sys.executable,
                       WUT_PLANNER_GRAPH=str(graph))
            process = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True)
            owned = None
            owned_fd = None
            owned_handles = []

            def remember_owned():
                if process.poll() is not None:
                    return None, None
                try:
                    pid = int(pidfile.read_text())
                except (OSError, ValueError):
                    return None, None
                for previous_pid, fd in owned_handles:
                    if previous_pid == pid and not select.select([fd], [], [], 0)[0]:
                        return pid, fd
                try:
                    fd = os.pidfd_open(pid)
                except ProcessLookupError:
                    return None, None
                if (process.poll() is None and pid in planner_pids(process.pid, sys.executable)
                        and not select.select([fd], [], [], 0)[0]):
                    owned_handles.append((pid, fd))
                    return pid, fd
                os.close(fd)
                return None, None

            try:
                deadline = time.monotonic() + 8
                snapshot = {}
                while time.monotonic() < deadline and process.poll() is None:
                    owned, owned_fd = remember_owned()
                    try:
                        snapshot = json.loads(partial.read_text())
                    except (FileNotFoundError, ValueError):
                        pass
                    if len(snapshot.get('rounds', [])) >= 2:
                        break
                    time.sleep(.01)
                self.assertGreaterEqual(len(snapshot.get('rounds', [])), 2)
                owned, owned_fd = remember_owned()
                self.assertTrue(Path(f'/proc/{owned}').exists())
                self.assertIsNotNone(owned_fd)
                self.assertIn('tool_sha256', snapshot['environment'])
                self.assertTrue(all('rate' in row and 'rate_per_second' not in row
                                    for row in snapshot['rounds']))
                self.assertEqual({'cold', 'first'}, {r['phase'] for r in snapshot['rounds'][:2]})
                duplicate = subprocess.run(command, env=env, capture_output=True, timeout=3)
                self.assertNotEqual(0, duplicate.returncode)
                self.assertTrue(Path(f'/proc/{owned}').exists())
                if publication_failure:
                    output.with_suffix('.html').write_text('historical report')
                process.send_signal(signal.SIGTERM)
                stdout, stderr = process.communicate(timeout=5)
                self.assertNotEqual(0, process.returncode)
                if publication_failure:
                    self.assertEqual('historical report', output.with_suffix('.html').read_text())
                    self.assertFalse(output.exists())
                    report = json.loads(partial.read_text())
                else:
                    report = json.loads(output.read_text())
                self.assertGreaterEqual(len(report['rounds']), 2)
                self.assertFalse(report['checks']['completed'])
                self.assertFalse(Path(f'/proc/{owned}').exists())
                self.assertEqual(publication_failure, partial.exists())
                self.assertNotIn('SECRET', stdout + json.dumps(report))
                if not publication_failure:
                    self.assertNotIn('SECRET', stderr + output.with_suffix('.html').read_text())
                    self.assertIn('exit_1', report['checks'])
                    self.assertIn('exit_2', report['checks'])
                self.assertEqual([], list(root.glob('probe.partial.json.*')))
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate()
                for _, fd in owned_handles:
                    try:
                        signal.pidfd_send_signal(fd, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    finally:
                        os.close(fd)

    def test_burst_releases_every_participant_and_preserves_failures(self):
        all_active = threading.Barrier(5, timeout=2)

        def send(case):
            all_active.wait()
            return 'timeout' if case == 2 else 'ok'

        results, duration = burst(send, list(range(5)))
        self.assertEqual(['ok', 'ok', 'timeout', 'ok', 'ok'], results)
        self.assertGreater(duration, 0)

    def test_paced_window_has_no_initial_probe_or_extra_tail_request(self):
        sent = []
        results, duration = paced(lambda i: sent.append(i) or i, range(3), 20)
        self.assertEqual([0, 1, 2], results)
        self.assertEqual([0, 1, 2], sent)
        self.assertGreaterEqual(duration, .15)

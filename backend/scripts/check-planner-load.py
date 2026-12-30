#!/usr/bin/env python3
"""Run only against fresh loopback JVMs. Never send probes to an existing service."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import select
import signal
import subprocess
import tempfile
import threading
import time

from load_driver import burst, paced, plan
from planner_evidence import finalize, fixed_deadline, write_report
from planner_events import collect_events
from planner_resources import Sampler, jvm_memory, planner_pids
from planner_scenarios import loopback_client, scenarios, fixed_scenarios, near_deadline, query

SEED = 20261227
JVM_FLAGS = ['-Xmx1024m', '-XX:NativeMemoryTracking=summary']
SCRIPTS = Path(__file__).resolve().parent


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def environment(java, exe, graph, version):
    tools = ['check-planner-load.py', 'load_driver.py', 'planner_scenarios.py',
             'planner_evidence.py', 'planner_resources.py', 'planner_events.py']
    cpu = Path('/proc/cpuinfo').read_text()
    memory = Path('/proc/meminfo').read_text()
    jdk = subprocess.check_output([java, '-version'], stderr=subprocess.STDOUT, text=True)
    tool_hashes = {k: sha256(SCRIPTS / k) for k in tools}
    return {'tool_sha256': hashlib.sha256(json.dumps(tool_hashes, sort_keys=True).encode()).hexdigest(),
            'kernel': platform.release(), 'arch': platform.machine(), 'cpus': os.cpu_count(),
            'cpu': re.search(r'model name\s*:\s*(.*)', cpu)[1],
            'ram_kib': int(re.search(r'MemTotal:\s+(\d+)', memory)[1]),
            'limits': {k: Path('/sys/fs/cgroup', k).read_text().strip() for k in ('cpu.max', 'memory.max')},
            'jdk': re.search(r'version "([\w.+-]+)"', jdk)[1], 'jvm_flags': JVM_FLAGS,
            'python': platform.python_version(), 'tools': tool_hashes,
            'planner_sha256': sha256(exe), 'graph_sha256': sha256(graph), 'graph_version': version,
            'seed': SEED, 'batch_interval_s': 1, 'sample_interval_ms': 200,
            'steady_rps': 5, 'soak_rps': 1, 'mode': 'persistent'}


def await_port(app, log):
    until = time.monotonic() + 30
    with log.open() as stream:
        while time.monotonic() < until and app.poll() is None:
            match = re.search(r'Tomcat started on port (\d+)', stream.read())
            if match:
                return int(match[1])
            time.sleep(.025)
    raise TimeoutError('listener')


def directory(port, version, timeout=5):
    client = loopback_client(port, timeout)
    try:
        client.request('GET', '/api/v1/places')
        response = client.getresponse()
        data = json.loads(response.read(1024 * 1024))
        places = data['places']
        expected = {'campus-mm-0.5': 78, 'campus-mm-0.6': 106}[version]
        return (response.status == 200 and data.get('graphVersion') == version
                and len(places) == len({place['id'] for place in places}) == expected)
    finally:
        client.close()


def passive_health(port, version, timeout=5):
    """Observe health only; never turn readiness into an implicit route request."""
    client = loopback_client(port, timeout)
    try:
        client.request('GET', '/api/v1/health')
        response = client.getresponse()
        body = response.read(1024 * 1024 + 1)
        if response.status != 200 or len(body) > 1024 * 1024:
            raise ValueError('health response')
        data = json.loads(body)
        fields = ('applicationLive', 'dataReady', 'plannerReady', 'graphVersion',
                  'mode', 'state', 'handshakeMs')
        if not isinstance(data, dict) or any(key not in data for key in fields):
            raise ValueError('health fields')
        if (any(type(data[key]) is not bool for key in fields[:3])
                or data['graphVersion'] not in (None, version)
                or data['mode'] != 'persistent'
                or not isinstance(data['state'], str)
                or not re.fullmatch('[A-Z][A-Z_]*', data['state'])
                or (data['handshakeMs'] is not None and
                    (type(data['handshakeMs']) is not int or data['handshakeMs'] < 0))):
            raise ValueError('health contract')
        if (data['state'] == 'READY') != data['plannerReady']:
            raise ValueError('health state')
        if data['plannerReady'] and not (data['applicationLive'] and data['dataReady']
                and data['graphVersion'] == version and data['state'] == 'READY'
                and data['handshakeMs'] is not None):
            raise ValueError('health readiness')
        return {key: data[key] for key in fields}
    finally:
        client.close()


def await_passive_ready(app, port, version, timeout=30):
    until = time.monotonic() + timeout
    while app.poll() is None and time.monotonic() < until:
        health = passive_health(port, version, timeout=min(5, max(.001, until - time.monotonic())))
        if health['plannerReady']:
            return health
        time.sleep(min(.025, max(0, until - time.monotonic())))
    raise TimeoutError('passive readiness')


class OwnedWorkers:
    """Retain verified process handles, never reacquire an old numeric PID."""
    def __init__(self, app, exe):
        self.app, self.exe = app, exe
        self.handles = {}
        self.lock = threading.RLock()

    def snapshot(self):
        with self.lock:
            live = {fd: pid for fd, pid in self.handles.items()
                    if not select.select([fd], [], [], 0)[0]}
            return live, len(self.handles)

    def live(self):
        return self.snapshot()[0]

    def observe(self):
        with self.lock:
            if self.app.poll() is not None:
                return
            for pid in planner_pids(self.app.pid, self.exe):
                if pid in self.live().values():
                    continue
                try:
                    fd = os.pidfd_open(pid)
                except ProcessLookupError:
                    continue
                try:
                    # Validate AFTER opening: discovery and PID reuse are racy.
                    if (self.app.poll() is None
                            and pid in planner_pids(self.app.pid, self.exe)
                            and not select.select([fd], [], [], 0)[0]):
                        self.handles[fd] = pid
                        fd = None
                finally:
                    if fd is not None:
                        os.close(fd)

    def signal(self, signum):
        for fd in self.live():
            try:
                signal.pidfd_send_signal(fd, signum)
            except OSError:
                # Keep attempting other verified handles; live() records failure.
                pass

    def wait(self, timeout):
        until = time.monotonic() + timeout
        while self.live() and time.monotonic() < until:
            time.sleep(.01)

    def close(self):
        for fd in self.handles:
            os.close(fd)


def interrupt_owned_worker(app, exe, workers):
    workers.observe()
    live = workers.live()
    fd, = live
    if app.poll() is not None or planner_pids(app.pid, exe) != {live[fd]}:
        raise RuntimeError('unverified worker')
    signal.pidfd_send_signal(fd, signal.SIGKILL)
    if not select.select([fd], [], [], 2)[0]:
        raise TimeoutError('worker exit')
    return fd


def run_instance(report, number, phases, java, jar, exe, graph, scratch, checkpoint):
    version = report['environment']['graph_version']
    checks = report['checks']
    passive = report.get('readiness') == 'passive'
    instance = {'number': number, 'memory': {}}
    report['instances'].append(instance)
    log = Path(scratch, 'server.log')
    events = report.get('execution_events') is True
    if events and not passive:
        raise ValueError('execution events require passive readiness')
    if events:
        checks[f'execution_events_{number}'] = False
    event_flags = ['-Dwut.planner.executionEvidence=true'] if events else []
    command = [java, *JVM_FLAGS, *event_flags, '-Djava.io.tmpdir=' + scratch, '-jar', jar,
               '--server.address=127.0.0.1', '--server.port=0', '--wut.planner.mode=persistent',
               '--wut.planner.exe=' + exe, '--wut.planner.graph=' + str(graph)]
    # Do not inherit proxy settings, JVM option injection or unrelated application credentials.
    env = {k: os.environ[k] for k in ('HOME', 'JAVA_HOME', 'LANG', 'PATH', 'TZ') if k in os.environ}
    started = time.monotonic()
    # Do not deliver SIGTERM between spawning the JVM and registering cleanup.
    interrupted = False

    def defer_termination(signum, frame):
        nonlocal interrupted
        interrupted = True

    previous = signal.signal(signal.SIGTERM, defer_termination)
    app = None
    workers = None
    try:
        with log.open('w') as sink:
            app = subprocess.Popen(command, env=env, stdout=sink, stderr=subprocess.STDOUT, cwd=scratch)
        signal.signal(signal.SIGTERM, previous)
        if interrupted:
            raise KeyboardInterrupt('SIGTERM')
        workers = OwnedWorkers(app, exe)

        class InstanceSampler(Sampler):
            def _sample(self):
                workers.observe()
                super()._sample()
                workers.observe()

        startup = InstanceSampler(app.pid, exe, scratch)
        startup.start()
        try:
            port = await_port(app, log)
            instance['listen_ms'] = (time.monotonic() - started) * 1000
            if phases[0][0] == 'cold':
                if app.poll() is not None:
                    raise RuntimeError('owned JVM exited')
                checks[f'directory_{number}'] = directory(port, version)
                instance['directory_ms'] = (time.monotonic() - started) * 1000
            if passive:
                instance['readiness'] = await_passive_ready(app, port, version)
                instance['planner_ready_ms'] = (time.monotonic() - started) * 1000
                checks[f'passive_ready_{number}'] = True
                workers.observe()
                live, seen = workers.snapshot()
                checks[f'startup_worker_{number}'] = len(live) == seen == 1
        finally:
            instance['startup'] = startup.stop()
            checks[f'startup_periodic_{number}'] = not instance['startup']['periodic_failed']

        def send(case):
            if app.poll() is not None:
                raise RuntimeError('owned JVM exited')
            return query(port, version, case)

        for index, (phase, count, rate) in enumerate(phases):
            if phase == 'burst':
                time.sleep(1)
            if 'fixed_arrival' in report:
                cases = fixed_scenarios(version, SEED + index, count, phase, report['fixed_arrival'])
            else:
                cases = ([near_deadline(version)] if phase == 'near'
                         else scenarios(version, SEED + index, count))
            if phase == 'fault_recovery' and not passive:
                interrupt_owned_worker(app, exe, workers)
                failure = send(cases[0])
                instance['after_idle_crash'] = failure
                checks['crash_detected'] = failure['category'] in ('planner_error', 'unavailable')
            sampler = InstanceSampler(app.pid, exe, scratch)
            sampler.start()
            try:
                if phase == 'fault_recovery' and passive:
                    old_fd = interrupt_owned_worker(app, exe, workers)
                    checks['crash_old_exited'] = bool(select.select([old_fd], [], [], 0)[0])
                    failure = send(cases[0])  # One observation, never a retry loop.
                    instance['after_idle_crash'] = failure
                    checks['crash_detected'] = (failure['category'], failure['http_status']) in (
                        ('ok', 200), ('unavailable', 503), ('planner_error', 502))
                    instance['recovery_readiness'] = await_passive_ready(app, port, version)
                    workers.observe()
                    live, seen = workers.snapshot()
                    checks['crash_new_ready'] = (len(live) == 1 and old_fd not in live and seen == 2)
                results, elapsed = paced(send, cases, rate) if rate else burst(send, cases)
                if phase == 'fault_recovery' and passive:
                    checks['crash_query_success'] = all(result['category'] == 'ok' for result in results)
            finally:
                resources = sampler.stop()
                checks[f'periodic_{number}_{index}'] = not resources['periodic_failed']
            row = {'phase': phase, 'instance': number, 'concurrency': 1 if rate else count,
                   'rate': rate, 'duration_s': elapsed, 'results': results, 'resources': resources}
            if phase == 'cold':
                row['listen_ms'] = instance['listen_ms']
            report['rounds'].append(row)
            if rate:
                checks[f'schedule_{number}_{index}'] = all(
                    result['schedule_delay_ms'] <= 1000 / rate for result in results)
            checkpoint()
            workers.observe()
            live, seen = workers.snapshot()
            expected_seen = 2 if phase == 'fault_recovery' else 1
            checks[f'worker_{number}_{index}'] = (len(live) == 1 and seen == expected_seen
                                                   and resources['peak_planners'] == 1)
            if phase in ('burst', 'steady', 'soak', 'recovery'):
                checks[f'sampling_{number}_{index}'] = resources['complete']
            if phase in ('first', 'steady', 'soak', 'fault_recovery'):
                instance['memory'][phase] = jvm_memory(app.pid)
                checks[f'memory_{number}_{phase}'] = instance['memory'][phase]['complete']
            checkpoint()
            if phase != 'burst' or index == 1:
                print(f'instance={number} phase={phase} count={count}', flush=True)
    finally:
        signal.signal(signal.SIGTERM, defer_termination)
        try:
            if app is not None:
                try:
                    try:
                        if workers is not None:
                            workers.observe()
                    except Exception:
                        checks[f'ownership_{number}'] = False
                    alive_at_shutdown = app.poll() is None
                    until = time.monotonic() + 15
                    app.terminate()
                    while app.poll() is None and time.monotonic() < until:
                        if workers is not None:
                            try:
                                workers.observe()
                            except Exception:
                                checks[f'ownership_{number}'] = False
                        try:
                            app.wait(timeout=.025)
                        except subprocess.TimeoutExpired:
                            pass
                    timed_out = app.poll() is None
                    if timed_out:
                        app.kill()
                        app.wait(timeout=2)
                    instance['shutdown_returncode'] = app.returncode
                    checks[f'graceful_{number}'] = (alive_at_shutdown and not timed_out
                        and app.returncode in (0, -signal.SIGTERM, 128 + signal.SIGTERM))
                    if events:
                        try:
                            instance['execution_events'] = collect_events(scratch)
                            checks[f'execution_events_{number}'] = checks[f'graceful_{number}']
                        except ValueError:
                            # No raw file text, filename or arbitrary exception message is published.
                            checks[f'execution_events_{number}'] = False
                finally:
                    if workers is not None:
                        try:
                            # A retained pidfd remains valid after JVM exit/reparenting.
                            # Surviving workers fail the run even if cleanup succeeds.
                            exited = not workers.live()
                            checks[f'exit_{number}'] = exited
                            if not exited:
                                workers.signal(signal.SIGTERM)
                                workers.wait(2)
                                workers.signal(signal.SIGKILL)
                                workers.wait(2)
                            checks[f'cleanup_{number}'] = not workers.live()
                        finally:
                            workers.close()
        finally:
            signal.signal(signal.SIGTERM, previous)
            if interrupted:
                raise KeyboardInterrupt('SIGTERM')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--profile', choices=['quick', 'full'], default='quick')
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--passive-readiness', action='store_true',
                        help='Observe 06 health/handshake without route probes; never enable for 05')
    parser.add_argument('--execution-events', action='store_true',
                        help='Collect bounded 07C close events; requires --passive-readiness')
    parser.add_argument('--revision', help='Full Java source commit of the supplied JAR')
    parser.add_argument('--fixed-arrival', help='Beijing ISO-8601 whole-minute arrival, 2–72h ahead')
    args = parser.parse_args()
    if args.execution_events and not args.passive_readiness:
        parser.error('--execution-events requires --passive-readiness')
    started = datetime.now().astimezone().isoformat()
    if args.fixed_arrival is not None:
        args.fixed_arrival = fixed_deadline(args.fixed_arrival, started)
        if args.fixed_arrival is None:
            parser.error('--fixed-arrival requires an explicit Beijing whole minute 2–72h ahead')
    partial = args.output.with_suffix('.partial.json')
    if args.output.suffix != '.json' or args.output.exists() or args.output.with_suffix('.html').exists():
        parser.error('choose a new .json output; historical evidence must not be overwritten')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        evidence = partial.open('x', encoding='utf-8')
    except FileExistsError:
        parser.error('output is active or has interrupted evidence; choose a new output')
    if args.output.exists() or args.output.with_suffix('.html').exists():
        evidence.close()
        partial.unlink()
        parser.error('historical evidence must not be overwritten')
    evidence.close()
    report = {'profile': args.profile, 'started': started,
              'environment': {}, 'checks': {}, 'instances': [], 'rounds': [],
              'unavailable': ['legacy readiness runs a query; listener is not planner readiness',
                              'no direct admission, queue, handshake or verification timestamps',
                              'periodic process observations can miss short-lived processes']}
    if args.passive_readiness:
        report['readiness'] = 'passive'
        report['unavailable'] = [
            'no direct admission, queue or verification timestamps',
            'periodic process observations can miss short-lived processes',
            'passive startup/first-query protocol is not comparable to legacy listener-only startup']
    if args.execution_events:
        report['execution_events'] = True
        report['unavailable'] = [
            'no direct verification-only or algorithm-internal timestamps',
            'periodic process observations can miss short-lived processes',
            'execution evidence does not replace controlled saturation or resource budget validation']
    if args.fixed_arrival is not None:
        report['fixed_arrival'] = args.fixed_arrival

    def checkpoint():
        # Replace atomically: a failed write must not destroy the previous round.
        name = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=partial.parent,
                                             prefix=partial.name + '.', delete=False) as stream:
                name = Path(stream.name)
                json.dump(report, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, partial)
        finally:
            if name is not None:
                name.unlink(missing_ok=True)

    def terminate(signum, frame):
        raise KeyboardInterrupt('SIGTERM')

    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        return execute(args, report, checkpoint, partial)
    except (Exception, KeyboardInterrupt):
        print('report publication failed; sanitized evidence retained in sidecar', flush=True)
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous)


def execute(args, report, checkpoint, partial):
    baseline = None
    try:
        checkpoint()
        if args.baseline is not None:
            candidate = json.loads(args.baseline.read_text())
            if not isinstance(candidate, dict) or not candidate:
                raise ValueError('baseline must be a nonempty report object')
            baseline = candidate
        jar = args.jar.resolve(strict=True)
        java = Path(os.environ['JAVA_HOME'], 'bin/java').resolve(strict=True)
        exe = Path(os.environ['WUT_PLANNER_EXE']).resolve(strict=True)
        graph = Path(os.environ['WUT_PLANNER_GRAPH']).resolve(strict=True)
        revision = args.revision or subprocess.check_output(['git', 'rev-parse', 'HEAD'],
                                                           cwd=SCRIPTS, text=True).strip()
        if not re.fullmatch('[0-9a-f]{40}', revision):
            raise ValueError('revision')
        with graph.open('rb') as stream:
            version = re.search(rb'"version"\s*:\s*"(campus-mm-0\.[56])"', stream.read(4096))[1].decode()
        report.update(revision=revision, jar_sha256=sha256(jar), environment=environment(java, exe, graph, version))
        for n, phases in enumerate(plan(args.profile), 1):
            with tempfile.TemporaryDirectory(prefix='planner-load-') as tmp:
                run_instance(report, n, phases, java, jar, str(exe), graph, tmp, checkpoint)
        report['checks']['unchanged'] = (environment(java, exe, graph, version) == report['environment']
                                         and report['jar_sha256'] == sha256(jar))
    except (Exception, KeyboardInterrupt) as error:
        report['checks']['completed'] = False
        report['interrupted_by'] = type(error).__name__
        frame = error.__traceback__
        while frame.tb_next and Path(frame.tb_next.tb_frame.f_code.co_filename).parent == SCRIPTS:
            frame = frame.tb_next
        report['interrupted_at'] = f'{frame.tb_frame.f_code.co_name}:{frame.tb_lineno}'
    checkpoint()
    finalize(report, baseline)
    # Reserve both final names exclusively; write_report only replaces our own files.
    reserved = []
    try:
        for path in (args.output, args.output.with_suffix('.html')):
            blocked = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
            try:
                with path.open('x', encoding='utf-8'):
                    pass
                reserved.append(path)
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, blocked)
        write_report(report, args.output)
    except BaseException:
        for path in reserved:
            path.unlink(missing_ok=True)
        raise
    partial.unlink()
    print('passed:', report['passed'], 'rounds:', len(report['rounds']))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

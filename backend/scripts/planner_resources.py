"""Linux /proc observations of a managed JVM and its attached planners.

No requests are sent and no processes are signalled. Missing observations are
None, never zero. CPU is cumulative utime+stime (not child/reaped CPU). A process
is identified by PID and kernel start ticks to avoid joining reused PIDs.

Scope: JVM descendants including separate sessions, not reparented orphans. Periodic
observations can miss workers born and reaped between samples; complete is
observational completeness, NOT proof of a hard process/capacity bound. CPU
for changed/exited planner sets is unknown. RSS sums belong to one sequential
(non-atomic) observation; HWM is each process's lifetime peak, not a simultaneous
or per-window peak. Host memory/disk headroom is not cgroup budget headroom.
"""

import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import threading
import time


_TICKS = os.sysconf('SC_CLK_TCK')


def _stat(pid):
    try:
        text = Path(f'/proc/{pid}/stat').read_text()
        fields = text[text.rfind(')') + 2:].split()
        if fields[0] == 'Z':
            return None
        return {'pid': pid, 'ppid': int(fields[1]), 'session': int(fields[3]),
                'start_ticks': int(fields[19]),
                'cpu_s': (int(fields[11]) + int(fields[12])) / _TICKS}
    except (OSError, ValueError, IndexError):
        return None


def planner_pids(java_pid: int, planner_exe: str):
    """Return executable-matched JVM descendants, across session boundaries.

    Real planners may be launched through setsid --wait. Traverse wrappers but
    include only matching executables, never wrappers or unrelated processes.
    This is not an orphan detector after reparenting. Executables are matched
    by /proc/PID/exe, not argv or truncated comm names.
    """
    return set(_discover(java_pid, planner_exe)[0])


def _discover(java_pid, planner_exe):
    java = _stat(java_pid)
    if java is None:
        return {}, False, None
    processes = {}
    for entry in Path('/proc').iterdir():
        if entry.name.isdecimal():
            proc = _stat(int(entry.name))
            if proc is not None:
                processes[proc['pid']] = proc
    descendants = {java_pid}
    while True:
        children = {pid for pid, proc in processes.items()
                    if proc['ppid'] in descendants}
        updated = descendants | children
        if updated == descendants:
            break
        descendants = updated
    matched = {}
    complete = True
    for pid in descendants - {java_pid}:
        try:
            matches = os.path.samefile(f'/proc/{pid}/exe', planner_exe)
            after = _stat(pid)
            if after is None or after['start_ticks'] != processes[pid]['start_ticks']:
                complete = False
            elif matches:
                matched[pid] = after['start_ticks']
        except OSError:
            complete = False
    after = _stat(java_pid)
    complete = complete and after is not None and after['start_ticks'] == java['start_ticks']
    return matched, bool(complete), java


def _process(pid, expected_start):
    proc = _stat(pid)
    if proc is None or proc['start_ticks'] != expected_start:
        return None
    try:
        status = Path(f'/proc/{pid}/status').read_text().splitlines()
        values = {line.split(':', 1)[0]: line.split(':', 1)[1].strip()
                  for line in status if ':' in line}
        proc['rss_kib'] = int(values['VmRSS'].split()[0])
        proc['hwm_kib'] = int(values['VmHWM'].split()[0])
        proc['threads'] = int(values['Threads'])
    except (OSError, ValueError, KeyError, IndexError):
        proc.update(rss_kib=None, hwm_kib=None, threads=None)
    try:
        proc['fds'] = len(list(Path(f'/proc/{pid}/fd').iterdir()))
    except OSError:
        proc['fds'] = None
    after = _stat(pid)
    if after is None or after['start_ticks'] != expected_start:
        return None
    return proc


def _environment(scratch):
    temp = {'bytes': None, 'files': None}
    headroom = {'mem_available_kib': None, 'scratch_free_bytes': None}
    try:
        total, count = 0, 0
        def failed(error):
            raise error
        for directory, _, files in os.walk(scratch, onerror=failed, followlinks=False):
            for name in files:
                path = Path(directory) / name
                if not path.is_symlink():
                    total += path.stat().st_size
                    count += 1
        if Path(scratch).is_dir():
            temp = {'bytes': total, 'files': count}
    except OSError:
        pass
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith('MemAvailable:'):
                headroom['mem_available_kib'] = int(line.split()[1])
        disk = os.statvfs(scratch)
        headroom['scratch_free_bytes'] = disk.f_bavail * disk.f_frsize
    except (OSError, ValueError, IndexError):
        pass
    return temp, headroom


def jvm_memory(java_pid: int):
    """Collect between load phases, not on the 200 ms sampling thread.

    Uses jcmd beside the target java executable (PATH fallback). Only numeric
    allowlisted fields and fixed error codes survive; raw command output is
    never written or returned. NMT must be enabled by the caller. Non-heap is
    NMT total minus Java Heap, INCLUDING thread stacks; do not add stacks again.
    Attach can perturb the JVM, so these are diagnostic, non-atomic snapshots.
    """
    result = dict.fromkeys((
        'heap_used_kib', 'heap_committed_kib', 'heap_reserved_kib',
        'non_heap_committed_kib', 'thread_stack_reserved_kib',
        'thread_stack_committed_kib'))
    result.update(complete=False, errors=[])
    try:
        sibling = Path(f'/proc/{java_pid}/exe').resolve(strict=True).parent / 'jcmd'
        executable = str(sibling) if sibling.is_file() else shutil.which('jcmd')
    except OSError:
        executable = None
    if executable is None:
        result['errors'].append('jcmd_unavailable')
        return result

    def command(*arguments):
        try:
            completed = subprocess.run(
                [executable, str(java_pid), *arguments], capture_output=True,
                text=True, timeout=5, check=False)
            if completed.returncode == 0:
                return completed.stdout
        except (OSError, subprocess.TimeoutExpired, UnicodeError):
            pass
        return ''

    nmt = command('VM.native_memory', 'summary', 'scale=KB')
    heap = command('GC.heap_info')
    java_heap = re.search(r'Java Heap\s+\(reserved=(\d+)KB, committed=(\d+)KB\)', nmt)
    total = re.search(r'Total: reserved=\d+KB, committed=(\d+)KB', nmt)
    stack = re.search(r'\(stack: reserved=(\d+)KB, committed=(\d+)KB', nmt)
    if java_heap:
        result['heap_reserved_kib'] = int(java_heap[1])
    if java_heap and total:
        result['non_heap_committed_kib'] = int(total[1]) - int(java_heap[2])
    if stack:
        result['thread_stack_reserved_kib'] = int(stack[1])
        result['thread_stack_committed_kib'] = int(stack[2])
    if not (java_heap and total and stack):
        result['errors'].append('nmt_unavailable_or_unrecognized')
    generations = re.findall(r'\btotal\s+(\d+)([KMG]),\s+used\s+(\d+)([KMG])', heap)
    if generations:
        scale = {'K': 1, 'M': 1024, 'G': 1024 * 1024}
        result['heap_committed_kib'] = sum(int(n) * scale[unit] for n, unit, _, _ in generations)
        result['heap_used_kib'] = sum(int(n) * scale[unit] for _, _, n, unit in generations)
    else:
        result['errors'].append('heap_unavailable_or_unrecognized')
    result['complete'] = not result['errors']
    return result


class Sampler:
    """Single-use sampler. start() takes the first observation synchronously.

    stop() takes the last observation and returns JSON-serializable evidence.
    Caller confirms planning readiness before start(); existence is not a
    readiness probe. start() returns self; stop() returns the same cached dict
    on repeated calls. A second start or stop-before-start raises RuntimeError.
    Calls must be serialized by the caller.

    Samples use absolute monotonic time_s, java/planners process dictionaries
    (cpu_s, rss_kib, hwm_kib, threads, fds, PID/start_ticks identity), paired
    rss_total_kib, scratch temp logical bytes/files (symlinks excluded), and
    host headroom. The latter-half RSS median uses available paired samples;
    complete is false if any observation is missing or identity sets change.
    Planner CPU is None unless the same nonempty identity set spans the round.
    A ready short round needs at least two valid, comparable observations.
    JVM diagnostic memory is intentionally collected separately by jvm_memory().
    """

    def __init__(self, java_pid: int, planner_exe: str, scratch: str):
        self.java_pid = java_pid
        self.planner_exe = planner_exe
        self.scratch = scratch
        self.planner_pids_seen = set()
        self._samples = []
        self._done = threading.Event()
        self._thread = None
        self._periodic_failed = False
        self._state = 'new'
        self._result = None

    def _sample(self):
        planners, discovered, root = _discover(self.java_pid, self.planner_exe)
        self.planner_pids_seen.update(planners)
        java = _process(self.java_pid, root['start_ticks']) if root else None
        observed = [_process(pid, planners[pid]) for pid in sorted(planners)]
        valid = discovered and java is not None and bool(observed) and all(observed)
        rss = [proc['rss_kib'] for proc in [java, *observed] if proc]
        temp, headroom = _environment(self.scratch)
        self._samples.append({
            'time_s': time.monotonic(), 'java': java, 'planners': observed,
            'rss_total_kib': sum(rss) if valid and all(x is not None for x in rss) else None,
            'temp': temp, 'headroom': headroom,
            'planner_discovery_complete': discovered,
        })

    def _run(self):
        deadline = time.monotonic() + 0.2
        while not self._done.wait(max(0, deadline - time.monotonic())):
            try:
                self._sample()
            except Exception:
                # A failed background observation must invalidate the window, not silently
                # leave two good endpoints. Never copy OS exception text into evidence.
                self._periodic_failed = True
                return
            deadline = max(deadline + 0.2, time.monotonic())

    def start(self):
        if self._state != 'new':
            raise RuntimeError('Sampler can only be started once')
        self._sample()
        self._state = 'running'
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        if self._state == 'new':
            raise RuntimeError('Sampler has not been started')
        if self._state == 'stopped':
            return self._result
        self._done.set()
        self._thread.join()
        self._sample()
        first, last = self._samples[0], self._samples[-1]
        def identity(proc):
            return (proc['pid'], proc['start_ticks']) if proc else None
        java_ok = first['java'] is not None and all(
            identity(first['java']) == identity(sample['java']) for sample in self._samples)
        initial = [identity(proc) for proc in first['planners']]
        discovery_ok = all(sample['planner_discovery_complete'] for sample in self._samples)
        planner_ok = bool(initial) and None not in initial and java_ok and discovery_ok and all(
            initial == [identity(proc) for proc in sample['planners']]
            for sample in self._samples)
        midpoint = (first['time_s'] + last['time_s']) / 2
        memory = [sample['rss_total_kib'] for sample in self._samples
                  if sample['time_s'] >= midpoint and sample['rss_total_kib'] is not None]
        resources_ok = all(
            sample['rss_total_kib'] is not None
            and all(value is not None for value in sample['temp'].values())
            and all(value is not None for value in sample['headroom'].values())
            and all(proc is not None and all(proc.get(key) is not None
                    for key in ('rss_kib', 'hwm_kib', 'threads', 'fds'))
                    for proc in [sample['java'], *sample['planners']])
            for sample in self._samples)
        self._result = {
            'java_cpu_s': last['java']['cpu_s'] - first['java']['cpu_s'] if java_ok else None,
            'planner_cpu_s': sum(p['cpu_s'] for p in last['planners'])
                             - sum(p['cpu_s'] for p in first['planners']) if planner_ok else None,
            'peak_planners': max(len(sample['planners']) for sample in self._samples)
                             if discovery_ok else None,
            'rss_median_second_half_kib': statistics.median(memory) if memory else None,
            'complete': bool(java_ok and planner_ok and memory and resources_ok and not self._periodic_failed),
            'periodic_failed': self._periodic_failed,
            'samples': self._samples,
            'interval_s': 0.2,
        }
        self._state = 'stopped'
        return self._result

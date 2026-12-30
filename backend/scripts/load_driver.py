"""Scheduling for the loopback-only planner probe. No implicit warm-up."""
from concurrent.futures import ThreadPoolExecutor
import threading
import time


def plan(profile):
    """One list per fresh JVM; each phase specifies count and optional fixed rate."""
    full = profile == 'full'
    shared = [('first', 10, None)]
    for size in (1, 5, 10, 20, 50, 100):
        shared.extend([('burst', size, None)] * (20 if full else 3))
        if size > 10:
            shared.append(('recovery', 1, None))
    shared.append(('steady', 1500 if full else 150, 5))
    if full:
        shared.append(('soak', 1800, 1))
    shared.extend([('near', 1, None), ('fault_recovery', 1, None)])
    return [[('cold', 1, None)] for _ in range(5 if full else 1)] + [shared]


def burst(send, cases):
    def release():
        nonlocal start
        start = time.monotonic()

    def run(case):
        gate.wait()
        result = send(case)
        return result, time.monotonic()

    start = None
    gate = threading.Barrier(len(cases), action=release, timeout=10)
    pool = ThreadPoolExecutor(max_workers=len(cases))
    completed = False
    try:
        replies = list(pool.map(run, cases))
        completed = True
    finally:
        if not completed:
            gate.abort()
        pool.shutdown(wait=completed, cancel_futures=True)
    return [result for result, _ in replies], max(end for _, end in replies) - start


def paced(send, cases, rate):
    # Check again at the worker: a submitted task may still start too late.
    def run(case, scheduled):
        delay_ms = max(0, time.monotonic() - scheduled) * 1000
        if delay_ms > 1000 / rate:
            return missed(delay_ms)
        result = send(case)
        if isinstance(result, dict):
            result = dict(result, schedule_delay_ms=delay_ms)
        return result

    def missed(delay_ms):
        # No request was sent: null measurements must not become zero samples.
        return dict(category='schedule_missed', http_status=None, ms=None, bytes=None,
                    scene='unsent', candidates=None, schedule_delay_ms=delay_ms)

    # Bound submitted-but-unfinished work, not merely the number of workers.
    slots = threading.BoundedSemaphore(10)
    pool = ThreadPoolExecutor(max_workers=10)
    completed = False
    try:
        start = time.monotonic()
        replies = []
        for i, case in enumerate(cases):
            time.sleep(max(0, start + i / rate - time.monotonic()))
            delay_ms = max(0, time.monotonic() - (start + i / rate)) * 1000
            if delay_ms > 1000 / rate or not slots.acquire(blocking=False):
                replies.append(missed(delay_ms))
                continue
            try:
                future = pool.submit(run, case, start + i / rate)
            except BaseException:
                slots.release()
                raise
            future.add_done_callback(lambda _: slots.release())
            replies.append(future)
        time.sleep(max(0, start + len(cases) / rate - time.monotonic()))
        results = [f if isinstance(f, dict) else f.result() for f in replies]
        completed = True
        return results, time.monotonic() - start
    finally:
        pool.shutdown(wait=completed, cancel_futures=True)

"""Small deterministic paced simulations: no HTTP, JVMs or real threads."""
from concurrent.futures import Future
import json
import unittest
from unittest.mock import patch

import load_driver
from planner_evidence import finalize


class Clock:
    def __init__(self):
        self.now = 0.0
        self.events = []
        self.oversleep = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        target = self.now + seconds + self.oversleep
        self.oversleep = 0.0
        self.advance(target)

    def advance(self, target):
        while self.events and min(t for t, _ in self.events) <= target:
            event = min(self.events, key=lambda item: item[0])
            self.events.remove(event)
            self.now = max(self.now, event[0])
            event[1]()
        self.now = max(self.now, target)


class SimulatedPool:
    """Executor boundary: starts work now, completes after a simulated delay."""
    def __init__(self, clock, latency=0, start_delay=0):
        self.clock = clock
        self.latency = latency
        self.start_delay = start_delay

    def submit(self, fn, *args):
        future = Future()

        def start():
            result = fn(*args)
            self.clock.events.append((self.clock.now + self.latency,
                                      lambda: future.set_result(result)))

        if self.start_delay:
            self.clock.events.append((self.clock.now + self.start_delay, start))
        else:
            start()
        # Legacy paced() waits on result() before shutdown(). Simulate that wait.
        original_result = future.result

        def result(timeout=None):
            while not future.done():
                self.clock.advance(min(t for t, _ in self.clock.events))
            return original_result(timeout)

        future.result = result
        return future

    def shutdown(self, wait=True, cancel_futures=False):
        if wait:
            while self.clock.events:
                self.clock.advance(min(t for t, _ in self.clock.events))


class PacedLimitsTest(unittest.TestCase):
    def simulate(self, send, cases, rate, *, clock=None, latency=0, start_delay=0):
        clock = clock or Clock()
        pool = SimulatedPool(clock, latency, start_delay)
        with patch.object(load_driver, 'time', clock), patch.object(
                load_driver, 'ThreadPoolExecutor', return_value=pool):
            return load_driver.paced(send, cases, rate)

    def test_saturation_keeps_received_results_and_marks_unsent_without_backfill(self):
        sent = []

        def send(case):
            sent.append(case['scene'])
            return {'category': 'ok', 'ms': 200, 'bytes': 8,
                    'scene': case['scene'], 'candidates': 1}

        cases = [{'scene': str(i), 'request': 'PRIVATE_REQUEST',
                  'journeys': 'PRIVATE_JOURNEY'} for i in range(12)]
        results, duration = self.simulate(send, cases, 200, latency=.2)
        self.assertEqual([str(i) for i in range(10)], sent)
        self.assertEqual(12, len(results))
        self.assertTrue(all(r['category'] == 'ok' and r['ms'] == 200
                            and r['bytes'] == 8 for r in results[:10]))
        for result in results[10:]:
            self.assertEqual('schedule_missed', result['category'])
            self.assertIsNone(result['ms'])
            self.assertIsNone(result['bytes'])
            self.assertIsNone(result['candidates'])
            self.assertIsInstance(result['schedule_delay_ms'], (int, float))
        self.assertGreaterEqual(duration, .2)
        self.assertNotIn('PRIVATE', json.dumps(results, allow_nan=False))

    def test_scheduler_over_one_interval_late_skips_instead_of_catching_up(self):
        clock = Clock()
        clock.oversleep = .025
        sent = []
        results, _ = self.simulate(lambda case: sent.append(case) or {
            'category': 'ok', 'ms': 1}, range(4), 100, clock=clock)
        self.assertEqual([2, 3], sent)
        self.assertEqual(['schedule_missed', 'schedule_missed', 'ok', 'ok'],
                         [r['category'] for r in results])
        self.assertAlmostEqual(25, results[0]['schedule_delay_ms'])
        self.assertAlmostEqual(15, results[1]['schedule_delay_ms'])

    def test_worker_start_over_one_interval_late_never_calls_send(self):
        sent = []
        results, _ = self.simulate(lambda case: sent.append(case) or {
            'category': 'ok', 'ms': 1}, range(2), 100, start_delay=.025)
        self.assertEqual([], sent)
        self.assertEqual(['schedule_missed', 'schedule_missed'],
                         [r['category'] for r in results])
        self.assertTrue(all(r['schedule_delay_ms'] > 10 for r in results))

    def test_later_available_slots_resume_without_replaying_missed_cases(self):
        sent = []
        results, _ = self.simulate(lambda case: sent.append(case) or {
            'category': 'ok', 'ms': 59}, range(15), 200, latency=.059)
        self.assertEqual(list(range(10)) + [12, 13, 14], sent)
        self.assertEqual(['schedule_missed', 'schedule_missed'],
                         [r['category'] for r in results[10:12]])

    def test_normal_window_keeps_results_delay_and_no_extra_request(self):
        sent = []
        originals = [{'category': 'ok', 'ms': 1, 'bytes': 8} for _ in range(3)]
        results, duration = self.simulate(lambda case: sent.append(case) or originals[case],
                                         range(3), 20)
        self.assertEqual([0, 1, 2], sent)
        self.assertAlmostEqual(.15, duration)
        self.assertEqual([0, 0, 0], [r['schedule_delay_ms'] for r in results])
        self.assertTrue(all('schedule_delay_ms' not in r for r in originals))
        primitive, _ = self.simulate(lambda case: case, range(3), 20)
        self.assertEqual([0, 1, 2], primitive)

    def test_worker_delay_is_measured_and_exact_interval_is_still_allowed(self):
        for delay in (.004, .01):
            with self.subTest(delay=delay):
                results, _ = self.simulate(lambda case: {'category': 'ok', 'ms': 1},
                                           range(1), 100, start_delay=delay)
                self.assertEqual('ok', results[0]['category'])
                self.assertAlmostEqual(delay * 1000, results[0]['schedule_delay_ms'])

    def test_missed_slots_fail_existing_report_without_zero_measurements(self):
        results, duration = self.simulate(lambda case: {
            'category': 'ok', 'ms': 3000, 'bytes': 8, 'candidates': 1, 'scene': 'sample'},
            range(12), 5, latency=3)
        # Match check-planner-load.py's result access; capacity misses may have
        # no lateness, but must independently fail the existing category gate.
        schedule_check = all(r['schedule_delay_ms'] <= 200 for r in results)
        report = {'profile': 'quick', 'checks': {'schedule_1_0': schedule_check},
                  'rounds': [{'phase': 'steady', 'concurrency': 1, 'rate': 5,
                              'duration_s': duration, 'results': results}]}
        finalize(report)
        self.assertFalse(report['passed'])
        self.assertIn('Round 0 (steady/1): result 10 failed (schedule_missed).',
                      report['absolute']['reasons'])
        group = report['summary']['phases']['steady']['1']
        missing = group['categories']['schedule_missed']
        self.assertEqual(2, missing['count'])
        self.assertEqual(0, missing['latency_sample_count'])
        self.assertIsNone(missing['p50_ms'])
        self.assertEqual(10, group['response_bytes']['count'])
        self.assertEqual(80, group['response_bytes']['total'])
        json.dumps(report, allow_nan=False)


if __name__ == '__main__':
    unittest.main()

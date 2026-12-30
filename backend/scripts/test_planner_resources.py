"""Public-interface tests using only disposable, managed local processes.

Run: python3 -m unittest discover -s scripts -p test_planner_resources.py -v
"""

import contextlib
import json
import os
from pathlib import Path
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

from planner_resources import Sampler, jvm_memory, planner_pids


PARENT = r"""
import subprocess, sys, time
code = '''import os, sys, time
data = bytearray(8 * 1024 * 1024)
print(os.getpid(), flush=True)
for command in sys.stdin:
    if command.strip() == "burn":
        end = time.process_time() + 0.12
        while time.process_time() < end:
            pass
        print("burned", flush=True)
    elif command.strip() == "hide":
        import ctypes
        if ctypes.CDLL(None).prctl(4, 0, 0, 0, 0) != 0:
            raise RuntimeError("cannot disable dumpability")
        print("hidden", flush=True)
    elif command.strip() == "grow":
        data.extend(bytearray(64 * 1024 * 1024))
        print("grown", flush=True)
'''
def spawn(detached=False):
    arguments = [sys.argv[1], '-c', code]
    if detached:
        arguments = ['/usr/bin/setsid', '--wait', '--', *arguments]
    process = subprocess.Popen(arguments,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        start_new_session=detached)
    process.planner_pid = int(process.stdout.readline())
    return process
child = spawn()
extra = None
print(child.pid, flush=True)
try:
    for command in sys.stdin:
        command = command.strip()
        if command in ('extra', 'detach'):
            extra = spawn(command == 'detach')
            if command == 'detach':
                print(extra.pid, extra.planner_pid, flush=True)
            else:
                print(extra.pid, flush=True)
        elif command == 'release':
            extra.stdin.close()
            extra.wait(timeout=5)
            extra.stdout.close()
            extra = None
            print('released', flush=True)
        elif command == 'burn':
            child.stdin.write('burn\n')
            child.stdin.flush()
            child.stdout.readline()
            end = time.process_time() + 0.06
            while time.process_time() < end:
                pass
            print('burned', flush=True)
        elif command == 'hide_extra':
            extra.stdin.write('hide\n')
            extra.stdin.flush()
            print(extra.stdout.readline().strip(), flush=True)
        elif command == 'grow':
            child.stdin.write('grow\n')
            child.stdin.flush()
            print(child.stdout.readline().strip(), flush=True)
        elif command == 'exit_planner':
            child.stdin.close()
            child.wait(timeout=5)
            print('exited', flush=True)
finally:
    for process in (child, extra):
        if process is not None:
            if not process.stdin.closed:
                process.stdin.close()
            process.wait(timeout=5)
            process.stdout.close()
"""


class ResourceTests(unittest.TestCase):
    @contextlib.contextmanager
    def managed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / 'planner'
            shutil.copy2(sys.executable, executable)
            scratch = root / 'scratch'
            scratch.mkdir()
            parent = subprocess.Popen(
                [sys.executable, '-u', '-c', PARENT, str(executable)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                planner = int(parent.stdout.readline())
                yield parent, planner, executable, scratch
            finally:
                if not parent.stdin.closed:
                    parent.stdin.close()
                parent.wait(timeout=5)
                parent.stdout.close()

    def test_ready_short_round_has_synchronous_comparable_endpoints(self):
        with self.managed() as (parent, planner, executable, scratch):
            sampler = Sampler(parent.pid, str(executable), str(scratch))
            sampler.start()
            result = sampler.stop()
            self.assertTrue(result['complete'])
            self.assertEqual(2, len(result['samples']))
            self.assertEqual(1, result['peak_planners'])
            self.assertGreaterEqual(result['java_cpu_s'], 0)
            self.assertGreaterEqual(result['planner_cpu_s'], 0)
            self.assertGreater(result['rss_median_second_half_kib'], 16384)
            self.assertEqual({planner}, sampler.planner_pids_seen)
            json.dumps(result, allow_nan=False)

    def test_failed_periodic_observation_is_not_two_valid_endpoints(self):
        import threading
        from unittest.mock import patch

        with self.managed() as (parent, planner, executable, scratch):
            attempted = threading.Event()
            walk = os.walk

            def unavailable_during_load(*args, **kwargs):
                if threading.current_thread() is not threading.main_thread():
                    attempted.set()
                    raise RuntimeError('simulated sampling interruption')
                return walk(*args, **kwargs)

            with patch('os.walk', unavailable_during_load):
                sampler = Sampler(parent.pid, str(executable), str(scratch)).start()
                try:
                    self.assertTrue(attempted.wait(3))
                finally:
                    result = sampler.stop()
            self.assertFalse(result['complete'])

    def test_periodic_samples_cover_process_and_host_resources(self):
        with self.managed() as (parent, planner, executable, scratch):
            (scratch / 'temporary-output').write_bytes(b'x' * 4096)
            sampler = Sampler(parent.pid, str(executable), str(scratch)).start()
            try:
                time.sleep(0.65)
            finally:
                result = sampler.stop()
            self.assertTrue(result['complete'])
            self.assertGreaterEqual(len(result['samples']), 5)
            for sample in result['samples']:
                self.assertGreater(sample['java']['threads'], 0)
                self.assertGreater(sample['java']['fds'], 0)
                self.assertGreater(sample['planners'][0]['hwm_kib'], 0)
                self.assertEqual(4096, sample['temp']['bytes'])
                self.assertEqual(1, sample['temp']['files'])
                self.assertGreater(sample['headroom']['mem_available_kib'], 0)
                self.assertGreater(sample['headroom']['scratch_free_bytes'], 0)
                self.assertIsInstance(sample['planners'][0]['cpu_s'], float)
            self.assertEqual(0.2, result['interval_s'])
            json.dumps(result, allow_nan=False)

    def test_planner_observed_only_in_middle_cannot_produce_complete_cpu(self):
        with self.managed() as (parent, planner, executable, scratch):
            sampler = Sampler(parent.pid, str(executable), str(scratch)).start()
            try:
                parent.stdin.write('extra\n')
                parent.stdin.flush()
                extra = int(parent.stdout.readline())
                time.sleep(0.3)
                parent.stdin.write('release\n')
                parent.stdin.flush()
                self.assertEqual('released', parent.stdout.readline().strip())
            finally:
                result = sampler.stop()
            self.assertEqual(2, result['peak_planners'])
            self.assertEqual({planner, extra}, sampler.planner_pids_seen)
            self.assertFalse(result['complete'])
            self.assertIsNone(result['planner_cpu_s'])

    def test_jvm_memory_is_numeric_and_redacted_with_nmt_enabled(self):
        java = shutil.which('java')
        self.assertIsNotNone(java, 'Run this test with a Linux JDK on PATH')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'ResourceProbe.java'
            source.write_text('public class ResourceProbe { public static void main(String[] args) '
                              'throws Exception { byte[] data = new byte[8 * 1024 * 1024]; '
                              'System.out.println("ready"); System.in.read(); } }')
            process = subprocess.Popen(
                [java, '-XX:NativeMemoryTracking=summary', str(source), 'SECRET_ARGUMENT'],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True)
            try:
                self.assertEqual('ready', process.stdout.readline().strip())
                memory = jvm_memory(process.pid)
                self.assertTrue(memory['complete'], memory)
                self.assertGreater(memory['heap_used_kib'], 0)
                self.assertGreaterEqual(memory['heap_committed_kib'], memory['heap_used_kib'])
                self.assertGreaterEqual(memory['heap_reserved_kib'], memory['heap_committed_kib'])
                self.assertGreater(memory['non_heap_committed_kib'], 0)
                self.assertGreater(memory['thread_stack_committed_kib'], 0)
                self.assertGreaterEqual(memory['thread_stack_reserved_kib'],
                                        memory['thread_stack_committed_kib'])
                encoded = json.dumps(memory, allow_nan=False)
                for private in (directory, 'SECRET_ARGUMENT', 'ResourceProbe'):
                    self.assertNotIn(private, encoded)
                self.assertEqual([source], list(Path(directory).iterdir()))
            finally:
                process.stdin.close()
                process.wait(timeout=10)
                process.stdout.close()
                process.stderr.close()

    def test_missing_scratch_is_unknown_not_empty_or_complete(self):
        with self.managed() as (parent, planner, executable, scratch):
            scratch.rmdir()
            sampler = Sampler(parent.pid, str(executable), str(scratch)).start()
            result = sampler.stop()
            self.assertFalse(result['complete'])
            for sample in result['samples']:
                self.assertIsNone(sample['temp']['bytes'])
                self.assertIsNone(sample['temp']['files'])
                self.assertIsNone(sample['headroom']['scratch_free_bytes'])

    def test_cpu_counts_only_the_sample_window_not_process_lifetime(self):
        with self.managed() as (parent, planner, executable, scratch):
            def burn():
                parent.stdin.write('burn\n')
                parent.stdin.flush()
                self.assertEqual('burned', parent.stdout.readline().strip())
            burn()  # Deliberately consume CPU before the observation window.
            sampler = Sampler(parent.pid, str(executable), str(scratch)).start()
            try:
                burn()
            finally:
                result = sampler.stop()
            self.assertTrue(result['complete'])
            self.assertGreaterEqual(result['planner_cpu_s'], 0.10)
            self.assertLess(result['planner_cpu_s'], 0.18)
            self.assertGreaterEqual(result['java_cpu_s'], 0.04)
            self.assertLess(result['java_cpu_s'], 0.09)

    def test_real_setsid_wrapper_is_excluded_but_its_planner_descendant_is_included(self):
        with self.managed() as (parent, planner, executable, scratch):
            unrelated = subprocess.Popen(
                [str(executable), '-c', 'import sys; print("ready", flush=True); sys.stdin.read()'],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual('ready', unrelated.stdout.readline().strip())
                parent.stdin.write('detach\n')
                parent.stdin.flush()
                wrapper, detached = map(int, parent.stdout.readline().split())
                self.assertNotEqual(wrapper, detached)
                self.assertNotEqual(os.getsid(detached), os.getsid(parent.pid))
                self.assertEqual({planner, detached}, planner_pids(parent.pid, str(executable)))
                alias = executable.with_name('alias')
                alias.symlink_to(executable)
                self.assertEqual({planner, detached}, planner_pids(parent.pid, str(alias)))
                sampler = Sampler(parent.pid, str(executable), str(scratch)).start()
                result = sampler.stop()
                self.assertTrue(result['complete'])
                self.assertEqual({planner, detached}, sampler.planner_pids_seen)
                self.assertEqual(2, result['peak_planners'])
            finally:
                unrelated.stdin.close()
                unrelated.wait(timeout=5)
                unrelated.stdout.close()

    def test_normal_and_crashed_planner_exits_leave_unknown_final_resources(self):
        for crashed in (False, True):
            with self.subTest(crashed=crashed), self.managed() as fixture:
                parent, planner, executable, scratch = fixture
                sampler = Sampler(parent.pid, str(executable), str(scratch)).start()
                if crashed:
                    os.kill(planner, signal.SIGKILL)
                parent.stdin.write('exit_planner\n')
                parent.stdin.flush()
                self.assertEqual('exited', parent.stdout.readline().strip())
                result = sampler.stop()
                self.assertFalse(result['complete'])
                self.assertIsNone(result['planner_cpu_s'])
                self.assertIsNone(result['samples'][-1]['rss_total_kib'])
                self.assertEqual([], result['samples'][-1]['planners'])
                self.assertEqual({planner}, sampler.planner_pids_seen)
                self.assertEqual(set(), planner_pids(parent.pid, str(executable)))
                json.dumps(result, allow_nan=False)

    def test_exited_jvm_and_unready_round_are_not_zero_filled(self):
        with self.managed() as (parent, planner, executable, scratch):
            absent = str(executable.with_name('not-a-planner'))
            unready = Sampler(parent.pid, absent, str(scratch)).start().stop()
            self.assertFalse(unready['complete'])
            self.assertIsNone(unready['planner_cpu_s'])
            self.assertIsNone(unready['rss_median_second_half_kib'])
            sampler = Sampler(parent.pid, str(executable), str(scratch)).start()
            parent.stdin.close()
            parent.wait(timeout=5)
            result = sampler.stop()
            self.assertFalse(result['complete'])
            self.assertIsNone(result['java_cpu_s'])
            self.assertIsNone(result['planner_cpu_s'])
            self.assertIsNone(result['samples'][-1]['java'])
            self.assertEqual({planner}, sampler.planner_pids_seen)
            memory = jvm_memory(parent.pid)
            self.assertFalse(memory['complete'])
            self.assertIsNone(memory['heap_used_kib'])
            self.assertTrue(memory['errors'])
            json.dumps(memory, allow_nan=False)

    def test_memory_window_uses_paired_java_and_planner_rss_in_second_half(self):
        with self.managed() as (parent, planner, executable, scratch):
            sampler = Sampler(parent.pid, str(executable), str(scratch)).start()
            try:
                time.sleep(0.7)
                parent.stdin.write('grow\n')
                parent.stdin.flush()
                self.assertEqual('grown', parent.stdout.readline().strip())
                time.sleep(0.65)
                parent.stdin.write('grow\n')
                parent.stdin.flush()
                self.assertEqual('grown', parent.stdout.readline().strip())
            finally:
                result = sampler.stop()
            self.assertTrue(result['complete'])
            self.assertGreater(result['rss_median_second_half_kib'], 70 * 1024)
            self.assertLess(result['samples'][0]['rss_total_kib'], 60 * 1024)
            self.assertGreater(result['samples'][-1]['rss_total_kib'], 130 * 1024)
            samples = result['samples']
            midpoint = (samples[0]['time_s'] + samples[-1]['time_s']) / 2
            paired = []
            for sample in samples:
                total = sample['java']['rss_kib'] + sum(p['rss_kib'] for p in sample['planners'])
                self.assertEqual(total, sample['rss_total_kib'])
                if sample['time_s'] >= midpoint:
                    paired.append(total)
            self.assertEqual(statistics.median(paired), result['rss_median_second_half_kib'])
            self.assertNotEqual(samples[-1]['rss_total_kib'], result['rss_median_second_half_kib'])

    def test_sampler_lifecycle_is_single_use_and_stop_is_idempotent(self):
        with self.managed() as (parent, planner, executable, scratch):
            sampler = Sampler(parent.pid, str(executable), str(scratch))
            with self.assertRaises(RuntimeError):
                sampler.stop()
            sampler.start()
            try:
                with self.assertRaises(RuntimeError):
                    sampler.start()
            finally:
                result = sampler.stop()
            self.assertEqual(result, sampler.stop())
            self.assertEqual(2, len(result['samples']))
            with self.assertRaises(RuntimeError):
                sampler.start()

    def test_nmt_disabled_preserves_heap_observation_but_is_incomplete(self):
        java = shutil.which('java')
        self.assertIsNotNone(java, 'Run this test with a Linux JDK on PATH')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'NoNmtProbe.java'
            source.write_text('public class NoNmtProbe { public static void main(String[] args) '
                              'throws Exception { System.out.println("ready"); System.in.read(); } }')
            process = subprocess.Popen(
                [java, '-XX:NativeMemoryTracking=off', str(source)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                self.assertEqual('ready', process.stdout.readline().strip())
                memory = jvm_memory(process.pid)
                self.assertFalse(memory['complete'])
                self.assertGreater(memory['heap_used_kib'], 0)
                self.assertIsNone(memory['non_heap_committed_kib'])
                self.assertIsNone(memory['thread_stack_committed_kib'])
                self.assertIn('nmt_unavailable_or_unrecognized', memory['errors'])
                self.assertNotIn(directory, json.dumps(memory, allow_nan=False))
            finally:
                process.stdin.close()
                process.wait(timeout=10)
                process.stdout.close()
                process.stderr.close()

    def test_jvm_already_exited_before_start_has_unknown_not_zero_peak(self):
        with self.managed() as (parent, planner, executable, scratch):
            parent.stdin.close()
            parent.wait(timeout=5)
            result = Sampler(parent.pid, str(executable), str(scratch)).start().stop()
            self.assertFalse(result['complete'])
            self.assertIsNone(result['peak_planners'])
            self.assertIsNone(result['java_cpu_s'])
            self.assertIsNone(result['planner_cpu_s'])

    def test_unreadable_descendant_cannot_be_silently_excluded_from_totals(self):
        with self.managed() as (parent, planner, executable, scratch):
            parent.stdin.write('extra\n')
            parent.stdin.flush()
            int(parent.stdout.readline())
            parent.stdin.write('hide_extra\n')
            parent.stdin.flush()
            self.assertEqual('hidden', parent.stdout.readline().strip())
            result = Sampler(parent.pid, str(executable), str(scratch)).start().stop()
            self.assertFalse(result['complete'])
            self.assertIsNone(result['peak_planners'])
            self.assertIsNone(result['planner_cpu_s'])
            self.assertIsNone(result['rss_median_second_half_kib'])
            self.assertFalse(result['samples'][-1]['planner_discovery_complete'])


if __name__ == '__main__':
    unittest.main()

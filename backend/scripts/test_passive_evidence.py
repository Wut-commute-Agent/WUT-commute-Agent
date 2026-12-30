"""Evidence gates for 06's explicitly different startup protocol."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from test_fixed_evidence import fixed_report
from test_planner_evidence import complete_report, evidence


def startup_sample(time_s, worker=True):
    # Same raw schema as planner_resources.Sampler, including a pre-worker sample.
    java = dict(pid=100, ppid=90, session=90, start_ticks=1000,
                cpu_s=.1, rss_kib=20000, hwm_kib=22000, threads=12, fds=20)
    planner = dict(pid=101, ppid=100, session=101, start_ticks=1001,
                   cpu_s=0, rss_kib=4000, hwm_kib=5000, threads=1, fds=3)
    return dict(time_s=time_s, java=java, planners=[planner] if worker else [],
                rss_total_kib=24000 if worker else None,
                temp=dict(bytes=0, files=0),
                headroom=dict(mem_available_kib=100000, scratch_free_bytes=1000000),
                planner_discovery_complete=True)


def passive_report(fixed=True):
    report = fixed_report() if fixed else complete_report()
    report['environment']['graph_version'] = 'campus-mm-0.6'
    report['readiness'] = 'passive'
    health = dict(applicationLive=True, dataReady=True, plannerReady=True,
                  graphVersion='campus-mm-0.6', mode='persistent', state='READY', handshakeMs=40)
    report['instances'] = [dict(number=i, listen_ms=100, directory_ms=110,
                                planner_ready_ms=200, readiness=dict(health),
                                startup={'periodic_failed': False, 'interval_s': .2,
                                         'complete': False, 'planner_cpu_s': None,
                                         'samples': [startup_sample(1, worker=False),
                                                     startup_sample(1.2), startup_sample(1.4)]})
                           for i in (1, 2)]
    report['instances'][-1]['recovery_readiness'] = dict(health)
    report['instances'][-1]['after_idle_crash'] = dict(category='ok', http_status=200)
    for key in ('crash_old_exited', 'crash_new_ready', 'crash_query_success',
                'passive_ready_1', 'passive_ready_2', 'startup_worker_1', 'startup_worker_2'):
        report['checks'][key] = True
    return report


class PassiveEvidenceTest(unittest.TestCase):
    def test_every_startup_sample_requires_real_resource_observations(self):
        valid = passive_report()
        evidence.finalize(valid)
        self.assertTrue(valid['absolute']['passed'], valid['absolute']['reasons'])
        paths = [('java',), ('planners',), ('rss_total_kib',), ('temp',), ('headroom',),
                 ('planner_discovery_complete',)]
        paths += [('java', key) for key in (
            'pid', 'ppid', 'session', 'start_ticks', 'cpu_s', 'rss_kib', 'hwm_kib', 'threads', 'fds')]
        paths += [('planners', 0, key) for key in (
            'pid', 'ppid', 'session', 'start_ticks', 'cpu_s', 'rss_kib', 'hwm_kib', 'threads', 'fds')]
        paths += [('temp', key) for key in ('bytes', 'files')]
        paths += [('headroom', key) for key in ('mem_available_kib', 'scratch_free_bytes')]
        for instance in (0, 1):
            for position in (0, 1, 2):
                for path in paths:
                    # Empty planner lists and an unknown paired RSS are real pre-worker output.
                    if position == 0 and (path[0] == 'rss_total_kib' or len(path) > 1 and path[0] == 'planners'):
                        continue
                    for invalid in ('missing', None, False, -1, float('nan'), float('inf'), '0'):
                        with self.subTest(instance=instance, position=position, path=path, invalid=invalid):
                            report = passive_report()
                            target = report['instances'][instance]['startup']['samples'][position]
                            for key in path[:-1]:
                                target = target[key]
                            if invalid == 'missing':
                                del target[path[-1]]
                            else:
                                target[path[-1]] = invalid
                            evidence.finalize(report)
                            self.assertFalse(report['absolute']['passed'])
        report = passive_report()
        report['instances'][0]['startup']['samples'] = [{'time_s': 1}, {'time_s': 2}]
        evidence.finalize(report)
        self.assertFalse(report['absolute']['passed'])

    def test_startup_requires_ready_worker_and_consistent_raw_samples(self):
        changes = {
            'no ready worker': lambda s: s[-1].update(planners=[], rss_total_kib=None),
            'two ready workers': lambda s: s[-1].update(
                planners=[s[-1]['planners'][0], dict(s[-1]['planners'][0], pid=102)], rss_total_kib=28000),
            'two periodic workers': lambda s: s[1].update(
                planners=[s[1]['planners'][0], dict(s[1]['planners'][0], pid=102)], rss_total_kib=28000),
            'missing periodic worker observation': lambda s: s[1].update(planners=[None]),
            'wrong paired RSS': lambda s: s[-1].update(rss_total_kib=20000),
            'replaced JVM': lambda s: s[1]['java'].update(start_ticks=2000),
            'replaced worker': lambda s: s[-1]['planners'][0].update(pid=109),
            'missing worker mid-startup': lambda s: s.insert(2, startup_sample(1.3, worker=False)),
            'duplicate time': lambda s: s[1].update(time_s=1),
            'pre-worker RSS is not paired': lambda s: s[0].update(rss_total_kib=20000),
            'discovery incomplete': lambda s: s[1].update(planner_discovery_complete=False),
            'discovery truthy integer': lambda s: s[1].update(planner_discovery_complete=1),
            'boolean CPU': lambda s: s[1]['java'].update(cpu_s=True),
            'fractional count': lambda s: s[1]['java'].update(threads=1.5),
            'zero RSS': lambda s: s[1]['java'].update(rss_kib=0),
            'HWM below RSS': lambda s: s[1]['planners'][0].update(hwm_kib=1),
            'one endpoint only': lambda s: s.__delitem__(slice(1, None)),
            'missing first time': lambda s: s[0].pop('time_s'),
            'missing periodic time': lambda s: s[1].pop('time_s'),
            'missing last time': lambda s: s[-1].pop('time_s'),
            'reversed times': lambda s: s[1].update(time_s=.5),
            'nonfinite time': lambda s: s[-1].update(time_s=float('nan')),
        }
        for name, change in changes.items():
            with self.subTest(change=name):
                report = passive_report()
                change(report['instances'][0]['startup']['samples'])
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])
                self.assertTrue(any('startup resource samples' in reason
                                    for reason in report['absolute']['reasons']))

    def test_missing_pre_worker_rss_and_oversized_numbers_publish_failure(self):
        changes = (lambda s: s[0].pop('rss_total_kib'),
                   lambda s: s[1].update(time_s=10**400),
                   lambda s: s[1]['java'].update(cpu_s=10**400),
                   lambda s: s[1]['planners'][0].update(cpu_s=10**400))
        for index, change in enumerate(changes):
            with self.subTest(change=index):
                report = passive_report()
                change(report['instances'][0]['startup']['samples'])
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / 'failed.json'
                    evidence.write_report(report, path)
                    self.assertFalse(json.loads(path.read_text())['passed'])

    def test_short_startup_and_zero_counters_are_valid_without_aggregate_completeness(self):
        report = passive_report()
        for instance in report['instances']:
            samples = instance['startup']['samples']
            del samples[1]
            for sample in samples:
                for proc in [sample['java'], *sample['planners']]:
                    proc.update(cpu_s=0, fds=0)
                sample['temp'] = dict(bytes=0, files=0)
                sample['headroom'] = dict(mem_available_kib=0, scratch_free_bytes=0)
        evidence.finalize(report)
        self.assertTrue(report['absolute']['passed'], report['absolute']['reasons'])
        report = passive_report()
        report['instances'][0]['startup']['samples'][0] = startup_sample(1)
        evidence.finalize(report)
        self.assertTrue(report['absolute']['passed'], report['absolute']['reasons'])

    def test_passive_evidence_cannot_omit_any_new_required_check(self):
        valid = passive_report()
        evidence.finalize(valid)
        self.assertTrue(valid['absolute']['passed'], valid['absolute']['reasons'])
        for key in ('crash_old_exited', 'crash_new_ready', 'crash_query_success',
                    'passive_ready_1', 'passive_ready_2', 'startup_worker_1', 'startup_worker_2'):
            for value in ('missing', False, None, 1):
                with self.subTest(key=key, value=value):
                    broken = passive_report()
                    if value == 'missing':
                        del broken['checks'][key]
                    else:
                        broken['checks'][key] = value
                    evidence.finalize(broken)
                    self.assertFalse(broken['absolute']['passed'])

    def test_missing_or_inconsistent_passive_observations_never_pass(self):
        changes = [lambda r: r.pop('instances'),
                   lambda r: r['instances'].pop(),
                   lambda r: r['instances'][0].pop('directory_ms'),
                   lambda r: r['instances'][0].pop('startup'),
                   lambda r: r['instances'][0].update(planner_ready_ms=99),
                   lambda r: r['instances'][0]['readiness'].update(handshakeMs=None),
                   lambda r: r['instances'][0]['readiness'].update(handshakeMs=True),
                   lambda r: r['instances'][0]['readiness'].update(mode='cli'),
                   lambda r: r['instances'][0]['readiness'].update(graphVersion='wrong'),
                   lambda r: r['instances'][0]['readiness'].update(plannerReady=False),
                   lambda r: r['instances'][0]['startup'].update(periodic_failed=True),
                   lambda r: r['instances'][-1].pop('recovery_readiness'),
                   lambda r: r['instances'][-1]['after_idle_crash'].update(category='busy', http_status=503),
                   lambda r: r.pop('readiness'),
                   lambda r: r.update(readiness='unknown')]
        for i, change in enumerate(changes):
            with self.subTest(change=i):
                report = passive_report()
                change(report)
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])

    def test_fixed_cross_protocol_compares_steady_metrics_but_not_startup_or_first(self):
        old = fixed_report()
        report = passive_report()
        report['rounds'][0]['listen_ms'] = 9000
        report['instances'][0].update(listen_ms=9000, directory_ms=9100, planner_ready_ms=9500)
        report['rounds'][0]['results'][0]['ms'] = 9000
        report['rounds'][1]['results'][0]['ms'] = 9000
        evidence.finalize(report, old)
        self.assertTrue(report['passed'], report['relative']['reasons'])
        self.assertEqual('not_comparable', report['relative']['startup_comparison']['status'])
        self.assertNotIn('startup/listen_ms', report['relative']['metrics'])
        self.assertEqual('pass', report['relative']['metrics']['burst/1/p95_ms']['status'])
        self.assertEqual('passive', report['summary']['cold_start']['protocol'])
        report['rounds'][2]['results'][0]['ms'] = 201
        evidence.finalize(report, old)
        self.assertFalse(report['passed'], 'cross-protocol comparison cannot relax absolute P95')

    def test_cross_protocol_dynamic_retains_legacy_window_workload_and_threshold_gates(self):
        old = complete_report()
        old['environment']['graph_version'] = 'campus-mm-0.6'
        report = passive_report(fixed=False)
        evidence.finalize(report, old)
        self.assertTrue(report['passed'], report['relative']['reasons'])
        self.assertEqual('not_comparable', report['relative']['startup_comparison']['status'])
        self.assertIn('burst/1/p95_ms', report['relative']['metrics'])
        self.assertNotIn('startup/listen_ms', report['relative']['metrics'])
        for change in (lambda r: r.update(started='2026-12-28T11:15:00+08:00'),
                       lambda r: r['rounds'][2]['results'][0].update(candidates=3),
                       lambda r: r['rounds'][2]['results'][0].update(ms=120)):
            report = passive_report(fixed=False)
            change(report)
            evidence.finalize(report, old)
            self.assertFalse(report['passed'])
        self.assertEqual('fail', report['relative']['metrics']['burst/1/p95_ms']['status'])

    def test_cross_protocol_still_rejects_tool_environment_map_and_time_mode_mismatch(self):
        for change in (lambda r: r['environment'].update(tools={'different': 'f' * 64}),
                       lambda r: r['environment'].update(graph_sha256='f' * 64),
                       lambda r: r['environment'].update(cpus=999),
                       lambda r: r.pop('fixed_arrival')):
            report = passive_report()
            change(report)
            evidence.finalize(report, fixed_report())
            self.assertFalse(report['passed'])

    def test_json_html_show_protocol_independent_directory_handshake_and_steady_scope(self):
        report = passive_report()
        evidence.finalize(report, fixed_report())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'report.json'
            evidence.write_report(report, path)
            document = path.with_suffix('.html').read_text()
            visible = document.split('<script type="application/json"')[0]
            for marker in ('passive', 'handshake', 'Directory ms', 'Planner ready ms', 'not_comparable',
                           'first-query/first-ten', 'ready-state'):
                self.assertIn(marker, visible)
            self.assertEqual(report, json.loads(path.read_text()))

    def test_malformed_passive_evidence_still_publishes_failure_report(self):
        for change in (lambda r: r.update(instances=None),
                       lambda r: r.update(instances=[None]),
                       lambda r: r.update(environment=None),
                       lambda r: r['instances'][0].update(readiness='bad'),
                       lambda r: r['instances'][0].update(startup=None)):
            report = passive_report()
            change(report)
            evidence.finalize(report)
            self.assertFalse(report['passed'])
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'failed.json'
                evidence.write_report(report, path)
                self.assertFalse(json.loads(path.read_text())['passed'])

    def test_same_passive_protocol_keeps_startup_thresholds(self):
        old = passive_report()
        report = copy.deepcopy(old)
        for instance in report['instances']:
            instance['planner_ready_ms'] = 260
        evidence.finalize(report, old)
        self.assertEqual('fail', report['relative']['metrics']['startup/planner_ready_ms']['status'])
        self.assertFalse(report['passed'])


if __name__ == '__main__':
    unittest.main()

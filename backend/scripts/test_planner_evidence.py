import copy
import importlib.util
import json
import pathlib
import tempfile
import unittest
from html.parser import HTMLParser

spec = importlib.util.spec_from_file_location('evidence', pathlib.Path(__file__).with_name('planner_evidence.py'))
evidence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evidence)


def complete_report(profile='quick'):
    def round_(phase, concurrency, count, duration=1):
        return {'phase': phase, 'concurrency': concurrency, 'duration_s': duration,
                'results': [{'category': 'ok', 'ms': 100, 'bytes': 128,
                             'scene': 'synthetic', 'candidates': 1} for _ in range(count)],
                'resources': {'rss_median_second_half_kib': 400}}

    rounds = []
    for _ in range(1 if profile == 'quick' else 5):
        cold = round_('cold', 1, 1)
        cold['listen_ms'] = 100
        rounds.append(cold)
    rounds.append(round_('first', 10, 10))
    for concurrency in (1, 5, 10, 20, 50, 100):
        rounds.extend(round_('burst', concurrency, concurrency)
                      for _ in range(3 if profile == 'quick' else 20))
        if concurrency > 10:
            rounds.append(round_('recovery', 1, 1))
    rounds.append(round_('steady', 1, 150 if profile == 'quick' else 1500,
                         30 if profile == 'quick' else 300))
    rounds[-1]['rate'] = 5
    if profile == 'full':
        rounds.append(round_('soak', 1, 1800, 1800))
        rounds[-1]['rate'] = 1
    rounds.extend([round_('near', 1, 1), round_('fault_recovery', 1, 1)])
    rounds[-2]['results'][0]['category'] = 'infeasible'
    checks = {'crash_detected': True, 'unchanged': True}
    cold_count = 5 if profile == 'full' else 1
    checks.update({f'exit_{i}': True for i in range(1, cold_count + 2)})
    instances = [[row] for row in rounds[:cold_count]] + [rounds[cold_count:]]
    for number, rows in enumerate(instances, 1):
        checks[f'startup_periodic_{number}'] = True
        checks[f'graceful_{number}'] = True
        checks[f'cleanup_{number}'] = True
        for index, row in enumerate(rows):
            phase = row['phase']
            checks[f'worker_{number}_{index}'] = True
            checks[f'periodic_{number}_{index}'] = True
            if phase == 'cold':
                checks[f'directory_{number}'] = True
            if phase in ('burst', 'steady', 'soak', 'recovery'):
                checks[f'sampling_{number}_{index}'] = True
            if phase in ('first', 'steady', 'soak', 'fault_recovery'):
                checks[f'memory_{number}_{phase}'] = True
            if row.get('rate'):
                checks[f'schedule_{number}_{index}'] = True
    return {'profile': profile, 'started': '2026-12-28T10:15:00+08:00',
            'environment': {'tools': {'probe.py': 'a' * 64}, 'planner_sha256': 'b' * 64, 'graph_sha256': 'c' * 64},
            'checks': checks, 'rounds': rounds}


class EmbeddedReport(HTMLParser):
    def __init__(self):
        super().__init__()
        self.collecting = False
        self.data = ''

    def handle_starttag(self, tag, attrs):
        if tag == 'script' and dict(attrs).get('id') == 'evidence-report':
            self.collecting = True

    def handle_endtag(self, tag):
        if tag == 'script':
            self.collecting = False

    def handle_data(self, data):
        if self.collecting:
            self.data += data


class EvidenceTest(unittest.TestCase):
    def test_samples_are_separated_and_nearest_rank(self):
        result = evidence.summarize([('ok', 10), ('busy', 1), ('ok', 20), ('ok', 30)])
        self.assertEqual(result['ok']['p95_ms'], 30)
        self.assertEqual(result['busy']['p95_ms'], 1)
        self.assertEqual(evidence.summarize([]), {})

    def test_throughput_excludes_idle_and_missing_windows(self):
        self.assertEqual(evidence.throughput([(5, 2.0), (3, 2.0)]), 2.0)
        self.assertIsNone(evidence.throughput([]))
        self.assertIsNone(evidence.throughput([(1, 0)]))
        self.assertIsNone(evidence.throughput([(1, float('nan'))]))
        self.assertIsNone(evidence.throughput([(float('inf'), 1)]))

    def test_thresholds_and_invalid_baselines(self):
        self.assertEqual(evidence.compare(100, 120, 'increase', 10, 20), 'fail')
        self.assertEqual(evidence.compare(100, 110, 'increase', 10, 20), 'warning')
        self.assertEqual(evidence.compare(0, 1, 'increase', 10, 20), 'unverifiable')
        self.assertEqual(evidence.compare(100, 80, 'decrease', 10, 20), 'fail')

    def test_finalize_pools_only_ready_bursts_and_uses_summed_windows(self):
        report = complete_report()
        single = [r for r in report['rounds'] if r['phase'] == 'burst' and r['concurrency'] == 1]
        for round_, latency, duration in zip(single, (10, 20, 190), (1, 2, 3)):
            round_['results'][0]['ms'] = latency
            round_['duration_s'] = duration
        report['rounds'][0]['results'][0]['ms'] = 9000
        report['rounds'][1]['results'][0]['ms'] = 5000
        evidence.finalize(report)
        group = report['summary']['phases']['burst']['1']
        self.assertEqual(group['categories']['ok']['p95_ms'], 190)
        self.assertEqual(group['effective_throughput_rps'], .5)
        self.assertEqual(group['response_bytes']['total'], 384)
        self.assertEqual(len(group['rounds']), 3)
        self.assertTrue(report['absolute']['passed'])
        self.assertEqual(report['relative']['status'], 'unverifiable')
        self.assertTrue(report['passed'])

    def test_absolute_limits_are_inclusive_and_special_results_stay_separate(self):
        report = complete_report()
        for round_ in report['rounds']:
            if round_['phase'] == 'burst' and round_['concurrency'] in (1, 10):
                for result in round_['results']:
                    result['ms'] = 200 if round_['concurrency'] == 1 else 1000
            if round_['phase'] == 'burst' and round_['concurrency'] > 10:
                round_['results'][0].update(category='busy', ms=500)
            if round_['phase'] == 'near':
                round_['results'][0]['category'] = 'infeasible'
        evidence.finalize(report)
        self.assertTrue(report['absolute']['passed'])
        self.assertEqual(report['summary']['phases']['burst']['20']['categories']['busy']['count'], 3)
        self.assertEqual(report['summary']['phases']['near']['1']['categories']['infeasible']['count'], 1)
        for concurrency, latency in ((1, 200.001), (10, 1000.001), (20, 500.001)):
            invalid = copy.deepcopy(report)
            for round_ in invalid['rounds']:
                if round_['phase'] == 'burst' and round_['concurrency'] == concurrency:
                    for result in round_['results']:
                        result.update(category='busy' if concurrency > 10 else 'ok', ms=latency)
            evidence.finalize(invalid)
            self.assertFalse(invalid['absolute']['passed'])

    def test_missing_invalid_or_failed_evidence_is_never_absolute_green(self):
        changes = [
            lambda r: r.update(checks={}),
            lambda r: r['checks'].pop('crash_detected'),
            lambda r: r['checks'].pop('exit_2'),
            lambda r: r['checks'].pop('graceful_2'),
            lambda r: r['checks'].pop('cleanup_2'),
            lambda r: r['environment'].update(tools={'probe.py': ''}),
            lambda r: r['rounds'][-3].pop('rate'),
            lambda r: r['rounds'][-2]['results'][0].update(category='ok'),
            lambda r: r['checks'].update(cleanup=False),
            lambda r: r['checks'].update(cleanup='yes'),
            lambda r: r.update(environment={}),
            lambda r: r.update(rounds=[]),
            lambda r: r['rounds'].pop(2),
            lambda r: r['rounds'][0].pop('listen_ms'),
            lambda r: r['rounds'][0]['resources'].clear(),
            lambda r: r['rounds'][0].update(duration_s=0),
            lambda r: r['rounds'][0]['results'][0].update(ms=float('nan')),
            lambda r: r['rounds'][0]['results'][0].update(bytes=-1),
            lambda r: r['rounds'][0]['results'][0].pop('scene'),
            lambda r: r['rounds'][0]['results'][0].update(category='timeout'),
            lambda r: r['rounds'][1]['results'].pop(),
            lambda r: r['rounds'][2]['results'][0].update(category='busy'),
            lambda r: r['rounds'][-2]['results'][0].update(category='busy'),
            lambda r: r['rounds'][-1]['results'][0].update(category='error'),
            lambda r: r.update(profile='unknown'),
        ]
        for change in changes:
            with self.subTest(change=changes.index(change)):
                report = complete_report()
                change(report)
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])
                self.assertTrue(report['absolute']['reasons'])
                self.assertFalse(report['passed'])

    def test_every_required_driver_check_must_be_present_and_true(self):
        for profile in ('quick', 'full'):
            valid = complete_report(profile)
            evidence.finalize(valid)
            self.assertTrue(valid['passed'])
            # Expected driver indices: fresh cold JVMs, then shared JVM index 0
            # is first; quick steady/fault are 22/24, full soak/fault 125/127.
            anchors = (('directory_1', 'exit_2', 'worker_2_0', 'periodic_2_24',
                        'sampling_2_22', 'schedule_2_22', 'memory_2_fault_recovery')
                       if profile == 'quick' else
                       ('directory_5', 'exit_6', 'worker_6_127', 'periodic_6_127',
                        'sampling_6_125', 'schedule_6_125', 'memory_6_soak'))
            for name in anchors:
                self.assertIn(name, valid['checks'])
            for name in valid['checks']:
                # All omissions, plus non-boolean/failed startup, first and
                # fault observations; avoid repeating the large full fixture.
                values = (('missing', False, None, 1) if name in (
                    'startup_periodic_1', 'periodic_2_0', 'periodic_2_24',
                    'periodic_6_0', 'periodic_6_127') else ('missing',))
                for value in values:
                    with self.subTest(profile=profile, check=name, value=value):
                        report = dict(valid, checks=dict(valid['checks']))
                        if value == 'missing':
                            del report['checks'][name]
                        else:
                            report['checks'][name] = value
                        evidence.finalize(report)
                        self.assertFalse(report['absolute']['passed'])
                        self.assertTrue(report['absolute']['reasons'])
                        self.assertFalse(report['passed'])

    def test_full_requires_all_rounds_soak_and_steady_samples(self):
        report = complete_report('full')
        evidence.finalize(report)
        self.assertTrue(report['absolute']['passed'])
        for phase in ('soak', 'cold', 'burst', 'steady', 'recovery', 'first', 'near', 'fault_recovery'):
            invalid = copy.deepcopy(report)
            if phase == 'steady':
                next(r for r in invalid['rounds'] if r['phase'] == phase)['results'].pop()
            else:
                invalid['rounds'].remove(next(r for r in invalid['rounds'] if r['phase'] == phase))
            evidence.finalize(invalid)
            self.assertFalse(invalid['absolute']['passed'], phase)

    def test_recovery_covers_each_overload_and_fixed_load_is_not_silently_changed(self):
        changes = [
            lambda r: r['rounds'].append(copy.deepcopy(r['rounds'][1])),
            lambda r: r['rounds'].append({'phase': 'soak', 'concurrency': 1, 'duration_s': 1,
                                         'results': [], 'resources': {'rss_median_second_half_kib': 400}}),
            lambda r: r['rounds'].sort(key=lambda item: item['phase'] == 'recovery'),
        ]
        for change in changes:
            report = complete_report()
            change(report)
            evidence.finalize(report)
            self.assertFalse(report['absolute']['passed'])

    def test_recovery_before_last_round_of_its_overload_level_is_incomplete(self):
        report = complete_report()
        recovery = next(r for r in report['rounds'] if r['phase'] == 'recovery')
        report['rounds'].remove(recovery)
        first_overload = next(i for i, r in enumerate(report['rounds'])
                              if r['phase'] == 'burst' and r['concurrency'] == 20)
        report['rounds'].insert(first_overload + 1, recovery)
        evidence.finalize(report)
        self.assertFalse(report['absolute']['passed'])

    def test_resource_trends_preserve_missing_samples_and_do_not_claim_no_leak(self):
        report = complete_report()
        report['rounds'][2]['resources']['rss_median_second_half_kib'] = 200
        report['rounds'][3]['resources']['rss_median_second_half_kib'] = None
        report['rounds'][4]['resources']['rss_median_second_half_kib'] = 240
        evidence.finalize(report)
        trend = report['summary']['resources']['trends']['burst/1']
        self.assertEqual(trend['observed_rounds'], 2)
        self.assertEqual(trend['missing_rounds'], 1)
        self.assertEqual(trend['first_kib'], 200)
        self.assertEqual(trend['last_kib'], 240)
        self.assertEqual(trend['change_percent'], 20)
        self.assertEqual(trend['status'], 'unverifiable')
        self.assertFalse(report['absolute']['passed'])

    def test_relative_thresholds_use_baseline_denominator_and_severe_equal_boundary(self):
        baseline = complete_report()
        original = copy.deepcopy(baseline)
        for current_latency, expected in ((100, 'pass'), (110, 'warning'), (120, 'fail')):
            report = complete_report()
            for round_ in report['rounds']:
                if round_['phase'] == 'burst' and round_['concurrency'] == 5:
                    for result in round_['results']:
                        result['ms'] = current_latency
            evidence.finalize(report, baseline)
            self.assertEqual(report['relative']['metrics']['burst/5/p95_ms']['status'], expected)
            self.assertEqual(report['relative']['status'], expected)
            self.assertEqual(report['passed'], expected in ('pass', 'warning'))
        self.assertEqual(baseline, original)
        for field, value, expected in (('memory', 440, 'warning'), ('memory', 480, 'fail'),
                                        ('listen', 115, 'warning'), ('listen', 130, 'fail'),
                                        ('throughput', 1.25, 'fail')):
            report = complete_report()
            if field == 'memory':
                next(r for r in report['rounds'] if r['phase'] == 'steady')['resources']['rss_median_second_half_kib'] = value
                metric = 'steady/rss_kib'
            elif field == 'listen':
                report['rounds'][0]['listen_ms'] = value
                metric = 'startup/listen_ms'
            else:
                for round_ in report['rounds']:
                    if round_['phase'] == 'burst' and round_['concurrency'] == 5:
                        round_['duration_s'] = value
                metric = 'burst/5/effective_throughput_rps'
            evidence.finalize(report, baseline)
            self.assertEqual(report['relative']['metrics'][metric]['status'], expected)
            self.assertEqual(report['passed'], expected == 'warning')

    def test_noncomparable_missing_failed_or_short_baselines_never_pass(self):
        for mutation in (
            lambda r: r['environment'].update(graph_sha256='other'),
            lambda r: r['environment'].update(planner_sha256='other'),
            lambda r: r['environment'].update(tools={'probe.py': 'd' * 64}),
            lambda r: r['rounds'][2]['results'][0].update(scene='different'),
            lambda r: r['rounds'][2]['results'][0].update(candidates=3),
            lambda r: r['rounds'].pop(2),
            lambda r: r['checks'].update(cleanup=False),
            lambda r: r.update(profile='full'),
        ):
            report, baseline = complete_report(), complete_report()
            mutation(baseline)
            evidence.finalize(report, baseline)
            self.assertEqual(report['relative']['status'], 'unverifiable')
            self.assertFalse(report['passed'])
        baseline = complete_report()
        for round_ in baseline['rounds']:
            if round_['phase'] == 'burst' and round_['concurrency'] == 5:
                for result in round_['results']:
                    result['ms'] = 0
        report = complete_report()
        evidence.finalize(report, baseline)
        self.assertEqual(report['relative']['metrics']['burst/5/p95_ms']['status'], 'unverifiable')
        self.assertFalse(report['passed'])
        # A faster comparison cannot conceal an absolute latency failure.
        report = complete_report()
        for round_ in report['rounds']:
            if round_['phase'] == 'burst' and round_['concurrency'] == 1:
                round_['results'][0]['ms'] = 201
        evidence.finalize(report, complete_report())
        self.assertFalse(report['absolute']['passed'])
        self.assertFalse(report['passed'])

    def test_relative_comparison_requires_same_beijing_day_type_and_hour(self):
        baseline = complete_report()
        for started, expected in (
            ('2026-12-29T10:59:00+08:00', 'pass'),  # another weekday, same hour
            ('2026-12-28T02:15:00+00:00', 'pass'),  # same Beijing instant
            ('2026-12-28T10:15:00-08:00', 'unverifiable'),
            ('2026-12-28T11:00:00+08:00', 'unverifiable'),
            ('2027-01-02T10:15:00+08:00', 'unverifiable'),  # Saturday
            ('2026-12-28T10:15:00', 'unverifiable'),  # no timezone
            ('bad timestamp', 'unverifiable'), (None, 'unverifiable'),
        ):
            with self.subTest(started=started):
                report = complete_report()
                report['started'] = started
                evidence.finalize(report, baseline)
                self.assertTrue(report['absolute']['passed'])
                self.assertEqual(report['relative']['status'], expected)
                self.assertEqual(report['passed'], expected == 'pass')
        report = complete_report()
        baseline.pop('started')
        evidence.finalize(report, baseline)
        self.assertEqual(report['relative']['status'], 'unverifiable')
        self.assertFalse(report['passed'])
        baseline = complete_report()
        baseline['started'] = '2027-01-02T10:15:00+08:00'
        report = complete_report()
        report['started'] = '2027-01-03T02:40:00+00:00'  # Monday is one day away, not two.
        evidence.finalize(report, baseline)
        self.assertEqual(report['relative']['status'], 'unverifiable')

    def test_friday_fallback_deadline_is_not_a_normal_weekday(self):
        baseline, report = complete_report(), complete_report()
        baseline['started'] = '2027-01-04T07:15:00+08:00'  # Monday -> Tuesday 08:00
        report['started'] = '2027-01-08T07:15:00+08:00'    # Friday -> Friday 14:00
        evidence.finalize(report, baseline)
        self.assertEqual(report['relative']['status'], 'unverifiable')

    def test_derived_throughput_equal_boundary_is_not_lost_to_float_sums(self):
        baseline, report = complete_report(), complete_report()
        for source, duration in ((baseline, .1), (report, .125)):
            for round_ in source['rounds']:
                if round_['phase'] == 'burst' and round_['concurrency'] == 1:
                    round_['duration_s'] = duration
        evidence.finalize(report, baseline)
        metric = report['relative']['metrics']['burst/1/effective_throughput_rps']
        self.assertEqual(metric['status'], 'fail')
        self.assertEqual(metric['deterioration_percent'], 20)
        self.assertFalse(report['passed'])

    def test_steady_tracks_concurrency_and_rate_without_duplicating_resource_samples(self):
        report = complete_report()
        report['rounds'][0]['resources']['samples'] = [{'marker': 'only-original-series', 'rss_kib': 400}]
        evidence.finalize(report)
        self.assertTrue(report['passed'])
        steady = report['summary']['phases']['steady']['1']
        self.assertEqual(steady['rounds'][0]['rate'], 5)
        self.assertEqual(steady['rounds'][0]['concurrency'], 1)
        self.assertEqual(json.dumps(report).count('only-original-series'), 1)
        with tempfile.TemporaryDirectory() as directory:
            output = pathlib.Path(directory) / 'resources.json'
            evidence.write_report(report, output)
            self.assertEqual(output.read_text(encoding='utf-8').count('only-original-series'), 1)
            self.assertEqual(output.with_suffix('.html').read_text(encoding='utf-8').count('only-original-series'), 1)

    def test_required_environment_and_real_load_duration_cannot_be_replaced_by_counts(self):
        for mutation in (
            lambda r: r.update(environment={'tool': 'v1'}),
            lambda r: r.update(environment={'tool_available': True, 'planner_count': 1, 'map_loaded': True}),
            lambda r: r.update(environment={'tool_available': 'yes', 'planner_count': 'one', 'map_loaded': 'yes'}),
            lambda r: next(x for x in r['rounds'] if x['phase'] == 'steady').update(duration_s=1),
            lambda r: next(x for x in r['rounds'] if x['phase'] == 'soak').update(duration_s=1),
        ):
            report = complete_report('full')
            mutation(report)
            baseline = copy.deepcopy(report)
            evidence.finalize(report, baseline)
            self.assertFalse(report['absolute']['passed'])
            self.assertEqual(report['relative']['status'], 'unverifiable')
            self.assertFalse(report['passed'])

    def test_candidate_distribution_changes_do_not_hide_behind_a_set(self):
        baseline, report = complete_report(), complete_report()
        for source, values in ((baseline, (1, 1, 3)), (report, (1, 3, 3))):
            rounds = [r for r in source['rounds'] if r['phase'] == 'burst' and r['concurrency'] == 1]
            for round_, value in zip(rounds, values):
                round_['results'][0]['candidates'] = value
        evidence.finalize(report, baseline)
        self.assertEqual(report['relative']['status'], 'unverifiable')
        self.assertFalse(report['passed'])

    def test_invalid_metadata_still_produces_both_failure_reports(self):
        report = complete_report()
        report.pop('environment')
        report['checks'] = None
        evidence.finalize(report)
        with tempfile.TemporaryDirectory() as directory:
            output = pathlib.Path(directory) / 'invalid.json'
            evidence.write_report(report, output)
            data = json.loads(output.read_text(encoding='utf-8'))
            parser = EmbeddedReport()
            parser.feed(output.with_suffix('.html').read_text(encoding='utf-8'))
        self.assertEqual(data, json.loads(parser.data))
        self.assertFalse(data['absolute']['passed'])

    def test_decimal_thresholds_and_nonfinite_comparisons_do_not_turn_green(self):
        self.assertEqual(evidence.compare(.1, .11, 'increase', 10, 20), 'warning')
        self.assertEqual(evidence.compare(.1, .12, 'increase', 10, 20), 'fail')
        self.assertEqual(evidence.compare(float('nan'), 1, 'increase', 10, 20), 'unverifiable')
        self.assertEqual(evidence.compare(1, float('inf'), 'increase', 10, 20), 'unverifiable')

    def test_json_and_html_share_exact_evidence_and_escape_untrusted_labels(self):
        report = complete_report()
        report['environment']['label'] = '</script><img src=x onerror=alert(1)>'
        evidence.finalize(report)
        with tempfile.TemporaryDirectory() as directory:
            output = pathlib.Path(directory) / 'nested' / 'evidence.json'
            evidence.write_report(report, output)
            stored = json.loads(output.read_text(encoding='utf-8'))
            html = output.with_suffix('.html').read_text(encoding='utf-8')
        parser = EmbeddedReport()
        parser.feed(html)
        self.assertEqual(stored, report)
        self.assertEqual(json.loads(parser.data), stored)
        self.assertNotIn('<img src=x', html)
        for heading in ('Absolute', 'Relative', 'Coverage', 'Cold start', 'Rounds', 'Resources', 'Checks'):
            self.assertIn(heading, html)
        self.assertIn('unverifiable', html)
        self.assertIn('P95', html)
        self.assertIn('not_executed', html)

    def test_missing_observations_and_failures_survive_json_html_reporting(self):
        report = complete_report()
        report['rounds'][0]['resources']['rss_median_second_half_kib'] = None
        report['rounds'][0]['results'][0].update(category='timeout', ms=float('nan'))
        evidence.finalize(report)
        with tempfile.TemporaryDirectory() as directory:
            output = pathlib.Path(directory) / 'failed.json'
            evidence.write_report(report, output)
            data = output.read_text(encoding='utf-8')
            parser = EmbeddedReport()
            parser.feed(output.with_suffix('.html').read_text(encoding='utf-8'))
        self.assertNotIn('NaN', data)
        stored = json.loads(data)
        self.assertEqual(json.loads(parser.data), stored)
        self.assertFalse(stored['absolute']['passed'])
        self.assertIsNone(stored['summary']['resources']['rounds'][0]['rss_median_second_half_kib'])
        self.assertEqual(stored['summary']['failures'][0]['category'], 'timeout')

    def test_admission_release_events_distinguish_reuse_and_excess(self):
        reused = ([('acquire', str(i)) for i in range(10)] + [('release', '0'), ('acquire', '10')]
                  + [('release', str(i)) for i in range(1, 11)])
        excess = [('acquire', str(i)) for i in range(11)]
        self.assertEqual(evidence.capacity(reused)['status'], 'pass')
        self.assertEqual(evidence.capacity(excess)['status'], 'fail')
        self.assertEqual(evidence.capacity([('acquire', '1')])['status'], 'unverifiable')
        self.assertEqual(evidence.capacity([])['status'], 'unverifiable')


if __name__ == '__main__':
    unittest.main()

"""Fixed-arrival contracts; synthetic loopback only, never a load measurement."""
import copy
from contextlib import redirect_stderr, redirect_stdout
import io
from http.server import HTTPServer
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

import planner_scenarios as client
from test_planner_scenarios import endpoint, success

DEADLINE = '2026-12-29T08:00:00+08:00'
VERSION = 'campus-mm-0.5'


class FixedScenarioTests(unittest.TestCase):
    def test_normal_cases_keep_coverage_but_share_explicit_arrival_and_safe_ids(self):
        for version in client.VERSIONS:
            cases = client.fixed_scenarios(version, 17, 40, 'steady', DEADLINE)
            self.assertEqual(40, len(cases))
            self.assertEqual(cases, client.fixed_scenarios(version, 17, 40, 'steady', DEADLINE))
            original = client.scenarios(version, 17, 40)
            for case, dynamic in zip(cases, original):
                self.assertEqual((dynamic['originId'], dynamic['destinationId'], dynamic['scene'],
                                  dynamic['min_candidates']),
                                 (case['originId'], case['destinationId'], case['scene'],
                                  case['min_candidates']))
                self.assertEqual('arrive_by', case['timeMode'])
                self.assertEqual(DEADLINE, case['timeValue'])
                self.assertNotIn('deadline_policy', case)
                self.assertRegex(case['case_id'], r'^[a-z_]+:(forward|reverse)$')
                self.assertNotIn(case['originId'], case['case_id'])
                self.assertNotIn(case['destinationId'], case['case_id'])
            self.assertEqual('same_campus:forward', cases[0]['case_id'])
            self.assertEqual('same_campus:reverse', cases[1]['case_id'])
            self.assertEqual('multi_candidate:forward', cases[2]['case_id'])
            self.assertEqual('cross_campus:reverse', cases[3]['case_id'])
            self.assertEqual([], client.fixed_scenarios(version, 1, 0, 'steady', DEADLINE))
            if version == 'campus-mm-0.6':
                self.assertEqual(('new_place:forward', 'jh_aite', 'jh_dorm_beiyuan'),
                                 (cases[6]['case_id'], cases[6]['originId'], cases[6]['destinationId']))
                self.assertEqual(('new_place:reverse', 'jh_dorm_beiyuan', 'jh_aite'),
                                 (cases[7]['case_id'], cases[7]['originId'], cases[7]['destinationId']))

    def test_overload_repeats_one_request_and_rotates_three_directions_by_seed(self):
        expected = [('same_campus:forward', 'jh_aite', 'jh_xuehai', 1),
                    ('cross_campus:reverse', 'nh_bohu_zhu', 'jh_aite', 1),
                    ('multi_candidate:forward', 'jh_aite', 'nh_bohu_zhu', 2)]
        for count in (11, 20):
            for seed in range(6):
                cases = client.fixed_scenarios(VERSION, seed, count, 'burst', DEADLINE)
                self.assertEqual(count, len(cases))
                self.assertTrue(all(case == cases[0] for case in cases))
                first = cases[0]
                self.assertEqual(expected[seed % 3], (first['case_id'], first['originId'],
                                                    first['destinationId'], first['min_candidates']))
        normal = client.fixed_scenarios(VERSION, 0, 10, 'burst', DEADLINE)
        self.assertNotEqual(normal[0], normal[1])
        steady = client.fixed_scenarios(VERSION, 0, 20, 'steady', DEADLINE)
        self.assertNotEqual(steady[0], steady[1])

    def test_near_stays_dynamic_with_safe_identifier(self):
        case, = client.fixed_scenarios(VERSION, 19, 1, 'near', DEADLINE)
        self.assertEqual(dict(client.near_deadline(VERSION), case_id='near'), case)
        self.assertIsNone(case['timeValue'])
        self.assertEqual(2, case['deadline_after_minutes'])


class FixedQueryTests(unittest.TestCase):
    def test_fixed_success_sends_deadline_and_returns_only_safe_evidence(self):
        case = client.fixed_scenarios(VERSION, 1, 1, 'first', DEADLINE)[0]
        payload = success(mode='arrive_by')
        payload['journeys'][0]['on_time']['deadline'] = DEADLINE
        with endpoint(payload) as (port, received):
            result = client.query(port, VERSION, case)
        self.assertEqual(DEADLINE, received[0][2]['timeValue'])
        self.assertEqual('arrive_by', received[0][2]['timeMode'])
        self.assertEqual('ok', result['category'])
        self.assertEqual('same_campus:forward', result['case_id'])
        self.assertRegex(result['route_sha256'], r'^[0-9a-f]{64}$')
        self.assertEqual({'category', 'http_status', 'ms', 'bytes', 'scene', 'candidates',
                          'case_id', 'route_sha256'}, set(result))
        for secret in ('jh_aite', 'jh_xuehai', 'j-001', 'private', DEADLINE):
            self.assertNotIn(secret, json.dumps(result))

    def fixed_query(self, payload, case=None, status=200):
        case = case or client.fixed_scenarios(VERSION, 1, 1, 'first', DEADLINE)[0]
        with endpoint(payload, status) as (port, _):
            return client.query(port, VERSION, case)

    def test_hash_compares_instants_and_excludes_changing_nonroute_metadata(self):
        original = success(mode='arrive_by')
        original['journeys'][0]['on_time']['deadline'] = DEADLINE
        before = self.fixed_query(original)
        equivalent = copy.deepcopy(original)
        equivalent.update(requestId='different-private-id', generated_at='2099-01-01T00:00:00Z',
                          warnings=['different-private-warning'])
        journey = equivalent['journeys'][0]
        journey.update(label='different-private-label', explanation='private-explanation')
        journey['on_time'].update(probability=0.75, level='tight',
                                  latest_depart_at='2026-12-27T08:40:00+08:00',
                                  deadline='2026-12-29T08:00+08:00')
        journey['summary'].update(depart_at='2026-12-27T00:00Z', arrive_at='2026-12-27T00:05+00:00')
        journey['legs'][0].update(start_at='2026-12-27T08:00+08:00', end_at='2026-12-27T08:05+08:00')
        after = self.fixed_query(equivalent)
        self.assertEqual('ok', after['category'])
        self.assertEqual(before['route_sha256'], after['route_sha256'])

    def test_hash_binds_recommendation_order_ids_modes_endpoints_and_actual_timing(self):
        original = success(mode='arrive_by')
        original['journeys'][0]['on_time']['deadline'] = DEADLINE
        second = copy.deepcopy(original['journeys'][0])
        second.update(journey_id='j-002', is_best=False)
        original['journeys'].append(second)
        baseline = self.fixed_query(original)['route_sha256']
        variants = []
        changed = copy.deepcopy(original)
        changed['journeys'].reverse()
        variants.append(changed)
        changed = copy.deepcopy(original)
        changed['best_journey_id'] = 'j-002'
        changed['journeys'][0]['is_best'] = False
        changed['journeys'][1]['is_best'] = True
        variants.append(changed)
        changed = copy.deepcopy(original)
        changed['journeys'][1]['journey_id'] = 'j-other'
        variants.append(changed)
        changed = copy.deepcopy(original)
        changed['journeys'][1]['legs'][0].update(mode='campus_bus', line_id='synthetic-line')
        variants.append(changed)
        changed = copy.deepcopy(original)
        leg = changed['journeys'][1]['legs'][0]
        leg['to'] = {'node_id': 'private-midpoint'}
        leg.update(end_at='2026-12-27T08:02+08:00', minutes=2)
        changed['journeys'][1]['legs'].append(dict(mode='walk', minutes=3,
            start_at='2026-12-27T08:02+08:00', end_at='2026-12-27T08:05+08:00',
            **{'from': {'node_id': 'private-midpoint'}, 'to': {'node_id': 'jh_xuehai'}}))
        variants.append(changed)
        changed = copy.deepcopy(original)
        changed['journeys'][1]['summary'].update(depart_at='2026-12-27T08:01+08:00',
                                                arrive_at='2026-12-27T08:06+08:00')
        changed['journeys'][1]['legs'][0].update(start_at='2026-12-27T08:01+08:00',
                                                end_at='2026-12-27T08:06+08:00')
        variants.append(changed)
        changed = copy.deepcopy(original)
        changed['journeys'][1]['summary'].update(total_minutes=6, arrive_at='2026-12-27T08:06+08:00')
        changed['journeys'][1]['legs'][0].update(minutes=6, end_at='2026-12-27T08:06+08:00')
        variants.append(changed)
        for payload in variants:
            with self.subTest(payload=payload):
                result = self.fixed_query(payload)
                self.assertEqual('ok', result['category'])
                self.assertNotEqual(baseline, result['route_sha256'])

    def test_wrong_deadline_or_invalid_route_has_identifier_but_no_fingerprint(self):
        original = success(mode='arrive_by')
        original['journeys'][0]['on_time']['deadline'] = DEADLINE
        for mutate in (
                lambda p: p['journeys'][0]['on_time'].update(deadline='2026-12-29T08:01+08:00'),
                lambda p: p['journeys'][0]['legs'][0].update(minutes=999),
                lambda p: p.update(best_journey_id='private-invalid')):
            payload = copy.deepcopy(original)
            mutate(payload)
            result = self.fixed_query(payload)
            self.assertEqual('invalid_response', result['category'])
            self.assertEqual('same_campus:forward', result['case_id'])
            self.assertNotIn('route_sha256', result)
            self.assertNotIn('private', json.dumps(result))
        busy = dict(status='ERROR', code='PLANNER_BUSY', message='private', requestId='private',
                    error=dict(code='PLANNER_BUSY', message='private'))
        result = self.fixed_query(busy, status=503)
        self.assertEqual('busy', result['category'])
        self.assertEqual('same_campus:forward', result['case_id'])
        self.assertNotIn('route_sha256', result)

    def test_fixed_near_ok_still_has_fingerprint_and_never_uses_global_deadline(self):
        case = client.fixed_scenarios(VERSION, 1, 1, 'near', DEADLINE)[0]
        now = datetime(2026, 12, 27, 8, 58, tzinfo=timezone(timedelta(hours=8)))
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now.astimezone(tz)
        payload = success('jh_aite', 'nh_bohu_zhu', mode='arrive_by')
        with patch.object(client, 'datetime', Clock), endpoint(payload) as (port, received):
            result = client.query(port, VERSION, case)
        self.assertEqual('2026-12-27T09:00:00+08:00', received[0][2]['timeValue'])
        self.assertEqual('ok', result['category'])
        self.assertEqual('near', result['case_id'])
        self.assertRegex(result['route_sha256'], r'^[0-9a-f]{64}$')


class FixedCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('fixed_load_cli',
                Path(__file__).with_name('check-planner-load.py'))
        cls.cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.cli)

    def test_each_instance_round_uses_its_zero_based_seed_and_fixed_generator(self):
        # Lifecycle/telemetry adapters are stand-ins for external JVM/OS resources.
        # The real drivers, query client and synthetic HTTP boundary remain in use.
        class App:
            pid = 99999999
            returncode = -15
            exited = False
            def poll(self):
                return self.returncode if self.exited else None
            def terminate(self):
                self.exited = True
            def wait(self, timeout=None):
                return self.returncode
        class Workers:
            handles = {1: 1}
            stopped = False
            def __init__(self, *args):
                pass
            def observe(self):
                pass
            def live(self):
                return {} if self.stopped else {1: 1}
            def snapshot(self):
                return self.live(), len(self.handles)
            def signal(self, *args):
                self.stopped = True
            def wait(self, *args):
                pass
            def close(self):
                pass
        class Sampler:
            def __init__(self, *args):
                pass
            def start(self):
                pass
            def stop(self):
                return dict(periodic_failed=False, peak_planners=1, complete=True)
        report = dict(fixed_arrival=DEADLINE, environment={'graph_version': VERSION},
                      checks={}, instances=[], rounds=[])
        phases = [('burst', 20, None), ('burst', 20, None), ('near', 1, None)]
        with tempfile.TemporaryDirectory() as tmp, patch.object(HTTPServer, 'request_queue_size', 128), \
                endpoint(success()) as (port, received), \
                patch.object(self.cli.subprocess, 'Popen', side_effect=lambda *a, **kw: App()), \
                patch.object(self.cli, 'OwnedWorkers', Workers), \
                patch.object(self.cli, 'Sampler', Sampler), \
                patch.object(self.cli, 'await_port', return_value=port), \
                patch.object(self.cli.time, 'sleep'):
            self.cli.run_instance(report, 7, phases, 'java', 'jar', 'exe', 'graph', tmp, lambda: None)
            self.cli.run_instance(report, 8, phases, 'java', 'jar', 'exe', 'graph', tmp, lambda: None)
        requests = [item[2] for item in received]
        self.assertEqual(82, len(requests))
        for start in (0, 41):
            self.assertTrue(all(r == requests[start] for r in requests[start:start + 20]))
            self.assertEqual('nh_bohu_zhu', requests[start]['originId'])  # SEED % 3 == 1
            self.assertEqual('jh_aite', requests[start]['destinationId'])
            self.assertTrue(all(r == requests[start + 20] for r in requests[start + 20:start + 40]))
            self.assertEqual('jh_aite', requests[start + 20]['originId'])
            self.assertEqual('nh_bohu_zhu', requests[start + 20]['destinationId'])
            self.assertTrue(all(r['timeValue'] == DEADLINE for r in requests[start:start + 40]))
            self.assertNotEqual(DEADLINE, requests[start + 40]['timeValue'])
        self.assertEqual('near', report['rounds'][2]['results'][0]['case_id'])

    def test_explicit_empty_or_nondict_baseline_fails_before_any_jvm_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            baseline = Path(tmp, 'baseline.json')
            for index, text in enumerate(('null', '[]', '""', '{}', '', 'true', '1')):
                baseline.write_text(text)
                output = Path(tmp, 'invalid-baseline-' + str(index) + '.json')
                with self.subTest(baseline=text), patch.object(self.cli.subprocess, 'Popen') as process:
                    self.assertEqual(1, self.invoke(output, baseline=baseline))
                    process.assert_not_called()
                    report = json.loads(output.read_text())
                    self.assertFalse(report['passed'])
                    self.assertFalse(report['checks']['completed'])
                    self.assertIn(report['interrupted_by'], ('ValueError', 'JSONDecodeError'))
                    self.assertEqual('execute', report['interrupted_at'].split(':')[0])

    def invoke(self, output, deadline=None, baseline=None):
        args = ['check-planner-load.py', '--jar', str(output.parent / 'missing.jar'),
                '--output', str(output)]
        if deadline is not None:
            args += ['--fixed-arrival', deadline]
        if baseline is not None:
            args += ['--baseline', str(baseline)]
        with patch.object(sys, 'argv', args), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return self.cli.main()

    def test_cli_rejects_non_beijing_non_minute_and_outside_startup_window(self):
        now = datetime(2026, 12, 28, 8, tzinfo=timezone(timedelta(hours=8)))
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now.astimezone(tz) if tz else now.astimezone().replace(tzinfo=None)
        bad = ['2026-12-29T08:00:00', '2026-12-29T00:00:00Z',
               '2026-12-29T08:00:01+08:00', '2026-12-29T08:00:00.001+08:00',
               '2026-12-28T09:59:00+08:00', '2026-12-31T08:01:00+08:00', 'bad']
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.cli, 'datetime', Clock):
            for index, value in enumerate(bad):
                output = Path(tmp, str(index) + '.json')
                with self.subTest(value=value):
                    with self.assertRaises(SystemExit) as error:
                        self.invoke(output, value)
                    self.assertEqual(2, error.exception.code)
                    self.assertEqual([], list(Path(tmp).iterdir()))
            for index, value in enumerate((DEADLINE, '2026-12-28T10:00:00+08:00',
                                          '2026-12-31T08:00:00+08:00')):
                output = Path(tmp, 'valid' + str(index) + '.json')
                self.assertEqual(1, self.invoke(output, value))  # Missing JAR, never a JVM.
                self.assertEqual(value, json.loads(output.read_text())['fixed_arrival'])
            output = Path(tmp, 'dynamic.json')
            self.assertEqual(1, self.invoke(output))
            self.assertNotIn('fixed_arrival', json.loads(output.read_text()))

    def test_cli_uses_one_start_instant_and_persists_canonical_seconds(self):
        first = datetime(2026, 12, 29, 6, tzinfo=timezone(timedelta(hours=8)))
        observed = []
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                observed.append(tz)
                value = first + timedelta(minutes=len(observed) - 1)
                return value.astimezone(tz) if tz else value.astimezone().replace(tzinfo=None)
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.cli, 'datetime', Clock):
            output = Path(tmp, 'canonical.json')
            self.assertEqual(1, self.invoke(output, '2026-12-29T08:00+08:00'))
            report = json.loads(output.read_text())
        self.assertEqual(DEADLINE, report['fixed_arrival'])
        self.assertEqual(first, datetime.fromisoformat(report['started']))
        self.assertEqual(1, len(observed))


if __name__ == '__main__':
    unittest.main()

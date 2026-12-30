"""Contract tests: synthetic loopback HTTP only; never a load measurement."""
import copy
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
import time
import unittest
from unittest.mock import patch

from planner_scenarios import near_deadline, scenarios
import planner_scenarios as client


@contextmanager
def endpoint(payload, status=200, headers=None, chunk_delay=0, header_delay=0):
    """Explicitly synthetic HTTP contract boundary, not a planner substitute."""
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append((self.path, self.headers.get('Content-Type'),
                             json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            if header_delay:
                try:
                    self.wfile.write(b'HTTP/1.1 200 OK\r\n')
                    for i in range(12):
                        time.sleep(header_delay)
                        self.wfile.write(b'X-Probe: slow\r\n')
                    self.wfile.write(b'Content-Length: 0\r\n\r\n')
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            self.send_response(status)
            for key, value in (headers if headers is not None else {
                'Content-Type': 'application/json', 'X-Planner-Backend': 'cpp',
                'X-Graph-Version': 'campus-mm-0.5'
            }).items():
                self.send_header(key, value)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            try:
                if chunk_delay:
                    for start in range(0, len(raw), 20):
                        time.sleep(chunk_delay)
                        self.wfile.write(raw[start:start + 20])
                        self.wfile.flush()
                else:
                    self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield server.server_port, received
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def success(origin='jh_aite', destination='jh_xuehai', mode='depart_now'):
    journey = dict(journey_id='j-001', is_best=True, label='fastest',
                   summary=dict(depart_at='2026-12-27T08:00:00+08:00',
                                arrive_at='2026-12-27T08:05:00+08:00', total_minutes=5),
                   on_time=dict(level='unknown', probability=None, deadline=None, latest_depart_at=None),
                   legs=[dict(mode='walk', start_at='2026-12-27T08:00:00+08:00',
                              end_at='2026-12-27T08:05:00+08:00', minutes=5,
                              **{'from': {'node_id': origin}, 'to': {'node_id': destination}})])
    if mode == 'arrive_by':
        journey['on_time'] = dict(level='safe', probability=0.95,
                                 deadline='2026-12-27T09:00:00+08:00',
                                 latest_depart_at='2026-12-27T08:50:00+08:00')
    return dict(status='OK', graphVersion='campus-mm-0.5', best_journey_id='j-001',
                journeys=[journey], warnings=['private-response-marker'], error=None)


class ScenarioTests(unittest.TestCase):
    def test_seeded_normal_cases_cover_fixed_and_random_without_deadline_failures(self):
        cases = scenarios('campus-mm-0.5', 20261227, 40)
        self.assertEqual(len(cases), 40)
        self.assertEqual(cases, scenarios('campus-mm-0.5', 20261227, 40))
        self.assertNotEqual(cases, scenarios('campus-mm-0.5', 123, 40))
        self.assertEqual(cases[0]['originId'], 'jh_aite')
        self.assertEqual(cases[0]['destinationId'], 'jh_xuehai')
        self.assertEqual(cases[1]['originId'], 'jh_xuehai')
        self.assertEqual(cases[1]['destinationId'], 'jh_aite')
        self.assertEqual({c['timeMode'] for c in cases}, {'depart_now', 'arrive_by'})
        self.assertTrue(any(c['min_candidates'] >= 2 for c in cases))
        self.assertEqual(cases[2]['timeMode'], 'arrive_by')
        self.assertEqual(cases[2]['deadline_policy'], 'next_weekday_08')
        self.assertFalse(any(c['scene'] == 'near_deadline' for c in cases))
        self.assertEqual(near_deadline('campus-mm-0.5')['scene'], 'near_deadline')
        self.assertEqual(scenarios('campus-mm-0.5', 1, 0), [])
        newer = scenarios('campus-mm-0.6', 1, 8)
        self.assertEqual(newer[:6], cases[:6])
        self.assertEqual(newer[6]['destinationId'], 'jh_dorm_beiyuan')
        self.assertEqual(newer[7]['originId'], 'jh_dorm_beiyuan')
        with self.assertRaises(ValueError):
            scenarios('0.5', 1, 10)
        with self.assertRaises(ValueError):
            scenarios('campus-mm-0.5', 1, -1)


class QueryTests(unittest.TestCase):
    def test_single_real_http_request_and_sanitized_success_record(self):
        case = scenarios('campus-mm-0.5', 1, 1)[0]
        with endpoint(success()) as (port, received):
            result = client.query(port, 'campus-mm-0.5', case)
        self.assertEqual(received, [('/api/v1/route-queries', 'application/json', {
            'originId': 'jh_aite', 'destinationId': 'jh_xuehai',
            'timeMode': 'depart_now', 'timeValue': None})])
        self.assertEqual(result['category'], 'ok')
        self.assertEqual(result['http_status'], 200)
        self.assertEqual(result['candidates'], 1)
        self.assertEqual(result['scene'], 'same_campus')
        self.assertIsInstance(result['ms'], float)
        self.assertGreaterEqual(result['ms'], 0)
        self.assertEqual(result['bytes'], len(json.dumps(success()).encode()))
        self.assertEqual(set(result), {'category', 'http_status', 'candidates', 'scene', 'ms', 'bytes'})
        for secret in ('jh_aite', 'jh_xuehai', 'private-response-marker', 'j-001'):
            self.assertNotIn(secret, json.dumps(result))

    def test_http_errors_require_matching_status_and_stable_error_code(self):
        case = scenarios('campus-mm-0.5', 1, 1)[0]
        cases = [(503, 'PLANNER_BUSY', 'busy'),
                 (503, 'PLANNER_UNAVAILABLE', 'unavailable'),
                 (503, 'PLANNER_INTERRUPTED', 'interrupted'),
                 (504, 'PLANNER_TIMEOUT', 'timeout'),
                 (502, 'PLANNER_INVALID_RESPONSE', 'planner_error'),
                 (400, 'INVALID_INPUT', 'invalid_input'),
                 (502, 'PLANNER_BUSY', 'http_error'),
                 (500, 'PLANNER_BUSY', 'http_error'),
                 (503, 'secret-unknown-code', 'http_error'),
                 (200, 'PLANNER_BUSY', 'invalid_response')]
        for status, code, expected in cases:
            with self.subTest(status=status, code=code):
                payload = dict(status='ERROR', code=code,
                               error={'code': code, 'message': 'private-error-marker'},
                               message='private-error-marker', requestId='private-id')
                with endpoint(payload, status) as (port, received):
                    result = client.query(port, 'campus-mm-0.5', case)
                self.assertEqual(result['category'], expected)
                self.assertEqual(result['http_status'], status)
                self.assertGreater(result['bytes'], 0)
                self.assertEqual(len(received), 1)
                self.assertNotIn('private', json.dumps(result))
        complete = dict(status='ERROR', code='PLANNER_BUSY', message='private',
                        requestId='private-id', error={'code': 'PLANNER_BUSY', 'message': 'private'})
        malformed = [b'not JSON secret', [], {'code': 'PLANNER_BUSY'},
                     dict(status='ERROR', code='PLANNER_BUSY', error={'code': 'OTHER'}),
                     b'[' * 2000 + b']' * 2000]
        for key in ('message', 'requestId'):
            broken = copy.deepcopy(complete)
            del broken[key]
            malformed.append(broken)
        broken = copy.deepcopy(complete)
        del broken['error']['message']
        malformed.append(broken)
        broken = copy.deepcopy(complete)
        broken['error']['message'] = 'different'
        malformed.append(broken)
        for payload in malformed:
            with endpoint(payload, 503) as (port, _):
                result = client.query(port, 'campus-mm-0.5', case)
            self.assertEqual(result['category'], 'invalid_response')

    def test_success_requires_version_backend_recommendation_candidates_and_business_branch(self):
        case = scenarios('campus-mm-0.5', 1, 1)[0]
        malformed = [[], {}, {'status': 'OK'}]
        for mutate in (
            lambda p: p.update(graphVersion='campus-mm-0.6'),
            lambda p: p.update(best_journey_id='missing'),
            lambda p: p.update(journeys=[]),
            lambda p: p['journeys'][0].update(is_best=False),
            lambda p: p['journeys'][0]['summary'].update(total_minutes=True),
            lambda p: p['journeys'][0]['summary'].update(depart_at='bad timestamp'),
            lambda p: p['journeys'][0]['summary'].update(arrive_at='2026-12-27T07:00:00+08:00'),
            lambda p: p['journeys'][0]['on_time'].update(level='safe', probability=0.95),
            lambda p: p['journeys'][0]['legs'][0]['from'].update(node_id='wrong'),
            lambda p: p['journeys'][0]['legs'][0].update(mode='teleport'),
            lambda p: p['journeys'][0]['legs'][0].pop('start_at'),
            lambda p: p['journeys'][0]['legs'][0].update(minutes=4),
            lambda p: p['journeys'][0]['legs'][0].update(start_at='2026-12-27T08:01:00+08:00'),
            lambda p: p['journeys'].append(copy.deepcopy(p['journeys'][0])),
        ):
            payload = success()
            mutate(payload)
            malformed.append(payload)
        for payload in malformed:
            with self.subTest(payload=payload):
                with endpoint(payload) as (port, _):
                    self.assertEqual(client.query(port, 'campus-mm-0.5', case)['category'], 'invalid_response')
        for headers in ({}, {'X-Planner-Backend': 'mock', 'X-Graph-Version': 'campus-mm-0.5'},
                        {'X-Planner-Backend': 'cpp', 'X-Graph-Version': 'campus-mm-0.6'}):
            with endpoint(success(), headers=headers) as (port, _):
                self.assertEqual(client.query(port, 'campus-mm-0.5', case)['category'], 'invalid_response')
        multi = scenarios('campus-mm-0.5', 1, 3)[2]
        multi['timeValue'] = '2026-12-27T09:00:00+08:00'
        payload = success('jh_aite', 'nh_bohu_zhu', 'arrive_by')
        with endpoint(payload) as (port, _):
            shortfall = client.query(port, 'campus-mm-0.5', multi)
        self.assertEqual(shortfall['category'], 'candidate_shortfall')
        self.assertEqual(shortfall['candidates'], 1)
        other = copy.deepcopy(payload['journeys'][0])
        other.update(journey_id='j-002', is_best=False)
        payload['journeys'].append(other)
        with endpoint(payload) as (port, _):
            self.assertEqual(client.query(port, 'campus-mm-0.5', multi)['category'], 'candidate_shortfall')
        other['legs'][0].update(mode='campus_bus', line_id='synthetic')
        with endpoint(payload) as (port, _):
            result = client.query(port, 'campus-mm-0.5', multi)
            self.assertEqual(result['category'], 'ok')
            self.assertEqual(result['candidates'], 2)

    def test_v02_echoes_the_requested_minute_not_the_input_seconds(self):
        case = scenarios('campus-mm-0.5', 1, 5)[4]
        case['timeValue'] = '2026-12-27T09:00:37+08:00'
        payload = success(mode='arrive_by')
        with endpoint(payload) as (port, received):
            self.assertEqual(client.query(port, 'campus-mm-0.5', case)['category'], 'ok')
            self.assertEqual(received[0][2]['timeValue'], case['timeValue'])
        payload['journeys'][0]['on_time']['deadline'] = '2026-12-27T09:01:00+08:00'
        with endpoint(payload) as (port, _):
            self.assertEqual(client.query(port, 'campus-mm-0.5', case)['category'], 'invalid_response')

    def test_arrive_by_checks_deadline_and_resolves_relative_time_only_at_send(self):
        case = scenarios('campus-mm-0.5', 1, 5)[4]
        case['timeValue'] = '2026-12-27T09:00:00+08:00'
        payload = success(mode='arrive_by')
        with endpoint(payload) as (port, _):
            self.assertEqual(client.query(port, 'campus-mm-0.5', case)['category'], 'ok')
        for change in ({'deadline': '2026-12-27T10:00:00+08:00'}, {'probability': 2},
                       {'probability': True}, {'probability': float('nan')}, {'level': 'unknown'},
                       {'latest_depart_at': '2026-12-27T10:00:00+08:00'}):
            broken = copy.deepcopy(payload)
            broken['journeys'][0]['on_time'].update(change)
            with endpoint(broken) as (port, _):
                self.assertEqual(client.query(port, 'campus-mm-0.5', case)['category'], 'invalid_response')
        case['timeValue'] = None
        before = datetime.now().astimezone().timestamp()
        with endpoint(payload) as (port, received):
            client.query(port, 'campus-mm-0.5', case)
        deadline = datetime.fromisoformat(received[0][2]['timeValue'])
        self.assertEqual(deadline.utcoffset().total_seconds(), 8 * 3600)
        self.assertAlmostEqual(deadline.timestamp() - before, 86400, delta=3)
        self.assertIsNone(case['timeValue'])

    def test_deadline_infeasible_is_allowed_only_for_separate_special_scene(self):
        case = near_deadline('campus-mm-0.5')
        case['timeValue'] = '2026-12-27T08:02:00+08:00'
        partial = success('jh_aite', 'nh_bohu_zhu')['journeys'][0]
        partial['is_best'] = False
        payload = dict(status='NO_ROUTE', graphVersion='campus-mm-0.5', best_journey_id=None,
                       journeys=[], fastest_partial=partial, error={'code': 'DEADLINE_INFEASIBLE'})
        with endpoint(payload) as (port, _):
            result = client.query(port, 'campus-mm-0.5', case)
        self.assertEqual(result['category'], 'infeasible')
        self.assertEqual(result['candidates'], 0)
        normal = scenarios('campus-mm-0.5', 1, 6)[5]
        with endpoint(payload) as (port, _):
            self.assertEqual(client.query(port, 'campus-mm-0.5', normal)['category'], 'unexpected_no_route')
        for mutate in (lambda p: p.update(journeys=[partial]),
                       lambda p: p.update(best_journey_id='j-001'),
                       lambda p: p.update(fastest_partial=None),
                       lambda p: p['error'].update(code='UNKNOWN')):
            broken = copy.deepcopy(payload)
            mutate(broken)
            with endpoint(broken) as (port, _):
                self.assertEqual(client.query(port, 'campus-mm-0.5', case)['category'], 'invalid_response')

    def test_loopback_transport_status_body_timing_and_total_timeout(self):
        case = scenarios('campus-mm-0.5', 1, 1)[0]
        # A bound, non-listening socket is guaranteed not to accept this request.
        import socket
        with socket.socket() as closed:
            closed.bind(('127.0.0.1', 0))
            result = client.query(closed.getsockname()[1], 'campus-mm-0.5', case)
        self.assertEqual(result['category'], 'transport_error')
        self.assertIsNone(result['http_status'])
        self.assertEqual(result['bytes'], 0)
        with endpoint(success(), chunk_delay=0.001) as (port, _):
            result = client.query(port, 'campus-mm-0.5', case)
        self.assertEqual(result['category'], 'ok')
        self.assertGreater(result['ms'], 10)
        with endpoint(success(), chunk_delay=0.02) as (port, _):
            with patch.object(client, 'HTTP_TIMEOUT_SECONDS', 0.09):
                result = client.query(port, 'campus-mm-0.5', case)
        self.assertEqual(result['category'], 'timeout')
        self.assertEqual(result['http_status'], 200)
        self.assertGreater(result['bytes'], 0)
        self.assertLess(result['ms'], 400)

    def test_slow_header_stream_cannot_renew_the_request_deadline(self):
        case = scenarios('campus-mm-0.5', 1, 1)[0]
        with endpoint(success(), header_delay=.03) as (port, _):
            with patch.object(client, 'HTTP_TIMEOUT_SECONDS', .1):
                result = client.query(port, 'campus-mm-0.5', case)
        self.assertEqual('timeout', result['category'])
        self.assertLess(result['ms'], 300)

    def test_redirect_oversize_and_new_version_are_not_silent_success(self):
        case = scenarios('campus-mm-0.5', 1, 1)[0]
        with endpoint(b'{}', 307, {'Location': 'http://example.invalid/private'}) as (port, received):
            result = client.query(port, 'campus-mm-0.5', case)
        self.assertNotEqual(result['category'], 'ok')
        self.assertEqual(result['http_status'], 307)
        self.assertEqual(len(received), 1)
        with endpoint(b' ' * (1024 * 1024 + 1)) as (port, _):
            result = client.query(port, 'campus-mm-0.5', case)
        self.assertEqual(result['category'], 'invalid_response')
        self.assertGreater(result['bytes'], 1024 * 1024)
        payload = success()
        payload['graphVersion'] = 'campus-mm-0.6'
        headers = {'X-Planner-Backend': 'cpp', 'X-Graph-Version': 'campus-mm-0.6'}
        with endpoint(payload, headers=headers) as (port, _):
            self.assertEqual(client.query(port, 'campus-mm-0.6', case)['category'], 'ok')
        for port in (0, -1, 65536, True, '8080'):
            with self.assertRaises(ValueError):
                client.query(port, 'campus-mm-0.5', case)
        unsafe = dict(case, scene='jh_aite private itinerary')
        with self.assertRaisesRegex(ValueError, '^unsupported scene$'):
            client.query(8080, 'campus-mm-0.5', unsafe)


if __name__ == '__main__':
    unittest.main()

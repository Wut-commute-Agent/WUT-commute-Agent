"""07C frozen file contract, replayed through the public Python boundary."""
import unittest

from planner_events import parse_events, replay


HEADER = 'sequence,nanoTime,leaseId,action,occupied,waiting,executing,outcome\n'


def trace(rows):
    return (HEADER + ''.join(f'{i},{i},{row}\n' for i, row in enumerate(rows, 1))
            + f'END,{len(rows)}\n').encode('ascii')


def success(ident):
    return [f'{ident},ADMITTED,1,0,1,pending', f'{ident},STARTED,1,0,1,pending',
            f'{ident},FINISHED,1,0,1,success', f'{ident},RELEASED,0,0,0,success']


def http(category='ok', status=200):
    return dict(category=category, http_status=status)


class EventReplayTest(unittest.TestCase):
    def test_file_envelope_rejects_incomplete_oversize_or_untrusted_content(self):
        valid = trace(success(1))
        for data in (b'', valid[:-1], valid.replace(b'\n', b'\r\n'),
                     valid.replace(b'END,4', b'END,3'), valid + b'SECRET\n',
                     valid.replace(b'1,1,1,ADMITTED', b'1,1,0,ADMITTED'),
                     valid.replace(b'pending', b'SECRET'),
                     valid.replace(b'1,1,1,ADMITTED', b'2,1,1,ADMITTED'),
                     valid.replace(b'2,2,1,STARTED', b'2,0,1,STARTED'),
                     valid.replace(b'1,1,1,ADMITTED', b'1,1,1,ADMITTED,SECRET'),
                     valid.replace(b'1,1,1,ADMITTED', b'1,1,1,\"ADMITTED\"'),
                     b'x' * (8 * 1024 * 1024 + 1),
                     trace(['1,REJECTED,0,0,0,unavailable']),
                     trace(['0,REJECTED,0,0,0,unavailable'] * 32769)):
            with self.subTest(size=len(data)), self.assertRaisesRegex(ValueError, '^Invalid execution evidence$'):
                parse_events(data)
        equal_time = valid.replace(b'2,2,', b'2,1,')
        self.assertEqual(4, len(parse_events(equal_time)))

    def test_fifo_capacity_busy_and_delayed_release_belong_to_original_round(self):
        rows = ['1,ADMITTED,1,0,1,pending', '1,STARTED,1,0,1,pending']
        rows += [f'{i},ADMITTED,{i},{i-1},1,pending' for i in range(2, 11)]
        rows += ['0,REJECTED,10,9,1,busy', '1,FINISHED,10,9,1,success',
                 '1,RELEASED,9,9,0,success']
        for i in range(2, 11):
            rows += [f'{i},STARTED,{11-i},{10-i},1,pending',
                     f'{i},FINISHED,{11-i},{10-i},1,success',
                     f'{i},RELEASED,{10-i},{10-i},0,success']
        rows += success(11)
        rounds = [{'results': [http() for _ in range(10)] + [http('busy', 503)]},
                  {'results': [http()]}]
        result = replay(parse_events(trace(rows)), rounds)
        self.assertEqual('pass', result['status'])
        self.assertEqual([{'occupied': 10, 'waiting': 9, 'executing': 1},
                          {'occupied': 1, 'waiting': 0, 'executing': 1}],
                         [r['peaks'] for r in result['rounds']])
        self.assertTrue(all(r['final_zero'] for r in result['rounds']))

    def test_replay_rejects_bad_lifecycle_counts_fifo_and_http_even_if_envelope_valid(self):
        good = success(1)
        bad_rows = [good + [good[-1]], good[:-1], good[1:],
                    [good[0], good[0], *good[1:]],
                    [good[0], good[2], good[1], good[3]],
                    [good[0], good[1], good[2], good[3].replace('success', 'timeout')],
                    [good[0].replace('1,0,1', '2,0,1'), *good[1:]],
                    ['0,REJECTED,0,0,0,busy'], success(2),
                    ['1,ADMITTED,1,0,1,pending', '1,STARTED,1,0,1,pending',
                     '2,ADMITTED,2,1,1,pending', '3,ADMITTED,3,2,1,pending',
                     '1,FINISHED,3,2,1,success', '1,RELEASED,2,2,0,success',
                     '3,STARTED,2,1,1,pending']]
        for rows in bad_rows:
            with self.subTest(rows=rows):
                self.assertEqual('fail', replay(parse_events(trace(rows)), [{'results': [http()]}])['status'])
        for result in (http('busy', 503), http('ok', 503), http('planner_error', 502), http('timeout', None)):
            with self.subTest(result=result):
                self.assertEqual('fail', replay(parse_events(trace(good)), [{'results': [result]}])['status'])

    def test_fault_observation_is_one_extra_request_not_the_recovery_result(self):
        rounds = [{'phase': 'fault_recovery', 'results': [http()]}]
        observations = [(['0,REJECTED,0,0,0,unavailable'], http('unavailable', 503)),
                        ([r.replace('success', 'unavailable') for r in success(1)], http('unavailable', 503)),
                        ([r.replace('success', 'invalid_response') for r in success(1)], http('planner_error', 502)),
                        (success(1), http())]
        for rows, observation in observations:
            with self.subTest(observation=observation):
                recovery = success(1 if len(rows) == 1 else 2)
                result = replay(parse_events(trace(rows + recovery)), rounds, observation)
                self.assertEqual('pass', result['status'])
                self.assertEqual(1, result['rounds'][0]['requests'])
                self.assertEqual(1, result['observation']['requests'])
                self.assertEqual('fail', replay(parse_events(trace(rows + recovery)), rounds)['status'])
        # No executor evidence is not a fabricated occupied/rejected observation.
        self.assertEqual('fail', replay(parse_events(trace(success(1))), rounds, http('unavailable', 503))['status'])
        self.assertEqual('fail', replay(parse_events(trace(success(1) + success(2))), rounds, http('busy', 503))['status'])

    def test_fifo_cannot_be_forged_even_with_matching_totals_and_valid_counts(self):
        rows = ['1,ADMITTED,1,0,1,pending', '1,STARTED,1,0,1,pending',
                '2,ADMITTED,2,1,1,pending', '3,ADMITTED,3,2,1,pending',
                '1,FINISHED,3,2,1,success', '1,RELEASED,2,2,0,success',
                '3,STARTED,2,1,1,pending', '3,FINISHED,2,1,1,success', '3,RELEASED,1,1,0,success',
                '2,STARTED,1,0,1,pending', '2,FINISHED,1,0,1,success', '2,RELEASED,0,0,0,success']
        self.assertEqual('fail', replay(parse_events(trace(rows)), [{'results': [http()] * 3}])['status'])
        self.assertEqual('fail', replay(parse_events(trace(['0,REJECTED,0,0,0,busy'])),
                                        [{'results': [http('busy', 503)]}])['status'])
        with self.assertRaises(ValueError):
            parse_events(trace(['1,ADMITTED,11,9,2,pending']))
        overflow = ['1,ADMITTED,1,0,1,pending', '1,STARTED,1,0,1,pending']
        overflow += [f'{i},ADMITTED,{i},{i-1},1,pending' for i in range(2, 11)]
        # Forged bounded counters must not hide an eleventh simultaneous lease.
        overflow += ['11,ADMITTED,10,9,1,pending']
        self.assertEqual('fail', replay(parse_events(trace(overflow)), [{'results': [http()] * 11}])['status'])

    def test_queued_terminal_does_not_start_and_its_seat_stays_until_release(self):
        rows = ['1,ADMITTED,1,0,1,pending', '1,STARTED,1,0,1,pending',
                '2,ADMITTED,2,1,1,pending', '2,FINISHED,2,1,1,timeout',
                '2,RELEASED,1,0,1,timeout', '1,FINISHED,1,0,1,success',
                '1,RELEASED,0,0,0,success']
        result = replay(parse_events(trace(rows)), [{'results': [http(), http('timeout', 504)]}])
        self.assertEqual('pass', result['status'])
        self.assertEqual({'success': 1, 'timeout': 1}, result['rounds'][0]['outcomes'])

    def test_real_http_client_classifications_match_execution_outcomes(self):
        from planner_scenarios import query, scenarios
        from test_planner_scenarios import endpoint, success as payload_success
        case = scenarios('campus-mm-0.5', 1, 1)[0]
        replies = [(200, None, 'success'), (503, 'PLANNER_UNAVAILABLE', 'unavailable'),
                   (502, 'PLANNER_INVALID_RESPONSE', 'invalid_response'),
                   (504, 'PLANNER_TIMEOUT', 'timeout'), (503, 'PLANNER_INTERRUPTED', 'cancelled')]
        for status, code, outcome in replies:
            payload = (payload_success() if code is None else
                       dict(status='ERROR', code=code, message='synthetic', requestId='SECRET_HTTP_ID',
                            error=dict(code=code, message='synthetic')))
            with self.subTest(code=code), endpoint(payload, status=status) as (port, received):
                result = query(port, 'campus-mm-0.5', case)
                rows = [row.replace('success', outcome) for row in success(1)]
                replayed = replay(parse_events(trace(rows)), [{'results': [result]}])
                self.assertEqual('pass', replayed['status'], result)
                self.assertEqual({outcome: 1}, replayed['rounds'][0]['outcomes'])
                self.assertNotIn('SECRET_HTTP_ID', str(result))
                self.assertEqual(1, len(received))

    def test_fifty_successes_reusing_one_seat_are_not_simultaneous_overflow(self):
        events = parse_events(trace([row for i in range(1, 51) for row in success(i)]))
        result = replay(events, [{'results': [http() for _ in range(50)]}])
        self.assertEqual('pass', result['status'])
        self.assertEqual({'occupied': 1, 'waiting': 0, 'executing': 1}, result['rounds'][0]['peaks'])
        self.assertTrue(result['rounds'][0]['final_zero'])


if __name__ == '__main__':
    unittest.main()

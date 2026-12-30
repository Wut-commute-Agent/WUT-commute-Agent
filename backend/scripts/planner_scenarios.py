"""Synthetic manual-query cases and a single-request, loopback-only HTTP client.

scenarios(version, seed, count) returns deterministic flat scenario dictionaries,
not HTTP requests. Fixed coverage comes first (six cases for 0.5, eight for 0.6),
then seeded choices of known walking-connected endpoints and both time modes.
Small counts are a prefix, so cannot provide the full coverage matrix.
near_deadline(version) is separate and never contributes to normal success counts.

arrive_by cases use deadline_after_minutes, resolved immediately before sending
in UTC+08:00 (normal: 24h, special: 2min). The multi-candidate case targets
08:00 on the next weekday (Friday before 08:00 uses Friday 14:00 to stay
within 72h), avoiding an after-service depart_now
case that can legitimately have only a walking candidate. Actual counts are
verified, never invented. For identical cross-version time conditions callers
may set timeValue to the same explicit ISO-8601 deadline.
No catalog/readiness probes, retries, concurrency, logging or files are used.
Only returned query records are safe to persist; scenario objects contain endpoints.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import math
import random
import socket
import time

HTTP_TIMEOUT_SECONDS = 9.0
MAX_RESPONSE_BYTES = 1024 * 1024
SCENES = frozenset(('same_campus', 'cross_campus', 'multi_candidate', 'new_place', 'near_deadline'))

VERSIONS = ('campus-mm-0.5', 'campus-mm-0.6')
# Read-only source: team graph at 59e00ce (0.5), cc03cbe (0.6).
# Both directions have direct walk edges, so no dependency on bus operating hours.
PAIRS = (('jh_aite', 'jh_xuehai'), ('jh_aite', 'nh_bohu_zhu'))
NEW_PAIR = ('jh_aite', 'jh_dorm_beiyuan')


def _version(version):
    if version not in VERSIONS:
        raise ValueError('unsupported graph version')


def _case(pair, mode, scene, minimum=1):
    return dict(originId=pair[0], destinationId=pair[1], timeMode=mode,
                timeValue=None, deadline_after_minutes=1440 if mode == 'arrive_by' else None,
                scene=scene, min_candidates=minimum)


def scenarios(version: str, seed: int, count: int):
    """Return exactly count expected-solvable cases without contacting an instance."""
    _version(version)
    if type(count) is not int or count < 0 or type(seed) is not int:
        raise ValueError('count must be nonnegative and seed must be an integer')
    fixed = [_case(PAIRS[0], 'depart_now', 'same_campus'),
             _case(PAIRS[0][::-1], 'depart_now', 'same_campus'),
             dict(_case(PAIRS[1], 'arrive_by', 'multi_candidate', 2),
                  deadline_policy='next_weekday_08'),
             _case(PAIRS[1][::-1], 'depart_now', 'cross_campus'),
             _case(PAIRS[0], 'arrive_by', 'same_campus'),
             _case(PAIRS[1], 'arrive_by', 'cross_campus')]
    pairs = list(PAIRS)
    if version == VERSIONS[1]:
        pairs.append(NEW_PAIR)
        fixed.extend([_case(NEW_PAIR, 'depart_now', 'new_place'),
                      _case(NEW_PAIR[::-1], 'arrive_by', 'new_place')])
    result = fixed[:count]
    rng = random.Random(seed)
    while len(result) < count:
        pair = rng.choice(pairs)
        scene = 'new_place' if pair == NEW_PAIR else ('same_campus' if pair == PAIRS[0] else 'cross_campus')
        if rng.randrange(2):
            pair = pair[::-1]
        result.append(_case(pair, rng.choice(('depart_now', 'arrive_by')), scene))
    return result


def fixed_scenarios(version, seed, count, phase, deadline):
    """Keep synthetic coverage while pinning all normal requests to one arrival."""
    cases = scenarios(version, seed, count)
    if phase == 'near':
        return [dict(near_deadline(version), case_id='near') for _ in range(count)]
    if phase == 'burst' and count > 10:
        selected = cases[(0, 3, 2)[seed % 3]]
        cases = [dict(selected) for _ in range(count)]
    for case in cases:
        pair = (case['originId'], case['destinationId'])
        direction = 'forward' if pair in (*PAIRS, NEW_PAIR) else 'reverse'
        case['case_id'] = case['scene'] + ':' + direction
        case.update(timeMode='arrive_by', timeValue=deadline)
        case.pop('deadline_policy', None)
    return cases


def near_deadline(version):
    """A separate deadline-infeasible branch; never count it as normal success."""
    _version(version)
    case = _case(PAIRS[1], 'arrive_by', 'near_deadline')
    case['deadline_after_minutes'] = 2
    return case


class _DeadlineSocket(socket.socket):
    """HTTPResponse also reads status and headers through socket.makefile()."""
    def __init__(self, deadline):
        super().__init__(socket.AF_INET, socket.SOCK_STREAM)
        self.deadline = deadline

    def recv_into(self, *args, **kwargs):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        self.settimeout(remaining)
        return super().recv_into(*args, **kwargs)


def loopback_client(port, timeout):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    connection.sock = _DeadlineSocket(time.monotonic() + timeout)
    try:
        connection.sock.settimeout(timeout)
        connection.sock.connect(('127.0.0.1', port))
        return connection
    except BaseException:
        connection.close()
        raise


def multi_candidate_deadline(now):
    deadline = (now + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
    while deadline.weekday() >= 5:
        deadline += timedelta(days=1)
    # Friday before 08:00: Monday 08:00 would exceed the API's 72h limit.
    if deadline - now > timedelta(hours=72):
        return now.replace(hour=14, minute=0, second=0, microsecond=0)
    return deadline


def query(port: int, version: str, scenario):
    """Send exactly one POST to 127.0.0.1; return only allowlisted aggregate data.

    http_status is None until response headers arrive, including transport failure.
    ms spans monotonic send start through body read (validation is excluded).
    bytes counts received body bytes, not headers; no response content escapes.
    """
    _version(version)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('port must be a local TCP port')
    scene = scenario.get('scene')
    if scene not in SCENES:
        raise ValueError('unsupported scene')
    request = {k: scenario[k] for k in ('originId', 'destinationId', 'timeMode', 'timeValue')}
    if request['timeMode'] == 'arrive_by' and request['timeValue'] is None:
        now = datetime.now(timezone(timedelta(hours=8)))
        if scenario.get('deadline_policy') == 'next_weekday_08':
            deadline = multi_candidate_deadline(now)
        else:
            deadline = now + timedelta(minutes=scenario['deadline_after_minutes'])
        request['timeValue'] = deadline.isoformat(timespec='seconds')
    body = json.dumps(request).encode('utf-8')
    result = dict(category='invalid_response', http_status=None, ms=0.0, bytes=0,
                  scene=scene, candidates=0)
    if 'case_id' in scenario:
        identifier = scenario['case_id']
        allowed = {'near'} | {s + ':' + d for s in SCENES - {'near_deadline'}
                              for d in ('forward', 'reverse')}
        if not isinstance(identifier, str) or identifier not in allowed:
            raise ValueError('unsupported case identifier')
        result['case_id'] = identifier
    connection = None
    started = time.monotonic()
    try:
        connection = loopback_client(port, HTTP_TIMEOUT_SECONDS)
        connection.request('POST', '/api/v1/route-queries', body, {'Content-Type': 'application/json'})
        response = connection.getresponse()
        result['http_status'] = response.status
        expected_length = response.length
        chunks = []
        while not response.isclosed() and result['bytes'] <= MAX_RESPONSE_BYTES:
            chunk = response.read1(min(65536, MAX_RESPONSE_BYTES + 1 - result['bytes']))
            if not chunk:
                break
            chunks.append(chunk)
            result['bytes'] += len(chunk)
        result['ms'] = (time.monotonic() - started) * 1000.0
        raw = b''.join(chunks)
        complete = expected_length is None or expected_length == result['bytes']
        if len(raw) <= MAX_RESPONSE_BYTES and complete:
            try:
                payload = json.loads(raw)
                category, candidates = _classify(response, payload, version, scenario, request)
                if category == 'ok' and 'case_id' in result:
                    result['route_sha256'] = _route_sha256(payload)
                result['category'], result['candidates'] = category, candidates
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
                pass
    except (socket.timeout, TimeoutError):
        result['category'] = 'timeout'
        result['ms'] = (time.monotonic() - started) * 1000.0
    except (OSError, http.client.HTTPException):
        result['category'] = 'transport_error'
        result['ms'] = (time.monotonic() - started) * 1000.0
    finally:
        if connection is not None:
            connection.close()
    return result


def _route_sha256(payload):
    """Hash only validated route fields, preserving candidate and leg order.

    Timestamps represent instants, not serializer spellings. Realtime metadata,
    labels, warnings, probabilities and request identifiers are deliberately absent.
    """
    def stamp(value):
        return _timestamp(value).astimezone(timezone.utc).isoformat(timespec='microseconds')

    journeys = []
    for journey in payload['journeys']:
        summary = journey['summary']
        journeys.append(dict(
            id=journey['journey_id'],
            depart_at=stamp(summary['depart_at']), arrive_at=stamp(summary['arrive_at']),
            total_minutes=summary['total_minutes'],
            legs=[dict(mode=leg['mode'], origin=leg['from']['node_id'],
                       destination=leg['to']['node_id'], line_id=leg.get('line_id'),
                       start_at=stamp(leg['start_at']), end_at=stamp(leg['end_at']),
                       minutes=leg['minutes']) for leg in journey['legs']]))
    canonical = dict(best_journey_id=payload['best_journey_id'], journeys=journeys)
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()


def _classify(response, payload, version, scenario, request):
    if response.status != 200:
        if (not isinstance(payload, dict) or payload.get('status') != 'ERROR'
                or not isinstance(payload.get('code'), str)
                or not isinstance(payload.get('message'), str) or not payload['message'].strip()
                or not isinstance(payload.get('requestId'), str) or not payload['requestId'].strip()
                or not isinstance(payload.get('error'), dict)
                or payload['error'].get('code') != payload['code']
                or payload['error'].get('message') != payload['message']):
            return 'invalid_response', 0
        categories = {(503, 'PLANNER_BUSY'): 'busy',
                      (503, 'PLANNER_UNAVAILABLE'): 'unavailable',
                      (503, 'PLANNER_INTERRUPTED'): 'interrupted',
                      (504, 'PLANNER_TIMEOUT'): 'timeout',
                      (502, 'PLANNER_INVALID_RESPONSE'): 'planner_error',
                      (400, 'INVALID_INPUT'): 'invalid_input'}
        return categories.get((response.status, payload['code']), 'http_error'), 0
    if (response.getheader('X-Planner-Backend') != 'cpp'
            or response.getheader('X-Graph-Version') != version
            or not isinstance(payload, dict) or payload.get('graphVersion') != version):
        return 'invalid_response', 0
    if payload.get('status') == 'NO_ROUTE':
        if (payload.get('journeys') != [] or payload.get('best_journey_id') is not None
                or not isinstance(payload.get('error'), dict)):
            return 'invalid_response', 0
        code = payload['error'].get('code')
        if code not in ('DEADLINE_INFEASIBLE', 'NO_EDGE'):
            return 'invalid_response', 0
        if scenario['scene'] != 'near_deadline':
            return 'unexpected_no_route', 0
        if code != 'DEADLINE_INFEASIBLE' or request['timeMode'] != 'arrive_by':
            return 'invalid_response', 0
        partial = payload.get('fastest_partial')
        if (not isinstance(partial, dict) or partial.get('is_best') is not False
                or partial.get('label') != 'fastest'
                or not _valid_journey(partial, request, partial=True)
                or _timestamp(partial['summary']['arrive_at']) <= _timestamp(request['timeValue'])):
            return 'invalid_response', 0
        return 'infeasible', 0
    if payload.get('status') != 'OK' or payload.get('error') is not None:
        return 'invalid_response', 0
    journeys = payload.get('journeys')
    if not isinstance(journeys, list) or not journeys:
        return 'invalid_response', 0
    ids = []
    for journey in journeys:
        identifier = journey['journey_id']
        if not isinstance(identifier, str) or not identifier or identifier in ids:
            return 'invalid_response', 0
        ids.append(identifier)
        if not _valid_journey(journey, request):
            return 'invalid_response', 0
    best = payload.get('best_journey_id')
    if best not in ids or any(j['is_best'] is not (j['journey_id'] == best) for j in journeys):
        return 'invalid_response', 0
    if scenario['min_candidates'] > 1:
        routes = {tuple((leg['mode'], leg['from']['node_id'], leg['to']['node_id'],
                         leg.get('line_id'), leg['start_at'], leg['end_at']) for leg in j['legs'])
                  for j in journeys}
        if len(routes) < scenario['min_candidates']:
            return 'candidate_shortfall', len(routes)
    return 'ok', len(journeys)


def _timestamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError('timestamp requires offset')
    return stamp


def _valid_journey(journey, request, partial=False):
    if not isinstance(journey.get('journey_id'), str) or not journey['journey_id']:
        return False
    summary = journey['summary']
    minutes = summary['total_minutes']
    depart, arrive = _timestamp(summary['depart_at']), _timestamp(summary['arrive_at'])
    if type(minutes) is not int or minutes <= 0 or arrive - depart != timedelta(minutes=minutes):
        return False
    legs = journey['legs']
    if not isinstance(legs, list) or not legs:
        return False
    previous = request['originId']
    cursor = depart
    for leg in legs:
        if leg['mode'] not in ('walk', 'wait', 'campus_bus') or leg['from']['node_id'] != previous:
            return False
        start, end = _timestamp(leg['start_at']), _timestamp(leg['end_at'])
        duration = leg['minutes']
        if (type(duration) is not int or duration < 0 or start != cursor
                or end - start != timedelta(minutes=duration)):
            return False
        previous = leg['to']['node_id']
        cursor = end
    if previous != request['destinationId'] or cursor != arrive:
        return False
    if partial:
        return True
    on_time = journey['on_time']
    if request['timeMode'] == 'depart_now':
        return on_time['level'] == 'unknown' and on_time['probability'] is None
    # v0.2 echoes whole minutes. Keep the original seconds on the wire for Java's time-window check.
    deadline = _timestamp(request['timeValue']).replace(second=0, microsecond=0)
    latest = _timestamp(on_time['latest_depart_at'])
    probability = on_time['probability']
    return (on_time['level'] in ('safe', 'tight', 'late')
            and type(probability) in (int, float) and math.isfinite(probability)
            and 0 <= probability <= 1 and _timestamp(on_time['deadline']) == deadline
            and latest <= deadline and arrive <= deadline)

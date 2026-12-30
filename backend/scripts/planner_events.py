"""Bounded, private 07C execution evidence; never retain untrusted source text."""
from collections import Counter
import re
import os
from pathlib import Path
import stat

from load_driver import plan

HEADER = 'sequence,nanoTime,leaseId,action,occupied,waiting,executing,outcome'
FIELDS = HEADER.split(',')
MAX_EVENTS = 32768
MAX_BYTES = 8 * 1024 * 1024
ACTIONS = {'ADMITTED', 'STARTED', 'FINISHED', 'RELEASED', 'REJECTED'}
TERMINAL = {'success', 'timeout', 'cancelled', 'unavailable', 'invalid_response'}


def invalid():
    # Never interpolate untrusted file content (including paths) into diagnostics.
    raise ValueError('Invalid execution evidence') from None


def validate_events(events):
    if type(events) is not list or len(events) > MAX_EVENTS:
        invalid()
    previous = None
    for sequence, event in enumerate(events, 1):
        if (not isinstance(event, dict) or set(event) != set(FIELDS)
                or any(type(event[key]) is not int for key in
                       ('sequence', 'nanoTime', 'leaseId', 'occupied', 'waiting', 'executing'))
                or event['sequence'] != sequence or not 0 <= event['leaseId'] <= MAX_EVENTS
                or (event['leaseId'] == 0) != (event['action'] == 'REJECTED')
                or not -(2**63) <= event['nanoTime'] < 2**63
                or (previous is not None and event['nanoTime'] < previous)
                or type(event['action']) is not str or event['action'] not in ACTIONS
                or type(event['outcome']) is not str or event['outcome'] not in TERMINAL | {'pending', 'busy'}
                or any(not 0 <= event[key] <= limit for key, limit in
                       (('occupied', 10), ('waiting', 9), ('executing', 1)))):
            invalid()
        previous = event['nanoTime']


def parse_events(data):
    if (not isinstance(data, bytes) or len(data) > MAX_BYTES or not data.endswith(b'\n')
            or b'\r' in data):
        invalid()
    try:
        lines = data.decode('ascii').split('\n')[:-1]
        if (len(lines) < 2 or lines[0] != HEADER or len(lines) - 2 > MAX_EVENTS
                or lines[-1] != f'END,{len(lines) - 2}'):
            invalid()
        events = []
        for line in lines[1:-1]:
            values = line.split(',')
            if len(values) != 8:
                invalid()
            for index in (0, 1, 2, 4, 5, 6):
                if not re.fullmatch(r'-?[0-9]{1,19}' if index == 1 else r'[0-9]{1,19}', values[index]):
                    invalid()
                values[index] = int(values[index])
            events.append(dict(zip(FIELDS, values)))
        validate_events(events)
        return events
    except (UnicodeError, ValueError, TypeError):
        invalid()


def _read_owned(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES
                    or info.st_nlink != 1 or info.st_uid != os.geteuid()):
                invalid()
            data = stream.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                invalid()
            return data
    except (OSError, ValueError):
        invalid()


def collect_events(scratch):
    """A complete-looking CSV alone cannot prove its close succeeded in budget."""
    events = parse_events(_read_owned(Path(scratch, 'planner-events.csv')))
    log = _read_owned(Path(scratch, 'server.log'))
    marker = b'WUT_PLANNER_EVIDENCE_OK,'
    expected = marker + str(len(events)).encode('ascii') + b'\n'
    if log.count(marker) != 1 or b'\n' + expected not in b'\n' + log:
        invalid()
    # The acknowledgement can reach fd 1 before finish() detects a timeout or
    # interrupt. Only the close caller logs this line after finish() returns.
    # The controlled JVM runs with the default six-second shutdown budget.
    if log.count(b'planner lifecycle=CLOSED close_ms=') != 1:
        invalid()
    closed = re.search(rb'\.PlannerCli +: planner lifecycle=CLOSED close_ms=(0|[1-9][0-9]{0,3})\n',
                       log[log.index(expected) + len(expected):])
    if closed is None or int(closed[1]) >= 6000:
        invalid()
    return events


def http_outcome(result):
    outcomes = {('ok', 200): 'success', ('infeasible', 200): 'success',
                ('unexpected_no_route', 200): 'success', ('busy', 503): 'busy',
                ('unavailable', 503): 'unavailable', ('planner_error', 502): 'invalid_response',
                ('timeout', 504): 'timeout', ('interrupted', 503): 'cancelled'}
    status = result.get('http_status')
    if type(status) is not int:
        invalid()
    outcome = outcomes.get((result.get('category'), status))
    if outcome is None:
        invalid()
    return outcome


def replay(events, rounds, observation=None):
    """Partition by admission/rejection count, follow each lease until release.

    A round's last admission is not its end: asynchronous terminal/release events
    still belong to that round. No cross-process clock alignment is used.
    """
    summaries = []
    try:
        validate_events(events)
        observation_index = None
        if observation is not None:
            fault_indices = [i for i, row in enumerate(rounds) if row.get('phase') == 'fault_recovery']
            if len(fault_indices) != 1 or http_outcome(observation) not in ('success', 'unavailable', 'invalid_response'):
                invalid()
            observation_index = fault_indices[0]
            rounds = list(rounds)
            rounds.insert(observation_index, {'results': [observation]})
        elif any(row.get('phase') == 'fault_recovery' for row in rounds):
            invalid()
        expected = [Counter(http_outcome(result) for result in row['results']) for row in rounds]
        sizes = [sum(counts.values()) for counts in expected]
        if not sizes or any(size == 0 for size in sizes):
            invalid()
        summaries = [dict(peaks=dict(occupied=0, waiting=0, executing=0), final_zero=False,
                          requests=0, outcomes={}) for _ in rounds]
        active, queue, completed = {}, [], [Counter() for _ in rounds]
        runner, immediate, next_id, position = None, None, 1, 0
        for event in events:
            ident, action, outcome = (event[key] for key in ('leaseId', 'action', 'outcome'))
            if immediate is not None and (action, ident) != ('STARTED', immediate):
                invalid()
            if action in ('ADMITTED', 'REJECTED'):
                while position < len(sizes) and summaries[position]['requests'] == sizes[position]:
                    position += 1
                if position == len(sizes):
                    invalid()
                # A previous round must have actually drained, not merely returned HTTP.
                if any(lease['round'] != position for lease in active.values()):
                    invalid()
                owner = position
                summaries[owner]['requests'] += 1
                if action == 'REJECTED':
                    if outcome not in ('busy', 'unavailable') or (outcome == 'busy' and len(active) != 10):
                        invalid()
                    completed[owner][outcome] += 1
                else:
                    if ident != next_id or outcome != 'pending' or len(active) >= 10:
                        invalid()
                    next_id += 1
                    running = runner is None and not queue
                    active[ident] = dict(round=owner, running=running, started=False, outcome=None)
                    if running:
                        runner, immediate = ident, ident
                    else:
                        queue.append(ident)
            else:
                lease = active.get(ident)
                if lease is None:
                    invalid()
                owner = lease['round']
                if action == 'STARTED':
                    if outcome != 'pending' or lease['started'] or lease['outcome'] is not None:
                        invalid()
                    if not lease['running']:
                        if runner is not None or not queue or queue[0] != ident:
                            invalid()
                        queue.pop(0)
                        runner = ident
                        lease['running'] = True
                    lease['started'] = True
                    immediate = None
                elif action == 'FINISHED':
                    if (outcome not in TERMINAL or lease['outcome'] is not None
                            or (outcome == 'success' and not lease['started'])):
                        invalid()
                    lease['outcome'] = outcome
                elif action == 'RELEASED':
                    if lease['outcome'] is None or outcome != lease['outcome']:
                        invalid()
                    completed[owner][outcome] += 1
                    if lease['running']:
                        runner = None
                    else:
                        queue.remove(ident)
                    del active[ident]
            counts = dict(occupied=len(active), waiting=len(queue), executing=int(runner is not None))
            if any(event[key] != value for key, value in counts.items()):
                invalid()
            for key, value in counts.items():
                summaries[owner]['peaks'][key] = max(summaries[owner]['peaks'][key], value)
            if (summaries[owner]['requests'] == sizes[owner]
                    and not any(lease['round'] == owner for lease in active.values())):
                summaries[owner]['final_zero'] = not active
        if active or immediate is not None:
            invalid()
        for index, summary in enumerate(summaries):
            summary['outcomes'] = dict(completed[index])
            if (summary['requests'] != sizes[index] or not summary['final_zero']
                    or completed[index] != expected[index]):
                invalid()
        result = dict(status='pass', rounds=summaries)
        if observation_index is not None:
            result['observation'] = summaries.pop(observation_index)
        return result
    except (ValueError, TypeError, KeyError, AttributeError):
        return dict(status='fail', rounds=[], reason='Invalid execution evidence')


def evaluate(report):
    """Recompute capabilities and per-round gates; no stored summary is trusted."""
    instances = report.get('instances', [])
    has_raw = (isinstance(instances, list) and any(
        isinstance(item, dict) and 'execution_events' in item for item in instances))
    if 'execution_events' not in report and not has_raw:
        return dict(status='not_established', rounds={}, observations={})
    failed = dict(status='fail', rounds={}, observations={})
    try:
        if report.get('execution_events') is not True or report.get('readiness') != 'passive':
            return failed
        groups = plan(report.get('profile'))
        if (not isinstance(instances, list) or len(instances) != len(groups)
                or len(report['rounds']) != sum(len(group) for group in groups)):
            return failed
        result = dict(status='pass', rounds={}, observations={})
        offset = 0
        for number, phases in enumerate(groups, 1):
            instance = instances[number - 1]
            rows = report['rounds'][offset:offset + len(phases)]
            if type(instance['number']) is not int or instance['number'] != number:
                return failed
            for row, (phase, count, rate) in zip(rows, phases):
                if (type(row.get('instance')) is not int or row['instance'] != number
                        or row['phase'] != phase or len(row['results']) != count
                        or row.get('rate') != rate
                        or row['concurrency'] != (1 if rate else count)):
                    return failed
            observation = instance.get('after_idle_crash')
            replayed = replay(instance['execution_events'], rows, observation)
            if replayed['status'] != 'pass':
                return failed
            for index, summary in enumerate(replayed['rounds'], offset):
                result['rounds'][index] = summary
            if 'observation' in replayed:
                result['observations'][str(number)] = replayed['observation']
            offset += len(phases)
        return result
    except (ValueError, TypeError, KeyError, AttributeError):
        return failed

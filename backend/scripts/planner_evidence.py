"""Pure functions for evaluating sanitized planner evidence."""
import copy
import html
import json
import math
import re
import statistics
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction

from load_driver import plan
from planner_events import evaluate as evaluate_execution_events
from planner_scenarios import multi_candidate_deadline


def summarize(samples):
    groups = {}
    for category, milliseconds in samples:
        groups.setdefault(category, []).append(milliseconds)
    result = {}
    for category, values in groups.items():
        values.sort()
        result[category] = {'count': len(values), 'p50_ms': values[math.ceil(len(values) * .50) - 1],
                            'p95_ms': values[math.ceil(len(values) * .95) - 1],
                            'p99_ms': values[math.ceil(len(values) * .99) - 1], 'max_ms': values[-1]}
    return result


def throughput(windows):
    if not windows or any(not _number(successes) or not _number(duration, positive=True)
                          for successes, duration in windows):
        return None
    return float(sum(Fraction(str(successes)) for successes, _ in windows)
                 / sum(Fraction(str(duration)) for _, duration in windows))


def compare(baseline, current, direction, warning, failure):
    if not _number(baseline, positive=True) or not _number(current) or direction not in ('increase', 'decrease'):
        return 'unverifiable'
    old, new = Decimal(str(baseline)), Decimal(str(current))
    delta = ((new - old) if direction == 'increase' else (old - new)) * 100 / old
    return 'fail' if delta >= Decimal(str(failure)) else 'warning' if delta >= Decimal(str(warning)) else 'pass'


def _number(value, positive=False):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and (value > 0 if positive else value >= 0))


def _distribution(values):
    values = [value for value in values if _number(value)]
    empty = dict.fromkeys(('p50_ms', 'p95_ms', 'p99_ms', 'max_ms'))
    return summarize([('value', value) for value in values]).get('value', {'count': 0, **empty})


def _group(rounds):
    results = [result for round_ in rounds for result in round_.get('results', [])]
    categories = {}
    for category in dict.fromkeys(['ok', 'busy', 'timeout', 'error', 'infeasible']
                                  + [r.get('category', 'unknown') for r in results]):
        selected = [r for r in results if r.get('category', 'unknown') == category]
        distribution = _distribution([r.get('ms') for r in selected])
        categories[category] = {**distribution, 'latency_sample_count': distribution['count'],
                                'count': len(selected), 'small_sample': 0 < distribution['count'] < 20}
    windows = [(sum(r.get('category') == 'ok' for r in round_.get('results', [])),
                round_.get('duration_s')) for round_ in rounds]
    valid_windows = all(_number(duration, positive=True) for _, duration in windows)
    sizes = [r['bytes'] for r in results if _number(r.get('bytes'))]
    return {'sample_count': len(results), 'round_count': len(rounds), 'categories': categories,
            'duration_s': sum(duration for _, duration in windows) if valid_windows else None,
            'effective_throughput_rps': throughput(windows) if valid_windows else None,
            'response_bytes': {'count': len(sizes), 'total': sum(sizes) if sizes else None,
                               'median': statistics.median(sizes) if sizes else None,
                               'max': max(sizes) if sizes else None}}


def _requirements(profile):
    repetitions = 20 if profile == 'full' else 3
    expected = {('cold', 1): (5 if profile == 'full' else 1, 1), ('first', 10): (1, 10),
                ('recovery', 1): (3, 1), ('steady', 1): (1, 1500 if profile == 'full' else 150),
                ('near', 1): (1, 1), ('fault_recovery', 1): (1, 1)}
    expected.update({('burst', c): (repetitions, c) for c in (1, 5, 10, 20, 50, 100)})
    if profile == 'full':
        expected[('soak', 1)] = (1, 1800)
    return expected


def _resource_trends(observations):
    groups = {}
    for observation in observations:
        name = f"{observation['phase']}/{observation['concurrency']}"
        groups.setdefault(name, []).append(observation['rss_median_second_half_kib'])
    trends = {}
    for name, values in groups.items():
        observed = [value for value in values if value is not None]
        first, last = (observed[0], observed[-1]) if observed else (None, None)
        trends[name] = {'observed_rounds': len(observed), 'missing_rounds': len(values) - len(observed),
                        'first_kib': first, 'last_kib': last,
                        'min_kib': min(observed) if observed else None,
                        'max_kib': max(observed) if observed else None,
                        'change_percent': (last - first) * 100 / first if first else None,
                        'status': 'observed' if len(observed) == len(values) else 'unverifiable'}
    return trends


def _environment_identity(environment):
    tools = environment.get('tools') if isinstance(environment, dict) else None
    if not isinstance(tools, dict) or not tools:
        return False
    digests = [environment.get('planner_sha256'), environment.get('graph_sha256'), *tools.values()]
    return all(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) for value in digests)


def fixed_deadline(value, started):
    """Return a canonical Beijing minute 2–72h after an offset ISO start, or None.

    Validation uses persisted timestamps, never the analysis machine's clock.
    """
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::00)?\+08:00', value):
        return None
    try:
        deadline = datetime.fromisoformat(value)
        started = datetime.fromisoformat(started)
        if started.utcoffset() is None or not timedelta(hours=2) <= deadline - started <= timedelta(hours=72):
            return None
        return deadline.isoformat(timespec='seconds')
    except (TypeError, ValueError, OverflowError):
        return None


def _fixed_deadline(report):
    return fixed_deadline(report.get('fixed_arrival'), report.get('started'))


def _fixed_cases(report):
    """Replay the driver's fresh-instance phase indices and exact planned cases."""
    if _fixed_deadline(report) is None:
        return ['Cannot replay cases without a valid fixed_arrival.']
    try:
        # Kept lazy so default dynamic analysis does not depend on this generator.
        from planner_scenarios import fixed_scenarios
        expected, requests = [], {}
        for phases in plan(report.get('profile')):
            for index, (phase, count, rate) in enumerate(phases):
                cases = fixed_scenarios(report['environment']['graph_version'],
                                        20261227 + index, count, phase, report['fixed_arrival'])
                if phase != 'near':
                    requests.update({c['case_id']: (c['originId'], c['destinationId']) for c in cases})
                expected.append((phase, count if phase == 'burst' else 10 if phase == 'first' else 1,
                                 rate, Counter((c['case_id'], c['scene']) for c in cases)))
        rounds = report.get('rounds', [])
        reasons = []
        if len(rounds) != len(expected):
            reasons.append('Fixed rounds do not match the driver plan length.')
        for index, (row, (phase, concurrency, rate, cases)) in enumerate(zip(rounds, expected)):
            observed = Counter((r.get('case_id'), r.get('scene')) for r in row.get('results', []))
            if ((row.get('phase'), row.get('concurrency'), row.get('rate')) != (phase, concurrency, rate)
                    or any(not isinstance(ident, str) or not ident for ident, _ in observed)
                    or observed != cases):
                reasons.append(f'Fixed round {index}: planned load or case_id/scene multiset differs.')
        successes, request_successes = {}, {}
        for row in rounds:
            if (row.get('phase') == 'burst' and row.get('concurrency') in (20, 50, 100)
                    and not any(r.get('category') == 'ok' for r in row.get('results', []))):
                reasons.append('Fixed overload round requires at least one successful sample.')
            for result in row.get('results', []):
                if result.get('category') != 'ok':
                    continue
                count = result.get('candidates')
                minimum = 2 if result.get('scene') == 'multi_candidate' else 1
                if type(count) is not int or count < minimum:
                    reasons.append('Fixed success requires integer candidates >= scene minimum.')
                digest = result.get('route_sha256')
                if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
                    reasons.append('Fixed success lacks a valid route_sha256.')
                ident = result.get('case_id')
                outcome = (digest, result.get('candidates'))
                if ident in successes and successes[ident] != outcome:
                    reasons.append('Fixed successful route/candidate count is unstable for case_id.')
                successes[ident] = outcome
                # Different scene labels can describe the same fixed request.
                # Keep the endpoint identity ephemeral, never in persisted evidence.
                request = requests.get(ident)
                if request is not None:
                    if request in request_successes and request_successes[request] != outcome:
                        reasons.append('Fixed successful route/candidate count is unstable for actual request.')
                    request_successes[request] = outcome
        return reasons
    except (ImportError, KeyError, TypeError, ValueError, AttributeError):
        return ['Fixed cases cannot be replayed from graph version and driver plan.']


def _passive_observations(report):
    """Reject incomplete lifecycle evidence even when caller check flags are true."""
    reasons = []
    instances = report.get('instances')
    expected = len(plan(report.get('profile')))
    if (not isinstance(instances, list) or len(instances) != expected
            or any(not isinstance(item, dict) for item in instances)
            or [item.get('number') for item in instances] != list(range(1, expected + 1))):
        return ['Missing or invalid passive instance observations.']

    environment = report.get('environment')
    version = environment.get('graph_version') if isinstance(environment, dict) else None

    def ready(health):
        return (isinstance(health, dict)
                and all(health.get(key) is True for key in ('applicationLive', 'dataReady', 'plannerReady'))
                and health.get('graphVersion') == version
                and health.get('graphVersion') in ('campus-mm-0.5', 'campus-mm-0.6')
                and health.get('mode') == 'persistent' and health.get('state') == 'READY'
                and type(health.get('handshakeMs')) is int and health['handshakeMs'] >= 0)

    def measurement(value):
        try:
            return _number(value)
        except OverflowError:
            return False

    def integer(value, positive=False):
        return type(value) is int and (value > 0 if positive else value >= 0)

    def process(proc):
        return (isinstance(proc, dict)
                and all(integer(proc.get(key), positive=True)
                        for key in ('pid', 'session', 'start_ticks', 'rss_kib', 'hwm_kib', 'threads'))
                and all(integer(proc.get(key)) for key in ('ppid', 'fds'))
                and measurement(proc.get('cpu_s')) and proc['hwm_kib'] >= proc['rss_kib'])

    def sample_resources(sample):
        if not isinstance(sample, dict):
            return False
        java, planners = sample.get('java'), sample.get('planners')
        if (not process(java) or not isinstance(planners, list) or len(planners) > 1
                or any(not process(proc) for proc in planners)
                or sample.get('planner_discovery_complete') is not True):
            return False
        for name, keys in (('temp', ('bytes', 'files')),
                           ('headroom', ('mem_available_kib', 'scratch_free_bytes'))):
            values = sample.get(name)
            if not isinstance(values, dict) or not all(integer(values.get(key)) for key in keys):
                return False
        # Sampler cannot form a paired RSS before any planner exists. Its
        # aggregate complete/planner_cpu_s may also be false/None during startup.
        return ('rss_total_kib' in sample and sample['rss_total_kib'] is None if not planners else
                integer(sample.get('rss_total_kib'), positive=True)
                and sample['rss_total_kib'] == java['rss_kib'] + sum(p['rss_kib'] for p in planners))

    def continuous(previous, current):
        def identity(proc):
            return proc['pid'], proc['start_ticks']
        # The worker can appear after JVM startup, but cannot vanish or change before READY.
        return (previous['time_s'] < current['time_s']
                and identity(previous['java']) == identity(current['java'])
                and (not previous['planners'] or (current['planners'] and
                     identity(previous['planners'][0]) == identity(current['planners'][0]))))

    for index, item in enumerate(instances):
        times = (item.get('listen_ms'), item.get('planner_ready_ms'))
        startup = item.get('startup', {})
        samples = startup.get('samples', []) if isinstance(startup, dict) else []
        if (not all(_number(value) for value in times) or times[1] < times[0]
                or not ready(item.get('readiness'))):
            reasons.append('Missing or inconsistent passive readiness observation.')
        if (not isinstance(startup, dict) or startup.get('periodic_failed') is not False
                or not isinstance(samples, list) or len(samples) < 2
                or any(not sample_resources(s) or not measurement(s.get('time_s')) for s in samples)
                or len(samples[-1]['planners']) != 1
                or any(not continuous(a, b) for a, b in zip(samples, samples[1:]))):
            reasons.append('Missing passive startup resource samples.')
        if index < expected - 1:
            directory = item.get('directory_ms')
            if (not _number(directory) or not all(_number(t) for t in times)
                    or not times[0] <= directory <= times[1]):
                reasons.append('Missing or inconsistent independent directory observation.')
    last = instances[-1]
    crash = last.get('after_idle_crash', {})
    if (not ready(last.get('recovery_readiness')) or not isinstance(crash, dict)
            or (crash.get('category'), crash.get('http_status')) not in (
                ('ok', 200), ('unavailable', 503), ('planner_error', 502))):
        reasons.append('Missing or inconsistent passive crash/recovery observation.')
    return reasons


def finalize(report, baseline=None):
    """Add summaries and independent absolute/relative decisions in place.

    ``absolute.passed`` evaluates this run. With a baseline, top-level ``passed``
    also requires a comparable non-blocking comparison (warnings do not block).
    Without a baseline, only absolute gates decide passed; relative stays unknown.
    Environment must identify tool/script, planner/program/C++ and graph/map.
    Checks are caller-owned
    process/fault/resource assertions; statistical evidence cannot replace them.
    Only burst success samples contribute to ready-state latency gates.
    """
    failures, missing = [], []
    execution = evaluate_execution_events(report)
    if execution['status'] == 'fail':
        failures.append('Execution event evidence is missing or inconsistent; no inferred admission for HTTP short-circuits.')
    if 'fixed_arrival' in report and _fixed_deadline(report) is None:
        missing.append('Invalid fixed_arrival: require an explicit Beijing minute 2–72 hours after started.')
    if 'fixed_arrival' in report:
        missing.extend(_fixed_cases(report))
    elif any('case_id' in result or 'route_sha256' in result
             for row in report.get('rounds', []) for result in row.get('results', [])):
        missing.append('Fixed sample markers require a top-level fixed_arrival; cannot downgrade to dynamic.')
    if report.get('profile') not in ('quick', 'full'):
        missing.append('Unknown profile.')
    environment = report.get('environment')
    if not _environment_identity(environment):
        missing.append('Missing stable tool, planner/program or graph/map identity in environment.')
    checks = report.get('checks', {})
    if not isinstance(checks, dict) or not checks:
        missing.append('No process/fault/resource checks supplied.')
        checks = {}
    required = {'crash_detected', 'unchanged'}
    passive = report.get('readiness') == 'passive'
    instances = report.get('instances')
    instances = [item for item in instances if isinstance(item, dict)] if isinstance(instances, list) else []
    if 'readiness' in report and not passive:
        missing.append('Unknown readiness protocol.')
    if not passive and (any(key.startswith(('passive_ready_', 'startup_worker_', 'crash_old_', 'crash_new_', 'crash_query_'))
                            for key in checks)
                        or any(isinstance(item, dict) and 'readiness' in item
                               for item in instances)):
        missing.append('Passive observations require an explicit passive readiness protocol.')
    if passive:
        missing.extend(_passive_observations(report))
        required.update(('crash_old_exited', 'crash_new_ready', 'crash_query_success'))
    # Mirror the driver's fresh-instance numbering and per-instance phase index.
    # These observations do not replace the separate controlled Java capacity test.
    for number, phases in enumerate(plan(report.get('profile')), 1):
        if passive:
            required.update((f'passive_ready_{number}', f'startup_worker_{number}'))
        required.update((f'exit_{number}', f'startup_periodic_{number}',
                         f'graceful_{number}', f'cleanup_{number}'))
        for index, (phase, _, rate) in enumerate(phases):
            required.update((f'worker_{number}_{index}', f'periodic_{number}_{index}'))
            if phase == 'cold':
                required.add(f'directory_{number}')
            if phase in ('burst', 'steady', 'soak', 'recovery'):
                required.add(f'sampling_{number}_{index}')
            if phase in ('first', 'steady', 'soak', 'fault_recovery'):
                required.add(f'memory_{number}_{phase}')
            if rate:
                required.add(f'schedule_{number}_{index}')
    for name in sorted(required - checks.keys()):
        missing.append('Missing run check: ' + name)
    for name, value in checks.items():
        if value is False:
            failures.append('Check failed: ' + name)
        elif value is not True:
            missing.append('Check unverifiable: ' + name)
    expected = _requirements(report.get('profile'))
    phases, grouped, round_summaries, failed_results, rss = {}, {}, [], [], []
    last_burst, recovered_levels, recovery_positions, burst_positions = None, [], {}, {}
    for index, round_ in enumerate(report.get('rounds', [])):
        phase, concurrency = round_.get('phase'), round_.get('concurrency')
        key = (phase, concurrency)
        label = f'Round {index} ({phase}/{concurrency})'
        if type(concurrency) is not int or key not in expected:
            missing.append(label + ': unexpected phase/concurrency.')
        if phase == 'burst':
            last_burst = concurrency
            burst_positions.setdefault(concurrency, []).append(index)
        elif phase == 'recovery':
            recovered_levels.append(last_burst)
            recovery_positions.setdefault(last_burst, []).append(index)
        grouped.setdefault(key, []).append(round_)
        if not _number(round_.get('duration_s'), positive=True):
            missing.append(label + ': missing/invalid load window.')
        rate = 5 if phase == 'steady' else 1 if phase == 'soak' else None
        if rate is not None:
            if round_.get('rate') != rate:
                missing.append(label + ': unexpected request initiation rate.')
            count = expected.get(key, (0, 0))[1]
            # First-to-last initiation span at the fixed rate; completion may
            # extend this window. The caller owns actual monotonic scheduling.
            if _number(round_.get('duration_s')) and round_['duration_s'] < (count - 1) / rate:
                missing.append(label + ': load window is shorter than the fixed-rate workload.')
        if phase == 'cold' and not _number(round_.get('listen_ms')):
            missing.append(label + ': missing/invalid listen_ms.')
        memory = round_.get('resources', {}).get('rss_median_second_half_kib')
        if not _number(memory, positive=True):
            missing.append(label + ': missing/invalid RSS observation.')
            memory = None
        rss.append({'index': index, 'phase': phase, 'concurrency': concurrency,
                    'rss_median_second_half_kib': memory})
        results = round_.get('results', [])
        for result_index, result in enumerate(results):
            category = result.get('category')
            allowed = {'infeasible'} if phase == 'near' else {'ok', 'busy'} if (
                phase == 'burst' and type(concurrency) is int and concurrency > 10) else {'ok'}
            invalid = category not in allowed
            if category == 'busy' and _number(result.get('ms')) and result['ms'] > 500:
                invalid = True
            if invalid:
                failures.append(f'{label}: result {result_index} failed ({category}).')
                failed_results.append({'round': index, 'result': result_index, 'category': category,
                                       'ms': result.get('ms')})
            if not all(_number(result.get(field)) for field in ('ms', 'bytes', 'candidates')):
                missing.append(f'{label}: result {result_index} missing/invalid measurements.')
            if not isinstance(result.get('scene'), str) or not result['scene']:
                missing.append(f'{label}: result {result_index} missing scene.')
        summary = {'index': index, 'phase': phase, 'concurrency': concurrency, 'rate': rate,
                   **_group([round_]), 'resources': {'rss_median_second_half_kib': memory}}
        if index in execution['rounds']:
            summary['execution_events'] = execution['rounds'][index]
        if phase == 'cold':
            summary['listen_ms'] = round_.get('listen_ms')
        round_['summary'] = summary
        round_summaries.append(summary)
        phases.setdefault(phase, {}).setdefault(str(concurrency), []).append(round_)
    if sorted(level for level in recovered_levels if type(level) is int) != [20, 50, 100]:
        missing.append('Recovery must follow each overload level (20, 50, 100), once per level.')
    for level in (20, 50, 100):
        positions, recoveries = burst_positions.get(level, []), recovery_positions.get(level, [])
        if positions and len(recoveries) == 1:
            last = max(positions)
            next_burst = min((i for other, indices in burst_positions.items() if other != level
                              for i in indices if i > last), default=len(report['rounds']))
            if not last < recoveries[0] < next_burst:
                missing.append(f'Recovery/{level} must follow its final burst round before the next level.')
    coverage = {}
    for (phase, concurrency), (count, sample_count) in expected.items():
        rounds = grouped.get((phase, concurrency), [])
        complete = len(rounds) == count and all(len(r.get('results', [])) == sample_count for r in rounds)
        if not complete:
            missing.append(f'{phase}/{concurrency}: expected {count} rounds, {sample_count} samples each.')
        coverage[f'{phase}/{concurrency}'] = {'status': 'pass' if complete else 'unverifiable',
                                             'expected_rounds': count, 'actual_rounds': len(rounds),
                                             'samples_per_round': sample_count}
    if ('soak', 1) not in grouped and report.get('profile') == 'quick':
        coverage['soak/1'] = {'status': 'not_executed', 'required': False}
    phase_summaries = {phase: {concurrency: {**_group(rounds),
                                           'rounds': [r['summary'] for r in rounds]}
                                for concurrency, rounds in levels.items()}
                       for phase, levels in phases.items()}
    for concurrency, limit in (('1', 200), ('10', 1000)):
        p95 = phase_summaries.get('burst', {}).get(concurrency, {}).get('categories', {}).get('ok', {}).get('p95_ms')
        if p95 is not None and p95 > limit:
            failures.append(f'burst/{concurrency}: success P95 exceeds {limit} ms.')
    cold = grouped.get(('cold', 1), [])
    steady = grouped.get(('steady', 1), [])
    steady_rss = [r.get('resources', {}).get('rss_median_second_half_kib') for r in steady]
    report['summary'] = {'execution_events': {'status': execution['status'],
                                              'after_idle_crash': execution['observations']},
                         'phases': phase_summaries, 'rounds': round_summaries, 'coverage': coverage,
                         'failures': failed_results,
                         'cold_start': {'protocol': 'passive' if passive else 'legacy_listener',
                                        'observations': [{key: item.get(key) for key in (
                                            'number', 'listen_ms', 'directory_ms', 'planner_ready_ms', 'readiness')}
                                            for item in instances],
                                        'listen': _distribution([r.get('listen_ms') for r in cold]),
                                        'first_query': _group(cold)['categories'],
                                        'note': 'Listening is not planner readiness.'},
                         'resources': {'rounds': rss, 'trends': _resource_trends(rss),
                                       'steady_rss_median_second_half_kib': (
                                           steady_rss[0] if len(steady_rss) == 1 and _number(steady_rss[0], True) else None),
                                       'note': 'Per-window RSS observations are not proof of leak freedom; see checks.'}}
    status = 'fail' if failures else 'unverifiable' if missing else 'pass'
    report['absolute'] = {'passed': status == 'pass', 'status': status, 'reasons': failures + missing}
    report['relative'] = _relative(report, baseline)
    report['passed'] = report['absolute']['passed'] and (
        baseline is None or report['relative']['status'] in ('pass', 'warning'))
    report['status'] = (status if baseline is None else
                        'fail' if 'fail' in (status, report['relative']['status']) else
                        'unverifiable' if 'unverifiable' in (status, report['relative']['status']) else
                        report['relative']['status'])


def _workload(report):
    # Completion order is not load configuration. Busy responses have no route
    # candidates; compare candidate outcomes only for successful scenes instead.
    rounds = []
    candidates = {}
    for round_ in report['rounds']:
        scenes = sorted(r['scene'] for r in round_['results'])
        near_branches = sorted(r['category'] for r in round_['results']) if round_['phase'] == 'near' else []
        overload = round_['phase'] == 'burst' and round_['concurrency'] > 10
        outcomes = [] if overload else sorted((r['scene'], r['candidates']) for r in round_['results']
                                             if r['category'] == 'ok')
        rounds.append((round_['phase'], round_['concurrency'], scenes, near_branches, outcomes,
                       round_.get('rate')))
        for result in round_['results']:
            if result['category'] == 'ok':
                key = (round_['phase'], round_['concurrency'], result['scene'])
                candidates.setdefault(key, set()).add(result['candidates'])
    return rounds, candidates


def _metrics(report):
    metrics = {}
    for phase in ('burst', 'steady', 'soak'):
        for concurrency, group in report['summary']['phases'].get(phase, {}).items():
            prefix = f'{phase}/{concurrency}/'
            metrics[prefix + 'p95_ms'] = (group['categories']['ok']['p95_ms'], 'increase', 10, 20)
            metrics[prefix + 'effective_throughput_rps'] = (group['effective_throughput_rps'], 'decrease', 10, 20)
    metrics['startup/listen_ms'] = (report['summary']['cold_start']['listen']['p50_ms'], 'increase', 15, 30)
    if report.get('readiness') == 'passive':
        cold_instances = report.get('instances', [])[:-1]
        metrics['startup/planner_ready_ms'] = (
            _distribution([item.get('planner_ready_ms') for item in cold_instances])['p50_ms'], 'increase', 15, 30)
        metrics['startup/handshake_ms'] = (
            _distribution([item.get('readiness', {}).get('handshakeMs') for item in cold_instances])['p50_ms'],
            'increase', 15, 30)
    metrics['steady/rss_kib'] = (report['summary']['resources']['steady_rss_median_second_half_kib'], 'increase', 10, 20)
    return metrics


def _exact_metric(report, name, value):
    if name.endswith('/effective_throughput_rps'):
        phase, concurrency, _ = name.split('/')
        rounds = [r for r in report['rounds'] if r['phase'] == phase and str(r['concurrency']) == concurrency]
        successes = sum(r['category'] == 'ok' for round_ in rounds for r in round_['results'])
        duration = sum(Fraction(str(r['duration_s'])) for r in rounds)
        return Fraction(successes) / duration if duration > 0 else None
    return Fraction(str(value)) if _number(value) else None


def _timetable_window(report):
    # Require an explicit timezone; never infer it from the machine running this
    # analysis. Weekday/weekend and Beijing hour guard time-dependent schedules.
    try:
        started = datetime.fromisoformat(report.get('started'))
        if started.utcoffset() is None:
            return None
        beijing = started.astimezone(timezone(timedelta(hours=8)))
        deadline = multi_candidate_deadline(beijing)
        return (beijing.weekday() >= 5, beijing.hour, (deadline.date() - beijing.date()).days,
                deadline.hour)
    except (TypeError, ValueError, OverflowError):
        return None


def _relative(report, baseline):
    result = {'status': 'unverifiable', 'passed': False, 'reasons': [], 'metrics': {},
              'startup_comparison': {'status': 'unverifiable', 'note': 'No comparable startup baseline.'}}
    if baseline is None:
        result['reasons'].append('No baseline supplied; initial baseline has no relative verdict.')
        return result
    # Recompute from samples, not potentially stale or forged stored verdicts.
    old = copy.deepcopy(baseline)
    finalize(old)
    cross_protocol = report.get('readiness') != old.get('readiness')
    result['startup_comparison'] = {
        'status': 'not_comparable' if cross_protocol else 'same_protocol',
        'note': ('Different readiness protocols: startup, handshake and first-query/first-ten are not '
                 'same-basis comparisons; only ready-state metrics satisfying the existing '
                 'fixed-arrival or dynamic time-window/workload gates are compared.'
                 if cross_protocol else 'Startup metrics use the same readiness protocol; first-query stays separate.')}
    if not report['absolute']['passed'] or not old['absolute']['passed']:
        result['reasons'].append('Current or baseline evidence is failed, incomplete or insufficient.')
    if report.get('profile') != old.get('profile') or report.get('environment') != old.get('environment'):
        result['reasons'].append('Environment/profile differs; not the same comparison object.')
    if 'fixed_arrival' in report or 'fixed_arrival' in old:
        if ('fixed_arrival' not in report or 'fixed_arrival' not in old
                or _fixed_deadline(report) is None or _fixed_deadline(report) != _fixed_deadline(old)):
            result['reasons'].append('Fixed/dynamic mode or absolute fixed_arrival differs; not comparable.')
    else:
        window = _timetable_window(report)
        if window is None or window != _timetable_window(old):
            result['reasons'].append('Missing or different Beijing time window or multi-candidate deadline; '
                                     'timetable comparison is unverifiable.')
    if not result['reasons'] and 'fixed_arrival' in report:
        def successful_cases(item):
            return {r['case_id']: (r['route_sha256'], r['candidates'])
                    for row in item['rounds'] for r in row['results'] if r['category'] == 'ok'}
        current_cases, old_cases = successful_cases(report), successful_cases(old)
        if any(current_cases[key] != old_cases[key] for key in current_cases.keys() & old_cases.keys()):
            result['reasons'].append('Fixed successful route fingerprints or candidate counts differ by case_id.')
    if not result['reasons'] and _workload(report) != _workload(old):
        result['reasons'].append('Load, scenes, candidate outcomes or time-dependent branches differ.')
    if result['reasons']:
        return result
    previous = _metrics(old)
    for name, (current, direction, warning, failure) in _metrics(report).items():
        if cross_protocol and name.startswith('startup/'):
            continue
        value = previous.get(name, (None,))[0]
        old_exact, new_exact = _exact_metric(old, name, value), _exact_metric(report, name, current)
        delta = ((new_exact - old_exact) * 100 / old_exact
                 if old_exact is not None and old_exact > 0 and new_exact is not None else None)
        if delta is not None and direction == 'decrease':
            delta = -delta
        status = ('unverifiable' if delta is None else 'fail' if delta >= failure else
                  'warning' if delta >= warning else 'pass')
        delta = float(delta) if delta is not None else None
        result['metrics'][name] = {'baseline': value, 'current': current, 'direction': direction,
                                   'deterioration_percent': delta, 'warning_percent': warning,
                                   'failure_percent': failure, 'status': status}
    statuses = [metric['status'] for metric in result['metrics'].values()]
    result['status'] = next((status for status in ('fail', 'unverifiable', 'warning') if status in statuses), 'pass')
    result['passed'] = result['status'] == 'pass'
    if result['status'] != 'pass':
        result['reasons'] = [name + ': ' + metric['status'] for name, metric in result['metrics'].items()
                              if metric['status'] != 'pass']
    return result


def _json_safe(value):
    # JSON has no NaN/Infinity. Preserve missing evidence as null, never as zero.
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _table(headers, rows):
    def cell(value):
        if value is None:
            return 'unverifiable'
        return html.escape(str(value))
    return ('<table><thead><tr>' + ''.join('<th>' + cell(header) + '</th>' for header in headers)
            + '</tr></thead><tbody>' + ''.join('<tr>' + ''.join('<td>' + cell(v) + '</td>' for v in row)
                                               + '</tr>' for row in rows) + '</tbody></table>')


def write_report(report, output):
    """Write a finalized report to a JSON Path and its same-stem HTML sibling.

    Both formats are rendered from one JSON-safe snapshot. Nonfinite input
    measurements become null; finalize has already classified them as missing.
    No finalization occurs here, so an existing baseline verdict is not erased.
    """
    snapshot = _json_safe(report)
    serialized = json.dumps(snapshot, ensure_ascii=False, indent=2, allow_nan=False)
    summary = snapshot['summary']
    sections = ['<h2>Time mode</h2>' + _table(
        ['Mode', 'Arrival deadline'],
        [('Fixed' if 'fixed_arrival' in snapshot else 'Dynamic', snapshot.get('fixed_arrival', 'Dynamic'))])
        + '<p>near is a dynamic absolute branch check only; it does not use the fixed arrival deadline.</p>']
    for key, title in (('absolute', 'Absolute'), ('relative', 'Relative')):
        verdict = snapshot[key]
        sections.append('<h2>' + title + '</h2>' + _table(
            ['Status', 'Passed', 'Reasons'],
            [(verdict['status'], verdict['passed'], '; '.join(verdict['reasons']))]))
    environment = snapshot.get('environment')
    sections.append('<h2>Environment</h2>' + _table(
        ['Field', 'Value'], environment.items() if isinstance(environment, dict) else [('missing', environment)]))
    sections.append('<h2>Coverage</h2>' + _table(
        ['Phase/concurrency', 'Status', 'Required rounds', 'Observed rounds', 'Samples/round'],
        [(name, item['status'], item.get('expected_rounds', 'optional'), item.get('actual_rounds', 0),
          item.get('samples_per_round', 'not_executed')) for name, item in summary['coverage'].items()]))
    rows = []
    for phase, levels in summary['phases'].items():
        for concurrency, group in levels.items():
            for category, stats in group['categories'].items():
                rows.append((phase, concurrency, category, stats['count'], stats['p50_ms'], stats['p95_ms'],
                             stats['p99_ms'], stats['max_ms'], group['effective_throughput_rps'],
                             stats['small_sample']))
    sections.append('<h2>Phase results</h2>' + _table(
        ['Phase', 'Concurrency', 'Category', 'Count', 'P50 ms', 'P95 ms', 'P99 ms', 'Max ms',
         'Effective successes/s', 'Small sample'], rows))
    rows = []
    for round_ in summary['rounds']:
        for category, stats in round_['categories'].items():
            rows.append((round_['index'], round_['phase'], round_['concurrency'], round_['sample_count'],
                         round_['duration_s'], round_['rate'], category, stats['count'], stats['p50_ms'], stats['p95_ms'],
                         stats['p99_ms'], stats['max_ms'], round_['effective_throughput_rps']))
    sections.append('<h2>Rounds</h2>' + _table(
        ['Round', 'Phase', 'Concurrency', 'Samples', 'Window s', 'Rate requests/s', 'Category', 'Count', 'P50 ms', 'P95 ms',
         'P99 ms', 'Max ms', 'Effective successes/s'], rows))
    execution = summary.get('execution_events', {'status': 'not_established', 'after_idle_crash': {}})
    event_rows = []
    for row in summary['rounds']:
        item = row.get('execution_events')
        if item:
            event_rows.append((row['index'], row['phase'], item['requests'],
                               *[item['peaks'][key] for key in ('occupied', 'waiting', 'executing')],
                               item['final_zero']))
    for number, item in execution['after_idle_crash'].items():
        event_rows.append((number, 'after_idle_crash', item['requests'],
                           *[item['peaks'][key] for key in ('occupied', 'waiting', 'executing')],
                           item['final_zero']))
    sections.append('<h2>Execution events</h2><p>' + html.escape(execution['status']) + '</p>'
                    + _table(['Round/instance', 'Phase', 'Requests', 'Occupied peak', 'Waiting peak',
                              'Executing peak', 'final_zero'], event_rows)
                    + '<p>Replayed admission evidence; not a substitute for controlled saturation. '
                      'No admission is fabricated for an upstream HTTP short-circuit.</p>')
    cold = summary['cold_start']['listen']
    sections.append('<h2>Cold start</h2><p>Listen time is not planner readiness. '
                    'First-query measurements remain in cold/first phases, never ready-state P95.</p>' + _table(
                        ['Listen samples', 'P50 ms', 'P95 ms', 'P99 ms', 'Max ms'],
                        [(cold['count'], cold['p50_ms'], cold['p95_ms'], cold['p99_ms'], cold['max_ms'])]))
    sections.append('<h2>Resources</h2><p>' + html.escape(summary['resources']['note']) + '</p>' + _table(
        ['Round', 'Phase', 'Concurrency', 'RSS second-half median KiB'],
        [(r['index'], r['phase'], r['concurrency'], r['rss_median_second_half_kib'])
         for r in summary['resources']['rounds']]))
    sections.append('<h3>RSS trends (observations, not leak verdicts)</h3>' + _table(
        ['Phase/concurrency', 'Observed rounds', 'Missing rounds', 'First KiB', 'Last KiB', 'Change %', 'Status'],
        [(name, trend['observed_rounds'], trend['missing_rounds'], trend['first_kib'], trend['last_kib'],
          trend['change_percent'], trend['status']) for name, trend in summary['resources']['trends'].items()]))
    sections.append('<h2>Readiness protocol</h2><p>'
                    + html.escape(summary['cold_start']['protocol']) + '</p>' + _table(
        ['Instance', 'Listen ms', 'Directory ms', 'Planner ready ms', 'Real handshake ms'],
        [(item.get('number'), item.get('listen_ms'), item.get('directory_ms'),
          item.get('planner_ready_ms'), (item['readiness'].get('handshakeMs')
                                       if isinstance(item.get('readiness'), dict) else None))
         for item in summary['cold_start']['observations']]))
    scope = snapshot['relative']['startup_comparison']
    sections.append('<h2>Startup versus ready-state comparison scope</h2>' + _table(
        ['Status', 'Scope'], [(scope['status'], scope['note'])]))
    checks = snapshot.get('checks')
    sections.append('<h2>Checks</h2>' + _table(
        ['Check', 'Passed'], checks.items() if isinstance(checks, dict) else [('missing', checks)]))
    sections.append('<h2>Failures</h2>' + _table(
        ['Round', 'Result', 'Category', 'Latency ms'],
        [(r['round'], r['result'], r['category'], r['ms']) for r in summary['failures']]))
    sections.append('<h2>Relative thresholds</h2>' + _table(
        ['Metric', 'Baseline', 'Current', 'Deterioration %', 'Warning %', 'Failure %', 'Status'],
        [(name, m['baseline'], m['current'], m['deterioration_percent'], m['warning_percent'],
          m['failure_percent'], m['status']) for name, m in snapshot['relative']['metrics'].items()]))
    embedded = serialized.replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')
    document = ('<!doctype html><html lang="en"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>Planner evidence report</title><style>'
                'body{font:14px system-ui,sans-serif;margin:2rem;color:#18232d;background:#fff}'
                'table{border-collapse:collapse;margin-bottom:2rem}th,td{border:1px solid #abb7c2;'
                'padding:.4rem;text-align:left}th{background:#edf1f5}pre{white-space:pre-wrap}'
                '</style><body><h1>Planner evidence report</h1><p>Overall: '
                + html.escape(snapshot['status']) + '; passed: ' + str(snapshot['passed']) + '</p>'
                '<p>Nearest-rank quantiles pool raw samples, not round percentiles. '
                'Small samples do not establish population tail latency. Rejections are not effective throughput. '
                'Threshold equality enters the more severe band.</p>' + ''.join(sections)
                + '<p>Complete evidence is retained in the JSON sibling and embedded below; '
                'raw resource time series occur only once.</p><script type="application/json" id="evidence-report">'
                + embedded + '</script></body></html>')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(serialized + '\n', encoding='utf-8')
    output.with_suffix('.html').write_text(document, encoding='utf-8')


def capacity(events):
    if not events:
        return {'status': 'unverifiable', 'peak': None}
    active = set()
    peak = 0
    invalid = False
    for kind, ident in events:
        if kind == 'acquire' and ident not in active:
            active.add(ident)
            peak = max(peak, len(active))
        elif kind == 'release' and ident in active:
            active.remove(ident)
        else:
            invalid = True
    status = 'fail' if invalid or peak > 10 else 'unverifiable' if active else 'pass'
    return {'status': status, 'peak': peak}

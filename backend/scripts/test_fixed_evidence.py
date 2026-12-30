"""Fixed-arrival evidence gates, exercised through finalized reports."""
import copy
import pathlib
import tempfile
import unittest
from unittest.mock import patch

import planner_scenarios
from load_driver import plan
from test_planner_evidence import complete_report, evidence

DEADLINE = '2026-12-29T08:00:00+08:00'


def generated(version, seed, count, phase, deadline):
    # Stable fixture independent of the implementation being developed elsewhere.
    return [{'case_id': f'{phase}-{seed}-{i}',
             'originId': f'origin-{phase}-{seed}-{i}', 'destinationId': 'destination',
             'scene': 'near_deadline' if phase == 'near' else 'same_campus'}
            for i in range(count)]


def fixed_report(profile='quick', generator=None, version='campus-mm-0.6'):
    generator = generator or planner_scenarios.fixed_scenarios
    report = complete_report(profile)
    report['fixed_arrival'] = DEADLINE
    report['environment']['graph_version'] = version
    rows = iter(report['rounds'])
    for phases in plan(profile):
        for index, (phase, count, _) in enumerate(phases):
            row = next(rows)
            for result, case in zip(row['results'], generator(
                    version, 20261227 + index, count, phase, DEADLINE)):
                result.update(case_id=case['case_id'], scene=case['scene'])
                if result['category'] == 'ok':
                    result.update(route_sha256='d' * 64, candidates=2)
    return report


class FixedEvidenceTest(unittest.TestCase):
    def test_public_deadline_normalizes_minute_and_second_inputs(self):
        for value in ('2026-12-29T08:00+08:00', DEADLINE):
            self.assertEqual(evidence.fixed_deadline(value, '2026-12-28T10:15:00+08:00'), DEADLINE)
        for value, started in ((None, '2026-12-28T10:15:00+08:00'),
                               (DEADLINE, '2026-12-28T10:15:00'),
                               ('2026-12-29T08:00:01+08:00', '2026-12-28T10:15:00+08:00')):
            self.assertIsNone(evidence.fixed_deadline(value, started))
        report = fixed_report()
        report['fixed_arrival'] = '2026-12-29T08:00+08:00'
        evidence.finalize(report, fixed_report())
        self.assertTrue(report['passed'], report['relative']['reasons'])

    def test_html_explains_fixed_dynamic_and_near_exception(self):
        for report, label in ((fixed_report(), DEADLINE), (complete_report(), 'Dynamic')):
            evidence.finalize(report)
            with tempfile.TemporaryDirectory() as directory:
                output = pathlib.Path(directory) / 'report.json'
                evidence.write_report(report, output)
                document = output.with_suffix('.html').read_text()
                visible = document.split('<script type="application/json"')[0]
                self.assertTrue(label in visible, 'Missing visible time mode/deadline')
                self.assertIn('<td>Fixed</td>' if 'fixed_arrival' in report else '<td>Dynamic</td>', visible)
                self.assertIn('near', visible)
                self.assertIn('dynamic absolute branch check only', visible)

    @patch.object(planner_scenarios, 'fixed_scenarios', generated, create=True)
    def test_fixed_relative_compares_per_case_outcomes_and_keeps_load_gate(self):
        old = fixed_report()
        for field, value in (('route_sha256', 'e' * 64), ('candidates', 3)):
            current = fixed_report()
            current['rounds'][1]['results'][0][field] = value
            evidence.finalize(current, old)
            self.assertFalse(current['passed'], field)
        # Swapping fingerprints/counts between cases cannot hide behind a scene.
        old['rounds'][1]['results'][0].update(route_sha256='e' * 64, candidates=3)
        current = copy.deepcopy(old)
        first, second = current['rounds'][1]['results'][:2]
        for field in ('route_sha256', 'candidates'):
            first[field], second[field] = second[field], first[field]
        evidence.finalize(current, old)
        self.assertFalse(current['passed'])
        old, current = fixed_report(), fixed_report()
        for report, busy_count in ((old, 1), (current, 2)):
            for row in report['rounds']:
                if row['phase'] == 'burst' and row['concurrency'] > 10:
                    for result in row['results'][:busy_count]:
                        result.update(category='busy', candidates=0)
                        result.pop('route_sha256')
        evidence.finalize(current, old)
        self.assertTrue(current['passed'], current['relative']['reasons'])
        # Original overload candidate-by-scene gate still applies.
        for row in current['rounds']:
            if row['phase'] == 'burst' and row['concurrency'] == 20:
                for result in row['results']:
                    if result['category'] == 'ok':
                        result['candidates'] = 3
        evidence.finalize(current, old)
        self.assertFalse(current['passed'])

    @patch.object(planner_scenarios, 'fixed_scenarios', generated, create=True)
    def test_original_workload_gate_rejects_disjoint_overload_winner_candidate_sets(self):
        old, current = fixed_report(), fixed_report()
        for report, winner, candidates in ((old, 0, 1), (current, 1, 2)):
            for row in report['rounds']:
                if row['phase'] == 'burst' and row['concurrency'] > 10:
                    for index, result in enumerate(row['results']):
                        if index == winner:
                            result['candidates'] = candidates
                        else:
                            result.update(category='busy', candidates=0)
                            result.pop('route_sha256')
        evidence.finalize(old)
        evidence.finalize(current, old)
        self.assertTrue(old['absolute']['passed'])
        self.assertTrue(current['absolute']['passed'])
        self.assertEqual(current['relative']['status'], 'unverifiable')
        self.assertIn('Load, scenes, candidate outcomes or time-dependent branches differ.',
                      current['relative']['reasons'])

    @patch.object(planner_scenarios, 'fixed_scenarios', generated, create=True)
    def test_fixed_success_fingerprints_are_required_and_stable_per_case(self):
        for digest in (None, '', 'D' * 64, 'g' * 64, 'd' * 63):
            report = fixed_report()
            report['rounds'][0]['results'][0]['route_sha256'] = digest
            evidence.finalize(report)
            self.assertFalse(report['absolute']['passed'], digest)
        # Cold and first/burst can repeat the same numbered case; any success
        # for a repeated identity must agree even across fresh instances.
        with patch.object(planner_scenarios, 'fixed_scenarios',
                          lambda *args: [dict(c, case_id='shared-' + str(i))
                                         for i, c in enumerate(generated(*args))]):
            generator = planner_scenarios.fixed_scenarios
            for field, value in (('route_sha256', 'e' * 64), ('candidates', 3)):
                report = fixed_report(generator=generator)
                report['rounds'][1]['results'][0][field] = value
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'], field)

    def test_fixed_rounds_rebuild_exact_case_scene_multisets_from_plan(self):
        for profile in ('quick', 'full'):
            valid = fixed_report(profile)
            evidence.finalize(valid)
            self.assertTrue(valid['passed'], valid['absolute']['reasons'])
        changes = [
            lambda r: r['rounds'][0]['results'][0].pop('case_id'),
            lambda r: r['rounds'][0]['results'][0].update(case_id='forged'),
            lambda r: r['rounds'][1]['results'][0].update(scene='cross_campus'),
            lambda r: r['rounds'][1]['results'].__setitem__(0, copy.deepcopy(r['rounds'][1]['results'][1])),
            lambda r: r['rounds'].__setitem__(slice(11, 13), list(reversed(r['rounds'][11:13]))),
            lambda r: r['environment'].pop('graph_version'),
            lambda r: r['rounds'][-2]['results'][0].pop('case_id'),
        ]
        for index, change in enumerate(changes):
            with self.subTest(change=index):
                report = fixed_report()
                change(report)
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])
        shuffled = fixed_report()
        for row in shuffled['rounds']:
            row['results'].reverse()
        evidence.finalize(shuffled, fixed_report())
        self.assertTrue(shuffled['passed'], shuffled['absolute']['reasons'])

    def test_fixed_comparison_uses_absolute_deadline_not_dynamic_window(self):
        old, current = fixed_report(), fixed_report()
        current['started'] = '2026-12-28T19:15:00+08:00'
        evidence.finalize(current, old)
        self.assertTrue(current['passed'], current['relative']['reasons'])
        for change in ('dynamic', 'different'):
            other = fixed_report()
            if change == 'dynamic':
                del other['fixed_arrival']
            else:
                other['fixed_arrival'] = '2026-12-29T09:00:00+08:00'
            evidence.finalize(other, old)
            self.assertEqual(other['relative']['status'], 'unverifiable')

    def test_fixed_arrival_requires_canonical_beijing_minute_and_replayable_horizon(self):
        for value in (None, '', 123, '2026-12-29T08:00:00Z',
                      '2026-12-29T08:00:01+08:00',
                      '2026-12-29T08:00:00.000+08:00',
                      '2026-12-28T12:14:00+08:00', '2026-12-31T10:16:00+08:00'):
            with self.subTest(value=value):
                report = fixed_report()
                report['fixed_arrival'] = value
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])
        for value in ('2026-12-28T12:15:00+08:00', '2026-12-31T10:15:00+08:00', DEADLINE):
            report = fixed_report()
            report['fixed_arrival'] = value
            evidence.finalize(report)
            self.assertTrue(report['absolute']['passed'], report['absolute']['reasons'])
        for started in (None, '2026-12-28T10:15:00'):
            report = fixed_report()
            report['started'] = started
            evidence.finalize(report)
            self.assertFalse(report['absolute']['passed'])


class FixedGeneratorIntegrationTest(unittest.TestCase):
    def test_every_fixed_overload_round_requires_at_least_one_success(self):
        for concurrency in (20, 50, 100):
            with self.subTest(concurrency=concurrency):
                report = fixed_report(generator=planner_scenarios.fixed_scenarios)
                row = next(r for r in report['rounds']
                           if r['phase'] == 'burst' and r['concurrency'] == concurrency)
                for result in row['results']:
                    result.update(category='busy', candidates=0)
                    result.pop('route_sha256')
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])
        # A single winner per round is sufficient even when winners differ in number.
        old = fixed_report(generator=planner_scenarios.fixed_scenarios)
        current = copy.deepcopy(old)
        for row in current['rounds']:
            if row['phase'] == 'burst' and row['concurrency'] > 10:
                for result in row['results'][1:]:
                    result.update(category='busy', candidates=0)
                    result.pop('route_sha256')
        evidence.finalize(current)
        self.assertTrue(current['absolute']['passed'], current['absolute']['reasons'])

    def test_actual_fixed_request_outcome_is_stable_across_scene_aliases(self):
        for field, value in (('route_sha256', 'e' * 64), ('candidates', 3)):
            with self.subTest(field=field):
                report = fixed_report(generator=planner_scenarios.fixed_scenarios)
                self.assertTrue(any(result['case_id'] == 'cross_campus:forward'
                                    for row in report['rounds'] for result in row['results']))
                for row in report['rounds']:
                    for result in row['results']:
                        if result['case_id'] == 'multi_candidate:forward':
                            result[field] = value
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])

    def test_fixed_success_requires_positive_integer_candidates_and_multi_minimum(self):
        for value in (0, -1, 1.5, 2.0, True):
            with self.subTest(candidates=value):
                report = fixed_report(generator=planner_scenarios.fixed_scenarios)
                for row in report['rounds']:
                    for result in row['results']:
                        if result['category'] == 'ok':
                            result['candidates'] = value
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])
        report = fixed_report(generator=planner_scenarios.fixed_scenarios)
        for row in report['rounds']:
            for result in row['results']:
                if result['scene'] == 'multi_candidate':
                    result['candidates'] = 1
        evidence.finalize(report)
        self.assertFalse(report['absolute']['passed'])

    def test_fixed_sample_markers_cannot_silently_downgrade_to_dynamic(self):
        for marker in ('case_id', 'route_sha256'):
            with self.subTest(marker=marker):
                report = complete_report()
                report['rounds'][0]['results'][0][marker] = 'd' * 64
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])
        report = fixed_report(generator=planner_scenarios.fixed_scenarios)
        del report['fixed_arrival']
        evidence.finalize(report)
        self.assertFalse(report['absolute']['passed'])

    def test_real_generator_replays_both_profiles_and_rejects_heterogeneous_overload(self):
        for profile in ('quick', 'full'):
            with self.subTest(profile=profile):
                report = fixed_report(profile, planner_scenarios.fixed_scenarios)
                old = copy.deepcopy(report)
                report['started'] = '2026-12-28T19:15:00+08:00'
                evidence.finalize(report, old)
                self.assertTrue(report['passed'], report['absolute']['reasons'] + report['relative']['reasons'])
                overload = next(r for r in report['rounds'] if r['phase'] == 'burst' and r['concurrency'] == 20)
                overload['results'][0].update(case_id='cross_campus:reverse', scene='cross_campus', category='busy')
                # Pick a foreign identity even if the generated round is cross-campus.
                overload['results'][0]['case_id'] = 'not-in-this-round'
                evidence.finalize(report)
                self.assertFalse(report['absolute']['passed'])

    def test_real_generator_replays_older_graph_identity(self):
        report = fixed_report(generator=planner_scenarios.fixed_scenarios, version='campus-mm-0.5')
        evidence.finalize(report, copy.deepcopy(report))
        self.assertTrue(report['passed'], report['absolute']['reasons'] + report['relative']['reasons'])
        report['environment']['graph_version'] = 'campus-mm-0.6'
        evidence.finalize(report)
        self.assertFalse(report['absolute']['passed'])

    def test_fixed_mode_preserves_environment_load_resource_and_threshold_gates(self):
        base = fixed_report(generator=planner_scenarios.fixed_scenarios)
        changes = [
            lambda r: r['environment'].update(planner_sha256='e' * 64),
            lambda r: r['rounds'][2]['results'][0].update(ms=201),
            lambda r: r['rounds'][0].update(listen_ms=130),
            lambda r: r['rounds'][-3]['resources'].update(rss_median_second_half_kib=480),
            lambda r: r['rounds'][-3].update(duration_s=60),
            lambda r: r['rounds'][-3].update(rate=6),
            lambda r: r['checks'].update(unchanged=False),
            lambda r: r['rounds'][-2]['results'][0].update(category='ok'),
        ]
        for index, change in enumerate(changes):
            with self.subTest(change=index):
                report = copy.deepcopy(base)
                change(report)
                evidence.finalize(report, base)
                self.assertFalse(report['passed'])


if __name__ == '__main__':
    unittest.main()

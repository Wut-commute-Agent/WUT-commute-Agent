"""07C report gates must independently replay raw structured events."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from load_driver import plan
from planner_evidence import finalize, write_report
from planner_events import parse_events
from test_execution_events import success, trace
from test_passive_evidence import passive_report
from test_planner_evidence import EmbeddedReport, complete_report


def event_report(profile='quick'):
    report = passive_report(fixed=False)
    if profile == 'full':
        full = complete_report('full')
        report.update(profile='full', rounds=full['rounds'], checks={**report['checks'], **full['checks']})
        template = report['instances'][0]
        last = report['instances'][-1]
        report['instances'] = [dict(copy.deepcopy(template), number=i) for i in range(1, 6)] + [dict(last, number=6)]
        for i in range(1, 7):
            report['checks'][f'passive_ready_{i}'] = True
            report['checks'][f'startup_worker_{i}'] = True
    report['execution_events'] = True
    offset = 0
    for number, phases in enumerate(plan(profile), 1):
        rows = report['rounds'][offset:offset + len(phases)]
        offset += len(phases)
        raw, ident = [], 1
        for row in rows:
            row['instance'] = number
            if row['phase'] == 'fault_recovery':
                raw += success(ident)
                ident += 1
            for result in row['results']:
                result['http_status'] = 200
                raw += success(ident)
                ident += 1
        report['instances'][number - 1]['execution_events'] = parse_events(trace(raw))
    return report


class ExecutionEvidenceTest(unittest.TestCase):
    def test_full_profile_replays_six_independent_instances_within_frozen_event_limit(self):
        report = event_report('full')
        finalize(report)
        self.assertTrue(report['passed'], report['absolute']['reasons'])
        self.assertEqual([4, 4, 4, 4, 4, 28144],
                         [len(item['execution_events']) for item in report['instances']])
        self.assertEqual(1, report['summary']['execution_events']['after_idle_crash']['6']['requests'])

    def test_finalizer_replays_raw_events_and_does_not_trust_stored_peaks_or_checks(self):
        report = event_report()
        finalize(report)
        self.assertTrue(report['passed'], report['absolute']['reasons'])
        self.assertEqual('pass', report['summary']['execution_events']['status'])
        self.assertEqual({'occupied': 1, 'waiting': 0, 'executing': 1},
                         report['summary']['rounds'][0]['execution_events']['peaks'])
        report['instances'][0]['execution_events'].pop()
        report['checks']['execution_events_1'] = True
        finalize(report)
        self.assertFalse(report['passed'])
        self.assertEqual('fail', report['summary']['execution_events']['status'])

    def test_missing_inconsistent_or_downgraded_evidence_cannot_pass(self):
        changes = [lambda r: r.pop('execution_events'),
                   lambda r: r.update(execution_events=False),
                   lambda r: r.update(execution_events=1),
                   lambda r: r.pop('readiness'),
                   lambda r: r['instances'][0].pop('execution_events'),
                   lambda r: r['instances'][0].update(execution_events=[]),
                   lambda r: r['instances'][0]['execution_events'][0].update(occupied=2),
                   lambda r: r['instances'][0]['execution_events'][0].update(privatePath='SECRET'),
                   lambda r: r['rounds'][0].update(instance=2),
                   lambda r: r['instances'][0].update(number=True),
                   lambda r: r['rounds'][0]['results'][0].update(http_status=503),
                   lambda r: r['instances'][-1].pop('after_idle_crash')]
        for change in changes:
            report = event_report()
            change(report)
            finalize(report)
            self.assertFalse(report['passed'])

    def test_old_capability_does_not_block_same_tool_ready_state_comparison(self):
        old = passive_report(fixed=False)
        report = event_report()
        finalize(report, old)
        self.assertTrue(report['passed'], report['relative']['reasons'])
        self.assertEqual('pass', report['relative']['status'])
        finalize(old)
        self.assertEqual('not_established', old['summary']['execution_events']['status'])

    def test_renderer_still_accepts_legacy_finalized_report_without_capability_summary(self):
        report = passive_report(fixed=False)
        finalize(report)
        del report['summary']['execution_events']
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'legacy.json'
            write_report(report, output)
            self.assertEqual(report, json.loads(output.read_text()))
            self.assertIn('not_established', output.with_suffix('.html').read_text())

    def test_json_html_share_recomputed_round_peaks_and_fault_observation(self):
        report = event_report()
        finalize(report)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'report.json'
            write_report(report, output)
            document = output.with_suffix('.html').read_text()
            embedded = EmbeddedReport()
            embedded.feed(document)
            self.assertEqual(json.loads(output.read_text()), json.loads(embedded.data))
            visible = document.split('<script type="application/json"')[0]
            for marker in ('Execution events', 'Occupied peak', 'Waiting peak', 'Executing peak',
                           'after_idle_crash', 'final_zero'):
                self.assertIn(marker, visible)


if __name__ == '__main__':
    unittest.main()

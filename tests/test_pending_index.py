"""The per-step count of running tool calls that replaces a scan of every call.

`step_finished` used to scan all recorded calls for a running call of the same
step, which made replay quadratic in history length. ReplayState now keeps a
derived count per step outside its state. These tests check that the count
always equals that scan, that rejected events leave it unchanged, and that
resume rebuilds it, so the accept/reject decisions are those of the scan.
"""

from collections import Counter
import unittest

from bench import traces
from demos.scaling import Workload, events as scaling_events
from weasley_trace_replay import ReplayState, TraceError, snapshot


def scanned(state: dict) -> dict:
    """The old definition: running calls per step, from every recorded call."""
    return dict(Counter(call["step"] for call in state["tools"].values() if call["status"] == "running"))


def append_checked(test: unittest.TestCase, state: ReplayState, events: list[dict]) -> str | None:
    """Append one by one; check the index after every event. Return the rejection message."""
    for event in events:
        before = dict(state._pending)
        try:
            state.append(event)
        except TraceError as exc:
            test.assertEqual(state._pending, before, "a rejected event changed the index")
            test.assertEqual(state._pending, scanned(state._state))
            return str(exc)
        test.assertEqual(state._pending, scanned(state._state))
    return None


class PendingIndexTests(unittest.TestCase):
    def test_index_equals_scan_after_every_event_of_every_bench_case(self):
        cases = traces.cases()
        self.assertEqual(len(cases), 612)
        rejected = Counter()
        for case in cases:
            with self.subTest(case=case.case_id):
                self.assertIsNone(append_checked(self, ReplayState(), case.baseline))
                message = append_checked(self, ReplayState(), case.candidate)
                if case.category == "invalid":
                    self.assertIsNotNone(message)
                    rejected[case.operator] += 1
                    if case.operator == "premature_step_finish":
                        self.assertIn("step has unfinished tools", message)
                else:
                    self.assertIsNone(message)
        self.assertEqual(rejected["premature_step_finish"], 24)
        self.assertEqual(sum(rejected.values()), 156)

    def test_index_drains_with_concurrent_calls_and_long_history(self):
        state = ReplayState()
        self.assertIsNone(append_checked(self, state, scaling_events(Workload(16))))
        self.assertEqual(state._pending, {})
        self.assertEqual(state.report()["status"], "completed")

    def test_partial_trace_keeps_pending_calls_counted(self):
        records = scaling_events(Workload(4))
        # Stop right after the tool starts of the first round: 4 steps, 2 calls each.
        cut = next(i for i, e in enumerate(records) if e["type"] == "tool_finished")
        state = ReplayState()
        self.assertIsNone(append_checked(self, state, records[:cut]))
        self.assertEqual(sorted(state._pending.values()), [2, 2, 2, 2])
        self.assertEqual(len(state.report(allow_partial=True)["unfinished_tools"]), 8)

    def test_resume_rebuilds_the_index_at_every_boundary(self):
        trace = traces.base(5).trace()
        for boundary in range(1, len(trace) + 1):
            with self.subTest(boundary=boundary):
                original = ReplayState()
                original.extend(trace[:boundary])
                restored = ReplayState.from_snapshot(snapshot(trace[:boundary]), trace[:boundary])
                self.assertEqual(restored._pending, original._pending)
                self.assertEqual(restored.snapshot(), original.snapshot())

    def test_index_is_not_part_of_snapshots_or_reports(self):
        records = scaling_events(Workload(4))
        state = ReplayState()
        state.extend(records[:20])
        self.assertTrue(state._pending)
        self.assertEqual(set(state.snapshot()["state"]),
                         {"run", "status", "steps", "tools", "active", "checkpoints", "usage"})
        self.assertNotIn("pending", state.report(allow_partial=True))


if __name__ == "__main__":
    unittest.main()

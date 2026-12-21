"""Protocol checks for the cross-tree comparison driver, without running workers."""

import argparse
from pathlib import Path
import unittest
from unittest.mock import patch

from experiments import perf_compare


def scaling_output(elapsed, *, trace="t" * 64, passed=True):
    case = {"events": 130, "trace_sha256": trace, "report_sha256": "r" * 64, "operations": {
        operation: {"elapsed_ns": list(elapsed), "peak_traced_bytes": [2048] * len(elapsed),
                    "retained_traced_bytes": [0] * len(elapsed)}
        for operation in ("replay", "verified_resume")}}
    return {"passed": passed, "recorded_at_utc": "2026-12-21T00:00:00+00:00",
            "sources": {"replay_sha256": "s" * 64}, "cases": [case]}


class PerfCompareTests(unittest.TestCase):
    def test_summary_reports_median_and_inclusive_quartiles(self):
        self.assertEqual(perf_compare.summarize([5, 1, 3, 2, 4]),
                         {"n": 5, "median": 3, "min": 1, "max": 5, "q1": 2.0, "q3": 4.0})
        self.assertEqual(perf_compare.summarize([7]), {"n": 1, "median": 7, "min": 7, "max": 7, "q1": 7, "q3": 7})
        with self.assertRaises(perf_compare.CompareError):
            perf_compare.summarize([])

    def test_series_reads_both_evaluator_formats(self):
        self.assertEqual(perf_compare.series(scaling_output([3, 4]))[(130, "replay", "elapsed_ns")], [3, 4])
        history = {"cases": [{"events": 130, "backends": {"sqlite": {"append_time": {"samples": [
            {"elapsed_ns": 9, "database_bytes": 4096, "sidecar_bytes": 0, "sources": {}},
            {"elapsed_ns": 8, "database_bytes": 4096, "sidecar_bytes": 0, "sources": {}}]}}}}]}
        found = perf_compare.series(history)
        self.assertEqual(found[(130, "sqlite/append_time", "elapsed_ns")], [9, 8])
        self.assertEqual(found[(130, "sqlite/append_time", "database_bytes")], [4096, 4096])
        self.assertNotIn((130, "sqlite/append_time", "sources"), found)

    def test_tree_arguments_need_a_label_and_a_path(self):
        self.assertEqual(perf_compare.parse_tree("before=../x"), ("before", Path("../x")))
        for text in ("before", "=x", "before=", "a b=x"):
            with self.subTest(text=text), self.assertRaises(argparse.ArgumentTypeError):
                perf_compare.parse_tree(text)

    def run_compare(self, outputs, trees=("before", "after")):
        calls = []

        def fake_run(path, module, arguments, timeout):
            calls.append((path.name, arguments[-1]))
            output = outputs(path.name, len(calls))
            return output, str(output)

        identity = {"commit": "c" * 40, "dirty": False, "changes": []}
        with patch.object(perf_compare, "run_evaluator", fake_run), \
                patch.object(perf_compare, "tree_identity", return_value=identity):
            result = perf_compare.compare("scaling", [(label, Path(label)) for label in trees],
                                          passes=2, repeats=2, rounds=[4], timeout=10, raw_dir=None)
        return result, calls

    def test_warmup_is_discarded_and_measured_passes_alternate_tree_order(self):
        # Warmup samples are huge; they must not reach the summary.
        result, calls = self.run_compare(
            lambda tree, call: scaling_output([10**9] if call <= 2 else [call, call]))
        self.assertEqual(calls, [("before", "1"), ("after", "1"),           # warmup
                                 ("before", "2"), ("after", "2"),           # pass 1
                                 ("after", "2"), ("before", "2")])          # pass 2, reversed
        self.assertEqual([run["pass"] for run in result["runs"]],
                         ["warmup", "warmup", "pass1", "pass1", "pass2", "pass2"])
        replay = {label: next(row for row in rows if row["group"] == "replay" and row["metric"] == "elapsed_ns")
                  for label, rows in result["summary"].items()}
        self.assertEqual(replay["before"]["samples"], [[3, 3], [6, 6]])
        self.assertEqual(replay["after"]["samples"], [[4, 4], [5, 5]])
        self.assertEqual((replay["before"]["n"], replay["before"]["median"]), (4, 4.5))
        self.assertEqual(replay["before"]["pass_medians"], [3, 6])
        table = perf_compare.markdown(result)
        self.assertIn("| 130 | before | 0.000 [0.000-0.000] |", table)
        self.assertIn("| 2.000 | 2.000 |", table)

    def test_fingerprint_mismatch_or_failed_evaluator_aborts(self):
        with self.assertRaisesRegex(perf_compare.CompareError, "fingerprints"):
            self.run_compare(lambda tree, call: scaling_output([1], trace=tree * 64))
        with self.assertRaisesRegex(perf_compare.CompareError, "did not pass"):
            self.run_compare(lambda tree, call: scaling_output([1], passed=call < 3))
        with self.assertRaises(perf_compare.CompareError):
            self.run_compare(lambda tree, call: scaling_output([1]), trees=("same", "same"))


if __name__ == "__main__":
    unittest.main()

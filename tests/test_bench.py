"""The benchmark harness: generated cases, labels, baselines, statistics, output.

These tests check the harness, not machine-dependent timing numbers.
"""

import copy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata
import unittest
from unittest.mock import patch

from bench import __main__ as bench_main
from bench import detection, determinism, environment, report, timing, traces
from demos.scaling import BenchmarkError
from weasley_trace_replay import TraceError, read_events, replay


class GeneratedTraceTests(unittest.TestCase):
    def test_base_runs_are_valid_completed_and_reproducible(self):
        for index in range(traces.BASES):
            with self.subTest(index=index):
                run = traces.base(index)
                trace = run.trace()
                self.assertEqual(trace, traces.base(index).trace())
                self.assertEqual(replay(trace)["status"], "completed")
                self.assertTrue(2 <= len(run.sequences) <= 4)

    def test_seed_changes_the_generated_runs(self):
        self.assertNotEqual(traces.base(0).trace(), traces.base(0, seed=traces.SEED + 1).trace())

    def test_interleavings_keep_actor_local_order(self):
        run = traces.base(3)
        for seed in range(5):
            merged = traces.interleave(run.sequences, seed)
            for actor, sequence in run.sequences.items():
                local = [{k: v for k, v in e.items() if k not in {"v", "seq", "run"}}
                         for e in merged if e.get("actor") == actor]
                self.assertEqual(local, sequence)

    def test_operators_do_not_mutate_the_base_run(self):
        run = traces.base(1)
        before = copy.deepcopy(run.sequences)
        for operators in traces.OPERATORS.values():
            for name, (operator, sites) in operators.items():
                for site in range(sites):
                    operator(run, site)
        self.assertEqual(run.sequences, before)

    def test_sites_of_one_operator_pick_distinct_targets(self):
        run = traces.base(2)
        candidates = [traces.tool_result_digest(run, site)[0] for site in range(3)]
        self.assertEqual(len({traces.jsonl(c) for c in candidates}), 3)
        self.assertIsNone(traces.event_after_terminal(run, 1))


class LabelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary, cls.records = detection.run()

    def test_each_category_behaves_as_labelled_for_trace_replay(self):
        expected = {"control": "equivalent", "fault": "different", "invalid": "rejected",
                    "ignored_by_design": "equivalent"}
        for record in self.records:
            with self.subTest(case=record["case"]):
                self.assertEqual(record["verdicts"]["trace_replay"], expected[record["category"]])
                if record["category"] == "fault":
                    self.assertTrue(record["localized"])
                if record["category"] == "ignored_by_design":
                    self.assertEqual(record["verdicts"]["trace_replay_actor_local"], "different")

    def test_invalid_candidates_are_really_invalid(self):
        for case in traces.cases():
            if case.category == "invalid":
                with self.subTest(case=case.case_id), self.assertRaises(TraceError):
                    replay(case.candidate, allow_partial=True)
            else:
                replay(case.candidate, allow_partial=True)

    def test_case_counts_and_rates_are_consistent(self):
        cases = self.summary["cases"]
        self.assertEqual(sum(cases.values()), len(self.records))
        for name, entry in self.summary["methods"].items():
            counts = entry["verdict_counts"]
            for category in detection.CATEGORIES:
                self.assertEqual(sum(counts[category].values()), cases[category], (name, category))
        self.assertEqual(self.summary["methods"]["trace_replay"]["fault_detected"]["k"], cases["fault"])

    def test_baselines_differ_where_documented(self):
        operators = self.summary["operators"]
        self.assertEqual(operators["reinterleaved"]["verdicts"]["byte_diff"], {"different": 24})
        self.assertEqual(operators["checkpoint_order"]["verdicts"]["unordered_events"], {"equivalent": 36})
        self.assertEqual(operators["result_before_start"]["verdicts"]["unordered_events"], {"equivalent": 24})
        self.assertEqual(operators["tool_result_digest"]["verdicts"]["outcome_only"], {"equivalent": 36})

    def test_a_blind_comparison_would_be_scored_as_missing_every_fault(self):
        blind = lambda left, right: {"equivalent": True, "changes": []}
        with patch.object(detection, "compare", blind):
            summary, records = detection.run(bases=2)
        method = summary["methods"]["trace_replay"]
        self.assertEqual(method["fault_detected"]["k"], 0)
        self.assertGreater(method["fault_detected"]["n"], 0)
        self.assertEqual(summary["trace_replay_localized"]["k"], 0)

    def test_campaign_is_deterministic(self):
        again, records = detection.run()
        self.assertEqual(again, self.summary)
        self.assertEqual(records, self.records)


class StatisticsTests(unittest.TestCase):
    def test_wilson_interval_matches_reference_values(self):
        # 0/10: upper bound z^2 / (n + z^2); 5/10 is symmetric around 0.5.
        self.assertEqual(detection.wilson(0, 10), [0.0, 0.2775])
        self.assertEqual(detection.wilson(5, 10), [0.2366, 0.7634])
        self.assertEqual(detection.wilson(10, 10), [0.7225, 1.0])
        self.assertIsNone(detection.wilson(0, 0))

    def test_spread_uses_inclusive_quartiles_in_milliseconds(self):
        result = timing.spread([5_000_000, 1_000_000, 3_000_000, 2_000_000, 4_000_000])
        self.assertEqual((result["n"], result["median_ms"], result["q1_ms"], result["q3_ms"]), (5, 3.0, 2.0, 4.0))
        self.assertEqual((result["min_ms"], result["max_ms"], result["iqr_pct_of_median"]), (1.0, 5.0, 66.7))

    def test_log_log_slope(self):
        self.assertEqual(timing.slope([(10, 1.0), (100, 10.0), (1000, 100.0)]), 1.0)
        self.assertEqual(timing.slope([(10, 1.0), (100, 100.0)]), 2.0)
        self.assertIsNone(timing.slope([(10, 1.0)]))


class TimingProtocolTests(unittest.TestCase):
    def test_small_measurement_has_samples_for_every_operation(self):
        result = timing.measure((1, 2), trials=2, warmup=1)
        self.assertEqual([size["events"] for size in result["sizes"]], [34, 66])
        for size in result["sizes"]:
            self.assertEqual(set(size["operations"]), set(timing.OPERATIONS))
            for entry in size["operations"].values():
                self.assertEqual(len(entry["samples_ns"]), 2)
        labels = [entry["function"] for entry in result["replay_profile"]["functions"]]
        self.assertTrue(labels)
        # Labels are "file:line(function)" or a built-in name; the file part
        # must never be an absolute path (rsplit keeps a Windows drive colon).
        self.assertFalse(any(Path(label.rsplit(":", 1)[0]).is_absolute() for label in labels))

    def test_wrong_replay_output_stops_timing(self):
        real = timing.replay
        calls = []

        def wrong_after(correct_calls):
            def fake(events, **kwargs):
                calls.append(1)
                report = real(events, **kwargs)
                if len(calls) > correct_calls:
                    report["status"] = "failed"
                return report
            return fake

        # Wrong from the start: the oracle gate before timing refuses it.
        with patch.object(timing, "replay", wrong_after(0)), self.assertRaises(BenchmarkError):
            timing.measure((1,), trials=1, warmup=0)
        # Wrong only during timed rounds: the per-sample output check refuses it.
        calls.clear()
        with patch.object(timing, "replay", wrong_after(2)), self.assertRaises(timing.TimingError):
            timing.measure((1,), trials=1, warmup=0)


class OutputTests(unittest.TestCase):
    def meta(self):
        return {"generated_at_utc": "2026-12-21T00:00:00+00:00", "command": "python -m bench", "seed": 1,
                "git": {"commit": "a" * 40, "dirty": False, "changed_paths": []},
                "host": {"system": "Linux", "release": "6", "os_version": "1", "machine": "x86_64",
                         "cpu_model": "cpu", "logical_cpus": 2, "python": "3.11.0", "implementation": "CPython",
                         "python_compiler": "GCC"},
                "load_average_at_start": None, "load_average_at_end": None}

    def test_rendered_results_have_every_section_and_no_local_paths(self):
        summary, _ = detection.run(bases=2)
        checks = {"passed": True, "in_process": [], "fresh_processes": [],
                  "differential_campaign_repeat": {"runs": 2, "distinct_cases_sha256": ["x"]}}
        text = report.render(self.meta(), summary, checks, timing.measure((1, 2), trials=1, warmup=0))
        for heading in ("## 1. Differential detection", "## 2. Determinism", "## 3. Replay timing",
                        "## Reproduce", "## Not measured here"):
            self.assertIn(heading, text)
        self.assertIsNone(re.search(r"(/Users/|/home/|[A-Za-z]:\\|/tmp/|/private/)", text))

    def test_dirty_flag_ignores_only_generated_outputs(self):
        status = " M bench/RESULTS.md\0 M bench/results/timing.json\0?? snapshot.json\0"
        with patch.object(environment, "_git", side_effect=["c" * 40 + "\n", status]):
            state = environment.git_state()
        self.assertEqual(state, {"commit": "c" * 40, "dirty": True, "changed_paths": ["snapshot.json"]})
        with patch.object(environment, "_git", side_effect=["c" * 40 + "\n", " M bench/RESULTS.md\0"]):
            self.assertFalse(environment.git_state()["dirty"])

    def test_dirty_flag_reads_both_paths_of_a_rename(self):
        # In -z output a rename or copy is "XY NEW\0ORIGINAL\0"; ORIGINAL has no
        # status prefix, and no path is quoted.
        status = "R  src/x.py\0bench/results/a.json\0C  b\0a\0?? na\u00efve file.txt\0 M x\0"
        self.assertEqual(environment.changed_paths(status),
                         ["src/x.py", "bench/results/a.json", "b", "a", "na\u00efve file.txt", "x"])
        cases = {"R  bench/results/b.json\0bench/results/a.json\0": (False, []),  # between outputs
                 "R  src/x.py\0bench/results/a.json\0": (True, ["src/x.py"]),  # output into source
                 "R  bench/results/a.json\0src/x.py\0": (True, ["src/x.py"])}  # source into outputs
        for status, (dirty, paths) in cases.items():
            with self.subTest(status=status), \
                    patch.object(environment, "_git", side_effect=["c" * 40 + "\n", status]):
                self.assertEqual(environment.git_state(),
                                 {"commit": "c" * 40, "dirty": dirty, "changed_paths": paths})

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_dirty_flag_matches_real_git_status(self):
        # The same cases against a real repository, so the parser is checked
        # against the output of the installed git, not only against strings.
        clean_environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, clean_environment, clear=True):
            root = Path(directory)

            def git(*args):
                subprocess.run(["git", "-C", directory, "-c", "user.name=bench-test",
                                "-c", "user.email=bench-test@example.invalid", "-c", "commit.gpgsign=false",
                                *args], check=True, capture_output=True)

            git("init", "-q")
            git("config", "status.renames", "true")
            (root / "bench" / "results").mkdir(parents=True)
            (root / "bench" / "results" / "a.json").write_text("{}\n", encoding="utf-8")
            (root / "keep.py").write_text("x = 1\n", encoding="utf-8")
            git("add", "-A")
            git("commit", "-q", "--no-verify", "-m", "fixture")
            with patch.object(environment, "ROOT", root):
                self.assertFalse(environment.git_state()["dirty"])
                git("mv", "bench/results/a.json", "bench/results/b.json")
                self.assertEqual(environment.git_state()["changed_paths"], [])
                git("mv", "bench/results/b.json", "x.py")
                (root / "na\u00efve file.txt").write_text("y\n", encoding="utf-8")
                state = environment.git_state()
        self.assertTrue(state["dirty"])
        self.assertEqual([unicodedata.normalize("NFC", path) for path in state["changed_paths"]],
                         ["na\u00efve file.txt", "x.py"])

    def test_check_reports_each_tampered_or_missing_file(self):
        summary, records = detection.run(bases=2)
        cases_text = "".join(traces.canonical(record) + "\n" for record in records)
        checks = {"passed": True, "in_process": [], "fresh_processes": [],
                  "differential_campaign_repeat": {"runs": 2, "distinct_cases_sha256": ["x"]}}
        with tempfile.TemporaryDirectory() as directory:
            results = Path(directory)
            markdown = results / "RESULTS.md"
            missing = bench_main.compare_committed(results, summary, cases_text, checks, markdown)
            self.assertEqual(missing, {"differential.json": False, "differential-cases.jsonl": False,
                                       "determinism.json": False, "determinism_passed": True,
                                       "timing.json_statistics": False, "RESULTS.md": False})
            timed = timing.measure((1, 2), trials=2, warmup=0)
            (results / "differential.json").write_text(json.dumps({"results": summary}), encoding="utf-8")
            (results / "differential-cases.jsonl").write_text(cases_text, encoding="utf-8")
            (results / "determinism.json").write_text(json.dumps({"results": checks}), encoding="utf-8")
            (results / "timing.json").write_text(json.dumps({"provenance": self.meta(), "results": timed}),
                                                 encoding="utf-8")
            markdown.write_text(report.render(self.meta(), summary, checks, timed), encoding="utf-8")
            self.assertTrue(all(bench_main.compare_committed(results, summary, cases_text, checks,
                                                             markdown).values()))
            tampered = copy.deepcopy(summary)
            tampered["methods"]["byte_diff"]["control_false_alarm"]["k"] = 0
            (results / "differential.json").write_text(json.dumps({"results": tampered}), encoding="utf-8")
            found = bench_main.compare_committed(results, summary, cases_text, checks, markdown)
            self.assertEqual(found["differential.json"], False)
            self.assertTrue(found["differential-cases.jsonl"])
            self.assertTrue(found["RESULTS.md"])
            (results / "differential-cases.jsonl").write_bytes(cases_text.replace("\n", "\r\n").encode("ascii"))
            self.assertTrue(bench_main.compare_committed(results, summary, cases_text, checks, markdown)[
                "differential-cases.jsonl"])

    def test_check_catches_a_hand_edited_number_in_results_md(self):
        summary, _ = detection.run(bases=2)
        checks = {"passed": True, "in_process": [], "fresh_processes": [],
                  "differential_campaign_repeat": {"runs": 2, "distinct_cases_sha256": ["x"]}}
        timed = timing.measure((1, 2), trials=2, warmup=0)
        text = report.render(self.meta(), summary, checks, timed)
        byte_diff = summary["methods"]["byte_diff"]["control_false_alarm"]
        cell = f"| {byte_diff['k']}/{byte_diff['n']}"
        self.assertIn(cell, text)
        with tempfile.TemporaryDirectory() as directory:
            results = Path(directory)
            markdown = results / "RESULTS.md"
            (results / "timing.json").write_text(json.dumps({"provenance": self.meta(), "results": timed}),
                                                 encoding="utf-8")
            markdown.write_text(text, encoding="utf-8")
            self.assertTrue(bench_main.rendered_matches(results, markdown, summary, checks))
            # A CRLF checkout still matches.
            markdown.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
            self.assertTrue(bench_main.rendered_matches(results, markdown, summary, checks))
            edits = [text.replace(cell, f"| {byte_diff['k'] - 1}/{byte_diff['n']}", 1),
                     text.replace("## 3. Replay timing", "## 3. Replay timings", 1),
                     text + "\n"]
            median = timed["sizes"][0]["operations"]["replay"]["median_ms"]
            edits.append(text.replace(f"| {report._ms(median)} |", f"| {report._ms(median + 1)} |", 1))
            for edited in edits:
                self.assertNotEqual(edited, text)
                markdown.write_text(edited, encoding="utf-8")
                self.assertFalse(bench_main.rendered_matches(results, markdown, summary, checks))
            (results / "timing.json").unlink()
            markdown.write_text(text, encoding="utf-8")
            self.assertFalse(bench_main.rendered_matches(results, markdown, summary, checks))

    def test_timing_statistics_must_follow_from_the_stored_samples(self):
        timed = timing.measure((1, 2), trials=3, warmup=0)
        self.assertTrue(timing.consistent(timed))
        edited = copy.deepcopy(timed)
        edited["sizes"][1]["operations"]["replay"]["median_ms"] += 0.5
        self.assertFalse(timing.consistent(edited))
        edited = copy.deepcopy(timed)
        edited["log_log_slope"]["replay"]["largest_two_sizes"] = 1.0
        self.assertFalse(timing.consistent(edited))
        edited = copy.deepcopy(timed)
        edited["sizes"][0]["operations"]["read_events"]["samples_ns"][0] += 10**9
        self.assertFalse(timing.consistent(edited))
        self.assertFalse(timing.consistent({"sizes": [{"events": 1}]}))

    def test_command_records_only_non_default_options(self):
        namespace = type("Args", (), {"trials": 10, "warmup": 2, "rounds": list(timing.DEFAULT_ROUNDS)})
        self.assertEqual(bench_main.command(namespace), "python -m bench")
        namespace.trials, namespace.rounds = 3, [4, 16]
        self.assertEqual(bench_main.command(namespace), "python -m bench --trials 3 --rounds 4 16")

    def test_cli_output_equals_library_rendering(self):
        root = Path(__file__).resolve().parents[1]
        path = root / "examples" / "completed.jsonl"
        code, stdout = determinism._cli(["replay", str(path)], "random", root)
        self.assertEqual(code, 0)
        self.assertEqual(stdout, determinism._rendered(replay(read_events(path))))


class GeneratedFilesTests(unittest.TestCase):
    def test_generate_writes_results_without_touching_the_checkout(self):
        args = type("Args", (), {"trials": 1, "warmup": 0, "rounds": [1, 2]})
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(bench_main, "BASES", 2), \
                patch.object(bench_main.determinism, "run",
                             return_value={"passed": True, "in_process": [], "fresh_processes": []}), \
                patch("builtins.print"):
            out = Path(directory)
            self.assertEqual(bench_main.generate(args, out / "results", out / "RESULTS.md"), 0)
            names = sorted(path.name for path in (out / "results").iterdir())
            self.assertEqual(names, ["determinism.json", "differential-cases.jsonl", "differential.json",
                                     "timing.json"])
            timed = json.loads((out / "results" / "timing.json").read_text(encoding="utf-8"))
            self.assertEqual(timed["provenance"]["command"], "python -m bench --trials 1 --warmup 0 --rounds 1 2")


if __name__ == "__main__":
    unittest.main()

"""tau2-recorded-calls-v1 and the 100-episode recorded tau2-bench airline experiment."""

import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from demos import tau2_airline
from weasley_trace_replay import compare, replay
from weasley_trace_replay.tau2 import AdapterError, adapt_call_record, arguments_sha256

ROWS = tau2_airline.load()


def row_for(task: str, agent: str = tau2_airline.BASELINE) -> dict:
    (row,) = [row for row in ROWS if row["task_id"] == task and row["agent"] == agent]
    return copy.deepcopy(row)


def report(row: dict) -> dict:
    return replay(adapt_call_record(row)["events"])


class RecordedCallsAdapterTests(unittest.TestCase):
    def test_every_copied_episode_converts_and_replays_completed(self):
        self.assertEqual(len(ROWS), 100)
        for row in ROWS:
            adapted = adapt_call_record(row)
            self.assertEqual(adapted["adapter"], "tau2-recorded-calls-v1")
            self.assertEqual(len(adapted["events"]), 4 + 2 * len(row["tool_calls"]))
            self.assertEqual(replay(adapted["events"])["status"], "completed")

    def test_projection_keeps_order_name_error_flag_and_arguments_digest(self):
        row = row_for("1")
        tools = report(row)["tools"]
        self.assertEqual(list(tools), [f"call-{i:03d}" for i in range(len(row["tool_calls"]))])
        for (name, entry), call in zip(tools.items(), row["tool_calls"]):
            self.assertEqual(entry["tool"], call["name"])
            self.assertEqual(entry["status"], "error" if call["error"] else "ok")
            self.assertEqual(entry["digest"], arguments_sha256(call["arguments"]))
        # Key order inside the arguments does not change the digest.
        self.assertEqual(arguments_sha256({"a": 1, "b": 2}), arguments_sha256({"b": 2, "a": 1}))

    def test_single_changes_land_on_the_expected_paths(self):
        row = row_for("1")
        changed = copy.deepcopy(row)
        changed["tool_calls"][3]["arguments"]["reservation_id"] += "X"
        self.assertEqual([c["path"] for c in compare(report(row), report(changed))["changes"]],
                         ["/tools/call-003/digest"])
        flipped = copy.deepcopy(row)
        flipped["tool_calls"][0]["error"] = True
        self.assertEqual([c["path"] for c in compare(report(row), report(flipped))["changes"]],
                         ["/tools/call-000/status"])
        renamed = copy.deepcopy(row)
        renamed["simulation_id"] = "b" + row["simulation_id"][1:]
        self.assertTrue(compare(report(row), report(renamed))["equivalent"])

    def test_calls_are_aligned_by_position(self):
        # Dropping the first call shifts every later call: a known cost of positional IDs.
        row = row_for("1")
        dropped = copy.deepcopy(row)
        del dropped["tool_calls"][0]
        paths = [c["path"] for c in compare(report(row), report(dropped))["changes"]]
        self.assertIn(f"/tools/call-{len(row['tool_calls']) - 1:03d}", paths)
        self.assertGreater(len(paths), 1)

    def test_rewards_are_not_part_of_the_trace(self):
        row = row_for("1")
        rewarded = copy.deepcopy(row)
        rewarded["tau2"] = {"reward": 1.0}
        self.assertTrue(compare(report(row), report(rewarded))["equivalent"])

    def test_empty_call_list_is_a_valid_closed_episode(self):
        row = row_for("1")
        row["tool_calls"] = []
        self.assertEqual(report(row)["tools"], {})

    def test_unsupported_rows_are_rejected(self):
        base = row_for("1")
        edits = {
            "unknown field": lambda row: row.update(prompt="x"),
            "missing field": lambda row: row.pop("seed"),
            "terminal": lambda row: row.update(termination_reason="max_steps"),
            "error flag type": lambda row: row["tool_calls"][0].update(error=0),
            "tool name": lambda row: row["tool_calls"][0].update(name="1bad"),
            "arguments type": lambda row: row["tool_calls"][0].update(arguments=["x"]),
            "call field": lambda row: row["tool_calls"][0].update(id="call_1"),
            "reward type": lambda row: row.update(tau2=None),
            "simulation id": lambda row: row.update(simulation_id="has space"),
            "trial": lambda row: row.update(trial=-1),
            "non-finite": lambda row: row["tool_calls"][0]["arguments"].update(x=float("nan")),
        }
        for label, edit in edits.items():
            with self.subTest(label=label):
                row = copy.deepcopy(base)
                edit(row)
                with self.assertRaises(AdapterError):
                    adapt_call_record(row)

    def test_loss_ledger_and_derived_fields_are_declared(self):
        adapted = adapt_call_record(row_for("0"))
        paths = [entry["path"] for entry in adapted["losses"]]
        self.assertIn("/tool_calls/0/arguments", paths)
        self.assertIn("/tau2", paths)
        self.assertIn("tool outputs", adapted["provenance"]["not_in_source"])
        self.assertIn("not of a tool result", adapted["derived"]["digest"])


class AirlineExperimentTests(unittest.TestCase):
    def test_committed_result_is_reproduced_exactly(self):
        committed = tau2_airline.RESULT.read_text(encoding="utf-8")
        self.assertEqual(tau2_airline.render(tau2_airline.run()), committed)

    def test_result_counts_are_consistent(self):
        result = json.loads(tau2_airline.RESULT.read_text(encoding="utf-8"))
        validation, summary = result["validation"], result["comparison"]
        self.assertEqual(validation["episodes"], 100)
        self.assertEqual(validation["events"], sum(e["events"] for e in result["episodes"]))
        self.assertEqual(validation["tool_calls"], sum(e["tool_calls"] for e in result["episodes"]))
        self.assertEqual(summary["task_pairs"], 50)
        for label in ("full_traces", "write_calls_only"):
            self.assertEqual(summary[label]["equivalent"] + summary[label]["different"], 50)
        tasks = result["tasks"]
        self.assertEqual(summary["full_traces"]["equivalent"], sum(t["full"]["equivalent"] for t in tasks))
        self.assertEqual(summary["write_calls_only"]["equivalent"], sum(t["writes"]["equivalent"] for t in tasks))
        for task in tasks:
            # Equal full traces imply equal write calls.
            self.assertTrue(task["writes"]["equivalent"] or not task["full"]["equivalent"])

    def test_oracle_catches_a_wrong_adapter_digest(self):
        row = row_for("1")
        wrong = adapt_call_record(row)
        wrong["events"][3] = dict(wrong["events"][3], digest="0" * 64)
        with patch.object(tau2_airline, "adapt_call_record", return_value=wrong), \
                self.assertRaises(tau2_airline.AirlineError):
            tau2_airline.check_episode(row)

    def test_loader_rejects_an_edited_or_ambiguous_file(self):
        lines = tau2_airline.DATA.read_text(encoding="utf-8").splitlines()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "episodes.jsonl"
            path.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
            with self.assertRaises(tau2_airline.AirlineError):
                tau2_airline.load(path)
            path.write_text("\n".join(lines[:-1] + ['{"seed": 1, "seed": 2}']) + "\n", encoding="utf-8")
            with self.assertRaises(tau2_airline.AirlineError):
                tau2_airline.load(path)
            # A CRLF checkout of the unchanged file loads.
            path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
            self.assertEqual(len(tau2_airline.load(path)), 100)

    def test_check_mode_fails_on_a_changed_result(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.json"
            path.write_text("{}\n", encoding="utf-8")
            with patch.object(tau2_airline, "RESULT", path), patch("builtins.print"):
                self.assertEqual(tau2_airline.main(["--check"]), 1)
            path.write_text(tau2_airline.render(tau2_airline.run()), encoding="utf-8")
            with patch.object(tau2_airline, "RESULT", path), patch("builtins.print"):
                self.assertEqual(tau2_airline.main(["--check"]), 0)


if __name__ == "__main__":
    unittest.main()

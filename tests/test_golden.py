from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import golden  # noqa: E402


def vector(values: dict[tuple[tuple[str, str], ...], float]) -> dict:
    return {
        "resultType": "vector",
        "result": [
            {"metric": dict(labels), "value": [1797718500.0, value]}
            for labels, value in values.items()
        ],
    }


def matrix(values: dict[tuple[tuple[str, str], ...], list[tuple[float, float]]]) -> dict:
    return {
        "resultType": "matrix",
        "result": [
            {"metric": dict(labels), "values": [[ts, value] for ts, value in points]}
            for labels, points in values.items()
        ],
    }


class DatasetTests(unittest.TestCase):
    def test_dataset_shape_and_labels(self) -> None:
        series, samples_per_series = golden.build_dataset(1797718500, "testrun")
        self.assertEqual(samples_per_series, 31)
        self.assertEqual(len(series), 15)
        self.assertEqual(sum(len(samples) for _, samples in series), 465)
        names = {labels["__name__"] for labels, _ in series}
        self.assertEqual(
            names,
            {
                "gold_counter_total",
                "gold_gauge",
                "gold_hist_duration_seconds_bucket",
                "gold_hist_duration_seconds_count",
                "gold_hist_duration_seconds_sum",
            },
        )
        for labels, samples in series:
            self.assertEqual(labels["golden_run"], "testrun")
            self.assertEqual(len(samples), 31)
            timestamps = [timestamp for timestamp, _ in samples]
            self.assertEqual(timestamps, sorted(timestamps))
            self.assertEqual(timestamps[0] % 10000, 0)
            self.assertTrue(all(0 <= value for _, value in samples))

    def test_dataset_is_deterministic_for_same_inputs(self) -> None:
        first, _ = golden.build_dataset(1797718500, "abc")
        second, _ = golden.build_dataset(1797718500, "abc")
        self.assertEqual(first, second)


class CompareInstantTests(unittest.TestCase):
    def test_equal_vectors_pass(self) -> None:
        data = vector({(("__name__", "g"),): 12.5, (("__name__", "g"), ("service", "api")): 7.0})
        result = golden.compare_instant(data, data, 1e-6)
        self.assertTrue(result["passed"])
        self.assertEqual(result["max_absolute_difference"], 0.0)

    def test_missing_and_extra_series_fail(self) -> None:
        ref = vector({(("__name__", "g"),): 1.0})
        subj = vector({(("__name__", "g"), ("service", "api")): 1.0})
        result = golden.compare_instant(ref, subj, 1e-6)
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["missing_series"]), 1)
        self.assertEqual(len(result["extra_series"]), 1)

    def test_value_tolerance(self) -> None:
        ref = vector({(("__name__", "g"),): 100.0})
        close = vector({(("__name__", "g"),): 100.00015})
        far = vector({(("__name__", "g"),): 100.02})
        self.assertFalse(golden.compare_instant(ref, close, 1e-6)["passed"])
        self.assertTrue(golden.compare_instant(ref, close, 1e-4)["passed"])
        self.assertFalse(golden.compare_instant(ref, far, 1e-4)["passed"])

    def test_wrong_result_type_raises(self) -> None:
        with self.assertRaises(ValueError):
            golden.compare_instant({"resultType": "matrix", "result": []}, {"resultType": "matrix", "result": []}, 1e-6)


class CompareRangeTests(unittest.TestCase):
    def test_equal_matrices_pass(self) -> None:
        data = matrix({(("__name__", "g"),): [(1797718500.0, 1.0), (1797718530.0, 2.0)]})
        result = golden.compare_range(data, data, 1e-6)
        self.assertTrue(result["passed"])
        self.assertEqual(result["max_timestamp_difference_seconds"], 0.0)

    def test_point_count_mismatch_fails(self) -> None:
        ref = matrix({(("__name__", "g"),): [(1797718500.0, 1.0), (1797718530.0, 2.0)]})
        subj = matrix({(("__name__", "g"),): [(1797718500.0, 1.0)]})
        result = golden.compare_range(ref, subj, 1e-6)
        self.assertFalse(result["passed"])
        self.assertEqual(result["mismatches"][0]["reason"], "point_count_mismatch")

    def test_timestamp_drift_fails(self) -> None:
        ref = matrix({(("__name__", "g"),): [(1797718500.0, 1.0)]})
        subj = matrix({(("__name__", "g"),): [(1797718501.0, 1.0)]})
        result = golden.compare_range(ref, subj, 1e-6)
        self.assertFalse(result["passed"])

    def test_value_difference_fails(self) -> None:
        ref = matrix({(("__name__", "g"),): [(1797718500.0, 1.0)]})
        subj = matrix({(("__name__", "g"),): [(1797718500.0, 1.25)]})
        result = golden.compare_range(ref, subj, 1e-6)
        self.assertFalse(result["passed"])


class GoldenCasesTests(unittest.TestCase):
    def test_case_file_covers_required_promql_features(self) -> None:
        doc = json.loads((ROOT / "scripts/golden_cases.json").read_text(encoding="utf-8"))
        cases = doc["cases"]
        self.assertEqual(len(cases), 30)
        ids = [case["id"] for case in cases]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(case["kind"] in {"instant", "range"} for case in cases))
        self.assertTrue(all(case.get("description") and case.get("expr") for case in cases))
        self.assertEqual(sum(1 for case in cases if case["kind"] == "range"), 2)
        combined = "\n".join(case["expr"] for case in cases)
        for token in ("rate(", "increase(", "histogram_quantile", "sum by", "topk(", "offset", "absent(", "=~", "!~"):
            self.assertIn(token, combined)
        self.assertIn("gold_hist_duration_seconds_bucket", combined)
        self.assertIn("range_sum_rate", ids)


if __name__ == "__main__":
    unittest.main()

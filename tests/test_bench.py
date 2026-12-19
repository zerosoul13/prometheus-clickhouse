from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from lib.http import matrix_to_map, parse_prom_text_metrics, parse_prom_text_value, vector_to_map  # noqa: E402


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


bench = load_module("bench_harness", ROOT / "bench/harness/bench.py")
generator = load_module("bench_generator", ROOT / "bench/harness/generator.py")


class PercentileTests(unittest.TestCase):
    def test_percentiles_and_summary(self) -> None:
        values = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]
        self.assertEqual(bench.percentile([], 0.95), 0.0)
        self.assertEqual(bench.percentile(values, 0.50), 50.0)
        self.assertEqual(bench.percentile(values, 0.95), 100.0)
        self.assertEqual(bench.percentile(values, 0.99), 100.0)
        summary = bench.load_latency_summary(values)
        self.assertEqual(summary["count"], 10)
        self.assertEqual(summary["min_ms"], 10.0)
        self.assertEqual(summary["max_ms"], 100.0)
        self.assertLessEqual(summary["p50_ms"], summary["p95_ms"])
        self.assertLessEqual(summary["p95_ms"], summary["p99_ms"])
        empty = bench.load_latency_summary([])
        self.assertEqual(empty["count"], 0)
        self.assertEqual(empty["p99_ms"], 0.0)


class ScenarioConfigTests(unittest.TestCase):
    def test_expected_scenarios_and_budgets(self) -> None:
        ids = [scenario["id"] for scenario in bench.SCENARIOS]
        self.assertEqual(
            ids,
            ["baseline", "sustained_write", "high_cardinality", "concurrent_query_mix", "short_soak"],
        )
        self.assertEqual(len(ids), len(set(ids)))
        for scenario in bench.SCENARIOS:
            self.assertGreater(scenario["duration_seconds"], 0)
            self.assertGreaterEqual(scenario["query_workers"], 1)
            self.assertIn("min_flush_points_per_second", scenario["budgets"])
            self.assertIn("max_query_p95_ms", scenario["budgets"])
            self.assertIn("max_query_error_rate", scenario["budgets"])
            self.assertIn("max_write_error_rate", scenario["budgets"])

    def test_query_mix_has_instant_and_range(self) -> None:
        kinds = {case["kind"] for case in bench.QUERY_MIX}
        self.assertEqual(kinds, {"instant", "range"})
        ids = [case["id"] for case in bench.QUERY_MIX]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("rate_total", ids)
        self.assertIn("histogram_p95", ids)
        self.assertIn("range_rate", ids)
        for case in bench.QUERY_MIX:
            if case["kind"] == "range":
                self.assertGreater(case["range_seconds"], 0)
                self.assertGreater(case["step_seconds"], 0)


class MetricParsingTests(unittest.TestCase):
    def test_generator_live_series_count_matches_gauge(self) -> None:
        text = generator.render_live(10.0, 3)
        lines = [line for line in text.splitlines() if line and not line.startswith("#")]
        self.assertEqual(len(lines), 51)
        parsed = parse_prom_text_metrics(text)
        self.assertEqual(sum(len(rows) for rows in parsed.values()), 51)
        self.assertEqual(parse_prom_text_value(text, "demo_up", {"service": "payments"}), 1.0)

    def test_generator_bench_series_count_matches_contract(self) -> None:
        for configured in (50, 500, 3000):
            text = generator.render_bench(10.0, configured, 4)
            lines = [line for line in text.splitlines() if line and not line.startswith("#")]
            self.assertEqual(len(lines), configured + 70)
            parsed = parse_prom_text_metrics(text)
            self.assertEqual(len(parsed["bench_workload_value"]), configured)
            self.assertEqual(len(parsed["bench_requests_total"]), 20)
            self.assertEqual(len(parsed["bench_request_duration_seconds_bucket"]), 5 * 8)

    def test_parse_text_sums_labeled_metrics(self) -> None:
        text = "# HELP x\nx{a=\"1\"} 2\nx{a=\"2\"} 3.5\n# TYPE y gauge\ny 4\n"
        parsed = parse_prom_text_metrics(text)
        self.assertEqual(sum(value for _, value in parsed["x"]), 5.5)
        self.assertEqual(bench.parse_text_metrics(text), {"x": 5.5, "y": 4.0})

    def test_vector_and_matrix_map_conversion(self) -> None:
        vector = {
            "resultType": "vector",
            "result": [{"metric": {"b": "2", "a": "1"}, "value": [100.0, 7.5]}],
        }
        mapped = vector_to_map(vector)
        self.assertEqual(mapped, {(("a", "1"), ("b", "2")): 7.5})
        matrix = {
            "resultType": "matrix",
            "result": [{"metric": {"__name__": "g"}, "values": [[100.0, 1.0], [130.0, 2.0]]}],
        }
        self.assertEqual(matrix_to_map(matrix), {(("__name__", "g"),): [(100.0, 1.0), (130.0, 2.0)]})


if __name__ == "__main__":
    unittest.main()

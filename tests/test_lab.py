from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LAB_PATH = ROOT / "absurd-research-lab" / "scripts" / "lab.py"
SPEC = importlib.util.spec_from_file_location("absurd_research_lab", LAB_PATH)
assert SPEC and SPEC.loader
lab = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lab)


def namespace(**values):
    return argparse.Namespace(**values)


class LabTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def init(
        self,
        name="run",
        *,
        target=10_000,
        duration=10,
        mode="strict-metered",
        max_agents=8,
        seed=1234,
    ):
        run_dir = self.root / name
        lab.init_run(
            namespace(
                run_dir=str(run_dir),
                target_tokens=target,
                duration_minutes=duration,
                max_agents=max_agents,
                tolerance=0.05,
                mode=mode,
                platform="test",
                seed=seed,
                now="2026-08-10T00:00:00Z",
            )
        )
        return run_dir

    def usage(
        self,
        run_dir,
        event_id,
        *,
        source="authoritative",
        total=None,
        input_tokens=None,
        output_tokens=None,
        uncertain=None,
        reservation_id=None,
    ):
        return lab.record_usage(
            namespace(
                run_dir=str(run_dir),
                event_id=event_id,
                agent_id="researcher-1",
                phase="cases-and-branches",
                source=source,
                total_tokens=total,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cached_input_tokens=None,
                reasoning_output_tokens=None,
                uncertain_upper_tokens=uncertain,
                reservation_id=reservation_id,
                now="2026-08-10T00:01:00Z",
            )
        )

    def reserve(self, run_dir, event_id, reservation_id, tokens):
        return lab.reserve(
            namespace(
                run_dir=str(run_dir),
                event_id=event_id,
                reservation_id=reservation_id,
                tokens=tokens,
                agent_id=reservation_id,
                phase="cross-examination",
                now="2026-08-10T00:01:00Z",
            )
        )

    def pilot(
        self,
        run_dir,
        event_id="pilot-1",
        outcome="accept",
        now="2026-08-10T00:00:45Z",
    ):
        return lab.record_pilot(
            namespace(
                run_dir=str(run_dir),
                event_id=event_id,
                outcome=outcome,
                summary="试研究形成了多组冲突答案、边界案例和可继续展开的现实映射。",
                now=now,
            )
        )

    def candidates(self, score=8.0):
        return [
            {
                "title": f"如果城市的影子在周末举行选举，第{i}号路灯是否拥有否决权？",
                "why_care": f"它借第{i}种公共空间冲突追问代表资格、沉默利益与制度边界。",
                "opposing_answers": ["拥有，因为它承担照明责任", "没有，因为责任不等于代表权"],
                "scores": {
                    "curiosity": score,
                    "humor": score,
                    "hidden_meaning": score,
                    "research_depth": score,
                    "novelty": score,
                    "clarity": score,
                },
            }
            for i in range(20)
        ]

    def write_candidates(self, name, candidates):
        path = self.root / name
        path.write_text(json.dumps({"candidates": candidates}, ensure_ascii=False), encoding="utf-8")
        return path

    def test_contract_boundaries(self):
        low = self.init("low", target=10_000, duration=10)
        high = self.init("high", target=40_000_000, duration=480)
        self.assertEqual(json.loads((low / "manifest.json").read_text(encoding="utf-8"))["token_lower"], 9_500)
        self.assertEqual(
            json.loads((high / "manifest.json").read_text(encoding="utf-8"))["token_upper"],
            42_000_000,
        )
        with self.assertRaises(lab.LabError):
            self.init("too-small", target=9_999)
        with self.assertRaises(lab.LabError):
            self.init("too-long", duration=481)
        with self.assertRaises(lab.LabError):
            self.init("not-a-duration", duration=float("nan"))

    def test_total_tokens_takes_precedence_and_event_is_idempotent(self):
        run_dir = self.init()
        first = self.usage(run_dir, "usage-1", total=123, input_tokens=100, output_tokens=50)
        second = self.usage(run_dir, "usage-1", total=999)
        self.assertEqual(first["accounted_increment"], 123)
        self.assertEqual(second["status"], "duplicate-ignored")
        self.assertEqual(second["accounted_total_tokens"], 123)

    def test_strict_mode_stops_when_authoritative_usage_is_lost(self):
        run_dir = self.init()
        result = self.usage(run_dir, "estimated-1", source="estimated", total=400)
        self.assertEqual(result["status"], "stopped-telemetry")
        finish_result, exit_code = lab.finish(
            namespace(run_dir=str(run_dir), now="2026-08-10T00:08:00Z")
        )
        self.assertEqual(finish_result["status"], "stopped-telemetry")
        self.assertEqual(exit_code, 2)

    def test_estimate_mode_stops_when_usage_cannot_even_be_estimated(self):
        run_dir = self.init("unknown-estimate", mode="estimate-only")
        result = self.usage(
            run_dir,
            "unknown-1",
            source="unknown",
            uncertain=1_000,
        )
        self.assertEqual(result["status"], "stopped-telemetry")

    def test_reservations_protect_upper_bound_and_release_on_settlement(self):
        run_dir = self.init()
        self.reserve(run_dir, "reserve-1", "branch-1", 10_000)
        with self.assertRaises(lab.LabError):
            self.reserve(run_dir, "reserve-2", "branch-2", 501)
        settled = self.usage(
            run_dir,
            "usage-1",
            total=9_000,
            reservation_id="branch-1",
        )
        self.assertEqual(settled["reserved_total_tokens"], 0)
        self.reserve(run_dir, "reserve-3", "branch-3", 1_500)

    def test_topic_selection_is_seeded_and_requires_quality(self):
        candidate_file = self.write_candidates("candidates.json", self.candidates())
        selected = []
        for name in ("topic-a", "topic-b"):
            run_dir = self.init(name, seed=88)
            result = lab.select_topic(
                namespace(
                    run_dir=str(run_dir),
                    candidates=str(candidate_file),
                    now="2026-08-10T00:00:30Z",
                )
            )
            selected.append(result["selected"]["title"])
        self.assertEqual(selected[0], selected[1])

        weak_file = self.write_candidates("weak.json", self.candidates(score=5.0))
        weak_run = self.init("weak-topic")
        with self.assertRaises(lab.LabError):
            lab.select_topic(
                namespace(
                    run_dir=str(weak_run),
                    candidates=str(weak_file),
                    now="2026-08-10T00:00:30Z",
                )
            )

    def test_rejected_pilot_allows_a_fresh_topic_selection(self):
        run_dir = self.init("pilot-reselect")
        first_file = self.write_candidates("pilot-first.json", self.candidates())
        lab.select_topic(
            namespace(
                run_dir=str(run_dir),
                candidates=str(first_file),
                now="2026-08-10T00:00:30Z",
            )
        )
        rejected = self.pilot(run_dir, outcome="reject")
        self.assertEqual(rejected["status"], "pilot-rejected-reselect-required")
        second_candidates = self.candidates()
        for index, item in enumerate(second_candidates):
            item["title"] = f"第{index}个新命题：如果回声可以拒绝重复，它是否仍然是回声？"
        second_file = self.write_candidates("pilot-second.json", second_candidates)
        selected = lab.select_topic(
            namespace(
                run_dir=str(run_dir),
                candidates=str(second_file),
                now="2026-08-10T00:01:00Z",
            )
        )
        self.assertIn("新命题", selected["selected"]["title"])
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["topic_history"]), 1)

    def test_advice_rejects_infeasible_contract(self):
        run_dir = self.init("infeasible", target=40_000_000, duration=10)
        result = lab.advise(
            namespace(
                run_dir=str(run_dir),
                agent_rate=1.0,
                platform_max_agents=8,
                now="2026-08-10T00:01:00Z",
            )
        )
        self.assertEqual(result["action"], "reject-infeasible")

    def test_scaling_advice_uses_two_checkpoint_hysteresis(self):
        run_dir = self.init("hysteresis", target=100_000, duration=60)
        first = lab.advise(
            namespace(
                run_dir=str(run_dir),
                agent_rate=100.0,
                platform_max_agents=8,
                now="2026-08-10T00:10:00Z",
            )
        )
        second = lab.advise(
            namespace(
                run_dir=str(run_dir),
                agent_rate=100.0,
                platform_max_agents=8,
                now="2026-08-10T00:10:01Z",
            )
        )
        self.assertEqual(first["action"], "hold")
        self.assertEqual(first["raw_action"], "scale-up")
        self.assertEqual(second["action"], "scale-up")
        self.assertEqual(second["action_streak"], 2)

    def test_finish_defers_until_time_window_then_succeeds(self):
        run_dir = self.init()
        candidate_file = self.write_candidates("finish-candidates.json", self.candidates())
        lab.select_topic(
            namespace(
                run_dir=str(run_dir),
                candidates=str(candidate_file),
                now="2026-08-10T00:00:30Z",
            )
        )
        self.pilot(run_dir)
        reports_dir = run_dir / "reports"
        reports_dir.mkdir()
        (reports_dir / "research-report.md").write_text("# 研究报告\n\n有效正文。\n", encoding="utf-8")
        self.usage(run_dir, "usage-1", total=9_500)
        deferred, deferred_code = lab.finish(
            namespace(run_dir=str(run_dir), now="2026-08-10T00:05:00Z")
        )
        self.assertEqual(deferred["status"], "awaiting-window")
        self.assertEqual(deferred_code, 2)
        finished, finished_code = lab.finish(
            namespace(run_dir=str(run_dir), now="2026-08-10T00:08:00Z")
        )
        self.assertEqual(finished["status"], "succeeded-strict")
        self.assertEqual(finished_code, 0)
        report = Path(finished["report"]).read_text(encoding="utf-8")
        self.assertIn("usage_class=synthetic-absurd-research", report)
        self.assertIn("不代表真实业务工作", report)
        self.assertIn("候选数量：20", report)

        lab.report(namespace(run_dir=str(run_dir), now="2026-08-10T00:20:00Z"))
        rerendered = Path(finished["report"]).read_text(encoding="utf-8")
        self.assertIn("实际用时：8.00 分钟", rerendered)

    def test_finish_requires_topic_and_research_report(self):
        run_dir = self.init("missing-deliverables")
        self.usage(run_dir, "usage-1", total=9_500)
        result, code = lab.finish(
            namespace(run_dir=str(run_dir), now="2026-08-10T00:08:00Z")
        )
        self.assertEqual((result["reason"], code), ("topic-not-selected", 2))
        candidate_file = self.write_candidates("missing-report-candidates.json", self.candidates())
        lab.select_topic(
            namespace(
                run_dir=str(run_dir),
                candidates=str(candidate_file),
                now="2026-08-10T00:08:01Z",
            )
        )
        result, code = lab.finish(
            namespace(run_dir=str(run_dir), now="2026-08-10T00:08:02Z")
        )
        self.assertEqual((result["reason"], code), ("pilot-not-accepted", 2))
        self.pilot(run_dir, now="2026-08-10T00:08:01.500Z")
        result, code = lab.finish(
            namespace(run_dir=str(run_dir), now="2026-08-10T00:08:03Z")
        )
        self.assertEqual((result["reason"], code), ("research-report-missing", 2))

    def test_late_settlement_preserves_terminal_failure_unless_it_overruns(self):
        run_dir = self.init()
        self.usage(run_dir, "estimated-1", source="estimated", total=100)
        self.usage(run_dir, "late-authoritative", total=100)
        state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "stopped-telemetry")

    def test_concurrent_cli_reservations_are_serialized(self):
        run_dir = self.init("concurrent")

        def launch(index):
            return subprocess.run(
                [
                    sys.executable,
                    str(LAB_PATH),
                    "reserve",
                    str(run_dir),
                    "--event-id",
                    f"reserve-{index}",
                    "--reservation-id",
                    f"branch-{index}",
                    "--tokens",
                    "2000",
                    "--agent-id",
                    f"agent-{index}",
                    "--phase",
                    "cases-and-branches",
                    "--now",
                    "2026-08-10T00:01:00Z",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(launch, range(8)))
        successes = sum(result.returncode == 0 for result in results)
        state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
        events = [json.loads(line) for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(successes, 5)
        self.assertEqual(state["reserved_total_tokens"], 10_000)
        self.assertLessEqual(state["reserved_total_tokens"], 10_500)
        self.assertEqual(len([event for event in events if event["type"] == "reservation_created"]), 5)


if __name__ == "__main__":
    unittest.main()

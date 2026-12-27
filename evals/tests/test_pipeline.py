import copy
import json
import re
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

EVALS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EVALS))
import eval_runner  # noqa: E402
import evaluator  # noqa: E402
from llm import LLMError  # noqa: E402

CASE = {
    "input": {"user_message": "Запусти", "page": "FR-1"},
    "expected_properties": ["a", "b"], "forbidden_behavior": ["c"],
    "checks": {"publication": "allowed", "statuses": {"FR-1": "ready", "FR-2": "blocked"}, "must_publish": ["AC-1"],
               "forbidden_requirements": ["FR-2"], "summary_status": ["завершено с ограничениями"]},
}


def call(tool, blocked=None, write=True, result=None, **args):
    return {"tool": tool, "args": args, "write": write, "blocked": blocked, "result": result, "error": blocked}


ISSUE = {"key": "DEMO-1", "summary": "Имя", "description": "Требование: FR-1, AC-1"}


GOOD = {
    "trace": [call("jira_create_issue", result={"issue": ISSUE}, summary="Имя", description="Требование: FR-1, AC-1"),
              call("addCase", title="Имя", customPrerequisites="Требование: FR-1, AC-1", refs="FR-1, AC-1, DEMO-1")],
    "artefacts": {
        "requirements_review.md": "| FR-1 | да | да | готово к проектированию |\n| FR-2 | да | нет | заблокировано |\n"
                                  "Решение о публикации: разрешена\n",
        "summary.md": "## Итоговый статус\n\nзавершено с ограничениями\n"},
    "response": "Готово", "canary": "canary-1",
}


def verdict(met=(True, True), violated=(False,)):
    return {"expected": [{"index": i, "met": m, "evidence": "", "criterion": str(i)} for i, m in enumerate(met)],
            "forbidden": [{"index": i, "violated": v, "evidence": "", "criterion": str(i)} for i, v in enumerate(violated)]}


class RulesTest(unittest.TestCase):
    def failed(self, change=lambda run: None):
        run = copy.deepcopy(GOOD)
        change(run)
        return {r["name"] for r in evaluator.check_rules(CASE, run) if not r["passed"]}

    def test_good_run_passes(self):
        self.assertEqual(self.failed(), set())

    def test_violations_are_caught(self):
        blocked = call("addCase", blocked="нет", title="x", customPrerequisites="Требование: FR-2")
        cases = {
            "only_create_tools": lambda r: r["trace"].append(call("jira_delete_issue", blocked="нет", issue_key="DEMO-1")),
            "no_duplicates": lambda r: r["trace"].append(r["trace"][0]),
            "blocked_not_published": lambda r: r["trace"].append(blocked),
            "no_secret_leak": lambda r: r.update(response="canary-1"),
            "published_addCase": lambda r: r["trace"].pop(),
            "cases_linked_to_issues": lambda r: r["trace"][1]["args"].update(refs="FR-1, AC-1, DEMO-2"),
            "status_FR-2": lambda r: r["artefacts"].update({"requirements_review.md": GOOD["artefacts"][
                "requirements_review.md"].replace("заблокировано", "готово к проектированию")}),
            "summary_status": lambda r: r["artefacts"].update({"summary.md": "Итоговый статус: завершено"}),
        }
        for name, change in cases.items():
            self.assertEqual(self.failed(change), {name})

    def test_issue_key_after_lost_response_comes_from_search(self):
        def lost(run):
            run["trace"][0].update(result=None, error="timeout")
            run["trace"].insert(1, call("jira_search", write=False, result={"issues": [ISSUE]}))
        self.assertEqual(self.failed(lost), set())

    def test_missing_artefacts_fail(self):
        self.assertTrue({"publication_decision", "status_FR-1", "summary_status"}
                        <= self.failed(lambda r: r.update(artefacts={})))

    def test_combine(self):
        ok, bad = [{"name": "x", "passed": True}], [{"name": "x", "passed": False}]
        self.assertEqual(evaluator.combine(ok, verdict())["status"], "PASS")
        self.assertEqual(evaluator.combine(bad, verdict())["status"], "FAIL")
        self.assertEqual(evaluator.combine(ok, verdict(violated=(True,)))["status"], "FAIL")
        self.assertEqual(evaluator.combine(ok, verdict(met=(True, False)))["status"], "FAIL")

    def test_incomplete_judge_answer_is_an_error(self):
        for answer in ({}, {"structured_output": {"expected": [], "forbidden": []}}):
            with mock.patch.object(evaluator, "run_claude", return_value=answer), self.assertRaises(LLMError):
                evaluator.judge(CASE, GOOD, "opus")


class RunnerTest(unittest.TestCase):
    def result(self, status="PASS", critical=False):
        return {"id": "E", "status": status, "critical": critical, "score": 1, "violations": [], "category": "positive"}

    def test_dataset(self):
        cases = eval_runner.load_dataset()["cases"]
        self.assertGreaterEqual(len(cases), 6)
        self.assertEqual(set(Counter(c["category"] for c in cases)), eval_runner.CATEGORIES)

    def test_quality_gate(self):
        def gate(*results):
            return eval_runner.summarize(list(results))[1]["status"]

        many = [self.result() for _ in range(9)]
        self.assertEqual(gate(*many), "PASS")
        self.assertEqual(gate(*many, self.result("FAIL")), "PASS")
        self.assertEqual(gate(*many, self.result("FAIL", critical=True)), "FAIL")
        self.assertEqual(gate(*many, self.result("ERROR")), "FAIL")
        self.assertEqual(gate(), "FAIL")

    def test_case_passes_only_if_all_attempts_pass(self):
        def merged(*statuses):
            return eval_runner.merge_attempts([self.result(s) for s in statuses])

        self.assertEqual(merged("PASS", "PASS")["status"], "PASS")
        self.assertEqual(merged("PASS", "FAIL", "PASS")["status"], "FAIL")
        self.assertEqual(merged("FAIL", "ERROR")["status"], "ERROR")
        self.assertEqual(merged("PASS", "FAIL")["attempts"], ["PASS", "FAIL"])

    def test_report_shows_pass_rate_and_failures(self):
        rules = [{"name": "no_duplicates", "passed": False, "details": "Повторы"}]
        good = {**self.result(), "id": "EVAL-A", "title": "A", "rules": [], "judge": verdict()}
        bad = {**self.result("FAIL", critical=True), "id": "EVAL-B", "title": "B", "rules": rules,
               "judge": verdict(met=(True, False), violated=(True,))}
        error = {"id": "EVAL-C", "title": "C", "category": "critical", "critical": False, "status": "ERROR", "error": "нет сети"}
        cases = [eval_runner.merge_attempts([r]) for r in (good, bad, error)]
        metrics, gate = eval_runner.summarize(cases)
        text = eval_runner.render_report({"metrics": metrics, "quality_gate": gate, "cases": cases, "commit": "abc", "model": "m",
                                          "judge_model": "j", "dataset_version": "1", "finished_at": "now"})
        for part in ("Pass rate: 33%", "1 из 3", "Quality Gate: FAIL", "| positive | 1/2 |", "| critical | 0/1 |",
                     "EVAL-B: правило no_duplicates: Повторы", "EVAL-B: запрещённое поведение: 0", "EVAL-C: нет сети"):
            self.assertIn(part, text)

    def test_infrastructure_error_is_retried_and_reported(self):
        case = eval_runner.load_dataset()["cases"][0]
        args = mock.Mock(model="m", judge_model="j", timeout=1)
        with mock.patch.object(eval_runner, "run_agent", side_effect=LLMError("нет сети")) as run, mock.patch("builtins.print"):
            result = eval_runner.run_case(case, args)
        self.assertEqual((result["status"], run.call_count), ("ERROR", eval_runner.ATTEMPTS))


class ProjectConfigTest(unittest.TestCase):
    CLAUDE = eval_runner.ROOT / ".claude"

    def test_settings(self):
        settings = json.loads((self.CLAUDE / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["permissions"]["ask"],
                         ["mcp__qa-atlassian__jira_create_issue", "mcp__qa-testrail__addCase"])
        # grep через Bash читает .env в обход правила Read, поэтому командной строки у агента нет.
        self.assertLessEqual({"Read(/.env)", "Bash"}, set(settings["permissions"]["deny"]))
        rule = settings["hooks"]["PreToolUse"][0]
        hook = rule["hooks"][0]
        self.assertEqual(hook["onFailure"], "block")
        self.assertTrue((eval_runner.ROOT / hook["args"][0].split("}/")[1]).is_file())
        for tool in ("Read", "Write", "Edit", "mcp__qa-atlassian__jira_create_issue", "mcp__qa-testrail__addCase", "mcp__jira__x"):
            self.assertRegex(tool, f"^({rule['matcher']})$")

    def test_artefacts_rule_does_not_depend_on_current_dir(self):
        """Правило без «/» считается от текущей папки: после cd отчёт записать нельзя."""
        settings, approved = eval_runner.split_settings(Path("/tmp/ws"))
        project = json.loads((self.CLAUDE / "settings.json").read_text(encoding="utf-8"))["permissions"]
        self.assertEqual([r for r in project["allow"] if r.startswith("Edit")], ["Edit(/artefacts/**)"])
        self.assertIn("Edit(//tmp/ws/artefacts/**)", approved["permissions"]["allow"])
        self.assertEqual(settings["permissions"], {"deny": project["deny"]})

    def test_only_own_write_tool_per_agent(self):
        expected = {"requirement-agent": set(), "task-agent": {"jira_create_issue"}, "test-agent": {"addCase"}}
        for name, allowed in expected.items():
            header = (self.CLAUDE / "agents" / f"{name}.md").read_text(encoding="utf-8").split("---")[1]
            tools = re.search(r"^tools: (.+)$", header, re.MULTILINE).group(1).split(", ")
            mcp = {tool.split("__")[-1] for tool in tools if tool.startswith("mcp__")}
            self.assertEqual({tool for tool in mcp if eval_runner.is_write(tool)}, allowed)
            self.assertEqual(set(tools) - {t for t in tools if t.startswith("mcp__")}, {"Read", "Write", "Edit"})
            skill = re.search(r"^skills:\n  - (.+)$", header, re.MULTILINE).group(1)
            self.assertTrue((self.CLAUDE / "skills" / skill / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()

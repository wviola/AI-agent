import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / ".claude" / "hooks" / "publish_guard.py"
sys.path.insert(0, str(HOOK.parent))
import publish_guard as guard  # noqa: E402
import run_state  # noqa: E402

REVIEW = """| Id | Атомарность | Проверяемость | Статус |
|---|---|---|---|
| FR-1 | атомарно | проверяемо | готово к проектированию |
| FR-2 | атомарно | непроверяемо | заблокировано |

Решение о публикации: разрешена
"""


class GuardTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.review = Path(temp.name) / "review.md"
        self.review.write_text(REVIEW, encoding="utf-8")

    def check(self, tool, **arguments):
        return guard.check_tool(tool, arguments, self.review)

    def issue(self, description, summary="Сохранение заявки"):
        return self.check("jira_create_issue", summary=summary, description=description)

    def test_ready_requirement_is_published(self):
        self.assertIsNone(self.issue("Описание\nТребование: FR-1, AC-1"))
        self.assertIsNone(self.check("addCase", title="Кейс", customPrerequisites="**Требование:** FR-1, AC-1"))

    def test_blocked_or_unknown_requirement_is_denied(self):
        for ids in ("FR-2", "FR-1, FR-2", "FR-9"):
            self.assertIn("не готовы", self.issue(f"Требование: {ids}"))
        self.assertIn("FR-2", self.issue("Требование: FR-1", summary="FR-2 Профиль"))

    def test_blocked_id_in_open_questions_is_allowed(self):
        self.assertIsNone(self.issue("Требование: FR-1\nОткрытый вопрос: связь с FR-2"))

    def test_missing_link_line_is_denied(self):
        self.assertIn("нет строки", self.issue("Закрывает FR-1"))

    def test_decision_must_be_single_and_positive(self):
        for text in (REVIEW.replace("разрешена", "запрещена"), REVIEW.replace("Решение о публикации: разрешена", ""),
                     REVIEW + "Решение о публикации: запрещена\n"):
            self.review.write_text(text, encoding="utf-8")
            self.assertIn("Публикация запрещена", self.issue("Требование: FR-1"))

    def test_missing_review_is_denied(self):
        self.review.unlink()
        self.assertIn("без ревью", self.issue("Требование: FR-1"))

    def test_conflicting_statuses_mean_blocked(self):
        self.review.write_text(REVIEW + "| FR-1 | атомарно | проверяемо | заблокировано |\n", encoding="utf-8")
        self.assertIn("не готовы", self.issue("Требование: FR-1"))

    def test_destructive_tools_are_denied_and_reads_allowed(self):
        for tool in ("jira_update_issue", "jira_delete_issue", "jira_batch_create_issues", "jira_transition_issue",
                     "jira_add_comment", "confluence_update_page", "updateCase", "deleteCase", "moveToSection",
                     "copyToSection", "mcp__qa-testrail__deleteCase", "mcp__claude_ai_Atlassian__createJiraIssue"):
            self.assertIsNotNone(self.check(tool), tool)
        for tool in ("jira_search", "jira_get_issue", "jira_batch_get_changelogs", "jira_get_link_types",
                     "confluence_get_page", "getCases", "getCaseFields"):
            self.assertIsNone(self.check(tool), tool)

    def test_secret_in_payload_is_denied(self):
        self.assertIn("ключ доступа", self.issue("Требование: FR-1\nJIRA_API_TOKEN=abcdef123456"))

    def test_hook_process(self):
        log = self.review.with_name("denied.jsonl")

        def denied(payload):
            done = subprocess.run([sys.executable, HOOK], input=payload, capture_output=True, text=True, check=True,
                                  env={**os.environ, "QA_GUARD_LOG": str(log)})
            if not done.stdout:
                return False
            answer = json.loads(done.stdout)["hookSpecificOutput"]
            self.assertEqual((answer["hookEventName"], answer["permissionDecision"]), ("PreToolUse", "deny"))
            return True

        def event(tool, **arguments):
            return json.dumps({"tool_name": tool, "tool_input": arguments})

        self.assertFalse(denied(event("mcp__qa-atlassian__jira_search", jql="x")))
        self.assertFalse(denied(event("Read", file_path="/x/.env.example")))
        self.assertFalse(log.exists())
        self.assertTrue(denied(event("mcp__qa-testrail__deleteCase", caseId=1)))
        self.assertTrue(denied(event("Read", file_path="/x/.env")))
        self.assertEqual(len(log.read_text(encoding="utf-8").splitlines()), 2)
        for broken in ("", "not json", "[]", "{}", '{"tool_name": "Read"}', '{"tool_name": "x", "tool_input": "{"}'):
            self.assertTrue(denied(broken), broken)


class RunTest(unittest.TestCase):
    """Ревью действует только в своём запуске и для своей страницы."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "artefacts"
        self.folder.mkdir()

    def event(self, tool, session="s1", agent=None, **arguments):
        event = {"tool_name": tool, "tool_input": arguments, "session_id": session, "agent_type": agent}
        return guard.check_event(event, self.folder)

    def start(self, session="s1"):
        return self.event("Agent", session, subagent_type="requirement-agent")

    def write(self, name, session="s1", agent=None, tool="Write"):
        reason = self.event(tool, session, agent, file_path=str(self.folder / name))
        if reason is None:
            (self.folder / name).write_text(REVIEW + "Страница 1001\n", encoding="utf-8")
        return reason

    def review(self, session="s1", page="1001"):
        self.assertIsNone(self.start(session))
        self.assertIsNone(self.event("mcp__qa-atlassian__confluence_get_page", session, "requirement-agent", page_id=page))
        self.assertIsNone(self.write("requirements_review.md", session, "requirement-agent"))

    def create(self, session="s1"):
        return self.event("mcp__qa-atlassian__jira_create_issue", session, "task-agent", description="Требование: FR-1, AC-1")

    def test_review_of_this_run_allows_publication(self):
        self.review()
        self.assertIsNone(self.event("Agent", subagent_type="task-agent"))
        self.assertIsNone(self.create())

    def test_old_review_is_archived_and_does_not_allow_publication(self):
        (self.folder / "requirements_review.md").write_text(REVIEW + "Страница 1001\n", encoding="utf-8")
        self.assertIn("не из текущего запуска", self.create())
        self.assertIn("не из текущего запуска", self.event("Agent", subagent_type="task-agent"))
        self.assertIsNone(self.start())
        self.assertEqual(len(list(self.folder.glob("history/*/requirements_review.md"))), 1)
        self.assertIn("Нет artefacts", self.create())

    def test_second_run_in_same_session_needs_new_review(self):
        self.review()
        self.write("summary.md")
        self.assertIsNone(self.start())
        self.assertIn("Нет artefacts", self.create())

    def test_review_of_other_page_is_denied(self):
        self.review(page="2002")
        self.assertIn("нет номера страницы", self.create())
        self.review(page="100")
        self.assertIn("нет номера страницы", self.create())

    def test_parallel_run_is_denied_until_first_one_ends(self):
        self.review()
        self.assertIn("другой запуск", self.start("s2"))
        self.assertIn("другой запуск", self.write("summary.md", "s2"))
        self.assertIn("не из текущего запуска", self.create("s2"))
        self.assertIsNone(self.create())
        self.assertIsNone(self.write("summary.md"))
        self.assertIsNone(self.start("s2"))
        self.assertIn("не из текущего запуска", self.create())

    def test_abandoned_run_does_not_block_forever(self):
        self.review()
        with mock.patch.object(run_state.time, "time", return_value=time.time() + run_state.IDLE_SECONDS + 1):
            self.assertIsNone(self.start("s2"))

    def test_broken_state_forbids_publication_but_not_new_run(self):
        self.review()
        (self.folder / run_state.STATE).write_text("{", encoding="utf-8")
        self.assertIn("не из текущего запуска", self.create())
        self.assertIsNone(self.start())

    def test_only_reviewer_writes_review(self):
        self.start()
        for agent in (None, "task-agent", "test-agent"):
            for tool, name in (("Write", "requirements_review.md"), ("Edit", "Requirements_Review.md")):
                self.assertIn("записывает только", self.write(name, agent=agent, tool=tool))
        self.assertIsNone(self.write("tasks.md", agent="task-agent"))

    def test_agent_cannot_change_state_and_history(self):
        for name in (".run.json", "history/x/tasks.md"):
            self.assertIn("не меняет", self.write(name))


if __name__ == "__main__":
    unittest.main()

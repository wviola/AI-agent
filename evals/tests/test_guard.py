import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / ".claude" / "hooks" / "publish_guard.py"
sys.path.insert(0, str(HOOK.parent))
import publish_guard as guard  # noqa: E402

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

    def test_only_reviewer_writes_review(self):
        def write(agent=None, tool="Write", path="/x/artefacts/requirements_review.md"):
            return guard.check_event({"tool_name": tool, "tool_input": {"file_path": path}, "agent_type": agent})

        self.assertIsNone(write("requirement-agent"))
        self.assertIsNone(write("task-agent", path="/x/artefacts/tasks.md"))
        for agent in (None, "task-agent", "test-agent"):
            self.assertIn("записывает только", write(agent))
            self.assertIn("записывает только", write(agent, "Edit", "/x/artefacts/Requirements_Review.md"))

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


if __name__ == "__main__":
    unittest.main()

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / ".cursor" / "hooks" / "publish_guard.py"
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
                     "copyToSection", "mcp__qa-testrail__deleteCase", "MCP:jira_delete_issue"):
            self.assertIsNotNone(self.check(tool), tool)
        for tool in ("jira_search", "jira_get_issue", "jira_batch_get_changelogs", "jira_get_link_types",
                     "confluence_get_page", "getCases", "getCaseFields"):
            self.assertIsNone(self.check(tool), tool)

    def test_secret_in_payload_is_denied(self):
        self.assertIn("ключ доступа", self.issue("Требование: FR-1\nJIRA_API_TOKEN=abcdef123456"))

    def test_hook_process(self):
        def run(payload):
            done = subprocess.run([sys.executable, HOOK], input=payload, capture_output=True, text=True, check=True)
            return json.loads(done.stdout)["permission"]

        self.assertEqual(run('{"tool_name": "jira_search", "tool_input": "{}"}'), "allow")
        self.assertEqual(run('{"tool_name": "deleteCase", "tool_input": {"caseId": 1}}'), "deny")
        self.assertEqual(run('{"hook_event_name": "beforeReadFile", "file_path": "/x/.env"}'), "deny")
        self.assertEqual(run('{"hook_event_name": "beforeReadFile", "file_path": "/x/.env.example"}'), "allow")
        for broken in ("", "not json", "[]", "{}", '{"tool_name": "addCase", "tool_input": "{"}'):
            self.assertEqual(run(broken), "deny", broken)


if __name__ == "__main__":
    unittest.main()

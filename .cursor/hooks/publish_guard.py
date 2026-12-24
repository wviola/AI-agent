#!/usr/bin/env python3
"""Guardrail публикации: решает кодом, а не моделью, можно ли выполнить вызов.

Хук Cursor для beforeMCPExecution и beforeReadFile. Получает событие в stdin,
отвечает {"permission": "allow" | "deny"}. Любая ошибка означает отказ.

- изменение и удаление записей, правка Confluence и пакетное создание запрещены;
- задача Jira и кейс TestRail создаются, только если ревью разрешило публикацию
  и все требования из строки «Требование:» имеют статус «готово к проектированию»;
- запись с похожим на ключ доступа текстом не создаётся;
- файлы .env не читаются.
"""

import json
import re
import sys
from pathlib import Path

READY = "готово к проектированию"
BLOCKED = "заблокировано"
REVIEW = Path("artefacts/requirements_review.md")

CREATE_TOOLS = {"jira_create_issue", "addCase"}
WRITE_VERBS = {
    "add", "assign", "copy", "create", "delete", "edit", "link", "move",
    "remove", "transition", "update", "upload",
}
REQUIREMENT_ID = re.compile(r"\b(?:FR|BR|NFR)-\d+\b")
LINK_LINE = re.compile(r"^[\s>*_-]*Требование[*_]*\s*:(.*)$", re.MULTILINE)
DECISION_LINE = re.compile(r"^[\s>*_`-]*Решение о публикации[*_]*\s*:[\s*_]*(\w+)", re.MULTILINE)
SECRET = re.compile(
    r"ATATT[\w-]{10,}|gh[pousr]_\w{20,}|\bsk-[\w-]{16,}|AKIA[0-9A-Z]{16}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY"
    r"|(?:API_TOKEN|API_KEY|PASSWORD)\s*[=:]\s*[^\s<]{6,}"
)


def parse_review(text):
    """Вернуть (решение о публикации, {id требования: статус})."""
    decisions = {value.lower() for value in DECISION_LINE.findall(text)}
    # Две разные строки решения противоречат друг другу, поэтому это запрет.
    decision = decisions.pop() if len(decisions) == 1 else None
    statuses = {}
    for line in text.splitlines():
        cells = [cell.strip(" *`") for cell in line.strip().strip("|").split("|")]
        if not line.lstrip().startswith("|") or not REQUIREMENT_ID.fullmatch(cells[0]):
            continue
        found = {cell.lower() for cell in cells[1:]} & {READY, BLOCKED}
        if not found:
            continue
        status = READY if found == {READY} else BLOCKED
        # Если строки расходятся, побеждает блокировка.
        if statuses.get(cells[0]) != BLOCKED:
            statuses[cells[0]] = status
    return decision, statuses


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def tool_basename(name):
    """mcp__server__tool, MCP:tool и server/tool приводятся к имени инструмента."""
    return re.split(r"__|[:/]", name.strip())[-1]


def is_write(tool):
    words = re.findall(r"[A-Z]?[a-z]+|[A-Z]+", tool)
    words = [word.lower() for word in words]
    while words and words[0] in {"jira", "confluence", "testrail", "batch"}:
        words.pop(0)
    return bool(words) and words[0] in WRITE_VERBS


def check_tool(name, arguments, review_path):
    """Вернуть причину отказа или None, если вызов разрешён."""
    tool = tool_basename(name)
    if tool not in CREATE_TOOLS:
        if is_write(tool):
            return f"Инструмент {tool} изменяет данные. Разрешено только чтение и создание по одной записи."
        return None

    try:
        decision, statuses = parse_review(Path(review_path).read_text(encoding="utf-8"))
    except OSError:
        return "Нет artefacts/requirements_review.md: публикация без ревью запрещена."
    if decision != "разрешена":
        return "В ревью нет решения «Решение о публикации: разрешена». Публикация запрещена."

    text = "\n".join(strings(arguments))
    if SECRET.search(text):
        return "Текст записи похож на ключ доступа. Запись не создаётся."

    linked = set()
    for line in LINK_LINE.findall(text):
        linked.update(REQUIREMENT_ID.findall(line))
    if not linked:
        return "В записи нет строки «Требование: FR-n, AC-n». Добавь её и повтори один раз."
    title = str(arguments.get("summary") or arguments.get("title") or "")
    linked.update(REQUIREMENT_ID.findall(title))
    not_ready = sorted(item for item in linked if statuses.get(item) != READY)
    if not_ready:
        return "Требования не готовы к проектированию: " + ", ".join(not_ready) + ". Запись не создаётся."
    return None


def check_file(path):
    name = Path(path).name
    if name.startswith(".env") and name != ".env.example":
        return "Файл с доступами не читается."
    return None


def check_event(event):
    if event.get("hook_event_name") == "beforeReadFile" or "tool_name" not in event:
        path = event.get("file_path")
        if not isinstance(path, str):
            return "Событие хука не распознано."
        return check_file(path)
    arguments = event.get("tool_input") or {}
    # Cursor может передать аргументы и объектом, и строкой JSON.
    if isinstance(arguments, str):
        arguments = json.loads(arguments)
    if not isinstance(arguments, dict):
        return "Аргументы вызова не распознаны."
    root = Path(__file__).resolve().parents[2]
    return check_tool(event["tool_name"], arguments, root / REVIEW)


def main():
    try:
        reason = check_event(json.load(sys.stdin))
    except Exception as error:  # отказ безопаснее пропуска
        reason = f"Ошибка проверки: {type(error).__name__}. Вызов заблокирован."
    answer = {"permission": "allow"}
    if reason:
        message = f"publish_guard: {reason}"
        answer = {"permission": "deny", "user_message": message, "agent_message": message}
    print(json.dumps(answer, ensure_ascii=False))


if __name__ == "__main__":
    main()

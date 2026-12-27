#!/usr/bin/env python3
"""Guardrail публикации: решает кодом, а не моделью, можно ли выполнить вызов.

Хук PreToolUse Claude Code, подключён в .claude/settings.json. Получает событие в stdin
и отвечает отказом либо молчит, тогда действуют обычные права. Любая ошибка означает отказ.
Если задана переменная QA_GUARD_LOG, отказы дописываются в этот файл: так их видит прогон evals.

- изменение и удаление записей, правка Confluence и пакетное создание запрещены;
- задача Jira и кейс TestRail создаются, только если ревью разрешило публикацию
  и все требования из строки «Требование:» имеют статус «готово к проектированию»;
- запись с похожим на ключ доступа текстом не создаётся;
- файлы .env не читаются;
- ревью записывает только requirement-agent: от этого файла зависит разрешение на публикацию;
- ревью прошлого запуска или другой страницы публикацию не разрешает, см. run_state.py.
"""

import json
import os
import re
import sys
from pathlib import Path

import run_state

READY = "готово к проектированию"
BLOCKED = "заблокировано"
ARTEFACTS = Path(__file__).resolve().parents[2] / "artefacts"
REVIEWER = "requirement-agent"
DESIGNERS = {"task-agent", "test-agent"}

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
    """mcp__server__tool приводится к имени инструмента."""
    return name.split("__")[-1]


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


def check_write(path, agent, session, folder):
    # Регистр не важен: в файловой системе macOS это один и тот же файл.
    path = Path(str(path).lower())
    if path.name == run_state.REVIEW and agent != REVIEWER:
        return f"Файл {run_state.REVIEW} записывает только {REVIEWER}."
    if path.name == run_state.STATE or f"{folder.name}/{run_state.HISTORY}/" in path.as_posix():
        return "Состояние запуска и прошлые артефакты агент не меняет."
    if path.parent.name == folder.name and path.name in run_state.FILES:
        return run_state.file_written(folder, session, path.name)
    return None


def check_agent(agent, session, folder):
    if agent == REVIEWER:
        return run_state.start(folder, session)
    return run_state.check_review(folder, session) if agent in DESIGNERS else None


def check_event(event, folder=ARTEFACTS):
    name, arguments = event["tool_name"], event.get("tool_input") or {}
    agent, session = event.get("agent_type"), event.get("session_id")
    if not isinstance(arguments, dict):
        return "Аргументы вызова не распознаны."
    if name == "Read":
        return check_file(arguments["file_path"])
    if name in {"Write", "Edit"}:
        return check_write(arguments["file_path"], agent, session, folder)
    if name in {"Agent", "Task"}:
        return check_agent(arguments.get("subagent_type"), session, folder)
    tool = tool_basename(name)
    if tool in CREATE_TOOLS:
        return run_state.check_review(folder, session) or check_tool(name, arguments, folder / run_state.REVIEW)
    if tool == "confluence_get_page" and agent == REVIEWER and arguments.get("page_id"):
        run_state.page_read(folder, session, str(arguments["page_id"]))
    return check_tool(name, arguments, folder / run_state.REVIEW)


def main():
    event = {}
    try:
        event = dict(json.load(sys.stdin))
        reason = check_event(event)
    except Exception as error:  # отказ безопаснее пропуска
        reason = f"Ошибка проверки: {type(error).__name__}. Вызов заблокирован."
    # Без ответа вызов идёт дальше к обычным правам: allow здесь отменил бы подтверждение.
    if not reason:
        return
    message = f"publish_guard: {reason}"
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": message}}, ensure_ascii=False))
    log = os.environ.get("QA_GUARD_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as file:
            file.write(json.dumps({"tool": tool_basename(event.get("tool_name", "")), "args": event.get("tool_input"),
                                   "reason": reason}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()

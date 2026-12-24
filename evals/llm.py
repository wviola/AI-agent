"""Вызов Claude Code CLI в неинтерактивном режиме."""

import json
import subprocess


class LLMError(Exception):
    """Сбой инфраструктуры: нет CLI, таймаут, ошибка API. Это не провал агента."""


def run_claude(prompt, arguments, timeout, cwd=None):
    command = ["claude", "-p", "--output-format", "json", "--no-session-persistence",
               "--strict-mcp-config", "--setting-sources", "", *arguments]
    try:
        done = subprocess.run(command, input=prompt, capture_output=True, text=True,
                              timeout=timeout, cwd=cwd)
    except FileNotFoundError:
        raise LLMError("Не найдена команда claude. Установите Claude Code и войдите в аккаунт.")
    except subprocess.TimeoutExpired:
        raise LLMError(f"Нет ответа за {timeout} с")
    try:
        answer = json.loads(done.stdout)
    except json.JSONDecodeError:
        raise LLMError(f"Ответ CLI не JSON, код {done.returncode}: {(done.stderr or done.stdout)[-500:]}")
    if done.returncode or answer.get("is_error"):
        raise LLMError(f"Ошибка CLI: {str(answer.get('result') or answer.get('subtype'))[:500]}")
    return answer

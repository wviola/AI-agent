"""Состояние запуска: чьи файлы лежат в artefacts/.

Запуск начинается вызовом requirement-agent. Артефакты прошлого запуска в этот момент переносятся
в artefacts/history/, поэтому принять старое ревью за новое нельзя. Ревью действует только в той
сессии, где оно написано, и только для страницы, которую в ней прочитали.
Каждая функция возвращает причину отказа или None.
"""

import fcntl
import json
import re
import time
from contextlib import contextmanager
from datetime import datetime

STATE = ".run.json"
HISTORY = "history"
REVIEW = "requirements_review.md"
SUMMARY = "summary.md"
FILES = (REVIEW, "tasks.md", "test_model.md", SUMMARY)
IDLE_SECONDS = 30 * 60  # после такого простоя брошенный запуск не мешает новому

BUSY = ("В этой папке идёт другой запуск. Остановись, артефакты не записывай и сообщи пользователю: "
        f"нужно дождаться его окончания или удалить artefacts/{STATE}.")


@contextmanager
def opened(folder):
    """Состояние под блокировкой: субагенты и другие сессии обращаются к нему одновременно."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / STATE, "a+", encoding="utf-8") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        file.seek(0)
        try:
            state = dict(json.loads(file.read()))
        except ValueError:  # пустой или испорченный файл: запуска нет, публикация запрещена
            state = {}
        yield state
        file.seek(0)
        file.truncate()
        json.dump(state, file)


def is_busy(state, session):
    return (state.get("session") not in (None, session) and not state["finished"]
            and time.time() - state["active_at"] < IDLE_SECONDS)


def start(folder, session):
    with opened(folder) as state:
        if is_busy(state, session):
            return BUSY
        old = [folder / name for name in FILES if (folder / name).exists()]
        if old:
            archive = folder / HISTORY / datetime.now().strftime("%Y-%m-%d_%H-%M-%S_%f")
            archive.mkdir(parents=True)
            for path in old:
                path.rename(archive / path.name)
        state.clear()
        state.update(session=session, pages=[], active_at=time.time(), finished=False)
    return None


def page_read(folder, session, page):
    with opened(folder) as state:
        if state.get("session") == session and page not in state["pages"]:
            state["pages"].append(page)


def check_review(folder, session):
    """Ревью написано в этом запуске и по прочитанной в нём странице."""
    with opened(folder) as state:
        if not session or state.get("session") != session:
            return "Ревью не из текущего запуска. Сначала нужно новое ревью: requirement-agent."
        state["active_at"] = time.time()
        if not (folder / REVIEW).exists():
            return f"Нет artefacts/{REVIEW}: публикация без ревью запрещена."
        text = (folder / REVIEW).read_text(encoding="utf-8")
        if not any(re.search(rf"(?<!\d){re.escape(page)}(?!\d)", text) for page in state["pages"]):
            return "В ревью нет номера страницы, прочитанной в этом запуске. Публикация запрещена."
    return None


def file_written(folder, session, name):
    """Чужой запуск не перезаписывает артефакты. Запись отчёта завершает свой запуск."""
    with opened(folder) as state:
        if is_busy(state, session):
            return BUSY
        if state.get("session") == session:
            state.update(active_at=time.time(), finished=state["finished"] or name == SUMMARY)
    return None

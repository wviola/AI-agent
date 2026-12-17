# AI-agent

Мультиагентный QA-флоу в Cursor: ревью требований из Confluence, задачи в Jira и кейсы в TestRail.

Репозиторий: [github.com/wviola/AI-agent](https://github.com/wviola/AI-agent), ветка `QA-1`.

## Состав

- `AGENTS.md` — правила и quality gate
- `skills/qa-orchestrator.md` — порядок запуска и `artefacts/summary.md`
- `skills/requirements-review.md`, `skills/task-design.md`, `skills/test-design.md` — готовые скиллы
- `.cursor/agents/` — субагенты Cursor, которые читают эти файлы
- `.cursor/mcp.json` — Confluence, Jira и TestRail
- `.cursor/qa-run.json` — входы запуска по умолчанию, без ключей доступа

| Субагент | Что читает | Что пишет |
|---|---|---|
| `qa-orchestrator` | `skills/qa-orchestrator.md` | `artefacts/summary.md` |
| `requirement-agent` | `skills/requirements-review.md` | `artefacts/requirements_review.md` |
| `task-agent` | `skills/task-design.md` | `artefacts/tasks.md` и новые задачи Jira |
| `test-agent` | `skills/test-design.md` | `artefacts/test_model.md` и новые кейсы TestRail |

После quality gate ревью оркестратор запускает `task-agent` и `test-agent` параллельно в режиме черновика. Они не читают результат друг друга. Оркестратор сверяет критерии приёмки задач с ожидаемыми результатами кейсов по тексту ревью. Расхождение он возвращает агенту, чей текст не совпадает с ревью. Затем запускает обоих агентов в режиме публикации: в Jira и TestRail уходят только согласованные критерии.

Если создание записи вернуло ошибку или ответ не пришёл, агент сначала ищет запись в Jira или TestRail и повторяет создание, только если записи нет. Так обрыв связи не порождает дубликатов.

## Запуск

1. Откройте папку `AI-agent` в Cursor.
2. Подготовьте доступы:

```bash
cp .env.example .env
```

Заполните `.env`. Для Jira и Confluence Cloud email и API-токен одинаковые, URL разные. Файл `.env` в git не коммитится.
3. Перезагрузите MCP. Должны появиться серверы `qa-atlassian` и `qa-testrail`. Нужны Docker и сеть для образа `ghcr.io/sooperset/mcp-atlassian`.
4. Укажите входы запуска в `.cursor/qa-run.json`: страницу Confluence, ключ проекта Jira, проект, сьют и секцию TestRail. Ключей доступа в этом файле нет.
5. В чате напишите `/qa-orchestrator`. Значения, названные в том же сообщении, заменяют значения из `.cursor/qa-run.json`.

Оркестратор вызывает `requirement-agent`, затем параллельно черновики `task-agent` и `test-agent`, сверяет их и вызывает публикацию.

## Выполненный прогон

Требования: [продажа телефона в рассрочку](https://qaai1.atlassian.net/wiki/spaces/~7120203efcb4598dd54e51b47e0873f5581448/pages/393223).

- Jira, проект SCRUM: задачи SCRUM-5–SCRUM-29
- TestRail, проект QaAi, сьют Master, секция «Продажа телефона в рассрочку»: кейсы 46–70
- Локальные итоги: `artefacts/requirements_review.md`, `artefacts/tasks.md`, `artefacts/test_model.md`, `artefacts/summary.md`

Повторный запуск ищет уже созданные задачи и кейсы и не создаёт дубликаты.

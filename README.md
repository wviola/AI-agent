# AI-agent

Мультиагентный QA-флоу в Cursor: ревью требований из Confluence, задачи в Jira и кейсы в TestRail.

Репозиторий: [github.com/wviola/AI-agent](https://github.com/wviola/AI-agent), ветка `QA-1`.

## Состав

- `AGENTS.md` — правила и quality gate
- `agents/qa-orchestrator.md` — порядок запуска и `summary.md`
- `agents/requirements-review.md`, `agents/task-design.md`, `agents/test-design.md` — готовые скиллы
- `.cursor/agents/` — субагенты Cursor, которые читают эти файлы
- `.cursor/mcp.json` — Confluence, Jira и TestRail

| Субагент | Что читает | Что пишет |
|---|---|---|
| `qa-orchestrator` | `agents/qa-orchestrator.md` | `summary.md` |
| `requirement-agent` | `agents/requirements-review.md` | `requirements_review.md` |
| `task-agent` | `agents/task-design.md` | `tasks.md` и новые задачи Jira |
| `test-agent` | `agents/test-design.md` | `test_model.md` и новые кейсы TestRail |

После quality gate ревью оркестратор запускает `task-agent` и `test-agent` параллельно. Они не читают результат друг друга.

## Запуск

1. Откройте папку `AI-agent` в Cursor.
2. Подготовьте доступы:

```bash
cp .env.example .env
```

Заполните `.env`. Для Jira и Confluence Cloud email и API-токен одинаковые, URL разные. Файл `.env` в git не коммитится.
3. Перезагрузите MCP. Должны появиться серверы `qa-atlassian` и `qa-testrail`. Нужны Docker и сеть для образа `ghcr.io/sooperset/mcp-atlassian`.
4. В чате достаточно написать `/qa-orchestrator`. Без других аргументов оркестратор берёт страницу Confluence про рассрочку, проект Jira SCRUM и секцию TestRail «Продажа телефона в рассрочку». Другие значения можно передать в том же сообщении, тогда они заменяют эти.

Оркестратор вызывает `requirement-agent`, затем параллельно `task-agent` и `test-agent`.

## Выполненный прогон

Требования: [продажа телефона в рассрочку](https://qaai1.atlassian.net/wiki/spaces/~7120203efcb4598dd54e51b47e0873f5581448/pages/393223).

- Jira, проект SCRUM: задачи SCRUM-5–SCRUM-29
- TestRail, проект QaAi, сьют Master, секция «Продажа телефона в рассрочку»: кейсы 46–70
- Локальные итоги: `requirements_review.md`, `tasks.md`, `test_model.md`, `summary.md`

Повторный запуск ищет уже созданные задачи и кейсы и не создаёт дубликаты.

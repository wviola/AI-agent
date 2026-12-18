# 🧪 AI-agent — мультиагентный QA-флоу в Cursor

![Cursor](https://img.shields.io/badge/IDE-Cursor-000000)
![Confluence](https://img.shields.io/badge/Requirements-Confluence-172B4D?logo=confluence)
![Jira](https://img.shields.io/badge/Tasks-Jira-0052CC?logo=jira)
![TestRail](https://img.shields.io/badge/Tests-TestRail-65C179)
![MCP](https://img.shields.io/badge/Integrations-MCP-6E56CF)

Агенты читают требования из **Confluence**, проводят их ревью, создают задачи в **Jira** и тест-кейсы в **TestRail**. Запуск ведёт оркестратор, на каждом шаге стоит quality gate.

> **Репозиторий:** [github.com/wviola/AI-agent](https://github.com/wviola/AI-agent), ветка `QA-1`

---

## 📑 Содержание

- [Как это работает](#-как-это-работает)
- [Агенты](#-агенты)
- [Структура проекта](#-структура-проекта)
- [Quality gates](#-quality-gates)
- [Устойчивость к сбоям](#-устойчивость-к-сбоям)
- [Установка и запуск](#-установка-и-запуск)
- [Выполненный прогон](#-выполненный-прогон)

---

## 🔄 Как это работает

```mermaid
flowchart TD
    C[(Confluence<br/>страница требований)] --> R[requirement-agent<br/>ревью требований]
    R --> G1{Quality gate<br/>ревью}
    G1 -- не пройден --> S
    G1 -- пройден --> TD[task-agent<br/>черновик задач]
    G1 -- пройден --> TS[test-agent<br/>черновик тест-модели]
    TD --> RC{Сверка оркестратора<br/>критерии приёмки ↔<br/>ожидаемые результаты}
    TS --> RC
    RC -- расхождение --> FIX[правка тем агентом,<br/>чей текст расходится с ревью]
    FIX --> RC
    RC -- согласовано --> PJ[task-agent<br/>публикация]
    RC -- согласовано --> PT[test-agent<br/>публикация]
    PJ --> J[(Jira)]
    PT --> T[(TestRail)]
    J --> G2{Quality gate<br/>ключи и id}
    T --> G2
    G2 --> S[summary.md]
```

1. **Ревью.** `requirement-agent` читает страницу Confluence и пишет `requirements_review.md`. В нём у каждого требования есть статус и критерии приёмки `AC-n`.
2. **Черновики.** После quality gate ревью `task-agent` и `test-agent` запускаются **параллельно**. Каждый читает только ревью, а не результат другого агента.
3. **Сверка.** Оркестратор сравнивает критерии приёмки задач с ожидаемыми результатами кейсов по тексту ревью. Расхождение он возвращает агенту, чей текст не совпадает с ревью. На правку есть не больше двух проходов.
4. **Публикация.** В Jira и TestRail уходят только согласованные критерии.
5. **Отчёт.** Оркестратор собирает `summary.md`: результаты ревью, итог сверки, ключи Jira, id TestRail, проблемы и итоговый статус.

---

## 🤖 Агенты

| Роль | Субагент Cursor | Скилл | Результат |
|---|---|---|---|
| 🎯 **QA Orchestrator** | `qa-orchestrator` | [`skills/qa-orchestrator.md`](skills/qa-orchestrator.md) | `artefacts/summary.md` |
| 🔍 **Requirement Reviewer** | `requirement-agent` | [`skills/requirements-review.md`](skills/requirements-review.md) | `artefacts/requirements_review.md` |
| 📝 **Task Designer** | `task-agent` | [`skills/task-design.md`](skills/task-design.md) | `artefacts/tasks.md` и задачи в Jira |
| 🧪 **Test Designer** | `test-agent` | [`skills/test-design.md`](skills/test-design.md) | `artefacts/test_model.md` и кейсы в TestRail |

Методика лежит только в `skills/`. Субагенты в `.cursor/agents/` лишь запускают нужный скилл и задают права доступа, второй копии инструкций в них нет. Общие правила, ограничения и quality gates собраны в [`AGENTS.md`](AGENTS.md).

---

## 📁 Структура проекта

```text
AI-agent/
├── AGENTS.md                   # общие правила, workflow, quality gates
├── README.md
├── .env.example                # шаблон доступов (без значений)
├── .cursor/
│   ├── agents/                 # субагенты Cursor
│   │   ├── qa-orchestrator.md
│   │   ├── requirement-agent.md
│   │   ├── task-agent.md
│   │   └── test-agent.md
│   ├── mcp.json                # MCP-серверы qa-atlassian и qa-testrail
│   └── qa-run.json             # входы запуска по умолчанию
├── skills/                     # методика каждой роли
│   ├── qa-orchestrator.md
│   ├── requirements-review.md
│   ├── task-design.md
│   └── test-design.md
└── artefacts/                  # результаты прогона
    ├── requirements_review.md
    ├── tasks.md
    ├── test_model.md
    └── summary.md
```

---

## ✅ Quality gates

| Gate | Когда | Что проверяется |
|---|---|---|
| **Ревью требований** | до проектирования | у каждого требования отмечены атомарность и проверяемость и стоит статус, противоречия и риски записаны |
| **Согласованность** | по черновикам, до публикации | ожидаемый результат кейса не противоречит критерию задачи, значения и тексты сообщений одинаковы в задаче, кейсе и ревью |
| **Задачи** | после публикации | задача закрывает один наблюдаемый результат, есть критерии приёмки, нет дубликатов, ключ Jira записан |
| **Тестовая модель** | после публикации | есть позитивные, негативные и граничные проверки там, где их задаёт источник, у кейса один результат, id TestRail записан |
| **Итоговый отчёт** | в конце | все артефакты сформированы, ключи и id получены, проблемы отражены в `summary.md` |

> [!NOTE]
> Требование без наблюдаемого результата получает статус «заблокировано». Задачи и кейсы по нему не создаются.

---

## 🧯 Устойчивость к сбоям

- 🔎 **Нет дубликатов при обрыве связи.** Если Jira или TestRail вернули ошибку или не ответили, агент сначала ищет запись по названию и id требования. Создание повторяется, только если записи нет. Всего не больше трёх попыток.
- 🔁 **Повторный запуск безопасен.** Уже созданные задачи и кейсы находятся поиском, их ключи и id записываются в артефакт, вторые копии не создаются.
- 🔒 **Существующие записи не меняются.** Агенты только ищут, читают и создают. Confluence не редактируется.
- 🙋 **Спорное решается человеком.** Если расхождение нельзя разрешить по тексту ревью, этот критерий не публикуется, а вопрос уходит пользователю.

---

## 🚀 Установка и запуск

### 🧰 Требования

- [Cursor](https://cursor.com)
- [Docker](https://www.docker.com/) для образа `ghcr.io/sooperset/mcp-atlassian`
- Node.js и `npx` для `@bun913/mcp-testrail`
- API-токен Atlassian и API-ключ TestRail

### 1. Откройте проект

Откройте в Cursor именно папку `AI-agent`. Cursor читает `AGENTS.md`, `.cursor/agents` и `.cursor/mcp.json` только из корня открытой папки.

### 2. Настройте доступы

```bash
cp .env.example .env
```

| Переменная | Значение |
|---|---|
| `JIRA_URL` / `CONFLUENCE_URL` | адрес сайта Atlassian (для Confluence с `/wiki`) |
| `JIRA_USERNAME` / `CONFLUENCE_USERNAME` | email аккаунта Atlassian |
| `JIRA_API_TOKEN` / `CONFLUENCE_API_TOKEN` | API-токен Atlassian |
| `TESTRAIL_URL` | адрес TestRail |
| `TESTRAIL_USERNAME` / `TESTRAIL_API_KEY` | логин и API-ключ TestRail |

> [!TIP]
> В Atlassian Cloud один email и один API-токен подходят и для Jira, и для Confluence. Различаются только URL.

> [!IMPORTANT]
> `.env` указан в `.gitignore` и в репозиторий не попадает. Ключи доступа не пишутся ни в инструкции, ни в скиллы, ни в артефакты.

### 3. Подключите MCP

Перезагрузите MCP в настройках Cursor. В списке серверов должны появиться:

| Сервер | Системы |
|---|---|
| `qa-atlassian` | Confluence и Jira |
| `qa-testrail` | TestRail |

### 4. Укажите входы запуска

Заполните `.cursor/qa-run.json`. Ключей доступа в этом файле нет.

```json
{
  "confluence": { "page_id": "<id страницы>", "page_url": "<ссылка на страницу>" },
  "jira": { "project_key": "<ключ проекта>" },
  "testrail": { "project_id": 0, "suite_id": 0, "section_id": 0 }
}
```

### 5. Запустите

Напишите в чате Cursor:

```text
/qa-orchestrator
```

Значения, названные в том же сообщении, заменяют значения из `.cursor/qa-run.json`. Например:

```text
/qa-orchestrator проект Jira QA, секция TestRail 15
```

---

## 📊 Выполненный прогон

**Требования:** [продажа телефона в рассрочку через CRM](https://qaai1.atlassian.net/wiki/spaces/~7120203efcb4598dd54e51b47e0873f5581448/pages/393223)

| Система | Содержимое |
|---|---|
| Confluence (исходные данные) | требования FR-1–FR-7, BR-1 и критерии приёмки AC-1–AC-25 |
| Jira, проект `SCRUM` | задачи **SCRUM-5 – SCRUM-29** |
| TestRail, проект QaAi, сьют Master | секция «Продажа телефона в рассрочку», кейсы **71 – 95** |

| Ревью | Число | Требования |
|---|---|---|
| Готово к проектированию | 7 | FR-1 – FR-7 |
| Заблокировано | 1 | BR-1: нет наблюдаемого результата |

Артефакты прогона:

- 🔍 [`artefacts/requirements_review.md`](artefacts/requirements_review.md) — ревью требований
- 📝 [`artefacts/tasks.md`](artefacts/tasks.md) — задачи и ключи Jira
- 🧪 [`artefacts/test_model.md`](artefacts/test_model.md) — тестовая модель и id TestRail
- 📊 [`artefacts/summary.md`](artefacts/summary.md) — итоговый отчёт

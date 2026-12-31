---
id: TASK-86
title: Замечания стоят в начале ответа и переживают обрезку
status: In Progress
assignee:
  - '@claude'
created_date: '2026-12-31T10:24:12Z'
updated_date: '2026-12-31T12:09:31Z'
field_updated_at:
  status: '2026-12-31T12:01:30.053Z'
  assignee: '2026-12-31T12:01:30.053Z'
  content: '2026-12-31T12:09:31.261Z'
labels:
  - cli
milestone: m-8
dependencies: []
priority: high
type: enhancement
ordinal: 83000
workflow_history:
  - at: '2026-12-31T10:24:14Z'
    status: To Do
  - at: '2026-12-31T12:01:30Z'
    from: To Do
    status: In Progress
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Агенты режут ответ команды по числу знаков: так обрезали 36% ответов `views` и около половины ответов `audit`, `skin` и `uv` за 20–31 декабря. Поля `issues` и `note` стоят в конце строки, после списков, и теряются. Шесть раз в ретопологии агент сдал работу с местом, которое проверка уже назвала; часть таких замечаний он мог не увидеть.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 В ответах `views`, `audit`, `skin`, `uv`, `diff`, `topo`, `lod` и `wrap` поля `issues`, `note`, `next` и худшее место стоят раньше любого списка, который растёт с моделью
- [ ] #2 Порядок полей закреплён тестом для каждой из этих команд
- [ ] #3 Состав полей и их значения не изменились
- [ ] #4 `docs/commands.md` и `guide` говорят, что замечания идут первыми
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Снять порядок полей настоящих ответов восьми команд с Maya без окна.
2. Порядок задать в одном месте: печать ответа в CLI (commands.emit) через модуль replies.py. Сначала path и name, потом ok, issues, problems, fixes, note, totals, next, hint, worst, breaks, дальше как было; внутри списков так же. Значения, порядок в списках и result скрипта exec не трогать.
3. Тест на каждую команду через настоящий CLI, один раз сломать.
4. Строка в docs/commands.md и guide core.
<!-- SECTION:PLAN:END -->

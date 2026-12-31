---
id: TASK-86
title: Замечания стоят в начале ответа и переживают обрезку
status: Done
assignee:
  - '@claude'
created_date: '2026-12-31T10:24:12Z'
updated_date: '2026-12-31T12:24:18Z'
field_updated_at:
  status: '2026-12-31T12:24:18.517Z'
  assignee: '2026-12-31T12:01:30.053Z'
  content: '2026-12-31T12:24:18.517Z'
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
  - at: '2026-12-31T12:24:18Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Агенты режут ответ команды по числу знаков: так обрезали 36% ответов `views` и около половины ответов `audit`, `skin` и `uv` за 20–31 декабря. Поля `issues` и `note` стоят в конце строки, после списков, и теряются. Шесть раз в ретопологии агент сдал работу с местом, которое проверка уже назвала; часть таких замечаний он мог не увидеть.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 В ответах `views`, `audit`, `skin`, `uv`, `diff`, `topo`, `lod` и `wrap` поля `issues`, `note`, `next` и худшее место стоят раньше любого списка, который растёт с моделью
- [x] #2 Порядок полей закреплён тестом для каждой из этих команд
- [x] #3 Состав полей и их значения не изменились
- [x] #4 `docs/commands.md` и `guide` говорят, что замечания идут первыми
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Снять порядок полей настоящих ответов восьми команд с Maya без окна.
2. Порядок задать в одном месте: печать ответа в CLI (commands.emit) через модуль replies.py. Сначала path и name, потом ok, issues, problems, fixes, note, totals, next, hint, worst, breaks, дальше как было; внутри списков так же. Значения, порядок в списках и result скрипта exec не трогать.
3. Тест на каждую команду через настоящий CLI, один раз сломать.
4. Строка в docs/commands.md и guide core.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Порядок полей задаёт одно место, печать ответа в CLI (replies.py): сначала path и name, потом ok, issues, problems, fixes, note, totals, next, hint, worst и breaks, дальше как прислала Maya. В списках мешей порядок такой же, результат скрипта exec не трогается. Поля и значения те же. docs/commands.md и guide говорят, что замечания стоят первыми.

Проверено: порядок снят с настоящих ответов восьми команд; тест на каждую команду через настоящий CLI, без новой печати все девять случаев падают. Проверки в mayapy 217 из 217, pytest 180 + 1325; один тест упал на длине guide (предел 7000 знаков), текст сокращён, тест прогнан заново.

В ответе audit замечания каждого меша стоят внутри его записи, поэтому у длинной сцены обрезка скроет меши из конца списка; раньше списка идут totals (сколько мешей с замечаниями) и next.
<!-- SECTION:FINAL_SUMMARY:END -->

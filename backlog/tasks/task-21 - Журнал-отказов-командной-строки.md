---
id: TASK-21
title: Журнал отказов командной строки
status: Done
assignee: []
created_date: '2026-12-22T09:26:31Z'
updated_date: '2026-12-22T09:40:53Z'
field_updated_at:
  status: '2026-12-22T09:40:53.618Z'
  content: '2026-12-22T09:40:53.618Z'
labels:
  - logs
dependencies: []
priority: medium
type: feature
ordinal: 20000
workflow_history:
  - at: '2026-12-22T09:26:32Z'
    status: To Do
  - at: '2026-12-22T09:27:04Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T09:40:53Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Владелец разрешил 2026-12-22 (doc-1, вопрос 4). Неверные аргументы, угаданные имена команд и отказы до Maya сейчас нигде не видны.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Отказ, не дошедший до Maya, пишет строку в ~/.bmaya/logs: время, клиент, имя команды, вид и текст ошибки
- [x] #2 Код, пути, значения аргументов и другие данные из командной строки в журнал не попадают
- [x] #3 bmaya logs показывает отказы, --stats считает их рядом с командами
- [x] #4 Журнал не растёт без предела, сбой записи не меняет ответ команды
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Одна запись на отказ в logs/refused.log, данные вызова не пишутся; logs и --stats читают её.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Отказы до Maya пишутся в logs/refused.log: время, клиент, команда, вид, текст из наших слов. Код, пути, имена и значения не попадают, тест читает исходники и следит за этим. bmaya logs --refused показывает, --stats считает. Хранится около 2000 последних.
<!-- SECTION:FINAL_SUMMARY:END -->

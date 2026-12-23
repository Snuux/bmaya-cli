---
id: TASK-34
title: По статистике видно, что мешает агентам
status: To Do
assignee: []
created_date: '2026-12-23T23:38:06Z'
labels:
  - logs
milestone: m-3
dependencies:
  - TASK-27
priority: medium
type: enhancement
ordinal: 32000
workflow_history:
  - at: '2026-12-23T23:38:07Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Сейчас logs --stats даёт только число запусков, сбоев и время. Самое полезное 24 декабря пришлось искать руками: 18 самодельных развёрток, 12 лишних сохранений, ни разу не взятые команды.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Видно, какие команды и ключи не использовались за выбранный срок
- [ ] #2 Видно, что агенты чаще всего делают через exec, по группам действий, без самого кода
- [ ] #3 Видны потери: повторы после отказа, самые долгие команды, падения Maya
- [ ] #4 Вывод короткий, сначала то, что стоит исправить; срок можно выбрать
<!-- AC:END -->

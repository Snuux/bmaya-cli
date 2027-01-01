---
id: TASK-102
title: object показывает несколько узлов за один вызов
status: Done
assignee:
  - '@claude'
created_date: '2026-12-24T10:21:16Z'
updated_date: '2027-01-01T12:31:20Z'
field_updated_at:
  content: '2027-01-01T12:31:20.914Z'
  status: '2027-01-01T12:31:20.914Z'
  assignee: '2027-01-01T12:31:20.914Z'
labels:
  - scene
dependencies: []
priority: high
ordinal: 400
workflow_history:
  - at: '2027-01-01T11:31:59Z'
    status: To Do
  - at: '2027-01-01T12:31:20Z'
    from: To Do
    status: Done
    checked: {ac: [1, 2, 3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
30 из 37 читающих скриптов exec за 20–24 декабря перебирали несколько узлов: число вершин, габариты, видимость. bmaya object берёт один узел, и агент каждый раз пишет скрипт. Предложение: bmaya object A B 'group_*' даёт по короткой строке на узел, а для одного узла ответ остаётся полным. Новой команды нет. Советую сделать.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 bmaya object A B 'group_*' даёт по короткой строке на узел: вершины, габариты, видимость
- [x] #2 Для одного узла ответ остаётся полным
- [x] #3 Список ограничен и говорит, сколько показано и сколько всего
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. object принимает несколько имён и шаблоны. 2. Один узел отвечает как раньше. 3. Проверки в Maya: группы, экземпляры, скрытое, лимит.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
bmaya object A B 'wall_*' даёт по короткой строке на узел: вершины и треугольники под ним, габариты, чем скрыт. Один узел отвечает полностью, как раньше. Список до 50, есть shown и total, ненайденные имена в missing. PR 88. Проверено: pytest 2106, проверки Maya 62 из 62 и 5 новых.
<!-- SECTION:FINAL_SUMMARY:END -->

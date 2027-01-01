---
id: TASK-102
title: object показывает несколько узлов за один вызов
status: To Do
assignee: []
created_date: '2026-12-24T10:21:16Z'
updated_date: '2027-01-01T11:32:32Z'
field_updated_at:
  content: '2027-01-01T11:32:32.971Z'
labels:
  - scene
dependencies: []
priority: high
ordinal: 400
workflow_history:
  - at: '2027-01-01T11:31:59Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
30 из 37 читающих скриптов exec за 20–24 декабря перебирали несколько узлов: число вершин, габариты, видимость. bmaya object берёт один узел, и агент каждый раз пишет скрипт. Предложение: bmaya object A B 'group_*' даёт по короткой строке на узел, а для одного узла ответ остаётся полным. Новой команды нет. Советую сделать.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 bmaya object A B 'group_*' даёт по короткой строке на узел: вершины, габариты, видимость
- [ ] #2 Для одного узла ответ остаётся полным
- [ ] #3 Список ограничен и говорит, сколько показано и сколько всего
<!-- AC:END -->

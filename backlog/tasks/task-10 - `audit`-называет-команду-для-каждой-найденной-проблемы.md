---
id: TASK-10
title: '`audit` называет команду для каждой найденной проблемы'
status: In Progress
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:58Z'
updated_date: '2026-12-22T01:23:10Z'
field_updated_at:
  status: '2026-12-22T01:23:10.426Z'
  assignee: '2026-12-22T01:23:10.426Z'
  content: '2026-12-22T01:23:10.426Z'
labels:
  - audit
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/mesh.py
priority: medium
type: enhancement
ordinal: 10000
workflow_history:
  - at: '2026-12-22T00:11:58Z'
    status: To Do
  - at: '2026-12-22T01:23:10Z'
    from: To Do
    status: In Progress
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
`audit` перечисляет проблемы (история, вывернутые нормали, n-gons, нет UV), но не говорит, чем их исправить, и агенты чинят через `exec`. У `cleanup` и `remesh` поле `next` есть. Пункт M2 из старого списка, около 12 случаев в 9 сессиях; 2026-12-22 `next` по-прежнему нет.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Ответ `audit` с проблемами содержит `next` с командами для найденных видов проблем
- [ ] #2 Если готовой команды нет, `next` её не выдумывает
- [ ] #3 Меш без проблем отвечает без `next`
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
next по видам проблем; перекрытие UV считать одной функцией uvcheck для audit и uv.
<!-- SECTION:PLAN:END -->

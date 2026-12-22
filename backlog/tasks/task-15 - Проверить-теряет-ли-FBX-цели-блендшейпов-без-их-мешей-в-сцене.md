---
id: TASK-15
title: Проверить, теряет ли FBX цели блендшейпов без их мешей в сцене
status: To Do
assignee: []
created_date: '2026-12-22T00:12:01Z'
labels:
  - export
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/export.py
priority: low
type: spike
ordinal: 15000
workflow_history:
  - at: '2026-12-22T00:12:01Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
В двух сессиях ноября агенты решили, что цели блендшейпа попадают в FBX, только пока их меши есть в сцене. В bmaya это не проверяли, а потеря мимики при экспорте незаметна. Пункт L2 из старого списка.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Записано, сколько целей попадает в FBX с мешами целей в сцене, вне выделения и после их удаления
- [ ] #2 Если цели теряются, заведена задача: `export` сообщает об этом в `issues`
<!-- AC:END -->

---
id: TASK-15
title: Проверить, теряет ли FBX цели блендшейпов без их мешей в сцене
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:12:01Z'
updated_date: '2026-12-22T01:05:52Z'
field_updated_at:
  status: '2026-12-22T01:05:52.077Z'
  assignee: '2026-12-22T00:51:00.385Z'
  content: '2026-12-22T01:05:52.077Z'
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
  - at: '2026-12-22T00:51:00Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:05:52Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
В двух сессиях ноября агенты решили, что цели блендшейпа попадают в FBX, только пока их меши есть в сцене. В bmaya это не проверяли, а потеря мимики при экспорте незаметна. Пункт L2 из старого списка.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Записано, сколько целей попадает в FBX с мешами целей в сцене, вне выделения и после их удаления
- [x] #2 Если цели теряются, заведена задача: `export` сообщает об этом в `issues`
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Экспорт FBX с мешами целей, вне выделения, после удаления; посчитать цели.
<!-- SECTION:PLAN:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
Голова с целями smile и blink. FBX: 2 Shape и 2 BlendShapeChannel с мешами целей в сцене, вне выделения и после удаления мешей. GLB: по 2 цели во всех трёх случаях.
<!-- SECTION:NOTES:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Цели не теряются ни в FBX, ни в GLB, исправлять нечего.
<!-- SECTION:FINAL_SUMMARY:END -->

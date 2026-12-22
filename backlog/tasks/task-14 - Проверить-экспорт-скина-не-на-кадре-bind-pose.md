---
id: TASK-14
title: Проверить экспорт скина не на кадре bind pose
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:12:00Z'
updated_date: '2026-12-22T01:05:51Z'
field_updated_at:
  status: '2026-12-22T01:05:51.468Z'
  assignee: '2026-12-22T00:50:56.602Z'
  content: '2026-12-22T01:05:51.468Z'
labels:
  - export
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/export.py
priority: low
type: spike
ordinal: 14000
workflow_history:
  - at: '2026-12-22T00:12:01Z'
    status: To Do
  - at: '2026-12-22T00:50:56Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:05:51Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Библиотека glTF, вызванная напрямую на кадре 6, записала меш со скином в позе этого кадра. Через `bmaya export` это не проверяли, поэтому неизвестно, портит ли он модель. Пункт X3 из старого списка.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Записан результат `bmaya export` в GLB и FBX на кадре вне bind pose: в какой позе вышел меш
- [x] #2 Если меш выходит в позе кадра, заведена задача на исправление с воспроизводимым примером
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Экспорт GLB и FBX на кадре вне bind pose, записать позу меша.
<!-- SECTION:PLAN:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
GLB, статика и анимация: точки в позе кадра (0.000 см от позы, 1.811 от bind) при матрицах от bind pose, результат неверный. FBX, статика и анимация: точки bind pose (0.000), верно. На кадре bind pose верны все четыре. Скин FBX в движке не проверяли. Исправление: TASK-17.
<!-- SECTION:NOTES:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
GLB на согнутом кадре портит меш, FBX нет. Заведена TASK-17.
<!-- SECTION:FINAL_SUMMARY:END -->

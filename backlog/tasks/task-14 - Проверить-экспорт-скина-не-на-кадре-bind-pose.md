---
id: TASK-14
title: Проверить экспорт скина не на кадре bind pose
status: To Do
assignee: []
created_date: '2026-12-22T00:12:00Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Библиотека glTF, вызванная напрямую на кадре 6, записала меш со скином в позе этого кадра. Через `bmaya export` это не проверяли, поэтому неизвестно, портит ли он модель. Пункт X3 из старого списка.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Записан результат `bmaya export` в GLB и FBX на кадре вне bind pose: в какой позе вышел меш
- [ ] #2 Если меш выходит в позе кадра, заведена задача на исправление с воспроизводимым примером
<!-- AC:END -->

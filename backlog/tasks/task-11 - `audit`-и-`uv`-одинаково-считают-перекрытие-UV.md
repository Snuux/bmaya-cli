---
id: TASK-11
title: '`audit` и `uv` одинаково считают перекрытие UV'
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:59Z'
updated_date: '2026-12-22T02:07:38Z'
field_updated_at:
  status: '2026-12-22T02:07:38.233Z'
  assignee: '2026-12-22T01:23:16.117Z'
  content: '2026-12-22T02:07:38.233Z'
labels:
  - audit
  - uv
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/mesh.py
  - src/bmaya_cli/maya/python/bmaya_bridge/uvcheck.py
priority: low
type: bug
ordinal: 11000
workflow_history:
  - at: '2026-12-22T00:11:59Z'
    status: To Do
  - at: '2026-12-22T01:23:16Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:53:53Z'
    checked: {ac: [1, 2, 3]}
  - at: '2026-12-22T02:07:38Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
`audit` считает грани через `cmds.polyUVOverlap`, `uv` растром считает долю площади. Числа нельзя сравнить: на плоскости 4×4 с сдвинутыми UV первая говорит «12 overlapping UV faces», вторая `overlap: 0.0424` (2026-12-22). В старых сессиях число граней прыгало после правок, не трогавших UV, и агент перекраивал острова, чтобы его сбить (пункт M1). У атласов с карточками перекрытие часто нормально.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 На одном меше обе команды согласны, есть ли перекрытие, и сообщают его в одних единицах
- [x] #2 Правка, не меняющая UV и список граней, не меняет число
- [x] #3 Текст в `issues` говорит, что намеренное перекрытие допустимо
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
next по видам проблем; перекрытие UV считать одной функцией uvcheck для audit и uv.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
audit и uv считают перекрытие одной функцией при 1024 текселях, по всем тайлам; текст говорит, что намеренное перекрытие допустимо.
<!-- SECTION:FINAL_SUMMARY:END -->

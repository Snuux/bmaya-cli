---
id: TASK-11
title: '`audit` и `uv` одинаково считают перекрытие UV'
status: To Do
assignee: []
created_date: '2026-12-22T00:11:59Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
`audit` считает грани через `cmds.polyUVOverlap`, `uv` растром считает долю площади. Числа нельзя сравнить: на плоскости 4×4 с сдвинутыми UV первая говорит «12 overlapping UV faces», вторая `overlap: 0.0424` (2026-12-22). В старых сессиях число граней прыгало после правок, не трогавших UV, и агент перекраивал острова, чтобы его сбить (пункт M1). У атласов с карточками перекрытие часто нормально.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 На одном меше обе команды согласны, есть ли перекрытие, и сообщают его в одних единицах
- [ ] #2 Правка, не меняющая UV и список граней, не меняет число
- [ ] #3 Текст в `issues` говорит, что намеренное перекрытие допустимо
<!-- AC:END -->

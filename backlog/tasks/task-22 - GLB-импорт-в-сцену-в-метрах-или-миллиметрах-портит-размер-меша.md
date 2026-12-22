---
id: TASK-22
title: 'GLB: импорт в сцену в метрах или миллиметрах портит размер меша'
status: Done
assignee: []
created_date: '2026-12-22T09:59:28Z'
updated_date: '2026-12-22T10:37:00Z'
field_updated_at:
  status: '2026-12-22T10:37:00.411Z'
  content: '2026-12-22T10:37:00.411Z'
labels:
  - import
  - gltf
dependencies: []
priority: medium
type: bug
ordinal: 21000
workflow_history:
  - at: '2026-12-22T09:59:29Z'
    status: To Do
  - at: '2026-12-22T10:28:07Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T10:37:00Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Найдено при выпуске maya-glb-io 1.3.1, ошибка старая. Точки меша при импорте задаются в сантиметрах, а масштаб считается под единицу сцены: в метрах меш выходит в 100 раз меньше, в миллиметрах в 10 раз. Касается и мешей без скина. Исправлять в форке, выпуск форка требует согласия владельца.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 GLB, импортированный в сцену в m и mm, совпадает размером с исходным
- [x] #2 Скин, морфы и анимация при этом остаются на месте
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Воспроизвести в m и mm, исправить перевод единиц в форке, проверка в _dev/check_maya.py, выпуск 1.3.2, закрепить в bmaya.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
maya-glb-io 1.3.2: точки меша и морфов при импорте переводятся в сантиметры, в которых работает MFnMesh. bmaya закрепляет 1.3.2, проверка gltf import units сверяет импорт в cm, m и mm.
<!-- SECTION:FINAL_SUMMARY:END -->

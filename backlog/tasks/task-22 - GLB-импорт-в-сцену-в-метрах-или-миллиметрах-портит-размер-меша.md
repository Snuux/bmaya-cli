---
id: TASK-22
title: 'GLB: импорт в сцену в метрах или миллиметрах портит размер меша'
status: To Do
assignee: []
created_date: '2026-12-22T09:59:28Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Найдено при выпуске maya-glb-io 1.3.1, ошибка старая. Точки меша при импорте задаются в сантиметрах, а масштаб считается под единицу сцены: в метрах меш выходит в 100 раз меньше, в миллиметрах в 10 раз. Касается и мешей без скина. Исправлять в форке, выпуск форка требует согласия владельца.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 GLB, импортированный в сцену в m и mm, совпадает размером с исходным
- [ ] #2 Скин, морфы и анимация при этом остаются на месте
<!-- AC:END -->

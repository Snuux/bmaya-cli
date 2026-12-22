---
id: TASK-9
title: Экспорт glTF не берёт стиль карт нормалей из окна Maya молча
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:58Z'
updated_date: '2026-12-22T01:19:36Z'
field_updated_at:
  status: '2026-12-22T01:19:36.472Z'
  assignee: '2026-12-22T00:50:48.914Z'
  content: '2026-12-22T01:19:36.472Z'
labels:
  - export
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/_gltf.py
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/export.py
priority: medium
type: bug
ordinal: 9000
workflow_history:
  - at: '2026-12-22T00:11:58Z'
    status: To Do
  - at: '2026-12-22T00:50:48Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:19:36Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
maya-glb-io дополняет параметры экспорта сохранёнными настройками своего окна опций. bmaya не передаёт `normalMapStyle`: если в окне выбран DirectX, `bmaya export X.glb` перевернёт зелёный канал карт нормалей, а ответ этого не покажет. Пункт X2 из старого списка: 2026-12-22 подтверждено, что bmaya параметр не передаёт, сам экспорт с такой настройкой не запускали.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Результат `bmaya export X.glb` не зависит от настроек, сохранённых в окне опций библиотеки
- [x] #2 `options` в ответе показывает стиль карт нормалей
- [x] #3 Проверено экспортом при сохранённой настройке DirectX
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Передавать normalMapStyle явно и показать в options.
2. Проверить при сохранённой настройке DirectX.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Все параметры библиотеки передаются явно, normal_maps виден в options. Файл с сохранённым DirectX побайтно равен файлу без него.
<!-- SECTION:FINAL_SUMMARY:END -->

---
id: TASK-13
title: Импорт GLB со сжатием meshopt говорит, что оно не поддержано
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:12:00Z'
updated_date: '2026-12-22T01:19:38Z'
field_updated_at:
  status: '2026-12-22T01:19:38.263Z'
  assignee: '2026-12-22T00:50:52.705Z'
  content: '2026-12-22T01:19:38.263Z'
labels:
  - gltf
dependencies: []
references:
  - src/bmaya_cli/gltfcontents.py
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/_gltf.py
priority: low
type: enhancement
ordinal: 13000
workflow_history:
  - at: '2026-12-22T00:12:00Z'
    status: To Do
  - at: '2026-12-22T00:50:52Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:19:38Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
`bmaya file import` на GLB с meshopt-сжатием отвечает `GltfError: buffer 1 has no uri and no embedded BIN chunk` (два раза 2026-12-08). По тексту кажется, что файл битый, хотя дело в неподдержанном расширении. Сам импорт meshopt сюда не входит.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Ошибка импорта называет расширение `EXT_meshopt_compression` и говорит, как получить файл без него
- [x] #2 `bmaya inspect` на таком файле тоже называет расширение, а не падает с непонятной ошибкой
- [x] #3 Есть маленький тестовый файл или собранный в тесте заголовок с этим расширением
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Узнавать EXT_meshopt_compression в inspect и import.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
import и inspect называют EXT_ или KHR_meshopt_compression; файл с запасным буфером читается.
<!-- SECTION:FINAL_SUMMARY:END -->

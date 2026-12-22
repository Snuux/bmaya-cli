---
id: TASK-13
title: Импорт GLB со сжатием meshopt говорит, что оно не поддержано
status: To Do
assignee: []
created_date: '2026-12-22T00:12:00Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
`bmaya file import` на GLB с meshopt-сжатием отвечает `GltfError: buffer 1 has no uri and no embedded BIN chunk` (два раза 2026-12-08). По тексту кажется, что файл битый, хотя дело в неподдержанном расширении. Сам импорт meshopt сюда не входит.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Ошибка импорта называет расширение `EXT_meshopt_compression` и говорит, как получить файл без него
- [ ] #2 `bmaya inspect` на таком файле тоже называет расширение, а не падает с непонятной ошибкой
- [ ] #3 Есть маленький тестовый файл или собранный в тесте заголовок с этим расширением
<!-- AC:END -->

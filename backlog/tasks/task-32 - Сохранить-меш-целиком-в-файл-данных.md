---
id: TASK-32
title: Сохранить меш целиком в файл данных
status: Done
assignee:
  - '@claude'
created_date: '2026-12-23T23:38:04Z'
updated_date: '2026-12-31T16:22:01Z'
field_updated_at:
  status: '2026-12-31T16:22:01.558Z'
  assignee: '2026-12-31T15:35:06.241Z'
  content: '2026-12-31T16:22:01.558Z'
labels:
  - mesh
milestone: m-2
dependencies: []
priority: medium
type: feature
ordinal: 30000
workflow_history:
  - at: '2026-12-23T23:38:05Z'
    status: To Do
  - at: '2026-12-31T15:35:06Z'
    from: To Do
    status: In Progress
  - at: '2026-12-31T16:22:01Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Агенты считают сетку в Python вне Maya. По грубому подсчёту, около 90 из 147 кусков кода за четыре дня читали или строили меш вручную, каждый раз с новым форматом и своими ошибками в единицах.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 В файле есть точки, грани, UV, жёсткие рёбра, материалы по граням и блендшейпы, номера вершин как в Maya
- [x] #2 Единицы, ось вверх и пространство координат записаны в самом файле
- [x] #3 Файл читается обычным Python без Maya и bmaya, пример есть в guide
- [x] #4 Нового имени в списке команд верхнего уровня нет
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
По decision-1 новой команды нет: `bmaya export FILE.json --nodes MESH` рядом с .fbx и .glb. JSON со своей пометкой формата: единицы, ось, пространство, точки, грани, UV-наборы, жёсткие рёбра, материалы по граням, цели блендшейпов. Пример чтения в guide.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
`bmaya export FILE.json [MESH ...]`: точки, грани, UV-наборы, жёсткие рёбра, материалы по граням, блендшейпы; единица, ось и пространство записаны в файле. Пример чтения в guide code. Веса скина, наборы цвета и закреплённые нормали в файл не входят, ответ называет это. PR 67.
<!-- SECTION:FINAL_SUMMARY:END -->

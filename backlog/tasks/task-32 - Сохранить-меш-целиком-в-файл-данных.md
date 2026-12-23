---
id: TASK-32
title: Сохранить меш целиком в файл данных
status: To Do
assignee: []
created_date: '2026-12-23T23:38:04Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Агенты считают сетку в Python вне Maya. По грубому подсчёту, около 90 из 147 кусков кода за четыре дня читали или строили меш вручную, каждый раз с новым форматом и своими ошибками в единицах.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 В файле есть точки, грани, UV, жёсткие рёбра, материалы по граням и блендшейпы, номера вершин как в Maya
- [ ] #2 Единицы, ось вверх и пространство координат записаны в самом файле
- [ ] #3 Файл читается обычным Python без Maya и bmaya, пример есть в guide
- [ ] #4 Нового имени в списке команд верхнего уровня нет
<!-- AC:END -->

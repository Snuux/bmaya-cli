---
id: TASK-53
title: views --fit принимает набор и несколько объектов
status: In Progress
assignee:
  - '@claude'
created_date: '2026-12-24T20:50:51Z'
updated_date: '2026-12-31T15:35:32Z'
field_updated_at:
  status: '2026-12-31T15:35:32.684Z'
  assignee: '2026-12-31T15:35:32.684Z'
  content: '2026-12-31T15:35:32.684Z'
labels:
  - views
dependencies: []
priority: low
type: bug
ordinal: 51000
workflow_history:
  - at: '2026-12-24T20:50:52Z'
    status: To Do
  - at: '2026-12-31T15:35:32Z'
    from: To Do
    status: In Progress
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Команда bmaya views с ключом --fit и именем набора падает с сырой ошибкой Maya «Only one object allowed for a query», хотя справка обещает имена через запятую или зону.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 --fit с набором вершин или объектов наводит кадр на них
- [ ] #2 Если навести не на что, ответ говорит причину обычным отказом
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
`--fit` получает набор, несколько узлов или зону: набор раскрывается в вершины и меши до запроса рамки. Пустой набор даёт обычный отказ с подсказкой.
<!-- SECTION:PLAN:END -->

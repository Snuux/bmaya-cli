---
id: TASK-53
title: views --fit принимает набор и несколько объектов
status: Done
assignee:
  - '@claude'
created_date: '2026-12-24T20:50:51Z'
updated_date: '2026-12-31T16:21:59Z'
field_updated_at:
  status: '2026-12-31T16:21:59.454Z'
  assignee: '2026-12-31T15:35:32.684Z'
  content: '2026-12-31T16:21:59.454Z'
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
  - at: '2026-12-31T16:21:59Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Команда bmaya views с ключом --fit и именем набора падает с сырой ошибкой Maya «Only one object allowed for a query», хотя справка обещает имена через запятую или зону.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 --fit с набором вершин или объектов наводит кадр на них
- [x] #2 Если навести не на что, ответ говорит причину обычным отказом
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
`--fit` получает набор, несколько узлов или зону: набор раскрывается в вершины и меши до запроса рамки. Пустой набор даёт обычный отказ с подсказкой.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
`--fit` у views, shot и playblast принимает набор вершин, граней или объектов, несколько имён и зону; пустой набор даёт обычный отказ с подсказкой. Проверено в Maya без окна, проверка сломана нарочно и поймала. Исходный текст ошибки Maya не повторился: на нынешнем коде имя набора падало иначе, это место исправлено. PR 67.
<!-- SECTION:FINAL_SUMMARY:END -->

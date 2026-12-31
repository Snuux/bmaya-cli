---
id: TASK-33
title: Создать или обновить меш из файла данных
status: Done
assignee:
  - '@claude'
created_date: '2026-12-23T23:38:05Z'
updated_date: '2026-12-31T16:22:03Z'
field_updated_at:
  status: '2026-12-31T16:22:03.770Z'
  assignee: '2026-12-31T15:35:20.587Z'
  content: '2026-12-31T16:22:03.770Z'
labels:
  - mesh
milestone: m-2
dependencies:
  - TASK-32
priority: medium
type: feature
ordinal: 31000
workflow_history:
  - at: '2026-12-23T23:38:06Z'
    status: To Do
  - at: '2026-12-31T15:35:20Z'
    from: To Do
    status: In Progress
  - at: '2026-12-31T16:22:03Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Обратная половина обмена: посчитанную сетку агенты возвращают в Maya самодельным кодом и часто пересобирают ради этого всю сцену.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Сохранение и загрузка подряд дают тот же меш: точки, грани, UV, рёбра, материалы, блендшейпы
- [x] #2 При той же топологии можно обновить точки или UV существующего меша, его скин и материалы остаются
- [x] #3 При другой топологии обновление отказывает и называет различие
- [x] #4 Испорченный файл даёт понятную ошибку и не оставляет в сцене мусора, bmaya undo убирает загруженное
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
`bmaya file import FILE.json` создаёт меш, `--onto MESH` обновляет точки и UV существующего при той же топологии под скином. Сначала полная проверка файла, потом сцена; один шаг undo.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
`bmaya file import FILE.json` создаёт меш, `--onto MESH` обновляет точки и UV под скином и материалами. Другая сетка и испорченный файл дают отказ до правки сцены, загрузка снимается одним undo. Проверено в сантиметрах и метрах, Y и Z вверх. PR 67.
<!-- SECTION:FINAL_SUMMARY:END -->

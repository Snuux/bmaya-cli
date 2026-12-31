---
id: TASK-33
title: Создать или обновить меш из файла данных
status: In Progress
assignee:
  - '@claude'
created_date: '2026-12-23T23:38:05Z'
updated_date: '2026-12-31T15:35:20Z'
field_updated_at:
  status: '2026-12-31T15:35:20.587Z'
  assignee: '2026-12-31T15:35:20.587Z'
  content: '2026-12-31T15:35:20.587Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Обратная половина обмена: посчитанную сетку агенты возвращают в Maya самодельным кодом и часто пересобирают ради этого всю сцену.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Сохранение и загрузка подряд дают тот же меш: точки, грани, UV, рёбра, материалы, блендшейпы
- [ ] #2 При той же топологии можно обновить точки или UV существующего меша, его скин и материалы остаются
- [ ] #3 При другой топологии обновление отказывает и называет различие
- [ ] #4 Испорченный файл даёт понятную ошибку и не оставляет в сцене мусора, bmaya undo убирает загруженное
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
`bmaya file import FILE.json` создаёт меш, `--onto MESH` обновляет точки и UV существующего при той же топологии под скином. Сначала полная проверка файла, потом сцена; один шаг undo.
<!-- SECTION:PLAN:END -->

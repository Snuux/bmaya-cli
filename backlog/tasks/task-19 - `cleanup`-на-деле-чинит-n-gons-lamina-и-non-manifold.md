---
id: TASK-19
title: '`cleanup` на деле чинит n-gons, lamina и non-manifold'
status: Done
assignee: []
created_date: '2026-12-22T01:53:51Z'
updated_date: '2026-12-22T02:07:36Z'
field_updated_at:
  content: '2026-12-22T02:07:36.866Z'
  status: '2026-12-22T02:07:36.866Z'
labels: []
dependencies: []
priority: high
type: bug
ordinal: 19000
workflow_history:
  - at: '2026-12-22T01:53:52Z'
    status: To Do
  - at: '2026-12-22T02:07:36Z'
    from: To Do
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
cleanup_mesh передаёт в polyCleanupArgList selectOnly=0, а скрипт Maya правит меш только при 1. Поэтому n-gons (даже с --ngons), lamina faces и non-manifold остаются как были, а слияние вершин может само сделать non-manifold рёбра.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 cleanup --ngons оставляет только треугольники и квады, без ключа n-gons не тронуты
- [x] #2 audit предлагает cleanup для того, что он чинит, и только для этого
- [x] #3 Проверки в Maya падают, если флаг вернуть
- [x] #4 cleanup убирает lamina faces и рёбра нулевой длины; двусторонние карточки, мелкие меши, складки, цвета и UV не меняются
<!-- AC:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Скрипту Maya передаётся selectOnly=1, шаги впервые работают. Критерий про non-manifold и грани нулевой площади снят: эти шаги Maya рвут карточки и кубы с общим ребром и удаляют настоящие мелкие грани, поэтому выключены, справка об этом говорит. Двусторонние карточки не свариваются (double_sided в ответе).
<!-- SECTION:FINAL_SUMMARY:END -->

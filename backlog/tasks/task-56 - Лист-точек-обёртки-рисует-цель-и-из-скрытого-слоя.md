---
id: TASK-56
title: Лист точек обёртки рисует цель и из скрытого слоя
status: Done
assignee:
  - '@claude'
created_date: '2026-12-24T21:58:53Z'
updated_date: '2026-12-25T09:18:20Z'
field_updated_at:
  status: '2026-12-25T09:18:20.895Z'
  assignee: '2026-12-25T02:21:40.829Z'
  content: '2026-12-25T09:18:20.378Z'
labels:
  - wrap
milestone: m-5
dependencies: []
priority: medium
type: bug
ordinal: 54000
workflow_history:
  - at: '2026-12-24T21:58:54Z'
    status: To Do
  - at: '2026-12-25T02:21:40Z'
    from: To Do
    status: In Progress
  - at: '2026-12-25T09:18:20Z'
    checked: {ac: [1, 2, 3]}
  - at: '2026-12-25T09:18:20Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Если цель лежит в выключенном слое отображения, лист `bmaya wrap --points -o` рисует вместо неё пустой серый фон с точкой посередине и ничего об этом не говорит. Агент читает координаты с пустой картинки. Воспроизведено 25.12.2026: слой включили, та же команда нарисовала цель. `bmaya views` тот же скрытый меш рисует правильно.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Цель и база видны на листе точек, даже если скрыты слоем, родителем или собственной видимостью
- [x] #2 После команды видимость в сцене такая же, как была
- [x] #3 Проверка в Maya падает, если цель на листе не нарисована
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. viewport.shown_for: что прячет меш (своя видимость, родитель, слой, override).
2. На время листа точек включать это и гасить остальную геометрию, как сейчас.
3. Проверка в Maya: лист со скрытой целью такой же, как с видимой, видимость после команды прежняя.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Лист точек показывает базу и цель на время снимка и возвращает видимость как была. Проверка в Maya прячет цель тремя способами (сама, родитель, слой), сравнивает лист с видимым и видимость после.
<!-- SECTION:FINAL_SUMMARY:END -->

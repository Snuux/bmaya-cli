---
id: TASK-63
title: Ускорить обёртку головы и самых больших объёмов
status: To Do
assignee: []
created_date: '2026-12-25T09:17:56Z'
updated_date: '2026-12-25T11:25:08Z'
field_updated_at:
  content: '2026-12-25T11:25:08.605Z'
labels:
  - wrap
milestone: m-5
dependencies:
  - TASK-57
priority: low
ordinal: 61000
workflow_history:
  - at: '2026-12-25T09:17:57Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
На стенде отдельная голова, голова на целой фигуре и самый большой объём считаются на 10-65 % дольше порога. Тело в пороге. Число повторов уже пробовали убавить: волосы и одежда ложатся хуже.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Каждый случай стенда укладывается в свой порог времени
- [ ] #2 Числа о ровности и близости не хуже прежних
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
Поиск ближайшей точки на треугольнике переписан, числа раскладки совпали до знака: голова 34,7 → 29,5 с, самый большой объём 11,3 → 7,8 с. Осталась голова на целой фигуре.
<!-- SECTION:NOTES:END -->

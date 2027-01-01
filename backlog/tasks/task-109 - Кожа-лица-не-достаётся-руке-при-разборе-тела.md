---
id: TASK-109
title: Кожа лица не достаётся руке при разборе тела
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T18:02:00Z'
updated_date: '2027-01-01T19:18:52Z'
field_updated_at:
  status: '2027-01-01T19:18:52.070Z'
  assignee: '2027-01-01T19:18:50.290Z'
  content: '2027-01-01T19:18:51.506Z'
labels:
  - skin
dependencies: []
ordinal: 99000
workflow_history:
  - at: '2027-01-01T18:02:02Z'
    status: To Do
  - at: '2027-01-01T19:18:50Z'
    from: To Do
    status: In Progress
  - at: '2027-01-01T19:18:51Z'
    checked: {ac: [1, 2, 3]}
  - at: '2027-01-01T19:18:52Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
На готовом персонаже внутренняя сторона губ и век отнесена к локтю и плечу: она смотрит от кости головы, а рука стоит сбоку. Отчёт --bend от этого называет голову среди костей локтя и занижает объём.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Кожа, окружённая кожей другой кости, достаётся этой кости, а не дальней
- [x] #2 Отчёт --bend у локтя и плеча не называет голову
- [x] #3 Тест падает без правки
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Кожа, окружённая кожей далёкой кости, отдаётся соседям до измерения сгибов.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
bendcheck убирает островки: пятно среди кожи чужой кости достаётся тем, кто вокруг. Тест падает на прежнем коде.
<!-- SECTION:FINAL_SUMMARY:END -->

---
id: TASK-113
title: Челюсть и глаза не забирают кожу головы при привязке
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T18:22:44Z'
updated_date: '2027-01-01T19:19:43Z'
field_updated_at:
  status: '2027-01-01T19:19:43.944Z'
  assignee: '2027-01-01T19:19:42.325Z'
  content: '2027-01-01T19:19:43.360Z'
labels:
  - skin
dependencies: []
ordinal: 103000
workflow_history:
  - at: '2027-01-01T18:22:47Z'
    status: To Do
  - at: '2027-01-01T19:19:42Z'
    from: To Do
    status: In Progress
  - at: '2027-01-01T19:19:43Z'
    checked: {ac: [1, 2, 3, 4]}
  - at: '2027-01-01T19:19:43Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
У сустава челюсти или глаза нет продолжения, поэтому --bind не знает, куда идёт его кость. Челюсть получает лоб и темя, глаза забирают кожу вокруг себя, и голова рвётся при наклоне.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Последний сустав лица (глаз, челюсть, бровь) не получает кожу головы
- [x] #2 Отдельный кусок сетки вокруг сустава глаза целиком идёт за этим суставом
- [x] #3 Ответ называет суставы лица, которые остались без кожи
- [x] #4 Тест падает без правки
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Последние суставы лица не держат кожу головы, глаз получает только отдельный кусок сетки вокруг себя.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Новый модуль facejoints.py, в ответе --bind поле face. Тесты в test_bridge_facejoints.py.
<!-- SECTION:FINAL_SUMMARY:END -->

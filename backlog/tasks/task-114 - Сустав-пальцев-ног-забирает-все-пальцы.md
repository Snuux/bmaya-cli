---
id: TASK-114
title: Сустав пальцев ног забирает все пальцы
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T18:58:43Z'
updated_date: '2027-01-01T19:20:03Z'
field_updated_at:
  status: '2027-01-01T19:20:03.676Z'
  assignee: '2027-01-01T19:20:00.891Z'
  content: '2027-01-01T19:20:02.779Z'
labels:
  - skin
dependencies: []
ordinal: 104000
workflow_history:
  - at: '2027-01-01T18:58:45Z'
    status: To Do
  - at: '2027-01-01T19:20:00Z'
    from: To Do
    status: In Progress
  - at: '2027-01-01T19:20:02Z'
    checked: {ac: [1, 2, 3]}
  - at: '2027-01-01T19:20:03Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
После привязки большой палец оставался со стопой: кость пальцев направлена от щиколотки в пол, и её конец не доходил до носка. При согнутых пальцах стопа рвалась, а числа по сгибам этого не показывали.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Последний сустав конечности держит всю плоть за ним, которая ближе к нему, чем к другим костям
- [x] #2 Тест со стопой падает без правки
- [x] #3 Оценки стенда не хуже прежних
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Последний сустав конечности держит плоть за ним, а направление берёт от самой плоти, если сустав не метка конца.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Все пальцы идут за одним суставом. Сустав-макушка по-прежнему метка конца. Стенд: 8 прошли, 3 не прошли, те же, что на прежнем коде.
<!-- SECTION:FINAL_SUMMARY:END -->

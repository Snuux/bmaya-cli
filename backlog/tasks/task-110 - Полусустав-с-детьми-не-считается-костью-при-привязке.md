---
id: TASK-110
title: Полусустав с детьми не считается костью при привязке
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T18:02:02Z'
updated_date: '2027-01-01T19:19:05Z'
field_updated_at:
  status: '2027-01-01T19:19:05.934Z'
  assignee: '2027-01-01T19:19:03.979Z'
  content: '2027-01-01T19:19:05.304Z'
labels:
  - skin
dependencies: []
ordinal: 100000
workflow_history:
  - at: '2027-01-01T18:02:04Z'
    status: To Do
  - at: '2027-01-01T19:19:03Z'
    from: To Do
    status: In Progress
  - at: '2027-01-01T19:19:05Z'
    checked: {ac: [1, 2, 3]}
  - at: '2027-01-01T19:19:05Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
В ригах у полусустава локтя или колена бывают свои дети: сгиб, кончик, чашечка. --bind принимает такой полусустав за кость предплечья и отдаёт ему кожу до запястья.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Суставы, которые ездят за другими и стоят на месте сустава, и всё под ними костями не считаются
- [x] #2 После --bind на таком риге запястье держат предплечье и кисть
- [x] #3 Тест падает без правки
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Полусустав с детьми распознаётся по тому, что его ведут другие суставы и что на его месте стоит сустав цепочки.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
При привязке такие суставы и всё под ними костями не считаются, формы поз их тоже знают. Тест падает на прежнем коде.
<!-- SECTION:FINAL_SUMMARY:END -->

---
id: TASK-111
title: Привязка даёт кожу помощникам, которые уже есть в риге
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T18:02:04Z'
updated_date: '2027-01-01T19:19:18Z'
field_updated_at:
  status: '2027-01-01T19:19:18.757Z'
  assignee: '2027-01-01T19:19:16.969Z'
  content: '2027-01-01T19:19:18.135Z'
labels:
  - skin
dependencies: []
ordinal: 101000
workflow_history:
  - at: '2027-01-01T18:02:06Z'
    status: To Do
  - at: '2027-01-01T19:19:16Z'
    from: To Do
    status: In Progress
  - at: '2027-01-01T19:19:18Z'
    checked: {ac: [1, 2, 3, 4]}
  - at: '2027-01-01T19:19:18Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
В риге уже стоят полусуставы и суставы скручивания, но --bind оставляет их пустыми, а --helpers отвечает, что они уже есть. Сгиб остаётся тонким, хотя нужные суставы в скелете есть.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 --bind узнаёт помощника рига по тому, как он поворачивается за суставом, и даёт ему кожу по тому же правилу, что своему
- [x] #2 --helpers заполняет пустых помощников рига, а не отказывается
- [x] #3 Локоть и колено на таком риге держат не меньше объёма, чем со своими помощниками bmaya
- [x] #4 Сустав, чьё движение непонятно, не трогается и назван в ответе
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Повернуть суставы на пробу и посмотреть, кто едет за ними на половину сгиба или на долю поворота.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Новый модуль ridden.py. --bind и --helpers дают кожу помощникам рига, остальные названы в helpers. Проверка в Maya сравнивает локоть с помощниками рига и с нашими: разница меньше 3 %.
<!-- SECTION:FINAL_SUMMARY:END -->

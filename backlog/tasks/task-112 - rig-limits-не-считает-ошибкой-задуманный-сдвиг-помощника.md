---
id: TASK-112
title: rig --limits не считает ошибкой задуманный сдвиг помощника
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T18:02:06Z'
updated_date: '2027-01-01T19:19:33Z'
field_updated_at:
  status: '2027-01-01T19:19:33.528Z'
  assignee: '2027-01-01T19:19:31.983Z'
  content: '2027-01-01T19:19:32.992Z'
labels:
  - rig
dependencies: []
ordinal: 102000
workflow_history:
  - at: '2027-01-01T18:02:08Z'
    status: To Do
  - at: '2027-01-01T19:19:31Z'
    from: To Do
    status: In Progress
  - at: '2027-01-01T19:19:32Z'
    checked: {ac: [1, 2, 3]}
  - at: '2027-01-01T19:19:33Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Помощники, которые отъезжают при сгибе, чтобы держать объём (кончик локтя, дельта, фаланги), названы поломкой рига. Настоящие поломки тонут среди них.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Сустав-помощник, который едет за суставом по сети узлов меньше, чем на радиус конечности, не попадает в issues и worst
- [x] #2 Такие сдвиги посчитаны отдельно одной строкой
- [x] #3 Настоящий отрыв кости по-прежнему назван
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Сдвиг сустава считать задуманным, если его ведут только повороты суставов скелета и он не больше десятой доли конечности.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Такие сдвиги собраны в поле aside. Граница взята от длины конечности (0,1), а не от радиуса: радиуса rig --limits не знает. На модели 14 ложных замечаний стали нулём, настоящее осталось.
<!-- SECTION:FINAL_SUMMARY:END -->

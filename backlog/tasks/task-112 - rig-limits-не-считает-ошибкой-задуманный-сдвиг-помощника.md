---
id: TASK-112
title: rig --limits не считает ошибкой задуманный сдвиг помощника
status: To Do
assignee: []
created_date: '2027-01-01T18:02:06Z'
labels:
  - rig
dependencies: []
ordinal: 102000
workflow_history:
  - at: '2027-01-01T18:02:08Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Помощники, которые отъезжают при сгибе, чтобы держать объём (кончик локтя, дельта, фаланги), названы поломкой рига. Настоящие поломки тонут среди них.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Сустав-помощник, который едет за суставом по сети узлов меньше, чем на радиус конечности, не попадает в issues и worst
- [ ] #2 Такие сдвиги посчитаны отдельно одной строкой
- [ ] #3 Настоящий отрыв кости по-прежнему назван
<!-- AC:END -->

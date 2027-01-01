---
id: TASK-117
title: Проверка одежды не считает проткнутой кожу рядом с толстым воротом
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T19:20:39Z'
updated_date: '2027-01-01T19:42:57Z'
field_updated_at:
  status: '2027-01-01T19:21:04.051Z'
  assignee: '2027-01-01T19:21:01.845Z'
  content: '2027-01-01T19:42:57.339Z'
labels:
  - skin
dependencies: []
ordinal: 107000
workflow_history:
  - at: '2027-01-01T19:20:41Z'
    status: To Do
  - at: '2027-01-01T19:21:01Z'
    from: To Do
    status: In Progress
  - at: '2027-01-01T19:21:03Z'
    checked: {ac: [1, 2, 3]}
  - at: '2027-01-01T19:21:04Z'
    from: In Progress
    status: Done
  - at: '2027-01-01T19:42:57Z'
    checked: {ac: [3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
У ворота и проймы ткань имеет толщину. В skin --bend --over голая кожа рядом с кромкой считалась проткнувшей рубашку на 1,4 см, хотя на картинке там просто открытое тело, и агент чинил бы здоровое место.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Тест с подогнутым краем падает без правки
- [x] #2 Настоящие протыкания по-прежнему названы
- [x] #3 У кромки кожа названа, только если ткань лежит прямо под ней
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Спрашивать, есть ли ткань прямо под кожей, которая вышла наружу.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
У кромки through.crossed ищет ткань лучом внутрь тела, вдали от кромки всё по-прежнему: голень, которая вышла из штанины, названа. На настоящей рубашке ложные 1,4 см пропали, старая юбка названа с 7,6 см.
<!-- SECTION:FINAL_SUMMARY:END -->

---
id: TASK-109
title: Кожа лица не достаётся руке при разборе тела
status: To Do
assignee: []
created_date: '2027-01-01T18:02:00Z'
labels:
  - skin
dependencies: []
ordinal: 99000
workflow_history:
  - at: '2027-01-01T18:02:02Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
На готовом персонаже внутренняя сторона губ и век отнесена к локтю и плечу: она смотрит от кости головы, а рука стоит сбоку. Отчёт --bend от этого называет голову среди костей локтя и занижает объём.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Кожа, окружённая кожей другой кости, достаётся этой кости, а не дальней
- [ ] #2 Отчёт --bend у локтя и плеча не называет голову
- [ ] #3 Тест падает без правки
<!-- AC:END -->

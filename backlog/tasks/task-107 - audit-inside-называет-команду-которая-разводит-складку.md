---
id: TASK-107
title: audit --inside называет команду, которая разводит складку
status: To Do
assignee: []
created_date: '2027-01-01T13:31:08Z'
labels:
  - skin
milestone: m-7
dependencies:
  - TASK-106
priority: medium
ordinal: 97000
workflow_history:
  - at: '2027-01-01T13:31:21Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
audit --inside находит сгиб, в котором кожа вошла сама в себя, но в next советует только посмотреть и повернуть сустав меньше. Для колена, локтя и пальца у bmaya есть команда, которая лечит это в весах: skin --fold с широкой внутренней стороной. Агент должен получить её готовой.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Для складки колена, локтя или пальца next содержит готовую команду skin --fold с именем сустава
- [ ] #2 Если складка уже такая широкая или сгиб глубже, чем веса могут вылечить, next говорит, что поможет вместо этого
- [ ] #3 Команда из next на теле с такой складкой уменьшает или убирает найденное место
<!-- AC:END -->

---
id: TASK-105
title: Две команды сразу иногда запускают две Maya
status: To Do
assignee: []
created_date: '2027-01-01T12:31:54Z'
labels:
  - cli
dependencies: []
ordinal: 96000
workflow_history:
  - at: '2027-01-01T12:32:00Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Когда Maya нет и две команды приходят разом, вторая должна дождаться Maya первой. Изредка она успевает посмотреть список до того, как первая Maya записалась, а замок проверяет уже после того, как он снят, и запускает ещё одну. Тест test_two_commands_at_once_share_the_maya_one_of_them_started упал так один раз из нескольких прогонов на загруженном ПК.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Команда, которая взяла замок, ещё раз смотрит, не появилась ли Maya, и берёт её
- [ ] #2 Тест на этот порядок событий падает без правки и проходит с ней
<!-- AC:END -->

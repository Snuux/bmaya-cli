---
id: TASK-105
title: Две команды сразу иногда запускают две Maya
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T12:31:54Z'
updated_date: '2027-01-01T13:43:00Z'
field_updated_at:
  status: '2027-01-01T13:43:00.855Z'
  assignee: '2027-01-01T13:43:00.855Z'
  content: '2027-01-01T13:43:00.855Z'
labels:
  - cli
dependencies: []
ordinal: 96000
workflow_history:
  - at: '2027-01-01T12:32:00Z'
    status: To Do
  - at: '2027-01-01T13:43:00Z'
    from: To Do
    status: Done
    checked: {ac: [1, 2]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Когда Maya нет и две команды приходят разом, вторая должна дождаться Maya первой. Изредка она успевает посмотреть список до того, как первая Maya записалась, а замок проверяет уже после того, как он снят, и запускает ещё одну. Тест test_two_commands_at_once_share_the_maya_one_of_them_started упал так один раз из нескольких прогонов на загруженном ПК.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Команда, которая взяла замок, ещё раз смотрит, не появилась ли Maya, и берёт её
- [x] #2 Тест на этот порядок событий падает без правки и проходит с ней
<!-- AC:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Вторая команда теперь ещё раз смотрит на запущенные Maya под общим замком и берёт ту, что успела подняться. Заодно закрыты ещё три похожих окна. Проверено: новый тест на этот порядок событий падает на старом коде, прежний неустойчивый тест 400 раз подряд без падений (раньше 3–6), две команды сразу с настоящей Maya подняли одну.
<!-- SECTION:FINAL_SUMMARY:END -->

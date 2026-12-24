---
id: TASK-53
title: views --fit принимает набор и несколько объектов
status: To Do
assignee: []
created_date: '2026-12-24T20:50:51Z'
labels:
  - views
dependencies: []
priority: low
type: bug
ordinal: 51000
workflow_history:
  - at: '2026-12-24T20:50:52Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Команда bmaya views с ключом --fit и именем набора падает с сырой ошибкой Maya «Only one object allowed for a query», хотя справка обещает имена через запятую или зону.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 --fit с набором вершин или объектов наводит кадр на них
- [ ] #2 Если навести не на что, ответ говорит причину обычным отказом
<!-- AC:END -->

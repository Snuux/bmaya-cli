---
id: TASK-115
title: Одежде подсказывается взять формы поз у тела
status: To Do
assignee: []
created_date: '2027-01-01T18:58:45Z'
labels:
  - skin
dependencies: []
ordinal: 105000
workflow_history:
  - at: '2027-01-01T18:58:48Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
--copy-from переносит только веса. Если у тела есть формы поз, в приседе кожа выталкивается сквозь чулок, и ни одна команда не говорила, что одежде нужны те же формы.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 После --copy-from с тела с формами next называет bmaya transfer BODY CLOTH --follow
- [ ] #2 --bend --over при протыкании называет ту же команду, пока форм у одежды нет
- [ ] #3 Когда формы есть, подсказка исчезает
<!-- AC:END -->

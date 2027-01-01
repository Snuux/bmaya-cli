---
id: TASK-115
title: Одежде подсказывается взять формы поз у тела
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T18:58:45Z'
updated_date: '2027-01-01T19:20:23Z'
field_updated_at:
  status: '2027-01-01T19:20:23.978Z'
  assignee: '2027-01-01T19:20:21.479Z'
  content: '2027-01-01T19:20:22.965Z'
labels:
  - skin
dependencies: []
ordinal: 105000
workflow_history:
  - at: '2027-01-01T18:58:48Z'
    status: To Do
  - at: '2027-01-01T19:20:21Z'
    from: To Do
    status: In Progress
  - at: '2027-01-01T19:20:22Z'
    checked: {ac: [1, 2, 3]}
  - at: '2027-01-01T19:20:23Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
--copy-from переносит только веса. Если у тела есть формы поз, в приседе кожа выталкивается сквозь чулок, и ни одна команда не говорила, что одежде нужны те же формы.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 После --copy-from с тела с формами next называет bmaya transfer BODY CLOTH --follow
- [x] #2 --bend --over при протыкании называет ту же команду, пока форм у одежды нет
- [x] #3 Когда формы есть, подсказка исчезает
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Сравнить имена форм тела и одежды в --copy-from и --bend --over.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
next называет bmaya transfer BODY CLOTH --follow, пока форм у одежды нет. Проверка в Maya «clothes take shapes».
<!-- SECTION:FINAL_SUMMARY:END -->

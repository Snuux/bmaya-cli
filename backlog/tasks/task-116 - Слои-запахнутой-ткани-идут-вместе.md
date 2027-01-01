---
id: TASK-116
title: Слои запахнутой ткани идут вместе
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T19:18:33Z'
updated_date: '2027-01-01T19:20:53Z'
field_updated_at:
  status: '2027-01-01T19:20:53.927Z'
  assignee: '2027-01-01T19:20:52.674Z'
  content: '2027-01-01T19:20:53.585Z'
labels:
  - skin
dependencies: []
ordinal: 106000
workflow_history:
  - at: '2027-01-01T19:18:38Z'
    status: To Do
  - at: '2027-01-01T19:20:52Z'
    from: To Do
    status: In Progress
  - at: '2027-01-01T19:20:53Z'
    checked: {ac: [1, 2, 3]}
  - at: '2027-01-01T19:20:53Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Веса одежды считаются вдоль ткани. У юбки с запахом и у куртки с застёжкой два слоя лежат друг на друге, а вдоль ткани они далеко, поэтому каждый шёл за своей ногой и край рвался ступенькой.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Слой, который лежит на другом слое и смотрит туда же, получает такие же веса
- [x] #2 Тест с запахнутой юбкой падает без правки
- [x] #3 На настоящей юбке край в приседе ровный
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Найти слои лучами вдоль нормали и связать их в общей системе весов.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
worn.overlaps находит слои, fill держит их вместе. В тесте с запахнутой юбкой разница весов двух слоёв упала с 1,0 до 0,03. Рваная ступенька на краю настоящей юбки пропала.
<!-- SECTION:FINAL_SUMMARY:END -->

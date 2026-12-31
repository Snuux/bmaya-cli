---
id: TASK-99
title: Мелкие ответы команд понятны с первого раза
status: Done
assignee:
  - '@claude'
created_date: '2026-12-31T21:06:08Z'
updated_date: '2026-12-31T21:49:11Z'
field_updated_at:
  status: '2026-12-31T21:49:11.967Z'
  content: '2026-12-31T21:49:11.968Z'
labels:
  - cli
dependencies: []
ordinal: 95000
workflow_history:
  - at: '2026-12-31T21:06:14Z'
    status: In Progress
  - at: '2026-12-31T21:49:11Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4, 5]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Свежие агенты спотыкались о мелочи вне обёртки: undo кладёт в next имя шага, а не команду; views A B --compare отвечает только expected one argument; scene не показывает наборы граней; bmaya wait после долгой команды теряет путь -o; worst у diff даёт точку и координаты, которые не сходятся.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 next у undo это команда или его нет
- [x] #2 Отказ views A B --compare называет верную запись
- [x] #3 Наборы сцены видны без exec
- [x] #4 Картинка команды, которую дождался bmaya wait, ложится туда, куда просил -o
- [x] #5 Координаты и номер вершины в worst у diff указывают одно место
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
После TASK-97 тем же помощником, каждая мелочь с тестом.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Мелкие ответы говорят прямо с первого раза: next у undo, запись views --compare, наборы в scene, картинка после wait, место в worst у diff. На каждую мелочь есть тест. PR 78.
<!-- SECTION:FINAL_SUMMARY:END -->

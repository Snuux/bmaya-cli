---
id: TASK-99
title: Мелкие ответы команд понятны с первого раза
status: In Progress
assignee:
  - '@claude'
created_date: '2026-12-31T21:06:08Z'
labels:
  - cli
dependencies: []
ordinal: 95000
workflow_history:
  - at: '2026-12-31T21:06:14Z'
    status: In Progress
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Свежие агенты спотыкались о мелочи вне обёртки: undo кладёт в next имя шага, а не команду; views A B --compare отвечает только expected one argument; scene не показывает наборы граней; bmaya wait после долгой команды теряет путь -o; worst у diff даёт точку и координаты, которые не сходятся.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 next у undo это команда или его нет
- [ ] #2 Отказ views A B --compare называет верную запись
- [ ] #3 Наборы сцены видны без exec
- [ ] #4 Картинка команды, которую дождался bmaya wait, ложится туда, куда просил -o
- [ ] #5 Координаты и номер вершины в worst у diff указывают одно место
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
После TASK-97 тем же помощником, каждая мелочь с тестом.
<!-- SECTION:PLAN:END -->

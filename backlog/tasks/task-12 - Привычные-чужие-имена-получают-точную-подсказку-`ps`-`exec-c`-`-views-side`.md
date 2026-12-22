---
id: TASK-12
title: >-
  Привычные чужие имена получают точную подсказку: `ps`, `exec -c`, `--views
  side`
status: To Do
assignee: []
created_date: '2026-12-22T00:11:59Z'
labels:
  - cli
dependencies: []
references:
  - src/bmaya_cli/cli.py
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/views.py
priority: low
type: enhancement
ordinal: 12000
workflow_history:
  - at: '2026-12-22T00:11:59Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
С 5 декабря агенты снова угадывали: `bmaya ps` (3 раза, подсказка только «--help lists the commands»), `bmaya exec -c КОД` (3 раза, как у python), `views --views side`. Подбор ближайшего имени тут не помогает: слова не похожи.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Ошибка `bmaya ps` называет `bmaya status` и `bmaya sessions`
- [ ] #2 `bmaya exec -c КОД` выполняет код либо показывает верную форму вызова
- [ ] #3 Ошибка на вид `side` предлагает `left` и `right`
- [ ] #4 Случаи покрыты pytest
<!-- AC:END -->

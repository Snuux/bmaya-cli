---
id: TASK-12
title: >-
  Привычные чужие имена получают точную подсказку: `ps`, `exec -c`, `--views
  side`
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:59Z'
updated_date: '2026-12-22T01:37:31Z'
field_updated_at:
  status: '2026-12-22T01:37:31.486Z'
  assignee: '2026-12-22T01:23:04.517Z'
  content: '2026-12-22T01:37:31.487Z'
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
  - at: '2026-12-22T01:23:04Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:33:35Z'
    checked: {ac: [1, 2]}
  - at: '2026-12-22T01:37:31Z'
    from: In Progress
    status: Done
    checked: {ac: [3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
С 5 декабря агенты снова угадывали: `bmaya ps` (3 раза, подсказка только «--help lists the commands»), `bmaya exec -c КОД` (3 раза, как у python), `views --views side`. Подбор ближайшего имени тут не помогает: слова не похожи.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Ошибка `bmaya ps` называет `bmaya status` и `bmaya sessions`
- [x] #2 `bmaya exec -c КОД` выполняет код либо показывает верную форму вызова
- [x] #3 Ошибка на вид `side` предлагает `left` и `right`
- [x] #4 Случаи покрыты pytest
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Исправить подсказки, покрыть pytest без Maya, проверить вживую.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
ps предлагает status и sessions, exec -c работает как в python, вид side предлагает left или right.
<!-- SECTION:FINAL_SUMMARY:END -->

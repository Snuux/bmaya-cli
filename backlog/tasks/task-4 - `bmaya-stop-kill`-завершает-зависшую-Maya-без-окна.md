---
id: TASK-4
title: '`bmaya stop --kill` завершает зависшую Maya без окна'
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:18Z'
updated_date: '2026-12-22T01:22:35Z'
field_updated_at:
  status: '2026-12-22T01:22:35.981Z'
  assignee: '2026-12-22T00:50:28.884Z'
  content: '2026-12-22T01:22:35.981Z'
labels:
  - sessions
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/dispatch.py
  - src/bmaya_cli/launch.py
priority: high
type: feature
ordinal: 4000
workflow_history:
  - at: '2026-12-22T00:11:19Z'
    status: To Do
  - at: '2026-12-22T00:50:28Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:22:35Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4, 5]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
`stop` ждёт главный поток, а он занят, поэтому зависшую команду нечем прервать. 2026-12-09 `u3dLayout` считал 22 минуты: агент три раза ждал через `bmaya wait`, искал отмену в справке, `stop` не прошёл, и он завершил процесс через `taskkill`. То же было 2026-11-24. После этого `bmaya logs --crashes` называет сессию упавшей. Ещё `stop` ответил «waiting behind another client's command», хотя впереди была своя команда. Это пункт J4 из старого списка.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 `bmaya stop ID --kill` завершает Maya без окна, пока её главный поток занят
- [x] #2 Для Maya с окном `--kill` отказывает
- [x] #3 При недавней работе другого клиента `--kill` отказывает без `--force`
- [x] #4 В журнале видно, кто завершил сессию, и `logs --crashes` не считает её падением
- [x] #5 Когда `stop` стоит в очереди, ответ говорит, чья команда занимает Maya (своя или другого клиента), и называет `--kill`
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. stop --kill в CLI: процесс завершает командная строка, мост не нужен.
2. Защита: окно, чужой клиент, чужой pid.
3. Запись в журнал и logs --crashes.
4. Ответ очереди называет, чья команда занимает Maya.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
stop --kill завершает процесс из командной строки по реестру и журналу, с проверкой времени создания процесса. Отказы: окно, другой клиент, нет выполняемой команды. В журнале запись killed. Очередь называет, чья команда занимает Maya. Проверено вживую: sleep и Python, держащий GIL.
<!-- SECTION:FINAL_SUMMARY:END -->

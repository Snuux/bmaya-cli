---
id: TASK-4
title: '`bmaya stop --kill` завершает зависшую Maya без окна'
status: To Do
assignee: []
created_date: '2026-12-22T00:11:18Z'
updated_date: '2026-12-22T00:11:56Z'
field_updated_at:
  content: '2026-12-22T00:11:56.573Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
`stop` ждёт главный поток, а он занят, поэтому зависшую команду нечем прервать. 2026-12-09 `u3dLayout` считал 22 минуты: агент три раза ждал через `bmaya wait`, искал отмену в справке, `stop` не прошёл, и он завершил процесс через `taskkill`. То же было 2026-11-24. После этого `bmaya logs --crashes` называет сессию упавшей. Ещё `stop` ответил «waiting behind another client's command», хотя впереди была своя команда. Это пункт J4 из старого списка.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 `bmaya stop ID --kill` завершает Maya без окна, пока её главный поток занят
- [ ] #2 Для Maya с окном `--kill` отказывает
- [ ] #3 При недавней работе другого клиента `--kill` отказывает без `--force`
- [ ] #4 В журнале видно, кто завершил сессию, и `logs --crashes` не считает её падением
- [ ] #5 Когда `stop` стоит в очереди, ответ говорит, чья команда занимает Maya (своя или другого клиента), и называет `--kill`
<!-- AC:END -->

---
id: TASK-16
title: Старые `launch-*.log` удаляются, как и журналы
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:12:01Z'
updated_date: '2026-12-22T01:22:37Z'
field_updated_at:
  status: '2026-12-22T01:22:37.948Z'
  assignee: '2026-12-22T00:50:36.613Z'
  content: '2026-12-22T01:22:37.948Z'
labels:
  - logs
dependencies: []
references:
  - src/bmaya_cli/launch.py
  - src/bmaya_cli/maya/python/bmaya_bridge/journal.py
priority: low
type: chore
ordinal: 16000
workflow_history:
  - at: '2026-12-22T00:12:02Z'
    status: To Do
  - at: '2026-12-22T00:50:36Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:22:37Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Журналов сессий хранится 30, а `launch-<время>.log` не чистятся: 245 файлов с 12 ноября. Места мало (4,6 МБ), но они мешают искать нужный журнал.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Хранится ограниченное число последних `launch-*.log`, лишние удаляются при запуске Maya
- [x] #2 Лог работающей Maya не удаляется
- [x] #3 Чужие файлы в папке `logs` не трогаются
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Чистить launch-*.log при запуске Maya, живые не трогать.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Хранятся 30 последних launch-*.log и логи живых Maya.
<!-- SECTION:FINAL_SUMMARY:END -->

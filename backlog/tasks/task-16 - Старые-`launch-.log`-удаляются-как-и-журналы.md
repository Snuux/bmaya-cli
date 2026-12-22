---
id: TASK-16
title: Старые `launch-*.log` удаляются, как и журналы
status: To Do
assignee: []
created_date: '2026-12-22T00:12:01Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Журналов сессий хранится 30, а `launch-<время>.log` не чистятся: 245 файлов с 12 ноября. Места мало (4,6 МБ), но они мешают искать нужный журнал.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Хранится ограниченное число последних `launch-*.log`, лишние удаляются при запуске Maya
- [ ] #2 Лог работающей Maya не удаляется
- [ ] #3 Чужие файлы в папке `logs` не трогаются
<!-- AC:END -->

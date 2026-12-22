---
id: TASK-8
title: Сообщение о потерянной Maya называет сцену и команду, которая её откроет
status: To Do
assignee: []
created_date: '2026-12-22T00:11:57Z'
labels:
  - sessions
dependencies: []
references:
  - src/bmaya_cli/sessions.py
priority: medium
type: enhancement
ordinal: 8000
workflow_history:
  - at: '2026-12-22T00:11:57Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Когда Maya упала, bmaya пишет, что несохранённая работа пропала, а следующая команда запускает новую пустую Maya. Какая сцена была открыта, не сказано, и раньше цепочки команд продолжали работать в пустой сцене (пункт J1). С 5 декабря агенты трижды получали это сообщение. Путь сцены известен из реестра сессий и журнала.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Если у потерянной сессии была сохранённая сцена, сообщение называет её путь и `bmaya file open ПУТЬ`
- [ ] #2 Для сцены без имени сообщение говорит, что она не сохранялась
- [ ] #3 Берётся последняя сцена сессии, а не та, с которой Maya запустилась
- [ ] #4 `bmaya guide sessions` советует сохраняться между этапами долгой сборки
<!-- AC:END -->

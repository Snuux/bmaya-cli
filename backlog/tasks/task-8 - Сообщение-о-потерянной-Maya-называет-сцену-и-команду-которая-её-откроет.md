---
id: TASK-8
title: Сообщение о потерянной Maya называет сцену и команду, которая её откроет
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:57Z'
updated_date: '2026-12-22T01:22:36Z'
field_updated_at:
  status: '2026-12-22T01:22:36.531Z'
  assignee: '2026-12-22T00:50:32.768Z'
  content: '2026-12-22T01:22:36.531Z'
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
  - at: '2026-12-22T00:50:32Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:22:36Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Когда Maya упала, bmaya пишет, что несохранённая работа пропала, а следующая команда запускает новую пустую Maya. Какая сцена была открыта, не сказано, и раньше цепочки команд продолжали работать в пустой сцене (пункт J1). С 5 декабря агенты трижды получали это сообщение. Путь сцены известен из реестра сессий и журнала.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Если у потерянной сессии была сохранённая сцена, сообщение называет её путь и `bmaya file open ПУТЬ`
- [x] #2 Для сцены без имени сообщение говорит, что она не сохранялась
- [x] #3 Берётся последняя сцена сессии, а не та, с которой Maya запустилась
- [x] #4 `bmaya guide sessions` советует сохраняться между этапами долгой сборки
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Последняя сцена из журнала или реестра.
2. Текст о потере называет путь и команду.
3. Строка в guide sessions.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Журнал пишет scene_new и scene_saved, сообщение о потере называет последнюю сцену и команду открытия.
<!-- SECTION:FINAL_SUMMARY:END -->

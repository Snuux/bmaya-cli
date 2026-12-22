---
id: TASK-2
title: Отказ `stop` и `file new|open` не ломает `undo`
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:16Z'
updated_date: '2026-12-22T01:19:33Z'
field_updated_at:
  status: '2026-12-22T01:19:33.387Z'
  assignee: '2026-12-22T00:50:44.693Z'
  content: '2026-12-22T01:19:33.387Z'
labels:
  - undo
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/scene.py
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/status.py
priority: high
type: bug
ordinal: 2000
workflow_history:
  - at: '2026-12-22T00:11:17Z'
    status: To Do
  - at: '2026-12-22T00:50:44Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:19:33Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
После отказа «unsaved changes» следующий `bmaya undo` отвечает «Nothing was undone: … made in the Maya UI», хотя правка своя. Отказ идёт через `refuse_unsaved` и `status.unchanged()`, и сравнение сцены оставляет в очереди отмены запись без имени; у самой `file status` этого нет, она обёрнута в `without_undo`. В журнале 2026-12-10 агент 10 раз подряд получил этот отказ, не смог убрать свои временные правки и поднял вторую Maya. Воспроизведено 2026-12-22 для `stop` и `file new`: куб, отказ, `undo`. Вдобавок в Maya без окна текст про «Maya UI» и совет спросить пользователя вводят в заблуждение.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Правка через `exec`, отказ `stop`, `file new` или `file open`, затем `undo` отменяет эту правку (`undone: 1`)
- [x] #2 Отказ не добавляет записей в очередь отмены
- [x] #3 В Maya без окна отказ `undo` не говорит про правку в окне Maya
- [x] #4 Случай покрыт проверкой в `tests/maya/check_handlers.py`
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Обернуть сравнение сцены при отказе в without_undo.
2. Текст undo для Maya без окна.
3. checks_state.py.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Сравнение сцены идёт без записи в очередь отмены (undo_off в _common.py). Без окна отказ undo говорит про callback или скрипт. Проверка: tests/maya/checks_state.py.
<!-- SECTION:FINAL_SUMMARY:END -->

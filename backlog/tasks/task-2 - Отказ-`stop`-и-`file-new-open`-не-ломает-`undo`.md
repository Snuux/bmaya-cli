---
id: TASK-2
title: Отказ `stop` и `file new|open` не ломает `undo`
status: To Do
assignee: []
created_date: '2026-12-22T00:11:16Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
После отказа «unsaved changes» следующий `bmaya undo` отвечает «Nothing was undone: … made in the Maya UI», хотя правка своя. Отказ идёт через `refuse_unsaved` и `status.unchanged()`, и сравнение сцены оставляет в очереди отмены запись без имени; у самой `file status` этого нет, она обёрнута в `without_undo`. В журнале 2026-12-10 агент 10 раз подряд получил этот отказ, не смог убрать свои временные правки и поднял вторую Maya. Воспроизведено 2026-12-22 для `stop` и `file new`: куб, отказ, `undo`. Вдобавок в Maya без окна текст про «Maya UI» и совет спросить пользователя вводят в заблуждение.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Правка через `exec`, отказ `stop`, `file new` или `file open`, затем `undo` отменяет эту правку (`undone: 1`)
- [ ] #2 Отказ не добавляет записей в очередь отмены
- [ ] #3 В Maya без окна отказ `undo` не говорит про правку в окне Maya
- [ ] #4 Случай покрыт проверкой в `tests/maya/check_handlers.py`
<!-- AC:END -->

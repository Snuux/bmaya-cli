---
id: TASK-39
title: Перенести обёртку из mwrap внутрь bmaya, без окна
status: To Do
assignee: []
created_date: '2026-12-24T19:05:39Z'
labels:
  - wrap
milestone: m-4
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/wrap.py
  - src/bmaya_cli/guide/wrap.md
  - https://github.com/Snuux/mwrap
decisions:
  - decision-2
priority: high
type: feature
ordinal: 37000
workflow_history:
  - at: '2026-12-24T19:05:39Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Команда `bmaya wrap` сегодня только вызывает отдельный модуль mwrap, без него она падает. Владелец хочет один инструмент и только для агентов: код решателя, точек и масок переезжает в мост bmaya, окно выбрасывается. Качество здесь не меняется, это переезд: после него тот же ввод даёт тот же результат.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 `bmaya wrap` и `bmaya wrap --points` работают в Maya, где mwrap не установлен
- [ ] #2 На одних и тех же мешах результат до и после переезда совпадает
- [ ] #3 Опорные точки, поставленные прежним mwrap и сохранённые в сцене, читаются
- [ ] #4 Кода окна в bmaya нет, ни справка, ни подсказки не отправляют ставить mwrap
- [ ] #5 Математика обёртки проверяется в pytest без Maya
- [ ] #6 Лицензия чужого кода поиска ближайшей точки (Chameleon Warp, MIT) едет вместе с ним
<!-- AC:END -->

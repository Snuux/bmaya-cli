---
id: TASK-39
title: Перенести обёртку из mwrap внутрь bmaya, без окна
status: Done
assignee:
  - '@claude'
created_date: '2026-12-24T19:05:39Z'
updated_date: '2026-12-24T20:10:17Z'
field_updated_at:
  status: '2026-12-24T20:10:17.293Z'
  assignee: '2026-12-24T19:33:46.684Z'
  content: '2026-12-24T20:10:17.293Z'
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
  - at: '2026-12-24T19:33:46Z'
    from: To Do
    status: In Progress
  - at: '2026-12-24T20:10:17Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4, 5, 6]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Команда `bmaya wrap` сегодня только вызывает отдельный модуль mwrap, без него она падает. Владелец хочет один инструмент и только для агентов: код решателя, точек и масок переезжает в мост bmaya, окно выбрасывается. Качество здесь не меняется, это переезд: после него тот же ввод даёт тот же результат.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 `bmaya wrap` и `bmaya wrap --points` работают в Maya, где mwrap не установлен
- [x] #2 На одних и тех же мешах результат до и после переезда совпадает
- [x] #3 Опорные точки, поставленные прежним mwrap и сохранённые в сцене, читаются
- [x] #4 Кода окна в bmaya нет, ни справка, ни подсказки не отправляют ставить mwrap
- [x] #5 Математика обёртки проверяется в pytest без Maya
- [x] #6 Лицензия чужого кода поиска ближайшей точки (Chameleon Warp, MIT) едет вместе с ним
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Математика mwrap (меш, поверхность, посадка, точки, решатель, оценка) ложится в bmaya_bridge/wrapping без изменений, с её тестами и лицензией Chameleon Warp.
2. Чтение и запись сцены, хранение точек и сама команда переезжают в handlers: wrap.py, _wrapscene.py, _wrappoints.py, _wrapsheet.py. Окно не переносится.
3. Атрибут сцены mwrapPoints сохраняет имя, поэтому старые точки читаются.
4. Ошибки сразу несут подсказку, таблица подсказок по кускам текста уходит.
5. Проверка: одинаковые меши через старый mwrap и новый код дают те же точки; Maya с заблокированным mwrap.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Математика, чтение сцены, точки, листы и команда обёртки живут в bmaya, окна нет. Код лежит в bmaya_bridge/wrapping (расчёт, без Maya) и в handlers: wrap.py, _wrapscene.py, _wrappoints.py, _wrapsheet.py. Прежние точки читаются: атрибут mwrapPoints сохранил имя. NOTICE с лицензией Chameleon Warp лежит рядом с кодом.

Проверка: 11 случаев старым mwrap и новым кодом дали одинаковые точки, листы и записи; 19 из 19 проверок обёртки прошли в Maya 2027, одна из них с запретом импорта mwrap; pytest 866 и 40 проверок расчёта. Попутно: неизвестное имя точки в --only теперь отказ с подсказкой, а не пустой лист.

Осталось: удалить отдельный mwrap - это TASK-41.
<!-- SECTION:FINAL_SUMMARY:END -->

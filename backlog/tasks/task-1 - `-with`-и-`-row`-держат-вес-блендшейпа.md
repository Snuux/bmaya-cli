---
id: TASK-1
title: '`--with` и `--row` держат вес блендшейпа'
status: To Do
assignee: []
created_date: '2026-12-22T00:11:15Z'
labels:
  - state
  - views
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/_state.py
priority: high
type: bug
ordinal: 1000
workflow_history:
  - at: '2026-12-22T00:11:15Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Команды с `--row "bs.target=1"` или `--with bs.target=1` падают с `TypeError: Object bs..weight is invalid`. Причина: `cmds.listAttr(node, settable=True, scalar=True)` отдаёт для blendShape имя `.weight`, а `settable_values` в `_state.py` пропускает только RuntimeError и ValueError. Ломается весь показ мимики по строкам; тот же сбой был у `wrap -o`. Индекс `bs.w[0]=1` тоже отвергается, а подсказка не называет подходящего имени. Журналы 2026-12-09 и 2026-12-10, воспроизведено 2026-12-22 на сфере с двумя целями.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 `bmaya views МЕШ --row "" --row "bs.цель=1"` рисует две разные строки
- [ ] #2 `shot --with bs.цель=1` держит вес на снимке и возвращает прежнее значение
- [ ] #3 `bs.w[0]=1` работает так же, как имя цели, или подсказка называет имя цели
- [ ] #4 Проверка в `tests/maya/check_handlers.py` берёт blendShape с двумя и более целями
<!-- AC:END -->

---
id: TASK-1
title: '`--with` и `--row` держат вес блендшейпа'
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:15Z'
updated_date: '2026-12-22T01:19:32Z'
field_updated_at:
  status: '2026-12-22T01:19:32.612Z'
  assignee: '2026-12-22T00:50:40.814Z'
  content: '2026-12-22T01:19:32.612Z'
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
  - at: '2026-12-22T00:50:40Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:19:32Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Команды с `--row "bs.target=1"` или `--with bs.target=1` падают с `TypeError: Object bs..weight is invalid`. Причина: `cmds.listAttr(node, settable=True, scalar=True)` отдаёт для blendShape имя `.weight`, а `settable_values` в `_state.py` пропускает только RuntimeError и ValueError. Ломается весь показ мимики по строкам; тот же сбой был у `wrap -o`. Индекс `bs.w[0]=1` тоже отвергается, а подсказка не называет подходящего имени. Журналы 2026-12-09 и 2026-12-10, воспроизведено 2026-12-22 на сфере с двумя целями.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 `bmaya views МЕШ --row "" --row "bs.цель=1"` рисует две разные строки
- [x] #2 `shot --with bs.цель=1` держит вес на снимке и возвращает прежнее значение
- [x] #3 `bs.w[0]=1` работает так же, как имя цели, или подсказка называет имя цели
- [x] #4 Проверка в `tests/maya/check_handlers.py` берёт blendShape с двумя и более целями
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Читать веса blendShape поэлементно в settable_values.
2. Имя цели и w[N].
3. checks_state.py.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Веса blendShape читаются поэлементно, w[N] и weight[N] работают как имя цели, несуществующий элемент отклоняется с именами. Проверка: tests/maya/checks_state.py.
<!-- SECTION:FINAL_SUMMARY:END -->

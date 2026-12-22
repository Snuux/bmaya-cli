---
id: TASK-5
title: Закончить и закоммитить `bmaya wrap`
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:19Z'
updated_date: '2026-12-22T01:32:13Z'
field_updated_at:
  status: '2026-12-22T01:32:13.533Z'
  assignee: '2026-12-22T00:50:24.820Z'
  content: '2026-12-22T01:32:13.533Z'
labels:
  - wrap
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/wrap.py
  - src/bmaya_cli/guide/wrap.md
priority: medium
type: feature
ordinal: 5000
workflow_history:
  - at: '2026-12-22T00:11:20Z'
    status: To Do
  - at: '2026-12-22T00:50:24Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:32:13Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4, 5]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Команда `wrap` лежит незакоммиченной с 2026-12-09, хотя ею уже пользуются: 92 запуска в журналах, 30 с ошибкой. Часть ошибок намеренные проверки, но видны две слабости. `--free "M.f[1:5],M.f[8:9]"` падает с `RuntimeError: Syntax error: unexpected end ,`: список через запятую не разбирается (два раза в рабочей сессии). И почти любая ошибка mwrap получает подсказку «`bmaya scene --type mesh` lists the meshes», даже когда дело в симметрии, имени цели или сохранённых точках. Команды нет в `AGENTS.md` и в проверках для Maya.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 `--free`, `--hold` и `--region` принимают диапазоны компонентов через запятую и повтор ключа
- [x] #2 Подсказка подходит к ошибке: симметрия, занятое имя цели, повреждённые точки, один и тот же меш
- [x] #3 Проверка в Maya покрывает обёртку, `--points` и отказ, когда mwrap не установлен
- [x] #4 Справка, guide, `docs/commands.md`, README и `AGENTS.md` описывают команду, pytest и ruff проходят
- [x] #5 Изменения закоммичены
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Разобрать --free/--hold/--region через запятую и повтором.
2. Подсказка по виду ошибки mwrap.
3. Проверки в Maya: checks_wrap.py (обёртка, точки, отказ без mwrap).
4. Документы и лимит core.md вернуть к 7000 знаков.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
bmaya wrap: списки через запятую для --region, --hold, --free; индекс вне меша отклоняется; подсказка по причине ошибки mwrap; листы верны в сценах не в сантиметрах; 7 проверок в Maya. mwrap не опубликован, в текстах так и сказано.
<!-- SECTION:FINAL_SUMMARY:END -->

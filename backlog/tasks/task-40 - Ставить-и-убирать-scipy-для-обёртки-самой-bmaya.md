---
id: TASK-40
title: Ставить и убирать scipy для обёртки самой bmaya
status: Done
assignee:
  - '@claude'
created_date: '2026-12-24T19:05:40Z'
updated_date: '2026-12-24T20:12:00Z'
field_updated_at:
  status: '2026-12-24T20:12:00.282Z'
  assignee: '2026-12-24T19:33:49.127Z'
  content: '2026-12-24T20:12:00.282Z'
labels:
  - wrap
milestone: m-4
dependencies:
  - TASK-39
decisions:
  - decision-2
priority: high
type: feature
ordinal: 38000
workflow_history:
  - at: '2026-12-24T19:05:41Z'
    status: To Do
  - at: '2026-12-24T19:33:49Z'
    from: To Do
    status: In Progress
  - at: '2026-12-24T20:12:00Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4, 5]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Обёртке нужен scipy, а в Maya его нет. Сейчас его ставят руками длинной командой pip, и ошибка в ней может подменить numpy самой Maya. Установка должна идти через bmaya, как уже сделано для glTF.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Одна команда bmaya ставит закреплённую версию scipy для Python этой Maya, файл сверяется по контрольной сумме
- [x] #2 numpy, который идёт с Maya, остаётся на месте и не подменяется
- [x] #3 `bmaya doctor` показывает, готова ли обёртка, а `bmaya uninstall` убирает за собой scipy
- [x] #4 Без scipy `bmaya wrap` отвечает одной понятной командой установки, все остальные команды работают
- [x] #5 Без сети установка bmaya не ломается и говорит, что осталось поставить
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. bmaya install вместе с модулем ставит закреплённый scipy: колесо с PyPI по адресу и SHA-256, без pip, в свою папку modules/bmaya_scipy/py313.
2. Папку подключает только wrap, остальная Maya её не видит; numpy Maya не трогается.
3. Нет сети или неподходящая Maya: модуль bmaya ставится, в конце строка о том, что осталось.
4. doctor показывает готовность обёртки, uninstall убирает папку.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
bmaya install вместе с модулем ставит закреплённый scipy 1.18.1 (колесо с PyPI, сверка SHA-256, без pip) в modules/bmaya_scipy/py313. Папку подключает только wrap, numpy Maya не трогается. doctor показывает готовность, uninstall убирает папку.

Проверка: настоящая установка в пустую папку Maya 34 с, повторная 1,2 с, удаление и отказ при занятой библиотеке; с закрытым выходом в сеть модуль ставится, причина и что делать дальше напечатаны; wrap без scipy отвечает командой bmaya install, остальные команды работают; pytest 885. Неверная контрольная сумма проверена только в pytest.

Ограничение: закреплена версия только для Maya 2027 на Windows, для другой Maya установка так и говорит.
<!-- SECTION:FINAL_SUMMARY:END -->

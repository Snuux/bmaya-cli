---
id: TASK-40
title: Ставить и убирать scipy для обёртки самой bmaya
status: To Do
assignee: []
created_date: '2026-12-24T19:05:40Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Обёртке нужен scipy, а в Maya его нет. Сейчас его ставят руками длинной командой pip, и ошибка в ней может подменить numpy самой Maya. Установка должна идти через bmaya, как уже сделано для glTF.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Одна команда bmaya ставит закреплённую версию scipy для Python этой Maya, файл сверяется по контрольной сумме
- [ ] #2 numpy, который идёт с Maya, остаётся на месте и не подменяется
- [ ] #3 `bmaya doctor` показывает, готова ли обёртка, а `bmaya uninstall` убирает за собой scipy
- [ ] #4 Без scipy `bmaya wrap` отвечает одной понятной командой установки, все остальные команды работают
- [ ] #5 Без сети установка bmaya не ломается и говорит, что осталось поставить
<!-- AC:END -->

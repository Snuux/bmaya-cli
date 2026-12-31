---
id: TASK-85
title: Отказы называют запись, которая сработает
status: In Progress
assignee:
  - '@claude'
created_date: '2026-12-31T10:23:40Z'
updated_date: '2026-12-31T11:48:20Z'
field_updated_at:
  status: '2026-12-31T11:48:20.453Z'
  assignee: '2026-12-31T11:48:20.453Z'
labels:
  - cli
milestone: m-8
dependencies: []
priority: medium
type: enhancement
ordinal: 82000
workflow_history:
  - at: '2026-12-31T10:23:41Z'
    status: To Do
  - at: '2026-12-31T11:48:20Z'
    from: To Do
    status: In Progress
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Пять подсказок за 20–31 декабря вели не туда или никуда. `--frames -10:5` отвергали около 13 раз в 5 сессиях с советом «посмотри --help», хотя нужна запись `--frames=-10:5`. После отказа `skin --fix` на месте с пустой стороной агент бросил команду, и колено осталось плохим. `bmaya look` три раза приняли за команду. `shot --style` просили 13 раз. Скрипты агентов падали на `sessions`, потому что поле `headless` есть не всегда.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 `--frames -10:5` принят, либо отказ называет запись `--frames=-10:5`
- [ ] #2 `skin --fix` на месте, где у стороны нет вершин, называет стороны, где они есть
- [ ] #3 Отказ «holds 2 meshes» даёт полное имя, которое сработает
- [ ] #4 `views --compare` не советует меньше видов, когда вид один
- [ ] #5 `bmaya look` отвечает, что это страница `guide look`, и называет `shot` и `views`
- [ ] #6 `shot --style` отвечает, что стили рисует `views --style`
- [ ] #7 `sessions` пишет `headless` у каждой сессии, и для Maya с окном тоже
<!-- AC:END -->

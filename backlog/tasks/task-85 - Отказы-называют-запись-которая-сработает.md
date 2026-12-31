---
id: TASK-85
title: Отказы называют запись, которая сработает
status: Done
assignee:
  - '@claude'
created_date: '2026-12-31T10:23:40Z'
updated_date: '2026-12-31T12:10:51Z'
field_updated_at:
  status: '2026-12-31T12:10:51.587Z'
  assignee: '2026-12-31T11:48:20.453Z'
  content: '2026-12-31T12:10:51.587Z'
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
  - at: '2026-12-31T12:10:51Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4, 5, 6, 7]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Пять подсказок за 20–31 декабря вели не туда или никуда. `--frames -10:5` отвергали около 13 раз в 5 сессиях с советом «посмотри --help», хотя нужна запись `--frames=-10:5`. После отказа `skin --fix` на месте с пустой стороной агент бросил команду, и колено осталось плохим. `bmaya look` три раза приняли за команду. `shot --style` просили 13 раз. Скрипты агентов падали на `sessions`, потому что поле `headless` есть не всегда.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 `--frames -10:5` принят, либо отказ называет запись `--frames=-10:5`
- [x] #2 `skin --fix` на месте, где у стороны нет вершин, называет стороны, где они есть
- [x] #3 Отказ «holds 2 meshes» даёт полное имя, которое сработает
- [x] #4 `views --compare` не советует меньше видов, когда вид один
- [x] #5 `bmaya look` отвечает, что это страница `guide look`, и называет `shot` и `views`
- [x] #6 `shot --style` отвечает, что стили рисует `views --style`
- [x] #7 `sessions` пишет `headless` у каждой сессии, и для Maya с окном тоже
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Разбор строки: -10:5 принимается как значение; отказы на look и shot --style.
2. skin --fix: пустая сторона называет стороны с вершинами и их число.
3. «holds N meshes»: имя, которое точно держит один меш.
4. views --compare: сколько видов потянет, а при одном виде другой путь.
5. sessions всегда пишет headless.
6. Тесты pytest и проверки mayapy, живая проверка.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Отказы теперь называют вызов, который пройдёт: «look» ведёт на страницу guide look, shot --style на views, отрицательные кадры (-10:5) принимаются без знака «=», skin --fix говорит, на какой стороне нет вершин, views --compare на слишком плотных мешах не советует «меньше видов», когда и один вид не пройдёт, имя группы называет меши внутри. В sessions поле headless есть у каждой Maya.

Проверено: проверки обработчиков в mayapy 217 из 217 (одна старая ждала прежний неверный совет про число видов, поправлена и прогнана заново), pytest 1314 + 180, два сквозных теста перезапущены отдельно: один ждал список sessions без headless и поправлен, второй упал только под нагрузкой пяти Maya. Живой CLI с Maya без окна: кадры -10:5 в shot и motion, подсказки look и shot --style, sessions.

Не проверено: Maya с окном.
<!-- SECTION:FINAL_SUMMARY:END -->

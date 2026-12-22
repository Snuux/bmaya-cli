---
id: TASK-6
title: '`views` сам переходит на `shaded` для плотных мешей'
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:56Z'
updated_date: '2026-12-22T01:37:27Z'
field_updated_at:
  status: '2026-12-22T01:37:27.260Z'
  assignee: '2026-12-22T00:53:50.061Z'
  content: '2026-12-22T01:37:27.260Z'
labels:
  - views
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/views.py
priority: medium
type: enhancement
ordinal: 6000
workflow_history:
  - at: '2026-12-22T00:11:57Z'
    status: To Do
  - at: '2026-12-22T00:53:50Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:37:27Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Без `--style` команда `views` отказывает мешам примерно от 750 тысяч треугольников на четырёх видах («too many to draw in time») и советует `--style shaded`. С 2026-12-09 на это попали три разных агента: 826 тысяч, 964 тысячи и 5 миллионов треугольников, обычные размеры для сканов и сгенерированных моделей. Стиль `shaded` рисует плоскость в 980 тысяч треугольников меньше чем за 3 секунды (2026-12-22), так что отказ стоит лишнего вызова. Раньше (K2) поведение сочли задуманным, но случаи повторяются.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 `bmaya views МЕШ` без `--style` на меше в 1 млн треугольников возвращает картинку в стиле `shaded` и `note` с причиной
- [x] #2 Явно заданный стиль не подменяется: остаётся отказ с подсказкой
- [x] #3 Опции, которых нет у `shaded`, не теряются молча: про них сказано в `note` или остаётся отказ
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Без --style плотный меш рисуется стилем shaded, note говорит почему.
2. Явный стиль и опции, которых у shaded нет, остаются отказом.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Без --style плотный меш рисуется стилем shaded, note называет причину и чего нет на картинке; названный стиль отклоняется. Миллион треугольников в четырёх видах: около 10 с первый раз, 3 с дальше.
<!-- SECTION:FINAL_SUMMARY:END -->

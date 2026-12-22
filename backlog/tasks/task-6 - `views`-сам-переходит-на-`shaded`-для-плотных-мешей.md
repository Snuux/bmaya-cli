---
id: TASK-6
title: '`views` сам переходит на `shaded` для плотных мешей'
status: To Do
assignee: []
created_date: '2026-12-22T00:11:56Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Без `--style` команда `views` отказывает мешам примерно от 750 тысяч треугольников на четырёх видах («too many to draw in time») и советует `--style shaded`. С 2026-12-09 на это попали три разных агента: 826 тысяч, 964 тысячи и 5 миллионов треугольников, обычные размеры для сканов и сгенерированных моделей. Стиль `shaded` рисует плоскость в 980 тысяч треугольников меньше чем за 3 секунды (2026-12-22), так что отказ стоит лишнего вызова. Раньше (K2) поведение сочли задуманным, но случаи повторяются.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 `bmaya views МЕШ` без `--style` на меше в 1 млн треугольников возвращает картинку в стиле `shaded` и `note` с причиной
- [ ] #2 Явно заданный стиль не подменяется: остаётся отказ с подсказкой
- [ ] #3 Опции, которых нет у `shaded`, не теряются молча: про них сказано в `note` или остаётся отказ
<!-- AC:END -->

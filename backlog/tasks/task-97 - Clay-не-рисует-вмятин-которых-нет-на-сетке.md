---
id: TASK-97
title: Clay не рисует вмятин, которых нет на сетке
status: Done
assignee:
  - '@claude'
created_date: '2026-12-31T20:56:10Z'
updated_date: '2026-12-31T21:49:11Z'
field_updated_at:
  status: '2026-12-31T21:49:11.456Z'
  content: '2026-12-31T21:49:11.456Z'
labels:
  - views
dependencies: []
ordinal: 93000
workflow_history:
  - at: '2026-12-31T20:56:15Z'
    status: In Progress
  - at: '2026-12-31T21:49:11Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Стиль clay темнит углубления относительно глубины, видимой в плитке. Когда дальняя часть модели скрыта, тёмными становятся мелкие грани гладкой кожи, и по картинке чинят то, что не сломано: проверка точек и нормалей вмятин не нашла, zebra гладкая.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Гладкая нога крупным планом выглядит одинаково гладкой с дальней ногой в кадре и без неё
- [x] #2 Настоящие впадины и щели по-прежнему темнее
- [x] #3 Обычный лист целой модели, вид которого принят, на глаз не меняется
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Масштаб впадин брать не из глубины плитки, а из размера показанного на ней участка модели. Сравнить листы до и после.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Глубина впадин в стиле clay считается от ширины участка на плитке, поэтому гладкое тело не покрывается ложными вмятинами. Проверено: листы до и после (notes/all-2026-12-31/clay), 270 из 271 проверок Maya, последняя прошла отдельно без нагрузки. PR 78.
<!-- SECTION:FINAL_SUMMARY:END -->

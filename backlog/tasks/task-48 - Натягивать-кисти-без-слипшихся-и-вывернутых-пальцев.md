---
id: TASK-48
title: Натягивать кисти без слипшихся и вывернутых пальцев
status: To Do
assignee: []
created_date: '2026-12-24T19:06:22Z'
updated_date: '2026-12-25T10:52:50Z'
field_updated_at:
  content: '2026-12-25T10:52:50.551Z'
labels:
  - wrap
milestone: m-5
dependencies:
  - TASK-46
  - TASK-58
decisions:
  - decision-2
priority: medium
type: feature
ordinal: 46000
workflow_history:
  - at: '2026-12-24T19:06:23Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Пальцы близко друг к другу и часто согнуты иначе, поэтому сетка одного пальца прилипает к соседнему. Сейчас кисти после обёртки берут целиком от старой сетки.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Кисти стенда проходят пороги, в том числе с другим сгибом пальцев
- [ ] #2 Каждый палец базы лежит на своём пальце цели, соседние не слипаются
- [ ] #3 Если пальцы на цели слиты, ответ говорит об этом, а кисть сохраняет форму базы
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Делать вместе с TASK-46: пары кончиков пальцев ведут грубые шаги.
1. Случаи стенда труднее прежних: кулак, пальцы вплотную, слитые пальцы.
2. Слитые пальцы: ответ говорит об этом, кисть держит форму базы.
<!-- SECTION:PLAN:END -->

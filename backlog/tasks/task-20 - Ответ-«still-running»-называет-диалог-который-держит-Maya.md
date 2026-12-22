---
id: TASK-20
title: Ответ «still running» называет диалог, который держит Maya
status: Done
assignee: []
created_date: '2026-12-22T01:53:54Z'
updated_date: '2026-12-22T02:10:29Z'
field_updated_at:
  status: '2026-12-22T02:10:29.153Z'
  content: '2026-12-22T02:10:29.153Z'
labels: []
dependencies: []
priority: high
type: bug
ordinal: 19000
workflow_history:
  - at: '2026-12-22T01:53:56Z'
    status: To Do
  - at: '2026-12-22T02:10:29Z'
    from: To Do
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
В Maya с окном команда может открыть модальный диалог (например, «Poly Primitive parameter check» у большого polyPlane). Главный поток ждёт человека, а bmaya пишет только still running, и причину не видно.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Команда, остановленная диалогом, в ответе после --wait называет заголовок диалога и просит закрыть его
- [x] #2 bmaya status показывает диалог у такой Maya
- [x] #3 Занятая расчётом Maya про диалог не говорит
- [x] #4 Без окна и не на Windows поведение прежнее
<!-- AC:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Ответ с кодом 3, bmaya status и bmaya sessions называют модальный диалог, который держит Maya с окном (только Windows). Проверено вживую на диалоге polyPlane.
<!-- SECTION:FINAL_SUMMARY:END -->

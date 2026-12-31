---
id: TASK-95
title: '`diff --against` называет худшее место у мешей с разной сеткой'
status: In Progress
assignee:
  - '@claude'
created_date: '2026-12-31T10:25:41Z'
updated_date: '2026-12-31T16:23:41Z'
field_updated_at:
  status: '2026-12-31T16:23:41.660Z'
  assignee: '2026-12-31T16:23:41.660Z'
  content: '2026-12-31T16:23:41.661Z'
labels:
  - mesh
milestone: m-8
dependencies: []
priority: medium
type: enhancement
ordinal: 92000
workflow_history:
  - at: '2026-12-31T10:25:44Z'
    status: To Do
  - at: '2026-12-31T16:23:41Z'
    from: To Do
    status: In Progress
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Для мешей с разной сеткой `diff --against` даёт только счётчики, площадь и объём. Расстояние между поверхностями есть лишь в `lod` и в отчёте `wrap`. Агенты написали около 20 своих сравнений с исходником и смотрели среднее отклонение: оно скрыло запястье, севшее на 3 мм глубже, и наколенник, сдвинутый на 8 мм.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Для мешей с разной сеткой ответ даёт расстояние между поверхностями, обычное и наибольшее, и место наибольшего
- [ ] #2 Малое место с большим отходом названо, даже когда среднее по мешу близко к нулю
- [ ] #3 `-o` красит поверхность по расстоянию и даёт крупный план худшего места
- [ ] #4 `guide model` и `--help` говорят, чем сравнивать ретопологию с исходником
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
diff --against для разной сетки: расстояние поверхностей в обе стороны, худшие места отдельно, лист с раскраской и крупным планом.
<!-- SECTION:PLAN:END -->

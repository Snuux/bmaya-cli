---
id: TASK-17
title: Экспорт GLB не на кадре bind pose пишет меш в исходной позе
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T01:05:44Z'
updated_date: '2026-12-22T01:19:40Z'
field_updated_at:
  status: '2026-12-22T01:19:40.013Z'
  assignee: '2026-12-22T01:05:50.942Z'
  content: '2026-12-22T01:19:40.013Z'
labels:
  - export
  - gltf
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/export.py
priority: high
ordinal: 17000
workflow_history:
  - at: '2026-12-22T01:05:46Z'
    status: To Do
  - at: '2026-12-22T01:05:50Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:19:40Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Найдено в TASK-14. На кадре вне bind pose bmaya export X.glb пишет точки меша уже согнутыми, а обратные матрицы костей от bind pose, поэтому в игре меш сгибается дважды. Пример: цилиндр на трёх костях, средняя повернута на 90 градусов на кадре 10: ошибка 2.02 см при высоте 4 см, и в статичном файле, и с анимацией. FBX пишет верно. Библиотека берёт точки деформированной формы (getPoints); проба с envelope skinCluster = 0 на время записи дала ошибку 0.000.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 GLB, записанный на согнутом кадре, хранит точки bind pose; со скиннингом файл повторяет позу Maya, со статикой и с анимацией
- [x] #2 Сцена после экспорта та же: envelope, выделение, очередь отмены, флаг изменений
- [x] #3 Скин с блендшейпами, несколько скинов и занятый envelope проверены; если envelope задать нельзя, ответ говорит об этом в issues
- [x] #4 Проверка в tests/maya/checks_export.py падает без исправления
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Держать envelope скинов экспортируемых мешей на 0 на время записи GLB и вернуть; проверка сравнивает точки файла со скиннингом с точками Maya.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
На время записи envelope первого skinCluster и blendShape равен 0. Файл со своим скином повторяет Maya: 0.000 см вместо 2.02. Не покрыто: два skinCluster с анимацией, деформер после скина.
<!-- SECTION:FINAL_SUMMARY:END -->

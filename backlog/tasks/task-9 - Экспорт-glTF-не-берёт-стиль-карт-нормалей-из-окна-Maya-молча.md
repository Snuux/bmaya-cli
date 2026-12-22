---
id: TASK-9
title: Экспорт glTF не берёт стиль карт нормалей из окна Maya молча
status: To Do
assignee: []
created_date: '2026-12-22T00:11:58Z'
labels:
  - export
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/_gltf.py
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/export.py
priority: medium
type: bug
ordinal: 9000
workflow_history:
  - at: '2026-12-22T00:11:58Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
maya-glb-io дополняет параметры экспорта сохранёнными настройками своего окна опций. bmaya не передаёт `normalMapStyle`: если в окне выбран DirectX, `bmaya export X.glb` перевернёт зелёный канал карт нормалей, а ответ этого не покажет. Пункт X2 из старого списка: 2026-12-22 подтверждено, что bmaya параметр не передаёт, сам экспорт с такой настройкой не запускали.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Результат `bmaya export X.glb` не зависит от настроек, сохранённых в окне опций библиотеки
- [ ] #2 `options` в ответе показывает стиль карт нормалей
- [ ] #3 Проверено экспортом при сохранённой настройке DirectX
<!-- AC:END -->

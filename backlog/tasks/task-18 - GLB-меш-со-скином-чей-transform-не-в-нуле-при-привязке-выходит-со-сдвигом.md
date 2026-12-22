---
id: TASK-18
title: 'GLB: меш со скином, чей transform не в нуле при привязке, выходит со сдвигом'
status: To Do
assignee: []
created_date: '2026-12-22T01:19:34Z'
labels:
  - export
  - gltf
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/export.py
priority: high
ordinal: 18000
workflow_history:
  - at: '2026-12-22T01:19:35Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Найдено в TASK-17. Если при bind transform меша стоял не в начале координат (например x=3), меш в GLB сдвинут на 2-3 см, и на кадре bind pose тоже. maya-glb-io не учитывает geomMatrix skinCluster. Правильное исправление в форке maya-glb-io (умножить geomMatrix на обратные матрицы bind), это выпуск новой версии форка и решение владельца. До этого bmaya предупреждает в issues.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 issues экспорта GLB называет такой меш и что сделать
- [ ] #2 Меш, у которого сдвига не будет, предупреждения не получает
- [ ] #3 GLB с таким мешем совпадает с позой Maya
<!-- AC:END -->

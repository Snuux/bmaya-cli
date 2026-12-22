---
id: TASK-18
title: 'GLB: меш со скином, чей transform не в нуле при привязке, выходит со сдвигом'
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T01:19:34Z'
updated_date: '2026-12-22T09:59:28Z'
field_updated_at:
  status: '2026-12-22T09:59:28.545Z'
  assignee: '2026-12-22T01:23:22.493Z'
  content: '2026-12-22T09:59:28.546Z'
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
  - at: '2026-12-22T01:23:22Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:40:11Z'
    checked: {ac: [1, 2]}
  - at: '2026-12-22T09:59:28Z'
    from: In Progress
    status: Done
    checked: {ac: [3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Найдено в TASK-17. Если при bind transform меша стоял не в начале координат (например x=3), меш в GLB сдвинут на 2-3 см, и на кадре bind pose тоже. maya-glb-io не учитывает geomMatrix skinCluster. Правильное исправление в форке maya-glb-io (умножить geomMatrix на обратные матрицы bind), это выпуск новой версии форка и решение владельца. До этого bmaya предупреждает в issues.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 issues экспорта GLB называет такой меш и что сделать
- [x] #2 Меш, у которого сдвига не будет, предупреждения не получает
- [x] #3 GLB с таким мешем совпадает с позой Maya
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Предупреждение в issues; исправление в форке ждёт решения владельца.
<!-- SECTION:PLAN:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
Предупреждение с рабочими командами исправления готово (проверка gltf offset skin). Полное исправление в форке maya-glb-io: _extract_skin_weights отдаёт geomMatrix, _add_shape берёт его как world_mat для меша со скином, сдвиги морфов умножаются на его поворот и масштаб; на пробной копии 0.5-3 см стали 0.000. После новой версии форка сузить предупреждение до случая «сдвинут после привязки». Ждёт ответа владельца, вопрос 1 в doc-1.
<!-- SECTION:NOTES:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Форк maya-glb-io 1.3.1 выпущен: матрица привязки скина пишется в точки, нормали и морфы, импорт берёт позу привязки из файла. bmaya закрепляет 1.3.1 и предупреждает только о меше, который сдвинули после привязки.
<!-- SECTION:FINAL_SUMMARY:END -->

---
id: TASK-25
title: Показать на листе `views`, как поверхность ловит блик
status: Done
assignee:
  - '@claude'
created_date: '2026-12-23T23:37:57Z'
updated_date: '2026-12-24T00:20:33Z'
field_updated_at:
  status: '2026-12-24T00:20:33.695Z'
  assignee: '2026-12-23T23:46:37.554Z'
  content: '2026-12-24T00:20:33.696Z'
labels:
  - views
milestone: m-0
dependencies: []
modified_files:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/_zebra.py
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/_paint.py
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/views.py
  - src/bmaya_cli/cli.py
  - tests/maya/checks_zebra.py
priority: high
type: feature
ordinal: 23000
workflow_history:
  - at: '2026-12-23T23:37:57Z'
    status: To Do
  - at: '2026-12-23T23:46:37Z'
    from: To Do
    status: In Progress
  - at: '2026-12-24T00:20:33Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4, 5]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Владелец дважды за вечер сам нашёл плохой шейдинг: неравномерный блик на носу и подбородке, потом ещё раз на блендшейпах. Агент проверял это вручную, меняя материал и вращая камеру. Обычный серый вид таких мест не показывает, полосы отражений показывают.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 На одном листе с нескольких сторон видны полосы отражений: на гладкой поверхности они ровные, на вмятине или изломе заметно ломаются
- [x] #2 Учитываются нормали меша: жёсткие рёбра и заблокированные нормали видны так же, как в игре
- [x] #3 Работает на позах и значениях блендшейпов через --row и --with, сцена после вызова не изменена
- [x] #4 Нового имени в списке команд верхнего уровня нет
- [x] #5 Справка объясняет, как читать картинку, guide называет случай, когда её делать
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Новый стиль `views --style zebra`: полосы отражений поверх нормалей меша, свой растеризатор находит треугольник пикселя, numpy считает нормаль и полосу.
2. Нормали берутся по углам граней, поэтому жёсткие рёбра и заблокированные нормали видны как в игре. Рёбра сетки не рисуются.
3. Работает с --row, --with, --frames, --fit; --section и --compare отказывают с подсказкой.
4. Проверки в tests/maya/checks_zebra.py: гладкая сфера, вмятина, жёсткое ребро, заблокированная нормаль, ряды, сцена не изменена.
5. Справка views, guide model и core, docs, SKILL.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
`bmaya views NAME --style zebra`: 12 горизонтальных полос отражений по нормалям углов граней. Жёсткие рёбра и заблокированные нормали видны, рёбра сетки не рисуются, задние грани тёмные. Работает с --row, --with, --at, --frames, --clip, --fit; --section, --compare и --light отказывают с подсказкой.
Проверено: 6 проверок в tests/maya/checks_zebra.py (вмятина на сфере, жёсткое ребро, заблокированная нормаль, неровный масштаб, ряд с блендшейпом, перспектива), каждая хотя бы раз сломана нарочно; остальные проверки views, skin, topo, lod, uv и весь pytest зелёные; картинки сферы и головы просмотрены.
Красящий код views вынесен в _paint.py. Не проверено: Maya с окном (стиль рисует сам, окно не использует).
<!-- SECTION:FINAL_SUMMARY:END -->

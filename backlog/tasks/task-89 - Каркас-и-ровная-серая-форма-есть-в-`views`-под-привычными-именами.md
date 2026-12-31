---
id: TASK-89
title: Каркас и ровная серая форма есть в `views` под привычными именами
status: Done
assignee:
  - '@claude'
created_date: '2026-12-31T10:24:19Z'
updated_date: '2026-12-31T13:56:22Z'
field_updated_at:
  status: '2026-12-31T13:56:22.334Z'
  assignee: '2026-12-31T12:26:15.459Z'
  content: '2026-12-31T13:56:22.334Z'
labels:
  - views
milestone: m-8
dependencies: []
priority: medium
type: enhancement
ordinal: 86000
workflow_history:
  - at: '2026-12-31T10:24:21Z'
    status: To Do
  - at: '2026-12-31T12:26:15Z'
    from: To Do
    status: In Progress
  - at: '2026-12-31T12:33:54Z'
    from: In Progress
    status: Waiting
    checked: {ac: [1, 2, 4]}
  - at: '2026-12-31T13:56:22Z'
    from: Waiting
    status: Done
    checked: {ac: [3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Агенты в 5–6 сессиях набирали `--style wire`, `wireframe`, `clay` и `plain` и получали отказ: таких стилей нет. Один цвет на меш с рёбрами (`parts`) и рентген (`xray`) они заменой не сочли и рисовали картинки сами.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Каркас без заливки и ровная серая форма со светом рисуются в `views` стилями с именами, которые агенты набирали
- [x] #2 Отказ на незнакомый стиль называет ближайший существующий
- [x] #3 Владелец посмотрел листы обоих стилей и принял вид
- [x] #4 `guide model`, `docs/commands.md` и `--help` называют новые стили
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. wire: только рёбра без заливки, рёбра за поверхностью скрыты (все рёбра насквозь уже рисует xray); слишком плотная сетка и --no-wire получают отказ с советом. Рисует softrender.
2. clay: ровный серый под одним мягким светом слева сверху, по нормалям меша, без рёбер. Модуль _clay.py на том же пиксельном слое, что zebra.
3. wireframe и plain принимаются как wire и clay. Отказ на незнакомый стиль называет ближайший, в том числе по смыслу (matcap -> clay).
4. Проверки в mayapy и pytest, один раз сломать. guide model, docs, --help.
5. Листы на голове и собаке в notes/styles-2026-12-31, вопрос владельцу о виде.
<!-- SECTION:PLAN:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
Сделано: стили wire и clay, wireframe и plain принимаются, отказ называет ближайший стиль (matcap -> clay, silhouete -> silhouette). Проверки в mayapy: 219, все проходят (одна старая брала clay как пример незнакомого стиля, слово заменено, прогнана заново); pytest 1345 + 180; обе новые проверки ловят поломку. Вживую из CLI с Maya без окна. Не проверено: Maya с окном. Ждёт слова владельца о виде (вопрос 1).
<!-- SECTION:NOTES:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
В views два новых стиля. wire: рёбра без заливки, цвет по мешу, рёбра за поверхностью скрыты; слишком плотная сетка и --no-wire получают отказ с советом. clay: ровный серый под мягким светом слева сверху, по нормалям меша, без рёбер. wireframe и plain принимаются как wire и clay, отказ на незнакомый стиль называет ближайший (matcap -> clay). Владелец посмотрел листы и принял вид 2026-12-31.

Проверено: mayapy 219 проверок (218 в общем прогоне; одна старая брала clay как пример незнакомого стиля, слово заменено, отдельно проходит), pytest 1345 + 180, обе новые проверки ловят нарочную поломку, живой CLI с Maya без окна. Не проверено: Maya с окном.
<!-- SECTION:FINAL_SUMMARY:END -->

## Questions & answers

<!-- SECTION:QUESTIONS:BEGIN -->
### Q1

Asked 2026-12-31T12:26:15Z by @claude

> Принять вид стилей wire и clay в views? Листы: notes/styles-2026-12-31 (head-clay.png, head-wire.png, dog-clay.png, dog-wire.png). clay: ровный серый, мягкий свет слева сверху, без рёбер. wire: рёбра без заливки, цвет по мешу, задние рёбра скрыты. Советую принять так: задние рёбра путают петли, а насквозь их уже показывает xray. Другой вариант для wire: показывать и задние рёбра бледнее.

Answered 2026-12-31T13:56:21Z

> Принимаю.
<!-- SECTION:QUESTIONS:END -->

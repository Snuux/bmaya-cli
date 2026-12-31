---
id: TASK-89
title: Каркас и ровная серая форма есть в `views` под привычными именами
status: To Do
assignee: []
created_date: '2026-12-31T10:24:19Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Агенты в 5–6 сессиях набирали `--style wire`, `wireframe`, `clay` и `plain` и получали отказ: таких стилей нет. Один цвет на меш с рёбрами (`parts`) и рентген (`xray`) они заменой не сочли и рисовали картинки сами.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Каркас без заливки и ровная серая форма со светом рисуются в `views` стилями с именами, которые агенты набирали
- [ ] #2 Отказ на незнакомый стиль называет ближайший существующий
- [ ] #3 Владелец посмотрел листы обоих стилей и принял вид
- [ ] #4 `guide model`, `docs/commands.md` и `--help` называют новые стили
<!-- AC:END -->

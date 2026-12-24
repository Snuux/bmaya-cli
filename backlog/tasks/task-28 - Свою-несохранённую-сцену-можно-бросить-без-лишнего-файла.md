---
id: TASK-28
title: Свою несохранённую сцену можно бросить без лишнего файла
status: To Do
assignee: []
created_date: '2026-12-23T23:38:00Z'
updated_date: '2026-12-24T01:27:47Z'
field_updated_at:
  content: '2026-12-24T01:27:47.588Z'
labels:
  - sessions
milestone: m-3
dependencies: []
priority: medium
type: enhancement
ordinal: 26000
workflow_history:
  - at: '2026-12-23T23:38:01Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Агентам запрещён --force без слова владельца. Поэтому за два дня они 12 раз сохранили ненужную сцену leftover, только чтобы открыть другой файл или закрыть свою Maya, а stop отказал 6 раз.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 В Maya без окна, где работал только этот агент, он закрывает или заменяет свою несохранённую сцену одной командой, не сохраняя её и не нарушая правило о --force
- [ ] #2 Maya с окном и Maya, где недавно работал другой клиент, по-прежнему отказывают
- [ ] #3 Несохранённые правки файла владельца, открытого с диска, не пропадают молча: ответ называет файл и что потеряно
- [ ] #4 Подсказка отказа, guide и навык bmaya говорят об этом одинаково
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
Для критерия 3: stop в Maya без окна пропускает сцену, если file status не нашёл отличий. После TASK-36 он не видит только состав наборов, настройки констрейнтов и IK, настройки рендера и карты прочих деформеров (список в docs/scene.md).
<!-- SECTION:NOTES:END -->

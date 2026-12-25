---
id: TASK-68
title: Сделать отчёт по движению роликом
status: To Do
assignee: []
created_date: '2026-12-25T10:34:43Z'
labels:
  - animation
milestone: m-6
dependencies:
  - TASK-66
references:
  - notes/refs/motion-report/after.png
priority: low
type: feature
ordinal: 66000
workflow_history:
  - at: '2026-12-25T10:34:43Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Образец владельца сам был роликом: персонаж идёт, метка бежит по графикам, линии тянутся за суставами. Так человеку проще связать кривую с движением. Агент ролик посмотреть не может, ему хватает листа и чисел, поэтому ролик идёт последним.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 MP4 играет клип с частотой кадров сцены: персонаж двигается, метка идёт по всем графикам, углы у линий меняются
- [ ] #2 Кадр ролика выглядит так же, как лист, а графики и оси между кадрами не прыгают
- [ ] #3 Длинный клип не упирается в предел ожидания команды
- [ ] #4 Без ffmpeg остаются кадры PNG, и ответ говорит, где они
<!-- AC:END -->

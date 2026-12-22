---
id: TASK-3
title: Найти, почему `views --style shaded` рисует 4K-текстуры чужой картинкой
status: To Do
assignee: []
created_date: '2026-12-22T00:11:17Z'
labels:
  - views
  - render
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/handlers/_offscreen.py
priority: high
type: bug
ordinal: 3000
workflow_history:
  - at: '2026-12-22T00:11:18Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
В Maya без окна два меша с JPEG 4096 px из импортированных FBX вышли на снимке в зелёных пятнах вместо кожи. Ответ был успешным, без `note`. С копиями 2048 px те же меши нарисовались верно, поэтому агент всю сессию подменял текстуры копиями и потом возвращал пути. Снимок: `notes/checks/shaded-4k-textures-20261209.png` (только локально), журнал `20261209-225528-29064.log`, 23:03:28 – 23:04:26. Простая сцена не повторяет ошибку: девять плоскостей с JPEG 2048, 4096 и 8192 рисуются верно (2026-12-22). Отличия той сцены: импорт FBX с namespace, одинаковые имена узлов текстур, рядом меш с другой текстурой, до снимка читали `file.outSize`. Обход ограничения размера лежит в `full_size_textures`.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Есть сцена или скрипт, где ошибка повторяется, либо записано, какие условия проверены и что она не повторилась
- [ ] #2 Если причина найдена: `views --style shaded` и `shot` рисуют такую сцену с 4K-текстурами верно без подмены файлов
- [ ] #3 Если исправить нельзя: ответ предупреждает в `note`, какие текстуры могли выйти неверно
<!-- AC:END -->

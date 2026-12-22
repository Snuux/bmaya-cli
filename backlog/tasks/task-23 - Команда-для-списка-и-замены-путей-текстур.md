---
id: TASK-23
title: Команда для списка и замены путей текстур
status: To Do
assignee: []
created_date: '2026-12-22T00:12:02Z'
labels:
  - materials
dependencies: []
workflow_history:
  - at: '2026-12-22T10:41:44Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
С 9 декабря 32 вызова `exec` в 8 сессиях читали или меняли `fileTextureName`: посмотреть пути, временно подставить другую картинку, вернуть старую. Читать пути уже умеет `bmaya scene --materials`, подменить на один снимок может `--with УЗЕЛ.fileTextureName=ПУТЬ` (не проверено). Не хватает постоянной замены, например смены папки сразу у многих узлов. Решить, нужна ли команда или хватит строки в guide.
<!-- SECTION:DESCRIPTION:END -->

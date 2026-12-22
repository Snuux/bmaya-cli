---
id: TASK-23
title: Команда для списка и замены путей текстур
status: Done
assignee: []
created_date: '2026-12-22T00:12:02Z'
updated_date: '2026-12-22T14:12:16Z'
field_updated_at:
  status: '2026-12-22T14:12:16.360Z'
  content: '2026-12-22T14:12:16.360Z'
labels:
  - materials
dependencies: []
workflow_history:
  - at: '2026-12-22T10:41:44Z'
    status: To Do
  - at: '2026-12-22T14:12:16Z'
    from: To Do
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
С 9 декабря 32 вызова `exec` в 8 сессиях читали или меняли `fileTextureName`: посмотреть пути, временно подставить другую картинку, вернуть старую. Читать пути уже умеет `bmaya scene --materials`, подменить на один снимок может `--with УЗЕЛ.fileTextureName=ПУТЬ` (не проверено). Не хватает постоянной замены, например смены папки сразу у многих узлов. Решить, нужна ли команда или хватит строки в guide.
<!-- SECTION:DESCRIPTION:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Сделана команда `bmaya textures`: список путей (`--missing` только ненайденные), `--from СТАРОЕ --to НОВОЕ` меняет папку у всех узлов сразу, `УЗЕЛ --to ФАЙЛ` меняет один. Если новой картинки нет на диске, ничего не меняется. Цветовое пространство сохраняется, один шаг отмены. Подмена на один снимок через `--with УЗЕЛ.fileTextureName=ПУТЬ` проверена, цветовое пространство больше не сбрасывает. Пути с переменной окружения считаются найденными. Проверено: pytest 679, проверки Maya 88, прогон через CLI в Maya без окна.
<!-- SECTION:FINAL_SUMMARY:END -->

---
id: DRAFT-4
title: exec подсказывает готовую команду, если скрипт делает её работу
status: Draft
assignee: []
created_date: '2026-12-24T10:21:17Z'
labels:
  - guide
dependencies: []
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Одна сессия 31 раз ставила камеру скриптом перед shot, хотя shot --camera берёт место сам: она не читала нужный раздел руководства. Предложение: после такого скрипта exec пишет в stderr одну строку note с готовой командой, не чаще раза за сессию на каждый вид. Сначала только камера и развёртка. Советую сделать.
<!-- SECTION:DESCRIPTION:END -->

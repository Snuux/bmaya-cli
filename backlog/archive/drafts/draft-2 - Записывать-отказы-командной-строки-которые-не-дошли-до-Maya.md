---
id: DRAFT-2
title: Записывать отказы командной строки, которые не дошли до Maya
status: Draft
assignee: []
created_date: '2026-12-22T00:12:02Z'
labels:
  - logs
dependencies: []
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Неверные аргументы, угаданные имена команд и потерянные сессии в журнал не попадают: `bmaya logs --stats` их не видит. Чтобы их собрать, пришлось читать 470 МБ сессий агентов. Сейчас в правилах проекта записано, что CLI своего лога не ведёт, поэтому это решение владельца.
<!-- SECTION:DESCRIPTION:END -->

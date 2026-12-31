---
id: TASK-88
title: По статистике видно, открывал ли агент страницу темы
status: To Do
assignee: []
created_date: '2026-12-31T10:24:16Z'
labels:
  - logs
milestone: m-8
dependencies: []
priority: medium
type: enhancement
ordinal: 85000
workflow_history:
  - at: '2026-12-31T10:24:18Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Чтения `bmaya guide` и `--help` нигде не считаются: эти команды не доходят до Maya и в журнал не попадают. Чтобы узнать, что `guide model` открыли в 7 сессиях из 32, пришлось читать записи сессий вручную. Без этого счёта не проверить, помогла ли правка навыка.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 `bmaya logs --stats` показывает, сколько клиентов открывали `guide` по темам и `--help` по командам
- [ ] #2 По тем же клиентам видно, работали ли они в области, страницу которой не открыли
- [ ] #3 В записи нет ничего, что набрал вызывающий, кроме имён команд и тем
<!-- AC:END -->

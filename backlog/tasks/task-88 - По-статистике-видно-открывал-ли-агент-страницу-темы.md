---
id: TASK-88
title: По статистике видно, открывал ли агент страницу темы
status: In Progress
assignee:
  - '@claude'
created_date: '2026-12-31T10:24:16Z'
updated_date: '2026-12-31T12:17:38Z'
field_updated_at:
  status: '2026-12-31T12:17:38.633Z'
  assignee: '2026-12-31T12:17:38.633Z'
  content: '2026-12-31T12:17:38.633Z'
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
  - at: '2026-12-31T12:17:38Z'
    from: To Do
    status: In Progress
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

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Свой журнал logs/pages.log: время, клиент, имя страницы (guide TOPIC, COMMAND --help). Запись общей функцией с refused.log (logfile.py).
2. По журналам Maya собрать, какие теги uses были у клиента, перевести их в тему руководства, сравнить с открытыми страницами; работу до начала счёта не считать.
3. Два коротких раздела в logs --stats. Тесты: что пишется, что не пишется, сводка, лог нельзя записать.
4. docs/troubleshooting.md, docs/commands.md.
<!-- SECTION:PLAN:END -->

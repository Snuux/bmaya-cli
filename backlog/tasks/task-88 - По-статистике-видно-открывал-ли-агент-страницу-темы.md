---
id: TASK-88
title: По статистике видно, открывал ли агент страницу темы
status: Done
assignee:
  - '@claude'
created_date: '2026-12-31T10:24:16Z'
updated_date: '2026-12-31T12:33:52Z'
field_updated_at:
  status: '2026-12-31T12:33:52.294Z'
  assignee: '2026-12-31T12:17:38.633Z'
  content: '2026-12-31T12:33:52.294Z'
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
  - at: '2026-12-31T12:33:52Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Чтения `bmaya guide` и `--help` нигде не считаются: эти команды не доходят до Maya и в журнал не попадают. Чтобы узнать, что `guide model` открыли в 7 сессиях из 32, пришлось читать записи сессий вручную. Без этого счёта не проверить, помогла ли правка навыка.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 `bmaya logs --stats` показывает, сколько клиентов открывали `guide` по темам и `--help` по командам
- [x] #2 По тем же клиентам видно, работали ли они в области, страницу которой не открыли
- [x] #3 В записи нет ничего, что набрал вызывающий, кроме имён команд и тем
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Свой журнал logs/pages.log: время, клиент, имя страницы (guide TOPIC, COMMAND --help). Запись общей функцией с refused.log (logfile.py).
2. По журналам Maya собрать, какие теги uses были у клиента, перевести их в тему руководства, сравнить с открытыми страницами; работу до начала счёта не считать.
3. Два коротких раздела в logs --stats. Тесты: что пишется, что не пишется, сводка, лог нельзя записать.
4. docs/troubleshooting.md, docs/commands.md.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Каждое открытие bmaya guide [TOPIC] и bmaya COMMAND --help пишет в logs/pages.log время, клиента и имя страницы, больше ничего. bmaya logs --stats показывает, сколько клиентов открыли каждую страницу, и для клиентов из сохранённых журналов: в какой области они работали (по командам и видам работы в exec) и сколько из них открыли её страницу, например «guide model 7 of 32». Работа до первой записи в pages.log не считается. Запись в файл общая с refused.log, вынесена в logfile.py.

Проверено: шесть новых тестов (что пишется, что набранное не пишется, сводка, старая работа не считается, лог нельзя записать), две нарочные поломки ловятся; pytest cli, server, bridge 1287, полный набор на следующем снимке 1345 + 180. Вживую: сводка верна для одного клиента с Maya без окна. Проверки в mayapy прогнаны на том же следующем снимке, код внутри Maya эта задача не меняет.

Ограничения: читал ли агент страницу до работы или после, сводка не различает. Счёт начнётся с установки новой версии.
<!-- SECTION:FINAL_SUMMARY:END -->

---
id: TASK-24
title: Тесты не пишут отказы в журнал владельца
status: Done
assignee:
  - '@claude'
created_date: '2026-12-23T23:37:56Z'
updated_date: '2026-12-23T23:46:04Z'
field_updated_at:
  status: '2026-12-23T23:46:04.334Z'
  assignee: '2026-12-23T23:44:28.891Z'
  content: '2026-12-23T23:46:04.334Z'
labels:
  - logs
milestone: m-3
dependencies: []
modified_files:
  - tests/conftest.py
priority: high
type: bug
ordinal: 22000
workflow_history:
  - at: '2026-12-23T23:37:57Z'
    status: To Do
  - at: '2026-12-23T23:44:28Z'
    from: To Do
    status: In Progress
  - at: '2026-12-23T23:46:04Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Один прогон tests/cli добавляет 13 записей в настоящий ~/.bmaya/logs/refused.log. К 24 декабря 182 из 190 записей там оставили сессии разработки bmaya, поэтому logs --stats показывает ошибки наших тестов вместо ошибок агентов.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Полный прогон pytest не меняет ни одного файла в настоящей папке ~/.bmaya
- [x] #2 Новый тест, забывший подменить папку, тоже не может туда писать
- [x] #3 Уже накопленные тестовые записи не попадают в статистику, настоящие отказы сохранены
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Одна фикстура home в tests/conftest.py, включена для каждого теста; копии в bridge, cli, server, e2e убрать.
2. Проверка: тест, который не просит папку, всё равно получает свою.
3. Прогон с подставным профилем Windows: папка .bmaya в нём не появляется.
4. Тестовые записи из refused.log владельца перенести в отдельный файл рядом, настоящие оставить.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Папку состояния подменяет одна фикстура home в tests/conftest.py, включённая для каждого теста; четыре её копии удалены.
Проверено: весь pytest (680 тестов) прогнан с подставным профилем Windows, папка .bmaya в нём не появилась; с выключенной фикстурой новый тест падает.
Из refused.log перенесены 182 записи 14 тестовых прогонов в refused-by-tests-20261224.jsonl рядом, 8 настоящих остались; logs --stats считает только их.
<!-- SECTION:FINAL_SUMMARY:END -->

---
id: TASK-38
title: Ставить навык bmaya всем агентам одной командой
status: Done
assignee: []
created_date: '2026-12-24T16:28:14Z'
updated_date: '2026-12-24T17:10:18Z'
field_updated_at:
  status: '2026-12-24T17:10:18.822Z'
  content: '2026-12-24T17:10:18.822Z'
labels:
  - install
dependencies: []
ordinal: 36000
workflow_history:
  - at: '2026-12-24T16:28:15Z'
    status: In Progress
  - at: '2026-12-24T16:33:17Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4, 5]}
  - at: '2026-12-24T16:35:24Z'
    from: Done
    status: In Progress
  - at: '2026-12-24T17:10:18Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Навык bmaya лежал у агентов копиями, сделанными руками: правка для Claude Code не доходила до Codex, а у других людей навыка не было вовсе. Владелец попросил установщик для агентов в целом.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Одна команда кладёт навык всем найденным на машине агентам, имён в списке команд не прибавляется
- [x] #2 Папку агента, которого bmaya не знает, или папку проекта можно назвать самому
- [x] #3 После обновления bmaya навык обновляется вместе с модулем Maya
- [x] #4 Навык, который человек правил сам, не пропадает
- [x] #5 doctor говорит, у каких агентов навык есть и не устарел ли он; навык можно убрать
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Текст навыка хранится в пакете, один на всех. 2. Ключ --agents у install и uninstall, без нового имени: общая папка ~/.agents/skills и папки агентов, которые читают только свою. 3. В копию пишется контрольная сумма: по ней видно, правил ли её человек. 4. Обычный install обновляет нетронутые копии. 5. Строка в doctor, README, справка, тесты.
<!-- SECTION:PLAN:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
Установщик готов и поставлен. Ждёт ответа владельца: кто хозяин текста навыка.

Навык убран из личного набора владельца, повторная установка набора копии больше не трогает.
<!-- SECTION:NOTES:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
bmaya install --agents кладёт навык в общую папку ~/.agents/skills и в свои папки найденных агентов (Claude Code, Antigravity, Continue, Hermes, OpenClaw, Trae); папку можно назвать самому. Обычный bmaya install обновляет копии, которые человек не трогал; изменённую он оставляет, а --agents сохраняет её рядом как SKILL.md.old. doctor показывает состояние копий, uninstall --agents убирает их. Новых имён команд нет. Проверено: 853 теста, три правила нарочно сломаны и пойманы тестами, собранный пакет прошёл весь путь на пустой домашней папке. Версия 0.21.0.
<!-- SECTION:FINAL_SUMMARY:END -->

## Questions & answers

<!-- SECTION:QUESTIONS:BEGIN -->
### Q1

Asked 2026-12-24T16:35:25Z by @claude

> Кто хозяин навыка bmaya: сам bmaya или твой набор навыков? Советую bmaya: текст меняется вместе с командами, а bmaya install сам обновляет копии у всех агентов. Тогда навык bmaya надо убрать из набора. Если хозяином останется набор, каждая его установка будет возвращать свой текст поверх: так уже пропала строка про --discard.

Answered 2026-12-24T17:10:18Z

> Хозяин текста — bmaya. Из личного набора навык убрать.
<!-- SECTION:QUESTIONS:END -->

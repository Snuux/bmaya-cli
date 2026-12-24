---
id: TASK-38
title: Ставить навык bmaya всем агентам одной командой
status: Done
assignee: []
created_date: '2026-12-24T16:28:14Z'
updated_date: '2026-12-24T16:33:17Z'
field_updated_at:
  status: '2026-12-24T16:33:17.469Z'
  content: '2026-12-24T16:33:17.469Z'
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

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
bmaya install --agents кладёт навык в общую папку ~/.agents/skills и в свои папки найденных агентов (Claude Code, Antigravity, Continue, Hermes, OpenClaw, Trae); папку можно назвать самому. Обычный bmaya install обновляет копии, которые человек не трогал; изменённую он оставляет, а --agents сохраняет её рядом как SKILL.md.old. doctor показывает состояние копий, uninstall --agents убирает их. Новых имён команд нет. Проверено: 853 теста, три правила нарочно сломаны и пойманы тестами, собранный пакет прошёл весь путь на пустой домашней папке. Версия 0.21.0.
<!-- SECTION:FINAL_SUMMARY:END -->

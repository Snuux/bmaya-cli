---
id: TASK-41
title: Убрать отдельный mwrap из системы и с GitHub
status: To Do
assignee: []
created_date: '2026-12-24T19:05:41Z'
updated_date: '2026-12-24T21:05:56Z'
field_updated_at:
  content: '2026-12-24T21:05:56.815Z'
labels:
  - wrap
milestone: m-4
dependencies:
  - TASK-39
  - TASK-40
decisions:
  - decision-2
priority: high
type: chore
ordinal: 39000
workflow_history:
  - at: '2026-12-24T19:05:42Z'
    status: To Do
  - at: '2026-12-24T21:05:56Z'
    checked: {ac: [1, 2, 3]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
После переезда старый модуль мешает: в Maya окажутся две обёртки, и агент может взять не ту. Владелец решил 24.12.2026: репозиторий Snuux/mwrap удалить, а папку refs (1,2 ГБ, в git её нет) перенести целиком, ничего из неё не удаляя.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Новая версия bmaya с обёрткой внутри опубликована и установлена раньше, чем что-либо удалено
- [x] #2 Папка refs целиком лежит в новом месте вне git, число и размер файлов совпадают
- [x] #3 Копия всей истории git mwrap сохранена на диске и открывается
- [ ] #4 Папка модуля, mwrap.mod и поставленный руками scipy убраны, `bmaya wrap` после этого работает в новой Maya
- [ ] #5 Репозиторий Snuux/mwrap удалён с GitHub после отдельного «да» владельца прямо перед удалением
- [ ] #6 В bmaya не осталось ссылок на удалённый репозиторий
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
25.12.2026: сделано только безопасное, ничего не удалено. Версия 0.22.0 с обёрткой внутри влита и установлена. refs скопирована целиком в notes/mwrap/refs: 2479 файлов, 1 204 964 608 байт, список и размеры совпали. История mwrap лежит в notes/mwrap/mwrap.bundle, проверена клонированием. Туда же скопирована папка bench: её в git не было. Осталось после ответа владельца: убрать модуль, mwrap.mod и старую папку, удалить репозиторий.
<!-- SECTION:NOTES:END -->

## Questions & answers

<!-- SECTION:QUESTIONS:BEGIN -->
### Q1

Asked 2026-12-24T21:05:56Z by @claude

> Удалить старый mwrap: папку и репозиторий на GitHub? Советую да, но после вашей проверки новой обёртки. Уйдут Documents/maya/scripts/mwrap, modules/mwrap.mod и репозиторий Snuux/mwrap. Репозиторий GitHub вернуть нельзя, но вся история, refs и bench уже лежат в notes/mwrap. Пока ответа нет, старый mwrap стоит рядом и новой команде не мешает.
<!-- SECTION:QUESTIONS:END -->

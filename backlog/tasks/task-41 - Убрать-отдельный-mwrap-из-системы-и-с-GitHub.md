---
id: TASK-41
title: Убрать отдельный mwrap из системы и с GitHub
status: To Do
assignee: []
created_date: '2026-12-24T19:05:41Z'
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
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
После переезда старый модуль мешает: в Maya окажутся две обёртки, и агент может взять не ту. Владелец решил 24.12.2026: репозиторий Snuux/mwrap удалить, а папку refs (1,2 ГБ, в git её нет) перенести целиком, ничего из неё не удаляя.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Новая версия bmaya с обёрткой внутри опубликована и установлена раньше, чем что-либо удалено
- [ ] #2 Папка refs целиком лежит в новом месте вне git, число и размер файлов совпадают
- [ ] #3 Копия всей истории git mwrap сохранена на диске и открывается
- [ ] #4 Папка модуля, mwrap.mod и поставленный руками scipy убраны, `bmaya wrap` после этого работает в новой Maya
- [ ] #5 Репозиторий Snuux/mwrap удалён с GitHub после отдельного «да» владельца прямо перед удалением
- [ ] #6 В bmaya не осталось ссылок на удалённый репозиторий
<!-- AC:END -->

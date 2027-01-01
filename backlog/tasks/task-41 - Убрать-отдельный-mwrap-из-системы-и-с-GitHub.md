---
id: TASK-41
title: Убрать отдельный mwrap из системы и с GitHub
status: Done
assignee: []
created_date: '2026-12-24T19:05:41Z'
updated_date: '2027-01-01T11:35:01Z'
field_updated_at:
  status: '2027-01-01T11:35:01.623Z'
  content: '2027-01-01T11:35:01.623Z'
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
  - at: '2026-12-24T21:59:50Z'
    checked: {ac: [6]}
  - at: '2026-12-31T19:19:29Z'
    from: To Do
    status: Waiting
    checked: {ac: [4]}
  - at: '2027-01-01T11:35:01Z'
    from: Waiting
    status: Done
    checked: {ac: [5]}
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
- [x] #4 Папка модуля, mwrap.mod и поставленный руками scipy убраны, `bmaya wrap` после этого работает в новой Maya
- [x] #5 Репозиторий Snuux/mwrap удалён с GitHub после отдельного «да» владельца прямо перед удалением
- [x] #6 В bmaya не осталось ссылок на удалённый репозиторий
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
25.12.2026: сделано только безопасное, ничего не удалено. Версия 0.22.0 с обёрткой внутри влита и установлена. refs скопирована целиком в notes/mwrap/refs: 2479 файлов, 1 204 964 608 байт, список и размеры совпали. История mwrap лежит в notes/mwrap/mwrap.bundle, проверена клонированием. Туда же скопирована папка bench: её в git не было. Осталось после ответа владельца: убрать модуль, mwrap.mod и старую папку, удалить репозиторий.

25.12.2026, после «да» владельца: папка scripts/mwrap и файл modules/mwrap.mod отправлены в Корзину. Перед этим refs и bench сверены с копией в notes/mwrap пофайлово, mwrap.bundle склонирован, коммит тот же. В новой Maya без старого модуля `bmaya wrap` отвечает.
Репозиторий на GitHub ещё стоит: у входа gh нет права delete_repo, его даёт только сам владелец в браузере (gh auth refresh -h github.com -s delete_repo).
Ссылок на Snuux/mwrap в файлах bmaya нет, только в истории задач.

25.12.2026: scipy, поставленный руками, убран в Корзину по ответу Q2. bmaya doctor видит свой scipy, bmaya wrap в новой Maya после этого отработал. Остался репозиторий на GitHub.

01.01.2027: владелец сказал «да» на удаление репозитория. Не хватает только права delete_repo у gh, его даёт владелец.
<!-- SECTION:NOTES:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Отдельного mwrap больше нет: папка и файл модуля убраны из Maya, репозиторий Snuux/mwrap владелец удалил с GitHub сам 2027-01-01, GitHub отвечает 404. Копия со всей историей лежит в notes/mwrap/mwrap.bundle.
<!-- SECTION:FINAL_SUMMARY:END -->

## Questions & answers

<!-- SECTION:QUESTIONS:BEGIN -->
### Q1

Asked 2026-12-24T21:05:56Z by @claude

> Удалить старый mwrap: папку и репозиторий на GitHub? Советую да, но после вашей проверки новой обёртки. Уйдут Documents/maya/scripts/mwrap, modules/mwrap.mod и репозиторий Snuux/mwrap. Репозиторий GitHub вернуть нельзя, но вся история, refs и bench уже лежат в notes/mwrap. Пока ответа нет, старый mwrap стоит рядом и новой команде не мешает.

Answered 2026-12-24T21:54:10Z

> Да (25.12.2026): удалить папку Documents/maya/scripts/mwrap, файл modules/mwrap.mod и репозиторий Snuux/mwrap на GitHub.

### Q2

Asked 2026-12-24T21:59:51Z by @claude

> Удалить и scipy, поставленный руками 8 декабря? Он лежит в Documents/maya/2027/scripts/site-packages, 135 МБ. В вашем «да» его не было, поэтому не тронут. bmaya держит свой scipy отдельно, `wrap` он не нужен. Советую удалить: лишняя копия видна всем скриптам Maya и скроет ошибку установки. Если какие-то ваши скрипты внутри Maya берут scipy отсюда, лучше оставить.

Answered 2026-12-24T23:55:40Z

> Да, как рекомендовано: удалить scipy, поставленный руками (25.12.2026).

### Q3

Asked 2026-12-31T19:19:30Z by @claude

> Дать права и удалить репозиторий Snuux/mwrap? Советую да. Осталось только это: у входа gh на компьютере нет права удалять репозитории, его даёт владелец в браузере командой gh auth refresh -h github.com -s delete_repo. После неё достаточно сказать «удаляй», удалит агент. Вернуть репозиторий нельзя, но вся история лежит в notes/mwrap/mwrap.bundle и проверена. Можно удалить и самому: страница репозитория, Settings, Delete this repository. Пока ответа нет, репозиторий стоит и ничему не мешает.

Answered 2027-01-01T11:31:48Z by @Snuux

> Да, удалить, как рекомендовано. Удаление после того, как владелец сам даст gh право delete_repo. (ответ владельца в чате 2027-01-01)
<!-- SECTION:QUESTIONS:END -->

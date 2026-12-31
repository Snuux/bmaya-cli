---
id: TASK-82
title: Два `bmaya start` сразу дают каждому свою Maya со своей сценой
status: Done
assignee:
  - '@claude'
created_date: '2026-12-31T10:23:34Z'
updated_date: '2026-12-31T10:53:07Z'
field_updated_at:
  status: '2026-12-31T10:53:07.411Z'
  assignee: '2026-12-31T10:30:36.156Z'
  content: '2026-12-31T10:53:06.992Z'
labels:
  - sessions
milestone: m-8
dependencies: []
modified_files:
  - src/bmaya_cli/launch.py
  - src/bmaya_cli/sessions.py
  - src/bmaya_cli/cli.py
  - src/bmaya_cli/guide/sessions.md
  - src/bmaya_cli/maya/python/bmaya_bridge/registry.py
  - src/bmaya_cli/maya/python/bmaya_bridge/server.py
  - tests/server/test_launch.py
  - tests/server/fake_bridge.py
  - tests/bridge/test_bridge_server.py
  - docs/sessions.md
  - docs/troubleshooting.md
priority: high
type: bug
ordinal: 79000
workflow_history:
  - at: '2026-12-31T10:23:36Z'
    status: To Do
  - at: '2026-12-31T10:30:36Z'
    from: To Do
    status: In Progress
  - at: '2026-12-31T10:53:06Z'
    checked: {ac: [1, 2, 3, 4, 5]}
  - at: '2026-12-31T10:53:07Z'
    from: In Progress
    status: Done
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Когда два `bmaya start` идут одновременно, второй не запускает Maya, а ждёт ту, что поднял первый. Оба получают одну сессию, `--scene` второго теряется без слова, хотя справка обещает «Starts one more Maya». За 20–31 декабря так было 6 раз в 8 сессиях, в 4 случаях агент молча работал и мерил в чужой сцене: «старую» и «новую» версию сравнили в одном и том же файле. Причина видна в коде: `Launcher.start` отдаёт чужой запуск, пока тот не зарегистрировался, а `SessionManager.start` берёт любую новую сессию. В Maya это не повторяли.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Два `start`, запущенные одновременно, получают две разные сессии
- [x] #2 Каждый вызов с `--scene` получает Maya со своей сценой
- [x] #3 `start` никогда не делает текущей сессию, которую запустил не он
- [x] #4 Две обычные команды, пришедшие без Maya одновременно, по-прежнему поднимают одну Maya на двоих
- [x] #5 Гонку повторяет тест без Maya, он падает на старом коде
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. Тест без Maya: два start одновременно в одной домашней папке, каждый со своей сценой; на старом коде оба получают одну сессию.
2. Launcher.spawn даёт каждой запущенной Maya метку запуска (переменная окружения BMAYA_LAUNCH); мост пишет её в файл сессии полем launch.
3. Команда ждёт сессию со своей меткой, а не любую новую. Явный start идёт мимо общего замка (Launcher.start_own) и всегда запускает свою Maya. Обычные команды по-прежнему делят один запуск через замок launch.json; метка лежит в замке, чтобы её знал и тот, кто присоединился. Так команда не берёт Maya, которую рядом поднимает чужой start.
4. Замок снимает только свой запуск (Launcher.release). Журнал запуска получил метку в имени: два запуска в одну секунду писали бы в один файл.
5. Если своя Maya не успела подняться, отказ start говорит не звать start снова, а выбрать её через sessions и use.
6. Обновлены тесты запуска и моста, AGENTS.md (формат файла сессии, запуск), guide sessions, docs/sessions.md, docs/troubleshooting.md, справка start, LLM.md.
7. pytest, ruff; живой прогон в отдельной домашней папке BMAYA_HOME, чтобы не трогать работающие Maya владельца.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Что сделано. Каждая Maya, которую запускает bmaya, получает метку запуска (BMAYA_LAUNCH), мост пишет её в файл сессии полем launch. Команда ждёт сессию со своей меткой. bmaya start идёт мимо замка и всегда запускает свою Maya; две обычные команды без Maya по-прежнему делят один запуск. Отказ start по времени (код 3) теперь говорит не звать start снова, а взять Maya через sessions и use.

Как проверено. Новый тест test_two_starts_at_once_each_get_a_maya_of_their_own на старом коде падал: на два start поднималась одна Maya. Ещё три теста: две команды делят одну Maya; команда не берёт Maya чужого start; запуск без метки берёт поднявшуюся. Нарочно вернул «брать любую новую сессию»: три теста упали. pytest: 1487 прошли, ruff чист. Вживую в отдельной BMAYA_HOME, без окон: два start --scene разом дали две сессии за 37 секунд, у каждой своя сцена и свой узел в ней; две обычные команды разом дали один запуск и одну Maya с той же меткой в замке и в файле сессии.

Что не проверено и что осталось. Maya с окном (start --gui) вживую не запускал. Проверки обработчиков в mayapy не гонял: в мосту одна новая строка, её покрывает pytest. В живом прогоне двух команд Maya поднималась 41 секунду при загруженной машине, предел автозапуска 40: обе команды вышли с кодом 3, повтор команды прошёл. Команда, которая присоединилась к запуску в миллисекунды до записи замка, берёт первую поднявшуюся Maya, как раньше. Установленный bmaya (uv tool, 0.23.0) этой правки не содержит: агенты получат её после выпуска. Ничего не закоммичено.
<!-- SECTION:FINAL_SUMMARY:END -->

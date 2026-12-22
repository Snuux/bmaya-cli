---
id: TASK-7
title: Подсказка `exec` называет верный файл и строку при синтаксической ошибке
status: To Do
assignee: []
created_date: '2026-12-22T00:11:57Z'
labels:
  - exec
dependencies: []
references:
  - src/bmaya_cli/maya/python/bmaya_bridge/errors.py
priority: medium
type: bug
ordinal: 7000
workflow_history:
  - at: '2026-12-22T00:11:57Z'
    status: To Do
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Две неверные подсказки. 1) `SyntaxError` в самом коде агента: «it was raised in …/handlers/execute.py line 71», это место внутри bmaya, а не ошибка агента. 2) Ошибка внутри `exec(open(файл).read())`: Python называет код `<string>`, и подсказка говорит «line 18 of the submitted code», хотя в присланном коде две строки. Агент трижды чинил файл вслепую (журнал 2026-12-09). Обе воспроизведены 2026-12-22. Логика в `user_code_line` и `raised_in`.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Синтаксическая ошибка в коде `exec` называет строку этого кода и не упоминает файлы bmaya
- [ ] #2 Ошибка в тексте, запущенном через `exec(open(...).read())`, не выдаётся за строку присланного кода и советует `bmaya exec -f ФАЙЛ`
- [ ] #3 Ошибка в импортированном модуле по-прежнему называет его файл и строку
- [ ] #4 Случаи покрыты pytest без Maya
<!-- AC:END -->

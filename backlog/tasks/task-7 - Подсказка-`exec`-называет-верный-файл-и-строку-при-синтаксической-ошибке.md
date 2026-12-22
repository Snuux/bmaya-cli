---
id: TASK-7
title: Подсказка `exec` называет верный файл и строку при синтаксической ошибке
status: Done
assignee:
  - '@claude'
created_date: '2026-12-22T00:11:57Z'
updated_date: '2026-12-22T01:33:34Z'
field_updated_at:
  status: '2026-12-22T01:33:34.573Z'
  assignee: '2026-12-22T01:22:58.682Z'
  content: '2026-12-22T01:33:34.573Z'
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
  - at: '2026-12-22T01:22:58Z'
    from: To Do
    status: In Progress
  - at: '2026-12-22T01:33:34Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2, 3, 4]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Две неверные подсказки. 1) `SyntaxError` в самом коде агента: «it was raised in …/handlers/execute.py line 71», это место внутри bmaya, а не ошибка агента. 2) Ошибка внутри `exec(open(файл).read())`: Python называет код `<string>`, и подсказка говорит «line 18 of the submitted code», хотя в присланном коде две строки. Агент трижды чинил файл вслепую (журнал 2026-12-09). Обе воспроизведены 2026-12-22. Логика в `user_code_line` и `raised_in`.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Синтаксическая ошибка в коде `exec` называет строку этого кода и не упоминает файлы bmaya
- [x] #2 Ошибка в тексте, запущенном через `exec(open(...).read())`, не выдаётся за строку присланного кода и советует `bmaya exec -f ФАЙЛ`
- [x] #3 Ошибка в импортированном модуле по-прежнему называет его файл и строку
- [x] #4 Случаи покрыты pytest без Maya
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Исправить подсказки, покрыть pytest без Maya, проверить вживую.
<!-- SECTION:PLAN:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Подсказка exec называет строку присланного кода; текст, запущенный через exec() или eval(), назван отдельно с советом exec -f; импортированный модуль назван файлом и строкой. Покрыто pytest.
<!-- SECTION:FINAL_SUMMARY:END -->

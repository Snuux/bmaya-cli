---
id: TASK-108
title: После падения Maya команда иногда говорит, что Maya ещё работает
status: Done
assignee:
  - '@claude'
created_date: '2027-01-01T14:42:26Z'
updated_date: '2027-01-01T14:48:55Z'
field_updated_at:
  status: '2027-01-01T14:48:55.711Z'
  content: '2027-01-01T14:48:55.711Z'
labels: []
dependencies: []
priority: medium
ordinal: 98000
workflow_history:
  - at: '2027-01-01T14:42:48Z'
    status: In Progress
  - at: '2027-01-01T14:48:55Z'
    from: In Progress
    status: Done
    checked: {ac: [1, 2]}
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Если Maya упала во время команды, умирающий процесс ещё миг принимает соединения и рвёт их. bmaya принимала это за живую Maya и советовала повторить команду в ней. Найдено по тесту e2e, который под нагрузкой падал в 3 случаях из 60.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Когда проверка связи оборвалась, bmaya спрашивает ещё раз, пока Maya не ответит, не откажет или не выйдет короткий срок
- [x] #2 Тест e2e о падении посреди команды проходит 60 раз подряд под нагрузкой
<!-- AC:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Оборванная проверка связи повторяется до ответа, отказа или 2 секунд. Тест на этот порядок падает без исправления; тест e2e прошёл 120 раз подряд под нагрузкой (раньше падал 3 раза из 60).
<!-- SECTION:FINAL_SUMMARY:END -->

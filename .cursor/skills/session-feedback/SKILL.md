---
name: session-feedback
description: >-
  Analyze this Project's past conversation sessions and write a prioritized
  feedback report on prompting, delegation, instructions, skills, harness, and
  recurring errors. Use when the user says «дай обратную связь», «обратная
  связь», or «session feedback». Analysis only: change no prefs, skills, or code.
---

# Session feedback

## Trigger

**«дай обратную связь»**, «обратная связь», «session feedback».

## Goal

Find ways to improve how we work together. Analysis only. Do not edit preferences, skills, code, tracker statuses, or instructions unless the user asks in a later message.

## Request to fulfill

Analyze every conversation session for **this Project** that you can actually read.

Cover:

1. **Промптинг.** What mistakes show up in how tasks are asked? How to phrase requests better?
2. **Делегирование.** What to hand off more often? What not to delegate, or to do with other tools?
3. **Инструкции.** Which requirements get repeated? What belongs in standing instructions?
4. **Скиллы.** Which repeated workflows deserve their own skill?
5. **Харнес.** Context, tools, automation, checks, and how work is organized.
6. **Ошибки.** Systematic problems and their causes.

Rules:

- Back claims with concrete examples from past sessions.
- Do not invent causes when the data is thin.
- Split **universal** recommendations from ones specific to this Project.
- End with a prioritized list: improvement, example, how to implement.
- State how many sessions were analyzed and what was inaccessible.

## Where to look

- This Project's tracker, `preferences.md`, `plans/`, `docs/`, `internal/`, `skills/`
- Worker reports and transcripts you can open
- Do not claim other Projects were read unless their transcripts were actually available

## Output

Write the report to the user store:

`/cursor/stores/user/Обратная связь YYYY-MM-DD HHMM MSK.md`

Times in Europe/Moscow. If the user store is not writable, say so and write to Project `docs/session-feedback-YYYY-MM-DD-HHMM.md` instead.

In chat: session count, the top 3 improvements, and a link to the file. Do not paste the whole report.

## Done when

- The file exists and was verified
- Chat has the short summary and the link
- Nothing else was changed

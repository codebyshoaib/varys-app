# The dashboard API

This is the contract between the dashboard server and its pages. The server is
`skills/varys/scripts/varys-ui`, a Python `ThreadingHTTPServer` on `127.0.0.1:<UI_PORT>` (8775 by default).
The page at `/`, on the desk and on the phone, calls only what is listed here.

Every button runs the same `q` command Varys runs. The server holds no state of its own: it reads the queue
(`queue.db`), the config file and the machine on each request.

Samples were taken from a throwaway dashboard filled by `tests/cards_sample.py`, `tests/done_check_sample.py`,
`tests/home_sample.py` and `tests/lists_sample.py`. Long arrays are cut to one or two items (`"…"` marks the cut) and
long strings end in `…`. Every key is kept. A sample marked *(from the code)* was not captured live; its shape comes
from the handler.

Times are Unix seconds (floats) unless a key says otherwise. Chat rows use ISO strings in `at`.

## Auth and transport

### Who is asking

Each request is put in one of three classes, by `opq_remote.classify()`:

- **local**: the `Host` header is `localhost` or `127.0.0.1` (any port). This is a browser on this computer.
- **remote**: the phone link is on (Tailscale), the `Host` is this computer's tailnet name, the TCP peer is
  `127.0.0.1` (that is, `tailscale serve` forwarded it), and the Tailscale login header matches the owner's login.
- **refuse**: anything else. A GET gets `421 {"error": "unknown host"}` when the host is wrong, else `403`. A POST
  gets `403 {"error": "forbidden"}`.

The server only binds to `127.0.0.1`. Nothing on the LAN reaches it.

### GET requests

GETs need no token. Any request that passes the class check above can read every GET endpoint.

Remote only:

- `/` and `/index.html` redirect (`302`) to `/m`.
- `/lock/*` is `403 {"error": "on the computer only"}`.
- `DESK_ONLY_GET` is empty today.
- A remote browser with no device cookie that opens a page (`/m`, `/m/`, `/3d`, `/2d`, `/text`) is registered as a
  new phone on that request. The response sets its cookie. No pairing code: the Tailscale login is the key.

### POST requests

Every POST needs the `X-Varys-Token` header. What it must equal depends on the class.

**Local.** The desk token. It lives in `ui-token` next to the config file (`~/.config/varys/ui-token`, mode 0600).
`token()` reads it, or makes a new random one if the file is missing or empty. `varys-ui --init-token` makes it
without starting the server. The server writes it into each page in place of `@@TOKEN@@`, so a page's own script
has it. Wrong or missing token: `403 {"error": "forbidden"}`.

**Remote (phone link).** Three checks, in order:

1. If an `Origin` header is sent, its host must be this computer's tailnet name. Else `403`.
2. The `gf_device` cookie must name a known, not forgotten, phone. The cookie is `<device id>.<secret>`,
   `HttpOnly; Secure; SameSite=Strict`, one year. No cookie:
   `403 {"error": "open the app again (this browser has no cookie of ours)"}`.
3. `X-Varys-Token` must equal that phone's own csrf value (never the desk token). The server writes the phone's csrf
   into `/m` and the desk pages in place of `@@TOKEN@@` when they are served through the link. Wrong: `403`.

One exception: `POST /api/push/act` (the lock screen's Approve) needs the cookie but not the csrf header. Its body
carries a one-time token from the notification.

**Desk-only POSTs.** Through the link these give `403 {"error": "on the computer only"}`:

| Path | Note |
|---|---|
| `/api/account` | add, rename, remove accounts |
| `/api/app` | the app icon and autostart |
| `/api/devices` | except `{action: "unpair", id: <this phone's own id>}`: a phone may forget itself |
| `/api/ws` | workspaces |
| `/api/open-external` | also refused if `Origin` is not localhost |
| `/api/nodes` with `action` `add`, `revoke` or `cancel` | `403 {"ok": false, "error": "on the computer only"}` |

`/api/node/*` is a separate channel for other computers (a `Bearer` key, no token). The pages never call it.

### Fingerprint (428)

Through the link only. On `POST /api/act` with `approve` (a task) or `need-approve` (a loose need), the server looks
at the open steps that action would approve. If any is of kind `production`, `data`, `send`, `share`, `credential`,
`payment` or `delete`, the phone must prove a WebAuthn key:

1. First call, no `X-Varys-Key`: `428 {"error": "Fingerprint needed", "kinds": ["production"], "fingerprint": {challenge, rpId, purpose, timeout, allow, user}}`.
   The challenge is bound to this one action (`purpose` is `"approve:212"`).
2. The page calls `navigator.credentials.get()` with it, then sends the same request again with
   `X-Varys-Key: base64url(JSON {id, clientDataJSON, authenticatorData, signature})` (each field base64url).
3. A bad assertion: `403 {"error": "<why>"}`. A good one: the action runs.

If the phone has no key set up: `428 {"error": "A production step needs this phone's fingerprint, and it has none set up. …", "fingerprint": null}`.
A key can only be set up in a phone's first 15 minutes (see `/api/webauthn/*`).

A typed `/approve` over the link on such a step is refused with a chat row ("Use its Approve button"); it never
asks for the key. Local requests never need a fingerprint.

### Status codes

| Code | Meaning |
|---|---|
| 200 | Done. Most POSTs answer `{ok: true, out: "<one line for a toast>"}`. |
| 202 | `POST /api/chat`: the message waits in the outbox (Varys is down, starting, shut down, or something is half-typed at the desk). |
| 204 | `/lock/frame.svg` only: nothing to draw. |
| 302 | Remote `/` goes to `/m`. |
| 400 | Bad input: bad JSON, unknown action, missing text (`"this needs a few words"`), a refused setting. |
| 401 | `/api/node/*` only: a bad computer key. |
| 403 | Wrong or missing token, no phone cookie, wrong Origin, desk-only from the phone, bad fingerprint. |
| 404 | No such task, need, page, doc, account, monitor, list item. |
| 409 | The action was understood but could not be done now. For `/api/act` and `/api/task/<id>/say` this means the `q` command exited non-zero; `out` has its words. Also: a chat dialog that changed (`/api/chat/answer`), nothing to interrupt, a message already sent (`/api/chat/cancel`), a list parent with open children (`/api/lists/item`), a plan no longer waiting (`/api/push/act`). |
| 413 | Body too large (`/api/image`, `/api/call/hear`). |
| 415 | `/api/image`: not a PNG or JPEG. |
| 421 | GET with an unknown `Host`. |
| 428 | Fingerprint needed (phone link only). |
| 500 | A read failed. `{error: "<Type>: <message>"}`. The pages keep the last good data. |

Errors are always JSON: `{"error": "<words>"}`, sometimes with `errors: {KEY: words}` (settings, limits, memory).
`/api/act` failures from `q` use `{"ok": false, "out": "<q's words>"}` instead.

### Headers and gzip

Every answer has `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.

A text answer over 1,400 bytes is gzipped when the request's `Accept-Encoding` includes `gzip`. Types: HTML,
JavaScript, JSON, CSS, SVG, the manifest, plain text. `/api/state` is about 70 KB in the sample and about 250 KB on a
real queue, before gzip.

### Reading state: polling and the stream

The desk polls `GET /api/state` every 5 s while the tab is visible and no full-page view (Stats, Settings, People,
Lists, Pins, Schedule, Home) is open. It polls `GET /api/chat` every 2.5 s while the chat is open.

The phone does not poll. It holds one `GET /api/chat/stream` (server-sent events) and re-reads `GET /api/m/state` when
the stream says so.

#### `GET /api/chat/stream`

`Content-Type: text/event-stream`. The stream ends after 10 minutes (`OPQ_STREAM_SECONDS`). Reconnect with
`?since=<last row id>`, or let `EventSource` send `Last-Event-ID`. A comment line `: ping` comes every 15 s.

| Event | `data` | What to do |
|---|---|---|
| `hello` | `{"last": "<row id or empty>", "state": "starting", "build": "0.10.8-14c4efe0d8"}` | First event. If `build` differs from the build the page was drawn with, reload at a quiet moment. |
| `line` | a chat row `{id, role, text, at, …}` (same as `/api/chat` `lines[]`). The SSE `id:` is the row id. | Append it. |
| `tool` | `{"id": "<row id>", "at": "<iso>"}` | Varys ran a tool. Re-read `/api/chat` for the step line. |
| `live` | `{"mid": "<message id>", "text": "<everything so far, masked>", "final": false}` | The reply being written. Replace, don't append. At most 5 a second. |
| `state` | `{"state": "idle"}` | Varys's state changed (`down`, `starting`, `idle`, `busy`, …). Re-read `/api/chat` and health. |
| `stuck` | `{"sig": "<dialog sig>" \| "working" \| null}` | A dialog came up or went, or a long step started. Re-read `/api/chat` (its `stuck`). |
| `queue` | `{}` | A task or an open need changed (max `updated_at`, task count, max open need id, open need count). Re-read `/api/m/state` or `/api/state`. |

Rows are checked every 0.5 s, state, stuck and queue every 2 s.

## Endpoints

### State and health

#### `GET /api/state`

Everything the desk draws, in one read. See [The state object](#the-state-object) for every key.
Errors: `500 {error}`.

#### `GET /api/m/state`

The phone's cut of the state (about a tenth). `tasks[]` keep only `id, title, status, prio, size, now_flag, score,
pick, session, session_account, account, started_at, finished_at, updated_at, progress, ask, held, hands, sched_why,
line_label` (strings cut to 200). `needs_view.rows[]` lose `preview`; their `text` is cut to 280; each card loses
`cmd`, its `text` is cut to 280, `draft` to 900, `after` to 200, other strings to 400. Errors: `500 {error}`.

```json
{
  "gf_stuck": null,
  "mon_new": {"count": 4, "monitors": 1},
  "now": 1797876899.25,
  "paused": false,
  "godfather": {"session": {"name": "varys", "role": "godfather", "account": null, "state": "starting", "since": null, "mem_gb": 0.23, "claude": false, "cap": null, "task": null}, "context": null},
  "accounts": [{"name": "main", "usage": {"ok": false, "five_hour": null, "seven_day": null, "five_hour_resets": null, "seven_day_resets": null},
                "launch_cap": 85.0, "hard_cap": 90.0, "caps": {"five_hour": {"launch": 85.0, "hard": 90.0}, "seven_day": {"launch": 85.0, "hard": 90.0}},
                "colour": "#1689c4", "limits": {"colour_set": false}, "godfather": true, "kind": "none", "owner": null, "mode": "pool", "keeps": null}, "…"],
  "tasks": [{"id": 12, "title": "Trainer report names the discussed area", "status": "inbox", "prio": 2, "size": "M", "now_flag": 0, "score": 48.0, "pick": 1,
             "session": null, "session_account": null, "account": null, "started_at": null, "finished_at": null, "updated_at": 1797876253.71,
             "progress": null, "ask": null, "held": 0, "hands": null, "sched_why": "once approved, runs as soon as there's room", "line_label": "by priority"}, "…"],
  "archive": {"today": 1, "week": 0, "earlier": 0, "before_today": 0, "recent": {"today": [{"id": 8, "title": "Old style: report export"}], "week": [], "earlier": []}},
  "needs_view": {"rows": ["<needs_view row, cut as above>", "…"], "accounts": [], "waiting": []},
  "health": {"state": "starting", "reason": null},
  "who": {"register": "technical"},
  "persona": {"name": "Varys"},
  "lists": {"you": 7, "open": 38, "top": [{"id": 35, "list": "follow-ups", "title": "Today's follow-ups", "n": 3, "text": "Send the trainer's draft from its report", "you": true, "wait": "you"}, "…"], "total": 34},
  "nodes": {"nodes": []}
}
```

`gf_stuck` is the same object as `/api/chat`'s `stuck`. `mon_new` counts new monitor items and how many monitors have
any. `nodes` (when there are other computers): `{here: {running, health}, nodes: [{name, state, os, last_seen, paused,
running, slots, health: {mem_pct}, accounts: [{name, kind, five_hour, seven_day}], tasks: [{id, title, status, account, prio}]}]}`.

#### `GET /api/health`

The line under the header, and `varys open`'s "is it up?". Never fails: a bad read gives
`200 {"ui": "up", "state": "unknown", "error": "…"}`.

```json
{
  "ui": "up",
  "state": "starting",
  "steps": [{"key": "dashboard", "label": "Dashboard", "ok": true},
            {"key": "timer", "label": "Queue timer", "ok": true, "na": false},
            {"key": "godfather", "label": "Varys session", "ok": false, "note": "usually under a minute"}],
  "reason": null,
  "godfather": {"state": "starting", "account": null},
  "account": "main",
  "timer": "active",
  "paused": false,
  "paused_at": null,
  "shutdown": null,
  "wake_at": null,
  "outbox": 0,
  "now": 1797876873.28
}
```

`state` is one of `starting`, `online`, `failed`, `down`, `shutdown`. `reason` says why when it is `failed`.
`outbox` counts chat messages waiting to go.

#### `GET /api/build`

The build served now. A page compares it with the one it was drawn with.

```json
{"build": "0.10.8-14c4efe0d8"}
```

#### `GET /api/welcome`

The Getting started card: `show` is true until Varys's first-run walkthrough is ticked in its notebook.

```json
{"show": false, "name": "Varys", "off_hours": {"window": "19:00-07:00", "start": "19:00", "end": "07:00", "…": "same as /api/state off_hours"}}
```

#### `GET /api/archive`

Finished and dropped tasks, newest first, at most 500, with the pile each goes on.

```json
{
  "piles": [{"key": "today", "name": "Today"}, {"key": "week", "name": "Past 7 days"}, {"key": "earlier", "name": "Earlier"}],
  "tasks": [{"id": 8, "title": "Old style: report export", "status": "done", "reviewed": 0, "finished_at": 1797876848.0,
             "pile": "today", "account": null, "line": "LIVE ON PRODUCTION. Plan #16 (export 4, 7), bead closed, claim released. Rollout of rubric v6…"}]
}
```

### Needs, decisions and `/api/act`

What waits on the operator is `needs_view` in `/api/state` (see [needs_view](#needs_view)). Each row has a
`primary: {label, action}`; the page posts that action to `/api/act`.

#### `POST /api/act`

Runs one `q` command as the operator and records a `dashboard` event.

Request:

```json
{"action": "approve", "id": 5, "text": "optional words"}
```

- `id` is a task number, except for `need-approve` and `need-close` (a need number) and `order` and `offhours` (no id).
- `text` is required for the actions marked "yes" below. For the others it is passed on as a note when given.

| `action` | `q` command | Text | What it does |
|---|---|---|---|
| `approve` | `q approve <id> [note]` | no (note) | On `plan_ready`: approves the plan, the task goes to `ready`. On `parked`: approves **every** open step on the task at once and resumes it; the gate lets those categories through for 3 hours. |
| `decline` | `q decline <id> [note]` | no (note) | On `plan_ready`: drops the task. On `parked`: declines every open step; the task goes to Done? (`done_check`) or, with `DONE_APPROVAL=off`, to `done`. |
| `go` | `q go <id> [note]` | no | Just do it: approves a plan, or skips planning for an `inbox` task. |
| `revise` | `q revise <id> "<changes>"` | yes | Sends a plan back to its planner with the operator's changes. |
| `answer` | `q answer <id> "<text>"` | yes | Answers a parked question; the task resumes. |
| `redo` | `q redo <id> "<what's missing>"` | yes | Sends finished work back to run again. |
| `ok` | `q ok <id> [note]` | no | Marks a finished task reviewed (`reviewed=1`). |
| `done-approve` | `q done-approve <id> [note]` | no | The operator's OK on a task waiting at Done? (`done_check` → `done`). One id per call here. |
| `send-back` | `q send-back <id> "<words>"` | yes | From Done?: the worker runs again with these words. Only on `done_check`. |
| `need-approve` | `q approve --need <n> [note]` | no (note) | A **loose** need (no task): the session that asked may do that kind of step for 3 hours. A need that belongs to a task is refused (409): approve the task instead. |
| `need-close` | `q decline --need <n> [note]` | no (note) | Closes one need, any need. Its task stays as it is. |
| `now` | `q now <id>` | no | Starts it now: jumps the line and off-hours (usage and memory still rule). |
| `drop` | `q drop <id> [reason]` | no (reason) | Drops the task and closes its open steps. |
| `hold` | `q hold <id> [why]` | no (why) | Nothing starts it until released. |
| `release` | `q release <id>` | no | Undoes a hold; also hands one of the operator's own to the queue. |
| `priority` | `q priority <id> <P0-P4>` | yes | `P0` urgent … `P4` someday (also `0`-`4` or the word). |
| `line` | `q line <id> <n\|auto>` | yes | A place in the operator's order, or `auto` to leave it. |
| `order` | `q order <id> <id>… \| none` | yes | The whole order at once, first to last. No `id`. Commas or spaces. |
| `offhours` | `q offhours …` | yes | `"19:00-09:30 --days Sat,Sun --date 2026-12-25"`. Only a window, `--days` (once), `--date` and `--no-date` (repeatable) are accepted; else 400. No `id`. |
| `after` | `q after <id> <M>… \| none` | yes | The task waits until each #M stops. Task numbers or `none`; else 400. |
| `unwake` | `q wake <id> --clear` | no | Removes its wake-up condition. |
| `queue-next` | `q add "<follow-up> (follow-up of #id)" --workspace <ws>` | yes | A report card's "Queue it". `text` is the index of the card's `next[]` line. The server reads the line from the queue, never from the page. |
| `page-share` | `q artifact <file> --title <t> --task <id>` | yes | Publishes a task's own page on claude.ai. `text` is the page's slug. |

Common requests:

- Approve a plan: `{"action": "approve", "id": 5}`
- Send a plan back: `{"action": "revise", "id": 11, "text": "Keep the old sidebar behind a toggle"}`
- Approve the steps a parked task waits on: `{"action": "approve", "id": 2}`
- Answer a question: `{"action": "answer", "id": 4, "text": "Send the note"}`
- Mark done: `{"action": "done-approve", "id": 6}`
- Send back from Done?: `{"action": "send-back", "id": 6, "text": "ship it to production"}`
- Edit a draft: there is no action for it. See [Gaps](#gaps).

Responses (samples):

```json
{"ok": true, "out": "#5 plan approved; it waits in Up next (P2 normal, 3rd of 3 in line); it starts when a slot is free (off-hours until Tue 07:00)"}
```
```json
{"ok": true, "out": "#2 approved (2 step(s)); it waits in Up next (P2 normal, 3rd of 4 in line); it starts when a slot is free (off-hours until Tue 07:00). The approval holds for 3 hours from when it starts"}
```
```json
{"ok": true, "out": "#11 goes back to a planner with the changes"}
```
```json
{"ok": true, "out": "approved as done: #6"}
```

Errors:

- `400 {"error": "unknown action"}`: not in the table, or a task action without a numeric `id`.
- `400 {"error": "this needs a few words"}`: a text action with no `text`.
- `400 {"error": "…"}`: bad `offhours` or `after` text; `queue-next`/`page-share` that name no such line or page.
- `409 {"ok": false, "out": "q approve: #6 isn't waiting on an approval (it's done)"}`: `q` refused.
- `409 {"ok": false, "out": "q approve: need 5 belongs to #3; approve it with q approve 3 (that resumes the task to do it)"}`
- `428` / `403`: fingerprint, phone link only (see above).

#### `GET /api/task/<id>/need/<n>`

A step's details file, read when its card's fold opens. Only for a need that belongs to that task.

```json
{"details": "# Rollout notes\n\nRollout of rubric v6 (grades 1-5) and the annex (grades 6-12) to ALL reviewers in both region…"}
```

Errors: `404 {"error": "no such need"}`.

#### `POST /api/seen`

The operator has looked at finished work. Request: `{"ids": [8]}` or `{"all": true}`; `{"undo": [8]}` takes it back.

```json
{"ok": true, "n": 1, "was_new": [8]}
```

Errors: `400 {"error": "which tasks?"}`, `400 {"error": "bad json"}`.

### Chat

#### A merge card (`kind: "merge"`)

A task that finishes in a repo with no remote waits on "Merge into main?" (#102). Its row in `needs_view.rows` has `kind: "merge"`, the task's
number, `card.why` (the title and "3 commits, 6 files, no conflicts.") and `primary: {"label": "Merge", "action": "approve"}`; `decline` keeps
the branch. When the task waits for other steps too, the merge is a row of its own with `task: null`, its `need`, and `need-approve` /
`need-close`. The commits and files are the need's details. A merge that can't be made answers `ok: true` too: `out` says what happened, so show it.

#### `GET /api/sheet-edit/<n>`

The cells of one Google Sheet edit (#51), read from its private file; a card in `needs_view` that is a sheet edit carries only its number,
`sheet_edit`. Made-up values:

```json
{"n": 4, "status": "waiting", "kind": "write", "own": false, "total": 1, "undo_of": null, "why": null,
 "link": "https://docs.google.com/spreadsheets/d/<id>/edit", "title": "Visit plan", "tab": "January",
 "cells": [{"at": "C4", "old": "Tuesday", "new": "Thursday"}]}
```

At most 2,000 cells; `total` has the count. `gone` is set, and `cells` empty, when they are no longer kept. 404: no such edit.

#### `GET /api/chat[?since=<iso time>]`

Varys's conversation, the last 150 rows, and what goes with it.

```json
{
  "state": "starting",
  "context": null,
  "lines": [{"id": "uuid-0", "role": "godfather", "text": "…", "at": "2026-12-21T18:10:02.120Z"}, "…"],
  "links": {},
  "office": [],
  "queued": [],
  "stuck": null,
  "activity": null,
  "outbox": [],
  "dash": [],
  "shutdown": false,
  "draft": false
}
```

(The sample's chat is empty: no Varys transcript. The `lines[]` item shape is from the code.)

- `state`: `down`, `starting`, `idle`, `busy`, ….
- `context`: Varys's context use, or null.
- `lines[]`: `{id, role, text, at}`; `role` is `you`, `godfather`, `queue` (the timer's pokes), `tool` (one line of
  what it ran), `command` (a Claude Code command; has `args`). A message read mid-turn has `mid_turn: true`.
- `links`: `{url: title}` for the links in the lines.
- `office`: what the back office did meanwhile (a folded row between turns).
- `queued`: messages Claude Code holds for Varys and hasn't read yet.
- `stuck`: `null`, `{"waiting": <prompt>}` (a dialog only the operator can pass, see
  [prompts](#post-apipromptanswer)) or `{"working": {doing, secs, tool_s, turn_s}}` (busy a long while).
- `activity`: `{label, name, secs, n}`: the step running now, while busy.
- `outbox[]`: messages waiting to go (Varys down or starting).
- `dash[]`: answers of slash commands, kept as chat rows (see `/api/slash`).
- `shutdown`: Varys is shut down.
- `draft`: a message waits because something is half-typed at the desk.
- `heard[]` (only with `since`): `{text, at}` of the operator's messages sent from then on that are older than `lines`.

#### `POST /api/chat`

Sends a message to Varys. Request: `{"text": "…", "reply": {"role", "at", "text"}}`. `reply` is optional: the line it
answers (its header goes before the words).

Responses *(from the code)*:

```json
{"ok": true, "at": "2026-12-21T18:12:00.000Z", "text": "the text as the chat will show it (masked)"}
```
```json
{"ok": true, "queued": true, "id": 3, "why": "Varys is starting"}
```

While Varys is on a prompt (#43) send `"prompt": "<stuck.waiting.sig>"` too, the prompt the page shows. Then a text that is only
yes or no answers it: `200 {"ok": true, "answered": "yes", "out": "Yes: …"}`. When that isn't clear (a question, another prompt by
now, no `prompt` sent): `409 {"ok": false, "pick": true, "error": "Pick one above: …"}`, nothing is queued. Any other text:
`202 {"ok": true, "queued": true, "prompt": true, "why": "Varys is waiting on your answer above. This goes to it right after."}`.
`POST /api/task/<id>/say` does the same for the task's own session.

`200`: handed to Varys. Look for a `you` row with that text from `at` on (use `?since=` on `/api/chat`).
`202`: kept in the outbox. `why` is `"Varys is starting"`, `"shut down: it goes out once you start Varys"`, or the
half-typed prompt case. A stopped Varys is started by this call (not a shut-down one).

Errors: `400` `bad json`, `nothing to send`, `too long for one message (8,000 characters)`, a bad `reply`.

A text that starts with `/` should go to `POST /api/slash` first (see below).

#### `POST /api/chat/cancel`

Cancels a message waiting in the outbox. Request: `{"id": 3}`.
`200 {"ok": true}`; `409 {"ok": false, "error": "already sent or cancelled"}`; `400 {"error": "which message?"}`.

#### `POST /api/chat/answer`

`POST /api/prompt/answer` for Varys's own session.

#### `POST /api/prompt/answer`

Answers the prompt a session is stopped on (#43). Request: `{"session": "q7-tidy", "sig": "<its sig>", "call": "<its call>", "n": 2}`,
or `"key": "enter" | "escape"` in place of `n`, or `"all": ["<batch id>", …]`: Yes to those calls, each on its own prompt.

A prompt (`needs_view.rows[]` of kind `prompt` has it as `prompt`, with `session`, `role`, `task`): `{kind: "dialog" | "keys" | "unknown", text
(what it wants, in plain words), code (a command, word for word), question, prompt (the whole text, masked), options: [{n, label, desc, role:
"yes" | "no" | null, box: null | true | false, forever, selected}], keys, sig, call, batch: [{id, text}], more, going: null | {left, of}, since}`.
An option with `forever` ("don't ask again") is refused. `unknown`: only its last lines are known, and only the terminal can answer.

`200 {"ok": true, "out": "Yes: Delete the page “Plan” from claude.ai. Can't be undone."}`.
`409 {"ok": false, "error": "the prompt has changed: look at it again"}` (or `"Varys isn't running"`,
`"Varys is no longer waiting on a prompt"`, `"the prompt has no option 4"`, `"this prompt doesn't take Esc"`).

#### `POST /api/prompt/seen`

A page says a prompt is in front of someone, so the phone isn't rung for it for a minute. Request: `{"session": "…", "sig": "…"}`. `200 {"ok": true}`.

#### `POST /api/chat/background`

Moves the step Varys is running to the background (Ctrl+B). Only while its screen offers it.
`200 {"ok": true, "out": "…"}`; `409 {"ok": false, "error": "…"}`.

#### `POST /api/chat/interrupt`

Stops what Varys is doing. The conversation stays. Request: `{}` or `{"call": true}` (from a call).
`200 {"ok": true}`; `409 {"ok": false, "error": "Varys isn't running"}`.

#### `GET /api/slash`

The slash-command menu.

```json
{"commands": [{"name": "needs", "args": "", "group": "look", "what": "What waits on you, with the same buttons as Needs you", "task": null, "pick": null}, "…"]}
```

#### `POST /api/slash`

Runs a slash command typed in a Varys box, here, as the operator, with no Varys turn. Its answer is kept as a chat row
(`dash` in `/api/chat`).

Request: `{"text": "/approve 1", "task": 12, "confirmed": "<event id>"}` or `{"dismiss": "<event id>"}`.
`task` is set when typed in a task's box (then `N` means that task). `confirmed` is the id of the confirm card whose
button was pressed. `dismiss` is that card's Not now.

Not a slash command: `{"pass": true}`. The page then sends the words to `/api/chat` as text.

```json
{"pass": true}
```

`/approve` on a task with a risky step returns a confirm card first:

```json
{"ok": true, "row": {"said": "/approve 1", "ran": null, "ok": true, "kind": "confirm", "out": "",
  "ask": "Approve #1's production step?", "title": "Switch every reviewer to rubric v6", "target": "1", "need_ids": [1],
  "steps": [{"kind": "production", "ask": "Switch every reviewer to rubric v6 and the annex?", "text": "Flips the reviewer switches; open visits finish on the old rubric.",
             "touches": "610 reviewer accounts, 67 active", "yes_does": "new visits use v6 (grades 1-5) and the annex (6-12)", "undo": "one command restores the saved values", "risk": "wide"}],
  "id": "sl-59", "at": "2026-12-21T18:15:31.651Z"}}
```

`/needs`:

```json
{"ok": true, "row": {"said": "/needs", "ran": "q needs", "ok": true, "kind": "needs", "out": "4 wait on you.",
  "rows": [{"task": 7, "need": null, "kind": "question", "ask": "Rollout of rubric v6 (grades 1-5) and the annex…", "title": "Old style: books sync",
            "risk": "none", "prio": 2, "primary": {"label": "Answer…", "action": "answer"}}, "…"],
  "id": "sl-60", "at": "2026-12-21T18:15:31.670Z"}}
```

Other answers: `{ok, row, open?}`. `open` tells the page to open something now: `{"what": "settings" | "stats" |
"pins" | "task", "id"?, "at"?, "label"}`. `row.kind` is `text`, `lines`, `help`, `needs` or `confirm`.
Commands: `help`, `pins`, `settings`, `offhours`, `stats`, `status`, `needs`, `plan N`, `add …`, `approve N|nN`,
`now N`, `hold N`, `release N` (the last four run the same `run_action` as `/api/act`).

Errors: `400` `nothing to run`, `too long for one command (8,000 characters)`. `409 {"ok": false}` on a `dismiss` that
finds nothing.

#### `POST /api/image`

A picture pasted or dropped in a type box. Body: the raw PNG or JPEG bytes (not JSON). It is stripped and saved.

*(From the code.)*

```json
{"ok": true, "path": "<data dir>/images/<name>", "name": "<name>", "url": "/api/image/<name>", "bytes": 48213}
```

Errors: `413` (too big), `415` (not an image it takes).

#### `GET /api/image/<name>`

Serves a saved picture back, for the thumbnail. `404 {"error": "no such picture"}`.

### Tasks

#### `GET /api/task/<id>`

One task in full: everything in a `tasks[]` item of `/api/state`, plus the keys below. Sample (plan_ready task #5):

```json
{
  "id": 5, "title": "Dashboard sidebar declutter", "status": "plan_ready", "stake": "build", "hands": "solo", "size": "L", "due": null,
  "account": null, "session": null, "session_account": null, "progress": null, "progress_at": null,
  "plan_summary": "Mockups: https://claude.ai/artifact/MoCk123\nWhat: Turn the side's three lists into count b…",
  "plan_path": "<path to the plan file>", "hold": null, "now_flag": 0,
  "created_at": 1797876844.66, "updated_at": 1797876847.75, "started_at": null, "finished_at": 1797876847.75,
  "reviewed": 0, "bead": null, "source": "operator", "seen_at": null, "live": null, "ask": null,
  "workspace": {"id": 1, "name": "projects", "colour": "#c2741f"},
  "score": 40.0, "prio": 2, "wake": null, "account_line": "Will run on whichever account has room",
  "line": null, "line_label": "by priority", "line_others": 0, "held": 0, "after": [],
  "sched_why": "once approved, runs as soon as there's room", "sched_wait": false,
  "park_reason": null,
  "needs": [],
  "report": "",
  "cards": {"plan": {"what": "Turn the side's three lists into count buttons that open sheets", "why": "You said the sidebar is cluttered and you don't use it",
                     "needs": ["pick A, B or C", "…"], "mockups": "https://claude.ai/artifact/MoCk123"}},
  "body": "Dashboard sidebar declutter",
  "kb": {"pages": [], "decisions": 0},
  "plan": "# Dashboard sidebar declutter\n\nThe plan in full.\n",
  "history": [{"at": 1797876844.66, "kind": "added", "actor": "operator", "text": "[just do it] Dashboard sidebar declutter"}, "…"],
  "timeline": {"premise": "Dashboard sidebar declutter", "made": [], "entries": [{"at": 1797876844.66, "who": "you", "title": "You asked for this", "why": "no plan, just do it"}, "…"]},
  "sessions": [],
  "to_godfather": [],
  "artifacts": []
}
```

Extra keys (only here, `full=True`):

- `park_reason`, `needs[]`: always here (in `/api/state` only on `parked` tasks, and `park_reason` on stuck ones). `needs[]` items are
  `{id, category, action, status, card}`; `card` is a need card (see [needs_view](#needs_view)).
- `report`: up to 60,000 characters (4,000 in `/api/state`).
- `cards`: `{report?, question?, plan?}` or null. `report`: `{outcome, changed[], note[], next[], evidence[], where[],
  stages[], details, report_words}`. `question`: `{ask, options[], open, evidence[], details?}`. `plan`: `{what, why,
  needs[], mockups?}`.
- `done_check`: on `done_check` tasks (see below).
- `body`: the original request.
- `kb`: `{pages, decisions}` from the knowledge base, or null.
- `plan`: the plan file's text (60,000 max), `"(the plan file is missing)"`, or null.
- `history[]`: every event on the task, `{at, kind, actor, text}`.
- `timeline`: `{premise, made: [{label, url, page?}], entries: [{at, who, title, why, …}]}`.
- `sessions`: `["planner", "worker"]` that ran it.
- `to_godfather[]`: the last 5 things said in the task's box, `{at, text, delivered}`.
- `artifacts[]`: pages still being published, `{title, status, url, at}`.

Errors: `404 {"error": "no such task"}`.

#### `GET /api/task/<id>/chat`

The task's session log: its planner and worker transcripts as rows.

```json
{"state": "none", "lines": [], "links": {}}
```

Rows are like `/api/chat` rows; a `role: "session"` row starts each session (`{id, role, text, name, account}`).
Errors: `500 {error}`.

#### `POST /api/task/<id>/say`

The task's box: the operator's words go to Varys, tagged with the task (`q say --task <id>`). Never straight into the
task's session. Request: `{"text": "…", "reply": {role, at, text}?}`.

```json
{"ok": true, "out": "sent to Varys, tagged #3: it reads it at its next pause and answers or passes it on"}
```

Errors: `400` (`nothing to send`, too long, bad `reply`), `404 {"error": "no such task"}`, `409` (`q` refused).

#### `GET /pages/<id>/<name>/<file>`

A task's own page (made with `q page`). Only files under `work/<id>/pages/<name>/`. HTML and SVG come with
`Content-Security-Policy: sandbox allow-scripts` (no same origin: no token, no state, no actions). Other types that
are not known are sent as attachments. `404 {"error": "no such page"}`.

### Phone

#### `GET /api/m/hello`

The app's first question: signed in, notifications, fingerprint, call settings. Sample (local, so no device):

```json
{
  "kind": "local",
  "paired": true,
  "name": "Varys",
  "host": "",
  "link": "Off: Tailscale already forwards 443 here to http://127.0.0.1:8775.",
  "device": null,
  "push": {"key": null, "on": false},
  "fingerprint": {"on": false, "can_add": false},
  "call": {"pause": 1.2, "cue": 1.5, "lang": "en-US", "barge_ms": 300, "lead_ms": 300,
           "engines": {"picked": {"ears": "groq", "voice": {"en": "phone", "ur": "phone"}}, "ears": "phone", "voice": {"en": "phone", "ur": "phone"},
                       "why": {"ears": "no GROQ_API_KEY in ~/.config/varys/voice.env"}, "capped": false, "spend": 0.0, "cap": 1.0,
                       "keys": {"file": "~/.config/varys/voice.env", "state": "missing", "groq": false}, "piper": false}},
  "net": "Tailscale",
  "build": "0.10.8-14c4efe0d8"
}
```

Remote: `host` is the tailnet name, `link` is empty, `device` is `{id, name}`, `push.key` is the VAPID public key.

#### `GET /api/m/pages`

What tasks made lately (21 days), newest first, at most 80: their own pages, published pages, links their steps made.

```json
{"pages": [{"kind": "page", "title": "Home mockups", "task": 6, "task_title": "Monitors and a Home page", "at": 1797876847.98, "url": "/pages/6/home-mockups/index.html"}]}
```

`kind` is `page`, `artifact` or `link`.

#### `GET /api/m/lists`, `GET /api/m/pins`

The same JSON as `/api/lists` and `/api/pins`. The phone's service worker keeps them for offline use.

#### `POST /api/push/sub`, `/api/push/unsub`

A phone's notifications. Through the link only (`400 {"error": "a phone does this, through the phone link"}` at the
desk). `sub` body: `{"subscription": <PushSubscription JSON>}` → `{ok: true, …}`. `unsub` → `{"ok": true, "n": 1}`.

#### `POST /api/push/test`

Sends a test notification. Body: `{"id": <device id>}` (optional; through the link, the calling phone).
`200 {"ok": true, "out": "Sent to 1 phone"}`; `409 {"ok": false, "out": "No phone took it: allow notifications in the app first"}`.

#### `POST /api/push/act`

The lock screen's Approve, sent by the phone's service worker. Body: `{"token": "<one-time token from the notification>"}`.
Approves a plan only (`q approve <t>`). Needs the device cookie, not the csrf header.

`200 {"ok": true, "out": "…"}`; `400 {"ok": false, "error": "<bad token>"}`;
`409 {"ok": false, "error": "#12 isn't waiting for its plan's OK any more"}`.

#### `POST /api/webauthn/challenge`

Starts setting up this phone's fingerprint. Body: `{"purpose": "register"}`. Through the link only.

`200 {"ok": true, "challenge", "rpId", "purpose": "register", "timeout", "allow": [], "user": {id, name}}`.
`400` (another purpose: approvals get their challenge from the action), `409` (already set up),
`403` (past the phone's first 15 minutes).

#### `POST /api/webauthn/register`

Body: `{"response": <the credential, base64url fields>}`. `200 {"ok": true, "out": "Fingerprint set up"}`;
`403 {"error": "not now: see Settings › Phone"}`; `400 {error}`.

#### `GET /api/devices`

The phone link and the phones that opened it. (Host and login below are placeholders.)

```json
{
  "link": {"kind": "tailscale", "state": "busy", "host": "mybox.tailnet.ts.net", "user": "owner@example.com", "url": "https://mybox.tailnet.ts.net",
           "line": "Off: Tailscale already forwards 443 here to http://127.0.0.1:8775.", "next": "Move that forward to another port; …",
           "tailscale": {"installed": true, "state": "Running", "https": true, "serve": "http://127.0.0.1:8775"},
           "open": "Open it on a phone with Tailscale on, signed in as owner@example.com: no code to type. …",
           "forward": "http://127.0.0.1:8899", "login_cmd": "sudo tailscale up --operator=$USER", "operator_cmd": "sudo tailscale set --operator=$USER",
           "serve_cmd": "tailscale serve --bg --https=443 http://127.0.0.1:8899"},
  "devices": [],
  "here": "local",
  "me": null
}
```

`devices[]`: phones that opened the app, newest first (never their secrets). `me` is the calling phone's id.

#### `POST /api/devices`

Desk only, except a phone forgetting itself.

- `{"action": "unpair", "id": 3}` → `{"ok": true, "out": "Forgot Pixel"}`. Through the link it also clears the cookie.
  `404` for no such phone.
- `{"action": "test", "id"?}` → as `/api/push/test`.
- `{"action": "code"}` → `400` (no code is needed any more).

#### `GET /api/call/status`

What a call uses now: ears and voice per language, keys found (never a key), this week's spend and cap. It also warms
the Piper voice.

```json
{
  "picked": {"ears": "groq", "voice": {"en": "phone", "ur": "phone"}}, "ears": "phone", "voice": {"en": "phone", "ur": "phone"},
  "why": {"ears": "no GROQ_API_KEY in ~/.config/varys/voice.env"}, "capped": false, "spend": 0.0, "cap": 1.0,
  "keys": {"file": "~/.config/varys/voice.env", "state": "missing", "groq": false}, "piper": false,
  "settings": {"ears": "groq", "voice": {"en": "phone", "ur": "phone"}, "name": {"en": "", "ur": ""}, "week_usd": 1.0},
  "week": {"usd": 0.0, "heard_s": 0.0, "spoken_s": 0.0, "chars": 0, "turns": 0, "cached": 0, "by": {}, "week": "2026-W52"},
  "engines": {"ears": {"groq": "Groq (Whisper)", "phone": "The phone"}, "voices": {"phone": "The phone", "piper": "Piper, on this computer"}, "langs": {"piper": ["en"], "phone": ["en", "…"]}}
}
```

#### `POST /api/call/hear?lang=en|ur|auto`

Body: a WAV clip (2 MB max). `200 {"ok": true, "text", "lang", "ms"}`. On failure
`{"ok": false, "code", "fallback": true, "error"}` with the error's status (`413` with `code: "too_long"`): the phone
uses its own engine for that turn.

#### `POST /api/call/say`

Body: `{"text": "…", "lang": "en", "test": false}`. Answers 16-bit mono PCM (`audio/L16; rate=…`), streamed, with
`X-Audio-Rate` and `X-Voice-Engine`. On failure `{"ok": false, "code", "fallback": true, "error"}`.

### Settings, accounts, limits, schedule, workspaces

#### `GET /api/settings`

Every setting by group, the cross-checks, and Recent changes.

```json
{
  "groups": [{"id": "appearance", "name": "Appearance", "sum": "Theme and colours, Varys's name, look and voice, and how you address each other.",
              "rows": [{"id": "who", "group": "appearance", "label": "Who you are", "help": "A preset sets the theme, the voice and how technical every text is, at once; …",
                        "keys": ["PRESET", "…"], "editor": "who", "tag": null, "fold": false}, "…"]}, "…"],
  "pairs": [{"a": "MEM_CRITICAL_PCT", "b": "MEM_LAUNCH_PCT", "rule": "lt", "why": "Pause has to be below Hold ({b}% free), or a session is paused before new ones stop starti…"}, "…"],
  "config_file": "~/.config/varys/config",
  "audit": []
}
```

Errors: `500 {error}`.

#### `POST /api/settings`

Changes plain settings. Request: `{"change": {"KEY": "value"}}`. Gate and trust keys, and keys with an editor of their
own (limits, memory, personalise, off-hours), are refused.

`200 {"ok": true, "changes": ["…"], "out": "…. The next tick uses it."}`.

```json
{"error": "GATE_MODE isn't changed from here: it widens what runs without you, so it stays a change by hand in the settings file",
 "errors": {"GATE_MODE": "GATE_MODE isn't changed from here: it widens what runs without you, so it stays a change by hand in the settings file"}}
```

(`400`.) Also `400 {"error": "send {change: {KEY: value}}"}`.

#### `POST /api/personalise`

Theme, persona, forms of address, lock screen, who they are. Keys taken: `theme, own, follow, name, icon, voice,
voice_own, call_user, pronouns, call_gf, lock_view, lock_titles, preset, register, snooze`.
`200 {"ok": true, "out": "Saved" | "Nothing changed", "changes": [...]}`; `400 {error}`.

#### `POST /api/account` (desk only)

Add, renew, rename or remove a Claude account. Request: `{"action": …, …}`.

| `action` | Body | Answer |
|---|---|---|
| `start` | `name?, dir?, owner?, kind?: "token"` | `{ok, name, dir, url, steps, kind}`: a sign-in (or a one-year token) begins |
| `renew` | `name` | as `start`, plus `renew: true` |
| `code` | `code` | `{ok, lines, out}`: the sign-in code pasted back |
| `pending` | — | `{ok, pending: {name, dir, url, kind, renew} \| null, next: {name, dir}}` |
| `cancel` | — | `{ok, out}` |
| `later` | `name, mark` | hides a credential card until its next level |
| `owner` | `name, owner` | whose seat it is |
| `hand` | `name, owner, mode: "nights"\|"handed", reserve` | `{ok, out, lines}` |
| `take` | `name` | `{ok, out, lines}` |
| `rename` | `name, to` | `{ok, out}` |
| `rm` | `name` | `{ok, out, lines}` |

Errors: `400 {error}`, `400 {"error": "unknown action"}`.

#### `POST /api/limits`

An account's caps and colour. Request: `{"name": "main", "five_hour": {...}, "seven_day": {...}, "present": 1,
"away": 2, "reserve": true, "colour": "#1689c4"}` (any subset after `name`).
`200 {"ok": true, "changes": [...], "out": "…"}`; `400 {error, errors}`.

#### `POST /api/memory`

Memory lines as % of RAM. Keys: `hold, pause, session_high, session_max, pool_high, pool_max`.
`200 {"ok": true, "changes": [...], "out": "…"}`; `400 {error, errors}`.

#### `GET /api/pool?name=<account>`

One account's week, hour by hour.

```json
{"name": "main", "points": [], "since": 1797272093.90, "until": 1797876893.90, "launch": 85.0, "hard": 90.0}
```

`points[]`: `{at, week, five, queue}`. `404 {"error": "no such account"}`.

#### `GET /api/schedule`

The Schedule view: the rules, then the order work starts in, from the dispatcher's own `pickup()`.

```json
{
  "at": 1797876893.89, "last_look": null, "next_look": null, "every": 180, "presence": "away",
  "rules": {"when": {"label": "19:00–07:00", "state": "on now, until Tue 07:00", "on": true, "always": false, "until": "Tue 07:00", "opens": null, "then": null,
                     "start": "19:00", "end": "07:00", "days": [], "dates_label": "", "week_now": 1394, "week_dates": []},
            "accounts": [{"name": "main", "colour": "#1689c4", "usage": {"ok": false, "error": "no login found in ~/main: …", "login": false},
                          "launch": true, "hard": false, "why": "usage unknown", "short": "", "free": 1, "target": 2, "busy_other": 0, "queue": 0,
                          "caps": {"five_hour": {"launch": 85.0, "hard": 90.0}, "seven_day": {"launch": 85.0, "hard": 90.0}}, "mode": "pool", "spare": null, "per_hour": 0, "order": null}, "…"],
            "machine": {"level": "ok", "why": "", "lines": [{"key": "free_pause", "group": "pause", "soft": false, "short": "Free memory under 12%", "text": "Free memory is under 12%", "now": "51% free", "fired": false, "why": "…"}, "…"]},
            "order": {"steps": ["Now", "…"], "per_tick": 2}, "hold": "", "soft_hold": "", "paused": false, "shutdown": false},
  "line": [{"id": 12, "title": "Trainer report names the discussed area", "prio": 2, "status": "inbox", "step": "plan", "group": "plan", "why": "P2 · 2 days old",
            "yours": null, "after": [], "go": true, "sched": "plans are written any time", "under": null, "depth": 0, "place": 1, "movable": true, "next": "main",
            "held_by": null, "waits": [{"k": "go", "text": "next look · main", "title": "starts at the next look, on main"}]}, "…"],
  "running": ["…"],
  "now": 1797876893.89
}
```

Errors: `500 {error}`.

#### `POST /api/sched`

Schedules. Request: `{"action": "add", "what", "kind", "do", "when", "tell"?, "until"?, "task"?}` →
`{"ok": true, "out": "Schedule #4 set: every day at 09:00"}`. `{"action": "pause" | "resume" | "rm" | "run", "id"}` →
`{ok, out}`. Errors: `400 {error}`.

#### `POST /api/ws` (desk only)

Workspaces. `action`: `check {folder}` → `{ok, check}`; `add {name, folder, about?, account?, tracker?, changes?, colour?}` →
`{ok, out, workspace: {id, name}}`; `set {id, …fields}`, `rename {id, name}`, `default {id}`, `rm {id}` → `{ok, out}`.
Errors: `400 {error}`.

#### `POST /api/nodes`

Other computers. `action`: `add {name}` (desk only; answers `{ok, code, name, expires_at, hub_url}`), `cancel {name}`
(desk only), `pause {name}`, `resume {name}`, `revoke {name}` (desk only), `move {id}` (a task pinned to a quiet
computer starts fresh here). Errors: `400`, `403`.

### Stats, perf, misses

All take `?since=24h|3d|7d|YYYY-MM-DD[ HH:MM]`. Errors: `400 {error}` (bad `since`), `404` (no such task), `500`.

#### `GET /api/stats?since=…[&until=…]`

The Stats view: one time axis, utilisation, task lanes and totals. Default range: the last 24 hours.

```json
{
  "since": 1797790493.99, "until": 1797876893.99, "now": 1797876893.99,
  "off_hours": [[1797790493.99, "…"], "…"], "off_window": "19:00-07:00", "off_label": "19:00–07:00",
  "accounts": [{"name": "main", "caps": {"five_hour": [85.0, "…"], "seven_day": [85.0, "…"]}}, "…"],
  "machine": {"cores": 8, "mem_total_gb": 31.1, "load_launch": 1.5, "mem_launch_pct": 18, "mem_launch_gb": 5.6},
  "samples": [], "backfill": [],
  "sessions": {"main": [[1797790493.99, "…"]], "second": [[1797790493.99, "…"]]},
  "tasks": [{"id": 1, "title": "Switch every reviewer to rubric v6", "status": "parked", "outcome": "parked: waiting on you", "ongoing": true, "created": 1797876843.92,
             "accounts": [], "spans": [{"state": "ready", "why": "starting (the next tick)", "start": 1797876843.92, "end": 1797876845.46}, "…"],
             "markers": [{"at": 1797876846.08, "kind": "park", "text": "parked: needs you (1 step)"}], "running": 0.62, "on_you": 47.92,
             "tokens": {"output": 0, "input": 0, "cache_read": 0, "cache_write": 0, "subagents_output": 0}}, "…"],
  "totals": {"tokens": {"output": 0, "input": 0, "cache_read": 0, "cache_write": 0, "subagents_output": 0}, "by_task": [], "by_account": {}, "by_day": [],
             "busiest_account": null, "on_you": 86769.68, "running": 86421.72, "machine_waits": 0.0, "machine_why": {}, "queue_waits": 86407.18}
}
```

#### `GET /api/perf[?since=…]` and `GET /api/perf/<id>`

How tasks went (`q perf --json`). The list is an array of the object below, without `tokens`.

```json
{
  "id": 1, "title": "Switch every reviewer to rubric v6", "status": "parked", "source": "transitions", "created": 1797876843.92, "end": 1797876893.97,
  "wall": 50.05, "ongoing": true,
  "spans": [{"state": "ready", "why": "starting (the next tick)", "start": 1797876843.92, "end": 1797876845.46, "secs": 1.54, "cause": "added"}, "…"],
  "totals": {"inbox": 0.0, "planning": 0.0, "plan_ready": 0.0, "ready": 1.54, "running": 0.62, "parked": 47.89, "done_check": 0.0, "done": 0.0, "dropped": 0.0},
  "waiting_on_operator": 47.89, "ready_not_started": {"starting (the next tick)": 1.54},
  "launches": {"tries": 0, "started": 0, "failed": 0, "failed_by": {}, "failures": []},
  "nudges": [], "parks": [{"at": 1797876846.08, "why": "needs you (1 step)", "by": "worker#1"}], "gate_blocks": [], "accounts": [],
  "outcome": "parked: waiting on you", "redo": 0, "approvals": [], "redos": [], "starts": [], "waits_grouped": [["starting (the next tick)", "…"]],
  "tokens": {"output": 0, "input": 0, "cache_read": 0, "cache_write": 0, "replies": 0, "sessions": 0,
             "main": {"output": 0, "input": 0, "cache_read": 0, "cache_write": 0, "replies": 0},
             "subagents": {"output": 0, "input": 0, "cache_read": 0, "cache_write": 0, "replies": 0, "agents": [], "count": 0},
             "by_account": {}, "api_errors": []}
}
```

#### `GET /api/misses[?since=…]`

What went wrong (`q misses --json`).

```json
{
  "since": 1797790493.92, "live": 2, "count": 2,
  "misses": [{"key": "operator-wait:11:1797704053", "kind": "operator-wait", "severity": "medium", "task": 11, "at": 1797704053.71, "until": 1797876893.92,
              "live": true, "title": "#11 its plan waited for approval 2d", "detail": "from Sat 19 Dec 23:14 to Mon 21 Dec 23:14", "group": "waited"}, "…"],
  "problems": [{"key": "ready-stall:12:1797704053", "kind": "ready-stall", "severity": "medium", "task": 12, "at": 1797704053.71, "until": 1797876893.92,
                "live": true, "title": "#12 could start but didn't for 2d: startable; reason unknown (no tick record)", "detail": "inbox from Sat 19 Dec 23:14 to Mon 21 Dec 23:14",
                "why": "startable; reason unknown (no tick record)", "group": "broke"}]
}
```

### Knowledge base, docs, lists, pins, home, monitors

None of these are in `/api/state` (except the lists badge). All are read-only GETs with a POST for changes.

#### `GET /api/kb`

The People page's lists.

```json
{"counts": {"person": 0, "project": 0, "decision": 0, "doc": 0, "lesson": 0}, "people": [], "projects": [], "decisions": [], "updated_at": null, "docs": []}
```

List items: `{slug, kind, name, summary, aliases, …}`. Errors: `500`.

#### `GET /api/kb/page/<slug>`

One page: `{id, kind, slug, name, aliases, summary, fields, created_at, updated_at, created_by, now: {line, at, day, by} | null,
facts: [...], forgotten, tasks: [{id, title, status, how}], related, first_seen, decisions: [...], docs: [...]}`; a
decision page adds `said, quote, text, by, recorded, day`. *(From the code; the sample KB is empty.)*
`404 {"error": "no such page"}`.

#### `GET /api/kb/search?q=<words>`

```json
{"results": []}
```

#### `POST /api/kb/fact`

Request: `{"action": "forget" | "confirm" | "unforget", "id": 12}`.
`200 {"ok": true, "out": "Confirmed", "fact": {"id": 12, "forgotten": 0, "confirmed": 1}}`; `400`; `404 {error}`.

#### `GET /api/lessons`

The People page's Lessons tab: `{on, passed, look: {left, total, next}, score, waiting: [...], live: [...], aside: [...], back: [...], rate, labels}`.
`next` is the first send-back the operator hasn't looked at (`?after=<id>`: past that one), with its points and their lessons. `500 {error}`.

#### `POST /api/lessons`

`{"action": "yes" | "no" | "undo" | "edit" | "label" | "looked" | "test", "id": 4, "text": "…"}`: `text` for `edit` (the lesson) and `label` (the
label; `id` is then the point, for `looked` the send-back). `200 {"ok": true, "out": "In use"}`; `400 {error}`.

#### `GET /api/chief`

The chief of staff's page: `{on, times, brief, commitments, drafts, incoming, openings, focus, goals, workspaces, no_side, meetings, profile, limit, not_read, errors,
score, personal, open}`. Personal things are left out, and `personal` is a line of counts ("Personal: 3 items, 1 due today"); with `?open=1` they are in, each with
`"side": "personal"`. `500 {error}`.

#### `POST /api/chief`

`{"action": "…", "id": 4, …}`, always the operator's: `keep | remove | close | reopen | commit-add | commit-edit | chase` (a commitment), `draft-edit | draft-ok | draft-sent |
draft-drop`, `group | incoming-done | incoming-task` (a message), `opening-take | opening-focus | opening-drop`, `focus-pick | focus-add | focus-reached | focus-drop`, `goal`, `side`,
`meeting`, `lead | lead-rm`, `profile`, `block-rm`. None sends a message: `draft-ok` with `text` (what was on the screen) is refused when the draft changed since.
`200 {"ok": true, "out": "Kept: …"}`; `400 {error}`; `502 {error}` when Slack, Google or a model didn't answer.

#### `GET /api/docs/<n|slug>`

A saved document with its text: the list item's fields plus `text`, `outline`, `prev` (an earlier copy is kept) and
`fields`. `404 {"error": "no such doc"}`. *(From the code.)*

#### `GET /api/docs/search?q=<words>`

```json
{"results": []}
```

#### `POST /api/docs/<n>/refresh`

Fetches the doc again. `200 {"ok": true, "status": "unchanged" | "waiting" | "saved", "out": "…"}`; `400 {error}`.

#### `GET /api/lists`

Every running list with its items and their history.

```json
{
  "lists": [{"id": 1, "slug": "tuesday", "title": "Issues from Tuesday's talk", "about": "Your list from Tuesday's talk; collect first, tasks only when you say go.",
             "archived": false, "created_at": 1797757753.71, "started": "20 Dec", "updated_at": 1797876853.95,
             "counts": {"all": 23, "open": 18, "you": 4, "others": 4, "tasks": 3, "closed": 5, "done": 3}, "created_by": "Varys",
             "items": [{"id": 1, "list_id": 1, "n": 1, "text": "Lesson-plan download link only opens online", "detail": null, "who": "the field lead",
                        "said_at": 1797757453.71, "source": "support sheet", "status": "task", "waiting_on": null, "decided": null, "task_id": 10,
                        "created_at": 1797757483.71, "updated_at": 1797876853.74, "closed_at": null,
                        "task": {"id": 10, "title": "Lesson-plan link opens the plan offline", "status": "running", "words": "running"},
                        "label": "#10 running", "you": false, "closed": false, "added_by": "Varys", "parent": null, "depth": 0, "kids": {"closed": 0, "all": 0},
                        "history": [{"at": 1797757483.71, "who": "Varys", "action": "add", "text": "Lesson-plan download link only opens online"}, "…"]}, "…"]}, "…"],
  "you": 7,
  "open": 38,
  "now": 1797876894.16
}
```

Every item also has `due` (`YYYY-MM-DD` or null) and `milestone`, every list `goals` (true: its top-level items are goals). A list of goals
carries what The Climb draws (#38, `opq_climb.view`):

```json
{"climb": {"today": "2026-12-23", "goals": [{"n": 1, "text": "Spring fair", "due": "2026-12-27", "look": 0, "done": 2, "all": 7, "top": false,
  "steps": [2, 3, 4, 5, 6, 7, 8], "trail": [2, 3, 4, 5, 6, 7, 8], "next": {"n": 4, "text": "Price list", "due": "2026-12-23", "milestone": false},
  "due_today": ["…"], "late": 0}]}}
```

`steps`: by day. `trail`: the closed ones, then the open ones, so the marker stands at `done`. `look`: which of the six mountains.

#### `POST /api/lists/item`

The same changes `q list` makes, as the operator's. Request: `{"action", "list": "<slug>", "n", "text"?, "priority"?, "under"?, "all"?}`.

| `action` | Uses |
|---|---|
| `tick`, `reopen`, `drop` | `n`; `all: true` to include open children |
| `wait` | `n`, `text` (on whom; default `"you"`) |
| `decide` | `n`, `text` (what) |
| `task` | `n`, `priority` (`P0`-`P4`, default `P2`): `q add` with the item's words, linked |
| `add` | `text`, `under`?; or `from_item` (a monitor inbox item's id) |
| `move` | `n`, `under` (a number, or null for the top level) |
| `goal` | `text`, `due`?: a goal on the list of goals; without `list`, the first open one, made when there is none (#38) |
| `due` | `n`, `text`: a day (`2026-12-24`, `24 Dec`), empty clears it. On a list of goals only |
| `milestone` | `n`, `on` (false takes it off): a step right under a goal |
| `undo` | `was`: what the answer to `tick`, `reopen`, `drop`, `wait` or `decide` carried; puts exactly that back |

On a list of goals `add` also takes `due` and `milestone`. The answer names the `list` it changed.

```json
{"ok": true, "out": "Ticked 2", "item": {"id": 2, "list_id": 1, "n": 2, "text": "Visits booked by message should show in the portal too", "…": "same as an items[] entry"}}
```

Errors: `400 {error}`; `404 {error}`; `409 {"error": "…", "open": [...]}` (a parent with open children: ask, then send `all: true`).

#### `GET /api/canvas`

Can Varys Canvas open a goal's note? (#47, `opq_canvas.opens`; the answer is kept for 3 s)

```json
{"goals": "on", "port": 8776}
```

`goals`: `on`, The Climb's "Open note" opens `http://127.0.0.1:<port>/#/?goal=<list>/<n>` (from a phone, `/canvas/` on the same
address); `off`, a Canvas that could has stopped, the button is grey and says so; `none`, no button (`CANVAS=off`, or no Canvas that can).

#### `GET /api/canvas/goal/<list>/<n>`, `POST /api/canvas/goal/<list>/<n>`

For Canvas's own server, not for a browser. Needs `X-Varys-Canvas-Key`, the key in `canvas-link.json` next to the config file (mode 0600, written
when the dashboard starts), from this computer; without it, or through the phone link, `403`. The key opens nothing else.

GET, one goal with the steps right under it, by day:

```json
{"list": "goals", "n": 1, "text": "Spring fair", "due": "2026-12-27", "today": "2026-12-23", "done": 2, "all": 7, "top": false,
 "steps": [{"n": 4, "text": "Price list", "due": "2026-12-23", "milestone": false, "closed": false, "note": ""}]}
```

POST: `{"action": "tick" | "reopen", "n": <step>, "all"?}` or `{"action": "undo", "undo": "<from an earlier answer>"}`; the rules are
`POST /api/lists/item`'s. Answers `{"ok": true, "undo": "…", "goal": {…}}`; an `undo` works once, until the dashboard restarts.
Errors: `400 {error}`; `404 {error, "gone": true}` (no such goal, or not a step of it); `409 {error, open}` (then send `all: true`).

#### `GET /api/pins`

```json
{"pins": [], "suggestions": [], "max": 60, "min_opens": 3}
```

#### `POST /api/pins`

Request: `{"action": "add" | "rm" | "move" | "rename" | "open" | "dismiss", "url"?, "id"?, "title"?, "to"?, "top"?}`.
Answers the whole overview again:

```json
{"ok": true, "out": "Pinned Example dash",
 "pins": [{"id": 1, "url": "https://example.com/dash", "title": "Example dash", "kind": "link", "pos": 0, "opens": 0, "last_opened": null, "created_at": 1797876931.90}],
 "suggestions": [], "max": 60, "min_opens": 3}
```

`open` answers only `{"ok": true}` (it counts an open for the frequent list). Errors: `400 {error}`.

#### `GET /api/home`

Home: the morning line, what is red, the inbox, the tiles by group.

```json
{
  "now": 1797876894.11,
  "morning": {"day": "2026-12-21", "at": 1797827400.0, "text": "Red now: Bot · 5xx answers, last hour: very high; Region A · Observations, yesterday: very low. In the last 24…"},
  "morning_at": "09:30",
  "red": [{"id": 11, "name": "5xx answers, last hour", "group": "Bot", "kind": "number", "status": "on", "cls": "red", "value": "60", "raw": 60.0, "state": "very high",
           "usual": "usually 1–5 now", "about": "", "rule": "2× the usual for this hour and 10 at least, 2 readings in a row", "when": "every 1 h",
           "source": "a command, window the last hour", "tell": "only on red", "back_office": false, "spark": [5.0, "…"], "last_at": 1797876120.0,
           "next_at": 1797879720.0, "note": "20× the usual for this hour", "red_since": 1797876120.0, "quiet": false, "unit": "", "why": null,
           "red_text": "Bot · 5xx answers, last hour: 60, very high: 20× the usual for this hour; usually 1–5 now"}, "…"],
  "inbox": [{"id": 1, "monitor_id": 14, "key": "nf-1", "at": 1797874620.0, "found_at": 1797876120.0, "title": "broken", "text": "When I tap Next on the lesson plan the page stays white.",
             "who": "Teacher · Region A", "url": null, "status": "new", "done_at": null, "task_id": null, "monitor": "Reports", "grp": "Reports", "at_text": "Mon 21 Dec 22:37"}, "…"],
  "inbox_count": 4,
  "inbox_blocks": [{"id": 14, "name": "Reports", "group": "Reports", "count": 4, "items": ["<inbox item>", "…"]}],
  "…": "the tiles by group follow"
}
```

#### `GET /api/mon/<id>`

One monitor with its readings and items.

```json
{
  "tile": {"id": 1, "name": "WhatsApp messages, last hour", "group": "Region A", "kind": "number", "status": "on", "cls": "normal", "value": "0", "raw": 0.0, "state": "normal",
           "usual": "usually 0–0 now", "about": "messages from region A's users in the hour", "rule": "under 1/2 of the usual, 2 readings in a row; silent 3 h between 08:00 and 20:00",
           "when": "every 1 h", "source": "a command, window the last hour", "tell": "only on red", "back_office": false, "spark": [0.0, "…"],
           "last_at": 1797876120.0, "next_at": 1797879720.0, "note": "", "red_since": null, "quiet": false, "unit": "", "why": null},
  "readings": [{"id": 193, "at": 1797876120.0, "value": 0.0, "ok": 1, "level": "normal", "state": "normal", "lo": 0.0, "hi": 0.0, "med": 0.0, "note": null, "why": null,
                "ms": 0, "try": 0, "value_text": "0", "at_text": "Mon 21 Dec 23:02"}, "…"],
  "items": [],
  "query": "echo 1",
  "kind": "number",
  "group": "Region A"
}
```

`404 {error}` for no such monitor.

#### `POST /api/mon`

`q mon` as the operator. Request: `{"action", "id", "sub"?, "priority"?}`.

- `approve`, `pause`, `resume`, `rm`, `try`, `run`, `quiet`, `task` with a monitor `id` (`task` takes `priority`).
- `seen` with an `id`, or none for all.
- `item` with an item `id` and `sub`: `open` (answers `{ok, item}` and marks it seen), `task`, `dismiss`, `seen`.

`200 {"ok": true, "out": "<last line>", "full": "<up to 4,000 chars>"}`; `400 {error}`; `404` (no such item).

### System

#### `POST /api/wake`

Starts whatever is down. Sent once per window open (`/?open=1`), never by polling. *(From the code.)*
`200 {…what started…, "health": <as /api/health>}`.

#### `POST /api/system`

The ⋯ menu. Request: `{"action": "shutdown" | "start" | "pause" | "resume", "stop_workers"?: true}`.
*(From the code.)*

```json
{"ok": true, "out": "Queue paused: nothing new starts; running work finishes.", "lines": ["Queue paused: nothing new starts; running work finishes."], "health": {"…": "as /api/health"}}
```

`400 {"error": "unknown action"}`.

#### `GET /api/app`

The App card. (Paths are this computer's.)

```json
{"icon": true, "autostart": false, "desktop_file": "~/.local/share/applications/varys.desktop", "autostart_file": "~/.config/autostart/varys.desktop",
 "system": "linux", "graphical": true, "browser": "/usr/bin/google-chrome", "window": null, "profile": "~/.local/share/varys-app/window", "raise": null,
 "wm_class": "chrome-localhost__-Default"}
```

#### `POST /api/app` (desk only)

Request: `{"icon": true, "autostart": false}`. `200 {"ok": true, "out": "…" | "Nothing changed", "app": <as GET>}`;
`500 {error}`.

#### `POST /api/open-external` (desk only)

Opens an outside link in the system's default browser. Request: `{"url": "https://…"}`. http(s) only, never the
dashboard's own address.

`200 {"ok": true}`. `400 {"error": "only an http(s) address that is not this dashboard's own"}`.
`403 {"error": "on this computer only"}` (remote, or a foreign `Origin`).
`409` while `LINKS_EXTERNAL=window` (the page opens it itself). `500` when there is no opener.

#### Static files

Not JSON, listed for completeness: the pages (`/`, `/3d`, `/2d`, `/text`, `/m`), their scripts (`/common.js`,
`/keys.js`, `/scene.js`, `/scene3d.js`, `/scene2d.js`, `/stats.js`, `/play.js`, `/settings.js`, `/kb.js`,
`/lists.js`, `/pins.js`, `/home.js`, `/schedule.js`, `/m.js`, `/call.js`, `/sw.js`), `/theme.css`, the icons,
`/manifest.webmanifest`, `/m/manifest.webmanifest`, and the lock screen (`/lock.svg`, `/lock/saver.html`,
`/lock/frame.svg`). Pages carry `@@TOKEN@@`, `@@BUILD@@`, `@@ACCOUNTS@@` and a few view flags filled in by the
server.

## The state object

`GET /api/state` (and `varys-ui --state`). Top-level keys:

| Key | Meaning |
|---|---|
| `now` | Server time. |
| `presence` | `{state: "present" \| "away", why}`: whether the operator is at the desk. |
| `paused` | The queue is paused: nothing new starts. |
| `last_tick` | When the dispatcher last ran, or null. |
| `launch_hold` | Why launches are held now, or `""`. |
| `off_hours` | The off-hours window and whether it is on now (`window, start, end, days, always, on, next, label, state, until, opens, then, dates, dates_label, today, week_start, week_now, week_dates`). |
| `godfather` | `{session, context}`: Varys's own session row (see `sessions`) and its context use. |
| `accounts` | The Claude accounts. See [accounts](#accounts). |
| `credential_banner` | `{account, kind, text}` when Varys's own account is signed out, else null. |
| `machine` | Memory, swap, load, disk, the guard's `level` (`ok`, `tight`, …) and `why`, `os`, `awake`, watchdogs, `memory` (lines and caps), `guard` (`{level, why, rules: [{key, group, soft, text, short, now, fired, why, rule}], …}`). |
| `slack_watch` | `{on, every_min, last_check}`. |
| `timer` | The queue timer's service state (`active`, …). |
| `sessions` | Every session on the machine: `{name, role, account, state, since, mem_gb, claude, cap, task, …limits}`. |
| `tasks` | Open tasks and those finished in the last 48 hours, newest first. See [tasks](#tasks). |
| `archive` | `{today, week, earlier, recent: {today: [{id, title}], …}}`: counts of all finished work by pile. `before_today`: everything closed before today, dropped tasks too (the Docket's "Earlier: N more"). |
| `loose_needs` | Open needs with no task: `{id, session, category, action, created_at}`. |
| `limits_audit` | Recent changes to limits. |
| `persona` | Varys's name, icon, voice, how they address each other, theme, preset, register. |
| `themes` | `[{key, name, light, dark}]`. |
| `theme_own` | The operator's own theme colours. |
| `lock` | The lock-screen picture's settings and state. |
| `who` | `{preset, register, adopted, ask, snooze_until, presets: [...], registers: [...]}`: who the operator is. |
| `timed` | Schedules, wake-ups and services in one list: `{source, id, task, kind, what, kind_words, when, status, tell, next_at, last_result}`. |
| `monitors` | `{on, red, amber, draft, paused, new, lamps: [...], home_first}`: Home's counts and a lamp per monitor. |
| `monitor_list` | Every monitor, back-office ones marked. For Settings only. |
| `view` | `{pick: "auto"\|"3d"\|"2d", text: "on"\|"off", keys: "vim"\|"off", links: "default"\|"window"}`. |
| `workspaces` | `[{id, name, folder, about, account, tracker, changes, colour, is_default, archived, created_at, stages, open}]`. |
| `needs_view` | What waits on the operator. See [needs_view](#needs_view). |
| `nodes` | The other computers: `{nodes: [], codes: []}` when none; else `{here, nodes, codes, hub_url}`. |
| `away` | Finished work the operator hasn't seen. See [away](#away). |
| `since` | What happened since the operator last wrote to Varys: `{at, via, counts, older_waits}`, or null. |
| `lists` | The Lists badge and the board's Lists lane. See [lists](#lists). |
| `events` | The last 60 events (back-office monitors left out): `{id, task_id, at, kind, actor, text}`. |
| `messages` | Queue messages not yet delivered to Varys. |
| `health` | As `GET /api/health`. See [health](#health). |

### tasks

Each `tasks[]` item:

| Key | Meaning |
|---|---|
| `id`, `title` | |
| `status` | `inbox`, `planning`, `plan_ready`, `ready`, `running`, `parked`, `done_check`, `done`, `dropped`. |
| `stake` | `fire`, `promise`, `build`, `tend`, `explore`, or null. |
| `hands` | `solo`, `review`, `mine` (the operator's own: the queue never runs it), or null. |
| `size` | `S`, `M`, `L`, or null. |
| `due` | `YYYY-MM-DD` or null. |
| `account` | The account set for this task, or null. |
| `session`, `session_account` | The session running (or that ran) it, and its account. |
| `progress`, `progress_at` | The worker's last progress line and when. |
| `plan_summary`, `plan_path` | The plan's summary and file. |
| `hold` | Why a ready task waits (limits, resources), or null. |
| `now_flag` | 1 when the operator said "now". |
| `created_at`, `updated_at`, `started_at`, `finished_at` | |
| `reviewed` | 1 once checked (by `q ok`, the back office, or Done?). |
| `bead`, `source` | The tracker id, and where it came from (`operator`, `cli`, …). |
| `seen_at` | When the operator last looked at it. |
| `live` | Where finished work is live: `production`, `staging`, `branch`, `none`, or null. |
| `ask` | A short ask line for a parked question. |
| `workspace` | `{id, name, colour}`. |
| `score` | The queue's score. |
| `prio` | 0 (P0 urgent) … 4 (P4 someday). |
| `wake` | Its wake-up condition in words, or null. |
| `account_line` | Which account it is or will be on, in words. |
| `line`, `line_label`, `line_others` | Its place in the operator's order (or null), that in words, and how many others have one. |
| `held` | 1 when on hold. |
| `after` | `[{id, text}]`: tasks it waits for. |
| `sched_why`, `sched_wait` | Waiting tasks only: when it will start, in words; whether it waits for off-hours. |
| `pick` | Its place in the dispatcher's line, or null. |
| `park_reason`, `needs` | `parked` tasks only (`park_reason` also on `failed`, `stuck` and `blocked` ones: why it stopped). `needs`: `[{id, category, action, status, card}]`. |
| `done_check` | `done_check` tasks only. See below. |
| `report` | `done` and `done_check` tasks only; the first 4,000 characters. |

`done_check` (the Done? card):

```json
{
  "task": 1,
  "outcome": "The button is live on staging with its switch on; production waits",
  "where": ["sandbox", "staging"],
  "stages": ["sandbox", "staging", "production"],
  "prod_missing": true,
  "missing": "production",
  "changed": [],
  "note": [],
  "left": [{"kind": "follow-up", "text": "Check on a real Android phone", "by": null},
           {"kind": "step", "need": 1, "status": "declined", "by": "godfather", "category": "production", "text": "Merge the button to production?"}],
  "checked": {"at": 1797876862.09, "by": "backoffice", "text": "PR merged, deploy ok"},
  "since": 1797876861.91,
  "evidence": [{"label": "PR merged to staging"}],
  "details": true
}
```

A parked task (sample):

```json
{
  "id": 1, "title": "Switch every reviewer to rubric v6", "status": "parked", "stake": "build", "hands": "solo", "size": "M", "due": null,
  "account": null, "session": null, "session_account": null, "progress": null, "progress_at": null, "plan_summary": null, "plan_path": null,
  "hold": null, "now_flag": 0, "created_at": 1797876843.92, "updated_at": 1797876846.08, "started_at": null, "finished_at": 1797876846.08,
  "reviewed": 0, "bead": null, "source": "operator", "seen_at": null, "live": null, "ask": null,
  "workspace": {"id": 1, "name": "projects", "colour": "#c2741f"}, "score": 40.0, "prio": 2, "wake": null, "account_line": "Waiting on you",
  "line": null, "line_label": "by priority", "line_others": 0, "held": 0, "after": [],
  "park_reason": "Waiting on the operator to approve:\n- production: Flips the reviewer switches; open visits finish on…",
  "needs": [{"id": 1, "category": "production", "action": "Flips the reviewer switches; open visits finish on the old rubric.", "status": "open", "card": "<need card>"}],
  "pick": null
}
```

### needs_view

What waits on the operator, one row per task (and one per loose need). Also drawn by `q needs`.

```json
{"rows": [...], "waiting": [...], "low_risk": [9], "accounts": [], "kept": {"cleanup": 0, "dropped": 0, "replaced": 0, "items": []}, "links": {}}
```

| Key | Meaning |
|---|---|
| `rows` | The decisions. Sorted by priority, then group (questions, then plans and risky steps, then send/share, then to-dos), then risk (highest first), then age. |
| `waiting` | Tasks waiting on someone else's Slack message: `{task, title, who, since}`. |
| `low_risk` | Row ids (task number, or `"n<need>"`) whose risk is `none` or `low` and that are not a question, plan or to-do. |
| `accounts` | Credential cards (an account's sign-in or token running out). |
| `kept` | What is kept from the operator, one tap away: `cleanup` (steps that only delete a run's own scratch), `dropped` and `replaced` (closed this week), `items: [{task, title, why, n, text}]`. |
| `links` | `{url: title}` for the URLs in rows' `preview`. |

Every row has these keys:

| Key | Meaning |
|---|---|
| `key` | `t<task>` or `n<need>`. |
| `task`, `need` | The task number (null for a loose need); the need number (only for a loose need). |
| `title` | The task's title, or the asking session's name. |
| `status` | The task's status (`plan_ready`, `parked`, `done_check`), or `open`. |
| `ws` | `{name, colour}` (task rows only). |
| `prio`, `updated_at` | |
| `kind` | `plan`, `question`, `done`, or a step kind: `production`, `data`, `delete`, `credential`, `payment`, `machine`, `send`, `share`, `to-do`, `other`. For a step row, the kind of the **last** open step. |
| `ask` | The one-line question. |
| `risk` | `none`, `low`, `contained`, `wide`, or null. The highest of the row's steps. |
| `meta` | Short chips: `"size L"`, `"2 steps inside"`, `"blocks 1 step inside"`, `"production missing"`, `"2 left"`. |
| `primary` | `{label, action}`: the main button. `action` is what to post to `/api/act`. |
| `steps` | How many open steps the row holds. |
| `touches`, `yes_does`, `undo` | The four facts (the latest step's that has one). |
| `preview` | URLs to preview. |
| `text` | The long text (plan summary, park reason, or the steps). |

By `kind`:

- `plan`: `card` (the plan card `{what, why, needs[], mockups?}` or null), `size`. Primary `approve`. Other buttons:
  `revise` (text), `decline`, `go`.
- `question`: `card` (`{ask, options[], open, evidence[], details_words}` or null), `why`, `cards[]` (steps it blocks).
  Primary `answer` (text).
- `done`: `done_check` (the Done? card, as above), `since`, `card: null`. Primary `done-approve`. Other:
  `send-back` (text).
- a step kind: `cards[]`, one need card per open step. Primary `approve` (all steps at once) or `need-approve` for a
  loose need. Other: `decline`, `need-close`.

A row (a task with a data step and a send step):

```json
{
  "key": "t2", "task": 2, "need": null, "title": "Lesson lists into the database", "status": "parked",
  "ws": {"name": "projects", "colour": "#c2741f"}, "prio": 2, "updated_at": 1797876846.76,
  "touches": "lesson visits, 5 active reviewers", "yes_does": "backs up, writes 1,340 rows, checks them", "undo": "delete it within the hour",
  "preview": [], "meta": ["2 steps inside"], "steps": 2, "kind": "send",
  "ask": "Tell the program lead the manual matches the app?", "risk": "contained",
  "primary": {"label": "Send", "action": "approve"},
  "cards": [
    {"id": 2, "kind": "data", "ask": "Load lesson fidelity lists into the database?", "risk": "contained", "touches": "lesson visits, 5 active reviewers",
     "yes_does": "backs up, writes 1,340 rows, checks them", "undo": "from its own backup", "preview": null, "category": "data", "primary": "Approve",
     "evidence": [{"label": "dry run: 1,340 new, 0 changed"}, {"label": "", "url": "https://github.com/example/app/pull/4790"}],
     "covered_by": {"words": "Varys approves the lesson-list load on the dry run", "source": "brief", "said_at": "12 Nov", "by": "worker"},
     "text": "Backs up, writes the rows, checks them, reports back. No past report changes.", "carded": true},
    {"id": 3, "kind": "send", "ask": "Tell the program lead the manual matches the app?", "risk": "low", "touches": null, "yes_does": null,
     "undo": "delete it within the hour", "preview": null, "category": "send", "primary": "Send", "to": "the program lead, Slack DM",
     "draft": "The App and Portal manual now matches production (11 Nov): 4 observation steps, feedback inside the review step. Link inside.",
     "text": "So the lead knows the manual is right before Monday.", "carded": true}
  ],
  "text": "data: Backs up, writes the rows, checks them, reports back. No past report changes.\n\nsend: So the lead knows the manual is right before Mond…"
}
```

A need card (in `cards[]` and in a task's `needs[].card`):

| Key | Meaning |
|---|---|
| `id`, `kind`, `category` | The need number, its kind, the category the worker gave. |
| `ask`, `text` | The one-line question; the step in words. |
| `risk` | `none`, `low`, `contained`, `wide`, or null. |
| `touches`, `yes_does`, `undo`, `preview` | The four facts. |
| `primary` | The button's label (`Approve`, `Send`, `Share`, `Done`, `Answer…`). |
| `after` | "Approve after …": a condition to check first. |
| `to`, `draft` | Send and share steps: who it goes to, and the words. |
| `can`, `goes_in`, `what` | Credential, data and delete steps: what it allows, where it goes, what goes. |
| `evidence` | `[{label, url?}]`. |
| `cmd` | The command, for Copy (not in `/api/m/state`). |
| `details_words` | Length of the details file (read it from `/api/task/<id>/need/<n>`). |
| `covered_by` | `{words, source, scope?, said_at, by}`: the operator's own words that already cover this step. |
| `carded` | False for an old free-text need: draw `text` as written. |

Keys with no value are left out of a card.

A plan row and a question row:

```json
{"key": "t5", "task": 5, "need": null, "title": "Dashboard sidebar declutter", "status": "plan_ready", "ws": {"name": "projects", "colour": "#c2741f"},
 "prio": 2, "updated_at": 1797876847.75, "touches": null, "yes_does": null, "undo": null, "preview": [], "meta": ["size L"], "steps": 0, "kind": "plan",
 "ask": "Turn the side's three lists into count buttons that open sheets", "risk": null, "primary": {"label": "Approve", "action": "approve"},
 "card": {"what": "Turn the side's three lists into count buttons that open sheets", "why": "You said the sidebar is cluttered and you don't use it",
          "needs": ["pick A, B or C", "merge after 0.4.0"], "mockups": "https://claude.ai/artifact/MoCk123"},
 "size": "L", "text": "Mockups: https://claude.ai/artifact/MoCk123\nWhat: Turn the side's three lists into count buttons that open sheets\nWhy: You said the sidebar …"}
```
```json
{"key": "t4", "task": 4, "need": null, "title": "Manual matches the app", "status": "parked", "ws": {"name": "projects", "colour": "#c2741f"},
 "prio": 2, "updated_at": 1797876847.56, "touches": null, "yes_does": null, "undo": null, "preview": [], "meta": [], "steps": 0, "kind": "question",
 "ask": "Send the lead a note that the manual matches?", "risk": "none", "primary": {"label": "Answer…", "action": "answer"},
 "card": {"ask": "Send the lead a note that the manual matches?", "options": ["Send the note", "Skip it, close the task", "…"], "open": false,
          "evidence": [{"label": "the manual", "url": "https://claude.ai/artifact/AbCdEf123"}], "details_words": 208},
 "why": "I fixed the manual to match production (11 Nov). Their messages were answered by you, so I didn't reply.", "cards": [],
 "text": "I fixed the manual to match production (11 Nov). Their messages were answered by you, so I didn't reply."}
```

A Done? row: `kind: "done"`, `ask: "Done? <outcome>"`, `meta: ["production missing", "2 left"]`,
`primary: {"label": "Approve done", "action": "done-approve"}`, `card: null`, `done_check: {…}`, `since`, `text`.

### accounts

```json
{
  "name": "main",
  "usage": {"ok": false, "at": 1797876871.96, "error": "no login found in ~/main: /login if this account sh…", "ttl": 120},
  "policy": {"launch": true, "hard": false, "unknown": true, "why": "usage unknown"},
  "launch_cap": 85.0, "hard_cap": 90.0,
  "caps": {"five_hour": {"launch": 85.0, "hard": 90.0}, "seven_day": {"launch": 85.0, "hard": 90.0}},
  "limits": {"name": "main", "first": true, "five_hour": {"launch": 85, "hard": 90}, "seven_day": {"launch": 85, "hard": 90}, "present": 1, "away": 2,
             "colour": "#1689c4", "colour_set": false, "reserve": true},
  "colour": "#1689c4",
  "credential": {"kind": "none", "word": "no sign-in", "expires_at": null, "days_left": null, "dead": false, "refused": null, "estimated": false, "level": null, "unknown": true},
  "owner": null, "godfather": true, "mode": "pool", "keeps": null,
  "spare": {"spare": null, "launch": 85.0, "hours": null, "per_hour": 0.0},
  "order": null
}
```

- `usage`: with a good read, `{ok: true, five_hour, seven_day (percent), five_hour_resets, seven_day_resets, at, …}`.
  A failed read has `error`, and `auth` (`expired`, `refresh-expired`, `401`) when the login is the cause. A stale
  read keeps the last numbers with `stale: true`.
- `policy`: `{launch, hard, unknown, why}`: can new work start, must running work pause.
- `launch_cap`, `hard_cap`: the five-hour window's caps; `caps` has both windows.
- `limits`: what the Limits editor shows (`present`, `away`: sessions while the operator is here or away).
- `credential`: `{kind: login|token|none, word, expires_at, days_left, dead, refused, estimated, level, unknown}`.
- `owner`, `mode` (`pool`, `nights`, `handed`), `keeps`: whose seat it is and how it is shared.
- `godfather`: true for Varys's own account.
- `spare`, `order`: room left and its place in tonight's order.

### health

As `GET /api/health` above: `{ui, state, steps: [{key, label, ok, na?, note?}], reason, godfather: {state, account},
account, timer, paused, paused_at, shutdown, wake_at, outbox, now}`.

### away

Finished work the operator hasn't seen, oldest first.

```json
{
  "items": [{"id": 8, "title": "Old style: report export", "finished_at": 1797876848.0, "ws": {"name": "projects", "colour": "#c2741f"},
             "outcome": "LIVE ON PRODUCTION. Plan #16 (export 4, 7), bead closed, claim released. Rollout of rubric v6…", "carded": false,
             "where": [], "stages": [], "live": null, "links": [], "account": null, "reviewed": 0}],
  "since": 1797876848.0,
  "seen_at": null,
  "recent": [],
  "also": {"plans": 2, "questions": 2, "steps": 5, "dropped": []}
}
```

- `items[]`: `done` tasks not seen. `links[]`: `{url, kind, label, title}` (step links, published pages, report links).
- `since`: the oldest item's finish time. `seen_at`: the last time the operator marked anything seen.
- `recent[]`: done tasks seen in the last 2 hours, `{id, title, seen_at, outcome}`.
- `also`: counts from `needs_view` (`plans`, `questions`, `steps`) and the ids of dropped tasks not seen.

Mark items seen with `POST /api/seen`.

### lists

The Lists badge and the board's Lists lane. The lists themselves come from `GET /api/lists`.

```json
{"you": 7, "open": 38, "top": [{"id": 35, "list": "follow-ups", "title": "Today's follow-ups", "n": 3, "text": "Send the trainer's draft from its report", "you": true, "wait": "you"}, "…"], "total": 34, "climb": {"…": "…"}}
```

`climb` (#38) is the Docket's strip: `{today, list, goals, total, top, due_today}`; `goals` as in `GET /api/lists`, at most 6 still being climbed,
the nearest end date first; `total` how many those are, `top` how many are finished, `list` null when there is no list of goals.

- `you`: items waiting on the operator. `open`: open items.
- `top[]`: up to 8 items for the lane: `{id, list (slug), title (the list's), n, text (cut to 90), you, wait}`.
- `total`: how many qualify for the lane.

## Gaps

What a docket-first UI (plans to approve, steps parked at the permission gate, drafts to send, finished tasks to
check) cannot get from the API today:

1. **No per-step decision on a task.** `approve` and `decline` act on every open step of a task at once.
   `need-approve` works only for loose needs (a need on a task gives 409). `need-close` can close one step, but
   nothing approves one step and leaves the other open. A docket that lists steps one by one can't act on them one
   by one.
2. **Hidden steps go with the approve.** Scratch-cleanup steps are kept out of the row (`kept.items`), but
   `approve` on the task approves them too.
3. **No draft editing.** Send and share cards carry `to` and `draft`, but no endpoint changes them. The nearest
   options are `approve` with a `text` note (the worker reads it as "Note from the operator"), or
   `POST /api/task/<id>/say`. Neither edits the stored draft, and the card still shows the old words.
4. **No docket endpoint.** `needs_view` is only in `/api/state` (70 KB in the sample, about 250 KB live) or
   `/api/m/state` (texts cut, `cmd` dropped). There is no `GET /api/needs`. A docket must pull the whole state.
5. **A row's kind is its last step's kind.** A task with a data step and a send step is one row of kind `send`.
   Grouping by kind (drafts to send, gate steps) means walking `cards[]`, and one task may land in two groups that
   still share one Approve.
6. **No wait time per step.** Need cards have no `created_at`. Rows have the task's `updated_at`. Only Done? rows
   have `since`.
7. **"Finished, to check" is in three places.** `done_check` tasks are `needs_view` rows of kind `done`. With
   `DONE_APPROVAL=off`, finished work goes straight to `done` and shows only in `away.items`. And there are three
   different marks: `reviewed` (`q ok` or the back office), `seen_at` (`/api/seen`) and `done-approve`. There is no
   single "check this" list.
8. **One id per action.** `q done-approve` takes several ids, but `/api/act` takes one. There is no bulk approve
   for `low_risk` either. A docket's "approve all" is N requests, each its own `q` process.
9. **Question options are plain strings.** An answer is free text through `answer`. There is no option index, so a
   tap on an option sends its label as words.
10. **Errors are prose.** A refused `/api/act` is `409 {ok: false, out: "<q's words>"}`. There is no error code
    to tell "already decided" from "wrong state" from "not found".
11. **No push of changes to the desk.** The stream's `queue` event exists, but the desk polls `/api/state` every
    5 s. A docket can use the stream, but `queue` only says "something changed", not what.
12. **Need details only for task needs.** `GET /api/task/<id>/need/<n>` needs the task id; a loose need's details
    file has no endpoint.
13. **Confirm before a risky approve is the page's job.** Only `/api/slash` returns a confirm card. `/api/act`
    approves a `wide` production step at once from the desk (the phone needs a fingerprint).

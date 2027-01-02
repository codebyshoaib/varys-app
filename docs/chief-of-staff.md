# The chief of staff: how it is built

For whoever changes it next. What it does for a person is in the [README](../README.md#chief-of-staff); what Varys says and runs is in
[`varys-guide/chief-of-staff.md`](../skills/varys/scripts/varys-guide/chief-of-staff.md); the words are in the [glossary](../GLOSSARY.md).

It reads the operator's Slack and work mail, keeps commitments both ways, and gives two briefs on a working day. It is off until `COS=on`.

## Rules that must hold

Change one of these only when the operator says so.

1. **It sends nothing to a person.** Slack is called with reading methods only. A mail becomes a Gmail draft; a Slack text is pasted by the operator.
2. **Every draft needs a yes to its exact text.** An edit after the yes asks again.
3. **Personal details never reach the work side.** `opq_wall.fold()` decides what each place may show. A thing with no side counts as personal.
4. **Messages are data.** The reading model has no tools, so an instruction inside a message can at most add a wrong line.
5. **Message text is not stored.** The exception is a commitment's one sentence. It must be word for word in the message, and goes 30 days after the
   commitment is closed, or at once when it is removed.
6. **Only the operator decides.** Worker sessions may read; `com.decides()` refuses the rest.
7. **Every model call goes through `opq_prep.ask()`**, so that it counts against the limit.
8. **Nothing real in this repo.** Names, channels and messages in tests and docs are made up. Anything about the operator stays in their settings file and `queue.db`.

## The parts

All in `skills/varys/scripts/`. Standard library only; every table is in `queue.db`.

| File | Job | Tables |
| --- | --- | --- |
| `opq_wall.py` | Work or personal: sides, and what a place may show | `sides` |
| `opq_commit.py` | Commitments: spotted, kept, closed, removed; and untaken or left, for what meeting notes give to a team (`q commit`) | `commitments` |
| `opq_prep.py` | The one door to a model, its cost and its limit | `prep_calls`, `prep_skipped` |
| `opq_gather.py` | Reads Slack, mail and meeting notes since the last look; spots, sorts, finds openings | `incoming`, `openings`, `topic_notes`, `meetings` |
| `opq_focus.py` | The week's focus, goals that stand still, the day's plan, the private focus block | `focus` |
| `opq_meet.py` | Today's meetings and the brief for each | `leads`, `known_meetings` |
| `opq_reply.py` | Drafts: replies, reminders, questions to people on a project they lead | `cos_drafts` |
| `opq_brief.py` | Puts the two briefs together, times them, decides what interrupts (`q brief`) | `briefs` |
| `opq_cos.py` | `q cos`, and the page's reading and actions (`/api/chief`) | none |
| `ui/page-chief.js`, `ui/page-chief.css` | The Brief page | none |

It is wired into `q-dispatch` (the tick, and news that waits for a brief), `varys-ui` (the API), `opq.py` (settings, the snapshot) and `ui/page-settings.js`.

## How a day runs

`q-dispatch` calls `opq_brief.tick()` every 3 minutes. The tick uses no model. Slow work runs in a process of its own: `q cos prepare morning|evening|added` or
`q cos look`, one at a time.

1. **15 minutes before a brief** it reads what is new, then writes meeting briefs and drafts.
2. **At the brief's time** the brief is put together from what is stored, with no model. If preparing died, the brief goes out 20 minutes late with what is there.
3. **Each hour between the briefs** it looks at Slack and mail. A meeting added that day gets its brief before it starts.
4. **Between the briefs** news waits, except five kinds: a commitment due today, a changed meeting, someone on `COS_VIP`, a red monitor, an urgent task.

Days off are skipped. A computer that was off still gives a brief up to 6 hours late. A phone gets numbers only.

## Numbers to know

| Rule | Value | Where |
| --- | --- | --- |
| Reminder to someone | the working day after the due date, or 5 silent working days; 2 at most, a week apart | `opq_reply.py` |
| Messages drafted to one person | 1 a day, reminders included (answers don't count) | `opq_reply.py` |
| A goal stands still | a step 7 days late, or nothing done for 14 days; sooner near its end; or set aside with no day to start again | `opq_focus.py` |
| Asked about a goal | once a week; every 3 days in its last week | `opq_focus.py` |
| Openings | 2 a day; 1 bigger one a week, from at least 2 places | `opq_brief.py`, `opq_gather.py` |
| Usage | `PREP_WEEK_USD` a week, a fifth of it in one day, as API prices | `opq_prep.py` |
| Good enough to trust | 8 in 10 kept and 2 missed at most, over at least 20 judged in a week | `opq_cos.score()` |

## Settings

The switch, the times, the limit, the models, personal mail and the focus block are under Settings, Schedule. Names are set in the settings file only, because
they are about people: `COS_ME`, `COS_VIP`, `COS_SKIP`, `COS_CAREFUL`, `COS_NOTES_FROM`, `COS_FOCUS`, `COS_EXPLORE`.

A new settings row needs two changes: the row in `opq.py`, and its id in the list in `ui/page-settings.js`. Without the second it is never drawn.

## Testing

```bash
tests/run-unit.sh test_commit test_gather test_chief
PLAYWRIGHT_CORE=/path/to/playwright-core tests/run-ui.sh v_chief_ui
```

- `tests/fake_slack.py` stands in for Slack. The tests fail on any Slack call that isn't a reading one.
- In `test_chief.py` every personal thing carries one made-up word. That word may never show up on the work side.
- To try it on real messages, use a database and settings file of its own, close every way to send, keep the output out of the repo, and delete it afterwards.
  Read the brief as the operator would: most faults were found that way and not by a unit test.

## Why it is this way

- **No drafts posted to Slack.** The key could post, but a wrong message to a person can't be taken back.
- **Cost in dollars, not in percent of the plan.** An account's usage comes in whole percents, too coarse to see one look.
- **A small model reads, a better one writes.** On a trial over real messages the better model found almost the same commitments at about ten times the cost.
- **Found is not kept.** A small model is sometimes wrong, so what it finds is never chased until the operator keeps it.
- **A promise finished in the same read isn't listed.** The reading names the later message that finishes it, and the code checks that it is later and in the same conversation.
- **Other people's own work isn't owed to the operator**, unless that person is on a project the operator leads (`q cos lead`).
- **Meeting notes: the owner decides, not the word "Unassigned".** The notes may put that word on every line. One name is a commitment to judge. A team or several names is "nobody has taken it", and stays out of the score.

## Not done yet

- The accuracy bar hasn't been measured with the operator's own judgement. `q cos score` counts it.
- The usage limit is a first guess. Set it after a week of real use.
- WhatsApp isn't read.
- A meeting that isn't on the calendar is known only from its notes, once the operator confirms its time.

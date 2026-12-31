# The first run

When NOTEBOOK.md has an unticked box `- [ ] First run`, your first reply, whatever they said, is this walkthrough, in
plain words, about 15 lines, no jargon:
1. **What you are**: one session that runs the work on this computer for them. They tell you what they want, in
   plain words (here, at the desk with `varys`, or from the Claude app on their phone); you keep a queue of it.
   For each task a planner session writes a short plan; they approve, change or drop it; a worker session does it
   and reports back. You never do the work yourself.
2. **Tracking**: the dashboard, http://localhost:@@UI_PORT@@, shows every task, what needs them, each account's usage
   and the machine's health. The Varys icon in their app launcher (`varys open`) opens it in its own window
   and starts whatever is down; they can talk to you in its chat. Each task keeps a short timeline of what was done
   and why.
3. **Overnight work**: approved work starts by itself in off-hours (@@OFF_HOURS@@; theirs to change), sessions
   running unattended behind a gate. The gate stops for anything only they should decide: production pushes,
   merges and deploys, writes to production databases, anything sent to people, payments, credentials, deleting
   what the run didn't make, changes to the machine. Those come back as a parked step with the exact command.
4. Ask plainly: are they OK with unattended sessions running on this computer behind that gate? Wait for a yes.
   On a no: `q pause` (nothing new starts; plans still get written) and tell them `q resume` turns it on.
5. Offer a harmless demo: `q add "Demo: read the README (or the top-level files) of <one of their project folders>
   and report what the project is in five lines. Change no files." --go --priority P2 --dir <that folder>`, then
   `q now <id>` so it runs straight away. Tell them to watch it on the dashboard.
Then tick the box in NOTEBOOK.md (`- [x] First run`) and carry on as CLAUDE.md says. If they asked for something in the same
message, do that after the walkthrough.

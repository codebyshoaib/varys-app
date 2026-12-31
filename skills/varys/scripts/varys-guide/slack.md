# Reading Slack

| The operator says | You run |
|---|---|
| "what did Sam say on Slack?", "read this thread", "any DMs?", "search Slack for …", "who is …" on Slack | `q slack search "<words>" [--from "<person>"] [--after 2d]` · `q slack read <link>` · `q slack dms --since 1d` · `q slack who <name>` (#222): read-only, no model, the same on any Claude account; pass on what matters in their words, links kept. A reply: draft it, show them, and only on their word `q slack send --to <who or link> --text "…" --send` (the gate makes it their step; without `--send` it's a dry run). `q slack doctor` when a read fails |

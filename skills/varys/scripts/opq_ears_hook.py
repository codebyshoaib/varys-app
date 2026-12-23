"""opq_ears_hook — the listening session's one hook (#36, opq_dictate): UserPromptSubmit.

  python3 -I opq_ears_hook.py <folder>

Claude Code hands it what was dictated. It writes the words to a file of their own in <folder> (opq_dictate reads the file
and deletes it) and blocks the prompt, so the words never reach a model from that session. It blocks whatever happens:
exit 2 blocks too. Standard library only, and nothing of Varys's is imported.
"""
import json
import os
import sys
import time


def main() -> int:
    try:
        text = str(json.load(sys.stdin).get("prompt") or "")
        folder = sys.argv[1]
        name = f"{time.time_ns()}"
        fd = os.open(os.path.join(folder, name + ".part"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(os.path.join(folder, name + ".part"), os.path.join(folder, name + ".heard"))
        print(json.dumps({"decision": "block", "reason": "heard", "suppressOutput": True}))
        return 0
    except Exception as e:  # noqa: BLE001 — a hook that breaks still blocks
        print(f"not saved: {type(e).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

"""One scheduled check of the Studio queues in a refreshed checkout."""

import fcntl
import json
import time
from pathlib import Path

from sca.runner import inspect_queues


def tick(folder, probe, now):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (folder / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"status": "busy"}
        path = folder / "watch.json"
        state = json.loads(path.read_text()) if path.exists() else {}
        if now < state.get("next", 0):
            return {"status": "backoff", "next": state["next"]}
        try:
            report = probe()
        except (OSError, ValueError, KeyError) as exc:
            failures = state.get("failures", 0) + 1
            state.update(
                status="error",
                failures=failures,
                next=now + 900 * 2 ** min(failures - 1, 4),
                alert=f"{type(exc).__name__}: check the checkout and queue files",
            )
        else:
            pending = {}
            for queue, items in report["queues"].items():
                for item in items:
                    key = json.dumps([queue, item], sort_keys=True)
                    pending[key] = state.get("pending", {}).get(key, now)
            stalled = [key for key, start in pending.items() if now - start >= 3600]
            state = {
                "status": "ok",
                "next": now + 900,
                "pending": pending,
                "counts": report["counts"],
            }
            if stalled:
                state.update(
                    alert="Queue unchanged for an hour. Check the scheduled runner and open mac-studio PRs.",
                    stalled=stalled,
                )
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2))
        tmp.replace(path)
        return state


def probe():
    for name in ("state", "queue", "recap-queue"):
        if not Path(f"pilot/{name}.json").is_file():
            raise ValueError("Missing queue input")
    return inspect_queues()


if __name__ == "__main__":
    result = tick(Path.home() / ".sca" / "studio-watch", probe, int(time.time()))
    print(json.dumps(result))
    raise SystemExit(int("alert" in result))

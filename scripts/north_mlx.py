"""Run in the isolated MLX environment with an offline model."""

import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

os.environ["HF_HUB_OFFLINE"] = "1"
from mlx_lm import generate, load


def main():
    os.umask(0o077)
    base = Path.home() / "South County Agenda Archive/nightly/north"
    folder = base / "drafts"
    folder.mkdir(exist_ok=True, mode=0o700)
    model = None
    count = 0
    for task in json.loads((base / "jobs.json").read_text()):
        target = folder / (task["key"] + ".json")
        if target.exists():
            continue
        if model is None:
            model, tok = load(str(Path.home() / ".sca/local-ai/model"))
        prompt = tok.apply_chat_template(
            [
                {"role": "system", "content": task["prompt"]},
                {"role": "user", "content": json.dumps(task["input"])},
            ],
            tokenize=False,
            add_generation_prompt=True,
        )
        summary = generate(
            model, tok, prompt=prompt, max_tokens=70, verbose=False
        ).strip()
        with NamedTemporaryFile(mode="w", dir=folder, delete=False) as out:
            json.dump(summary, out)
        Path(out.name).replace(target)
        count += 1
        if count >= int(sys.argv[1]):
            break
    print(count, "new drafts")


if __name__ == "__main__":
    main()

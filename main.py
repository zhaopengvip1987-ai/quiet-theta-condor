"""Sandbox entrypoint: copy PREDICTED.json to /output/PREDICTED.json.

The live bot (bot.py) runs on the entrant's own machine; nothing else
written here is scored.
"""
import shutil
from pathlib import Path


def main():
    src = Path("/bot/PREDICTED.json")
    if not src.exists():
        src = Path(__file__).with_name("PREDICTED.json")
    out = Path("/output")
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, out / "PREDICTED.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

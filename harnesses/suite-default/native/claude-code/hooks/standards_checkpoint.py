#!/usr/bin/env python3
"""Supply the same standards routing reminder before Claude Code processes a user turn."""

import json
import sys
from pathlib import Path


def main():
    try:
        event = json.load(sys.stdin.buffer)
        if not isinstance(event, dict) or event.get("hook_event_name") != "UserPromptSubmit":
            return
        context = Path(__file__).with_suffix(".txt").read_text(encoding="utf-8").strip()
    except (OSError, ValueError, RecursionError):
        return
    if context:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}}))


if __name__ == "__main__":
    main()

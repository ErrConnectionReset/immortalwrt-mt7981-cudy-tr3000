#!/usr/bin/env python3
"""Keep Watchcat settings while adding a child page to its modern LuCI menu."""

import json
import sys
from pathlib import Path


def prepare(path):
    menu = json.loads(path.read_text(encoding="utf-8"))
    route = "admin/services/watchcat"
    parent = menu.get(route, {})
    action = parent.get("action", {})
    settings = menu.get(f"{route}/config")
    if action == {"type": "firstchild"} and settings and settings.get("action") == {
        "type": "view", "path": "watchcat"
    }:
        return True
    if action != {"type": "view", "path": "watchcat"} or settings is not None:
        return False
    settings = dict(parent)
    settings.update(title="Settings", order=10)
    menu[f"{route}/config"] = settings
    parent["action"] = {"type": "firstchild"}
    path.write_text(json.dumps(menu, ensure_ascii=False, indent=4) + "\n",
                    encoding="utf-8", newline="\n")
    return True


if __name__ == "__main__":
    try:
        if not prepare(Path(sys.argv[1])):
            print("WARNING: unknown Watchcat menu layout; service enhancement skipped")
            sys.exit(2)
    except (OSError, ValueError, TypeError, AttributeError) as error:
        print(f"ERROR: cannot prepare Watchcat menu: {error}", file=sys.stderr)
        sys.exit(1)

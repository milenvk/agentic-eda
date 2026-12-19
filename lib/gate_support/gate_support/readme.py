"""A chapter's README held against its `demos.sh`: every command of the demo typed by the script.

The demo's commands are the `sh` blocks of the README's "Terminal 1" section and of every
section headed "Act". A command is found in the script when a whole line of the script is the
command, once both are normalized: a line ending in a backslash joined to the next, spaces
collapsed, a trailing `&` dropped, and the script's `"${compose[@]}"` (the chapter's project and
compose file prepended) read as `docker compose`. A command the script types otherwise is named
with its reason, and such a name must still be a command of the README.
"""

import re

DEMO_SECTION = re.compile(r"^#{2,3} (Act \d|Terminal 1)")
ANY_SECTION = re.compile(r"^#{2,3} ")
COMPOSE = '"${compose[@]}"'


def _joined(lines: list[str]) -> list[str]:
    """The lines with each continuation joined, and the spaces of each collapsed."""
    joined, pending = [], ""
    for line in lines:
        if line.rstrip().endswith("\\"):
            pending += line.rstrip()[:-1] + " "
            continue
        joined.append(" ".join((pending + line).split()))
        pending = ""
    return [line for line in joined if line]


def demo_commands(readme: str) -> list[str]:
    """The commands of the README's demo, in order."""
    commands, in_demo, block = [], False, None
    for line in readme.splitlines():
        if block is not None:
            if line.strip() == "```":
                commands.extend(_joined(block))
                block = None
            else:
                block.append(line)
        elif ANY_SECTION.match(line):
            in_demo = bool(DEMO_SECTION.match(line))
        elif in_demo and line.strip() == "```sh":
            block = []
    return commands


def missing(readme: str, script: str, adapted: dict[str, str]) -> list[str]:
    """The README's demo commands the script does not type, apart from those adapted with a
    reason; and any adapted command the README no longer holds."""
    typed = {
        line.replace(COMPOSE, "docker compose").removesuffix("&").strip()
        for line in _joined(script.splitlines())
    }
    commands = demo_commands(readme)
    found = [c for c in commands if c not in adapted and c not in typed]
    found += [f"adapted, and absent from the README: {c}" for c in adapted if c not in commands]
    return found

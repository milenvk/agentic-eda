"""Prompts are configuration: versioned files, the version chosen by `PROMPT_VERSION`.

The files are in this package, beside this module, so they are installed with it and found
the same way from the source tree and from the installed copy. Every word of instruction is in
a file, and code passes values only. A line whose variables all render empty is left out, so a
sentence about something absent from many requests, such as the options already rejected, is
written in the file and absent from the prompt when there is none, and the blank lines around
it become one.
"""

import os
from importlib import resources
from string import Formatter


def text(name: str) -> str:
    """The text of a prompt file, at the version in use (`v1` where none is chosen)."""
    version = os.environ.get("PROMPT_VERSION", "v1")
    return resources.files(__package__).joinpath(f"{name}.{version}.md").read_text(encoding="utf-8")


def render(name: str, **variables: object) -> str:
    """A prompt file with its variables filled, leaving out each line whose variables all render
    empty. A variable of the file missing from `variables` raises, and so does one of
    `variables` written nowhere in the file, so a file and its caller cannot part."""
    written = text(name)
    unused = set(variables) - {field for _, field, _, _ in Formatter().parse(written) if field}
    if unused:
        raise ValueError(f"written nowhere in {name}: {', '.join(sorted(unused))}")
    lines = []
    for line in written.splitlines():
        fields = [field for _, field, _, _ in Formatter().parse(line) if field]
        if fields and all(str(variables[field]) == "" for field in fields):
            continue
        if not line.strip() and lines and not lines[-1].strip():
            continue  # a paragraph left out leaves one blank line between its neighbours
        lines.append(line.format(**variables))
    return "\n".join(lines) + "\n"

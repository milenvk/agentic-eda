"""Prompts are configuration: versioned files, the version chosen by `PROMPT_VERSION`.

The files are in this package, beside this module, so they are installed with it and found
the same way from the source tree and from the installed copy. Every word of instruction is in
a file, and code passes values only: the Front Desk's prompt has two variables, the day of the
turn's own message and the customer's full name, written in its last lines.
"""

import os
from importlib import resources
from string import Formatter


def text(name: str) -> str:
    """The text of a prompt file, at the version in use (`v1` where none is chosen)."""
    version = os.environ.get("PROMPT_VERSION", "v1")
    return resources.files(__package__).joinpath(f"{name}.{version}.md").read_text(encoding="utf-8")


def render(name: str, **variables: object) -> str:
    """A prompt file with its variables filled. A variable of the file missing from `variables`
    raises, and so does one of `variables` written nowhere in the file, so a file and its
    caller cannot part."""
    written = text(name)
    unused = set(variables) - {field for _, field, _, _ in Formatter().parse(written) if field}
    if unused:
        raise ValueError(f"written nowhere in {name}: {', '.join(sorted(unused))}")
    return written.format(**variables)

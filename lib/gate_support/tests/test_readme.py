"""The demo commands of a chapter's README, held against the chapter's `demos.sh`."""

from gate_support.readme import demo_commands, missing

README = """# Chapter

## Setup

```sh
cp .env.example .env
```

## The demo, in two terminals

### Terminal 1: start the system and watch

```sh
docker compose up -d --build
```

Then follow the conversation:

```sh
docker compose --profile demo \\
  logs -f demo planner
```

## Act 1: the first act

```sh
docker compose --profile demo up -d --build --force-recreate demo
```

## Act 2: the second act

```sh
docker compose kill planner
docker compose start planner
cat data/audit.log
```

## Shutting down

```sh
docker compose down
```
"""

SCRIPT = """#!/usr/bin/env bash
compose=(docker compose -p chNN-demos -f compose.demos.yaml)
"${compose[@]}" up -d --build
"${compose[@]}" --profile demo logs -f demo planner &
"${compose[@]}" --profile demo up -d --build \\
    --force-recreate demo
"${compose[@]}" kill planner
"${compose[@]}" start planner
"""


def test_the_demo_commands_are_those_of_terminal_1_and_of_every_act():
    assert demo_commands(README) == [
        "docker compose up -d --build",
        "docker compose --profile demo logs -f demo planner",
        "docker compose --profile demo up -d --build --force-recreate demo",
        "docker compose kill planner",
        "docker compose start planner",
        "cat data/audit.log",
    ]


def test_a_command_typed_by_the_script_is_found_whatever_its_line_breaks():
    adapted = {"cat data/audit.log": "the script reads its own audit directory"}
    assert missing(README, SCRIPT, adapted) == []


def test_a_command_of_the_readme_absent_from_the_script_is_found_out():
    assert missing(README, SCRIPT, {}) == ["cat data/audit.log"]


def test_a_script_line_longer_than_the_command_does_not_type_it():
    longer = SCRIPT.replace('"${compose[@]}" kill planner', '"${compose[@]}" kill planner audit')
    assert missing(README, longer, {"cat data/audit.log": "own directory"}) == [
        "docker compose kill planner"
    ]


def test_an_adapted_command_the_readme_no_longer_holds_is_found_out():
    adapted = {"cat data/audit.log": "its own directory", "docker compose ps": "gone"}
    assert missing(README, SCRIPT, adapted) == ["adapted, and absent from the README: docker compose ps"]

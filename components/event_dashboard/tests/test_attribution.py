"""Attribution: the origin line of each file derived from the sample, the licenses, and NOTICE."""

import hashlib
import re
from pathlib import Path

import pytest

DIRECTORY = Path(__file__).resolve().parents[1]
STATIC = DIRECTORY / "event_dashboard" / "static"
VENDORED = STATIC / "vendor" / "d3.v7.min.js"

ORIGIN = (
    "Modified from GoogleCloudPlatform/eventarc-samples "
    "(eventarc-agentic-workflows/services/log_events, Apache License 2.0) for this repository."
)

D3_VERSION = "7.9.0"
D3_SOURCE = "https://cdn.jsdelivr.net/npm/d3@7.9.0/dist/d3.min.js"


@pytest.mark.parametrize(
    "path, first_line",
    [
        (STATIC / "index.html", f"<!-- {ORIGIN} -->"),
        (STATIC / "graph.js", f"// {ORIGIN}"),
        (STATIC / "draw.js", f"// {ORIGIN}"),
        (DIRECTORY / "event_dashboard" / "app.py", f"# {ORIGIN}"),
    ],
    ids=["index.html", "graph.js", "draw.js", "app.py"],
)
def test_each_derived_file_opens_with_the_origin_line(path, first_line):
    assert path.read_text(encoding="utf-8").splitlines()[0] == first_line


def test_the_page_opens_with_the_origin_line_before_its_doctype():
    lines = (STATIC / "index.html").read_text(encoding="utf-8").splitlines()

    assert lines[1] == "<!DOCTYPE html>"


def test_the_directory_carries_the_apache_license():
    text = (DIRECTORY / "LICENSE").read_text(encoding="utf-8")

    assert "Apache License" in text
    assert "Version 2.0, January 2004" in text


def test_notice_records_the_origin():
    notice = (DIRECTORY / "NOTICE").read_text(encoding="utf-8")

    assert "GoogleCloudPlatform/eventarc-samples" in notice
    assert "eventarc-agentic-workflows/services/log_events" in notice
    assert "aa5796bed700e8b1c8c44ea1be79f213b9c26c29" in notice
    assert "Apache License 2.0" in notice


def test_notice_records_d3s_version_source_and_sha256_of_the_vendored_file():
    notice = (DIRECTORY / "NOTICE").read_text(encoding="utf-8")
    digest = hashlib.sha256(VENDORED.read_bytes()).hexdigest()

    assert re.search(rf"Version:\s+{re.escape(D3_VERSION)}$", notice, re.MULTILINE)
    assert re.search(rf"Source:\s+{re.escape(D3_SOURCE)}$", notice, re.MULTILINE)
    assert re.search(rf"SHA-256:\s+{digest}$", notice, re.MULTILINE)


def test_the_vendored_file_is_the_recorded_release():
    first_line = VENDORED.read_text(encoding="utf-8").splitlines()[0]

    assert first_line.startswith(f"// https://d3js.org v{D3_VERSION} ")


def test_d3s_isc_license_is_beside_it():
    text = (STATIC / "vendor" / "LICENSE-d3").read_text(encoding="utf-8")

    assert "Mike Bostock" in text
    assert "Permission to use, copy, modify, and/or distribute this software" in text

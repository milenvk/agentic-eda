"""Offline capture of LiteLLM's outgoing provider requests over a rubric's fixtures."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any

import litellm

from gate_support.model_judge import ask as ask_module, items, request, rubrics
from gate_support.model_judge.prices import JudgeRefused


def load_fixtures(rubric_name: str) -> list[items.Item]:
    """Load the case-free fixture items for `rubric_name`."""
    rubrics.get_rubric(rubric_name)
    target = resources.files("gate_support.model_judge").joinpath("fixtures", f"{rubric_name}.jsonl")
    lines = [line for line in target.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        raise JudgeRefused(f"rubric {rubric_name!r} has no fixture items")
    return [items.Item.model_validate_json(line) for line in lines]


def _specimen_answer(rubric_name: str, item: items.Item) -> dict[str, Any]:
    rubric = rubrics.get_rubric(rubric_name)
    specs = rubric.build_units(item)
    if not rubric.array_unit_prefix:
        return {
            spec.key: {"value": spec.choices[0], "evidence": ""}
            for spec in specs
        }
    payload: dict[str, Any] = {}
    array_rows = [
        {"key": spec.key, "value": spec.choices[0], "evidence": ""}
        for spec in specs
        if spec.key.startswith(rubric.array_unit_prefix)
    ]
    if array_rows:
        payload["units"] = array_rows
    for spec in specs:
        if not spec.key.startswith(rubric.array_unit_prefix):
            payload[spec.key] = {"value": spec.choices[0], "evidence": ""}
    return payload


def _capture_sync(rubric_name: str, chosen_model: str) -> str:
    fixture_items = load_fixtures(rubric_name)
    captured: list[dict[str, Any]] = []
    next_reply_payload: dict[str, Any] = {}

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            version_or_beta = {
                k.lower(): v
                for k, v in self.headers.items()
                if "version" in k.lower() or "beta" in k.lower()
            }
            captured.append(
                {
                    "method": self.command,
                    "path": self.path,
                    "headers": version_or_beta,
                    "body": json.loads(raw.decode("utf-8")),
                }
            )
            encoded = json.dumps(next_reply_payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    prefix = chosen_model.split("/", 1)[0] if "/" in chosen_model else ""
    if prefix not in ("anthropic", "openai"):
        raise JudgeRefused(
            f"offline freeze capture supports anthropic/* and openai/* routes, not {chosen_model!r}"
        )

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    base_var = "ANTHROPIC_API_BASE" if prefix == "anthropic" else "OPENAI_API_BASE"
    key_var = "ANTHROPIC_API_KEY" if prefix == "anthropic" else "OPENAI_API_KEY"
    base_url = f"http://127.0.0.1:{port}" if prefix == "anthropic" else f"http://127.0.0.1:{port}/v1"
    old_base = os.environ.get(base_var)
    old_key = os.environ.get(key_var)
    os.environ[base_var] = base_url
    os.environ[key_var] = "stand-in-freeze-capture"

    async def _run_all() -> None:
        nonlocal next_reply_payload
        litellm.module_level_aclient = None
        provider_model = chosen_model.split("/", 1)[-1]
        for fixture_item in fixture_items:
            call_data = request.request_of(rubric_name, fixture_item, model=chosen_model)
            dummy = _specimen_answer(rubric_name, fixture_item)
            if prefix == "anthropic":
                next_reply_payload = {
                    "id": "msg_freeze",
                    "type": "message",
                    "role": "assistant",
                    "model": provider_model,
                    "content": [{"type": "text", "text": json.dumps(dummy)}],
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {"input_tokens": 10, "output_tokens": 10},
                }
            else:
                next_reply_payload = {
                    "id": "chatcmpl_freeze",
                    "object": "chat.completion",
                    "created": 0,
                    "model": provider_model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": json.dumps(dummy)},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
                }
            await ask_module.ask(call_data)
        litellm.module_level_aclient = None

    try:
        asyncio.run(_run_all())
    finally:
        if old_base is None:
            os.environ.pop(base_var, None)
        else:
            os.environ[base_var] = old_base
        if old_key is None:
            os.environ.pop(key_var, None)
        else:
            os.environ[key_var] = old_key
        server.shutdown()
        server.server_close()

    if len(captured) != len(fixture_items):
        raise JudgeRefused(
            f"captured {len(captured)} requests for {len(fixture_items)} fixtures of {rubric_name!r}"
        )
    return items.sha256_of(captured)


def capture_freeze_sha256(rubric_name: str, *, model: str | None = None) -> str:
    """Capture LiteLLM's outgoing requests over `rubric_name`'s fixtures with no network."""
    chosen_model = request.configured_model(model)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _capture_sync(rubric_name, chosen_model)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_capture_sync, rubric_name, chosen_model).result()


def default_validation_dir() -> Path:
    """Package directory holding validation sets and `validated.json`."""
    return Path(__file__).with_name("validation")


def validated_entry(
    rubric_name: str, validation_dir: Path | None = None
) -> dict[str, Any] | None:
    """Return the recorded validation entry for `rubric_name`, or None before validation."""
    folder = default_validation_dir() if validation_dir is None else validation_dir
    target = folder / "validated.json"
    if not target.exists():
        return None
    payload = json.loads(target.read_text(encoding="utf-8"))
    return payload.get("rubrics", {}).get(rubric_name)


def record_validated(
    rubric_name: str, entry: dict[str, Any], validation_dir: Path | None = None
) -> Path:
    """Write or update `rubric_name`'s entry in `validated.json`."""
    folder = default_validation_dir() if validation_dir is None else validation_dir
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "validated.json"
    payload: dict[str, Any] = {"rubrics": {}}
    if target.exists():
        payload = json.loads(target.read_text(encoding="utf-8"))
        payload.setdefault("rubrics", {})
    payload["rubrics"][rubric_name] = entry
    target.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return target

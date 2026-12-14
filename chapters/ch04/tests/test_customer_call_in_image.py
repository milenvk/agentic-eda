import sys

sys.path.insert(0, "/chapter")

import customer  # noqa: E402


async def test_the_customers_model_call_with_its_two_tools_runs_in_the_chapters_image(monkeypatch):
    """LiteLLM's own call, with the two tools, answered by LiteLLM's stand-in answer: no model
    and no network. LiteLLM reads its MCP support on any call holding tools."""
    monkeypatch.setenv("LLM_MODEL", "openai/customer")
    monkeypatch.delenv("LLM_TEMPERATURE", raising=False)
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)
    monkeypatch.setattr(
        customer,
        "settings",
        lambda: {
            "model": "openai/customer",
            "drop_params": True,
            "mock_response": "hello",
            "api_key": "none",
        },
    )
    message = await customer.ask_model([{"role": "user", "content": "hello"}])
    assert customer.answer_of(message) is None  # a text and no call

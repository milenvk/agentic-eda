# The Python image with the library, the application's shared code, the suppliers' shared
# world, and what the gates and the evaluations share: runs demo scripts, chapter-level tests,
# the model judge, and the shared packages' own suites. Component images are self-contained
# instead; see each component's Dockerfile.
FROM python:3.14-slim
WORKDIR /app
COPY lib lib
# A chapter-level test reads the chapter's compose file; an integration test and chapter 4's demo
# scripts hold a WebSocket; LiteLLM is the model client of chapter 4's customer script and of the
# evaluations' model judge, pinned as the components pin it, and LiteLLM imports MCP's package on
# any call offering tools.
RUN pip install --no-cache-dir "./lib/agentic_eda[dev]" "./lib/travel_agency[dev]" "./lib/supplier_world[dev]" "./lib/gate_support[dev]" \
    "pyyaml==6.0.4" "websockets==17.4" "litellm==1.106.2" "mcp==2.3.0"
CMD ["python"]

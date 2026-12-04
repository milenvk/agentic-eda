# The scripted LLM stands for a model provider outside the agency and installs nothing of the
# agency's. Build with the repository root as context, like every component.
FROM python:3.14-slim
WORKDIR /app
COPY components/scripted_llm_sim component
RUN pip install --no-cache-dir "./component[dev]"
WORKDIR /app/component
# Healthy once the port answers, so a dependant can wait for it with `service_healthy`.
HEALTHCHECK --interval=2s --timeout=2s --retries=15 \
    CMD python -c "import socket; socket.create_connection(('localhost', 8000), 1)"
CMD ["uvicorn", "scripted_llm_sim.app:app", "--host", "0.0.0.0", "--port", "8000"]

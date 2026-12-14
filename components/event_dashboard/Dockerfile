# Build with the repository root as context, so the library can be copied in.
FROM python:3.14-slim
WORKDIR /app
COPY lib lib
COPY components/event_dashboard component
RUN pip install --no-cache-dir ./lib/agentic_eda "./component[dev]"
CMD ["uvicorn", "event_dashboard.app:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "2"]

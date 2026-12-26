# Build with the repository root as context, so the two libraries can be copied in.
FROM python:3.14-slim
WORKDIR /app
COPY lib/agentic_eda lib/agentic_eda
COPY lib/travel_agency lib/travel_agency
COPY components/sms_channel component
RUN pip install --no-cache-dir ./lib/agentic_eda ./lib/travel_agency "./component[dev]"
WORKDIR /app/component
ENV COMPONENT_NAME=SmsChannel
# Healthy once the port answers, so a dependant can wait for it with `service_healthy`.
HEALTHCHECK --interval=2s --timeout=2s --retries=15 \
    CMD python -c "import socket; socket.create_connection(('localhost', 8000), 1)"
# No access log: this component's log shows the texts sent, and the handset page would add a line
# to it every two seconds. The address of a request may also hold a phone number, personal data.
CMD ["uvicorn", "sms_channel.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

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
# No access log: the texts sent are read in this component's log, which the handset page would fill
# with a line every two seconds, and the address of a request holds a phone number, personal data.
CMD ["uvicorn", "sms_channel.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

# Build with the repository root as context, so the two libraries can be copied in.
FROM python:3.14-slim
WORKDIR /app
COPY lib lib
COPY components/booking_agent component
# The scripted model, a stand-in for the model provider, served by the agent's own tests.
COPY components/scripted_llm_sim scripted_llm_sim
RUN pip install --no-cache-dir ./lib/agentic_eda ./lib/travel_agency "./component[dev]" ./scripted_llm_sim
WORKDIR /app/component
ENV COMPONENT_NAME=BookingAgent
CMD ["uvicorn", "booking_agent.app:app", "--host", "0.0.0.0", "--port", "8000"]

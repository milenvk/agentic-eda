# Build with the repository root as context, so the two libraries can be copied in.
FROM python:3.14-slim
WORKDIR /app
COPY lib/agentic_eda lib/agentic_eda
COPY lib/travel_agency lib/travel_agency
COPY components/front_desk component
# The scripted model, a stand-in for the model provider, served by the Front Desk's own tests.
COPY components/scripted_llm_sim scripted_llm_sim
RUN pip install --no-cache-dir ./lib/agentic_eda ./lib/travel_agency "./component[dev]" ./scripted_llm_sim
WORKDIR /app/component
ENV COMPONENT_NAME=FrontDesk
ENV PYDANTIC_AI_NO_BANNER=1
CMD ["uvicorn", "front_desk.app:app", "--host", "0.0.0.0", "--port", "8000"]

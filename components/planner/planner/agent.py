"""The Planner agent: a LangGraph graph, as its developer built it.

Nothing here names an event or a broker. The events consumed and produced by the graph are
declared in `wiring.py`, and attached where it is hosted, in `app.py`.
"""

from agentic_eda.hydration import hydration

from .graph import build_graph
from .prompts import ask
from .suppliers_clients import airline, hotels

agent = build_graph(ask=ask, airline=airline(), hotels=hotels(), hydration=hydration())

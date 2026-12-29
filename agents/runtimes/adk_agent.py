"""Google ADK agent, served over A2A.   pip install "google-adk[a2a]"

SAFEOTC_MODEL=<model your project can use> uvicorn agents.runtimes.adk_agent:app --port 8080
"""

from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import Agent
from google.adk.tools import FunctionTool

from agents.runtimes.tools import INSTRUCTION, NAME, model, run_safety_checks

root_agent = Agent(
    name=NAME,
    model=model(),
    description="Checks over-the-counter carts for safety, flying and coverage.",
    instruction=INSTRUCTION,
    tools=[FunctionTool(run_safety_checks)],
)
app = to_a2a(root_agent)

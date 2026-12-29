"""AWS Strands agent for Bedrock AgentCore (A2A, port 9000).

pip install "strands-agents[a2a]" bedrock-agentcore
"""

import os

from strands import Agent, tool
from strands.multiagent.a2a import A2AServer

from agents.runtimes.tools import INSTRUCTION, NAME, model, run_safety_checks

agent = Agent(
    name=NAME,
    description="Checks over-the-counter carts for safety, flying and coverage.",
    model=model(),
    system_prompt=INSTRUCTION,
    tools=[tool(run_safety_checks)],
)

if __name__ == "__main__":
    url = os.environ.get("AGENTCORE_RUNTIME_URL", "http://127.0.0.1:9000/")
    A2AServer(agent=agent, http_url=url, serve_at_root=True).serve(host="0.0.0.0", port=9000)

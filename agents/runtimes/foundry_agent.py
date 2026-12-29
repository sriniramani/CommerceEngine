"""Microsoft Agent Framework agent for Azure Foundry.   pip install agent-framework azure-identity

Needs AZURE_AI_PROJECT_ENDPOINT and SAFEOTC_MODEL (the name of your model deployment).
"""

import os

from agent_framework import Agent
from agent_framework.foundry import FoundryChatClient
from azure.identity import DefaultAzureCredential

from agents.runtimes.tools import INSTRUCTION, NAME, run_safety_checks


def build() -> Agent:
    client = FoundryChatClient(
        project_endpoint=os.environ["AZURE_AI_PROJECT_ENDPOINT"],
        model=os.environ["SAFEOTC_MODEL"],
        credential=DefaultAzureCredential(),
    )
    return Agent(client=client, name=NAME, instructions=INSTRUCTION, tools=[run_safety_checks])

#!/bin/bash
# Puts the checks agent on Bedrock AgentCore Runtime over A2A (port 9000). Not run yet: it needs an
# AWS login with AgentCore, ECR and Bedrock model access.   (from the project root)
#   SAFEOTC_MODEL=<Bedrock model or inference profile id> bash deploy/aws/agentcore.sh
set -euo pipefail
: "${SAFEOTC_MODEL:?}"
pip install -q bedrock-agentcore-starter-toolkit
cat deploy/requirements.txt - > requirements-agentcore.txt <<'R'
strands-agents[a2a]
bedrock-agentcore
R
agentcore configure --entrypoint agents/runtimes/strands_agent.py --name safeotc_checks \
  --protocol A2A --requirements-file requirements-agentcore.txt
agentcore launch --env SAFEOTC_MODEL="$SAFEOTC_MODEL"

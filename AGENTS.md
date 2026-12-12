# PantryGo

## Project
- Fetch.ai specialist: recipes from ingredients already at home.
- Python entry point: `fetch-agent/agent.py`; tools: `fetch-agent/meal_tools.py`.
- TheMealDB is the active provider. RapidAPI / Edamam is documented, optional and unconnected.
- Do not require OpenAI or fabricate provider responses, quantities, nutrition, or user counts.

## Setup and checks
- Python 3.11+. Install `fetch-agent/requirements.txt` in a virtual environment.
- Run unit tests from `fetch-agent`: `python -m unittest discover -v`.
- Run a real lookup explicitly: `python agent.py --local-test "Tengo pollo, arroz y ajo"`.
- Local tests must not send user telemetry.

## Conventions
- Keep immediate ChatAcknowledgement, stable private AGENT_SEED, and the 15-second reply guard.
- Retrieve complete recipe details before comparing ingredients; report missing quantities as unknown.
- An available ingredient name does not prove a sufficient quantity or dietary suitability.
- Credentials stay in ignored .env files or deployment secrets. Never log values.
- Credit TheMealDB and preserve the upstream starter notice in THIRD_PARTY_NOTICES.md.
- Do not publish, deploy or change external project metadata without the builder's request.

## Commit attribution
- AI-authored commits include `Co-authored-by: Codex <noreply@openai.com>`.

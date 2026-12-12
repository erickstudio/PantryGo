# PantryGo

**Find recipes using ingredients you already have at home.**

For people who want to cook with what is already in their kitchen. PantryGo finds matching recipes and shows what is missing, making it easier to decide what to cook.

## Current prototype

- Python specialist adapted from NERDCONF's Fetch.ai starter.
- Live recipe search and complete recipe lookup through TheMealDB.
- Basic English/Spanish ingredient aliases and a missing-ingredient comparison.
- Immediate Chat Protocol acknowledgement, a 15-second reply guard, and hashed event telemetry.
- No OpenAI or other LLM key required by the recipe workflow.

Example input:

```text
Tengo pollo, arroz y ajo. ¿Qué puedo cocinar?
```

The agent searches by the first ingredient, retrieves up to three complete recipes and picks the best name overlap among those candidates. It returns a source link and missing ingredients. It does not search the entire catalog, verify quantities in your kitchen or calculate recipe nutrition.

## Run on Windows / PowerShell

```powershell
git clone https://github.com/erickstudio/PantryGo.git
Set-Location .\PantryGo
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r fetch-agent/requirements.txt
Set-Location .\fetch-agent
if (-not (Test-Path -LiteralPath '.env')) {
    Copy-Item -LiteralPath '.env.example' -Destination '.env'
}
..\.venv\Scripts\python.exe -m unittest discover -v
..\.venv\Scripts\python.exe agent.py --local-test "Tengo pollo, arroz y ajo"
```

The local query performs real provider requests but sends no event telemetry. Tests use fixtures and do not contact the event's counter.

## Connect to ASI:One

1. Set a unique private `AGENT_SEED` in `fetch-agent/.env` and keep it stable.
2. Run `register_stub.py` with the environment's Python to print the public address. This helper does not complete online registration.
3. Start `agent.py` and complete the Agentverse Inspector / Mailbox connection.
4. Configure the profile and direct ASI:One handle, then test a real user query.
5. Add `MS_INGEST_KEY` from your event dashboard to the deployment secrets. The example project is `pantrygo-143110`.

No private identity, API key or ingest key is included. The source being on GitHub does not make the agent live. A persistent Python deployment and Agentverse setup remain necessary.

## Integrations

| Provider | State |
| --- | --- |
| TheMealDB V1 | Implemented for development recipe lookup |
| RapidAPI / Edamam | Environment and MCP examples documented; not called by this prototype |
| Open Food Facts | Planned; product lookup not yet implemented |
| Vercel web + HTTP API | Included; deployment pending |

TheMealDB key `1` is for development/education. Confirm appropriate production access before public release. Recipe data and imagery: [TheMealDB](https://www.themealdb.com/). Preserve provider attribution and terms.

## Deploy to Vercel

Import `erickstudio/PantryGo`, select framework **Other**, keep the repository root and output directory `public`, and leave build/install commands empty unless Vercel asks for a Python install step. `vercel.json` defines the Python HTTP functions.

- `/` serves the public ingredient form without login.
- `POST /api/recipes` accepts `{ "query": "Tengo pollo, arroz y ajo" }` and performs the same recipe lookup as the worker.
- `GET /api/health` reports application availability.
- `THEMEALDB_API_KEY=1` is the development key. Production access must be confirmed with the provider.
- Never configure `AGENT_SEED` or `MS_INGEST_KEY` as browser variables. The Vercel recipe endpoint does not need either.
- Set the deployed public URL in Merry Shipmas so the included `/u.js` user counter can recognize the origin.

The persistent Mailbox worker still runs separately. Vercel deploys request handlers; it does not start `agent.py` as a permanent polling process. Do not treat the web URL as proof that ASI:One is already connected.

See [environment variables](docs/environment.md), [MCP template](docs/rapidapi.mcp.example.json), and [upstream attribution](THIRD_PARTY_NOTICES.md).

# Third-party notices

## Merry Shipmas Fetch.ai starter

The files `fetch-agent/agent.py`, `fetch-agent/fetch_users_ping.py`, `fetch-agent/llm_client.py` and `fetch-agent/register_stub.py` derive from [NERDCONF's shipmas-starter](https://github.com/nerdconf/shipmas-starter/tree/main/fetch-agent), retrieved on 12 December 2026. PantryGo adapts the specialist workflow and registration output. The upstream LLM helper is retained for compatibility; the recipe workflow does not call it.

MIT License

Copyright (c) 2026 NERDCONF

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Recipe, product & nutrition data

- Recipe data and imagery: [TheMealDB](https://www.themealdb.com/). Recipe records remain subject to their provider's terms; the code license is not a license to redistribute all provider data. No recipe dataset is bundled.
- Product and nutritional label data: [Open Food Facts](https://world.openfoodfacts.org/), available under the Open Database License (ODbL).
- Optional recipe search and nutrition analysis (when configured with a valid server-side `RAPIDAPI_KEY`): [Edamam](https://www.edamam.com/) via RapidAPI, subject to your RapidAPI subscription and Edamam's attribution terms.

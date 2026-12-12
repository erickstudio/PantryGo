# PantryGo

![tag:innovationlab](https://img.shields.io/badge/innovationlab-3D8BD3)
![tag:chatprotocol](https://img.shields.io/badge/chatprotocol-3D8BD3)

**PantryGo** is a multilingual culinary agent (Spanish, English, Portuguese, French) that turns ingredients you already have at home into real, verified recipes in under 15 seconds.

## Capabilities
- Parses pantry items from natural language while respecting exclusions (e.g. "sin leche", "without garlic").
- Matches home ingredients against real recipes from **TheMealDB** and optionally **Edamam**.
- Clearly separates ingredients you already have from missing ingredients with exact quantities when available, plus preparation steps.
- Responds via the Agent Chat Protocol with immediate `ChatAcknowledgement` and bounded <15s turnaround.

## Example Prompts
- `pollo, arroz, ajo`
- `chicken, rice, garlic`
- `Tengo huevos, tomate y queso. ¿Qué puedo cocinar?`
- `poulet, ail, citron`

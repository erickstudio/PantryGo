"""Grounded culinary assistant orchestrating PantryGo data with strict Gemini budgeting."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from llm_client import (
    GEMINI_MAX_OUTPUT_TOKENS,
    GeminiRateLimitError,
    complete_gemini_sync,
    complete_sync,
    resolve_gemini_config,
    resolve_llm_config,
)
from meal_tools import (
    LOOKUP,
    canonical,
    extract_pantry_from_message,
    find_meals,
    normalize,
    normalize_lang,
)
from providers import analyze_edamam_nutrition, search_edamam_recipes, search_openfoodfacts
from rate_limiter import (
    edamam_nutrition_enabled,
    edamam_recipes_enabled,
    estimate_tokens,
    flag_enabled,
    gemini_enabled,
    release_gemini_concurrency,
    reserve_gemini_call,
)

_BARCODE_RE = re.compile(r"\b(\d{8,14})\b")
_EXPLICIT_NUTRITION_RE = re.compile(
    r"\b(calorias|caloría|calories|nutricion|nutrición|nutrition|nutrição|macros|proteina|protein|proteína|kcal)\b",
    re.IGNORECASE,
)
_NUTRITION_RE = re.compile(
    r"(?:\b(calorias|caloría|calories|nutricion|nutrición|nutrition|nutrição|macros|proteina|protein|proteína|kcal)\b|"
    r"\b\d+(?:[.,]\d+)?\s*(?:g|kg|ml|l|oz|lb|cup|cups|tbsp|tsp|taza|tazas)\b)",
    re.IGNORECASE,
)
_GREETING_HELP_RE = re.compile(
    r"\b(hola|buenas|buenos dias|buenas tardes|buenas noches|hey|hi|hello|ayuda|help|"
    r"que puedes hacer|what can you do|como funcionas|gracias|thanks|thank you|ola|"
    r"bonjour|salut|merci|obrigado)\b",
    re.IGNORECASE,
)
_ALTERNATIVE_RE = re.compile(
    r"\b(otra|otro|alternativa|siguiente|distinta|diferente|another|other|next|different|"
    r"outra|outro|autre|suivante)\b",
    re.IGNORECASE,
)
_FOLLOWUP_QUESTION_RE = re.compile(
    r"\b(falta|faltan|comprar|paso|pasos|prepar|cocin|receta|cena|comer|missing|"
    r"step|steps|cook|recipe|dinner|etape|etapes|manque|manquent|receita)\b",
    re.IGNORECASE,
)

_STRIP_LINE_RE = re.compile(
    r"(?:themealdb|open\s*food\s*facts|edamam|rapidapi|gemini|"
    r"datos e im[aá]genes|data and imagery|dados e imagens|donn[eé]es et images|"
    r"comparaci[oó]n por nombre|matched by name|compara[cç][aã]o por nome|comparaison par nom|"
    r"\bstatus:\s*|\blatency:\s*|\bfuente:\s*|\bsource:\s*|\bapi\b)",
    re.IGNORECASE,
)

_GROUNDING_PROMPTS = {
    "es": (
        "Eres el asistente de cocina de PantryGo. "
        "Responde en español natural y conciso (máximo 110 palabras). "
        "Usa ÚNICAMENTE los datos verificados en JSON: recomienda la mejor receta o resume productos/valores reales, "
        "indicando qué tienes y qué falta si aplica. "
        "Nunca menciones APIs, fuentes externas, proveedores, modelos ni frases genéricas de origen o descargo al final."
    ),
    "en": (
        "You are PantryGo's cooking assistant. "
        "Reply in natural, concise English (under 110 words). "
        "Use ONLY the verified JSON data: recommend the top matched recipe or summarize real products/nutrition, "
        "noting what is at home vs missing when relevant. "
        "Never mention APIs, external sources, providers, models, or generic closing disclaimers."
    ),
    "pt": (
        "Você é o assistente de cozinha do PantryGo. "
        "Responda em português natural e conciso (máximo 110 palavras). "
        "Use APENAS os dados verificados em JSON: recomende a melhor receita ou resuma produtos/nutrição reais, "
        "indicando o que já há em casa e o que falta. "
        "Nunca mencione APIs, fontes externas, provedores, modelos nem avisos genéricos no final."
    ),
    "fr": (
        "Vous êtes l'assistant cuisine de PantryGo. "
        "Répondez en français naturel et concis (maximum 110 mots). "
        "Utilisez UNIQUEMENT les données JSON vérifiées : recommandez la meilleure recette ou résumez produits/nutrition réels. "
        "Ne mentionnez jamais d'API, de sources externes, de fournisseurs, de modèles ni de mentions génériques à la fin."
    ),
}

_NEED_INPUT_REPLIES = {
    "es": (
        "Cuéntame qué ingredientes tienes en casa (por ejemplo: «Tengo pollo, arroz y ajo»), "
        "escanea o escribe un código de barras o indica una cantidad para consultar."
    ),
    "en": (
        "Tell me what ingredients you have at home (for example: \"I have chicken, rice and garlic\"), "
        "share a barcode, or enter a measured ingredient."
    ),
    "pt": (
        "Diga quais ingredientes você tem em casa (ex.: «Tenho frango, arroz e alho»), "
        "envie um código de barras ou informe uma quantidade."
    ),
    "fr": (
        "Indiquez-moi les ingrédients que vous avez (ex. « J'ai poulet, riz et ail »), "
        "un code-barres ou un ingrédient avec quantité."
    ),
}

_LIMIT_NOTICES = {
    "es": "La IA de la demo está al límite por ahora. Todavía puedes ver recetas sin IA.",
    "en": "Demo AI capacity is at its limit for now. You can still browse recipes without AI.",
    "pt": "A IA da demonstração atingiu o limite por enquanto. Você ainda pode ver receitas sem IA.",
    "fr": "L'IA de démonstration a atteint sa limite pour le moment. Vous pouvez toujours consulter les recettes sans IA.",
}

_DISABLED_NUTRITION_REPLIES = {
    "es": "Análisis nutricional no disponible.",
    "en": "Nutrition analysis unavailable.",
    "pt": "Análise nutricional indisponível.",
    "fr": "Analyse nutritionnelle indisponible.",
}

_GREETING_REPLIES = {
    "es": (
        "¡Hola! Soy tu asistente de cocina de PantryGo. Dime qué ingredientes tienes en casa "
        "(por ejemplo: «Tengo pollo, arroz y ajo») y te recomiendo recetas con lo que ya tienes, "
        "lo que te falta y los pasos. También puedes preguntarme por calorías de un alimento (ej. «100g chicken breast») "
        "o buscar un producto por nombre o código de barras."
    ),
    "en": (
        "Hi! I'm your PantryGo kitchen assistant. Tell me what ingredients you have at home "
        "(for example: \"I have chicken, rice and garlic\") and I'll recommend matching recipes, "
        "missing items, and cooking steps. You can also ask for nutrition (e.g. \"100g chicken breast\") "
        "or look up a product by name or barcode."
    ),
    "pt": (
        "Olá! Sou o seu assistente de cozinha do PantryGo. Diga o que você tem em casa "
        "(ex.: «Tenho frango, arroz e alho») e eu sugiro receitas, o que falta e os passos. "
        "Você também pode consultar nutrição (ex.: «100g chicken breast») ou buscar um produto."
    ),
    "fr": (
        "Bonjour ! Je suis votre assistant culinaire PantryGo. Dites-moi ce que vous avez chez vous "
        "(ex. « J'ai poulet, riz et ail ») et je vous propose des recettes, ce qu'il manque et les étapes. "
        "Vous pouvez aussi demander les valeurs nutritionnelles ou rechercher un produit."
    ),
}

_RECIPE_RATE_LIMIT_REPLIES = {
    "es": "Ahora mismo el catálogo de recetas está recibiendo muchas consultas. Intenta de nuevo en unos segundos; mientras tanto, aún puedes ver las recetas ya cargadas abajo.",
    "en": "The recipe catalog is temporarily busy. Please try again in a few seconds; any loaded recipes are still available below.",
    "pt": "O catálogo de receitas está temporariamente ocupado. Tente novamente em alguns segundos; as receitas carregadas continuam abaixo.",
    "fr": "Le catalogue de recettes est temporairement saturé. Réessayez dans quelques secondes ; les recettes déjà chargées restent disponibles ci-dessous.",
}


def _merge_pantry(message: str, pantry_items: list[str] | None) -> list[str]:
    merged: list[str] = []
    valid_canonicals = set(LOOKUP.values())
    for raw in pantry_items or []:
        if not isinstance(raw, str):
            continue
        norm = normalize(raw)
        key = LOOKUP.get(norm)
        if not key:
            cand = canonical(raw)
            if cand in valid_canonicals:
                key = cand
        if key and key not in merged:
            merged.append(key)
        if len(merged) == 12:
            break
    for key in extract_pantry_from_message(message):
        if key not in merged:
            merged.append(key)
        if len(merged) == 12:
            break
    return merged


def _sanitize_reply(text: str) -> str:
    """Strip accidental generic source, provider, API, or status boilerplate lines."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    kept: list[str] = []
    for line in raw.splitlines():
        cleaned = line.strip()
        if not cleaned:
            if kept and kept[-1] != "":
                kept.append("")
            continue
        if _STRIP_LINE_RE.search(cleaned):
            continue
        kept.append(cleaned)
    result = "\n".join(kept).strip()
    return result or raw


def _build_intent_flags(message: str, *, has_barcode: bool, wants_nutrition: bool) -> dict[str, bool]:
    msg_norm = normalize(message)
    return {
        "wants_steps": any(w in msg_norm for w in ("paso", "pasos", "como", "prepar", "step", "steps", "how", "etape", "etapes", "modo")),
        "wants_missing": any(w in msg_norm for w in ("falta", "faltan", "comprar", "missing", "buy", "manque", "manquent")),
        "wants_alternative": bool(_ALTERNATIVE_RE.search(msg_norm)),
        "wants_nutrition": bool(wants_nutrition),
        "has_barcode": bool(has_barcode),
    }


def _build_trimmed_gemini_prompt(
    *,
    resolved_lang: str,
    system_prompt: str,
    intent: dict[str, bool],
    pantry: list[str],
    recipes: list[dict[str, Any]],
    products: list[dict[str, Any]],
    nutrition: dict[str, Any] | None,
    max_input_tokens: int = 1200,
) -> tuple[str, int] | tuple[None, int]:
    """Build strictly bounded normalized JSON context (<= 1200 input tokens, no raw PII/chat)."""
    allow_edamam_gemini = flag_enabled("EDAMAM_ALLOW_GEMINI", False)
    nut_summary = None
    if allow_edamam_gemini and nutrition and nutrition.get("status") == "completed":
        nut_summary = {
            "calories": nutrition.get("calories"),
            "total_weight_g": nutrition.get("total_weight_g"),
            "nutrients": [
                {"label": n.get("label"), "quantity": n.get("quantity"), "unit": n.get("unit")}
                for n in (nutrition.get("nutrients") or [])[:5]
            ],
        }

    def _recipe_entry(r: dict[str, Any], *, max_missing: int, max_steps: int) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "name": str(r.get("recipe_name") or "")[:90],
            "coverage_pct": round(float(r.get("coverage") or 0) * 100),
            "matched": [str(m.get("name") or "")[:40] for m in (r.get("matched") or [])[:8]],
            "missing": [
                (f"{m['name']} ({m['measure']})" if m.get("measure") else str(m.get("name") or ""))[:55]
                for m in (r.get("missing") or [])[:max_missing]
            ],
        }
        if max_steps > 0 and r.get("steps"):
            entry["steps_preview"] = [str(s)[:110] for s in (r.get("steps") or [])[:max_steps]]
        return entry

    def _product_entry(p: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": str(p.get("name") or "")[:80],
            "nutriscore": p.get("nutriscore_grade") or "",
            "nutriments_100g": p.get("nutriments_100g") or {},
        }

    levels = (
        (3, 8, 3, 3),
        (3, 6, 0, 3),
        (2, 4, 0, 2),
        (1, 3, 0, 1),
    )
    sys_tokens = estimate_tokens(system_prompt)
    last_tokens = sys_tokens
    for max_rec, max_miss, max_steps, max_prod in levels:
        context: dict[str, Any] = {
            "lang": resolved_lang,
            "intent": intent,
            "pantry": pantry[:12],
        }
        if recipes:
            context["recipes"] = [_recipe_entry(r, max_missing=max_miss, max_steps=max_steps) for r in recipes[:max_rec]]
        if products:
            context["products"] = [_product_entry(p) for p in products[:max_prod]]
        if nut_summary:
            context["nutrition"] = nut_summary

        prompt = f"Verified data (JSON):\n{json.dumps(context, ensure_ascii=False)}"
        total_tokens = sys_tokens + estimate_tokens(prompt)
        last_tokens = total_tokens
        if total_tokens <= max_input_tokens:
            return prompt, total_tokens
    return None, last_tokens


def _build_deterministic_reply(
    lang: str,
    *,
    recipes: list[dict[str, Any]],
    additional_recipes: list[dict[str, Any]],
    products: list[dict[str, Any]],
    nutrition: dict[str, Any] | None,
    message: str,
    history: list[dict[str, str]] | None = None,
) -> str:
    msg_norm = normalize(message)
    wants_steps = any(w in msg_norm for w in ("paso", "pasos", "como", "prepar", "step", "steps", "how", "etape", "etapes", "modo"))
    wants_missing = any(w in msg_norm for w in ("falta", "faltan", "comprar", "missing", "buy", "manque", "manquent"))
    wants_alt = bool(_ALTERNATIVE_RE.search(msg_norm))

    all_recipes = sorted(
        [*recipes, *additional_recipes],
        key=lambda r: (float(r.get("coverage") or 0.0), len(r.get("matched") or [])),
        reverse=True,
    )

    if all_recipes:
        pick_idx = 0
        if wants_alt and len(all_recipes) >= 2:
            assistant_turns = sum(1 for h in (history or []) if isinstance(h, dict) and h.get("role") == "assistant")
            pick_idx = 1 if assistant_turns <= 1 else ((assistant_turns - 1) % (len(all_recipes) - 1)) + 1
        top = all_recipes[pick_idx]
        pct = round(float(top.get("coverage") or 0) * 100)
        matched_names = ", ".join(item["name"] for item in (top.get("matched") or []))
        missing_limit = 10 if (wants_missing or wants_steps) else 6
        missing_names = ", ".join(
            f"{item['name']} ({item['measure']})" if item.get("measure") else item["name"]
            for item in (top.get("missing") or [])[:missing_limit]
        )
        alt_titles = [r["recipe_name"] for idx_r, r in enumerate(all_recipes) if idx_r != pick_idx][:2]
        alt_count = max(0, len(all_recipes) - 1)
        steps = top.get("steps") or []

        if wants_steps or wants_missing:
            lines: list[str] = []
            if lang == "en":
                lines.append(f"**{top['recipe_name']}** ({pct}% pantry match)")
                if matched_names:
                    lines.append(f"You have: {matched_names}.")
                if wants_missing or missing_names:
                    lines.append(f"Missing ({len(top.get('missing') or [])}): {missing_names or 'none by name'}.")
                if wants_steps and steps:
                    lines.append("Steps:\n" + "\n".join(f"{i+1}. {s}" for i, s in enumerate(steps[:6])))
                if alt_count:
                    lines.append("Say \"another option\" to see another recipe.")
                return "\n\n".join(lines)
            if lang == "pt":
                lines.append(f"**{top['recipe_name']}** ({pct}% na sua despensa)")
                if matched_names:
                    lines.append(f"Você já tem: {matched_names}.")
                if wants_missing or missing_names:
                    lines.append(f"Faltam ({len(top.get('missing') or [])}): {missing_names or 'nenhum por nome'}.")
                if wants_steps and steps:
                    lines.append("Preparo:\n" + "\n".join(f"{i+1}. {s}" for i, s in enumerate(steps[:6])))
                if alt_count:
                    lines.append("Diga «outra opção» para ver outra receita.")
                return "\n\n".join(lines)
            if lang == "fr":
                lines.append(f"**{top['recipe_name']}** ({pct}% disponible)")
                if matched_names:
                    lines.append(f"Vous avez déjà : {matched_names}.")
                if wants_missing or missing_names:
                    lines.append(f"Manquants ({len(top.get('missing') or [])}) : {missing_names or 'aucun par nom'}.")
                if wants_steps and steps:
                    lines.append("Étapes :\n" + "\n".join(f"{i+1}. {s}" for i, s in enumerate(steps[:6])))
                if alt_count:
                    lines.append("Dites « autre option » pour voir une autre recette.")
                return "\n\n".join(lines)

            lines.append(f"**{top['recipe_name']}** ({pct}% en tu despensa)")
            if matched_names:
                lines.append(f"Ya tienes: {matched_names}.")
            if wants_missing or missing_names:
                lines.append(f"Te faltan ({len(top.get('missing') or [])}): {missing_names or 'ninguno por nombre'}.")
            if wants_steps and steps:
                lines.append("Preparación:\n" + "\n".join(f"{i+1}. {s}" for i, s in enumerate(steps[:6])))
            if alt_count:
                lines.append("Si prefieres otra idea, dime «otra opción».")
            return "\n\n".join(lines)

        if lang == "en":
            parts = [f"I recommend **{top['recipe_name']}** ({pct}% pantry match)."]
            if matched_names:
                parts.append(f"You already have: {matched_names}.")
            if missing_names:
                parts.append(f"Missing ({len(top.get('missing') or [])}): {missing_names}.")
            if alt_titles:
                parts.append(f"Other options: {', '.join(alt_titles)}. Ask me for the steps, what's missing, or say \"another option\".")
            elif alt_count:
                parts.append(f"I also found {alt_count} more option(s) below with step-by-step instructions.")
            return " ".join(parts)

        if lang == "pt":
            parts = [f"Recomendo **{top['recipe_name']}** ({pct}% na sua despensa)."]
            if matched_names:
                parts.append(f"Você já tem: {matched_names}.")
            if missing_names:
                parts.append(f"Faltam ({len(top.get('missing') or [])}): {missing_names}.")
            if alt_titles:
                parts.append(f"Outras opções: {', '.join(alt_titles)}. Pergunte pelos passos, o que falta ou diga «outra opção».")
            elif alt_count:
                parts.append(f"Também encontrei mais {alt_count} opção(ões) abaixo com o passo a passo.")
            return " ".join(parts)

        if lang == "fr":
            parts = [f"Je recommande **{top['recipe_name']}** ({pct}% disponible)."]
            if matched_names:
                parts.append(f"Vous avez déjà : {matched_names}.")
            if missing_names:
                parts.append(f"Manquants ({len(top.get('missing') or [])}) : {missing_names}.")
            if alt_titles:
                parts.append(f"Autres options : {', '.join(alt_titles)}. Demandez les étapes, ce qu'il manque ou dites « autre option ».")
            elif alt_count:
                parts.append(f"J'ai aussi trouvé {alt_count} autre(s) option(s) ci-dessous avec les étapes.")
            return " ".join(parts)

        parts = [f"Te recomiendo **{top['recipe_name']}** ({pct}% en tu despensa)."]
        if matched_names:
            parts.append(f"Ya tienes: {matched_names}.")
        if missing_names:
            parts.append(f"Te faltan ({len(top.get('missing') or [])}): {missing_names}.")
        if alt_titles:
            parts.append(f"También tengo: {', '.join(alt_titles)}. Pregúntame por los pasos, lo que falta o dime «otra opción».")
        elif alt_count:
            parts.append(f"También encontré {alt_count} opción(es) más abajo para que veas ingredientes y pasos.")
        return " ".join(parts)

    if nutrition and nutrition.get("status") == "completed":
        kcal = nutrition.get("calories")
        weight = nutrition.get("total_weight_g")
        if lang == "en":
            return f"Nutrition for {nutrition.get('query')}: {kcal} kcal ({weight} g analyzed)."
        if lang == "pt":
            return f"Valores para {nutrition.get('query')}: {kcal} kcal ({weight} g analisados)."
        if lang == "fr":
            return f"Valeurs pour {nutrition.get('query')} : {kcal} kcal ({weight} g analysés)."
        return f"Valores para {nutrition.get('query')}: {kcal} kcal ({weight} g analizados)."

    if nutrition and nutrition.get("status") == "disabled":
        return _DISABLED_NUTRITION_REPLIES[lang]

    if products:
        names = ", ".join(p["name"] for p in products[:3])
        if lang == "en":
            return f"Found {len(products)} matching product(s): {names}."
        if lang == "pt":
            return f"Encontrei {len(products)} produto(s): {names}."
        if lang == "fr":
            return f"Trouvé {len(products)} produit(s) : {names}."
        return f"Encontré {len(products)} producto(s): {names}."

    return {
        "es": "No encontré coincidencias completas para esa consulta. Prueba colocando otro ingrediente principal o revisando tus ingredientes en Mi Despensa.",
        "en": "No complete matches were found for that query. Try putting another main ingredient first or updating your Pantry.",
        "pt": "Não encontrei correspondências completas. Tente colocar outro ingrediente principal primeiro ou ajustar sua Despensa.",
        "fr": "Aucune correspondance complète trouvée. Essayez un autre ingrédient principal ou ajustez votre Placard.",
    }[lang]


async def run_agent_turn(
    message: str,
    *,
    pantry: list[str] | None = None,
    history: list[dict[str, str]] | None = None,
    lang: str = "es",
    client_ip_hash: str = "local",
    session_hash: str = "local",
    region_allowed: bool = True,
) -> dict[str, Any]:
    """Execute a grounded culinary turn using PantryGo providers + strictly budgeted Gemini."""
    started = time.perf_counter()
    resolved_lang = normalize_lang(lang)
    clean_msg = str(message or "").strip()[:600]
    merged_pantry = _merge_pantry(clean_msg, pantry)
    barcode_match = _BARCODE_RE.search(clean_msg)
    wants_explicit_nutrition = bool(_EXPLICIT_NUTRITION_RE.search(clean_msg)) and not pantry
    wants_nutrition = bool(_NUTRITION_RE.search(clean_msg))

    if not clean_msg and not merged_pantry:
        return {
            "status": "needs_input",
            "mode": "basic",
            "mode_reason": "needs_input",
            "reply": _NEED_INPUT_REPLIES[resolved_lang],
            "agent_engine": "pantrygo-grounded",
            "model": "none",
            "pantry_used": [],
            "recipes": [],
            "additional_recipes": [],
            "products": [],
            "nutrition": None,
            "tool_trace": [],
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "lang": resolved_lang,
        }

    recipes: list[dict[str, Any]] = []
    additional_recipes: list[dict[str, Any]] = []
    products: list[dict[str, Any]] = []
    nutrition: dict[str, Any] | None = None
    tool_trace: list[dict[str, Any]] = []
    meals_rate_limited = False
    greeting_handled = False
    followup_needs_pantry = False

    if barcode_match:
        code = barcode_match.group(1)
        off_res = await search_openfoodfacts(code, lang=resolved_lang, limit=4)
        products = off_res.get("products") or []
        tool_trace.append({
            "tool": "Open Food Facts (EAN)",
            "status": off_res.get("status", "unavailable"),
            "count": len(products),
            "latency_ms": off_res.get("latency_ms", 0),
        })
    elif wants_explicit_nutrition or (wants_nutrition and not merged_pantry):
        if edamam_nutrition_enabled():
            nut_res = await analyze_edamam_nutrition(clean_msg)
            if isinstance(nut_res, dict):
                nutrition = nut_res
                tool_trace.append({
                    "tool": "Edamam Nutrition",
                    "status": nut_res.get("status", "unavailable"),
                    "count": 1 if nut_res.get("status") == "completed" else 0,
                    "latency_ms": nut_res.get("latency_ms", 0),
                })
        else:
            nutrition = {"id": "edamam_nutrition", "status": "disabled", "query": clean_msg[:300]}
    elif merged_pantry:
        pantry_query = ", ".join(item.replace("_", " ") for item in merged_pantry[:8])
        try:
            meal_res = await find_meals(pantry_query, lang=resolved_lang, max_recipes=3, relaxed=True)
            if isinstance(meal_res, dict):
                recipes = meal_res.get("recipes") or []
                tool_trace.append({
                    "tool": "TheMealDB",
                    "status": meal_res.get("status", "unavailable"),
                    "count": len(recipes),
                    "latency_ms": meal_res.get("latency_ms", 0),
                })
        except Exception as exc:
            is_limit = "budget limit" in str(exc).lower()
            meals_rate_limited = is_limit
            tool_trace.append({
                "tool": "TheMealDB",
                "status": "rate_limited" if is_limit else "unavailable",
                "count": 0,
                "latency_ms": 0,
            })

        if edamam_recipes_enabled():
            try:
                edamam_res = await search_edamam_recipes(merged_pantry, clean_msg or pantry_query, lang=resolved_lang, limit=3)
                if isinstance(edamam_res, dict):
                    additional_recipes = edamam_res.get("recipes") or []
                    tool_trace.append({
                        "tool": "Edamam Recipes",
                        "status": edamam_res.get("status", "unavailable"),
                        "count": len(additional_recipes),
                        "latency_ms": edamam_res.get("latency_ms", 0),
                    })
            except Exception:
                tool_trace.append({"tool": "Edamam Recipes", "status": "unavailable", "count": 0, "latency_ms": 0})
    else:
        norm_msg = normalize(clean_msg)
        if _GREETING_HELP_RE.search(norm_msg):
            greeting_handled = True
        elif _FOLLOWUP_QUESTION_RE.search(norm_msg) or clean_msg.startswith(("¿", "?")):
            followup_needs_pantry = True
        else:
            off_res = await search_openfoodfacts(clean_msg, lang=resolved_lang, limit=4)
            products = off_res.get("products") or []
            tool_trace.append({
                "tool": "Open Food Facts",
                "status": off_res.get("status", "unavailable"),
                "count": len(products),
                "latency_ms": off_res.get("latency_ms", 0),
            })

    has_any_data = bool(recipes or additional_recipes or products or (nutrition and nutrition.get("status") == "completed"))
    mode = "basic"
    mode_reason = "basic_default"
    mode_notice = ""
    agent_engine = "pantrygo-grounded"
    model_used = "deterministic-grounded"
    reply_text = ""

    gem_cfg = resolve_gemini_config()
    if has_any_data and gem_cfg["enabled"]:
        if not gem_cfg["api_key"]:
            mode_reason = "gemini_unconfigured"
        elif not region_allowed:
            mode_reason = "region_restricted"
        else:
            system_prompt = _GROUNDING_PROMPTS[resolved_lang]
            intent = _build_intent_flags(
                clean_msg,
                has_barcode=bool(barcode_match),
                wants_nutrition=wants_nutrition,
            )
            sorted_all_recipes = sorted(
                [*recipes, *additional_recipes],
                key=lambda r: (float(r.get("coverage") or 0.0), len(r.get("matched") or [])),
                reverse=True,
            )
            trimmed_prompt, input_tokens = _build_trimmed_gemini_prompt(
                resolved_lang=resolved_lang,
                system_prompt=system_prompt,
                intent=intent,
                pantry=merged_pantry,
                recipes=sorted_all_recipes,
                products=products,
                nutrition=nutrition,
                max_input_tokens=1200,
            )
            if trimmed_prompt is None:
                mode_reason = "budget_exceeded"
            else:
                lease = reserve_gemini_call(
                    ip_hash=client_ip_hash,
                    session_hash=session_hash,
                    input_tokens=input_tokens,
                    max_input_tokens=1200,
                )
                if not lease["allowed"]:
                    mode_reason = str(lease.get("reason") or "quota_exceeded")
                    mode_notice = _LIMIT_NOTICES[resolved_lang]
                else:
                    lease_id = str(lease.get("lease_id") or "")
                    try:
                        llm_out = await asyncio.to_thread(
                            complete_gemini_sync,
                            trimmed_prompt,
                            system_prompt=system_prompt,
                            timeout_seconds=8.0,
                            max_output_tokens=GEMINI_MAX_OUTPUT_TOKENS,
                        )
                        sanitized = _sanitize_reply(llm_out.get("text") or "")
                        if sanitized:
                            reply_text = sanitized
                            mode = "gemini"
                            mode_reason = "ok"
                            agent_engine = "gemini"
                            model_used = str(llm_out.get("model") or gem_cfg["model_id"])
                        else:
                            mode_reason = "empty_ai_reply"
                    except GeminiRateLimitError:
                        mode_reason = "gemini_rate_limited"
                        mode_notice = _LIMIT_NOTICES[resolved_lang]
                    except Exception:
                        mode_reason = "gemini_unavailable"
                        mode_notice = _LIMIT_NOTICES[resolved_lang]
                    finally:
                        release_gemini_concurrency(lease_id)

    # Preserve non-Gemini explicit LLM usage ONLY when Gemini is not enabled/forced (e.g. legacy tests)
    if not reply_text and has_any_data and not gem_cfg["enabled"]:
        cfg = resolve_llm_config()
        if cfg.get("provider") not in ("gemini", "local-stub") and cfg.get("api_key") and cfg.get("model_id"):
            system_prompt = _GROUNDING_PROMPTS[resolved_lang]
            intent = _build_intent_flags(clean_msg, has_barcode=bool(barcode_match), wants_nutrition=wants_nutrition)
            trimmed_prompt, _ = _build_trimmed_gemini_prompt(
                resolved_lang=resolved_lang,
                system_prompt=system_prompt,
                intent=intent,
                pantry=merged_pantry,
                recipes=recipes,
                products=products,
                nutrition=nutrition,
                max_input_tokens=1200,
            )
            if trimmed_prompt:
                safe_history = [
                    {"role": h["role"], "content": str(h["content"])[:400]}
                    for h in (history or [])[-4:]
                    if isinstance(h, dict) and h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str)
                ]
                try:
                    llm_out = await asyncio.to_thread(
                        complete_sync,
                        trimmed_prompt,
                        system_prompt=system_prompt,
                        history=safe_history,
                        timeout_seconds=7.0,
                    )
                    if llm_out.get("provider") != "local-stub" and llm_out.get("text"):
                        sanitized = _sanitize_reply(llm_out.get("text") or "")
                        if sanitized:
                            reply_text = sanitized
                            agent_engine = str(llm_out.get("provider") or cfg["provider"])
                            model_used = str(llm_out.get("model") or cfg["model_id"])
                except Exception:
                    reply_text = ""

    if not reply_text:
        if greeting_handled:
            reply_text = _GREETING_REPLIES[resolved_lang]
            mode_reason = "greeting"
            status = "completed"
        elif followup_needs_pantry or (not has_any_data and not merged_pantry and not barcode_match and not wants_nutrition):
            reply_text = _NEED_INPUT_REPLIES[resolved_lang]
            mode_reason = "needs_input"
            status = "needs_input"
        elif meals_rate_limited and not has_any_data:
            reply_text = _RECIPE_RATE_LIMIT_REPLIES[resolved_lang]
            mode_reason = "provider_rate_limited"
            status = "rate_limited"
        elif nutrition and nutrition.get("status") == "disabled":
            reply_text = _DISABLED_NUTRITION_REPLIES[resolved_lang]
            mode_reason = "nutrition_disabled"
            status = "disabled"
        else:
            reply_text = _build_deterministic_reply(
                resolved_lang,
                recipes=recipes,
                additional_recipes=additional_recipes,
                products=products,
                nutrition=nutrition,
                message=clean_msg,
                history=history,
            )
            status = "completed" if has_any_data else "empty"
    else:
        status = "completed"

    result: dict[str, Any] = {
        "status": status,
        "mode": mode,
        "mode_reason": mode_reason,
        "reply": _sanitize_reply(reply_text),
        "agent_engine": agent_engine,
        "model": model_used,
        "pantry_used": merged_pantry,
        "recipes": recipes,
        "additional_recipes": additional_recipes,
        "products": products,
        "nutrition": nutrition,
        "tool_trace": tool_trace,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "lang": resolved_lang,
    }
    if mode_notice:
        result["mode_notice"] = mode_notice
    return result

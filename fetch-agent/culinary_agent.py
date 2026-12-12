"""Grounded conversational culinary AI agent orchestrating PantryGo's APIs and ASI:One."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from llm_client import complete_sync, resolve_llm_config
from meal_tools import (
    LOOKUP,
    extract_pantry_from_message,
    find_meals,
    normalize,
    normalize_lang,
)
from providers import analyze_edamam_nutrition, search_edamam_recipes, search_openfoodfacts


_BARCODE_RE = re.compile(r"\b(\d{8,14})\b")
_NUTRITION_RE = re.compile(
    r"(?:\b(calorias|caloría|calories|nutricion|nutrición|nutrition|nutrição|macros|proteina|protein|proteína|kcal)\b|"
    r"\b\d+(?:[.,]\d+)?\s*(?:g|kg|ml|l|oz|lb|cup|cups|tbsp|tsp|taza|tazas)\b)",
    re.IGNORECASE,
)

_GROUNDING_PROMPTS = {
    "es": (
        "Eres el asistente culinario de PantryGo (Fetch.ai / ASI:One). "
        "Responde en español natural, cálido y conciso (máximo 130 palabras). "
        "Basa tu respuesta ÚNICAMENTE en los datos reales proporcionados en el JSON de herramientas: "
        "recomienda la mejor receta encontrada, menciona qué ingredientes coinciden y cuáles faltan, "
        "o resume los productos/nutrición reales. Nunca inventes recetas, tiempos de cocción, calorías ni ingredientes."
    ),
    "en": (
        "You are PantryGo's culinary AI assistant (Fetch.ai / ASI:One). "
        "Reply in natural, warm, concise English (under 130 words). "
        "Ground your reply STRICTLY in the provided real tool JSON: recommend the top matched recipe, "
        "highlight matched vs missing ingredients, or summarize real products/nutrition. "
        "Never invent recipes, cook times, calories, or ingredients."
    ),
    "pt": (
        "Você é o assistente culinário do PantryGo (Fetch.ai / ASI:One). "
        "Responda em português natural e conciso (máximo 130 palavras). "
        "Baseie sua resposta APENAS nos dados reais do JSON de ferramentas: recomende a melhor receita, "
        "indique o que coincide e o que falta, ou resuma produtos/nutrição reais. Nunca invente receitas, tempos ou calorias."
    ),
    "fr": (
        "Vous êtes l'assistant culinaire de PantryGo (Fetch.ai / ASI:One). "
        "Répondez en français naturel et concis (maximum 130 mots). "
        "Appuyez-vous UNIQUEMENT sur les données réelles du JSON d'outils : recommandez la meilleure recette, "
        "indiquez les ingrédients disponibles et manquants, ou résumez les produits/nutrition réels. N'inventez jamais de données."
    ),
}

_NEED_INPUT_REPLIES = {
    "es": (
        "Cuéntame qué ingredientes tienes en casa (por ejemplo: «Tengo pollo, arroz y ajo»), "
        "compárteme un código de barras EAN o pregúntame por una cantidad para nutrición (ej. «100g chicken breast»)."
    ),
    "en": (
        "Tell me what ingredients you have at home (for example: \"I have chicken, rice and garlic\"), "
        "share an EAN barcode, or ask about a measured ingredient for nutrition (e.g. \"100g chicken breast\")."
    ),
    "pt": (
        "Diga quais ingredientes você tem em casa (ex.: «Tenho frango, arroz e alho»), "
        "envie um código de barras EAN ou pergunte a nutrição com quantidade (ex.: «100g chicken breast»)."
    ),
    "fr": (
        "Indiquez-moi les ingrédients que vous avez (ex. « J'ai poulet, riz et ail »), "
        "un code-barres EAN ou un ingrédient avec quantité (ex. « 100g chicken breast »)."
    ),
}


def _merge_pantry(message: str, pantry_items: list[str] | None) -> list[str]:
    merged: list[str] = []
    for raw in pantry_items or []:
        if not isinstance(raw, str):
            continue
        norm = normalize(raw)
        key = LOOKUP.get(norm)
        if key and key not in merged:
            merged.append(key)
    for key in extract_pantry_from_message(message):
        if key not in merged:
            merged.append(key)
        if len(merged) == 8:
            break
    return merged


def _build_deterministic_reply(
    lang: str,
    *,
    recipes: list[dict[str, Any]],
    additional_recipes: list[dict[str, Any]],
    products: list[dict[str, Any]],
    nutrition: dict[str, Any] | None,
    message: str,
) -> str:
    msg_norm = normalize(message)
    wants_steps = any(w in msg_norm for w in ("paso", "pasos", "como", "prepar", "step", "steps", "how", "etape", "etapes", "modo"))
    wants_missing = any(w in msg_norm for w in ("falta", "faltan", "comprar", "missing", "buy", "manque", "manquent"))

    if recipes:
        top = recipes[0]
        pct = round(float(top.get("coverage") or 0) * 100)
        matched_names = ", ".join(item["name"] for item in (top.get("matched") or []))
        missing_names = ", ".join(
            f"{item['name']} ({item['measure']})" if item.get("measure") else item["name"]
            for item in (top.get("missing") or [])[:6]
        )
        alt_count = max(0, len(recipes) - 1) + len(additional_recipes)
        steps = top.get("steps") or []

        if lang == "en":
            parts = [f"I recommend **{top['recipe_name']}** ({pct}% pantry match, source: TheMealDB)."]
            if matched_names:
                parts.append(f"You already have: {matched_names}.")
            if wants_missing or missing_names:
                parts.append(f"Missing ({len(top.get('missing') or [])}): {missing_names or 'none by name'}.")
            if wants_steps and steps:
                parts.append("First steps: " + " ".join(f"{i+1}. {s}" for i, s in enumerate(steps[:3])))
            elif alt_count:
                parts.append(f"I also loaded {alt_count} more option(s) below so you can inspect full steps.")
            return " ".join(parts)

        if lang == "pt":
            parts = [f"Recomendo **{top['recipe_name']}** ({pct}% na sua despensa, fonte: TheMealDB)."]
            if matched_names:
                parts.append(f"Você já tem: {matched_names}.")
            if wants_missing or missing_names:
                parts.append(f"Faltam ({len(top.get('missing') or [])}): {missing_names or 'nenhum por nome'}.")
            if wants_steps and steps:
                parts.append("Primeiros passos: " + " ".join(f"{i+1}. {s}" for i, s in enumerate(steps[:3])))
            elif alt_count:
                parts.append(f"Também carreguei mais {alt_count} opção(ões) abaixo com o passo a passo real.")
            return " ".join(parts)

        if lang == "fr":
            parts = [f"Je recommande **{top['recipe_name']}** ({pct}% disponible, source : TheMealDB)."]
            if matched_names:
                parts.append(f"Vous avez déjà : {matched_names}.")
            if wants_missing or missing_names:
                parts.append(f"Manquants ({len(top.get('missing') or [])}) : {missing_names or 'aucun par nom'}.")
            if wants_steps and steps:
                parts.append("Premières étapes : " + " ".join(f"{i+1}. {s}" for i, s in enumerate(steps[:3])))
            elif alt_count:
                parts.append(f"J'ai aussi chargé {alt_count} autre(s) option(s) ci-dessous avec les étapes réelles.")
            return " ".join(parts)

        parts = [f"Te recomiendo **{top['recipe_name']}** ({pct}% en tu despensa, fuente: TheMealDB)."]
        if matched_names:
            parts.append(f"Ya tienes: {matched_names}.")
        if wants_missing or missing_names:
            parts.append(f"Te faltan ({len(top.get('missing') or [])}): {missing_names or 'ninguno por nombre'}.")
        if wants_steps and steps:
            parts.append("Primeros pasos: " + " ".join(f"{i+1}. {s}" for i, s in enumerate(steps[:3])))
        elif alt_count:
            parts.append(f"También cargué {alt_count} opción(es) más abajo para que veas ingredientes y pasos reales.")
        return " ".join(parts)

    if nutrition and nutrition.get("status") == "completed":
        kcal = nutrition.get("calories")
        weight = nutrition.get("total_weight_g")
        if lang == "en":
            return f"Edamam Nutrition for {nutrition.get('query')}: {kcal} kcal ({weight} g analyzed)."
        if lang == "pt":
            return f"Edamam Nutrition para {nutrition.get('query')}: {kcal} kcal ({weight} g analisados)."
        if lang == "fr":
            return f"Edamam Nutrition pour {nutrition.get('query')} : {kcal} kcal ({weight} g analysés)."
        return f"Edamam Nutrición para {nutrition.get('query')}: {kcal} kcal ({weight} g analizados)."

    if products:
        names = ", ".join(p["name"] for p in products[:3])
        if lang == "en":
            return f"Found {len(products)} product(s) on Open Food Facts: {names}."
        if lang == "pt":
            return f"Encontrei {len(products)} produto(s) no Open Food Facts: {names}."
        if lang == "fr":
            return f"Trouvé {len(products)} produit(s) sur Open Food Facts : {names}."
        return f"Encontré {len(products)} producto(s) en Open Food Facts: {names}."

    if additional_recipes:
        top_e = additional_recipes[0]
        if lang == "en":
            return f"Found recipe via Edamam: **{top_e['recipe_name']}**."
        return f"Encontré la receta vía Edamam: **{top_e['recipe_name']}**."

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
) -> dict[str, Any]:
    """Execute a real grounded culinary agent turn using PantryGo's connected APIs + optional ASI:One."""
    started = time.perf_counter()
    resolved_lang = normalize_lang(lang)
    clean_msg = str(message or "").strip()[:600]
    merged_pantry = _merge_pantry(clean_msg, pantry)
    barcode_match = _BARCODE_RE.search(clean_msg)
    wants_nutrition = bool(_NUTRITION_RE.search(clean_msg))

    if not clean_msg and not merged_pantry:
        return {
            "status": "needs_input",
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
    elif wants_nutrition and not merged_pantry:
        nut_res, off_res = await asyncio.gather(
            analyze_edamam_nutrition(clean_msg),
            search_openfoodfacts(clean_msg, lang=resolved_lang, limit=3),
            return_exceptions=True,
        )
        if isinstance(nut_res, dict):
            nutrition = nut_res
            tool_trace.append({
                "tool": "Edamam Nutrition",
                "status": nut_res.get("status", "unavailable"),
                "count": 1 if nut_res.get("status") == "completed" else 0,
                "latency_ms": nut_res.get("latency_ms", 0),
            })
        if isinstance(off_res, dict):
            products = off_res.get("products") or []
            tool_trace.append({
                "tool": "Open Food Facts",
                "status": off_res.get("status", "unavailable"),
                "count": len(products),
                "latency_ms": off_res.get("latency_ms", 0),
            })
    elif merged_pantry:
        pantry_query = ", ".join(item.replace("_", " ") for item in merged_pantry)
        primary_term = merged_pantry[0].replace("_", " ")
        meal_res, edamam_res, off_res = await asyncio.gather(
            find_meals(pantry_query, lang=resolved_lang, max_recipes=6, relaxed=True),
            search_edamam_recipes(merged_pantry, clean_msg or pantry_query, lang=resolved_lang, limit=3),
            search_openfoodfacts(primary_term, lang=resolved_lang, limit=3),
            return_exceptions=True,
        )
        if isinstance(meal_res, dict):
            recipes = meal_res.get("recipes") or []
            tool_trace.append({
                "tool": "TheMealDB",
                "status": meal_res.get("status", "unavailable"),
                "count": len(recipes),
                "latency_ms": meal_res.get("latency_ms", 0),
            })
        else:
            tool_trace.append({"tool": "TheMealDB", "status": "unavailable", "count": 0, "latency_ms": 0})

        if isinstance(edamam_res, dict):
            additional_recipes = edamam_res.get("recipes") or []
            tool_trace.append({
                "tool": "Edamam Recipes",
                "status": edamam_res.get("status", "unavailable"),
                "count": len(additional_recipes),
                "latency_ms": edamam_res.get("latency_ms", 0),
            })
        if isinstance(off_res, dict):
            products = off_res.get("products") or []
            tool_trace.append({
                "tool": "Open Food Facts",
                "status": off_res.get("status", "unavailable"),
                "count": len(products),
                "latency_ms": off_res.get("latency_ms", 0),
            })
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
    cfg = resolve_llm_config()
    agent_engine = "pantrygo-grounded"
    model_used = "deterministic-grounded"
    reply_text = ""

    if has_any_data and cfg.get("api_key") and cfg.get("model_id"):
        compact_context = {
            "pantry": merged_pantry,
            "recipes": [
                {
                    "name": r["recipe_name"],
                    "coverage_pct": round(r["coverage"] * 100),
                    "matched": [m["name"] for m in r["matched"]],
                    "missing": [f"{m['name']} ({m['measure']})" if m["measure"] else m["name"] for m in r["missing"][:8]],
                    "steps_preview": r["steps"][:4],
                    "source": "TheMealDB",
                }
                for r in recipes[:3]
            ],
            "edamam_recipes": [
                {"name": e["recipe_name"], "calories_per_serving": e.get("calories_per_serving"), "source": e.get("source_name")}
                for e in additional_recipes[:2]
            ],
            "products": [
                {"name": p["name"], "nutriscore": p.get("nutriscore_grade"), "kcal_100g": (p.get("nutriments_100g") or {}).get("kcal")}
                for p in products[:3]
            ],
            "nutrition": nutrition if (nutrition and nutrition.get("status") == "completed") else None,
        }
        prompt = (
            f"User message: {clean_msg or 'Find recipes for my pantry'}\n"
            f"Verified tool data (JSON):\n{json.dumps(compact_context, ensure_ascii=False)}"
        )
        safe_history = [
            {"role": h["role"], "content": str(h["content"])[:400]}
            for h in (history or [])[-4:]
            if isinstance(h, dict) and h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str)
        ]
        try:
            llm_out = await asyncio.to_thread(
                complete_sync,
                prompt,
                system_prompt=_GROUNDING_PROMPTS[resolved_lang],
                history=safe_history,
                timeout_seconds=7.0,
            )
            if llm_out.get("provider") != "local-stub" and llm_out.get("text"):
                reply_text = str(llm_out["text"]).strip()
                agent_engine = str(llm_out.get("provider") or cfg["provider"])
                model_used = str(llm_out.get("model") or cfg["model_id"])
        except Exception:
            reply_text = ""

    if not reply_text:
        if not has_any_data and not merged_pantry and not barcode_match and not wants_nutrition:
            reply_text = _NEED_INPUT_REPLIES[resolved_lang]
            status = "needs_input"
        else:
            reply_text = _build_deterministic_reply(
                resolved_lang,
                recipes=recipes,
                additional_recipes=additional_recipes,
                products=products,
                nutrition=nutrition,
                message=clean_msg,
            )
            status = "completed" if has_any_data else "empty"
    else:
        status = "completed"

    return {
        "status": status,
        "reply": reply_text,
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

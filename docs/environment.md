# PantryGo — variables de entorno para RapidAPI / Edamam

Estado: documentación y ejemplos, sin instalar conexiones ni ejecutar consultas.

## Variables

| Variable | Uso | Secreto |
| --- | --- | --- |
| `RAPIDAPI_KEY` | Clave RapidAPI compartida por las dos conexiones del ejemplo recibido | Sí |
| `RAPIDAPI_MCP_URL` | URL del servidor MCP: `https://mcp.rapidapi.com` | No |
| `RAPIDAPI_NUTRITION_HOST` | Host de Nutrition Analysis: `edamam-edamam-nutrition-analysis.p.rapidapi.com` | No |
| `RAPIDAPI_RECIPES_HOST` | Host de Recipe Search and Diet: `edamam-recipe-search.p.rapidapi.com` | No |

La clave compartida se declara una sola vez. Cada API conserva su host y sus permisos, suscripción y cuota en RapidAPI.
Estos nombres documentan las dos configuraciones aportadas; no confirman que las suscripciones estén activas ni que sus cuotas sean gratuitas.

## Plantilla

Usa `fetch-agent/.env.example` como referencia para tu `.env` local o para Secrets en el servidor.
La clave real se introduce en `RAPIDAPI_KEY`; queda vacía en todos los ejemplos.

```dotenv
# PantryGo — plantilla; no contiene credenciales reales.
# Guarda el valor real solo en .env local o en Secrets del despliegue.
RAPIDAPI_KEY=
RAPIDAPI_MCP_URL=https://mcp.rapidapi.com
RAPIDAPI_NUTRITION_HOST=edamam-edamam-nutrition-analysis.p.rapidapi.com
RAPIDAPI_RECIPES_HOST=edamam-recipe-search.p.rapidapi.com
```

Una variable de entorno no cifra por sí sola su contenido. No subir `.env` al repositorio ni imprimir claves en los logs.
En una app web, no utilizar `NEXT_PUBLIC_` ni `VITE_` para `RAPIDAPI_KEY`.

## Configuración MCP sin claves incrustadas

`rapidapi.mcp.example.json` reúne ambos servidores bajo un único objeto `mcpServers`.
Las referencias `${VARIABLE}` de sus cabeceras las resuelve `mcp-remote` usando el entorno del proceso.
El JSON no contiene una clave real ni la obtiene por sí mismo de un archivo `.env`.

Antes de iniciar el cliente MCP, asegúrate de que su proceso herede las tres variables de las cabeceras.
En Python, `python-dotenv` puede cargar el `.env` del agente; esa carga no afecta a un cliente de escritorio ya abierto.
En un despliegue, configura los valores en el gestor de secretos del servicio que ejecuta el proceso.

La URL se mantiene literal en el JSON porque la expansión documentada de `mcp-remote` corresponde a cabeceras.
`RAPIDAPI_MCP_URL` sirve para código que construya la conexión desde el entorno.

Este archivo es un ejemplo para clientes que aceptan `mcpServers`. Codex utiliza una configuración TOML diferente.
No se han modificado los ajustes de Codex ni los de Lovable.

Referencia de sustitución de variables en cabeceras: [mcp-remote](https://www.npmjs.com/package/mcp-remote).

## Cabeceras para integraciones directas

Si el agente llama las APIs por HTTP en vez de MCP, usa los mismos valores:

```text
Nutrition Analysis:
x-api-host: valor de RAPIDAPI_NUTRITION_HOST
x-api-key: valor de RAPIDAPI_KEY

Recipe Search and Diet:
x-api-host: valor de RAPIDAPI_RECIPES_HOST
x-api-key: valor de RAPIDAPI_KEY
```

Los endpoints y parámetros REST concretos deben tomarse de la ficha de cada API en RapidAPI.
No mezclar las credenciales `app_id`/`app_key` de Edamam directo con la autenticación por cabeceras de RapidAPI.

## Clave compartida en este chat

La clave recibida no se ha copiado a estos archivos, no se ha impreso ni utilizado en consultas.
Se recomienda regenerarla en RapidAPI y guardar la nueva en `RAPIDAPI_KEY`.

Documentar estas dos conexiones no cambia el alcance acordado: TheMealDB sigue siendo la fuente de recetas del MVP.
Edamam queda preparado como integración opcional, sujeta al acceso y cuota de la cuenta.

# PantryGo en Antigravity

PantryGo busca recetas a partir de los ingredientes que la persona tiene en casa y muestra qué le falta.

## Abrir el proyecto

1. Descomprime el ZIP en una carpeta local.
2. Abre la carpeta `PantryGo` como proyecto en Antigravity.
3. Pega el [prompt de inicio](#prompt-de-inicio) en el chat del agente.

El ZIP incluye una copia del código de `main` en el commit `bb88aeb`, más las referencias de diseño y un servidor local. Para una copia con historial Git, ejecuta lo siguiente desde la carpeta donde quieras clonar el proyecto. Las referencias de diseño y el servidor local están en este ZIP.

```powershell
git clone https://github.com/erickstudio/PantryGo.git
```

## Probar la app en local

Usa Python 3.11 o superior. Desde la raíz del proyecto, ejecuta:

```powershell
python local/serve.py
```

Abre [http://127.0.0.1:8000](http://127.0.0.1:8000), pulsa **Usar ejemplo** y busca una receta. El servidor reutiliza la API del proyecto y la prueba de búsqueda requiere Internet para consultar a TheMealDB. Usa `--port 8001` si el puerto 8000 está ocupado.

Para ejecutar las pruebas automatizadas y probar el agente por terminal:

```powershell
python -m unittest discover -s fetch-agent -v
python fetch-agent/agent.py --local-test "Tengo pollo, arroz y ajo"
```

## Qué hay en la carpeta

- `public/` contiene la web actual. Envía `POST /api/recipes` con `{"query":"Tengo pollo, arroz y ajo"}`.
- `api/` contiene las rutas HTTP para buscar recetas y comprobar el servicio.
- `fetch-agent/` contiene el agente de Fetch.ai, la consulta a TheMealDB y las pruebas.
- [diseno/index.html](diseno/index.html) abre las seis pantallas de referencia. La [exportación original](diseno/referencia-original.txt) también está incluida.
- `vercel.json` configura el despliegue de la web y su API. [README.md](README.md) explica el despliegue y la conexión del agente con Agentverse.
- [docs/environment.md](docs/environment.md) y [fetch-agent/.env.example](fetch-agent/.env.example) documentan la configuración y las integraciones opcionales.

La maqueta tiene fotos, voz, registro y datos de ejemplo. Sus pantallas usan recursos externos para estilos, fuentes e imágenes. La web funcional busca por texto y devuelve una receta, los ingredientes que coinciden, los que faltan y el enlace a la fuente.

## Credenciales y despliegue

TheMealDB es la fuente activa. La demo local usa su clave de desarrollo `1` por defecto. Mantén las credenciales privadas en el servicio que las necesite o en un archivo local ignorado por Git.

El proceso persistente de Fetch.ai usa un `AGENT_SEED` privado y estable. Ese valor conserva la dirección del agente. La versión actual funciona sin una clave de API de Fetch.ai o ASI:One para buscar recetas. Agentverse necesita su propia conexión. La web y la API pueden vivir en Vercel.

Los archivos de configuración de RapidAPI y Edamam son ejemplos. Open Food Facts queda como integración futura.

## Prompt de inicio

> Lee AGENTS.md y este documento. Abre esta carpeta como PantryGo y comprueba que la web y su API funcionan en local. Ejecuta las pruebas, abre la demo, busca con “pollo, arroz, ajo” y comprueba qué ingredientes coinciden y cuáles faltan. Usa diseno/index.html como referencia para adaptar el frontend: conserva la paleta cálida, la tipografía editorial y la jerarquía de las tarjetas. Conecta el formulario a la API existente y muestra datos reales y su fuente. Deja foto, voz, cuenta y datos nutricionales en la maqueta hasta que tengan una integración funcional. Conserva el despliegue de la web en Vercel y el proceso de Fetch.ai por separado. Trabaja en local y dime cómo verificar el resultado.

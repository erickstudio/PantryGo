(function () {
  const i18n = window.PantryI18n;
  let currentLang = i18n.detectLang();

  const langSelect = document.querySelector('#privacy-lang-select');
  const providersList = document.querySelector('#privacy-providers-list');

  const PROVIDERS = [
    {
      name: 'TheMealDB',
      url: 'https://www.themealdb.com/',
      desc: {
        es: 'Catálogo de recetas, ingredientes y pasos de preparación.',
        en: 'Recipe catalog, ingredients, and cooking instructions.',
        pt: 'Catálogo de receitas, ingredientes e modo de preparo.',
        fr: 'Catalogue de recettes, ingrédients et étapes de préparation.',
      },
    },
    {
      name: 'Open Food Facts (ODbL)',
      url: 'https://world.openfoodfacts.org/',
      desc: {
        es: 'Búsqueda de productos y lectura por código de barras (EAN/UPC).',
        en: 'Food product search and barcode (EAN/UPC) lookups.',
        pt: 'Busca de produtos alimentícios e leitura por código de barras (EAN/UPC).',
        fr: 'Recherche de produits alimentaires et lecture de codes-barres (EAN/UPC).',
      },
    },
    {
      name: 'Edamam (via RapidAPI)',
      url: 'https://www.edamam.com/',
      desc: {
        es: 'Recetas adicionales y cálculo nutricional de listas de ingredientes.',
        en: 'Extended recipe discovery and ingredient list nutrition analysis.',
        pt: 'Receitas adicionais e análise nutricional de listas de ingredientes.',
        fr: 'Recettes complémentaires et analyse nutritionnelle des listes d’ingrédients.',
      },
    },
    {
      name: 'Google Gemini',
      url: 'https://ai.google.dev/',
      desc: {
        es: 'Asistencia opcional de solo texto con ingredientes normalizados y recetas permitidas (sin audio, historial completo ni datos personales).',
        en: 'Optional text-only assistance using normalized ingredients and allowed recipes (no audio, full chat history, or personal data).',
        pt: 'Assistência opcional apenas em texto com ingredientes normalizados e receitas permitidas (sem áudio ou dados pessoais).',
        fr: 'Assistance textuelle optionnelle utilisant uniquement des ingrédients normalisés et recettes autorisées (sans audio ni données personnelles).',
      },
    },
    {
      name: 'Fetch.ai / ASI:One',
      url: 'https://asi1.ai/',
      desc: {
        es: 'Procesamiento opcional de lenguaje natural para el asistente cuando está configurado en servidor.',
        en: 'Optional natural-language processing for the assistant when enabled on the server.',
        pt: 'Processamento opcional de linguagem natural para o assistente quando configurado no servidor.',
        fr: 'Traitement optionnel en langage naturel pour l’assistant lorsqu’il est configuré sur le serveur.',
      },
    },
  ];

  function renderProviders() {
    if (!providersList) return;
    providersList.replaceChildren();
    PROVIDERS.forEach((provider) => {
      const li = document.createElement('li');
      const link = document.createElement('a');
      link.href = provider.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.textContent = provider.name;

      const text = document.createTextNode(` — ${provider.desc[currentLang] || provider.desc.es}`);
      li.appendChild(link);
      li.appendChild(text);
      providersList.appendChild(li);
    });
  }

  function applyTranslations() {
    const copy = i18n.get(currentLang);
    document.documentElement.lang = currentLang;
    document.title = copy.privacyTitle;
    if (langSelect) langSelect.value = currentLang;

    document.querySelectorAll('[data-i18n]').forEach((node) => {
      const key = node.getAttribute('data-i18n');
      if (typeof copy[key] === 'string') node.textContent = copy[key];
    });

    renderProviders();
    document.documentElement.classList.remove('i18n-pending');
  }

  if (langSelect) {
    langSelect.addEventListener('change', (e) => {
      const next = e.target.value;
      if (!i18n.SUPPORTED.includes(next)) return;
      currentLang = next;
      try {
        window.localStorage.setItem('pantrygo_lang', next);
      } catch (_err) {
        // Ignore private browsing storage error.
      }
      applyTranslations();
    });
  }

  applyTranslations();
})();

(function () {
  const i18n = window.PantryI18n;
  let currentLang = i18n.detectLang();
  let healthSnapshot = null;

  const selectedSet = new Set();
  const customItems = [];

  const statusPill = document.querySelector('#service-status');
  const statusText = document.querySelector('#service-status-text');
  const chipGrid = document.querySelector('#quick-chip-grid');
  const countPill = document.querySelector('#quick-selected-count');
  const addForm = document.querySelector('#quick-add-form');
  const addInput = document.querySelector('#quick-add-input');
  const launchBtn = document.querySelector('#quick-launch-btn');
  const apiBadgesWrap = document.querySelector('#landing-api-badges');
  const fetchLinksWrap = document.querySelector('#eco-fetch-links');
  const fetchBadge = document.querySelector('#eco-fetch-badge');
  const edamamBadge = document.querySelector('#eco-edamam-badge');

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function t() {
    return i18n.get(currentLang);
  }

  function initSelection() {
    selectedSet.clear();
    const palette = t().quickPaletteIngredients;
    palette.slice(0, 3).forEach((item) => selectedSet.add(item));
  }

  function renderChips() {
    const copy = t();
    const allItems = [...copy.quickPaletteIngredients, ...customItems];
    chipGrid.replaceChildren();
    allItems.forEach((name, idx) => {
      const selected = selectedSet.has(name);
      const washClass = idx % 3 === 0 ? 'is-peach' : (idx % 3 === 1 ? 'is-mint' : 'is-butter');
      const btn = element('button', name, `chip ${selected ? 'is-selected' : washClass}`);
      btn.type = 'button';
      btn.setAttribute('aria-pressed', selected ? 'true' : 'false');
      btn.addEventListener('click', () => {
        if (selectedSet.has(name)) selectedSet.delete(name);
        else selectedSet.add(name);
        renderChips();
      });
      chipGrid.append(btn);
    });
    countPill.textContent = i18n.format(copy.quickSelectedCount, { n: selectedSet.size });
  }

  function renderHealth() {
    const copy = t();
    if (!healthSnapshot) return;
    const providers = healthSnapshot.providers || {};
    const order = ['themealdb', 'openfoodfacts', 'edamam_recipes', 'edamam_nutrition'];
    apiBadgesWrap.replaceChildren();
    for (const id of order) {
      const info = providers[id];
      const ok = info ? Boolean(info.configured) : false;
      const badge = element('span', null, `api-badge ${ok ? 'is-ok' : 'is-warn'}`);
      badge.append(
        element('span', null, 'api-badge-dot'),
        element('span', `${copy.providerNames[id]} · ${ok ? copy.statusLabels.completed : copy.statusLabels.not_configured}`),
      );
      apiBadgesWrap.append(badge);
    }

    const agent = healthSnapshot.agent || {};
    if (fetchBadge) {
      fetchBadge.className = `api-badge ${agent.llm_configured || agent.asi1_url ? 'is-ok' : 'is-warn'}`;
      const label = agent.llm_configured
        ? `${agent.llm_provider.toUpperCase()} (${agent.llm_model})`
        : copy.engineLocal;
      fetchBadge.replaceChildren(element('span', null, 'api-badge-dot'), element('span', label));
    }

    if (fetchLinksWrap) {
      fetchLinksWrap.replaceChildren();
      if (agent.asi1_url) {
        const a1 = element('a', copy.openAsiLink, 'text-link');
        a1.href = agent.asi1_url;
        a1.target = '_blank';
        a1.rel = 'noopener noreferrer';
        fetchLinksWrap.append(a1);
      }
      if (agent.agentverse_url) {
        const a2 = element('a', copy.openAgentverseLink, 'text-link');
        a2.href = agent.agentverse_url;
        a2.target = '_blank';
        a2.rel = 'noopener noreferrer';
        fetchLinksWrap.append(a2);
      }
      if (!fetchLinksWrap.childNodes.length) {
        const appLink = element('a', copy.navOpenApp, 'text-link');
        appLink.href = '/app.html';
        fetchLinksWrap.append(appLink);
      }
    }

    if (edamamBadge) {
      const edOk = Boolean((providers.edamam_recipes || {}).configured);
      edamamBadge.className = `api-badge ${edOk ? 'is-ok' : 'is-warn'}`;
      edamamBadge.replaceChildren(
        element('span', null, 'api-badge-dot'),
        element('span', `RapidAPI · ${edOk ? copy.statusLabels.completed : copy.statusLabels.not_configured}`),
      );
    }
  }

  function applyLanguage(lang) {
    currentLang = i18n.SUPPORTED.includes(lang) ? lang : 'es';
    try {
      localStorage.setItem('pantrygo_lang', currentLang);
    } catch {}
    document.documentElement.lang = currentLang;
    const copy = t();
    document.title = copy.landingTitle;
    const metaDesc = document.querySelector('#meta-description');
    if (metaDesc) metaDesc.setAttribute('content', copy.landingDesc);

    document.querySelectorAll('.lang-btn').forEach((btn) => {
      btn.setAttribute('aria-pressed', btn.dataset.lang === currentLang ? 'true' : 'false');
    });
    document.querySelectorAll('[data-i18n]').forEach((node) => {
      const key = node.dataset.i18n;
      if (copy[key]) node.textContent = copy[key];
    });
    document.querySelectorAll('[data-i18n-placeholder]').forEach((node) => {
      const key = node.dataset.i18nPlaceholder;
      if (copy[key]) node.setAttribute('placeholder', copy[key]);
    });

    if (healthSnapshot && healthSnapshot.ok && statusPill) {
      statusPill.dataset.state = 'ok';
      statusText.textContent = copy.statusOk;
    }

    initSelection();
    renderChips();
    renderHealth();
  }

  document.querySelectorAll('.lang-btn').forEach((btn) => {
    btn.addEventListener('click', () => applyLanguage(btn.dataset.lang));
  });

  addForm.addEventListener('submit', (e) => {
    e.preventDefault();
    const val = addInput.value.trim();
    if (!val) return;
    if (!t().quickPaletteIngredients.includes(val) && !customItems.includes(val)) {
      customItems.push(val);
    }
    selectedSet.add(val);
    addInput.value = '';
    renderChips();
  });

  launchBtn.addEventListener('click', () => {
    const chosen = Array.from(selectedSet);
    const palette = t().quickPaletteIngredients;
    const items = (chosen.length ? chosen : palette.slice(0, 3)).map((name) => ({
      name,
      zone: 'nevera',
      checked: true,
    }));
    try {
      localStorage.setItem('pantrygo_pantry', JSON.stringify(items));
    } catch {}
    window.location.href = '/app.html?autorun=1';
  });

  async function checkHealth() {
    const copy = t();
    try {
      const resp = await fetch('/api/health', { cache: 'no-store' });
      if (!resp.ok) throw new Error('Health failed');
      const data = await resp.json();
      if (data && data.ok) {
        healthSnapshot = data;
        statusPill.dataset.state = 'ok';
        statusText.textContent = copy.statusOk;
        renderHealth();
        return;
      }
      throw new Error('Health not ok');
    } catch {
      statusPill.dataset.state = 'warn';
      statusText.textContent = copy.statusWarn;
    }
  }

  applyLanguage(currentLang);
  checkHealth();
})();

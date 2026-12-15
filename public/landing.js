(function () {
  const i18n = window.PantryI18n;
  let currentLang = i18n.detectLang();

  const selectedSet = new Set();
  const customItems = [];

  const langSelect = document.querySelector('#landing-lang-select');
  const mobileMenuBtn = document.querySelector('#mobile-menu-btn');
  const mobileNavDrawer = document.querySelector('#mobile-nav-drawer');
  const chipGrid = document.querySelector('#quick-chip-grid');
  const countPill = document.querySelector('#quick-selected-count');
  const addForm = document.querySelector('#quick-add-form');
  const addInput = document.querySelector('#quick-add-input');
  const launchBtn = document.querySelector('#quick-launch-btn');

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
    if (langSelect) langSelect.value = currentLang;

    document.querySelectorAll('[data-i18n]').forEach((node) => {
      const key = node.dataset.i18n;
      if (copy[key]) node.textContent = copy[key];
    });
    document.querySelectorAll('[data-i18n-placeholder]').forEach((node) => {
      const key = node.dataset.i18nPlaceholder;
      if (copy[key]) node.setAttribute('placeholder', copy[key]);
    });

    initSelection();
    renderChips();
    document.documentElement.classList.remove('i18n-pending');
  }

  if (langSelect) {
    langSelect.addEventListener('change', (e) => applyLanguage(e.target.value));
  }

  if (mobileMenuBtn && mobileNavDrawer) {
    mobileMenuBtn.addEventListener('click', () => {
      const isOpen = mobileNavDrawer.hidden === false;
      mobileNavDrawer.hidden = isOpen;
      mobileMenuBtn.setAttribute('aria-expanded', isOpen ? 'false' : 'true');
    });
    mobileNavDrawer.querySelectorAll('a').forEach((link) => {
      link.addEventListener('click', () => {
        mobileNavDrawer.hidden = true;
        mobileMenuBtn.setAttribute('aria-expanded', 'false');
      });
    });
  }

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

  applyLanguage(currentLang);
})();

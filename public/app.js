(function () {
  const i18n = window.PantryI18n;
  let currentLang = i18n.detectLang();
  let currentView = 'agent';
  let recipeFilter = 'all';
  let pantryCategory = 'all';
  let healthSnapshot = null;
  let pantryItems = [];
  let chatHistory = [];
  let currentRecipes = [];
  let currentAdditionalRecipes = [];
  let expandedRecipeKey = null;
  let lastProductsData = null;
  let lastNutritionData = null;

  let cameraStream = null;
  let cameraTimer = null;
  let recognition = null;
  let isListening = false;

  const statusPill = document.querySelector('#service-status');
  const statusText = document.querySelector('#service-status-text');
  const sidebarPantryCount = document.querySelector('#sidebar-pantry-count');
  const sidebarFetchStatus = document.querySelector('#sidebar-fetch-status');
  const sidebarFetchLinks = document.querySelector('#sidebar-fetch-links');
  const agentApiBadges = document.querySelector('#agent-api-badges');

  const chatForm = document.querySelector('#chat-form');
  const chatInput = document.querySelector('#chat-input');
  const chatSubmitBtn = document.querySelector('#chat-submit-btn');
  const voiceBtn = document.querySelector('#voice-btn');
  const voiceBtnLabel = document.querySelector('#voice-btn-label');
  const voiceNotice = document.querySelector('#voice-notice');
  const activeChipsWrap = document.querySelector('#agent-active-chips');
  const promptChipsWrap = document.querySelector('#prompt-chips');
  const chatMessagesEl = document.querySelector('#chat-messages');
  const agentRecipesGrid = document.querySelector('#agent-recipes-grid');
  const seeAllRecipesBtn = document.querySelector('#see-all-recipes-btn');

  const detailedRecipesList = document.querySelector('#detailed-recipes-list');
  const rfilterAllBtn = document.querySelector('#rfilter-all');

  const pantryAddForm = document.querySelector('#pantry-add-form');
  const pantryAddInput = document.querySelector('#pantry-add-input');
  const pantryZoneSelect = document.querySelector('#pantry-zone-select');
  const pantryListEl = document.querySelector('#pantry-list');
  const pantryCatAllBtn = document.querySelector('#pcat-all');
  const pantryAskBtn = document.querySelector('#pantry-ask-btn');
  const pantryWarn = document.querySelector('#pantry-warn');

  const productForm = document.querySelector('#product-form');
  const productInput = document.querySelector('#product-input');
  const productSubmitBtn = document.querySelector('#product-submit-btn');
  const productsResultsEl = document.querySelector('#products-results');
  const cameraScanBtn = document.querySelector('#camera-scan-btn');
  const cameraBtnLabel = document.querySelector('#camera-btn-label');
  const cameraBox = document.querySelector('#camera-box');
  const cameraVideo = document.querySelector('#camera-video');
  const cameraStatus = document.querySelector('#camera-status');
  const cameraNotice = document.querySelector('#camera-notice');

  const nutritionForm = document.querySelector('#nutrition-form');
  const nutritionInput = document.querySelector('#nutrition-input');
  const nutritionSubmitBtn = document.querySelector('#nutrition-submit-btn');
  const nutritionResultsEl = document.querySelector('#nutrition-results');

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function safeHttpsUrl(rawUrl, allowedHosts) {
    if (!rawUrl || typeof rawUrl !== 'string') return null;
    try {
      const parsed = new URL(rawUrl);
      if (parsed.protocol !== 'https:') return null;
      if (allowedHosts && allowedHosts.length > 0) {
        const host = parsed.hostname.toLowerCase();
        const ok = allowedHosts.some((h) => host === h || host.endsWith('.' + h));
        if (!ok) return null;
      }
      return parsed.href;
    } catch {
      return null;
    }
  }

  function t() {
    return i18n.get(currentLang);
  }

  function loadPantry() {
    try {
      const raw = localStorage.getItem('pantrygo_pantry');
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed) && parsed.length) {
          return parsed
            .filter((x) => x && typeof x.name === 'string' && x.name.trim())
            .map((x) => ({
              name: x.name.trim(),
              zone: x.zone === 'despensa' ? 'despensa' : 'nevera',
              checked: x.checked !== false,
            }));
        }
      }
    } catch {}
    return t().defaultPantry.map((x) => ({ ...x }));
  }

  function savePantry() {
    try {
      localStorage.setItem('pantrygo_pantry', JSON.stringify(pantryItems));
    } catch {}
  }

  function checkedNames() {
    return pantryItems.filter((x) => x.checked).map((x) => x.name);
  }

  function stopCamera() {
    if (cameraTimer) {
      clearInterval(cameraTimer);
      cameraTimer = null;
    }
    if (cameraStream) {
      cameraStream.getTracks().forEach((tr) => tr.stop());
      cameraStream = null;
    }
    cameraBox.hidden = true;
    cameraBtnLabel.textContent = t().scanCameraBtn;
    cameraScanBtn.classList.remove('is-active');
  }

  function switchView(view) {
    const valid = ['agent', 'recipes', 'pantry', 'scanner'];
    currentView = valid.includes(view) ? view : 'agent';
    if (currentView !== 'scanner') stopCamera();

    document.querySelectorAll('.app-view').forEach((sec) => {
      sec.hidden = sec.id !== `view-${currentView}`;
    });
    document.querySelectorAll('.sidebar-nav-btn, .mobile-nav-btn').forEach((btn) => {
      if (btn.dataset.view === currentView) btn.setAttribute('aria-current', 'page');
      else btn.removeAttribute('aria-current');
    });
    if (window.location.hash !== `#${currentView}`) {
      history.replaceState(null, '', `#${currentView}`);
    }
  }

  function renderPantryUI() {
    const copy = t();
    const active = checkedNames();
    sidebarPantryCount.textContent = i18n.format(copy.sidebarPantryCount, { n: pantryItems.length });
    pantryCatAllBtn.textContent = i18n.format(copy.pantryCatAll, { n: pantryItems.length });
    pantryAskBtn.textContent = i18n.format(copy.pantryCheckBtn, { n: active.length });

    // Agent active chips
    activeChipsWrap.replaceChildren();
    pantryItems.forEach((item, idx) => {
      if (!item.checked) return;
      const wash = idx % 3 === 0 ? 'is-peach' : (idx % 3 === 1 ? 'is-mint' : 'is-butter');
      const chip = element('span', null, `chip ${wash}`);
      chip.append(element('span', item.name));
      const rm = element('button', null, 'chip-remove');
      rm.type = 'button';
      rm.setAttribute('aria-label', item.name);
      rm.append(element('span', 'close', 'material-symbols-outlined'));
      rm.addEventListener('click', () => {
        item.checked = false;
        savePantry();
        renderPantryUI();
      });
      chip.append(rm);
      activeChipsWrap.append(chip);
    });

    // Pantry list
    pantryListEl.replaceChildren();
    pantryItems.forEach((item, index) => {
      if (pantryCategory !== 'all' && item.zone !== pantryCategory) return;
      const li = element('li', null, 'pantry-row');
      const label = document.createElement('label');
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = item.checked;
      cb.addEventListener('change', () => {
        item.checked = cb.checked;
        savePantry();
        renderPantryUI();
      });
      const textWrap = document.createElement('div');
      textWrap.style.display = 'flex';
      textWrap.style.flexDirection = 'column';
      textWrap.append(
        element('span', item.name, null),
        element('span', item.zone === 'despensa' ? copy.pantryZonePantry : copy.pantryZoneFridge, 'card-note'),
      );
      label.append(cb, textWrap);

      const rmBtn = element('button', null, 'chip-remove');
      rmBtn.type = 'button';
      rmBtn.setAttribute('aria-label', item.name);
      rmBtn.append(element('span', 'close', 'material-symbols-outlined'));
      rmBtn.addEventListener('click', () => {
        pantryItems.splice(index, 1);
        savePantry();
        renderPantryUI();
      });

      li.append(label, rmBtn);
      pantryListEl.append(li);
    });
  }

  function renderPromptChips() {
    const copy = t();
    promptChipsWrap.replaceChildren();
    copy.promptChips.forEach((text, idx) => {
      const wash = idx % 3 === 0 ? 'is-peach' : (idx % 3 === 1 ? 'is-mint' : 'is-butter');
      const btn = element('button', text, `chip ${wash}`);
      btn.type = 'button';
      btn.addEventListener('click', () => {
        chatInput.value = text;
        sendAgentMessage(text);
      });
      promptChipsWrap.append(btn);
    });
  }

  function renderHealthUI() {
    const copy = t();
    if (!healthSnapshot) return;
    const providers = healthSnapshot.providers || {};
    agentApiBadges.replaceChildren();
    for (const id of ['themealdb', 'openfoodfacts', 'edamam_recipes', 'edamam_nutrition']) {
      const ok = Boolean((providers[id] || {}).configured);
      const badge = element('span', null, `api-badge ${ok ? 'is-ok' : 'is-warn'}`);
      badge.append(
        element('span', null, 'api-badge-dot'),
        element('span', `${copy.providerNames[id]} · ${ok ? copy.statusLabels.completed : copy.statusLabels.not_configured}`),
      );
      agentApiBadges.append(badge);
    }

    const agent = healthSnapshot.agent || {};
    sidebarFetchStatus.textContent = agent.llm_configured
      ? `${copy.engineAsi} (${agent.llm_model})`
      : copy.engineLocal;

    sidebarFetchLinks.replaceChildren();
    if (agent.asi1_url) {
      const a1 = element('a', copy.openAsiLink, 'text-link');
      a1.href = agent.asi1_url;
      a1.target = '_blank';
      a1.rel = 'noopener noreferrer';
      sidebarFetchLinks.append(a1);
    }
    if (agent.agentverse_url) {
      const a2 = element('a', copy.openAgentverseLink, 'text-link');
      a2.href = agent.agentverse_url;
      a2.target = '_blank';
      a2.rel = 'noopener noreferrer';
      sidebarFetchLinks.append(a2);
    }
  }

  function renderConversation() {
    const copy = t();
    chatMessagesEl.replaceChildren();
    if (!chatHistory.length) {
      chatMessagesEl.append(element('p', copy.conversationEmpty, 'card-note'));
      return;
    }
    chatHistory.forEach((turn) => {
      const box = element('article', null, `chat-msg ${turn.role === 'user' ? 'is-user' : 'is-agent'}`);
      const meta = element('div', null, 'chat-msg-meta');
      if (turn.role === 'user') {
        meta.append(element('span', copy.userLabel));
      } else {
        const engineLabel = turn.engine && turn.engine !== 'pantrygo-grounded' && turn.engine !== 'deterministic-grounded'
          ? `${copy.agentLabel} · ${turn.engine.toUpperCase()} (${turn.model})`
          : copy.agentLabel;
        meta.append(element('span', engineLabel));
        if (typeof turn.latency_ms === 'number') {
          meta.append(element('span', `${turn.latency_ms} ms`, 'tabular-nums'));
        }
      }
      box.append(meta, element('p', turn.content, 'chat-msg-text'));

      if (Array.isArray(turn.tool_trace) && turn.tool_trace.length) {
        const trace = element('div', null, 'tool-trace-row');
        trace.append(element('span', copy.toolTraceLabel, 'card-note'));
        turn.tool_trace.forEach((tr) => {
          const cls = tr.status === 'completed' ? 'is-ok' : (tr.status === 'auth_error' ? 'is-err' : 'is-warn');
          const b = element('span', null, `api-badge ${cls}`);
          const stLabel = copy.statusLabels[tr.status] || tr.status;
          b.append(
            element('span', null, 'api-badge-dot'),
            element('span', `${tr.tool} · ${stLabel} (${tr.count})`),
          );
          trace.append(b);
        });
        box.append(trace);
      }

      chatMessagesEl.append(box);
    });
  }

  function allMergedRecipes() {
    return [...currentRecipes, ...currentAdditionalRecipes];
  }

  function renderAgentRecipesPreview() {
    const copy = t();
    const merged = allMergedRecipes();
    agentRecipesGrid.replaceChildren();
    if (!merged.length) {
      seeAllRecipesBtn.hidden = true;
      agentRecipesGrid.append(element('p', copy.noRecipesYet, 'card-note'));
      return;
    }

    seeAllRecipesBtn.hidden = false;
    seeAllRecipesBtn.textContent = i18n.format(copy.seeAllRecipesLink, { n: merged.length });

    merged.slice(0, 6).forEach((rec, idx) => {
      const card = element('article', null, 'recipe-card');
      const top = document.createElement('div');
      const imgUrl = safeHttpsUrl(rec.image_url);
      if (imgUrl) {
        const media = element('div', null, 'recipe-card-media');
        const img = document.createElement('img');
        img.src = imgUrl;
        img.alt = rec.recipe_name;
        img.loading = 'lazy';
        media.append(img);
        top.append(media);
      }
      const body = element('div', null, 'recipe-card-body');
      const pct = Math.round((rec.coverage || 0) * 100);
      const meta = element('div', null, 'recipe-card-meta');
      meta.append(
        element('span', i18n.format(copy.inHomeBadge, { pct }), `match-badge tabular-nums ${pct >= 50 ? 'is-high' : ''}`),
        element('span', rec.provider || 'TheMealDB', 'card-note'),
      );
      const matchedLen = (rec.matched || []).length;
      const missingLen = (rec.missing || []).length;
      const summary = `${i18n.format(copy.matchedHeading, { n: matchedLen })} · ${i18n.format(copy.missingHeading, { n: missingLen })}`;
      body.append(meta, element('h3', rec.recipe_name), element('p', summary, 'recipe-card-desc tabular-nums'));
      top.append(body);
      card.append(top);

      const footer = element('div', null, 'recipe-card-footer');
      const subInfo = [rec.category, rec.area].filter(Boolean).join(' · ') || i18n.format(copy.ingredientsCountLabel, { n: matchedLen + missingLen });
      footer.append(element('span', subInfo, 'card-note'));
      const openBtn = element('button', copy.toggleStepsShow, 'btn btn-primary btn-sm');
      openBtn.type = 'button';
      openBtn.addEventListener('click', () => {
        expandedRecipeKey = rec.id || `rec-${idx}`;
        switchView('recipes');
        renderDetailedRecipes();
      });
      footer.append(openBtn);
      card.append(footer);
      agentRecipesGrid.append(card);
    });
  }

  function renderDetailedRecipes() {
    const copy = t();
    const merged = allMergedRecipes();
    rfilterAllBtn.textContent = i18n.format(copy.filterAll, { n: merged.length });
    detailedRecipesList.replaceChildren();

    if (!merged.length) {
      const box = element('div', null, 'panel-card');
      box.append(element('p', copy.recipesEmptyState, 'card-sub'));
      const btn = element('button', copy.queryWithPantryBtn, 'btn btn-primary btn-sm');
      btn.type = 'button';
      btn.style.alignSelf = 'flex-start';
      btn.addEventListener('click', () => {
        switchView('agent');
        sendAgentMessage('');
      });
      box.append(btn);
      detailedRecipesList.append(box);
      return;
    }

    let list = [...merged];
    if (recipeFilter === 'best') {
      list.sort((a, b) => (b.coverage || 0) - (a.coverage || 0));
    } else if (recipeFilter === 'video') {
      list = list.filter((r) => Boolean(safeHttpsUrl(r.youtube_url, ['youtube.com', 'youtu.be'])));
    }

    if (!list.length) {
      detailedRecipesList.append(element('p', copy.recipesEmptyState, 'notice-box'));
      return;
    }

    list.forEach((rec, idx) => {
      const key = rec.id || `rec-${idx}`;
      const isExpanded = expandedRecipeKey === key;
      const card = element('article', null, 'detailed-card');

      const imgUrl = safeHttpsUrl(rec.image_url);
      const top = element('div', null, imgUrl ? 'detailed-top' : 'detailed-top no-img');
      if (imgUrl) {
        const media = element('div', null, 'detailed-media');
        const img = document.createElement('img');
        img.src = imgUrl;
        img.alt = rec.recipe_name;
        img.loading = 'lazy';
        media.append(img);
        top.append(media);
      }

      const info = element('div', null, 'detailed-info');
      const pct = Math.round((rec.coverage || 0) * 100);
      const matched = rec.matched || [];
      const missing = rec.missing || [];
      const topMeta = element('div', null, 'recipe-card-meta');
      const tags = [rec.provider || 'TheMealDB', rec.category, rec.area].filter(Boolean).join(' · ');
      topMeta.append(
        element('span', tags, 'kicker'),
        element('span', i18n.format(copy.inHomeBadge, { pct }), `match-badge tabular-nums ${pct >= 50 ? 'is-high' : ''}`),
      );

      const descParts = [
        i18n.format(copy.matchedHeading, { n: matched.length }),
        i18n.format(copy.missingHeading, { n: missing.length }),
      ];
      if (rec.calories_per_serving) descParts.push(`${rec.calories_per_serving} kcal`);
      if (rec.total_time_min) descParts.push(`${rec.total_time_min} min`);

      const actions = element('div', null, 'detailed-actions');
      const toggleBtn = element('button', isExpanded ? copy.toggleStepsHide : copy.toggleStepsShow, 'text-link');
      toggleBtn.type = 'button';
      toggleBtn.style.background = 'none';
      toggleBtn.style.border = '0';
      toggleBtn.style.cursor = 'pointer';
      toggleBtn.style.padding = '0';
      toggleBtn.addEventListener('click', () => {
        expandedRecipeKey = isExpanded ? null : key;
        renderDetailedRecipes();
      });

      const linkRow = document.createElement('div');
      linkRow.style.display = 'flex';
      linkRow.style.gap = '8px';
      linkRow.style.flexWrap = 'wrap';

      const ytHref = safeHttpsUrl(rec.youtube_url, ['youtube.com', 'youtu.be']);
      if (ytHref) {
        const yt = element('a', copy.watchVideoBtn, 'btn btn-secondary btn-sm');
        yt.href = ytHref;
        yt.target = '_blank';
        yt.rel = 'noopener noreferrer';
        linkRow.append(yt);
      }

      const srcHref = safeHttpsUrl(rec.source_url);
      if (srcHref) {
        const src = element('a', copy.viewSourceBtn, 'btn btn-primary btn-sm');
        src.href = srcHref;
        src.target = '_blank';
        src.rel = 'noopener noreferrer';
        linkRow.append(src);
      }

      actions.append(toggleBtn, linkRow);
      info.append(topMeta, element('h3', rec.recipe_name), element('p', descParts.join(' · '), 'card-sub tabular-nums'), actions);
      top.append(info);
      card.append(top);

      if (isExpanded) {
        const drawer = element('div', null, 'steps-drawer');
        const split = element('div', null, 'ing-split');

        const haveBox = element('div', null, 'ing-box');
        haveBox.append(element('h4', i18n.format(copy.matchedHeading, { n: matched.length })));
        if (!matched.length) {
          haveBox.append(element('p', copy.noneMatched, 'card-note'));
        } else {
          const ul = element('ul', null, 'ing-ul');
          matched.forEach((m) => {
            const li = document.createElement('li');
            li.append(element('span', m.name), element('span', m.measure || copy.unknownMeasure, 'card-note'));
            ul.append(li);
          });
          haveBox.append(ul);
        }

        const missBox = element('div', null, 'ing-box');
        missBox.append(element('h4', i18n.format(copy.missingHeading, { n: missing.length })));
        if (!missing.length) {
          missBox.append(element('p', copy.noneMissing, 'card-note'));
        } else {
          const ul = document.createElement('ul', null, 'ing-ul');
          missing.forEach((m) => {
            const li = document.createElement('li');
            li.append(element('span', m.name), element('span', m.measure || copy.unknownMeasure, 'card-note'));
            ul.append(li);
          });
          missBox.append(ul);
        }

        split.append(haveBox, missBox);
        drawer.append(split);

        drawer.append(element('h4', copy.stepsHeading, null));
        const steps = Array.isArray(rec.steps) ? rec.steps : [];
        if (steps.length) {
          const ol = element('ol', null, 'steps-ol');
          steps.forEach((step) => ol.append(element('li', step)));
          drawer.append(ol);
        } else {
          drawer.append(element('p', copy.noStepsText, 'card-note'));
        }
        card.append(drawer);
      }

      detailedRecipesList.append(card);
    });
  }

  function renderProductsResults(data) {
    const copy = t();
    productsResultsEl.replaceChildren();
    if (!data) return;
    const products = Array.isArray(data.products) ? data.products : [];
    if (!products.length) {
      productsResultsEl.append(element('p', copy.productsEmpty, 'notice-box'));
      return;
    }

    products.forEach((prod) => {
      const card = element('article', null, 'product-card');
      const top = element('div', null, 'product-top');
      const imgUrl = safeHttpsUrl(prod.image_url, ['openfoodfacts.org']);
      if (imgUrl) {
        const img = document.createElement('img');
        img.className = 'product-thumb';
        img.src = imgUrl;
        img.alt = prod.name || 'Open Food Facts';
        img.loading = 'lazy';
        top.append(img);
      }

      const info = document.createElement('div');
      info.style.display = 'flex';
      info.style.flexDirection = 'column';
      info.style.gap = '6px';
      const badges = element('div', null, 'nutri-badges');
      if (prod.nutriscore_grade) {
        badges.append(
          element(
            'span',
            i18n.format(copy.nutriScore, { grade: prod.nutriscore_grade.toUpperCase() }),
            `nutri-pill grade-${prod.nutriscore_grade}`,
          ),
        );
      }
      if (prod.nova_group) {
        badges.append(element('span', i18n.format(copy.novaGroup, { group: prod.nova_group }), 'nutri-pill'));
      }
      if (badges.childNodes.length) info.append(badges);
      info.append(element('strong', prod.name || prod.code));
      if (prod.brands) info.append(element('span', prod.brands, 'card-note'));
      top.append(info);
      card.append(top);

      const nutriments = prod.nutriments_100g || {};
      const keys = Object.keys(nutriments);
      if (keys.length) {
        const nutGrid = element('div', null, 'nutriment-grid tabular-nums');
        keys.forEach((k) => {
          const label = copy.metricLabels[k] || k;
          const unit = k === 'kcal' ? 'kcal' : 'g';
          nutGrid.append(element('span', `${label}: ${nutriments[k]} ${unit}`));
        });
        card.append(nutGrid);
      }

      const footer = element('div', null, 'recipe-card-footer');
      const addBtn = element('button', copy.addToPantryBtn, 'btn btn-secondary btn-sm');
      addBtn.type = 'button';
      addBtn.addEventListener('click', () => {
        const label = (prod.name || prod.code).split(',')[0].trim().slice(0, 40);
        if (label && !pantryItems.some((p) => p.name.toLowerCase() === label.toLowerCase())) {
          pantryItems.unshift({ name: label, zone: 'despensa', checked: true });
          savePantry();
          renderPantryUI();
        }
        addBtn.textContent = copy.addedToPantryBtn;
      });
      footer.append(addBtn);

      const href = safeHttpsUrl(prod.source_url, ['openfoodfacts.org']);
      if (href) {
        const link = element('a', copy.viewOffProduct, 'text-link');
        link.href = href;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        footer.append(link);
      }
      card.append(footer);
      productsResultsEl.append(card);
    });
  }

  function renderNutritionResults(data) {
    const copy = t();
    nutritionResultsEl.replaceChildren();
    if (!data) return;

    if (data.status === 'auth_error') {
      nutritionResultsEl.append(element('p', copy.nutritionAuthNote, 'notice-box is-error'));
      return;
    }
    if (data.status === 'not_configured') {
      nutritionResultsEl.append(element('p', copy.nutritionNotConfigured, 'notice-box'));
      return;
    }
    if (data.status !== 'completed') {
      nutritionResultsEl.append(element('p', copy.nutritionEmpty, 'notice-box'));
      return;
    }

    const grid = element('div', null, 'nutrition-stats-grid');
    if (typeof data.calories === 'number') {
      const box = element('div', null, 'nutrition-stat');
      box.append(element('span', copy.caloriesLabel, 'card-note'), element('strong', `${data.calories} kcal`, 'tabular-nums'));
      grid.append(box);
    }
    if (typeof data.total_weight_g === 'number') {
      const box = element('div', null, 'nutrition-stat');
      box.append(element('span', copy.weightLabel, 'card-note'), element('strong', `${data.total_weight_g} g`, 'tabular-nums'));
      grid.append(box);
    }
    (data.nutrients || []).forEach((n) => {
      const box = element('div', null, 'nutrition-stat');
      box.append(element('span', n.label, 'card-note'), element('strong', `${n.quantity} ${n.unit}`, 'tabular-nums'));
      grid.append(box);
    });
    nutritionResultsEl.append(grid);
  }

  async function sendAgentMessage(rawText) {
    const copy = t();
    const msg = String(rawText || '').trim();
    const active = checkedNames();
    if (!msg && !active.length) return;

    chatHistory.push({
      role: 'user',
      content: msg || active.join(', '),
    });
    renderConversation();

    chatSubmitBtn.disabled = true;
    chatSubmitBtn.textContent = copy.chatSending;

    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), 18000);

    try {
      const historySlice = chatHistory
        .slice(-6)
        .map((h) => ({ role: h.role, content: h.content }));
      const resp = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: msg,
          pantry: active,
          history: historySlice,
          lang: currentLang,
        }),
        signal: abort.signal,
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || copy.genericErr);

      chatHistory.push({
        role: 'assistant',
        content: data.reply || '',
        engine: data.agent_engine,
        model: data.model,
        tool_trace: data.tool_trace || [],
        latency_ms: data.latency_ms,
      });
      if (Array.isArray(data.recipes) && data.recipes.length) {
        currentRecipes = data.recipes;
      } else if (data.status === 'completed' && data.recipes) {
        currentRecipes = data.recipes;
      }
      if (Array.isArray(data.additional_recipes)) {
        currentAdditionalRecipes = data.additional_recipes;
      }
      if (Array.isArray(data.products) && data.products.length) {
        lastProductsData = { status: 'completed', products: data.products };
        renderProductsResults(lastProductsData);
      }
      if (data.nutrition && data.nutrition.status) {
        lastNutritionData = data.nutrition;
        renderNutritionResults(lastNutritionData);
      }
      renderConversation();
      renderAgentRecipesPreview();
      renderDetailedRecipes();
    } catch (error) {
      chatHistory.push({
        role: 'assistant',
        content: error.name === 'AbortError' ? copy.timeoutErr : error.message,
      });
      renderConversation();
    } finally {
      clearTimeout(timer);
      chatSubmitBtn.disabled = false;
      chatSubmitBtn.textContent = copy.chatSendBtn;
    }
  }

  async function searchProducts(query) {
    const copy = t();
    const q = String(query || '').trim();
    if (!q) return;
    productSubmitBtn.disabled = true;
    try {
      const resp = await fetch('/api/products', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: q, lang: currentLang }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || copy.genericErr);
      lastProductsData = data;
      renderProductsResults(data);
    } catch (err) {
      productsResultsEl.replaceChildren(element('p', err.message, 'notice-box is-error'));
    } finally {
      productSubmitBtn.disabled = false;
    }
  }

  async function analyzeNutrition(ingredient) {
    const copy = t();
    const ing = String(ingredient || '').trim();
    if (!ing) return;
    nutritionSubmitBtn.disabled = true;
    try {
      const resp = await fetch('/api/nutrition', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ingredient: ing, lang: currentLang }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || copy.genericErr);
      lastNutritionData = data;
      renderNutritionResults(data);
    } catch (err) {
      nutritionResultsEl.replaceChildren(element('p', err.message, 'notice-box is-error'));
    } finally {
      nutritionSubmitBtn.disabled = false;
    }
  }

  function applyLanguage(lang) {
    currentLang = i18n.SUPPORTED.includes(lang) ? lang : 'es';
    try {
      localStorage.setItem('pantrygo_lang', currentLang);
    } catch {}
    document.documentElement.lang = currentLang;
    const copy = t();
    document.title = copy.appTitle;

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

    renderPromptChips();
    renderPantryUI();
    renderHealthUI();
    renderConversation();
    renderAgentRecipesPreview();
    renderDetailedRecipes();
    if (lastProductsData) renderProductsResults(lastProductsData);
    if (lastNutritionData) renderNutritionResults(lastNutritionData);
  }

  // Event bindings
  document.querySelectorAll('.lang-btn').forEach((btn) => {
    btn.addEventListener('click', () => applyLanguage(btn.dataset.lang));
  });

  document.querySelectorAll('.sidebar-nav-btn, .mobile-nav-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchView(btn.dataset.view));
  });

  document.querySelector('#goto-pantry-link').addEventListener('click', () => switchView('pantry'));
  document.querySelector('#sidebar-scan-btn').addEventListener('click', () => switchView('scanner'));
  seeAllRecipesBtn.addEventListener('click', () => switchView('recipes'));

  chatForm.addEventListener('submit', (e) => {
    e.preventDefault();
    const val = chatInput.value.trim();
    chatInput.value = '';
    sendAgentMessage(val);
  });

  // Real Web Speech API Voice Dictation
  voiceBtn.addEventListener('click', () => {
    const copy = t();
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      voiceNotice.textContent = copy.voiceUnsupported;
      voiceNotice.hidden = false;
      return;
    }
    voiceNotice.hidden = true;
    if (isListening && recognition) {
      recognition.stop();
      return;
    }
    const langMap = { es: 'es-ES', en: 'en-US', pt: 'pt-BR', fr: 'fr-FR' };
    recognition = new SpeechRec();
    recognition.lang = langMap[currentLang] || 'es-ES';
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;

    recognition.onstart = () => {
      isListening = true;
      voiceBtn.classList.add('is-active');
      voiceBtnLabel.textContent = copy.voiceListening;
    };
    recognition.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript || '';
      if (transcript) {
        chatInput.value = transcript;
        chatInput.focus();
      }
    };
    recognition.onerror = () => {
      isListening = false;
      voiceBtn.classList.remove('is-active');
      voiceBtnLabel.textContent = copy.voiceBtn;
    };
    recognition.onend = () => {
      isListening = false;
      voiceBtn.classList.remove('is-active');
      voiceBtnLabel.textContent = copy.voiceBtn;
    };
    recognition.start();
  });

  // Recipe filters
  document.querySelectorAll('[data-rfilter]').forEach((btn) => {
    btn.addEventListener('click', () => {
      recipeFilter = btn.dataset.rfilter;
      document.querySelectorAll('[data-rfilter]').forEach((b) => {
        b.classList.toggle('is-selected', b.dataset.rfilter === recipeFilter);
      });
      renderDetailedRecipes();
    });
  });

  // Pantry actions
  pantryAddForm.addEventListener('submit', (e) => {
    e.preventDefault();
    const name = pantryAddInput.value.trim();
    if (!name) return;
    pantryItems.unshift({
      name,
      zone: pantryZoneSelect.value === 'despensa' ? 'despensa' : 'nevera',
      checked: true,
    });
    pantryAddInput.value = '';
    savePantry();
    renderPantryUI();
  });

  document.querySelectorAll('[data-pcat]').forEach((btn) => {
    btn.addEventListener('click', () => {
      pantryCategory = btn.dataset.pcat;
      document.querySelectorAll('[data-pcat]').forEach((b) => {
        b.classList.toggle('is-selected', b.dataset.pcat === pantryCategory);
      });
      renderPantryUI();
    });
  });

  pantryAskBtn.addEventListener('click', () => {
    const active = checkedNames();
    if (!active.length) {
      pantryWarn.textContent = t().pantryEmptyWarn;
      pantryWarn.hidden = false;
      return;
    }
    pantryWarn.hidden = true;
    switchView('agent');
    sendAgentMessage(active.join(', '));
  });

  // Scanner & Nutrition actions
  productForm.addEventListener('submit', (e) => {
    e.preventDefault();
    searchProducts(productInput.value);
  });

  document.querySelectorAll('[data-prod-sample]').forEach((chip) => {
    chip.addEventListener('click', () => {
      productInput.value = chip.dataset.prodSample || '';
      searchProducts(productInput.value);
    });
  });

  nutritionForm.addEventListener('submit', (e) => {
    e.preventDefault();
    analyzeNutrition(nutritionInput.value);
  });

  document.querySelectorAll('[data-nut-sample]').forEach((chip) => {
    chip.addEventListener('click', () => {
      nutritionInput.value = chip.dataset.nutSample || '';
      analyzeNutrition(nutritionInput.value);
    });
  });

  // Real Camera BarcodeDetector
  cameraScanBtn.addEventListener('click', async () => {
    const copy = t();
    if (cameraStream) {
      stopCamera();
      return;
    }
    cameraNotice.hidden = true;
    if (!('BarcodeDetector' in window) || !navigator.mediaDevices?.getUserMedia) {
      cameraNotice.textContent = copy.cameraUnsupported;
      cameraNotice.hidden = false;
      return;
    }
    try {
      const detector = new window.BarcodeDetector({
        formats: ['ean_13', 'ean_8', 'upc_a', 'upc_e'],
      });
      cameraStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'environment' },
      });
      cameraVideo.srcObject = cameraStream;
      cameraBox.hidden = false;
      cameraStatus.textContent = copy.cameraScanning;
      cameraBtnLabel.textContent = copy.stopCameraBtn;
      cameraScanBtn.classList.add('is-active');

      cameraTimer = setInterval(async () => {
        if (cameraVideo.readyState < 2) return;
        try {
          const codes = await detector.detect(cameraVideo);
          if (codes && codes.length && codes[0].rawValue) {
            const ean = codes[0].rawValue;
            stopCamera();
            productInput.value = ean;
            searchProducts(ean);
          }
        } catch {}
      }, 450);
    } catch {
      stopCamera();
      cameraNotice.textContent = copy.cameraDenied;
      cameraNotice.hidden = false;
    }
  });

  async function checkHealth() {
    const copy = t();
    try {
      const resp = await fetch('/api/health', { cache: 'no-store' });
      if (!resp.ok) throw new Error('Health unavailable');
      const data = await resp.json();
      if (data && data.ok) {
        healthSnapshot = data;
        statusPill.dataset.state = 'ok';
        statusText.textContent = copy.statusOk;
        renderHealthUI();
        return;
      }
      throw new Error('Health not ok');
    } catch {
      statusPill.dataset.state = 'warn';
      statusText.textContent = copy.statusWarn;
    }
  }

  pantryItems = loadPantry();
  applyLanguage(currentLang);
  checkHealth();

  const initialHash = window.location.hash.replace('#', '');
  if (['agent', 'recipes', 'pantry', 'scanner'].includes(initialHash)) {
    switchView(initialHash);
  }
  const params = new URLSearchParams(window.location.search);
  if (params.get('autorun') === '1') {
    const active = checkedNames();
    if (active.length) {
      sendAgentMessage(active.join(', '));
    }
  }
})();

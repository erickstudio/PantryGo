(function () {
  const i18n = window.PantryI18n;
  let currentLang = i18n.detectLang();
  let currentView = 'agent';
  let recipeFilter = 'all';
  let pantryCategory = 'all';
  let pantryItems = [];
  let chatHistory = [];
  let currentRecipes = [];
  let currentAdditionalRecipes = [];
  let recipeTranslations = {};
  let linkedRecipeMessage = '';
  let expandedRecipeKey = null;
  let activeRecipeIndex = 0;
  let lastProductsData = null;
  let lastNutritionData = null;

  let cameraStream = null;
  let cameraTimer = null;
  let recognition = null;
  let isListening = false;

  const sidebarPantryPill = document.querySelector('#sidebar-pantry-pill');
  const mobilePantryPill = document.querySelector('#mobile-pantry-pill');
  const sidebarPantryCount = document.querySelector('#sidebar-pantry-count');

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
    const pillLabel = i18n.format(copy.inHomePill, { n: pantryItems.length });
    if (sidebarPantryPill) sidebarPantryPill.textContent = pillLabel;
    if (mobilePantryPill) mobilePantryPill.textContent = pillLabel;

    sidebarPantryCount.textContent = i18n.format(copy.sidebarPantryCount, { n: pantryItems.length });
    pantryCatAllBtn.textContent = i18n.format(copy.pantryCatAll, { n: pantryItems.length });
    pantryAskBtn.textContent = i18n.format(copy.pantryCheckBtn, { n: active.length });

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

  function appendFormattedText(container, text) {
    const raw = String(text || '');
    const tokens = raw.split(/(\*\*[^*\n]+?\*\*)/g);
    tokens.forEach((part) => {
      if (!part) return;
      if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
        container.append(element('strong', part.slice(2, -2)));
        return;
      }
      const lines = part.split('\n');
      lines.forEach((line, idx) => {
        if (idx > 0) container.append(document.createElement('br'));
        if (line) container.append(document.createTextNode(line));
      });
    });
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
      meta.append(element('span', turn.role === 'user' ? copy.userLabel : copy.agentLabel));
      const p = element('p', null, 'chat-msg-text');
      appendFormattedText(p, turn.content);
      box.append(meta, p);
      chatMessagesEl.append(box);
    });
  }

  function allMergedRecipes() {
    const recipes = [...currentRecipes, ...currentAdditionalRecipes].sort((a, b) => {
      const covDiff = (b.coverage || 0) - (a.coverage || 0);
      if (covDiff !== 0) return covDiff;
      return (b.matched?.length || 0) - (a.matched?.length || 0);
    });
    if (currentLang === 'en') return recipes;

    return recipes.map((recipe) => {
      const translation = recipe.provider === 'TheMealDB' && recipeTranslations.recipes?.[recipe.id]?.[currentLang];
      if (!translation) return recipe;

      const translateIngredient = (ingredient) => ({
        ...ingredient,
        name: recipeTranslations.ingredients[ingredient.name.toLowerCase()]?.[currentLang] || ingredient.name,
      });

      return {
        ...recipe,
        recipe_name: translation.title,
        steps: translation.steps,
        matched: (recipe.matched || []).map(translateIngredient),
        missing: (recipe.missing || []).map(translateIngredient),
        translated: true,
      };
    });
  }

  function recipeTags(rec) {
    return [rec.category, rec.area, rec.cuisine].filter(Boolean).join(' · ');
  }

  function youtubeEmbedUrl(rawUrl) {
    const valid = safeHttpsUrl(rawUrl, ['youtube.com', 'youtu.be']);
    if (!valid) return '';
    try {
      const parsed = new URL(valid);
      let id = '';
      if (parsed.hostname.endsWith('youtu.be')) {
        id = parsed.pathname.replace(/^\/+/, '').split('/')[0];
      } else if (parsed.pathname.startsWith('/watch')) {
        id = parsed.searchParams.get('v') || '';
      } else if (parsed.pathname.startsWith('/embed/') || parsed.pathname.startsWith('/shorts/')) {
        id = parsed.pathname.split('/')[2] || '';
      }
      return /^[A-Za-z0-9_-]{11}$/.test(id) ? `https://www.youtube-nocookie.com/embed/${id}?rel=0` : '';
    } catch (_err) {
      return '';
    }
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
      );
      const tagText = recipeTags(rec);
      if (tagText) meta.append(element('span', tagText, 'card-note'));
      if (youtubeEmbedUrl(rec.youtube_url)) {
        const vpill = element('span', null, 'video-pill');
        const playIcon = element('span', 'play_circle', 'material-symbols-outlined');
        playIcon.setAttribute('aria-hidden', 'true');
        vpill.append(playIcon, element('span', copy.watchVideoBtn));
        meta.append(vpill);
      }

      const matchedLen = (rec.matched || []).length;
      const missingLen = (rec.missing || []).length;
      const summary = `${i18n.format(copy.matchedHeading, { n: matchedLen })} · ${i18n.format(copy.missingHeading, { n: missingLen })}`;
      body.append(meta, element('h3', rec.recipe_name), element('p', summary, 'recipe-card-desc tabular-nums'));
      top.append(body);
      card.append(top);

      const footer = element('div', null, 'recipe-card-footer');
      footer.append(element('span', i18n.format(copy.ingredientsCountLabel, { n: matchedLen + missingLen }), 'card-note tabular-nums'));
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
      if (linkedRecipeMessage) {
        detailedRecipesList.append(element('p', copy[linkedRecipeMessage], 'notice-box'));
        return;
      }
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
      topMeta.append(
        element('span', recipeTags(rec), 'kicker'),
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
      const ytEmbed = youtubeEmbedUrl(rec.youtube_url);
      if (ytEmbed) {
        const ytBtn = element('button', copy.watchVideoBtn, 'btn btn-secondary btn-sm');
        ytBtn.type = 'button';
        ytBtn.addEventListener('click', () => {
          if (!isExpanded) {
            expandedRecipeKey = key;
            renderDetailedRecipes();
            return;
          }
          const targetVideo = card.querySelector('.recipe-video-box');
          if (targetVideo) targetVideo.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        });
        linkRow.append(ytBtn);
      } else if (ytHref) {
        const yt = element('a', copy.openYoutubeFallback, 'btn btn-secondary btn-sm');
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
            li.append(
              element('span', m.name, 'ing-name'),
              element('span', ' — ', 'ing-sep'),
              element('span', m.measure || copy.unknownMeasure, 'card-note ing-measure'),
            );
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
            li.append(
              element('span', m.name, 'ing-name'),
              element('span', ' — ', 'ing-sep'),
              element('span', m.measure || copy.unknownMeasure, 'card-note ing-measure'),
            );
            ul.append(li);
          });
          missBox.append(ul);
        }

        split.append(haveBox, missBox);
        drawer.append(split);

        if (ytEmbed) {
          const videoBox = element('div', null, 'recipe-video-box');
          const videoHead = element('div', null, 'recipe-video-head');
          videoHead.append(element('h4', copy.videoHeading));
          if (ytHref) {
            const ytFallback = element('a', copy.openYoutubeFallback, 'text-link');
            ytFallback.href = ytHref;
            ytFallback.target = '_blank';
            ytFallback.rel = 'noopener noreferrer';
            videoHead.append(ytFallback);
          }
          const frameWrap = element('div', null, 'recipe-video-frame');
          const iframe = document.createElement('iframe');
          iframe.src = ytEmbed;
          iframe.title = rec.recipe_name;
          iframe.loading = 'lazy';
          iframe.referrerPolicy = 'strict-origin-when-cross-origin';
          iframe.allow = 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share';
          iframe.allowFullscreen = true;
          frameWrap.append(iframe);
          videoBox.append(videoHead, frameWrap);
          drawer.append(videoBox);
        }

        drawer.append(element('h4', copy.stepsHeading, null));
        const steps = Array.isArray(rec.steps) ? rec.steps : [];
        if (steps.length) {
          if (currentLang !== 'en' && !rec.translated) {
            drawer.append(element('p', copy.originalRecipeLanguage, 'card-note'));
          }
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

  async function openLinkedRecipe(recipeId) {
    switchView('recipes');
    if (!/^[0-9]{1,12}$/.test(recipeId)) {
      linkedRecipeMessage = 'linkedRecipeMissing';
      renderDetailedRecipes();
      return;
    }

    expandedRecipeKey = recipeId;
    linkedRecipeMessage = 'linkedRecipeLoading';
    renderDetailedRecipes();
    try {
      const response = await fetch('/api/recipes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          recipe_id: recipeId,
          query: checkedNames().slice(0, 8).join(', '),
          lang: currentLang,
        }),
      });
      if (response.status === 404) {
        linkedRecipeMessage = 'linkedRecipeMissing';
      } else {
        if (!response.ok) throw new Error('Recipe lookup failed');
        const { recipe } = await response.json();
        currentRecipes = [recipe, ...currentRecipes.filter((item) => item.id !== recipe.id)];
        linkedRecipeMessage = '';
        renderAgentRecipesPreview();
      }
    } catch {
      linkedRecipeMessage = 'linkedRecipeUnavailable';
    }
    renderDetailedRecipes();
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
        img.alt = prod.name || 'Producto';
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

    if (
      data.status === 'disabled'
      || data.status === 'auth_error'
      || data.status === 'not_configured'
      || data.status === 'unavailable'
      || data.status === 'rate_limited'
    ) {
      nutritionResultsEl.append(element('p', data.message || copy.nutritionUnavailable, 'notice-box'));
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

  function tryLocalRecipeFollowUp(msg) {
    const merged = allMergedRecipes();
    if (!msg || !merged.length) return false;
    if (/\b\d{8,14}\b/.test(msg)) return false;
    if (
      /\b\d+(?:[.,]\d+)?\s*(?:g|kg|ml|oz|lb|cup|cups|tbsp|tsp|taza|tazas|kcal)\b/i.test(msg)
      || /\b(calorias|caloría|calories|nutricion|nutrición|nutrition|macros|proteina|protein)\b/i.test(msg)
    ) {
      return false;
    }
    if (/\b(tengo|i have|tenho|j'ai|j ai)\b/i.test(msg)) return false;
    if (msg.includes(',') && !msg.includes('?') && !msg.includes('¿')) return false;

    const wantsSteps = /\b(paso|pasos|como|cómo|prepar|instrucc|step|steps|how|cook|etape|étape|etapes|étapes|modo)\b/i.test(msg);
    const wantsMissing = /\b(falta|faltan|comprar|necesito|missing|need|buy|manque|manquent)\b/i.test(msg);
    const wantsAlt = /\b(otra|otro|alternativa|siguiente|otra opcion|otra opción|another|other|next|different|outra|autre)\b/i.test(msg);
    if (!wantsSteps && !wantsMissing && !wantsAlt) return false;

    if (wantsAlt && merged.length > 1) {
      activeRecipeIndex = (activeRecipeIndex + 1) % merged.length;
    } else if (activeRecipeIndex >= merged.length) {
      activeRecipeIndex = 0;
    }
    const rec = merged[activeRecipeIndex] || merged[0];
    expandedRecipeKey = rec.id || `rec-${activeRecipeIndex}`;

    const pct = Math.round((rec.coverage || 0) * 100);
    const matched = (rec.matched || []).map((m) => m.name).join(', ');
    const missingItems = rec.missing || [];
    const missingText = missingItems
      .slice(0, 10)
      .map((m) => (m.measure ? `${m.name} (${m.measure})` : m.name))
      .join(', ');
    const steps = rec.steps || [];

    const lines = [];
    if (currentLang === 'en') {
      lines.push(`**${rec.recipe_name}** (${pct}% pantry match)`);
      if (matched) lines.push(`You have: ${matched}.`);
      if (wantsMissing || missingText) {
        lines.push(`Missing (${missingItems.length}): ${missingText || 'none by name'}.`);
      }
      if ((wantsSteps || wantsAlt) && steps.length) {
        const slice = wantsSteps ? steps.slice(0, 6) : steps.slice(0, 3);
        lines.push(`Steps:\n${slice.map((s, i) => `${i + 1}. ${s}`).join('\n')}`);
      }
      if (merged.length > 1) lines.push('Say "another option" to switch recipes or tap "View ingredients & steps" below.');
    } else if (currentLang === 'pt') {
      lines.push(`**${rec.recipe_name}** (${pct}% na sua despensa)`);
      if (matched) lines.push(`Você já tem: ${matched}.`);
      if (wantsMissing || missingText) {
        lines.push(`Faltam (${missingItems.length}): ${missingText || 'nenhum por nome'}.`);
      }
      if ((wantsSteps || wantsAlt) && steps.length) {
        const slice = wantsSteps ? steps.slice(0, 6) : steps.slice(0, 3);
        lines.push(`Preparo:\n${slice.map((s, i) => `${i + 1}. ${s}`).join('\n')}`);
      }
      if (merged.length > 1) lines.push('Diga «outra opção» para ver outra receita.');
    } else if (currentLang === 'fr') {
      lines.push(`**${rec.recipe_name}** (${pct}% disponible)`);
      if (matched) lines.push(`Vous avez déjà : ${matched}.`);
      if (wantsMissing || missingText) {
        lines.push(`Manquants (${missingItems.length}) : ${missingText || 'aucun par nom'}.`);
      }
      if ((wantsSteps || wantsAlt) && steps.length) {
        const slice = wantsSteps ? steps.slice(0, 6) : steps.slice(0, 3);
        lines.push(`Étapes :\n${slice.map((s, i) => `${i + 1}. ${s}`).join('\n')}`);
      }
      if (merged.length > 1) lines.push('Dites « autre option » pour voir une autre recette.');
    } else {
      lines.push(`**${rec.recipe_name}** (${pct}% en tu despensa)`);
      if (matched) lines.push(`Ya tienes: ${matched}.`);
      if (wantsMissing || missingText) {
        lines.push(`Te faltan (${missingItems.length}): ${missingText || 'ninguno por nombre'}.`);
      }
      if ((wantsSteps || wantsAlt) && steps.length) {
        const slice = wantsSteps ? steps.slice(0, 6) : steps.slice(0, 3);
        lines.push(`Preparación:\n${slice.map((s, i) => `${i + 1}. ${s}`).join('\n')}`);
      }
      if (merged.length > 1) lines.push('Dime «otra opción» si quieres ver otra receta.');
    }

    chatHistory.push({
      role: 'assistant',
      content: lines.join('\n\n'),
    });
    renderConversation();
    return true;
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

    if (tryLocalRecipeFollowUp(msg)) {
      return;
    }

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
      if (!resp.ok) {
        const retryAfter = resp.status === 429 ? resp.headers.get('Retry-After') : null;
        const baseErr = data.error || copy.genericErr;
        throw new Error(retryAfter ? `${baseErr} (${retryAfter}s)` : baseErr);
      }

      const fullReply = data.mode_notice
        ? `${data.reply || ''}\n\n${data.mode_notice}`.trim()
        : (data.reply || '');
      chatHistory.push({
        role: 'assistant',
        content: fullReply,
      });
      if (Array.isArray(data.recipes) && data.recipes.length) {
        currentRecipes = data.recipes;
        activeRecipeIndex = 0;
      } else if (data.status === 'completed' && data.recipes) {
        currentRecipes = data.recipes;
        activeRecipeIndex = 0;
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
      productsResultsEl.replaceChildren(element('p', err.message, 'notice-box'));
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
      nutritionResultsEl.replaceChildren(element('p', err.message, 'notice-box'));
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

    document.querySelectorAll('.lang-select').forEach((sel) => {
      sel.value = currentLang;
    });
    document.querySelectorAll('[data-i18n]').forEach((node) => {
      const key = node.dataset.i18n;
      if (copy[key]) node.textContent = copy[key];
    });
    document.querySelectorAll('[data-i18n-placeholder]').forEach((node) => {
      const key = node.dataset.i18nPlaceholder;
      if (copy[key]) node.setAttribute('placeholder', copy[key]);
    });

    renderPromptChips();
    renderPantryUI();
    renderConversation();
    renderAgentRecipesPreview();
    renderDetailedRecipes();
    if (lastProductsData) renderProductsResults(lastProductsData);
    if (lastNutritionData) renderNutritionResults(lastNutritionData);
    document.documentElement.classList.remove('i18n-pending');
  }

  document.querySelectorAll('.lang-select').forEach((sel) => {
    sel.addEventListener('change', (e) => applyLanguage(e.target.value));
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

  document.querySelectorAll('[data-rfilter]').forEach((btn) => {
    btn.addEventListener('click', () => {
      recipeFilter = btn.dataset.rfilter;
      document.querySelectorAll('[data-rfilter]').forEach((b) => {
        b.classList.toggle('is-selected', b.dataset.rfilter === recipeFilter);
      });
      renderDetailedRecipes();
    });
  });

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

  pantryItems = loadPantry();
  applyLanguage(currentLang);
  fetch('/recipe-translations.json')
    .then((response) => (response.ok ? response.json() : {}))
    .then((translations) => {
      if (!translations?.recipes) return;
      const ingredientNames = Object.entries(translations.ingredients || {});
      recipeTranslations = {
        recipes: translations.recipes,
        ingredients: Object.fromEntries(ingredientNames.map(([name, translations]) => [name.toLowerCase(), translations])),
      };
      renderAgentRecipesPreview();
      renderDetailedRecipes();
    })
    .catch(() => {});

  const initialHash = window.location.hash.replace('#', '');
  if (['agent', 'recipes', 'pantry', 'scanner'].includes(initialHash)) {
    switchView(initialHash);
  }
  const params = new URLSearchParams(window.location.search);
  if (params.has('recipe')) {
    openLinkedRecipe(params.get('recipe'));
  } else if (params.get('autorun') === '1') {
    const active = checkedNames();
    if (active.length) {
      sendAgentMessage(active.join(', '));
    }
  }
})();

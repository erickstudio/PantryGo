const form = document.querySelector('#pantry-form');
const input = document.querySelector('#ingredients');
const button = document.querySelector('#search-button');
const result = document.querySelector('#result');
document.querySelector('#sample-button').addEventListener('click', () => {
  input.value = 'Pollo, arroz, ajo';
  input.focus();
});
function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}
function ingredientList(title, items, empty) {
  result.append(element('h3', title));
  if (!items.length) { result.append(element('p', empty)); return; }
  const list = document.createElement('ul');
  for (const item of items) list.append(element('li', `${item.name} · ${item.measure || 'cantidad no indicada'}`));
  result.append(list);
}
form.addEventListener('submit', async (event) => {
  event.preventDefault();
  button.disabled = true;
  button.textContent = 'Consultando recetas…';
  result.hidden = false;
  result.replaceChildren(element('p', 'Buscando una receta y revisando sus ingredientes…'));
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), 18000);
  try {
    const response = await fetch('/api/recipes', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({query:input.value.trim()}), signal:abort.signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'No se pudo completar la búsqueda.');
    result.replaceChildren();
    if (data.status !== 'completed') { result.append(element('p', data.text)); return; }
    result.append(element('p', 'ENCONTRADA EN THEMEALDB', 'eyebrow'), element('h2', data.recipe_name));
    ingredientList('Coinciden con tu lista', data.matched, 'No hay coincidencias confirmadas.');
    ingredientList('Qué falta', data.missing, 'No faltan ingredientes por nombre. Confirma las cantidades.');
    result.append(element('p', 'Comparación por nombre. Confirma cantidades, tipo de ingrediente y restricciones en la receta original.', 'hint'));
    const link = element('a', 'Ver receta e instrucciones ↗', 'recipe-link');
    const source = new URL(data.source_url);
    if (source.protocol === 'https:' && source.hostname === 'www.themealdb.com') {
      link.href = source.href; link.target = '_blank'; link.rel = 'noopener noreferrer'; result.append(link);
    }
  } catch (error) {
    result.replaceChildren(element('p', error.name === 'AbortError' ? 'La consulta tardó demasiado. Intenta de nuevo.' : error.message, 'error'));
  } finally {
    clearTimeout(timer); button.disabled = false; button.textContent = 'Buscar una receta ↗';
  }
});

const PAGE = 200;
let off = 0, tot = 0, busy = false, FACETS = {}, tab = 'abierto';
const $ = id => document.getElementById(id);
const esc = s => (s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const priClass = p => 'p' + (p || '').replace(/[^A-Za-z]/g, '');
const VERBO = { Videojuegos: 'Jugado', Libros: 'Leído', Comics: 'Leído', Manga: 'Leído',
  Peliculas: 'Visto', Series: 'Visto', Anime: 'Visto', Documentales: 'Visto',
  Cortometrajes: 'Visto', Otros: 'Hecho' };
const CATS_AUTOR = new Set(['Libros', 'Comics', 'Manga', 'Otros']);

async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.body != null && typeof o.body !== 'string') o.body = JSON.stringify(o.body);
  const r = await fetch('api' + path, { headers: { 'Content-Type': 'application/json' }, ...o });
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    let d = j.detail ?? r.status;
    if (Array.isArray(d)) d = d.map(x => x.msg || JSON.stringify(x)).join('; ');
    const e = new Error(String(d)); e.http = r.status; throw e;
  }
  return r.json();
}

// ---------- tarjeta ----------
const TAGATTR = [['data-gen', 'gen'], ['data-dir', 'dir'], ['data-anio', 'anio'], ['data-plat', 'plat'], ['data-autor', 'autor'], ['data-album', 'album'], ['data-disp', 'disp']];
function tags(i) {
  const cats = i.titulos.map(t => t.categoria);
  const dir = (i.lista !== 'Musica' && i.director) ? `<span class="tag dir" data-dir="${esc(i.director)}" title="Ver todo de ${esc(i.director)}">🎬 ${esc(i.director)}</span>` : '';
  const plat = (i.plataformas && i.plataformas.length ? i.plataformas : (i.plataforma ? [i.plataforma] : []));
  return cats.map(c => `<span class="tag catf" data-cat="${esc(c)}" title="Ver todos los ${esc(c)}">${esc(c)}</span>`).join('')
    + plat.map(pl => `<span class="tag plat" data-plat="${esc(pl)}" title="Ver todo en ${esc(pl)}">${esc(pl)}</span>`).join('')
    + (i.anio ? `<span class="tag anio" data-anio="${i.anio}" title="Ver todo lo de ${i.anio}">${i.anio}</span>` : '')
    + (i.autor ? `<span class="tag autor" data-autor="${esc(i.autor)}" title="Ver todo de ${esc(i.autor)}">${i.lista === 'Musica' ? '🎵' : '✍'} ${esc(i.autor)}</span>` : '')
    + dir
    + (i.album ? `<span class="tag autor" data-album="${esc(i.album)}" title="Ver todo: ${esc(i.album)}">💿 ${esc(i.album)}</span>` : '')
    + (i.relaciones_n ? `<span class="tag fam">👪 ${i.relaciones_n}</span>` : '')
    + (i.generos || []).slice(0, 2).map(g => `<span class="tag gen" data-gen="${esc(g)}" title="Ver todo: ${esc(g)}">${esc(g)}</span>`).join('')
    + (i.disponible ? `<span class="tag disp" data-disp="${esc(i.disponible)}" title="Ver todo disponible en: ${esc(i.disponible)}">📺 ${esc(i.disponible)}</span>` : '')
    + (i.lista && i.lista !== 'La Lista' ? `<span class="tag lst" data-lst="${esc(i.lista)}" title="Ver la tabla">${i.lista === 'Musica' ? '🎵 Música' : '🌀 Bizarro'}</span>` : '');
}

const scoreClass = v => v <= 3 ? 'sr' : v <= 6 ? 'sy' : 'sg';

function card(i) {
  const done = i.estado === 'Hecho', prog = i.estado === 'En curso';
  const main = i.titulos[0] ? i.titulos[0].titulo : '(sin título)';
  const v = VERBO[(i.titulos[0] || {}).categoria] || 'Hecho';
  return `<div class="card${done ? ' done' : ''}" data-id="${i.id}">
    <button class="mark${done ? ' on' : prog ? ' prog' : ''}" data-act="mark"
      title="${done ? v + ' ' + (i.fecha_consumido || '') + ' — tocar para reabrir' : 'Marcar ' + (prog ? v.toLowerCase() : 'en curso')}">${done ? '✓' : prog ? '◐' : ''}</button>
    ${i.poster ? `<img class="thumb" loading="lazy" src="posters/id/${i.id}" alt="">` : ''}
    <div class="body">
      <div class="t">${esc(main)}${i.prioridad ? `<span class="pri ${priClass(i.prioridad)}">${esc(i.prioridad)}</span>` : ''}${done && i.valoracion != null ? `<span class="score ${scoreClass(i.valoracion)}">${i.valoracion}</span>` : ''}</div>
      <div class="tags">${tags(i)}</div>
      ${done && i.resena ? `<div class="note resena">${esc(i.resena)}</div>` : ''}
      ${i.notas ? `<div class="note">${esc(i.notas)}</div>` : ''}
      <div class="meta">#${i.id} · ${done && i.fecha_consumido ? v + ' ' + esc(i.fecha_consumido) : 'añadido ' + esc(i.fecha_anadido)} · <span class="chip-edit">editar ▾</span></div>
      <div class="detail" data-loading="0"></div>
    </div>
  </div>`;
}

// ---------- detalle editable ----------
async function openDetail(cardEl, force) {
  const id = cardEl.dataset.id;
  const det = cardEl.querySelector('.detail');
  const isOpen = cardEl.classList.contains('open');
  if (isOpen && !force) {
    if (det.dataset.dirty === '1') { saveDetail(cardEl); return; }   // autoguardar al cerrar
    cardEl.classList.remove('open'); det.innerHTML = ''; return;
  }
  cardEl.classList.add('open');
  if (det.dataset.loading === '1') return;
  det.dataset.loading = '1';
  det.innerHTML = '<div class="meta">cargando…</div>';
  try {
    const [d, rel] = await Promise.all([api('/items/' + id), api('/relaciones/' + id)]);
    det.innerHTML = detailHTML(d, rel.relaciones);
  det.dataset.dirty = '0';
  det.addEventListener('input', markDirty);
  det.addEventListener('change', markDirty);
  det._tp = {
    plat: det.querySelector('#tplat') ? makeTagPicker(det.querySelector('#tplat'), tpOpts('plat', (d.titulos[0] || {}).categoria, d.plataformas || [])) : null,
    gen: det.querySelector('#tpgen') ? makeTagPicker(det.querySelector('#tpgen'), tpOpts('gen', (d.titulos[0] || {}).categoria, d.generos || [])) : null,
  };
  const estSel = det.querySelector('[data-f="estado"]');
  if (estSel) estSel.addEventListener('change', () => {
    const he = estSel.value === 'Hecho';
    const rr = det.querySelector('[data-resrow]');
    if (rr) rr.style.display = he ? '' : 'none';
    const lb = det.querySelector('[data-lblres]');
    if (lb) lb.textContent = he ? ' y reseña' : '';
    if (he) { const ds = rr && rr.closest('details'); if (ds) ds.open = true; }
  });
  } catch (e) { det.innerHTML = '<div class="meta">error: ' + esc(e.message) + '</div>'; }
  det.dataset.loading = '0';
}
function markDirty(ev) { const d = ev.target.closest('.detail'); if (d) d.dataset.dirty = '1'; }

const REL_ICON = { secuela: '⏭', precuela: '⏮', 'spin-off': '🌀', ampliacion: '➕', port: '📦', remake: '🔄', adaptacion: '🎭', edicion: '✂️', 'misma-obra': '🪞' };
const relIcon = t => REL_ICON[(t || '').toLowerCase()] || '🔗';
// vista inversa: si C es secuela de A, en C se dice "A es precuela de esto"
const REL_INV = { secuela: 'precuela', precuela: 'secuela' };
const relInv = t => REL_INV[(t || '').toLowerCase()] || (t || '');

function detailHTML(d, rels) {
  const cat = d.titulos.length ? d.titulos[0].categoria : 'Otros';
  const isMus = d.lista === 'Musica';
  const secs = tagSections(cat, isMus);
  const creditLbl = isMus ? 'Grupo / Artista' : (DIR_CATS.has(cat) ? (cat === 'Series' ? 'Creador' : 'Director') : 'Autor');
  const creditKey = (isMus || DIR_CATS.has(cat)) ? 'director' : 'autor';
  const showAutor = ['Libros', 'Comics', 'Manga', 'Otros'].includes(cat);
  const showDisp = ['Peliculas', 'Series', 'Anime', 'Documentales', 'Videojuegos'].includes(cat);
  const platTags = (d.plataformas || []).map(pl => `<span class="tag plat" data-plat="${esc(pl)}">${esc(pl)}</span>`).join('');
  return `
  <div class="fhead">
    ${d.poster ? `<img src="posters/id/${d.id}" alt="" class="fposter">` : '<div class="noimg">▾</div>'}
    <button class="pedit" data-act="pedit" title="Buscar/cambiar/quitar la portada" style="position:absolute;top:6px;right:6px;background:#000a;border:1px solid #33404f;color:#cfe6ff;border-radius:8px;padding:5px 9px;font-size:12px;cursor:pointer">🖼 Portada</button>
    <div class="fmain">
      <div class="ftitle"><input data-f="titulo" value="${esc(d.titulos.length ? d.titulos[0].titulo : '')}" style="font-size:17px;font-weight:700"></div>
      <div class="tags" style="margin-top:6px">${d.titulos.map(t => `<span class="tag catf" data-cat="${esc(t.categoria)}">${esc(t.categoria)}</span>`).join('')}${platTags}${d.anio ? `<span class="tag anio" data-anio="${d.anio}">${d.anio}</span>` : ''}${d.relaciones_n ? `<span class="tag fam">👪 ${d.relaciones_n}</span>` : ''}</div>
      <div class="fgrid">
        <div><label>Categoría</label><select data-f="categoria">${FACETS.categorias.map(x => `<option${x === cat ? ' selected' : ''}>${esc(x)}</option>`).join('')}</select></div>
        <div><label>Prioridad</label><select data-f="prioridad"><option value="">—</option>${FACETS.prioridades.map(p => `<option${p === d.prioridad ? ' selected' : ''}>${esc(p)}</option>`).join('')}</select></div>
        <div><label>Estado</label><select data-f="estado">${FACETS.estados.map(s => `<option${s === d.estado ? ' selected' : ''}>${s}</option>`).join('')}</select></div>
        <div><label>Año</label><input data-f="anio" type="number" min="1880" max="2100" value="${d.anio ?? ''}"></div>
        <div><label>Valoración 0-10</label><input data-f="valoracion" type="number" min="0" max="10" placeholder="—" value="${d.valoracion ?? ''}"></div>
        ${showAutor && !isMus ? `<div><label>Autor</label><input data-f="autor" value="${esc(d.autor || '')}"></div>` : ''}
        ${isMus ? `<div><label>Grupo / Artista</label><input data-f="autor" value="${esc(d.autor || '')}"></div><div><label>Álbum</label><input data-f="album" value="${esc(d.album || '')}"></div>` : ''}
        ${!isMus && (DIR_CATS.has(cat) || showAutor) ? `<div><label>${creditLbl}</label><input data-f="director" value="${esc(d[creditKey] || '')}"></div>` : ''}
        ${showDisp ? `<div><label>Disponible en</label><input data-f="disponible" value="${esc(d.disponible || '')}" placeholder="Netflix, PS5…" list="dl_disp"></div>` : ''}
        ${secs.plat ? `<div class="span2"><label>Plataformas · la primera = principal</label><div id="tplat"></div></div>` : ''}
        ${secs.gen ? `<div class="span2"><label>Géneros</label><div id="tpgen"></div></div>` : ''}
      </div>
    </div>
  </div>
  <details class="dsec"${d.resena || d.notas || !rels.length ? '' : ' open'}><summary>📝 Nota (apuntes, dudas, contexto)<span data-lblres="1">${d.estado === 'Hecho' ? ' y reseña' : ''}</span></summary>
  <div class="row" data-resrow style="${d.estado === 'Hecho' ? '' : 'display:none'}"><div style="flex:1 1 100%"><label>Reseña corta (qué te pareció)</label><textarea data-f="resena" rows="2" placeholder="¿Qué te pareció?">${esc(d.resena || '')}</textarea></div></div>
  <div class="row"><div style="flex:1 1 100%"><label>Nota</label><textarea data-f="notas" rows="3" style="width:100%">${esc(d.notas || '')}</textarea></div></div>
  </details>
  <details class="dsec"${rels.length ? ' open' : ''}><summary>🔗 Relaciones (${rels.length})</summary>
  ${rels.length ? `<div class="rels">${rels.map(r =>
    `<span class="rel" data-goto="${r.id_base === d.id ? r.id_rel : r.id_base}">${r.id_base === d.id ? `${relIcon(r.tipo)} <b>${esc(r.tipo)}</b> · ${esc(r.relacionado)} <span class="go">ir ▸</span>`
      : `${relIcon(relInv(r.tipo))} ← ${esc(r.base)} es <b>${esc(relInv(r.tipo))}</b> de esto <span class="go">ir ▸</span>`}</span>`).join('')}
    <span class="rel" data-act="addrel">🔗 + nueva</span></div>`
    : '<div class="rels"><span class="rel" data-act="addrel">🔗 + añadir relación</span></div>'}
  </details>
  ${d.titulos.slice(1).length ? `<details class="dsec"><summary>🗂 Otras categorías (${d.titulos.length - 1})</summary>${d.titulos.slice(1).map(t => `<div class="row"><div style="flex:1 1 100%"><label>· ${esc(t.categoria)}</label>${esc(t.titulo)}</div></div>`).join('')}</details>` : ''}
  <div class="btns"><button class="save" data-act="save">Guardar</button><button class="cancel" data-act="close">Guardar y cerrar</button><button class="del" data-act="del" title="Borrar esta entrada de la lista definitivamente" style="margin-left:auto;background:transparent;border:1px solid #6b3a3a;color:#ff9b9b;border-radius:8px;padding:8px 12px;cursor:pointer;font-size:13px">🗑 Borrar</button></div>`;
}

async function saveDetail(cardEl) {
  const id = cardEl.dataset.id;
  const det = cardEl.querySelector('.detail');
  const g = f => det.querySelector(`[data-f="${f}"]`);
  const body = {
    titulo: g('titulo').value.trim(), categoria: g('categoria').value,
    prioridad: g('prioridad').value, estado: g('estado').value,
    anio: g('anio').value ? +g('anio').value : 0,
    notas: g('notas').value,
    valoracion: g('valoracion').value ? +g('valoracion').value : null,
    resena: g('resena').value,
    plataformas: det._tp && det._tp.plat ? det._tp.plat.get() : undefined,
    generos: det._tp && det._tp.gen ? det._tp.gen.get() : undefined,
  };
  if (g('autor')) body.autor = g('autor').value.trim();
  if (g('director')) body.director = g('director').value;
  if (g('album')) body.album = g('album').value;
  if (g('disponible')) body.disponible = g('disponible').value;
  try {
    const d = await api('/items/' + id, { method: 'PATCH', body: JSON.stringify(body) });
    cardEl.outerHTML = card(d);   // contraido: guardar cierra la ficha
    renderStats();
    toast('Guardado ✓');
  } catch (e) { alert('no se pudo guardar: ' + (e.detail || e.message)); }
}

async function jumpTo(id) {
  let el = document.querySelector(`.card[data-id="${id}"]`);
  if (!el) {
    try {
      const d = await api('/items/' + id);
      $('out').insertAdjacentHTML('afterbegin', card(d));
      el = document.querySelector(`.card[data-id="${id}"]`);
    } catch (e) { toast('no encontrada #' + id); return; }
  }
  openDetail(el, true);
  el.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

document.addEventListener('click', async ev => {
  const goto = ev.target.closest('.rel[data-goto]');
  if (goto) { ev.stopPropagation(); jumpTo(+goto.dataset.goto); return; }
  const mark = ev.target.closest('[data-act="mark"]');
  if (mark) { ev.stopPropagation(); cycle(mark.closest('.card').dataset.id); return; }
  const del = ev.target.closest('[data-act="del"]');
  if (del) {
    ev.stopPropagation();
    const c = del.closest('.card');
    const id = c.dataset.id;
    if (del.dataset.armed === '1') {
      try {
        await api('/items/' + id + '?confirm=1', { method: 'DELETE' });
        c.remove(); renderStats(); load(true);
        toast('Entrada #' + id + ' borrada ✓');
      } catch (e) { toast('no se pudo borrar: ' + e.message); del.dataset.armed = ''; del.textContent = '🗑 Borrar'; }
      return;
    }
    del.dataset.armed = '1';
    del.textContent = '🗑 ¿Seguro? toca otra vez';
    setTimeout(() => { if (del.dataset.armed === '1') { del.dataset.armed = ''; del.textContent = '🗑 Borrar'; } }, 4000);
    return;
  }
  const save = ev.target.closest('[data-act="save"]');
  if (save) { ev.stopPropagation(); saveDetail(save.closest('.card')); return; }
  const pedit = ev.target.closest('[data-act="pedit"]');
  if (pedit) { ev.stopPropagation(); openPosterDlg(pedit.closest('.card')); return; }
  const reladd = ev.target.closest('[data-act="addrel"]');
  if (reladd) { ev.stopPropagation(); toggleRelFromFicha(reladd.closest('.card')); return; }
  const close = ev.target.closest('[data-act="close"]');
  if (close) {
    ev.stopPropagation();
    const c = close.closest('.card');
    const det = c.querySelector('.detail');
    if (det && det.dataset.dirty === '1') saveDetail(c);   // Guardar = cerrar con cambios
    else { c.classList.remove('open'); det.innerHTML = ''; }
    return;
  }
  if (ev.target.closest('.detail')) return;
  if (ev.target.closest('[data-gen],[data-dir],[data-cat],[data-anio],[data-plat],[data-autor],[data-album],[data-disp],[data-lst]')) return;
  const cardEl = ev.target.closest('.card');
  if (cardEl) openDetail(cardEl);
});

async function cycle(id) {
  const el = document.querySelector(`.card[data-id="${id}"]`);
  if (!el || el.dataset.busy) return;
  el.dataset.busy = '1';
  try {
    const d0 = await api('/items/' + id);
    const next = d0.estado === 'Pendiente' ? 'En curso' : d0.estado === 'En curso' ? 'Hecho' : 'Pendiente';
    const d = await api('/items/' + id, { method: 'PATCH', body: JSON.stringify({ estado: next }) });
    el.outerHTML = card(d);
    renderStats();
    if (next === 'Hecho') {
      const nc = document.querySelector(`.card[data-id="${id}"]`);
      await openDetail(nc, true);
      const ds = nc.querySelector('details.dsec');
      if (ds) ds.open = true;
      const v = nc.querySelector('[data-f="valoracion"]');
      if (v) { v.focus(); }
    }
  } catch (e) { delete el.dataset.busy; alert('no se pudo guardar: ' + e.message); }
}

// ---------- carga ----------
// Filtros por tag: UNO activo a la vez (el último pulsado gana). 'cat'/'lst' usan los selects.
const FA = { gen: '', dir: '', anio: '', plat: '', autor: '', album: '', disp: '' };
const FA_META = [['anio', '📅'], ['plat', '🎮'], ['autor', '✍'], ['dir', '🎬'], ['album', '💿'], ['gen', '🎭'], ['disp', '📺']];
function faActive() { return FA_META.find(([k]) => FA[k]); }
function setFilter(k, v) {
  for (const key of Object.keys(FA)) FA[key] = '';
  FA[k] = String(v ?? '');
  $('q').value = '';
  if (tab === 'familias') { tab = 'abierto'; document.querySelectorAll('.tab').forEach(x => x.classList.toggle('on', x.dataset.tab === 'abierto')); }
  load(true);
}
function renderChipFilter() {
  let bar = document.getElementById('cfbar');
  const act = faActive();
  if (!act) { if (bar) bar.remove(); return; }
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'cfbar';
    bar.style.cssText = 'padding:2px 2px 8px';
    document.querySelector('main').prepend(bar);
  }
  bar.innerHTML = `<span class="tag gen" style="cursor:default">${act[1]} ${esc(FA[act[0]])} <b id="cfclr" style="cursor:pointer;margin-left:6px;color:#ff9b9b">✕ quitar</b></span>`;
  bar.querySelector('#cfclr').onclick = () => { for (const key of Object.keys(FA)) FA[key] = ''; load(true); };
}
document.addEventListener('click', ev => {
  for (const [attr, key] of TAGATTR) {
    const el = ev.target.closest('[' + attr + ']');
    if (el) { ev.stopPropagation(); setFilter(key, el.getAttribute(attr)); return; }
  }
  const c = ev.target.closest('[data-cat]');
  if (c) { ev.stopPropagation(); $('cat').value = c.dataset.cat; load(true); return; }
  const l = ev.target.closest('[data-lst]');
  if (l) { ev.stopPropagation(); $('lst').value = l.dataset.lst; load(true); renderStats(); return; }
});
let deb;
$('q').addEventListener('input', () => { clearTimeout(deb); deb = setTimeout(() => load(true), 300); });
document.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('on'));
  b.classList.add('on'); tab = b.dataset.tab; load(true);
}));
for (const id of ['cat', 'pri', 'ord', 'lst']) $(id).addEventListener('change', () => { load(true); renderStats(); });
$('fl').addEventListener('change', toggleAddFields);
$('more').addEventListener('click', () => load(false));

async function load(reset) {
  if (busy) return; busy = true;
  if (reset) { off = 0; $('out').innerHTML = ''; }
  if (tab === 'familias') {
    try {
      const d = await api('/familias');
      tot = d.total; off = d.total;
      $('out').insertAdjacentHTML('beforeend', d.familias.map(famHTML).join('') || (reset ? '<div class="empty">Aún no hay familias (20 relaciones creadas).</div>' : ''));
      $('filt').textContent = d.total;
      $('more').hidden = true;
    } catch (e) { $('res').textContent = 'error: ' + e.message; }
    busy = false; return;
  }
  const est = tab === 'abierto' ? 'abierto' : tab;
  const p = new URLSearchParams({
    q: $('q').value.trim(), categoria: $('cat').value, prioridad: $('pri').value,
    estado: est, orden: $('ord').value, limit: PAGE, offset: off, lista: $('lst').value
  });
  if (FA.gen) p.set('genero', FA.gen);
  if (FA.dir) p.set('director', FA.dir);
  if (FA.anio) p.set('anio', FA.anio);
  if (FA.plat) p.set('plataforma', FA.plat);
  if (FA.autor) p.set('autor', FA.autor);
  if (FA.album) p.set('album', FA.album);
  if (FA.disp) p.set('disponible', FA.disp);
  renderChipFilter();
  try {
    const d = await api('/items?' + p);
    tot = d.total; off += d.items.length;
    $('out').insertAdjacentHTML('beforeend', d.items.map(card).join('') || (reset ? '<div class="empty">Nada por aquí 🎉</div>' : ''));
    $('filt').textContent = tot;
    $('res').textContent = `${off} de ${tot}`;
    $('more').hidden = off >= tot;
  } catch (e) { $('res').textContent = 'error: ' + e.message; }
  busy = false;
}

// ---------- familias (F3) ----------
function famHTML(f) {
  const first = f.miembros[0];
  const name = first.titulos.length ? first.titulos[0].titulo : ('#' + first.id);
  const rels = f.relaciones.map(r => `${esc(r.base)} →${esc(r.tipo)}→ ${esc(r.relacionado)}`).join(' · ');
  return `<div class="fam">
    <div class="famhead">👪 ${esc(name)} <small>${f.miembros.length} entradas${rels ? ' · ' + rels : ''}</small></div>
    ${f.miembros.map(card).join('')}
  </div>`;
}

// ---------- contadores ----------
async function renderStats() {
  try {
    const l = encodeURIComponent($('lst').value);
    const p = await api('/items?estado=abierto&limit=1&lista=' + l);
    const h = await api('/items?estado=Hecho&limit=1&lista=' + l);
    $('spend').textContent = p.total;
    $('sdn').textContent = h.total;
    $('stats').textContent = (p.total + h.total) + ' entradas';
  } catch (e) {}
}

// ---------- alta rapida ----------
const CAT_FIELDS = {
  Peliculas: ['anio', 'credit', 'gen', 'disp'], Series: ['anio', 'credit', 'gen', 'disp'], Anime: ['anio', 'credit', 'gen', 'disp'],
  Documentales: ['anio', 'credit', 'gen', 'disp'], Cortometrajes: ['anio', 'credit', 'gen'],
  Videojuegos: ['anio', 'plat', 'gen'], Libros: ['anio', 'credit', 'gen'], Comics: ['anio', 'credit', 'gen'],
  Manga: ['anio', 'credit', 'gen'], Otros: ['anio', 'credit'],
};
const DIR_CATS = new Set(['Peliculas', 'Series', 'Anime', 'Documentales', 'Cortometrajes']);
let TP_PLAT = null, TP_GEN = null, LAST_TAG_CAT = null;
// QUE TAGS PERTENECEN A CADA CATEGORIA (usuario 26-11: plataforma de juegos NO en peliculas, y asi todo)
function tagSections(cat, mus) {
  if (mus) return { plat: false, gen: false };
  if (cat === 'Videojuegos') return { plat: true, gen: true };
  if (['Peliculas', 'Series', 'Anime', 'Documentales', 'Cortometrajes', 'Libros', 'Comics', 'Manga'].includes(cat)) return { plat: false, gen: true };
  return { plat: false, gen: false };   // Otros y demas: sin tags fijos
}
function tpOpts(kind, cat, selected) {
  const base = { multi: true, selected: selected || [] };
  if (kind === 'plat') return { ...base, max: 6, values: (FACETS.plataformas || []).slice(), placeholder: 'Plataforma… (Enter = nueva)' };
  // vocabulario SOLO de la categoria elegida (nada de generos de cine en un juego)
  return { ...base, max: 3, values: ((FACETS.generos_cat || {})[cat] || []).slice(), placeholder: 'Género… (Enter = nuevo)' };
}
function resetTagPickers(cat) {
  TP_PLAT = makeTagPicker($('tp_plat'), tpOpts('plat', cat));
  TP_GEN = makeTagPicker($('tp_gen'), tpOpts('gen', cat));
  LAST_TAG_CAT = cat || null;
}
function creditLabel(cat, mus) {
  if (mus) return 'Grupo / Artista';
  if (DIR_CATS.has(cat)) return cat === 'Series' ? 'Creador' : 'Director';
  return 'Autor';
}
function toggleAddFields() {
  const mus = $('fl').value === 'Musica';
  const cat = $('fc').value;
  const show = mus ? ['anio', 'credit', 'album'] : (CAT_FIELDS[cat] || []);
  const secs = tagSections(cat, mus);
  $('f_anio').hidden = !show.includes('anio');
  $('f_autor').hidden = !show.includes('credit');
  $('f_album').hidden = !show.includes('album');
  $('f_disp').hidden = !show.includes('disp');
  $('f_plat').hidden = !secs.plat;
  $('f_gen').hidden = !secs.gen;
  // al cambiar de categoria: reconstruir pickers con el vocabulario DE ESA CATEGORIA
  if (cat !== LAST_TAG_CAT) {
    if (TP_PLAT) TP_PLAT = makeTagPicker($('tp_plat'), tpOpts('plat', cat));
    if (TP_GEN) TP_GEN = makeTagPicker($('tp_gen'), tpOpts('gen', cat));
    LAST_TAG_CAT = cat || null;
  }
  const al = $('fau');
  if (al) al.placeholder = creditLabel(cat, mus);
  const sub = document.querySelector('#frm [type=submit]');
  if (sub) sub.disabled = !cat;
}
// ---------- multi-categoria en el alta (usuario 16-12): la misma obra puede vivir en varias ----------
function CATS_LIST() { return (FACETS && FACETS.categorias && FACETS.categorias.length) ? FACETS.categorias : CATS_DEFAULT(); }
function catSelects() {
  return [document.getElementById('fc'), ...Array.from(document.querySelectorAll('#fc_extra select'))].filter(Boolean);
}
function rebuildCatOptions() {
  const sels = catSelects();
  const chosen = sels.map(s => s.value).filter(Boolean);
  sels.forEach((s, i) => {
    const cur = s.value;
    const others = sels.filter((_, j) => j !== i).map(x => x.value).filter(Boolean);
    const opts = [''].concat(CATS_LIST().filter(c => !others.includes(c)));
    s.innerHTML = opts.map(c => `<option value="${esc(c)}"${c === cur ? ' selected' : ''}>${c || (i === 0 ? '— Categoría * —' : '— También en… (opcional) —')}</option>`).join('');
    if (i === 0) { const ph = s.querySelector('option'); if (ph) ph.disabled = true; }
  });
  const add = document.getElementById('fcmore');
  if (add) add.disabled = chosen.length >= 10;
  const ex = document.getElementById('fc_extra');
  if (ex) ex.hidden = !ex.querySelector('select');
}
function clearExtraCats() {
  const ex = document.getElementById('fc_extra');
  if (ex) { ex.innerHTML = ''; ex.hidden = true; }
}
function extraCats() {
  return Array.from(document.querySelectorAll('#fc_extra select')).map(s => s.value).filter(Boolean);
}
const _fcmore = document.getElementById('fcmore');
if (_fcmore) _fcmore.addEventListener('click', () => {
  const host = document.getElementById('fc_extra');
  if (!host || host.querySelectorAll('select').length >= 9) return;
  const row = document.createElement('div');
  row.style.cssText = 'display:flex;gap:6px;align-items:center';
  const sel = document.createElement('select');
  sel.style.flex = '1';
  sel.addEventListener('change', rebuildCatOptions);
  const x = document.createElement('button');
  x.type = 'button'; x.textContent = '✕'; x.title = 'Quitar esta categoría';
  x.style.cssText = 'width:34px;height:34px;border:none;border-radius:8px;background:#2a333f;color:#fff;cursor:pointer';
  x.addEventListener('click', () => { row.remove(); rebuildCatOptions(); });
  row.appendChild(sel); row.appendChild(x);
  host.appendChild(row);
  host.hidden = false;
  rebuildCatOptions();
  sel.focus();
});
const _fc0 = document.getElementById('fc');
if (_fc0) _fc0.addEventListener('change', rebuildCatOptions);
$('fc').addEventListener('change', toggleAddFields);
let nearT;
$('ft').addEventListener('input', () => {
  clearTimeout(nearT);
  const q = $('ft').value.trim();
  if (q.length < 3) { $('near').hidden = true; return; }
  nearT = setTimeout(async () => {
    try {
      const lq = encodeURIComponent($('fl').value || 'La Lista');
      const [d, sim] = await Promise.all([
        api('/items?q=' + encodeURIComponent(q) + '&limit=4&lista=' + lq),
        api('/similar?q=' + encodeURIComponent(q) + '&lista=' + lq).catch(() => ({ similar: [] }))
      ]);
      const ids = new Set();
      const hits = [];
      for (const s of sim.similar) {
        hits.push({ id: s.id, titulos: [{ categoria: s.categoria, titulo: s.titulo }], dup: true });
        ids.add(s.id);
      }
      for (const h of d.items.slice(0, 4)) if (!ids.has(h.id)) { hits.push(h); ids.add(h.id); }
      if (!hits.length) { $('near').hidden = true; return; }
      $('near').hidden = false;
      const catSel = $('fc').value;
      const simIds = new Set(sim.similar.map(s => s.id));
      $('near').innerHTML = (simIds.size ? '⚠️ Ya tienes algo parecido: ' : '¿Querías decir…? ') + hits.slice(0, 5).map(h => {
        const t0 = h.titulos[0] || {};
        const same = (t0.titulo || '').trim().toLowerCase() === q.trim().toLowerCase();
        const hasCat = h.titulos.some(t => t.categoria === catSel);
        const extra = (same && !hasCat && catSel) ? `<span class="lnk" data-addcat="${h.id}" data-cat="${esc(catSel)}" data-t="${esc(t0.titulo || '')}">➕ ${esc(catSel)}</span>` : '';
        const warn = simIds.has(h.id) ? '⚠️ ' : '';
        return `<span class="q" data-use="${h.id}" data-t="${esc(t0.titulo || '')}">${warn}${esc(t0.titulo || ('#' + h.id))} <b>#${h.id}</b>${extra}</span>`;
      }).join('') +
      '<div class="meta">Tócala para ir a esa entrada; ➕ la añade también en otra categoría (manga+anime, libro+peli…).</div>';
    } catch (e) {}
  }, 350);
});
$('near').addEventListener('click', async ev => {
  const ac = ev.target.closest('[data-addcat]');
  if (ac) {
    ev.stopPropagation();
    try {
      await api('/items/' + ac.dataset.addcat + '/titles', { method: 'POST', body: JSON.stringify({ categoria: ac.dataset.cat, titulo: ac.dataset.t }) });
      toast('Añadida categoría ' + ac.dataset.cat + ' a #' + ac.dataset.addcat + ' ✓');
      $('dlg').close();
      await load(true); renderStats();
    } catch (e) { toast('no se pudo: ' + e.message); }
    return;
  }
  const el = ev.target.closest('[data-use]');
  if (!el) return;
  $('dlg').close();
  tab = ''; document.querySelectorAll('.tab').forEach(x => x.classList.toggle('on', x.dataset.tab === ''));
  $('q').value = el.dataset.t;
  await load(true);
  const cardEl = document.querySelector(`.card[data-id="${el.dataset.use}"]`);
  if (cardEl) { openDetail(cardEl, true); cardEl.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
});
// ---------- picker de relaciones (alta + ficha) ----------
const REL_TYPES = ['misma-obra', 'adaptacion', 'remake', 'port', 'secuela', 'precuela', 'spin-off', 'ampliacion', 'edicion'];

function makeRelPicker(host, cats, onSave) {
  host.innerHTML = `
    <div class="relpicker">
      <div class="rprow"><select class="rptype">${REL_TYPES.map(t => `<option value="${t}">${relIcon(t)} ${t}</option>`).join('')}</select></div>
      <div class="rprow"><input class="rpq" type="search" placeholder="Buscar entrada existente…" autocomplete="off"></div>
      <div class="rpres"></div>
      <div class="rprow"><input class="rpnew" placeholder="…o título de una entrada NUEVA"><select class="rpnewcat">${cats.map(c => `<option>${esc(c)}</option>`).join('')}</select><button type="button" class="rpnewadd">+ usar</button></div>
      <div class="rpend" hidden></div>
      ${onSave ? '<div class="rprow"><button type="button" class="rpsave" style="flex:1;padding:9px;border-radius:8px;border:1px solid var(--ac);background:#22344a;color:#cfe6ff;font-size:14px;cursor:pointer">Guardar relación</button></div>' : ''}
    </div>`;
  const $h = sel => host.querySelector(sel);
  let pending = null;
  function tipo() { return $h('.rptype').value; }
  function showPend() {
    const el = $h('.rpend');
    if (!pending) { el.hidden = true; el.innerHTML = ''; return; }
    el.hidden = false;
    const lbl = pending.label || ('(nueva: ' + pending.crear.titulo + ')');
    el.innerHTML = `<button type="button" class="rp-x">✕</button>🔗 <b>${esc(pending.tipo)}</b> → ${esc(lbl)}`;
    el.querySelector('.rp-x').onclick = () => { pending = null; showPend(); };
  }
  $h('.rptype').addEventListener('change', () => { if (pending) { pending.tipo = tipo(); showPend(); } });
  let t;
  $h('.rpq').addEventListener('input', () => {
    clearTimeout(t);
    t = setTimeout(async () => {
      const q = $h('.rpq').value.trim();
      if (q.length < 2) { $h('.rpres').innerHTML = ''; return; }
      try {
        const d = await api('/items?q=' + encodeURIComponent(q) + '&limit=6&estado=');
        $h('.rpres').innerHTML = d.items.map(h => {
          const tt = h.titulos[0] || {};
          return `<button type="button" class="q" data-id="${h.id}" data-lbl="${esc(tt.titulo || '#' + h.id)}">${esc(tt.titulo || '#' + h.id)} <span class="meta">${esc(tt.categoria || '')} · #${h.id}</span></button>`;
        }).join('') || '<div class="meta">nada por aquí</div>';
      } catch (e) {}
    }, 300);
  });
  $h('.rpres').addEventListener('click', ev => {
    const b = ev.target.closest('[data-id]');
    if (!b) return;
    pending = { tipo: tipo(), to_id: +b.dataset.id, label: b.dataset.lbl };
    showPend();
  });
  $h('.rpnewadd').addEventListener('click', () => {
    const tt = $h('.rpnew').value.trim();
    if (!tt) return;
    pending = { tipo: tipo(), crear: { titulo: tt, categoria: $h('.rpnewcat').value } };
    showPend();
  });
  if (onSave) $h('.rpsave').addEventListener('click', () => onSave(pending));
  host.setPending = p => { pending = p; showPend(); };
  host.getPending = () => pending;
  host.clearPending = () => { pending = null; showPend(); };
  return host;
}

// ---------- picker de tags: token field (chips elegidos + dropdown de sugerencias) ----------
// Patron Material/MUI: solo lo elegido ocupa sitio; el vocabulario sale al escribir/focalizar.
function makeTagPicker(host, opts) {
  const values = (opts.values || []).slice();
  let sel = (opts.selected || []).slice();
  let dirty = false;
  const max = opts.max || 6;
  const multi = opts.multi !== false;
  const has = v => values.some(x => x.toLowerCase() === v.toLowerCase());
  function canon(v) {
    const hit = values.find(x => x.toLowerCase() === v.toLowerCase());
    if (hit) return hit;
    const al = (FACETS.aliases || {});
    return al[v.toLowerCase()] || v;
  }
  function add(v) {
    v = String(v);
    if (multi) {
      if (sel.some(s => s.toLowerCase() === v.toLowerCase())) return;
      if (sel.length >= max) { toast('Máximo ' + max + ' · quita alguno antes'); return; }
      sel.push(v);
    } else sel = [v];
    dirty = true;
    render('', true);
  }
  function remove(v) { sel = sel.filter(x => x !== v); dirty = true; render(''); }
  function commit(txt) {
    const c = canon((txt || '').trim());
    if (!c) return;
    if (!has(c)) { values.push(c); values.sort(opts.sort || undefined); }
    add(c);
  }
  function suggest(q0) {
    const q = (q0 || '').trim().toLowerCase();
    const out = values.filter(v => !sel.some(s => s.toLowerCase() === v.toLowerCase()))
      .filter(v => !q || v.toLowerCase().includes(q)).slice(0, 24);
    const exact = [...values, ...sel].some(v => v.toLowerCase() === q);
    if (q && !exact) return [{ nuevo: q0.trim() }].concat(out);
    return out;
  }
  function render(filt, focus) {
    host.innerHTML = `<div class="tfbox">`
      + sel.map(v => `<span class="tfchip">${esc(v)}<button type="button" data-rm="${esc(v)}" aria-label="quitar">✕</button></span>`).join('')
      + `<input class="tf" type="text" placeholder="${esc(opts.placeholder || 'escribe…')}" autocomplete="off" value="${esc(filt || '')}">`
      + `</div><div class="tflist"></div>`;
    const inp = host.querySelector('.tf');
    const box = host.querySelector('.tfbox');
    const list = host.querySelector('.tflist');
    if (focus) inp.focus();
    let hl = -1;
    function showList() {
      const items = suggest(inp.value);
      if (!items.length) { list.classList.remove('on'); list.innerHTML = ''; return; }
      hl = 0;
      list.innerHTML = items.map((v, i) => v.nuevo !== undefined
        ? `<button type="button" class="o new${i === hl ? ' hl' : ''}" data-new="${esc(v.nuevo)}">＋ ${esc(v.nuevo)} <span style="color:var(--mut)">(nuevo)</span></button>`
        : `<button type="button" class="o${i === hl ? ' hl' : ''}" data-v="${esc(v)}">${esc(v)}</button>`).join('');
      list.classList.add('on');
    }
    function hideList() { list.classList.remove('on'); }
    function moveHl(d) {
      const os = [...list.querySelectorAll('.o')];
      if (!os.length) return;
      hl = (hl + d + os.length) % os.length;
      os.forEach((o, i) => o.classList.toggle('hl', i === hl));
      os[hl].scrollIntoView({ block: 'nearest' });
    }
    function pick(o) {
      if (o.dataset.new !== undefined) commit(o.dataset.new); else add(o.dataset.v);
      host.dispatchEvent(new Event('input', { bubbles: true }));
    }
    inp.addEventListener('focus', showList);
    inp.addEventListener('input', showList);
    inp.addEventListener('keydown', ev => {
      if (ev.key === 'ArrowDown') { ev.preventDefault(); if (!list.classList.contains('on')) showList(); else moveHl(1); }
      else if (ev.key === 'ArrowUp') { ev.preventDefault(); moveHl(-1); }
      else if (ev.key === 'Enter') {
        ev.preventDefault();
        const os = [...list.querySelectorAll('.o')];
        if (list.classList.contains('on') && os[hl]) pick(os[hl]);
        else if (inp.value.trim()) { pick({ dataset: { new: inp.value.trim() } }); }
      }
      else if (ev.key === 'Backspace' && !inp.value && sel.length) { remove(sel[sel.length - 1]); host.dispatchEvent(new Event('input', { bubbles: true })); }
      else if (ev.key === 'Escape') hideList();
    });
    inp.addEventListener('blur', () => setTimeout(hideList, 180));
    box.addEventListener('click', ev => { if (!ev.target.closest('.tfchip')) inp.focus(); });
    list.addEventListener('mousedown', ev => { const o = ev.target.closest('.o'); if (!o) return; ev.preventDefault(); pick(o); });
    host.querySelectorAll('[data-rm]').forEach(b => b.addEventListener('click', () => { remove(b.dataset.rm); host.dispatchEvent(new Event('input', { bubbles: true })); }));
  }
  render('');
  return {
    get: () => sel.slice(),
    changed: () => dirty,
    clear: () => { sel = []; dirty = false; render(''); },
    setValues: arr => { for (const v of arr || []) if (!has(v)) values.push(v); },
    addVocab: v => { if (!has(v)) values.push(v); },
  };
}

async function applyRelPick(newId, pick) {
  if (!pick) return;
  let toId = pick.to_id;
  if (pick.crear) {
    try {
      const r = await api('/items', { method: 'POST', body: JSON.stringify({ titulo: pick.crear.titulo, categoria: pick.crear.categoria }) });
      toId = r.id;
    } catch (e) {
      const m = String(e.message).match(/(\d+)/);
      if (m) toId = +m[1];           // ya existia: enlazar con la existente igualmente
      else throw e;
    }
  }
  if (toId && toId !== newId) {
    // desde la ficha de A con tipo X y objetivo B se entiende "A es X de B"
    // convencion BD: to es <tipo> de from  ->  from=B, to=A
    await api('/relaciones', { method: 'POST', body: JSON.stringify({ from_id: toId, to_id: newId, tipo: pick.tipo }) });
  }
}

$('add').addEventListener('click', () => { $('fl').value = $('lst').value; $('fc').value = ''; if (typeof clearExtraCats === 'function') clearExtraCats(); if (typeof rebuildCatOptions === 'function') rebuildCatOptions(); resetTagPickers(''); toggleAddFields(); $('dlg').showModal(); });
let ADDPICK = null;
function CATS_DEFAULT() { return ['Videojuegos', 'Peliculas', 'Series', 'Anime', 'Manga', 'Comics', 'Libros', 'Documentales', 'Cortometrajes', 'Otros']; }
$('dlgX').addEventListener('click', () => $('dlg').close());
$('dlgX2').addEventListener('click', () => $('dlg').close());
$('frm').addEventListener('submit', async ev => {
  ev.preventDefault();
  const body = { titulo: $('ft').value.trim(), categoria: $('fc').value,
    categorias: (typeof extraCats === 'function') ? extraCats() : null,
    auto_poster: true,   // 16-12: alta con portada automatica si hay candidato claro
    prioridad: $('fp').value || null, notas: $('fn').value || null,
    anio: $('fa').value ? +$('fa').value : null,
    album: $('fa2') && !$('f_album').hidden ? $('fa2').value || null : null,
    disponible: $('f_disp') && !$('f_disp').hidden ? $('fd').value.trim() || null : null,
    plataformas: !$('f_plat').hidden && TP_PLAT ? TP_PLAT.get() : null,
    generos: !$('f_gen').hidden && TP_GEN ? TP_GEN.get() : null,
    lista: $('fl').value };
  const credit = $('fau').value.trim();
  if (!$('f_autor').hidden && credit) {
    if (body.lista === 'Musica' || DIR_CATS.has(body.categoria)) body.director = credit;
    else body.autor = credit;
  }
  if (!body.titulo) return;
  if (!body.categoria) { toast('Elige una categoría primero'); return; }
  try {
    const r = await api('/items', { method: 'POST', body: JSON.stringify(body) });
    const pick = ADDPICK && ADDPICK.getPending();
    if (pick) { try { await applyRelPick(r.id, pick); } catch (e) { toast('entrada creada, pero la relación falló: ' + e.message); } }
    if (ADDPICK) ADDPICK.clearPending();
    // enriquecer vocabulario en memoria para el siguiente alta
    (body.plataformas || []).forEach(v => TP_PLAT && TP_PLAT.addVocab(v));
    (body.generos || []).forEach(v => TP_GEN && TP_GEN.addVocab(v));
    $('dlg').close();
    ['ft', 'fn', 'fa', 'fau', 'fa2', 'fd'].forEach(id => { const el = $(id); if (el) el.value = ''; });
    if (TP_PLAT) TP_PLAT.clear();
    if (TP_GEN) TP_GEN.clear();
    $('fp').value = ''; $('fc').value = ''; $('fl').value = 'La Lista';
    if (typeof clearExtraCats === 'function') clearExtraCats();
    if (typeof rebuildCatOptions === 'function') rebuildCatOptions();
    LAST_TAG_CAT = null;
    $('near').hidden = true; toggleAddFields();
    $('q').value = '';
    if (tab === 'Hecho') { tab = 'abierto'; document.querySelectorAll('.tab').forEach(x => x.classList.toggle('on', x.dataset.tab === 'abierto')); }
    await load(true);
    renderStats();
    toast(`Añadido: ${body.titulo} (#${r.id})`);
  } catch (e) {
    const msg = String(e.message || '');
    if (msg.includes('posible duplicado') || msg.includes('ya existe') || e.http === 409) {
      const pick = ADDPICK && ADDPICK.getPending();
      const m = msg.match(/#?(\d+)/);
      if (msg.includes('posible duplicado') && !pick) {
        // avisar y permitir confirmar que es otra entrada distinta
        if (window.confirm(msg + '\n\n¿Añadir de todas formas?')) {
          try {
            const r2 = await api('/items', { method: 'POST', body: JSON.stringify({ ...body, force: true }) });
            $('dlg').close();
            ['ft', 'fn', 'fa', 'fau', 'fa2', 'fd'].forEach(id => { const el = $(id); if (el) el.value = ''; });
            if (TP_PLAT) TP_PLAT.clear();
            if (TP_GEN) TP_GEN.clear();
            await load(true); renderStats();
            toast(`Añadido (forzado): ${body.titulo} (#${r2.id})`);
          } catch (e3) { toast('Error: ' + e3.message); }
        }
        return;
      }
      if (pick && m) {
        // ya existe + habia intencion de relacion -> enlazar con la existente en vez de duplicar
        const exId = +m[1];
        try {
          let toId = pick.to_id;
          if (pick.crear) {
            const rr = await api('/items', { method: 'POST', body: { titulo: pick.crear.titulo, categoria: pick.crear.categoria } });
            toId = rr.id;
          }
          if (toId && toId !== exId) await api('/relaciones', { method: 'POST', body: JSON.stringify({ from_id: toId, to_id: exId, tipo: pick.tipo }) });
          toast('Ya existía (#' + exId + ') — relación creada ✓');
          ADDPICK.clearPending(); $('dlg').close();
          await load(true); renderStats();
          return;
        } catch (e2) {}
      }
      toast('Ya existe en la lista: buéscalo y edítalo'); $('dlg').close();
    }
    else toast('Error: ' + e.message);
  }
});

// ---------- relacion desde la ficha (data-act="addrel") ----------
function toggleRelFromFicha(cardEl) {
  const id = +cardEl.dataset.id;
  const det = cardEl.querySelector('.detail');
  if (!det) return;
  if (det._relhost) { det._relhost.remove(); det._relhost = null; return; }
  const host = document.createElement('div');
  host.style.marginTop = '8px';
  det.appendChild(host);
  det._relhost = makeRelPicker(host, (FACETS.categorias && FACETS.categorias.length) ? FACETS.categorias : CATS_DEFAULT(), async (pending) => {
    if (!pending) { toast('Elige primero una entrada o escribe un título nuevo'); return; }
    try {
      await applyRelPick(id, pending);
      toast('Relación creada ✓');
      host.remove(); det._relhost = null;
      openDetail(cardEl, true);
    } catch (e) { toast('falló: ' + e.message); }
  });
}

// ---------- portadas: buscador multi-fuente (06-12) ----------
// BLINDADO: si el shell cacheado es viejo (sin #poster), no romper el arranque de la app.
let POSTER_CTX = null;   // {id, titulo, cat, plat, anio}
const POSTER_DOM = ['pt', 'pGo', 'pFu', 'pgrid', 'pmsg', 'pFile', 'pQuitar', 'pClose', 'pkeys', 'kSave', 'kTmdb', 'kTmdbV4', 'kIgdbId', 'kIgdbTok', 'kSsU', 'kSsP', 'kmsg'];
const HAS_POSTER_UI = POSTER_DOM.every(id => !!document.getElementById(id));
async function loadProvidersIntoDlg() {
  if (!HAS_POSTER_UI) return;
  try {
    const p = await api('/proveedores');
    $('kmsg').textContent = 'TMDB ' + (p.tmdb ? '✓' : '—') + ' · IGDB ' + (p.igdb ? '✓' : '—') + ' · ScreenScraper ' + (p.screenscraper ? '✓' : '—') + ' (guardadas localmente en este PC)';
  } catch (e) {}
}
$('kSave') && $('kSave').addEventListener('click', async () => {
  const body = {};
  if ($('kTmdb').value.trim()) body.tmdb_key = $('kTmdb').value.trim();
  if ($('kTmdbV4') && $('kTmdbV4').value.trim()) body.tmdb_token_v4 = $('kTmdbV4').value.trim();
  if ($('kIgdbId').value.trim()) body.igdb_client_id = $('kIgdbId').value.trim();
  if ($('kIgdbTok').value.trim()) body.igdb_token = $('kIgdbTok').value.trim();
  if ($('kSsU').value.trim() || $('kSsP').value.trim()) {
    body.ss_ssid = $('kSsU').value.trim();
    if ($('kSsP').value.trim()) body.ss_sspassword = $('kSsP').value.trim();
  }
  if (!Object.keys(body).length) { $('kmsg').textContent = 'nada que guardar'; return; }
  try {
    await api('/proveedores', { method: 'POST', body: JSON.stringify(body) });
    ['kTmdb', 'kTmdbV4', 'kIgdbId', 'kIgdbTok', 'kSsU', 'kSsP'].forEach(x => { const e = $(x); if (e) e.value = ''; });
    $('kmsg').textContent = 'guardado ✓';
    loadProvidersIntoDlg();
  } catch (e) { $('kmsg').textContent = 'error: ' + e.message; }
});
async function refreshCardPoster(id) {
  const el = document.querySelector(`.card[data-id="${id}"]`);
  if (!el) return;
  try {
    const d = await api('/items/' + id);
    el.outerHTML = card(d);
    const nc = document.querySelector(`.card[data-id="${id}"]`);
    if (nc) openDetail(nc, true);
  } catch (e) {}
}

function openPosterDlg(cardEl) {
  if (!HAS_POSTER_UI) { toast('Recarga la pagina (Ctrl+F5) para abrir el buscador de portadas'); return; }
  if (!cardEl || !cardEl.dataset) return;
  const id = +cardEl.dataset.id;
  const det = cardEl.querySelector('.detail');
  const g = f => det && det.querySelector(`[data-f="${f}"]`);
  POSTER_CTX = {
    id,
    titulo: (g && g('titulo') && g('titulo').value.trim()) || (cardEl.querySelector('.t') || {}).textContent || '',
    cat: (g && g('categoria') && g('categoria').value) || ((cardEl.querySelector('[data-cat]') || {}).textContent || '').trim() || '',
    plat: (((cardEl.querySelector('[data-plat]') || {}).textContent) || '').trim(),
    anio: (g && g('anio') && +g('anio').value) || 0
  };
  $('pt').value = POSTER_CTX.titulo;
  $('pgrid').innerHTML = '';
  $('pmsg').textContent = 'Pulsa 🔎 Buscar; toca una imagen para usarla. Tus claves y copias, en ⚙ Ajustes.';
  $('poster').showModal();
  doPosterSearch();
}
async function doPosterSearch() {
  if (!POSTER_CTX) return;
  const q = $('pt').value.trim();
  if (q.length < 2) { $('pmsg').textContent = 'Escribe al menos 2 caracteres'; return; }
  $('pmsg').textContent = 'Buscando en ScreenScraper/Wikimedia/OpenLibrary…';
  let d;
  try {
    const p = new URLSearchParams({ q, categoria: POSTER_CTX.cat || '', plataforma: POSTER_CTX.plat || '', anio: POSTER_CTX.anio || 0 });
    d = await api('/carteles?' + p);
  } catch (e) { $('pmsg').textContent = 'error: ' + e.message; return; }
  const fijos = (d.errores || []);
  const fijo = (d.claves && !d.claves.tmdb) ? ' TMDB/IGDB piden tu key en ⚙ Ajustes.' : '';
  $('pmsg').textContent = (d.resultados.length ? d.resultados.length + ' resultados.' : 'Sin resultados.') + fijo + (fijos.length ? ' (' + fijos.join('; ') + ')' : '');
  const fSel = $('pFu').value;
  const res = fSel ? d.resultados.filter(x => x.fuente === fSel) : d.resultados;
  POSTER_CTX.res = d.resultados;
  renderPosterGrid(res);
}
function renderPosterGrid(res) {
  $('pgrid').innerHTML = res.map((x, i) => `
    <div class="pcell" data-i="${i}" title="${esc((x.titulo || '') + ' · ' + (x.fuente || ''))}">
      <span class="pfu">${esc(x.fuente)}${x.extra ? ' · ' + esc(x.extra) : ''}</span>
      <img loading="lazy" src="api/carteles/proxy?url=${encodeURIComponent(x.url)}&w=260" alt="">
      <div class="pmeta">${esc((x.titulo || '').slice(0, 44))}${x.anio ? ' <b>' + esc(String(x.anio)) + '</b>' : ''}</div>
    </div>`).join('') || '<div class="meta" style="grid-column:1/-1">nada que mostrar — prueba otros términos</div>';
  // mapeo i->item por filtro
  $('pgrid')._items = res;
}
$('pGo') && $('pGo').addEventListener('click', doPosterSearch);
$('pt') && $('pt').addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); doPosterSearch(); } });
$('pFu') && $('pFu').addEventListener('change', () => renderPosterGrid((POSTER_CTX && POSTER_CTX.res || []).filter(x => !$('pFu').value || x.fuente === $('pFu').value)));
$('pgrid') && $('pgrid').addEventListener('click', async ev => {
  const cell = ev.target.closest('.pcell');
  if (!cell || !POSTER_CTX) return;
  const x = (cell.parentElement._items || [])[+cell.dataset.i];
  if (!x) return;
  cell.classList.add('sel');
  try {
    const r = await api('/items/' + POSTER_CTX.id + '/poster', { method: 'POST', body: JSON.stringify({ url: x.url }) });
    toast('Portada aplicada ✓ (' + r.kb + ' KB)');
    $('poster').close();
    refreshCardPoster(POSTER_CTX.id);
  } catch (e) { cell.classList.remove('sel'); toast('no se pudo: ' + e.message); }
});
$('pFile') && $('pFile').addEventListener('change', async () => {
  const f = $('pFile').files && $('pFile').files[0];
  if (!f || !POSTER_CTX) return;
  const rd = new FileReader();
  rd.onload = async () => {
    try {
      const r = await api('/items/' + POSTER_CTX.id + '/poster', { method: 'POST', body: JSON.stringify({ b64: rd.result }) });
      toast('Portada subida ✓ (' + r.kb + ' KB)');
      $('poster').close();
      refreshCardPoster(POSTER_CTX.id);
    } catch (e) { toast('no se pudo: ' + e.message); }
  };
  rd.readAsDataURL(f);
  $('pFile').value = '';
});
$('pQuitar') && $('pQuitar').addEventListener('click', async () => {
  if (!POSTER_CTX) return;
  try {
    await api('/items/' + POSTER_CTX.id + '/poster', { method: 'DELETE' });
    toast('Portada quitada ✓');
    $('poster').close();
    refreshCardPoster(POSTER_CTX.id);
  } catch (e) { toast('no se pudo: ' + e.message); }
});
$('pClose') && $('pClose').addEventListener('click', () => $('poster').close());

// ---------- portada: auto + importar por URL (16-12, usuario: «todo lo posible automatico») ----------
$('pAuto') && $('pAuto').addEventListener('click', async () => {
  if (!POSTER_CTX) return;
  $('pAuto').disabled = true;
  $('pmsg').textContent = 'Buscando la mejor portada automaticamente…';
  try {
    const r = await api('/items/' + POSTER_CTX.id + '/poster/auto', { method: 'POST' });
    if (r.poster) { toast('Portada automatica aplicada ✓'); $('poster').close(); refreshCardPoster(POSTER_CTX.id); }
    else { $('pmsg').textContent = 'Sin candidato claro: busca abajo, pega una URL o sube un archivo.'; }
  } catch (e) { $('pmsg').textContent = 'error: ' + e.message; }
  $('pAuto').disabled = false;
});
$('pUrlGo') && $('pUrlGo').addEventListener('click', async () => {
  const u = $('pUrl') && $('pUrl').value.trim();
  if (!u || !POSTER_CTX) { toast('Pega primero la URL de la imagen'); return; }
  try {
    const r = await api('/items/' + POSTER_CTX.id + '/poster', { method: 'POST', body: JSON.stringify({ url: u }) });
    toast('Portada desde URL ✓ (' + r.kb + ' KB)');
    $('poster').close();
    refreshCardPoster(POSTER_CTX.id);
  } catch (e) { toast('no se pudo: ' + e.message + ' (si el dominio no esta permitido, descarga la imagen y subela como archivo)'); }
});

// ---------- ajustes: copias de seguridad (16-12) ----------
const AJ_DOM = ['gear', 'ajustes', 'bkDest', 'bkGo', 'bkMsg'];
$('gear') && $('gear').addEventListener('click', async () => {
  const d = $('ajustes'); if (!d) return;
  d.showModal();
  $('bkMsg').textContent = 'Consultando destinos…';
  try {
    const s = await api('/backup-dests');
    const sel = $('bkDest');
    sel.innerHTML = (s.dests || []).map(x => `<option value="${esc(x.raiz)}">${esc(x.raiz)} · ${x.libre_gb} GB libres</option>`).join('') || '<option value="">(sin discos)</option>';
    if (s.default) { const op = Array.from(sel.options).find(o => s.default.toLowerCase().startsWith(o.value.toLowerCase())); if (op) { sel.value = op.value; } else { sel.insertAdjacentHTML('afterbegin', `<option value="${esc(s.default)}" selected>${esc(s.default)}</option>`); } }
    $('bkMsg').textContent = s.usb_ok ? 'El USB árbitro tiene su propia copia automática (sync).' : 'AVISO: el USB árbitro no esta accesible ahora.';
  } catch (e) { $('bkMsg').textContent = 'error: ' + e.message; }
});
$('ajX') && $('ajX').addEventListener('click', () => $('ajustes').close());
$('bkGo') && $('bkGo').addEventListener('click', async () => {
  const dest = $('bkDest').value;
  if (!dest) { $('bkMsg').textContent = 'elige destino'; return; }
  $('bkGo').disabled = true;
  $('bkMsg').textContent = '';
  try {
    const r = await api('/backup', { method: 'POST', body: JSON.stringify({ dest }) });
    // usuario 16-12: exito silencioso (solo marca el boton); si falla, si aviso
    const b = $('bkGo'); b.textContent = '✓';
    setTimeout(() => { b.textContent = 'Copiar ahora'; }, 2000);
    console.log('backup ok:', r.archivo, r.kb + ' KB');
  } catch (e) { $('bkMsg').textContent = '⚠ ' + e.message; }
  $('bkGo').disabled = false;
});

// ---------- volver arriba ----------
window.addEventListener('scroll', () => { const t = $('topbtn'); if (t) t.hidden = window.scrollY < 600; }, { passive: true });
$('topbtn').addEventListener('click', () => window.scrollTo({ top: 0, behavior: 'smooth' }));

// ---------- novedades (F13) ----------
async function loadNotif() {
  try {
    const d = await api('/notificaciones');
    const bell = $('bell');
    if (d.total > 0) { bell.hidden = false; $('belln').textContent = d.total; }
    else { bell.hidden = true; }
    if (!$('notif').hidden) renderNotif(d.notificaciones);
    return d;
  } catch (e) { return { total: 0, notificaciones: [] }; }
}
function renderNotif(list) {
  $('nlist').innerHTML = list.map(n =>
    `<button class="ncard" data-nid="${n.id}" data-item="${n.item_id || ''}">
      <span class="nfecha">${esc(n.creado)}</span>
      <div class="nk">${n.tipo === 'estreno' ? '🆕 ESTRENO' : '🔄 NOVEDAD'}</div>
      <div class="nt">${esc(n.titulo)}</div>
      ${n.detalle ? `<div class="nd">${esc(n.detalle)}</div>` : ''}
    </button>`).join('') || '<div class="empty">Nada nuevo 🎉</div>';
}
$('bell').addEventListener('click', async () => {
  const d = await loadNotif();
  $('notif').hidden = false;
  renderNotif(d.notificaciones);
});
$('nx').addEventListener('click', () => { $('notif').hidden = true; load(true); renderStats(); });
$('nall').addEventListener('click', async () => {
  await api('/notificaciones/leer', { method: 'POST', body: '{}' });
  await loadNotif();
  $('notif').hidden = true; load(true); renderStats();
});
$('nlist').addEventListener('click', async ev => {
  const c = ev.target.closest('.ncard');
  if (!c) return;
  await api('/notificaciones/leer', { method: 'POST', body: JSON.stringify({ ids: [+c.dataset.nid] }) });
  if (c.dataset.item) {
    $('notif').hidden = true;
    tab = ''; document.querySelectorAll('.tab').forEach(x => x.classList.toggle('on', x.dataset.tab === ''));
    $('q').value = ''; $('lst').value = 'La Lista';
    await load(true);
    jumpTo(+c.dataset.item);
  } else {
    c.remove(); loadNotif();
  }
});

// ---------- toast ----------
let toastT;
function toast(msg) {
  let el = $('toast');
  if (!el) { el = document.createElement('div'); el.id = 'toast'; el.style.cssText = 'position:fixed;left:50%;transform:translateX(-50%);bottom:84px;background:#2a333f;color:#e8edf2;border:1px solid #33404f;padding:10px 16px;border-radius:10px;font-size:14px;z-index:98'; document.body.appendChild(el); }
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastT);
  toastT = setTimeout(() => { el.hidden = true; }, 3000);
}


// ---------- listas de usuario (17-12) ----------
let LISTAS = ['La Lista'], LISTA_PRINCIPAL = 'La Lista';
function applyListas(lst) {
  if (!lst || !lst.length) return;
  LISTAS = lst.slice(); LISTA_PRINCIPAL = LISTAS[0] || LISTA_PRINCIPAL;
  const cur = $('lst') ? $('lst').value : '';
  if ($('lst')) {
    $('lst').innerHTML = LISTAS.map(n => `<option value="${esc(n)}">${n === LISTA_PRINCIPAL ? '📋 ' : '🗂 '}${esc(n)}</option>`).join('');
    $('lst').value = LISTAS.includes(cur) ? cur : LISTA_PRINCIPAL;
  }
  if ($('fl')) {
    const f = $('fl').value || LISTAS[0];
    $('fl').innerHTML = LISTAS.map(n => `<option value="${esc(n)}">En: ${esc(n)}</option>`).join('');
    $('fl').value = LISTAS.includes(f) ? f : LISTAS[0];
  }
  renderListasAjustes();
}
function renderListasAjustes() {
  const box = $('ajListaList'); if (!box) return;
  box.innerHTML = LISTAS.map(n => `
    <div class="prow" style="gap:8px;align-items:center">
      <span style="flex:1;font-size:13.5px">${n === LISTA_PRINCIPAL ? '📋 ' : '🗂 '}${esc(n)}${n === LISTA_PRINCIPAL ? ' <span class="meta">(principal)</span>' : ''}</span>
      ${n === LISTA_PRINCIPAL ? '' : `<button type="button" class="x" data-lstdel="${esc(n)}" style="padding:2px 10px;border-radius:8px">Borrar</button>`}
    </div>`).join('');
  box.querySelectorAll('[data-lstdel]').forEach(b => b.addEventListener('click', async () => {
    const n = b.dataset.lstdel;
    const msg = $('ajListaMsg'); if (msg) msg.textContent = '...';
    try {
      const r = await fetch('api/listas/' + encodeURIComponent(n), { method: 'DELETE' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || ('http ' + r.status));
      applyListas(d.listas); toast('Lista borrada: ' + n); if (msg) msg.textContent = '';
    } catch (e) { if (msg) msg.textContent = e.message; }
  }));
}
async function crearLista(nombre) {
  const r = await fetch('api/listas', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ nombre }) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || ('http ' + r.status));
  applyListas(d.listas);
  return d.nombre;
}

// ---------- arranque ----------
(async () => {
  FACETS = await (await fetch('api/facets')).json();
  applyListas(FACETS.listas || ['La Lista']);
  $('cat').insertAdjacentHTML('beforeend', FACETS.categorias.map(c => `<option>${esc(c)}</option>`).join(''));
  $('pri').insertAdjacentHTML('beforeend', FACETS.prioridades.map(c => `<option>${esc(c)}</option>`).join(''));
  $('fc').innerHTML = '<option value="" selected disabled>— Categoría * —</option>' + FACETS.categorias.map(c => `<option>${esc(c)}</option>`).join('');
  $('fp').insertAdjacentHTML('beforeend', FACETS.prioridades.map(c => `<option>${esc(c)}</option>`).join(''));
  const h = await (await fetch('api/health')).json();
  $('stats').textContent = `${h.items} entradas`;
  $('filt').textContent = h.items;
  if ($('dl_disp')) $('dl_disp').innerHTML = (FACETS.disponibles || []).map(x => `<option value="${esc(x)}">`).join('');
  resetTagPickers();
  $('fl').value = $('lst').value;
  ADDPICK = makeRelPicker($('relpick'), FACETS.categorias);
  toggleAddFields();
  load(true);
  renderStats();
  loadNotif();
  // el motor de novedades corre en paralelo al abrir: re-chequear a los 60-120s
  setTimeout(loadNotif, 60000);
  setTimeout(loadNotif, 120000);
})();

if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});

// ---------- listas de usuario: botones (17-12) ----------
document.addEventListener('click', (ev) => {
  const b = ev.target.closest('#lstNew'); if (!b) return;
  const nombre = prompt('Nombre de la lista nueva:');
  if (!nombre || !nombre.trim()) return;
  crearLista(nombre.trim()).then(n => { toast('Lista creada: ' + n); load(true); }).catch(e => toast('No se pudo crear: ' + e.message));
});
document.addEventListener('click', (ev) => {
  const b = ev.target.closest('#ajListaAdd'); if (!b) return;
  const inp = $('ajListaNew'); const msg = $('ajListaMsg');
  const nombre = (inp && inp.value || '').trim();
  if (!nombre) { if (msg) msg.textContent = 'escribe un nombre'; return; }
  if (msg) msg.textContent = '...';
  crearLista(nombre).then(n => { inp.value = ''; if (msg) msg.textContent = 'Lista creada: ' + n; toast('Lista creada: ' + n); }).catch(e => { if (msg) msg.textContent = e.message; });
});

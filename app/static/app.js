'use strict';
/* Scribe – Frontend (ohne Build-Schritt, Vanilla JS) */

// ---------- Hilfsfunktionen ----------
const $ = (sel, root = document) => root.querySelector(sel);
const app = $('#app');
let CONFIG = {};
let cleanups = [];
let navGuard = null; // Funktion, die false zurückgibt, wenn Navigation blockiert werden soll

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === 'class') el.className = v;
    else if (k === 'style' && typeof v === 'object') {
      for (const [sk, sv] of Object.entries(v)) sk.startsWith('--') ? el.style.setProperty(sk, sv) : (el.style[sk] = sv);
    }
    else if (k === 'html') el.innerHTML = v;
    else if (k in el && typeof v !== 'string') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
/** Wie Element.append, ignoriert aber null/false. */
function add(parent, ...children) {
  parent.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
}

async function api(method, url, body, isForm = false) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    if (isForm) opts.body = body;
    else { opts.body = JSON.stringify(body); opts.headers['Content-Type'] = 'application/json'; }
  }
  const r = await fetch(url, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch { /* */ }
    const err = new Error(msg); err.status = r.status; throw err;
  }
  const ct = r.headers.get('content-type') || '';
  return ct.includes('json') ? r.json() : r;
}

function toast(msg, ms = 3500) {
  const t = $('#toast'); t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}

const fmtTime = (s) => {
  s = Math.max(0, Math.floor(s || 0));
  const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  return (hh ? hh + ':' : '') + String(mm).padStart(hh ? 2 : 1, '0') + ':' + String(ss).padStart(2, '0');
};
const fmtDate = (ts) => new Date(ts * 1000).toLocaleString('de-CH', { dateStyle: 'medium', timeStyle: 'short' });
const STATUS = { draft: 'Entwurf', recording: 'Aufnahme', processing: 'Verarbeitung', ready: 'Bereit', error: 'Fehler' };

function agendaItems(text) {
  const re = /^\s*(?:[-*•–·▪]|\(?\d+(?:\.\d+)*[.)]?|[a-zA-Z][.)]|TOP\s*\d+\s*[:.)-]?|Traktandum\s*\d+\s*[:.)-]?)\s+/i;
  return (text || '').split('\n').map((l) => l.trim()).filter(Boolean).map((l) => l.replace(re, '').trim()).filter(Boolean).slice(0, 60);
}

function speakerColor(key) {
  const n = parseInt(String(key).replace(/\D/g, ''), 10) || 1;
  return `var(--s${((n - 1) % 8) + 1})`;
}
function speakerName(s, key) {
  const n = (s.speakers[key] || {}).name;
  return n || `Sprecher ${String(key).replace(/^S/, '')}`;
}

function modal(build) {
  return new Promise((resolve) => {
    const root = $('#modal-root');
    const close = (v) => { root.innerHTML = ''; document.removeEventListener('keydown', onKey); resolve(v); };
    const onKey = (e) => { if (e.key === 'Escape') close(null); };
    document.addEventListener('keydown', onKey);
    const box = h('div', { class: 'modal', role: 'dialog', 'aria-modal': 'true' });
    root.append(h('div', { class: 'modal-backdrop', onclick: (e) => { if (e.target === e.currentTarget) close(null); } }, box));
    build(box, close);
    const f = box.querySelector('input, button.primary'); if (f) f.focus();
  });
}

// ---------- Sprecher-Popup ----------
/**
 * Fragt, wer ein Sprecher ist. Liefert den Namen oder null (später).
 * ctx: {key, snippets[], participants[], usedNames[], onPlay?}
 */
function askSpeaker(ctx) {
  return modal((box, close) => {
    const input = h('input', { type: 'text', placeholder: 'Anderer Name …', list: 'name-suggestions' });
    const submit = () => { if (input.value.trim()) close(input.value.trim()); };
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') submit(); });
    const names = [];
    for (const p of ctx.participants) if (p.name && !names.includes(p.name)) names.push(p.name);
    for (const n of ctx.usedNames) if (n && !names.includes(n)) names.push(n);
    box.style.setProperty('--spk', speakerColor(ctx.key));
    add(box, 
      h('h2', {}, ctx.title || 'Neue Stimme – wer spricht?'),
      h('div', { class: 'quote' }, ctx.snippets.map((t, i) => h('div', {}, (i ? '… ' : '„') + t + (i === ctx.snippets.length - 1 ? '“' : '')))),
      ctx.onPlay ? h('button', { class: 'btn sm', onclick: ctx.onPlay, style: { marginBottom: '12px' } }, '▶ Anhören') : null,
      names.length ? h('div', { class: 'choices' }, names.map((n) => h('button', {
        class: 'btn' + (ctx.usedNames.includes(n) ? ' taken' : ''), title: ctx.usedNames.includes(n) ? 'Bereits zugeordnet – gleiche Person' : '',
        onclick: () => close(n),
      }, n))) : null,
      h('div', { class: 'row' }, h('div', { class: 'grow' }, input), h('button', { class: 'btn primary', onclick: submit }, 'Übernehmen')),
      h('datalist', { id: 'name-suggestions' }, names.map((n) => h('option', { value: n }))),
      h('div', { class: 'row', style: { marginTop: '14px' } }, h('span', { class: 'spacer' }), h('button', { class: 'btn ghost', onclick: () => close(null) }, 'Später')),
    );
  });
}

// ---------- Router ----------
async function route() {
  if (navGuard && !navGuard()) { history.replaceState(null, '', route._last || '#/'); return; }
  route._last = location.hash;
  cleanups.forEach((f) => { try { f(); } catch { /* */ } }); cleanups = []; navGuard = null;
  $('#modal-root').innerHTML = '';
  const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  app.innerHTML = '';
  try {
    if (parts[0] === 'new') return await viewSetup();
    if (parts[0] === 's' && parts[2] === 'record') return await viewRecord(parts[1]);
    if (parts[0] === 's') return await viewEditor(parts[1]);
    return await viewHome();
  } catch (e) {
    add(app, h('div', { class: 'card' }, h('h2', {}, 'Fehler'), h('p', {}, e.message), h('a', { href: '#/' }, 'Zur Übersicht')));
  }
}

// ---------- Übersicht ----------
async function viewHome() {
  const list = await api('GET', '/api/sessions');
  add(app, 
    h('div', { class: 'row' }, h('h1', { class: 'grow' }, 'Besprechungen'),
      h('a', { class: 'btn primary', href: '#/new' }, '+ Neue Besprechung')),
    h('div', { class: 'card' },
      list.length ? list.map((s) => h('div', { class: 'list-item' },
        h('div', { class: 'grow' },
          h('a', { class: 'title', href: s.status === 'recording' ? `#/s/${s.id}/record` : `#/s/${s.id}` }, s.title),
          h('div', { class: 'muted small' }, fmtDate(s.created), s.duration ? ' · ' + fmtTime(s.duration) : '')),
        h('span', { class: 'status ' + s.status }, STATUS[s.status] || s.status),
        h('button', { class: 'btn ghost sm danger', title: 'Löschen', onclick: async () => {
          if (!confirm(`«${s.title}» inkl. Audio und Transkript endgültig löschen?`)) return;
          await api('DELETE', `/api/sessions/${s.id}`); route();
        } }, '🗑'),
      )) : h('p', { class: 'muted' }, 'Noch keine Besprechungen. Starte mit «Neue Besprechung».'),
    ),
  );
}

// ---------- Vorbereitung ----------
async function viewSetup() {
  const draft = { title: '', participants: [], agenda_text: '', vocabulary: '', locale: '', calendar_event: null };
  const titleIn = h('input', { type: 'text', placeholder: 'z.B. Geschäftsleitungssitzung', oninput: (e) => (draft.title = e.target.value) });
  const agendaIn = h('textarea', { placeholder: '1. Begrüssung\n2. Protokoll letzte Sitzung\n3. …', oninput: (e) => { draft.agenda_text = e.target.value; renderAgendaPreview(); } });
  const vocabIn = h('textarea', { style: { minHeight: '60px' }, placeholder: 'Fachbegriffe, Abkürzungen, Produktnamen – durch Komma getrennt', oninput: (e) => (draft.vocabulary = e.target.value) });
  const localeIn = h('select', { onchange: (e) => (draft.locale = e.target.value) },
    [['', 'Automatisch erkennen'], ['de', 'Deutsch'], ['en', 'Englisch'], ['fr', 'Französisch'], ['it', 'Italienisch']].map(([v, l]) => h('option', { value: v }, l)));
  const partBox = h('div');
  const agendaPreview = h('div', { class: 'muted small' });

  function renderAgendaPreview() {
    const n = agendaItems(draft.agenda_text).length;
    agendaPreview.textContent = n ? `${n} Agendapunkte erkannt – während der Aufnahme kannst du den aktuellen Punkt antippen.` : '';
  }
  function renderParticipants() {
    partBox.innerHTML = '';
    draft.participants.forEach((p, i) => partBox.append(h('div', { class: 'participant-row' },
      h('input', { type: 'text', value: p.name, placeholder: 'Name', oninput: (e) => (p.name = e.target.value) }),
      h('input', { type: 'email', value: p.email, placeholder: 'E-Mail (optional)', oninput: (e) => (p.email = e.target.value) }),
      h('button', { class: 'btn ghost', title: 'Entfernen', onclick: () => { draft.participants.splice(i, 1); renderParticipants(); } }, '✕'))));
    partBox.append(h('button', { class: 'btn sm', onclick: () => { draft.participants.push({ name: '', email: '' }); renderParticipants(); partBox.querySelector('.participant-row:last-of-type input')?.focus(); } }, '+ Person'));
  }
  function applyImport(d) {
    if (d.title && !draft.title) { draft.title = d.title; titleIn.value = d.title; }
    for (const p of d.participants || []) {
      const key = (p.email || p.name).toLowerCase();
      if (!draft.participants.some((q) => (q.email || q.name).toLowerCase() === key)) draft.participants.push(p);
    }
    if (d.agenda_text) { draft.agenda_text = draft.agenda_text ? draft.agenda_text + '\n' + d.agenda_text : d.agenda_text; agendaIn.value = draft.agenda_text; }
    if (d.calendar_event) draft.calendar_event = d.calendar_event;
    renderParticipants(); renderAgendaPreview();
  }
  async function importFile(file) {
    const fd = new FormData(); fd.append('file', file);
    try { applyImport(await api('POST', '/api/import', fd, true)); toast(`«${file.name}» importiert`); } catch (e) { toast(e.message); }
  }
  async function pickCalendar() {
    let events;
    try { events = await api('GET', '/api/calendar/events'); } catch (e) { toast(e.message); return; }
    const id = await modal((box, close) => add(box, 
      h('h2', {}, 'Besprechung aus Kalender'),
      h('p', { class: 'muted small' }, `Termine, zu denen ${CONFIG.scribe_mailbox} eingeladen ist.`),
      events.length ? events.map((ev) => h('div', { class: 'event', onclick: () => close(ev.id) },
        h('strong', {}, ev.title), h('div', { class: 'muted small' },
          new Date(ev.start + (ev.timezone === 'UTC' ? 'Z' : '')).toLocaleString('de-CH', { dateStyle: 'medium', timeStyle: 'short' }),
          ' · ', ev.participants.length, ' Teilnehmende', ev.has_attachments ? ' · 📎' : ''))) : h('p', {}, 'Keine Termine gefunden.'),
      h('div', { class: 'row' }, h('span', { class: 'spacer' }), h('button', { class: 'btn', onclick: () => close(null) }, 'Abbrechen'))));
    if (!id) return;
    try { applyImport(await api('GET', `/api/calendar/events/${encodeURIComponent(id)}`)); toast('Termin übernommen'); } catch (e) { toast(e.message); }
  }
  async function createSession() {
    if (!draft.title.trim()) draft.title = 'Besprechung ' + new Date().toLocaleDateString('de-CH');
    return api('POST', '/api/sessions', draft);
  }
  async function startUpload(file) {
    const s = await createSession();
    const bar = h('div', { style: { width: '0%', animation: 'none' } });
    const label = h('div', { class: 'muted small' }, 'Upload läuft …');
    const done = modal((box) => add(box, h('h2', {}, 'Audiodatei wird hochgeladen'), h('div', { class: 'progress' }, bar), label));
    const fd = new FormData(); fd.append('file', file);
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `/api/sessions/${s.id}/upload`);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) { const p = Math.round((e.loaded / e.total) * 100); bar.style.width = p + '%'; label.textContent = `Upload ${p}%`; } };
    xhr.onload = () => { $('#modal-root').innerHTML = ''; if (xhr.status < 300) location.hash = `#/s/${s.id}`; else toast('Upload fehlgeschlagen: ' + xhr.responseText); };
    xhr.onerror = () => { $('#modal-root').innerHTML = ''; toast('Upload fehlgeschlagen'); };
    xhr.send(fd);
    void done;
  }

  const importInput = h('input', { type: 'file', accept: '.ics,.docx,.pdf,.txt,.md', hidden: true, onchange: (e) => { [...e.target.files].forEach(importFile); e.target.value = ''; } });
  const audioInput = h('input', { type: 'file', accept: 'audio/*,video/*,.m4a,.mp3,.wav,.ogg,.opus,.flac,.webm,.mp4', hidden: true, onchange: (e) => e.target.files[0] && startUpload(e.target.files[0]) });
  const drop = h('div', { class: 'dropzone' }, 'Kalendereinladung (.ics) oder Agenda (.docx, .pdf, .txt) hierher ziehen – oder ',
    h('a', { href: '#', onclick: (e) => { e.preventDefault(); importInput.click(); } }, 'Datei wählen'), importInput);
  drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('over'));
  drop.addEventListener('drop', (e) => {
    e.preventDefault(); drop.classList.remove('over');
    for (const f of e.dataTransfer.files) (/^(audio|video)\//.test(f.type) ? startUpload(f) : importFile(f));
  });

  add(app, 
    h('h1', {}, 'Neue Besprechung'),
    h('div', { class: 'grid2' },
      h('div', { class: 'card' },
        h('h2', {}, 'Kontext'),
        h('div', { class: 'row' },
          CONFIG.calendar ? h('button', { class: 'btn', onclick: pickCalendar }, '📅 Aus Kalender übernehmen') : null),
        h('div', { style: { marginTop: '10px' } }, drop),
        h('label', {}, 'Titel'), titleIn,
        h('label', {}, 'Teilnehmende'), partBox,
        h('label', {}, 'Agenda / Traktanden'), agendaIn, agendaPreview),
      h('div', {},
        h('div', { class: 'card' },
          h('h2', {}, 'Erkennung'),
          h('label', {}, 'Sprache'), localeIn,
          h('label', {}, 'Begriffe (verbessern die Erkennung)'), vocabIn,
          h('p', { class: 'muted small' }, 'Namen der Teilnehmenden und Begriffe aus der Agenda werden automatisch als Hinweise an das Modell übergeben.')),
        h('div', { class: 'card', style: { textAlign: 'center' } },
          h('button', { class: 'btn rec big', onclick: async (e) => { e.target.disabled = true; try { const s = await createSession(); location.hash = `#/s/${s.id}/record`; } catch (err) { toast(err.message); e.target.disabled = false; } } }, '● Aufnahme starten'),
          h('p', { class: 'muted small' }, 'oder'),
          h('button', { class: 'btn', onclick: () => audioInput.click() }, '⇪ Vorhandene Audiodatei transkribieren'), audioInput,
          h('p', { class: 'muted small' }, 'MP3, M4A, WAV, OGG, FLAC, WebM – bis 500 MB')))),
  );
  renderParticipants();
}

// ---------- Aufnahme ----------
function pickMime() {
  const c = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4', 'audio/webm'];
  return c.find((m) => window.MediaRecorder && MediaRecorder.isTypeSupported(m)) || '';
}

async function viewRecord(id) {
  let s = await api('GET', `/api/sessions/${id}`);
  if (!['draft', 'recording'].includes(s.status)) { location.hash = `#/s/${id}`; return; }

  const state = { rec: null, stream: null, startedAt: 0, accum: 0, running: false, paused: false,
    queue: [], seq: s.live.next_seq, uploading: false, dismissed: new Set(), asking: false, stopped: false };
  const elapsed = () => state.accum + (state.running && !state.paused ? (performance.now() - state.startedAt) / 1000 : 0);

  const timer = h('div', { class: 'timer' }, '0:00');
  const dot = h('span', { class: 'dot' });
  const statusLine = h('div', { class: 'muted small' }, 'Bereit');
  const meter = h('canvas', { class: 'meter', width: 420, height: 36 });
  const btnStart = h('button', { class: 'btn rec big', onclick: start }, '● Start');
  const btnPause = h('button', { class: 'btn big', onclick: togglePause, hidden: true }, '❚❚ Pause');
  const btnStop = h('button', { class: 'btn primary big', onclick: stop, hidden: true }, '■ Beenden');
  const liveBox = h('div');
  const agendaBox = h('div');
  const speakerBox = h('div');
  const items = agendaItems(s.agenda_text);

  const resumeNote = s.status === 'recording' ? h('div', { class: 'card', style: { borderColor: 'var(--rec)' } },
    h('strong', {}, 'Diese Aufnahme wurde unterbrochen '), '(z.B. durch Neuladen der Seite). ',
    'Das bisher übertragene Audio bleibt erhalten. ',
    h('button', { class: 'btn primary sm', onclick: finalizeOnly }, 'Aufnahme abschliessen & transkribieren')) : null;

  add(app, 
    h('div', { class: 'row' }, h('h1', { class: 'grow' }, s.title)),
    resumeNote,
    h('div', { class: 'layout' },
      h('div', {},
        h('div', { class: 'card recorder' },
          h('div', {}, dot, timer), meter,
          h('div', { class: 'row', style: { justifyContent: 'center' } }, btnStart, btnPause, btnStop),
          h('div', { style: { marginTop: '10px' } }, statusLine)),
        h('div', { class: 'card' }, h('h2', {}, 'Live-Transkript'),
          h('p', { class: 'muted small' }, `Wird etwa alle ${Math.round(CONFIG.live_step || 30)} Sekunden ergänzt. Nach dem Beenden wird die gesamte Aufnahme nochmals in hoher Qualität transkribiert.`),
          liveBox)),
      h('div', { class: 'sticky' },
        items.length ? h('div', { class: 'card' }, h('h2', {}, 'Agenda'), h('p', { class: 'muted small' }, 'Aktuellen Punkt antippen, um das Transkript zu gliedern.'), agendaBox) : null,
        h('div', { class: 'card' }, h('h2', {}, 'Sprecher'), speakerBox))),
  );

  function renderAgenda() {
    agendaBox.innerHTML = '';
    const markers = [...s.agenda_markers].sort((a, b) => a.t - b.t);
    const current = markers.length ? markers[markers.length - 1].index : -1;
    items.forEach((it, i) => {
      const m = markers.find((x) => x.index === i);
      agendaBox.append(h('div', { class: 'agenda-item' + (i === current ? ' current' : ''), onclick: async () => {
        if (!state.running) { toast('Zuerst die Aufnahme starten'); return; }
        s = await api('POST', `/api/sessions/${id}/markers`, { index: i, t: elapsed() }); renderAgenda();
      } }, h('span', { class: 'num' }, i + 1 + '.'), h('span', {}, it), m ? h('span', { class: 'time' }, fmtTime(m.t)) : null));
    });
  }
  function renderLive() {
    const atBottom = window.innerHeight + window.scrollY >= document.body.scrollHeight - 80;
    liveBox.innerHTML = '';
    if (!s.segments.length) liveBox.append(h('p', { class: 'muted' }, state.running ? 'Warte auf die ersten Sätze …' : 'Noch kein Text.'));
    let prev = null, block = null;
    for (const seg of s.segments) {
      if (seg.speaker !== prev) {
        block = h('div', { class: 'live-seg' }, h('span', { class: 'who', style: { color: speakerColor(seg.speaker) } }, speakerName(s, seg.speaker)), h('span', { class: 'when' }, fmtTime(seg.start)), h('div', {}));
        liveBox.append(block); prev = seg.speaker;
      }
      block.lastChild.append(seg.text + ' ');
    }
    speakerBox.innerHTML = '';
    const keys = Object.keys(s.speakers);
    if (!keys.length) speakerBox.append(h('p', { class: 'muted small' }, 'Sobald jemand spricht, wirst du nach dem Namen gefragt.'));
    const shown = new Set();
    for (const k of keys) {
      const nm = s.speakers[k].name;
      if (nm && shown.has(nm.toLowerCase())) continue;
      if (nm) shown.add(nm.toLowerCase());
      speakerBox.append(h('div', { class: 'speaker-row', style: { '--spk': speakerColor(k) } },
      h('span', { class: 'swatch' }), h('span', {}, speakerName(s, k)),
      h('button', { class: 'btn ghost sm', onclick: () => nameSpeaker(k, true) }, '✎')));
    }
    if (s.live.last_error) statusLine.textContent = '⚠ Live-Transkription: ' + s.live.last_error;
    if (atBottom && state.running) window.scrollTo(0, document.body.scrollHeight);
  }
  async function nameSpeaker(key, force = false) {
    if (state.asking) return;
    state.asking = true;
    try {
      const segs = s.segments.filter((x) => x.speaker === key);
      const name = await askSpeaker({
        key, title: force ? 'Sprecher benennen' : 'Neue Stimme – wer spricht?',
        snippets: segs.slice(0, 2).map((x) => x.text), participants: s.participants,
        usedNames: Object.values(s.speakers).map((v) => v.name).filter(Boolean),
      });
      if (name) s = await api('PUT', `/api/sessions/${id}/speakers`, { names: { [key]: name } });
      else state.dismissed.add(key);
      renderLive();
    } finally { state.asking = false; }
    checkNewSpeakers();
  }
  function checkNewSpeakers() {
    if (state.asking) return;
    const key = Object.keys(s.speakers).find((k) => !s.speakers[k].name && !state.dismissed.has(k));
    if (key) nameSpeaker(key);
  }

  async function poll() {
    try {
      const ns = await api('GET', `/api/sessions/${id}`);
      if (ns.rev !== s.rev) { s = ns; renderLive(); renderAgenda(); }
      checkNewSpeakers();
    } catch { /* offline – nächster Versuch */ }
  }
  const pollTimer = setInterval(poll, 3000);
  const tick = setInterval(() => { timer.textContent = fmtTime(elapsed()); }, 250);
  cleanups.push(() => { clearInterval(pollTimer); clearInterval(tick); });

  async function pump() {
    if (state.uploading) return;
    state.uploading = true;
    let delay = 1000;
    while (state.queue.length) {
      const c = state.queue[0];
      try {
        const r = await fetch(`/api/sessions/${id}/chunks?seq=${c.seq}&elapsed=${c.elapsed.toFixed(2)}&mime=${encodeURIComponent(c.mime)}`, { method: 'POST', body: c.blob });
        if (r.status === 409) {
          const j = await r.json().catch(() => ({}));
          const next = j.detail && j.detail.next_seq;
          if (typeof next === 'number' && next > c.seq) { state.queue.shift(); continue; }
          throw new Error(typeof j.detail === 'string' ? j.detail : 'Konflikt');
        }
        if (!r.ok) throw new Error(r.statusText);
        state.queue.shift(); delay = 1000;
        if (!state.stopped) statusLine.textContent = state.paused ? 'Pausiert' : 'Aufnahme läuft – Audio wird laufend gesichert';
      } catch (e) {
        statusLine.textContent = `⚠ Übertragung verzögert (${state.queue.length} Teile in Warteschlange) – neuer Versuch …`;
        await new Promise((res) => setTimeout(res, delay)); delay = Math.min(delay * 2, 15000);
      }
    }
    state.uploading = false;
  }

  let wakeLock = null;
  async function keepAwake() { try { wakeLock = await navigator.wakeLock?.request('screen'); } catch { /* */ } }
  const onVis = () => { if (document.visibilityState === 'visible' && state.running) keepAwake(); };
  document.addEventListener('visibilitychange', onVis);
  const onUnload = (e) => { if (state.running || state.queue.length) { e.preventDefault(); e.returnValue = ''; } };
  window.addEventListener('beforeunload', onUnload);
  navGuard = () => !(state.running || state.queue.length) || confirm('Die Aufnahme läuft noch. Seite wirklich verlassen?');
  cleanups.push(() => {
    document.removeEventListener('visibilitychange', onVis); window.removeEventListener('beforeunload', onUnload);
    wakeLock?.release?.(); state.stream?.getTracks().forEach((t) => t.stop()); audioCtx?.close?.();
  });

  let audioCtx = null;
  function startMeter(stream) {
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const an = audioCtx.createAnalyser(); an.fftSize = 512;
    audioCtx.createMediaStreamSource(stream).connect(an);
    const buf = new Uint8Array(an.fftSize), ctx = meter.getContext('2d');
    const draw = () => {
      if (!audioCtx || audioCtx.state === 'closed') return;
      an.getByteTimeDomainData(buf);
      let peak = 0; for (const v of buf) peak = Math.max(peak, Math.abs(v - 128));
      const lvl = state.paused ? 0 : Math.min(1, peak / 90);
      ctx.clearRect(0, 0, meter.width, meter.height);
      ctx.fillStyle = '#e2e5eb'; ctx.fillRect(0, 14, meter.width, 8);
      ctx.fillStyle = lvl > 0.85 ? '#d93025' : '#2f5d93'; ctx.fillRect(0, 14, meter.width * lvl, 8);
      requestAnimationFrame(draw);
    };
    draw();
  }

  async function start() {
    if (!window.MediaRecorder) { toast('Dieser Browser unterstützt keine Audioaufnahme.'); return; }
    try {
      state.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    } catch (e) { toast('Kein Mikrofonzugriff: ' + e.message); return; }
    const mime = pickMime();
    state.rec = new MediaRecorder(state.stream, mime ? { mimeType: mime, audioBitsPerSecond: 32000 } : {});
    const recMime = state.rec.mimeType || mime || 'audio/webm';
    state.rec.ondataavailable = (e) => {
      if (!e.data || !e.data.size) return;
      state.queue.push({ seq: state.seq++, blob: e.data, elapsed: elapsed(), mime: recMime });
      pump();
    };
    state.rec.start(5000);
    state.running = true; state.startedAt = performance.now();
    dot.classList.add('on'); btnStart.hidden = true; btnPause.hidden = false; btnStop.hidden = false;
    statusLine.textContent = 'Aufnahme läuft';
    startMeter(state.stream); keepAwake(); renderLive();
  }
  function togglePause() {
    if (!state.rec) return;
    if (state.paused) { state.rec.resume(); state.startedAt = performance.now(); state.paused = false; btnPause.textContent = '❚❚ Pause'; dot.classList.add('on'); statusLine.textContent = 'Aufnahme läuft'; }
    else { state.accum = elapsed(); state.rec.pause(); state.paused = true; btnPause.textContent = '● Fortsetzen'; dot.classList.remove('on'); statusLine.textContent = 'Pausiert'; }
  }
  async function stop() {
    if (!confirm('Aufnahme beenden und finales Transkript erstellen?')) return;
    btnStop.disabled = btnPause.disabled = true;
    state.accum = elapsed(); state.stopped = true;
    await new Promise((res) => { state.rec.addEventListener('stop', res, { once: true }); state.rec.stop(); });
    state.running = false; dot.classList.remove('on');
    state.stream.getTracks().forEach((t) => t.stop());
    statusLine.textContent = 'Restliches Audio wird übertragen …';
    while (state.queue.length || state.uploading) { await pump(); await new Promise((r) => setTimeout(r, 300)); }
    await finalizeOnly();
  }
  async function finalizeOnly() {
    try {
      await api('POST', `/api/sessions/${id}/finalize`, { elapsed: state.accum });
      navGuard = null; location.hash = `#/s/${id}`;
    } catch (e) { toast(e.message); }
  }

  renderAgenda(); renderLive();
}

// ---------- Editor ----------
async function viewEditor(id) {
  let s = await api('GET', `/api/sessions/${id}`);
  if (s.status === 'draft') { location.hash = `#/s/${id}/record`; return; }
  if (s.status === 'recording') {
    add(app, h('div', { class: 'card' }, h('h2', {}, 'Aufnahme läuft noch'), h('a', { class: 'btn primary', href: `#/s/${id}/record` }, 'Zur Aufnahme')));
    return;
  }
  if (s.status === 'processing' || s.status === 'error') return viewProcessing(id, s);

  let selected = null, dirty = false, saveTimer = null;
  const saveState = h('span', { class: 'muted small' }, 'Gespeichert');
  const audio = h('audio', { controls: true, preload: 'metadata', src: `/api/sessions/${id}/audio` });
  const list = h('div');
  const speakersBox = h('div');
  const agendaBox = h('div');
  const titleIn = h('input', { type: 'text', value: s.title, style: { fontSize: '20px', fontWeight: 650 }, oninput: (e) => { s.title = e.target.value; markDirty(); } });

  function markDirty() { dirty = true; saveState.textContent = 'Nicht gespeichert …'; clearTimeout(saveTimer); saveTimer = setTimeout(save, 1200); }
  async function save(rerender = false) {
    clearTimeout(saveTimer);
    if (!dirty && !rerender) return;
    dirty = false; saveState.textContent = 'Speichert …';
    try {
      const ns = await api('PUT', `/api/sessions/${id}`, { title: s.title, segments: s.segments, speakers: s.speakers, agenda_markers: s.agenda_markers, agenda_text: s.agenda_text });
      const keysChanged = Object.keys(ns.speakers).join() !== Object.keys(s.speakers).join();
      s = ns; saveState.textContent = 'Gespeichert';
      if (rerender || keysChanged) renderAll();
    } catch (e) { dirty = true; saveState.textContent = '⚠ Speichern fehlgeschlagen'; toast(e.message); }
  }
  cleanups.push(() => { if (dirty) save(); });
  const onUnload = (e) => { if (dirty) { save(); e.preventDefault(); e.returnValue = ''; } };
  window.addEventListener('beforeunload', onUnload);
  cleanups.push(() => window.removeEventListener('beforeunload', onUnload));

  function playSegment(seg, onlyThis = false) {
    audio.currentTime = seg.start; audio.play();
    if (onlyThis) {
      const stopAt = seg.end + 0.3;
      const f = () => { if (audio.currentTime >= stopAt) { audio.pause(); audio.removeEventListener('timeupdate', f); } };
      audio.addEventListener('timeupdate', f);
    }
  }
  function speakerKeysSorted() {
    return Object.keys(s.speakers).sort((a, b) => (parseInt(a.slice(1), 10) || 0) - (parseInt(b.slice(1), 10) || 0));
  }
  function newSpeakerKey() {
    const max = Math.max(0, ...Object.keys(s.speakers).map((k) => parseInt(k.slice(1), 10) || 0));
    return 'S' + (max + 1);
  }

  function renderSpeakers() {
    speakersBox.innerHTML = '';
    for (const k of speakerKeysSorted()) {
      const segs = s.segments.filter((x) => x.speaker === k);
      const secs = segs.reduce((a, x) => a + (x.end - x.start), 0);
      const inp = h('input', { type: 'text', value: s.speakers[k].name, placeholder: speakerName(s, k), list: 'participants-list',
        onchange: (e) => { s.speakers[k].name = e.target.value.trim(); dirty = true; save(true); } });
      speakersBox.append(h('div', { class: 'speaker-row', style: { '--spk': speakerColor(k) } },
        h('span', { class: 'swatch' }), inp,
        h('span', { class: 'muted small', title: 'Redeanteil' }, segs.length ? fmtTime(secs) : '–')));
    }
    speakersBox.append(h('datalist', { id: 'participants-list' }, s.participants.map((p) => h('option', { value: p.name }))),
      h('p', { class: 'muted small' }, 'Gleicher Name bei zwei Sprechern = werden zusammengeführt.'),
      h('button', { class: 'btn sm', onclick: askAll }, 'Unbenannte Sprecher zuordnen'));
  }

  function renderAgenda() {
    agendaBox.innerHTML = '';
    const items = agendaItems(s.agenda_text);
    if (!items.length) { agendaBox.append(h('p', { class: 'muted small' }, 'Keine Agenda hinterlegt.')); return; }
    agendaBox.append(h('p', { class: 'muted small' }, 'Segment anklicken, dann «hier», um einen Agendapunkt dort beginnen zu lassen.'));
    items.forEach((it, i) => {
      const m = s.agenda_markers.find((x) => x.index === i);
      agendaBox.append(h('div', { class: 'agenda-item', style: { cursor: 'default' } },
        h('span', { class: 'num' }, i + 1 + '.'), h('span', { class: 'grow' }, it),
        m ? h('span', { class: 'time' }, fmtTime(m.t)) : null,
        h('button', { class: 'btn ghost sm', title: 'Beginnt beim ausgewählten Segment', onclick: () => {
          const seg = s.segments.find((x) => x.id === selected);
          if (!seg) { toast('Zuerst ein Segment im Transkript anklicken'); return; }
          s.agenda_markers = s.agenda_markers.filter((x) => x.index !== i).concat({ index: i, t: seg.start });
          dirty = true; save(true);
        } }, 'hier'),
        m ? h('button', { class: 'btn ghost sm', title: 'Markierung entfernen', onclick: () => { s.agenda_markers = s.agenda_markers.filter((x) => x.index !== i); dirty = true; save(true); } }, '✕') : null));
    });
  }

  function renderList() {
    list.innerHTML = '';
    const items = agendaItems(s.agenda_text);
    const markers = s.agenda_markers.filter((m) => m.index < items.length).sort((a, b) => a.t - b.t);
    let mi = 0;
    s.segments.forEach((seg, idx) => {
      while (mi < markers.length && markers[mi].t <= seg.start + 0.001) {
        list.append(h('div', { class: 'section-head' }, `${markers[mi].index + 1}. ${items[markers[mi].index]}`)); mi++;
      }
      const sel = h('select', { style: { '--spk': speakerColor(seg.speaker) }, onchange: (e) => {
        let v = e.target.value;
        if (v === '__new') {
          const name = prompt('Name der Person:');
          if (!name) { e.target.value = seg.speaker; return; }
          v = newSpeakerKey(); s.speakers[v] = { name: name.trim() };
        }
        seg.speaker = v; dirty = true; save(true);
      } },
      speakerKeysSorted().map((k) => h('option', { value: k, selected: k === seg.speaker }, speakerName(s, k))),
      h('option', { value: '__new' }, '+ Neue Person …'));
      const text = h('div', { class: 'text', contenteditable: 'true', spellcheck: 'true',
        oninput: (e) => { seg.text = e.target.innerText; markDirty(); } }, seg.text);
      const row = h('div', { class: 'seg' + (seg.id === selected ? ' selected' : ''), 'data-id': seg.id,
        onclick: () => { selected = seg.id; list.querySelectorAll('.seg.selected').forEach((x) => x.classList.remove('selected')); row.classList.add('selected'); } },
        h('button', { class: 't', title: 'Abspielen', onclick: () => playSegment(seg) }, '▶ ' + fmtTime(seg.start)),
        sel, text,
        h('div', { class: 'acts' },
          h('button', { class: 'btn ghost sm', title: 'Nur dieses Segment anhören', onclick: () => playSegment(seg, true) }, '🔊'),
          idx > 0 ? h('button', { class: 'btn ghost sm', title: 'Mit vorherigem Segment zusammenführen', onclick: () => {
            const prev = s.segments[idx - 1]; prev.text = (prev.text + ' ' + seg.text).trim(); prev.end = Math.max(prev.end, seg.end);
            s.segments.splice(idx, 1); dirty = true; save(true);
          } }, '⤒') : null,
          h('button', { class: 'btn ghost sm', title: 'Segment am Cursor teilen', onclick: () => splitAtCursor(seg, idx, text) }, '✂'),
          h('button', { class: 'btn ghost sm danger', title: 'Segment löschen', onclick: () => {
            if (!confirm('Segment löschen?')) return; s.segments.splice(idx, 1); dirty = true; save(true);
          } }, '✕')));
      list.append(row);
    });
    if (!s.segments.length) list.append(h('p', { class: 'muted' }, 'Es wurde kein Text erkannt.'));
  }

  function splitAtCursor(seg, idx, el) {
    const sel = window.getSelection();
    let pos = -1;
    if (sel.rangeCount && el.contains(sel.anchorNode)) {
      const r = document.createRange(); r.selectNodeContents(el); r.setEnd(sel.anchorNode, sel.anchorOffset); pos = r.toString().length;
    }
    if (pos <= 0 || pos >= seg.text.length) { toast('Cursor im Text an die Trennstelle setzen'); return; }
    const a = seg.text.slice(0, pos).trim(), b = seg.text.slice(pos).trim();
    const tSplit = seg.start + (seg.end - seg.start) * (pos / seg.text.length);
    const second = { id: Math.random().toString(16).slice(2, 12), start: +tSplit.toFixed(2), end: seg.end, speaker: seg.speaker, text: b };
    seg.text = a; seg.end = +tSplit.toFixed(2);
    s.segments.splice(idx + 1, 0, second); dirty = true; save(true);
  }

  const findIn = h('input', { type: 'search', placeholder: 'Suchen' });
  const replIn = h('input', { type: 'text', placeholder: 'Ersetzen durch' });
  function replaceAll() {
    const f = findIn.value; if (!f) return;
    let n = 0;
    for (const seg of s.segments) { const parts = seg.text.split(f); if (parts.length > 1) { n += parts.length - 1; seg.text = parts.join(replIn.value); } }
    toast(n ? `${n}× ersetzt` : 'Nichts gefunden'); if (n) { dirty = true; save(true); }
  }

  audio.addEventListener('timeupdate', () => {
    const t = audio.currentTime;
    const cur = s.segments.find((x) => t >= x.start && t < x.end);
    list.querySelectorAll('.seg.playing').forEach((x) => x.classList.remove('playing'));
    if (cur) list.querySelector(`.seg[data-id="${cur.id}"]`)?.classList.add('playing');
  });

  async function askAll() {
    for (const k of speakerKeysSorted()) {
      if (s.speakers[k]?.name) continue;
      const segs = s.segments.filter((x) => x.speaker === k).sort((a, b) => (b.end - b.start) - (a.end - a.start));
      if (!segs.length) continue;
      const name = await askSpeaker({
        key: k, title: `Wer ist ${speakerName(s, k)}?`, snippets: segs.slice(0, 2).map((x) => x.text),
        participants: s.participants, usedNames: Object.values(s.speakers).map((v) => v.name).filter(Boolean),
        onPlay: () => playSegment(segs[0], true),
      });
      audio.pause();
      if (!name) continue;
      if (!s.speakers[k]) continue; // inzwischen zusammengeführt
      s.speakers[k].name = name; dirty = true; await save(true);
    }
  }

  function renderAll() { renderSpeakers(); renderAgenda(); renderList(); }

  add(app, 
    h('div', { class: 'row', style: { marginBottom: '8px' } },
      h('div', { class: 'grow' }, titleIn),
      saveState,
      h('button', { class: 'btn primary', onclick: async () => { await save(); location.href = `/api/sessions/${id}/export.docx`; } }, '⬇ Word herunterladen')),
    h('div', { class: 'muted small' }, fmtDate(s.created), ' · ', fmtTime(s.duration), ' · ', s.segments.length, ' Segmente'),
    h('div', { class: 'audio-bar' }, audio),
    h('div', { class: 'layout' },
      h('div', { class: 'card' },
        h('div', { class: 'row', style: { marginBottom: '10px' } }, h('div', { class: 'grow' }, findIn), h('div', { class: 'grow' }, replIn), h('button', { class: 'btn sm', onclick: replaceAll }, 'Alle ersetzen')),
        list),
      h('div', { class: 'sticky' },
        h('div', { class: 'card' }, h('h2', {}, 'Sprecher'), speakersBox),
        h('div', { class: 'card' }, h('h2', {}, 'Agenda'), agendaBox))),
  );
  renderAll();
  if (Object.values(s.speakers).some((v) => !v.name)) setTimeout(askAll, 400);
}

async function viewProcessing(id, s) {
  const msg = h('p', {}, s.progress || 'Wird verarbeitet …');
  const box = h('div', { class: 'card' }, h('h1', {}, s.title));
  add(app, box);
  if (s.status === 'error') {
    add(box, h('p', { style: { color: 'var(--danger)' } }, '⚠ ', s.error || 'Unbekannter Fehler'),
      h('button', { class: 'btn primary', onclick: async () => { await api('POST', `/api/sessions/${id}/retry`); route(); } }, 'Erneut versuchen'));
    return;
  }
  add(box, msg, h('div', { class: 'progress' }, h('div')),
    h('p', { class: 'muted small' }, 'Du kannst diese Seite schliessen – die Verarbeitung läuft auf dem Server weiter.'));
  const t = setInterval(async () => {
    try {
      const ns = await api('GET', `/api/sessions/${id}`);
      if (ns.status !== 'processing') { clearInterval(t); route(); } else msg.textContent = ns.progress || 'Wird verarbeitet …';
    } catch { /* */ }
  }, 2000);
  cleanups.push(() => clearInterval(t));
}

// ---------- Start ----------
(async function init() {
  try { CONFIG = await api('GET', '/api/config'); } catch { /* */ }
  $('#model-badge').textContent = CONFIG.mock ? 'Demo-Modus (ohne Azure)' : (CONFIG.model || '');
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
  window.addEventListener('hashchange', route);
  route();
})();

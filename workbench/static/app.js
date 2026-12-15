'use strict';
// All text goes in through text nodes, so imported data can never run as code.
const $ = s => document.querySelector(s);
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'value') el.value = v;
    else if (k === 'class') el.className = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(9).filter(k => k !== null && k !== undefined && k !== false));
  if (tag === 'select' && props && props.value !== undefined) el.value = props.value;
  return el;
}
const pct = x => Math.round(x * 100) + '%';
const size = mb => mb ? (mb >= 1000 ? (mb / 1000).toFixed(1) + ' GB' : Math.round(mb) + ' MB') : 'Not a model file';

let toastTimer;
function toast(text, bad) {
  const t = $('#toast'); t.textContent = text; t.className = 'on' + (bad ? ' err' : '');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.className = ''; }, bad ? 8000 : 3500);
}
async function api(method, path, body) {
  const r = await fetch('/api' + path, {method, headers: {'X-Workbench': '1', 'Content-Type': 'application/json'},
    body: body === undefined ? undefined : JSON.stringify(body)});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the values you entered.');
  return data;
}
// Wrap an action: lock its button, report problems, refresh when done.
const act = (fn, done) => async ev => {
  ev.preventDefault();
  const b = ev.submitter || ev.currentTarget; if (b.tagName === 'BUTTON') b.disabled = true;
  try { await fn(ev); if (done) toast(done); } catch (e) { toast(e.message, true); } finally { b.disabled = false; }
};

const S = {pid: null, step: 'Examples', d: null, run: null, results: null, pick: null, before: null, after: null, newest: null, diff: null,
  tryModel: null, tried: null, ollama: null, fit: null, report: null, filter: 'all'};
const STEPS = ['Examples', 'Models', 'Test', 'Compare', 'Approve'];

async function load() {
  S.d = await api('GET', '/projects/' + S.pid);
  const done = S.d.runs.filter(r => r.status === 'done');
  if (!S.d.runs.some(r => r.id === S.run)) S.run = S.d.runs[0] ? S.d.runs[0].id : null;
  S.results = S.run ? (await api('GET', '/runs/' + S.run)).results : null;
  // When a test finishes, compare it with the one before it.
  const newest = done[0] ? done[0].id : null;
  if (newest !== S.newest) { S.newest = S.after = newest; S.before = done[1] ? done[1].id : null; S.report = null; }
  if (!done.some(r => r.id === S.after)) S.after = done[0] ? done[0].id : null;
  if (!done.some(r => r.id === S.before) || S.before === S.after) { const o = done.find(r => r.id !== S.after); S.before = o ? o.id : null; }
  S.diff = S.before && S.after ? await api('GET', `/compare?before=${S.before}&after=${S.after}`) : null;
}
async function refresh() { await load(); draw(); }
let polling;
function poll() {
  clearTimeout(polling);
  if (S.pid && S.d && S.d.busy) polling = setTimeout(async () => {
    // Do not redraw while someone is typing.
    const a = document.activeElement, typing = a && /INPUT|TEXTAREA|SELECT/.test(a.tagName);
    try { if (!typing) await refresh(); else poll(); } catch (e) { toast(e.message, true); }
  }, 1000);
}

// ---------- home ----------
async function home() {
  S.pid = null; S.d = null;
  const list = await api('GET', '/projects');
  const open = id => async () => {
    Object.assign(S, {pid: id, step: 'Examples', run: null, pick: null, before: null, after: null, newest: null, tryModel: null, tried: null, report: null, fit: null, filter: 'all'});
    await refresh();
  };
  const name = h('input', {required: true, maxlength: 120}), ins = h('textarea', {required: true}),
    rule = h('select', {}, h('option', {value: 'exact'}, 'Same answer, ignoring capitals and spacing'),
      h('option', {value: 'contains'}, 'Reply contains the right answer'), h('option', {value: 'json'}, 'All fields match (JSON)'));
  $('#app').replaceChildren(h('main', {class: 'home'},
    h('div', {}, h('h1', {}, 'Train a small model for one job, and prove it works'),
      h('p', {class: 'lead'}, 'Everything stays on this computer. Start with the sample to see the whole process, or set up your own.')),
    h('div', {class: 'row'}, h('button', {class: 'main', onclick: act(async () => open((await api('POST', '/sample')).id)())}, 'Open the sample')),
    list.length ? h('section', {}, h('h2', {}, 'Your projects'), list.map(p => h('div', {class: 'job'},
      h('div', {}, h('strong', {}, p.name), h('div', {class: 'soft'}, `${p.examples} examples, ${p.models} models`)),
      h('button', {class: 'push', onclick: act(open(p.id))}, 'Open'),
      h('button', {class: 'plain danger', onclick: confirmTwice(async () => { await api('DELETE', '/projects/' + p.id); await home(); })}, 'Delete')))) : null,
    h('form', {class: 'sheet gap', onsubmit: act(async () => open((await api('POST', '/projects', {name: name.value, instruction: ins.value, scoring: rule.value})).id)())},
      h('h2', {}, 'New project'), h('label', {}, 'Name', name),
      h('label', {}, 'What should the model do?', h('span', {}, 'Write it as you would explain it to a new colleague, including the exact form of the answer.'), ins),
      h('label', {}, 'An answer is right when', rule),
      h('div', {}, h('button', {class: 'main'}, 'Create project')))));
}
// First click asks, second click within four seconds acts. Avoids browser pop-ups.
function confirmTwice(fn) {
  let armed = false;
  return async ev => {
    const b = ev.currentTarget;
    if (!armed) { armed = true; const t = b.textContent; b.textContent = 'Click again to delete'; setTimeout(() => { armed = false; b.textContent = t; }, 4000); return; }
    try { await fn(); } catch (e) { toast(e.message, true); }
  };
}

// ---------- steps ----------
const head = (title, text) => h('header', {}, h('h1', {}, title), h('p', {class: 'lead'}, text));
const go = step => () => { S.step = step; draw(); window.scrollTo(0, 0); };
const runName = r => `${r.model}, test ${r.id}: ${r.passed} of ${r.total}`;

function Examples() {
  const {examples, issues} = S.d, train = examples.filter(e => e.split === 'train').length;
  const inp = h('textarea', {required: true}), out = h('input', {required: true}), file = h('input', {type: 'file', accept: '.csv,.json,.jsonl,.txt'});
  const shown = examples.filter(e => S.filter === 'all' || e.split === S.filter || (Array.isArray(S.filter) && S.filter.includes(e.id)));
  return [head('Examples', 'Real examples of the job, each with the right answer. Some are held back as test questions that the model never trains on.'),
    h('section', {class: 'sheet'}, h('h2', {}, issues.length ? 'Data check' : 'Data check found no problems'),
      issues.map(i => h('div', {class: 'issue'}, h('span', {class: i.level}, {stop: 'Must fix', fix: 'Should fix', note: 'Note'}[i.level]),
        h('div', {}, h('strong', {}, i.title), i.advice, i.ids.length ? h('button', {class: 'plain', onclick: () => { S.filter = i.ids; draw(); }}, `Show ${i.ids.length}`) : null)))),
    h('div', {class: 'pair'},
      h('form', {class: 'sheet gap', onsubmit: act(async () => {
        if (!file.files[0]) throw new Error('Choose a file first.');
        const r = await api('POST', `/projects/${S.pid}/import`, {text: await file.files[0].text()});
        toast(`Imported ${r.train} for training and ${r.test} for testing`); await refresh();
      })}, h('h2', {}, 'Import a file'), h('p', {class: 'soft'}, 'CSV with columns named input and output, or JSONL. One in five is kept for testing.'), file, h('div', {}, h('button', {class: 'main'}, 'Import file'))),
      h('form', {class: 'sheet gap', onsubmit: act(async () => { await api('POST', `/projects/${S.pid}/examples`, {input: inp.value, output: out.value}); await refresh(); }, 'Added training example')},
        h('h2', {}, 'Add one for training'), h('label', {}, 'Message', inp), h('label', {}, 'Right answer', out), h('div', {}, h('button', {}, 'Add example')))),
    h('section', {class: 'sheet'}, h('div', {class: 'row'}, h('h2', {}, `${train} for training, ${examples.length - train} for testing`),
      h('select', {class: 'push', style: 'width:auto', 'aria-label': 'Show', value: Array.isArray(S.filter) ? 'found' : S.filter, onchange: e => { S.filter = e.target.value; draw(); }},
        Array.isArray(S.filter) ? h('option', {value: 'found'}, 'Data check results') : null,
        h('option', {value: 'all'}, 'Show all'), h('option', {value: 'train'}, 'Training only'), h('option', {value: 'test'}, 'Test only'))),
      h('div', {class: 'scroll', tabindex: 0}, h('table', {}, h('tr', {}, ['Message', 'Right answer', 'Used for', ''].map(t => h('th', {}, t))),
        shown.slice(0, 500).map(e => h('tr', {}, h('td', {}, e.input), h('td', {}, e.output), h('td', {class: 'nowrap'}, e.split === 'train' ? 'Training' : 'Testing'),
          h('td', {class: 'nowrap'}, h('button', {class: 'plain danger', onclick: confirmTwice(async () => { await api('DELETE', '/examples/' + e.id); await refresh(); })}, 'Delete')))))),
      shown.length > 500 ? h('p', {class: 'soft'}, `Showing the first 500 of ${shown.length}.`) : null)];
}

function Models() {
  const folder = h('input', {required: true, placeholder: '/path/to/model-folder', value: S.fit ? S.fit.folder : ''}), name = h('input', {required: true, value: 'Trained version ' + (S.d.models.filter(m => m.kind === 'trained').length + 1)}),
    epochs = h('input', {type: 'number', min: 1, max: 50, value: 3}), rate = h('input', {type: 'number', step: 'any', min: 0.000001, max: 0.1, value: 0.0002});
  const oll = S.ollama && S.ollama.length ? h('select', {}, S.ollama.map(m => h('option', {value: m.name}, `${m.name} (${size(m.size_mb)})`))) : null,
    shots = h('input', {type: 'number', min: 0, max: 20, value: 5});
  const kinds = {matcher: 'Baseline', ollama: 'From Ollama', trained: 'Trained here'};
  return [head('Models', 'Start with the cheap options. If one of them passes the test, you may not need to train anything.'),
    S.d.models.length ? h('section', {class: 'sheet'}, h('h2', {}, 'Your models'), h('table', {},
      h('tr', {}, ['Name', 'Type', 'Size', 'Status', ''].map(t => h('th', {}, t))),
      S.d.models.map(m => {
        const ep = m.log.filter(e => e.event === 'epoch'), last = ep[ep.length - 1], stage = m.log.filter(e => e.event === 'stage').pop();
        return [h('tr', {}, h('td', {}, m.name), h('td', {}, kinds[m.kind]), h('td', {class: 'nowrap'}, size(m.size_mb)),
          h('td', {}, m.status === 'failed' ? h('span', {class: 'bad'}, m.error) : m.status === 'training' ? (last ? `Round ${last.n} of ${last.of}` : stage ? stage.text : 'Starting') : 'Ready'),
          h('td', {class: 'nowrap'}, h('button', {class: 'plain danger', onclick: confirmTwice(async () => { await api('DELETE', '/models/' + m.id); await refresh(); })}, 'Delete'))),
        last ? h('tr', {}, h('td', {colspan: 5}, h('details', {open: m.status === 'training'}, h('summary', {}, 'What it learned, round by round'),
          h('table', {}, h('tr', {}, h('th', {}, 'Round'), h('th', {}, 'Error'), last.previews.map((_, i) => h('th', {}, `Sample answer ${i + 1}`))),
            ep.map(e => h('tr', {}, h('td', {}, e.n), h('td', {}, e.loss), e.previews.map(p => h('td', {}, p || 'No answer')))))))) : null];
      }))) : null,
    h('section', {class: 'sheet gap'}, h('h2', {}, '1. Example matcher'), h('p', {class: 'soft'}, 'Finds your most similar example and reuses its answer. It is not a language model, but it shows the score a real one must beat.'),
      h('div', {}, h('button', {class: S.d.models.length ? '' : 'main', onclick: act(async () => { await api('POST', `/projects/${S.pid}/models/matcher`); await refresh(); }, 'Added example matcher')}, 'Add example matcher'))),
    h('section', {class: 'sheet gap'}, h('h2', {}, '2. A model you already have in Ollama'), h('p', {class: 'soft'}, 'Uses your instruction, plus a few training examples shown with every question. No training.'),
      oll ? h('div', {class: 'row end'}, h('label', {}, 'Model', oll), h('label', {}, 'Examples to show it', shots),
        h('button', {onclick: act(async () => { await api('POST', `/projects/${S.pid}/models/ollama`, {name: oll.value, shots: +shots.value}); await refresh(); }, 'Added model')}, 'Add model'))
        : h('div', {}, h('button', {onclick: act(async () => { S.ollama = await api('GET', '/ollama'); draw(); if (!S.ollama.length) throw new Error('Ollama is running but has no local models yet.'); })}, 'Find my Ollama models'))),
    h('form', {class: 'sheet gap', onsubmit: act(async () => { await api('POST', `/projects/${S.pid}/models/train`, {folder: folder.value, name: name.value, epochs: +epochs.value, rate: +rate.value}); await refresh(); }, 'Training started')},
      h('h2', {}, '3. Train your own'), h('p', {class: 'soft'}, 'Adapts a base model to your examples. Choose a folder that is already on this computer, downloaded in Hugging Face format.'),
      h('div', {class: 'row end'}, h('label', {}, 'Base model folder', folder), h('button', {type: 'button', onclick: act(async () => { S.fit = {...await api('POST', '/fit', {folder: folder.value}), folder: folder.value}; draw(); })}, 'Check it fits')),
      S.fit ? h('p', {class: S.fit.verdict === 'fits' ? 'good' : S.fit.verdict === 'too big' ? 'bad' : ''},
        `${{fits: 'This should fit.', tight: 'This may only just fit.', 'too big': 'This is too big for this computer.', unknown: 'Free memory could not be read.'}[S.fit.verdict]} It needs roughly ${S.fit.need_gb} GB` + (S.fit.free_gb === null ? '.' : `, and the ${S.fit.device} has ${S.fit.free_gb} GB free.`) + (S.fit.device === 'processor' ? ' Without a supported graphics card, training will be slow.' : '')) : null,
      h('div', {class: 'row end'}, h('label', {}, 'Name', name), h('label', {}, 'Rounds', epochs), h('label', {}, 'Learning rate', rate)),
      h('div', {}, h('button', {class: 'main'}, 'Start training')))];
}

function teach(input, expected, note) {
  const i = h('textarea', {required: true}, input), o = h('input', {required: true, value: expected});
  return h('form', {class: 'gap', onsubmit: act(async () => {
    await api('POST', `/projects/${S.pid}/examples`, {input: i.value, output: o.value, source: 'correction'}); S.tried = null; S.pick = null; await refresh();
  }, 'Added to training. Make a new version to use it.')}, h('p', {}, note), h('label', {}, 'Message to learn from', i), h('label', {}, 'Right answer', o), h('div', {}, h('button', {class: 'main'}, 'Add to training')));
}

function Test() {
  const ready = S.d.models.filter(m => m.status === 'ready'), run = S.d.runs.find(r => r.id === S.run);
  if (!ready.length) return [head('Test', 'Add a model first, then test it here.'), h('div', {}, h('button', {class: 'main', onclick: go('Models')}, 'Go to models'))];
  const pick = h('select', {value: S.tryModel && ready.some(m => m.id === S.tryModel) ? S.tryModel : ready[ready.length - 1].id, onchange: e => { S.tryModel = +e.target.value; }}, ready.map(m => h('option', {value: m.id}, m.name)));
  const text = h('textarea', {required: true, value: S.tried ? S.tried.text : ''});
  const res = S.results || [], one = res.find(r => r.id === S.pick);
  return [head('Test', 'Ask a model every test question and check each answer.'),
    h('section', {class: 'sheet'}, h('div', {class: 'row end'}, h('label', {}, 'Model', pick),
      h('button', {class: 'main', disabled: S.d.busy, onclick: act(async () => { S.run = (await api('POST', '/runs', {model_id: +pick.value})).id; S.pick = null; await refresh(); })}, 'Run the test'))),
    run ? h('section', {class: 'sheet'}, h('div', {class: 'row'}, h('h2', {}, run.model),
      h('select', {class: 'push', style: 'width:auto', 'aria-label': 'Earlier tests', value: run.id, onchange: async e => { S.run = +e.target.value; S.pick = null; await refresh(); }}, S.d.runs.map(r => h('option', {value: r.id}, runName(r))))),
    run.status === 'running' ? h('div', {class: 'gap', style: 'margin:12px 0'}, h('p', {}, `Answered ${run.done} of ${run.total}`), h('progress', {max: run.total, value: run.done})) : null,
    run.status === 'failed' ? h('p', {class: 'bad'}, run.error) : null,
    run.status === 'done' ? h('p', {style: 'margin:10px 0 16px'}, h('strong', {}, `${run.passed} of ${run.total} right. `), `With a test this size, the true rate is likely between ${pct(run.low)} and ${pct(run.high)}.`) : null,
    h('div', {class: 'strip'}, res.map((r, i) => h('button', {class: r.passed ? 'pass' : 'fail', 'aria-pressed': String(r.id === S.pick), 'aria-label': `Question ${i + 1}, ${r.passed ? 'right' : 'wrong'}`, onclick: () => { S.pick = r.id; draw(); }}, r.passed ? '✓' : '✗'))),
    one ? h('div', {class: 'card'}, h('div', {class: 'pair'}, h('div', {}, h('h3', {}, 'Question'), h('p', {}, one.input)), h('div', {}, h('h3', {}, 'Right answer'), h('p', {}, one.expected)), h('div', {}, h('h3', {}, 'It said'), h('p', {class: one.passed ? 'good' : 'bad'}, one.actual || 'No answer'))),
      one.passed ? null : teach('', one.expected, 'Teach it with a similar message in different words. Copying the test question would spoil the test.'))
      : res.length ? h('p', {class: 'soft', style: 'margin-top:12px'}, 'Choose a tile to see the question and answer.') : null) : null,
    h('section', {class: 'sheet gap'}, h('h2', {}, 'Try your own message'),
      h('form', {class: 'gap', onsubmit: act(async () => { const t = text.value, r = await api('POST', '/try', {model_id: +pick.value, text: t}); S.tried = {text: t, answer: r.answer}; draw(); })}, h('label', {}, 'Message', text), h('div', {}, h('button', {disabled: S.d.busy}, 'Get answer'))),
      S.tried ? h('div', {class: 'card'}, h('p', {}, 'It said: ', h('strong', {}, S.tried.answer || 'No answer')), teach(S.tried.text, S.tried.answer, 'If that is wrong, correct it and add it to training.')) : null)];
}

function Compare() {
  const done = S.d.runs.filter(r => r.status === 'done');
  if (done.length < 2) return [head('Compare', 'Test two versions and see, question by question, what improved and what broke.'), h('div', {}, h('button', {class: 'main', onclick: go('Test')}, 'Go to test'))];
  const sel = key => h('select', {value: S[key], onchange: async e => { S[key] = +e.target.value; S.pick = null; await refresh(); }}, done.map(r => h('option', {value: r.id}, runName(r))));
  const c = S.diff ? S.diff.counts : null, mark = {improved: '▲', broke: '▼', 'still right': '✓', 'still wrong': '✗'};
  const one = S.diff && S.diff.items.find(i => 'c' + i.example_id === S.pick);
  return [head('Compare', 'A higher score can hide new mistakes. Check what broke before you switch versions.'),
    h('section', {class: 'sheet row end'}, h('label', {}, 'Before', sel('before')), h('label', {}, 'After', sel('after'))),
    S.diff ? h('section', {class: 'sheet'}, h('div', {class: 'tally'}, Object.entries(c).map(([k, n]) => h('div', {class: k === 'broke' && n ? 'bad' : k === 'improved' && n ? 'good' : ''}, h('b', {}, n), `${mark[k]} ${k[0].toUpperCase() + k.slice(1)}`))),
      h('div', {class: 'strip'}, S.diff.items.map((i, n) => h('button', {class: i.change.replace(' ', '-'), 'aria-label': `Question ${n + 1}, ${i.change}`, 'aria-pressed': String('c' + i.example_id === S.pick), onclick: () => { S.pick = 'c' + i.example_id; draw(); }}, mark[i.change]))),
      S.diff.left_out ? h('p', {class: 'soft', style: 'margin-top:12px'}, 'Only questions that appear in both tests are compared.') : null,
      one ? h('div', {class: 'card pair'}, [['Question', one.input], ['Right answer', one.expected], ['Before', one.before || 'No answer'], ['After', one.after || 'No answer']].map(([t, v]) => h('div', {}, h('h3', {}, t), h('p', {}, v)))) : h('p', {class: 'soft', style: 'margin-top:12px'}, 'Choose a tile to see both answers.')) : null];
}

function Approve() {
  const p = S.d.project, done = S.d.runs.filter(r => r.status === 'done'), best = S.d.runs.find(r => r.id === S.d.smallest);
  const mark = h('input', {type: 'number', min: 1, max: 100, value: Math.round(p.pass_mark * 100)}), breaks = h('input', {type: 'number', min: 0, value: p.max_breaks});
  const run = done.find(r => r.id === S.after), who = h('input', {required: true}), note = h('textarea', {}), include = h('input', {type: 'checkbox'});
  const ok = run && S.d.approvals.find(a => a.run_id === run.id);
  return [head('Approve', 'Set the standard, then let the person responsible decide. A model that misses the standard cannot be approved.'),
    h('form', {class: 'sheet gap', onsubmit: act(async () => { await api('PATCH', '/projects/' + S.pid, {pass_mark: mark.value / 100, max_breaks: +breaks.value}); await refresh(); }, 'Saved standard')}, h('h2', {}, 'The standard'),
      h('div', {class: 'row end'}, h('label', {}, 'Pass mark (%)', mark), h('label', {}, 'Answers it may break, compared with the last approved model', breaks), h('button', {}, 'Save standard'))),
    best ? h('section', {class: 'sheet'}, h('h2', {}, 'Smallest model that passes'), h('p', {}, `${best.model}, ${size(best.size_mb)}, ${best.passed} of ${best.total} right.`)) : null,
    run ? h('section', {class: 'sheet gap'}, h('label', {}, 'Test to review', h('select', {value: run.id, onchange: async e => { S.after = +e.target.value; S.report = null; await refresh(); }}, done.map(r => h('option', {value: r.id}, runName(r))))),
      ok ? h('p', {class: 'good'}, h('strong', {}, `Approved by ${ok.reviewer} on ${ok.created.slice(0, 10)}`)) : run.reasons.length ? h('div', {class: 'bad'}, h('strong', {}, 'Cannot be approved yet'), run.reasons.map(r => h('p', {}, r)))
        : h('form', {class: 'gap', onsubmit: act(async () => { await api('POST', `/runs/${run.id}/approve`, {reviewer: who.value, note: note.value}); await refresh(); }, 'Approved')}, h('p', {class: 'good'}, 'This model meets the standard.'), h('label', {}, 'Your name', who), h('label', {}, 'Note (optional)', note), h('div', {}, h('button', {class: 'main'}, 'Approve this model'))),
      h('div', {class: 'card'}, h('label', {class: 'row'}, include, 'Include message text in the report'), h('div', {}, h('button', {onclick: act(async () => { S.report = await api('POST', `/runs/${run.id}/report`, {before_id: S.before, include_text: include.checked}); await refresh(); }, 'Saved report')}, 'Save report')),
        S.report ? [h('p', {}, 'Saved to ' + S.report.path), h('iframe', {title: 'Report preview', sandbox: '', srcdoc: S.report.html})] : null)) : h('div', {}, h('button', {class: 'main', onclick: go('Test')}, 'Test a model first')),
    h('section', {class: 'sheet'}, h('h2', {}, 'History'), S.d.intact ? null : h('p', {class: 'bad'}, 'Past entries were changed or removed outside the app.'),
      h('div', {class: 'scroll', tabindex: 0}, h('table', {}, S.d.history.map(x => h('tr', {}, h('td', {class: 'nowrap'}, new Date(x.at).toLocaleString()), h('td', {}, x.action), h('td', {}, x.detail))))))];
}

function draw() {
  const pages = {Examples, Models, Test, Compare, Approve};
  $('#app').replaceChildren(h('div', {class: 'work'},
    h('nav', {class: 'rail', 'aria-label': 'Steps'}, h('h2', {}, S.d.project.name),
      STEPS.map((s, i) => h('button', {'aria-current': s === S.step ? 'step' : null, onclick: go(s)}, h('b', {}, i + 1), s)),
      h('button', {class: 'back', onclick: act(home)}, 'All projects')),
    h('main', {class: 'page'}, pages[S.step]())));
  poll();
}
home().catch(e => toast(e.message, true));

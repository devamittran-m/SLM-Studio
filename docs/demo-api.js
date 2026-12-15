'use strict';
// Stands in for the Python server so the interface can run as a plain web page.
// Nothing is sent anywhere, and everything resets when the page reloads.
(() => {
  const DB = {projects: [], examples: [], models: [], runs: [], results: [], approvals: [], history: []};
  let next = 1, sampleData;
  const realFetch = window.fetch.bind(window);
  const id = () => next++, now = () => new Date().toISOString();
  const stop = m => { throw new Error(m); };
  const norm = t => t.toLowerCase().split(/\s+/).filter(Boolean).join(' ');
  const words = t => t.toLowerCase().match(/[\p{L}\p{N}_]+/gu) || [];
  const of = (table, pid) => DB[table].filter(x => x.project_id === pid);
  const find = (table, i) => DB[table].find(x => x.id === +i) || stop('That item no longer exists.');
  const tests = pid => of('examples', pid).filter(e => e.split === 'test').sort((a, b) => a.id - b.id);
  const log = (pid, action, detail = '') => DB.history.push({id: id(), project_id: pid, at: now(), action, detail});
  const stamp = pid => JSON.stringify(tests(pid).map(e => [e.id, e.input, e.output]));

  function matcher(pairs) {
    const count = ws => ws.reduce((m, w) => m.set(w, (m.get(w) || 0) + 1), new Map());
    const docs = pairs.map(p => count(words(p.input))), seen = new Map();
    docs.forEach(d => d.forEach((_, w) => seen.set(w, (seen.get(w) || 0) + 1)));
    const vec = d => {
      const v = new Map();
      d.forEach((n, w) => { if (seen.has(w)) v.set(w, n * (Math.log((1 + docs.length) / (1 + seen.get(w))) + 1)); });
      const size = Math.sqrt([...v.values()].reduce((s, x) => s + x * x, 0)) || 1;
      v.forEach((x, w) => v.set(w, x / size)); return v;
    };
    const ready = docs.map(vec);
    return text => {
      const q = vec(count(words(text))); let best = 0, out = '';
      ready.forEach((d, i) => { let s = 0; q.forEach((x, w) => { s += x * (d.get(w) || 0); }); if (s > best) { best = s; out = pairs[i].output; } });
      return out;
    };
  }
  function json(t) { return JSON.parse(t.trim().replace(/^```(?:json)?\s*|\s*```$/g, '')); }
  const sorted = v => Array.isArray(v) ? v.map(sorted) : v && typeof v === 'object' ? Object.fromEntries(Object.keys(v).sort().map(k => [k, sorted(v[k])])) : v;
  function score(rule, want, got) {
    if (rule === 'exact') return norm(want) === norm(got);
    if (rule === 'contains') return norm(got).includes(norm(want));
    try { return JSON.stringify(sorted(json(want))) === JSON.stringify(sorted(json(got))); } catch { return false; }
  }
  function range(k, n) {
    if (!n) return [0, 1];
    const z = 1.96, p = k / n, d = 1 + z * z / n, mid = (p + z * z / (2 * n)) / d, half = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d;
    return [Math.max(0, mid - half), Math.min(1, mid + half)];
  }
  function nearCopy(text, others) {
    const a = new Set(words(text));
    return others.some(o => { const b = new Set(words(o)), same = [...a].filter(w => b.has(w)).length; return norm(text) === norm(o) || (a.size && same / new Set([...a, ...b]).size >= 0.8); });
  }
  function csv(text) {
    const rows = [[]]; let cell = '', quoted = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quoted) { if (c === '"' && text[i + 1] === '"') { cell += c; i++; } else if (c === '"') quoted = false; else cell += c; }
      else if (c === '"') quoted = true;
      else if (c === ',') { rows.at(-1).push(cell); cell = ''; }
      else if (c === '\n') { rows.at(-1).push(cell.replace(/\r$/, '')); cell = ''; rows.push([]); }
      else cell += c;
    }
    rows.at(-1).push(cell.replace(/\r$/, ''));
    const [head, ...body] = rows.filter(r => r.some(Boolean));
    return body.map(r => Object.fromEntries(head.map((k, i) => [k, r[i]])));
  }
  function parse(text) {
    text = text.replace(/^﻿/, '').trim(); if (!text) stop('The file is empty.');
    let list;
    try { list = text[0] === '[' ? JSON.parse(text) : text[0] === '{' ? text.split('\n').filter(x => x.trim()).map(x => JSON.parse(x)) : csv(text); } catch { stop('This is not valid JSON.'); }
    if (!list.length) stop('The first row must name the columns: input,output');
    return list.map((r, i) => {
      const get = k => { const v = r && r[k]; return (v === null || v === undefined ? '' : typeof v === 'string' ? v : JSON.stringify(v)).trim() || stop(`Record ${i + 1} needs both an input and an output.`); };
      return {input: get('input'), output: get('output')};
    });
  }
  const PRIVATE = {'email address': /\b[\w.+-]+@[\w-]+\.[\w.-]+\b/, 'phone number': /(?<!\d)(?:\+?\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?!\d)/, 'US Social Security number': /(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)/};
  function check(ex) {
    const out = [], add = (level, title, advice, ids) => { if (ids.length) out.push({level, title, advice, ids}); }, groups = {};
    ex.forEach(e => (groups['k' + norm(e.input)] ||= []).push(e));
    const clash = [], repeat = [];
    Object.values(groups).forEach(g => { if (new Set(g.map(e => norm(e.output))).size > 1) clash.push(...g.map(e => e.id)); else repeat.push(...g.slice(1).map(e => e.id)); });
    add('fix', 'Same message, different answers', 'The model cannot learn both. Keep the right one.', clash);
    add('note', 'Repeated examples', 'Repeats teach nothing new and can skew the model.', repeat);
    Object.entries(PRIVATE).forEach(([k, re]) => add('fix', 'Possible ' + k, 'A trained model can repeat private details. Replace them with stand-ins.', ex.filter(e => re.test(e.input + '\n' + e.output)).map(e => e.id)));
    const n = ex.filter(e => e.split === 'test').length;
    if (ex.length && n < 30) out.push({level: 'note', title: `Only ${n} test questions`, advice: 'Scores swing widely on small tests. Aim for at least 100 before relying on one.', ids: []});
    return out;
  }
  const resultsOf = rid => DB.results.filter(r => r.run_id === +rid);
  function compare(a, b) {
    const old = new Map(resultsOf(a).map(r => [r.example_id, r])), before = old.size, after = resultsOf(b);
    const items = after.filter(r => old.has(r.example_id)).map(r => {
      const o = old.get(r.example_id);
      return {example_id: r.example_id, input: r.input, expected: r.expected, before: o.actual, after: r.actual,
        change: r.passed ? (o.passed ? 'still right' : 'improved') : o.passed ? 'broke' : 'still wrong'};
    });
    const counts = Object.fromEntries(['improved', 'broke', 'still right', 'still wrong'].map(c => [c, items.filter(i => i.change === c).length]));
    return {items, counts, shared: items.length, left_out: before + after.length - 2 * items.length};
  }
  function reasons(run) {
    const p = find('projects', run.project_id), out = [];
    if (run.status !== 'done') return ['This test did not finish.'];
    if (run.passed / run.total < p.pass_mark) out.push(`It passed ${run.passed} of ${run.total}. The pass mark is ${Math.round(p.pass_mark * 100)}%.`);
    const base = of('approvals', p.id).filter(a => a.run_id !== run.id).at(-1);
    if (base) { const n = compare(base.run_id, run.id).counts.broke; if (n > p.max_breaks) out.push(`It broke ${n} answers that were right before. The limit is ${p.max_breaks}.`); }
    if (run.stamp !== stamp(p.id)) out.push('The test questions changed after this test. Test the model again.');
    return out;
  }
  function report(run, before, withText) {
    const p = find('projects', run.project_id), m = find('models', run.model_id), ok = of('approvals', p.id).filter(a => a.run_id === run.id).at(-1), why = reasons(run), [lo, hi] = range(run.passed, run.total);
    const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`), pct = x => Math.round(x * 100) + '%';
    const table = (head, rows) => `<table><tr>${head.map(x => `<th>${esc(x)}</th>`).join('')}</tr>${rows.map(r => `<tr>${r.map(x => `<td>${esc(x)}</td>`).join('')}</tr>`).join('')}</table>`;
    let out = `<h1>${esc(p.name)}</h1><small>Demo report for ${esc(m.name)}</small><p class="v ${ok || !why.length ? 'ok' : 'no'}">${esc(ok ? `Approved by ${ok.reviewer}.` : why.length ? 'Not ready to approve. ' + why.join(' ') : 'Meets the pass mark. Waiting for a reviewer.')}</p>` +
      `<h2>How it did</h2><p>It answered <b>${run.passed} of ${run.total}</b> test questions correctly. With a test this size, the true rate is likely between ${pct(lo)} and ${pct(hi)}.</p><p>This is the example matcher, a simple baseline. It is not a language model.</p>`;
    if (before) {
      const c = compare(before, run.id);
      out += `<h2>Compared with ${esc(find('models', find('runs', before).model_id).name)}</h2>` + table(['Improved', 'Broke', 'Still right', 'Still wrong'], [Object.values(c.counts)]);
      out += withText ? table(['Question', 'Right answer', 'Before', 'Now'], c.items.map(i => [i.input, i.expected, i.before, i.after])) : '<p>Message text was left out of this report.</p>';
    }
    out += '<h2>History</h2>' + table(['When (UTC)', 'What', 'Detail'], of('history', p.id).map(h => [h.at.slice(0, 16).replace('T', ' '), h.action, h.detail]));
    return `<!doctype html><meta charset="utf-8"><style>body{font:16px/1.55 system-ui,sans-serif;color:#17263a;max-width:760px;margin:40px auto;padding:0 24px}.v{padding:16px 20px;border-left:8px solid}.ok{border-color:#1b7f5c;background:#e6f3ee}.no{border-color:#b3261e;background:#fbeae8}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:7px 10px 7px 0;border-bottom:1px solid #cfd8e0}</style>${out}`;
  }
  const addExamples = (pid, list, source) => list.forEach(r => DB.examples.push({id: id(), project_id: pid, input: r.input, output: r.output, split: r.split, source, created: now()}));
  const newProject = (name, instruction, scoring) => { const p = {id: id(), name, instruction, scoring, pass_mark: 0.9, max_breaks: 0, created: now()}; DB.projects.push(p); log(p.id, 'Created project', name); return p.id; };
  const drop = (table, test) => { DB[table] = DB[table].filter(x => !test(x)); };

  async function route(method, url, b) {
    const path = url.pathname, q = url.searchParams, m = path.split('/').filter(Boolean), key = method + ' ' + m.map(x => /^\d+$/.test(x) ? '#' : x).join('/'), pid = +m[1];
    switch (key) {
      case 'GET projects': return DB.projects.map(p => ({...p, examples: of('examples', p.id).length, models: of('models', p.id).length})).reverse();
      case 'POST projects': return {id: newProject(b.name, b.instruction, b.scoring)};
      case 'POST sample': {
        sampleData ||= await (await realFetch('sample.json')).json();
        const p = newProject(sampleData.name, sampleData.instruction, 'exact'); addExamples(p, sampleData.examples, 'sample'); log(p, 'Imported examples', '56 for training, 14 for testing'); return {id: p};
      }
      case 'GET projects/#': {
        const project = find('projects', pid), runs = of('runs', pid).map(r => { const [low, high] = range(r.passed, r.total); return {...r, low, high, model: find('models', r.model_id).name, size_mb: null, reasons: reasons(r)}; }).reverse();
        return {project, examples: of('examples', pid).reverse(), issues: check(of('examples', pid)), models: of('models', pid), runs, smallest: null, approvals: of('approvals', pid).reverse(), history: of('history', pid).reverse(), intact: true, busy: runs.some(r => r.status === 'running')};
      }
      case 'PATCH projects/#': Object.assign(find('projects', pid), b); log(pid, 'Changed pass mark', `${Math.round(b.pass_mark * 100)}%, at most ${b.max_breaks} broken`); return {};
      case 'DELETE projects/#': drop('projects', x => x.id === pid); Object.keys(DB).forEach(t => drop(t, x => x.project_id === pid)); return {};
      case 'POST projects/#/import': {
        const list = parse(b.text), side = new Map(of('examples', pid).map(e => [norm(e.input), e.split])), fresh = [...new Set(list.map(r => norm(r.input)))].filter(k => !side.has(k));
        for (let i = fresh.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [fresh[i], fresh[j]] = [fresh[j], fresh[i]]; }
        fresh.forEach((k, i) => side.set(k, i < Math.round(fresh.length * 0.2) ? 'test' : 'train')); list.forEach(r => { r.split = side.get(norm(r.input)); });
        addExamples(pid, list, 'import'); const test = list.filter(r => r.split === 'test').length; log(pid, 'Imported examples', `${list.length - test} for training, ${test} for testing`); return {train: list.length - test, test};
      }
      case 'POST projects/#/examples':
        if (nearCopy(b.input, tests(pid).map(e => e.input))) stop('That message is the same as a test question, or nearly. Training on it would spoil the test. Write it in different words.');
        addExamples(pid, [{input: b.input.trim(), output: b.output.trim(), split: 'train'}], b.source || 'typed in'); log(pid, 'Added training example', b.source || 'typed in'); return {};
      case 'DELETE examples/#': { const e = find('examples', m[1]); drop('examples', x => x === e); log(e.project_id, e.split === 'test' ? 'Deleted test question' : 'Deleted training example', '#' + e.id); return {}; }
      case 'POST projects/#/models/matcher': {
        const pairs = of('examples', pid).filter(e => e.split === 'train').map(e => ({input: e.input, output: e.output})); if (!pairs.length) stop('Add training examples first.');
        const x = {id: id(), project_id: pid, name: 'Example matcher ' + (of('models', pid).length + 1), kind: 'matcher', size_mb: null, status: 'ready', log: [], pairs}; DB.models.push(x); log(pid, 'Added model', x.name); return {id: x.id};
      }
      case 'GET ollama': return stop('The demo cannot reach Ollama. Use the desktop app for this step.');
      case 'POST fit': case 'POST projects/#/models/train': return stop('Training needs the desktop app. The demo runs only in your browser.');
      case 'DELETE models/#': {
        const x = find('models', m[1]), gone = DB.runs.filter(r => r.model_id === x.id).map(r => r.id); if (DB.approvals.some(a => gone.includes(a.run_id))) stop('This model has been approved, so its record is kept.');
        drop('models', y => y === x); drop('runs', r => gone.includes(r.id)); drop('results', r => gone.includes(r.run_id)); log(x.project_id, 'Deleted model', x.name); return {};
      }
      case 'POST runs': {
        const x = find('models', b.model_id), p = find('projects', x.project_id), list = tests(p.id); if (!list.length) stop('Add test questions first. Importing a file keeps some back for testing.');
        const seen = new Set(x.pairs.map(e => norm(e.input))); if (list.some(t => seen.has(norm(t.input)))) stop('This model was trained on some of the current test questions. Make a new version, then test that.');
        const run = {id: id(), project_id: p.id, model_id: x.id, status: 'done', done: list.length, total: list.length, passed: 0, stamp: stamp(p.id), created: now()}, answer = matcher(x.pairs);
        list.forEach(t => { const actual = answer(t.input), passed = score(p.scoring, t.output, actual); run.passed += passed; DB.results.push({id: id(), project_id: p.id, run_id: run.id, example_id: t.id, input: t.input, expected: t.output, actual, passed}); });
        DB.runs.push(run); log(p.id, 'Tested model', `${x.name}: ${run.passed} of ${run.total}`); return {id: run.id};
      }
      case 'GET runs/#': return {run: find('runs', m[1]), results: resultsOf(m[1])};
      case 'GET compare': return compare(q.get('before'), q.get('after'));
      case 'POST try': return {answer: matcher(find('models', b.model_id).pairs)(b.text)};
      case 'POST runs/#/approve': { const r = find('runs', m[1]), why = reasons(r); if (why.length) stop(why.join(' ')); DB.approvals.push({id: id(), project_id: r.project_id, run_id: r.id, reviewer: b.reviewer.trim(), note: b.note, created: now()}); log(r.project_id, 'Approved model', `${find('models', r.model_id).name}, by ${b.reviewer.trim()}`); return {}; }
      case 'POST runs/#/report': { const r = find('runs', m[1]); log(r.project_id, 'Previewed report', find('models', r.model_id).name); return {path: 'this page only. The desktop app saves a file.', html: report(r, b.before_id, b.include_text)}; }
      default: return stop('The demo does not include that.');
    }
  }
  window.fetch = async (target, opts = {}) => {
    if (typeof target !== 'string' || !target.startsWith('/api/')) return realFetch(target, opts);
    try { const data = await route(opts.method || 'GET', new URL(target.slice(4), 'http://demo'), opts.body && JSON.parse(opts.body)); return new Response(JSON.stringify(data), {status: 200}); }
    catch (e) { return new Response(JSON.stringify({detail: e.message}), {status: 400}); }
  };
})();

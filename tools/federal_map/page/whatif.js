// "What if hospitals closed?": the way-in button, the scenario list, a scenario's card, the pick list, the single
// hospital view and the map while a what-if is on. The rules are logic.js
// HM.whatIf and friends; the scenarios are data/scenarios.json (a new bill is a data entry, no code here).
// The card names this file draws:
window.HM_CARDS = (window.HM_CARDS || []).concat(['whatif']);
(function () {
  const P = window.HMpage;
  const $ = (id) => document.getElementById(id);
  const el = P.el;
  const ROUTE_SHARE = 0.05; // a destination under 5% of the changed people stays in the card's list, off the map
  const DEST_SHOWN = 5;
  const KEY_TITLE = 'Drive if these closed';
  const KEY_NOTE = 'Outlined areas: neighborhoods whose nearest emergency room changes, colored by the new drive.';
  const CLOSED_LABEL = 'Closed in this what-if';
  const ROUTE_LABEL = 'Dashed line: from the outlined neighborhoods to the emergency room they would drive to instead';
  const SRC_LINE = 'People: 2020 census; ' + HM.DRIVE_SRC;
  const AREA_LAYERS = ['whatif-areas', 'whatif-edge', 'whatif-closed', 'whatif-routes', 'whatif-route-minutes', 'whatif-destinations'];
  const EMPTY = 'data/whatif_empty.geojson';
  const COST_URL = 'https://data.cms.gov/provider-compliance/cost-reports/hospital-provider-cost-report';
  // the report years a list's figures come from: "2024" or "2023 to 2025"
  const years = (ends) => {
    const ys = ends.filter(Boolean).map((d) => Number(String(d).slice(0, 4))).sort();
    return !ys.length ? 'year not given' : ys[0] === ys[ys.length - 1] ? String(ys[0]) : ys[0] + ' to ' + ys[ys.length - 1];
  };

  // closed: door ids; view: 'way' | 'scenario' | 'pick' | 'single'
  const S = P.whatif = { on: false, closed: new Set(), scenario: null, stop: null, view: null, single: null,
    losing: false, above: false, filter: '' };
  P.whatifOn = () => S.on;

  let dataP = null;
  const data = () => {
    dataP = dataP || Promise.all([
      fetch('data/er_ranked.json').then((r) => r.json()), fetch('data/scenarios.json').then((r) => r.json())
    ]).then(([ranked, scen]) => { P.ranked = ranked; P.scenarios = scen.scenarios; return P; });
    return dataP;
  };
  const door = (id) => P.sc[id] || P.border[id] || null;
  const mode = () => P.view.time_display;
  const scen = () => (P.scenarios || []).find((s) => s.id === S.scenario) || null;
  const stopOf = (s) => (s.stops || []).find((x) => x.key === S.stop) || null;

  // ---- the map ----
  // whatif-areas' own ramp (layers.json): ["case", <no answer>, grey, ["step", ["get", ...], c0, 3, c1, ...]]
  const ramp = () => {
    const l = P.layers.find((x) => x.id === 'whatif-areas');
    const fc = l.paint['fill-color'];
    const step = fc[3];
    return { grey: fc[2], first: step[2], stops: step.slice(3) };
  };
  const colorFor = (m, rp) => {
    let c = rp.first;
    for (let i = 0; i < rp.stops.length; i += 2) if (m >= rp.stops[i]) c = rp.stops[i + 1];
    return c;
  };
  const layerOf = (id) => P.layers.find((l) => l.id === id) || {};
  let keySaved = null;
  const setKey = (on) => {
    const sec = document.querySelector('#key-body .key-section[data-layer="drive-areas"]');
    if (!sec) return;
    const t = sec.querySelector('.key-title');
    if (on) {
      if (!keySaved) keySaved = t.textContent;
      t.textContent = KEY_TITLE;
      if (!sec.querySelector('.whatif-key-note')) {
        const n = el('div', 'legend-note whatif-key-note', KEY_NOTE);
        n.dataset.for = AREA_LAYERS.join(' ');
        sec.appendChild(n);
      }
      // the closed hospitals' color, drawn as the map draws it (the layer's own paint)
      if (!sec.querySelector('.whatif-key-closed')) {
        const l = layerOf('whatif-closed').paint, row = el('div', 'key-row whatif-key-closed');
        row.dataset.for = 'whatif-closed';
        const icon = el('span', 'key-icon'), sw = el('span', 'swatch');
        const r = 7, w = l['circle-stroke-width'];
        sw.style.width = sw.style.height = (2 * (r + w)) + 'px';
        sw.style.borderWidth = w + 'px';
        sw.style.background = l['circle-color'];
        sw.style.borderColor = l['circle-stroke-color'];
        sw.classList.add('light-ring');
        icon.appendChild(sw);
        row.append(icon, el('span', 'key-label', CLOSED_LABEL));
        // inside the section's .legend, where map.css lays a key row out (mark beside its words)
        (sec.querySelector('.legend') || sec).appendChild(row);
      }
      // the dashed route line, drawn as the map draws it (the layer's own color and width, dashed); shown while lines are
      if (!sec.querySelector('.whatif-key-route')) {
        const l = layerOf('whatif-routes').paint, row = el('div', 'key-row whatif-key-route');
        row.dataset.for = 'whatif-routes';
        const icon = el('span', 'key-icon'), sw = el('span', 'line-swatch');
        sw.style.borderTopWidth = Math.round(l['line-width']) + 'px';
        sw.style.borderTopColor = l['line-color'];
        sw.style.borderTopStyle = 'dashed';
        icon.appendChild(sw);
        row.append(icon, el('span', 'key-label', ROUTE_LABEL));
        row.hidden = window.scMap.getLayoutProperty('whatif-routes', 'visibility') === 'none';
        (sec.querySelector('.legend') || sec).appendChild(row);
      }
    } else {
      if (keySaved != null) t.textContent = keySaved;
      keySaved = null;
      sec.querySelectorAll('.whatif-key-note, .whatif-key-closed, .whatif-key-route').forEach((n) => n.remove());
    }
  };

  // MapLibre's label collision hides a label that crowds another, but not one running past the screen's edge: a
  // destination too near the edge for its label (half the layer's text-max-width, which is in ems of its text-size,
  // config/layers.json) has its label left off until the map moves. Its figure stays in the card's list.
  const LABEL_IDS = ['whatif-route-minutes', 'whatif-destinations'];
  const LABEL_TALL = 60; // px: a two-line label and its offset, above or below its dot
  let labelPts = [];
  const edgeLabels = () => {
    const map = window.scMap;
    if (!map) return;
    // the top bar and the card are the map's camera padding (lookup.js insets): a label under them is hidden too
    const w = map.getCanvas().clientWidth, h = map.getCanvas().clientHeight, pad = map.getPadding();
    const top = (pad.top || 0) + LABEL_TALL, bottom = h - (pad.bottom || 0) - LABEL_TALL;
    LABEL_IDS.forEach((id) => {
      const l = layerOf(id), lay = l.layout || {};
      const half = (lay['text-max-width'] || 10) * (lay['text-size'] || 16) / 2 + 4;
      const off = labelPts.filter((f) => {
        const p = map.project(f.geometry.coordinates);
        return p.x < half || p.x > w - half || p.y < top || p.y > bottom;
      }).map((f) => f.properties.to_id);
      map.setFilter(id, off.length ? ['all', l.filter, ['!', ['in', ['get', 'to_id'], ['literal', off]]]] : l.filter);
    });
  };
  P.mapReady.then((map) => map.on('moveend', () => { if (S.on && labelPts.length) edgeLabels(); }));

  const paint = (r) => {
    const map = window.scMap;
    const rp = ramp();
    const groups = {};
    Object.keys(r.changed).forEach((g) => {
      const c = r.changed[g].min == null ? rp.grey : colorFor(r.changed[g].min, rp);
      (groups[c] = groups[c] || []).push(g);
    });
    const ids = Object.keys(r.changed);
    if (ids.length) {
      const match = ['match', ['get', 'geoid']];
      Object.keys(groups).forEach((c) => match.push(groups[c], c));
      match.push(rp.grey);
      map.setPaintProperty('whatif-areas', 'fill-color', match);
    }
    const filt = ['in', ['get', 'geoid'], ['literal', ids]];
    ['whatif-areas', 'whatif-edge'].forEach((id) => {
      map.setFilter(id, filt);
      map.setLayoutProperty(id, 'visibility', ids.length ? 'visible' : 'none');
    });
    map.setFilter('whatif-closed', ['in', ['get', 'id'], ['literal', [...S.closed]]]);
    map.setLayoutProperty('whatif-closed', 'visibility', S.closed.size ? 'visible' : 'none');
    // where they would go: a dashed line from inside each group (HM.whatIf: the member neighborhood nearest the group's
    // people-weighted middle) to its new door, and the door named
    const answered = r.dest.reduce((s, d) => s + d.people, 0);
    const feats = [];
    r.dest.forEach((d, rank) => {
      const h = door(d.to);
      if (!h || d.lon == null || !answered || d.people / answered < ROUTE_SHARE) return;
      const props = { to_id: d.to, to_name: h.name, to_city: h.city, people: d.people, added_min: d.added_min, rank, label: h.name };
      feats.push({ type: 'Feature', properties: props,
        geometry: { type: 'LineString', coordinates: [[d.lon, d.lat], [h.lon, h.lat]] } });
      feats.push({ type: 'Feature', properties: Object.assign({}, props), geometry: { type: 'Point', coordinates: [h.lon, h.lat] } });
    });
    map.getSource(EMPTY).setData({ type: 'FeatureCollection', features: feats });
    labelPts = feats.filter((f) => f.geometry.type === 'Point');
    edgeLabels();
    const minutes = mode() === 'minutes';
    map.setLayoutProperty('whatif-routes', 'visibility', feats.length ? 'visible' : 'none');
    const routeKey = document.querySelector('#key-body .whatif-key-route');
    if (routeKey) routeKey.hidden = !feats.length;
    map.setLayoutProperty('whatif-route-minutes', 'visibility', feats.length && minutes ? 'visible' : 'none');
    map.setLayoutProperty('whatif-destinations', 'visibility', feats.length && !minutes ? 'visible' : 'none');
  };

  const unpaint = () => {
    const map = window.scMap;
    labelPts = [];
    AREA_LAYERS.forEach((id) => {
      if (!map.getLayer(id)) return;
      const l = layerOf(id);
      map.setFilter(id, l.filter || null);
      map.setLayoutProperty(id, 'visibility', 'none');
    });
    map.setPaintProperty('whatif-areas', 'fill-color', layerOf('whatif-areas').paint['fill-color']);
    map.getSource(EMPTY).setData({ type: 'FeatureCollection', features: [] });
  };

  // ---- the result lines (inside a scenario or pick card, or alone for one hospital) ----
  // The short heading over a scenario or pick card's numbers, one line on a phone: "2032: if 5 hospitals closed".
  const sumHead = () => {
    const n = S.closed.size, s = scen();
    const what = n === 0 ? 'Nothing closed' : 'If ' + (n === 1 ? '1 hospital' : n + ' hospitals') + ' closed';
    const stop = s && s.kind === 'money_steps' && S.stop ? S.stop + ': ' : '';
    return stop + (stop ? what[0].toLowerCase() + what.slice(1) : what);
  };
  // sum: a scenario or pick card's top block. Its numbers (people, drive, over 30) are what a phone's card opens on;
  // the rest of the result stays in box, below the card's choices. A pick card with nothing picked hides it.
  const fillResult = (box, r, sum) => {
    box.replaceChildren();
    const lines = HM.whatIfLines(r, mode());
    let at = box;
    if (sum) {
      sum.replaceChildren(el('h2', 'wi-head', sumHead()));
      sum.hidden = S.view === 'pick' && !S.closed.size;
      at = sum;
    }
    const ps = lines.map((t, i) => at.appendChild(el('p', i === 0 ? 'lead' : (i === 1 ? 'wi-second' : null), t)));
    // the opening height ends at the last number line (the cannot-say line, when there is one, is one drag away)
    if (sum && !sum.hidden) ps[Math.max(0, lines.length - (r.out_people > 0 ? 2 : 1))].classList.add('peek-end');
    if (P.view.show_quote && P.QUOTE) box.appendChild(el('p', 'quote', P.QUOTE));
    const rows = r.dest.map((d, rank) => { const h = door(d.to) || { name: d.to, city: '' };
      return { to_name: h.name, to_city: h.city, people: d.people, added_min: d.added_min, rank }; });
    if (rows.length) {
      // every destination drawn on the map is listed, so a map label hidden by label collision keeps its figure here
      const answered = r.dest.reduce((s, d) => s + d.people, 0);
      const shown = Math.max(DEST_SHOWN, r.dest.filter((d) => answered && d.people / answered >= ROUTE_SHARE).length);
      box.appendChild(el('h3', null, 'Where they would go instead'));
      // the dashed lines on the map, said where the card covers the map key (paint draws the same set)
      if (r.dest.some((d) => door(d.to) && d.lon != null && answered && d.people / answered >= ROUTE_SHARE)) {
        box.appendChild(el('p', null, 'On the map, a dashed line runs from those neighborhoods to each emergency room they would drive to instead.'));
      }
      const ul = el('ul', 'dest-list');
      HM.destLines(rows.slice(0, shown), mode()).forEach((t) => ul.appendChild(el('li', null, t)));
      if (rows.length > shown) ul.appendChild(el('li', null, 'and ' + (rows.length - shown) + ' more'));
      box.appendChild(ul);
    }
    box.appendChild(el('p', null, 'Check your own address: type it in the box above.'));
    box.appendChild(P.src(SRC_LINE, HM.DRIVE_URL));
  };

  // One function recomputes the what-if, repaints the map and rewrites the open card's live parts.
  let liveBox = null, countBox = null, sumBox = null;
  P.applyWhatIf = () => {
    const r = HM.whatIf(P.ranked, P.tracts, [...S.closed]);
    P.whatifResult = r;
    paint(r);
    if (liveBox) fillResult(liveBox, r, sumBox);
    if (countBox) countBox();
    // the numbers changed length: a phone's card is measured again at the height it is at
    const st = P.sheetState();
    if (sumBox && (st === 'peek' || st === 'full')) P.setSheet(st);
    document.querySelectorAll('#card .wi input[type="checkbox"][data-id]').forEach((c) => { c.checked = S.closed.has(c.dataset.id); });
    return r;
  };

  const toggle = (id, on) => {
    if (on) S.closed.add(id); else S.closed.delete(id);
    P.applyWhatIf();
  };
  const pickRow = (id, text, extra) => {
    const lab = el('label', 'pick');
    const c = el('input');
    c.type = 'checkbox';
    c.dataset.id = id;
    c.checked = S.closed.has(id);
    c.addEventListener('change', () => toggle(id, c.checked));
    const span = el('span', null, text);
    lab.append(c, span);
    if (extra) span.appendChild(el('span', 'sub', ' ' + extra));
    return lab;
  };
  const btn = (text, cls, fn) => {
    const b = el('button', cls, text);
    b.type = 'button';
    b.addEventListener('click', fn);
    return b;
  };
  const foot = (withClear) => {
    const d = el('div', 'row-btns');
    if (withClear) d.appendChild(btn('Clear all', 'back', () => { S.closed.clear(); P.applyWhatIf(); renderPickList(); }));
    d.appendChild(btn('Back to the map', 'back', () => P.closeCard(false)));
    return d;
  };

  // Open (or swap) the what-if card without ending the what-if itself.
  // A card opened before the what-if (a hospital card) is closed as usual; a what-if card swapped for another keeps
  // the what-if on. Closing a what-if card (Close, Back to the map, Escape, the browser's Back) ends it.
  const show = (node) => {
    node.classList.add('wi');
    const card = $('card');
    if (!card.hidden && card.dataset.kind === 'whatif') P.onClose = null;
    P.openCard(node, 'whatif');
    P.onClose = teardown;
  };

  const start = () => {
    if (S.on) return;
    S.on = true;
    const banner = $('banner');
    banner.textContent = HM.WHATIF_BANNER;
    banner.hidden = false;
    document.body.classList.add('closure-on');
    setKey(true);
  };
  const teardown = () => {
    S.on = false;
    S.closed.clear();
    S.scenario = S.stop = S.view = S.single = null;
    S.losing = S.above = false;
    liveBox = countBox = sumBox = null;
    unpaint();
    setKey(false);
    const banner = $('banner');
    banner.hidden = true;
    banner.textContent = '';
    document.body.classList.remove('closure-on');
  };

  const fitResult = () => {
    const r = P.whatifResult;
    const pts = Object.keys(r.changed).map((g) => [P.tracts[g].lon, P.tracts[g].lat]);
    [...S.closed].forEach((id) => { const h = door(id); if (h) pts.push([h.lon, h.lat]); });
    r.dest.forEach((d) => { const h = door(d.to); if (h) pts.push([h.lon, h.lat]); });
    if (pts.length) P.fit(pts, 11);
  };

  // ---- the way-in card ----
  const wayIn = () => {
    S.view = 'way';
    liveBox = countBox = sumBox = null;
    const node = el('div');
    const b2 = el('div', 'blk');
    b2.appendChild(el('h3', null, 'A bill or a budget cut'));
    P.scenarios.forEach((s) => {
      const b = btn('', 'list-item wi-scenario', () => openScenario(s.id));
      b.dataset.id = s.id;
      b.append(el('span', null, s.title), el('span', 'sub', s.what.split(/(?<=\.)\s/)[0]));
      b2.appendChild(b);
    });
    node.appendChild(b2);
    const b3 = el('div', 'blk');
    b3.appendChild(btn('Or pick hospitals yourself', 'whatif wi-pick peek-end', () => openPick()));
    b3.appendChild(el('p', null, 'Tap any hospital on the map to close it too.'));
    node.appendChild(b3);
    node.appendChild(foot(false));
    show(node);
    P.applyWhatIf();
  };

  // ---- a scenario's card ----
  const share = (s) => (stopOf(s) || {}).share;
  const defaultSet = (s) => {
    if (s.kind === 'money_steps') {
      const sh = share(s);
      return s.hospitals.filter((h) => HM.strain(h, sh) === 'falls_below' || (S.losing && HM.strain(h, sh) === 'below_before')).map((h) => h.id);
    }
    return s.hospitals.map((h) => h.id);
  };
  // keepClosed: redraw the card around the visitor's own picks (Show them, Also close, back from an address card);
  // without it the scenario's own set for this stop is closed.
  const openScenario = (id, keepStop, keepClosed) => {
    const s = (P.scenarios || []).find((x) => x.id === id);
    if (!s) return;
    S.view = 'scenario';
    S.scenario = id;
    if (!keepStop) { S.stop = s.default_stop || null; S.losing = false; S.above = false; }
    if (!keepClosed) S.closed = new Set(defaultSet(s));
    const node = el('div');
    // the numbers first, under a short heading: a phone's card opens on them (filled by fillResult)
    const sum = el('div', 'blk wi-sum');
    node.appendChild(sum);
    // (2) what it is and who says so
    const b2 = el('div', 'blk');
    b2.appendChild(el('h2', null, s.title));
    b2.appendChild(el('p', null, s.what));
    b2.appendChild(el('p', 'note', s.origin));
    node.appendChild(b2);
    // (3) the stops and the count sentence
    const sh = share(s);
    const b3 = el('div', 'blk');
    let count = null;
    if (s.kind === 'money_steps') {
      b3.appendChild(el('h3', null, 'How far along the cut is'));
      const row = el('div', 'chip-row');
      s.stops.forEach((x) => {
        const b = btn(x.label, 'chip wi-stop', () => { S.stop = x.key; openScenario(s.id, true); });
        b.dataset.key = x.key;
        b.setAttribute('aria-pressed', String(x.key === S.stop));
        row.appendChild(b);
      });
      b3.appendChild(row);
      count = el('p', 'lead wi-count');
      b3.appendChild(count);
      node.appendChild(b3);
    }
    // (4) the hospitals
    const b4 = el('div', 'blk wi-hospitals');
    const sysLine = (h) => (h.system ? 'Part of ' + h.system + '.' : '');
    const listed = new Set();
    const addRow = (box, h, text) => { listed.add(h.id); box.appendChild(pickRow(h.id, text, sysLine(h))); };
    if (s.kind === 'money_steps') {
      const by = (k) => s.hospitals.filter((h) => HM.strain(h, sh) === k);
      const falls = by('falls_below'), losing = by('below_before'), above = by('stays_above'), notc = by('not_compared');
      falls.forEach((h) => addRow(b4, h, HM.strainLine(h, sh)));
      b4.appendChild(el('p', null, losing.length + ' more were already losing money before any cut. They are left open here.'));
      if (S.losing) losing.forEach((h) => addRow(b4, h, HM.strainLine(h, sh)));
      else {
        b4.appendChild(btn('Also close the ' + losing.length + ' already losing money', 'chip wi-losing', () => {
          S.losing = true; losing.forEach((h) => S.closed.add(h.id)); openScenario(s.id, true, true);
        }));
      }
      b4.appendChild(el('p', null, above.length + ' other hospitals would lose money too and stay above break-even on last year’s books.'));
      if (S.above) above.forEach((h) => addRow(b4, h, HM.strainLine(h, sh)));
      else b4.appendChild(btn('Show them', 'chip wi-above', () => { S.above = true; openScenario(s.id, true, true); }));
      const a = notc.filter((h) => /does not report/.test(h.why_not || '')).length;
      b4.appendChild(el('p', 'wi-notc', notc.length + ' emergency rooms are not compared: ' + a + ' hospitals do not report these payments ' +
        'separately and ' + (notc.length - a) + ' share another hospital’s report.'));
      b4.appendChild(P.src('Each hospital’s figures: CMS hospital cost reports, latest year on file (' +
        years(s.hospitals.filter((h) => h.compared).map((h) => h.fy_end)) + ')', COST_URL));
      countBox = () => {
        const n = falls.length;
        count.textContent = n ? 'At this point ' + n + ' hospitals would fall below break-even on their last year’s books. The map shows ' +
          'the drive if their emergency rooms closed. Untick any to keep it open.'
          : 'At this point no hospital falls below break-even on its last year’s books, so nothing is closed on the map.';
      };
    } else {
      countBox = null;
      s.hospitals.forEach((h) => addRow(b4, h, s.kind === 'status_list'
        ? h.name + ', ' + h.city + ': lost money in each of its last two reported years (ending ' + HM.dateText(h.prior_fy_end) +
          ' and ' + HM.dateText(h.fy_end) + ').'
        : h.name + ', ' + h.city + '.' + (h.note ? ' ' + h.note : '')));
      if (s.kind === 'status_list') {
        b4.appendChild(P.src('CMS hospital cost reports, latest two years on file (' +
          years(s.hospitals.flatMap((h) => [h.prior_fy_end, h.fy_end])) + ')', COST_URL));
      }
    }
    // a hospital tapped on the map, outside the scenario's own list
    const extra = el('div', 'wi-extra');
    b4.appendChild(extra);
    S.extraBox = { box: extra, listed };
    node.appendChild(b4);
    // (5) the result
    const b5 = el('div', 'blk wi-result');
    node.appendChild(b5);
    // (6) caveats, context, sources
    const b6 = el('div', 'blk wi-sources');
    (s.caveats || []).forEach((t) => b6.appendChild(el('p', 'note', t)));
    (s.context || []).forEach((c) => { b6.appendChild(el('p', null, c.text)); b6.appendChild(P.src(c.source_label, c.source_url)); });
    b6.appendChild(el('h3', null, 'Sources'));
    const ul = el('ul', 'source-list');
    s.sources.forEach((x) => { const li = el('li'); li.appendChild(P.link(x.label, x.url)); ul.appendChild(li); });
    b6.appendChild(ul);
    node.appendChild(b6);
    node.appendChild(foot(false));
    liveBox = b5;
    sumBox = sum;
    show(node);
    P.applyWhatIf();
    renderExtra();
    fitResult();
  };
  const renderExtra = () => {
    if (S.view !== 'scenario' || !S.extraBox) return;
    const { box, listed } = S.extraBox;
    box.replaceChildren();
    const ids = [...S.closed].filter((id) => !listed.has(id));
    if (!ids.length) return;
    box.appendChild(el('p', null, 'Also closed by you:'));
    ids.forEach((id) => { const h = door(id); box.appendChild(pickRow(id, h.name + ', ' + h.city + '.')); });
  };

  // ---- the pick card ----
  let pickList = null;
  const renderPickList = () => {
    if (!pickList) return;
    const f = HM.norm(S.filter);
    const ers = Object.values(P.sc).filter((h) => h.er).sort((a, b) => (S.closed.has(b.id) - S.closed.has(a.id)) || a.name.localeCompare(b.name));
    pickList.replaceChildren();
    ers.filter((h) => !f || HM.norm(h.name + ' ' + h.city).includes(f)).forEach((h) => pickList.appendChild(pickRow(h.id, h.name + ', ' + h.city)));
  };
  const openPick = () => {
    S.view = 'pick';
    S.scenario = S.stop = null;
    countBox = null;
    const node = el('div');
    const sum = el('div', 'blk wi-sum');
    node.appendChild(sum);
    const b2 = el('div', 'blk');
    const q = el('input');
    q.type = 'search';
    q.placeholder = 'Find a hospital';
    q.setAttribute('aria-label', 'Find a hospital');
    q.className = 'peek-end';
    q.addEventListener('input', () => { S.filter = q.value; renderPickList(); });
    b2.appendChild(q);
    pickList = el('div', 'pick-list');
    b2.appendChild(pickList);
    node.appendChild(b2);
    const b3 = el('div', 'blk wi-result');
    node.appendChild(b3);
    node.appendChild(foot(true));
    liveBox = b3;
    sumBox = sum;
    S.filter = '';
    show(node);
    renderPickList();
    P.applyWhatIf();
  };

  // ---- one hospital, from its card's button ----
  const openSingle = (h) => {
    S.view = 'single';
    S.single = h.id;
    S.scenario = S.stop = null;
    S.closed = new Set([h.id]);
    countBox = sumBox = null;
    const node = el('div');
    node.appendChild(el('h2', null, 'If ' + h.name + ' closed'));
    const b = el('div', 'wi-result');
    node.appendChild(b);
    node.appendChild(foot(false));
    liveBox = b;
    show(node);
    P.applyWhatIf();
    // a phone's card opens down to the second result line: the numbers first
    const second = b.querySelector('.wi-second') || b.querySelector('.lead');
    if (second) { second.classList.add('peek-end'); P.setSheet('peek'); }
    P.focus = [h.lon, h.lat];
    fitResult();
  };

  // ---- the ways in ----
  P.whatifOpen = () => data().then(() => { start(); wayIn(); });
  P.whatifHospital = (h) => data().then(() => { start(); openSingle(h); });
  // the what-if card again, after a lookup card opened over it is closed
  P.whatifShow = () => {
    if (!S.on) return;
    if (S.view === 'scenario') openScenario(S.scenario, true, true);
    else if (S.view === 'pick') openPick();
    else if (S.view === 'single') openSingle(door(S.single));
    else wayIn();
  };
  P.whatifTeardown = teardown;

  // a tapped hospital dot while a what-if is on closes it (or opens it again)
  document.addEventListener('layer-card', (e) => {
    if (e.detail.card !== 'hospital' || !S.on) return;
    const id = e.detail.properties.id;
    if (!P.sc[id]) return;
    const on = !S.closed.has(id);
    // an address card open over the what-if would keep its old answer: bring the what-if card back instead
    const wiCard = !$('card').hidden && $('card').dataset.kind === 'whatif';
    if (!wiCard) P.onClose = null;
    if (S.view === 'scenario') { toggle(id, on); if (wiCard) renderExtra(); else openScenario(S.scenario, true, true); return; }
    if (S.view !== 'pick' || !wiCard) openPick();
    toggle(id, on);
    renderPickList();
  });

  P.ready.then(() => {
    const b = $('whatif-btn');
    if (!P.view.whatif) return;
    b.hidden = false;
    b.addEventListener('click', () => P.whatifOpen());
  });
})();

// Address lookup: the search box, the Census Geocoder call, the lookup card, and the card sheet both cards share.
// The address goes to the Census Bureau's geocoder and nowhere else: not into the page address, not into storage.
(function () {
  const P = window.HMpage = {};
  const $ = (id) => document.getElementById(id);
  const GEO = 'https://geocoding.geo.census.gov/geocoder/geographies/';
  const GEO_TAIL = '&benchmark=Public_AR_Current&vintage=Current_Current&layers=all&format=jsonp&callback=';
  const VIEW_DEFAULTS = { time_display: 'bands', whatif: false, tap_lookup: 'nearest_center', show_quote: false };
  const SENATOR = 'A congressional office (your U.S. representative’s or either of your two U.S. senators’) can help when you are stuck with a federal agency: Social Security and Medicare ' +
    'benefits, veterans’ benefits, passports and visas, immigration cases, the IRS. Staff can ask the agency to look at your ' +
    'case and help move it along. They cannot make an agency speed up or decide in your favor, give legal advice, or step ' +
    'into a case before a court. An office may also say it cannot help with matters run by state or local government. ' +
    'Congress also writes the Medicare and Medicaid payment rules for the hospitals on this map.';
  const SENATOR_SRC = { name: 'Congressional Research Service, Casework in a Congressional Office (2023)',
    url: 'https://www.everycrsreport.com/reports/RL33209.html' };
  const PRIVACY = 'Your address went only to the U.S. Census Bureau’s address service, to place it on the map. This page keeps nothing.';
  P.SENATOR = SENATOR;

  const getJ = (u) => fetch(u).then((r) => { if (!r.ok) throw new Error(u); return r.json(); });
  const index = (fc) => {
    const out = {};
    fc.features.forEach((f) => {
      out[f.properties.id || f.properties.geoid] = Object.assign({}, f.properties,
        { lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1] });
    });
    return out;
  };

  P.data = Promise.all([
    getJ('data/tracts.geojson'), getJ('data/hospitals.geojson'), getJ('data/border_hospitals.geojson'),
    getJ('config/hospital_view.json').catch(() => ({})), getJ('config/explainers.json'), getJ('config/links.json'),
    getJ('data/sources.json'), getJ('data/places.json').catch(() => null),
    getJ('config/representatives.json').catch(() => null), getJ('data/tract_inside.json').catch(() => ({})),
    getJ('config/quote.json').catch(() => null)
  ]).then(([tracts, hosp, border, view, explainers, links, sources, places, reps, inside, quote]) => {
    P.places = places;
    // config/quote.json {text}, optional: one attributed sentence shown in the what-if's result under the show_quote switch
    P.QUOTE = quote && quote.text;
    P.reps = reps;
    // lon/lat: the tract's population center; in_lon/in_lat: a point inside its outline (data/tract_inside.json)
    P.tractList = tracts.features.map((f) => { const ip = inside[f.properties.geoid];
      return Object.assign({}, f.properties, { lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1] },
        ip ? { in_lon: ip[0], in_lat: ip[1] } : {}); });
    P.tracts = {};
    P.tractList.forEach((t) => { P.tracts[t.geoid] = t; });
    P.sc = index(hosp);
    P.border = index(border);
    P.view = Object.assign({}, VIEW_DEFAULTS, view);
    P.explainers = explainers;
    // the trauma explainer, or null when this build used no state trauma list (then no trauma text shows anywhere)
    P.trauma = HM.traumaExplainer(explainers.trauma, P.sc);
    P.links = links;
    P.sources = sources;
    return P;
  });
  P.mapReady = new Promise((res) => document.addEventListener('map-ready', (e) => { P.layers = e.detail.layers; res(window.scMap); }));
  P.ready = Promise.all([P.data, P.mapReady]);

  // ---- small DOM helpers ----
  P.el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  P.link = (text, url, cls) => {
    const a = P.el('a', cls, text);
    a.href = url;
    a.target = '_blank';
    a.rel = 'noopener';
    return a;
  };
  P.src = (text, url) => {
    const p = P.el('p', 'src', 'Source: ');
    if (url) p.appendChild(P.link(text, url)); else p.append(text);
    return p;
  };
  const status = (text) => { $('status').textContent = text || ''; };
  P.status = status;

  // ---- the search card's Layers button: the layers, the hospital list and the sources, on a phone (ZoLa's phone map opens
  // its layer panel from a button named "Edit Map Layers"; data.census.gov's map toolbar has a "Layer" button; the word
  // "Menu" is left to the site's own bar) ----
  const phone = () => innerWidth < 768;
  const setMenu = (open) => {
    document.body.classList.toggle('menu-open', open);
    $('menu-btn').setAttribute('aria-expanded', String(open));
    if (open && !$('card').hidden) setSheet('peek');
  };
  P.setMenu = setMenu;
  $('menu-btn').addEventListener('click', () => setMenu(!document.body.classList.contains('menu-open')));
  // the zoom buttons sit just under the search line, whatever its height or how far down the page it starts (the site
  // copy's header above it fires a resize when its height changes)
  const barBottom = () => document.documentElement.style.setProperty('--bar-bottom',
    Math.round($('search').getBoundingClientRect().bottom + 10) + 'px');
  if (window.ResizeObserver) new ResizeObserver(barBottom).observe($('search'));
  addEventListener('resize', barBottom);
  barBottom();

  // ---- the card sheet: one at a time; Close, Escape and the browser's Back close it ----
  // On a phone it has two heights: peek (down to the end of the first line of the answer: the card's .peek-end, else
  // its first .lead or h2) and full (all of it, at most half the screen). A drag moves it; a tap on it at peek, or
  // on its grip (the "Show more" button), raises it. At peek the last PEEK_FADE px fade out: "more below".
  // A search answer (the lookup card) opens at no more than PEEK_LINES lines of text, whatever the length of the place
  // or hospital name: a name that wraps pushes the rest (the drive time first) one drag away, so the map keeps 70% of
  // a 384 x 832 phone screen.
  const PEEK_MIN = 96, PEEK_MAX = 0.4, FULL_MAX = 0.5, DRAG_PX = 6, PEEK_FADE = 16, PEEK_BTN_GAP = 10, PEEK_LINES = 4;
  const sheet = { state: 'peek', h: 0, peek: 0, full: 0 };
  // the bottom of each line of text in el, top to bottom (one entry per line, however many text pieces share it)
  const lineBottoms = (el) => {
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), r = document.createRange(), rows = [];
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (!n.textContent.trim()) continue;
      r.selectNodeContents(n);
      for (const b of r.getClientRects()) if (b.height > 0) rows.push(b);
    }
    rows.sort((a, b) => a.top - b.top);
    const out = [];
    rows.forEach((b) => {
      const last = out[out.length - 1];
      if (last && b.top < last.bottom - 4) last.bottom = Math.max(last.bottom, b.bottom);
      else out.push({ top: b.top, bottom: b.bottom });
    });
    return out.map((l) => l.bottom);
  };
  P.lineBottoms = lineBottoms;
  const measure = () => {
    const card = $('card'), body = $('card-body');
    const first = body.querySelector('.peek-end') || body.querySelector('.lead, h2') || body.firstElementChild;
    const top = card.getBoundingClientRect().top - card.scrollTop;
    let end = first ? first.getBoundingClientRect().bottom - top : 0;
    if (card.dataset.kind === 'lookup') {
      const lines = lineBottoms(body).map((b) => b - top).filter((b) => b <= end + 1);
      if (lines.length > PEEK_LINES) end = lines[PEEK_LINES - 1];
    }
    // a button is a clear end of its own (the hospital card's what-if button): a small gap and no fade below it
    const btnEnd = !!first && first.tagName === 'BUTTON';
    card.classList.toggle('peek-btn', btnEnd);
    // a what-if card may open to half the screen (its choices on show), no more
    const cap = card.dataset.kind === 'whatif' ? FULL_MAX : PEEK_MAX;
    sheet.peek = Math.round(Math.min(Math.max(end + (btnEnd ? PEEK_BTN_GAP : PEEK_FADE), PEEK_MIN), innerHeight * cap));
    sheet.full = Math.round(Math.max(sheet.peek, Math.min(card.scrollHeight, innerHeight * FULL_MAX)));
  };
  // keep: a move he made (drag, tap, grip): afterwards the card's place on the map (P.focus) is brought above the
  // card if the new height hides it, eased as a dot tap is
  const setSheet = (state, keep) => {
    const card = $('card'), size = $('card-size');
    if (!phone() || card.hidden) {
      card.style.height = '';
      delete card.dataset.sheet;
      sheet.h = 0;
      return;
    }
    measure();
    sheet.state = sheet.full > sheet.peek + 4 ? state : 'peek';
    sheet.h = sheet.state === 'full' ? sheet.full : sheet.peek;
    card.style.height = sheet.h + 'px';
    card.dataset.sheet = sheet.state;
    if (sheet.state === 'peek') card.scrollTop = 0;
    size.hidden = sheet.full <= sheet.peek + 4;
    size.setAttribute('aria-label', sheet.state === 'full' ? 'Show less' : 'Show more');
    size.setAttribute('aria-expanded', String(sheet.state === 'full'));
    P.setInsets();
    if (keep && P.focus) P.fit([P.focus], 'keep');
  };
  P.setSheet = setSheet;
  P.sheetState = () => ($('card').hidden ? null : (phone() ? sheet.state : 'panel'));

  let pushed = false;
  P.onClose = null;
  P.openCard = (node, kind) => {
    if (P.onClose) { const f = P.onClose; P.onClose = null; f(); }
    if (phone() && document.body.classList.contains('menu-open')) setMenu(false);
    const card = $('card');
    const was = card.hidden;
    $('card-body').replaceChildren(node);
    card.dataset.kind = kind;
    if (was) card.classList.add('enter'); // starts below the screen; the CSS transition slides it up
    card.hidden = false;
    card.scrollTop = 0;
    document.body.classList.add('card-open');
    setSheet('peek');
    if (was) { void card.offsetHeight; card.classList.remove('enter'); }
    if (!pushed) { history.pushState({ hmCard: 1 }, ''); pushed = true; }
  };
  P.closeCard = (fromHistory) => {
    const card = $('card');
    if (card.hidden) return;
    if (P.onClose) { const f = P.onClose; P.onClose = null; f(); }
    card.hidden = true;
    P.focus = null;
    setSheet('peek');
    document.body.classList.remove('card-open');
    $('card-body').replaceChildren();
    if (P.marker) { P.marker.remove(); P.marker = null; }
    P.setInsets();
    if (pushed) { pushed = false; if (!fromHistory) history.back(); }
  };
  $('card-close').addEventListener('click', () => P.closeCard(false));
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (phone() && document.body.classList.contains('menu-open')) { setMenu(false); return; }
    P.closeCard(false);
  });
  window.addEventListener('popstate', () => { if (pushed) { pushed = false; P.closeCard(true); } });
  let refitTimer = null;
  window.addEventListener('resize', () => {
    barBottom();
    if ($('card').hidden) return;
    setSheet(sheet.state);
    clearTimeout(refitTimer);
    refitTimer = setTimeout(() => P.refit(), 250);
  });

  // Dragging the sheet (pointer events: finger, pen and mouse alike). It follows the finger from the first 6 px of
  // movement; on release it settles at peek or full, whichever is nearer, or the way it was flicked.
  (() => {
    const card = $('card');
    let drag = null, dragged = false;
    card.addEventListener('pointerdown', (e) => {
      if (!phone() || card.hidden || (e.pointerType === 'mouse' && e.button !== 0)) return;
      // at full the body scrolls, so only the top row drags
      if (sheet.state === 'full' && !e.target.closest('.card-top')) return;
      drag = { id: e.pointerId, y: e.clientY, h: sheet.h, last: e.clientY, t: e.timeStamp, v: 0, moving: false };
      // keep the pointer's moves coming here even once it leaves the card (a finger already does; a mouse does not).
      // A button, link, box or its label pressed keeps the capture itself, so its own click still lands on it.
      (e.target.closest('button, a, input, label') || card).setPointerCapture(e.pointerId);
    });
    card.addEventListener('pointermove', (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dy = e.clientY - drag.y;
      if (!drag.moving) {
        if (Math.abs(dy) < DRAG_PX) return;
        drag.moving = true;
        card.classList.add('dragging');
        measure();
      }
      const dt = Math.max(e.timeStamp - drag.t, 1);
      drag.v = (e.clientY - drag.last) / dt;
      drag.last = e.clientY;
      drag.t = e.timeStamp;
      const h = Math.min(Math.max(drag.h - dy, sheet.peek * 0.6), sheet.full);
      card.style.height = Math.round(h) + 'px';
      e.preventDefault();
    });
    const end = (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const d = drag;
      drag = null;
      if (!d.moving) return;
      card.classList.remove('dragging');
      dragged = true;
      setTimeout(() => { dragged = false; }, 0);
      const h = card.getBoundingClientRect().height;
      let to = h > (sheet.peek + sheet.full) / 2 ? 'full' : 'peek';
      if (Math.abs(d.v) > 0.5) to = d.v < 0 ? 'full' : 'peek'; // a flick: px per ms
      setSheet(to, true);
    };
    card.addEventListener('pointerup', end);
    card.addEventListener('pointercancel', end);
    // the grip is a button: a tap (not the end of a drag) switches peek and full
    $('card-size').addEventListener('click', () => { if (!dragged) setSheet(sheet.state === 'full' ? 'peek' : 'full', true); });
    // a tap on the card at peek (not on a link or button) raises it; a tap on the top row at full lowers it
    card.addEventListener('click', (e) => {
      if (dragged || !phone() || e.target.closest('a, button, input, label')) return;
      if (sheet.state === 'peek') setSheet('full', true);
      else if (e.target.closest('.card-top')) setSheet('peek', true);
    });
  })();

  // ---- the camera: the map's own padding is the part of the screen the panel and the card cover ----
  // MapLibre keeps camera padding and adds a move's own padding to it, so the covered area is set once here
  // (map.setPadding semantics, through jumpTo so nothing on screen moves) and each move adds only a small margin.
  const MOVE_MS = 300;
  const MARGIN = 24;
  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  P.moveMs = () => (still() ? 0 : MOVE_MS);
  // The camera counts from the map's own box, which starts under the site's navbar on the site copy (top 0 on the bare page).
  const mapBox = () => { const r = $('map').getBoundingClientRect(); return { top: r.top, h: r.height }; };
  const insets = () => {
    const phone = innerWidth < 768;
    const panel = $('panel').getBoundingClientRect();
    const card = $('card');
    if (!phone) return { top: 0, bottom: 0, left: Math.round(panel.right), right: 0 };
    const box = mapBox();
    // the sheet's settled height, not its height mid-slide: the camera padding follows the card's peek or full height
    const pad = { top: Math.max(0, Math.round(panel.bottom - box.top)), bottom: card.hidden ? 0 : (sheet.h || card.offsetHeight),
      left: 0, right: 0 };
    if (pad.top + pad.bottom > box.h - 120) pad.top = 0;
    return pad;
  };
  // Change the covered area without moving anything on screen: keep the spot under the new padded center.
  P.setInsets = () => {
    const map = window.scMap;
    if (!map) return;
    const pad = insets();
    const old = map.getPadding();
    if (['top', 'bottom', 'left', 'right'].every((k) => Math.round(old[k] || 0) === pad[k])) return;
    const cx = (pad.left + innerWidth - pad.right) / 2, cy = (pad.top + mapBox().h - pad.bottom) / 2;
    map.jumpTo({ center: map.unproject([cx, cy]), padding: pad });
  };
  // A point is not a dot: the address pin stands PIN_H px above its spot, a hospital's name hangs LABEL_H px below
  // its dot and runs about LABEL_W px to each side, and the zoom buttons sit on the right edge under the top bar.
  // The fit keeps that room clear on every side, so both the pin and the hospital (with its name) show whole.
  const PIN_H = 44, LABEL_H = 34, LABEL_W = 70, CTRL_W = 52;
  const room = () => ({ top: MARGIN + PIN_H, bottom: MARGIN + LABEL_H, left: MARGIN + LABEL_W,
    right: MARGIN + Math.max(LABEL_W, CTRL_W) });
  // Is a point on screen clear of the panel, the card and the zoom buttons, with room for the pin or the name?
  const inView = (pt) => {
    const map = window.scMap, pad = insets(), p = map.project(pt), r = room();
    return p.x >= pad.left + r.left && p.x <= innerWidth - pad.right - r.right &&
      p.y >= pad.top + r.top && p.y <= mapBox().h - pad.bottom - r.bottom;
  };
  P.inView = inView;
  // Bring points into the uncovered part of the map. 'keep': one point, same zoom, and only if it is hidden.
  // now: no easing (a refit after the screen changed size, so the card never waits on a half-done move).
  P.fit = (pts, maxZoom, now) => {
    const map = window.scMap;
    if (!map || !pts.length) return;
    P.setInsets();
    const duration = now ? 0 : P.moveMs();
    if (pts.length === 1) {
      if (maxZoom === 'keep') { if (!inView(pts[0])) map.easeTo({ center: pts[0], duration }); return; }
      map.easeTo({ center: pts[0], zoom: maxZoom || 10, duration });
      return;
    }
    const b = new maplibregl.LngLatBounds(pts[0], pts[0]);
    pts.forEach((p) => b.extend(p));
    map.fitBounds(b, { padding: room(), maxZoom: maxZoom || 12, duration });
  };
  // The screen changed size (a phone keyboard closing, the address bar sliding away) while a search answer is open:
  // the earlier fit was made for the old size, so fit the pin and its emergency room again if either is now hidden.
  // Untouched since the fit, the camera is fitted again for the new size (a fit made while a keyboard covered half the
  // screen is zoomed too far out); once the person has moved the map, only a hidden pin or hospital brings it back.
  P.fitPts = null;
  let touched = false;
  P.mapReady.then((map) => map.on('movestart', (e) => { if (e.originalEvent) touched = true; }));
  P.refit = () => {
    // only while the search answer is the open card: a hospital or closure card opened since has its own camera
    if (!P.fitPts || $('card').hidden || $('card').dataset.kind !== 'lookup' || !window.scMap) return;
    if (!touched || !P.fitPts.every(inView)) P.fit(P.fitPts, null, true);
  };

  // ---- the lookup card ----
  P.renderBlocks = (blocks) => {
    const frag = document.createDocumentFragment();
    blocks.forEach((b) => {
      const d = P.el('div', 'blk blk-' + b.key);
      if (b.key === 'senator') {
        d.appendChild(P.el('h3', null, 'What a congressional office can help with'));
        d.appendChild(P.el('p', null, SENATOR));
        d.appendChild(P.src(SENATOR_SRC.name, SENATOR_SRC.url));
        frag.appendChild(d);
        return;
      }
      if (b.title) d.appendChild(P.el('h3', null, b.title));
      // the drive to the nearest emergency room (minutes first, then its name) is what the card shows at its peek height
      b.lines.forEach((t, i) => d.appendChild(P.el('p', b.key !== 'nearest' ? null : (i === 0 ? 'lead peek-end' : null), t)));
      if (b.key === 'rank') {
        const bar = P.el('div', 'rank-bar');
        bar.setAttribute('aria-hidden', 'true');
        const dot = P.el('span', 'rank-dot');
        dot.style.left = Math.max(0, Math.min(100, b.pct)) + '%';
        bar.appendChild(dot);
        d.appendChild(bar);
        const ends = P.el('div', 'rank-ends');
        ends.append(P.el('span', null, 'Farthest in the state'), P.el('span', null, 'Closest'));
        d.appendChild(ends);
      }
      if (b.directions) {
        d.appendChild(P.link('Directions', P.links.directions + b.directions.lat + ',' + b.directions.lon, 'action'));
      }
      // the state's own district lookup page (links.json "district_lookup"); empty: no link
      if (b.key === 'district' && HM.districtLink(P.links)) {
        const row = P.el('p', 'links');
        row.append(P.link('More information on your voting district', HM.districtLink(P.links)));
        d.appendChild(row);
      }
      if (b.chips && b.chips.length && P.chips) d.appendChild(P.chips(b.hospital));
      // no funding chart for this state (links.json "sankey" empty): no money link
      if (b.hospital && HM.fundingLink(b.hospital, P.links)) {
        d.appendChild(P.link('See where its money comes from', HM.fundingLink(b.hospital, P.links), 'action'));
      }
      if (b.src) d.appendChild(P.src(b.src, b.src_url));
      if (b.trauma_src) d.appendChild(P.src(b.trauma_src.text, b.trauma_src.url));
      frag.appendChild(d);
    });
    frag.appendChild(P.el('p', 'foot', PRIVACY));
    return frag;
  };

  // Build and show the lookup card for a place from the geocoder (or the nearest tract center).
  // after: a second note placed just below the drive time (the card's opening-height end), so a phone's card opens
  // short with the note's first sentence above the answer and this one a drag away.
  P.showLookup = (g, note, after) => {
    const tract = P.tracts[g.tract] || null;
    P.lookupTract = g.tract || null; // the open card's neighborhood (the probe checks the what-if block against it)
    const blocks = HM.lookupCard(tract, P.sc, P.border, P.view.time_display, { cd: g.cd, county: g.county, reps: P.reps },
      P.trauma);
    const node = P.el('div', 'lookup');
    if (note) node.appendChild(P.el('p', 'note', note));
    if (!tract) node.appendChild(P.el('p', 'note', 'We have no drive-time data for this spot.'));
    node.appendChild(P.renderBlocks(blocks));
    if (after) {
      const end = node.querySelector('.blk-nearest .peek-end');
      const p = P.el('p', 'note', after);
      if (end) end.after(p);
      else node.insertBefore(p, node.querySelector('.blk'));
    }
    // while a what-if is on: this address's nearest emergency room in it. It leads the card (the card opens on it),
    // today's nearest follows: on a phone the opening height would otherwise show only the closed one.
    const wi = P.whatifOn && P.whatifOn() && P.ranked;
    const entries = wi && tract ? P.ranked.lists[g.tract] : null;
    const near = node.querySelector('.blk-nearest');
    let wiDoor = null;
    if (entries && near) {
      const idx = {};
      P.ranked.doors.forEach((d, i) => { idx[d] = i; });
      const closed = new Set([...P.whatif.closed].filter((d) => d in idx).map((d) => idx[d]));
      const d = P.el('div', 'blk blk-whatif');
      HM.addressLine(entries, closed, P.ranked.doors, Object.assign({}, P.border, P.sc), P.view.time_display)
        .forEach((t) => d.appendChild(P.el('p', 'lead', t)));
      d.appendChild(P.src('People: 2020 census; ' + HM.DRIVE_SRC, HM.DRIVE_URL));
      near.querySelectorAll('.lead').forEach((p) => p.classList.remove('lead'));
      near.before(d);
      const nw = closed.has(entries[0][0]) ? HM.firstOpen(entries, closed) : null;
      wiDoor = nw ? (P.sc[P.ranked.doors[nw.door]] || P.border[P.ranked.doors[nw.door]]) : null;
    }
    if (wi) {
      // the what-if stays on under this card; closing this card brings the what-if card back
      P.onClose = null;
      P.openCard(node, 'lookup');
      P.onClose = () => setTimeout(() => P.whatifShow(), 0);
    } else {
      P.openCard(node, 'lookup');
    }
    const map = window.scMap;
    if (P.marker) P.marker.remove();
    P.focus = g.lon != null ? [g.lon, g.lat] : null;
    if (g.lon != null) P.marker = new maplibregl.Marker({ color: '#222' }).setLngLat([g.lon, g.lat]).addTo(map);
    // in a what-if whose closures change this address's nearest, the camera shows the new one
    const n1 = wiDoor || (tract && (P.sc[tract.n1] || P.border[tract.n1]));
    if (g.lon == null) return;
    P.fitPts = n1 ? [[g.lon, g.lat], [n1.lon, n1.lat]] : null;
    touched = false;
    if (n1) P.fit(P.fitPts);
    else P.fit([[g.lon, g.lat]], 10);
  };

  // ---- the Census Geocoder by JSONP (it has no CORS; JSONP is its documented browser route) ----
  // A slow answer to an older search, tap or hospital card never replaces a newer one.
  const lookups = HM.latestOnly();
  P.cancelLookup = () => lookups.start();
  let seq = 0;
  const jsonp = (url) => new Promise((resolve, reject) => {
    const name = '__hmgeo' + (++seq) + '_' + Date.now();
    const s = document.createElement('script');
    const done = () => { delete window[name]; s.remove(); clearTimeout(timer); };
    const timer = setTimeout(() => { done(); reject(new Error('timeout')); }, 10000);
    window[name] = (json) => { done(); resolve(json); };
    s.onerror = () => { done(); reject(new Error('network')); };
    s.src = url + name;
    document.head.appendChild(s);
  });
  const MESSAGES = {
    no_match: 'We could not find that address. Check the street and city, or tap the map where you live.',
    outside_sc: 'This map covers ' + HM.STATE.name + '. That address is in another state.',
    no_tract: 'We could not place that spot in a census neighborhood. Tap the map where you live instead.',
    timeout: 'The address service did not answer. Tap the map where you live instead.',
    route: 'A rural route or post office box cannot be placed on the map. Type the street address of the house, ' +
      'or tap the map where you live.',
    empty: 'Type a street address, a town or a ZIP code.'
  };
  P.MESSAGES = MESSAGES;

  // "Did you mean": a short list of buttons under the search box; a tap opens that place's card.
  const MAX_CHOICES = 5;
  const clearChoices = () => { $('choices').replaceChildren(); $('choices').hidden = true; };
  // a new search clears the open card, except a what-if's card: the what-if stays on until its answer replaces it
  const clearForSearch = () => { if (!(P.whatifOn && P.whatifOn())) P.closeCard(false); };
  const showChoices = (items, more) => {
    clearForSearch();
    status('');
    const box = $('choices');
    box.replaceChildren(P.el('p', 'choices-head', 'Did you mean:'));
    const ul = P.el('ul');
    items.slice(0, MAX_CHOICES).forEach((it) => {
      const b = P.el('button', 'choice', it.label);
      b.type = 'button';
      if (it.sub) b.appendChild(P.el('span', 'sub', it.sub));
      b.addEventListener('click', () => { clearChoices(); it.go(); });
      const li = P.el('li');
      li.appendChild(b);
      ul.appendChild(li);
    });
    box.appendChild(ul);
    const rest = items.length - MAX_CHOICES;
    if (rest > 0 || more) box.appendChild(P.el('p', 'choices-foot', (rest > 0 ? 'And ' + rest + ' more. ' : '') + more));
    box.hidden = false;
  };

  const ask = (url) => {
    const live = lookups.start();
    return P.ready.then(() => jsonp(url)).then((json) => {
      if (!live()) return;
      const g = HM.parseGeocode(json);
      if (!g.ok) { clearForSearch(); status(MESSAGES[g.reason]); return; }
      open(g);
    }, () => { if (live()) status(MESSAGES.timeout); });
  };

  const foundNote = (g) => 'Found: ' + HM.shortAddress(g.matched);
  const open = (g, note, after) => { clearChoices(); status(''); P.showLookup(g, note, after); };

  // A town, county or ZIP code alone: its middle, placed by the Census Geocoder from coordinates only.
  const openPlace = (pl, note) => {
    const live = lookups.start();
    status('Looking up ' + pl.label + '…');
    return jsonp(GEO + 'coordinates?x=' + pl.lon.toFixed(5) + '&y=' + pl.lat.toFixed(5) + GEO_TAIL).then((json) => {
      if (!live()) return;
      const g = HM.parseGeocode(json);
      if (!g.ok) { status(MESSAGES[g.reason]); return; }
      // on a phone the card opens down to the drive time; the second sentence sits just below it
      if (note) open(g, note);
      else open(g, 'Showing the middle of ' + pl.label + '.', 'Type your street for your own drive time.');
    }, () => { if (live()) status(MESSAGES.timeout); });
  };

  // Try each request of the plan in turn; stop at the first that finds anything.
  const runPlan = (plan, p) => {
    const live = lookups.start();
    const next = (i) => {
      if (!live()) return;
      if (i >= plan.length) { status(p.kind === 'route' ? MESSAGES.route : MESSAGES.no_match); return; }
      return jsonp(GEO + 'onelineaddress?address=' + encodeURIComponent(plan[i]) + GEO_TAIL).then((json) => {
        if (!live()) return;
        const r = HM.pickMatches(json, p.city);
        if (!r.matches.length) {
          if (r.other) { status(MESSAGES.outside_sc); return; }
          return next(i + 1);
        }
        if (r.pick) {
          if (!r.pick.ok) { status(MESSAGES[r.pick.reason]); return; }
          open(r.pick, foundNote(r.pick));
          return;
        }
        showChoices(r.matches.filter((g) => g.ok).map((g) => ({ label: HM.shortAddress(g.matched), sub: g.county + ' County',
          go: () => open(g, foundNote(g)) })), p.city ? '' : 'Add your town to narrow the list.');
      }, () => { if (live()) status(MESSAGES.timeout); });
    };
    return next(0);
  };

  $('search').addEventListener('submit', (e) => {
    e.preventDefault();
    lookups.start();
    clearChoices();
    const p = HM.parseQuery($('q').value);
    if (p.kind === 'empty') { status(MESSAGES.empty); return; }
    if (p.state && p.state !== HM.STATE.postal && p.kind !== 'address' && p.kind !== 'route') { clearForSearch(); status(MESSAGES.outside_sc); return; }
    status('Looking up the address…');
    P.ready.then(() => {
      if (p.kind === 'zip') {
        if (!HM.STATE.zip_prefixes.some((z) => p.zip.startsWith(z))) { clearForSearch(); status(MESSAGES.outside_sc); return; }
        const z = P.places && P.places.zips[p.zip];
        if (!z) { clearForSearch(); status(MESSAGES.no_match); return; }
        return openPlace({ label: 'ZIP code ' + p.zip, lat: z[0], lon: z[1] });
      }
      if (p.kind === 'place') {
        const f = HM.findPlace(p.name, P.places);
        if (f.exact) return openPlace(f.exact);
        clearForSearch();
        if (!f.near.length) { status(MESSAGES.no_match); return; }
        showChoices(f.near.map((pl) => ({ label: pl.label, sub: pl.kind === 'town' ? 'Town' : '',
          go: () => openPlace(pl) })), '');
        return;
      }
      clearForSearch();
      return runPlan(HM.planQuery(p, P.places), p);
    });
  });

  // A tap on the map where nothing else answers it (app.js sends map-tap only when no dot or label is under or near
  // the tap): look up that spot.
  document.addEventListener('map-tap', (e) => {
    const map = window.scMap;
    if (!P.view) return;
    e.preventDefault();
    const { lng, lat } = e.detail.lngLat;
    if (P.view.tap_lookup === 'census') {
      status('Looking up that spot…');
      ask(GEO + 'coordinates?x=' + lng.toFixed(5) + '&y=' + lat.toFixed(5) + GEO_TAIL);
      return;
    }
    // nearest_center: the tract whose center is closest in a straight line
    let best = null, bd = Infinity;
    const k = Math.cos(lat * Math.PI / 180);
    P.tractList.forEach((t) => {
      const d = ((t.lon - lng) * k) ** 2 + (t.lat - lat) ** 2;
      if (d < bd) { bd = d; best = t; }
    });
    const co = map.queryRenderedFeatures(e.detail.point, { layers: ['counties-area'] })[0];
    const di = map.queryRenderedFeatures(e.detail.point, { layers: ['districts-area'] })[0];
    if (!co || !di || !best) { status(MESSAGES.outside_sc); return; }
    P.showLookup({ ok: true, lon: lng, lat, tract: best.geoid, county: co.properties.county, cd: di.properties.cd },
      'Using the nearest neighborhood center to where you tapped.');
  });

  // "Use my location", over HTTPS only: the browser asks first; the position goes to the Census Geocoder's coordinates
  // call and nowhere else (not into the page address, not into storage).
  if (location.protocol === 'https:' && navigator.geolocation && $('locate')) {
    $('locate-wrap').hidden = false;
    $('locate').addEventListener('click', () => {
      const live = lookups.start();
      clearChoices();
      status('Asking your browser where you are…');
      navigator.geolocation.getCurrentPosition((pos) => {
        if (!live()) return; // a newer search or tap came first
        status('Looking up where you are…');
        ask(GEO + 'coordinates?x=' + pos.coords.longitude.toFixed(5) + '&y=' + pos.coords.latitude.toFixed(5) + GEO_TAIL);
      }, () => { if (live()) status('Your location was not shared. Type an address or tap the map where you live.'); },
      { timeout: 15000, maximumAge: 60000 });
    });
  }
})();

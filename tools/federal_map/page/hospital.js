// Hospital card, designation explainers, the hospital list and the sources panel. Its "What if this hospital closed?"
// button opens the what-if for that one door (whatif.js).
// The card names this file draws:
window.HM_CARDS = ['hospital'];
(function () {
  const P = window.HMpage;
  const $ = (id) => document.getElementById(id);
  const el = P.el;
  // The method paragraph. trauma: the trauma explainer when this build used a state trauma list (P.trauma, see
  // HM.traumaExplainer), else null, and then the paragraph says nothing about trauma centers.
  const METHOD = (trauma) => 'The hospitals come from the state health department’s list of licensed hospitals, each placed at its ' +
    'own campus. Their money figures come from Medicare’s public files (CMS). Drive times are car routes on ' +
    'OpenStreetMap roads to each emergency room’s door, from a public route planner (routing.openstreetmap.de). ' +
    'OpenTimes only picked which emergency rooms to time. ' + (trauma ? 'Trauma center levels come from the state’s published ' +
    'trauma center list. A hospital that is not on it is shown as an emergency room that is not a designated trauma ' +
    'center. ' : '') + 'People are counted where they lived in the 2020 census. A hospital campus counts as an emergency room ' +
    'here if Medicare’s hospital list says it has emergency services, ' + (trauma ? 'if the state names it a trauma center, ' : '') + 'if ' +
    'OpenStreetMap marks an emergency room there, or if the hospital’s own site confirms a 24-hour emergency room. ' +
    'Stand-alone emergency rooms are not shown. Hospitals across the state line count for drive times. ' +
    'The shading is the drive from each place to its nearest emergency room, traced along the roads in ' +
    '3-minute steps: green is close, dark red is far.';

  // Designation chips: each a button that opens its one-sentence explainer in place.
  P.chips = (h) => {
    const wrap = el('div', 'chips');
    const row = el('div', 'chip-row');
    const box = el('div', 'explainer');
    box.hidden = true;
    let open = null;
    (h.designations || []).forEach((key) => {
      const x = P.explainers[key];
      if (!x) return;
      const b = el('button', 'chip', x.title);
      b.type = 'button';
      b.setAttribute('aria-expanded', 'false');
      b.addEventListener('click', () => {
        row.querySelectorAll('.chip').forEach((c) => c.setAttribute('aria-expanded', 'false'));
        if (open === key) { open = null; box.hidden = true; return; }
        open = key;
        b.setAttribute('aria-expanded', 'true');
        box.replaceChildren(el('p', null, x.text), P.src(x.source_name, x.source_url));
        box.hidden = false;
      });
      row.appendChild(b);
    });
    wrap.appendChild(row);
    wrap.appendChild(box);
    if ((h.designations || []).includes('cah')) {
      const r = P.explainers.reh;
      const note = el('div', 'reh-note');
      note.appendChild(el('p', null, r.title + ': ' + r.text));
      const s = P.src(r.source_name.split(';')[0], r.source_url);
      s.append('; ', P.link(r.source_label_2, r.source_url_2));
      note.appendChild(s);
      wrap.appendChild(note);
    }
    return wrap;
  };

  const pct = (x) => Math.round(x * 100);

  // The trauma level's sources: the state's list, then what the levels mean (the page the state's list points to).
  P.traumaSrc = () => {
    const x = P.trauma;
    const s = P.src(x.source_name, x.source_url);
    s.append('; ', P.link(x.source_name_2, x.source_url_2));
    return s;
  };

  P.hospitalCard = (h) => {
    const node = el('div', 'hospital');
    const costSrc = 'CMS hospital cost report, year ending ' + h.fy_end;
    // (1) who and where
    const b1 = el('div', 'blk blk-name');
    b1.appendChild(el('h2', null, h.name));
    // the what-if button sits right under the name, so a phone's card shows it at its short opening height (the
    // short height ends at the .peek-end: the button when there is one, else the place line)
    const whatif = P.view.whatif && h.er && h.relies_pop > 0;
    b1.appendChild(el('p', whatif ? null : 'peek-end', h.city + ', ' + h.county + ' County · ' + HM.districtLabel(h.cd)));
    if (whatif) {
      const btn = el('button', 'whatif peek-end', 'What if this hospital closed?');
      btn.type = 'button';
      btn.addEventListener('click', () => P.whatifHospital(h));
      b1.appendChild(btn);
    }
    // its trauma center level, from the state's published list, in the same block: the card keeps
    // at most six blocks
    const tl = HM.traumaLines(h, P.trauma);
    if (tl.length) {
      tl.forEach((t) => b1.appendChild(el('p', 'trauma', t)));
      b1.appendChild(P.traumaSrc());
    }
    node.appendChild(b1);
    // (2) who relies on it
    const b2 = el('div', 'blk blk-relies');
    b2.appendChild(el('p', 'lead', HM.reliesLine(h.relies_pop)));
    if (h.er && h.relies_pop > 0) b2.appendChild(el('p', 'note-map', 'On the map, the outlined area is where they live.'));
    const beds = HM.bedsLine(h);
    if (beds) b2.appendChild(el('p', null, beds));
    b2.appendChild(P.src('People: 2020 census; ' + HM.DRIVE_SRC + (beds ? '; beds: CMS hospital cost report, year ending ' + h.fy_end : '')));
    node.appendChild(b2);
    // (3) money
    const b3 = el('div', 'blk blk-money');
    b3.appendChild(el('p', h.money === 'lost_two_years' ? 'lost' : null, HM.moneyLine(h)));
    const m = HM.marginLine(h);
    if (m) b3.appendChild(el('p', null, m));
    const shared = h.money === 'shared_number';
    if (h.money !== 'no_report' && !shared) b3.appendChild(P.src(costSrc, h.source_url));
    node.appendChild(b3);
    // (4) who pays for its patients' days
    if (h.medicare_days_share != null && h.medicaid_days_share != null) {
      const mc = pct(h.medicare_days_share), md = pct(h.medicaid_days_share), rest = Math.max(0, 100 - mc - md);
      const b4 = el('div', 'blk blk-payers');
      b4.appendChild(el('p', null, 'Who covered its patients’ days in the hospital:'));
      const bar = el('div', 'pay-bar');
      bar.setAttribute('aria-hidden', 'true');
      [['medicare', mc], ['medicaid', md], ['other', rest]].forEach(([k, v]) => {
        const s = el('span', 'pay-' + k);
        s.style.width = v + '%';
        bar.appendChild(s);
      });
      b4.appendChild(bar);
      const key = el('p', 'pay-key');
      key.innerHTML = '<span class="k pay-medicare"></span>Medicare ' + mc + '% <span class="k pay-medicaid"></span>Medicaid ' + md +
        '% <span class="k pay-other"></span>Everyone else ' + rest + '%';
      b4.appendChild(key);
      b4.appendChild(P.src(costSrc, h.source_url));
      node.appendChild(b4);
    }
    // (5) federal designations
    if ((h.designations || []).length) {
      const b5 = el('div', 'blk blk-chips');
      b5.appendChild(el('h3', null, 'Its federal designations (tap one to see what it means)'));
      b5.appendChild(P.chips(h));
      node.appendChild(b5);
    }
    // (6) the money link (the what-if button is in block 1)
    const b6 = el('div', 'blk blk-actions');
    // no funding chart for this state (links.json "sankey" empty): no link
    const fl = HM.fundingLink(h, P.links);
    if (fl) {
      b6.appendChild(P.link('See where this hospital’s money comes from', fl, 'action'));
      node.appendChild(b6);
    }
    const foot = el('p', 'foot', 'Source: ');
    foot.appendChild(shared ? P.link(h.source_name, h.source_url)
      : P.link('CMS hospital cost report, year ending ' + h.fy_end, h.source_url));
    foot.append('.');
    node.appendChild(foot);
    return node;
  };

  P.showHospital = (h, fly) => {
    if (P.cancelLookup) P.cancelLookup();
    P.openCard(P.hospitalCard(h), 'hospital');
    P.focus = [h.lon, h.lat];
    // the search line's message stays until the next search: clearing it here would shrink the panel on a tap
    // keep the dot in view above the sheet: zoom in from the list, only pan after a tap if it is hidden
    const map = window.scMap;
    const area = h.er && h.relies_pop > 0 && map.getLayer('closure-outline');
    if (fly && area) {
      const pts = HM.closure(P.tractList, h.id).tracts.map((g) => [P.tracts[g].lon, P.tracts[g].lat]);
      P.fit(pts.concat([[h.lon, h.lat]]), 10);
    } else {
      P.fit([[h.lon, h.lat]], fly ? 10 : 'keep');
    }
    if (!area) return;
    // outline the neighborhoods that have it as their nearest emergency room: who relies on it, on the map.
    // Drawn once the camera has stopped, so the new outline does not cost frames in the middle of the move.
    let live = true;
    const draw = () => {
      if (!live) return;
      map.setFilter('closure-outline', ['==', ['get', 'n1'], h.id]);
      map.setLayoutProperty('closure-outline', 'visibility', 'visible');
    };
    if (map.isMoving()) map.once('moveend', draw); else draw();
    P.onClose = () => {
      live = false;
      map.setFilter('closure-outline', null);
      map.setLayoutProperty('closure-outline', 'visibility', 'none');
    };
  };

  // ---- a tapped hospital dot (while a what-if is on, whatif.js closes or reopens it instead) ----
  document.addEventListener('layer-card', (e) => {
    if (e.detail.card !== 'hospital' || (P.whatifOn && P.whatifOn())) return;
    P.ready.then(() => {
      const h = P.sc[e.detail.properties.id];
      if (h) P.showHospital(h);
    });
  });

  // ---- the list, the sources panel and the outbound links ----
  P.ready.then(() => {
    const list = $('hospital-list');
    Object.values(P.sc).filter((h) => h.er).sort((a, b) => a.name.localeCompare(b.name)).forEach((h) => {
      const b = el('button', 'list-item', h.name + ', ' + h.city);
      b.type = 'button';
      b.dataset.id = h.id;
      b.addEventListener('click', () => P.showHospital(h, true));
      list.appendChild(b);
    });

    const src = $('sources');
    src.appendChild(el('p', null, METHOD(P.trauma)));
    if (P.explainers.whatif) src.appendChild(el('p', null, P.explainers.whatif.text));
    const t = P.explainers.times;
    src.appendChild(el('p', null, t.text));
    src.appendChild(P.src(t.source_name, t.source_url));
    const tx = P.trauma;
    if (tx) {
      src.appendChild(el('p', null, tx.title + ': ' + ['I', 'II', 'III', 'IV'].map((k) => tx.levels[k]).join(' ') +
        ' ' + tx.none));
      src.appendChild(P.traumaSrc());
    }
    const r = P.explainers.reh;
    src.appendChild(el('p', null, r.title + ': ' + r.text));
    const rs = P.src(r.source_name.split(';')[0], r.source_url);
    rs.append('; ', P.link(r.source_label_2, r.source_url_2));
    src.appendChild(rs);
    const ul = el('ul', 'source-list');
    P.sources.forEach((s) => {
      const li = el('li');
      li.appendChild(P.link(s.title, s.url));
      li.append(': ' + s.publisher + ', ' + s.data_date + '. Used for: ' + s.used_for + '.');
      ul.appendChild(li);
    });
    src.appendChild(ul);

    const out = $('outbound');
    const ol = el('ul', 'out-list');
    if (P.links.sankey) {
      // the same chart, one tap from the map's first screen (next to "What if hospitals closed?")
      const cl = $('chart-link');
      cl.href = P.links.sankey.replace(/\/$/, '') + '/';
      cl.hidden = false;
      // the funding chart is a view of this map on the same site
      const li = el('li');
      li.appendChild(P.link(P.links.sankey_label, P.links.sankey.replace(/\/$/, '') + '/'));
      ol.appendChild(li);
    }
    P.links.outbound.forEach((o) => {
      const li = el('li');
      li.appendChild(P.link(o.label, o.url));
      ol.appendChild(li);
    });
    out.appendChild(ol);
  });
})();

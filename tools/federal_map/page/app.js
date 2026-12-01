// Base map plus overlays. Every overlay comes from config/layers.json; nothing layer-specific lives here.
// Pattern from the MapLibre examples: "Display a map", "Add a GeoJSON polygon", "Show and hide layers".
// Entry keys: id, title, file, type, paint, visible; optional toggle:false (no checkbox), popup:{property:label},
// filter (a MapLibre filter expression), layout (MapLibre layout properties), minzoom,
// popup_values ({property: {value: words}}: a popup says the words for that value, e.g. {"cd": {"0": "At-large seat"}}),
// card (a name: a tap on the layer fires 'layer-card' instead of a popup),
// legend (a list of items drawn under the entry's checkbox: {color, label, ring?, hollow?, radius?, stroke?} (radius and
// stroke as the layer's circle-radius and circle-stroke-width draw it), {color, area: true, label} (a shaded area),
// {line, width?, label},
// {size_note}, or {ramp: [colors], ticks: [labels between them], note?}; any item may name other entries it stands
// for in layers: [ids]),
// variants (a list of {label, paint, legend?}: radio buttons under the checkbox that swap the paint and legend),
// map_key (true: the legend is also shown on the map itself while the layer is visible; key_title names it there).
// Events on document: 'map-ready' {layers}; 'layer-card' {card, properties, lngLat};
// 'map-tap' {lngLat, point} (cancelable: a listener that calls preventDefault() stops the popup); it fires only when no
// card or popup dot or label is under the tap or, on a phone, within a fingertip of it (window.scHitAt).
function fail() { document.getElementById('error').hidden = false; }

function legendFor(items) {
  const box = document.createElement('div');
  box.className = 'legend';
  items.forEach(item => {
    const row = document.createElement('div');
    if (item.size_note) {
      row.className = 'legend-note';
      row.textContent = item.size_note;
    } else if (item.ramp) {
      row.className = 'legend-ramp';
      const bar = document.createElement('div');
      bar.className = 'ramp-bar';
      item.ramp.forEach(c => {
        const s = document.createElement('span');
        s.style.background = c;
        bar.appendChild(s);
      });
      const ticks = document.createElement('div');
      ticks.className = 'ramp-ticks';
      (item.ticks || []).forEach((t, i) => {
        const s = document.createElement('span');
        s.textContent = t;
        s.style.left = ((i + 1) / item.ramp.length * 100) + '%';
        ticks.appendChild(s);
      });
      row.append(bar, ticks);
      if (item.note) {
        const n = document.createElement('div');
        n.className = 'legend-note';
        n.textContent = item.note;
        row.appendChild(n);
      }
    } else {
      // a dot or a line: its mark in a fixed column, centered on the first line of its label, the label beside it
      row.className = 'key-row';
      const icon = document.createElement('span');
      icon.className = 'key-icon';
      const sw = document.createElement('span');
      if (item.line) {
        sw.className = 'line-swatch';
        sw.style.borderTopWidth = (item.width || 2) + 'px';
        sw.style.borderTopColor = item.line;
      } else if (item.area) {
        // a shaded area: a small square of its color, not a dot
        sw.className = 'area-swatch';
        sw.style.background = item.color;
      } else {
        // drawn as MapLibre draws the dot: the stroke sits outside the radius, so the dot is 2 x (radius + stroke) across
        sw.className = 'swatch';
        const r = item.radius != null ? item.radius : 4.5, w = item.stroke != null ? item.stroke : 2;
        sw.style.width = sw.style.height = (2 * (r + w)) + 'px';
        sw.style.borderWidth = w + 'px';
        sw.style.background = item.hollow ? 'transparent' : item.color;
        sw.style.borderColor = item.hollow ? item.color : (item.ring || item.color);
        // a white ring would vanish on the key's white: a hairline keeps the dot's whole size readable
        if (/^#f{3}(f{3})?$/i.test(item.ring || '')) sw.classList.add('light-ring');
        sw.dataset.radius = r;
        sw.dataset.stroke = w;
      }
      icon.appendChild(sw);
      const label = document.createElement('span');
      label.className = 'key-label';
      label.textContent = item.label;
      row.append(icon, label);
    }
    // a key line can stand for other entries drawn on the map (their ids in "layers")
    if (item.layers) row.dataset.for = item.layers.join(' ');
    box.appendChild(row);
  });
  return box;
}

Promise.all([
  fetch('config/map.json').then(r => r.json()),
  fetch('config/layers.json').then(r => r.json())
]).then(([cfg, layers]) => {
  const map = new maplibregl.Map({
    container: 'map',
    style: cfg.style_url,
    center: cfg.center,
    zoom: cfg.zoom,
    minZoom: cfg.min_zoom,
    maxZoom: cfg.max_zoom,
    maxBounds: cfg.max_bounds,
    // the base map's own credits come from its style; this adds the road and routing credit (config/map.json)
    attributionControl: cfg.attribution ? { customAttribution: cfg.attribution } : true
  });
  map.addControl(new maplibregl.NavigationControl(), 'top-right');
  map.on('error', () => { if (!map.isStyleLoaded()) fail(); });

  const toggles = document.getElementById('toggles');
  const mapKey = document.getElementById('map-key');
  const keyBody = document.getElementById('key-body');
  const keyBtn = document.getElementById('key-btn');
  // The key is one box on the map. On a phone it starts as a small button (the map keeps the screen) and opens on a
  // tap; a tap on the map closes it again. On a wide screen it starts open.
  const setKey = (open) => {
    mapKey.dataset.open = String(open);
    keyBtn.setAttribute('aria-expanded', String(open));
    document.getElementById('key-btn-text').textContent = open ? 'Hide key' : 'Map key';
  };
  keyBtn.addEventListener('click', () => setKey(mapKey.dataset.open !== 'true'));
  // the same 768 px line as map.css: crossing it (a turned tablet, a narrowed window) resets the key to that side's start
  const wide = window.matchMedia('(min-width: 768px)');
  setKey(wide.matches);
  wide.addEventListener('change', (e) => setKey(e.matches));
  window.scSetKey = setKey;

  map.on('load', () => {
    layers.forEach(l => {
      // one source per file, shared by every entry that reads it
      if (!map.getSource(l.file)) map.addSource(l.file, { type: 'geojson', data: l.file });
      const spec = {
        id: l.id, type: l.type, source: l.file, paint: l.paint,
        layout: Object.assign({}, l.layout || {}, { visibility: l.visible ? 'visible' : 'none' })
      };
      if (l.filter) spec.filter = l.filter;
      if (l.minzoom != null) spec.minzoom = l.minzoom;
      map.addLayer(spec);
      if (l.toggle === false) return;

      // the on-map key, shown while the layer is visible
      let keyBox = null;
      if (l.map_key && mapKey && l.legend) {
        keyBox = document.createElement('div');
        keyBox.className = 'key-section';
        keyBox.dataset.layer = l.id;
        const h = document.createElement('div');
        h.className = 'key-title';
        h.textContent = l.key_title || l.title;
        keyBox.append(h, legendFor(l.legend));
        keyBox.hidden = !l.visible;
        keyBody.appendChild(keyBox);
        mapKey.hidden = false;
        // the closed key button shows a sliver of the first color ramp, so it reads as "the colors" at a glance
        const ramp = l.legend.find(i => i.ramp);
        const chip = mapKey.querySelector('.key-chip-ramp');
        if (ramp && !chip.style.background) chip.style.background = 'linear-gradient(90deg, ' + ramp.ramp.join(', ') + ')';
      }
      const label = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = !!l.visible;
      box.addEventListener('change', () => {
        map.setLayoutProperty(l.id, 'visibility', box.checked ? 'visible' : 'none');
        if (keyBox) keyBox.hidden = !box.checked;
      });
      label.append(box, ' ' + l.title);
      toggles.appendChild(label);
      // one key only: a layer keyed on the map has no second copy of its legend in the layers list
      let legendBox = l.legend && !keyBox ? legendFor(l.legend) : null;

      // variants: one radio per paint; the legend follows the pick
      if (l.variants) {
        const group = document.createElement('div');
        group.className = 'variants';
        group.setAttribute('role', 'radiogroup');
        group.setAttribute('aria-label', l.title);
        l.variants.forEach((v, i) => {
          const r = document.createElement('label');
          r.className = 'variant';
          const input = document.createElement('input');
          input.type = 'radio';
          input.name = 'variant-' + l.id;
          input.value = String(i);
          input.checked = i === 0;
          input.addEventListener('change', () => {
            Object.entries(v.paint || l.paint).forEach(([k, val]) => map.setPaintProperty(l.id, k, val));
            const items = v.legend || l.legend;
            if (items && legendBox) { const n = legendFor(items); legendBox.replaceWith(n); legendBox = n; }
            if (items && keyBox) {
              keyBox.querySelector('.legend').replaceWith(legendFor(items));
              keyBox.querySelector('.key-title').textContent = v.key_title || l.key_title || l.title;
            }
            map.fire('variant', { layer: l.id, index: i });
          });
          r.append(input, ' ' + v.label);
          group.appendChild(r);
        });
        toggles.appendChild(group);
      }
      if (legendBox) toggles.appendChild(legendBox);
    });

    // A fingertip is wider than a dot: on a phone (or a screen whose main pointer is a finger) a tap within 22 px of a
    // dot's center counts as a tap on that dot (a 44 px circle, WCAG 2.5.5's size); a mouse keeps the exact pixel.
    // window.scTapReach overrides it.
    const tapReach = () => window.scTapReach != null ? window.scTapReach
      : (innerWidth < 768 || matchMedia('(pointer: coarse)').matches ? 22 : 0);
    // the feature a tap at point means among the layers ids: the one drawn under the exact pixel, else the dot whose
    // center is nearest within reach; null when none
    const hitAt = (point, ids) => {
      if (!ids.length) return null;
      const exact = map.queryRenderedFeatures(point, { layers: ids })[0];
      if (exact) return exact;
      const r = tapReach(), x = point.x, y = point.y;
      const circles = ids.filter(id => map.getLayer(id) && map.getLayer(id).type === 'circle');
      if (!(r > 0) || !circles.length) return null;
      const near = map.queryRenderedFeatures([[x - r, y - r], [x + r, y + r]], { layers: circles })
        .filter(f => f.geometry && f.geometry.type === 'Point');
      const i = window.HM.pickNearest(near.map((f, i) => {
        const p = map.project(f.geometry.coordinates);
        return { x: p.x, y: p.y, i };
      }), x, y, r);
      return i == null ? null : near[i];
    };
    window.scHitAt = hitAt;

    // A tap on a dot or label of a layer with a "card" key goes to whoever draws that card; a dot of a layer with a
    // "popup" key opens its own popup; otherwise map-tap, then one generic popup from the area layers under the tap.
    const cardLayers = layers.filter(l => l.card);
    const popupLayers = layers.filter(l => l.popup);
    const tappable = layers.filter(l => (l.card || l.popup) && (l.type === 'circle' || l.type === 'symbol'));
    map.on('click', e => {
      const shown = tappable.filter(l => map.getLayoutProperty(l.id, 'visibility') !== 'none').map(l => l.id);
      const hit = hitAt(e.point, shown);
      // on a phone, while the key is open: a tap on a dot closes the key and opens the dot's card; a tap on open map
      // only closes the key (as a map app closes an open panel first), with no lookup
      if (innerWidth < 768 && mapKey.dataset.open === 'true') {
        setKey(false);
        if (!hit) return;
      }
      if (hit) {
        const l = layers.find(c => c.id === hit.layer.id);
        if (l.card) {
          document.dispatchEvent(new CustomEvent('layer-card',
            { detail: { card: l.card, properties: hit.properties, lngLat: e.lngLat } }));
          return;
        }
        const box = document.createElement('div');
        Object.keys(l.popup).forEach((key) => {
          const d = document.createElement('div');
          d.textContent = HM.popupLine(l, key, hit.properties);
          box.appendChild(d);
        });
        const at = hit.geometry && hit.geometry.type === 'Point' ? hit.geometry.coordinates : e.lngLat;
        new maplibregl.Popup().setLngLat(at).setHTML(box.innerHTML).addTo(map);
        return;
      }
      const tap = new CustomEvent('map-tap', { cancelable: true, detail: { lngLat: e.lngLat, point: e.point } });
      if (!document.dispatchEvent(tap)) return;
      const box = document.createElement('div');
      popupLayers.filter(l => !tappable.includes(l)).forEach(l => {
        const f = map.queryRenderedFeatures(e.point, { layers: [l.id] })[0];
        if (!f) return;
        Object.keys(l.popup).forEach((key) => {
          const d = document.createElement('div');
          d.textContent = HM.popupLine(l, key, f.properties);
          box.appendChild(d);
        });
      });
      if (box.children.length) new maplibregl.Popup().setLngLat(e.lngLat).setHTML(box.innerHTML).addTo(map);
    });

    window.scMap = map;
    document.dispatchEvent(new CustomEvent('map-ready', { detail: { layers } }));
  });
}).catch(fail);

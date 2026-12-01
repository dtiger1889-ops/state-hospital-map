// The hospital map's rules as plain functions: no page, no network.
(function () {
  const HM = {};
  // The state this map is built for: the page's copy of the feeds' state.json (a test keeps the two
  // equal). Replace the values here and there to build another state; the feeds read the file, the page reads this.
  const STATE = { name: 'South Carolina', demonym: 'South Carolinians', postal: 'SC', fips: '45', zip_prefixes: ['29'],
    neighbors: { NC: 'North Carolina', GA: 'Georgia' } };
  HM.STATE = STATE;
  const STATES = STATE.neighbors;
  const BANDS = ['under 10 minutes', '10 to 20 minutes', '20 to 30 minutes', '30 to 45 minutes', 'over 45 minutes'];
  const NOTRAFFIC = 'by car, without traffic';
  HM.NOTRAFFIC = NOTRAFFIC;
  // where the minutes come from
  const DRIVE_SRC = 'drive times: car routes to each emergency room’s door on OpenStreetMap roads (routing.openstreetmap.de), 2026';
  HM.DRIVE_SRC = DRIVE_SRC;
  HM.DRIVE_URL = 'https://routing.openstreetmap.de/about.html';
  HM.STATES = STATES;
  HM.BANDS = BANDS;

  const num = (n) => Number(n).toLocaleString('en-US');
  HM.num = num;

  // Only the newest lookup may show its answer: start() returns a check that turns false once a newer one starts.
  HM.latestOnly = () => {
    let gen = 0;
    return { start: () => { const my = ++gen; return () => my === gen; } };
  };

  // The Census Geocoder's two answer shapes (address and coordinates) -> one place record.
  HM.parseGeocode = (json) => {
    const out = { ok: false, reason: null, lon: null, lat: null, state: null, county_fips: null, county: null,
      tract: null, cd: null, matched: null };
    const r = (json && json.result) || {};
    let g;
    if (Array.isArray(r.addressMatches)) {
      if (!r.addressMatches.length) { out.reason = 'no_match'; return out; }
      const m = r.addressMatches[0];
      g = m.geographies || {};
      out.lon = m.coordinates ? m.coordinates.x : null;
      out.lat = m.coordinates ? m.coordinates.y : null;
      out.matched = m.matchedAddress || null;
    } else if (r.geographies) {
      g = r.geographies;
      const loc = (r.input && r.input.location) || {};
      out.lon = loc.x != null ? Number(loc.x) : null;
      out.lat = loc.y != null ? Number(loc.y) : null;
    } else {
      out.reason = 'no_match';
      return out;
    }
    const first = (k) => (Array.isArray(g[k]) && g[k].length ? g[k][0] : null);
    const st = first('States');
    out.state = st ? st.STATE : null;
    const co = first('Counties');
    out.county_fips = co ? co.GEOID : null;
    out.county = co ? co.BASENAME : null;
    const tr = first('Census Tracts');
    out.tract = tr ? tr.GEOID : null;
    const cdKey = Object.keys(g).find((k) => /Congressional Districts$/.test(k));
    const cd = cdKey ? first(cdKey) : null;
    out.cd = cd && cd.GEOID ? Number(String(cd.GEOID).slice(-2)) : null;
    if (out.state !== STATE.fips) out.reason = 'outside_sc';
    else if (!out.tract) out.reason = 'no_tract';
    out.ok = !out.reason;
    return out;
  };

  // A congressional district's name. The Census numbers a state's only seat 00, so district 0 is the at-large
  // seat (a state with one representative): "At-large congressional district", or "the at-large congressional
  // district" inside a sentence (inSentence true). Any other number: "Congressional District 5".
  HM.districtLabel = (cd, inSentence) => (cd === 0 || cd === '0' || cd === '00'
    ? (inSentence ? 'the at-large congressional district' : 'At-large congressional district')
    : 'Congressional District ' + cd);

  // One line of a map popup (app.js): "Label: value". A layer entry in config/layers.json may carry "popup_values"
  // {property: {value: words}} to say a value in words, e.g. {"cd": {"0": "At-large seat"}} so an at-large state's
  // district 0 reads "District: At-large seat" and not "District: 0".
  HM.popupLine = (layer, key, props) => {
    const v = props[key];
    const said = ((layer.popup_values || {})[key] || {})[String(v)];
    return layer.popup[key] + ': ' + (said != null ? said : v);
  };

  // ---- casual address input: what people actually type into the search box ----
  // No state means the map's state (STATE above); a town the Census does not use for that street is dropped and retried;
  // a town or ZIP code alone is placed from the Census Gazetteer list (data/places.json), with no request.
  const ABBR = 'al ak az ar ca co ct de dc fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd ' +
    'oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy pr';
  // one-word state names with their postal codes (a name's first two letters are not its code: Georgia is GA, Maryland MD)
  const NAMES = { alabama: 'AL', alaska: 'AK', arizona: 'AZ', arkansas: 'AR', california: 'CA', colorado: 'CO',
    connecticut: 'CT', delaware: 'DE', florida: 'FL', georgia: 'GA', hawaii: 'HI', idaho: 'ID', illinois: 'IL',
    indiana: 'IN', iowa: 'IA', kansas: 'KS', kentucky: 'KY', louisiana: 'LA', maine: 'ME', maryland: 'MD',
    massachusetts: 'MA', michigan: 'MI', minnesota: 'MN', mississippi: 'MS', missouri: 'MO', montana: 'MT',
    nebraska: 'NE', nevada: 'NV', ohio: 'OH', oklahoma: 'OK', oregon: 'OR', pennsylvania: 'PA', tennessee: 'TN',
    texas: 'TX', utah: 'UT', vermont: 'VT', virginia: 'VA', washington: 'WA', wisconsin: 'WI', wyoming: 'WY' };
  const NAME2 = { 'south carolina': 'SC', 'north carolina': 'NC', 'new hampshire': 'NH', 'new jersey': 'NJ', 'new mexico': 'NM',
    'new york': 'NY', 'north dakota': 'ND', 'south dakota': 'SD', 'rhode island': 'RI', 'west virginia': 'WV',
    'district of columbia': 'DC', 'puerto rico': 'PR' };
  const STATE_WORDS = [];
  Object.keys(NAME2).forEach((n) => STATE_WORDS.push([n, NAME2[n]]));
  Object.keys(NAMES).forEach((n) => STATE_WORDS.push([n, NAMES[n]]));
  STATE_WORDS.sort((a, b) => b[0].length - a[0].length);
  const ABBRS = new Set(ABBR.split(' '));
  // the map's state and its neighbors, by name and postal code: they count as a state even without a comma
  const LOOSE = new Set([STATE.name, ...Object.values(STATE.neighbors), STATE.postal, ...Object.keys(STATE.neighbors)]
    .map((s) => s.toLowerCase()));
  // The words that end a street name (USPS suffixes people type, short and long).
  const SUFFIX = new Set(('rd road st street ave av avenue dr drive ln lane blvd boulevard ct court cir circle way pkwy parkway ' +
    'pl place trl trail ter terrace hwy highway byp bypass loop run pike row sq square xing crossing ext cv cove pt point ' +
    'path walk pass bnd bend crk creek holw hollow vw view rdg ridge spur aly alley expy expressway fwy freeway tpke ' +
    'turnpike plz plaza mall rte route').split(' '));
  const NUMROAD = new Set(['hwy', 'highway', 'route', 'rte', 'us', 'sr', 'i', 'interstate', 'state', STATE.postal.toLowerCase(), 'rt', 'county']);
  const AFTER = new Set(['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw', 'north', 'south', 'east', 'west', 'byp', 'bypass',
    'bus', 'business', 'ext', 'extension', 'alt', 'spur', 'conn', 'connector', 'hwy', 'highway', 'rd', 'road']);
  const UNIT = new Set(['apt', 'apartment', 'unit', 'ste', 'suite', 'lot', 'trlr', 'trailer', 'rm', 'room', 'bldg', 'fl', 'floor', 'no']);

  // Tidy what was typed: stray punctuation and spaces out, case left alone (the geocoder ignores case).
  HM.cleanQuery = (raw) => String(raw || '').replace(/[‘’]/g, "'").replace(/[.;:!?"()[\]{}*_=+<>~`|\\]/g, ' ')
    .replace(/\s*,\s*/g, ', ').replace(/\s+/g, ' ').replace(/^[,\s]+|[,\s]+$/g, '').replace(/(,\s*)+/g, ', ');

  // Split a typed line into parts: {clean, kind: empty|zip|place|route|address, street, city, state, zip, name}.
  HM.parseQuery = (raw) => {
    const clean = HM.cleanQuery(raw);
    const out = { clean, kind: 'empty', street: '', city: '', state: null, zip: null, name: '' };
    let t = clean.toLowerCase();
    if (!t) return out;
    const z = t.match(/(?:^|[\s,])(\d{5})(?:-\d{4})?$/);
    if (z) { out.zip = z[1]; t = t.slice(0, z.index).replace(/[,\s]+$/, ''); }
    for (const [w, code] of STATE_WORDS) {
      const m = t.match(new RegExp('(^|(,)|\\s)' + w + '$'));
      if (m && (m[2] || LOOSE.has(w) || out.zip || m.index === 0)) { out.state = code; t = t.slice(0, m.index); break; }
    }
    if (!out.state) {
      const m = t.match(/(^|(,)\s*|\s)([a-z]{2})$/);
      if (m && ABBRS.has(m[3]) && (m[2] || LOOSE.has(m[3]) || out.zip || m.index === 0)) {
        out.state = m[3].toUpperCase();
        t = t.slice(0, m.index);
      }
    }
    t = t.replace(/[,\s]+$/, '').trim();
    if (!t) { out.kind = out.zip ? 'zip' : 'place'; out.name = ''; return out; }
    if (/(^|\s)(p\s?o|post office)\s?box\b|^(rr|r r|rural route|hc|star route|route|rt|rte)\s?\d+\s*,?\s*(box|bx)\b|^box\s?\d+/.test(t)) {
      out.kind = 'route';
    } else if (!/\d/.test(t)) {
      out.kind = 'place';
      out.name = t.replace(/,/g, ' ').replace(/\s+/g, ' ').trim();
      return out;
    } else {
      out.kind = 'address';
    }
    // street vs town: a comma splits them; else the town is whatever follows the last street-name word
    const segs = t.split(',').map((s) => s.trim()).filter(Boolean);
    if (segs.length > 1) {
      out.street = segs[0];
      out.city = segs.slice(1).join(' ');
    } else {
      const w = t.split(' ');
      let end = -1;
      for (let i = 1; i < w.length; i++) {
        if (SUFFIX.has(w[i]) && !(NUMROAD.has(w[i]) && /^\d+[a-z]?$/.test(w[i + 1] || ''))) end = i;
        if (NUMROAD.has(w[i]) && /^\d+[a-z]?$/.test(w[i + 1] || '')) { end = i + 1; i++; }
      }
      if (end > 0) {
        while (end + 1 < w.length && AFTER.has(w[end + 1])) end++;
        if (end + 1 < w.length && (UNIT.has(w[end + 1]) || w[end + 1][0] === '#')) {
          end += w[end + 1][0] === '#' && w[end + 1].length > 1 ? 1 : 2;
        }
      }
      if (end > 0 && end < w.length - 1) {
        out.street = w.slice(0, end + 1).join(' ');
        out.city = w.slice(end + 1).join(' ');
      } else {
        out.street = t;
      }
    }
    return out;
  };

  const norm = (s) => String(s || '').toLowerCase().replace(/\bsaint\b/g, 'st').replace(/[^a-z0-9 ]/g, '').replace(/\s+/g, ' ').trim();
  HM.norm = norm;
  const lev = (a, b) => {
    const d = Array.from({ length: b.length + 1 }, (_, j) => j);
    for (let i = 1; i <= a.length; i++) {
      let prev = d[0];
      d[0] = i;
      for (let j = 1; j <= b.length; j++) {
        const t = d[j];
        d[j] = Math.min(d[j] + 1, d[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1));
        prev = t;
      }
    }
    return d[b.length];
  };
  HM.lev = lev;

  // A town or county typed alone -> {exact: place|null, near: [places]}; place = {name, label, lat, lon, kind}.
  HM.findPlace = (name, places) => {
    const n = norm(name);
    const res = { exact: null, near: [] };
    if (!n || !places) return res;
    const wantCounty = /\bcounty$/.test(n);
    const base = n.replace(/\s*county$/, '');
    const all = [];
    (places.places || []).forEach(([nm, lat, lon]) => all.push({ name: nm, label: nm, lat, lon, kind: 'town' }));
    (places.counties || []).forEach(([nm, lat, lon]) => all.push({ name: nm, label: nm + ' County', lat, lon, kind: 'county' }));
    const order = wantCounty ? ['county', 'town'] : ['town', 'county'];
    for (const k of order) {
      const hit = all.find((p) => p.kind === k && norm(p.name) === base);
      if (hit) { res.exact = hit; return res; }
    }
    const lim = base.length > 7 ? 2 : 1;
    res.near = all.map((p) => [lev(norm(p.name), base), p]).filter(([d]) => d <= lim)
      .sort((a, b) => a[0] - b[0] || a[1].label.localeCompare(b[1].label)).slice(0, 5).map(([, p]) => p);
    return res;
  };
  HM.isScPlace = (name, places) => !!HM.findPlace(name, places).exact;

  // The geocoder requests to try, in order, for an address-like entry.
  HM.planQuery = (p, places) => {
    if (p.state && p.state !== STATE.postal) return [p.clean];
    const zip = p.zip ? ' ' + p.zip : '';
    const plan = [];
    const known = p.city && HM.isScPlace(p.city, places);
    plan.push(p.street + (p.city ? ', ' + p.city : '') + ', ' + STATE.postal + zip);
    if (p.city && !known && !p.state) plan.push(p.clean); // a town in another state, typed without its state
    if (p.city) plan.push(p.street + ', ' + STATE.postal + zip);
    if (p.zip) plan.push(p.street + ', ' + STATE.postal);
    return plan.filter((q, i) => plan.indexOf(q) === i);
  };

  const TITLE_CAPS = [STATE.postal].concat(Object.keys(STATES), ['US', 'NE', 'NW', 'SE', 'SW'])
    .map((s) => s.charAt(0) + s.slice(1).toLowerCase());
  const TITLE_CAPS_RX = new RegExp('\\b(' + TITLE_CAPS.join('|') + ')\\b', 'g');
  const title = (s) => String(s).toLowerCase().replace(/\b([a-z])/g, (m) => m.toUpperCase())
    .replace(TITLE_CAPS_RX, (m) => m.toUpperCase());
  // "100 J W YONCE RD, JOHNSTON, SC, 29832" -> "100 J W Yonce Rd, Johnston"
  HM.shortAddress = (matched) => {
    const parts = String(matched || '').split(',').map((s) => s.trim());
    return title(parts.slice(0, 2).join(', '));
  };

  // Every match of one geocoder answer as place records; the typed town (if any) picks among several.
  HM.pickMatches = (json, city) => {
    const ms = (json && json.result && Array.isArray(json.result.addressMatches)) ? json.result.addressMatches : [];
    const all = ms.map((m) => HM.parseGeocode({ result: { addressMatches: [m] } }));
    const sc = all.filter((g) => g.state === STATE.fips);
    const out = { matches: sc, other: all.length - sc.length, pick: null };
    if (sc.length === 1) out.pick = sc[0];
    else if (sc.length > 1 && city) {
      const c = norm(city).replace(/\s*county$/, '');
      const hits = sc.filter((g) => norm(g.county) === c || norm(String(g.matched).split(',')[1]) === c);
      if (hits.length === 1) out.pick = hits[0];
      else if (hits.length > 1) out.matches = hits.concat(sc.filter((g) => !hits.includes(g)));
    }
    return out;
  };

  // a whole number of minutes in words: "1 minute", "13 minutes" (rounded as the card and map labels round)
  HM.mins = (m) => { const n = Math.round(m); return n + (n === 1 ? ' minute' : ' minutes'); };

  HM.timeText = (minutes, mode) => {
    if (minutes == null) return 'no road route found';
    const m = Number(minutes);
    if (mode === 'minutes') return m < 10 ? 'under 10 minutes' : 'about ' + Math.round(m / 5) * 5 + ' minutes';
    if (m < 10) return BANDS[0];
    if (m < 20) return BANDS[1];
    if (m < 30) return BANDS[2];
    if (m <= 45) return BANDS[3];
    return BANDS[4];
  };

  HM.rankText = (pct) => {
    if (pct == null) return '';
    const r = Math.round(Number(pct) / 10);
    if (r <= 0) return 'among the farthest from an emergency room in the state';
    if (r >= 10) return 'among the closest to an emergency room in the state';
    return 'closer to an emergency room than about ' + r + ' in 10 ' + STATE.demonym + ' are';
  };

  const props = (t) => (t && t.properties ? t.properties : t);

  // Reliance and closure numbers for one hospital, the same rules the data build uses.
  HM.closure = (tracts, id) => {
    const mine = tracts.map(props).filter((t) => t.n1 === id);
    const people = mine.reduce((s, t) => s + t.pop, 0);
    const pushed = mine.filter((t) => t.m1 != null && t.m1 <= 30 && (t.m2 == null || t.m2 > 30))
      .reduce((s, t) => s + t.pop, 0);
    const noOther = mine.filter((t) => t.n2 == null).reduce((s, t) => s + t.pop, 0);
    const both = mine.filter((t) => t.m2 != null);
    const wpop = both.reduce((s, t) => s + t.pop, 0);
    const added = wpop ? Math.round(10 * both.reduce((s, t) => s + t.pop * (t.m2 - t.m1), 0) / wpop) / 10 : null;
    const far = both.length ? Math.max(...both.map((t) => t.m2)) : null;
    return { people, pushed, no_other: noOther, added_min: added, far_min: far, tracts: mine.map((t) => t.geoid) };
  };

  HM.closureLines = (s, mode) => {
    const lines = [num(s.people) + ' people would have a different nearest emergency room.'];
    if (s.added_min != null) {
      if (Math.round(s.added_min) === 0) {
        lines.push('For most of them the drive would be about the same: another emergency room is about as close.');
      } else if (mode === 'minutes') {
        lines.push('Their drive would be about ' + HM.mins(s.added_min) + ' longer on average, up to ' +
          HM.timeText(s.far_min, 'minutes') + ' for the farthest neighborhood (' + NOTRAFFIC + ').');
      } else {
        lines.push('Their drive would be longer; the farthest neighborhood would be ' + HM.timeText(s.far_min, 'bands') +
          ' away (' + NOTRAFFIC + ').');
      }
    }
    // pushed counts only people newly over 30 minutes; some may already be farther than that
    lines.push(s.pushed > 0 ? num(s.pushed) + ' more people would be over 30 minutes from an emergency room.'
      : (s.far_min != null && s.far_min > 30)
        ? 'No one new would be pushed over 30 minutes from an emergency room; the farthest neighborhood is already over 30.'
        : 'No one would end up over 30 minutes from an emergency room.');
    if (s.no_other > 0) lines.push(num(s.no_other) + ' of them would have no other emergency room in the drive-time data.');
    return lines;
  };

  HM.lostLine = (h) => (h.money === 'lost_two_years'
    ? 'Lost money overall in each of its last two reported years (years ending ' + h.prior_fy_end + ' and ' + h.fy_end + ').'
    : '');

  const placeName = (h) => h.name + ', ' + h.city + (h.state ? ', ' + (STATES[h.state] || h.state) : '');

  // The lookup card as an ordered list of blocks. tract: a tract's properties (or null when the table lacks it);
  // sc, border: id -> hospital properties; place: {cd, county} from the geocoder; trauma: config/explainers.json
  // "trauma" (left out, the card has no trauma block).
  HM.lookupCard = (tract, sc, border, mode, place, trauma) => {
    const blocks = [];
    const get = (id) => (id == null ? null : sc[id] ? { h: sc[id], border: false } : border[id] ? { h: border[id], border: true } : null);
    if (tract) {
      const a = get(tract.n1);
      if (!a) {
        blocks.push({ key: 'noroute', lines: ['We found no road route from this neighborhood to a hospital emergency room in the drive-time data. In an emergency, call 911.'] });
      } else {
        // its trauma level rides in the same block, with its own source line: the card keeps at most six blocks
        const tl = a.border ? [] : HM.traumaLines(a.h, trauma);
        // the drive time leads, so it shows at the card's opening height however long the hospital's name is
        blocks.push(Object.assign({ key: 'nearest', lines: [cap(HM.timeText(tract.m1, mode)) + ' to ' + placeName(a.h) + ', ' + NOTRAFFIC,
          'Your nearest hospital emergency room.'].concat(tl), directions: a.h, src: cap(DRIVE_SRC) },
        tl.length ? { trauma_src: { text: trauma.source_name, url: trauma.source_url } } : {}));
        const b = get(tract.n2);
        blocks.push(b
          ? { key: 'next', lines: ['If it closed, your next closest: ' + placeName(b.h) + ', ' + HM.timeText(tract.m2, mode) + ' ' + NOTRAFFIC],
            src: cap(DRIVE_SRC) }
          : { key: 'next', lines: ['If it closed: we found no other emergency room for this neighborhood in the drive-time data.'] });
        const rank = HM.rankText(tract.closer_than_pct);
        if (rank) blocks.push({ key: 'rank', lines: ['Your neighborhood is ' + rank + '.'], pct: tract.closer_than_pct,
          src: 'People: 2020 census; ' + DRIVE_SRC });
        if (a.border) {
          blocks.push({ key: 'about', lines: ['About ' + a.h.name + ': this hospital is in ' + STATES[a.h.state] +
            '. This map shows money and federal designations only for ' + STATE.name + ' hospitals.'] });
        } else {
          const lost = HM.lostLine(a.h);
          blocks.push({ key: 'about', title: 'About ' + a.h.name, lines: lost ? [lost] : [], chips: a.h.designations || [],
            hospital: a.h, src: lost ? 'CMS hospital cost report, year ending ' + a.h.fy_end : null });
        }
      }
    }
    if (place) {
      // place.reps: config/representatives.json ({from, source, source_url, members: {cd: {name, party}}}), optional
      const rep = place.reps && place.reps.members && place.reps.members[String(place.cd)];
      const lines = ['You are in ' + HM.districtLabel(place.cd, true) + ', ' + place.county + ' County.'];
      if (rep) lines.push('Your U.S. representative from ' + place.reps.from + ': ' + rep.name + ' (' + rep.party + ').');
      blocks.push({ key: 'district', lines, src: 'U.S. Census Bureau address service, current districts' +
        (rep ? '; ' + place.reps.source : ''), src_url: rep ? place.reps.source_url : undefined });
    }
    blocks.push({ key: 'senator' });
    return blocks;
  };

  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

  // The trauma explainer when this build used a state trauma list, else null (then the page shows no trauma line, no
  // trauma source and no trauma paragraph). A list was used when config/explainers.json has a "trauma" entry with
  // "levels" AND at least one hospital in the built data carries a trauma_level (the hospital build writes none when
  // no list was saved). sc: id -> hospital properties.
  HM.traumaExplainer = (ex, sc) => (ex && ex.levels && Object.values(sc || {}).some((h) => h && h.trauma_level) ? ex : null);

  // An emergency room's trauma level in plain words: trauma_level / trauma_pediatric come from the
  // state's published trauma center list; ex is config/explainers.json "trauma". A hospital the
  // list does not name is an emergency room that is not a designated trauma center. No ex, or not an ER: no lines.
  HM.traumaLines = (h, ex) => {
    if (!ex || !ex.levels || !h || h.er === false) return [];
    const lines = [h.trauma_level ? ex.levels[h.trauma_level] : ex.none];
    if (h.trauma_pediatric) lines.push(ex.pediatric[h.trauma_pediatric]);
    return lines.filter(Boolean);
  };

  HM.bandsLeak = (text) => {
    let t = String(text);
    // a band may open a sentence ("Under 10 minutes to ..."), so it is matched whatever its first letter's case
    for (const p of BANDS.concat(['over 30 minutes'])) t = t.replace(new RegExp(p, 'gi'), ' ');
    return t.match(/\d+(\.\d+)?\s*(more\s+)?minutes?/gi) || [];
  };

  // The funding chart's address for a hospital; '' when the state has no chart (links.json "sankey" empty), and then
  // no money link is drawn anywhere.
  HM.fundingLink = (p, links) => (!links.sankey ? '' : p.in_sankey && links.sankey_deep_link
    ? links.sankey + '?id=' + encodeURIComponent(p.id).replace('%3A', ':') : links.sankey);

  // The voting-district lookup page (links.json "district_lookup"); '' when the state has none, and then no link is drawn.
  HM.districtLink = (links) => (links && links.district_lookup) || '';

  // Margin as cents kept or lost on each dollar.
  HM.cents = (m) => {
    if (m == null) return 'not reported';
    const c = Math.round(Math.abs(m) * 100);
    if (c === 0) return 'about broke even';
    return (m < 0 ? 'lost ' : 'kept ') + c + (c === 1 ? ' cent' : ' cents');
  };

  HM.reliesLine = (n) => (n >= 1000 ? 'Nearest emergency room for about ' + num(Math.round(n / 1000) * 1000) + ' ' + STATE.demonym + '.'
    : n >= 1 ? 'Nearest emergency room for fewer than 1,000 ' + STATE.demonym + '.'
      : 'In the drive-time data, no one counted in the 2020 census has this as their nearest emergency room.');

  HM.moneyLine = (h) => ({
    lost_two_years: HM.lostLine(h),
    not_lost_two_years: 'Did not lose money overall two years running.',
    one_year_only: 'Only one year of its cost report is on file (year ending ' + h.fy_end + '), so two years cannot be compared.',
    no_report: 'No cost report on file.',
    // a campus with no Medicare number of its own: its money is in its owner's report
    shared_number: 'Its money and beds are reported to Medicare together with another hospital run by ' +
      (h.licensee || 'the same owner') + ', so they are not shown here.'
  })[h.money] || '';

  HM.marginLine = (h) => (h.money === 'no_report' || h.money === 'shared_number' ? '' : 'On patient care alone: ' + perDollar(h.operating_margin) +
    '. Counting all its income: ' + perDollar(h.total_margin) + '.');
  // "lost 5 cents on each dollar"; a broke-even or missing figure has no "on each dollar"
  const perDollar = (m) => HM.cents(m) + (m == null || Math.round(Math.abs(m) * 100) === 0 ? '' : ' on each dollar');

  // How full it runs: beds (CMS: "beds available for use by patients") and the yearly average share in use, from
  // the same cost report. The data field keeps its old name, staffed_beds.
  HM.bedsLine = (h) => (h.staffed_beds && h.occupancy_avg != null
    ? 'It has ' + num(h.staffed_beds) + ' beds; on an average day about ' + Math.round(h.occupancy_avg * 100) +
      ' in 100 were in use.'
    : '');

  // Where the people of the closed hospitals' neighborhoods would go next: one line per destination row that
  // whatif.js builds from a what-if result's dest list (biggest group first). Minutes mode adds the average extra drive; bands mode never names a single minute figure.
  HM.destLines = (routes, mode) => routes.slice().sort((a, b) => a.rank - b.rank).map((r) => {
    const who = 'about ' + num(r.people >= 1000 ? Math.round(r.people / 1000) * 1000 : r.people) + ' people';
    const to = r.to_name + ', ' + r.to_city;
    if (mode === 'minutes' && Math.round(r.added_min) > 0) {
      return to + ': ' + who + ', about ' + HM.mins(r.added_min) + ' farther on average (' + NOTRAFFIC + ').';
    }
    return to + ': ' + who + '.';
  });

  // ---- "What if hospitals closed?" ----
  // The banner shown whenever a closed set is on; HM.bannedIn ignores this one sentence.
  HM.WHATIF_BANNER = 'This shows what would change if these hospitals closed. It does not predict that they will.';
  HM.WHATIF_BANNED = ['will close', 'would close', 'is closing', 'going under', 'doomed'];
  HM.bannedIn = (text) => {
    const t = String(text || '').split(HM.WHATIF_BANNER).join(' ').toLowerCase();
    return HM.WHATIF_BANNED.filter((p) => t.includes(p));
  };
  const OVER30 = 30;

  // entries: [[door index, minutes], ...] nearest first; closed: a Set of door indexes. The first entry still open
  // ({i: its place in the list, 0 = nearest, door, min}), or null when every entry is closed.
  HM.firstOpen = (entries, closed) => {
    for (let i = 0; i < entries.length; i++) {
      if (!closed.has(entries[i][0])) return { i, door: entries[i][0], min: entries[i][1] };
    }
    return null;
  };

  // Data contract whatif_result. ranked: data/er_ranked.json; tracts: geoid -> {pop, lon, lat, ...};
  // closedIds: door ids. A closed id that is in no list changes nothing.
  HM.whatIf = (ranked, tracts, closedIds) => {
    const doors = ranked.doors;
    const index = {};
    doors.forEach((d, i) => { index[d] = i; });
    const closed = new Set(closedIds.filter((d) => d in index).map((d) => index[d]));
    const changed = {}, outTracts = [];
    let people = 0, pushed = 0, outPeople = 0;
    Object.keys(ranked.lists).forEach((g) => {
      const entries = ranked.lists[g];
      if (!entries.length || !closed.has(entries[0][0])) return;
      const pop = tracts[g].pop;
      const [was, wasMin] = entries[0];
      const nw = HM.firstOpen(entries, closed);
      people += pop;
      if (!nw) {
        outPeople += pop;
        outTracts.push(g);
        changed[g] = { to: null, min: null, was: doors[was], was_min: wasMin, depth: entries.length };
        if (wasMin <= OVER30) pushed += pop;
        return;
      }
      changed[g] = { to: doors[nw.door], min: nw.min, was: doors[was], was_min: wasMin, depth: nw.i };
      if (wasMin <= OVER30 && nw.min > OVER30) pushed += pop;
    });
    const answered = Object.keys(changed).filter((g) => changed[g].to != null);
    const wpop = answered.reduce((s, g) => s + tracts[g].pop, 0);
    const added = wpop ? Math.round(10 * answered.reduce((s, g) => s + tracts[g].pop * (changed[g].min - changed[g].was_min), 0) / wpop) / 10 : null;
    const far = answered.length ? Math.max(...answered.map((g) => changed[g].min)) : null;
    const groups = {};
    answered.forEach((g) => { (groups[changed[g].to] = groups[changed[g].to] || []).push(g); });
    const dest = Object.keys(groups).map((to) => {
      const gs = groups[to];
      const n = gs.reduce((s, g) => s + tracts[g].pop, 0);
      const row = { to, people: n, added_min: n ? Math.round(10 * gs.reduce((s, g) => s + tracts[g].pop * (changed[g].min - changed[g].was_min), 0) / n) / 10 : null };
      // only neighborhoods with a known inside point can start a line: a population center can fall outside its own
      // outline, so with no inside point (tract_inside.json missing) the line is left off; the card still lists it
      const starts = gs.filter((g) => tracts[g].in_lon != null);
      if (n && starts.length && gs.every((g) => tracts[g].lon != null)) {
        // the line starts inside the group: at the inside point (tract_inside.json, merged as in_lon/in_lat) of its
        // member neighborhood nearest the group's people-weighted middle. A middle alone can fall between
        // neighborhoods that sit apart, and a tract's population center can fall outside its own outline.
        const mlon = gs.reduce((s, g) => s + tracts[g].lon * tracts[g].pop, 0) / n;
        const mlat = gs.reduce((s, g) => s + tracts[g].lat * tracts[g].pop, 0) / n;
        const k = Math.cos(mlat * Math.PI / 180);
        const ptOf = (g) => [tracts[g].in_lon, tracts[g].in_lat];
        const at = starts.reduce((b, g) => {
          const [x, y] = ptOf(g);
          const d = ((x - mlon) * k) ** 2 + (y - mlat) ** 2;
          return d < b.d || (d === b.d && g < b.g) ? { g, d } : b;
        }, { g: null, d: Infinity }).g;
        [row.lon, row.lat] = ptOf(at);
        row.from_tract = at;
      }
      return row;
    }).sort((a, b) => b.people - a.people || (a.to < b.to ? -1 : a.to > b.to ? 1 : 0));
    return { closed: closedIds.slice().sort(), people, pushed, added_min: added, far_min: far, out_people: outPeople,
      out_tracts: outTracts.sort(), changed, dest };
  };

  // The result card's lines ("Page text": people, drive, over-30 and cannot-say lines).
  HM.whatIfLines = (r, mode) => {
    if (!r.people) return ['No one’s nearest emergency room changes.'];
    const lines = [num(r.people) + ' people would have a different nearest emergency room.'];
    if (r.added_min != null) {
      if (Math.round(r.added_min) === 0) {
        lines.push('For most of them the drive would be about the same: another emergency room is about as close.');
      } else if (mode === 'minutes') {
        lines.push('Their drive would be about ' + HM.mins(r.added_min) + ' longer on average, up to ' +
          HM.timeText(r.far_min, 'minutes') + ' for the farthest neighborhood (' + NOTRAFFIC + ').');
      } else {
        lines.push('Their drive would be longer; the farthest neighborhood would be ' + HM.timeText(r.far_min, 'bands') +
          ' away (' + NOTRAFFIC + ').');
      }
    }
    lines.push(r.pushed > 0 ? num(r.pushed) + ' more people would be over 30 minutes from an emergency room.'
      : 'No one new would end up over 30 minutes from an emergency room.');
    if (r.out_people > 0) {
      lines.push(num(r.out_people) + ' people live where every emergency room this map timed for them is closed in this ' +
        'what-if. The map cannot say how far their next one is. They are shown in dark grey.');
    }
    return lines;
  };

  // "$5.36 million", "$482,000", "$1.26 billion": three significant figures at most; under $1 million, to the
  // nearest thousand. The sign is the caller's to word.
  HM.money = (n) => {
    const a = Math.abs(Number(n));
    const k = Math.round(a / 1000) * 1000;
    if (k < 1e6) return '$' + num(k);
    const [v, w] = a >= 1e9 ? [a / 1e9, ' billion'] : [a / 1e6, ' million'];
    return '$' + String(Number(v.toPrecision(3))) + w;
  };

  // "2024-09-30" -> "September 30, 2024"
  const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
    'November', 'December'];
  HM.dateText = (d) => {
    const m = String(d || '').match(/^(\d{4})-(\d{2})-(\d{2})$/);
    return m ? MONTHS[Number(m[2]) - 1] + ' ' + Number(m[3]) + ', ' + m[1] : String(d || '');
  };

  // A scenario row against a share of its reported extra Medicaid payments taken away, on the same year's books.
  HM.strain = (h, share) => {
    if (!h.compared || h.net_income == null || h.extra_medicaid == null) return 'not_compared';
    if (h.net_income < 0) return 'below_before';
    return h.net_income - share * h.extra_medicaid < 0 ? 'falls_below' : 'stays_above';
  };
  HM.strainLine = (h, share) => {
    const who = h.name + ', ' + h.city + ': ';
    const yr = ' (ending ' + HM.dateText(h.fy_end) + ')';
    const s = HM.strain(h, share);
    if (s === 'not_compared') return who + 'not compared: ' + (h.why_not || 'its report has no figure for these payments') + '.';
    const loss = share * h.extra_medicaid;
    if (loss <= 0) {
      return who + 'its report shows it paid more in the hospital tax than it got back in these payments' + yr +
        ', so the cut takes nothing from it here.';
    }
    if (s === 'falls_below') {
      return who + 'would lose about ' + HM.money(loss) + ' a year. It had ' + HM.money(h.net_income) +
        ' left over in its last reported year' + yr + ', so it would fall below break-even.';
    }
    if (s === 'below_before') {
      return who + 'already lost ' + HM.money(h.net_income) + ' in its last reported year' + yr + '. It would lose about ' +
        HM.money(loss) + ' more.';
    }
    return who + 'would lose about ' + HM.money(loss) + ' a year and stay above break-even on its last reported year’s books' +
      yr + '.';
  };

  // The address block on the lookup card while a what-if is on. entries: the neighborhood's list (er_ranked.json);
  // closed: a Set of door indexes; doors: er_ranked.json doors; names: door id -> {name, city, state?}.
  HM.addressLine = (entries, closed, doors, names, mode) => {
    if (!entries || !entries.length || !closed.has(entries[0][0])) return ['In this what-if your nearest emergency room would not change.'];
    const nw = HM.firstOpen(entries, closed);
    if (!nw) {
      return ['In this what-if every emergency room this map timed for your neighborhood is closed. The map cannot say how far your next one is.'];
    }
    const a = names[doors[nw.door]] || { name: doors[nw.door], city: '' };
    const b = names[doors[entries[0][0]]] || { name: doors[entries[0][0]] };
    return ['In this what-if your nearest emergency room would be ' + placeName(a) + ': ' + HM.timeText(nw.min, mode) + ' ' +
      NOTRAFFIC + '. Today it is ' + b.name + ', ' + HM.timeText(entries[0][1], mode) + '.'];
  };

  // A finger tap near a dot: cands is a list of {x, y, i} (a dot's screen center, its index in the caller's list).
  // Returns the i of the candidate nearest (x, y) within reach px (ties to the earlier one), or null.
  HM.pickNearest = (cands, x, y, reach) => {
    if (!(reach > 0)) return null;
    let best = null, bd = reach * reach;
    cands.forEach((c) => {
      const d = (c.x - x) ** 2 + (c.y - y) ** 2;
      if (d < bd || (d === bd && best === null)) { bd = d; best = c.i; }
    });
    return best;
  };

  window.HM = HM;
})();

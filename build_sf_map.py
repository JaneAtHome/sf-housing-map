#!/usr/bin/env python3
"""
SF Housing Units Map Builder — Local CSV Edition
Reads San_Francisco_Land_Use.csv and generates a self-contained HTML map.

Features:
  - Address search with geocoding (Nominatim / OpenStreetMap)
  - Configurable radius (in feet or miles)
  - Housing unit count within radius

Usage:
    python3 build_sf_map.py

Output:
    sf_housing_map.html  — open in any browser (requires internet for tiles + geocoding)
"""

import csv
import json
import re
import sys
from pathlib import Path

csv.field_size_limit(10_000_000)  # geometry fields can be large

CSV_FILE = "San_Francisco_Land_Use.csv"


def parse_centroid(geom):
    """Average all vertices of a MULTIPOLYGON WKT string to get a centroid."""
    coords = re.findall(r'(-?\d+\.\d+)\s+(\d+\.\d+)', geom)
    if not coords:
        return None, None
    lngs = [float(c[0]) for c in coords]
    lats = [float(c[1]) for c in coords]
    return sum(lats) / len(lats), sum(lngs) / len(lngs)


def parse_csv(csv_path):
    parcels = []
    skipped = 0
    with open(csv_path, newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                units_raw = row.get('resunits', '0') or '0'
                units = int(units_raw.replace(',', ''))
            except ValueError:
                skipped += 1
                continue
            if units < 1:
                continue

            geom = row.get('the_geom', '')
            lat, lng = parse_centroid(geom)
            if lat is None:
                skipped += 1
                continue
            if not (37.6 < lat < 37.85) or not (-122.55 < lng < -122.3):
                skipped += 1
                continue

            from_st = row.get('from_st', '').strip()
            street = row.get('street', '').strip()
            st_type = row.get('st_type', '').strip()
            if from_st:
                address = f"{from_st} {street} {st_type}".strip()
            else:
                address = f"{street} {st_type}".strip()

            parcels.append({
                "lat": round(lat, 6),
                "lng": round(lng, 6),
                "u": units,
                "a": address,
                "l": row.get('landuse', '').strip(),
            })
    return parcels, skipped


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>SF Housing Units Map</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css"/>
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<style>
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { height: 100%; font-family: system-ui, sans-serif; background: #111; overflow: hidden; }
#app { display: flex; flex-direction: column; height: 100vh; }

/* ── header ── */
header {
  background: #111; color: #f5f2eb;
  padding: 10px 16px;
  display: flex; align-items: center; gap: 12px; flex-shrink: 0;
  border-bottom: 2px solid #e84c1e; flex-wrap: wrap;
}
header h1 { font-size: 12px; font-weight: 800; letter-spacing: 0.1em; text-transform: uppercase; font-family: monospace; white-space: nowrap; }
header h1 span { color: #e84c1e; }

/* ── search form ── */
#search-form { display: flex; align-items: center; gap: 6px; flex: 1; min-width: 280px; }
#addr-input {
  flex: 1; font-size: 12px; font-family: monospace;
  padding: 5px 9px; background: #1e1e1e; color: #f5f2eb;
  border: 1.5px solid rgba(255,255,255,0.25); outline: none;
  min-width: 0;
}
#addr-input:focus { border-color: #e84c1e; }
#addr-input::placeholder { color: #666; }

#radius-wrap { display: flex; align-items: center; gap: 4px; white-space: nowrap; }
#radius-input {
  width: 60px; font-size: 12px; font-family: monospace;
  padding: 5px 6px; background: #1e1e1e; color: #f5f2eb;
  border: 1.5px solid rgba(255,255,255,0.25); outline: none; text-align: right;
}
#radius-input:focus { border-color: #e84c1e; }
#unit-select {
  font-size: 11px; font-family: monospace; font-weight: 700;
  padding: 5px 4px; background: #1e1e1e; color: #f5f2eb;
  border: 1.5px solid rgba(255,255,255,0.25); outline: none; cursor: pointer;
}
#unit-select:focus { border-color: #e84c1e; }
.lbl { font-size: 10px; font-family: monospace; color: #888; text-transform: uppercase; letter-spacing: 0.05em; }

.btn {
  font-size: 11px; font-weight: 700; font-family: monospace; letter-spacing: 0.05em;
  text-transform: uppercase; border: 1.5px solid rgba(255,255,255,0.3);
  background: transparent; color: #f5f2eb; padding: 5px 11px; cursor: pointer;
  transition: all 0.15s; white-space: nowrap;
}
.btn:hover { background: #f5f2eb; color: #111; }
.btn.go { border-color: #e84c1e; color: #e84c1e; }
.btn.go:hover { background: #e84c1e; color: white; }

/* ── map ── */
#map-wrap { flex: 1; position: relative; }
#map { width: 100%; height: 100%; }

/* ── side panel ── */
#panel {
  position: absolute; top: 12px; right: 12px; width: 230px;
  background: rgba(245,242,235,0.97); border: 1.5px solid #d4cfc4;
  box-shadow: 4px 4px 0 rgba(0,0,0,0.25); z-index: 500;
}
.ph { background: #111; color: #f5f2eb; padding: 7px 10px; font-size: 9px; letter-spacing: 0.1em; text-transform: uppercase; font-weight: 800; font-family: monospace; }
.pb { padding: 10px; }
.sr { display: flex; justify-content: space-between; align-items: baseline; padding: 5px 0; border-bottom: 1px solid #e0dbd0; font-size: 12px; }
.sr:last-child { border-bottom: none; }
.sl { color: #8a8070; font-size: 10px; }
.sv { font-family: monospace; font-weight: 800; font-size: 15px; }
.sv.big { font-size: 24px; color: #e84c1e; }
.divider { height: 2px; background: #e84c1e; margin: 6px 0; }

/* ── legend ── */
#legend {
  position: absolute; bottom: 20px; left: 12px;
  background: rgba(245,242,235,0.97); border: 1.5px solid #d4cfc4;
  box-shadow: 4px 4px 0 rgba(0,0,0,0.25); z-index: 500;
}
.lh { background: #111; color: #f5f2eb; padding: 5px 10px; font-size: 9px; letter-spacing: 0.1em; text-transform: uppercase; font-weight: 800; font-family: monospace; }
.lb { padding: 8px 10px; }
.li { display: flex; align-items: center; gap: 7px; padding: 2px 0; font-size: 11px; color: #555; }
.dot { width: 11px; height: 11px; border-radius: 50%; flex-shrink: 0; }

/* ── toast ── */
#tip {
  position: absolute; bottom: 20px; left: 50%; transform: translateX(-50%);
  background: #111; color: #f5f2eb; padding: 7px 14px;
  font-family: monospace; font-size: 10px; z-index: 500; pointer-events: none;
  opacity: 0; transition: opacity 0.3s; white-space: nowrap; border-bottom: 2px solid #e84c1e;
}
#tip.show { opacity: 1; }

/* ── autocomplete ── */
#suggestions {
  position: absolute; top: 100%; left: 0; right: 0;
  background: #1e1e1e; border: 1.5px solid #e84c1e; border-top: none;
  z-index: 9999; max-height: 200px; overflow-y: auto; display: none;
}
#addr-wrap { position: relative; flex: 1; min-width: 0; }
.sug-item {
  padding: 6px 9px; font-size: 11px; font-family: monospace; color: #ccc;
  cursor: pointer; border-bottom: 1px solid #2a2a2a;
}
.sug-item:hover { background: #2a2a2a; color: #f5f2eb; }
</style>
</head>
<body>
<div id="app">
  <header>
    <h1>SF <span>Housing</span> Units &mdash; {total_parcels:,} parcels &middot; {total_units:,} units</h1>
    <form id="search-form" onsubmit="doSearch(event)">
      <div id="addr-wrap">
        <input id="addr-input" type="text" placeholder="Search SF address…" autocomplete="off" oninput="onAddrInput()" onblur="hideSugDelay()"/>
        <div id="suggestions"></div>
      </div>
      <span class="lbl">within</span>
      <input id="radius-input" type="number" value="300" min="1" max="99999"/>
      <select id="unit-select">
        <option value="ft">ft</option>
        <option value="mi">mi</option>
        <option value="m">m</option>
        <option value="km">km</option>
      </select>
      <button class="btn go" type="submit">Search</button>
      <button class="btn" type="button" id="btn-clear" onclick="clearSel()" style="display:none">&#x2715; Clear</button>
    </form>
  </header>
  <div id="map-wrap">
    <div id="map"></div>
    <div id="panel">
      <div class="ph" id="ph-title">City Overview</div>
      <div class="pb">
        <div class="sr"><span class="sl">Parcels loaded</span><span class="sv">{total_parcels:,}</span></div>
        <div class="sr"><span class="sl">Total housing units</span><span class="sv">{total_units:,}</span></div>
        <div id="sel-block" style="display:none">
          <div class="divider"></div>
          <div class="sr"><span class="sl">Address</span><span class="sv" id="s-addr" style="font-size:10px;text-align:right;max-width:140px;word-break:break-word"></span></div>
          <div class="sr"><span class="sl">Radius</span><span class="sv" id="s-rad" style="font-size:12px"></span></div>
          <div class="sr"><span class="sl">Parcels in area</span><span class="sv" id="s-sp">0</span></div>
          <div class="sr"><span class="sl">Housing units</span><span class="sv big" id="s-su">0</span></div>
          <div class="sr"><span class="sl">Avg units / parcel</span><span class="sv" id="s-sa">0</span></div>
        </div>
      </div>
    </div>
    <div id="legend">
      <div class="lh">Units per parcel</div>
      <div class="lb">
        <div class="li"><div class="dot" style="background:#4ade80"></div>1 unit (single family)</div>
        <div class="li"><div class="dot" style="background:#facc15"></div>2&ndash;4 units</div>
        <div class="li"><div class="dot" style="background:#fb923c"></div>5&ndash;19 units</div>
        <div class="li"><div class="dot" style="background:#e84c1e"></div>20&ndash;99 units</div>
        <div class="li"><div class="dot" style="background:#7c3aed"></div>100+ units</div>
      </div>
    </div>
    <div id="tip"></div>
  </div>
</div>
<script>
const PARCELS = PARCELS_JSON_PLACEHOLDER;

let map, markersLayer, radiusCircle = null, pinMarker = null;
let suggestTimer = null, hideSugTimer = null;
let lastLatLng = null; // cached geocode result for radius-only re-runs

// ── unit conversion to metres ──
function toMetres(val, unit) {
  if (unit === 'ft') return val * 0.3048;
  if (unit === 'mi') return val * 1609.344;
  if (unit === 'km') return val * 1000;
  return val; // metres
}

function dotC(u) {
  if (u === 1) return '#4ade80';
  if (u <= 4)  return '#facc15';
  if (u <= 19) return '#fb923c';
  if (u <= 99) return '#e84c1e';
  return '#7c3aed';
}
function dotR(u) {
  if (u === 1) return 3; if (u <= 4) return 4;
  if (u <= 19) return 5; if (u <= 99) return 7; return 10;
}

function init() {
  map = L.map('map', { center: [37.758, -122.435], zoom: 13 });
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '&copy; OpenStreetMap contributors', maxZoom: 19
  }).addTo(map);
  markersLayer = L.layerGroup().addTo(map);

  PARCELS.forEach(p => {
    L.circleMarker([p.lat, p.lng], {
      radius: dotR(p.u), fillColor: dotC(p.u),
      color: 'rgba(0,0,0,0.15)', weight: 0.5, fillOpacity: 0.88
    }).bindPopup(
      `<div style="font-family:monospace;font-size:12px;line-height:1.8">
        <b style="font-size:13px">${p.a || 'Unknown address'}, San Francisco</b><br>
        <span style="color:#e84c1e;font-size:18px;font-weight:800">${p.u}</span> unit${p.u !== 1 ? 's' : ''}<br>
        <span style="color:#888;font-size:11px">${p.l}</span>
      </div>`
    ).addTo(markersLayer);
  });
}

// ── autocomplete ──
async function onAddrInput() {
  clearTimeout(suggestTimer);
  const q = document.getElementById('addr-input').value.trim();
  if (q.length < 3) { hideSug(); return; }
  suggestTimer = setTimeout(() => fetchSuggestions(q), 300);
}

async function fetchSuggestions(q) {
  try {
    const url = `https://nominatim.openstreetmap.org/search?q=${encodeURIComponent(q + ', San Francisco, CA')}&format=json&limit=5&addressdetails=1&bounded=1&viewbox=-122.527,37.708,-122.349,37.833`;
    const resp = await fetch(url, { headers: { 'Accept-Language': 'en' } });
    const results = await resp.json();
    const box = document.getElementById('suggestions');
    if (!results.length) { hideSug(); return; }
    box.innerHTML = '';
    results.forEach(r => {
      const el = document.createElement('div');
      el.className = 'sug-item';
      el.textContent = r.display_name;
      el.onmousedown = () => {
        document.getElementById('addr-input').value = r.display_name;
        hideSug();
        applyResult(r);
      };
      box.appendChild(el);
    });
    box.style.display = 'block';
  } catch(e) { hideSug(); }
}

function hideSug() {
  document.getElementById('suggestions').style.display = 'none';
}
function hideSugDelay() {
  hideSugTimer = setTimeout(hideSug, 150);
}

// ── main search ──
function doSearch(event) {
  event.preventDefault(); // always block native form navigation
  const q = document.getElementById('addr-input').value.trim();
  if (!q) return;
  hideSug();

  // If the address hasn't changed, just reapply with the new radius
  if (lastLatLng && document.getElementById('addr-input').dataset.geocoded === q) {
    applyLatLng(lastLatLng, q);
    return;
  }

  showTip('Geocoding address\u2026', 0);
  const url = `https://nominatim.openstreetmap.org/search?q=${encodeURIComponent(q + ', San Francisco, CA')}&format=json&limit=1&bounded=1&viewbox=-122.527,37.708,-122.349,37.833`;
  fetch(url, { headers: { 'Accept-Language': 'en' } })
    .then(r => r.json())
    .then(results => {
      if (!results.length) {
        showTip('Address not found. Try a more specific SF address.', 4000);
        return;
      }
      const r = results[0];
      const latlng = L.latLng(parseFloat(r.lat), parseFloat(r.lon));
      // Cache the result and tag the input so radius-only changes skip geocoding
      lastLatLng = latlng;
      document.getElementById('addr-input').dataset.geocoded = q;
      applyLatLng(latlng, r.display_name);
    })
    .catch(() => showTip('Geocoding error \u2014 check your internet connection.', 4000));
}

function applyResult(r) {
  const latlng = L.latLng(parseFloat(r.lat), parseFloat(r.lon));
  lastLatLng = latlng;
  document.getElementById('addr-input').dataset.geocoded = r.display_name;
  applyLatLng(latlng, r.display_name);
}

function applyLatLng(latlng, displayName) {
  const val  = parseFloat(document.getElementById('radius-input').value) || 300;
  const unit = document.getElementById('unit-select').value;
  const R    = toMetres(val, unit);

  if (radiusCircle) map.removeLayer(radiusCircle);
  if (pinMarker)    map.removeLayer(pinMarker);

  radiusCircle = L.circle(latlng, {
    radius: R, color: '#e84c1e', fillColor: '#e84c1e',
    fillOpacity: 0.07, weight: 2, dashArray: '6,4'
  }).addTo(map);

  pinMarker = L.marker(latlng, {
    icon: L.divIcon({
      className: '',
      html: '<div style="width:14px;height:14px;background:#e84c1e;border:2px solid white;border-radius:50%;box-shadow:0 0 4px rgba(0,0,0,0.5)"></div>',
      iconSize: [14, 14], iconAnchor: [7, 7]
    })
  }).addTo(map);

  map.fitBounds(radiusCircle.getBounds(), { padding: [40, 40] });

  const inside = PARCELS.filter(p => map.distance(latlng, L.latLng(p.lat, p.lng)) <= R);
  const units  = inside.reduce((s, p) => s + p.u, 0);

  const label = displayName.split(',').slice(0, 2).join(',');
  const radLabel = `${val.toLocaleString()} ${unit}`;

  document.getElementById('ph-title').textContent = 'Radius Search';
  document.getElementById('s-addr').textContent = label;
  document.getElementById('s-rad').textContent  = radLabel;
  document.getElementById('s-sp').textContent   = inside.length.toLocaleString();
  document.getElementById('s-su').textContent   = units.toLocaleString();
  document.getElementById('s-sa').textContent   = inside.length > 0 ? (units / inside.length).toFixed(1) : '0';
  document.getElementById('sel-block').style.display = '';
  document.getElementById('btn-clear').style.display = '';

  hideTip();
  showTip(`${inside.length.toLocaleString()} parcels \u00b7 ${units.toLocaleString()} units within ${radLabel}`, 5000);
}

function clearSel() {
  if (radiusCircle) { map.removeLayer(radiusCircle); radiusCircle = null; }
  if (pinMarker)    { map.removeLayer(pinMarker);    pinMarker    = null; }
  lastLatLng = null;
  delete document.getElementById('addr-input').dataset.geocoded;
  document.getElementById('sel-block').style.display = 'none';
  document.getElementById('btn-clear').style.display = 'none';
  document.getElementById('ph-title').textContent = 'City Overview';
  // intentionally leave the address input text so the user can refine it
  hideTip();
  map.setView([37.758, -122.435], 13);
}

let tipT;
function showTip(msg, dur = 4000) {
  clearTimeout(tipT);
  const el = document.getElementById('tip');
  el.textContent = msg; el.classList.add('show');
  if (dur > 0) tipT = setTimeout(() => el.classList.remove('show'), dur);
}
function hideTip() { clearTimeout(tipT); document.getElementById('tip').classList.remove('show'); }

window.addEventListener('load', init);
</script>
</body>
</html>
"""


def build_html(parcels):
    total_units = sum(p["u"] for p in parcels)
    parcels_json = json.dumps(parcels, separators=(',', ':'))
    html = HTML_TEMPLATE
    html = html.replace('{total_parcels}', f'{len(parcels):,}')
    html = html.replace('{total_units}', f'{total_units:,}')
    html = html.replace('PARCELS_JSON_PLACEHOLDER', parcels_json)
    return html


if __name__ == "__main__":
    csv_path = Path(CSV_FILE)
    if not csv_path.exists():
        print(f"ERROR: {CSV_FILE} not found in {Path.cwd()}")
        sys.exit(1)

    print("SF Housing Units Map Builder")
    print("=" * 40)
    print(f"Reading {CSV_FILE}…")
    parcels, skipped = parse_csv(csv_path)
    total_units = sum(p["u"] for p in parcels)
    print(f"  Residential parcels : {len(parcels):,}")
    print(f"  Total housing units : {total_units:,}")
    print(f"  Skipped rows        : {skipped:,}")

    print("Building HTML…")
    html = build_html(parcels)
    out = Path("sf_housing_map.html")
    out.write_text(html, encoding="utf-8")
    size_mb = len(html.encode()) / 1_000_000
    print(f"\nDone! → {out}  ({size_mb:.1f} MB)")
    print("Open sf_housing_map.html in your browser.")
    print("(Internet required for map tiles and address geocoding.)")

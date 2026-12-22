#!/usr/bin/perl

# GBPPR 3D Microwave Radio Path Analysis
#
# Optional: free token from https://ion.cesium.com/ for 3D terrain + OSM 3D Buildings

use strict;
use warnings;
use File::Basename qw(dirname basename);
use Cwd qw(abs_path);

sub url_decode {
    my ($s) = @_;
    $s //= '';
    $s =~ tr/+/ /;
    $s =~ s/%([0-9A-Fa-f]{2})/chr(hex($1))/eg;
    return $s;
}

sub url_encode {
    my ($s) = @_;
    $s =~ s/([^A-Za-z0-9_.~\/-])/sprintf("%%%02X", ord($1))/eg;
    return $s;
}

sub fetch_https_bytes {
    my ($url) = @_;
    if (eval { require HTTP::Tiny; require IO::Socket::SSL; 1 }) {
        my $res = HTTP::Tiny->new(timeout => 15)->get($url);
        return ($res->{success}, $res->{content}) if $res->{success};
    }
    if (open my $cfh, '-|', 'curl', '-fsSL', '--max-time', '15', $url) {
        binmode $cfh;
        local $/;
        my $data = <$cfh>;
        close $cfh;
        return ($? == 0 && defined $data, $data);
    }
    return (0, undef);
}

my %params;
for my $pair (split /&/, ($ENV{QUERY_STRING} // '')) {
    my ($k, $v) = split /=/, $pair, 2;
    $params{url_decode($k)} = url_decode($v);
}

# Server-side proxy for ONE NLCD 2021 PNG covering the path bounding box (avoids browser CORS)
if ($params{nlcd_corridor}) {
    my $bbox = $params{bbox} // '';
    if ($bbox !~ m{^([+-]?\d+(?:\.\d+)?),([+-]?\d+(?:\.\d+)?),([+-]?\d+(?:\.\d+)?),([+-]?\d+(?:\.\d+)?)$}) {
        print "Status: 400 Bad Request\r\nContent-Type: text/plain\r\n\r\nInvalid bbox.\n";
        exit;
    }
    my ($min_lon, $min_lat, $max_lon, $max_lat) = ($1, $2, $3, $4);
    if ($min_lon >= $max_lon || $min_lat >= $max_lat) {
        print "Status: 400 Bad Request\r\nContent-Type: text/plain\r\n\r\nInvalid bbox bounds.\n";
        exit;
    }

    my $wms_url = "https://www.mrlc.gov/geoserver/mrlc_display/NLCD_2021_Land_Cover_L48/wms"
        . "?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap"
        . "&LAYERS=NLCD_2021_Land_Cover_L48&STYLES="
        . "&SRS=EPSG:4326&BBOX=$min_lon,$min_lat,$max_lon,$max_lat"
        . "&WIDTH=256&HEIGHT=256&FORMAT=image/png";

    my ($ok, $png) = fetch_https_bytes($wms_url);
    if (!$ok || !$png || substr($png, 0, 8) ne "\x89PNG\r\n\x1a\n") {
        print "Status: 502 Bad Gateway\r\nContent-Type: text/plain\r\n\r\nFailed to fetch NLCD data from mrlc.gov.\n";
        exit;
    }

    print "Content-Type: image/png\r\nCache-Control: max-age=3600\r\n\r\n";
    binmode STDOUT;
    print $png;
    exit;
}

my $kml = $params{kml} // '';
$kml =~ s{^/+}{};
$kml =~ s{^cgi-bin/}{};

if ($kml !~ m{^tmp/[A-Za-z0-9_./-]+\.kml$} || $kml =~ m{\.\.}) {
    print "Status: 400 Bad Request\r\nContent-Type: text/plain\r\n\r\nInvalid KML path.\n";
    exit;
}

my $script_dir = dirname(abs_path($0));
my $disk_path;
for my $base ($script_dir, '/www/cgi-bin', '/var/www/html/cgi-bin') {
    if (-f "$base/$kml") {
        $disk_path = "$base/$kml";
        last;
    }
}

if (!$disk_path) {
    print "Status: 404 Not Found\r\nContent-Type: text/plain\r\n\r\nKML file not found: $kml\n";
    exit;
}

if ($params{raw} || $params{download}) {
    open my $fh, '<:raw', $disk_path or do {
        print "Status: 500 Internal Server Error\r\nContent-Type: text/plain\r\n\r\nCannot open KML.\n";
        exit;
    };
    my $fname = basename($disk_path);
    print "Content-Type: application/vnd.google-earth.kml+xml\r\n";
    print "Content-Disposition: attachment; filename=\"$fname\"\r\n" if $params{download};
    print "\r\n";
    local $/;
    print <$fh>;
    close $fh;
    exit;
}

# Optional: free token from https://ion.cesium.com/ for Cesium World Terrain + OSM 3D Buildings.
# Leave empty "" to use public Esri 3D Terrain + Esri Satellite Imagery (no token required).
#my $ION_TOKEN = "";
my $ION_TOKEN = "eyJhbGciOiJIUzI1NiIsInR5c.....";

my $enc_kml = url_encode($kml);
my $raw_url = "/cgi-bin/view3d.cgi?kml=$enc_kml&raw=1";
my $fname   = basename($disk_path);

for ($raw_url, $fname, $ION_TOKEN) {
    s/\\/\\\\/g;
    s/"/\\"/g;
}

print "Content-Type: text/html; charset=UTF-8\r\n\r\n";
print <<"CFG";
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>GBPPR 3D Microwave Radio Path Analysis</title>
  <script>
    window.VIEW3D_CONFIG = {
      rawUrl: "$raw_url",
      fileName: "$fname",
      ionToken: "$ION_TOKEN"
    };
  </script>
CFG

print <<'HTML';
  <script src="https://cesium.com/downloads/cesiumjs/releases/1.148.1/Build/Cesium/Cesium.js"></script>
  <link href="https://cesium.com/downloads/cesiumjs/releases/1.148.1/Build/Cesium/Widgets/widgets.css" rel="stylesheet">
  <style>
    html, body, #cesiumContainer { width: 100%; height: 100%; margin: 0; padding: 0; overflow: hidden; }
    #panel {
      position: absolute; top: 10px; left: 10px; z-index: 10;
      background: rgba(24, 24, 28, 0.92); color: #f0f0f0; padding: 10px 12px;
      border-radius: 8px; font: 13px/1.4 sans-serif; width: 270px;
      max-height: calc(100vh - 24px); overflow-y: auto;
      box-shadow: 0 2px 10px rgba(0,0,0,0.45);
    }
    #panel h3 { margin: 0 0 4px 0; font-size: 14px; }
    #pathDist { font-size: 12px; color: #8ab4f8; margin-bottom: 8px; }
    .row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; gap: 6px; }
    .row label { font-size: 12px; color: #ccc; }
    .row input[type="number"], .row select {
      width: 88px; padding: 3px 6px; border-radius: 4px; border: 1px solid #555;
      background: #1e1e24; color: #fff; font-size: 12px; text-align: right;
    }
    .row select { text-align: left; width: 102px; }
    .row input[type="range"] { width: 105px; }
    .ground-note { font-size: 11px; color: #9aa0a6; margin: -3px 0 6px 0; text-align: right; }
    .divider { border-top: 1px solid #3c4043; margin: 8px 0; }
    .check-row { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #ddd; margin-bottom: 5px; cursor: pointer; }
    .check-row.disabled { color: #777; cursor: default; }
    #clutterStatus { font-size: 11px; color: #9aa0a6; margin: -2px 0 6px 20px; }
    #clutterToggle {
      background: none; border: 0; color: #8ab4f8; font-size: 12px; padding: 2px 0;
      cursor: pointer; text-align: left; width: 100%;
    }
    #clutterToggle:hover { text-decoration: underline; }
    #clutterMenu {
      display: none; margin-top: 6px; padding: 6px 8px;
      background: rgba(255,255,255,0.04); border-radius: 6px; border: 1px solid #3c4043;
    }
    .clutter-item { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; gap: 6px; }
    .clutter-item label { font-size: 11px; color: #ccc; display: flex; align-items: center; gap: 5px; }
    .swatch { width: 10px; height: 10px; border-radius: 2px; display: inline-block; border: 1px solid rgba(255,255,255,0.3); }
    .clutter-item input {
      width: 58px; padding: 2px 4px; border-radius: 4px; border: 1px solid #555;
      background: #1e1e24; color: #fff; font-size: 11px; text-align: right;
    }
    .btns { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
    .btns button {
      flex: 1 1 auto; background: #2b7de9; color: #fff; border: 0; padding: 6px 8px;
      border-radius: 4px; cursor: pointer; font-size: 12px;
    }
    .btns button:hover { background: #1f66c4; }
    .btns button.secondary { background: #3c4043; }
    .btns button.secondary:hover { background: #52575b; }

    /* 2D Elevation & Fresnel Profile Overlay */
    #profileBox {
      position: absolute; left: 304px; right: 12px; bottom: 12px; height: 185px; z-index: 10;
      background: rgba(20, 22, 27, 0.90); color: #f0f0f0;
      border-radius: 8px; border: 1px solid #3c4043;
      box-shadow: 0 2px 12px rgba(0,0,0,0.55);
      display: flex; flex-direction: column; overflow: hidden;
      font: 12px/1.3 sans-serif;
    }
    #profileBox.collapsed { height: auto; left: auto; width: auto; }
    #profileHeader {
      display: flex; justify-content: space-between; align-items: center; gap: 10px;
      padding: 5px 10px; background: rgba(255,255,255,0.04); border-bottom: 1px solid #3c4043;
    }
    #profileBox.collapsed #profileHeader { border-bottom: 0; }
    #profileTitle { font-weight: bold; font-size: 12px; color: #e8eaed; }
    #profileClearance { font-size: 11px; padding: 1px 7px; border-radius: 10px; font-weight: 600; }
    #profileClearance.clear { background: rgba(52, 168, 83, 0.22); color: #81c995; }
    #profileClearance.blocked { background: rgba(234, 67, 53, 0.25); color: #f28b82; }
    #profileHideBtn {
      background: #3c4043; color: #fff; border: 0; border-radius: 4px;
      padding: 2px 8px; font-size: 11px; cursor: pointer;
    }
    #profileHideBtn:hover { background: #52575b; }
    #profileWrap { position: relative; flex: 1 1 auto; width: 100%; height: 100%; }
    #profileBox.collapsed #profileWrap { display: none; }
    #profileCanvas { width: 100%; height: 100%; display: block; cursor: crosshair; }
    #profileTip {
      display: none; position: absolute; top: 6px; right: 10px; pointer-events: none;
      background: rgba(15, 16, 20, 0.88); border: 1px solid #555; border-radius: 4px;
      padding: 4px 8px; font-size: 11px; color: #eee; white-space: nowrap;
    }
    @media (max-width: 780px) {
      #panel { max-height: calc(100vh - 205px); }
      #profileBox { left: 10px; height: 165px; }
    }
  </style>
</head>
<body>
  <div id="panel">
    <h3>GBPPR 3D Microwave Radio Path Analysis</h3>
    <div id="pathDist">Path: loading...</div>

    <div class="row">
      <label for="unitsSel">Units</label>
      <select id="unitsSel">
        <option value="feet" selected>Feet (ft)</option>
        <option value="meters">Meters (m)</option>
      </select>
    </div>

    <div class="row">
      <label for="txAglInput">TX Height (AGL)</label>
      <input id="txAglInput" type="number" step="0.1" min="0">
    </div>
    <div class="ground-note" id="txGroundNote"></div>

    <div class="row">
      <label for="rxAglInput">RX Height (AGL)</label>
      <input id="rxAglInput" type="number" step="0.1" min="0">
    </div>
    <div class="ground-note" id="rxGroundNote"></div>

    <div class="row">
      <label for="freqInput">Freq (MHz)</label>
      <input id="freqInput" type="number" step="0.1" min="1">
    </div>

    <div class="row">
      <label for="fzInput">Fresnel (%)</label>
	  <select id="fzInput"></select>
    </div>

    <div class="divider"></div>

    <label class="check-row">
      <input type="checkbox" id="clutter3dChk">
      <span>3D Clutter Objects (NLCD)</span>
    </label>
    <div id="clutterStatus"></div>

    <button id="clutterToggle" type="button">Edit Clutter Heights ▸</button>
    <div id="clutterMenu">
      <div id="clutterInputs"></div>
      <div class="btns" style="margin-top:6px;">
        <button id="applyClutterBtn" type="button">Update Clutter</button>
      </div>
    </div>

    <label class="check-row" style="margin-top:6px;">
      <input type="checkbox" id="clipGlobeChk" checked>
      <span>Clip Map to Path Area (Fast)</span>
    </label>

    <label class="check-row">
      <input type="checkbox" id="nlcdChk">
      <span>NLCD 2021 Map Overlay</span>
    </label>
    <div class="row" id="nlcdAlphaRow" style="display:none;">
      <label for="nlcdAlpha">Overlay Opacity</label>
      <input id="nlcdAlpha" type="range" min="0.1" max="1.0" step="0.05" value="0.55">
    </div>

    <label class="check-row" id="bldgLabel">
      <input type="checkbox" id="bldgChk">
      <span id="bldgText">3D Buildings (OSM)</span>
    </label>

    <div class="btns">
      <button id="applyBtn" type="button">Apply</button>
      <button id="zoomBtn" type="button" class="secondary">Reset View</button>
      <button id="dlBtn" type="button" class="secondary">Download KML</button>
      <button id="shotBtn" type="button" class="secondary">Save JPEG</button>
    </div>
  </div>

  <div id="profileBox">
    <div id="profileHeader">
      <div style="display:flex;align-items:center;gap:8px;">
        <span id="profileTitle">2D Elevation &amp; Fresnel Profile (k=4/3)</span>
        <span id="profileClearance" class="clear">Sampling terrain...</span>
      </div>
      <button id="profileHideBtn" type="button">Hide ▾</button>
    </div>
    <div id="profileWrap">
      <canvas id="profileCanvas"></canvas>
      <div id="profileTip"></div>
    </div>
  </div>

  <div id="cesiumContainer"></div>

  <script>
    (async function () {
      const cfg = window.VIEW3D_CONFIG;
      const R_EARTH = 6371000.0;
      const C_MPS = 299792458.0;
      const FT_TO_M = 0.3048;
      const M_TO_MI = 1 / 1609.344;
      const K_FACTOR = 4.0 / 3.0;
      const STEPS = 200;
      const PROF_STEPS = 120;

      // Official USGS NLCD 2021 RGB palette & default clutter heights (in feet)
      const NLCD_CLASSES = [
        { code: 11, name: "Open Water",       rgb: [70, 107, 159],  type: "none",     defFt: 0,  editable: false },
        { code: 12, name: "Ice / Snow",       rgb: [209, 222, 248], type: "none",     defFt: 0,  editable: false },
        { code: 21, name: "Dev. Open Space",  rgb: [222, 197, 197], type: "building", defFt: 15, editable: true },
        { code: 22, name: "Dev. Low Int.",    rgb: [217, 146, 130], type: "building", defFt: 25, editable: true },
        { code: 23, name: "Dev. Med Int.",    rgb: [235, 0, 0],     type: "building", defFt: 35, editable: true },
        { code: 24, name: "Dev. High Int.",   rgb: [171, 0, 0],     type: "building", defFt: 60, editable: true },
        { code: 31, name: "Barren Land",      rgb: [179, 172, 159], type: "none",     defFt: 0,  editable: false },
        { code: 41, name: "Deciduous Forest", rgb: [104, 171, 95],  type: "tree",     defFt: 60, editable: true },
        { code: 42, name: "Evergreen Forest", rgb: [28, 95, 44],    type: "tree",     defFt: 65, editable: true },
        { code: 43, name: "Mixed Forest",     rgb: [181, 197, 143], type: "tree",     defFt: 60, editable: true },
        { code: 52, name: "Shrub / Scrub",    rgb: [204, 184, 121], type: "tree",     defFt: 10, editable: true },
        { code: 71, name: "Grassland",        rgb: [223, 223, 194], type: "none",     defFt: 0,  editable: false },
        { code: 81, name: "Pasture / Hay",    rgb: [220, 217, 57],  type: "none",     defFt: 0,  editable: false },
        { code: 82, name: "Cultivated Crops", rgb: [171, 108, 40],  type: "tree",     defFt: 6,  editable: true },
        { code: 90, name: "Woody Wetlands",   rgb: [184, 217, 235], type: "tree",     defFt: 45, editable: true },
        { code: 95, name: "Herb. Wetlands",   rgb: [108, 159, 184], type: "none",     defFt: 0,  editable: false }
      ];

      const toRad = d => d * Math.PI / 180;
      const toDeg = r => r * 180 / Math.PI;

      function haversineDistM(lat1, lon1, lat2, lon2) {
        const p1 = toRad(lat1), p2 = toRad(lat2);
        const dp = toRad(lat2 - lat1), dl = toRad(lon2 - lon1);
        const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
        return 2 * R_EARTH * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
      }

      function interpolateGC(lat1, lon1, lat2, lon2, f) {
        const p1 = toRad(lat1), l1 = toRad(lon1);
        const p2 = toRad(lat2), l2 = toRad(lon2);
        const d = 2 * Math.asin(Math.sqrt(
          Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin((l2 - l1) / 2) ** 2
        ));
        if (d === 0) return [lat1, lon1];
        const A = Math.sin((1 - f) * d) / Math.sin(d);
        const B = Math.sin(f * d) / Math.sin(d);
        const x = A * Math.cos(p1) * Math.cos(l1) + B * Math.cos(p2) * Math.cos(l2);
        const y = A * Math.cos(p1) * Math.sin(l1) + B * Math.cos(p2) * Math.sin(l2);
        const z = A * Math.sin(p1) + B * Math.sin(p2);
        return [toDeg(Math.atan2(z, Math.sqrt(x * x + y * y))), toDeg(Math.atan2(y, x))];
      }

      function initialBearingRad(lat1, lon1, lat2, lon2) {
        const p1 = toRad(lat1), p2 = toRad(lat2), dl = toRad(lon2 - lon1);
        return Math.atan2(Math.sin(dl) * Math.cos(p2),
          Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl));
      }

      function offsetPoint(lat, lon, brgRad, distM) {
        const p1 = toRad(lat), l1 = toRad(lon), ad = distM / R_EARTH;
        const p2 = Math.asin(Math.sin(p1) * Math.cos(ad) + Math.cos(p1) * Math.sin(ad) * Math.cos(brgRad));
        const l2 = l1 + Math.atan2(
          Math.sin(brgRad) * Math.sin(ad) * Math.cos(p1),
          Math.cos(ad) - Math.sin(p1) * Math.sin(p2)
        );
        return [toDeg(p2), toDeg(l2)];
      }

      function matchNlcdClass(r, g, b, a) {
        if (a < 128) return null;
        let best = null, bestDist = 2500;
        for (const cls of NLCD_CLASSES) {
          const dr = r - cls.rgb[0], dg = g - cls.rgb[1], db = b - cls.rgb[2];
          const d2 = dr * dr + dg * dg + db * db;
          if (d2 < bestDist) { bestDist = d2; best = cls; }
        }
        return best;
      }

      function escXml(s) {
        return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
      }

      function parseInitialKml(xmlText) {
        const doc = new DOMParser().parseFromString(xmlText, "text/xml");
        const pms = Array.from(doc.getElementsByTagName("Placemark"));
        const points = [], towers = [];
        let freqMhz = 915, fzPct = 100;

        for (const pm of pms) {
          const nameEl = pm.getElementsByTagName("name")[0];
          const descEl = pm.getElementsByTagName("description")[0];
          const name = nameEl ? nameEl.textContent.trim() : "";
          const desc = descEl ? descEl.textContent : "";

          const pt = pm.getElementsByTagName("Point")[0];
          const ls = pm.getElementsByTagName("LineString")[0];
          if (pt) {
            const c = pt.getElementsByTagName("coordinates")[0].textContent.trim().split(",");
            points.push({ name, desc, lon: parseFloat(c[0]), lat: parseFloat(c[1]), alt: parseFloat(c[2] || 30) });
          } else if (ls) {
            if (/Tower$/i.test(name)) {
              const tuples = ls.getElementsByTagName("coordinates")[0].textContent.trim().split(/\s+/);
              if (tuples.length >= 2) {
                const g = parseFloat(tuples[0].split(",")[2]);
                const t = parseFloat(tuples[1].split(",")[2]);
                towers.push({ groundM: g, topM: t });
              }
            } else if (/^Fresnel/i.test(name)) {
              const fm = name.match(/@\s*([\d.]+)\s*MHz/i);
              if (fm) freqMhz = parseFloat(fm[1]);
              const pmMatch = name.match(/(\d+(?:\.\d+)?)%\s*F1/i);
              if (pmMatch) fzPct = parseFloat(pmMatch[1]);
            }
          }
        }

        if (points.length < 2) throw new Error("KML must contain TX and RX Point placemarks.");
        const tx = points[0], rx = points[1];
        const txGroundM = towers[0] ? towers[0].groundM : 0;
        const txAglM = towers[0] ? Math.max(0, towers[0].topM - towers[0].groundM) : tx.alt;
        const rxGroundM = towers[1] ? towers[1].groundM : 0;
        const rxAglM = towers[1] ? Math.max(0, towers[1].topM - towers[1].groundM) : rx.alt;

        return { tx, rx, txGroundM, txAglM, rxGroundM, rxAglM, freqMhz, fzPct };
      }

      function buildKmlString(state, txAglM, rxAglM, freqMhz, fzPct) {
        const txTopM = state.txGroundM + txAglM;
        const rxTopM = state.rxGroundM + rxAglM;
        const totalDist = state.totalDistM;
        const wavelength = C_MPS / (freqMhz * 1e6);
        const rEff = R_EARTH * K_FACTOR;
        const clearance = fzPct / 100.0;

        const los = [], fBot = [], fLeft = [], fRight = [];
        for (let i = 0; i <= STEPS; i++) {
          const f = i / STEPS;
          const [lat, lon] = interpolateGC(state.tx.lat, state.tx.lon, state.rx.lat, state.rx.lon, f);
          const d1 = f * totalDist, d2 = totalDist - d1;
          const losAlt = txTopM + (rxTopM - txTopM) * f - (d1 * d2) / (2.0 * rEff);
          const rf = totalDist > 0 ? clearance * Math.sqrt((wavelength * d1 * d2) / totalDist) : 0;

          let brg;
          if (i < STEPS) {
            const [ln, lo] = interpolateGC(state.tx.lat, state.tx.lon, state.rx.lat, state.rx.lon, (i + 1) / STEPS);
            brg = initialBearingRad(lat, lon, ln, lo);
          } else {
            const [lp, lo] = interpolateGC(state.tx.lat, state.tx.lon, state.rx.lat, state.rx.lon, (i - 1) / STEPS);
            brg = initialBearingRad(lp, lo, lat, lon);
          }

          const [lLat, lLon] = offsetPoint(lat, lon, brg - Math.PI / 2, rf);
          const [rLat, rLon] = offsetPoint(lat, lon, brg + Math.PI / 2, rf);

          los.push(`        ${lon.toFixed(9)},${lat.toFixed(9)},${losAlt.toFixed(3)}`);
          fBot.push(`        ${lon.toFixed(9)},${lat.toFixed(9)},${(losAlt - rf).toFixed(3)}`);
          fLeft.push(`        ${lLon.toFixed(9)},${lLat.toFixed(9)},${losAlt.toFixed(3)}`);
          fRight.push(`        ${rLon.toFixed(9)},${rLat.toFixed(9)},${losAlt.toFixed(3)}`);
        }

        const pctLabel = fzPct !== 100 ? `${fzPct}% F1` : "1st Fresnel";
        const txName = escXml(state.tx.name), rxName = escXml(state.rx.name);
        const safeTxDesc = state.tx.desc.replace(/]]>/g, "]]]]><![CDATA[>");
        const safeRxDesc = state.rx.desc.replace(/]]>/g, "]]]]><![CDATA[>");

        return `<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document>
  <name>${escXml(cfg.fileName)}</name>
  <open>1</open>
  <Style id="linestyleTX"><LineStyle><color>ff000000</color><width>4</width></LineStyle></Style>
  <Style id="linestyleRX"><LineStyle><color>ff000000</color><width>4</width></LineStyle></Style>
  <Style id="linestyleLOSseg"><LineStyle><color>ff0000ff</color><width>5</width></LineStyle></Style>
  <Style id="linestyleFres"><LineStyle><color>ffff0000</color><width>4</width></LineStyle></Style>
  <Placemark>
    <name>${txName}</name>
    <description><![CDATA[${safeTxDesc}]]></description>
    <Point><altitudeMode>absolute</altitudeMode><coordinates>${state.tx.lon.toFixed(6)},${state.tx.lat.toFixed(6)},${txTopM.toFixed(3)}</coordinates></Point>
  </Placemark>
  <Placemark>
    <name>${txName} Tower</name>
    <styleUrl>#linestyleTX</styleUrl>
    <LineString><altitudeMode>absolute</altitudeMode><coordinates>${state.tx.lon.toFixed(6)},${state.tx.lat.toFixed(6)},${state.txGroundM.toFixed(3)} ${state.tx.lon.toFixed(6)},${state.tx.lat.toFixed(6)},${txTopM.toFixed(3)}</coordinates></LineString>
  </Placemark>
  <Placemark>
    <name>Line of Sight - segments</name>
    <styleUrl>#linestyleLOSseg</styleUrl>
    <LineString><altitudeMode>absolute</altitudeMode><coordinates>
${los.join("\n")}
    </coordinates></LineString>
  </Placemark>
  <Placemark>
    <name>Fresnel (${pctLabel} @ ${freqMhz} MHz)</name>
    <styleUrl>#linestyleFres</styleUrl>
    <LineString><altitudeMode>absolute</altitudeMode><coordinates>
${fBot.join("\n")}
    </coordinates></LineString>
  </Placemark>
  <Placemark>
    <name>Fresnel - Left</name>
    <styleUrl>#linestyleFres</styleUrl>
    <LineString><altitudeMode>absolute</altitudeMode><coordinates>
${fLeft.join("\n")}
    </coordinates></LineString>
  </Placemark>
  <Placemark>
    <name>Fresnel - Right</name>
    <styleUrl>#linestyleFres</styleUrl>
    <LineString><altitudeMode>absolute</altitudeMode><coordinates>
${fRight.join("\n")}
    </coordinates></LineString>
  </Placemark>
  <Placemark>
    <name>${rxName}</name>
    <description><![CDATA[${safeRxDesc}]]></description>
    <Point><altitudeMode>absolute</altitudeMode><coordinates>${state.rx.lon.toFixed(6)},${state.rx.lat.toFixed(6)},${rxTopM.toFixed(3)}</coordinates></Point>
  </Placemark>
  <Placemark>
    <name>${rxName} Tower</name>
    <styleUrl>#linestyleRX</styleUrl>
    <LineString><altitudeMode>absolute</altitudeMode><coordinates>${state.rx.lon.toFixed(6)},${state.rx.lat.toFixed(6)},${state.rxGroundM.toFixed(3)} ${state.rx.lon.toFixed(6)},${state.rx.lat.toFixed(6)},${rxTopM.toFixed(3)}</coordinates></LineString>
  </Placemark>
</Document>
</kml>`;
      }

      // 1. Fetch & parse the KML BEFORE initializing Cesium
      let state;
      try {
        const resp = await fetch(cfg.rawUrl);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const xmlText = await resp.text();
        state = parseInitialKml(xmlText);
        state.totalDistM = haversineDistM(state.tx.lat, state.tx.lon, state.rx.lat, state.rx.lon);
      } catch (err) {
        console.error("Failed to load KML:", err);
        alert("Failed to load KML: " + err);
        return;
      }

      const minLat = Math.min(state.tx.lat, state.rx.lat);
      const maxLat = Math.max(state.tx.lat, state.rx.lat);
      const minLon = Math.min(state.tx.lon, state.rx.lon);
      const maxLon = Math.max(state.tx.lon, state.rx.lon);
      const padLat = Math.max(0.03, (maxLat - minLat) * 0.6);
      const padLon = Math.max(0.04, (maxLon - minLon) * 0.6);
      const pathRect = Cesium.Rectangle.fromDegrees(
        Math.max(-180, minLon - padLon),
        Math.max(-90,  minLat - padLat),
        Math.min(180,  maxLon + padLon),
        Math.min(90,   maxLat + padLat)
      );

      // 2. Initialize Cesium with real 3D terrain + satellite imagery
      const viewerOptions = {
        animation: false,
        timeline: false,
        contextOptions: { webgl: { preserveDrawingBuffer: true } }
      };
      if (cfg.ionToken) {
        Cesium.Ion.defaultAccessToken = cfg.ionToken;
      } else {
        viewerOptions.baseLayerPicker = false;
        viewerOptions.geocoder = false;
        viewerOptions.baseLayer = Cesium.ImageryLayer.fromProviderAsync(
          Cesium.ArcGisMapServerImageryProvider.fromUrl(
            "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer"
          )
        );
      }

      const viewer = new Cesium.Viewer("cesiumContainer", viewerOptions);

      let hasTerrain = false;
      try {
        if (cfg.ionToken) {
          viewer.scene.terrainProvider = await Cesium.CesiumTerrainProvider.fromIonAssetId(1);
        } else {
          viewer.scene.terrainProvider = await Cesium.ArcGISTiledElevationTerrainProvider.fromUrl(
            "https://elevation3d.arcgis.com/arcgis/rest/services/WorldElevation3D/Terrain3D/ImageServer"
          );
        }
        hasTerrain = true;
      } catch (err) {
        console.warn("3D Terrain unavailable, falling back to flat globe:", err);
      }

      viewer.scene.globe.cartographicLimitRectangle = pathRect;
      viewer.scene.globe.showSkirts = false;
      viewer.scene.globe.maximumScreenSpaceError = 2.5;
      viewer.scene.globe.enableLighting = false;
      if (hasTerrain) {
        viewer.scene.globe.depthTestAgainstTerrain = true;
      }
      viewer.camera.setView({ destination: pathRect });

      // Snap TX/RX bases to Cesium's exact 3D terrain surface
      if (hasTerrain) {
        try {
          const pts = await Cesium.sampleTerrainMostDetailed(viewer.terrainProvider, [
            Cesium.Cartographic.fromDegrees(state.tx.lon, state.tx.lat),
            Cesium.Cartographic.fromDegrees(state.rx.lon, state.rx.lat)
          ]);
          if (Number.isFinite(pts[0].height)) state.txGroundM = pts[0].height;
          if (Number.isFinite(pts[1].height)) state.rxGroundM = pts[1].height;
        } catch (e) {
          console.warn("TX/RX terrain snap failed:", e);
        }
      }

      document.getElementById("clipGlobeChk").addEventListener("change", (e) => {
        viewer.scene.globe.cartographicLimitRectangle = e.target.checked
          ? pathRect
          : Cesium.Rectangle.MAX_VALUE;
      });

      // 2D NLCD Map Overlay (restricted to pathRect)
      const nlcdLayer = new Cesium.ImageryLayer(
        new Cesium.WebMapServiceImageryProvider({
          url: "https://www.mrlc.gov/geoserver/mrlc_display/NLCD_2021_Land_Cover_L48/wms",
          layers: "NLCD_2021_Land_Cover_L48",
          rectangle: pathRect,
          parameters: { transparent: true, format: "image/png" }
        })
      );
      nlcdLayer.alpha = 0.55;
      nlcdLayer.show = false;
      viewer.imageryLayers.add(nlcdLayer);

      // Optional Cesium OSM Buildings (requires Ion token)
      let osmBuildings = null;
      const bldgChk = document.getElementById("bldgChk");
      const bldgLabel = document.getElementById("bldgLabel");
      const bldgText = document.getElementById("bldgText");
      if (!cfg.ionToken) {
        bldgChk.disabled = true;
        bldgLabel.classList.add("disabled");
        bldgText.textContent = "3D Buildings (needs Ion token)";
      }
      bldgChk.addEventListener("change", async () => {
        if (!cfg.ionToken) return;
        if (bldgChk.checked) {
          if (!osmBuildings) {
            osmBuildings = await Cesium.createOsmBuildingsAsync();
            viewer.scene.primitives.add(osmBuildings);
          }
          osmBuildings.show = true;
        } else if (osmBuildings) {
          osmBuildings.show = false;
        }
      });

      const nlcdChk = document.getElementById("nlcdChk");
      const nlcdAlphaRow = document.getElementById("nlcdAlphaRow");
      const nlcdAlpha = document.getElementById("nlcdAlpha");
      nlcdChk.addEventListener("change", () => {
        nlcdLayer.show = nlcdChk.checked;
        nlcdAlphaRow.style.display = nlcdChk.checked ? "flex" : "none";
      });
      nlcdAlpha.addEventListener("input", () => {
        nlcdLayer.alpha = parseFloat(nlcdAlpha.value);
      });

      // Clutter height UI setup
      const clutterInputsEl = document.getElementById("clutterInputs");
      const clutterHeightInputs = new Map();
      for (const cls of NLCD_CLASSES) {
        if (!cls.editable) continue;
        const row = document.createElement("div");
        row.className = "clutter-item";
        const lbl = document.createElement("label");
        const sw = document.createElement("span");
        sw.className = "swatch";
        sw.style.background = `rgb(${cls.rgb.join(",")})`;
        lbl.appendChild(sw);
        lbl.appendChild(document.createTextNode(`${cls.code} ${cls.name}`));
        const inp = document.createElement("input");
        inp.type = "number";
        inp.step = "1";
        inp.min = "0";
        inp.value = cls.defFt.toFixed(0);
        row.appendChild(lbl);
        row.appendChild(inp);
        clutterInputsEl.appendChild(row);
        clutterHeightInputs.set(cls.code, inp);
      }

      const clutterToggle = document.getElementById("clutterToggle");
      const clutterMenu = document.getElementById("clutterMenu");
      clutterToggle.addEventListener("click", () => {
        const open = clutterMenu.style.display === "block";
        clutterMenu.style.display = open ? "none" : "block";
        clutterToggle.textContent = open ? "Edit Clutter Heights ▸" : "Edit Clutter Heights ▾";
      });

      const unitsSel = document.getElementById("unitsSel");
      const txAglInput = document.getElementById("txAglInput");
      const rxAglInput = document.getElementById("rxAglInput");
      const freqInput = document.getElementById("freqInput");
      const fzInput = document.getElementById("fzInput");

	  for (let pct = 10; pct <= 600; pct += 10) {
        const option = document.createElement("option");
        option.value = pct;
        option.textContent = `${pct}%`;
        fzInput.appendChild(option);
      }

      const txGroundNote = document.getElementById("txGroundNote");
      const rxGroundNote = document.getElementById("rxGroundNote");
      const pathDistEl = document.getElementById("pathDist");
      const clutter3dChk = document.getElementById("clutter3dChk");
      const clutterStatus = document.getElementById("clutterStatus");

      const profileBox = document.getElementById("profileBox");
      const profileWrap = document.getElementById("profileWrap");
      const profileCanvas = document.getElementById("profileCanvas");
      const profileClearance = document.getElementById("profileClearance");
      const profileTip = document.getElementById("profileTip");
      const profileHideBtn = document.getElementById("profileHideBtn");

      let currentUnit = "feet";
      let currentDs = null;
      let lastKmlString = "";
      let clutterSamples = null;
      let profileSamples = []; // [{f, d1, lat, lon, groundM, nlcdCls}]
      let hoverIdx = -1;

      const clutterDs = new Cesium.CustomDataSource("NLCD Clutter");
      await viewer.dataSources.add(clutterDs);

      // Hover marker synced between 2D profile & 3D globe
      const hoverEntity = viewer.entities.add({
        show: false,
        point: {
          pixelSize: 11,
          color: Cesium.Color.CYAN,
          outlineColor: Cesium.Color.BLACK,
          outlineWidth: 2,
          disableDepthTestDistance: Number.POSITIVE_INFINITY
        }
      });

      function updateGroundNotes() {
        const suffix = currentUnit === "feet" ? "ft" : "m";
        const factor = currentUnit === "feet" ? 1 / FT_TO_M : 1;
        txGroundNote.textContent = `${state.tx.name} Ground: ${(state.txGroundM * factor).toFixed(1)} ${suffix} AMSL`;
        rxGroundNote.textContent = `${state.rx.name} Ground: ${(state.rxGroundM * factor).toFixed(1)} ${suffix} AMSL`;
      }

      async function sampleProfileTerrain() {
        const pts = [];
        for (let i = 0; i <= PROF_STEPS; i++) {
          const f = i / PROF_STEPS;
          const [lat, lon] = interpolateGC(state.tx.lat, state.tx.lon, state.rx.lat, state.rx.lon, f);
          const groundM = state.txGroundM + (state.rxGroundM - state.txGroundM) * f;
          pts.push({ f, d1: f * state.totalDistM, lat, lon, groundM, nlcdCls: null });
        }
        if (hasTerrain) {
          try {
            const cartos = pts.map(p => Cesium.Cartographic.fromDegrees(p.lon, p.lat));
            const updated = await Cesium.sampleTerrainMostDetailed(viewer.terrainProvider, cartos);
            for (let i = 0; i < pts.length; i++) {
              if (Number.isFinite(updated[i].height)) pts[i].groundM = updated[i].height;
            }
          } catch (e) {
            console.warn("2D profile terrain sampling fallback:", e);
          }
        }
        pts[0].groundM = state.txGroundM;
        pts[PROF_STEPS].groundM = state.rxGroundM;
        profileSamples = pts;
      }

      function getCurrentRfParamsM() {
        const factor = currentUnit === "feet" ? FT_TO_M : 1;
        return {
          txAglM: Math.max(0, (parseFloat(txAglInput.value) || 0) * factor),
          rxAglM: Math.max(0, (parseFloat(rxAglInput.value) || 0) * factor),
          freqMhz: Math.max(1, parseFloat(freqInput.value) || 915),
          fzPct: Math.max(1, parseFloat(fzInput.value) || 100)
        };
      }

      function drawProfile2D() {
        if (!profileSamples.length || profileBox.classList.contains("collapsed")) return;

        const dpr = window.devicePixelRatio || 1;
        const cssW = profileWrap.clientWidth;
        const cssH = profileWrap.clientHeight;
        if (cssW <= 0 || cssH <= 0) return;

        if (profileCanvas.width !== Math.round(cssW * dpr) || profileCanvas.height !== Math.round(cssH * dpr)) {
          profileCanvas.width = Math.round(cssW * dpr);
          profileCanvas.height = Math.round(cssH * dpr);
        }

        const ctx = profileCanvas.getContext("2d");
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, cssW, cssH);

        const { txAglM, rxAglM, freqMhz, fzPct } = getCurrentRfParamsM();
        const txTopM = state.txGroundM + txAglM;
        const rxTopM = state.rxGroundM + rxAglM;
        const totalDist = state.totalDistM || 1;
        const wavelength = C_MPS / (freqMhz * 1e6);
        const rEff = R_EARTH * K_FACTOR;
        const clearance = fzPct / 100.0;

        const unitFactor = currentUnit === "feet" ? (1 / FT_TO_M) : 1;
        const unitLbl = currentUnit === "feet" ? "ft" : "m";
        const distFactor = currentUnit === "feet" ? M_TO_MI : (1 / 1000);
        const distLbl = currentUnit === "feet" ? "mi" : "km";

        const useClutter = clutter3dChk.checked;

        // Compute curved-earth-adjusted terrain, clutter, LOS, and Fresnel bounds
        const data = [];
        let minY = Infinity, maxY = -Infinity;
        let worstClearM = Infinity, worstIdx = 0;

        for (let i = 0; i < profileSamples.length; i++) {
          const p = profileSamples[i];
          const d1 = p.d1, d2 = totalDist - d1;
          const bulge = (d1 * d2) / (2.0 * rEff);
          const terrM = p.groundM + bulge;

          let clutterHM = 0;
          if (useClutter && p.nlcdCls && p.nlcdCls.type !== "none") {
            const inp = clutterHeightInputs.get(p.nlcdCls.code);
            const rawV = inp ? parseFloat(inp.value) : 0;
            if (rawV > 0) clutterHM = rawV * (currentUnit === "feet" ? FT_TO_M : 1);
          }

          const topObsM = terrM + clutterHM;
          const losM = txTopM + (rxTopM - txTopM) * p.f;
          const rfM = clearance * Math.sqrt((wavelength * d1 * d2) / totalDist);
          const fTopM = losM + rfM;
          const fBotM = losM - rfM;

          const clrM = fBotM - topObsM;
          if (i > 0 && i < profileSamples.length - 1 && clrM < worstClearM) {
            worstClearM = clrM;
            worstIdx = i;
          }

          minY = Math.min(minY, terrM, fBotM);
          maxY = Math.max(maxY, topObsM, fTopM, txTopM, rxTopM);
          data.push({ p, terrM, clutterHM, topObsM, losM, fTopM, fBotM, clrM });
        }

        const spanY = Math.max(5, maxY - minY);
        minY -= spanY * 0.08;
        maxY += spanY * 0.12;

        const padL = 52, padR = 16, padT = 10, padB = 22;
        const plotW = Math.max(10, cssW - padL - padR);
        const plotH = Math.max(10, cssH - padT - padB);

        const xOf = f => padL + f * plotW;
        const yOf = m => padT + (1 - (m - minY) / (maxY - minY)) * plotH;

        // Gridlines & Y labels
        ctx.strokeStyle = "rgba(255,255,255,0.09)";
        ctx.fillStyle = "#9aa0a6";
        ctx.font = "10px sans-serif";
        ctx.textAlign = "right";
        ctx.textBaseline = "middle";
        const yTicks = 4;
        for (let t = 0; t <= yTicks; t++) {
          const valM = minY + (maxY - minY) * (t / yTicks);
          const y = yOf(valM);
          ctx.beginPath();
          ctx.moveTo(padL, y);
          ctx.lineTo(padL + plotW, y);
          ctx.stroke();
          ctx.fillText(`${Math.round(valM * unitFactor)} ${unitLbl}`, padL - 5, y);
        }

        // X axis labels
        ctx.textAlign = "center";
        ctx.textBaseline = "top";
        const xTicks = 4;
        for (let t = 0; t <= xTicks; t++) {
          const f = t / xTicks;
          const x = xOf(f);
          ctx.beginPath();
          ctx.moveTo(x, padT);
          ctx.lineTo(x, padT + plotH);
          ctx.stroke();
          ctx.fillText(`${(f * totalDist * distFactor).toFixed(2)} ${distLbl}`, x, padT + plotH + 4);
        }

        // Terrain fill
        ctx.beginPath();
        ctx.moveTo(xOf(0), padT + plotH);
        for (const d of data) ctx.lineTo(xOf(d.p.f), yOf(d.terrM));
        ctx.lineTo(xOf(1), padT + plotH);
        ctx.closePath();
        ctx.fillStyle = "#5c4d3c";
        ctx.fill();

        // Clutter bars on top of terrain (when enabled)
        if (useClutter) {
          const stepW = plotW / PROF_STEPS + 0.8;
          for (const d of data) {
            if (d.clutterHM <= 0 || !d.p.nlcdCls) continue;
            const x = xOf(d.p.f) - stepW / 2;
            const yTop = yOf(d.topObsM);
            const yBot = yOf(d.terrM);
            const [r, g, b] = d.p.nlcdCls.rgb;
            ctx.fillStyle = `rgba(${r},${g},${b},0.85)`;
            ctx.fillRect(x, yTop, stepW, Math.max(1, yBot - yTop));
          }
        }

        // Terrain surface stroke
        ctx.beginPath();
        data.forEach((d, idx) => {
          const x = xOf(d.p.f), y = yOf(d.terrM);
          if (idx === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = "#b89f7d";
        ctx.lineWidth = 1.5;
        ctx.stroke();

        // Fresnel envelope fill
        ctx.beginPath();
        data.forEach((d, idx) => {
          const x = xOf(d.p.f), y = yOf(d.fTopM);
          if (idx === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        for (let i = data.length - 1; i >= 0; i--) {
          ctx.lineTo(xOf(data[i].p.f), yOf(data[i].fBotM));
        }
        ctx.closePath();
        ctx.fillStyle = worstClearM >= 0 ? "rgba(66, 133, 244, 0.22)" : "rgba(234, 67, 53, 0.24)";
        ctx.fill();

        // Fresnel top & bottom lines
        for (const key of ["fTopM", "fBotM"]) {
          ctx.beginPath();
          data.forEach((d, idx) => {
            const x = xOf(d.p.f), y = yOf(d[key]);
            if (idx === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
          });
          ctx.strokeStyle = "#4285f4";
          ctx.lineWidth = 1.25;
          ctx.stroke();
        }

        // LOS straight ray
        ctx.beginPath();
        ctx.moveTo(xOf(0), yOf(txTopM));
        ctx.lineTo(xOf(1), yOf(rxTopM));
        ctx.strokeStyle = "#ff5252";
        ctx.lineWidth = 1.6;
        ctx.stroke();

        // TX & RX Towers
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.moveTo(xOf(0), yOf(state.txGroundM));
        ctx.lineTo(xOf(0), yOf(txTopM));
        ctx.moveTo(xOf(1), yOf(state.rxGroundM));
        ctx.lineTo(xOf(1), yOf(rxTopM));
        ctx.stroke();

        // Hover crosshair
        if (hoverIdx >= 0 && hoverIdx < data.length) {
          const hd = data[hoverIdx];
          const hx = xOf(hd.p.f);
          ctx.strokeStyle = "rgba(0, 255, 255, 0.75)";
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(hx, padT);
          ctx.lineTo(hx, padT + plotH);
          ctx.stroke();
        }

        // Update clearance badge
        const wClrDisp = (worstClearM * unitFactor).toFixed(1);
        const wDistDisp = (data[worstIdx].p.d1 * distFactor).toFixed(2);
        if (worstClearM >= 0) {
          profileClearance.className = "clear";
          profileClearance.textContent = `Clear (min +${wClrDisp} ${unitLbl} @ ${wDistDisp} ${distLbl})`;
        } else {
          profileClearance.className = "blocked";
          profileClearance.textContent = `Obstructed (${wClrDisp} ${unitLbl} @ ${wDistDisp} ${distLbl})`;
        }

        profileCanvas._plotMeta = { padL, plotW, data, unitFactor, unitLbl, distFactor, distLbl };
      }

      profileCanvas.addEventListener("mousemove", (e) => {
        const meta = profileCanvas._plotMeta;
        if (!meta) return;
        const rect = profileCanvas.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const f = Math.max(0, Math.min(1, (x - meta.padL) / meta.plotW));
        const idx = Math.round(f * (meta.data.length - 1));
        hoverIdx = idx;
        const d = meta.data[idx];

        const distStr = `${(d.p.d1 * meta.distFactor).toFixed(2)} ${meta.distLbl}`;
        const terrStr = `${(d.terrM * meta.unitFactor).toFixed(1)} ${meta.unitLbl}`;
        const fBotStr = `${(d.fBotM * meta.unitFactor).toFixed(1)} ${meta.unitLbl}`;
        const clrSign = d.clrM >= 0 ? "+" : "";
        const clrStr = `${clrSign}${(d.clrM * meta.unitFactor).toFixed(1)} ${meta.unitLbl}`;
        const clutStr = d.clutterHM > 0 ? ` | Clutter: +${(d.clutterHM * meta.unitFactor).toFixed(0)} ${meta.unitLbl}` : "";

        profileTip.style.display = "block";
        profileTip.textContent = `Dist: ${distStr} | Ground(k): ${terrStr}${clutStr} | F1 Bot: ${fBotStr} | Clr: ${clrStr}`;

        hoverEntity.position = Cesium.Cartesian3.fromDegrees(d.p.lon, d.p.lat, d.p.groundM + d.clutterHM);
        hoverEntity.show = true;
        drawProfile2D();
      });

      profileCanvas.addEventListener("mouseleave", () => {
        hoverIdx = -1;
        hoverEntity.show = false;
        profileTip.style.display = "none";
        drawProfile2D();
      });

      profileHideBtn.addEventListener("click", () => {
        const collapsed = profileBox.classList.toggle("collapsed");
        profileHideBtn.textContent = collapsed ? "Show 2D Profile ▴" : "Hide ▾";
        if (!collapsed) drawProfile2D();
      });

      window.addEventListener("resize", drawProfile2D);

      async function sampleClutterCorridor() {
        clutterStatus.textContent = "Sampling NLCD 2021 clutter...";
        const pad = 0.004;
        const cMinLon = Math.min(state.tx.lon, state.rx.lon) - pad;
        const cMaxLon = Math.max(state.tx.lon, state.rx.lon) + pad;
        const cMinLat = Math.min(state.tx.lat, state.rx.lat) - pad;
        const cMaxLat = Math.max(state.tx.lat, state.rx.lat) + pad;

        const pngUrl = `/cgi-bin/view3d.cgi?nlcd_corridor=1&bbox=${cMinLon},${cMinLat},${cMaxLon},${cMaxLat}`;
        const img = await new Promise((resolve, reject) => {
          const im = new Image();
          im.onload = () => resolve(im);
          im.onerror = () => reject(new Error("Could not load NLCD PNG"));
          im.src = pngUrl;
        });

        const W = img.width, H = img.height;
        const cnv = document.createElement("canvas");
        cnv.width = W; cnv.height = H;
        const ctx = cnv.getContext("2d");
        ctx.drawImage(img, 0, 0);
        const pixels = ctx.getImageData(0, 0, W, H).data;

        function readNlcdAt(lat, lon) {
          const px = Math.max(0, Math.min(W - 1, Math.floor(((lon - cMinLon) / (cMaxLon - cMinLon)) * W)));
          const py = Math.max(0, Math.min(H - 1, Math.floor(((cMaxLat - lat) / (cMaxLat - cMinLat)) * H)));
          const idx = (py * W + px) * 4;
          return matchNlcdClass(pixels[idx], pixels[idx + 1], pixels[idx + 2], pixels[idx + 3]);
        }

        // Tag centerline NLCD class for the 2D profile chart
        for (const pt of profileSamples) {
          pt.nlcdCls = readNlcdAt(pt.lat, pt.lon);
        }

        const rawPts = [];
        const N_ALONG = 70;
        const LATERAL = [-90, -35, 0, 35, 90];

        for (let i = 1; i < N_ALONG; i++) {
          const f = i / N_ALONG;
          const [lat0, lon0] = interpolateGC(state.tx.lat, state.tx.lon, state.rx.lat, state.rx.lon, f);
          const [latN, lonN] = interpolateGC(state.tx.lat, state.tx.lon, state.rx.lat, state.rx.lon, (i + 0.5) / N_ALONG);
          const brg = initialBearingRad(lat0, lon0, latN, lonN);

          for (let j = 0; j < LATERAL.length; j++) {
            const seed = Math.sin(i * 12.9898 + j * 78.233) * 43758.5453;
            const rand1 = seed - Math.floor(seed);
            const rand2 = (seed * 1.37) - Math.floor(seed * 1.37);
            const offM = LATERAL[j] + (rand1 - 0.5) * 18;
            const [lat, lon] = offsetPoint(lat0, lon0, brg + Math.PI / 2, offM);

            const cls = readNlcdAt(lat, lon);
            if (!cls || cls.type === "none") continue;

            const interpGround = state.txGroundM + (state.rxGroundM - state.txGroundM) * f;
            rawPts.push({ lat, lon, groundM: interpGround, cls, scaleVar: 0.85 + rand2 * 0.3 });
          }
        }

        if (hasTerrain && rawPts.length > 0) {
          clutterStatus.textContent = `Sampling 3D terrain for ${rawPts.length} clutter objects...`;
          const cartos = rawPts.map(p => Cesium.Cartographic.fromDegrees(p.lon, p.lat));
          try {
            const updated = await Cesium.sampleTerrainMostDetailed(viewer.terrainProvider, cartos);
            for (let k = 0; k < rawPts.length; k++) {
              if (Number.isFinite(updated[k].height)) {
                rawPts[k].groundM = updated[k].height;
              }
            }
          } catch (e) {
            console.warn("Terrain sampling fallback:", e);
          }
        }

        clutterSamples = rawPts;
      }

      function redrawClutter() {
        clutterDs.entities.removeAll();
        if (!clutter3dChk.checked || !clutterSamples) {
          clutterStatus.textContent = "";
          drawProfile2D();
          return;
        }

        const factor = currentUnit === "feet" ? FT_TO_M : 1;
        const unitLbl = currentUnit === "feet" ? "ft" : "m";
        let count = 0;

        for (const pt of clutterSamples) {
          const inp = clutterHeightInputs.get(pt.cls.code);
          const rawVal = inp ? parseFloat(inp.value) : 0;
          if (!rawVal || rawVal <= 0) continue;

          const baseH = rawVal * factor;
          const hM = pt.cls.type === "tree" ? baseH * pt.scaleVar : baseH;
          const [r, g, b] = pt.cls.rgb;
          const color = Cesium.Color.fromBytes(r, g, b, 230);
          const pos = Cesium.Cartesian3.fromDegrees(pt.lon, pt.lat, pt.groundM + hM / 2);
          const desc = `<b>${pt.cls.name}</b> (NLCD ${pt.cls.code})<br/>Height: ${(hM / factor).toFixed(1)} ${unitLbl}`;

          if (pt.cls.type === "tree") {
            const radius = Math.max(4, Math.min(14, hM * 0.35));
            clutterDs.entities.add({
              name: pt.cls.name,
              description: desc,
              position: pos,
              cylinder: { length: hM, topRadius: 0.0, bottomRadius: radius, material: color }
            });
          } else {
            const width = pt.cls.code === 24 ? 24 : (pt.cls.code === 23 ? 18 : 14);
            clutterDs.entities.add({
              name: pt.cls.name,
              description: desc,
              position: pos,
              box: {
                dimensions: new Cesium.Cartesian3(width, width, hM),
                material: color,
                outline: true,
                outlineColor: Cesium.Color.BLACK.withAlpha(0.35)
              }
            });
          }
          count++;
        }
        clutterStatus.textContent = `Showing ${count} 3D clutter objects`;
        drawProfile2D();
      }

      clutter3dChk.addEventListener("change", async () => {
        if (clutter3dChk.checked) {
          try {
            if (!clutterSamples) await sampleClutterCorridor();
            redrawClutter();
          } catch (err) {
            clutter3dChk.checked = false;
            clutterStatus.textContent = "Failed to load NLCD clutter.";
            console.error(err);
            alert("Could not sample NLCD clutter: " + err.message);
          }
        } else {
          redrawClutter();
        }
      });

      document.getElementById("applyClutterBtn").addEventListener("click", () => {
        if (clutter3dChk.checked) redrawClutter();
      });

      async function renderScene(zoomAfter) {
        const { txAglM, rxAglM, freqMhz, fzPct } = getCurrentRfParamsM();

        lastKmlString = buildKmlString(state, txAglM, rxAglM, freqMhz, fzPct);
        const kmlDoc = new DOMParser().parseFromString(lastKmlString, "text/xml");

        const newDs = await Cesium.KmlDataSource.load(kmlDoc, {
          camera: viewer.scene.camera,
          canvas: viewer.scene.canvas
        });

        if (currentDs) viewer.dataSources.remove(currentDs, true);
        currentDs = await viewer.dataSources.add(newDs);
        if (zoomAfter) await viewer.flyTo(currentDs, { duration: 0 });
        drawProfile2D();
      }

      unitsSel.addEventListener("change", () => {
        const newUnit = unitsSel.value;
        if (newUnit === currentUnit) return;
        const conv = newUnit === "feet" ? (1 / FT_TO_M) : FT_TO_M;

        txAglInput.value = ((parseFloat(txAglInput.value) || 0) * conv).toFixed(1);
        rxAglInput.value = ((parseFloat(rxAglInput.value) || 0) * conv).toFixed(1);
        for (const inp of clutterHeightInputs.values()) {
          inp.value = ((parseFloat(inp.value) || 0) * conv).toFixed(1);
        }

        currentUnit = newUnit;
        updateGroundNotes();
        if (clutter3dChk.checked) redrawClutter();
        else drawProfile2D();
      });

      document.getElementById("applyBtn").addEventListener("click", () => renderScene(false));
      document.getElementById("zoomBtn").addEventListener("click", () => {
        if (currentDs) viewer.flyTo(currentDs, { duration: 0.5 });
      });
      document.getElementById("dlBtn").addEventListener("click", () => {
        if (!lastKmlString) return;
        const blob = new Blob([lastKmlString], { type: "application/vnd.google-earth.kml+xml" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = cfg.fileName;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      });
      document.getElementById("shotBtn").addEventListener("click", () => {
        try {
          viewer.render();
          const glCanvas = viewer.scene.canvas;
          const outCanvas = document.createElement("canvas");
          outCanvas.width = glCanvas.width;
          outCanvas.height = glCanvas.height;
          const octx = outCanvas.getContext("2d");
          octx.drawImage(glCanvas, 0, 0);

          // Composite the 2D profile overlay onto the saved JPEG if visible
          if (!profileBox.classList.contains("collapsed")) {
            const glRect = glCanvas.getBoundingClientRect();
            const bxRect = profileBox.getBoundingClientRect();
            const cvRect = profileCanvas.getBoundingClientRect();
            const sx = glCanvas.width / glRect.width;
            const sy = glCanvas.height / glRect.height;

            const bxX = (bxRect.left - glRect.left) * sx;
            const bxY = (bxRect.top - glRect.top) * sy;
            const bxW = bxRect.width * sx;
            const bxH = bxRect.height * sy;

            octx.fillStyle = "rgba(20, 22, 27, 0.92)";
            octx.fillRect(bxX, bxY, bxW, bxH);
            octx.strokeStyle = "#3c4043";
            octx.lineWidth = Math.max(1, sx);
            octx.strokeRect(bxX, bxY, bxW, bxH);

            octx.fillStyle = "#e8eaed";
            octx.font = `bold ${Math.round(12 * sy)}px sans-serif`;
            octx.fillText("2D Elevation & Fresnel Profile (k=4/3) — " + profileClearance.textContent,
              bxX + 10 * sx, bxY + 17 * sy);

            octx.drawImage(
              profileCanvas,
              (cvRect.left - glRect.left) * sx,
              (cvRect.top - glRect.top) * sy,
              cvRect.width * sx,
              cvRect.height * sy
            );
          }

          outCanvas.toBlob(blob => {
            if (!blob) { alert("Could not capture screenshot."); return; }
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = cfg.fileName.replace(/\.kml$/i, "") + ".jpg";
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
          }, "image/jpeg", 0.92);
        } catch (err) {
          console.error("Screenshot failed:", err);
          alert("Screenshot blocked by CORS on an external map layer (if NLCD 2021 Map Overlay is enabled, uncheck it before saving).");
        }
      });

      for (const inp of [txAglInput, rxAglInput, freqInput, fzInput]) {
        inp.addEventListener("keydown", e => {
          if (e.key === "Enter") renderScene(false);
        });
      }

      // 3. Populate UI, sample 2D terrain profile, & render scene
      const distMi = (state.totalDistM * M_TO_MI).toFixed(2);
      const distKm = (state.totalDistM / 1000).toFixed(2);
      pathDistEl.textContent = `Path: ${distMi} mi (${distKm} km)`;

      txAglInput.value = (state.txAglM / FT_TO_M).toFixed(1);
      rxAglInput.value = (state.rxAglM / FT_TO_M).toFixed(1);
      freqInput.value = state.freqMhz;
	  //fzInput.value = state.fzPct >= 10 && state.fzPct <= 600 && state.fzPct % 10 === 0 ? state.fzPct : 60;
	  fzInput.value = 60;
      updateGroundNotes();

      await sampleProfileTerrain();
      await renderScene(true);
    })();
  </script>
</body>
</html>
HTML

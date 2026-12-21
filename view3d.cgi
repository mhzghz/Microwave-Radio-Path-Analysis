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

my %params;
for my $pair (split /&/, ($ENV{QUERY_STRING} // '')) {
    my ($k, $v) = split /=/, $pair, 2;
    $params{url_decode($k)} = url_decode($v);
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

# Optional: free token from https://ion.cesium.com/ for 3D terrain + OSM 3D Buildings
#my $ION_TOKEN = "";
my $ION_TOKEN = "eyJhbGciOiJIUzI1NiI...............";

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
      background: rgba(24, 24, 28, 0.90); color: #f0f0f0; padding: 10px 12px;
      border-radius: 8px; font: 13px/1.4 sans-serif; width: 265px;
      box-shadow: 0 2px 10px rgba(0,0,0,0.45);
    }
    #panel h3 { margin: 0 0 4px 0; font-size: 14px; }
    #pathDist { font-size: 12px; color: #8ab4f8; margin-bottom: 8px; }
    .row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; gap: 6px; }
    .row label { font-size: 12px; color: #ccc; }
    .row input[type="number"], .row select {
      width: 95px; padding: 3px 6px; border-radius: 4px; border: 1px solid #555;
      background: #1e1e24; color: #fff; font-size: 12px; text-align: right;
    }
    .row select { text-align: left; width: 109px; }
    .row input[type="range"] { width: 105px; }
    .ground-note { font-size: 11px; color: #9aa0a6; margin: -3px 0 6px 0; text-align: right; }
    .divider { border-top: 1px solid #3c4043; margin: 8px 0; }
    .check-row { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #ddd; margin-bottom: 5px; }
    .check-row.disabled { color: #777; }
    .btns { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
    .btns button {
      flex: 1 1 auto; background: #2b7de9; color: #fff; border: 0; padding: 6px 8px;
      border-radius: 4px; cursor: pointer; font-size: 12px;
    }
    .btns button:hover { background: #1f66c4; }
    .btns button.secondary { background: #3c4043; }
    .btns button.secondary:hover { background: #52575b; }
  </style>
</head>
<body>
  <div id="panel">
    <h3>GBPPR 3D Microwave Radio Path Analysis</h3>
    <div id="pathDist">Path: calculating...</div>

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
      <input id="fzInput" type="number" step="5" min="1" max="200">
    </div>

    <div class="divider"></div>

    <label class="check-row">
      <input type="checkbox" id="nlcdChk">
      <span>NLCD 2021 Clutter Overlay</span>
    </label>
    <div class="row" id="nlcdAlphaRow" style="display:none;">
      <label for="nlcdAlpha">Clutter Opacity</label>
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

	  const viewerOptions = {
        animation: false,
        timeline: false,
        contextOptions: {
          webgl: {
            preserveDrawingBuffer: true
          }
        }
      };
      if (cfg.ionToken) {
        Cesium.Ion.defaultAccessToken = cfg.ionToken;
        viewerOptions.terrain = Cesium.Terrain.fromWorldTerrain();
      } else {
        viewerOptions.baseLayerPicker = false;
        viewerOptions.geocoder = false;
        viewerOptions.baseLayer = new Cesium.ImageryLayer(
          new Cesium.OpenStreetMapImageryProvider({ url: "https://tile.openstreetmap.org/" })
        );
      }

      const viewer = new Cesium.Viewer("cesiumContainer", viewerOptions);
      if (cfg.ionToken) {
        viewer.scene.globe.depthTestAgainstTerrain = true;
      }

      // USGS MRLC NLCD 2021 Land Cover WMS overlay (hidden until checked)
      const nlcdLayer = new Cesium.ImageryLayer(
        new Cesium.WebMapServiceImageryProvider({
          url: "https://www.mrlc.gov/geoserver/mrlc_display/NLCD_2021_Land_Cover_L48/wms",
          layers: "NLCD_2021_Land_Cover_L48",
          parameters: {
            transparent: true,
            format: "image/png"
          }
        })
      );
      nlcdLayer.alpha = 0.55;
      nlcdLayer.show = false;
      viewer.imageryLayers.add(nlcdLayer);

      // Optional Cesium OSM 3D Buildings (requires Ion token)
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

      const unitsSel = document.getElementById("unitsSel");
      const txAglInput = document.getElementById("txAglInput");
      const rxAglInput = document.getElementById("rxAglInput");
      const freqInput = document.getElementById("freqInput");
      const fzInput = document.getElementById("fzInput");
      const txGroundNote = document.getElementById("txGroundNote");
      const rxGroundNote = document.getElementById("rxGroundNote");
      const pathDistEl = document.getElementById("pathDist");

      let currentUnit = "feet";
      let state = null;
      let currentDs = null;
      let lastKmlString = "";

      function updateGroundNotes() {
        const suffix = currentUnit === "feet" ? "ft" : "m";
        const factor = currentUnit === "feet" ? 1 / FT_TO_M : 1;
        txGroundNote.textContent = `${state.tx.name} Ground: ${(state.txGroundM * factor).toFixed(1)} ${suffix} AMSL`;
        rxGroundNote.textContent = `${state.rx.name} Ground: ${(state.rxGroundM * factor).toFixed(1)} ${suffix} AMSL`;
      }

      async function renderScene(zoomAfter) {
        const factor = currentUnit === "feet" ? FT_TO_M : 1;
        const txAglM = Math.max(0, (parseFloat(txAglInput.value) || 0) * factor);
        const rxAglM = Math.max(0, (parseFloat(rxAglInput.value) || 0) * factor);
        const freqMhz = Math.max(1, parseFloat(freqInput.value) || 915);
        const fzPct = Math.max(1, parseFloat(fzInput.value) || 100);

        lastKmlString = buildKmlString(state, txAglM, rxAglM, freqMhz, fzPct);
        const kmlDoc = new DOMParser().parseFromString(lastKmlString, "text/xml");

        const newDs = await Cesium.KmlDataSource.load(kmlDoc, {
          camera: viewer.scene.camera,
          canvas: viewer.scene.canvas
        });

        if (currentDs) viewer.dataSources.remove(currentDs, true);
        currentDs = await viewer.dataSources.add(newDs);
        if (zoomAfter) await viewer.zoomTo(currentDs);
      }

      unitsSel.addEventListener("change", () => {
        const newUnit = unitsSel.value;
        if (newUnit === currentUnit) return;
        const txVal = parseFloat(txAglInput.value) || 0;
        const rxVal = parseFloat(rxAglInput.value) || 0;
        if (newUnit === "feet") {
          txAglInput.value = (txVal / FT_TO_M).toFixed(1);
          rxAglInput.value = (rxVal / FT_TO_M).toFixed(1);
        } else {
          txAglInput.value = (txVal * FT_TO_M).toFixed(1);
          rxAglInput.value = (rxVal * FT_TO_M).toFixed(1);
        }
        currentUnit = newUnit;
        updateGroundNotes();
      });

      document.getElementById("applyBtn").addEventListener("click", () => renderScene(false));
      document.getElementById("zoomBtn").addEventListener("click", () => {
        if (currentDs) viewer.zoomTo(currentDs);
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
          viewer.scene.canvas.toBlob(blob => {
            if (!blob) {
              alert("Could not capture screenshot.");
              return;
            }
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
          alert("Screenshot blocked by CORS on an external map layer (if NLCD Clutter is enabled, try unchecking it before saving).");
        }
      });
      for (const inp of [txAglInput, rxAglInput, freqInput, fzInput]) {
        inp.addEventListener("keydown", e => {
          if (e.key === "Enter") renderScene(false);
        });
      }

      try {
        const resp = await fetch(cfg.rawUrl);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const xmlText = await resp.text();
        state = parseInitialKml(xmlText);
        state.totalDistM = haversineDistM(state.tx.lat, state.tx.lon, state.rx.lat, state.rx.lon);

        const distMi = (state.totalDistM * M_TO_MI).toFixed(2);
        const distKm = (state.totalDistM / 1000).toFixed(2);
        pathDistEl.textContent = `Path: ${distMi} mi (${distKm} km)`;

        // Populate inputs in feet by default
        txAglInput.value = (state.txAglM / FT_TO_M).toFixed(1);
        rxAglInput.value = (state.rxAglM / FT_TO_M).toFixed(1);
        freqInput.value = state.freqMhz;
        fzInput.value = state.fzPct;
        updateGroundNotes();

        await renderScene(true);
      } catch (err) {
        console.error("Failed to load KML:", err);
        alert("Failed to load KML: " + err);
      }
    })();
  </script>
</body>
</html>
HTML

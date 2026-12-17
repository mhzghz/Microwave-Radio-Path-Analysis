#!/usr/bin/perl
use strict;
use warnings;
use Getopt::Long qw(GetOptions);
use POSIX qw(floor);
use File::Path qw(make_path);
use LWP::UserAgent;
use GD;

use constant PI             => 4 * atan2(1, 1);
use constant EARTH_RADIUS_M => 6_371_000.0;
use constant C_GHZ_M        => 0.299792458;

my $TERRARIUM_URL = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';

my ($lat1, $lon1, $lat2, $lon2);
my ($name1, $name2) = ('TX', 'RX');
my ($h1, $h2)       = (25.0, 25.0);
my $freq_ghz        = 5.8;
my $k_factor        = 4.0 / 3.0;
my $clutter_mode    = 'auto';       # auto | none
my $tree_h          = 15.0;
my $bldg_h          = 10.0;
my $cache_dir       = '/tmp/rf_tile_cache';

my $is_cgi = defined $ENV{GATEWAY_INTERFACE};

if ($is_cgi) {
    my %q = parse_query_string($ENV{QUERY_STRING} // '');
    $lat1         = num_param($q{lat1});
    $lon1         = num_param($q{lon1});
    $lat2         = num_param($q{lat2});
    $lon2         = num_param($q{lon2});
    $h1           = num_param($q{h1})     // 25.0;
    $h2           = num_param($q{h2})     // 25.0;
    $freq_ghz     = num_param($q{freq})   // 5.8;
    $k_factor     = num_param($q{k})      // (4.0 / 3.0);
    $tree_h       = num_param($q{tree_h}) // 15.0;
    $bldg_h       = num_param($q{bldg_h}) // 10.0;
    $clutter_mode = ($q{clutter} && $q{clutter} =~ /^none$/i) ? 'none' : 'auto';
    $name1        = clean_label($q{name1} // 'TX');
    $name2        = clean_label($q{name2} // 'RX');
} else {
    GetOptions(
        'lat1=f'    => \$lat1,
        'lon1=f'    => \$lon1,
        'lat2=f'    => \$lat2,
        'lon2=f'    => \$lon2,
        'name1=s'   => \$name1,
        'name2=s'   => \$name2,
        'h1=f'      => \$h1,
        'h2=f'      => \$h2,
        'freq=f'    => \$freq_ghz,
        'k=f'       => \$k_factor,
        'clutter=s' => \$clutter_mode,
        'tree-h=f'  => \$tree_h,
        'bldg-h=f'  => \$bldg_h,
        'cache=s'   => \$cache_dir,
    ) or die "Usage: $0 --lat1 <lat> --lon1 <lon> --lat2 <lat> --lon2 <lon> [--h1 25 --h2 25 --freq 5.8 --tree-h 15 --bldg-h 10]\n";
    $name1 = clean_label($name1);
    $name2 = clean_label($name2);
}

if (!defined $lat1 || !defined $lon1 || !defined $lat2 || !defined $lon2
    || $lat1 < -85 || $lat1 > 85 || $lat2 < -85 || $lat2 > 85
    || $lon1 < -180 || $lon1 > 180 || $lon2 < -180 || $lon2 > 180
    || $freq_ghz <= 0 || $k_factor <= 0) {
    if ($is_cgi) {
        print "Status: 400 Bad Request\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n";
        print "Missing or invalid parameters. Required: lat1, lon1, lat2, lon2.\n";
        exit 0;
    }
    die "Invalid or missing parameters.\n";
}

my $ua = LWP::UserAgent->new(timeout => 10, agent => 'RF3DViewer/1.1');
my %mem;
my $g1_m = sample_terrarium_m($ua, 14, $lat1, $lon1, $cache_dir, \%mem);
my $g2_m = sample_terrarium_m($ua, 14, $lat2, $lon2, $cache_dir, \%mem);

my ($dist_m, $az1, $az2) = link_metrics($lat1, $lon1, $lat2, $lon2);
my $lambda_m = C_GHZ_M / $freq_ghz;
my $max_r1   = 0.5 * sqrt($lambda_m * $dist_m);

my $j_name1   = js_str($name1);
my $j_name2   = js_str($name2);
my $h_name1   = html_esc($name1);
my $h_name2   = html_esc($name2);
my $title_str = sprintf('%s to %s (%.2f km, %.2f GHz)', $h_name1, $h_name2, $dist_m / 1000.0, $freq_ghz);
my $clutter_checked = ($clutter_mode eq 'auto') ? 'checked' : '';

print "Content-Type: text/html; charset=UTF-8\r\n\r\n" if $is_cgi;

print <<"END_HTML";
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>3D RF Path: $title_str</title>
  <script src="https://cesium.com/downloads/cesiumjs/releases/1.148.1/Build/Cesium/Cesium.js"></script>
  <link href="https://cesium.com/downloads/cesiumjs/releases/1.148.1/Build/Cesium/Widgets/widgets.css" rel="stylesheet" />
  <style>
    html, body, #cesiumContainer { width: 100%; height: 100%; margin: 0; padding: 0; overflow: hidden; background: #0d1117; font-family: system-ui, -apple-system, sans-serif; }
    #hud {
      position: absolute; top: 12px; left: 12px; z-index: 20;
      background: rgba(15, 20, 28, 0.88); color: #eef2f6;
      border: 1px solid rgba(255,255,255,0.16); border-radius: 10px;
      padding: 12px 14px; max-width: 390px; backdrop-filter: blur(6px);
      box-shadow: 0 6px 24px rgba(0,0,0,0.45); font-size: 13px;
    }
    #hud h1 { margin: 0 0 6px; font-size: 15px; font-weight: 600; color: #fff; }
    .meta { color: #b8c4d0; line-height: 1.45; margin-bottom: 8px; }
    #clutterStatus { font-size: 12px; color: #7ee787; margin-bottom: 10px; }
    .btns { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    button {
      background: #1f6feb; color: #fff; border: none; border-radius: 6px;
      padding: 6px 10px; font-size: 12px; font-weight: 600; cursor: pointer;
    }
    button:hover { background: #388bfd; }
    button.sec { background: #2d3748; }
    button.sec:hover { background: #4a5568; }
    .slider-row { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
    .slider-row input[type=range] { flex: 1; }
    .toggles { display: flex; gap: 10px; flex-wrap: wrap; font-size: 12px; color: #cbd5e1; }
    .toggles label { display: flex; align-items: center; gap: 4px; cursor: pointer; }
  </style>
</head>
<body>
  <div id="cesiumContainer"></div>
  <div id="hud">
    <h1>$h_name1 &rarr; $h_name2</h1>
    <div class="meta">
      Distance: <b>${\sprintf('%.2f km (%.2f mi)', $dist_m/1000, $dist_m*0.000621371)}</b><br/>
      Freq: <b>${\sprintf('%.2f GHz', $freq_ghz)}</b> | Max F1 Radius: <b>${\sprintf('%.1f m', $max_r1)}</b> | K=${\sprintf('%.2f', $k_factor)}<br/>
      $h_name1: ${\sprintf('%.0fm', $g1_m)}+${\sprintf('%.0fm', $h1)} | $h_name2: ${\sprintf('%.0fm', $g2_m)}+${\sprintf('%.0fm', $h2)} | Az: ${\sprintf('%.1f&deg; / %.1f&deg;', $az1, $az2)}
    </div>
    <div id="clutterStatus">Scanning satellite clutter along corridor...</div>
    <div class="btns">
      <button id="btnFly">&#9654; Fly Along Path</button>
      <button id="btnTx" class="sec">TX View</button>
      <button id="btnRx" class="sec">RX View</button>
      <button id="btnOver" class="sec">Overview</button>
    </div>
    <div class="slider-row">
      <span>Pos:</span>
      <input id="pathSlider" type="range" min="0" max="1000" value="0" />
      <span id="pctLbl" style="min-width:46px;text-align:right;">0.0%</span>
    </div>
    <div class="toggles">
      <label><input id="chk100"     type="checkbox" checked /> 100% F1</label>
      <label><input id="chk60"      type="checkbox" checked /> 60% F1</label>
      <label><input id="chkRings"   type="checkbox" checked /> Rings</label>
      <label><input id="chkClutter" type="checkbox" $clutter_checked /> 3D Clutter</label>
    </div>
  </div>

<script>
const LINK = {
  lat1: ${\sprintf('%.7f', $lat1)}, lon1: ${\sprintf('%.7f', $lon1)}, g1: ${\sprintf('%.2f', $g1_m)}, h1: ${\sprintf('%.2f', $h1)}, name1: "$j_name1",
  lat2: ${\sprintf('%.7f', $lat2)}, lon2: ${\sprintf('%.7f', $lon2)}, g2: ${\sprintf('%.2f', $g2_m)}, h2: ${\sprintf('%.2f', $h2)}, name2: "$j_name2",
  freqGhz: ${\sprintf('%.4f', $freq_ghz)},
  kFactor: ${\sprintf('%.5f', $k_factor)},
  distM: ${\sprintf('%.2f', $dist_m)},
  az1: ${\sprintf('%.2f', $az1)},
  clutterAuto: ${\sprintf('%s', $clutter_mode eq 'auto' ? 'true' : 'false')},
  treeH: ${\sprintf('%.1f', $tree_h)},
  bldgH: ${\sprintf('%.1f', $bldg_h)}
};

// 1. Tile Image Pixel Loaders (AWS Terrarium DEM + Esri Satellite RGB)
const demCache = new Map();
const satCache = new Map();

function loadTileRGBA(url, cacheMap, key) {
  if (cacheMap.has(key)) return cacheMap.get(key);
  const p = (async () => {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.src = url;
    await new Promise((res, rej) => { img.onload = res; img.onerror = rej; });
    const c = document.createElement('canvas');
    c.width = 256; c.height = 256;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(img, 0, 0);
    return ctx.getImageData(0, 0, 256, 256).data;
  })().catch(() => null);
  cacheMap.set(key, p);
  return p;
}

function getTerrariumPixels(z, x, y) {
  return loadTileRGBA(
    'https://elevation-tiles-prod.s3.amazonaws.com/terrarium/' + z + '/' + x + '/' + y + '.png',
    demCache, z + '/' + x + '/' + y
  );
}

function getSatPixels(z, x, y) {
  return loadTileRGBA(
    'https://services.arcgisonline.com/arcgis/rest/services/World_Imagery/MapServer/tile/' + z + '/' + y + '/' + x,
    satCache, z + '/' + x + '/' + y
  );
}

const TILE_DIM = 64;
const terrariumProvider = new Cesium.CustomHeightmapTerrainProvider({
  width: TILE_DIM,
  height: TILE_DIM,
  tilingScheme: new Cesium.WebMercatorTilingScheme(),
  credit: 'Terrain: AWS Terrarium (USGS 3DEP / SRTM)',
  callback: async function (x, y, level) {
    const heights = new Float32Array(TILE_DIM * TILE_DIM);
    let z = level, tx = x, ty = y, subX = 0, subY = 0, subSize = 256;
    if (level > 15) {
      const dz = level - 15;
      z = 15; tx = x >> dz; ty = y >> dz;
      const across = 1 << dz;
      subX = (x & (across - 1)) * (256 / across);
      subY = (y & (across - 1)) * (256 / across);
      subSize = 256 / across;
    }
    const rgba = await getTerrariumPixels(z, tx, ty);
    if (!rgba) return heights;
    const step = subSize / TILE_DIM;
    for (let row = 0; row < TILE_DIM; row++) {
      const py = Math.min(255, Math.floor(subY + row * step));
      for (let col = 0; col < TILE_DIM; col++) {
        const px = Math.min(255, Math.floor(subX + col * step));
        const idx = (py * 256 + px) * 4;
        heights[row * TILE_DIM + col] = (rgba[idx] * 256 + rgba[idx + 1] + rgba[idx + 2] / 256) - 32768;
      }
    }
    return heights;
  }
});

// 2. Initialize Cesium Viewer
const viewer = new Cesium.Viewer('cesiumContainer', {
  baseLayer: new Cesium.ImageryLayer(
    new Cesium.UrlTemplateImageryProvider({
      url: 'https://services.arcgisonline.com/arcgis/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
      maximumLevel: 18,
      credit: 'Imagery: Esri, Maxar, Earthstar Geographics'
    })
  ),
  terrainProvider: terrariumProvider,
  baseLayerPicker: false,
  geocoder: false,
  homeButton: false,
  animation: false,
  timeline: false
});
viewer.scene.globe.depthTestAgainstTerrain = true;

// 3. Great-circle + K-factor Ray + Fresnel Tubes
const RAD = Math.PI / 180;
const R_EARTH = 6371000.0;
const LAMBDA = 0.299792458 / LINK.freqGhz;
const SLICES = 48;
const SIDES = 20;

const la1 = LINK.lat1 * RAD, lo1 = LINK.lon1 * RAD;
const la2 = LINK.lat2 * RAD, lo2 = LINK.lon2 * RAD;
const aGC = Math.sin((la2-la1)/2)**2 + Math.cos(la1)*Math.cos(la2)*Math.sin((lo2-lo1)/2)**2;
const dGC = 2 * Math.atan2(Math.sqrt(aGC), Math.sqrt(1 - aGC));
const sinD = Math.sin(dGC);
const txAlt = LINK.g1 + LINK.h1;
const rxAlt = LINK.g2 + LINK.h2;

function pathSample(f) {
  let lat, lon;
  if (dGC < 1e-9) {
    lat = LINK.lat1; lon = LINK.lon1;
  } else {
    const A = Math.sin((1 - f) * dGC) / sinD;
    const B = Math.sin(f * dGC) / sinD;
    const x = A*Math.cos(la1)*Math.cos(lo1) + B*Math.cos(la2)*Math.cos(lo2);
    const y = A*Math.cos(la1)*Math.sin(lo1) + B*Math.cos(la2)*Math.sin(lo2);
    const z = A*Math.sin(la1) + B*Math.sin(la2);
    lat = Math.atan2(z, Math.sqrt(x*x + y*y)) / RAD;
    lon = Math.atan2(y, x) / RAD;
  }
  const d1 = f * LINK.distM;
  const d2 = (1 - f) * LINK.distM;
  const bulge = (d1 * d2) / (2 * LINK.kFactor * R_EARTH);
  const alt = (1 - f) * txAlt + f * rxAlt - bulge;
  const r1 = Math.sqrt(LAMBDA * d1 * d2 / LINK.distM);
  return { lat, lon, alt, r1 };
}

function localAzimuth(pA, pB) {
  const a1 = pA.lat * RAD, o1 = pA.lon * RAD;
  const a2 = pB.lat * RAD, o2 = pB.lon * RAD;
  return Math.atan2(Math.sin(o2-o1)*Math.cos(a2), Math.cos(a1)*Math.sin(a2) - Math.sin(a1)*Math.cos(a2)*Math.cos(o2-o1));
}

const samples = [];
for (let i = 0; i <= SLICES; i++) samples.push(pathSample(i / SLICES));

function buildFresnelMesh(scale, color) {
  const positions = new Float64Array((SLICES + 1) * SIDES * 3);
  const indices = new Uint16Array(SLICES * SIDES * 6);
  const ringLines = [];

  for (let i = 0; i <= SLICES; i++) {
    const p = samples[i];
    const az = (i < SLICES) ? localAzimuth(p, samples[i + 1]) : localAzimuth(samples[i - 1], p);
    const ePerp = Math.cos(az), nPerp = -Math.sin(az);
    const cosLat = Math.max(0.01, Math.abs(Math.cos(p.lat * RAD)));
    const rad = p.r1 * scale;
    const ringPts = [];

    for (let j = 0; j < SIDES; j++) {
      const ang = 2 * Math.PI * j / SIDES;
      const dp = rad * Math.cos(ang), du = rad * Math.sin(ang);
      const vlat = p.lat + (dp * nPerp) / 111320.0;
      const vlon = p.lon + (dp * ePerp) / (111320.0 * cosLat);
      const c3 = Cesium.Cartesian3.fromDegrees(vlon, vlat, p.alt + du);
      const vIdx = (i * SIDES + j) * 3;
      positions[vIdx] = c3.x; positions[vIdx + 1] = c3.y; positions[vIdx + 2] = c3.z;
      if (i % 4 === 0 && i > 0 && i < SLICES) ringPts.push(c3);
    }
    if (ringPts.length) { ringPts.push(ringPts[0]); ringLines.push(ringPts); }
  }

  let k = 0;
  for (let i = 0; i < SLICES; i++) {
    for (let j = 0; j < SIDES; j++) {
      const jn = (j + 1) % SIDES;
      const a = i * SIDES + j, b = i * SIDES + jn;
      const c = (i + 1) * SIDES + jn, d = (i + 1) * SIDES + j;
      indices[k++] = a; indices[k++] = b; indices[k++] = c;
      indices[k++] = a; indices[k++] = c; indices[k++] = d;
    }
  }

  const geom = new Cesium.Geometry({
    attributes: {
      position: new Cesium.GeometryAttribute({
        componentDatatype: Cesium.ComponentDatatype.DOUBLE,
        componentsPerAttribute: 3,
        values: positions
      })
    },
    indices: indices,
    primitiveType: Cesium.PrimitiveType.TRIANGLES,
    boundingSphere: Cesium.BoundingSphere.fromVertices(positions)
  });

  const prim = viewer.scene.primitives.add(new Cesium.Primitive({
    geometryInstances: new Cesium.GeometryInstance({
      geometry: geom,
      attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(color) }
    }),
    appearance: new Cesium.PerInstanceColorAppearance({
      flat: true,
      translucent: true,
      renderState: { cull: { enabled: false } }
    }),
    asynchronous: false
  }));
  return { prim, ringLines };
}

const f100 = buildFresnelMesh(1.0, Cesium.Color.DODGERBLUE.withAlpha(0.24));
const f60  = buildFresnelMesh(0.6, Cesium.Color.ORANGE.withAlpha(0.32));

const ringCollection = viewer.scene.primitives.add(new Cesium.PolylineCollection());
for (const pts of f100.ringLines) {
  ringCollection.add({ positions: pts, width: 1.0, material: Cesium.Material.fromType('Color', { color: Cesium.Color.LIGHTSKYBLUE.withAlpha(0.45) }) });
}
for (const pts of f60.ringLines) {
  ringCollection.add({ positions: pts, width: 1.0, material: Cesium.Material.fromType('Color', { color: Cesium.Color.GOLD.withAlpha(0.55) }) });
}

viewer.entities.add({
  name: 'LOS Beam',
  polyline: {
    positions: samples.map(s => Cesium.Cartesian3.fromDegrees(s.lon, s.lat, s.alt)),
    width: 3,
    material: Cesium.Color.RED
  }
});

function addTower(lat, lon, g, h, name, col) {
  viewer.entities.add({
    name: name + ' (' + h + 'm AGL)',
    polyline: {
      positions: [ Cesium.Cartesian3.fromDegrees(lon, lat, g - 5), Cesium.Cartesian3.fromDegrees(lon, lat, g + h) ],
      width: 5,
      material: col
    }
  });
  viewer.entities.add({
    name: name,
    position: Cesium.Cartesian3.fromDegrees(lon, lat, g + h),
    point: { pixelSize: 10, color: col, outlineColor: Cesium.Color.WHITE, outlineWidth: 2 },
    label: {
      text: name + ' (' + h.toFixed(0) + 'm)',
      font: '13px sans-serif',
      pixelOffset: new Cesium.Cartesian2(0, -18),
      fillColor: Cesium.Color.WHITE,
      outlineColor: Cesium.Color.BLACK,
      outlineWidth: 3,
      style: Cesium.LabelStyle.FILL_AND_OUTLINE
    }
  });
}
addTower(LINK.lat1, LINK.lon1, LINK.g1, LINK.h1, LINK.name1, Cesium.Color.LIMEGREEN);
addTower(LINK.lat2, LINK.lon2, LINK.g2, LINK.h2, LINK.name2, Cesium.Color.DEEPSKYBLUE);

// 4. Async 3D Tree & Building Clutter Corridor Builder
let clutterPrimitives = [];
let clutterBuilt = false;

function latLonToGlobalPx(lat, lon, z) {
  const clat = Math.max(-85.05112878, Math.min(85.05112878, lat));
  const n = Math.pow(2, z);
  const r = clat * RAD;
  return [
    ((lon + 180.0) / 360.0 * n) * 256.0,
    ((1.0 - Math.log(Math.sin(r)/Math.cos(r) + 1.0/Math.cos(r)) / PI_JS) / 2.0 * n) * 256.0
  ];
}
const PI_JS = Math.PI;

async function sampleDemJS(z, lat, lon) {
  const [gx, gy] = latLonToGlobalPx(lat, lon, z);
  const n = Math.pow(2, z);
  const maxY = n * 256 - 1;
  const cy = Math.max(0, Math.min(maxY, Math.floor(gy)));
  const tx = ((Math.floor(gx / 256) % n) + n) % n;
  const ty = Math.floor(cy / 256);
  const px = Math.floor(gx) - Math.floor(gx / 256) * 256;
  const py = cy - ty * 256;
  const rgba = await getTerrariumPixels(z, tx, ty);
  if (!rgba) return 0.0;
  const idx = (py * 256 + px) * 4;
  return (rgba[idx] * 256 + rgba[idx + 1] + rgba[idx + 2] / 256) - 32768;
}

async function classifySatPatchJS(z, lat, lon, slope) {
  const [gx, gy] = latLonToGlobalPx(lat, lon, z);
  const cx = Math.floor(gx), cy = Math.floor(gy);
  const n = Math.pow(2, z);
  const maxY = n * 256 - 1;
  let sr = 0, sg = 0, sb = 0, sy = 0, sy2 = 0, cnt = 0;

  for (let dy = -3; dy <= 3; dy++) {
    const pyG = Math.max(0, Math.min(maxY, cy + dy));
    const ty = Math.floor(pyG / 256);
    const py = pyG - ty * 256;
    for (let dx = -3; dx <= 3; dx++) {
      const pxG = cx + dx;
      const txRaw = Math.floor(pxG / 256);
      const tx = ((txRaw % n) + n) % n;
      const px = pxG - txRaw * 256;
      const rgba = await getSatPixels(z, tx, ty);
      if (!rgba) continue;
      const idx = (py * 256 + px) * 4;
      const r = rgba[idx], g = rgba[idx + 1], b = rgba[idx + 2];
      const lum = 0.299 * r + 0.587 * g + 0.114 * b;
      sr += r; sg += g; sb += b; sy += lum; sy2 += lum * lum;
      cnt++;
    }
  }
  if (!cnt) return null;

  const mr = sr / cnt, mg = sg / cnt, mb = sb / cnt, my = sy / cnt;
  const sigmaY = Math.sqrt(Math.max(0, sy2 / cnt - my * my));
  const exg = (2 * mg - mr - mb) / (mr + mg + mb + 1);
  const span = Math.max(mr, mg, mb) - Math.min(mr, mg, mb);

  if (mb > mr + 6 && mb >= mg && my < 100 && sigmaY < 12) return null; // Water
  if (my > 210 && span < 25) return null;                             // Cloud/snow/concrete
  if ((exg > 0.035 && my < 125 && (sigmaY >= 8 || my < 85))
      || (mg > mr + 3 && mg > mb + 3 && my < 95)) {
    return { cls: 'forest', h: LINK.treeH };
  }
  if ((exg > 0.015 && sigmaY >= 13 && my < 145)
      || (mg >= mr && exg > 0.05 && sigmaY >= 11)) {
    return { cls: 'scrub', h: LINK.treeH * 0.45 };
  }
  if (exg > 0.04) return null;                                         // Smooth grass/crops
  if (slope < 0.18 && sigmaY >= 22 && my >= 75 && my <= 210 && exg < 0.025) {
    return { cls: 'urban', h: LINK.bldgH };
  }
  return null;
}

function hash01(a, b) {
  const s = Math.sin(a * 127.1 + b * 311.7) * 43758.5453123;
  return s - Math.floor(s);
}

async function buildClutterCorridor() {
  if (clutterBuilt) return;
  clutterBuilt = true;
  const statusEl = document.getElementById('clutterStatus');
  const distKm = LINK.distM / 1000.0;
  const demZ = (distKm > 60) ? 12 : (distKm > 25) ? 13 : 14;
  const satZ = (distKm > 80) ? 14 : 15;
  const nAlong = Math.min(180, Math.max(60, Math.round(LINK.distM / 60)));
  const stepM = LINK.distM / nAlong;
  const maxR1 = 0.5 * Math.sqrt(LAMBDA * LINK.distM);
  const laneStep = Math.max(20, Math.min(35, Math.max(22, maxR1 * 0.75)));
  const lanes = [-2, -1, 0, 1, 2];

  // Pre-warm DEM and Satellite tiles along centerline in parallel
  const tilePre = [];
  for (let i = 0; i <= nAlong; i += 2) {
    const p = pathSample(i / nAlong);
    const [dx, dy] = latLonToGlobalPx(p.lat, p.lon, demZ);
    const [sx, sy] = latLonToGlobalPx(p.lat, p.lon, satZ);
    const dn = Math.pow(2, demZ), sn = Math.pow(2, satZ);
    tilePre.push(getTerrariumPixels(demZ, ((Math.floor(dx/256)%dn)+dn)%dn, Math.floor(dy/256)));
    tilePre.push(getSatPixels(satZ, ((Math.floor(sx/256)%sn)+sn)%sn, Math.floor(sy/256)));
  }
  await Promise.all(tilePre);

  const treeInstances = [];
  const bldgInstances = [];
  let treeCount = 0, bldgCount = 0, hitF60 = 0, hitF100 = 0;

  for (let i = 2; i <= nAlong - 2; i++) {
    const f = i / nAlong;
    const p = pathSample(f);
    const pNext = pathSample(Math.min(1.0, (i + 1) / nAlong));
    const az = localAzimuth(p, pNext);
    const ePerp = Math.cos(az), nPerp = -Math.sin(az);
    const cosLat = Math.max(0.01, Math.abs(Math.cos(p.lat * RAD)));

    const gPrev = await sampleDemJS(demZ, pathSample((i - 1) / nAlong).lat, pathSample((i - 1) / nAlong).lon);
    const gNext = await sampleDemJS(demZ, pNext.lat, pNext.lon);
    const slope = Math.abs(gNext - gPrev) / (2 * stepM);

    for (const lane of lanes) {
      const rnd = hash01(i, lane);
      const offsetM = lane * laneStep + (rnd - 0.5) * (laneStep * 0.45);
      const clat = p.lat + (offsetM * nPerp) / 111320.0;
      const clon = p.lon + (offsetM * ePerp) / (111320.0 * cosLat);

      const det = await classifySatPatchJS(satZ, clat, clon, slope);
      if (!det) continue;

      const gElev = await sampleDemJS(demZ, clat, clon);
      const topElev = gElev + det.h;

      // Check Fresnel intrusion if within the horizontal Fresnel corridor
      let severity = 0; // 0=clear, 1=100% F1, 2=60% F1
      if (Math.abs(offsetM) <= p.r1 * 1.1 && p.r1 > 1.0) {
        const vertMargin = p.alt - topElev;
        const radialDist = Math.hypot(offsetM, Math.max(0, vertMargin));
        if (vertMargin <= 0 || radialDist < 0.6 * p.r1) {
          severity = 2; hitF60++;
        } else if (radialDist < p.r1) {
          severity = 1; hitF100++;
        }
      }

      const basePos = Cesium.Cartesian3.fromDegrees(clon, clat, gElev);
      const mat = Cesium.Transforms.eastNorthUpToFixedFrame(basePos);
      Cesium.Matrix4.multiplyByTranslation(mat, new Cesium.Cartesian3(0, 0, (det.h - 2.0) * 0.5), mat);

      if (det.cls === 'urban') {
        const bw = 13 + rnd * 8;
        const bd = 13 + hash01(lane, i) * 8;
        Cesium.Matrix4.multiplyByMatrix3(mat, Cesium.Matrix3.fromRotationZ(az + rnd * 0.4), mat);
        const col = (severity === 2) ? Cesium.Color.CRIMSON
                  : (severity === 1) ? Cesium.Color.DARKORANGE
                  : Cesium.Color.fromBytes(130, 142, 156, 255);
        bldgInstances.push(new Cesium.GeometryInstance({
          geometry: Cesium.BoxGeometry.fromDimensions({
            dimensions: new Cesium.Cartesian3(bw, bd, det.h + 2.0),
            vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT
          }),
          modelMatrix: mat,
          attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(col) }
        }));
        bldgCount++;
      } else {
        const rad = (det.cls === 'forest' ? 7.5 : 5.0) + rnd * 4.5;
        const hVar = det.h * (0.85 + rnd * 0.3);
        const col = (severity === 2) ? Cesium.Color.RED
                  : (severity === 1) ? Cesium.Color.ORANGE
                  : (det.cls === 'forest')
                      ? Cesium.Color.fromBytes(34 + Math.floor(rnd * 20), 108 + Math.floor(rnd * 30), 46, 255)
                      : Cesium.Color.fromBytes(95, 138 + Math.floor(rnd * 20), 62, 255);
        treeInstances.push(new Cesium.GeometryInstance({
          geometry: new Cesium.CylinderGeometry({
            length: hVar + 2.0,
            topRadius: 0.0,
            bottomRadius: rad,
            slices: 7,
            vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT
          }),
          modelMatrix: mat,
          attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(col) }
        }));
        treeCount++;
      }
    }
  }

  const showNow = document.getElementById('chkClutter').checked;
  if (treeInstances.length) {
    const tp = viewer.scene.primitives.add(new Cesium.Primitive({
      geometryInstances: treeInstances,
      appearance: new Cesium.PerInstanceColorAppearance({ translucent: false, closed: true }),
      show: showNow
    }));
    clutterPrimitives.push(tp);
  }
  if (bldgInstances.length) {
    const bp = viewer.scene.primitives.add(new Cesium.Primitive({
      geometryInstances: bldgInstances,
      appearance: new Cesium.PerInstanceColorAppearance({ translucent: false, closed: true }),
      show: showNow
    }));
    clutterPrimitives.push(bp);
  }

  let msg = 'Clutter: ' + treeCount + ' trees, ' + bldgCount + ' buildings';
  if (hitF60 > 0) {
    msg += ' | ' + hitF60 + ' in 60% F1 (red)';
    statusEl.style.color = '#ff7b72';
  } else if (hitF100 > 0) {
    msg += ' | ' + hitF100 + ' in 100% F1 (orange)';
    statusEl.style.color = '#f0883e';
  } else {
    msg += ' | Clear of Fresnel zone';
  }
  statusEl.textContent = msg;
}

// 5. Camera Presets & Fly-Along Animation
function lookBetween(pFrom, pTo, elevOffset) {
  const camPos = Cesium.Cartesian3.fromDegrees(pFrom.lon, pFrom.lat, pFrom.alt + elevOffset);
  const tgtPos = Cesium.Cartesian3.fromDegrees(pTo.lon, pTo.lat, pTo.alt);
  const enu = Cesium.Transforms.eastNorthUpToFixedFrame(camPos);
  const inv = Cesium.Matrix4.inverse(enu, new Cesium.Matrix4());
  const diff = Cesium.Cartesian3.subtract(tgtPos, camPos, new Cesium.Cartesian3());
  const local = Cesium.Matrix4.multiplyByPointAsVector(inv, diff, new Cesium.Cartesian3());
  const heading = Math.atan2(local.x, local.y);
  const pitch = Math.atan2(local.z, Math.hypot(local.x, local.y));
  viewer.camera.setView({ destination: camPos, orientation: { heading, pitch, roll: 0 } });
}

function viewOverview() {
  const mid = pathSample(0.5);
  viewer.camera.flyTo({
    destination: Cesium.Cartesian3.fromDegrees(mid.lon, mid.lat, mid.alt + Math.max(1500, LINK.distM * 0.85)),
    orientation: { heading: LINK.az1 * RAD, pitch: -0.95, roll: 0 },
    duration: 1.0
  });
}

function viewFromEndpoint(fStart, fLook) {
  stopFly();
  lookBetween(pathSample(fStart), pathSample(fLook), Math.max(35, LINK.distM * 0.01));
}

let flying = false, progress = 0.0, lastTs = 0;
const slider = document.getElementById('pathSlider');
const pctLbl = document.getElementById('pctLbl');
const btnFly = document.getElementById('btnFly');

function setCameraAt(f) {
  const fClamp = Math.min(0.96, Math.max(0.0, f));
  const pA = pathSample(fClamp);
  const pB = pathSample(Math.min(1.0, fClamp + 0.04));
  lookBetween(pA, pB, Math.max(20, pA.r1 * 1.4));
  slider.value = Math.round(f * 1000);
  pctLbl.textContent = (f * 100).toFixed(1) + '%';
}

function stopFly() {
  flying = false;
  btnFly.textContent = '\u25B6 Fly Along Path';
}

viewer.scene.preUpdate.addEventListener(() => {
  if (!flying) return;
  const now = performance.now();
  const dt = lastTs ? (now - lastTs) / 1000 : 0;
  lastTs = now;
  progress += dt / 16.0;
  if (progress >= 0.96) { progress = 0.96; setCameraAt(progress); stopFly(); return; }
  setCameraAt(progress);
});

btnFly.onclick = () => {
  if (flying) { stopFly(); return; }
  if (progress >= 0.95) progress = 0.0;
  lastTs = performance.now();
  flying = true;
  btnFly.textContent = '\u23F8 Pause';
};

slider.oninput = () => {
  stopFly();
  progress = slider.value / 1000.0;
  setCameraAt(progress);
};

document.getElementById('btnTx').onclick   = () => { progress = 0.0; slider.value = 0; pctLbl.textContent = '0.0%'; viewFromEndpoint(0.0, 0.25); };
document.getElementById('btnRx').onclick   = () => { progress = 1.0; slider.value = 1000; pctLbl.textContent = '100.0%'; viewFromEndpoint(1.0, 0.75); };
document.getElementById('btnOver').onclick = () => { stopFly(); viewOverview(); };

document.getElementById('chk100').onchange     = e => { f100.prim.show = e.target.checked; };
document.getElementById('chk60').onchange      = e => { f60.prim.show  = e.target.checked; };
document.getElementById('chkRings').onchange   = e => { ringCollection.show = e.target.checked; };
document.getElementById('chkClutter').onchange = e => {
  for (const p of clutterPrimitives) p.show = e.target.checked;
  if (e.target.checked && !clutterBuilt) buildClutterCorridor();
};

viewer.scene.canvas.addEventListener('pointerdown', stopFly);
viewer.scene.canvas.addEventListener('wheel', stopFly, { passive: true });

viewFromEndpoint(0.0, 0.25);
if (LINK.clutterAuto) {
  buildClutterCorridor();
} else {
  document.getElementById('clutterStatus').textContent = 'Clutter disabled (enable checkbox to scan)';
}
</script>
</body>
</html>
END_HTML

# ---------------- Perl Helpers ----------------

sub parse_query_string {
    my ($qs) = @_;
    my %p;
    for my $pair (split /&/, $qs) {
        my ($k, $v) = split /=/, $pair, 2;
        next unless defined $k;
        for ($k, $v) {
            $_ //= '';
            tr/+/ /;
            s/%([0-9A-Fa-f]{2})/chr(hex($1))/eg;
        }
        $p{$k} = $v;
    }
    return %p;
}

sub num_param {
    my ($v) = @_;
    return undef unless defined $v && $v =~ /^\s*([+-]?\d+(?:\.\d+)?)\s*$/;
    return 0.0 + $1;
}

sub clean_label {
    my ($s) = @_;
    $s =~ s/[\x00-\x1f\x7f]//g;
    $s = substr($s, 0, 48);
    return length($s) ? $s : 'Site';
}

sub html_esc {
    my ($s) = @_;
    $s =~ s/&/&amp;/g; $s =~ s/</&lt;/g; $s =~ s/>/&gt;/g;
    $s =~ s/"/&quot;/g; $s =~ s/'/&#39;/g;
    return $s;
}

sub js_str {
    my ($s) = @_;
    $s =~ s/\\/\\\\/g; $s =~ s/"/\\"/g; $s =~ s/</\\u003c/g; $s =~ s/>/\\u003e/g;
    return $s;
}

sub latlon_to_pixel {
    my ($lat, $lon, $z) = @_;
    $lat =  85.05112878 if $lat >  85.05112878;
    $lat = -85.05112878 if $lat < -85.05112878;
    my $n = 2 ** $z;
    my $r = $lat * PI / 180.0;
    return (
        (($lon + 180.0) / 360.0 * $n) * 256.0,
        ((1.0 - log(sin($r)/cos($r) + 1.0/cos($r)) / PI) / 2.0 * $n) * 256.0
    );
}

sub link_metrics {
    my ($la1, $lo1, $la2, $lo2) = map { $_ * PI / 180.0 } @_;
    my $a = sin(($la2-$la1)/2)**2 + cos($la1)*cos($la2)*sin(($lo2-$lo1)/2)**2;
    my $dist = 2.0 * EARTH_RADIUS_M * atan2(sqrt($a), sqrt(1 - $a));
    return ($dist, bearing_rad($la1,$lo1,$la2,$lo2), bearing_rad($la2,$lo2,$la1,$lo1));
}

sub bearing_rad {
    my ($la1,$lo1,$la2,$lo2) = @_;
    my $dlon = $lo2 - $lo1;
    my $deg  = atan2(sin($dlon)*cos($la2), cos($la1)*sin($la2) - sin($la1)*cos($la2)*cos($dlon)) * 180.0 / PI;
    $deg += 360.0 if $deg < 0;
    return $deg;
}

sub sample_terrarium_m {
    my ($ua, $z, $lat, $lon, $cache, $mem) = @_;
    my ($gx, $gy) = latlon_to_pixel($lat, $lon, $z);
    my ($tx, $ty) = (floor($gx / 256), floor($gy / 256));
    my ($px, $py) = (int($gx) - $tx * 256, int($gy) - $ty * 256);
    my $key = "$z/$tx/$ty";
    if (!exists $mem->{$key}) {
        my $dir = "$cache/terrarium/$z/$tx";
        make_path($dir) unless -d $dir;
        my $cf = "$dir/$ty.tile";
        my $data;
        if (-f $cf && -s $cf) {
            open my $fh, '<:raw', $cf; local $/; $data = <$fh>; close $fh;
        } else {
            (my $u = $TERRARIUM_URL) =~ s/\{z\}/$z/; $u =~ s/\{x\}/$tx/; $u =~ s/\{y\}/$ty/;
            my $resp = $ua->get($u);
            if ($resp->is_success) {
                $data = $resp->content;
                if (open my $fh, '>:raw', $cf) { print $fh $data; close $fh; }
            }
        }
        $mem->{$key} = (defined $data && substr($data,0,8) eq "\x89PNG\r\n\x1a\n")
            ? GD::Image->newFromPngData($data, 1) : undef;
    }
    my $tile = $mem->{$key} or return 0.0;
    my ($r, $g, $b) = $tile->rgb($tile->getPixel($px, $py));
    return ($r * 256.0 + $g + $b / 256.0) - 32768.0;
}

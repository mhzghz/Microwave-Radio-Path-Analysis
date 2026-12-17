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
my $clutter_mode    = 'auto';
my $osm_enabled     = 1;
my $tree_h          = 15.0;
my $bldg_h          = 10.0;
my $cache_dir       = '/tmp/rf_tile_cache';

my $is_cgi = defined $ENV{GATEWAY_INTERFACE};
my %q      = $is_cgi ? parse_query_string($ENV{QUERY_STRING} // '') : ();

if ($is_cgi) {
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
    $osm_enabled  = (defined $q{osm} && $q{osm} eq '0') ? 0 : 1;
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
        'osm!'      => \$osm_enabled,
        'tree-h=f'  => \$tree_h,
        'bldg-h=f'  => \$bldg_h,
        'cache=s'   => \$cache_dir,
    ) or die "Usage: $0 --lat1 <lat> --lon1 <lon> --lat2 <lat> --lon2 <lon> [--h1 25 --h2 25 --freq 5.8]\n";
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

my $ua = LWP::UserAgent->new(timeout => 22, agent => 'RFLink3DViewer/1.6 (perl-cgi-rf-tool)');

# Same-origin CGI endpoint for OSM buildings (Postpass -> VK Overpass -> overpass-api.de, cached on disk)
if ($is_cgi && $q{fetch_osm}) {
    my ($dist_m) = link_metrics($lat1, $lon1, $lat2, $lon2);
    my $json = fetch_osm_cached($ua, $lat1, $lon1, $lat2, $lon2, $dist_m, $cache_dir);
    if (defined $json) {
        print "Content-Type: application/json; charset=UTF-8\r\n\r\n";
        print $json;
    } else {
        print "Status: 502 Bad Gateway\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n";
        print '{"error":"OSM Postpass/Overpass servers unavailable"}';
    }
    exit 0;
}

my %mem;
my $g1_m = sample_terrarium_m($ua, 14, $lat1, $lon1, $cache_dir, \%mem);
my $g2_m = sample_terrarium_m($ua, 14, $lat2, $lon2, $cache_dir, \%mem);

my ($dist_m, $az1, $az2) = link_metrics($lat1, $lon1, $lat2, $lon2);
my $lambda_m = C_GHZ_M / $freq_ghz;
my $max_r1   = 0.5 * sqrt($lambda_m * $dist_m);

my $j_name1  = js_str($name1);
my $j_name2  = js_str($name2);
my $h_name1  = html_esc($name1);
my $h_name2  = html_esc($name2);
my $cgi_self = $is_cgi ? js_str($ENV{SCRIPT_NAME} // 'rf3d.pl') : '';

my $title_str = sprintf('%s to %s (%.2f km, %.2f GHz)', $h_name1, $h_name2, $dist_m / 1000.0, $freq_ghz);
my $hud_title = "$h_name1 &rarr; $h_name2";
my $hud_meta  = sprintf(
    'Distance: <b>%.2f km (%.2f mi)</b><br/>'
  . 'Freq: <b>%.2f GHz</b> | Max F1 Radius: <b>%.1f m</b> | K=%.2f<br/>'
  . '%s: %.0fm+%.0fm | %s: %.0fm+%.0fm | Az: %.1f&deg; / %.1f&deg;',
    $dist_m / 1000.0, $dist_m * 0.000621371,
    $freq_ghz, $max_r1, $k_factor,
    $h_name1, $g1_m, $h1, $h_name2, $g2_m, $h2, $az1, $az2
);

my $link_json = sprintf(
    '{"lat1":%.7f,"lon1":%.7f,"g1":%.2f,"h1":%.2f,"name1":"%s",'
  . '"lat2":%.7f,"lon2":%.7f,"g2":%.2f,"h2":%.2f,"name2":"%s",'
  . '"freqGhz":%.4f,"kFactor":%.5f,"distM":%.2f,"az1":%.2f,'
  . '"clutterAuto":%s,"osmEnabled":%s,"treeH":%.1f,"bldgH":%.1f,"cgiUrl":"%s"}',
    $lat1, $lon1, $g1_m, $h1, $j_name1,
    $lat2, $lon2, $g2_m, $h2, $j_name2,
    $freq_ghz, $k_factor, $dist_m, $az1,
    ($clutter_mode eq 'auto' ? 'true' : 'false'),
    ($osm_enabled ? 'true' : 'false'),
    $tree_h, $bldg_h, $cgi_self
);

my $clutter_chk = ($clutter_mode eq 'auto') ? 'checked' : '';
my $osm_chk     = $osm_enabled ? 'checked' : '';

my $html = <<'END_HTML';
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>3D RF Path: __TITLE__</title>
  <script>
    window.CESIUM_BASE_URL = 'https://cdn.jsdelivr.net/npm/cesium@1.146.0/Build/Cesium/';
    window.__rfBootErr = null;
    function showBootErr(msg) {
      window.__rfBootErr = msg;
      var b = document.getElementById('errBox');
      if (b) { b.style.display = 'block'; b.textContent = msg; }
    }
    window.addEventListener('error', function (e) {
      showBootErr('JS Error: ' + (e.message || 'unknown error') + (e.lineno ? ' (line ' + e.lineno + ')' : ''));
    });
    window.addEventListener('unhandledrejection', function (e) {
      var r = e.reason;
      showBootErr('Async Error: ' + (r && r.message ? r.message : String(r)));
    });
  </script>
  <link href="https://cdn.jsdelivr.net/npm/cesium@1.146.0/Build/Cesium/Widgets/widgets.css" rel="stylesheet" />
  <script src="https://cdn.jsdelivr.net/npm/cesium@1.146.0/Build/Cesium/Cesium.js"
          onerror="showBootErr('Failed to load Cesium.js from cdn.jsdelivr.net.')"></script>
  <style>
    html, body, #cesiumContainer { width: 100%; height: 100%; margin: 0; padding: 0; overflow: hidden; background: #0d1117; font-family: system-ui, -apple-system, sans-serif; }
    #hud {
      position: absolute; top: 12px; left: 12px; z-index: 20;
      background: rgba(15, 20, 28, 0.88); color: #eef2f6;
      border: 1px solid rgba(255,255,255,0.16); border-radius: 10px;
      padding: 12px 14px; max-width: 420px; backdrop-filter: blur(6px);
      box-shadow: 0 6px 24px rgba(0,0,0,0.45); font-size: 13px;
    }
    #hud h1 { margin: 0 0 6px; font-size: 15px; font-weight: 600; color: #fff; }
    .meta { color: #b8c4d0; line-height: 1.45; margin-bottom: 8px; }
    #clutterStatus { font-size: 12px; color: #7ee787; margin-bottom: 8px; line-height: 1.35; }
    #errBox { display: none; font-size: 12px; color: #ffdcd7; background: rgba(180,30,30,0.55); border: 1px solid #f85149; border-radius: 6px; padding: 6px 8px; margin-bottom: 8px; word-break: break-word; }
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
    <h1>__HUD_TITLE__</h1>
    <div id="errBox"></div>
    <div class="meta">__HUD_META__</div>
    <div id="clutterStatus">Step 1/4: Checking CesiumJS...</div>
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
      <label><input id="chkOsm"     type="checkbox" __OSM_CHK__ /> OSM Bldgs</label>
      <label><input id="chkClutter" type="checkbox" __CLUTTER_CHK__ /> Trees/Fallback</label>
    </div>
  </div>

<script>
(function () {
  var statusEl = document.getElementById('clutterStatus');
  if (window.__rfBootErr) showBootErr(window.__rfBootErr);
  if (window.location.protocol === 'file:') {
    showBootErr('Opened via file:// -- browsers block WebWorkers from file://. Serve with "python3 -m http.server 8000" and open http://localhost:8000/...');
  }
  if (typeof Cesium === 'undefined') {
    showBootErr('CesiumJS failed to load.');
    statusEl.textContent = 'Stopped at Step 1/4.';
    return;
  }

  var LINK = __LINK_JSON__;

  // 1. Tile Loaders (AWS Terrarium DEM + Esri Satellite RGB)
  var demCache = new Map();
  var satCache = new Map();

  function loadTileRGBA(url, cacheMap, key) {
    if (cacheMap.has(key)) return cacheMap.get(key);
    var p = new Promise(function (resolve) {
      var img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = function () {
        try {
          var c = document.createElement('canvas');
          c.width = 256; c.height = 256;
          var ctx = c.getContext('2d', { willReadFrequently: true });
          ctx.drawImage(img, 0, 0);
          resolve(ctx.getImageData(0, 0, 256, 256).data);
        } catch (e) { resolve(null); }
      };
      img.onerror = function () { resolve(null); };
      img.src = url;
    });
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

  statusEl.textContent = 'Step 2/4: Creating 3D globe...';

  var TILE_DIM = 64;
  var terrariumProvider = new Cesium.CustomHeightmapTerrainProvider({
    width: TILE_DIM,
    height: TILE_DIM,
    tilingScheme: new Cesium.WebMercatorTilingScheme(),
    credit: 'Terrain: AWS Terrarium (USGS 3DEP / SRTM)',
    callback: async function (x, y, level) {
      var heights = new Float32Array(TILE_DIM * TILE_DIM);
      var z = level, tx = x, ty = y, subX = 0, subY = 0, subSize = 256;
      if (level > 15) {
        var dz = level - 15;
        z = 15; tx = x >> dz; ty = y >> dz;
        var across = 1 << dz;
        subX = (x & (across - 1)) * (256 / across);
        subY = (y & (across - 1)) * (256 / across);
        subSize = 256 / across;
      }
      var rgba = await getTerrariumPixels(z, tx, ty);
      if (!rgba) return heights;
      var step = subSize / TILE_DIM;
      for (var row = 0; row < TILE_DIM; row++) {
        var py = Math.min(255, Math.floor(subY + row * step));
        for (var col = 0; col < TILE_DIM; col++) {
          var px = Math.min(255, Math.floor(subX + col * step));
          var idx = (py * 256 + px) * 4;
          heights[row * TILE_DIM + col] = (rgba[idx] * 256 + rgba[idx + 1] + rgba[idx + 2] / 256) - 32768;
        }
      }
      return heights;
    }
  });

  var viewer;
  try {
    viewer = new Cesium.Viewer('cesiumContainer', {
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
  } catch (e) {
    showBootErr('Cesium Viewer failed: ' + (e.message || String(e)));
    return;
  }

  viewer.scene.globe.depthTestAgainstTerrain = true;
  viewer.scene.renderError.addEventListener(function (scene, err) {
    showBootErr('Cesium Render Error: ' + (err && err.message ? err.message : String(err)));
  });

  statusEl.textContent = 'Step 3/4: Building RF beam & Fresnel tubes...';

  // 2. Great-circle + K-factor Ray + Fresnel Meshes
  var RAD = Math.PI / 180;
  var R_EARTH = 6371000.0;
  var LAMBDA = 0.299792458 / LINK.freqGhz;
  var SLICES = 48;
  var SIDES = 20;

  var la1 = LINK.lat1 * RAD, lo1 = LINK.lon1 * RAD;
  var la2 = LINK.lat2 * RAD, lo2 = LINK.lon2 * RAD;
  var aGC = Math.pow(Math.sin((la2 - la1) / 2), 2) + Math.cos(la1) * Math.cos(la2) * Math.pow(Math.sin((lo2 - lo1) / 2), 2);
  var dGC = 2 * Math.atan2(Math.sqrt(aGC), Math.sqrt(1 - aGC));
  var sinD = Math.sin(dGC);
  var txAlt = LINK.g1 + LINK.h1;
  var rxAlt = LINK.g2 + LINK.h2;

  function pathSample(f) {
    var lat, lon;
    if (dGC < 1e-9) {
      lat = LINK.lat1; lon = LINK.lon1;
    } else {
      var A = Math.sin((1 - f) * dGC) / sinD;
      var B = Math.sin(f * dGC) / sinD;
      var x = A * Math.cos(la1) * Math.cos(lo1) + B * Math.cos(la2) * Math.cos(lo2);
      var y = A * Math.cos(la1) * Math.sin(lo1) + B * Math.cos(la2) * Math.sin(lo2);
      var z = A * Math.sin(la1) + B * Math.sin(la2);
      lat = Math.atan2(z, Math.sqrt(x * x + y * y)) / RAD;
      lon = Math.atan2(y, x) / RAD;
    }
    var d1 = f * LINK.distM;
    var d2 = (1 - f) * LINK.distM;
    var bulge = (d1 * d2) / (2 * LINK.kFactor * R_EARTH);
    var alt = (1 - f) * txAlt + f * rxAlt - bulge;
    var r1 = Math.sqrt(LAMBDA * d1 * d2 / LINK.distM);
    return { lat: lat, lon: lon, alt: alt, r1: r1 };
  }

  function localAzimuth(pA, pB) {
    var a1 = pA.lat * RAD, o1 = pA.lon * RAD;
    var a2 = pB.lat * RAD, o2 = pB.lon * RAD;
    return Math.atan2(Math.sin(o2 - o1) * Math.cos(a2), Math.cos(a1) * Math.sin(a2) - Math.sin(a1) * Math.cos(a2) * Math.cos(o2 - o1));
  }

  var samples = [];
  for (var si = 0; si <= SLICES; si++) samples.push(pathSample(si / SLICES));

  function buildFresnelMesh(scale, color) {
    var positions = new Float64Array((SLICES + 1) * SIDES * 3);
    var indices = new Uint16Array(SLICES * SIDES * 6);
    var ringLines = [];

    for (var i = 0; i <= SLICES; i++) {
      var p = samples[i];
      var az = (i < SLICES) ? localAzimuth(p, samples[i + 1]) : localAzimuth(samples[i - 1], p);
      var ePerp = Math.cos(az), nPerp = -Math.sin(az);
      var cosLat = Math.max(0.01, Math.abs(Math.cos(p.lat * RAD)));
      var rad = p.r1 * scale;
      var ringPts = [];

      for (var j = 0; j < SIDES; j++) {
        var ang = 2 * Math.PI * j / SIDES;
        var dp = rad * Math.cos(ang), du = rad * Math.sin(ang);
        var vlat = p.lat + (dp * nPerp) / 111320.0;
        var vlon = p.lon + (dp * ePerp) / (111320.0 * cosLat);
        var c3 = Cesium.Cartesian3.fromDegrees(vlon, vlat, p.alt + du);
        var vIdx = (i * SIDES + j) * 3;
        positions[vIdx] = c3.x; positions[vIdx + 1] = c3.y; positions[vIdx + 2] = c3.z;
        if (i % 4 === 0 && i > 0 && i < SLICES) ringPts.push(c3);
      }
      if (ringPts.length) { ringPts.push(ringPts[0]); ringLines.push(ringPts); }
    }

    var k = 0;
    for (var ii = 0; ii < SLICES; ii++) {
      for (var jj = 0; jj < SIDES; jj++) {
        var jn = (jj + 1) % SIDES;
        var a = ii * SIDES + jj, b = ii * SIDES + jn;
        var c = (ii + 1) * SIDES + jn, d = (ii + 1) * SIDES + jj;
        indices[k++] = a; indices[k++] = b; indices[k++] = c;
        indices[k++] = a; indices[k++] = c; indices[k++] = d;
      }
    }

    var geom = new Cesium.Geometry({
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

    var prim = viewer.scene.primitives.add(new Cesium.Primitive({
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
    return { prim: prim, ringLines: ringLines };
  }

  var f100 = buildFresnelMesh(1.0, Cesium.Color.DODGERBLUE.withAlpha(0.24));
  var f60  = buildFresnelMesh(0.6, Cesium.Color.ORANGE.withAlpha(0.32));

  var ringCollection = viewer.scene.primitives.add(new Cesium.PolylineCollection());
  f100.ringLines.forEach(function (pts) {
    ringCollection.add({ positions: pts, width: 1.0, material: Cesium.Material.fromType('Color', { color: Cesium.Color.LIGHTSKYBLUE.withAlpha(0.45) }) });
  });
  f60.ringLines.forEach(function (pts) {
    ringCollection.add({ positions: pts, width: 1.0, material: Cesium.Material.fromType('Color', { color: Cesium.Color.GOLD.withAlpha(0.55) }) });
  });

  viewer.entities.add({
    name: 'LOS Beam',
    polyline: {
      positions: samples.map(function (s) { return Cesium.Cartesian3.fromDegrees(s.lon, s.lat, s.alt); }),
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

  // 3. Shared Geometry & Clutter Helpers
  function latLonToGlobalPx(lat, lon, z) {
    var clat = Math.max(-85.05112878, Math.min(85.05112878, lat));
    var n = Math.pow(2, z);
    var r = clat * RAD;
    return [
      ((lon + 180.0) / 360.0 * n) * 256.0,
      ((1.0 - Math.log(Math.sin(r) / Math.cos(r) + 1.0 / Math.cos(r)) / Math.PI) / 2.0 * n) * 256.0
    ];
  }

  async function sampleDemJS(z, lat, lon) {
    var gp = latLonToGlobalPx(lat, lon, z);
    var gx = gp[0], gy = gp[1];
    var n = Math.pow(2, z);
    var maxY = n * 256 - 1;
    var cy = Math.max(0, Math.min(maxY, Math.floor(gy)));
    var tx = ((Math.floor(gx / 256) % n) + n) % n;
    var ty = Math.floor(cy / 256);
    var px = Math.floor(gx) - Math.floor(gx / 256) * 256;
    var py = cy - ty * 256;
    var rgba = await getTerrariumPixels(z, tx, ty);
    if (!rgba) return 0.0;
    var idx = (py * 256 + px) * 4;
    return (rgba[idx] * 256 + rgba[idx + 1] + rgba[idx + 2] / 256) - 32768;
  }

  function checkFresnelProximity(lat, lon, topElev) {
    var bestF = 0, bestDist2 = 1e18;
    for (var i = 0; i <= SLICES; i++) {
      var s = samples[i];
      var cosL = Math.cos(s.lat * RAD);
      var dy = (lat - s.lat) * 111320.0;
      var dx = (lon - s.lon) * 111320.0 * cosL;
      var d2 = dx * dx + dy * dy;
      if (d2 < bestDist2) { bestDist2 = d2; bestF = i / SLICES; }
    }
    var p = pathSample(bestF);
    var perpDist = Math.sqrt(bestDist2);
    if (p.r1 <= 1.0 || perpDist > p.r1 * 1.15) return { severity: 0, perpDist: perpDist, clearanceM: p.alt - topElev };
    var vertMargin = p.alt - topElev;
    var radial = Math.hypot(perpDist, Math.max(0, vertMargin));
    var severity = (vertMargin <= 0 || radial < 0.6 * p.r1) ? 2 : (radial < p.r1) ? 1 : 0;
    return { severity: severity, perpDist: perpDist, clearanceM: vertMargin };
  }

  // 4. OpenStreetMap 3D Buildings (Geofabrik Postpass GeoJSON + Overpass Fallback)
  var osmPrimitive = null;
  var osmBuilt = false;
  var osmBldgBoxes = [];

  function parseOsmHeight(tags) {
    if (!tags) return { h: LINK.bldgH, src: 'default' };
    if (tags.height) {
      var s = String(tags.height).trim();
      var val = parseFloat(s);
      if (!isNaN(val)) {
        if (/ft|feet|'/i.test(s)) val *= 0.3048;
        if (val >= 2.5 && val <= 700) return { h: val, src: 'OSM height tag' };
      }
    }
    if (tags['building:levels']) {
      var lv = parseFloat(tags['building:levels']);
      if (!isNaN(lv) && lv > 0 && lv <= 180) return { h: lv * 3.5, src: lv + ' levels' };
    }
    var b = (tags.building || '').toLowerCase();
    if (/^(apartments|commercial|office|hotel|hospital|university|public)$/.test(b)) return { h: 14.0, src: 'type: ' + b };
    if (/^(industrial|warehouse|retail|school|church|supermarket)$/.test(b)) return { h: 9.0, src: 'type: ' + b };
    if (/^(house|detached|residential|semidetached_house|terrace|bungalow)$/.test(b)) return { h: 7.0, src: 'type: ' + b };
    if (/^(garage|shed|hut|carport|roof)$/.test(b)) return { h: 3.5, src: 'type: ' + b };
    return { h: LINK.bldgH, src: 'default ' + LINK.bldgH + 'm' };
  }

  function hasOsmBuildingNear(lat, lon, degTol) {
    for (var i = 0; i < osmBldgBoxes.length; i++) {
      var b = osmBldgBoxes[i];
      if (lat >= b[0] - degTol && lat <= b[1] + degTol && lon >= b[2] - degTol && lon <= b[3] + degTol) return true;
    }
    return false;
  }

  function buildPostpassSQL() {
    var minLat = 90, maxLat = -90, minLon = 180, maxLon = -180;
    var linePts = [];
    var nLine = Math.min(14, Math.max(2, Math.ceil(LINK.distM / 1500)));
    for (var i = 0; i <= nLine; i++) {
      var p = pathSample(i / nLine);
      if (p.lat < minLat) minLat = p.lat; if (p.lat > maxLat) maxLat = p.lat;
      if (p.lon < minLon) minLon = p.lon; if (p.lon > maxLon) maxLon = p.lon;
      linePts.push(p.lon.toFixed(5) + ' ' + p.lat.toFixed(5));
    }
    var pad = 0.0025;
    return "SELECT osm_id, tags, geom FROM postpass_polygon "
         + "WHERE tags ? 'building' "
         + "AND geom && st_makeenvelope(" + (minLon - pad).toFixed(5) + "," + (minLat - pad).toFixed(5) + ","
         + (maxLon + pad).toFixed(5) + "," + (maxLat + pad).toFixed(5) + ",4326) "
         + "AND ST_Intersects(geom, ST_Buffer(ST_GeomFromText('LINESTRING(" + linePts.join(',') + ")',4326), 0.0018)) "
         + "LIMIT 3500";
  }

  function buildFastBboxQL() {
    var nBoxes = Math.min(16, Math.max(2, Math.ceil(LINK.distM / 600)));
    var halfLat = (LINK.distM > 15000) ? 0.0028 : 0.0020;
    var midCos = Math.max(0.2, Math.cos(((LINK.lat1 + LINK.lat2) * 0.5) * RAD));
    var halfLon = halfLat / midCos;
    var seen = {}, clauses = [];
    for (var i = 0; i < nBoxes; i++) {
      var p = pathSample(nBoxes === 1 ? 0.5 : (i / (nBoxes - 1)));
      var box = (p.lat - halfLat).toFixed(4) + ',' + (p.lon - halfLon).toFixed(4) + ','
              + (p.lat + halfLat).toFixed(4) + ',' + (p.lon + halfLon).toFixed(4);
      if (seen[box]) continue;
      seen[box] = true;
      clauses.push('way["building"](' + box + ');');
    }
    return '[out:json][timeout:18];(' + clauses.join('') + ');out body geom;';
  }

  async function fetchJsonSafely(url, timeoutMs) {
    var ctrl = new AbortController();
    var timer = setTimeout(function () { ctrl.abort(); }, timeoutMs);
    try {
      var resp = await fetch(url, { signal: ctrl.signal });
      clearTimeout(timer);
      if (!resp.ok) return { json: null, err: 'HTTP ' + resp.status };
      var txt = await resp.text();
      if (!txt || txt.trim().charAt(0) !== '{') {
        return { json: null, err: 'Non-JSON response' };
      }
      return { json: JSON.parse(txt), err: null };
    } catch (e) {
      clearTimeout(timer);
      return { json: null, err: (e && e.name === 'AbortError') ? 'timeout' : (e.message || 'fetch failed') };
    }
  }

  function normalizeOsmFeatures(json) {
    var out = [];
    if (!json) return out;
    if (json.type === 'FeatureCollection' && Array.isArray(json.features)) {
      for (var i = 0; i < json.features.length; i++) {
        var f = json.features[i];
        if (!f || !f.geometry || !f.geometry.coordinates) continue;
        var props = f.properties || {};
        var tags  = props.tags || {};
        var id    = props.osm_id || i;
        if (f.geometry.type === 'Polygon') {
          var r = f.geometry.coordinates[0];
          if (r && r.length >= 3) {
            out.push({ id: id, tags: tags, pts: r.map(function (c) { return { lon: c[0], lat: c[1] }; }) });
          }
        } else if (f.geometry.type === 'MultiPolygon') {
          for (var pi = 0; pi < f.geometry.coordinates.length; pi++) {
            var rm = f.geometry.coordinates[pi][0];
            if (rm && rm.length >= 3) {
              out.push({ id: id + '_' + pi, tags: tags, pts: rm.map(function (c) { return { lon: c[0], lat: c[1] }; }) });
            }
          }
        }
      }
    } else if (Array.isArray(json.elements)) {
      for (var j = 0; j < json.elements.length; j++) {
        var el = json.elements[j];
        if (el.type === 'way' && Array.isArray(el.geometry) && el.geometry.length >= 3) {
          out.push({ id: el.id, tags: el.tags || {}, pts: el.geometry });
        }
      }
    }
    return out;
  }

  async function fetchOsmData() {
    if (LINK.cgiUrl) {
      var u = LINK.cgiUrl + '?fetch_osm=1&lat1=' + LINK.lat1 + '&lon1=' + LINK.lon1 + '&lat2=' + LINK.lat2 + '&lon2=' + LINK.lon2;
      var cr = await fetchJsonSafely(u, 23000);
      if (cr.json) return { json: cr.json, src: 'CGI', err: null };
    }

    var candidates = [
      { name: 'Postpass', url: 'https://postpass.geofabrik.de/api/0.2/interpreter?data=' + encodeURIComponent(buildPostpassSQL()) },
      { name: 'VK Overpass', url: 'https://maps.vk.com/osm/tools/overpass/api/interpreter?data=' + encodeURIComponent(buildFastBboxQL()) },
      { name: 'Overpass.de', url: 'https://overpass-api.de/api/interpreter?data=' + encodeURIComponent(buildFastBboxQL()) }
    ];

    var lastErr = 'no response';
    for (var i = 0; i < candidates.length; i++) {
      statusEl.textContent = 'Querying ' + candidates[i].name + ' for buildings...';
      var r = await fetchJsonSafely(candidates[i].url, 20000);
      if (r.json && (r.json.type === 'FeatureCollection' || Array.isArray(r.json.elements))) {
        return { json: r.json, src: candidates[i].name, err: null };
      }
      lastErr = candidates[i].name + ': ' + r.err;
    }
    return { json: null, src: null, err: lastErr };
  }

  async function fetchAndBuildOsmBuildings(demZ) {
    if (osmBuilt) return { count: osmBldgBoxes.length, hit60: 0, hit100: 0, ok: true };
    osmBuilt = true;

    var res = await fetchOsmData();
    if (!res.json) return { count: 0, hit60: 0, hit100: 0, ok: false, err: res.err };

    var bldgs = normalizeOsmFeatures(res.json);
    var instances = [];
    var hit60 = 0, hit100 = 0;

    for (var bi = 0; bi < bldgs.length; bi++) {
      var b = bldgs[bi];
      var pts = [];
      for (var gi = 0; gi < b.pts.length; gi++) {
        var g = b.pts[gi];
        if (!g || g.lat == null || g.lon == null) continue;
        if (!pts.length || Math.abs(pts[pts.length - 1].lat - g.lat) > 1e-7 || Math.abs(pts[pts.length - 1].lon - g.lon) > 1e-7) {
          pts.push(g);
        }
      }
      if (pts.length >= 3 && Math.abs(pts[0].lat - pts[pts.length - 1].lat) < 1e-7 && Math.abs(pts[0].lon - pts[pts.length - 1].lon) < 1e-7) {
        pts.pop();
      }
      if (pts.length < 3) continue;

      var area2 = 0, minLat = 90, maxLat = -90, minLon = 180, maxLon = -180, sLat = 0, sLon = 0;
      for (var pi = 0; pi < pts.length; pi++) {
        var pa = pts[pi], pb = pts[(pi + 1) % pts.length];
        area2 += pa.lon * pb.lat - pb.lon * pa.lat;
        if (pa.lat < minLat) minLat = pa.lat; if (pa.lat > maxLat) maxLat = pa.lat;
        if (pa.lon < minLon) minLon = pa.lon; if (pa.lon > maxLon) maxLon = pa.lon;
        sLat += pa.lat; sLon += pa.lon;
      }
      if (Math.abs(area2) < 1e-11) continue;

      var cLat = sLat / pts.length, cLon = sLon / pts.length;
      var centerProx = checkFresnelProximity(cLat, cLon, 0);
      if (centerProx.perpDist > 150) continue;

      var minG = 1e9, maxG = -1e9, sumG = 0, gCnt = 0;
      var sampleStep = Math.max(1, Math.floor(pts.length / 4));
      for (var vi = 0; vi < pts.length; vi += sampleStep) {
        var ge = await sampleDemJS(demZ, pts[vi].lat, pts[vi].lon);
        if (ge < minG) minG = ge; if (ge > maxG) maxG = ge;
        sumG += ge; gCnt++;
      }
      var cG = await sampleDemJS(demZ, cLat, cLon);
      if (cG < minG) minG = cG; if (cG > maxG) maxG = cG;
      var avgG = (sumG + cG) / (gCnt + 1);

      var hInfo = parseOsmHeight(b.tags);
      var baseElev = minG - 2.0;
      var topElev  = Math.max(maxG + 2.0, avgG + hInfo.h);

      var flatDeg = [];
      for (var fi = 0; fi < pts.length; fi++) { flatDeg.push(pts[fi].lon, pts[fi].lat); }

      var builtGeom = null;
      try {
        var pg = new Cesium.PolygonGeometry({
          polygonHierarchy: new Cesium.PolygonHierarchy(Cesium.Cartesian3.fromDegreesArray(flatDeg)),
          height: baseElev,
          extrudedHeight: topElev,
          vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT
        });
        builtGeom = Cesium.PolygonGeometry.createGeometry(pg);
      } catch (e) { builtGeom = null; }
      if (!builtGeom) continue;

      osmBldgBoxes.push([minLat, maxLat, minLon, maxLon]);

      var worst = checkFresnelProximity(cLat, cLon, topElev);
      for (var wi = 0; wi < pts.length; wi += sampleStep) {
        var wv = checkFresnelProximity(pts[wi].lat, pts[wi].lon, topElev);
        if (wv.severity > worst.severity || (wv.severity === worst.severity && wv.clearanceM < worst.clearanceM)) worst = wv;
      }
      if (worst.severity === 2) hit60++;
      else if (worst.severity === 1) hit100++;

      var col = (worst.severity === 2) ? Cesium.Color.CRIMSON
              : (worst.severity === 1) ? Cesium.Color.DARKORANGE
              : Cesium.Color.fromBytes(186, 196, 208, 255);

      var bTitle = (b.tags && b.tags.name) ? b.tags.name : ('OSM Building #' + b.id);
      var bDesc = 'Height: <b>' + hInfo.h.toFixed(1) + ' m</b> (' + hInfo.src + ')<br/>'
                + 'Roof AMSL: <b>' + topElev.toFixed(1) + ' m</b><br/>'
                + 'Building tag: ' + ((b.tags && b.tags.building) ? b.tags.building : 'yes') + '<br/>'
                + 'Fresnel status: <b>' + (worst.severity === 2 ? 'INTRUDES 60% F1' : worst.severity === 1 ? 'INTRUDES 100% F1' : 'Clear') + '</b>';

      instances.push(new Cesium.GeometryInstance({
        geometry: builtGeom,
        id: { isOsmBldg: true, name: bTitle, desc: bDesc },
        attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(col) }
      }));
    }

    if (instances.length) {
      osmPrimitive = viewer.scene.primitives.add(new Cesium.Primitive({
        geometryInstances: instances,
        asynchronous: false,
        show: document.getElementById('chkOsm').checked,
        appearance: new Cesium.PerInstanceColorAppearance({ closed: true, translucent: false })
      }));
    }
    return { count: instances.length, hit60: hit60, hit100: hit100, ok: true, src: res.src };
  }

  var clickHandler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
  clickHandler.setInputAction(function (movement) {
    var picked = viewer.scene.pick(movement.position);
    if (picked && picked.id && picked.id.isOsmBldg) {
      viewer.selectedEntity = new Cesium.Entity({ name: picked.id.name, description: picked.id.desc });
    }
  }, Cesium.ScreenSpaceEventType.LEFT_CLICK);

  // 5. Satellite Trees + Unmapped Urban Fallback
  var clutterPrimitives = [];
  var satClutterBuilt = false;

  async function classifySatPatchJS(z, lat, lon, slope) {
    var gp = latLonToGlobalPx(lat, lon, z);
    var cx = Math.floor(gp[0]), cy = Math.floor(gp[1]);
    var n = Math.pow(2, z);
    var maxY = n * 256 - 1;
    var sr = 0, sg = 0, sb = 0, sy = 0, sy2 = 0, cnt = 0;

    for (var dy = -3; dy <= 3; dy++) {
      var pyG = Math.max(0, Math.min(maxY, cy + dy));
      var ty = Math.floor(pyG / 256);
      var py = pyG - ty * 256;
      for (var dx = -3; dx <= 3; dx++) {
        var pxG = cx + dx;
        var txRaw = Math.floor(pxG / 256);
        var tx = ((txRaw % n) + n) % n;
        var px = pxG - txRaw * 256;
        var rgba = await getSatPixels(z, tx, ty);
        if (!rgba) continue;
        var idx = (py * 256 + px) * 4;
        var r = rgba[idx], g = rgba[idx + 1], b = rgba[idx + 2];
        var lum = 0.299 * r + 0.587 * g + 0.114 * b;
        sr += r; sg += g; sb += b; sy += lum; sy2 += lum * lum;
        cnt++;
      }
    }
    if (!cnt) return null;

    var mr = sr / cnt, mg = sg / cnt, mb = sb / cnt, my = sy / cnt;
    var sigmaY = Math.sqrt(Math.max(0, sy2 / cnt - my * my));
    var exg = (2 * mg - mr - mb) / (mr + mg + mb + 1);
    var span = Math.max(mr, mg, mb) - Math.min(mr, mg, mb);

    if (mb > mr + 6 && mb >= mg && my < 100 && sigmaY < 12) return null;
    if (my > 210 && span < 25) return null;
    if ((exg > 0.035 && my < 125 && (sigmaY >= 8 || my < 85))
        || (mg > mr + 3 && mg > mb + 3 && my < 95)) {
      return { cls: 'forest', h: LINK.treeH };
    }
    if ((exg > 0.015 && sigmaY >= 13 && my < 145)
        || (mg >= mr && exg > 0.05 && sigmaY >= 11)) {
      return { cls: 'scrub', h: LINK.treeH * 0.45 };
    }
    if (exg > 0.04) return null;
    if (slope < 0.18 && sigmaY >= 22 && my >= 75 && my <= 210 && exg < 0.025) {
      return { cls: 'urban', h: LINK.bldgH };
    }
    return null;
  }

  function hash01(a, b) {
    var s = Math.sin(a * 127.1 + b * 311.7) * 43758.5453123;
    return s - Math.floor(s);
  }

  async function runClutterPipeline() {
    var distKm = LINK.distM / 1000.0;
    var demZ = (distKm > 60) ? 12 : (distKm > 25) ? 13 : 14;
    var satZ = (distKm > 80) ? 14 : 15;
    var nAlong = Math.min(180, Math.max(60, Math.round(LINK.distM / 60)));

    statusEl.textContent = 'Step 4/4: Loading DEM terrain tiles...';
    var demPre = [];
    for (var i = 0; i <= nAlong; i += 2) {
      var p = pathSample(i / nAlong);
      var dp = latLonToGlobalPx(p.lat, p.lon, demZ);
      var dn = Math.pow(2, demZ);
      demPre.push(getTerrariumPixels(demZ, ((Math.floor(dp[0] / 256) % dn) + dn) % dn, Math.floor(dp[1] / 256)));
    }
    await Promise.all(demPre);

    var osmRes = { count: 0, hit60: 0, hit100: 0, ok: false };
    if (LINK.osmEnabled) {
      osmRes = await fetchAndBuildOsmBuildings(demZ);
    }

    var treeCount = 0, fbBldgCount = 0, satHit60 = 0, satHit100 = 0;
    if (LINK.clutterAuto) {
      satClutterBuilt = true;
      statusEl.textContent = 'Scanning satellite vegetation along corridor...';
      var satPre = [];
      for (var si2 = 0; si2 <= nAlong; si2 += 2) {
        var ps = pathSample(si2 / nAlong);
        var sp = latLonToGlobalPx(ps.lat, ps.lon, satZ);
        var sn = Math.pow(2, satZ);
        satPre.push(getSatPixels(satZ, ((Math.floor(sp[0] / 256) % sn) + sn) % sn, Math.floor(sp[1] / 256)));
      }
      await Promise.all(satPre);

      var stepM = LINK.distM / nAlong;
      var maxR1 = 0.5 * Math.sqrt(LAMBDA * LINK.distM);
      var laneStep = Math.max(20, Math.min(35, Math.max(22, maxR1 * 0.75)));
      var lanes = [-2, -1, 0, 1, 2];

      var treeInstances = [];
      var fbBldgInstances = [];

      for (var ci = 2; ci <= nAlong - 2; ci++) {
        var pc = pathSample(ci / nAlong);
        var pNext = pathSample(Math.min(1.0, (ci + 1) / nAlong));
        var pPrev = pathSample((ci - 1) / nAlong);
        var az = localAzimuth(pc, pNext);
        var ePerp = Math.cos(az), nPerp = -Math.sin(az);
        var cosLat = Math.max(0.01, Math.abs(Math.cos(pc.lat * RAD)));

        var gPrev = await sampleDemJS(demZ, pPrev.lat, pPrev.lon);
        var gNext = await sampleDemJS(demZ, pNext.lat, pNext.lon);
        var slope = Math.abs(gNext - gPrev) / (2 * stepM);

        for (var li = 0; li < lanes.length; li++) {
          var lane = lanes[li];
          var rnd = hash01(ci, lane);
          var offsetM = lane * laneStep + (rnd - 0.5) * (laneStep * 0.45);
          var clat = pc.lat + (offsetM * nPerp) / 111320.0;
          var clon = pc.lon + (offsetM * ePerp) / (111320.0 * cosLat);

          var det = await classifySatPatchJS(satZ, clat, clon, slope);
          if (!det) continue;

          if (hasOsmBuildingNear(clat, clon, 0.00018)) continue;
          if (det.cls === 'urban' && osmRes.ok && osmRes.count > 0 && hasOsmBuildingNear(clat, clon, 0.0005)) continue;

          var gElev = await sampleDemJS(demZ, clat, clon);
          var topElev = gElev + det.h;
          var prox = checkFresnelProximity(clat, clon, topElev);
          if (prox.severity === 2) satHit60++;
          else if (prox.severity === 1) satHit100++;

          var basePos = Cesium.Cartesian3.fromDegrees(clon, clat, gElev);
          var mat = Cesium.Transforms.eastNorthUpToFixedFrame(basePos);
          Cesium.Matrix4.multiplyByTranslation(mat, new Cesium.Cartesian3(0, 0, (det.h - 2.0) * 0.5), mat);

          if (det.cls === 'urban') {
            var bw = 13 + rnd * 8, bd = 13 + hash01(lane, ci) * 8;
            Cesium.Matrix4.multiplyByMatrix3(mat, Cesium.Matrix3.fromRotationZ(az + rnd * 0.4), mat);
            var bcol = (prox.severity === 2) ? Cesium.Color.CRIMSON
                     : (prox.severity === 1) ? Cesium.Color.DARKORANGE
                     : Cesium.Color.fromBytes(130, 142, 156, 255);
            fbBldgInstances.push(new Cesium.GeometryInstance({
              geometry: Cesium.BoxGeometry.fromDimensions({
                dimensions: new Cesium.Cartesian3(bw, bd, det.h + 2.0),
                vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT
              }),
              modelMatrix: mat,
              attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(bcol) }
            }));
            fbBldgCount++;
          } else {
            var rad = (det.cls === 'forest' ? 7.5 : 5.0) + rnd * 4.5;
            var hVar = det.h * (0.85 + rnd * 0.3);
            var tcol = (prox.severity === 2) ? Cesium.Color.RED
                     : (prox.severity === 1) ? Cesium.Color.ORANGE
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
              attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(tcol) }
            }));
            treeCount++;
          }
        }
      }

      var showSat = document.getElementById('chkClutter').checked;
      if (treeInstances.length) {
        clutterPrimitives.push(viewer.scene.primitives.add(new Cesium.Primitive({
          geometryInstances: treeInstances,
          appearance: new Cesium.PerInstanceColorAppearance({ translucent: false, closed: true }),
          show: showSat
        })));
      }
      if (fbBldgInstances.length) {
        clutterPrimitives.push(viewer.scene.primitives.add(new Cesium.Primitive({
          geometryInstances: fbBldgInstances,
          appearance: new Cesium.PerInstanceColorAppearance({ translucent: false, closed: true }),
          show: showSat
        })));
      }
    }

    var total60  = osmRes.hit60  + satHit60;
    var total100 = osmRes.hit100 + satHit100;
    var parts = [];
    if (LINK.osmEnabled) {
      parts.push(osmRes.ok ? ((osmRes.src || 'OSM') + ': ' + osmRes.count + ' bldgs') : ('OSM unavailable (' + (osmRes.err || 'fallback') + ')'));
    }
    if (LINK.clutterAuto) {
      var s = 'Sat: ' + treeCount + ' trees';
      if (fbBldgCount > 0) s += ', ' + fbBldgCount + ' est. bldgs';
      parts.push(s);
    }
    if (total60 > 0) {
      parts.push(total60 + ' in 60% F1 (red)');
      statusEl.style.color = '#ff7b72';
    } else if (total100 > 0) {
      parts.push(total100 + ' in 100% F1 (orange)');
      statusEl.style.color = '#f0883e';
    } else {
      parts.push('Clear of Fresnel zone');
      statusEl.style.color = '#7ee787';
    }
    statusEl.textContent = parts.join(' | ');
  }

  // 6. Camera Controls
  function lookBetween(pFrom, pTo, elevOffset) {
    var camPos = Cesium.Cartesian3.fromDegrees(pFrom.lon, pFrom.lat, pFrom.alt + elevOffset);
    var tgtPos = Cesium.Cartesian3.fromDegrees(pTo.lon, pTo.lat, pTo.alt);
    var enu = Cesium.Transforms.eastNorthUpToFixedFrame(camPos);
    var inv = Cesium.Matrix4.inverse(enu, new Cesium.Matrix4());
    var diff = Cesium.Cartesian3.subtract(tgtPos, camPos, new Cesium.Cartesian3());
    var local = Cesium.Matrix4.multiplyByPointAsVector(inv, diff, new Cesium.Cartesian3());
    var heading = Math.atan2(local.x, local.y);
    var pitch = Math.atan2(local.z, Math.hypot(local.x, local.y));
    viewer.camera.setView({ destination: camPos, orientation: { heading: heading, pitch: pitch, roll: 0 } });
  }

  function viewOverview() {
    var mid = pathSample(0.5);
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

  var flying = false, progress = 0.0, lastTs = 0;
  var slider = document.getElementById('pathSlider');
  var pctLbl = document.getElementById('pctLbl');
  var btnFly = document.getElementById('btnFly');

  function setCameraAt(f) {
    var fClamp = Math.min(0.96, Math.max(0.0, f));
    var pA = pathSample(fClamp);
    var pB = pathSample(Math.min(1.0, fClamp + 0.04));
    lookBetween(pA, pB, Math.max(20, pA.r1 * 1.4));
    slider.value = Math.round(f * 1000);
    pctLbl.textContent = (f * 100).toFixed(1) + '%';
  }

  function stopFly() {
    flying = false;
    btnFly.innerHTML = '&#9654; Fly Along Path';
  }

  viewer.scene.preUpdate.addEventListener(function () {
    if (!flying) return;
    var now = performance.now();
    var dt = lastTs ? (now - lastTs) / 1000 : 0;
    lastTs = now;
    progress += dt / 16.0;
    if (progress >= 0.96) { progress = 0.96; setCameraAt(progress); stopFly(); return; }
    setCameraAt(progress);
  });

  btnFly.onclick = function () {
    if (flying) { stopFly(); return; }
    if (progress >= 0.95) progress = 0.0;
    lastTs = performance.now();
    flying = true;
    btnFly.innerHTML = '&#9208; Pause';
  };

  slider.oninput = function () {
    stopFly();
    progress = slider.value / 1000.0;
    setCameraAt(progress);
  };

  document.getElementById('btnTx').onclick   = function () { progress = 0.0; slider.value = 0; pctLbl.textContent = '0.0%'; viewFromEndpoint(0.0, 0.25); };
  document.getElementById('btnRx').onclick   = function () { progress = 1.0; slider.value = 1000; pctLbl.textContent = '100.0%'; viewFromEndpoint(1.0, 0.75); };
  document.getElementById('btnOver').onclick = function () { stopFly(); viewOverview(); };

  document.getElementById('chk100').onchange   = function (e) { f100.prim.show = e.target.checked; };
  document.getElementById('chk60').onchange    = function (e) { f60.prim.show  = e.target.checked; };
  document.getElementById('chkRings').onchange = function (e) { ringCollection.show = e.target.checked; };
  document.getElementById('chkOsm').onchange   = function (e) {
    if (osmPrimitive) osmPrimitive.show = e.target.checked;
    if (e.target.checked && !osmBuilt) { LINK.osmEnabled = true; runClutterPipeline(); }
  };
  document.getElementById('chkClutter').onchange = function (e) {
    for (var i = 0; i < clutterPrimitives.length; i++) clutterPrimitives[i].show = e.target.checked;
    if (e.target.checked && !satClutterBuilt) { LINK.clutterAuto = true; runClutterPipeline(); }
  };

  viewer.scene.canvas.addEventListener('pointerdown', stopFly);
  viewer.scene.canvas.addEventListener('wheel', stopFly, { passive: true });

  viewFromEndpoint(0.0, 0.25);
  runClutterPipeline();
})();
</script>
</body>
</html>
END_HTML

$html =~ s/__TITLE__/$title_str/g;
$html =~ s/__HUD_TITLE__/$hud_title/g;
$html =~ s/__HUD_META__/$hud_meta/g;
$html =~ s/__LINK_JSON__/$link_json/g;
$html =~ s/__CLUTTER_CHK__/$clutter_chk/g;
$html =~ s/__OSM_CHK__/$osm_chk/g;

print "Content-Type: text/html; charset=UTF-8\r\n\r\n" if $is_cgi;
print $html;

# ---------------- Perl Helpers ----------------

sub fetch_osm_cached {
    my ($ua, $la1, $lo1, $la2, $lo2, $dist_m, $cache) = @_;
    my $key = sprintf('%.4f_%.4f_%.4f_%.4f', $la1, $lo1, $la2, $lo2);
    my $dir = "$cache/osm";
    eval { make_path($dir) unless -d $dir; };
    my $cf = "$dir/$key.json";

    if (-f $cf && -s $cf && (time - (stat($cf))[9]) < 86400) {
        if (open my $fh, '<:raw', $cf) {
            local $/; my $d = <$fh>; close $fh;
            return $d if $d =~ /"(?:features|elements)"/;
        }
    }

    # 1) Try Geofabrik Postpass first (fast PostGIS spatial corridor query)
    my ($min_lat, $max_lat) = ($la1 < $la2) ? ($la1, $la2) : ($la2, $la1);
    my ($min_lon, $max_lon) = ($lo1 < $lo2) ? ($lo1, $lo2) : ($lo2, $lo1);
    my $pad = 0.0025;
    my $sql = sprintf(
        "SELECT osm_id, tags, geom FROM postpass_polygon WHERE tags ? 'building' "
      . "AND geom && st_makeenvelope(%.5f,%.5f,%.5f,%.5f,4326) "
      . "AND ST_Intersects(geom, ST_Buffer(ST_GeomFromText('LINESTRING(%.5f %.5f,%.5f %.5f)',4326), 0.0018)) LIMIT 3500",
        $min_lon - $pad, $min_lat - $pad, $max_lon + $pad, $max_lat + $pad,
        $lo1, $la1, $lo2, $la2
    );
    my $pp = $ua->post('https://postpass.geofabrik.de/api/0.2/interpreter', { data => $sql });
    if ($pp->is_success && $pp->content =~ /"FeatureCollection"/) {
        if (-d $dir && open my $fh, '>:raw', $cf) { print $fh $pp->content; close $fh; }
        return $pp->content;
    }

    # 2) Fallback to VK Maps Overpass & overpass-api.de
    my $n_boxes = int($dist_m / 600) + 1;
    $n_boxes = 2 if $n_boxes < 2; $n_boxes = 16 if $n_boxes > 16;
    my $half_lat = ($dist_m > 15000) ? 0.0028 : 0.0020;
    my $mid_cos  = cos((($la1 + $la2) * 0.5) * PI / 180.0);
    $mid_cos = 0.2 if $mid_cos < 0.2;
    my $half_lon = $half_lat / $mid_cos;

    my (@clauses, %seen);
    for my $i (0 .. $n_boxes - 1) {
        my $f = ($n_boxes == 1) ? 0.5 : ($i / ($n_boxes - 1));
        my $lat = $la1 + ($la2 - $la1) * $f;
        my $lon = $lo1 + ($lo2 - $lo1) * $f;
        my $box = sprintf('%.4f,%.4f,%.4f,%.4f', $lat - $half_lat, $lon - $half_lon, $lat + $half_lat, $lon + $half_lon);
        next if $seen{$box}++;
        push @clauses, qq{way["building"]($box);};
    }
    my $ql = '[out:json][timeout:18];(' . join('', @clauses) . ');out body geom;';

    for my $ep (
        'https://maps.vk.com/osm/tools/overpass/api/interpreter',
        'https://overpass-api.de/api/interpreter'
    ) {
        my $resp = $ua->post($ep, { data => $ql });
        if ($resp->is_success && $resp->content =~ /"elements"/) {
            if (-d $dir && open my $fh, '>:raw', $cf) { print $fh $resp->content; close $fh; }
            return $resp->content;
        }
    }
    return undef;
}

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
        eval { make_path($dir) unless -d $dir; };
        my $cf = "$dir/$ty.tile";
        my $data;
        if (-f $cf && -s $cf) {
            if (open my $fh, '<:raw', $cf) { local $/; $data = <$fh>; close $fh; }
        } else {
            (my $u = $TERRARIUM_URL) =~ s/\{z\}/$z/; $u =~ s/\{x\}/$tx/; $u =~ s/\{y\}/$ty/;
            my $resp = $ua->get($u);
            if ($resp->is_success) {
                $data = $resp->content;
                if (-d $dir && open my $fh, '>:raw', $cf) { print $fh $data; close $fh; }
            }
        }
        $mem->{$key} = (defined $data && substr($data,0,8) eq "\x89PNG\r\n\x1a\n")
            ? GD::Image->newFromPngData($data, 1) : undef;
    }
    my $tile = $mem->{$key} or return 0.0;
    my ($r, $g, $b) = $tile->rgb($tile->getPixel($px, $py));
    return ($r * 256.0 + $g + $b / 256.0) - 32768.0;
}

#!/usr/bin/env perl
use strict;
use warnings;
use Getopt::Long qw(GetOptions);
use POSIX qw(floor);
use File::Path qw(make_path);
use LWP::UserAgent;
use GD;

use constant PI             => 4 * atan2(1, 1);
use constant EARTH_RADIUS_M => 6_378_137.0;   # Earth radius in meters: 6_378_137.0 (WGS84) or 6_371_000.0 (mean)
use constant C_GHZ_M        => 0.299792458;

# ==================== PRODUCTION SECURITY CONFIG ====================
my $DEFAULT_TITLE      = 'GBPPR Microwave RF Path 3D Viewer';
my $DEFAULT_LOGO       = '';          # e.g. '/images/company_logo.png'
my $ALLOW_URL_BRANDING = 0;           # Keep 0 for public internet (prevents ?title=/ ?logo= spoofing)
my $MAX_QUERY_BYTES    = 2048;
my $MAX_OSM_DIST_M     = 80_000;      # Skip server-side Overpass/Postpass if path > 80 km
my $MAX_CACHE_FILES    = 4000;        # Prevents cache disk exhaustion
my $CACHE_DIR          = '/var/cache/rf3d'; # Create & chown to web user (chmod 700); falls back to no-cache if absent
# ====================================================================

my $TERRARIUM_URL = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';
my $NLCD_WMS_URL  = 'https://www.mrlc.gov/geoserver/mrlc_display/NLCD_2021_Land_Cover_L48/wms';

my ($lat1, $lon1, $lat2, $lon2);
my ($name1, $name2) = ('TX', 'RX');
my ($h1, $h2)       = (25.0, 25.0);   # Always meters in CLI / query string
my $freq_ghz        = 5.8;
my $k_factor        = 4.0 / 3.0;
my $clutter_mode    = 'auto';
my $osm_enabled     = 1;
my $nlcd_enabled    = 1;
my $units           = 'ft';            # Display toggle default: m | ft
my $tree_h          = 15.0;
my $bldg_h          = 10.0;
my $banner_title    = $DEFAULT_TITLE;
my $logo_url        = $DEFAULT_LOGO;

my $is_cgi = defined $ENV{GATEWAY_INTERFACE};
my %q;

if ($is_cgi) {
    my $qs = $ENV{QUERY_STRING} // '';
    if (length($qs) > $MAX_QUERY_BYTES) {
        send_cgi_error(414, 'URI Too Long', 'Query string exceeds maximum allowed length.');
    }
    %q = parse_query_string($qs);

    # Same-origin NLCD 2021 WMS tile proxy (avoids browser CORS & caches PNG tiles)
    if ($q{fetch_nlcd}) {
        handle_fetch_nlcd(\%q, $CACHE_DIR);
        exit 0;
    }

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
    $osm_enabled  = (defined $q{osm}  && $q{osm}  eq '0') ? 0 : 1;
    $nlcd_enabled = (defined $q{nlcd} && $q{nlcd} eq '0') ? 0 : 1;
    $units        = (defined $q{units} && $q{units} =~ /^ft$/i) ? 'ft' : 'm';
    $name1        = clean_label($q{name1} // 'TX', 48);
    $name2        = clean_label($q{name2} // 'RX', 48);
    if ($ALLOW_URL_BRANDING) {
        $banner_title = clean_label($q{title} // $DEFAULT_TITLE, 96);
        my $req_logo  = clean_same_origin_url($q{logo} // '');
        $logo_url     = $req_logo if length $req_logo;
    }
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
        'nlcd!'     => \$nlcd_enabled,
        'units=s'   => \$units,
        'tree-h=f'  => \$tree_h,
        'bldg-h=f'  => \$bldg_h,
        'title=s'   => \$banner_title,
        'logo=s'    => \$logo_url,
        'cache=s'   => \$CACHE_DIR,
    ) or die "Usage: $0 --lat1 <lat> --lon1 <lon> --lat2 <lat> --lon2 <lon> [--h1 25 --h2 25 --freq 5.8 --units ft]\n";
    $units        = ($units =~ /^ft$/i) ? 'ft' : 'm';
    $name1        = clean_label($name1, 48);
    $name2        = clean_label($name2, 48);
    $banner_title = clean_label($banner_title, 96);
    $logo_url     = clean_same_origin_url($logo_url);
}

# Strict numeric range validation
if (!defined $lat1 || !defined $lon1 || !defined $lat2 || !defined $lon2
    || $lat1 < -85 || $lat1 > 85 || $lat2 < -85 || $lat2 > 85
    || $lon1 < -180 || $lon1 > 180 || $lon2 < -180 || $lon2 > 180
    || $h1 < 0.5 || $h1 > 1000 || $h2 < 0.5 || $h2 > 1000
    || $freq_ghz < 0.1 || $freq_ghz > 300
    || $k_factor < 0.2 || $k_factor > 20
    || $tree_h < 1 || $tree_h > 200
    || $bldg_h < 1 || $bldg_h > 200) {
    if ($is_cgi) {
        send_cgi_error(400, 'Bad Request', 'Missing or out-of-range parameters.');
    }
    die "Invalid or out-of-range parameters.\n";
}

my ($dist_m, $az1, $az2) = link_metrics($lat1, $lon1, $lat2, $lon2);
if ($dist_m < 10.0) {
    if ($is_cgi) {
        send_cgi_error(400, 'Bad Request', 'TX and RX locations must be at least 10 meters apart.');
    }
    die "TX and RX locations must be at least 10 meters apart.\n";
}

my $ua = LWP::UserAgent->new(
    timeout  => 12,
    max_size => 5_000_000,
    agent    => 'RFLink3DViewer/1.11 (perl-cgi-rf-tool)',
);

# Same-origin CGI endpoint for OSM buildings
if ($is_cgi && $q{fetch_osm}) {
    if ($dist_m > $MAX_OSM_DIST_M) {
        print_cgi_json_headers(400, 'Bad Request');
        print '{"error":"Path exceeds 80 km OSM lookup limit"}';
        exit 0;
    }
    my $json = fetch_osm_cached($ua, $lat1, $lon1, $lat2, $lon2, $dist_m, $CACHE_DIR);
    if (defined $json) {
        print_cgi_json_headers(200, 'OK');
        print $json;
    } else {
        print_cgi_json_headers(502, 'Bad Gateway');
        print '{"error":"OSM Postpass/Overpass servers unavailable"}';
    }
    exit 0;
}

my %mem;
my $g1_m = sample_terrarium_m($ua, 14, $lat1, $lon1, $CACHE_DIR, \%mem);
my $g2_m = sample_terrarium_m($ua, 14, $lat2, $lon2, $CACHE_DIR, \%mem);

my $j_name1  = js_str($name1);
my $j_name2  = js_str($name2);
my $j_title  = js_str($banner_title);
my $j_logo   = js_str($logo_url);
my $h_name1  = html_esc($name1);
my $h_name2  = html_esc($name2);
my $h_banner = html_esc($banner_title);

my $title_str = sprintf('%s - %s to %s (%.2f km)', $h_banner, $h_name1, $h_name2, $dist_m / 1000.0);
my $hud_title = "$h_name1 &rarr; $h_name2";

my $logo_html;
if (length $logo_url) {
    my $h_logo = html_esc($logo_url);
    $logo_html = qq{<img id="brandLogo" src="$h_logo" alt="Logo" />};
} else {
    $logo_html = <<'END_SVG';
<svg id="brandSvg" viewBox="0 0 36 36" width="30" height="30" aria-hidden="true">
  <rect width="36" height="36" rx="8" fill="#162235" stroke="#2f81f7" stroke-width="1.5"/>
  <path d="M18 30 L13 22 L23 22 Z" fill="#58a6ff"/>
  <line x1="18" y1="22" x2="18" y2="14" stroke="#e6edf3" stroke-width="2" stroke-linecap="round"/>
  <circle cx="18" cy="13" r="2.3" fill="#ff7b72"/>
  <path d="M12.5 9.5 A8 8 0 0 1 23.5 9.5" fill="none" stroke="#7ee787" stroke-width="1.8" stroke-linecap="round"/>
  <path d="M9.5 6.8 A12 12 0 0 1 26.5 6.8" fill="none" stroke="#58a6ff" stroke-width="1.6" stroke-linecap="round"/>
</svg>
END_SVG
}

my $link_json = sprintf(
    '{"lat1":%.7f,"lon1":%.7f,"g1":%.2f,"h1":%.2f,"name1":"%s",'
  . '"lat2":%.7f,"lon2":%.7f,"g2":%.2f,"h2":%.2f,"name2":"%s",'
  . '"freqGhz":%.4f,"kFactor":%.5f,"distM":%.2f,"az1":%.2f,"az2":%.2f,'
  . '"clutterAuto":%s,"osmEnabled":%s,"nlcdEnabled":%s,"units":"%s","treeH":%.1f,"bldgH":%.1f,'
  . '"isCgi":%s,"bannerTitle":"%s","logoUrl":"%s"}',
    $lat1, $lon1, $g1_m, $h1, $j_name1,
    $lat2, $lon2, $g2_m, $h2, $j_name2,
    $freq_ghz, $k_factor, $dist_m, $az1, $az2,
    ($clutter_mode eq 'auto' ? 'true' : 'false'),
    ($osm_enabled  ? 'true' : 'false'),
    ($nlcd_enabled ? 'true' : 'false'),
    $units, $tree_h, $bldg_h,
    ($is_cgi ? 'true' : 'false'),
    $j_title, $j_logo
);

my $clutter_chk = ($clutter_mode eq 'auto') ? 'checked' : '';
my $osm_chk     = $osm_enabled ? 'checked' : '';

my $html = <<'END_HTML';
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>__TITLE__</title>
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
    html, body { width: 100%; height: 100%; margin: 0; padding: 0; overflow: hidden; background: #0d1117; font-family: system-ui, -apple-system, sans-serif; }
    #topBar {
      position: fixed; top: 0; left: 0; right: 0; height: 48px; z-index: 30;
      display: flex; align-items: center; justify-content: space-between;
      padding: 0 16px; box-sizing: border-box;
      background: linear-gradient(90deg, #0f1622 0%, #162133 100%);
      border-bottom: 2px solid #2f81f7; color: #f0f6fc;
      box-shadow: 0 2px 12px rgba(0,0,0,0.45);
    }
    .brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
    #brandLogo { max-height: 32px; max-width: 140px; object-fit: contain; border-radius: 4px; }
    #brandTitle { font-size: 16px; font-weight: 700; letter-spacing: 0.2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    #topRightSummary { font-size: 12px; color: #b8c4d0; white-space: nowrap; margin-left: 16px; }
    #cesiumContainer { position: absolute; top: 48px; left: 0; right: 0; bottom: 0; width: 100%; height: calc(100% - 48px); }
    #hud {
      position: absolute; top: 60px; left: 12px; z-index: 20;
      background: rgba(15, 20, 28, 0.88); color: #eef2f6;
      border: 1px solid rgba(255,255,255,0.16); border-radius: 10px;
      padding: 12px 14px; max-width: 455px; backdrop-filter: blur(6px);
      box-shadow: 0 6px 24px rgba(0,0,0,0.45); font-size: 13px;
    }
    #hud h1 { margin: 0 0 6px; font-size: 15px; font-weight: 600; color: #fff; }
    #hudMeta { color: #b8c4d0; line-height: 1.45; margin-bottom: 8px; }
    #clutterStatus { font-size: 12px; color: #7ee787; margin-bottom: 8px; line-height: 1.35; }
    #errBox { display: none; font-size: 12px; color: #ffdcd7; background: rgba(180,30,30,0.55); border: 1px solid #f85149; border-radius: 6px; padding: 6px 8px; margin-bottom: 8px; word-break: break-word; }
    .param-box {
      margin-bottom: 10px; padding: 8px; border-radius: 8px;
      background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.10);
    }
    .unit-row {
      display: flex; align-items: center; justify-content: space-between;
      margin-bottom: 8px; font-size: 11px; color: #b8c4d0; font-weight: 600;
    }
    .seg-toggle {
      display: inline-flex; border-radius: 6px; overflow: hidden;
      border: 1px solid rgba(255,255,255,0.20); background: #0f1620;
    }
    .seg-btn {
      background: transparent; color: #9fb0c2; border: none; border-radius: 0;
      padding: 3px 9px; font-size: 11px; font-weight: 600; cursor: pointer;
    }
    .seg-btn:hover { background: rgba(255,255,255,0.08); color: #fff; }
    .seg-btn.active { background: #1f6feb; color: #fff; }
    .param-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
    .param-grid label { display: flex; flex-direction: column; gap: 3px; font-size: 11px; color: #9fb0c2; font-weight: 600; }
    .param-grid input {
      width: 100%; box-sizing: border-box; padding: 4px 6px; border-radius: 5px;
      border: 1px solid rgba(255,255,255,0.22); background: #0f1620; color: #fff;
      font-size: 13px; font-weight: 600;
    }
    .param-grid input:focus { outline: none; border-color: #58a6ff; }
    .btns { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    button {
      background: #1f6feb; color: #fff; border: none; border-radius: 6px;
      padding: 6px 10px; font-size: 12px; font-weight: 600; cursor: pointer;
    }
    button:hover { background: #388bfd; }
    button.sec { background: #2d3748; }
    button.sec:hover { background: #4a5568; }
    button.save { background: #238636; }
    button.save:hover { background: #2ea043; }
    .slider-row { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
    .slider-row input[type=range] { flex: 1; }
    .toggles { display: flex; gap: 10px; flex-wrap: wrap; font-size: 12px; color: #cbd5e1; }
    .toggles label { display: flex; align-items: center; gap: 4px; cursor: pointer; }
    @media (max-width: 720px) { #topRightSummary { display: none; } }
  </style>
</head>
<body>
  <header id="topBar">
    <div class="brand">
      __LOGO_HTML__
      <div id="brandTitle">__BANNER_TITLE__</div>
    </div>
    <div id="topRightSummary"></div>
  </header>

  <div id="cesiumContainer"></div>

  <div id="hud">
    <h1>__HUD_TITLE__</h1>
    <div id="errBox"></div>
    <div id="hudMeta"></div>
    <div id="clutterStatus">Step 1/4: Checking CesiumJS...</div>
    <div class="param-box">
      <div class="unit-row">
        <span>Height Units:</span>
        <div class="seg-toggle" role="group" aria-label="Height Units">
          <button type="button" id="btnUnitM"  class="seg-btn">Meters (m)</button>
          <button type="button" id="btnUnitFt" class="seg-btn">Feet (ft)</button>
        </div>
      </div>
      <div class="param-grid">
        <label>Freq (GHz)
          <input id="inFreq" type="number" step="0.1" min="0.1" max="300" />
        </label>
        <label><span id="lblH1">TX H (m)</span>
          <input id="inH1" type="number" step="1" min="0.5" max="1000" />
        </label>
        <label><span id="lblH2">RX H (m)</span>
          <input id="inH2" type="number" step="1" min="0.5" max="1000" />
        </label>
      </div>
    </div>
    <div class="btns">
      <button id="btnFly">&#9654; Fly Along Path</button>
      <button id="btnTx" class="sec">TX View</button>
      <button id="btnRx" class="sec">RX View</button>
      <button id="btnOver" class="sec">Overview</button>
      <button id="btnReset" class="sec">Reset</button>
      <button id="btnSave" class="save">&#128247; Save JPEG</button>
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
      <label><input id="chkClutter" type="checkbox" __CLUTTER_CHK__ /> Clutter (NLCD/Sat)</label>
      <label><input id="chkNlcdMap" type="checkbox" /> NLCD Map</label>
    </div>
  </div>

<script>
(function () {
  var statusEl   = document.getElementById('clutterStatus');
  var metaEl     = document.getElementById('hudMeta');
  var topRightEl = document.getElementById('topRightSummary');
  if (window.__rfBootErr) showBootErr(window.__rfBootErr);
  if (window.location.protocol === 'file:') {
    showBootErr('Opened via file:// -- browsers block WebWorkers from file://. Serve with "python3 -m http.server 8000" and open http://localhost:8000/...');
  }
  if (typeof Cesium === 'undefined') {
    showBootErr('CesiumJS failed to load.');
    statusEl.textContent = 'Stopped at Step 1/4.';
    return;
  }

  var FT_PER_M = 3.280839895;
  var LINK = __LINK_JSON__;
  var INIT_PARAMS = { freqGhz: LINK.freqGhz, h1: LINK.h1, h2: LINK.h2 };

  var corsLogoImg = null;
  if (LINK.logoUrl) {
    var li = new Image();
    li.crossOrigin = 'anonymous';
    li.onload = function () { corsLogoImg = li; };
    li.onerror = function () { corsLogoImg = null; };
    li.src = LINK.logoUrl;
  }

  var inFreq    = document.getElementById('inFreq');
  var inH1      = document.getElementById('inH1');
  var inH2      = document.getElementById('inH2');
  var lblH1     = document.getElementById('lblH1');
  var lblH2     = document.getElementById('lblH2');
  var btnUnitM  = document.getElementById('btnUnitM');
  var btnUnitFt = document.getElementById('btnUnitFt');

  function toDisplayH(meters) { return (LINK.units === 'ft') ? (meters * FT_PER_M) : meters; }
  function fromDisplayH(val)  { return (LINK.units === 'ft') ? (val / FT_PER_M) : val; }
  function fmtH(meters, decimals) {
    var d = (decimals === undefined) ? 0 : decimals;
    var u = (LINK.units === 'ft') ? 'ft' : 'm';
    return toDisplayH(meters).toFixed(d) + u;
  }

  function syncUnitUi(updateInputs) {
    var isFt = (LINK.units === 'ft');
    btnUnitM.classList.toggle('active', !isFt);
    btnUnitFt.classList.toggle('active', isFt);
    lblH1.textContent = isFt ? 'TX H (ft)' : 'TX H (m)';
    lblH2.textContent = isFt ? 'RX H (ft)' : 'RX H (m)';
    inH1.min = inH2.min = isFt ? '1.6'  : '0.5';
    inH1.max = inH2.max = isFt ? '3280' : '1000';
    if (updateInputs) {
      inFreq.value = LINK.freqGhz;
      inH1.value   = toDisplayH(LINK.h1).toFixed(1);
      inH2.value   = toDisplayH(LINK.h2).toFixed(1);
    }
  }
  syncUnitUi(true);

  function escHtml(s) {
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function updateMetaBanner() {
    var lam = 0.299792458 / LINK.freqGhz;
    var maxR1 = 0.5 * Math.sqrt(lam * LINK.distM);
    metaEl.innerHTML =
      'Distance: <b>' + (LINK.distM / 1000).toFixed(2) + ' km (' + (LINK.distM * 0.000621371).toFixed(2) + ' mi)</b><br/>'
      + 'Freq: <b>' + LINK.freqGhz.toFixed(2) + ' GHz</b> | Max F1 Radius: <b>' + fmtH(maxR1, 1) + '</b> | K=' + LINK.kFactor.toFixed(2) + '<br/>'
      + escHtml(LINK.name1) + ': ' + fmtH(LINK.g1, 0) + '+' + fmtH(LINK.h1, 0) + ' | '
      + escHtml(LINK.name2) + ': ' + fmtH(LINK.g2, 0) + '+' + fmtH(LINK.h2, 0) + ' | '
      + 'Az: ' + LINK.az1.toFixed(1) + '&deg; / ' + LINK.az2.toFixed(1) + '&deg;';
    topRightEl.textContent =
      LINK.name1 + ' -> ' + LINK.name2 + ' | ' + (LINK.distM / 1000).toFixed(2) + ' km | '
      + LINK.freqGhz.toFixed(2) + ' GHz | F1=' + fmtH(maxR1, 1);
  }
  updateMetaBanner();

  // 1. Tile Loaders (Terrarium DEM, Esri Satellite, NLCD 2021 WMS)
  var demCache  = new Map();
  var satCache  = new Map();
  var nlcdCache = new Map();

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

  function tileTo3857Bbox(z, tx, ty) {
    var origin = 20037508.342789244;
    var n      = Math.pow(2, z);
    var tileM  = (2.0 * origin) / n;
    var minx   = -origin + tx * tileM;
    var maxx   = -origin + (tx + 1) * tileM;
    var maxy   =  origin - ty * tileM;
    var miny   =  origin - (ty + 1) * tileM;
    return minx.toFixed(2) + ',' + miny.toFixed(2) + ',' + maxx.toFixed(2) + ',' + maxy.toFixed(2);
  }

  function nlcdTileUrl(z, tx, ty) {
    if (LINK.isCgi && window.location.protocol !== 'file:') {
      return window.location.pathname + '?fetch_nlcd=1&z=' + z + '&x=' + tx + '&y=' + ty;
    }
    return 'https://www.mrlc.gov/geoserver/mrlc_display/NLCD_2021_Land_Cover_L48/wms'
         + '?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap&LAYERS=NLCD_2021_Land_Cover_L48'
         + '&STYLES=&SRS=EPSG:3857&BBOX=' + tileTo3857Bbox(z, tx, ty)
         + '&WIDTH=256&HEIGHT=256&FORMAT=image/png&TRANSPARENT=TRUE';
  }

  function getNlcdPixels(z, tx, ty) {
    return loadTileRGBA(nlcdTileUrl(z, tx, ty), nlcdCache, z + '/' + tx + '/' + ty);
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
      contextOptions: {
        webgl: { preserveDrawingBuffer: true }
      },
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

  // Optional 3D NLCD 2021 Land Cover Overlay Layer (toggled via checkbox)
  var nlcdOverlayLayer = null;
  if (LINK.isCgi && window.location.protocol !== 'file:') {
    nlcdOverlayLayer = viewer.imageryLayers.addImageryProvider(
      new Cesium.UrlTemplateImageryProvider({
        url: window.location.pathname + '?fetch_nlcd=1&z={z}&x={x}&y={y}',
        minimumLevel: 8,
        maximumLevel: 14,
        credit: 'NLCD 2021: USGS / MRLC'
      })
    );
  } else {
    nlcdOverlayLayer = viewer.imageryLayers.addImageryProvider(
      new Cesium.WebMapServiceImageryProvider({
        url: 'https://www.mrlc.gov/geoserver/mrlc_display/NLCD_2021_Land_Cover_L48/wms',
        layers: 'NLCD_2021_Land_Cover_L48',
        parameters: { transparent: true, format: 'image/png' },
        credit: 'NLCD 2021: USGS / MRLC'
      })
    );
  }
  nlcdOverlayLayer.alpha = 0.50;
  nlcdOverlayLayer.show  = false;

  statusEl.textContent = 'Step 3/4: Building RF beam & Fresnel tubes...';

  // 2. Great-circle + K-factor Ray + Dynamic Fresnel Meshes
  var RAD = Math.PI / 180;
  var R_EARTH = 6371000.0;
  var SLICES = 48;
  var SIDES = 20;

  var la1 = LINK.lat1 * RAD, lo1 = LINK.lon1 * RAD;
  var la2 = LINK.lat2 * RAD, lo2 = LINK.lon2 * RAD;
  var aGC = Math.pow(Math.sin((la2 - la1) / 2), 2) + Math.cos(la1) * Math.cos(la2) * Math.pow(Math.sin((lo2 - lo1) / 2), 2);
  var dGC = 2 * Math.atan2(Math.sqrt(aGC), Math.sqrt(1 - aGC));
  var sinD = Math.sin(dGC);

  var LAMBDA = 0.299792458 / LINK.freqGhz;
  var txAlt = LINK.g1 + LINK.h1;
  var rxAlt = LINK.g2 + LINK.h2;
  var samples = [];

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

  function recomputeSamples() {
    LAMBDA = 0.299792458 / LINK.freqGhz;
    txAlt  = LINK.g1 + LINK.h1;
    rxAlt  = LINK.g2 + LINK.h2;
    samples = [];
    for (var si = 0; si <= SLICES; si++) samples.push(pathSample(si / SLICES));
  }
  recomputeSamples();

  function buildFresnelMesh(scale, color, show) {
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
      show: show,
      asynchronous: false
    }));
    return { prim: prim, ringLines: ringLines };
  }

  var f100 = null, f60 = null;
  var ringCollection = viewer.scene.primitives.add(new Cesium.PolylineCollection());

  function rebuildFresnelPrimitives() {
    if (f100 && f100.prim) viewer.scene.primitives.remove(f100.prim);
    if (f60  && f60.prim)  viewer.scene.primitives.remove(f60.prim);
    ringCollection.removeAll();

    f100 = buildFresnelMesh(1.0, Cesium.Color.DODGERBLUE.withAlpha(0.24), document.getElementById('chk100').checked);
    f60  = buildFresnelMesh(0.6, Cesium.Color.ORANGE.withAlpha(0.32),     document.getElementById('chk60').checked);

    f100.ringLines.forEach(function (pts) {
      ringCollection.add({ positions: pts, width: 1.0, material: Cesium.Material.fromType('Color', { color: Cesium.Color.LIGHTSKYBLUE.withAlpha(0.45) }) });
    });
    f60.ringLines.forEach(function (pts) {
      ringCollection.add({ positions: pts, width: 1.0, material: Cesium.Material.fromType('Color', { color: Cesium.Color.GOLD.withAlpha(0.55) }) });
    });
    ringCollection.show = document.getElementById('chkRings').checked;
  }
  rebuildFresnelPrimitives();

  var losEntity = viewer.entities.add({
    name: 'LOS Beam',
    polyline: {
      positions: samples.map(function (s) { return Cesium.Cartesian3.fromDegrees(s.lon, s.lat, s.alt); }),
      width: 3,
      material: Cesium.Color.RED
    }
  });

  function createTower(lat, lon, g, h, name, col) {
    var lineEnt = viewer.entities.add({
      name: name + ' (' + fmtH(h, 0) + ' AGL)',
      polyline: {
        positions: [ Cesium.Cartesian3.fromDegrees(lon, lat, g - 5), Cesium.Cartesian3.fromDegrees(lon, lat, g + h) ],
        width: 5,
        material: col
      }
    });
    var topEnt = viewer.entities.add({
      name: name,
      position: Cesium.Cartesian3.fromDegrees(lon, lat, g + h),
      point: { pixelSize: 10, color: col, outlineColor: Cesium.Color.WHITE, outlineWidth: 2 },
      label: {
        text: name + ' (' + fmtH(h, 0) + ')',
        font: '13px sans-serif',
        pixelOffset: new Cesium.Cartesian2(0, -18),
        fillColor: Cesium.Color.WHITE,
        outlineColor: Cesium.Color.BLACK,
        outlineWidth: 3,
        style: Cesium.LabelStyle.FILL_AND_OUTLINE
      }
    });
    return { lineEnt: lineEnt, topEnt: topEnt };
  }
  var txTower = createTower(LINK.lat1, LINK.lon1, LINK.g1, LINK.h1, LINK.name1, Cesium.Color.LIMEGREEN);
  var rxTower = createTower(LINK.lat2, LINK.lon2, LINK.g2, LINK.h2, LINK.name2, Cesium.Color.DEEPSKYBLUE);

  function updateTowersAndBeamEntities() {
    losEntity.polyline.positions = samples.map(function (s) { return Cesium.Cartesian3.fromDegrees(s.lon, s.lat, s.alt); });

    txTower.lineEnt.name = LINK.name1 + ' (' + fmtH(LINK.h1, 0) + ' AGL)';
    txTower.lineEnt.polyline.positions = [
      Cesium.Cartesian3.fromDegrees(LINK.lon1, LINK.lat1, LINK.g1 - 5),
      Cesium.Cartesian3.fromDegrees(LINK.lon1, LINK.lat1, LINK.g1 + LINK.h1)
    ];
    txTower.topEnt.position   = Cesium.Cartesian3.fromDegrees(LINK.lon1, LINK.lat1, LINK.g1 + LINK.h1);
    txTower.topEnt.label.text = LINK.name1 + ' (' + fmtH(LINK.h1, 0) + ')';

    rxTower.lineEnt.name = LINK.name2 + ' (' + fmtH(LINK.h2, 0) + ' AGL)';
    rxTower.lineEnt.polyline.positions = [
      Cesium.Cartesian3.fromDegrees(LINK.lon2, LINK.lat2, LINK.g2 - 5),
      Cesium.Cartesian3.fromDegrees(LINK.lon2, LINK.lat2, LINK.g2 + LINK.h2)
    ];
    rxTower.topEnt.position   = Cesium.Cartesian3.fromDegrees(LINK.lon2, LINK.lat2, LINK.g2 + LINK.h2);
    rxTower.topEnt.label.text = LINK.name2 + ' (' + fmtH(LINK.h2, 0) + ')';
  }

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

  // 4. OpenStreetMap 3D Buildings
  var osmPrimitive = null;
  var osmBuilt = false;
  var osmSrcName = 'OSM';
  var osmOk = false;
  var osmBldgBoxes = [];
  var osmRecords   = [];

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
    return { h: LINK.bldgH, src: 'default' };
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
      if (!txt || txt.trim().charAt(0) !== '{') return { json: null, err: 'Non-JSON response' };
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
    if (LINK.distM > 80000) return { json: null, src: null, err: 'skipped (>80 km)' };
    if (LINK.isCgi && window.location.protocol !== 'file:') {
      var u = window.location.pathname + '?fetch_osm=1&lat1=' + LINK.lat1 + '&lon1=' + LINK.lon1
            + '&lat2=' + LINK.lat2 + '&lon2=' + LINK.lon2;
      var cr = await fetchJsonSafely(u, 23000);
      if (cr.json && !cr.json.error) return { json: cr.json, src: 'CGI', err: null };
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

  function formatOsmDesc(rec, severity) {
    return 'Height: <b>' + fmtH(rec.h, 1) + '</b> (' + escHtml(rec.hSrc) + ')<br/>'
         + 'Roof AMSL: <b>' + fmtH(rec.topElev, 1) + '</b><br/>'
         + 'Building tag: ' + escHtml(rec.bType) + '<br/>'
         + 'Fresnel status: <b>' + (severity === 2 ? 'INTRUDES 60% F1' : severity === 1 ? 'INTRUDES 100% F1' : 'Clear') + '</b>';
  }

  function evalRecordSeverity(testPts, topElev) {
    var worst = 0;
    for (var i = 0; i < testPts.length; i++) {
      var w = checkFresnelProximity(testPts[i].lat, testPts[i].lon, topElev);
      if (w.severity > worst) {
        worst = w.severity;
        if (worst === 2) break;
      }
    }
    return worst;
  }

  async function fetchAndBuildOsmBuildings(demZ) {
    if (osmBuilt) return { ok: osmOk, err: null };
    osmBuilt = true;

    var res = await fetchOsmData();
    if (!res.json) { osmOk = false; return { ok: false, err: res.err }; }

    osmOk = true;
    osmSrcName = res.src || 'OSM';
    var bldgs = normalizeOsmFeatures(res.json);
    var instances = [];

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
      var testPts = [{ lat: cLat, lon: cLon }];
      for (var vi = 0; vi < pts.length; vi += sampleStep) {
        testPts.push({ lat: pts[vi].lat, lon: pts[vi].lon });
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

      var rawTitle = (b.tags && b.tags.name) ? String(b.tags.name) : ('OSM Building #' + b.id);
      var bTitle   = escHtml(rawTitle.slice(0, 80));
      var bType    = (b.tags && b.tags.building) ? String(b.tags.building).slice(0, 40) : 'yes';
      var idObj    = { isOsmBldg: true, name: bTitle, desc: '' };
      var rec      = {
        idObj: idObj, testPts: testPts, topElev: topElev,
        h: hInfo.h, hSrc: hInfo.src, bType: bType
      };

      var worstSev = evalRecordSeverity(rec.testPts, rec.topElev);
      idObj.desc = formatOsmDesc(rec, worstSev);
      osmRecords.push(rec);

      var col = (worstSev === 2) ? Cesium.Color.CRIMSON
              : (worstSev === 1) ? Cesium.Color.DARKORANGE
              : Cesium.Color.fromBytes(186, 196, 208, 255);

      instances.push(new Cesium.GeometryInstance({
        geometry: builtGeom,
        id: idObj,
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
    return { ok: true };
  }

  var clickHandler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
  clickHandler.setInputAction(function (movement) {
    var picked = viewer.scene.pick(movement.position);
    if (picked && picked.id && picked.id.isOsmBldg) {
      viewer.selectedEntity = new Cesium.Entity({ name: picked.id.name, description: picked.id.desc });
    }
  }, Cesium.ScreenSpaceEventType.LEFT_CLICK);

  // 5. NLCD 2021 Land Cover (US CONUS) + Satellite RGB Fallback
  var treePrimitive = null, fbBldgPrimitive = null;
  var treeRecords   = [],   fbBldgRecords   = [];
  var clutterBuilt  = false;
  var nlcdUsedCount = 0, satFallbackCount = 0;
  var osmLastErr    = '';

  // Official USGS/MRLC NLCD RGB palette -> RF clutter height mapping
  var NLCD_PALETTE = [
    { code: 11, rgb: [ 70, 107, 159], cls: 'open',   scale: 0.00, name: 'Open Water' },
    { code: 12, rgb: [209, 222, 248], cls: 'open',   scale: 0.00, name: 'Snow/Ice' },
    { code: 21, rgb: [222, 197, 197], cls: 'scrub',  scale: 0.15, name: 'Developed Open' },
    { code: 22, rgb: [217, 146, 130], cls: 'urban',  scale: 0.80, name: 'Developed Low' },
    { code: 23, rgb: [235,   0,   0], cls: 'urban',  scale: 1.20, name: 'Developed Med' },
    { code: 24, rgb: [171,   0,   0], cls: 'urban',  scale: 2.00, name: 'Developed High' },
    { code: 31, rgb: [179, 172, 159], cls: 'open',   scale: 0.00, name: 'Barren' },
    { code: 41, rgb: [104, 171,  95], cls: 'forest', scale: 1.15, name: 'Deciduous Forest' },
    { code: 42, rgb: [ 28,  95,  44], cls: 'forest', scale: 1.30, name: 'Evergreen Forest' },
    { code: 43, rgb: [181, 197, 143], cls: 'forest', scale: 1.10, name: 'Mixed Forest' },
    { code: 52, rgb: [204, 184, 121], cls: 'scrub',  scale: 0.25, name: 'Shrub/Scrub' },
    { code: 71, rgb: [223, 223, 194], cls: 'open',   scale: 0.00, name: 'Grassland' },
    { code: 81, rgb: [220, 217,  57], cls: 'open',   scale: 0.00, name: 'Pasture/Hay' },
    { code: 82, rgb: [171, 108,  40], cls: 'open',   scale: 0.00, name: 'Crops' },
    { code: 90, rgb: [184, 217, 235], cls: 'forest', scale: 0.80, name: 'Woody Wetlands' },
    { code: 95, rgb: [108, 159, 184], cls: 'open',   scale: 0.00, name: 'Herb. Wetlands' }
  ];

  function inConus(lat, lon) {
    return (lat >= 24.0 && lat <= 50.0 && lon >= -126.0 && lon <= -66.0);
  }

  function matchNlcdClass(r, g, b, a) {
    if (a < 128) return null;
    var best = null, bestD2 = 1600;
    for (var i = 0; i < NLCD_PALETTE.length; i++) {
      var p = NLCD_PALETTE[i];
      var dr = r - p.rgb[0], dg = g - p.rgb[1], db = b - p.rgb[2];
      var d2 = dr * dr + dg * dg + db * db;
      if (d2 < bestD2) { bestD2 = d2; best = p; }
    }
    return best;
  }

  async function classifyNlcdPatchJS(z, lat, lon) {
    if (!LINK.nlcdEnabled || !inConus(lat, lon)) return { ok: false, det: null };
    var gp = latLonToGlobalPx(lat, lon, z);
    var n  = Math.pow(2, z);
    var cy = Math.max(0, Math.min(n * 256 - 1, Math.floor(gp[1])));
    var tx = ((Math.floor(gp[0] / 256) % n) + n) % n;
    var ty = Math.floor(cy / 256);
    var px = Math.floor(gp[0]) - Math.floor(gp[0] / 256) * 256;
    var py = cy - ty * 256;

    var rgba = await getNlcdPixels(z, tx, ty);
    if (!rgba) return { ok: false, det: null };

    var idx = (py * 256 + px) * 4;
    var hit = matchNlcdClass(rgba[idx], rgba[idx + 1], rgba[idx + 2], rgba[idx + 3]);
    if (!hit) return { ok: false, det: null };
    if (hit.cls === 'open' || hit.scale <= 0) return { ok: true, det: null };

    var h = (hit.cls === 'urban') ? (LINK.bldgH * hit.scale) : (LINK.treeH * hit.scale);
    return { ok: true, det: { cls: hit.cls, h: h, nlcdCode: hit.code, nlcdName: hit.name } };
  }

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

  function recolorAllClutterAndUpdateStatus() {
    var hit60 = 0, hit100 = 0;

    if (osmRecords.length) {
      var osmReady = (osmPrimitive && osmPrimitive.ready);
      for (var i = 0; i < osmRecords.length; i++) {
        var rec = osmRecords[i];
        var sev = evalRecordSeverity(rec.testPts, rec.topElev);
        if (sev === 2) hit60++; else if (sev === 1) hit100++;
        rec.idObj.desc = formatOsmDesc(rec, sev);
        if (osmReady) {
          var attr = osmPrimitive.getGeometryInstanceAttributes(rec.idObj);
          if (attr) {
            var col = (sev === 2) ? Cesium.Color.CRIMSON
                    : (sev === 1) ? Cesium.Color.DARKORANGE
                    : Cesium.Color.fromBytes(186, 196, 208, 255);
            attr.color = Cesium.ColorGeometryInstanceAttribute.toValue(col, attr.color);
          }
        }
      }
    }

    if (treeRecords.length) {
      var treeReady = (treePrimitive && treePrimitive.ready);
      for (var ti = 0; ti < treeRecords.length; ti++) {
        var tr = treeRecords[ti];
        var tsev = checkFresnelProximity(tr.lat, tr.lon, tr.topElev).severity;
        if (tsev === 2) hit60++; else if (tsev === 1) hit100++;
        if (treeReady) {
          var tattr = treePrimitive.getGeometryInstanceAttributes(tr.idObj);
          if (tattr) {
            var tcol = (tsev === 2) ? Cesium.Color.RED
                     : (tsev === 1) ? Cesium.Color.ORANGE
                     : tr.baseColor;
            tattr.color = Cesium.ColorGeometryInstanceAttribute.toValue(tcol, tattr.color);
          }
        }
      }
    }

    if (fbBldgRecords.length) {
      var fbReady = (fbBldgPrimitive && fbBldgPrimitive.ready);
      for (var fi = 0; fi < fbBldgRecords.length; fi++) {
        var fr = fbBldgRecords[fi];
        var fsev = checkFresnelProximity(fr.lat, fr.lon, fr.topElev).severity;
        if (fsev === 2) hit60++; else if (fsev === 1) hit100++;
        if (fbReady) {
          var fattr = fbBldgPrimitive.getGeometryInstanceAttributes(fr.idObj);
          if (fattr) {
            var fcol = (fsev === 2) ? Cesium.Color.CRIMSON
                     : (fsev === 1) ? Cesium.Color.DARKORANGE
                     : Cesium.Color.fromBytes(130, 142, 156, 255);
            fattr.color = Cesium.ColorGeometryInstanceAttribute.toValue(fcol, fattr.color);
          }
        }
      }
    }

    var parts = [];
    if (LINK.osmEnabled) {
      parts.push(osmOk ? (osmSrcName + ': ' + osmRecords.length + ' bldgs') : ('OSM unavailable (' + (osmLastErr || 'fallback') + ')'));
    }
    if (LINK.clutterAuto) {
      var srcLbl = (nlcdUsedCount >= satFallbackCount && nlcdUsedCount > 0) ? 'NLCD21' : 'Sat';
      var s = srcLbl + ': ' + treeRecords.length + ' trees';
      if (fbBldgRecords.length > 0) s += ', ' + fbBldgRecords.length + ' dev/est bldgs';
      parts.push(s);
    }
    if (hit60 > 0) {
      parts.push(hit60 + ' in 60% F1 (red)');
      statusEl.style.color = '#ff7b72';
    } else if (hit100 > 0) {
      parts.push(hit100 + ' in 100% F1 (orange)');
      statusEl.style.color = '#f0883e';
    } else {
      parts.push('Clear of Fresnel zone');
      statusEl.style.color = '#7ee787';
    }
    statusEl.textContent = parts.join(' | ');
  }

  async function runClutterPipeline() {
    var distKm = LINK.distM / 1000.0;
    var demZ   = (distKm > 60) ? 12 : (distKm > 25) ? 13 : 14;
    var satZ   = (distKm > 80) ? 14 : 15;
    var nlcdZ  = 13; // ~19 m/px matches 30m NLCD cleanly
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

    if (LINK.osmEnabled && !osmBuilt) {
      var osmRes = await fetchAndBuildOsmBuildings(demZ);
      if (!osmRes.ok) osmLastErr = osmRes.err || 'fallback';
    }

    if (LINK.clutterAuto && !clutterBuilt) {
      clutterBuilt = true;
      var useNlcd = LINK.nlcdEnabled && inConus(LINK.lat1, LINK.lon1) && inConus(LINK.lat2, LINK.lon2);

      if (useNlcd) {
        statusEl.textContent = 'Loading NLCD 2021 clutter tiles...';
        var nlcdPre = [];
        for (var ni = 0; ni <= nAlong; ni += 2) {
          var pn = pathSample(ni / nAlong);
          var np = latLonToGlobalPx(pn.lat, pn.lon, nlcdZ);
          var nn = Math.pow(2, nlcdZ);
          nlcdPre.push(getNlcdPixels(nlcdZ, ((Math.floor(np[0] / 256) % nn) + nn) % nn, Math.floor(np[1] / 256)));
        }
        await Promise.all(nlcdPre);
      }

      statusEl.textContent = 'Building 3D clutter corridor...';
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

          var det = null;
          if (useNlcd) {
            var nRes = await classifyNlcdPatchJS(nlcdZ, clat, clon);
            if (nRes.ok) {
              nlcdUsedCount++;
              det = nRes.det;
            } else {
              satFallbackCount++;
              det = await classifySatPatchJS(satZ, clat, clon, slope);
            }
          } else {
            satFallbackCount++;
            det = await classifySatPatchJS(satZ, clat, clon, slope);
          }
          if (!det) continue;

          if (hasOsmBuildingNear(clat, clon, 0.00018)) continue;
          if (det.cls === 'urban' && osmOk && osmRecords.length > 0 && hasOsmBuildingNear(clat, clon, 0.0005)) continue;

          var gElev = await sampleDemJS(demZ, clat, clon);
          var topElev = gElev + det.h;
          var prox = checkFresnelProximity(clat, clon, topElev);

          var basePos = Cesium.Cartesian3.fromDegrees(clon, clat, gElev);
          var mat = Cesium.Transforms.eastNorthUpToFixedFrame(basePos);
          Cesium.Matrix4.multiplyByTranslation(mat, new Cesium.Cartesian3(0, 0, (det.h - 2.0) * 0.5), mat);

          if (det.cls === 'urban') {
            var bw = 13 + rnd * 8, bd = 13 + hash01(lane, ci) * 8;
            Cesium.Matrix4.multiplyByMatrix3(mat, Cesium.Matrix3.fromRotationZ(az + rnd * 0.4), mat);
            var idFb = { k: 'fb_' + fbBldgRecords.length };
            var bcol = (prox.severity === 2) ? Cesium.Color.CRIMSON
                     : (prox.severity === 1) ? Cesium.Color.DARKORANGE
                     : Cesium.Color.fromBytes(130, 142, 156, 255);
            fbBldgRecords.push({ idObj: idFb, lat: clat, lon: clon, topElev: topElev });
            fbBldgInstances.push(new Cesium.GeometryInstance({
              geometry: Cesium.BoxGeometry.fromDimensions({
                dimensions: new Cesium.Cartesian3(bw, bd, det.h + 2.0),
                vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT
              }),
              id: idFb,
              modelMatrix: mat,
              attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(bcol) }
            }));
          } else {
            var rad = (det.cls === 'forest' ? 7.5 : 5.0) + rnd * 4.5;
            var hVar = det.h * (0.88 + rnd * 0.24);
            var baseCol = (det.cls === 'forest')
              ? Cesium.Color.fromBytes(30 + Math.floor(rnd * 20), 104 + Math.floor(rnd * 30), 44, 255)
              : Cesium.Color.fromBytes(112, 145 + Math.floor(rnd * 20), 68, 255);
            var tcol = (prox.severity === 2) ? Cesium.Color.RED
                     : (prox.severity === 1) ? Cesium.Color.ORANGE
                     : baseCol;
            var idTr = { k: 'tr_' + treeRecords.length };
            treeRecords.push({ idObj: idTr, lat: clat, lon: clon, topElev: gElev + hVar, baseColor: baseCol });
            treeInstances.push(new Cesium.GeometryInstance({
              geometry: new Cesium.CylinderGeometry({
                length: hVar + 2.0,
                topRadius: 0.0,
                bottomRadius: rad,
                slices: 7,
                vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT
              }),
              id: idTr,
              modelMatrix: mat,
              attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(tcol) }
            }));
          }
        }
      }

      var showSat = document.getElementById('chkClutter').checked;
      if (treeInstances.length) {
        treePrimitive = viewer.scene.primitives.add(new Cesium.Primitive({
          geometryInstances: treeInstances,
          asynchronous: false,
          appearance: new Cesium.PerInstanceColorAppearance({ translucent: false, closed: true }),
          show: showSat
        }));
      }
      if (fbBldgInstances.length) {
        fbBldgPrimitive = viewer.scene.primitives.add(new Cesium.Primitive({
          geometryInstances: fbBldgInstances,
          asynchronous: false,
          appearance: new Cesium.PerInstanceColorAppearance({ translucent: false, closed: true }),
          show: showSat
        }));
      }
    }

    recolorAllClutterAndUpdateStatus();
  }

  // 6. Save Current 3D View as Report-Ready JPEG
  function drawDefaultCanvasIcon(ctx, x, y, size) {
    ctx.save();
    ctx.fillStyle = '#162235';
    ctx.strokeStyle = '#2f81f7';
    ctx.lineWidth = Math.max(1.5, size * 0.05);
    ctx.beginPath();
    ctx.rect(x, y, size, size);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = '#58a6ff';
    ctx.beginPath();
    ctx.moveTo(x + size * 0.50, y + size * 0.84);
    ctx.lineTo(x + size * 0.34, y + size * 0.60);
    ctx.lineTo(x + size * 0.66, y + size * 0.60);
    ctx.closePath();
    ctx.fill();

    ctx.strokeStyle = '#e6edf3';
    ctx.lineWidth = Math.max(1.5, size * 0.06);
    ctx.beginPath();
    ctx.moveTo(x + size * 0.50, y + size * 0.60);
    ctx.lineTo(x + size * 0.50, y + size * 0.38);
    ctx.stroke();

    ctx.fillStyle = '#ff7b72';
    ctx.beginPath();
    ctx.arc(x + size * 0.50, y + size * 0.36, size * 0.07, 0, Math.PI * 2);
    ctx.fill();

    ctx.strokeStyle = '#7ee787';
    ctx.beginPath();
    ctx.arc(x + size * 0.50, y + size * 0.36, size * 0.22, -Math.PI * 0.78, -Math.PI * 0.22);
    ctx.stroke();
    ctx.restore();
  }

  function saveScreenJpeg() {
    var btn = document.getElementById('btnSave');
    var oldHtml = btn.innerHTML;
    btn.textContent = 'Saving...';
    try {
      viewer.render();
      var glCanvas = viewer.scene.canvas;
      var w = glCanvas.width;
      var h = glCanvas.height;
      var dpr = w / (glCanvas.clientWidth || w);
      var barH = Math.max(46, Math.round(48 * dpr));

      var out = document.createElement('canvas');
      out.width = w;
      out.height = h + barH;
      var ctx = out.getContext('2d');

      var grad = ctx.createLinearGradient(0, 0, w, 0);
      grad.addColorStop(0, '#0f1622');
      grad.addColorStop(1, '#162133');
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, w, barH);
      ctx.fillStyle = '#2f81f7';
      ctx.fillRect(0, barH - Math.max(2, Math.round(2 * dpr)), w, Math.max(2, Math.round(2 * dpr)));

      ctx.drawImage(glCanvas, 0, barH);

      var curX = Math.round(14 * dpr);
      var iconH = Math.round(30 * dpr);
      var iconY = Math.round((barH - iconH) / 2);
      if (corsLogoImg && corsLogoImg.naturalWidth > 0) {
        var lw = Math.round(iconH * (corsLogoImg.naturalWidth / corsLogoImg.naturalHeight));
        ctx.drawImage(corsLogoImg, curX, iconY, lw, iconH);
        curX += lw + Math.round(10 * dpr);
      } else {
        drawDefaultCanvasIcon(ctx, curX, iconY, iconH);
        curX += iconH + Math.round(10 * dpr);
      }

      ctx.fillStyle = '#f0f6fc';
      ctx.font = 'bold ' + Math.round(16 * dpr) + 'px system-ui, sans-serif';
      ctx.textBaseline = 'middle';
      ctx.fillText(LINK.bannerTitle, curX, Math.round(barH / 2));

      var lam = 0.299792458 / LINK.freqGhz;
      var maxR1 = 0.5 * Math.sqrt(lam * LINK.distM);
      var summary = LINK.name1 + ' (' + fmtH(LINK.h1, 0) + ') -> ' + LINK.name2 + ' (' + fmtH(LINK.h2, 0) + ') | '
                  + (LINK.distM / 1000).toFixed(2) + ' km | ' + LINK.freqGhz.toFixed(2) + ' GHz | F1=' + fmtH(maxR1, 1);
      ctx.fillStyle = '#b8c4d0';
      ctx.font = Math.round(12 * dpr) + 'px system-ui, sans-serif';
      ctx.textAlign = 'right';
      ctx.fillText(summary, w - Math.round(14 * dpr), Math.round(barH / 2));
      ctx.textAlign = 'left';

      var st = statusEl.textContent || '';
      if (st) {
        ctx.font = 'bold ' + Math.round(12 * dpr) + 'px system-ui, sans-serif';
        var tw = ctx.measureText(st).width;
        var padX = Math.round(10 * dpr);
        var boxH = Math.round(24 * dpr);
        var bx = Math.round(12 * dpr);
        var by = barH + h - boxH - Math.round(12 * dpr);
        ctx.fillStyle = 'rgba(15, 20, 28, 0.84)';
        ctx.fillRect(bx, by, tw + padX * 2, boxH);
        ctx.fillStyle = statusEl.style.color || '#7ee787';
        ctx.fillText(st, bx + padX, by + Math.round(boxH / 2));
      }

      var fname = ('rf3d_' + LINK.name1 + '_to_' + LINK.name2).replace(/[^A-Za-z0-9_-]+/g, '_') + '.jpg';
      out.toBlob(function (blob) {
        if (!blob) {
          showBootErr('JPEG export returned empty data.');
          btn.innerHTML = oldHtml;
          return;
        }
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = fname;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
        btn.innerHTML = oldHtml;
      }, 'image/jpeg', 0.92);
    } catch (e) {
      showBootErr('Save JPEG failed (cross-origin restriction): ' + (e && e.message ? e.message : String(e)));
      btn.innerHTML = oldHtml;
    }
  }

  // 7. Live Parameter Editing & Unit Switching
  function syncCgiUrl() {
    if (!LINK.isCgi || window.location.protocol === 'file:' || !window.history || !window.history.replaceState) return;
    var u = new URL(window.location.href);
    u.searchParams.set('freq', LINK.freqGhz.toFixed(2));
    u.searchParams.set('h1', LINK.h1.toFixed(1));
    u.searchParams.set('h2', LINK.h2.toFixed(1));
    u.searchParams.set('units', LINK.units);
    window.history.replaceState(null, '', u.toString());
  }

  function applyLinkParameters(normalizeInputs) {
    var fVal  = parseFloat(inFreq.value);
    var h1Raw = parseFloat(inH1.value);
    var h2Raw = parseFloat(inH2.value);

    if (!isNaN(fVal) && fVal >= 0.1 && fVal <= 300) LINK.freqGhz = fVal;
    if (!isNaN(h1Raw)) {
      var h1M = fromDisplayH(h1Raw);
      if (h1M >= 0.5 && h1M <= 1000) LINK.h1 = h1M;
    }
    if (!isNaN(h2Raw)) {
      var h2M = fromDisplayH(h2Raw);
      if (h2M >= 0.5 && h2M <= 1000) LINK.h2 = h2M;
    }

    if (normalizeInputs) syncUnitUi(true);

    recomputeSamples();
    updateMetaBanner();
    rebuildFresnelPrimitives();
    updateTowersAndBeamEntities();
    recolorAllClutterAndUpdateStatus();
    syncCgiUrl();
  }

  function setUnits(newUnit) {
    if (LINK.units === newUnit) return;
    LINK.units = newUnit;
    syncUnitUi(true);
    updateMetaBanner();
    updateTowersAndBeamEntities();
    recolorAllClutterAndUpdateStatus();
    syncCgiUrl();
  }

  btnUnitM.onclick  = function () { setUnits('m'); };
  btnUnitFt.onclick = function () { setUnits('ft'); };

  inFreq.addEventListener('input',  function () { applyLinkParameters(false); });
  inH1.addEventListener('input',    function () { applyLinkParameters(false); });
  inH2.addEventListener('input',    function () { applyLinkParameters(false); });
  inFreq.addEventListener('change', function () { applyLinkParameters(true); });
  inH1.addEventListener('change',   function () { applyLinkParameters(true); });
  inH2.addEventListener('change',   function () { applyLinkParameters(true); });

  // 8. Camera Controls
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

  document.getElementById('btnTx').onclick    = function () { progress = 0.0; slider.value = 0; pctLbl.textContent = '0.0%'; viewFromEndpoint(0.0, 0.25); };
  document.getElementById('btnRx').onclick    = function () { progress = 1.0; slider.value = 1000; pctLbl.textContent = '100.0%'; viewFromEndpoint(1.0, 0.75); };
  document.getElementById('btnOver').onclick  = function () { stopFly(); viewOverview(); };
  document.getElementById('btnReset').onclick = function () {
    LINK.freqGhz = INIT_PARAMS.freqGhz;
    LINK.h1      = INIT_PARAMS.h1;
    LINK.h2      = INIT_PARAMS.h2;
    syncUnitUi(true);
    applyLinkParameters(true);
  };
  document.getElementById('btnSave').onclick  = saveScreenJpeg;

  document.getElementById('chk100').onchange   = function (e) { f100.prim.show = e.target.checked; };
  document.getElementById('chk60').onchange    = function (e) { f60.prim.show  = e.target.checked; };
  document.getElementById('chkRings').onchange = function (e) { ringCollection.show = e.target.checked; };
  document.getElementById('chkOsm').onchange   = function (e) {
    if (osmPrimitive) osmPrimitive.show = e.target.checked;
    if (e.target.checked && !osmBuilt) { LINK.osmEnabled = true; runClutterPipeline(); }
  };
  document.getElementById('chkClutter').onchange = function (e) {
    if (treePrimitive)   treePrimitive.show   = e.target.checked;
    if (fbBldgPrimitive) fbBldgPrimitive.show = e.target.checked;
    if (e.target.checked && !clutterBuilt) { LINK.clutterAuto = true; runClutterPipeline(); }
  };
  document.getElementById('chkNlcdMap').onchange = function (e) {
    if (nlcdOverlayLayer) nlcdOverlayLayer.show = e.target.checked;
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

my %tpl = (
    __TITLE__        => $title_str,
    __BANNER_TITLE__ => $h_banner,
    __LOGO_HTML__    => $logo_html,
    __HUD_TITLE__    => $hud_title,
    __LINK_JSON__    => $link_json,
    __CLUTTER_CHK__  => $clutter_chk,
    __OSM_CHK__      => $osm_chk,
);
$html =~ s/(__[A-Z0-9_]+__)/exists $tpl{$1} ? $tpl{$1} : $1/ge;

if ($is_cgi) {
    print "Content-Type: text/html; charset=UTF-8\r\n"
        . "X-Content-Type-Options: nosniff\r\n"
        . "X-Frame-Options: SAMEORIGIN\r\n"
        . "Referrer-Policy: strict-origin-when-cross-origin\r\n\r\n";
}
print $html;

# ---------------- Perl Helpers ----------------

sub send_cgi_error {
    my ($code, $reason, $msg) = @_;
    print "Status: $code $reason\r\n"
        . "Content-Type: text/plain; charset=UTF-8\r\n"
        . "X-Content-Type-Options: nosniff\r\n\r\n$msg\n";
    exit 0;
}

sub print_cgi_json_headers {
    my ($code, $reason) = @_;
    print "Status: $code $reason\r\n"
        . "Content-Type: application/json; charset=UTF-8\r\n"
        . "X-Content-Type-Options: nosniff\r\n"
        . "Referrer-Policy: strict-origin-when-cross-origin\r\n\r\n";
}

sub cache_writable_dir {
    my ($base, $sub) = @_;
    return undef unless defined $base && length $base;
    return undef unless -d $base && -o $base;
    my $dir = "$base/$sub";
    eval { make_path($dir, { mode => 0700 }) unless -d $dir; };
    return (-d $dir && -o $dir) ? $dir : undef;
}

sub cache_has_room {
    my ($base) = @_;
    my $count = 0;
    if (opendir my $dh, $base) {
        while (readdir $dh) { $count++; return 0 if $count > $MAX_CACHE_FILES; }
        closedir $dh;
    }
    return 1;
}

sub handle_fetch_nlcd {
    my ($qp, $cache) = @_;
    my $z  = $qp->{z};
    my $tx = $qp->{x};
    my $ty = $qp->{y};

    if (!defined $z || !defined $tx || !defined $ty
        || $z  !~ /^\d{1,2}$/ || $tx !~ /^\d{1,6}$/ || $ty !~ /^\d{1,6}$/
        || $z < 8 || $z > 14) {
        send_cgi_error(400, 'Bad Request', 'Invalid NLCD tile coordinates.');
    }
    my $n = 2 ** $z;
    if ($tx >= $n || $ty >= $n) {
        send_cgi_error(400, 'Bad Request', 'Tile out of range.');
    }

    # Restrict requests to CONUS bounds so MRLC GeoServer is not queried for ocean/foreign tiles
    my $lon_c  = ($tx + 0.5) / $n * 360.0 - 180.0;
    my $y_norm = PI * (1.0 - 2.0 * ($ty + 0.5) / $n);
    my $sinh_y = (exp($y_norm) - exp(-$y_norm)) * 0.5;
    my $lat_c  = atan2($sinh_y, 1.0) * 180.0 / PI;
    if ($lon_c < -131 || $lon_c > -63 || $lat_c < 21 || $lat_c > 51) {
        send_cgi_error(404, 'Not Found', 'Outside CONUS NLCD coverage.');
    }

    my $dir = cache_writable_dir($cache, "nlcd21/$z/$tx");
    my $cf  = defined($dir) ? "$dir/$ty.png" : undef;
    my $png;

    if (defined($cf) && -f $cf && -s $cf) {
        if (open my $fh, '<:raw', $cf) { local $/; $png = <$fh>; close $fh; }
    }
    if (!defined $png) {
        my $origin = 20037508.342789244;
        my $tile_m = (2.0 * $origin) / $n;
        my $minx   = -$origin + $tx * $tile_m;
        my $maxx   = -$origin + ($tx + 1) * $tile_m;
        my $maxy   =  $origin - $ty * $tile_m;
        my $miny   =  $origin - ($ty + 1) * $tile_m;

        my $url = sprintf(
            '%s?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap&LAYERS=NLCD_2021_Land_Cover_L48'
          . '&STYLES=&SRS=EPSG:3857&BBOX=%.2f,%.2f,%.2f,%.2f&WIDTH=256&HEIGHT=256'
          . '&FORMAT=image/png&TRANSPARENT=TRUE',
            $NLCD_WMS_URL, $minx, $miny, $maxx, $maxy
        );
        my $ua_nlcd = LWP::UserAgent->new(
            timeout  => 12,
            max_size => 2_000_000,
            agent    => 'RFLink3DViewer/1.11 (perl-cgi-rf-tool)',
        );
        my $resp = $ua_nlcd->get($url);
        if ($resp->is_success && substr($resp->content, 0, 8) eq "\x89PNG\r\n\x1a\n") {
            $png = $resp->content;
            if (defined($cf) && cache_has_room($dir) && open my $fh, '>:raw', $cf) {
                print $fh $png;
                close $fh;
            }
        }
    }

    if (defined $png) {
        print "Status: 200 OK\r\n"
            . "Content-Type: image/png\r\n"
            . "Cache-Control: public, max-age=86400\r\n"
            . "X-Content-Type-Options: nosniff\r\n\r\n";
        binmode STDOUT;
        print $png;
    } else {
        send_cgi_error(502, 'Bad Gateway', 'NLCD tile unavailable.');
    }
}

sub fetch_osm_cached {
    my ($ua, $la1, $lo1, $la2, $lo2, $dist_m, $cache) = @_;
    my $key = sprintf('%.4f_%.4f_%.4f_%.4f', $la1, $lo1, $la2, $lo2);
    my $dir = cache_writable_dir($cache, 'osm');
    my $cf  = defined($dir) ? "$dir/$key.json" : undef;

    if (defined($cf) && -f $cf && -s $cf && (time - (stat($cf))[9]) < 86400) {
        if (open my $fh, '<:raw', $cf) {
            local $/; my $d = <$fh>; close $fh;
            return $d if $d =~ /"(?:features|elements)"/;
        }
    }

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
        if (defined($cf) && cache_has_room($dir) && open my $fh, '>:raw', $cf) { print $fh $pp->content; close $fh; }
        return $pp->content;
    }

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
    my $ql = '[out:json][timeout:10];(' . join('', @clauses) . ');out body geom;';

    for my $ep (
        'https://maps.vk.com/osm/tools/overpass/api/interpreter',
        'https://overpass-api.de/api/interpreter'
    ) {
        my $resp = $ua->post($ep, { data => $ql });
        if ($resp->is_success && $resp->content =~ /"elements"/) {
            if (defined($cf) && cache_has_room($dir) && open my $fh, '>:raw', $cf) { print $fh $resp->content; close $fh; }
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
    return undef unless defined $v && length($v) <= 24 && $v =~ /^\s*([+-]?\d+(?:\.\d+)?)\s*$/;
    return 0.0 + $1;
}

sub clean_label {
    my ($s, $max_len) = @_;
    $max_len //= 48;
    $s =~ s/[\x00-\x1f\x7f]//g;
    $s = substr($s, 0, $max_len);
    return length($s) ? $s : 'Site';
}

sub clean_same_origin_url {
    my ($u) = @_;
    $u =~ s/^\s+|\s+$//g;
    $u =~ s/[\x00-\x1f\x7f"'<>\\]//g;
    return '' unless $u =~ m{^/[A-Za-z0-9_.\-/]+(?:\?[A-Za-z0-9_=&.\-]+)?$};
    return substr($u, 0, 250);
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
    my $n  = 2 ** $z;
    my $tx = ((floor($gx / 256) % $n) + $n) % $n;
    my $ty = floor($gy / 256);
    $ty = 0      if $ty < 0;
    $ty = $n - 1 if $ty >= $n;
    my $px = int($gx) - floor($gx / 256) * 256;
    my $py = int($gy) - $ty * 256;
    $px = 0 if $px < 0; $px = 255 if $px > 255;
    $py = 0 if $py < 0; $py = 255 if $py > 255;

    my $key = "$z/$tx/$ty";
    if (!exists $mem->{$key}) {
        my $dir = cache_writable_dir($cache, "terrarium/$z/$tx");
        my $cf  = defined($dir) ? "$dir/$ty.tile" : undef;
        my $data;
        if (defined($cf) && -f $cf && -s $cf) {
            if (open my $fh, '<:raw', $cf) { local $/; $data = <$fh>; close $fh; }
        } else {
            (my $u = $TERRARIUM_URL) =~ s/\{z\}/$z/; $u =~ s/\{x\}/$tx/; $u =~ s/\{y\}/$ty/;
            my $resp = $ua->get($u);
            if ($resp->is_success) {
                $data = $resp->content;
                if (defined($cf) && cache_has_room($dir) && open my $fh, '>:raw', $cf) { print $fh $data; close $fh; }
            }
        }
        $mem->{$key} = (defined $data && substr($data,0,8) eq "\x89PNG\r\n\x1a\n")
            ? GD::Image->newFromPngData($data, 1) : undef;
    }
    my $tile = $mem->{$key} or return 0.0;
    my ($r, $g, $b) = $tile->rgb($tile->getPixel($px, $py));
    return ($r * 256.0 + $g + $b / 256.0) - 32768.0;
}

# GBPPR RF Path Analysis CGI Suite 
(This README Covers `longley.cgi` & `linesite.cgi`)

Web-based **Longley-Rice (ITM)** path-loss analysis and **Multi-Site Line-of-Sight (LOS)** terrain plotting tools powered by **SPLAT!**, **GDAL**, **USGS 3DEP LiDAR**, **ImageMagick**, **HTMLDOC**, and **Leaflet**.

---

## Scripts Overview

| Script | Purpose | Key Outputs |
| :--- | :--- | :--- |
| **`longley.cgi`** | Single-site Longley-Rice (ITM) signal strength & path-loss analysis | Interactive Topo/Imagery Map (with dBm / dB / Standard vs. HD overlay switcher + HAAT plot), cropped static PNGs, horizontal `tx.dcf`/`tx.lcf` legends, `LRLoss.pdf`, `LRLoss.kml`, JPEG & HAAT PNG exports |
| **`linesite.cgi`** *(called by `linesite.main.cgi`)* | 1-to-4 site Line-of-Sight coverage & link geometry | Interactive Topo/Imagery Map (tiered 2 m LiDAR DSM / 3DEP DTM / SPLAT! SDF), pairwise distance & bearing table, click-to-measure, per-site range rings, static hillshade/SPLAT! PNGs, `LOSMap.kml`, JPEG export |

---

## Options & Form Parameters

### `longley.cgi` Parameters
* **Transmitter Location:** `LAT1_D`, `LAT1_M`, `LAT1_S`, `LAT1_val` (`North`/`South`); `LON1_D`, `LON1_M`, `LON1_S`, `LON1_val` (`West`/`East`) — validated within `0–90°` lat and `0–180°` lon.
* **Antenna Heights:** `tx_ant_ht` / `tx_ant_ht_val` (default `50 ft` AGL) and `rx_ant_ht` / `rx_ant_ht_val` (default `10 ft` AGL), in `feet` or `meters`.
* **Frequency & Power:** `frq` / `frq_val` (`MHz` or `GHz`, required `> 0`); `erp` / `erp_val` (`watts`, `kilowatts`, or `dBm`; defaults to `1.0 W` if `<= 0`).
* **Polarization & Coverage:** `polar` (`Horizontal` or `Vertical`); `coverage` / `coverage_val` (`miles` or `kilometers`, `1–300`, default `20 mi`).
* **ITM / Terrain Environment:**
  * `diecon`: 13 Earth dielectric constant presets (defaults to `15.0` Average Ground).
  * `earcon`: Ground conductivity in mS/m (`1–30`, default `5` mS/m = `0.005 S/m`).
  * `climate`: 7 ITM climate regions (defaults to `Continental Temperate`).
  * `nunits`: Atmospheric radio refractive index in N-units (default `301`).
  * `sit` / `time`: Confidence (situation) and reliability (time) variability (`3%` to `97%`, default `50%`).
  * `k`: Effective Earth radius K-factor (`5/12`, `1/2`, `2/3`, `1.0`, `7/6`, `4/3`, `5/3`, `7/4`, `2.0`, `4.0`, `Infinity`; default `4/3`).
  * `gc` / `gc_val`: Ground clutter height (`0–300 ft`, default `50 ft`).
  * `quality`: `Low / Fast` (3 arc-second SRTM3) or `High / Slow` (1 arc-second SRTM1 HD, U.S. only).
  * `geo`: Fallback 2-letter U.S. state code if reverse geocoding fails.

### `linesite.cgi` Parameters (`linesite.main.cgi`)
* **Up to 4 TX Sites:** `LAT1..4_*`, `LON1..4_*`, `tx1..4_ant_ht`, `tx1..4_ant_ht_val`. Site 1 is required; Sites 2–4 are optional (blank or all-zero entries are skipped). Any two active sites `>= 100` miles apart are rejected before processing.
* **Receiver & Path Settings:** `rx_ant_ht` / `rx_ant_ht_val` (default `3 ft`), `k` (default `4/3`), `coverage` / `coverage_val` (max `100 mi`, default `20 mi`), `quality` (`Low / Fast` or `High / Slow`), `geo` (fallback state).

### Internal Async Endpoints
Both `longley.cgi` and `linesite.cgi` support:
* `?poll=MM-DD/XXXXXXXXXX` — Returns JSON progress status (`{"done":false,"status":"..."}` or `{"done":true}`).
* `?view=MM-DD/XXXXXXXXXX` — Serves the completed `tmp/MM-DD/XXXXXXXXXX/page.html`.

---

## How the Scripts Plot the Data

### 1. Non-Blocking Execution & Progress Spinner
On form submission (`POST`), both CGIs validate inputs, create an isolated job directory under `tmp/MM-DD/XXXXXXXXXX` via `File::Temp::tempdir()`, and **double-fork** a detached background worker (`POSIX::setsid()`). The CGI parent exits immediately with the spinner page so Apache's gzip filter (`mod_deflate`) cannot delay rendering. The browser polls `?poll=...` once per second and navigates to `?view=...` when finished.

### 2. Reverse Geocoding & State Overlays
Both scripts query `Geo::Coder::OSM` (Nominatim, 5 s timeout, custom `User-Agent`) using Site 1's coordinates to identify the country and U.S. state, loading `/usr/splat/sdf/<ST>.dat` (cities) and `<ST>.co.dat` (counties) when plotting in the United States.

### 3. `longley.cgi` Plotting Pipeline
1. **Parallel SPLAT! Execution:** Rather than running SPLAT! jobs sequentially on one CPU core, `longley.cgi` forks all jobs simultaneously in isolated `_j0`..`_j4` subdirectories (so `Transmitter-site_report.txt`, `tx.dcf`, and `tx.lcf` never collide):
   * `LRLoss1`: Received Signal Power (dBm, `-dbm`, with cities/counties & KML)
   * `LRLoss2`: Path Loss (dB, without `-dbm`, with cities/counties)
   * `LRLoss1-ngs`: RF-only transparent overlay source for Signal Power (dBm)
   * `LRLoss2-ngs`: RF-only transparent overlay source for Path Loss (dB)
   * `LRLoss1-std-ngs` *(HD mode only)*: Standard 3" Signal Power overlay so you can compare HD 1" vs. Standard 3" directly on the map
2. **Radius Cropping & Web Mercator Reprojection:** SPLAT! always renders whole 1° × 1° `.sdf` tile grids (which can span multiple states in HD mode). `longley.cgi` computes a tight bounding box (`coverage_km * 1.05` around the TX site, clamped to SPLAT!'s KML bounds):
   * Crops and warps each `-ngs` overlay to `EPSG:3857` using `gdal_translate` and multi-threaded `gdalwarp -multi -wo NUM_THREADS=ALL_CPUS`, then strips white (`#FFFFFF`) to transparent alpha via ImageMagick.
   * Crops static `LRLoss1.png` and `LRLoss2.png` via `gdal_translate -srcwin` (or ImageMagick `-crop`).
3. **Horizontal Color Keys & PDF:** Parses `tx.dcf` (dBm) and `tx.lcf` (dB) into horizontal color-key tables (falling back to `LRLoss*-ck.png` if `tx.lcf` isn't generated) and builds `index.html` → `LRLoss.pdf` via `htmldoc` plus a cropped `LRLoss.kml`.
4. **HAAT Extraction & Plotting (`Transmitter-site_report.txt`):**
   * Parses Antenna Height AMSL, overall FCC Part 73.313(d) HAAT, and the 8 average terrain radials (`0°` through `315°` in 45° steps).
   * **Map Overlay (`Show HAAT Radials (2–10 mi)`):** Draws the 2-to-10-mile FCC radials and reference rings directly on the Leaflet map (and JPEG export), color-coded by directional HAAT (green `> +50 ft`, amber `0..+50 ft`, red `< 0 ft`).
   * **HAAT Polar Chart:** Draws a 360° `<canvas>` polar plot comparing the 8-radial Average Terrain elevation (ft AMSL) against the dashed TX Antenna AMSL circle, paired with a directional table and PNG download button.

### 4. `linesite.cgi` Tiered Terrain & LiDAR Pipeline
For U.S. sites (when GDAL is available), `linesite.cgi` automatically chooses the elevation source by coverage radius:

| Coverage Radius | Elevation Source | How It Plots |
| :--- | :--- | :--- |
| **`<= 5 miles`** | **USGS 3DEP 2 m LiDAR DSM** (`3dep-lidar-dsm` COGs via Planetary Computer `/vsicurl/`) layered over **USGS `3DEPElevation` DTM** | Computes viewsheds in local UTM ground meters (`EPSG:326xx`) using `gdal_viewshed` (`-cc = 1/k`), merges 1–4 sites via bitwise OR on P5 PGM masks (`1..15`), colorizes with `gdaldem color-relief`, and warps to `EPSG:3857`. Automatically uses `3DEPElevation` bare-earth DTM if no DSM flight covers the area. |
| **`> 5 miles`** *(Hybrid)* | **SPLAT! SDF** (outer `5..R mi`) + **5-mile 3DEP LiDAR** (inner `0..5 mi` per site) | Runs SPLAT! for the full radius, punches 5-mile circular cutouts out of the SPLAT! overlay in `<canvas>` (`destination-out`), and layers crisp 5-mile LiDAR patches inside each site's circle. |
| **Non-U.S. / fallback** | **SPLAT! SDF** (Standard 3" or HD 1") | Runs SPLAT! with `-ngs` background corner-sampling transparency (handles both white and blue `-c` backgrounds). |

* **Water Void Filling:** Runs `gdal_fillnodata` / `gdal_fillnodata.py` (`-md 500`) to interpolate shoreline elevations across `NoData` lake/coastal pixels before running `gdal_viewshed`.
* **Interactive Tools:** Defaults to **Esri World Imagery** (U.S.) / **Esri World Topo** (non-U.S.), with **USGS US Topo**, **USGS Imagery + Labels**, **Esri World Topo**, and **OpenStreetMap** available in the layer switcher, plus **Show Site Labels**, **Per-Site Range Rings**, **Show Site Links** (off by default), imperial/metric scale bar, **Click-to-Measure** distance & bearing popup, **Site-to-Site Path Summary** table, and client-side **Screenshot (JPEG)** export.

---

## Apache / Linux Server Setup (Debian / Ubuntu / Kali)

### 1. Install Required Packages
```bash
sudo apt update
sudo apt install -y \
  apache2 \
  gdal-bin \
  python3-gdal \
  imagemagick \
  htmldoc \
  libcgi-pm-perl \
  libwww-perl \
  liblwp-protocol-https-perl \
  libjson-pp-perl \
  curl
```

Install `Geo::Coder::OSM`:
```bash
sudo cpan Geo::Coder::OSM
```

Verify tools:
```bash
gdal_viewshed --version     # GDAL 3.x recommended (tested with 3.13.4)
which gdal_fillnodata gdal_fillnodata.py convert htmldoc
```

### 2. SPLAT! Binary & Elevation Tiles
* **SPLAT! v2.0 binary:** `/usr/local/bin/splat` (customized build supporting `-png`, `-kml`, `-ngs`, `-hd -sdelim _`, and HTML site reports).
* **Standard 3 arc-second tiles & US city/county overlays:** `/usr/splat/sdf/` (`*.sdf`, `XX.dat`, `XX.co.dat`).
* **HD 1 arc-second tiles (optional):** `/usr/splat/sdf-hd/` (`LAT1_LAT2_LON1_LON2-hd.sdf`).

### 3. Deploy CGI Scripts & Working Directory
Copy `longley.cgi`, `linesite.cgi`, and `linesite.main.cgi` (plus `longley.main.cgi` / companion forms) into `/usr/lib/cgi-bin/`:
```bash
sudo chmod 755 /usr/lib/cgi-bin/longley.cgi /usr/lib/cgi-bin/linesite.cgi /usr/lib/cgi-bin/linesite.main.cgi
perl -c /usr/lib/cgi-bin/longley.cgi
perl -c /usr/lib/cgi-bin/linesite.cgi
```

Create the `tmp/` workspace writable by Apache (`www-data`):
```bash
sudo mkdir -p /usr/lib/cgi-bin/tmp
sudo chown www-data:www-data /usr/lib/cgi-bin/tmp
sudo chmod 755 /usr/lib/cgi-bin/tmp
```

### 4. Configure Apache2
Enable CGI:
```bash
sudo a2enmod cgid
```

Because `ScriptAlias /cgi-bin/ /usr/lib/cgi-bin/` tells Apache to **execute** files inside `/usr/lib/cgi-bin/`, add an alias and directory rule so generated `.png`, `.pdf`, `.kml`, and `.jpg` files in `/usr/lib/cgi-bin/tmp/` are served as static files instead of executed as scripts.

Add to `/etc/apache2/conf-available/serve-cgi-bin.conf` (or your VirtualHost config in `/etc/apache2/sites-available/000-default.conf`, **before** the `ScriptAlias /cgi-bin/` line):
```apache
Alias /cgi-bin/tmp/ /usr/lib/cgi-bin/tmp/
<Directory "/usr/lib/cgi-bin/tmp">
    Options -ExecCGI -Indexes
    SetHandler default-handler
    AllowOverride None
    Require all granted
</Directory>
```

Test and restart Apache:
```bash
sudo apache2ctl configtest
sudo systemctl restart apache2
```

### 5. Network / Firewall Requirements
* **Server outbound HTTPS (TCP 443):**
  * `nominatim.openstreetmap.org` (reverse geocoding)
  * `elevation.nationalmap.gov` (USGS 3DEP bare-earth elevation)
  * `planetarycomputer.microsoft.com` & `*.blob.core.windows.net` (USGS 3DEP 2 m LiDAR DSM COGs)
* **Client browser outbound HTTPS:**
  * `unpkg.com` (Leaflet 1.9.4 CSS/JS — can also be downloaded and hosted locally)
  * `basemap.nationalmap.gov`, `server.arcgisonline.com`, `tile.openstreetmap.org` (CORS-enabled map tiles)

---

## Maintenance & Troubleshooting

### Periodic Cleanup of `tmp/`
Add a cron job (`sudo crontab -e`) to remove job directories older than 48 hours:
```cron
0 3 * * * find /usr/lib/cgi-bin/tmp -mindepth 2 -maxdepth 2 -mtime +2 -exec rm -rf {} + && find /usr/lib/cgi-bin/tmp -mindepth 1 -maxdepth 1 -type d -empty -delete
```

### Common Checks
* **Syntax check:** `perl -c /usr/lib/cgi-bin/longley.cgi && perl -c /usr/lib/cgi-bin/linesite.cgi`
* **Background worker errors:** Inspect `/usr/lib/cgi-bin/tmp/MM-DD/<job_id>/error.txt` and `/var/log/apache2/error.log`.
* **Test USGS 3DEP connectivity:**
  ```bash
  curl -I --max-time 10 "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer?f=json"
  ```
* **Static plots returning 500 error in browser:** Verify the `Alias /cgi-bin/tmp/` block appears **before** `ScriptAlias /cgi-bin/` in your Apache config so Apache does not try to execute `.png` or `.pdf` files.

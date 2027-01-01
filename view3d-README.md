# GBPPR 3D Microwave Radio Path Analysis (`view3d.cgi`)

An interactive browser-based **3D & 2D RF / Microwave Path and Fresnel Zone Viewer** built as a Perl CGI wrapper around **CesiumJS 1.148** and HTML5 Canvas. It is designed to visualize KML 2.2 path profiles generated from **SPLAT!** via `splat_kml_to_3d.py` (or any compatible KML 2.2 file containing TX/RX `Point` placemarks).

---

## Features

- **3D Terrain & Satellite Imagery:**
  - Uses **Cesium World Terrain** + Bing/Sentinel imagery when a Cesium Ion token is configured.
  - Automatically falls back to public **Esri WorldElevation3D** terrain + **Esri World Imagery** when no token is provided.
- **3D Filled Fresnel Zone (with Obstruction Coloring):**
  - Renders a translucent 3D Fresnel ellipsoid along the $k = 4/3$ Earth-curved Line-of-Sight ray.
  - Clear segments render in **blue**; segments where the Fresnel bottom dips below terrain or clutter render in **red/orange**.
  - Terrain occlusion (`depthTestAgainstTerrain`) shows hills and ridges slicing directly through obstructed zones.
- **Live 2D Elevation & Fresnel Profile Overlay:**
  - Docked HTML5 Canvas chart at the bottom of the screen displaying $k = 4/3$ Earth curvature, terrain, NLCD clutter heights, LOS ray, Fresnel envelope, and worst-case clearance (`Clear` vs. `Obstructed`).
  - Hovering over the 2D chart displays exact distance/elevation/clearance readouts and moves a synced cyan marker along the 3D path on the globe.
- **Interactive RF Parameter Controls:**
  - Switch **Units** (`Feet` default / `Meters`), edit **TX/RX Antenna Heights (AGL)**, **Frequency (MHz)**, **Fresnel Clearance (%)** (`10%–600%` in `10%` steps, defaulting to `60%`), and **Reflection Point** distance from TX.
  - All 3D geometry and the 2D profile update immediately without re-running SPLAT! or resetting your camera angle.
- **USGS NLCD 2021 Clutter & 3D Buildings:**
  - **3D Clutter Objects (NLCD):** Samples USGS NLCD 2021 land-cover classes along the path corridor via a built-in same-origin PNG proxy (`?nlcd_corridor=1`), snaps objects to 3D terrain, and renders 3D trees and buildings with an editable **Clutter Heights** menu.
  - **NLCD 2021 Map Overlay:** Drapes the 2D USGS NLCD classification layer over the terrain with adjustable opacity.
  - **3D Buildings (OSM):** Renders OpenStreetMap 3D buildings (requires a Cesium Ion token).
- **Export:**
  - **Download KML:** Exports an updated KML 2.2 file (including the 3D `Fresnel Zone Shell` polygon mesh and `Reflection Point` marker) matching your current UI settings.
  - **Save JPEG:** Composites both the 3D WebGL scene and the 2D elevation profile chart into a `.jpg` screenshot.

---

## Requirements & Dependencies

### 1. System Packages (Debian / Ubuntu / Kali)
- **Apache 2** with CGI enabled
- **Perl 5**
- **Python 3** (only required if using the companion `splat_kml_to_3d.py` converter)
- **`curl`** *or* **`libio-socket-ssl-perl`** (required for the server-side HTTPS proxy that fetches USGS NLCD clutter tiles from `mrlc.gov`)

Install prerequisites on Debian/Ubuntu/Kali:
```bash
sudo apt update
sudo apt install apache2 perl curl libio-socket-ssl-perl python3
sudo a2enmod cgi
sudo systemctl restart apache2
```

### 2. Perl Modules Used
`view3d.cgi` uses **core Perl modules only** (no CPAN installs required):
- `strict`, `warnings`
- `File::Basename` (`dirname`, `basename`)
- `Cwd` (`abs_path`)
- `HTTP::Tiny` + `IO::Socket::SSL` *(optional—if unavailable, `view3d.cgi` automatically falls back to `curl`)*

### 3. Client Browser Requirements
- Modern browser with WebGL enabled (Chrome, Edge, Firefox, Safari).
- Internet access from the client to load CesiumJS (`cesium.com`), terrain/imagery tiles (`arcgisonline.com` / `arcgis.com` or `cesium.com`), and optionally NLCD WMS tiles (`mrlc.gov`).

---

## Installation & Configuration

### 1. Install `view3d.cgi`
Copy `view3d.cgi` into the same `cgi-bin` directory as your `path.main.cgi` (for example `/www/cgi-bin/` or `/var/www/html/cgi-bin/`) and make it executable:

```bash
sudo cp view3d.cgi /www/cgi-bin/view3d.cgi
sudo chmod 755 /www/cgi-bin/view3d.cgi
perl -c /www/cgi-bin/view3d.cgi
```
Expected output: `view3d.cgi syntax OK`.

### 2. Directory Layout & Path Rules
For security, `view3d.cgi` restricts KML file access to a `tmp/` subdirectory and blocks `..` traversal. It automatically searches for `tmp/<subpath>.kml` under:
1. The directory where `view3d.cgi` resides (`dirname(abs_path($0))`)
2. `/www/cgi-bin/`
3. `/var/www/html/cgi-bin/`

Make sure your KML files are readable by the Apache user (`www-data`) and match the regex:
```text
^tmp/[A-Za-z0-9_./-]+\.kml$
```

### 3. Apache Configuration Updates
- **CGI Execution:** Ensure your Apache site config has `ScriptAlias /cgi-bin/` pointing to your `cgi-bin` directory (e.g., `/www/cgi-bin/` or `/var/www/html/cgi-bin/`) with `Options +ExecCGI` and `AddHandler cgi-script .cgi`.
- **Direct `.kml` Downloads (Optional):** `view3d.cgi?kml=...&download=1` already sets `Content-Type: application/vnd.google-earth.kml+xml`. If you also serve `.kml` files directly from Apache outside `view3d.cgi`, add these MIME types in `/etc/apache2/mods-available/mime.conf` or `.htaccess`:
  ```apache
  AddType application/vnd.google-earth.kml+xml .kml
  AddType application/vnd.google-earth.kmz .kmz
  ```
  Then reload Apache:
  ```bash
  sudo systemctl reload apache2
  ```

### 4. Cesium Ion Token Configuration (Optional)
Inside `view3d.cgi`, configure `$ION_TOKEN`:
```perl
my $ION_TOKEN = "";
```
- **With `$ION_TOKEN` set** (free community token from [ion.cesium.com](https://ion.cesium.com/)):
  - Enables **Cesium World Terrain** and **Bing/Sentinel imagery**.
  - Unlocks the **3D Buildings (OSM)** checkbox.
  - *Security tip:* In your Cesium Ion dashboard, restrict the token's **Allowed URLs** to your server domain (e.g., `http://example.com/*`) since `$ION_TOKEN` is passed to the client browser.
- **With `$ION_TOKEN = ""`** (empty):
  - Automatically uses public **Esri WorldElevation3D** terrain and **Esri World Imagery** satellite tiles.
  - **3D Buildings (OSM)** is disabled in the UI.

---

## Companion Converter: `splat_kml_to_3d.py`

Stock SPLAT! `.kml` output (`TX-to-RX.kml`) contains invalid XML entities (`&deg;`, Latin-1 `0xB0` bytes, unescaped `<BR>`) and omits 3D tower heights and Fresnel geometry. Install `/usr/local/bin/splat_kml_to_3d.py` (`chmod +x`) to convert it:

```bash
/usr/local/bin/splat_kml_to_3d.py TX-to-RX.kml \
  --tx-name "TX Site" --rx-name "RX Site" \
  --units feet \
  --tx-ground 600 --tx-agl 100 \
  --rx-ground 615 --rx-agl 100 \
  --refl-point 1.10 \
  -f 5800 -fz 60 \
  -o TX-to-RX-3D.kml
```

### `splat_kml_to_3d.py` Options
| Flag | Default | Description |
| :--- | :--- | :--- |
| `kml` | *(required)* | Input SPLAT! KML file (`TX-to-RX.kml`) |
| `--tx-name`, `--rx-name` | From KML | Override TX/RX placemark names |
| `--tx-ground`, `--rx-ground` | `0.0` | Ground elevation AMSL (`meters` or `feet` per `--units`) |
| `--tx-agl`, `--rx-agl` | From KML | Antenna height AGL (`meters` or `feet` per `--units`) |
| `--units` | `meters` | `meters` or `feet` (also sets `--refl-point` to km or mi) |
| `--refl-point` | `None` | Reflection point distance from TX (`mi` if `feet`, `km` if `meters`) |
| `-f`, `--freq` | `915.0` | Operating frequency in MHz |
| `-k`, `--k-factor` | `1.3333` | Effective Earth radius multiplier ($4/3$) |
| `-fz`, `--fresnel-pct` | `60.0` | Fresnel zone percentage |
| `-n`, `--steps` | `200` | Number of segments along the path |
| `-o`, `--output` | `-` | Output KML file path (`-` for stdout) |

### Linking from `path.main.cgi`
```html
<a href="/cgi-bin/view3d.cgi?kml=/cgi-bin/tmp/12-21/2817668/TX-to-RX-3D.kml&amp;download=1">Download KML</a>
|
<a href="/cgi-bin/view3d.cgi?kml=/cgi-bin/tmp/12-21/2817668/TX-to-RX-3D.kml" target="_blank" rel="noopener">View 3D in Browser</a>
```

---

## `view3d.cgi` URL Query Parameters

| Parameter | Example | Description |
| :--- | :--- | :--- |
| `kml` | `kml=/cgi-bin/tmp/12-21/2817668/TX-to-RX-3D.kml` | Path to KML file (`tmp/...`, `/tmp/...`, or `/cgi-bin/tmp/...` accepted) |
| `refl` / `refl_point` | `refl=1.10` | Optional reflection point distance from TX (in miles) |
| `raw=1` | `kml=...&raw=1` | Streams raw KML XML (`application/vnd.google-earth.kml+xml`) |
| `download=1` | `kml=...&download=1` | Streams KML as a file download attachment |
| `nlcd_corridor=1` | `nlcd_corridor=1&bbox=-88.05,44.49,-87.94,44.53` | Server-side WMS proxy returning a 256×256 NLCD 2021 PNG |

---

## Web UI Controls

### Left Control Panel
- **Units (`Feet (ft)` / `Meters (m)`):** Defaults to `Feet (ft)`. Switching units converts TX/RX antenna heights, ground AMSL readouts, reflection point (`mi` ↔ `km`), and all clutter heights.
- **TX Height (AGL) / RX Height (AGL):** Antenna heights above ground. (Ground bases are automatically snapped to Cesium's 3D terrain surface on load.)
- **Freq (MHz):** Operating frequency used to calculate the Fresnel radius.
- **Fresnel (%):** Dropdown from `10%` to `600%` in `10%` steps (defaults to `60%`). Changing it redraws immediately.
- **Refl Point (`mi` / `km`):** Distance from TX to mark the reflection bounce point on both the 3D globe and 2D profile. Clear the box to hide it.
- **3D Filled Fresnel Zone:** Toggles the translucent 3D Fresnel ellipsoid (blue = clear, red/orange = obstructed).
- **3D Clutter Objects (NLCD):** Samples USGS NLCD 2021 land cover along a ~200 m corridor around the path and draws 3D trees and buildings snapped to the terrain.
- **Edit Clutter Heights ▸:** Expands per-class height inputs for NLCD classes (`21–24` Developed, `41–43` Forest, `52` Shrub, `82` Crops, `90` Woody Wetlands). Click **Update Clutter** to resize both 3D objects and the 2D profile clutter layer immediately.
- **Clip Map to Path Area (Fast):** Checked by default; restricts Cesium terrain/imagery loading to the path bounding box for fast startup. Uncheck to explore the full globe.
- **NLCD 2021 Map Overlay:** Drapes the 2D MRLC NLCD color layer on the terrain with an **Overlay Opacity** slider.
- **3D Buildings (OSM):** Toggles Cesium OSM 3D Buildings (requires `$ION_TOKEN`).
- **Apply** *(or press `Enter`)*: Redraws the 3D KML, filled Fresnel zone, reflection marker, and 2D profile without resetting the camera.
- **Reset View:** Flies the camera back to frame the full TX–RX path.
- **Download KML:** Exports the currently displayed 3D KML (including edits made in the UI).
- **Save JPEG:** Captures the 3D view + 2D profile chart into a `.jpg` file.

### Bottom 2D Profile Overlay
- Displays $k = 4/3$ curved-Earth terrain, NLCD clutter heights (when enabled), straight LOS ray, Fresnel envelope, TX/RX towers, and Reflection Point.
- Shows a **Clear** (green) or **Obstructed** (red) badge with the minimum clearance and its distance from TX.
- Click **Hide ▾** / **Show 2D Profile ▴** to collapse or expand the chart.

---

## Troubleshooting

- **`404 Not Found` on `/cgi-bin/view3d.cgi`:** Confirm `view3d.cgi` is in the exact `cgi-bin` directory configured by Apache's `ScriptAlias /cgi-bin/` (the same folder as `path.main.cgi`) and has `chmod 755`.
- **`400 Invalid KML path`:** The `kml=` parameter must end in `.kml`, contain no `..`, and resolve under `tmp/`.
- **`502 Failed to fetch NLCD data from mrlc.gov`:** Ensure `curl` (or `libio-socket-ssl-perl`) is installed on the server and the server has outbound HTTPS access to `www.mrlc.gov`.
- **`Save JPEG` blocked by CORS:** Browser security blocks canvas export if an external non-CORS WMS image is rendered onto WebGL. Uncheck **NLCD 2021 Map Overlay** before saving (note: **3D Clutter Objects (NLCD)** uses the local proxy and works normally with **Save JPEG**).
- **Blank white page after editing:** Run `perl -c view3d.cgi` to check for Perl syntax errors, and press `F12` → **Console** in your browser to inspect any JavaScript errors.

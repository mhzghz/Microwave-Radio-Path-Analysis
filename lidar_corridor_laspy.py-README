================================================================================
USGS 3DEP AIRBORNE LIDAR CORRIDOR EXTRACTOR (lidar_corridor_laspy.py)
================================================================================

A standalone Python 3 tool that streams cloud-native USGS 3DEP Airborne LiDAR
(Entwine Point Tile / .laz) point clouds from AWS (usgs-lidar-public) along a
narrow corridor between two GPS coordinates in the United States.

No PDAL, Conda, or C++ compilation is required. It uses laspy[lazrs] + NumPy
with multi-threaded HTTP/TLS keep-alive pooling and generates both a binned
tab-separated profile (TSV) and an optional high-resolution gnuplot/ImageMagick
profile image (PNG) with RF Fresnel clearance and specular reflection analysis.


--------------------------------------------------------------------------------
1. FEATURES
--------------------------------------------------------------------------------

LiDAR Discovery & Streaming:
  * Automatic Survey Matching:
      - Downloads and caches the USGS 3DEP boundaries GeoJSON index from
        hobuinc/usgs-lidar (30-day cache, default:
        /var/cache/usgs-lidar/usgs_lidar_resources.geojson).
      - Samples 61 points along the TX-to-RX path and selects the newest
        overlapping survey(s) by year and coverage (or all overlapping surveys
        when --all-surveys is specified).
  * Fast EPT Octree Traversal & Keep-Alive Downloads:
      - Walks the Entwine octree down to the requested resolution (--res) and
        uses a Separating Axis Theorem (SAT) bounding-box test so only tiles
        intersecting the rotated corridor polygon are downloaded.
      - Reuses persistent HTTPS connections per worker thread for fast S3 tile
        streaming.
  * ASPRS Classification, Despiking & Ground Interpolation:
      - Filters out noise points (ASPRS Class 7 and Class 18) and suppresses
        isolated 1-2 point aerial outliers (birds/clouds/stray returns) while
        preserving real multi-point building rooftops and trees (disable with
        --no-despike).
      - Separates Bare Earth Ground (Class 2), Buildings (Class 6), Trees /
        Vegetation (Classes 3-5), Bridge Decks (Class 17), Water (Class 9),
        and unclassified above-ground clutter (Class 1, used for trees in many
        USGS 3DEP surveys).
      - Computes per-bin median ground elevation (Class 2, or Class 9 water
        surface) and linearly interpolates ground elevation under wide roofs
        or bridges that have no ground returns.

RF Link & Propagation Analysis (when --freq, --h1, --h2 are supplied):
  * Real-Structure Fresnel Clearance:
      - Computes worst-case 1st Fresnel zone clearance (%) against the true
        LiDAR Digital Surface Model (buildings + trees + terrain) using the
        configured effective Earth radius (--k).
      - Flags PASS (>= 60%) or OBSTRUCTED (< 60%) with the exact distance,
        feature type, and height AGL.
  * Specular Reflection Scanner (Exposed Ground, Water & Flat Rooftops):
      - Scans across K = [0.67 .. 1.33] for physically reachable specular
        reflection points:
          * Ground & Water bins reflect at ground_ft (rho0 = 0.70 / 0.90).
          * Building & Bridge bins reflect off the rooftop (bldg_ft / dsm_ft,
            rho0 = 0.65 / 0.55) rather than the ground underneath, and require
            a flat roof span >= 25 m (within +/- 5 ft) so small pitched houses
            are treated as scatterers rather than mirrors.
          * Tree / Vegetation bins are excluded as specular mirrors because
            foliage scatters/absorbs RF energy and blocks ground bounces.
      - Evaluates TX->Refl and Refl->RX line-of-sight against BOTH Bare Ground
        and the full LiDAR DSM (buildings + trees). A candidate is marked clear
        only when both legs clear all LiDAR structures and terrain.
      - Computes Fresnel zone number (N) and approximate two-ray fade depth.
      - Optionally forces evaluation of a specific distance via --refl-mi.
  * Flexible K-Factor Input:
      - Accepts decimals (1.333, 0.667), fractions (4/3, 2/3, 5/12), or flat
        Earth (Infinity, inf, flat, 0).

Profile Plot (--plot):
  * Generates a 2000x1600 PNG (plus monospace footer) using gnuplot +
    ImageMagick:
      - K-curved Earth terrain, buildings, and trees (+ d1*d2/(1.5*K) Earth
        bulge) with straight LOS beam, Fresnel ellipses, and reflected ray
        matching path.cgi's TerrainProfile1.png and PathProfile1.png.
      - Header matching TerrainProfile1.png (Frequency, True/Magnetic North
        Azimuths, DMS Lat/Lon, Ground Elevation, Antenna Height AGL, and
        inside boxed white-background AMSL antenna elevation labels).
      - Automatically extends bare-earth ground flush to 0 and dist_mi if a
        LiDAR survey boundary stops slightly short of an endpoint.
      - Layered fills: Trees / Above-Ground Clutter (forest green), Buildings
        Class 6 (charcoal slate), Bare Earth Ground (brown), LOS Beam (blue),
        shaded 60% First Fresnel Zone (red), 100% First Fresnel Zone (green),
        and dashed/dotted Specular Reflection rays.
      - Wildlife markers: Turkey (U+1F983) perched on the tallest tree in the
        middle portion (18%-82%) of the path, Eagle (U+1F985) soaring in the
        widest open-sky clearing, and Duck (U+1F986) placed on the widest
        Class 9 Water crossing (if present).
      - Fixed-font (DejaVu-Sans-Mono) summary block appended along the bottom
        with coordinates, dataset URL, tile/point stats, tallest building,
        max clutter, Fresnel clearance, and reflection LOS checks.


--------------------------------------------------------------------------------
2. COMMAND-LINE OPTIONS
--------------------------------------------------------------------------------

Required Coordinates (decimal degrees, WGS84):
  --lat1 FLOAT          TX Latitude (North positive, South negative)
  --lon1 FLOAT          TX Longitude (West negative, East positive)
  --lat2 FLOAT          RX Latitude (North positive, South negative)
  --lon2 FLOAT          RX Longitude (West negative, East positive)

Corridor & EPT Tuning:
  --width FLOAT         Total corridor width in meters (default: 30.0)
  --res FLOAT           EPT octree query resolution in meters (default: 2.0;
                        4.0 is ~4x faster on 5-15 mile paths)
  --step FLOAT          Output profile bin length in meters (default: 10.0)
  --workers INT         Parallel tile download threads (default: 8)
  --all-surveys         Query all overlapping 3DEP surveys instead of newest
  --no-despike          Disable isolated 1-2 point bird/noise spike filtering
  --cache PATH          Path to cached boundaries GeoJSON
                        (default: /var/cache/usgs-lidar/usgs_lidar_resources.geojson)
  --refresh-index       Force re-download of USGS 3DEP boundaries GeoJSON

RF & Header Parameters:
  --tx-name STR         TX site label (default: TX)
  --rx-name STR         RX site label (default: RX)
  --h1 FLOAT            TX antenna center height AGL in feet
  --h2 FLOAT            RX antenna center height AGL in feet
  --freq FLOAT          Frequency in GHz (required with --h1/--h2 for Fresnel)
  --k VAL               Effective Earth radius K-factor: float (1.333),
                        fraction (4/3, 2/3), or Infinity/0 (default: 1.333)
  --refl-mi FLOAT       Force specular reflection evaluation/plot at distance
                        (miles from TX)
  --az-tx FLOAT         Override True North TX->RX azimuth in degrees
  --az-rx FLOAT         Override True North RX->TX azimuth in degrees
  --az-mn-tx FLOAT      Optional Magnetic North TX->RX azimuth in degrees
  --az-mn-rx FLOAT      Optional Magnetic North RX->TX azimuth in degrees

Outputs:
  --out PATH            Output TSV file path (default: lidar_profile.tsv)
  --plot                Generate PNG profile plot via gnuplot + ImageMagick
  --out-plot PATH       Output PNG file path (default: lidar_preview.png)


--------------------------------------------------------------------------------
3. OUTPUT TSV COLUMNS (--out)
--------------------------------------------------------------------------------

The output TSV file contains 8 tab-separated columns (in raw AMSL feet,
independent of --k):

  dist_mi    Distance from TX (miles)
  ground_ft  Bare-earth ground elevation AMSL (feet, Class 2 / interpolated)
  dsm_ft     Maximum LiDAR surface elevation AMSL (feet, despiked non-noise)
  bldg_ft    Classified building elevation AMSL (feet, Class 6)
  veg_ft     Classified vegetation elevation AMSL (feet, Classes 3-5)
  hag_ft     Height Above Ground of tallest clutter in bin (dsm_ft - ground_ft)
  feature    Dominant bin class: Ground, Water, Building, Trees,
             Trees/Unclass, or Bridge
  pts        Number of non-noise LiDAR points falling inside the bin


--------------------------------------------------------------------------------
4. LINUX INSTALLATION (DEBIAN / UBUNTU)
--------------------------------------------------------------------------------

Step 1: Install System Dependencies
-----------------------------------
  sudo apt update
  sudo apt install -y \
    python3 \
    python3-venv \
    gnuplot \
    imagemagick \
    fonts-dejavu-core \
    gsfonts

  Notes:
    * Verify gnuplot supports pngcairo:
        gnuplot -e "set term pngcairo"
    * fonts-dejavu-core provides DejaVu-Sans-Mono for the bottom summary block.
    * If your server does not already have an emoji font for the gnuplot
      Unicode birds (Eagle/Turkey/Duck), install one such as:
        sudo apt install -y fonts-noto-color-emoji

Step 2: Create Persistent Python Virtual Environment
----------------------------------------------------
  Do NOT place the virtual environment in /tmp if /tmp is cleared on reboot.
  Install it under /opt:

    sudo python3 -m venv /opt/lidar-venv
    sudo /opt/lidar-venv/bin/pip install "laspy[lazrs]"

  (laspy[lazrs] installs prebuilt Linux wheels for laspy, lazrs, and numpy
  with no C++ compiler required.)

Step 3: Create Persistent GeoJSON Cache Directory
-------------------------------------------------
  If running from Apache/CGI (www-data), give www-data ownership so it can
  write and refresh the 30-day boundaries index cache:

    sudo mkdir -p /var/cache/usgs-lidar
    sudo chown www-data:www-data /var/cache/usgs-lidar

  (Optional) Pre-warm the index file right away:
    sudo -u www-data curl -fsSL \
      https://raw.githubusercontent.com/hobuinc/usgs-lidar/master/boundaries/resources.geojson \
      -o /var/cache/usgs-lidar/usgs_lidar_resources.geojson

Step 4: Install the Script
--------------------------
    sudo cp lidar_corridor_laspy.py /usr/local/bin/lidar_corridor_laspy.py
    sudo chmod 755 /usr/local/bin/lidar_corridor_laspy.py


--------------------------------------------------------------------------------
5. USAGE EXAMPLES & TESTING
--------------------------------------------------------------------------------

Basic CLI Test (as Apache user www-data):
  sudo -u www-data /opt/lidar-venv/bin/python /usr/local/bin/lidar_corridor_laspy.py \
    --lat1 44.5133 --lon1 -88.0133 \
    --lat2 44.4750 --lon2 -87.9600 \
    --tx-name TX --rx-name RX \
    --h1 80 --h2 60 --freq 5.8 --k 4/3 \
    --width 30 --res 4.0 --step 10 \
    --out /tmp/test_lidar.tsv --plot --out-plot /tmp/test_lidar.png

Sub-Refractive Worst-Case K-Factor Test (K = 2/3):
  /opt/lidar-venv/bin/python /usr/local/bin/lidar_corridor_laspy.py \
    --lat1 44.5133 --lon1 -88.0133 \
    --lat2 44.4750 --lon2 -87.9600 \
    --h1 80 --h2 60 --freq 5.8 --k 2/3 --res 4.0 --plot


--------------------------------------------------------------------------------
6. TROUBLESHOOTING
--------------------------------------------------------------------------------

* "No USGS 3DEP EPT LiDAR datasets found covering this path":
    The path is outside the US or in one of the small remaining areas not yet
    published in AWS usgs-lidar-public. Try --refresh-index if the survey is
    brand new.

* Slow runtime on paths > 10 miles:
    Increase --res (e.g., 4.0 or 8.0) and --step (e.g., 20 or 35) to reduce the
    number of EPT octree .laz tiles fetched over HTTPS.

* "Permission denied" writing _lidar_prev_*.gp / _lidar_fres_*.gp:
    Ensure you are running the latest version that writes temporary gnuplot
    files to tempfile.gettempdir() (/tmp) rather than the current directory.

* ImageMagick "not authorized by the security policy '@...'" error:
    Ensure append_footer_block() passes text directly via "label:..." (with %
    escaped as %%) rather than "label:@file.txt", which Debian/Ubuntu's
    default /etc/ImageMagick-6/policy.xml blocks.

* Trees appear as "Trees/Unclass" instead of "Trees (Class 3-5)":
    Many USGS 3DEP LiDAR deliveries classify Ground (2) and Buildings (6)
    while leaving vegetation in Class 1 (Unclassified). Both Class 3-5 and
    above-ground Class 1 points are captured in dsm_ft and plotted in green.
================================================================================

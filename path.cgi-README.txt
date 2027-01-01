================================================================================
GBPPR MICROWAVE RADIO PATH ANALYSIS (path.cgi)
================================================================================

A Perl CGI web application for microwave and RF point-to-point path analysis,
link budgeting, Fresnel zone clearance, terrain/land-cover profiling, multipath
reliability modeling, and topographical RF coverage mapping powered by SPLAT!,
GDAL, gnuplot, ImageMagick, and Leaflet.

  Version : v3.00 (Dec 2026)
  License : GPL (Copyright 2003-2026 Green Bay Professional Packet Radio)
  Website : http://www.gbppr.net / http://www.gbppr.net/splat
  Contact : contact@gbppr.net


--------------------------------------------------------------------------------
1. FEATURES & CAPABILITIES
--------------------------------------------------------------------------------

RF & Propagation Modeling:
  * Path Distance & Bearings:
      - Vincenty ellipsoid great-circle distance (GIS::Distance) or spherical
        fallback.
      - True North and Magnetic North azimuths using the built-in WMM2025
        geomagnetic model.
  * Terrain & ITWOMv3 Modeling:
      - Runs SPLAT! (-itwom) at Standard 3-arc-second (SRTMv3) or HD
        1-arc-second (ASTER) resolution (100 miles maximum path length).
  * Fresnel Zone & Clearance Analysis:
      - Plots the 1st Fresnel zone and a custom N% Fresnel zone (default 60%)
        with worst-case terrain clearance detection.
  * Terrain Specular Reflection Scanner:
      - Scans the terrain profile across K = [0.67 .. 1.33] (or configured K
        range) for unobstructed reflection points, computing Fresnel reflection
        phase change, vertical antenna pattern discrimination, NLCD surface
        reflectivity, and two-ray fade depth.
  * Atmospheric, Rain & Diffraction Losses:
      - ITU-R P.676-3 oxygen and water vapor attenuation
      - Crane and NASA simplified rain attenuation (with ITU P.530 effective
        rain distance)
      - NASA fog attenuation (5+ GHz)
      - ITU-R P.526-14 smooth-earth diffraction loss
      - ITU temperate foliage loss estimate
  * Link Budget & Fade Margins:
      - Free-space and ITWOMv3 received signal levels (dBm and uV)
      - Thermal fade margin and composite fade margin (dispersive, external
        interference, and adjacent channel fade margins)
  * Reliability & Diversity (Vigants-Barnett & ITU-R P.530):
      - Vigants-Barnett multipath outage probability (SES/year) & availability
        (%) with vertical space diversity (ideal & odd half-wavelength checks),
        frequency diversity (> 2 GHz), and hybrid (space + frequency) diversity
      - ITU-R P.530-18/19 multipath fade occurrence factor (p0), geoclimatic
        factor (K), subrefractive parameter (vsr), mean terrain clearance (hc),
        worst-month availability, and annual outage/availability (DeltaG), using
        official LogK.csv and dN75.csv 0.25-deg bilinear grid interpolation
        (with automatic ITU-R P.530-15/16 analytical fallback if CSVs are absent)
      - Comparisons against Bell System Short-Haul, Bell System Long-Haul, and
        ITU-R High-Grade targets
  * Regulatory & RF Safety Checks:
      - FCC OET Bulletin 65 power density and general/occupational compliance
        distances
      - FCC Part 15.247 antenna input power limit
      - FCC Part 74.636 / 74.644 max EIRP check
  * Transmission Line Calculator:
      - Built-in attenuation models for 50+ coaxial cables (Times Microwave LMR,
        Andrew HELIAX, RFS HELIFLEX, Belden, M&P), elliptical waveguides
        (Andrew EW/EWP, RFS FLEXWELL), rectangular waveguides (WR42-WR284), or
        user-supplied custom loss.

Generated Charts, Maps & Reports:
  * Path Profiles (gnuplot):
      - TerrainProfile1.png  : K-factor & flat-earth terrain profile, Fresnel
                               zones, obstruction markers, and ITWOM path loss
      - PathProfile1.png     : Clean SPLAT! Fresnel path profile (plus -div)
      - LULCProfile1-ref.png : US NLCD 2021 land cover profile with optional
                               clutter heights and specular reflection ray
  * Topographical Coverage Maps (SPLAT! + GDAL + ImageMagick):
      - TopoMap.png          : Path line and TX/RX markers over USGS Topo
      - LOSMap.png           : Line-of-sight coverage over USGS Topo (+ -div)
      - LossMap1.png / 2.png : Omnidirectional ITWOM path loss (+ -div)
      - DirMap.png           : Directional ITWOM received power (-dbm) with
                               Gaussian azimuth/elevation pattern and downtilt
  * Interactive Maps, 3D Google Earth & Exports:
      - DirMap_viewer.html   : Interactive Leaflet viewer with Esri Satellite,
                               USGS Topo, USGS Imagery+Topo, OpenTopoMap, and
                               OpenStreetMap layers, RF opacity slider,
                               DirMap.kml/kmz download, and JPEG export.
      - TopoMap_viewer.html  : Interactive Leaflet path map (if patched) with
                               TX/RX & reflection point markers, basemap
                               switcher, TopoMap.kml/kmz download, and JPEG
                               export.
      - <TX>-to-<RX>-GoogleEarth3D.kmz / .kml (if patched):
                               Pathloss-style Google Earth Pro 3D KML/KMZ with:
                                 * Cyan ground path clamped to terrain
                                 * Red direct LOS beam (K-factor curved)
                                 * Translucent 60% (red) and 100% (green) 3D
                                   Fresnel zone cones (ellipsoids)
                                 * Grey extruded Fresnel-bottom curtain with
                                   yellow top edge
                                 * Vertical yellow clearance sticks and
                                   clickable yellow dots with HTML popup
                                   balloons (Point #, TX/RX distance, DMS and
                                   decimal Lat/Lon, elevation ft/m, and Fresnel
                                   clearance ft/m with obstruction highlight)
                                 * Extruded TX/RX antenna site pushpins
      - <RX>-to-<TX>.pdf     : Combined multi-page PDF report (htmldoc)
      - <TX>-to-<RX>-3D.kml  : 3D KML path export via splat_kml_to_3d.py


--------------------------------------------------------------------------------
2. SCRIPT CONFIGURATION OPTIONS (User Setup Block in path.cgi)
--------------------------------------------------------------------------------

Edit these variables near the top of path.cgi to match your server:

  $fixed_title_line1   Default: "GBPPR Radiation Laboratory"
                       Top header line drawn inside map title boxes.

  $banner              HTML footer/service banner string.

  $url                 Default: "http://gbppr.ddns.net/path.main.cgi"
                       URL of the main HTML input form frontend.

  $ver                 Default: "v3.00"
                       Version label displayed in reports.

  $splat               Default: "/usr/local/bin/splat"
                       Full path to the SPLAT! binary.

  $topo_xml            Default: "/var/www/html/cgi-bin/conf/usgs_topo.xml"
                       GDAL WMS/TMS XML configuration for USGS Topo tiles.

  $p530_dir            Default: "/var/www/html/cgi-bin/conf/p530"
                       Directory containing official ITU-R P.530-18/19 CSV
                       grids (LogK.csv, dN75.csv, LatitudeQuarterDegree.csv,
                       LongitudeQuarterDegree.csv). If absent, falls back to
                       ITU-R P.530-15/16 analytical equations.

  $splatdir            Default: "/usr/splat/sdf"
                       Directory containing 3-arc-sec .sdf elevation tiles and
                       US state .dat / .co.dat city and county files.

  $splatdirhd          Default: "/usr/splat/sdf-hd"
                       Directory containing 1-arc-sec -hd.sdf elevation tiles.

  $pdfdir              Default: "../pdf"
                       Relative web path to coax/waveguide PDF datasheets.

  $gnuplot             Default: "/usr/bin/gnuplot"
                       Full path to gnuplot (must support pngcairo).

  $htmldoc             Default: "/usr/bin/htmldoc"
                       Full path to htmldoc for PDF report generation.

  $do_utm              "yes" or "no" (Default: "yes")
                       Calculates UTM zone/easting/northing via
                       Geo::Coordinates::UTM.

  $do_lulc             "yes" or "no" (Default: "yes")
                       Generates US NLCD 2021 land cover profiles and clutter
                       heights using FCC TVStudy ptelev and dbase.

  $do_vinc             "yes" or "no" (Default: "yes")
                       Uses Vincenty ellipsoid distance via GIS::Distance;
                       "no" uses spherical math.

  $rf_opacity          Default: 0.65
                       Opacity (0.0 - 1.0) of RF overlays over USGS Topo.

  $title_gravity       Default: "North"
                       ImageMagick gravity for map title ("North", "NorthWest").

  $ck_gravity          Default: "SouthWest"
                       Color-key gravity ("SouthWest", "SouthEast", "NorthEast",
                       "NorthWest").

  $ck_bg_opacity       Default: 0.55
                       Frosted backing opacity behind color-key (0 = transparent).

  $DEBUG               0 or 1 (Default: 0)
                       0 = leave temporary files in tmp/MM-DD/<RAN>;
                       1 = unlink intermediate files after completion.

  $do_ai               "yes" or "no" (Default: "yes")
                       Runs experimental /usr/local/bin/rf_link_report.pl and
                       adds link to rf3d.cgi.


--------------------------------------------------------------------------------
3. CGI POST FORM PARAMETERS
--------------------------------------------------------------------------------

path.cgi reads URL-encoded POST parameters from STDIN:

Site & Project Info:
  project               Project title (max 26 chars)
  tx_name, rx_name      Site names (alphanumeric, max 15 chars; default TX / RX)
  tx_notes, rx_notes    Site equipment notes (max 20 chars)
  tx_ant_notes          TX antenna model/notes (max 20 chars)
  rx_ant_notes          RX antenna model/notes (max 20 chars)
  geo                   Fallback 2-letter US state code if OSM lookup fails

Coordinates:
  LAT1_D, LAT1_M, LAT1_S, LAT1_val ("North" / "South")   TX Latitude
  LON1_D, LON1_M, LON1_S, LON1_val ("West"  / "East")    TX Longitude
  LAT2_D, LAT2_M, LAT2_S, LAT2_val ("North" / "South")   RX Latitude
  LON2_D, LON2_M, LON2_S, LON2_val ("West"  / "East")    RX Longitude

Frequency & RF Power:
  frq, frq_val          Primary frequency + unit ("MHz" / "GHz", 20-40000 MHz)
  frq_div, frq_div_val  Diversity frequency + unit (> 2 GHz for freq diversity)
  pwr_out, pwr_out_val  TX output power + unit ("dBm", "dBW", "dBk",
                        "milliwatts", "watts", "kilowatts")

Antennas & Transmission Lines:
  tx_ant_ht, tx_ant_ht_val ("feet" / "meters")     TX antenna height AGL
  rx_ant_ht, rx_ant_ht_val ("feet" / "meters")     RX antenna height AGL
  tx_ant_gain, tx_ant_val ("dBi" / "dBd")          TX antenna gain
  tx_ant_gain_radome                               TX radome loss (dB)
  rx_ant_gain, rx_ant_val ("dBi" / "dBd")          RX antenna gain
  rx_ant_gain_radome                               RX radome loss (dB)
  tx_cab, rx_cab                                   Cable/waveguide name or Other
  tx_len, tx_len_val ("feet" / "meters")           TX cable length
  rx_len, rx_len_val ("feet" / "meters")           RX cable length
  tx_cab_other, check1 ("feet" / "meters")         Custom TX loss per 100 ft/m
  rx_cab_other, check2 ("feet" / "meters")         Custom RX loss per 100 ft/m
  tx_misc_cab_loss, rx_misc_cab_loss               Misc feedline loss (dB)
  tx_misc_gain, rx_misc_gain                       Misc RF gain (dB)
  tx_misc_loss                                     Misc path loss (dB)

Vertical Space Diversity:
  rx_div_ant_ht, rx_div_ant_ht_val ("feet"/"meters")  Vertical spacing above RX
                                                      (<= 1 disables diversity)
  rx_div_ant_gain, rx_div_ant_val ("dBi" / "dBd")     Diversity antenna gain
  rx_div_ant_gain_radome                              Diversity radome loss (dB)
  rx_div_len, rx_div_len_val ("feet" / "meters")      Diversity cable length
  rx_div_misc_cab_loss                                Diversity misc cable loss

Receiver & Fade Margins:
  BER                   Receiver threshold (dBm)
  BER_crit              Threshold criterion label (e.g. "10^-6 BER")
  dfm                   Dispersive fade margin (dB)
  eifm                  External interference fade margin (dB)
  aifm                  Adjacent channel interference fade margin (dB)

Terrain, Clutter & Resolution:
  quality               "Low / Fast" (3 arc-sec) or "High / Slow" (1 arc-sec HD)
  nth                   Fresnel zone clearance percentage (default 60)
  gc, gc_val            Uniform additional ground clutter ("feet" / "meters")
  land_clutter          "Yes" / "No" - apply per-class NLCD 2021 clutter heights:
                          ht_water, ht_ice, ht_devlow, ht_devmed, ht_devhgh,
                          ht_devspc, ht_barrn, ht_dedfor, ht_evrfor, ht_mxdfor,
                          ht_grass, ht_shrub, ht_hay, ht_crop, ht_wood, ht_hrbwet
                          (plus matching *_val in "feet" or "meters")

Atmospheric, Rain & Longley-Rice / ITWOM:
  check3                "yes" = calculate K-factor from temp/rh/baro/k_ht;
                        "no"  = use preset k ("5/12" .. "Infinity")
  k_ht, k_ht_val        Site elevation for pressure correction ("feet"/"meters")
  temp, temp_val        Average annual temperature ("fahrenheit" / "celsius")
  rh                    Relative humidity (%)
  baro                  Barometric pressure (inHg)
  wvd                   Water vapor density (g/m^3)
  check4                "yes" = calculate Vigants factor from rough + rough_hum;
                        "no"  = use preset vigants climate factor
  rough, rough_val      Terrain roughness ("feet" / "meters")
  rough_hum             Area humidity class for Vigants calculation
  rain                  Crane rain region (A..H, or "None" with custom rate)
  rate                  Custom rain rate (mm/hr) when rain="None"
  diecon                Ground dielectric constant preset
  earcon                Ground conductivity (mS/m)
  climate               Longley-Rice climate type (7 ITU/LR presets)
  polar                 "Vertical" or "Horizontal"
  sit                   Longley-Rice situation variability (% confidence)
  time                  Longley-Rice time variability (% reliability)


--------------------------------------------------------------------------------
4. INSTALLATION STEPS (DEBIAN / UBUNTU + APACHE 2)
--------------------------------------------------------------------------------

Step 1: Install System Packages
-------------------------------
  sudo apt update
  sudo apt install -y \
    apache2 \
    perl \
    libcgi-pm-perl \
    libperl4-corelibs-perl \
    liblwp-protocol-https-perl \
    libwww-perl \
    libgd-perl \
    libcrypt-dev \
    build-essential \
    cpanminus \
    gnuplot \
    imagemagick \
    gdal-bin \
    htmldoc \
    zip \
    unzip \
    fonts-dejavu-core \
    gsfonts

  Notes:
    * libperl4-corelibs-perl provides flush.pl (require "flush.pl";) on
      modern Perl 5.x installations.
    * zip is used to package DirMap.kmz, TopoMap.kmz, and GoogleEarth3D.kmz.
    * Verify gnuplot has pngcairo support:
        gnuplot -e "set term pngcairo"

Step 2: Install Perl CPAN Modules
---------------------------------
  sudo cpanm Geo::Coder::OSM Geo::Coordinates::UTM GIS::Distance

  (If XS compilation fails complaining about crypt.h, confirm libcrypt-dev
  is installed.)

Step 3: Install SPLAT! and Terrain / Land Cover Data
----------------------------------------------------
  1. Build and install SPLAT! (with ITWOMv3 and HD support) to:
       /usr/local/bin/splat

  2. Create elevation directories and populate .sdf / -hd.sdf tiles (plus US
     state .dat and .co.dat city/county files if using US overlays):
       sudo mkdir -p /usr/splat/sdf /usr/splat/sdf-hd

  3. (Optional, for $do_lulc = "yes") Install FCC TVStudy ptelev and NLCD
     2021 database into /usr/splat/tvstudy/:
       /usr/splat/tvstudy/lib/ptelev
       /usr/splat/tvstudy/lib/ptelev.conf
       /usr/splat/tvstudy/dbase

  4. (Optional, for 3D KML & AI report) Install:
       /usr/local/bin/splat_kml_to_3d.py
       /usr/local/bin/rf_link_report.pl
     Or set $do_ai = "no" in path.cgi.

Step 4: Install Official ITU-R P.530 Digital CSV Grids
------------------------------------------------------
  Download the official ITU-R P.530 Recommendation ZIP archive
  (R-REC-P.530-19-202509-I!!ZIP-E.zip or R-REC-P.530-18-202109-I!!ZIP-E.zip)
  from:
    https://www.itu.int/rec/R-REC-P.530/en

  Extract the required 0.25-degree grid CSV files into
  /var/www/html/cgi-bin/conf/p530/:

    sudo mkdir -p /var/www/html/cgi-bin/conf/p530
    sudo unzip -j R-REC-P.530-19-*.zip \
      "*LogK.csv" "*dN75.csv" \
      "*LatitudeQuarterDegree.csv" "*LongitudeQuarterDegree.csv" \
      -d /var/www/html/cgi-bin/conf/p530/
    sudo chmod 644 /var/www/html/cgi-bin/conf/p530/*.csv

  (If these CSVs are not installed, path.cgi will automatically fall back to
  the ITU-R P.530-15/16 analytical formula.)

Step 5: Create GDAL USGS Topo XML Config
----------------------------------------
  sudo mkdir -p /var/www/html/cgi-bin/conf

  Create /var/www/html/cgi-bin/conf/usgs_topo.xml:

  <GDAL_WMS>
    <Service name="TMS">
      <ServerUrl>https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/${z}/${y}/${x}</ServerUrl>
    </Service>
    <DataWindow>
      <UpperLeftX>-20037508.34</UpperLeftX>
      <UpperLeftY>20037508.34</UpperLeftY>
      <LowerRightX>20037508.34</LowerRightX>
      <LowerRightY>-20037508.34</LowerRightY>
      <TileLevel>16</TileLevel>
      <TileCountX>1</TileCountX>
      <TileCountY>1</TileCountY>
      <YOrigin>top</YOrigin>
    </DataWindow>
    <Projection>EPSG:3857</Projection>
    <BlockSizeX>256</BlockSizeX>
    <BlockSizeY>256</BlockSizeY>
    <BandsCount>3</BandsCount>
    <Cache>
      <Path>/tmp/gdalwmscache</Path>
    </Cache>
  </GDAL_WMS>

  Verify GDAL can read it as the Apache user:
    sudo -u www-data gdalinfo /var/www/html/cgi-bin/conf/usgs_topo.xml

Step 6: Deploy path.cgi and Asset Directories
---------------------------------------------
  Because path.cgi writes output into tmp/MM-DD/<RAN>/ and uses relative paths
  (tmp/..., ../pdf/..., ../../../../pics/logo.gif), install it into
  /var/www/html/cgi-bin/:

    sudo mkdir -p /var/www/html/cgi-bin/tmp /var/www/html/pdf /var/www/html/pics
    sudo cp path.cgi /var/www/html/cgi-bin/path.cgi
    sudo chmod 755 /var/www/html/cgi-bin/path.cgi
    sudo chown -R www-data:www-data /var/www/html/cgi-bin/tmp

  Optional assets:
    /var/www/html/pics/logo.gif   (watermark on profile plots)
    /var/www/html/gbppr-4.jpg     (PDF footer image)
    /var/www/html/pdf/*.pdf       (coax/waveguide datasheets)


--------------------------------------------------------------------------------
5. APACHE WEB SERVER CONFIGURATION
--------------------------------------------------------------------------------

CRITICAL NOTE:
  Do NOT use "ScriptAlias /cgi-bin/ /var/www/html/cgi-bin/"!
  ScriptAlias forces Apache to execute EVERY file inside /cgi-bin/ as a CGI
  program, which will break all generated .png, .pdf, .kml, .kmz, and
  *_viewer.html files inside /cgi-bin/tmp/ with 500 Internal Server Error.

  Instead, use "Options +ExecCGI" with "AddHandler cgi-script .cgi .pl" on
  /var/www/html/cgi-bin, and explicitly disable CGI execution on
  /var/www/html/cgi-bin/tmp.

Step 1: Enable Apache CGI Module
--------------------------------
  sudo a2enmod cgid
  (Use "sudo a2enmod cgi" instead if running mpm_prefork.)

Step 2: Disable Conflicting Default Debian CGI Alias (if enabled)
-----------------------------------------------------------------
  sudo a2disconf serve-cgi-bin

Step 3: Edit /etc/apache2/sites-available/000-default.conf
----------------------------------------------------------
  Add inside your <VirtualHost *:80> (and/or *:443) block:

  <VirtualHost *:80>
      ServerAdmin webmaster@localhost
      DocumentRoot /var/www/html

      # Increase timeout for High/Slow 1-arc-sec SPLAT! + GDAL + NLCD runs
      Timeout 300

      <Directory /var/www/html/cgi-bin>
          Options +ExecCGI -Indexes +FollowSymLinks
          AddHandler cgi-script .cgi .pl
          AllowOverride None
          Require all granted
      </Directory>

      # Serve generated images, PDFs, KMLs, KMZs, and Leaflet HTML statically
      <Directory /var/www/html/cgi-bin/tmp>
          Options -ExecCGI -Indexes +FollowSymLinks
          RemoveHandler .cgi .pl
          AllowOverride None
          Require all granted
      </Directory>

      # Block direct web access to GDAL XML config and ITU-R P.530 CSV grids
      <Directory /var/www/html/cgi-bin/conf>
          Require all denied
      </Directory>

      ErrorLog ${APACHE_LOG_DIR}/error.log
      CustomLog ${APACHE_LOG_DIR}/access.log combined
  </VirtualHost>

Step 4: Test & Reload Apache
----------------------------
  sudo apache2ctl configtest
  sudo systemctl reload apache2


--------------------------------------------------------------------------------
6. MAINTENANCE & TROUBLESHOOTING
--------------------------------------------------------------------------------

Automatic Cleanup of tmp/:
  Each run creates /var/www/html/cgi-bin/tmp/MM-DD/<RAN>/. Add a daily cron job
  (e.g. /etc/cron.d/path-cgi-cleanup) to remove directories older than 7 days:

    15 3 * * * root find /var/www/html/cgi-bin/tmp -mindepth 2 -maxdepth 2 -type d -mtime +7 -exec rm -rf {} +

Google Earth 3D Tips:
  * Open the generated *-GoogleEarth3D.kmz (or .kml) in Google Earth Pro
    desktop with both "Terrain" and "3D Buildings" enabled under Layers.
  * In Google Earth's Places panel, you can toggle "60% Fresnel Zone Cone (3D)",
    "100% First Fresnel Zone Cone (3D)", "Fresnel Vertical Clearance Sticks",
    and "Profile Clearance Points" independently.
  * Click any yellow dot along the ground path to open the Fresnel - Ground
    Clearance popup balloon (clearance turns red if < 0 ft).

Common Issues:
  * 500 Internal Server Error on images/HTML inside tmp/:
      ScriptAlias is still active for /cgi-bin/. Switch to Options +ExecCGI +
      AddHandler cgi-script .cgi .pl and run "sudo a2disconf serve-cgi-bin".

  * "Can't locate flush.pl in @INC":
      Install libperl4-corelibs-perl.

  * "run_splat_topo: gdalwarp failed":
      Ensure www-data can write to /tmp/gdalwmscache (or remove <Cache> from
      usgs_topo.xml) and that outbound HTTPS to basemap.nationalmap.gov works.

  * "run_splat_topo: no bounds found for LOSMap.png":
      Ensure run_splat_topo passes -geo when -c is used so SPLAT! writes
      LOSMap.geo when TX+RX crosses a different 1-degree SDF tile boundary than
      TX alone. (If your SPLAT! binary only writes .geo with .ppm output, omit
      -png for -c runs inside run_splat_topo; run_splat_topo converts .ppm to
      .png automatically.)

  * ITU-R P.530 shows "Analytical Fallback" instead of "LogK/dN75 Grid":
      Verify LogK.csv and dN75.csv exist in /var/www/html/cgi-bin/conf/p530/
      with readable permissions (644) for www-data.

  * Timeouts on "High / Slow" resolution:
      Increase Apache Timeout (e.g. 300 or 600) and verify /usr/splat/sdf-hd
      contains the required -hd.sdf elevation tiles.
================================================================================

See notes related to SPLAT!: [www.gbppr.net/splat](http://www.gbppr.net/splat)

See notes related to the Microwave Radio Path Analysis CGI: [www.gbppr.net/splat/path.html](http://www.gbppr.net/splat/path.html)

Requires a slightly modified version of SPLAT! v2.0-alpha: [www.github.com/hoche/splat](https://github.com/hoche/splat)

Download `splat-new.tgz`, then:
     
     ##### You may have to install these packages, if you haven't already
     $ sudo apt-get install cmake libbz2-dev zlib1g-dev libjpeg-dev libpng-dev libgdal-dev gnuplot htmldoc
     #####
     $ tar xvzf splat-new.tgz
     $ cd splat-new/splat/build
     $ cmake ..
     $ make
     # It should compile with only a few warnings...
     $ sudo mv src/splat /usr/local/bin/
     
Requires your web server to have CGI enabled. For Apache:
     
     $ sudo a2enmod cgi
     Enabling module cgi.
     To activate the new configuration, you need to run:
      (sudo) systemctl restart apache2

Requires a writable `tmp` directory within your `cgi-bin` directory and the ability for your HTTP server to send/display files from that `cgi-bin/tmp` directory:
     
     $ mkdir /www/cgi-bin/tmp
     $ chmod 777 /www/cgi-bin/tmp

In `/etc/apache2/apache2.conf` you may need to add/edit a section that looks like this:

     <Directory "/var/www/html/cgi-bin/">
     <FilesMatch "^(?!.*\.(cgi)$).*$">
     SetHandler default-handler
     </FilesMatch>
     AddHandler cgi-script .cgi
     Options ExecCGI FollowSymLinks
     AllowOverride None
     </Directory>

Install `path.main.cgi` and `path.cgi` in `/www/cgi-bin` and `chmod +x` them.

Install `path.png`, `nlcd.png`, `Annual_Average_Temperature_Map.png` in `/www/pics`.

Untar and install the coax/waveguide datasheets from `pdf.tgz` in `/www/pdf`.

Requires the installation of Geo::Coordinates::UTM (Perl) if you wish to calcuate the UTM coordinates.

     $ sudo cpan Geo::Coordinates::UTM

Requires the installation of Geo::Coder::OSM (Perl) if you wish to calculate the city/state/country from latitude and longitude.

     $ sudo cpan Geo::Coder::OSM

Requires the installation of GIS::Distance (Perl) if you wish to use Vincenty great-circle distance calculations: [wikipedia.org/wiki/Vincenty's_formulae](https://en.wikipedia.org/wiki/Vincenty's_formulae)

     $ sudo cpan GIS::Distance

Requires U.S. National Land Cover Data (NLCD 2021): [us-fcc.app.box.com/v/tvstudy-nlcd201](https://us-fcc.app.box.com/v/tvstudy-nlcd2021)

Requires the `ptelev` utility from the FCC's TVStudy program if you wish to calculate path land cover (U.S. only): [www.fcc.gov/oet/tvstudy](https://www.fcc.gov/oet/tvstudy)

The ptelev source file (`clutil.c`) needs a slight tweak to work with 2021 NLCD data.

I put together a large (30+ GB) single file which contains the converted SPLAT! SDF terrain data files (SRTMv3 3-arc second, worldwide), 2021 NLCD data, and the fixed 'ptelev' program.

It is available here as 'splat.tgz': [archive.org/details/microwave-path-data](https://archive.org/details/microwave-path-data)

Download `splat.tgz` and move it to `/usr` (or equiv.), then `tar xvzf splat.tgz` to create the new `/usr/splat` directory which will contain all the necessary data files.

I also put together a large (214+ GB) single file which contains the converted SPLAT! SDF terrain data files using ASTER DEM v3 terrain data. This data is much higher resolution and includes the latitudes missing in the SRTM terrain data.  It does require running SPLAT! v2.0-alpha in HD mode and the plotting is quite slow.

It is available here as `splat-hd.tgz`: [archive.org/details/sdf-hd](https://archive.org/details/sdf-hd)

[***Try it out!***](http://gbppr.ddns.net/path.main.cgi)


![Example terrain and path profile](TerrainProfile1.png)

![Example land cover profile](LULCProfile1.png)

![Example HD terrain and path profile](TerrainProfile1-hd.png)

![Example HD land cover profile](LULCProfile1-hd.png)


**v3.0 now has some AI slop!**

These below options may require running: `cpanm GD LWP::UserAgent LWP::Protocol::https`

Move `rf_link_report.pl` to `/usr/local/bin` and run `chmod +x /usr/local/bin/rf_link_report.pl`

You can run `/usr/local/bin/rf_link_report.pl --help` via the command line to see the parameters you can tweak.

This generates a cool satellite overview of the microwave path, along with an attempt at calculating the correct "clutter" heights from the satellite photo. 

It's not as accurate as the proper U.S. National Land Clutter Data, but it took like 30 seconds to make...

![Example satellite land profile](rf_report_topo.jpg)

Move `rf3d.cgi` into `/www/cgi-bin` and `chmod +x rf3d.cgi`

You'll need to update `path.cgi` so the URL points to your sever and the location of `rf3d.cgi`

Optionally, run `mkdir /var/cache/rf3d` and `chown` to `www-data` (or equiv.), also `chmod 700` the directory to cache the image tiles.

This CGI creates a 1-click (stand-alone) interactive 3D CesiumJS fly-through (with real OSM building footprints + satellite vegetation + 3D Fresnel tubes), including another attempt at proper "clutter" height generation from OpenStreetMap and NLCD data!

[***Try it out!***](http://gbppr.ddns.net/cgi-bin/rf3d.cgi?lat1=44.526944&lon1=-88.043056&h1=7.62&name1=TX&lat2=44.501111&lon2=-87.947500&h2=4.57&name2=RX&freq=2.4670&k=1.33)

![Example RF3D Profile #1](rf3d_TX_to_RX-1.jpg)

![Example RF3D Profile #2](rf3d_TX_to_RX-2.jpg)

![Example Directional Rx Power - dBm](DirMap_TX.jpg)


**LiDAR Path Profile**

To setup the environment (will also require the standard Python libs/packages, imagemagick, fonts-dejavu-core, gsfonts, gnuplot, etc.)

`sudo python3 -m venv /opt/lidar-venv`

`sudo /opt/lidar-venv/bin/pip install "laspy[lazrs]"`

If running via CGI/Apache/etc.:

`sudo mkdir -p /var/cache/usgs-lidar`

`sudo chown www-data:www-data /var/cache/usgs-lidar`

Next run:

`sudo cp lidar_corridor_laspy.py /usr/local/bin/lidar_corridor_laspy.py`

`sudo chmod 755 /usr/local/bin/lidar_corridor_laspy.py`

Test it via the command line (as Apache user `www-data`):

```
sudo -u www-data /opt/lidar-venv/bin/python /usr/local/bin/lidar_corridor_laspy.py \
--lat1 44.5133 --lon1 -88.0133 \
--lat2 44.4750 --lon2 -87.9600 \
--tx-name TX --rx-name RX \
--h1 80 --h2 60 --freq 5.8 --k 4/3 \
--width 30 --res 4.0 --step 10 \
--out /tmp/test_lidar.tsv --plot --out-plot /tmp/test_lidar.png
```

To see all the different command line options:

`sudo -u www-data /opt/lidar-venv/bin/python /usr/local/bin/lidar_corridor_laspy.py --help`

![Example LiDAR Profile](LiDARProfile1.png)

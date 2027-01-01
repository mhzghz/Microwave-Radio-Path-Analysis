#!/usr/bin/perl

## --> Microwave Radio Path Analysis, path.cgi
## --> Green Bay Professional Packet Radio, www.gbppr.net
#
# Visit 'www.gbppr.net/splat' for more information.
#
## This file Copyright 2003-2027 <contact@gbppr.net> under the GPL.
## NO WARRANTY.  Please send bug reports / patches. | Human + AI (Gemini)

## Program Setup
#
$ENV{PATH} = "/bin:/usr/bin:/usr/local/bin";
select STDOUT;
$| = 1;
use warnings;
#use strict;
use CGI::Carp qw(fatalsToBrowser);
use Math::Trig;
use Math::Complex;
use Time::Piece; 
use POSIX qw(_exit);
use LWP::UserAgent;
use File::Copy qw(copy);
use Geo::Coder::OSM;       # For LAT/LON to state decoding / Install: sudo cpan Geo::Coder::OSM
use Geo::Coordinates::UTM; # For UTM results / Install: sudo cpan Geo::Coordinates::UTM
use GIS::Distance;         # For the Vincenty great-circle distance calculations / Install: sudo cpan GIS::Distance
                           # sudo apt install -y libcrypt-dev if you get a "crypt.h" error
						   
## User Setup
#
my $fixed_title_line1 = "GBPPR Radiation Laboratory";   # Fixed top line
my $banner     = "A service of Green Bay Professional Packet Radio - <a href=\"http://www.gbppr.net\">www.gbppr.net</a>";
my $url        = "http://gbppr.ddns.net/path.main.cgi";
my $ver        = "v3.10"; # Dec2026
my $splat      = "/usr/local/bin/splat";
my $topo_xml   = "/var/www/html/cgi-bin/conf/usgs_topo.xml";
my $p530_dir   = "/var/www/html/cgi-bin/conf/p530"; # Optional ITU-R P.530-18/19 LogK.csv & dN75.csv directory
my $splatdir   = "/usr/splat/sdf";
my $splatdirhd = "/usr/splat/sdf-hd";
my $pdfdir     = "../pdf"; # Location of coax/waveguide PDF datasheets
my $gnuplot    = "/usr/bin/gnuplot";
my $htmldoc    = "/usr/bin/htmldoc";
my $do_utm     = "yes"; # Calculates UTM coordinates - Requires the installation of Geo::Coordinates::UTM
my $do_lulc    = "yes"; # Generates U.S land coverage maps - Requires land usage data and the "ptelev" util from FCC's TVStudy program
                        # https://www.fcc.gov/oet/tvstudy
my $do_vinc    = "yes"; # Uses the proper Vincenty great-circle distance calculations 
                        # Requires the installation of GIS::Distance / https://metacpan.org/pod/GIS::Distance::Vincenty

my $rf_opacity    = 0.65;
my $title_gravity = "North";      # North (top-center) or NorthWest (top-left)
my $ck_gravity    = "SouthWest";  # SouthWest, SouthEast, NorthEast, or NorthWest
my $ck_bg_opacity = 0.55;         # 0 = 100% transparent; 0.55 = frosted backing

my $DEBUG        = 0;      # 0=leave temp files 1=delete temp file
my $do_ai        = "yes";  # Fancy AI Experiments - Install: cpanm GD LWP::UserAgent LWP::Protocol::https
my $do_lidar     = "yes";  # Queries USGS 3DEP Airborne LiDAR DSM (US only)
my $lidar_max_mi = 0;      # 0 = no distance limit
my $lidar_python = "/opt/lidar-venv/bin/python";
my $lidar_script = "/usr/local/bin/lidar_corridor_laspy.py";
my $lidar_cache  = "/var/cache/usgs-lidar/usgs_lidar_resources.geojson";
my $lidar_width  = 30;     # Corridor width in meters


## Create a random directory for working files
#
my $sec = 0;
my $min = 0;
my $hour = 0;
my $mday = 0;
my $mon = 0;
my $year = 0;
($sec, $min, $hour, $mday, $mon, $year) = gmtime;
$mon  = sprintf "%02.0f", $mon + 1;
$mday = sprintf "%02.0f", $mday; 
$year = sprintf "%02.0f", $year;
$year = 1900 + $year;

mkdir "tmp" or die "Can't create tmp: $!\n" unless -d "tmp";
mkdir "tmp/$mon-$mday" or die "Can't create tmp/$mon-$mday: $!\n" unless -d "tmp/$mon-$mday";

my $RAN;
for (1 .. 20) {
  my $cand = sprintf "%07d", int(rand(10000000));
  if (mkdir "tmp/$mon-$mday/$cand") {
    $RAN = $cand;
    last;
  }
}

die "Can't create unique working directory\n" unless defined $RAN;
# Create a working writable directory
chdir "tmp/$mon-$mday/$RAN" or die "Can't chdir to working directory: $!\n";

if ($do_lulc eq "yes") {
  mkdir "lib";
  symlink "/usr/splat/tvstudy/lib/ptelev.conf", "lib/ptelev.conf";
  symlink "/usr/splat/tvstudy/lib/ptelev", "lib/ptelev";
  symlink "/usr/splat/tvstudy/dbase", "dbase";
}

## Print MIME
#
print "content-type:text/html\n\n";

## Read Web Browser Environment
#
my $clen = $ENV{'CONTENT_LENGTH'} // 0;
$clen =~ tr/0-9//cd;
$clen = 0 if $clen eq "" || $clen > 1048576;
$buffer = "";
read(STDIN, $buffer, $clen) if $clen > 0;

if (($ENV{'REQUEST_METHOD'} // '') ne 'POST' || $clen == 0) {
  print "<font color=\"red\"><b>Please submit the form from <a href=\"$url\">the Microwave Path Analysis page</a>.</b></font>\n";
  exit 0;
}

@pairs = split(/&/, $buffer);
foreach $pair (@pairs) {
  ($name, $value) = split(/=/, $pair, 2);
  $value =~ tr/+/ /;
  $value =~ s/%([a-fA-F0-9][a-fA-F0-9])/pack("C", hex($1))/eg;
  $FORM{$name} = $value;
}

my $frq         = parse_num($FORM{'frq'}, undef);
my $frq_val     = $FORM{'frq_val'};
my $frq_div     = parse_num($FORM{'frq_div'}, 0);
my $frq_div_val = $FORM{'frq_div_val'};
fail_html("ENTER A VALID FREQUENCY") unless defined $frq && $frq > 0;

my $pwr_out     = parse_num($FORM{'pwr_out'}, undef);
my $pwr_out_val = $FORM{'pwr_out_val'};
fail_html("ENTER A VALID TRANSMITTER POWER") unless defined $pwr_out;
if ($pwr_out_val =~ /\A(?:milliwatts|watts|kilowatts)\z/ && $pwr_out <= 0) {
  fail_html("LINEAR RF POWER MUST BE GREATER THAN 0");
}
# \A and \z match the exact start and end of a string (unlike ^ and $, which allow a trailing \n). Adding + 0 converts a validated string to a Perl number.

my $project = $FORM{'project'};
my $tx_name = $FORM{'tx_name'};
my $tx_cab = $FORM{'tx_cab'};
my $tx_len = $FORM{'tx_len'};
my $tx_len_val = $FORM{'tx_len_val'};
my $tx_ant_gain = $FORM{'tx_ant_gain'};
my $tx_ant_gain_radome = $FORM{'tx_ant_gain_radome'};
my $tx_ant_val = $FORM{'tx_ant_val'};
my $tx_ant_ht = $FORM{'tx_ant_ht'};
my $tx_ant_ht_val = $FORM{'tx_ant_ht_val'};
my $tx_misc_loss = $FORM{'tx_misc_loss'};
my $tx_misc_cab_loss = $FORM{'tx_misc_cab_loss'};
my $tx_misc_gain = $FORM{'tx_misc_gain'};
my $tx_cab_other = $FORM{'tx_cab_other'};

my $LAT1_D   = $FORM{'LAT1_D'};
my $LAT1_M   = $FORM{'LAT1_M'};
my $LAT1_S   = $FORM{'LAT1_S'};
my $LAT1_val = $FORM{'LAT1_val'};

my $LON1_D   = $FORM{'LON1_D'};
my $LON1_M   = $FORM{'LON1_M'};
my $LON1_S   = $FORM{'LON1_S'};
my $LON1_val = $FORM{'LON1_val'};

my $LAT2_D   = $FORM{'LAT2_D'};
my $LAT2_M   = $FORM{'LAT2_M'};
my $LAT2_S   = $FORM{'LAT2_S'};
my $LAT2_val = $FORM{'LAT2_val'};

my $LON2_D   = $FORM{'LON2_D'};
my $LON2_M   = $FORM{'LON2_M'};
my $LON2_S   = $FORM{'LON2_S'};
my $LON2_val = $FORM{'LON2_val'};

my $rx_name = $FORM{'rx_name'};
my $rx_cab = $FORM{'rx_cab'};
my $rx_len = $FORM{'rx_len'};
my $rx_len_val = $FORM{'rx_len_val'};
my $rx_ant_gain = $FORM{'rx_ant_gain'};
my $rx_ant_gain_radome = $FORM{'rx_ant_gain_radome'};
my $rx_ant_val = $FORM{'rx_ant_val'};
my $rx_ant_ht = $FORM{'rx_ant_ht'};
my $rx_ant_ht_val = $FORM{'rx_ant_ht_val'};
my $rx_misc_cab_loss = $FORM{'rx_misc_cab_loss'};
my $rx_misc_gain = $FORM{'rx_misc_gain'};
my $rx_cab_other = $FORM{'rx_cab_other'};

my $rx_div_ant_ht = $FORM{'rx_div_ant_ht'};
my $rx_div_ant_ht_val = $FORM{'rx_div_ant_ht_val'};
my $rx_div_ant_gain = $FORM{'rx_div_ant_gain'};
my $rx_div_ant_gain_radome = $FORM{'rx_div_ant_gain_radome'};
my $rx_div_ant_val = $FORM{'rx_div_ant_val'};
my $rx_div_len = $FORM{'rx_div_len'};
my $rx_div_len_val = $FORM{'rx_div_len_val'};
my $rx_div_misc_cab_loss = $FORM{'rx_div_misc_cab_loss'};

my $BER      = $FORM{'BER'};
my $BER_crit = $FORM{'BER_crit'};

my $dfm  = $FORM{'dfm'};
my $eifm = $FORM{'eifm'};
my $aifm = $FORM{'aifm'};

my $nth      = $FORM{'nth'};
my $k        = $FORM{'k'};
my $vigants  = $FORM{'vigants'};
my $temp     = $FORM{'temp'};
my $temp_val = $FORM{'temp_val'};
my $rain     = $FORM{'rain'};
my $geo      = $FORM{'geo'};
my $rh       = $FORM{'rh'};
my $baro     = $FORM{'baro'};
my $rate     = $FORM{'rate'};
my $envy     = $FORM{'envy'};
my $wvd      = $FORM{'wvd'};

my $check1 = $FORM{'check1'};
my $check2 = $FORM{'check2'};
my $check3 = $FORM{'check3'};
my $check4 = $FORM{'check4'};

my $rough     = $FORM{'rough'};
my $rough_hum = $FORM{'rough_hum'};
my $rough_val = $FORM{'rough_val'};

my $gc     = $FORM{'gc'};
my $gc_val = $FORM{'gc_val'};

my $k_ht     = $FORM{'k_ht'};
my $k_ht_val = $FORM{'k_ht_val'};

my $earcon  = $FORM{'earcon'};
my $diecon  = $FORM{'diecon'};
my $climate = $FORM{'climate'};
my $polar   = $FORM{'polar'};
my $sit     = $FORM{'sit'};
my $time    = $FORM{'time'};

my $tx_ant_notes = $FORM{'tx_ant_notes'};
my $rx_ant_notes = $FORM{'rx_ant_notes'};
my $tx_notes     = $FORM{'tx_notes'};
my $rx_notes     = $FORM{'rx_notes'};

my $quality      = $FORM{'quality'};
my $land_clutter = $FORM{'land_clutter'};

my $ht_water  = $FORM{'ht_water'};
my $ht_ice    = $FORM{'ht_ice'};
my $ht_devlow = $FORM{'ht_devlow'};
my $ht_devmed = $FORM{'ht_devmed'};
my $ht_devhgh = $FORM{'ht_devhgh'};
my $ht_devspc = $FORM{'ht_devspc'};
my $ht_barrn  = $FORM{'ht_barrn'};
my $ht_dedfor = $FORM{'ht_dedfor'};
my $ht_evrfor = $FORM{'ht_evrfor'};
my $ht_mxdfor = $FORM{'ht_mxdfor'};
my $ht_grass  = $FORM{'ht_grass'};
my $ht_shrub  = $FORM{'ht_shrub'};
my $ht_hay    = $FORM{'ht_hay'};
my $ht_crop   = $FORM{'ht_crop'};
my $ht_wood   = $FORM{'ht_wood'};
my $ht_hrbwet = $FORM{'ht_hrbwet'};

my $ht_water_val  = $FORM{'ht_water_val'};
my $ht_ice_val    = $FORM{'ht_ice_val'};
my $ht_devlow_val = $FORM{'ht_devlow_val'};
my $ht_devmed_val = $FORM{'ht_devmed_val'};
my $ht_devhgh_val = $FORM{'ht_devhgh_val'};
my $ht_devspc_val = $FORM{'ht_devspc_val'};
my $ht_barrn_val  = $FORM{'ht_barrn_val'};
my $ht_dedfor_val = $FORM{'ht_dedfor_val'};
my $ht_evrfor_val = $FORM{'ht_evrfor_val'};
my $ht_mxdfor_val = $FORM{'ht_mxdfor_val'};
my $ht_grass_val  = $FORM{'ht_grass_val'};
my $ht_shrub_val  = $FORM{'ht_shrub_val'};
my $ht_hay_val    = $FORM{'ht_hay_val'};
my $ht_crop_val   = $FORM{'ht_crop_val'};
my $ht_wood_val   = $FORM{'ht_wood_val'};
my $ht_hrbwet_val = $FORM{'ht_hrbwet_val'};

## Subroutines
#
sub tsv_to_html {
    my ($input_file, $output_file, $page_title) = @_;
    $page_title ||= "GBPPR LiDAR Microwave Path Survey";
    # Escape HTML special characters
    my $escape_html = sub {
        my ($text) = @_;
        $text //= "";
        $text =~ s/&/&amp;/g;
        $text =~ s/</&lt;/g;
        $text =~ s/>/&gt;/g;
        $text =~ s/"/&quot;/g;
        $text =~ s/'/&#39;/g;
        return $text;
    };
    open(my $IN, "<", $input_file)
        or die "Cannot open $input_file: $!";

    open(my $OUT, ">", $output_file)
        or die "Cannot create $output_file: $!";

    print $OUT <<"HTML";
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>@{[$escape_html->($page_title)]}</title>
<style>
body {
    font-family: Arial, sans-serif;
    margin: 24px;
    color: #222;
}
h1 {
    font-size: 22px;
}
.table-wrap {
    overflow-x: auto;
}
table {
    border-collapse: collapse;
    width: 100%;
    white-space: nowrap;
}
th, td {
    border: 1px solid #ccc;
    padding: 7px 10px;
    text-align: left;
}
th {
    background: #e8edf2;
    position: sticky;
    top: 0;
}
tbody tr:nth-child(even) {
    background: #f6f6f6;
}
tbody tr:hover {
    background: #eaf3ff;
}
</style>
</head>
<body>
<center><h1>@{[$escape_html->($page_title)]}</h1></center>
<div class="table-wrap">
<table>
<thead>
<tr>
HTML
    # Read TSV header
    my $header = <$IN>;
    defined $header or die "Empty TSV file";
    chomp $header;
    $header =~ s/\r$//;
    my @headers = split(/\t/, $header, -1);
    foreach my $heading (@headers) {
        print $OUT "<th>" . $escape_html->($heading) . "</th>\n";
    }
    print $OUT "</tr>\n</thead>\n<tbody>\n";
    # Read data rows
    while (my $line = <$IN>) {
        chomp $line;
        $line =~ s/\r$//;
        next if $line =~ /^\s*$/;
        my @fields = split(/\t/, $line, -1);
        print $OUT "<tr>\n";
        for (my $i = 0; $i < scalar @headers; $i++) {
            my $value = $fields[$i] // "";
            print $OUT "<td>" . $escape_html->($value) . "</td>\n";
        }
        print $OUT "</tr>\n";
    }
    print $OUT <<"HTML";
</tbody>
</table>
</div>
<ul>
<li><b>ground_ft</b>:&nbsp;&nbsp;Refers to ground elevation measured in feet.&nbsp;&nbsp;It is a common naming convention used for raster layers, attributes, or file names that represent the bare-earth terrain surface.</li>
<li><b>hag_ft</b>:&nbsp;&nbsp;Height Above Ground measured in feet.&nbsp;&nbsp;It represents a normalized elevation value showing the vertical distance of an object (such as a tree canopy, building, or powerline) directly above the bare Earth surface.</li>
<li><b>dsm_ft</b>:&nbsp;&nbsp;DSM refers to a LiDAR-derived Digital Surface Model where the elevation values are measured in feet.</li>
<li><b>veg_ft</b>:&nbsp;&nbsp;Typically refers to a GIS raster dataset or attribute field representing LiDAR-derived vegetation height measured in feet.</li>
<li><b>bldg_ft</b>:&nbsp;&nbsp;Typically refers to LiDAR-derived building footprints (2D polygon outlines of structures extracted from airborne or terrestrial LiDAR point clouds, often using ASPRS Class Code 6), or a specific dataset/attribute field storing building height or area in feet derived from LiDAR elevation data.</li>
</ul>
</body>
</html>
HTML
    close($IN);
    close($OUT);
    return 1;
}

# $line =~ s/<[^>]+>//g; is a non-greedy-style character-class regex ([^>] = "any character except >") that strips every HTML tag on the line in one pass before 
# doing the numeric regex matches.
sub parse_haat_report {
  my ($report_file) = @_;
  return undef unless defined $report_file && -f $report_file;

  open(my $fh, "<", $report_file) or return undef;
  my %data = (
    ground_ft   => undef,
    ant_agl_ft  => undef,
    ant_amsl_ft => undef,
    haat_ft     => undef,
    radials     => {},
  );

  while (my $line = <$fh>) {
    $line =~ s/<[^>]+>//g;   # strip HTML tags like <b>, <font color="blue">
    $line =~ s/&deg;/ /g;    # strip &deg; entity
    $line =~ s/&nbsp;/ /g;

    if ($line =~ /Ground\s+Elevation\s*:\s*([-\d.]+)\s*feet/i) {
      $data{ground_ft} = $1 + 0;
    }
    elsif ($line =~ /Antenna\s+Height\s*:\s*([-\d.]+)\s*feet\s+AGL\s*\/\s*([-\d.]+)\s*feet\s+AMSL/i) {
      $data{ant_agl_ft}  = $1 + 0;
      $data{ant_amsl_ft} = $2 + 0;
    }
    elsif ($line =~ /Antenna\s+Height\s+Above\s+Average\s+Terrain\s*:\s*([-\d.]+)\s*feet/i) {
      $data{haat_ft} = $1 + 0;
    }
    elsif ($line =~ /Average\s+Terrain\s+at\s*(\d+)\s*(?:degrees\s*)?Azimuth\s*:\s*(.+)/i) {
      my ($az, $val) = (int($1), $2);
      $data{radials}{$az} = ($val =~ /([-\d.]+)\s*feet/i) ? ($1 + 0) : undef;
    }
  }
  close $fh;

  return %{$data{radials}} ? \%data : undef;
}

sub render_haat_topo_map {
  my ($out_png, $site_name, $lat, $lon_east, $report_file,
      $link_az_tn, $link_az_mn, $far_name, $fb_gnd_ft, $fb_agl_ft, $fb_amsl_ft) = @_;

  my $haat = parse_haat_report($report_file);
  unless ($haat) {
    warn "render_haat_topo_map: could not parse $report_file\n";
    return 0;
  }

  my $gnd_ft  = $haat->{ground_ft}   // $fb_gnd_ft  // 0;
  my $agl_ft  = $haat->{ant_agl_ft}  // $fb_agl_ft  // 0;
  my $amsl_ft = $haat->{ant_amsl_ft} // $fb_amsl_ft // ($gnd_ft + $agl_ft);

  my $workdir = "_haat_tmp_$$";
  mkdir $workdir unless -d $workdir;

  # 13 mi N/S/E and 19.5 mi West so the 2-10 mi ring sits clear of the SW data box
  my $lon_west = -$lon_east;
  my ($c_north, undef) = _direct_point($lat, $lon_west, 13.0 * 1.609344,   0);
  my ($c_south, undef) = _direct_point($lat, $lon_west, 13.0 * 1.609344, 180);
  my (undef, $ew_w)    = _direct_point($lat, $lon_west, 13.0 * 1.609344,  90);
  my (undef, $ww_w)    = _direct_point($lat, $lon_west, 19.5 * 1.609344, 270);
  my $c_east = -$ew_w;
  my $c_west = -$ww_w;

  my ($w, $h) = _calc_output_dims($c_west, $c_south, $c_east, $c_north, 1600);

  my $topo_tif  = "$workdir/haat_topo.tif";
  my $final_tmp = "$workdir/haat_final.miff";
  unlink $topo_tif, $final_tmp;

  my $gw_ok = run_logged(
    "$workdir/run.log",
    "gdalwarp", "-q",
    "-t_srs", "EPSG:4326",
    "-te", $c_west, $c_south, $c_east, $c_north,
    "-te_srs", "EPSG:4326",
    "-ts", $w, $h,
    "-r", "cubic", "-overwrite",
    $topo_xml, $topo_tif
  );
  unless ($gw_ok && -f $topo_tif) {
    warn "render_haat_topo_map: gdalwarp failed (see $workdir/run.log)\n";
    return 0;
  }

  my $to_px = sub {
    my ($plat, $plon_e) = @_;
    my $x = (($plon_e - $c_west)  / ($c_east - $c_west))   * ($w - 1);
    my $y = (($c_north - $plat)   / ($c_north - $c_south)) * ($h - 1);
    return (sprintf("%.1f", $x), sprintf("%.1f", $y));
  };

  my @draw_args;

  # 1. Draw 2-mile and 10-mile FCC HAAT sampling rings
  for my $ring_mi (2.0, 10.0) {
    my @pts;
    for (my $deg = 0; $deg <= 360; $deg += 5) {
      my ($rlat, $rlon_w) = _direct_point($lat, $lon_west, $ring_mi * 1.609344, $deg);
      my ($px, $py) = $to_px->($rlat, -$rlon_w);
      push @pts, "$px,$py";
    }
    push @draw_args, "-fill", "none", "-stroke", "#333333", "-strokewidth", "2",
                     "-draw", "polyline " . join(" ", @pts);
  }

  my ($cx, $cy) = $to_px->($lat, $lon_east);
  my %COMPASS = (0 => 'N', 45 => 'NE', 90 => 'E', 135 => 'SE', 180 => 'S', 225 => 'SW', 270 => 'W', 315 => 'NW');

  my @table_lines = (
    sprintf("Site: %s (%s °N, %s °W)", $site_name, $lat, $lon_west),
    sprintf("Ground: %.1f ft AMSL", $gnd_ft),
    sprintf("Ant: %.1f ft AGL (%.1f AMSL)", $agl_ft, $amsl_ft),
    (defined $haat->{haat_ft} ? sprintf("Overall HAAT: %.1f ft", $haat->{haat_ft}) : "Overall HAAT: N/A"),
    sprintf("To %s: %.2f deg TN / %.2f deg MN", $far_name, $link_az_tn, $link_az_mn),
    "---------------------------------------",
    "Azimuth | Avg Terr   | Radial HAAT",
  );

  my @label_args = ("-font", "DejaVu-Sans-Bold", "-pointsize", "14", "-gravity", "NorthWest");

  # 2. Draw the 8 HAAT radials (2-10 mi bold color-coded) + single-line haloed labels
  for my $az (0, 45, 90, 135, 180, 225, 270, 315) {
    my $avg_terr = $haat->{radials}{$az};
    my $rad_haat = defined($avg_terr) ? ($amsl_ft - $avg_terr) : undef;

    my $col = !defined($rad_haat) ? '#777777'
            : ($rad_haat < 0)     ? '#D92020'
            : ($rad_haat < 100)   ? '#D97700'
            :                       '#009944';

    my ($la2,  $lo2_w)  = _direct_point($lat, $lon_west,  2.0 * 1.609344, $az);
    my ($la10, $lo10_w) = _direct_point($lat, $lon_west, 10.0 * 1.609344, $az);
    my ($laL,  $loL_w)  = _direct_point($lat, $lon_west, 11.2 * 1.609344, $az);

    my ($x2,  $y2)  = $to_px->($la2,  -$lo2_w);
    my ($x10, $y10) = $to_px->($la10, -$lo10_w);
    my ($xL,  $yL)  = $to_px->($laL,  -$loL_w);

    push @draw_args, "-fill", "none", "-stroke", $col,      "-strokewidth", "1.5", "-draw", "line $cx,$cy $x2,$y2";
    push @draw_args, "-fill", "none", "-stroke", "#FFFFFF", "-strokewidth", "6",   "-draw", "line $x2,$y2 $x10,$y10";
    push @draw_args, "-fill", "none", "-stroke", $col,      "-strokewidth", "3.5", "-draw", "line $x2,$y2 $x10,$y10";

    my $tx = int($xL) - 55;
    $tx = 12       if $tx < 12;
    $tx = $w - 175 if $tx > $w - 175;
    my $ty = int($yL) - 14;
    $ty = 65       if $ty < 65;
    $ty = $h - 42  if $ty > $h - 42;
    my $ty2 = $ty + 17;

    my $lbl1 = defined($rad_haat)
      ? sprintf("%d%s HAAT: %+.0f ft", $az, $COMPASS{$az}, $rad_haat)
      : sprintf("%d%s No Terrain", $az, $COMPASS{$az});

    push @label_args,
      "-stroke", "#FFFFFF", "-strokewidth", "4", "-fill", "#111111", "-annotate", "+$tx+$ty", $lbl1,
      "-stroke", "none",    "-fill", "#111111", "-annotate", "+$tx+$ty", $lbl1;

    if (defined $rad_haat) {
      my $lbl2 = sprintf("(Avg: %.0f ft)", $avg_terr);
      push @label_args,
        "-stroke", "#FFFFFF", "-strokewidth", "4", "-fill", "#111111", "-annotate", "+$tx+$ty2", $lbl2,
        "-stroke", "none",    "-fill", "#111111", "-annotate", "+$tx+$ty2", $lbl2;

      push @table_lines, sprintf("%3d %-2s  | %7.1f ft | %+7.1f ft", $az, $COMPASS{$az}, $avg_terr, $rad_haat);
    }
    else {
      push @table_lines, sprintf("%3d %-2s  | No Terrain |       N/A", $az, $COMPASS{$az});
    }
  }

  # 3. Main microwave link path bearing (12 mi line toward far site)
  my ($pla, $plo_w) = _direct_point($lat, $lon_west, 12.0 * 1.609344, $link_az_tn);
  my ($px_end, $py_end) = $to_px->($pla, -$plo_w);                                              

  push @draw_args, "-fill", "none", "-stroke", "#000000", "-strokewidth", "6",   "-draw", "line $cx,$cy $px_end,$py_end";
  push @draw_args, "-fill", "none", "-stroke", "#0066FF", "-strokewidth", "3.5", "-draw", "line $cx,$cy $px_end,$py_end";

  my $arrow_length = 25;
  my $arrow_width  = 18;
  my $angle = atan2($py_end - $cy, $px_end - $cx);
  my $back_x = $px_end - $arrow_length * cos($angle);
  my $back_y = $py_end - $arrow_length * sin($angle);
  my $left_x  = $back_x + ($arrow_width / 2) * sin($angle);
  my $left_y  = $back_y - ($arrow_width / 2) * cos($angle);
  my $right_x = $back_x - ($arrow_width / 2) * sin($angle);
  my $right_y = $back_y + ($arrow_width / 2) * cos($angle);
  push @draw_args,
    "-fill", "#000000",
    "-stroke", "#000000",
    "-strokewidth", "2",
    "-draw", "polygon $px_end,$py_end $left_x,$left_y $right_x,$right_y";

  # Site center dot
  my $cr = sprintf("%.1f", $cx + 7);
  push @draw_args, "-stroke", "#FFFFFF", "-strokewidth", "2", "-fill", "#FF0000", "-draw", "circle $cx,$cy $cr,$cy";

  unless (run_logged("$workdir/run.log", "/usr/bin/convert", $topo_tif, @draw_args, @label_args, $final_tmp) && -f $final_tmp) {
    warn "render_haat_topo_map: convert draw failed (see $workdir/run.log)\n";
    return 0;
  }

  # 4. Title box + frosted HAAT data text overlay
  my $haat_str = defined($haat->{haat_ft}) ? sprintf("%.1f ft", $haat->{haat_ft}) : "N/A";
  _add_title_box($final_tmp, $w, "$site_name - FCC HAAT Radials (2-10 mi) | HAAT: $haat_str | Link Az: $link_az_tn°");

  my $box_text = join("\n", @table_lines);
  $box_text =~ s/%/%%/g;
  $box_text =~ s/^@//;

  my $box_png = "$workdir/haat_box.png";
  for my $font_name ("DejaVu-Sans-Mono", "DejaVu-Sans-Bold") {
    unlink $box_png;
    my $ok = run_logged(
      "$workdir/run.log",
      "/usr/bin/convert",
      "-background", "none",
      "-fill", "#111111",
      "-font", $font_name,
      "-pointsize", "15",
      "-gravity", "West",
      "label:$box_text",
      "-bordercolor", "rgba(255,255,255,0.86)", "-border", "14x10",
      "-compose", "Copy", "-bordercolor", "#333333", "-border", "2",
      $box_png
    );
    last if $ok && -f $box_png;
  }

  if (-f $box_png) {
    run_logged("$workdir/run.log", "/usr/bin/convert", $final_tmp, $box_png, "-gravity", "SouthWest", "-geometry", "+18+18", "-compose", "Over", "-composite", $final_tmp);
  }

  run_logged("$workdir/run.log", "/usr/bin/convert", $final_tmp, "-alpha", "off", $out_png);

  if (-f $out_png) {
    unlink $topo_tif, $final_tmp, $box_png, "$workdir/run.log";
    rmdir $workdir;
    return 1;
  }
  return 0;
}

# Helper for running a command and appending its output to a log file
sub run_logged {
  my ($log_file, $program, @args) = @_;
  my $pid = fork();
  die "Cannot fork: $!" unless defined $pid;

  if ($pid == 0) {
    open(STDOUT, ">>", $log_file) or _exit(127);
    open(STDERR, ">&STDOUT")      or _exit(127);

    exec { $program } $program, @args or _exit(127);
    }

  waitpid($pid, 0);
  return $? == 0 ? 1 : 0;
}

# Because use Math::Complex is loaded, passing 1.0000000000000002 (from float rounding) or negative roots to acos() / sqrt() creates complex numbers instead of errors.
sub safe_acos {
  my ($x) = @_;
  $x =  1.0 if $x >  1.0;
  $x = -1.0 if $x < -1.0;
  return acos($x);
}

# Form Input Clean-Up
#
# tr/0-9.//csd lets a lone "." slip past truthiness checks (if (!$frq)). Add a small validator:
sub parse_num {
  my ($raw, $default) = @_;
  return $default unless defined $raw;
  $raw =~ s/^\s+|\s+$//g;
  return ($raw =~ /\A-?(?:\d+(?:\.\d*)?|\.\d+)\z/) ? ($raw + 0) : $default;
}

# Diversity Antenna Spacing Check
# 
sub nearest_odd_half_wave {
  my ($dist_ft, $half_wave_ft) = @_;
  return 1 if !$half_wave_ft || $half_wave_ft <= 0;

  my $mult = int(($dist_ft / $half_wave_ft) + 0.5); # round to nearest integer
  if ($mult <= 1) {
    $mult = 1;
  }
  elsif ($mult % 2 == 0) {
    $mult--;
  }
  return $mult;
}

# Clean system() call for SPLAT! with proper error catching and clean user provided parameters
#
sub run_command {
  my ($program, @args) = @_;
  my $pid = fork();
  die "Cannot fork: $!" unless defined $pid;

  if ($pid == 0) {
    # Redirect child output
    open STDOUT, '>', '/dev/null' or die "Cannot redirect STDOUT: $!";
    open STDERR, '>', '/dev/null' or die "Cannot redirect STDERR: $!";
    # Execute without invoking a shell
    exec {$program} $program, @args or die "Cannot execute $program: $!";
  }

  # Parent waits for SPLAT!
  waitpid($pid, 0);
  my $status = $?;
  die "Cannot execute $program: $!" if $status == -1;
  die "$program terminated by signal " . ($status & 127)
    if $status & 127;
  my $exit_code = $status >> 8;
  die "$program exited with status $exit_code"
    if $exit_code != 0;
  return 1;
}

sub html_esc {
  my ($s) = @_;
  return "" unless defined $s;
  $s =~ s/&/&amp;/g;
  $s =~ s/</&lt;/g;
  $s =~ s/>/&gt;/g;
  $s =~ s/"/&quot;/g;
  $s =~ s/'/&#39;/g;
  return $s;
}

sub fail_html {
  my ($msg) = @_;
  print "<script>var b=document.getElementById('loading_box');if(b)b.style.display='none';</script>\n";
  print "<p><font color=\"red\"><b>" . html_esc($msg) . "</b></font></p>\n";
  exit 1;
}

sub _direct_point {
  my ($lat_deg, $lon_west_deg, $dist_km, $az_deg) = @_;
  my $R    = 6371.0;
  my $d    = $dist_km / $R;
  my $lat1 = deg2rad($lat_deg);
  my $lon1 = deg2rad($lon_west_deg);
  my $az   = deg2rad($az_deg);
  my $lat2 = asin(sin($lat1) * cos($d) + cos($lat1) * sin($d) * cos($az));
  my $lon2 = $lon1 - atan2(sin($az) * sin($d) * cos($lat1), cos($d) - sin($lat1) * sin($lat2));
  return (sprintf("%.6f", rad2deg($lat2)), sprintf("%.6f", rad2deg($lon2)));
}

sub composite_fm {
  my ($tfm_val, @others) = @_;
  my $sum = 10 ** (-$tfm_val / 10);
  for my $m (@others) {
    $sum += 10 ** (-$m / 10) if defined $m && $m > 0;
  }
  return sprintf "%.2f", -10 * log10($sum);
}


my ($last_north, $last_south, $last_east, $last_west, $last_w, $last_h) = ("", "", "", "", 0, 0);

sub _calc_output_dims {
  my ($west, $south, $east, $north, $max_dim) = @_;
  $max_dim ||= 1600;
  my $mid_lat_rad = (($north + $south) / 2) * 3.14159265358979 / 180;
  my $cos_lat = cos($mid_lat_rad);
  $cos_lat = 0.2 if $cos_lat < 0.2;
  my $geo_ratio = ($north - $south) / (($east - $west) * $cos_lat);

  my $out_w = $max_dim;
  my $out_h = int($out_w * $geo_ratio);
  if ($out_h > $max_dim) {
    $out_h = $max_dim;
    $out_w = int($out_h / $geo_ratio);
  }
  $out_w = 400 if $out_w < 400;
  $out_h = 400 if $out_h < 400;
  return ($out_w, $out_h);
}

sub _add_title_box {
  my ($img_file, $width, $subtitle) = @_;
  return unless -f $img_file;

  my @lines;
  for my $ln ($fixed_title_line1, $subtitle) {
    next unless defined $ln;
    $ln =~ s/[\r\n]+/ /g;
    $ln =~ s/^\s+|\s+$//g;
    push @lines, $ln if $ln ne "";
  }
  return unless @lines;

  my $full_title = join("\n", @lines);
  $full_title =~ s/%/%%/g;
  $full_title =~ s/^@//;

  my $workdir = "_topo_tmp_$$";
  mkdir $workdir unless -d $workdir;

  my $pt = int($width / 95);
  $pt = 12 if $pt < 12;
  $pt = 28 if $pt > 28;
  my $tgeom = ($title_gravity eq "North" || $title_gravity eq "South") ? "+0+20" : "+20+20";
  my $tbox  = "$workdir/title_box.png";
  unlink $tbox;

# Calculate title dimensions first
my $identify = `/usr/bin/convert -background none -fill white -pointsize $pt -font DejaVu-Sans-Bold label:"$full_title" -format "%wx%h" info:`;

chomp $identify;

my ($tw, $th) = split(/x/, $identify);

# Add padding
my $pad_x = 14;
my $pad_y = 8;

my $box_w = $tw + ($pad_x * 2);
my $box_h = $th + ($pad_y * 2);

my $draw_box = "roundrectangle 0,0 " .
               ($box_w - 1) . "," . ($box_h - 1) . " 8,8";

if (system(
    "/usr/bin/convert",
    "-size", "${box_w}x${box_h}",
    "xc:none",
    # Translucent background
	#"-fill", "rgba(17,17,17,0.75)",
	"-fill", "rgba(255,255,255,0.20)",
	#"-stroke", "rgba(51,51,51,0.85)",
	"-stroke", "rgba(0,0,0,0.30)",
    "-strokewidth", "2",
    "-draw", $draw_box,
    # Draw title text
	"-fill", "#000000",
    "-stroke", "none",
    "-gravity", "center",
    "-pointsize", $pt,
    "-font", "DejaVu-Sans-Bold",
    "-annotate", "+0+0", $full_title,
    "PNG32:$tbox"
    ) == 0 && -f $tbox) {
  system(
    "/usr/bin/convert",
    $img_file,
    $tbox,
    "-gravity", $title_gravity,
    "-geometry", $tgeom,
    "-compose", "Over",
    "-composite",
    $img_file
  );
}
  unlink $tbox if -f $tbox;
}

sub _add_los_key {
  my ($img_file, $width, $rx_ht, @sites) = @_;
  return unless -f $img_file && @sites;

  my $workdir = "_topo_tmp_$$";
  mkdir $workdir unless -d $workdir;

  my $pt = int($width / 100);
  $pt = 12 if $pt < 12;
  $pt = 22 if $pt > 22;

  my @items = (@sites >= 2)
    ? (["#00FF00", "$sites[0]"], ["#00FFFF", "$sites[1]"], ["#FFFF00", "$sites[0]+$sites[1]"])
    : (["#00FF00", "$sites[0]"]);

  my @lines;
  my $has_hdr = (defined $rx_ht && $rx_ht ne "") ? 1 : 0;
  push @lines, "Line-of-Sight ($rx_ht ft Rx)" if $has_hdr;
  for my $it (@items) {
    push @lines, "     " . $it->[1];
  }

  my $full_txt = join("\n", @lines);
  $full_txt =~ s/%/%%/g;
  $full_txt =~ s/^@//;

  my $txt_png = "$workdir/los_txt.png";
  my $key_png = "$workdir/los_key.png";
  unlink $txt_png, $key_png;

  if (system(
    "/usr/bin/convert", "-background", "none", "-fill", "#111111",
    "-font", "DejaVu-Sans-Bold", "-pointsize", $pt, "-gravity", "West",
    "label:$full_txt", $txt_png
  ) == 0 && -f $txt_png) {
    chomp(my $kh = `identify -format "%h" \Q$txt_png\E 2>>'$workdir/run.log'`);
    my $n_lines = scalar(@lines);
    $kh = ($kh && $kh =~ /^\d+$/) ? int($kh) : ($n_lines * ($pt + 6));
    my $line_h = $kh / $n_lines;
    my $sw = int($line_h * 0.68);
    $sw = 10 if $sw < 10;

    my @draw_args;
    for my $idx (0 .. $#items) {
      my $line_idx = $idx + $has_hdr;
      my $cy = (($line_idx + 0.5) / $n_lines) * $kh;
      my $y0 = int($cy - ($sw / 2));
      my $y1 = $y0 + $sw;
      my $x0 = 1;
      my $x1 = 1 + $sw;
      push @draw_args, "-fill", $items[$idx][0], "-stroke", "#222222", "-strokewidth", "1",
                       "-draw", "rectangle $x0,$y0 $x1,$y1";
    }

    my $bg_alpha = ($ck_bg_opacity > 0.75) ? $ck_bg_opacity : 0.85;
    if (system(
      "/usr/bin/convert", $txt_png,
      @draw_args,
      "-background", "rgba(255,255,255,$bg_alpha)", "-flatten",
      "-bordercolor", "rgba(255,255,255,$bg_alpha)", "-border", "12x8",
      "-compose", "Copy", "-bordercolor", "#333333", "-border", "2",
      $key_png
    ) == 0 && -f $key_png) {
      system("/usr/bin/convert", $img_file, $key_png, "-gravity", $ck_gravity, "-geometry", "+20+20", "-compose", "Over", "-composite", $img_file);
    }
  }
  unlink $txt_png, $key_png;
}

sub run_splat_topo {
  my ($arg_str, $title) = @_;
  my @raw = grep { length $_ } split(/\s+/, $arg_str);

  my @args;
  my $out_arg = "";
  my ($has_ngs, $has_kml, $has_c, $has_geo) = (0, 0, 0, 0);
  my @los_sites;
  my $los_rx_ht = "";

  for (my $i = 0; $i < @raw; $i++) {
    my $tok = $raw[$i];
    if ($tok eq "-o" && $i + 1 < @raw) {
      $out_arg = $raw[++$i];
      push @args, "-o", $out_arg;
    }
    elsif (($tok eq "-s" || $tok eq "-b") && $i + 1 < @raw) {
      $i++; # Skip SPLAT city/county overlays
    }
    elsif ($tok eq "-t") {
      push @args, $tok;
      for (my $j = $i + 1; $j < @raw && $raw[$j] !~ /^-/; $j++) {
        if (-f $raw[$j] && open(my $qfh, "<", $raw[$j])) {
          chomp(my $sname = <$qfh> // "");
          close $qfh;
          $sname =~ s/^\s+|\s+$//g;
          push @los_sites, $sname if $sname ne "";
        }
      }
    }
    elsif ($tok eq "-c") {
      $has_c = 1;
      $los_rx_ht = $raw[$i + 1] if $i + 1 < @raw && $raw[$i + 1] !~ /^-/;
      push @args, $tok;
    }
    elsif ($tok eq "-ngs") {
      $has_ngs = 1;
      push @args, $tok;
    }
    elsif ($tok eq "-kml") {
      $has_kml = 1;
      push @args, $tok;
    }
	elsif ($tok eq "-geo") {
      $has_geo = 1;
	  push @args, $tok;
    }
    else {
      push @args, $tok;
    }
  }
  push @args, "-ngs" unless $has_ngs;
  push @args, "-kml" unless $has_kml || $has_c;
  push @args, "-geo" if $has_c && !$has_geo;

  my $workdir = "_topo_tmp_$$";
  mkdir $workdir unless -d $workdir;

  unless (run_logged("$workdir/run.log", $splat, @args)) {
    warn "run_splat_topo: SPLAT! failed (see $workdir/run.log)\n";
    return 0;
  }

  my ($cov_img, $kml_file, $geo_file, $ck_img) = ("", "", "", "");
  if ($out_arg ne "") {
    (my $base = $out_arg) =~ s/\.(png|ppm)$//i;
    for my $f ("$base.png", "$base.ppm")       { if (-f $f) { $cov_img = $f; last; } }
    $kml_file = "$base.kml" if -f "$base.kml";
    $geo_file = "$base.geo" if -f "$base.geo";
    for my $f ("$base-ck.png", "$base-ck.ppm") { if (-f $f) { $ck_img = $f; last; } }
  }
  return 0 unless $cov_img;

  my $probe_cov = sub {
    my ($w, $h, $p0, $tr) = (0, 0, "", "");
    if (open(my $id_fh, "-|", "/usr/bin/convert", "-quiet", $cov_img, "-depth", "8", "-fuzz", "5%",
             "-format", "%w\t%h\tsrgb(%[fx:int(255*p{0,0}.r)],%[fx:int(255*p{0,0}.g)],%[fx:int(255*p{0,0}.b)])\t%@", "info:")) {
      chomp(my $meta = <$id_fh> // "");
      close $id_fh;
      ($w, $h, $p0, $tr) = split(/\t/, $meta);
    }
    return ($w, $h, $p0, $tr);
  };

  my ($width, $height, $px0, $trim) = $probe_cov->();
  return 0 unless $width && $height;

  # If SPLAT! drew zero contour pixels (blank image) because -db was too high, retry down to -150 dBm
  my $is_blank = (!defined $trim || $trim !~ /\A(\d+)x(\d+)\+(\d+)\+(\d+)/ || $1 == 0 || $2 == 0) ? 1 : 0;
  if ($is_blank) {
    my $retried = 0;
    for (my $i = 0; $i < $#args; $i++) {
      if ($args[$i] eq "-db" && $args[$i + 1] =~ /\A-?\d+(?:\.\d+)?\z/ && $args[$i + 1] > -150) {
        $args[$i + 1] = "-150";
        $retried = 1;
        last;
      }
    }
    if ($retried && run_logged("$workdir/run.log", $splat, @args)) {
      $title .= " (Floor: -150 dBm)" if defined $title;
      ($cov_img, $kml_file, $geo_file, $ck_img) = ("", "", "", "");
      (my $base = $out_arg) =~ s/\.(png|ppm)$//i;
      for my $f ("$base.png", "$base.ppm")       { if (-f $f) { $cov_img = $f; last; } }
      $kml_file = "$base.kml" if -f "$base.kml";
      $geo_file = "$base.geo" if -f "$base.geo";
      for my $f ("$base-ck.png", "$base-ck.ppm") { if (-f $f) { $ck_img = $f; last; } }
      ($width, $height, $px0, $trim) = $probe_cov->() if $cov_img;
    }
  }

  return 0 unless $width && $height;

  # Get full tile bounds from KML, .geo, or saved bounds from LossMap1
  my ($north, $south, $east, $west);
  if ($kml_file && open(my $kf, "<", $kml_file)) {
    my $kml = do { local $/; <$kf> };
    close $kf;
    ($north) = $kml =~ /<north>\s*([^<\s]+)\s*<\/north>/i;
    ($south) = $kml =~ /<south>\s*([^<\s]+)\s*<\/south>/i;
    ($east)  = $kml =~ /<east>\s*([^<\s]+)\s*<\/east>/i;
    ($west)  = $kml =~ /<west>\s*([^<\s]+)\s*<\/west>/i;
    if (defined $north && defined $south && defined $east && defined $west) {
      ($last_north, $last_south, $last_east, $last_west, $last_w, $last_h) =
        ($north, $south, $east, $west, $width, $height);
    }
  }
  if (!defined $north && $geo_file && open(my $gf, "<", $geo_file)) {
    my @pts;
    while (<$gf>) {
      if (/^TIEPOINT\s+\d+\s+\d+\s+(\S+)\s+(\S+)/) {
        push @pts, [$1, $2];
      }
    }
    close $gf;
    if (@pts >= 2) {
      ($west, $north) = @{$pts[0]};
      ($east, $south) = @{$pts[1]};
    }
  }
  if (!defined $north && $last_north ne "" && $width == $last_w && $height == $last_h) {
    ($north, $south, $east, $west) = ($last_north, $last_south, $last_east, $last_west);
  }
  unless (defined $north && defined $south && defined $east && defined $west) {
    warn "run_splat_topo: no bounds found for $cov_img\n";
    return 0;
  }

  # Auto-detect background color at pixel (0,0) (handles white #FFFFFF and LOS blue)
  my $bg_knockout = "#FFFFFF";
  if ($px0 =~ /^s?rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i) {
    if ($1 < 40 && $2 < 60 && $3 > 80) {
      $bg_knockout = sprintf("#%02X%02X%02X", $1, $2, $3);
    }
  }
  elsif ($px0 =~ /^#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})/i) {
    if (hex($1) < 40 && hex($2) < 60 && hex($3) > 80) {
      $bg_knockout = substr($px0, 0, 7);
    }
  }

  # Find tight bounding box of the actual RF coverage pixels (+ 15% padding)
  my ($cw, $ch, $x0, $y0) = ($width, $height, 0, 0);
  if (defined $trim && $trim =~ /^(\d+)x(\d+)\+(\d+)\+(\d+)/ && $1 > 10 && $2 > 10) {
    my ($tw, $th, $tx0, $ty0) = ($1, $2, $3, $4);
    my $pad_x = int($tw * 0.15); $pad_x = int($width  * 0.05) if $pad_x < int($width  * 0.05);
    my $pad_y = int($th * 0.15); $pad_y = int($height * 0.05) if $pad_y < int($height * 0.05);

    my $nx0 = $tx0 - $pad_x;       $nx0 = 0       if $nx0 < 0;
    my $ny0 = $ty0 - $pad_y;       $ny0 = 0       if $ny0 < 0;
    my $nx1 = $tx0 + $tw + $pad_x; $nx1 = $width  if $nx1 > $width;
    my $ny1 = $ty0 + $th + $pad_y; $ny1 = $height if $ny1 > $height;
    ($x0, $y0, $cw, $ch) = ($nx0, $ny0, $nx1 - $nx0, $ny1 - $ny0);
  }

  # Convert cropped pixel box to exact cropped geographic bounds
  my $c_west  = $west  + ($x0 / $width)          * ($east  - $west);
  my $c_east  = $west  + (($x0 + $cw) / $width)  * ($east  - $west);
  my $c_north = $north - ($y0 / $height)         * ($north - $south);
  my $c_south = $north - (($y0 + $ch) / $height) * ($north - $south);

  my ($out_w, $out_h) = _calc_output_dims($c_west, $c_south, $c_east, $c_north, 1600);

  if ($out_arg eq "DirMap" || $out_arg eq "DirMapRx") {
   system("/usr/bin/convert", $cov_img, "-crop", "${cw}x${ch}+${x0}+${y0}", "+repage", "-fuzz", "5%", "-transparent", $bg_knockout, "${out_arg}-overlay.png");
   if (open(my $bfh, ">", "${out_arg}.bounds")) {
      print $bfh "$c_south\t$c_west\t$c_north\t$c_east\n";
      close $bfh;
    }
  }

  my $topo_tif  = "$workdir/topo.tif";
  my $final_tmp = "$workdir/final.miff";
  unlink $topo_tif, $final_tmp;

  #my $gw_cmd = join(" ", map { my $q = $_; $q =~ s/'/'\\''/g; "'$q'" } (
  # "gdalwarp", "-q",
  #  "-t_srs", "EPSG:4326",
  #  "-te", $c_west, $c_south, $c_east, $c_north,
  #  "-te_srs", "EPSG:4326",
  #  "-ts", $out_w, $out_h,
  #  "-r", "cubic",
  #  "-overwrite",
  #  $topo_xml, $topo_tif));

  my $gw_ok = run_logged(
    "$workdir/run.log",
    "gdalwarp", "-q",
    "-t_srs", "EPSG:4326",
    "-te", $c_west, $c_south, $c_east, $c_north,
    "-te_srs", "EPSG:4326",
    "-ts", $out_w, $out_h,
    "-r", "cubic", "-overwrite",
    $topo_xml, $topo_tif
  );

  if ($gw_ok && -f $topo_tif) {
    system(
      "/usr/bin/convert",
      "(", $cov_img, "-crop", "${cw}x${ch}+${x0}+${y0}", "+repage",
           "-fuzz", "5%", "-transparent", $bg_knockout,
           "-alpha", "set", "-channel", "A", "-evaluate", "multiply", $rf_opacity, "+channel",
           "-resize", "${out_w}x${out_h}!",
           "-background", "white", "-flatten", ")",
      $topo_tif,
      "-compose", "Multiply", "-composite",
      $final_tmp
    );
  }
  else {
    warn "run_splat_topo: gdalwarp failed ($?), falling back to cropped coverage\n";
    system("/usr/bin/convert", $cov_img, "-crop", "${cw}x${ch}+${x0}+${y0}", "+repage", "-resize", "${out_w}x${out_h}!", $final_tmp);
  }
  return 0 unless -f $final_tmp;

  _add_title_box($final_tmp, $out_w, $title);

  # Optional transparent color key directly on the map
  if ($has_c && @los_sites && (!$ck_img || !-f $ck_img)) {
    _add_los_key($final_tmp, $out_w, $los_rx_ht, @los_sites);
  }
  if ($ck_img && -f $ck_img) {
    chomp(my $ck_dim = `identify -format "%w %h" \Q$ck_img\E 2>>'$workdir/run.log'`);
    my ($ck_w, $ck_h) = split(/\s+/, $ck_dim);
    my $is_wide = ($ck_w && $ck_h && $ck_w > $ck_h * 3) ? 1 : 0;
    my $max_w   = $is_wide ? int($out_w * 0.90) : int($out_w * 0.45);
    my $max_h   = int($out_h * 0.60);
    my $ck_grav = $is_wide ? "South" : $ck_gravity;
    my $ck_geom = $is_wide ? "+0+15" : "+20+20";
    my @resize  = ($ck_w && $ck_h && ($ck_w > $max_w || $ck_h > $max_h))
                  ? ("-resize", "${max_w}x${max_h}") : ();

    my @hist = `/usr/bin/convert \Q$ck_img\E -depth 8 -format "%c" histogram:info: 2>>'$workdir/run.log'`;
    my ($max_cnt, $dom_hex) = (-1, "");
    for my $line (@hist) {
      if ($line =~ /^\s*(\d+):.*?(#[0-9A-Fa-f]{6,8})/) {
        if ($1 > $max_cnt) {
          $max_cnt = $1;
          $dom_hex = $2;
        }
      }
    }

    my $ck_trans = "$workdir/ck_trans.png";
    my $backing  = "#FFFFFF";
    unlink $ck_trans;

    if (!$dom_hex || $dom_hex =~ /^#[0-9A-Fa-f]{6}00$/) {
      system("/usr/bin/convert", $ck_img, @resize, $ck_trans);
    }
    else {
      $backing = substr($dom_hex, 0, 7);
      system("/usr/bin/convert", $ck_img, @resize, "-alpha", "set", "-fuzz", "8%", "-transparent", $backing, $ck_trans);
    }

    if (-f $ck_trans) {
      my $ck_final = "$workdir/ck_final.png";
      unlink $ck_final;
      if ($ck_bg_opacity > 0) {
        my $pct = int($ck_bg_opacity * 100);
        system(
          "/usr/bin/convert", $ck_trans,
          "-compose", "Copy", "-bordercolor", "none", "-border", "8",
          "(", "+clone", "-alpha", "off", "-fill", $backing, "-colorize", "100",
          "-alpha", "set", "-channel", "A", "-evaluate", "set", "${pct}%", "+channel", ")",
          "+swap", "-compose", "Over", "-composite",
          $ck_final
        );
      }
      else {
        $ck_final = $ck_trans;
      }

      if (-f $ck_final) {
        system("/usr/bin/convert", $final_tmp, $ck_final, "-gravity", $ck_grav, "-geometry", $ck_geom, "-compose", "Over", "-composite", $final_tmp);
      }
    }
  }

  if (($out_arg eq "DirMap" || $out_arg eq "DirMapRx") && $ck_img && -f $ck_img) {
    my $leg_src = (-f "$workdir/ck_final.png") ? "$workdir/ck_final.png" : (-f "$workdir/ck_trans.png" ? "$workdir/ck_trans.png" : $ck_img);
	system("/usr/bin/convert", $leg_src, "${out_arg}-legend.png");
  }
  (my $final_out = $cov_img) =~ s/\.ppm$/\.png/i;
  system("/usr/bin/convert", $final_tmp, "-alpha", "off", $final_out);
  unlink $kml_file if $kml_file && -f $kml_file;
  unlink $geo_file if $geo_file && -f $geo_file;
  unlink $ck_img   if $ck_img && -f $ck_img;
  unlink $cov_img  if $cov_img ne $final_out && -f $cov_img;
  unlink glob("$workdir/*.png"), glob("$workdir/*.miff"), "$workdir/topo.tif", "$workdir/run.log";
  rmdir $workdir;
  return 1;
}

sub render_topo_path_map {
  my ($out_png, $lat1, $lon1, $lat2, $lon2, $n1, $n2, $title) = @_;

  my $workdir = "_topo_tmp_$$";
  mkdir $workdir unless -d $workdir;

  # Compute tight bounding box around TX & RX sites
  my $dlat = abs($lat1 - $lat2);
  my $dlon = abs($lon1 - $lon2);
  my $pad_lat = $dlat * 0.55; $pad_lat = 0.08 if $pad_lat < 0.08;
  my $pad_lon = $dlon * 0.55; $pad_lon = 0.12 if $pad_lon < 0.12;

  my $c_south = (($lat1 < $lat2) ? $lat1 : $lat2) - $pad_lat;
  my $c_north = (($lat1 > $lat2) ? $lat1 : $lat2) + $pad_lat;
  my $c_west  = (($lon1 < $lon2) ? $lon1 : $lon2) - $pad_lon;
  my $c_east  = (($lon1 > $lon2) ? $lon1 : $lon2) + $pad_lon;

  if ($out_png eq "TopoMap.png" && open(my $bfh, ">", "TopoMap.bounds")) {
    print $bfh "$c_south\t$c_west\t$c_north\t$c_east\n";
    close $bfh;
  }

  my ($w, $h) = _calc_output_dims($c_west, $c_south, $c_east, $c_north, 1600);

  my $topo_tif  = "$workdir/topo_path.tif";
  my $final_tmp = "$workdir/topo_path.miff";
  unlink $topo_tif, $final_tmp;

  #my $gw_cmd = join(" ", map { my $q = $_; $q =~ s/'/'\\''/g; "'$q'" } (
  #  "gdalwarp", "-q",
  #  "-t_srs", "EPSG:4326",
  #  "-te", $c_west, $c_south, $c_east, $c_north,
  #  "-te_srs", "EPSG:4326",
  #  "-ts", $w, $h,
  #  "-r", "cubic",
  #  "-overwrite",
  #  $topo_xml, $topo_tif
  #));
  my $gw_ok = run_logged(
    "$workdir/run.log",
    "gdalwarp", "-q",
    "-t_srs", "EPSG:4326",
    "-te", $c_west, $c_south, $c_east, $c_north,
    "-te_srs", "EPSG:4326",
    "-ts", $w, $h,
    "-r", "cubic", "-overwrite",
    $topo_xml, $topo_tif
  );

  #return 0 unless system("$gw_cmd >>'$workdir/run.log' 2>&1") == 0 && -f $topo_tif;
  return 0 unless $gw_ok && -f $topo_tif;

  my $x1 = (($lon1 - $c_west)  / ($c_east - $c_west))   * ($w - 1);
  my $y1 = (($c_north - $lat1) / ($c_north - $c_south)) * ($h - 1);
  my $x2 = (($lon2 - $c_west)  / ($c_east - $c_west))   * ($w - 1);
  my $y2 = (($c_north - $lat2) / ($c_north - $c_south)) * ($h - 1);

  my ($sx1, $sy1, $sx2, $sy2) = map { sprintf "%.1f", $_ } ($x1, $y1, $x2, $y2);
  my $px1 = sprintf "%.1f", $x1 + 6;
  my $px2 = sprintf "%.1f", $x2 + 6;

  my $tx_lx = int($x1 - 15); $tx_lx = 10 if $tx_lx < 10; $tx_lx = $w - 120 if $tx_lx > $w - 120;
  my $tx_ly = int($y1 - 28); $tx_ly = 10 if $tx_ly < 10;
  my $rx_lx = int($x2 + 12); $rx_lx = 10 if $rx_lx < 10; $rx_lx = $w - 120 if $rx_lx > $w - 120;
  my $rx_ly = int($y2 + 10); $rx_ly = $h - 30 if $rx_ly > $h - 30;

  system(
    "/usr/bin/convert", $topo_tif,
    "-stroke", "#000000", "-strokewidth", "5", "-draw", "line $sx1,$sy1 $sx2,$sy2",
    "-stroke", "#00E600", "-strokewidth", "3", "-draw", "line $sx1,$sy1 $sx2,$sy2",
    "-stroke", "#FFFFFF", "-strokewidth", "2", "-fill", "#FF0000", "-draw", "circle $sx1,$sy1 $px1,$sy1",
    "-stroke", "#FFFFFF", "-strokewidth", "2", "-fill", "#0055FF", "-draw", "circle $sx2,$sy2 $px2,$sy2",
    "-pointsize", "20", "-gravity", "NorthWest",
    "-stroke", "#FFFFFF", "-strokewidth", "4", "-fill", "#111111", "-annotate", "+$tx_lx+$tx_ly", $n1,
    "-stroke", "none", "-fill", "#111111", "-annotate", "+$tx_lx+$tx_ly", $n1,
    "-stroke", "#FFFFFF", "-strokewidth", "4", "-fill", "#111111", "-annotate", "+$rx_lx+$rx_ly", $n2,
    "-stroke", "none", "-fill", "#111111", "-annotate", "+$rx_lx+$rx_ly", $n2,
    $final_tmp
  );

  if (-f $final_tmp) {
    _add_title_box($final_tmp, $w, $title);
    system("/usr/bin/convert", $final_tmp, "-alpha", "off", $out_png);
  }
  unlink $topo_tif, $final_tmp, "$workdir/run.log";
  rmdir $workdir;
  return 1;
}


sub render_path_profile {
  my ($out_png, $prof_file, $ref_file, $curv_file, $clut_file, $r_label, $t_label, $az_deg) = @_;
  return 0 unless -f $prof_file && -f $ref_file && -f $curv_file;

  open my $rf, "<", $ref_file or return 0;
  my @rpts;
  while (<$rf>) {
    chomp;
    next if /^\s*$/ || /^\s*#/;
    my ($x, $y) = split;
    push @rpts, [$x, $y] if defined $x && defined $y;
  }
  close $rf;
  return 0 unless @rpts >= 2;

  my ($x0, $y0) = @{$rpts[0]};
  my ($x1, $y1) = @{$rpts[-1]};
  my $span = $x1 - $x0;
  return 0 unless $span > 0;

  # Scan ONLY profile1.gp + reference endpoints (NOT curvature1.gp, which starts at 0)
  my ($ymin, $ymax) = ($y0 > $y1 ? $y1 : $y0, $y0 > $y1 ? $y0 : $y1);
  if (open my $fh, "<", $prof_file) {
    while (<$fh>) {
      chomp;
      next if /^\s*$/ || /^\s*#/;
      my ($x, $y) = split;
      next unless defined $y;
      $ymin = $y if $y < $ymin;
      $ymax = $y if $y > $ymax;
    }
    close $fh;
  }

  # Shift Earth curvature baseline up to sit cleanly right under the terrain
  my $curv_base = $ymin - 15;
  my $curv_shifted = "_pp_curv.gp";
  if (open(my $cin, "<", $curv_file) && open(my $cout, ">", $curv_shifted)) {
    while (<$cin>) {
      chomp;
      next if /^\s*$/ || /^\s*#/;
      my ($x, $y) = split;
      next unless defined $x && defined $y;
      printf $cout "%.6f\t%.6f\n", $x, ($y + $curv_base);
    }
    close $cin;
    close $cout;
  }

  # Generate 400 cosine-spaced Fresnel points (lower and upper)
  my $f1_file = "_pp_fres1.gp";
  my $fn_file = "_pp_fresn.gp";
  open my $f1h, ">", $f1_file or return 0;
  open my $fnh, ">", $fn_file or return 0;
  my $pts = 400;
  for my $idx (0 .. $pts) {
    my $t    = ($idx / $pts) * 3.14159265358979;
    my $d1   = ($span / 2.0) * (1.0 - cos($t));
    my $d2   = $span - $d1;
    my $x    = $x0 + $d1;
    my $ref  = $y0 + ($y1 - $y0) * ($d1 / $span);
    my $r1   = 72.05 * sqrt(($d1 * $d2) / ($frq_ghz * $span));
    my $rn   = $r1 * ($fres / 100.0);
    my ($lo1, $hi1) = ($ref - $r1, $ref + $r1);
    my ($lon, $hin) = ($ref - $rn, $ref + $rn);
    $ymin = $lo1 if $lo1 < $ymin;
    $ymin = $lon if $lon < $ymin;
    $ymax = $hi1 if $hi1 > $ymax;
    $ymax = $hin if $hin > $ymax;
    printf $f1h "%.6f\t%.6f\t%.6f\n", $x, $lo1, $hi1;
    printf $fnh "%.6f\t%.6f\t%.6f\n", $x, $lon, $hin;
  }
  close $f1h;
  close $fnh;

  my $y_low   = ($curv_base < $ymin ? $curv_base : $ymin) - 8;
  my $gp_file = "_pp_plot.gp";
  my $d_str   = sprintf "%.2f", $span;
  my $f_str   = sprintf "%.1f", $frq_mhz;
  my $az_str  = sprintf "%.1f", $az_deg;

  open my $gp, ">", $gp_file or return 0;
  print $gp "set encoding utf8\n";
  print $gp "set term pngcairo enhanced size 2000,1500\n";
  print $gp "set clip\n";
  print $gp "set output \"$out_png\"\n";
  print $gp "set title \"{/:Bold Path Profile Between $r_label and $t_label}\\n($f_str MHz / $az_str\\U+00B0 az)\" font \"Helvetica,26\"\n";
  print $gp "set xlabel \"Distance Between {/:Bold $r_label} and {/:Bold $t_label} ($d_str miles)\\n\" font \"Helvetica,20\"\n";
  print $gp "set ylabel \"Elevation - Above Mean Sea Level (feet)\" font \"Helvetica,20\"\n";
  print $gp "set xrange [$x0:$x1]\n";
  print $gp sprintf "set yrange [%.2f:%.2f]\n", $y_low, ($ymax + 15);
  print $gp "set tics out\n";
  print $gp "set tics scale 2, 1\n";
  print $gp "set mxtics 10\n";
  print $gp "set mytics 10\n";
  print $gp "set grid back xtics ytics mxtics mytics\n";
  print $gp "set key below enhanced font \"Helvetica,16\"\n";
  print $gp "set timestamp '%d-%b-%Y %H:%M CST' bottom font \"Helvetica\"\n";
  print $gp "set style fill solid 1.0 noborder\n";

  my $clut_clause = ($clutter == 1 && defined $clut_file && -s $clut_file)
    ? ", \"$clut_file\" title \"$gc_ft ft Clutter\" with lines lw 2 lc rgb \"black\" dashtype 3"
    : "";

  my $c_plot = (-f $curv_shifted) ? $curv_shifted : $curv_file;

  print $gp "plot \"$prof_file\" title \"Earth Terrain Profile\" with filledcurves x1 lc rgb \"#BC6F6F\", "
          . "\"$c_plot\" title \"$k_dec Earth Curvature\" with filledcurves x1 lc rgb \"#446349\""
          . $clut_clause
          . ", \"$ref_file\" title \"Reference Path\" with lines lw 2.2 lc rgb \"blue\", "
          . "\"$f1_file\" using 1:2 title \"First Fresnel Zone\" with lines lw 1.5 lc rgb \"green\", "
          . "\"$f1_file\" using 1:3 notitle with lines lw 1.5 lc rgb \"green\", "
          . "\"$fn_file\" using 1:2 title \"$fres% First Fresnel Zone\" with lines lw 1.5 lc rgb \"red\", "
          . "\"$fn_file\" using 1:3 notitle with lines lw 1.5 lc rgb \"red\"\n";
  close $gp;

  $ENV{'LC_ALL'} = 'en_US.UTF-8';
  $ENV{'LANG'}   = 'en_US.UTF-8';
  system($gnuplot, $gp_file);
  unlink $f1_file, $fn_file, $gp_file, $curv_shifted;
  return 1;
}


## Get Coordinates and Cleanup
#
$LAT1_D =~ tr/0-9.//csd;
$LAT1_M =~ tr/0-9.//csd;
$LAT1_S =~ tr/0-9.//csd;

$LON1_D =~ tr/0-9.//csd;
$LON1_M =~ tr/0-9.//csd;
$LON1_S =~ tr/0-9.//csd;

$LAT2_D =~ tr/0-9.//csd;
$LAT2_M =~ tr/0-9.//csd;
$LAT2_S =~ tr/0-9.//csd;

$LON2_D =~ tr/0-9.//csd;
$LON2_M =~ tr/0-9.//csd;
$LON2_S =~ tr/0-9.//csd;

if ($LAT1_D > 90 || $LAT1_D < 0) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LAT1_D &gt; 90 or $LAT1_D &lt; 0</b></font>\n";
  exit 1;
}
if ($LAT1_M >= 60) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LAT1_M &gt;= 60</b></font>\n";
  exit 1;
}
if ($LAT1_S >= 60) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LAT1_S &gt;= 60</b></font>\n"; 
  exit 1;
}

if ($LON1_D > 180) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LON1_D &gt; 180</b></font>\n";
  exit 1;
}
if ($LON1_M >= 60) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LON1_M &gt;= 60</b></font>\n"; 
  exit 1;
}
if ($LON1_S >= 60) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LON1_S &gt;= 60</b></font>\n"; 
  exit 1;
}

if ($LAT2_D > 90 || $LAT2_D < 0) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LAT2_D &gt; 90 or $LAT2_D &lt; 0</b></font>\n";
  exit 1;
}
if ($LAT2_M >= 60) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LAT2_M &gt;= 60</b></font>\n";
  exit 1;
}
if ($LAT2_S >= 60) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LAT2_S &gt;= 60</b></font>\n";
  exit 1;
}

if ($LON2_D > 180) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LON2_D &gt; 180</b></font>\n";
  exit 1;
}
if ($LON2_M >= 60) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LON2_M &gt;= 60</b></font>\n";    
  exit 1;
}
if ($LON2_S >= 60) {
  print "<font color=\"red\"><b>BAD COORDINATES - $LON2_S &gt;= 60</b></font>\n"; 
  exit 1;
}

$LAT1_val = ($LAT1_val eq "South") ? "South" : "North";
$LON1_val = ($LON1_val eq "East")  ? "East"  : "West";
$LAT2_val = ($LAT2_val eq "South") ? "South" : "North";
$LON2_val = ($LON2_val eq "East")  ? "East"  : "West";

if ($LAT1_val eq "North") {
  $LAT1 = sprintf "%.6f", $LAT1_D + ($LAT1_M / 60) + ($LAT1_S / 3600);
  $LAT1_gnu = "N";
}
elsif ($LAT1_val eq "South") {
  $LAT1 = sprintf "-%.6f", $LAT1_D + ($LAT1_M / 60) + ($LAT1_S / 3600);
  $LAT1_gnu = "S";
}

if ($LON1_val eq "West") {
  $LON1     = sprintf "%.6f", $LON1_D + ($LON1_M / 60) + ($LON1_S / 3600);
  $LON1_geo = sprintf "-%.6f", $LON1_D + ($LON1_M / 60) + ($LON1_S / 3600);
  $LON1_gnu = "W";
}
elsif ($LON1_val eq "East") {
  $LON1     = sprintf "-%.6f", $LON1_D + ($LON1_M / 60) + ($LON1_S / 3600);
  $LON1_geo = sprintf "%.6f", $LON1_D + ($LON1_M / 60) + ($LON1_S / 3600);
  $LON1_gnu = "E";
}

if ($LAT2_val eq "North") {
  $LAT2 = sprintf "%.6f", $LAT2_D + ($LAT2_M / 60) + ($LAT2_S / 3600);
  $LAT2_gnu = "N";
}
elsif ($LAT2_val eq "South") {
  $LAT2 = sprintf "-%.6f", $LAT2_D + ($LAT2_M / 60) + ($LAT2_S / 3600);
  $LAT2_gnu = "S";
}

if ($LON2_val eq "West") {
  $LON2     = sprintf "%.6f", $LON2_D + ($LON2_M / 60) + ($LON2_S / 3600);
  $LON2_geo = sprintf "-%.6f", $LON2_D + ($LON2_M / 60) + ($LON2_S / 3600);
  $LON2_gnu = "W";
}
elsif ($LON2_val eq "East") {
  $LON2     = sprintf "-%.6f", $LON2_D + ($LON2_M / 60) + ($LON2_S / 3600);
  $LON2_geo = sprintf "%.6f", $LON2_D + ($LON2_M / 60) + ($LON2_S / 3600);
  $LON2_gnu = "E";
}

## Format Coordinates for Display
#
$LAT1_D = sprintf "%03d", $LAT1_D;
$LAT1_M = sprintf "%02d", $LAT1_M;
$LAT1_S = sprintf "%05.2f", $LAT1_S;

$LON1_D = sprintf "%03d", $LON1_D;
$LON1_M = sprintf "%02d", $LON1_M;
$LON1_S = sprintf "%05.2f", $LON1_S;

$LAT2_D = sprintf "%03d", $LAT2_D;
$LAT2_M = sprintf "%02d", $LAT2_M;
$LAT2_S = sprintf "%05.2f", $LAT2_S;

$LON2_D = sprintf "%03d", $LON2_D;
$LON2_M = sprintf "%02d", $LON2_M;
$LON2_S = sprintf "%05.2f", $LON2_S;

## Calculate Path Distance Based on LAT/LON
#
if ($do_vinc eq "yes") {
  # Great-circle distance (ellipsoid)
  $gis = GIS::Distance->new('Vincenty');
  $distance = $gis->distance($LAT1, $LON1, $LAT2, $LON2);
  $dist_km  = sprintf "%.2f", $distance;
  $dist_mi  = sprintf "%.2f", $distance * 0.62137119;
}
else {
  # Great-circle distance (spherical)
  $H = ($LON1 - $LON2) * (68.962 + 0.04525 * (($LAT1 + $LAT2) / 2) - 0.01274 * (($LAT1 + $LAT2) / 2) ** 2 + 0.00004117 * (($LAT1 + $LAT2) / 2) ** 3);
  $V = ($LAT1 - $LAT2) * (68.712 - 0.001184 * (($LAT1 + $LAT2) / 2) + 0.0002928 * (($LAT1 + $LAT2) / 2) ** 2 - 0.000002162 * (($LAT1 + $LAT2) / 2) ** 3);
  $dist_km = sprintf "%.2f", sqrt(($H ** 2) + ($V ** 2)) * 1.609344;
  $dist_mi = sprintf "%.2f", sqrt(($H ** 2) + ($V ** 2));
}

if ($dist_mi > 100 || $dist_mi < 0 || $dist_mi <= 0) {
  print "<font color=\"red\"><b>PATH LENGTH TOO LONG OR TOO SHORT (100 MILES MAX): $dist_mi</font>";
  exit 1;
}

## Get Primary/Diversity Frequency
#
$frq     =~ tr/0-9.//csd;
$frq_div =~ tr/0-9.//csd;

if ($frq < 0 || !$frq) {
  print "<font color=\"red\"><b>ENTER A FREQUENCY: $frq</b></font>";
  exit 1;
} 

if ($frq_val eq "GHz") {
  $frq_mhz = sprintf "%.4f", $frq * 1000; # convert GHz to MHz
  $frq_ghz = sprintf "%.4f", $frq;
} 
elsif ($frq_val eq "MHz") {
  $frq_ghz = sprintf "%.4f", $frq / 1000; # convert MHz to GHz
  $frq_mhz = sprintf "%.4f", $frq;
} 

if ($frq_mhz > 40000 || $frq_mhz < 20 || !$frq_mhz) {
  print "<font color=\"red\"><b>BAD PRIMARY FREQUENCY (20 - 40,000 MHz): $frq_mhz MHz</b></font>";
  exit 1;
}

if ($frq_ghz > 40 || $frq_ghz < 0.020 || !$frq_ghz) {
  print "<font color=\"red\"><b>BAD PRIMARY FREQUENCY (.020 - 40 GHz): $frq_ghz GHz</b></font>";
  exit 1;
}

if ($frq_div_val eq "GHz") {
  $frq_mhz_div = sprintf "%.4f", $frq_div * 1000; # convert GHz to MHz
  $frq_ghz_div = sprintf "%.4f", $frq_div;
}
elsif ($frq_div_val eq "MHz") {
  $frq_ghz_div = sprintf "%.4f", $frq_div / 1000; # convert MHz to GHz
  $frq_mhz_div = sprintf "%.4f", $frq_div;
}

if ($frq_mhz_div > 40000) {
  print "<font color=\"red\"><b>BAD DIVERSITY FREQUENCY (20 - 40,000 MHz): $frq_mhz_div MHz</b></font>";
  exit 1;
}

if ($frq_ghz_div > 40) {
  print "<font color=\"red\"><b>BAD DIVERSITY FREQUENCY (.020 - 40 GHz): $frq_ghz_div GHz</b></font>";
  exit 1;
}

## Calculate Wavelength
#
$wav_in = sprintf "%.3f", (299.792458 / $frq_mhz) * 39.370079; # wavelength in inches
$wav_ft = sprintf "%.3f", (299.792458 / $frq_mhz) * 3.2808399; # wavelength in feet
$wav_cm = sprintf "%.3f", (299.792458 / $frq_mhz) * 100;       # wavelength in centimeters
$wav_m  = sprintf "%.3f", (299.792458 / $frq_mhz);             # wavelength in meters
$wav_half_ft = ((299.792458 / $frq_mhz) * 3.2808399) / 2;      # 1/2 wavelength in feet

## Transmitter RF Output Power
#
$pwr_out =~ tr/0-9.-//csd;

if (!$pwr_out || $pwr_out == 0) {
  $pwr_out = 0.001; # to prevent divide-by-0 errors
}

if ($pwr_out_val eq "milliwatts") {
  $pwr_out = 10 * log10($pwr_out); # mW to dBm
}
elsif ($pwr_out_val eq "watts") {
  $pwr_out = 10 * log10($pwr_out) + 30; # Watts to dBm
}
elsif ($pwr_out_val eq "kilowatts") {
  $pwr_out = 10 * log10($pwr_out) + 60; # kilowatts to dBm
}
elsif ($pwr_out_val eq "dBW") {
  $pwr_out = 10 * log10((10 ** (($pwr_out + 30) / 10))); # dBW to dBm
}
elsif ($pwr_out_val eq "dBk") {
  $pwr_out = 10 * log10((10 ** (($pwr_out + 60) / 10))); # dBk to dBm
}

# Do all path calculations in dBm
$pwr_out_mw  = sprintf "%.2f", 10 ** ($pwr_out / 10);
$pwr_out_w   = sprintf "%.2f", 10 ** (($pwr_out - 30) / 10);
$pwr_out_kw  = sprintf "%.2f", (10 ** (($pwr_out - 30) / 10)) / 1000;
$pwr_out_dbw = sprintf "%.2f", 10 * log10((10 ** (($pwr_out - 30) / 10)));
$pwr_out_dbk = sprintf "%.2f", (10 * log10((10 ** (($pwr_out - 30) / 10)))) - 30;
$pwr_out_dbm = sprintf "%.2f", $pwr_out;

## Get Fresnel Zone
#
$nth =~ tr/0-9//csd;

if ($nth) {
  $fres = sprintf "%s", $nth; # For SPLAT! file
}
else {
  $fres = "60";
}

## Get Ground Clutter
#
$gc =~ tr/0-9//csd;
$gc ||= 0;
$gc_val = (defined $gc_val && $gc_val eq "meters") ? "meters" : "feet";

if ($gc_val eq "feet") {
  $gc_m  = sprintf "%.1f", $gc * 0.3048; # feet to meters
  $gc_ft = sprintf "%.1f", $gc;
}
elsif ($gc_val eq "meters") {
  $gc_ft = sprintf "%.1f", $gc * 3.2808399; # meters to feet
  $gc_m  = sprintf "%.1f", $gc;
}

if ($gc_ft > 0) {
  $clutter = 1; # Do SPLAT! clutter
}
else {
  $clutter = 0; # Don't do SPLAT! clutter
}

## Transmitter Site Information
#
$OK_CHARS='-a-zA-Z0-9_.+=()\[\] ';# Allowed Characters

$project            =~ s/[^$OK_CHARS]//go;
$tx_ant_notes       =~ s/[^$OK_CHARS]//go;
$tx_notes           =~ s/[^$OK_CHARS]//go;
$tx_name            =~ tr/A-Za-z0-9//csd;
$tx_len             =~ tr/0-9.//csd;
$tx_ant_gain        =~ tr/0-9.//csd;
$tx_ant_gain_radome =~ tr/0-9.//csd;
$tx_ant_ht          =~ tr/0-9.//csd;
$tx_misc_loss       =~ tr/0-9.//csd;
$tx_misc_cab_loss   =~ tr/0-9.//csd;
$tx_cab_other       =~ tr/0-9.//csd;
$tx_misc_gain       =~ tr/0-9.//csd;

$tx_ant_gain        ||= 0;
$tx_ant_gain_radome ||= 0;
$tx_misc_loss       ||= 0;
$tx_misc_cab_loss   ||= 0;
$tx_misc_gain       ||= 0;

# Limit characters for plotting
$project      = sprintf "%.26s", $project;
$tx_name      = sprintf "%.15s", $tx_name;
$tx_ant_notes = sprintf "%.20s", $tx_ant_notes;
$tx_notes     = sprintf "%.20s", $tx_notes;

if (!$tx_name) {
  $tx_name = "TX";
}
  
if (!$tx_len || $tx_len <= 0) {
  print "<font color=\"red\"><b>YOU NEED TO ENTER THE TRANSMITTER'S TOTAL CABLE LENGTH: $tx_len</b></font>";
  exit 1;
}

if (!$tx_ant_ht || $tx_ant_ht <= 0) {
  print "<font color=\"red\"><b>YOU NEED TO ENTER THE TRANSMITTER'S ANTENNA HEIGHT: $tx_ant_ht</b></font>";
  exit 1;
}

if ($tx_ant_ht_val eq "feet") {
  $tx_ant_ht_m  = sprintf "%.2f", $tx_ant_ht * 0.3048; # feet to meters
  $tx_ant_ht_ft = sprintf "%.2f", $tx_ant_ht;
}
elsif ($tx_ant_ht_val eq "meters") {
  $tx_ant_ht_ft = sprintf "%.2f", $tx_ant_ht * 3.2808399; # meters to feet
  $tx_ant_ht_m  = sprintf "%.2f", $tx_ant_ht;
}

## Receiver Site Information
#
$rx_ant_notes           =~ s/[^$OK_CHARS]//go;
$rx_notes               =~ s/[^$OK_CHARS]//go;
$rx_name                =~ tr/A-Za-z0-9//csd;
$rx_len                 =~ tr/0-9.//csd;
$rx_ant_gain            =~ tr/0-9.//csd;
$rx_ant_gain_radome     =~ tr/0-9.//csd;
$rx_ant_ht              =~ tr/0-9.//csd;
$rx_misc_cab_loss       =~ tr/0-9.//csd;
$rx_cab_other           =~ tr/0-9.//csd;
$rx_misc_gain           =~ tr/0-9.//csd;
$rx_div_ant_ht          =~ tr/0-9.//csd;
$rx_div_ant_gain        =~ tr/0-9.//csd;
$rx_div_ant_gain_radome =~ tr/0-9.//csd;
$rx_div_len             ||= 0;
$rx_div_len             =~ tr/0-9.//csd;
$rx_div_misc_cab_loss   //= 0;
$rx_div_misc_cab_loss   =~ tr/0-9.//csd;

$rx_ant_gain            ||= 0;
$rx_ant_gain_radome     ||= 0;
$rx_misc_cab_loss       ||= 0;
$rx_misc_gain           ||= 0;
$rx_div_ant_ht          ||= 0;
$rx_div_ant_gain        ||= 0;
$rx_div_ant_gain_radome ||= 0;

# Limit characters for plotting
$rx_name      = sprintf "%.15s", $rx_name;
$rx_ant_notes = sprintf "%.20s", $rx_ant_notes; 
$rx_notes     = sprintf "%.20s", $rx_notes;

if (!$rx_name) {
  $rx_name = "RX";
}

if ($rx_name eq $tx_name) {
  $rx_name = substr($rx_name, 0, 13) . "RX";
}


if (!$rx_len || $rx_len <= 0) {
  print "<font color=\"red\"><b>YOU NEED TO ENTER THE RECEIVER'S TOTAL CABLE LENGTH: $rx_len</b></font>";
  exit 1;
}

if (!$rx_ant_ht || $rx_ant_ht <= 0) {
  print "<font color=\"red\"><b>YOU NEED TO ENTER THE RECEIVER'S ANTENNA HEIGHT: $rx_ant_ht</b></font>";
  exit 1;
}

if ($rx_ant_ht_val eq "feet") {
  $rx_ant_ht_m  = sprintf "%.2f", $rx_ant_ht * 0.3048; # feet to meters
  $rx_ant_ht_ft = sprintf "%.2f", $rx_ant_ht;
}
elsif ($rx_ant_ht_val eq "meters") {
  $rx_ant_ht_ft = sprintf "%.2f", $rx_ant_ht * 3.2808399; # meters to feet
  $rx_ant_ht_m  = sprintf "%.2f", $rx_ant_ht;
}

## Calculate Antenna Gains, Minus Radome Losses
#
if ($tx_ant_val eq "dBd") {
  $tx_ant_gain_dbi    = sprintf "%.2f", ($tx_ant_gain + 2.15) - $tx_ant_gain_radome; # dBd to dBi
  $tx_ant_gain_dbd    = sprintf "%.2f", $tx_ant_gain - $tx_ant_gain_radome;
  $tx_ant_gain_radome = sprintf "%.2f", $tx_ant_gain_radome;
}
elsif ($tx_ant_val eq "dBi") {
  $tx_ant_gain_dbd    = sprintf "%.2f", ($tx_ant_gain - 2.15) - $tx_ant_gain_radome; # dBi to dBd
  $tx_ant_gain_dbi    = sprintf "%.2f", $tx_ant_gain - $tx_ant_gain_radome;
  $tx_ant_gain_radome = sprintf "%.2f", $tx_ant_gain_radome;
}

if ($rx_ant_val eq "dBd") {
  $rx_ant_gain_dbi    = sprintf "%.2f", ($rx_ant_gain + 2.15) - $rx_ant_gain_radome; # dBd to dBi
  $rx_ant_gain_dbd    = sprintf "%.2f", $rx_ant_gain - $rx_ant_gain_radome;
  $rx_ant_gain_radome = sprintf "%.2f", $rx_ant_gain_radome;
}
elsif ($rx_ant_val eq "dBi") {
  $rx_ant_gain_dbd    = sprintf "%.2f", ($rx_ant_gain - 2.15) - $rx_ant_gain_radome; # dBi to dBd
  $rx_ant_gain_dbi    = sprintf "%.2f", $rx_ant_gain - $rx_ant_gain_radome;
  $rx_ant_gain_radome = sprintf "%.2f", $rx_ant_gain_radome;
}

## Get Diversity Antenna Parameters
#
if ($rx_div_ant_ht <= 1) {
  $do_div        = "no"; # Don't do diversity calculations if spacing is less than 1 feet
  $div_ft        = sprintf "%.2f", 0;
  $div_m         = sprintf "%.2f", 0;
  $div_ant_dbi   = sprintf "%.2f", 0;
  $div_ant_dbd   = sprintf "%.2f", 0;
  $div_ant_ht_ft = "Not Applicable";
  $div_ant_ht_m  = "N/A";
  $div_ft_check = "";
  $div_gain_check = "";
  $rx_div_ant_gain_radome = sprintf "%.2f", 0;
}
elsif ($rx_div_ant_ht > 1) {
  $do_div = "yes";

  if ($rx_div_ant_ht_val eq "feet") {
	$div_m  = $rx_div_ant_ht * 0.3048; # feet to meters
    $div_ft = $rx_div_ant_ht;
  }
  elsif ($rx_div_ant_ht_val eq "meters") {
    $div_ft = $rx_div_ant_ht * 3.2808399; # meters to feet
    $div_m  = $rx_div_ant_ht;
  }

  if ($rx_div_ant_val eq "dBd") {
    $div_ant_dbi = sprintf "%.2f", ($rx_div_ant_gain + 2.15) - $rx_div_ant_gain_radome;
    $div_ant_dbd = sprintf "%.2f", $rx_div_ant_gain - $rx_div_ant_gain_radome;
  }
  elsif ($rx_div_ant_val eq "dBi") {
    $div_ant_dbd = sprintf "%.2f", ($rx_div_ant_gain - 2.15) - $rx_div_ant_gain_radome;
    $div_ant_dbi = sprintf "%.2f", $rx_div_ant_gain - $rx_div_ant_gain_radome;
  }

  $div_ant_ht_ft = sprintf "%.2f", ($div_ft + $rx_ant_ht_ft);
  $div_ant_ht_m  = sprintf "%.2f", ($div_ft + $rx_ant_ht_ft) * 0.3048;
  $div_ft        = sprintf "%.2f", $div_ft;
  $div_m         = sprintf "%.2f", $div_m;

  if ($div_ft > 50 || $div_ft < 9) {
    $div_ft_check = "(Spacing Error)";
  }
  else {
    $div_ft_check = "(Spacing O.K.)";
  }

  if (abs($rx_ant_gain_dbi - $div_ant_dbi) > 6) {
    $div_gain_check = "(Gain Error)";
  }
  else {
    $div_gain_check = "(Gain O.K.)";
  }
}

## Calculate Vertical Diversity Spacing Based on Wavelength and Distance
#
if ($do_div eq "yes") {

  # User supplied diversity spacing
  # Spacing should be an ODD multiple of 1/2 wavelength
  # $div_check = sprintf "%.f", $div_ft / $wav_half_ft;
  $div_check = nearest_odd_half_wave($div_ft, $wav_half_ft);
 
  # Adjust user supplied value
  $div_calc_ft = sprintf "%.2f", $div_check * $wav_half_ft;
  $div_calc_m  = sprintf "%.2f", $div_check * $wav_half_ft * 0.3048;

  # Calculate ideal spacing based on wavelength
  $div_space_m  = $wav_m * ((3 * ($dist_km * 1000)) / (8 * $tx_ant_ht_m));
  $div_space_ft = $div_space_m * 3.28084;

  if ($div_space_ft > 50) {
    $div_space_ft = 50;  # Vigants space diversity improvement equations are only accurate for 10-50 ft spacing
  }
 
  # Spacing should be an ODD multiple of 1/2 wavelength
  # $div_check = sprintf "%.f", $div_space_ft / $wav_half_ft;
  $div_check = nearest_odd_half_wave($div_space_ft, $wav_half_ft);
  
  # Adjust calculted value 
  $div_space_ft = sprintf "%.2f", $div_check * $wav_half_ft;
  $div_space_m  = sprintf "%.2f", $div_check * $wav_half_ft * 0.3048; # feet to meters
}
else {
  # Calculate ideal spacing based on wavelength
  $div_space_m  = $wav_m * ((3 * ($dist_km * 1000)) / (8 * $tx_ant_ht_m));
  $div_space_ft = $div_space_m * 3.28084;

  if ($div_space_ft > 50) {
    $div_space_ft = 50;  # Vigants space diversity improvement equations are only accurate for 10-50 ft spacing
  }

  # Spacing should be an ODD multiple of 1/2 wavelength
  # $div_check = sprintf "%.f", $div_space_ft / $wav_half_ft;
  $div_check = nearest_odd_half_wave($div_space_ft, $wav_half_ft);

  $div_space_ft = sprintf "%.2f", $div_check * $wav_half_ft;
  $div_space_m  = sprintf "%.2f", $div_check * $wav_half_ft * 0.3048; # feet to meters
  $div_calc_ft  = "Not Applicable";
  $div_calc_m   = "N/A";
}

## Average Annual Temperature
#
$temp =~ tr/0-9.-//csd;
$temp = 50 unless defined $temp && $temp =~ /^-?\d+(?:\.\d+)?$/;

## F to Umm C & K
#
if ($temp_val eq "fahrenheit") {
  $temp_c = sprintf "%.1f", (5 / 9) * ($temp - 32);
  $temp_k = sprintf "%.1f", 273.15 + ((5 / 9) * ($temp - 32));
  $temp_f = sprintf "%.1f", $temp;
}
elsif ($temp_val eq "celsius") {
  $temp_f = sprintf "%.1f", ((9 / 5) * $temp) + 32;
  $temp_k = sprintf "%.1f", 273.15 + (((9 / 5) * $temp) + 32);
  $temp_c = sprintf "%.1f", $temp;
}

my $vig_temp_f = ($temp_f > 1) ? $temp_f : 1; # Prevent 0/negative temp crashes in Vigants math

## Humidity & Pressure
#
$rh   =~ tr/0-9.//csd;
$baro =~ tr/0-9.//csd;

if (!$rh) {
  $rh = 50; # 50% relative humidity
}

if (!$baro) {
  $baro = 30; # 30 inches of mercury
}

## Get K-Factor
#
# check3 = Would You Like to Calculate the Effective Earth Radius, K-Factor?
$check3 = (defined $check3 && $check3 eq "yes") ? "yes" : "no";

if ($check3 eq "yes") {
  $k_ht =~ tr/0-9//csd; # Get general site elevation for k-factor

  if ($k_ht_val eq "meters") {
    $k_ht_m  = sprintf "%.2f", $k_ht;
    $k_ht_ft = sprintf "%.2f", $k_ht * 3.2808399;
  }
  if ($k_ht_val eq "feet") {
    $k_ht_m  = sprintf "%.2f", $k_ht * 0.3048;
    $k_ht_ft = sprintf "%.2f", $k_ht
  }
  
  # Atmospheric pressure from inches of mercury to millibars with sea level correction.
  $atmos_p = (33.86 * $baro) - ($k_ht_ft * 0.025);
  # Saturation vapor pressure, millibars
  $es = exp(1.805 + (0.0738 * $temp_c) - (0.000298 * ($temp_c ** 2)));
  # Partial vapor pressure, millibars
  $vapor_p = ($rh / 100) * $es;
  # Index of refraction
  $N = (77.6 / $temp_k) * ($atmos_p + (4810 * ($vapor_p / $temp_k)));
 
  if ($N < 50) {
    $N = 50;
  }

  if ($N > 500) {
    $N = 500;
  }
 
  # Effective Earth radius, K factor
  $k = sprintf "%.2f", 1 / (1 - 0.04665 * exp(0.005577 * $N));
  $k_str = sprintf "%.2f", $k;

  if (!$k) {
    $k = "1.33";
    $k_str = "4/3";
  }

  $nunits  = sprintf "%.f", $N;
  $vapor_p = sprintf "%.2f", $vapor_p;
  $es      = sprintf "%.2f", $es;
  $atmos_p = sprintf "%.2f", $atmos_p;
  $k_dec   = sprintf "%.2f", $k;
  $k_val   = "Calculated";
}
elsif ($check3 eq "no") {
  $k =~ tr|0-9A-Za-z/.||csd;

  if ($k eq "5/12") {
    $k = 0.417;
    $k_str = "5/12";
  }
  elsif ($k eq "1/2") {
    $k = 0.500;
    $k_str = "1/2";
  }
  elsif ($k eq "2/3") {
    $k = 0.667;
    $k_str = "2/3";
  }
  elsif ($k eq "1.0") {
    $k = 1.001;  # to prevent divide-by-0 errors
    $k_str = "1.0";
  }
  elsif ($k eq "7/6") {
    $k = 1.167;
    $k_str = "7/6";
  }
  elsif ($k eq "5/4") {
    $k = 1.250;
    $k_str = "5/4";
  }
  elsif ($k eq "4/3") {
    $k = 1.333;
    $k_str = "4/3";
  }
  elsif ($k eq "5/3") {
    $k = 1.667;
    $k_str = "5/3";
  }
  elsif ($k eq "7/4") {
    $k = 1.750;
    $k_str = "7/4";
  }
  elsif ($k eq "2.0") {
    $k = 2.000;
    $k_str = "2.0";
  }
  elsif ($k eq "3.0") {
    $k = 3.000;
    $k_str = "3.0";
  }
  elsif ($k eq "4.0") {
    $k = 4.000;
    $k_str = "4.0";
  }
  elsif ($k eq "20.0") {
    $k = 20.000;
    $k_str = "20.0";
  }
  elsif ($k eq "Infinity") {
    $k = 100.000;
    $k_str = "Infinity";
  }
  else {
    $k = 1.333;
    $k_str = "4/3";
  }	
  
  ## Calculate N-units based on K-factor
  $nunits = 179.3 * (ln ((1 / 0.04665) * (1 - (1 / $k))));

  if ($nunits < 50) {
    $nunits = 50;
  }

  if ($nunits > 500) {
    $nunits = 500;
  }

  $nunits  = sprintf "%.f", $nunits;
  $es      = sprintf "%.2f", exp(1.805 + (0.0738 * $temp_c) - (0.000298 * ($temp_c ** 2)));
  $atmos_p = sprintf "%.2f", 1013.25;
  $k_dec   = sprintf "%.2f", $k;
  $k_val   = "User Supplied";
  $vapor_p = "Not Applicable";
}

## Get Earth Dielectric Constant
#
$diecon =~ tr/0-9A-Za-z,: //csd;

if ($diecon eq "81 : Salt Water") {
  $diecon = 81;
  $diecon_desc = "Salt Water";
}
elsif ($diecon eq "80 : Fresh Water") {
  $diecon = 80;
  $diecon_desc = "Fresh Water";
}
elsif ($diecon eq "30 : Wet Ground") {
  $diecon = 30;
  $diecon_desc = "Wet Ground";
}
elsif ($diecon eq "25 : Good Ground") {
  $diecon = 25;
  $diecon_desc = "Good Ground";
}
elsif ($diecon eq "20 : Pastoral, Low Hills, Rich Soil") {
  $diecon = 20;
  $diecon_desc = "Pastoral, Low Hills, Rich Soil";
}
elsif ($diecon eq "15 : Average Ground, Farmland, Forest") {
  $diecon = 15;
  $diecon_desc = "Average Ground, Farmland, Forest";
}
elsif ($diecon eq "13 : Pastoral, Medium Hills, Forestation") {
  $diecon = 13;
  $diecon_desc = "Pastoral, Medium Hills, Forestation";
}
elsif ($diecon eq "12 : Marshy Land, Flat Country, Densely Wooded") {
  $diecon = 12;
  $diecon_desc = "Marshy Land, Flat Country, Densely Wooded";
}
elsif ($diecon eq "11 : Rocky Soil, Steep Hills, Mountainous") {
  $diecon = 11;
  $diecon_desc = "Rocky Soil, Steep Hills, Mountainous";
}
elsif ($diecon eq "10 : Sandy, Dry, Flat, Coastal") {
  $diecon = 10;
  $diecon_desc = "Sandy, Dry, Flat, Coastal";
}
elsif ($diecon eq "5 : Industrial Areas, Residential Areas") {
  $diecon = 5;
  $diecon_desc = "Industrial Areas, Cities";
}
elsif ($diecon eq "4 : Poor Ground") {
  $diecon = 4;
  $diecon_desc = "Poor Ground";
}
elsif ($diecon eq "3 : Heavy Industrial Areas, Very Dry Ground") {
  $diecon = 3;
  $diecon_desc = "Heavy Industrial Areas";
}

if (!$diecon) {
  $diecon = 15;
  $diecon_desc = "Average Ground, Farmland, Forest";
}

$diecon = sprintf "%.1f", $diecon;

## Get Earth Conductivity
#
$earcon =~ tr/0-9//csd;

if ($earcon > 99 || $earcon < 0 || !$earcon) {
  $earcon = 5; # millisiemens per meter
}

$earcon = sprintf "%.3f", $earcon / 1000; # millisiemens to siemens

## Antenna Polarization
#
if ($polar eq "Vertical") {
  $ant = 1; # Vertical
  $lidar_pol = "V";
}
elsif ($polar eq "Horizontal") {
  $ant = 0; # Horizontal
  $lidar_pol = "H";
}
else {
  $polar = "Vertical";
  $ant = 1;
  $lidar_pol = "V";
}

## Get Longley-Rice Confidence and Time
#
$sit  =~ tr/0-9//csd;
$time =~ tr/0-9//csd;

$sit  = 50 if !$sit  || $sit  < 1;
$sit  = 99 if $sit  > 99;
$time = 90 if !$time || $time < 1;
$time = 99 if $time > 99;

$si = sprintf "%.2f", $sit / 100;
$ti = sprintf "%.2f", $time / 100;

## Get Longley-Rice Climate
#
if ($climate eq "Equatorial") {
  $cli = 1;
}
elsif ($climate eq "Continental Subtropical") {
  $cli = 2;
}
elsif ($climate eq "Maritime Subtropical") {
  $cli = 3;
}
elsif ($climate eq "Desert") {
  $cli = 4;
}
elsif ($climate eq "Continental Temperate") {
  $cli = 5;
}
elsif ($climate eq "Maritime Temperate, Overland") {
  $cli = 6;
}
elsif ($climate eq "Maritime Temperate, Oversea") {
  $cli = 7;
}
else {
  $climate = "Continental Temperate";
  $cli = 5;
}

## Attempt to Get UTM Coordinates
#
if ($do_utm eq "yes") {
  # TX
  ($utm_zone_tx, $easting_tx, $northing_tx) = latlon_to_utm('WGS-84', $LAT1, $LON1_geo);
  $northing_tx = sprintf "%.3f", $northing_tx / 1000;
  $easting_tx  = sprintf "%.3f", $easting_tx / 1000;

  # RX
  ($utm_zone_rx, $easting_rx, $northing_rx) = latlon_to_utm('WGS-84', $LAT2, $LON2_geo);
  $northing_rx = sprintf "%.3f", $northing_rx / 1000;
  $easting_rx  = sprintf "%.3f", $easting_rx / 1000;
}
else {
  $utm_zone_tx = "N/A";
  $easting_tx  = "N/A";
  $northing_tx = "N/A";
  $utm_zone_rx = "N/A";
  $easting_rx  = "N/A";
  $northing_rx = "N/A";
}

print "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.01 Transitional//EN\">\n";
print "<html><head>\n";
print "<title>Microwave Radio Path Analysis Results</title>\n";
print "<meta http-equiv=\"Content-Type\" content=\"text/html; charset=utf-8\">\n";
print "<style>\n";
print "\@keyframes splatspin { to { transform: rotate(360deg); } }\n";
print ".splat-spinner { width: 36px; height: 36px; border: 4px solid #ccc; border-top-color: #3498DB; border-radius: 50%; animation: splatspin 0.9s linear infinite; margin: 0 auto 12px auto; }\n";
print "</style></head>\n";
print "<body bgcolor=\"#D3D3D3\" text=\"#000000\" link=\"blue\">\n";
print "<font face=\"Helvetica\">\n";
print "<div id=\"loading_box\" style=\"max-width:520px;margin:60px auto;padding:24px;background:#fff;border:3px solid #3498DB;text-align:center;box-shadow:0 4px 12px rgba(0,0,0,0.15);\">\n";
print "<div class=\"splat-spinner\"></div>\n";
print "<div style=\"font-size:20px;font-weight:bold;color:#222;margin-bottom:8px;\">Computing RF Path &amp; Topographical Maps...</div>\n";
print "<div id=\"status_msg\" style=\"font-size:14px;color:#555;\">Looking Up Site Location &amp; Elevation Data...</div>\n";
print "<div style=\"font-size:12px;color:#888;margin-top:10px;\">Please wait (typically 20&ndash;30 seconds; longer for High/Slow).</div>\n";
print "</div>\n";
print "<!-- " . (" " x 2048) . " -->\n";

## Attempt to Get the State from the TX LAT/LON
#
my %STATE_ABBR = (
  'Alabama' => 'AL', 'Alaska' => 'AK', 'Arizona' => 'AZ', 'Arkansas' => 'AR',
  'California' => 'CA', 'Colorado' => 'CO', 'Connecticut' => 'CT', 'Delaware' => 'DE',
  'District of Columbia' => 'DC', 'Florida' => 'FL', 'Georgia' => 'GA', 'Hawaii' => 'HI',
  'Idaho' => 'ID', 'Illinois' => 'IL', 'Indiana' => 'IN', 'Iowa' => 'IA',
  'Kansas' => 'KS', 'Kentucky' => 'KY', 'Louisiana' => 'LA', 'Maine' => 'ME',
  'Maryland' => 'MD', 'Massachusetts' => 'MA', 'Michigan' => 'MI', 'Minnesota' => 'MN',
  'Mississippi' => 'MS', 'Missouri' => 'MO', 'Montana' => 'MT', 'Nebraska' => 'NE',
  'Nevada' => 'NV', 'New Hampshire' => 'NH', 'New Jersey' => 'NJ', 'New Mexico' => 'NM',
  'New York' => 'NY', 'North Carolina' => 'NC', 'North Dakota' => 'ND', 'Ohio' => 'OH',
  'Oklahoma' => 'OK', 'Oregon' => 'OR', 'Pennsylvania' => 'PA', 'Rhode Island' => 'RI',
  'South Carolina' => 'SC', 'South Dakota' => 'SD', 'Tennessee' => 'TN', 'Texas' => 'TX',
  'Utah' => 'UT', 'Vermont' => 'VT', 'Virginia' => 'VA', 'Washington' => 'WA',
  'West Virginia' => 'WV', 'Wisconsin' => 'WI', 'Wyoming' => 'WY',
);

# Build a reverse lookup set of valid 2-letter codes: { AL => 1, AK => 1, ... }
my %VALID_STATE = map { $_ => 1 } values %STATE_ABBR;

my ($result_tx, $result_rx);
eval {
  my $geocoder = Geo::Coder::OSM->new(ua => LWP::UserAgent->new(timeout => 5, agent => 'GBPPR-PathAnalysis/3.10'));
  $result_tx = $geocoder->reverse_geocode(lat => $LAT1, lon => $LON1_geo);
  $result_rx = $geocoder->reverse_geocode(lat => $LAT2, lon => $LON2_geo);
};
warn "OSM reverse_geocode error: $@" if $@;

$country_tx //= "";
$country_rx //= "";

if ($result_tx) {
  $country_tx = $result_tx->{address}{country} // "";
  $state_tx   = $result_tx->{address}{state}   // "";
  $city_tx    = $result_tx->{address}{city}    // "";
  $county_tx  = $result_tx->{address}{county}  // "";
}
else {
  $geo //= "";
  $geo =~ tr/A-Z//csd;
  $state_tx   = $geo if $geo ne "";
  $country_tx = "United States" if $VALID_STATE{$geo};
}

if ($result_rx) {
  $country_rx = $result_rx->{address}{country} // "";
  $state_rx   = $result_rx->{address}{state}   // "";
  $city_rx    = $result_rx->{address}{city}    // "";
  $county_rx  = $result_rx->{address}{county}  // "";
}

$county_tx ||= "N/A";
$state_tx  ||= "N/A";
$city_tx   ||= $county_tx;

$county_rx ||= "N/A";
$state_rx  ||= "N/A";
$city_rx   ||= $county_rx;

$state_name_tx = $STATE_ABBR{$state_tx // ""} || ($VALID_STATE{$state_tx // ""} ? $state_tx : "NONE");

# eval { ... }; acts like try in other languages - any die inside it is caught and placed in $@ instead of crashing the CGI script.
# //= ("defined-or assignment") assigns a default only if the variable is undef (unlike ||=, which also overwrites 0 and "").
# map { $_ => 1 } values %STATE_ABBR creates a fast lookup hash in one line, replacing a 100-line if/elsif chain.

## City/County Data for SPLAT!
#
if ($country_tx eq "United States") {
  $cities   = $state_name_tx . ".dat";
  $counties = $state_name_tx . ".co.dat";
}

## Generate Config Files for SPLAT!
#
open(TX, ">", "tx.qth") or die "Can't open tx.qth: $!\n" ;
  print TX "$tx_name\n";
  print TX "$LAT1\n";
  print TX "$LON1\n";
  print TX "$tx_ant_ht_ft\n";
close TX;

open(RX, ">", "rx.qth") or die "Can't open rx.qth: $!\n";
  print RX "$rx_name\n";
  print RX "$LAT2\n";
  print RX "$LON2\n";
  print RX "$rx_ant_ht_ft\n";
close RX;

if ($do_div eq "yes") {
  $rx_div_name = $rx_name . "-DIV";
  open(RX, ">", "rx-div.qth") or die "Can't open rx-div.qth: $!\n";
    print RX "$rx_div_name\n";
    print RX "$LAT2\n";
    print RX "$LON2\n";
    print RX "$div_ant_ht_ft\n";
  close RX;
}

open(LR, ">", "tx.lrp") or die "Can't open tx.lrp: $!\n";
  print LR "$diecon\n";  # Earth Dielectric Constant (Relative permittivity) - 15.000
  print LR "$earcon\n";  # Earth Conductivity (Siemens per meter) - 0.005
  print LR "$nunits\n";  # Atmospheric Bending Constant (N-units) - 301.000
  print LR "$frq_mhz\n"; # # Frequency in MHz (20 MHz to 20 GHz)
  print LR "$cli\n";     # Radio Climate (5 = Continental Temperate)
  print LR "$ant\n";     # Polarization (0 = Horizontal, 1 = Vertical)
  print LR "$si\n";      # Fraction of situations (50% of locations)
  print LR "$ti\n";      # Fraction of time (90% of the time)
  print LR "0\n";        # Effective Radiated Power (ERP) in Watts (optional)
close LR;

# Use TX Longley-Rice parameters for RX also
open(LR, ">", "rx.lrp") or die "Can't open rx.lrp: $!\n";
  print LR "$diecon\n";  # Earth Dielectric Constant (Relative permittivity) - 15.000
  print LR "$earcon\n";  # Earth Conductivity (Siemens per meter) - 0.005
  print LR "$nunits\n";  # Atmospheric Bending Constant (N-units) - 301.000
  print LR "$frq_mhz\n"; # # Frequency in MHz (20 MHz to 20 GHz)
  print LR "$cli\n";     # Radio Climate (5 = Continental Temperate)
  print LR "$ant\n";     # Polarization (0 = Horizontal, 1 = Vertical)
  print LR "$si\n";      # Fraction of situations (50% of locations)
  print LR "$ti\n";      # Fraction of time (90% of the time)
  print LR "0\n";        # Effective Radiated Power (ERP) in Watts (optional)
close LR;

print "<script>document.getElementById('status_msg').textContent='Running SPLAT! Terrain Profile Analysis...';</script>";

# Run SPLAT!
#
if ($country_tx eq "United States") {
  if ($quality eq "Low / Fast") {

    $qual = "SRTMv3 3 Arc-Second Resolution (Standard)";
    $file1 = sprintf "%s/%.f:%.f:%.f:%.f.sdf", $splatdir, $LAT1_D, ($LAT1_D + 1), $LON1_D, ($LON1_D + 1);
    $file2 = sprintf "%s/%.f_%.f_%.f_%.f.sdf", $splatdir, $LAT2_D, ($LAT2_D + 1), $LON2_D, ($LON2_D + 1);

    if (!-f $file1) {
	  #print "<p><font color=red><b>Elevation Data Unavailable for: $file1 </b></font></p>\n";
    }
    if (!-f $file2) {
      print "<p><font color=red><b>Elevation Data Unavailable for: $file2 </b></font></p>\n";
    }

	if ($do_div eq "yes") {
	  # Diversity: TX -> RX Primary Path

	  for my $name ($cities, $counties) {
		# Check for valid $cities, $counties filenames/directories.
		die "Invalid boundary filename" unless defined $name && $name =~ /\A[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\z/;
      }

	  run_command(
	    $splat,
        "-t", "tx.qth",
        "-r", "rx.qth",
        "-p", "pro1",
        "-e", "ElevPro1",
        "-gc", $gc_ft,
        "-H", "PathProfile1",
        "-l", "PathLoss1",
        "-m", $k,
        "-f", $frq_mhz,
        "-fz", $fres,
        "-sc",
        "-png",
        "-itwom",
        "-gpsav",
        "-imperial",
        "-kml",
        "-d", $splatdir,
        "-s", "$splatdir/$cities",
        "-b", "$splatdir/$counties"
      );

	  rename("profile.gp", "profile1.gp");
      rename("reference.gp", "reference1.gp");
      rename("fresnel.gp", "fresnel1.gp");
      rename("fresnel_pt_6.gp", "fresnel_pt_61.gp");
	  rename("curvature.gp", "curvature1.gp");
      rename("elevation-profile.gp", "elevation-profile1.gp");
      rename("elevation-reference.gp", "elevation-reference1.gp");
	  rename("elevation-clutter.gp", "elevation-clutter1.gp") if -f "elevation-clutter.gp";
      
	  # Diversity: TX -> RX Diversity Path
	  run_command(
        $splat,
        "-t", "tx.qth",
	    "-r", "rx-div.qth",
	    "-p", "pro1-div",
	    "-e", "ElevPro1-div",
	    "-gc", $gc_ft,
	   	"-H", "PathProfile1-div",
	    "-l", "PathLoss1-div",
	    "-m", $k,
	    "-f", $frq_mhz,
		"-fz", $fres,
	    "-sc", 
		"-png",
	    "-itwom",
	    "-gpsav",
	    "-imperial",
	    "-d", $splatdir,
	    "-s", "$splatdir/$cities",
	    "-b", "$splatdir/$counties"
      );

      rename("profile.gp", "profile1-div.gp");
      rename("reference.gp", "reference1-div.gp");
      rename("fresnel.gp", "fresnel1-div.gp");
      rename("fresnel_pt_6.gp", "fresnel_pt_61-div.gp");
      rename("curvature.gp", "curvature1-div.gp");
      rename("elevation-profile.gp", "elevation-profile1-div.gp");
      rename("elevation-reference.gp", "elevation-reference1-div.gp");
      rename("elevation-clutter.gp", "elevation-clutter1-div.gp") if -f "elevation-clutter.gp";

	  # Diversity: RX Diversity Path -> TX
      run_command(
        $splat,
	   	"-t", "rx-div.qth",
	    "-r", "tx.qth",
	    "-p", "pro2-div",
	    "-e", "ElevPro2-div",
	    "-gc", $gc_ft,
	    "-H", "PathProfile2-div",
	    "-l", "PathLoss2-div",
	    "-m", $k,
	    "-f", $frq_mhz,
	    "-fz", $fres,
	    "-sc",
	   	"-png",
	    "-itwom",
	    "-gpsav", 
		"-imperial",
	   	"-d", $splatdir,
	    "-s", "$splatdir/$cities",
	    "-b", "$splatdir/$counties"
      );

      rename("profile.gp", "profile2-div.gp");
	  rename("reference.gp", "reference2-div.gp");
      rename("fresnel.gp", "fresnel2-div.gp");
      rename("fresnel_pt_6.gp", "fresnel_pt_62-div.gp");
	  rename("curvature.gp", "curvature2-div.gp");
      rename("elevation-profile.gp", "elevation-profile2-div.gp");
      rename("elevation-reference.gp", "elevation-reference2-div.gp");
      rename("elevation-clutter.gp", "elevation-clutter2-div.gp") if -f "elevation-clutter.gp";
     
	  # Diversity: RX Primary Path to TX - This is the one used for the Diversity TerrainProfile
	  run_command(
        $splat,
	    "-t", "rx.qth",
	    "-r", "tx.qth", 
		"-p", "pro2",
	    "-e", "ElevPro2",
	    "-gc", $gc_ft,
	    "-H", "PathProfile2",
	    "-l", "PathLoss2",
	    "-m", $k,
	    "-f", $frq_mhz,
	    "-fz", $fres,
	    "-sc", 
		"-png",
	    "-itwom",
	    "-gpsav",
	    "-imperial", 
		"-d", $splatdir,
	    "-s", "$splatdir/$cities",
	    "-b", "$splatdir/$counties"
      );
	}
    elsif ($do_div eq "no") {
	  # Non-Diversity: TX -> RX
      run_command(
        $splat,
	    "-t", "tx.qth",
	    "-r", "rx.qth",
	   	"-p", "pro1",
	    "-e", "ElevPro1",
	    "-gc", $gc_ft,
	    "-H", "PathProfile1",
	    "-l", "PathLoss1",
	    "-m", $k,
	    "-f", $frq_mhz,
	    "-fz", $fres,
	   	"-sc", 
		"-png", 
		"-itwom", 
		"-gpsav", 
		"-imperial", 
		"-kml",
	    "-d", $splatdir,
	    "-s", "$splatdir/$cities",
	   	"-b", "$splatdir/$counties"
      );

      rename("profile.gp", "profile1.gp");
      rename("reference.gp", "reference1.gp");
      rename("fresnel.gp", "fresnel1.gp");
      rename("fresnel_pt_6.gp", "fresnel_pt_61.gp");
      rename("curvature.gp", "curvature1.gp");
      rename("elevation-profile.gp", "elevation-profile1.gp");
      rename("elevation-reference.gp", "elevation-reference1.gp");
      rename("elevation-clutter.gp", "elevation-clutter1.gp") if -f "elevation-clutter.gp";

	  # Non-Diversity: RX -> TX - This is the one used for the Non-Diversity TerrainProfile
      run_command(
        $splat,
	    "-t", "rx.qth", 
		"-r", "tx.qth", 
		"-p", "pro2",
	    "-e", "ElevPro2",
	    "-gc", $gc_ft,
	    "-H", "PathProfile2",
	    "-l", "PathLoss2",
		"-m", $k,
	    "-f", $frq_mhz,
	    "-fz", $fres,
	   	"-sc", 
		"-png",
	    "-itwom", 
		"-gpsav", 
		"-imperial", 
		"-d", $splatdir,
	    "-s", "$splatdir/$cities",
	    "-b", "$splatdir/$counties"
      );
    }
  }
  elsif ($quality eq "High / Slow") {

    #$qual = "SRTMv3 1 Arc-Second Resolution (HD)";
	$qual = "ASTER Global Digital Elevation (HD)";
    $file1 = sprintf "%s/%.f:%.f:%.f:%.f-hd.sdf", $splatdirhd, $LAT1_D, ($LAT1_D + 1), $LON1_D, ($LON1_D + 1);
    $file2 = sprintf "%s/%.f_%.f_%.f_%.f-hd.sdf", $splatdirhd, $LAT2_D, ($LAT2_D + 1), $LON2_D, ($LON2_D + 1);

    if (!-f $file1) {
	  #print "<p><font color=red><b>HD Elevation Data Unavailable for: $file1 </b></font></p>\n";
    }
    if (!-f $file2) {
      print "<p><font color=red><b>HD Elevation Data Unavailable for: $file2 </b></font></p>\n";
    }

    for my $name ($cities, $counties) {
      # Check for valid $cities, $counties filenames/directories.
	  die "Invalid boundary filename" unless defined $name && $name =~ /\A[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\z/;
    }

    if ($do_div eq "no") {
	  # Non-Diversity: TX -> RX
	  run_command(
        $splat,
	   	"-hd",
	    "-t", "tx.qth",
	    "-r", "rx.qth",
	    "-p", "pro1",
	    "-e", "ElevPro1",
	    "-gc", $gc_ft,
	    "-H", "PathProfile1",
	    "-l", "PathLoss1",
	    "-m", $k,
	    "-f", $frq_mhz,
	    "-fz", $fres,
	    "-sc", 
		"-png", 
		"-itwom", 
		"-gpsav", 
		"-imperial", 
		"-kml", 
		"-d", $splatdirhd,
	    "-s", "$splatdir/$cities",
	    "-b", "$splatdir/$counties"
      );

      rename("profile.gp", "profile1.gp");
      rename("reference.gp", "reference1.gp");
      rename("fresnel.gp", "fresnel1.gp");
      rename("fresnel_pt_6.gp", "fresnel_pt_61.gp");
      rename("curvature.gp", "curvature1.gp");
      rename("elevation-profile.gp", "elevation-profile1.gp");
      rename("elevation-reference.gp", "elevation-reference1.gp");
      rename("elevation-clutter.gp", "elevation-clutter1.gp") if -f "elevation-clutter.gp";

	  # Non-Diversity: RX -> TX - This is the one used for the HD Non-Diversity TerrainProfile
	  run_command(
        $splat,
	   "-hd", 
	   "-t", "rx.qth", 
	   "-r", "tx.qth",
	   "-p", "pro2",
	   "-e", "ElevPro2",
	   "-gc", $gc_ft,
	   "-H", "PathProfile2",
	   "-l", "PathLoss2", 
	   "-m", $k,
	   "-f", $frq_mhz,
	   "-fz", $fres,
	   "-sc", 
	   "-png", 
	   "-itwom", 
	   "-gpsav", 
	   "-imperial", 
	   "-d", $splatdirhd, 
	   "-s", "$splatdir/$cities",
	   "-b", "$splatdir/$counties"
	 );
	}
	elsif($do_div eq "yes") {
	  # Diversity: TX -> RX Primary Path
	  run_command(
        $splat,
	   "-hd", 
	   "-t", "tx.qth",
	   "-r", "rx.qth", 
	   "-p", "pro1",
	   "-e", "ElevPro1",
	   "-gc", $gc_ft,
	   "-H", "PathProfile1",
	   "-l", "PathLoss1",
	   "-m", $k, 
	   "-f", $frq_mhz,
	   "-fz", $fres,
	   "-sc", 
	   "-png", 
	   "-itwom", 
	   "-gpsav", 
	   "-imperial",
	   "-kml", 
	   "-d", $splatdirhd,
	   "-s", "$splatdir/$cities",
	   "-b", "$splatdir/$counties"
      );

      rename("profile.gp", "profile1.gp");
      rename("reference.gp", "reference1.gp");
      rename("fresnel.gp", "fresnel1.gp");
      rename("fresnel_pt_6.gp", "fresnel_pt_61.gp");
      rename("curvature.gp", "curvature1.gp");
      rename("elevation-profile.gp", "elevation-profile1.gp");
      rename("elevation-reference.gp", "elevation-reference1.gp");
      rename("elevation-clutter.gp", "elevation-clutter1.gp") if -f "elevation-clutter.gp";

	  # Diversity: TX -> RX Diversity Path 
	  run_command(
        $splat,
	  	"-hd", 
		"-t", "tx.qth", 
		"-r", "rx-div.qth",
	    "-p", "pro1-div", 
		"-e", "ElevPro1-div", 
		"-gc", $gc_ft,
	    "-H", "PathProfile1-div",
	    "-l", "PathLoss1-div", 
		"-m", $k,
	    "-f", $frq_mhz,
	   	"-fz", $fres,
	   	"-sc",
	   	"-png", 
		"-itwom", 
		"-gpsav", 
		"-imperial",
	   	"-d", $splatdirhd, 
		"-s", "$splatdir/$cities", 
		"-b", "$splatdir/$counties"
      );

      rename("profile.gp", "profile1-div.gp");
      rename("reference.gp", "reference1-div.gp");
      rename("fresnel.gp", "fresnel1-div.gp");
      rename("fresnel_pt_6.gp", "fresnel_pt_61-div.gp");
      rename("curvature.gp", "curvature1-div.gp");
      rename("elevation-profile.gp", "elevation-profile1-div.gp");
      rename("elevation-reference.gp", "elevation-reference1-div.gp");
      rename("elevation-clutter.gp", "elevation-clutter1-div.gp") if -f "elevation-clutter.gp";

	  # Diversity: RX Diversity Path -> TX
	  run_command(
        $splat,
	   	"-hd", 
		"-t", "rx-div.qth",
	   	"-r", "tx.qth", 
		"-p", "pro2-div",
	   	"-e", "ElevPro2-div",
	   	"-gc", $gc_ft,
	    "-H", "PathProfile2-div",
	   	"-l", "PathLoss2-div",
	   	"-m", $k,
	   	"-f", $frq_mhz,
	   	"-fz", $fres,
	   	"-sc", 
		"-png", 
		"-itwom", 
		"-gpsav", 
		"-imperial", 
		"-d", $splatdirhd,
	    "-s", "$splatdir/$cities",
	   	"-b", "$splatdir/$counties"
      );

      rename("profile.gp", "profile2-div.gp");
      rename("reference.gp", "reference2-div.gp");
      rename("fresnel.gp", "fresnel2-div.gp");
      rename("fresnel_pt_6.gp", "fresnel_pt_62-div.gp");
      rename("curvature.gp", "curvature2-div.gp");
      rename("elevation-profile.gp", "elevation-profile2-div.gp");
      rename("elevation-reference.gp", "elevation-reference2-div.gp");
      rename("elevation-clutter.gp", "elevation-clutter2-div.gp") if -f "elevation-clutter.gp";
	  
	  # Diversity: RX Primary Path -> TX - This is the one used for the HD Diversity TerrainProfile
	  run_command(
        $splat,
	   	"-hd", 
		"-t", "rx.qth",
	   	"-r", "tx.qth", 
		"-p", "pro2", 
		"-e", "ElevPro2",
	   	"-gc", $gc_ft,
	   	"-H", "PathProfile2",
	   	"-l", "PathLoss2",
	   	"-m", $k,
	   	"-f", $frq_mhz,
	   	"-fz", $fres, 
		"-sc", 
		"-png", 
		"-itwom", 
		"-gpsav", 
		"-imperial", 
		"-d", $splatdirhd, 
		"-s", "$splatdir/$cities", 
		"-b", "$splatdir/$counties"
      );
	}
  }
}
else {
  # International
  $qual = "SRTMv3 3 Arc-Second Resolution (Standard)";

  if ($do_div eq "yes") {
	# Diversity: TX -> RX Primary Path
    run_command(
      $splat,
	  "-t", "tx.qth",
	  "-r", "rx.qth",
	  "-p", "pro1",
	  "-e", "ElevPro1",
	  "-gc", $gc_ft, 
	  "-H", "PathProfile1",
	  "-l", "PathLoss1",
	  "-m", $k,
	  "-f", $frq_mhz,
	  "-fz", $fres,
	  "-o", "TopoMap",
	  "-sc", 
	  "-png", 
	  "-itwom", 
	  "-imperial", 
	  "-gpsav", 
	  "-kml", 
	  "-d", $splatdir
    );

	rename("profile.gp", "profile1.gp");
    rename("reference.gp", "reference1.gp");
    rename("fresnel.gp", "fresnel1.gp");
    rename("fresnel_pt_6.gp", "fresnel_pt_61.gp");
    rename("curvature.gp", "curvature1.gp");
    rename("elevation-profile.gp", "elevation-profile1.gp");
    rename("elevation-reference.gp", "elevation-reference1.gp");
    rename("elevation-clutter.gp", "elevation-clutter1.gp") if -f "elevation-clutter.gp";
    
	# Diversity: TX -> RX Diversity Path
	run_command(
      $splat,
	 "-t", "tx.qth",
	 "-r", "rx-div.qth",
	 "-p", "pro1-div",
	 "-e", "ElevPro1-div",
	 "-gc", $gc_ft,
	 "-H", "PathProfile1-div",
	 "-l", "PathLoss1-div",
	 "-m", $k,
	 "-f", $frq_mhz, 
	 "-fz", $fres,
	 "-sc", 
	 "-png", 
	 "-itwom",
	 "-gpsav", 
	 "-imperial", 
	 "-d", $splatdir
    );

    rename("profile.gp", "profile1-div.gp");
    rename("reference.gp", "reference1-div.gp");
    rename("fresnel.gp", "fresnel1-div.gp");
    rename("fresnel_pt_6.gp", "fresnel_pt_61-div.gp");
    rename("curvature.gp", "curvature1-div.gp");
    rename("elevation-profile.gp", "elevation-profile1-div.gp");
    rename("elevation-reference.gp", "elevation-reference1-div.gp");
    rename("elevation-clutter.gp", "elevation-clutter1-div.gp") if -f "elevation-clutter.gp";

	# Diversity: RX Diversity Path -> TX
	run_command(
      $splat,
	  "-t", "rx-div.qth", 
	  "-r", "tx.qth",
	  "-p", "pro2-div", 
	  "-e", "ElevPro2-div", 
	  "-gc", $gc_ft,
	  "-H", "PathProfile2-div",
	  "-l", "PathLoss2-div",
	  "-m", $k,
	  "-f", $frq_mhz, 
	  "-fz", $fres, 
	  "-sc", 
	  "-png", 
	  "-itwom", 
	  "-gpsav", 
	  "-imperial", 
	  "-d", $splatdir
    );
	rename("profile.gp", "profile2-div.gp");
    rename("reference.gp", "reference2-div.gp");
    rename("fresnel.gp", "fresnel2-div.gp");
    rename("fresnel_pt_6.gp", "fresnel_pt_62-div.gp");
    rename("curvature.gp", "curvature2-div.gp");
    rename("elevation-profile.gp", "elevation-profile2-div.gp");
    rename("elevation-reference.gp", "elevation-reference2-div.gp");
    rename("elevation-clutter.gp", "elevation-clutter2-div.gp") if -f "elevation-clutter.gp";

	# Diversity: RX Primary Path -> TX
	run_command(
      $splat,
	  "-t", "rx.qth", 
	  "-r", "tx.qth", 
	  "-p", "pro2", 
	  "-e", "ElevPro2", 
	  "-gc", $gc_ft, 
	  "-H", "PathProfile2", 
	  "-l", "PathLoss2", 
	  "-m", $k,
	  "-f", $frq_mhz, 
	  "-fz", $fres, 
	  "-sc", 
	  "-png", 
	  "-itwom", 
	  "-imperial", 
	  "-gpsav", 
	  "-d", $splatdir
    );
  }
  elsif ($do_div eq "no") {
	# Non-Diversity: TX -> RX
	run_command(
      $splat, 
	  "-t", "tx.qth", 
	  "-r", "rx.qth", 
	  "-p", "pro1", 
	  "-e", "ElevPro1", 
	  "-gc", $gc_ft, 
	  "-H", "PathProfile1", 
	  "-l", "PathLoss1", 
	  "-m", $k, 
	  "-f", $frq_mhz, 
	  "-fz", $fres, 
	  "-o", "TopoMap", 
	  "-sc", 
	  "-png", 
	  "-itwom", 
	  "-imperial", 
	  "-gpsav", 
	  "-kml", 
	  "-d", $splatdir
     );

     rename("profile.gp", "profile1.gp");
     rename("reference.gp", "reference1.gp");
     rename("fresnel.gp", "fresnel1.gp");
     rename("fresnel_pt_6.gp", "fresnel_pt_61.gp");
     rename("curvature.gp", "curvature1.gp");
     rename("elevation-profile.gp", "elevation-profile1.gp");
     rename("elevation-reference.gp", "elevation-reference1.gp");
     rename("elevation-clutter.gp", "elevation-clutter1.gp") if -f "elevation-clutter.gp";

	# Non-Diversity; RX -> TX
	run_command(
      $splat,
	 "-t", "rx.qth", 
	 "-r", "tx.qth", 
	 "-p", "pro2", 
	 "-e", "ElevPro2", 
	 "-gc", $gc_ft, 
	 "-H", "PathProfile2", 
	 "-l", "PathLoss2", 
	 "-m", $k, 
	 "-f", $frq_mhz, 
	 "-fz", $fres, 
	 "-sc", 
	 "-png", 
	 "-itwom", 
	 "-imperial", 
	 "-gpsav", 
	 "-d", $splatdir
    );
  }
}

## Total Hack to Remove Antenna Heights from SPLAT! Terrain Profile Data
#
open(my $pin, "<", "profile.gp") or fail_html("Elevation Data or SPLAT! Path Profile Unavailable (profile.gp): $!");
chomp(my @raw_prof = grep { /\S/ } <$pin>);
close $pin;

($first_dist, $first_elev) = split('\t', $raw_prof[0]);
$new_elev = $first_elev - $tx_ant_ht_ft;
$tx_elv_ft = sprintf "%.2f", $new_elev;
$tx_elv_m  = sprintf "%.2f", $new_elev * 0.3048;

($last_dist, $last_elev) = split('\t', $raw_prof[-1]);
$new_elev = $last_elev - $rx_ant_ht_ft;
$rx_elv_ft = sprintf "%.2f", $new_elev;
$rx_elv_m  = sprintf "%.2f", $new_elev * 0.3048;

# Get antenna height above AMSL
$tx_ant_ht_ov_m  = sprintf "%.2f", $tx_elv_m + $tx_ant_ht_m;
$rx_ant_ht_ov_m  = sprintf "%.2f", $rx_elv_m + $rx_ant_ht_m;
$tx_ant_ht_ov_ft = sprintf "%.2f", $tx_elv_ft + $tx_ant_ht_ft;
$rx_ant_ht_ov_ft = sprintf "%.2f", $rx_elv_ft + $rx_ant_ht_ft;

open(my $pout, ">", "profile2.gp") or die "Can't open profile2.gp: $!\n";
print $pout "$first_dist\t$tx_elv_ft\n";
for my $idx (1 .. $#raw_prof - 1) {
  print $pout "$raw_prof[$idx]\n";
  ($x, $y) = split(/\s+/, $raw_prof[$idx]);
  push(@DIST, $x);
  push(@ELEV, $y);
}
print $pout "$last_dist\t$rx_elv_ft\n" if @raw_prof > 1;
close $pout;

use List::Util qw(min max);
$max_dist = @DIST ? max(@DIST) : $dist_mi;
$min_elev = @ELEV ? min(@ELEV) : $tx_elv_ft;
$max_elev = @ELEV ? max(@ELEV) : $tx_elv_ft;

$count = 0;
$ee = 0;
foreach $e (@ELEV) {
  $ee += $e;
  $count++;
}

$avg_ht_ft   = sprintf "%.2f", ($count > 0 ? ($ee / $count) : $tx_elv_ft);
$avg_ht_m    = sprintf "%.2f", $avg_ht_ft * 0.3048;

$min_elev_ft = sprintf "%.2f", $min_elev;
$min_elev_m  = sprintf "%.2f", $min_elev * 0.3048;
$max_elev_ft = sprintf "%.2f", $max_elev;
$max_elev_m  = sprintf "%.2f", $max_elev * 0.3048;

## Earth Bulge
#
if ($k_str eq "Infinity") {
  $bulge_ft = sprintf "%.2f", 0;
  $bulge_m  = sprintf "%.2f", 0;
}
else {
  $bulge    = ($dist_mi / 2) * ($dist_mi / 2) / (1.5 * $k);
  $bulge_ft = sprintf "%.2f", $bulge;
  $bulge_m  = sprintf "%.2f", $bulge_ft * 0.3048;
}

## Maximum Fresnel Zone Radius
#
$max_fres_m  = sprintf "%.2f", (17.34 * sqrt($dist_km / (4 * $frq_ghz)));
$max_fres_ft = sprintf "%.2f", (17.34 * sqrt($dist_km / (4 * $frq_ghz))) / 0.3048;

## Obstruction Arrows on Terrain Graph (Only First 5) 
# 
$obs_count = 5;

open(F, "<", "$rx_name-to-$tx_name.txt") or fail_html("Elevation Data or SPLAT! Path Profile Unavailable ($rx_name-to-$tx_name.txt): $!");
while (<F>) {
  chomp;
  if ($obs_count > 0) {
    if (/OBS:/) {
      ($z, $y, $x, $w, $v) = split '>';
      $w =~ tr/0-9.//csd;
      push (@OBS, $w);
      $obs_count--;
    }
  }
}
close F;

$obs1 = shift @OBS;
$obs2 = shift @OBS;
$obs3 = shift @OBS;
$obs4 = shift @OBS;
$obs5 = shift @OBS;

## Get ITWOM Path Loss Value - Primary
#
$itm = sprintf "%.2f", 0;

open(F, "<", "$rx_name-to-$tx_name.txt") or die "Can't open file $rx_name-to-$tx_name.txt: $!\n";
  while (<F>) {
    chomp;
    if (/ITWOM Version/) {
      ($z, $y, $x, $w, $v) = split '>';
      $w =~ tr/0-9.//csd;
      $itm = sprintf "%.2f", $w;
    }
  }
close F;

## Get ITWOM Path Loss Value - Diversity
#
if ($do_div eq "yes") {
  $div_itm = sprintf "%.2f", 0;
  open(F, "<", "$rx_div_name-to-$tx_name.txt") or die "Can't open file $rx_div_name-to-$tx_name.txt: $!\n";
    while (<F>) {
      chomp;
      if (/ITWOM Version/) {
        ($z, $y, $x, $w, $v) = split '>';
        $w =~ tr/0-9.//csd;
        $div_itm = sprintf "%.2f", $w;
      }
    }
  close F;
}
elsif ($do_div eq "no") {
  $div_itm      = sprintf "%.2f", 0;
  $div_itm_rain = sprintf "%.2f", 0;
}

print "<script>document.getElementById('status_msg').textContent='Rendering Path Loss, Directional & Line-of-Sight Maps...';</script>\n";

## Generate ITWOM Path Loss, Line-of-Sight, Topo Map, and AI Report in Background
#
$pathdist = sprintf "%.f", ($max_dist + 10);
my @bg_jobs;

if ($country_tx eq "United States") {
  my $hd_flag = ($quality eq "High / Slow") ? "-hd " : "";
  my $s_dir   = ($quality eq "High / Slow") ? $splatdirhd : $splatdir;

  push @bg_jobs, sub { run_splat_topo("${hd_flag}-t tx.qth -L $tx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -o LossMap1 -sc -png -imperial -itwom -d $s_dir", "$tx_name Omnidirectional ITWOM Path Loss"); };

  push @bg_jobs, sub { render_topo_path_map("TopoMap.png", $LAT1, $LON1_geo, $LAT2, $LON2_geo, $tx_name, $rx_name, "$tx_name to $rx_name (Distance: $dist_mi mi)"); };
  push @bg_jobs, sub { run_splat_topo("${hd_flag}-t rx.qth -L $rx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -o LossMap2 -sc -png -imperial -itwom -d $s_dir", "$rx_name Omnidirectional ITWOM Path Loss"); };
  push @bg_jobs, sub { run_splat_topo("${hd_flag}-t tx.qth rx.qth -c $tx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -o LOSMap -sc -png -imperial -d $s_dir", "Line-of-Sight ($tx_name / $rx_name)"); };

  if ($do_div eq "yes") {
    push @bg_jobs, sub { run_splat_topo("${hd_flag}-t rx-div.qth -L $rx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -o LossMap-div -sc -png -imperial -itwom -d $s_dir", "$rx_div_name Omnidirectional ITWOM Path Loss"); };
    push @bg_jobs, sub { run_splat_topo("${hd_flag}-t tx.qth rx-div.qth -c $tx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -o LOSMap-div -sc -png -imperial -d $s_dir", "Line-of-Sight ($tx_name / $rx_div_name)"); };
  }
}
else {
  push @bg_jobs, sub { system("$splat -t tx.qth -L $tx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -o LossMap1 -sc -png -imperial -itwom -d $splatdir >/dev/null 2>&1"); };
  push @bg_jobs, sub { system("$splat -t rx.qth -L $rx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -o LossMap2 -sc -png -imperial -itwom -d $splatdir >/dev/null 2>&1"); };
  push @bg_jobs, sub { system("$splat -t tx.qth rx.qth -c $tx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -o LOSMap -sc -png -imperial -d $splatdir >/dev/null 2>&1"); };

  if ($do_div eq "yes") {
    push @bg_jobs, sub { system("$splat -t rx-div.qth -L $rx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -o LossMap-div -sc -png -imperial -itwom -d $splatdir >/dev/null 2>&1"); };
    push @bg_jobs, sub { system("$splat -t tx.qth rx-div.qth -c $tx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -o LOSMap-div -sc -png -imperial -d $splatdir >/dev/null 2>&1"); };
  }
}

if ($do_ai eq "yes") {
  push @bg_jobs, sub {
	open(STDOUT, ">", "/dev/null");
    open(STDERR, ">&STDOUT");
    run_command("/usr/local/bin/rf_link_report.pl",
      "--lat1", $LAT1, "--lon1", $LON1_geo, "--h1", $tx_ant_ht_m, "--name1", $tx_name,
      "--lat2", $LAT2, "--lon2", $LON2_geo, "--h2", $rx_ant_ht_m, "--name2", $rx_name,
      "--freq", $frq_ghz, "--k", $k_dec, "--map", "sat", "--clutter", "auto",
      "--out", "rf_report_topo.jpg");
    };
}

my @bg_pids;
for my $job (@bg_jobs) {
  my $pid = fork();
  if (defined $pid && $pid == 0) { $job->(); _exit(0); }
  elsif (!defined $pid) { $job->(); }
  else { push @bg_pids, $pid; }
}

## Approx. Antenna 3 dB Beamwidth

#
$tx_ant_bw = sprintf "%.2f", 164 * sqrt(1 / (10 ** ($tx_ant_gain_dbi / 10)));
$rx_ant_bw = sprintf "%.2f", 164 * sqrt(1 / (10 ** ($rx_ant_gain_dbi / 10)));

## Calculate Azimuths
#
$lat1_az = deg2rad($LAT1);
$lon1_az = deg2rad($LON1 * -1);
$lat2_az = deg2rad($LAT2);
$lon2_az = deg2rad($LON2 * -1);

if (abs($LAT1 - $LAT2) < 1e-9 && abs($LON1 - $LON2) < 1e-9) {
  $AZSP = "0.00";
  $AZLP = "180.00";
}
else {
  $cosd = sin($lat2_az) * sin($lat1_az) + cos($lat1_az) * cos($lat2_az) * cos($lon1_az - $lon2_az);
  $cosd = 1  if $cosd > 1;
  $cosd = -1 if $cosd < -1;
  $daz  = rad2deg(acos $cosd);
  $cosb = (sin($lat2_az) - sin($lat1_az) * cos(deg2rad($daz))) / (cos($lat1_az) * sin(deg2rad($daz)));

  if    ($cosb >  0.999999) { $AZ = 0; }
  elsif ($cosb < -0.999999) { $AZ = 180; }
  else                      { $AZ = rad2deg(acos $cosb); }

  my $cosb_lp = (sin($lat1_az) - sin($lat2_az) * cos(deg2rad($daz))) / (cos($lat2_az) * sin(deg2rad($daz)));
  my $AZ_LP;
  if    ($cosb_lp >  0.999999) { $AZ_LP = 0; }
  elsif ($cosb_lp < -0.999999) { $AZ_LP = 180; }
  else                         { $AZ_LP = rad2deg(acos $cosb_lp); }

  $AZSP = (sin($lon2_az - $lon1_az) >= 0) ? $AZ    : (360 - $AZ);
  $AZLP = (sin($lon1_az - $lon2_az) >= 0) ? $AZ_LP : (360 - $AZ_LP);
}

$AZSP = sprintf "%.2f", $AZSP; # TX to RX - TN
$AZLP = sprintf "%.2f", $AZLP; # RX to TX - TN


## Calculate Magnetic Declination
#
# Magnetic declination calculation based on WMM2025 Earth Magnet Model.
# See: https://www.ngdc.noaa.gov/geomag/WMM/DoDWMM.shtml
#      https://perlmonks.org/?node_id=1191907
#
# magnetic_declination($lon, $lat, $hgt, $yr)
# $lon: degrees longitude (east is positive)
# $lat: degrees latitude (north is positive)
# $hgt: elevation from sea level in meters, default=0
# $yr: year, default=2025
# Returns magnetic declination for the given location in degrees.
# In array context, also returns magnetic inclination (dip).

BEGIN {
my @WMM2025 = (
  [],
  [ [-29351.8,       0.0,       12.0,        0.0],
    [ -1410.8,    4545.4,        9.7,      -21.5] ],
  [ [ -2556.6,       0.0,      -11.6,        0.0],
    [  2951.1,   -3133.6,       -5.2,      -27.7],
    [  1649.3,    -815.1,       -8.0,      -12.1] ],
  [ [  1361.0,       0.0,       -1.3,        0.0],
    [ -2404.1,     -56.6,       -4.2,        4.0],
    [  1243.8,     237.5,        0.4,       -0.3],
    [   453.6,    -549.5,      -15.6,       -4.1] ],
  [ [   895.0,       0.0,       -1.6,        0.0],
    [   799.5,     278.6,       -2.4,       -1.1],
    [    55.7,    -133.9,       -6.0,        4.1],
    [  -281.1,     212.0,        5.6,        1.6],
    [    12.1,    -375.6,       -7.0,       -4.4] ],
  [ [  -233.2,       0.0,        0.6,        0.0],
    [   368.9,      45.4,        1.4,       -0.5],
    [   187.2,     220.2,        0.0,        2.2],
    [  -138.7,    -122.9,        0.6,        0.4],
    [  -142.0,      43.0,        2.2,        1.7],
    [    20.9,     106.1,        0.9,        1.9] ],
  [ [    64.4,       0.0,       -0.2,        0.0],
    [    63.8,     -18.4,       -0.4,        0.3],
    [    76.9,      16.8,        0.9,       -1.6],
    [  -115.7,      48.8,        1.2,       -0.4],
    [   -40.9,     -59.8,       -0.9,        0.9],
    [    14.9,      10.9,        0.3,        0.7],
    [   -60.7,      72.7,        0.9,        0.9] ],
  [ [    79.5,       0.0,        0.0,        0.0],
    [   -77.0,     -48.9,       -0.1,        0.6],
    [    -8.8,     -14.4,       -0.1,        0.5],
    [    59.3,      -1.0,        0.5,       -0.8],
    [    15.8,      23.4,       -0.1,        0.0],
    [     2.5,      -7.4,       -0.8,       -1.0],
    [   -11.1,     -25.1,       -0.8,        0.6],
    [    14.2,      -2.3,        0.8,       -0.2] ],
  [ [    23.2,       0.0,       -0.1,        0.0],
    [    10.8,       7.1,        0.2,       -0.2],
    [   -17.5,     -12.6,        0.0,        0.5],
    [     2.0,      11.4,        0.5,       -0.4],
    [   -21.7,      -9.7,       -0.1,        0.4],
    [    16.9,      12.7,        0.3,       -0.5],
    [    15.0,       0.7,        0.2,       -0.6],
    [   -16.8,      -5.2,        0.0,        0.3],
    [     0.9,       3.9,        0.2,        0.2] ],
  [ [     4.6,       0.0,        0.0,        0.0],
    [     7.8,     -24.8,       -0.1,       -0.3],
    [     3.0,      12.2,        0.1,        0.3],
    [    -0.2,       8.3,        0.3,       -0.3],
    [    -2.5,      -3.3,       -0.3,        0.3],
    [   -13.1,      -5.2,        0.0,        0.2],
    [     2.4,       7.2,        0.3,       -0.1],
    [     8.6,      -0.6,       -0.1,       -0.2],
    [    -8.7,       0.8,        0.1,        0.4],
    [   -12.9,      10.0,       -0.1,        0.1] ],
  [ [    -1.3,       0.0,        0.1,        0.0],
    [    -6.4,       3.3,        0.0,        0.0],
    [     0.2,       0.0,        0.1,        0.0],
    [     2.0,       2.4,        0.1,       -0.2],
    [    -1.0,       5.3,        0.0,        0.1],
    [    -0.6,      -9.1,       -0.3,       -0.1],
    [    -0.9,       0.4,        0.0,        0.1],
    [     1.5,      -4.2,       -0.1,        0.0],
    [     0.9,      -3.8,       -0.1,       -0.1],
    [    -2.7,       0.9,        0.0,        0.2],
    [    -3.9,      -9.1,        0.0,        0.0] ],
  [ [     2.9,       0.0,        0.0,        0.0],
    [    -1.5,       0.0,        0.0,        0.0],
    [    -2.5,       2.9,        0.0,        0.1],
    [     2.4,      -0.6,        0.0,        0.0],
    [    -0.6,       0.2,        0.0,        0.1],
    [    -0.1,       0.5,       -0.1,        0.0],
    [    -0.6,      -0.3,        0.0,        0.0],
    [    -0.1,      -1.2,        0.0,        0.1],
    [     1.1,      -1.7,       -0.1,        0.0],
    [    -1.0,      -2.9,       -0.1,        0.0],
    [    -0.2,      -1.8,       -0.1,        0.0],
    [     2.6,      -2.3,       -0.1,        0.0] ],
  [ [    -2.0,       0.0,        0.0,        0.0],
    [    -0.2,      -1.3,        0.0,        0.0],
    [     0.3,       0.7,        0.0,        0.0],
    [     1.2,       1.0,        0.0,       -0.1],
    [    -1.3,      -1.4,        0.0,        0.1],
    [     0.6,       0.0,        0.0,        0.0],
    [     0.6,       0.6,        0.1,        0.0],
    [     0.5,      -0.1,        0.0,        0.0],
    [    -0.1,       0.8,        0.0,        0.0],
    [    -0.4,       0.1,        0.0,        0.0],
    [    -0.2,      -1.0,       -0.1,        0.0],
    [    -1.3,       0.1,        0.0,        0.0],
    [    -0.7,       0.2,       -0.1,       -0.1] ],
);

my $DEG2RAD = atan2(1,1)/45;

sub magnetic_declination {
  my ($lon, $lat, $hgt, $yr) = @_;
  $lon *= $DEG2RAD;
  $lat *= $DEG2RAD;
  $hgt //= 0;
  $yr  //= 2025;
  warn "Model is valid only from 2025 to 2030" if $yr < 2025 || $yr > 2030;

  my ($geo_r, $geo_lat) = do { # geocentric coordinates
    my $A  = 6378137; # reference ellipsoid semimajor axis
    my $f  = 1 / 298.257223563; # flattening
    my $e2 = $f * (2 - $f); # eccentricity
    my $Rc = $A / sqrt(1 - $e2 * sin($lat) ** 2); # radius of curvature
    my $p  = ($Rc + $hgt) * cos($lat); # radius in x-y plane
    my $z  = ($Rc * (1 - $e2) + $hgt) * sin($lat);
    (sqrt($p * $p + $z * $z), atan2($z, $p))
  };
  my $s = sin($geo_lat);
  my $c = cos($geo_lat);

  # Associated Legendre polynomials (P) and derivatives (dP)
  my @P = ([1],[$s, $c]);
  my @dP = ([0],[$c, -$s]);
  for my $n (2 .. $#WMM2025) {
    my $k = 2 * $n-1;
    for my $m (0 .. $n-2) {
      my $k1 = $k / ($n - $m);
      my $k2 = ($n + $m - 1) / ($n - $m);
      $P[$n][$m] = $k1 * $s * $P[$n-1][$m] - $k2 * $P[$n-2][$m];
      $dP[$n][$m] = $k1 * ($s * $dP[$n-1][$m] + $c * $P[$n-1][$m]) - $k2 * $dP[$n-2][$m];
    }
    my $y = $k * $P[$n-1][$n-1];
    my $dy = $k * $dP[$n-1][$n-1];
    $P[$n][$n-1] = $s * $y;
    $dP[$n][$n-1] = $s * $dy + $c * $y;
    $P[$n][$n] = $c * $y;
    $dP[$n][$n] = $c * $dy - $s * $y;
  }

  # Schmidt quasi-normalization
  for my $n (1 .. $#WMM2025) {
    my $f = sqrt(2);
    for my $m (1 .. $n) {
      $f /= sqrt(($n - $m + 1) * ($n + $m));
      $P[$n][$m] *= $f;
      $dP[$n][$m] *= $f;
    }
  }

  my $X = 0; # magnetic field north component in nT
  my $Y = 0; # east component
  my $Z = 0; # vertical component
  my $t = $yr - 2025;
  my $r = 6371200 / $geo_r; # radius relative to geomagnetic reference
  my $R = $r * $r;
  my @c = map cos($_ * $lon), 0 .. $#WMM2025;
  my @s = map sin($_ * $lon), 0 .. $#WMM2025;

  for my $n (1 .. $#WMM2025) {
    my $x = my $y = my $z = 0;
    for my $m (0 .. $n) {
      my $row = $WMM2025[$n][$m];
      my $g = $row->[0] + $t * $row->[2];
      my $h = $row->[1] + $t * $row->[3];
      $x += ($g * $c[$m] + $h * $s[$m]) * $dP[$n][$m];
      $y += ($g * $s[$m] - $h * $c[$m]) * $P[$n][$m] * $m;
      $z += ($g * $c[$m] + $h * $s[$m]) * $P[$n][$m];
    }
    $R *= $r;
    $X -= $x * $R;
    $Y += $y * $R;
    $Z -= $z * $R * ($n + 1);
  }
  $Y /= $c;
  $c = cos($geo_lat - $lat); # transform back to geodetic coords
  $s = sin($geo_lat - $lat);
  ($X, $Z) = ($X * $c - $Z * $s, $X * $s + $Z * $c);

  my $decl = atan2($Y, $X) / $DEG2RAD;
  return($decl);
}}

   my $gm_now   = Time::Piece::gmtime();
   $day_of_year = $gm_now->yday + 1;
   $dec_date    = sprintf "%.2f", $year + ($day_of_year / ($gm_now->is_leap_year ? 366 : 365));

  # TX Site
  $magdec_tx = sprintf "%.2f", magnetic_declination($LON1_geo, $LAT1, $tx_elv_m, $dec_date);

  if ($magdec_tx < 0) {
    $magdir_tx = "West";
	$AZSP_MN = sprintf "%.2f", $AZSP + abs($magdec_tx);
	
	if ($AZSP_MN >= 360) {
	  $AZSP_MN = sprintf "%.2f", $AZSP_MN - 360;
	}
  }
  else {
    $magdir_tx = "East";
	$AZSP_MN = sprintf "%.2f", $AZSP - abs($magdec_tx);

    if ($AZSP_MN < 0) {
      $AZSP_MN = sprintf "%.2f", $AZSP_MN + 360;
    }
  }

  $magdec_tx = abs($magdec_tx);

  # RX Site
  $magdec_rx = sprintf "%.2f", magnetic_declination($LON2_geo, $LAT2, $rx_elv_m, $dec_date);

  if ($magdec_rx < 0) {
    $magdir_rx = "West";
    $AZLP_MN = sprintf "%.2f", $AZLP + abs($magdec_rx);

    if ($AZLP_MN >= 360) {
      $AZLP_MN = sprintf "%.2f", $AZLP_MN - 360;
    }
  }
  else {
    $magdir_rx = "East";
	$AZLP_MN = sprintf "%.2f", $AZLP - abs($magdec_rx);

	if ($AZLP_MN < 0) {
      $AZLP_MN = sprintf "%.2f", $AZLP_MN + 360;
    }
  }

  $magdec_rx = abs($magdec_rx);

if ($do_lidar eq "yes" && $country_tx eq "United States" && (!defined $lidar_max_mi || $lidar_max_mi == 0 || $dist_mi <= $lidar_max_mi) && -x $lidar_python && -f $lidar_script) {
  my $lidar_job = sub {
    #my $l_res  = ($dist_mi <= 15) ? 4.0 : 8.0;
	my $l_res = ($dist_mi < 5) ? 2.0 : ($dist_mi <= 15) ? 4.0 : 8.0;
    my $l_step = ($dist_mi <= 15) ? 10  : (($dist_mi <= 40) ? 20  : 35);
    my $k_arg  = ($k_str eq "Infinity") ? 0 : $k_dec;
    open(STDOUT, ">", "lidar.log");
    open(STDERR, ">&STDOUT");
    system(
      $lidar_python, $lidar_script,
      "--lat1", $LAT1, "--lon1", $LON1_geo,
      "--lat2", $LAT2, "--lon2", $LON2_geo,
      "--tx-name", $tx_name, "--rx-name", $rx_name,
      "--h1", $tx_ant_ht_ft, "--h2", $rx_ant_ht_ft,
      "--freq", $frq_ghz, "--k", $k_arg,
      "--az-tx", $AZSP, "--az-rx", $AZLP,
      "--az-mn-tx", $AZSP_MN, "--az-mn-rx", $AZLP_MN,
      "--width", $lidar_width, "--res", $l_res, "--step", $l_step,
      "--cache", $lidar_cache,
	  "--pol", $lidar_pol,
      "--out", "lidar_profile.tsv",
      "--plot", "--out-plot", "LiDARProfile1.png"
    );
  };
  my $lidar_pid = fork();
  if (defined $lidar_pid && $lidar_pid == 0) { $lidar_job->(); _exit(0); }
  elsif (!defined $lidar_pid) { $lidar_job->(); }
  else { push @bg_pids, $lidar_pid; }
}

# Calculate and Plot HAAT
# 
if ($country_tx eq "United States") {
  for my $hjob (
    sub { render_haat_topo_map("HAATMap_tx.png", $tx_name, $LAT1, $LON1_geo, "$tx_name-site_report.txt", $AZSP, $AZSP_MN, $rx_name, $tx_elv_ft, $tx_ant_ht_ft, $tx_ant_ht_ov_ft); },
    sub { render_haat_topo_map("HAATMap_rx.png", $rx_name, $LAT2, $LON2_geo, "$rx_name-site_report.txt", $AZLP, $AZLP_MN, $tx_name, $rx_elv_ft, $rx_ant_ht_ft, $rx_ant_ht_ov_ft); },
  ) {
    my $hpid = fork();
    if (defined $hpid && $hpid == 0) {
      open(STDOUT, ">", "/dev/null");
      open(STDERR, ">&STDOUT");
      $hjob->();
      _exit(0);
    }
    elsif (!defined $hpid) { $hjob->(); }
    else { push @bg_pids, $hpid; }
  }
}

## Misc Stuff I Forgot
#
if ($do_div eq "no") {
  $div_rx_ant_ht_ov_ft = "Not Applicable";
  $div_rx_ant_ht_ov_m =  "N/A";
  }
elsif ($do_div eq "yes") {
  $div_rx_ant_ht_ov_ft = sprintf "%.2f", $rx_elv_ft + $div_ant_ht_ft;
  $div_rx_ant_ht_ov_m = sprintf "%.2f", $rx_elv_m + $div_ant_ht_m;
}

## Calculate Antenna Tilt
#
#$TR = sprintf "%.2f", (180 / pi) * ((($rx_ant_ht_ov_ft - $tx_ant_ht_ov_ft) / (5280 * $dist_mi)) - ($dist_mi / (7920 * $k)));
#$RT = sprintf "%.2f", (180 / pi) * ((($tx_ant_ht_ov_ft - $rx_ant_ht_ov_ft) / (5280 * $dist_mi)) - ($dist_mi / (7920 * $k)));

my $curv_deg = ($k_str eq "Infinity") ? 0 : rad2deg($dist_mi / (7920 * $k));
my $tr_deg   = rad2deg(atan(($rx_ant_ht_ov_ft - $tx_ant_ht_ov_ft) / (5280 * $dist_mi))) - $curv_deg;
my $rt_deg   = rad2deg(atan(($tx_ant_ht_ov_ft - $rx_ant_ht_ov_ft) / (5280 * $dist_mi))) - $curv_deg;
$tilt        = -$tr_deg;

if ($do_div eq "no") {
  $tilt_rtd = sprintf "%.2f", 0;
}
elsif ($do_div eq "yes") {
  $tilt_div = rad2deg(atan(($tx_ant_ht_ov_ft - $div_rx_ant_ht_ov_ft) / (5280 * $dist_mi))) - $curv_deg;
  $tilt_rtd = sprintf "%+.2f", $tilt_div;
}

$tilt_tr = sprintf "%+.2f", $tr_deg;
$tilt_rt = sprintf "%+.2f", $rt_deg;

my $abs_tilt_rad = deg2rad(abs($tilt));
my $half_bw_rad  = deg2rad($tx_ant_bw) / 2;
my $tan_in       = (($abs_tilt_rad + $half_bw_rad) < (pi / 2)) ? tan($abs_tilt_rad + $half_bw_rad) : 0;
my $tan_out      = tan($abs_tilt_rad - $half_bw_rad);

$inner    = ($tan_in > 0) ? ($tx_ant_ht_ft / $tan_in) / 5280 : 0;
$inner_mi = ($inner > 0) ? sprintf("%.2f", $inner) : "Error";
$inner_km = ($inner > 0) ? sprintf("%.2f", $inner * 1.609344) : "Error";

if (abs($tilt) < 1e-6 || $tan_out <= 0 || ($abs_tilt_rad - $half_bw_rad) >= (pi / 2)) {
  $outer_mi = "Horizon";
  $outer_km = "Horizon";
}
else {
  $outer    = ($tx_ant_ht_ft / $tan_out) / 5280;
  $outer_mi = sprintf "%.2f", $outer;
  $outer_km = sprintf "%.2f", $outer * 1.609344;
  if ($outer <= 0 || $outer > $dist_mi) {
    $outer_mi = "Horizon";
    $outer_km = "Horizon";
  }
}

## Plot Fancy Terrain Profile: TX to RX

#
open(F1, "<", "profile2.gp") or die "Can't open file profile2.gp: $!\n";          # Ground elevation used for SPLAT! analysis
open(F2, ">", "profile-k.gp") or die "Can't open file profile-k.gp: $!\n";        # Ground elevation without K-factor
open(F3, ">", "profile-terr.gp") or die "Can't open file profile-terr.gp: $!\n";  # Ground elevation with K-factor
  while (<F1>) {
    chomp;
    ($dist, $elev) = split(/\t/);
    $d1 = $dist_mi - $dist;
    $d2 = ($dist_mi + $dist) - $dist_mi;
    $ht =  ($d1 * $d2) / (1.5 * $k);
	$new = sprintf "%.6f", $elev - $ht; # Subtract Earth K-factor from terrain data
    print F2 "$dist\t$new\n";
	print F3 "$dist\t$elev\n";
}
close F1;
close F2;
close F3;

if ($do_div eq "yes") {
  open(F1, "<", "reference2-div.gp") or die "Can't open file reference2-div.gp: $!\n";
    while (<F1>) {
    chomp(@REFDIV = <F1>);
  }
  close F1;

  foreach (@REFDIV) {
    ($dist, $elev) = split;
    push(@REFDIV_DIST, $dist);
    push(@REFDIV_ELEV, $elev);
  }

  $size = (@REFDIV_DIST);
  $count = 1;

  open(F2, ">", "fresnel-div-nth.gp");
    while ($count < $size) {
      $dist = shift(@REFDIV_DIST);
      $elev = shift(@REFDIV_ELEV);
      $d1 = $dist;
      $d2 = $dist_mi - $d1;
      $fn = sprintf "%.6f", 72.05 * ($fres/100) * sqrt(($d1 * $d2) / ($frq_ghz * $dist_mi));
      $new = sprintf "%.6f", $elev - abs($fn);
      print F2 "$d1\t$new\n";
      $count++;                                                                                                                                                                     
    }
  close F2;
}

## Generate cosine-spaced Fresnel curves (lower and upper boundaries)
#
open(my $fs1, ">", "fresnel_smooth.gp") or die "Can't open fresnel_smooth.gp: $!\n";
open(my $fsn, ">", "fresnel_nth_smooth.gp") or die "Can't open fresnel_nth_smooth.gp: $!\n";
my $f_pts = 400;
my $max_fres_top = 0;
for my $idx (0 .. $f_pts) {
  my $t    = ($idx / $f_pts) * 3.14159265358979;
  my $d1   = ($dist_mi / 2.0) * (1.0 - cos($t));
  my $d2   = $dist_mi - $d1;
  my $ref  = $tx_ant_ht_ov_ft + ($rx_ant_ht_ov_ft - $tx_ant_ht_ov_ft) * ($d1 / $dist_mi);
  my $r1   = 72.05 * sqrt(($d1 * $d2) / ($frq_ghz * $dist_mi));
  my $rn   = $r1 * ($fres / 100.0);
  my $top1 = $ref + $r1;
  my $topn = $ref + $rn;
  $max_fres_top = $top1 if $top1 > $max_fres_top;
  $max_fres_top = $topn if $topn > $max_fres_top;
  printf $fs1 "%.6f\t%.6f\t%.6f\n", $d1, ($ref - $r1), $top1;
  printf $fsn "%.6f\t%.6f\t%.6f\n", $d1, ($ref - $rn), $topn;
}
close $fs1;
close $fsn;

## Worst-case 1st Fresnel zone clearance along terrain profile
my ($min_fres_pct, $min_fres_mi) = (9999, 0);
if (open(my $pfh, "<", "profile2.gp")) {
  while (<$pfh>) {
    chomp;
    my ($d1, $elev) = split;
    next unless defined $d1 && defined $elev;
    my $d2 = $dist_mi - $d1;
    next if $d1 <= 0.05 || $d2 <= 0.05;
    my $ref = $tx_ant_ht_ov_ft + ($rx_ant_ht_ov_ft - $tx_ant_ht_ov_ft) * ($d1 / $dist_mi);
    my $r1  = 72.05 * sqrt(($d1 * $d2) / ($frq_ghz * $dist_mi));
    next unless $r1 > 0;
    my $eff_elev = $elev + ($clutter == 1 ? $gc_ft : 0);
    my $pct = (($ref - $eff_elev) / $r1) * 100.0;
    if ($pct < $min_fres_pct) {
      $min_fres_pct = $pct;
      $min_fres_mi  = $d1;
    }
  }
  close $pfh;
}
my $min_fres_str   = ($min_fres_pct < 9999) ? sprintf("%.1f%%", $min_fres_pct) : "N/A";
my $min_fres_at    = ($min_fres_pct < 9999) ? sprintf("%.2f mi", $min_fres_mi) : "N/A";
my $min_fres_color = ($min_fres_pct >= 60) ? "green" : "red";
my $min_fres_stat  = ($min_fres_pct >= 60) ? "Pass (&ge; 60%)" : "Obstructed (&lt; 60%)";
my ($min_lulc_str, $min_lulc_at, $min_lulc_color) = ("N/A", "", "blue");

# Reverse RX -> TX Plots
#
#if ($do_div eq "yes") {
#  render_path_profile("PathProfile1-div.png", "profile1-div.gp", "reference1-div.gp", "curvature1-div.gp", "elevation-clutter1-div.gp", $rx_div_name, $tx_name, $AZLP);
#}
#else {
#  render_path_profile("PathProfile1.png", "profile1.gp", "reference1.gp", "curvature1.gp", "elevation-clutter1.gp", $rx_name, $tx_name, $AZLP)
#}

## Plot Terrain Profile
#
open(F, ">", "splat2.gp") or die "Can't open splat2.gp: $!\n";
  print F "set encoding utf8\n";
  print F "set term pngcairo enhanced size 2000,1600\n";
  print F "set clip\n";
  print F "set tics scale 2, 1\n";
  print F "set mytics 10\n";
  print F "set mxtics 20\n";
  print F "set tics out\n";
  print F "set border 7\n";
  #print F "set label 3 '\\U+1F6F8'\n"; # ufo
  print F "set label 3 at screen 0.015, screen 0.97 font ',30'\n";
  print F "set key below enhanced font \"Helvetica,18\"\n";
  print F "set grid back xtics ytics mxtics mytics\n";
  print F "set xtics\n";
  print F "set ytics nomirror\n";

  if ($tx_ant_ht_ov_ft > $rx_ant_ht_ov_ft) {
    $ymax = $tx_ant_ht_ov_ft + $div_ft;
  }
  else {
    $ymax = $rx_ant_ht_ov_ft + $div_ft + 5;
  } 
 
  if ($max_elev_ft > $ymax) {
    $ymax = $max_elev_ft;
  }
  if ($max_fres_top > $ymax) {
    $ymax = $max_fres_top;
  }

  print F "set yrange [($min_elev - 15) to ($ymax + 20)]\n";
  print F "set xrange [0.0 to $dist_mi]\n";
  print F "set samples 500\n";

  (my $safe_tx = $tx_name) =~ s/([\\{}_^@&~"])/\\$1/g;
  (my $safe_rx = $rx_name) =~ s/([\\{}_^@&~"])/\\$1/g;

  print F qq{set title "{/:Bold Path Profile Between $safe_tx and $safe_rx}\\n{/:Bold $qual }" font "Helvetica,30"\n};

  print F "set xlabel \"Distance Between {/:Bold $tx_name } and {/:Bold $rx_name } ($dist_mi miles)\\n\" font \"Helvetica,22\"\n";
  print F "set x2label \"{/:Bold Frequency: } $frq_mhz MHz\t\t{/:Bold Azimuth: } $AZSP\\U+00B0 TN / $AZSP_MN\\U+00B0 MN  ($AZLP\\U+00B0 TN / $AZLP_MN\\U+00B0 MN)\" font \"Helvetica,20\" tc rgb \"blue\"\n";
  print F "set ylabel \"Elevation - Above Mean Sea Level (feet)\" font \"Helvetica,22\"\n";
  print F "set y2label \"Estimated Path Loss (dB)\" font \"Helvetica,22\" textcolor rgb \"dark-grey\"\n";
  print F "set y2tics textcolor rgb \"dark-grey\"\n";
  print F "set arrow from 0,$tx_elv_ft to 0,$tx_ant_ht_ov_ft front head size screen 0.008,45.0,30.0 filled lw 3\n";
  print F "set arrow from $dist_mi,$rx_elv_ft to $dist_mi,$rx_ant_ht_ov_ft front head size screen 0.008,45.0,30.0 filled lw 3\n";

  if ($do_div eq "yes") {
	my $a = $rx_ant_ht_ov_ft + $div_ft;
    print F "set arrow from $dist_mi,$rx_ant_ht_ov_ft to $dist_mi,$a front head size screen 0.008,40.0,30.0 filled lw 3\n";
	print F "set label \"Div. $a     \\n\\n\" right front at $dist_mi,$a tc rgb \"gray60\"\n";
  }

  if ($obs1) {
    print F "set arrow from $obs1,$min_elev to $obs1,$avg_ht_ft lw 2\n";
  }
  if ($obs2) {
    print F "set arrow from $obs2,$min_elev to $obs2,$avg_ht_ft lw 2\n";
  }
  if ($obs3) {
    print F "set arrow from $obs3,$min_elev to $obs3,$avg_ht_ft lw 2\n";
  }
  if ($obs4) {
    print F "set arrow from $obs4,$min_elev to $obs4,$avg_ht_ft lw 2\n";
  }
  if ($obs5) {
    print F "set arrow from $obs5,$min_elev to $obs5,$avg_ht_ft lw 2\n";
  }

  print F "set label \"     $tx_ant_ht_ov_ft\" left front at 0,$tx_ant_ht_ov_ft tc rgb \"gray60\"\n";
  print F "set label \"Pri. $rx_ant_ht_ov_ft     \" right front at $dist_mi,$rx_ant_ht_ov_ft tc rgb \"gray60\"\n";
  print F "set label '{/:Bold Lat: } $LAT1_D\\U+00B0 $LAT1_M\\U+0027 $LAT1_S\" $LAT1_gnu' left at 0,graph 1.08 tc rgb \"blue\"\n";
  print F "set label '{/:Bold Lon: } $LON1_D\\U+00B0 $LON1_M\\U+0027 $LON1_S\" $LON1_gnu' left at 0,graph 1.06 tc rgb \"blue\"\n";
  print F "set label '{/:Bold Gnd Elv: } $tx_elv_ft ft' left at 0,graph 1.04 tc rgb \"blue\"\n";
  print F "set label '{/:Bold Ant Hgt: } $tx_ant_ht_ft ft' left at 0,graph 1.02 tc rgb \"blue\"\n";
  print F "set label '{/:Bold Lat: } $LAT2_D\\U+00B0 $LAT2_M\\U+0027 $LAT2_S\" $LAT2_gnu' right at $dist_mi,graph 1.08 tc rgb \"blue\"\n";
  print F "set label '{/:Bold Lon: } $LON2_D\\U+00B0 $LON2_M\\U+0027 $LON2_S\" $LON2_gnu' right at $dist_mi,graph 1.06 tc rgb \"blue\"\n";
  print F "set label '{/:Bold Gnd Elv: } $rx_elv_ft ft' right at $dist_mi,graph 1.04 tc rgb \"blue\"\n";
  print F "set label '{/:Bold Ant Hgt: } $rx_ant_ht_ft ft' right at $dist_mi,graph 1.02 tc rgb \"blue\"\n";
  print F "set timestamp '%d-%b-%Y %H:%M CST' bottom font \"Helvetica\"\n";
  print F "set output \"TerrainProfile1.png\"\n";
  print F "set style fill transparent solid 0.8 border -1\n";

  if ($clutter == 1) {
    # Do clutter
	if ($do_div eq "yes") {
      # Do clutter and diversity antenna
      print F "plot \"profile-terr.gp\" title \"$k_str Earth Terrain Profile\" with filledcurves above fc \"grey80\", "
	        . "\"profile-k.gp\" title \"1/1 Earth Terrain Profile\" with filledcurves above fc \"#8B5A2B\", "
			. "\"reference.gp\" title \"Pri. Reference Path\" with lines lt 1 lw 2.2 linecolor rgb \"blue\", "
			. "\"fresnel_smooth.gp\" using 1:2 title \"Pri. First Fresnel Zone\" with lines lt 1 lw 1.2 linecolor rgb \"green\", "
			. "\"fresnel_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"green\", "
			. "\"fresnel_nth_smooth.gp\" using 1:2:3 title \"Pri. $fres% First Fresnel Zone\" with filledcurves fs transparent solid 0.15 noborder lc rgb \"red\", "
			. "\"fresnel_nth_smooth.gp\" using 1:2 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", "
			. "\"fresnel_nth_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", "
			. "\"clutter.gp\" title \"$gc_ft ft Additional Ground Clutter\" with lines lt 1 lw 2 linecolor rgb 'black' dashtype 3, "
			. "\"reference2-div.gp\" title \"Div. Reference Path\" with line lt 1 lw 2.2 linecolor rgb \"blue\" dashtype 5, "
			. "\"path-loss.gp\" title 'Pri. Path Loss' axes x1y2 with lines lw 1 linecolor rgb \"dark-grey\" dashtype 7\n";
    }
	elsif ($do_div eq "no") {
	  # Do clutter, no diversity antenna
	  print F "plot \"profile-terr.gp\" title \"$k_str Earth Terrain Profile\" with filledcurves above fc \"grey80\", "
	        . "\"profile-k.gp\" title \"1/1 Earth Terrain Profile\" with filledcurves above fc \"#8B5A2B\", "
			. "\"reference.gp\" title \"Reference Path\" with lines lt 1 lw 2.2 linecolor rgb \"blue\", "
			. "\"fresnel_smooth.gp\" using 1:2 title \"First Fresnel Zone\" with lines lt 1 lw 1.2 linecolor rgb \"green\", "
			. "\"fresnel_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"green\", "
			. "\"fresnel_nth_smooth.gp\" using 1:2:3 title \"$fres% First Fresnel Zone\" with filledcurves fs transparent solid 0.15 noborder lc rgb \"red\", "
			. "\"fresnel_nth_smooth.gp\" using 1:2 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", "
			. "\"fresnel_nth_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", "
			. "\"clutter.gp\" title \"$gc_ft ft Additional Ground Clutter\" with lines lt 1 lw 2 linecolor rgb 'black' dashtype 3, "
			. "\"path-loss.gp\" title 'Path Loss' axes x1y2 with lines lw 1 linecolor rgb \"dark-grey\" dashtype 7\n";
	}
  }
  elsif ($clutter == 0) {
    # No clutter
    if ($do_div eq "yes") {
	  # No clutter, but with diversity antenna
      print F "plot \"profile-terr.gp\" title \"$k_str Earth Terrain Profile\" with filledcurves above fc \"grey80\", "
	        . "\"profile-k.gp\" title \"1/1 Earth Terrain Profile\" with filledcurves above fc \"#8B5A2B\", "
			. "\"reference.gp\" title \"Pri. Reference Path\" with lines lt 1 lw 2.2 linecolor rgb \"blue\", "
			. "\"fresnel_smooth.gp\" using 1:2 title \"Pri. First Fresnel Zone\" with lines lt 1 lw 1.2 linecolor rgb \"green\", "
			. "\"fresnel_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"green\", "
			. "\"fresnel_nth_smooth.gp\" using 1:2:3 title \"Pri. $fres% First Fresnel Zone\" with filledcurves fs transparent solid 0.15 noborder lc rgb \"red\", "
			. "\"fresnel_nth_smooth.gp\" using 1:2 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", "
			. "\"fresnel_nth_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", "
			. "\"reference2-div.gp\" title \"Div. Reference Path\" with lines lt 1 lw 2.2 linecolor rgb \"blue\" dashtype 5, "
			. "\"fresnel-div-nth.gp\" smooth csplines title \"Div. $fres% First Fresnel Zone\" lt 1 lw 1 linecolor rgb \"red\" dashtype 5, "
			. "\"path-loss.gp\" title 'Pri. Path Loss' axes x1y2 with lines lw 1 linecolor rgb \"dark-grey\" dashtype 7\n";
     }
	 elsif ($do_div eq "no") {
	  # No clutter, no diversity antenna
	  print F "plot \"profile-terr.gp\" title \"$k_str Earth Terrain Profile\" with filledcurves above fc \"grey80\", "
	        . "\"profile-k.gp\" title \"1/1 Earth Terrain Profile\" with filledcurves above fc \"#8B5A2B\", "
			. "\"reference.gp\" title \"Reference Path\" with lines lt 1 lw 2.2 linecolor rgb \"blue\", "
			. "\"fresnel_smooth.gp\" using 1:2 title \"First Fresnel Zone\" with lines lt 1 lw 1.2 linecolor rgb \"green\", "
			. "\"fresnel_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"green\", "
			. "\"fresnel_nth_smooth.gp\" using 1:2:3 title \"$fres% First Fresnel Zone\" with filledcurves fs transparent solid 0.15 noborder lc rgb \"red\", "
			. "\"fresnel_nth_smooth.gp\" using 1:2 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", "
			. "\"fresnel_nth_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", "
			. "\"path-loss.gp\" title 'Path Loss' axes x1y2 with lines lw 1 linecolor rgb \"dark-grey\" dashtype 7\n";
     }
  }
close F;

$ENV{'LC_ALL'} = 'en_US.UTF-8';
$ENV{'LANG'}   = 'en_US.UTF-8';
system($gnuplot, "splat2.gp");

## Climate & Terrain Factors
#
# check4 = Would You Like to Calculate the Vigants-Barnett Climate Factor?

## Calculate Terrain Roughness Factor
#
# Open raw terrain elevation profile which doesn't have K-factor correction

open(TER, "<", "profile-k.gp") or die "Can't open file profile-k.gp: $!\n";
while (<TER>) {
  chomp;
  (undef, $ter_elev) = split;
  push(@ELEV_ARRAY, $ter_elev);
}
close TER;

# Remove end point data
$i = 0;
while ($i < 5) {
  $tmp = shift(@ELEV_ARRAY);
  $tmp = pop(@ELEV_ARRAY);
  $i++;
}

$ter_size = scalar(@ELEV_ARRAY);

if (!$ter_size) {
  $ter_size = 10; # Divide-by-zero catch
}

$ter_count = $ter_size;
$Eds = 0;
$Esq = 0;

while($ter_count > 0) {
  $elev = shift(@ELEV_ARRAY);
  $Eds  = $Eds + $elev;
  $Esq  = $Esq + ($elev ** 2);
  $ter_count--;
}

$ter_w = sqrt(abs(($Esq / $ter_size) - (($Eds / $ter_size) ** 2)));

# Calculated terrain roughness factor
$rough_calc_ft = sprintf "%.1f", $ter_w;
$rough_calc_m  = sprintf "%.1f", $ter_w * 0.3048;

# User supplied terrain roughness factor
$rough =~ tr/0-9.//csd;
$check4 = (defined $check4 && $check4 eq "yes") ? "yes" : "no";
$rough_val = (defined $rough_val && $rough_val eq "meters") ? "meters" : "feet";

if ($check4 eq "yes") {
  if ($rough_val eq "meters") {
    $rough_m = sprintf "%.1f", $rough;
    $rough_ft = sprintf "%.1f", $rough * 3.2808399;
  }
  elsif ($rough_val eq "feet") {
    $rough_m = sprintf "%.1f", $rough * 0.3048;
    $rough_ft = sprintf "%.1f", $rough;
  }

  # Vigants-Barnett only uses 20-140 ft
  if ($rough_ft < 20) {
    $rough_ft = sprintf "%.1f", 20;
    $rough_m = sprintf "%.1f", 20 * 0.3048;
  }

  if ($rough_ft > 140) {
    $rough_ft = sprintf "%.1f", 140;
    $rough_m = sprintf "%.1f", 140 * 0.3048;
  }
}

if ($check4 eq "yes") {
  if ($rough_hum eq "Coastal, Very Humid Areas") {
    $cli_vig = sprintf "%.2f", 2.0 * (($rough_ft / 50) ** -1.3);
	$cli_val = "Calculated";
  }
  elsif ($rough_hum eq "Non-Coastal, Humid Areas") {
	$cli_vig = sprintf "%.2f", 1.4 * (($rough_ft / 50) ** -1.3);
	$cli_val = "Calculated";
  }
  elsif ($rough_hum eq "Average or Temperate Areas") {
    $cli_vig = sprintf "%.2f", 1.0 * (($rough_ft / 50) ** -1.3);
    $cli_val = "Calculated"
  }
  elsif ($rough_hum eq "Dry Areas") {
    $cli_vig = sprintf "%.2f", 0.5 * (($rough_ft / 50) ** -1.3);
    $cli_val = "Calculated"
  }
  else {
    $rough_hum = "Average or Temperate Areas";
    $cli_vig = sprintf "%.2f", 1.0 * (($rough_ft / 50) ** -1.3);
    $cli_val = "Calculated";
  }

  $cli_vig_calc = $cli_vig;
  $vig_val = "N/A";
}
elsif ($check4 eq "no") {
  $rough_ft = sprintf "%.1f", 50;
  $rough_m = sprintf "%.1f", 50 * 0.3048;
  $cli_vig_calc = sprintf "%.2f", 1.0 * (($rough_calc_ft / 50) ** -1.3);
  $rough_hum = "Average or Temperate Areas";

  if ($vigants eq "6.00 : Very smooth terrain, over water or flat desert, coastal") {
    $cli_vig = sprintf "%.2f", 6.00;
    ($null, $vig_val) = split ':', $vigants;
    $vig_val = substr ($vig_val, 1, ((length $vig_val) - 1));
	$cli_val = "Supplied";
  }
  elsif ($vigants eq "4.00 : Very smooth terrain, over water or flat desert, non-coastal") {
    $cli_vig = sprintf "%.2f", 4.00;
   ($null, $vig_val) = split ':', $vigants;
   $vig_val = substr ($vig_val, 1, ((length $vig_val) - 1));
   $cli_val = "Supplied";
  }
  elsif ($vigants eq "2.00 : Great Lakes area") {
    $cli_vig = sprintf "%.2f", 2.00;
   ($null, $vig_val) = split ':', $vigants;
   $vig_val = substr ($vig_val, 1, ((length $vig_val) - 1));
   $cli_val = "Supplied";
  }
  elsif ($vigants eq "1.00 : Average terrain, with some roughness") {
    $cli_vig = sprintf "%.2f", 1.00;
    ($null, $vig_val) = split ':', $vigants;
    $vig_val = substr ($vig_val, 1, ((length $vig_val) - 1));
	$cli_val = "Supplied";
  }
  elsif ($vigants eq "0.50 : Dry desert climate") {
    $cli_vig = sprintf "%.2f", 0.50;
    ($null, $vig_val) = split ':', $vigants;
    $vig_val = substr ($vig_val, 1, ((length $vig_val) - 1));
	$cli_val = "Supplied";
  }
  elsif ($vigants eq "0.25 : Mountainous, very rough, very dry but non-reflective") {
    $cli_vig = sprintf "%.2f", 0.25;
    ($null, $vig_val) = split ':', $vigants;
    $vig_val = substr ($vig_val, 1, ((length $vig_val) - 1));
	$cli_val = "Supplied";
  }
  else {
    $cli_vig = sprintf "%.2f", 1.00;
    $vig_val = "Average terrain, with some roughness";
    $cli_val = "Supplied";
  }
}

## Distance to Radio Horizon
#
if ($k_str eq "Infinity") {
  $tx_rad_hor_mi = (sqrt(2 * 20925721.784777 * 1 * $tx_ant_ht_ft)) / 5280;
  $rx_rad_hor_mi = (sqrt(2 * 20925721.784777 * 1 * $rx_ant_ht_ft)) / 5280;
  $tx_rad_hor_km = sprintf "%.2f", $tx_rad_hor_mi * 1.609344; # distance (km) to radio horizon
  $rx_rad_hor_km = sprintf "%.2f", $rx_rad_hor_mi * 1.609344; # distance (km) to radio horizon
  $tx_rad_hor_mi = sprintf "%.2f", $tx_rad_hor_mi;
  $rx_rad_hor_mi = sprintf "%.2f", $rx_rad_hor_mi;
}
else {
  $tx_rad_hor_mi = (sqrt(2 * 20925721.784777 * $k * $tx_ant_ht_ft)) / 5280;
  $rx_rad_hor_mi = (sqrt(2 * 20925721.784777 * $k * $rx_ant_ht_ft)) / 5280;
  $tx_rad_hor_km = sprintf "%.2f", $tx_rad_hor_mi * 1.609344; # distance (km) to radio horizon
  $rx_rad_hor_km = sprintf "%.2f", $rx_rad_hor_mi * 1.609344; # distance (km) to radio horizon
  $tx_rad_hor_mi = sprintf "%.2f", $tx_rad_hor_mi;
  $rx_rad_hor_mi = sprintf "%.2f", $rx_rad_hor_mi;
}

## Maximum Communication Distance
#
$distance_max_km = sprintf "%.2f", $tx_rad_hor_km + $rx_rad_hor_km;
$distance_max_mi = sprintf "%.2f", $tx_rad_hor_mi + $rx_rad_hor_mi;

$tx_ant_ht_ov_ft = sprintf "%.2f", $tx_ant_ht_ft + $tx_elv_ft;
$tx_ant_ht_ov_m  = sprintf "%.2f", $tx_ant_ht_m + $tx_elv_m;
$rx_ant_ht_ov_ft = sprintf "%.2f", $rx_ant_ht_ft + $rx_elv_ft;
$rx_ant_ht_ov_m  = sprintf "%.2f", $rx_ant_ht_m + $rx_elv_m;

## Cable Loss per Meter
#
sub Cable {
  undef $loss_per_foot; undef $loss_per_meter; undef $cab_desc1; undef $cab_desc2;

  if ($val eq "Times Microwave LMR-200") {
	if ($frq_mhz <= 8000) {
      $loss_per_foot = ((0.320900 * sqrt $frq_mhz) + (0.000330 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/LMR-200.pdf\" target=\"_blank\">Times Microwave LMR-200</a><br>3/16\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Times Microwave LMR-200<br>3/16\" Flexible, Foam Dielectric";
	}
	else {
	  $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-200.pdf\" target=\"_blank\">Times Microwave LMR-200</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Times Microwave LMR-200<br>Exceeds Frequency Limit";
	}
  }
  elsif ($val eq "Times Microwave LMR-240") {
    if ($frq_mhz <= 8000) {
      $loss_per_foot = ((0.242080 * sqrt $frq_mhz) + (0.000330 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/LMR-240.pdf\" target=\"_blank\">Times Microwave LMR-240</a><br>1/4\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Times Microwave LMR-240<br>1/4\" Flexible, Foam Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/LMR-240.pdf\" target=\"_blank\">Times Microwave LMR-240</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Times Microwave LMR-240<br>Exceeds Frequency Limit";
	}
  }
  elsif ($val eq "Times Microwave LMR-400") {
    if ($frq_mhz <= 8000) {
      $loss_per_foot = ((0.122290 * sqrt $frq_mhz) + (0.000260 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-400.pdf\" target=\"_blank\">Times Microwave LMR-400</a><br>3/8\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Times Microwave LMR-400<br>3/8\" Flexible, Foam Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	 $cab_desc1 = "<a href=\"$pdfdir/LMR-400.pdf\" target=\"_blank\">Times Microwave LMR-400</a><br>Exceeds Frequency Limit";
     $cab_desc2 = "Times Microwave LMR-400<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Times Microwave LMR-400 UltraFlex") {
    if ($frq_mhz <= 6000) {
      $loss_per_foot = ((0.146748 * sqrt $frq_mhz) + (0.000312 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-400-UF.pdf\" target=\"_blank\">Times Microwave LMR-400 UltraFlex</a><br>3/8\" Strnd. Core, Foam Dielectric";
      $cab_desc2 = "Times Microwave LMR-400 UltraFlex<br>3/8\" Strnd. Core, Foam Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/LMR-400-UF.pdf\" target=\"_blank\">Times Microwave LMR-400 UltraFlex</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Times Microwave LMR-400 UltraFlex<br>Exceeds Frequency Limit";
	}
  }
  elsif ($val eq "Times Microwave LMR-500") {
	if ($frq_mhz <= 8000) {
      $loss_per_foot = ((0.096590 * sqrt $frq_mhz) + (0.000260 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-500.pdf\" target=\"_blank\">Times Microwave LMR-500</a><br>1/2\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Times Microwave LMR-500<br>1/2\" Flexible, Foam Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-500.pdf\" target=\"_blank\">Times Microwave LMR-500</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Times Microwave LMR-500<br>Exceeds Frequency Limit";
	}
  }
  elsif ($val eq "Times Microwave LMR-600") {
    if ($frq_mhz <= 8000) {
      $loss_per_foot = ((0.075550 * sqrt $frq_mhz) + (0.000260 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-600.pdf\" target=\"_blank\">Times Microwave LMR-600</a><br>1/2\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Times Microwave LMR-600<br>1/2\" Flexible, Foam Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/LMR-600.pdf\" target=\"_blank\">Times Microwave LMR-600</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Times Microwave LMR-600<br>Exceeds Frequency Limit";
	}
  }
  elsif ($val eq "Times Microwave LMR-900") {
    if ($frq_mhz <= 6000) {
      $loss_per_foot = ((0.051770 * sqrt $frq_mhz) + (0.000160 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-900.pdf\" target=\"_blank\">Times Microwave LMR-900</a><br>5/8\" Flexible, Foam Dielectric";
      $cab_desc2 = "Times Microwave LMR-900<br>5/8\" Flexible, Foam Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/LMR-900.pdf\" target=\"_blank\">Times Microwave LMR-900</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Times Microwave LMR-900<br>Exceeds Frequency Limit";
	}
  }
  elsif ($val eq "Times Microwave LMR-1200") {
    if ($frq_mhz <= 3000) {
      $loss_per_foot = ((0.037370 * sqrt $frq_mhz) + (0.000160 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-1200.pdf\" target=\"_blank\">Times Microwave LMR-1200</a><br>7/8\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Times Microwave LMR-1200<br>7/8\" Flexible, Foam Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-1200.pdf\" target=\"_blank\">Times Microwave LMR-1200</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Times Microwave LMR-1200<br>Exceeds Frequency Limit";
	}
  }
  elsif ($val eq "Times Microwave LMR-1700") {
    if ($frq_mhz <= 3000) {
      $loss_per_foot = ((0.026460 * sqrt $frq_mhz) + (0.000160 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-1700.pdf\" target=\"_blank\">Times Microwave LMR-1700</a><br>1-1/4\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Times Microwave LMR-1700<br>1-1/4\" Flexible, Foam Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LMR-1700.pdf\" target=\"_blank\">Times Microwave LMR-1700</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Times Microwave LMR-1700<br>Exceeds Frequency Limit";
	}
  }
  elsif ($val eq "Andrew HELIAX LDF1-50") {
    if ($frq_mhz <= 15800) {
      $loss_per_foot = ((0.119736 * sqrt $frq_mhz) + (0.000373 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/LDF1-50.pdf\" target=\"_blank\">Andrew HELIAX LDF1-50</a><br>1/4\" Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX LDF1-50<br>1/4\" Foam Dielectric";
    }
    else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
 	  $cab_desc1 = "<a href=\"$pdfdir/LDF1-50.pdf\" target=\"_blank\">Andrew HELIAX LDF1-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX LDF1-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX LDF2-50") {
	if ($frq_mhz <= 13000) {
	  $loss_per_foot = ((0.101001 * sqrt $frq_mhz) + (0.000327 * $frq_mhz)) / 100;
	  $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/LDF2-50.pdf\" target=\"_blank\">Andrew HELIAX LDF2-50</a><br>3/8\" Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX LDF2-50<br>3/8\" Foam Dielectric";
	}
    else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LDF2-50.pdf\" target=\"_blank\">Andrew HELIAX LDF2-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX LDF2-50<br>Exceeds Frequency Limit";
	}
  } 
  elsif ($val eq "Andrew HELIAX LDF4.5-50") {
    if ($frq_mhz <= 6100) {
	  $loss_per_foot = ((0.045231 * sqrt $frq_mhz) + (0.000209 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/LDF4.5-50.pdf\" target=\"_blank\">Andrew HELIAX LDF4.5-50</a><br>5/8\" Low-Density Foam";
	  $cab_desc2 = "Andrew HELIAX LDF4.5-50<br>5/8\" Low-Density Foam";
    }
	else {
	  $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LDF4.5-50.pdf\" target=\"_blank\">Andrew HELIAX LDF4.5-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX LDF4.5-50<br>Exceeds Frequency Limit";
    }
  } 
  elsif ($val eq "Andrew HELIAX LDF4-50A") {
	if ($frq_mhz <= 8800) {
      $loss_per_foot = ((0.064133 * sqrt $frq_mhz) + (0.000191 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LDF4-50A.pdf\" target=\"_blank\">Andrew HELIAX LDF4-50A</a><br>1/2\" Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX LDF4-50A<br>1/2\" Foam Dielectric";
	}
	else {
	  $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LDF4-50A.pdf\" target=\"_blank\">Andrew HELIAX LDF4-50A</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX LDF4-50A<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX LDF5-50A") {
    if ($frq_mhz <= 5000) {
      $loss_per_foot = ((0.034766 * sqrt $frq_mhz) + (0.000153 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
  	  $cab_desc1 = "<a href=\"$pdfdir/LDF5-50A.pdf\" target=\"_blank\">Andrew HELIAX LDF5-50A</a><br>7/8\" Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX LDF5-50A<br>7/8\" Foam Dielectric";
    }
    else {
	  $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LDF5-50A.pdf\" target=\"_blank\">Andrew HELIAX LDF5-50A</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX LDF5-50A<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX LDF6-50") {
    if ($frq_mhz <= 3300) {
      $loss_per_foot = ((0.023874 * sqrt $frq_mhz) + (0.000141 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LDF6-50.pdf\" target=\"_blank\">Andrew HELIAX LDF6-50</a><br>1-1/4\" Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX LDF6-50<br>1-1/4\" Foam Dielectric";
	}
	else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LDF6-50.pdf\" target=\"_blank\">Andrew HELIAX LDF6-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX LDF6-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX LDF7-50A") {
    if ($frq_mhz <= 2700) {
      $loss_per_foot = ((0.019152 * sqrt $frq_mhz) + (0.000137 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LDF7-50A.pdf\" target=\"_blank\">Andrew HELIAX LDF7-50A</a><br>1-5/8\" Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX LDF7-50A<br>1-5/8\" Foam Dielectric";
    }
	else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LDF7-50A.pdf\" target=\"_blank\">Andrew HELIAX LDF7-50A</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX LDF7-50A<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX LDF12-50") {
    if ($frq_mhz <= 2200) {
      $loss_per_foot = ((0.015831 * sqrt $frq_mhz) + (0.000143 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/LDF12-50.pdf\" target=\"_blank\">Andrew HELIAX LDF12-50</a><br>2-1/4\" Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX LDF12-50<br>2-1/4\" Foam Dielectric";
    }
    else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/LDF12-50.pdf\" target=\"_blank\">Andrew HELIAX LDF12-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX LDF12-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX FSJ1-50A") {
	if ($frq_mhz <= 18000) {
	  $loss_per_foot = ((0.175364 * sqrt $frq_mhz) + (0.000416 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HELIAX.pdf\" target=\"_blank\">Andrew HELIAX FSJ1-50A</a><br>1/4\" Flexible Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX FSJ1-50A<br>1/4\" Flexible, Foam Dielectric";
	}
	else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HELIAX.pdf\" target=\"_blank\">Andrew HELIAX FSJ1-50A</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX FSJ1-50A<br>Exceeds Frequency Limit";
    }
  } 
  elsif ($val eq "Andrew HELIAX FSJ2-50") {
    if ($frq_mhz <= 13400) {
      $loss_per_foot = ((0.116375 * sqrt $frq_mhz) + (0.000386 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/FSJ2-50.pdf\" target=\"_blank\">Andrew HELIAX FSJ2-50</a><br>3/8\" Flexible Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX FSJ2-50<br>3/8\" Flexible, Foam Dielectric";
    }
    else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/FSJ2-50.pdf\" target=\"_blank\">Andrew HELIAX FSJ2-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX FSJ2-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX FSJ4-50B") {
    if ($frq_mhz <= 10200) {
	  $loss_per_foot = ((0.099126 * sqrt $frq_mhz) + (0.000469 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/FSJ4-50B.pdf\" target=\"_blank\">Andrew HELIAX FSJ4-50B</a><br>1/2\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX FSJ4-50B<br>1/2\" Flexible, Foam Dielectric";
	}
	else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/FSJ4-50B.pdf\" target=\"_blank\">Andrew HELIAX FSJ4-50B</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX FSJ4-50B<br>Exceeds Frequency Limit";
    }
  }
   elsif ($val eq "Andrew HELIAX HT4-50") {
     if ($frq_mhz <= 10900) {
	   $loss_per_foot = ((0.081505 * sqrt $frq_mhz) + (0.000735 * $frq_mhz)) / 100;
       $loss_per_meter = $loss_per_foot * 3.2808399;
       $cab_desc1 = "<a href=\"$pdfdir/HT4-50.pdf\" target=\"_blank\">Andrew HELIAX HT4-50</a><br>1/2\" High-Temp, Foam Dielectric";
	   $cab_desc2 = "Andrew HELIAX HT4-50<br>1/2\" High-Temp, Foam Dielectric";
	 }
	 else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HT4-50.pdf\" target=\"_blank\">Andrew HELIAX HT4-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HT4-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX HT5-50") {
	if ($frq_mhz <= 5200) {
	  $loss_per_foot = ((0.035311 * sqrt $frq_mhz) + (0.000663 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HT5-50.pdf\" target=\"_blank\">Andrew HELIAX HT5-50</a><br>7/8\" High-Temp, Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX HT5-50<br>7/8\" High-Temp, Foam Dielectric";
	}
	else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HT5-50.pdf\" target=\"_blank\">Andrew HELIAX HT5-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HT5-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX HST1-50") {
    if ($frq_mhz <= 18000) {
      $loss_per_foot = ((0.163779 * sqrt $frq_mhz) + (0.000382 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HELIAX.pdf\" target=\"_blank\">Andrew HELIAX HST1-50</a><br>1/4\" High-Temp, Air Dielectric";
	  $cab_desc2 = "Andrew HELIAX HST1-50<br>1/4\" High-Temp, Air Dielectric";
    }
    else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HELIAX.pdf\" target=\"_blank\">Andrew HELIAX HST1-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HST1-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX HJ4-50") {
    if ($frq_mhz <= 10900) {
	  $loss_per_foot = ((0.078969 * sqrt $frq_mhz) + (0.000320 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HJ4-50.pdf\" target=\"_blank\">Andrew HELIAX HJ4-50</a><br>1/2\" Air Dielectric";
	  $cab_desc2 = "Andrew HELIAX HJ4-50<br>1/2\" Air Dielectric";
	}
	else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HJ4-50.pdf\" target=\"_blank\">Andrew HELIAX HJ4-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HJ4-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX HJ4.5-50") {
    if ($frq_mhz <= 6600) {
      $loss_per_foot = ((0.047997 * sqrt $frq_mhz) + (0.000122 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HJ4.5-50.pdf\" target=\"_blank\">Andrew HELIAX HJ4.5-50</a><br>5/8\" Air Dielectric";
	  $cab_desc2 = "Andrew HELIAX HJ4.5-50<br>5/8\" Air Dielectric";
    }
    else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HJ4.5-50.pdf\" target=\"_blank\">Andrew HELIAX HJ4.5-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HJ4.5-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX HJ5-50") {
	if ($frq_mhz <= 5200) {
	  $loss_per_foot = ((0.035238 * sqrt $frq_mhz) + (0.000166 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HJ5-50.pdf\" target=\"_blank\">Andrew HELIAX HJ5-50</a><br>7/8\" Air Dielectric";
	  $cab_desc2 = "Andrew HELIAX HJ5-50<br>7/8\" Air Dielectric";
	}
	else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HJ5-50.pdf\" target=\"_blank\">Andrew HELIAX HJ5-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HJ5-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX HJ7-50A") {
    if ($frq_mhz <= 2700) {
	  $loss_per_foot = ((0.019456 * sqrt $frq_mhz) + (0.000086 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HJ7-50A.pdf\" target=\"_blank\">Andrew HELIAX HJ7-50A</a><br>1-5/8\" Air Dielectric";
	  $cab_desc2 = "Andrew HELIAX HJ7-50A<br>1-5/8\" Air Dielectric";
	}
	else {
      $loss_per_foot =  5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HJ7-50A.pdf\" target=\"_blank\">Andrew HELIAX HJ7-50A</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HJ7-50A<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX HJ12-50") {
	if ($frq_mhz <= 2300) {
	  $loss_per_foot = ((0.016065 * sqrt $frq_mhz) + (0.000081 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HJ12-50.pdf\" target=\"_blank\">Andrew HELIAX HJ12-50</a><br>2-1/4\" Air Dielectric";
	  $cab_desc2 = "Andrew HELIAX HJ12-50<br>2-1/4\" Air Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HJ12-50.pdf\" target=\"_blank\">Andrew HELIAX HJ12-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HJ12-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX HJ8-50B") {
    if ($frq_mhz <= 1640) {
	  $loss_per_foot = ((0.012467 * sqrt $frq_mhz) + (0.000169 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HJ8-50B.pdf\" target=\"_blank\">Andrew HELIAX HJ8-50B</a><br>3\" Air Dielectric";
	  $cab_desc2 = "Andrew HELIAX HJ8-50B<br>3\" Air Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HJ8-50B.pdf\" target=\"_blank\">Andrew HELIAX HJ8-50B</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HJ8-50B<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX HJ11-50") {
    if ($frq_mhz <= 1000) {
	  $loss_per_foot = ((0.010391 * sqrt $frq_mhz) + (0.000105 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HJ11-50.pdf\" target=\"_blank\">Andrew HELIAX HJ11-50</a><br>4\" Air Dielectric";
	  $cab_desc2 = "Andrew HELIAX HJ11-50<br>4\" Air Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HJ11-50.pdf\" target=\"_blank\">Andrew HELIAX HJ11-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HJ11-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX HJ9-50") {
    if ($frq_mhz <= 960) {
	  $loss_per_foot = ((0.007316 * sqrt $frq_mhz) + (0.000053 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HJ9-50.pdf\" target=\"_blank\">Andrew HELIAX HJ9-50</a><br>5\" Air Dielectric";
	  $cab_desc2 = "Andrew HELIAX HJ9-50<br>5\" Air Dielectric";
	}
	else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HJ9-50.pdf\" target=\"_blank\">Andrew HELIAX HJ9-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX HJ9-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX VXL5-50") {
    if ($frq_mhz <= 4900) {
      $loss_per_foot = ((0.038251 * sqrt $frq_mhz) + (0.000150 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/VXL5-50.pdf\" target=\"_blank\">Andrew HELIAX VXL5-50</a><br>7/8\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX VXL5-50<br>7/8\" Flexible, Foam Dielectric";
    }
    else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/VXL5-50.pdf\" target=\"_blank\">Andrew HELIAX VXL5-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX VXL5-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX VXL6-50") {
    if ($frq_mhz <= 3300) {
      $loss_per_foot = ((0.025771 * sqrt $frq_mhz) + (0.000161 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "Andrew HELIAX VXL6-50<br>1-1/4\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX VXL6-50<br>1-1/4\" Flexible, Foam Dielectric";
    }
    else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "Andrew HELIAX VXL6-50<br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX VXL6-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX VXL7-50") {
    if ($frq_mhz <= 2500) {
      $loss_per_foot = ((0.019161 * sqrt $frq_mhz) + (0.000135 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "Andrew HELIAX VXL7-50<br>1-5/8\" Flexible, Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX VXL7-50<br>1-5/8\" Flexible, Foam Dielectric";
    }
    else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "Andrew HELIAX VXL7-50<br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX VXL7-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EFX2-50") {
    if ($frq_mhz <= 13500) {
      $loss_per_foot = ((0.104631 * sqrt $frq_mhz) + (0.000364 * $frq_mhz)) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EFX2-50.pdf\" target=\"_blank\">Andrew HELIAX EFX2-50</a><br>3/8\" Extra Flexible, Foam Dielectric";
	  $cab_desc2 = "Andrew HELIAX EFX2-50<br>3/8\" Extra Flexible, Foam Dielectric";

    }
    else {
      $loss_per_foot = 5;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EFX2-50.pdf\" target=\"_blank\">Andrew HELIAX EFX2-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EFX2-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW17") {
    if ($frq_mhz <= 2300 && $frq_mhz >= 1700) {
      $loss_per_foot = (0.7731 - 0.0002 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW17.pdf\" target=\"_blank\">Andrew HELIAX EW17</a><br>Elliptical Waveguide, 1.7-2.3 GHz";
	  $cab_desc2 = "Andrew HELIAX EW17<br>Elliptical Waveguide, 1.7-2.3 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW17.pdf\" target=\"_blank\">Andrew HELIAX EW17</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW17<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP17") {
    if ($frq_mhz <= 2300 && $frq_mhz >= 1700) {
      $loss_per_foot = (0.7731 - 0.0002 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW17.pdf\" target=\"_blank\">Andrew HELIAX EWP17</a><br>Elliptical Waveguide, 1.7-2.3 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP17<br>Elliptical Waveguide, 1.7-2.3 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW17.pdf\" target=\"_blank\">Andrew HELIAX EWP17</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP17<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW20") {
    if ($frq_mhz <= 2700 && $frq_mhz >= 2100) {
      $loss_per_foot = (0.6576 - 0.00008667 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW20.pdf\" target=\"_blank\">Andrew HELIAX EW20</a><br>Elliptical Waveguide, 2.1-2.7 GHz";
	  $cab_desc2 = "Andrew HELIAX EW20<br>Elliptical Waveguide, 2.1-2.7 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW20.pdf\" target=\"_blank\">Andrew HELIAX EW20</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW20<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW28") {
    if ($frq_mhz <= 3400 && $frq_mhz >= 2900) {
      $loss_per_foot = (1.2952 - 0.0002164 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW28.pdf\" target=\"_blank\">Andrew HELIAX EW28</a><br>Elliptical Waveguide, 2.9-3.4 GHz";
	  $cab_desc2 = "Andrew HELIAX EW28<br>Elliptical Waveguide, 2.9-3.4 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW28.pdf\" target=\"_blank\">Andrew HELIAX EW28</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW28<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW34") {
    if ($frq_mhz <= 4200 && $frq_mhz >= 3100) {
      $loss_per_foot = (1.2509 - 0.0001507 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW34.pdf\" target=\"_blank\">Andrew HELIAX EW34</a><br>Elliptical Waveguide, 3.1-4.2 GHz";
	  $cab_desc2 = "Andrew HELIAX EW34<br>Elliptical Waveguide, 3.1-4.2 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW34.pdf\" target=\"_blank\">Andrew HELIAX EW34</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW34<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP34") {
    if ($frq_mhz <= 4200 && $frq_mhz >= 3100) {
      $loss_per_foot = (1.2509 - 0.0001507 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW34.pdf\" target=\"_blank\">Andrew HELIAX EWP34</a><br>Elliptical Waveguide, 3.1-4.2 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP34<br>Elliptical Waveguide, 3.1-4.2 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW34.pdf\" target=\"_blank\">Andrew HELIAX EWP34</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP34<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW37") {
    if ($frq_mhz <= 4200 && $frq_mhz >= 3600) {
      $loss_per_foot = (2.3258 - 0.000373 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW37.pdf\" target=\"_blank\">Andrew HELIAX EW37</a><br>Elliptical Waveguide, 3.6-4.2 GHz";
	  $cab_desc2 = "Andrew HELIAX EW37<br>Elliptical Waveguide, 3.6-4.2 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW37.pdf\" target=\"_blank\">Andrew HELIAX EW37</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW37<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP37") {
    if ($frq_mhz <= 3900 && $frq_mhz >= 3400) {
      $loss_per_foot = (2.3258 - 0.000373 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW37.pdf\" target=\"_blank\">Andrew HELIAX EWP37</a><br>Elliptical Waveguide, 3.4-3.9 GHz";
      $cab_desc2 = "Andrew HELIAX EWP37<br>Elliptical Waveguide, 3.4-3.9 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW37.pdf\" target=\"_blank\">Andrew HELIAX EWP37</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP37<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP37S") {
    if ($frq_mhz <= 4200 && $frq_mhz >= 3700) {
      $loss_per_foot = (2.3258 - 0.000373 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW37.pdf\" target=\"_blank\">Andrew HELIAX EWP37S</a><br>Elliptical Waveguide, 3.7-4.2 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP37S<br>Elliptical Waveguide, 3.7-4.2 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW37.pdf\" target=\"_blank\">Andrew HELIAX EWP37S</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP37S<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW43") {
    if ($frq_mhz <= 5000 && $frq_mhz >= 4400) {
      $loss_per_foot = (3.2471 - 0.0004286 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW43.pdf\" target=\"_blank\">Andrew HELIAX EW43</a><br>Elliptical Waveguide, 4.4-5.0 GHz";
	  $cab_desc2 = "Andrew HELIAX EW43<br>Elliptical Waveguide, 4.4-5.0 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW43.pdf\" target=\"_blank\">Andrew HELIAX EW43</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW43<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP43") {
    if ($frq_mhz <= 5000 && $frq_mhz >= 4400) {
      $loss_per_foot = (3.2471 - 0.0004286 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW43.pdf\" target=\"_blank\">Andrew HELIAX EWP43</a><br>Elliptical Waveguide, 4.4-5.0 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP43<br>Elliptical Waveguide, 4.4-5.0 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW43.pdf\" target=\"_blank\">Andrew HELIAX EWP43</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP43<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWS43") {
    if ($frq_mhz <= 5000 && $frq_mhz >= 4400) {
      $loss_per_foot = (3.2471 - 0.0004286 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW43.pdf\" target=\"_blank\">Andrew HELIAX EWS43</a><br>Elliptical Waveguide, 4.4-5.0 GHz";
	  $cab_desc2 = "Andrew HELIAX EWS43<br>Elliptical Waveguide, 4.4-5.0 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW43.pdf\" target=\"_blank\">Andrew HELIAX EWS43</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWS43<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW52") {
    if ($frq_mhz <= 6400 && $frq_mhz >= 5600) {
      $loss_per_foot = (1.9105 - 0.0001177 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW52.pdf\" target=\"_blank\">Andrew HELIAX EW52</a><br>Elliptical Waveguide, 5.6-6.4 GHz";
	  $cab_desc2 = "Andrew HELIAX EW52<br>Elliptical Waveguide, 5.6-6.4 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW52.pdf\" target=\"_blank\">Andrew HELIAX EW52</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW52<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP52") {
    if ($frq_mhz <= 6400 && $frq_mhz >= 5900) {
      $loss_per_foot = (1.9105 - 0.0001177 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW52.pdf\" target=\"_blank\">Andrew HELIAX EWP52</a><br>Elliptical Waveguide, 5.9-6.4 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP52<br>Elliptical Waveguide, 5.9-6.4 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW52.pdf\" target=\"_blank\">Andrew HELIAX EWP52</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP52<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP52S") {
    if ($frq_mhz <= 6400 && $frq_mhz >= 5900) {
      $loss_per_foot = (1.9105 - 0.0001177 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW52.pdf\" target=\"_blank\">Andrew HELIAX EWP52S</a><br>Elliptical Waveguide, 5.9-6.4 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP52S<br>Elliptical Waveguide, 5.9-6.4 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW52.pdf\" target=\"_blank\">Andrew HELIAX EWP52S</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP52S<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW63") {
    if ($frq_mhz <= 7100 && $frq_mhz >= 5900) {
      $loss_per_foot =  (2.2812 - 0.0001367 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW63.pdf\" target=\"_blank\">Andrew HELIAX EW63</a><br>Elliptical Waveguide, 5.9-7.1 GHz";
	  $cab_desc2 = "Andrew HELIAX EW63<br>Elliptical Waveguide, 5.9-7.1 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW63.pdf\" target=\"_blank\">Andrew HELIAX EW63</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW63<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP63") {
    if ($frq_mhz <= 7100 && $frq_mhz >= 5800) {
      $loss_per_foot = (2.2812 - 0.0001367 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW63.pdf\" target=\"_blank\">Andrew HELIAX EWP63</a><br>Elliptical Waveguide, 5.8-7.1 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP63<br>Elliptical Waveguide, 5.8-7.1 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW63.pdf\" target=\"_blank\">Andrew HELIAX EWP63</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP63<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP63S") {
    if ($frq_mhz <= 7100 && $frq_mhz >= 5800) {
      $loss_per_foot = (2.2812 - 0.0001367 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW63.pdf\" target=\"_blank\">Andrew HELIAX EWP63S</a><br>Elliptical Waveguide, 5.8-7.1 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP63S<br>Elliptical Waveguide, 5.8-7.1 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW63.pdf\" target=\"_blank\">Andrew HELIAX EWP63S</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP63S<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW64") {
    if ($frq_mhz <= 7800 && $frq_mhz >= 6400) {
      $loss_per_foot = (2.2342 - 0.0001042 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW64.pdf\" target=\"_blank\">Andrew HELIAX EW64</a><br>Elliptical Waveguide, 6.4-7.8 GHz";
	  $cab_desc2 = "Andrew HELIAX EW64<br>Elliptical Waveguide, 6.4-7.8 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW64.pdf\" target=\"_blank\">Andrew HELIAX EW64</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW64<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP64") {
    if ($frq_mhz <= 7800 && $frq_mhz >= 7100) {
      $loss_per_foot = (2.2342 - 0.0001042 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW64.pdf\" target=\"_blank\">Andrew HELIAX EWP64</a><br>Elliptical Waveguide, 7.1-7.8 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP64<br>Elliptical Waveguide, 7.1-7.8 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW64.pdf\" target=\"_blank\">Andrew HELIAX EWP64</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP64<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW77") {
    if ($frq_mhz <= 8500 && $frq_mhz >= 7100) {
      $loss_per_foot =  (2.9572 - 0.0001496 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW77.pdf\" target=\"_blank\">Andrew HELIAX EW77</a><br>Elliptical Waveguide, 7.1-8.5 GHz";
	  $cab_desc2 = "Andrew HELIAX EW77<br>Elliptical Waveguide, 7.1-8.5 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW77.pdf\" target=\"_blank\">Andrew HELIAX EW77</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW77<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP77") {
    if ($frq_mhz <= 7800 && $frq_mhz >= 7100) {
      $loss_per_foot =  (2.9572 - 0.0001496 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EWP77.pdf\" target=\"_blank\">Andrew HELIAX EWP77</a><br>Elliptical Waveguide, 7.1-7.8 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP77<br>Elliptical Waveguide, 7.1-7.8 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EWP77.pdf\" target=\"_blank\">Andrew HELIAX EWP77</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP77<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW85") {
    if ($frq_mhz <= 9800 && $frq_mhz >= 8500) {
      $loss_per_foot = (6.7362 - 0.0003921 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW85.pdf\" target=\"_blank\">Andrew HELIAX EW85</a><br>Elliptical Waveguide, 8.5-9.8 GHz";
	  $cab_desc2 = "Andrew HELIAX EW85<br>Elliptical Waveguide, 8.5-9.8 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW85.pdf\" target=\"_blank\">Andrew HELIAX EW85</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW85<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW90") {
    if ($frq_mhz <= 11700 && $frq_mhz >= 10200) {
      $loss_per_foot = (4.7473 - 0.00015 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW90.pdf\" target=\"_blank\">Andrew HELIAX EW90</a><br>Elliptical Waveguide, 10.2-11.7 GHz";
	  $cab_desc2 = "Andrew HELIAX EW90<br>Elliptical Waveguide, 10.2-11.7 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW90.pdf\" target=\"_blank\">Andrew HELIAX EW90</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW90<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP90") {
    if ($frq_mhz <= 11700 && $frq_mhz >= 10700) {
      $loss_per_foot = (4.7473 - 0.00015 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW90.pdf\" target=\"_blank\">Andrew HELIAX EWP90</a><br>Elliptical Waveguide, 10.7-11.7 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP90<br>Elliptical Waveguide, 10.7-11.7 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/EW90.pdf\" target=\"_blank\">Andrew HELIAX EWP90</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP90<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP90S") {
    if ($frq_mhz <= 11700 && $frq_mhz >= 10700) {
      $loss_per_foot = (4.7473 - 0.00015 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW90.pdf\" target=\"_blank\">Andrew HELIAX EWP90S</a><br>Elliptical Waveguide, 10.7-11.7 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP90S<br>Elliptical Waveguide, 10.7-11.7 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW90.pdf\" target=\"_blank\">Andrew HELIAX EWP90S</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP90S<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW127A") {
    if ($frq_mhz <= 13300 && $frq_mhz >= 11700) {
      $loss_per_foot = (5.4481 - 0.0001501 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW127A.pdf\" target=\"_blank\">Andrew HELIAX EW127A</a><br>Elliptical Waveguide, 11.7-13.3 GHz";
	  $cab_desc2 = "Andrew HELIAX EW127A<br>Elliptical Waveguide, 11.7-13.3 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW127A.pdf\" target=\"_blank\">Andrew HELIAX EW127A</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW127A<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP127A") {
    if ($frq_mhz <= 12200 && $frq_mhz >= 11700) {
      $loss_per_foot = (5.4481 - 0.0001501 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW127A.pdf\" target=\"_blank\">Andrew HELIAX EWP127A</a><br>Elliptical Waveguide, 11.7-12.2 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP127A<br>Elliptical Waveguide, 11.7-12.2 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW127A.pdf\" target=\"_blank\">Andrew HELIAX EWP127A</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP127A<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW132") {
    if ($frq_mhz <= 14800 && $frq_mhz >= 13750) {
      $loss_per_foot = (7.8522 - 0.000206 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW132.pdf\" target=\"_blank\">Andrew HELIAX EW132</a><br>Elliptical Waveguide, 13.7-14.8 GHz";
	  $cab_desc2 = "Andrew HELIAX EW132<br>Elliptical Waveguide, 13.7-14.8 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW132.pdf\" target=\"_blank\">Andrew HELIAX EW132</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW132<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP132") {
    if ($frq_mhz <= 15350 && $frq_mhz >= 14400) {
      $loss_per_foot = (7.8522 - 0.000206 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW132.pdf\" target=\"_blank\">Andrew HELIAX EWP132</a><br>Elliptical Waveguide, 14.4-15.3 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP132<br>Elliptical Waveguide, 14.4-15.3 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW132.pdf\" target=\"_blank\">Andrew HELIAX EWP132</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP132<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW180") {
    if ($frq_mhz <= 19700 && $frq_mhz >= 17300) {
      $loss_per_foot = (9.6646 - 0.0002009 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW180.pdf\" target=\"_blank\">Andrew HELIAX EW180</a><br>Elliptical Waveguide, 17.3-19.7 GHz";
	  $cab_desc2 = "Andrew HELIAX EW180<br>Elliptical Waveguide, 17.3-19.7 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW180.pdf\" target=\"_blank\">Andrew HELIAX EW180</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EW180<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EWP180") {
    if ($frq_mhz <= 19700 && $frq_mhz >= 17700) {
      $loss_per_foot = (9.6646 - 0.0002009 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW180.pdf\" target=\"_blank\">Andrew HELIAX EWP180</a><br>Elliptical Waveguide, 17.7-19.7 GHz";
	  $cab_desc2 = "Andrew HELIAX EWP180<br>Elliptical Waveguide, 17.7-19.7 GHz";
    }
    else {
      $loss_per_foot = 10;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW180.pdf\" target=\"_blank\">Andrew HELIAX EWP180</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "Andrew HELIAX EWP180<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Andrew HELIAX EW220") {
    if ($frq_mhz <= 23600 && $frq_mhz >= 21200) {
      $loss_per_foot = (11.8539 - 0.0001445 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW220.pdf\" target=\"_blank\">Andrew HELIAX EW220</a><br>Elliptical Waveguide, 21.2-23.6 GHz";
      $cab_desc2 = "Andrew HELIAX EW220<br>Elliptical Waveguide, 21.2-23.6 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EW220.pdf\" target=\"_blank\">Andrew HELIAX EW220</a><br>Exceeds Frequency Limit";
	  $cab_desc2 = "Andrew HELIAX EW220<br>Exceeds Frequency Limit";
    }
  }
 elsif ($val eq "WR284") {
    if ($frq_mhz <= 4000 && $frq_mhz >= 2600) {
      $loss_per_foot = (1.1628 - 0.0001659 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR284<br>Rectangular Waveguide, 2.6-4.0 GHz";
	  $cab_desc2 = "WR284<br>Rectangular Waveguide, 2.6-4.0 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR284 Rectangular Waveguide<br>Exceeds Frequency Limit";
      $cab_desc2 = "WR284 Rectangular Waveguide<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "WR229") {
    if ($frq_mhz <= 4900 && $frq_mhz >= 3300) {
      $loss_per_foot = (1.4981 - 0.0001677 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR229<br>Rectangular Waveguide, 3.3-4.9 GHz";
	  $cab_desc2 = "WR229<br>Rectangular Waveguide, 3.3-4.9 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR229 Rectangular Waveguide<br>Exceeds Frequency Limit";
      $cab_desc2 = "WR229 Rectangular Waveguide<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "WR187") {
    if ($frq_mhz <= 5800 && $frq_mhz >= 3900) {
      $loss_per_foot = (2.2445 - 0.0002179 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR187<br>Rectangular Waveguide, 3.9-5.8 GHz";
	  $cab_desc2 = "WR187<br>Rectangular Waveguide, 3.9-5.8 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "WR187 Rectangular Waveguide<br>Exceeds Frequency Limit";
      $cab_desc2 = "WR187 Rectangular Waveguide<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "WR159") {
    if ($frq_mhz <= 7000 && $frq_mhz >= 4900) {
      $loss_per_foot = (2.449 - 0.0001786 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR159<br>Rectangular Waveguide, 4.9-7.0 GHz";
	  $cab_desc2 = "WR159<br>Rectangular Waveguide, 4.9-7.0 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR159 Rectangular Waveguide<br>Exceeds Frequency Limit";
      $cab_desc2 = "WR159 Rectangular Waveguide<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "WR137") {
    if ($frq_mhz <= 8200 && $frq_mhz >= 5900) {
      $loss_per_foot = (3.0557 - 0.0001752 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR137<br>Rectangular Waveguide, 5.9-8.2 GHz";
	  $cab_desc2 = "WR137<br>Rectangular Waveguide, 5.9-8.2 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR137 Rectangular Waveguide<br>Exceeds Frequency Limit";
      $cab_desc2 = "WR137 Rectangular Waveguide<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "WR112") {
    if ($frq_mhz <= 10000 && $frq_mhz >= 7000) {
      $loss_per_foot =  (4.2834 - 0.000206 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR112<br>Rectangular Waveguide, 7.0-10.0 GHz";
	  $cab_desc2 = "WR112<br>Rectangular Waveguide, 7.0-10.0 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR112 Rectangular Waveguide<br>Exceeds Frequency Limit";
	  $cab_desc2 = "WR112 Rectangular Waveguide<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "WR90") {
    if ($frq_mhz <= 12400 && $frq_mhz >= 8200) {
      $loss_per_foot =  (6.7045 - 0.0002979 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR90<br>Rectangular Waveguide, 8.2-12.4 GHz";
	  $cab_desc2 = "WR90<br>Rectangular Waveguide, 8.2-12.4 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR90 Rectangular Waveguide<br>Exceeds Frequency Limit";
	  $cab_desc2 = "WR90 Rectangular Waveguide<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "WR75") {
    if ($frq_mhz <= 15000 && $frq_mhz >= 10000) {
      $loss_per_foot =  (8.0104 - 0.0002934 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR75<br>Rectangular Waveguide, 10.0-15.0 GHz";
	  $cab_desc2 = "WR75<br>Rectangular Waveguide, 10.0-15.0 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR75 Rectangular Waveguide<br>Exceeds Frequency Limit";
      $cab_desc2 = "WR75 Rectangular Waveguide<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "WR62") {
    if ($frq_mhz <= 18000 && $frq_mhz >= 12000) {
      $loss_per_foot = (10.7559 - 0.0003321 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR62<br>Rectangular Waveguide, 12.0-18.0 GHz";
	  $cab_desc2 = "WR62<br>Rectangular Waveguide, 12.0-18.0 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR62 Rectangular Waveguide<br>Exceeds Frequency Limit";
	  $cab_desc2 = "WR62 Rectangular Waveguide<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "WR42") {
    if ($frq_mhz <= 26500 && $frq_mhz >= 18000) {
      $loss_per_foot = (21.2335 - 0.0004116 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR42<br>Rectangular Waveguide, 18.0-26.5 GHz";
	  $cab_desc2 = "WR42<br>Rectangular Waveguide, 18.0-26.5 GHz";
    }
    else {
      $loss_per_foot = 20;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "WR42 Rectangular Waveguide<br>Exceeds Frequency Limit";
      $cab_desc2 = "WR42 Rectangular Waveguide<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "Belden 9913 (RG-8)") {
    $loss_per_foot = ((0.12050 * sqrt $frq_mhz) + (0.00066 * $frq_mhz)) / 100;
    $loss_per_meter = $loss_per_foot * 3.2808399;
	$cab_desc1 = "<a href=\"$pdfdir/9913.pdf\" target=\"_blank\">Belden 9913</a><br>RG-8, #10 Solid Core, PE Dielc.";
    $cab_desc2 = "Belden 9913<br>RG-8, #10 Solid Core, PE Dielc.";
  }
  elsif ($val eq "Belden 8237 (RG-8)") {
    $loss_per_foot = ((0.16925 * sqrt $frq_mhz) + (0.00204 * $frq_mhz)) / 100;
    $loss_per_meter = $loss_per_foot * 3.2808399;
    $cab_desc1 = "<a href=\"$pdfdir/8237.pdf\" target=\"_blank\">Belden 8237</a><br>RG-8, #13 Strd. Core, PE Dielc.";
    $cab_desc2 = "Belden 8237<br>RG-8, #13 Strnd. Core, PE Dielc.";
  }
  elsif ($val eq "Belden 8267 (RG-213)") {
    $loss_per_foot = ((0.18993 * sqrt $frq_mhz) + (0.00216 * $frq_mhz)) / 100;
    $loss_per_meter = $loss_per_foot * 3.2808399;
    $cab_desc1 = "<a href=\"$pdfdir/8267.pdf\" target=\"_blank\">Belden 8267</a><br>RG-8, #13 Strd. Core, PE Dielc., MIL-SPEC";
    $cab_desc2 = "Belden 8267<br>RG-8, #13 Strnd. Core, PE Dielc., MIL-SPEC";
  }
  elsif ($val eq "Belden 9258 (RG-8X)") {
    $loss_per_foot = ((0.26904 * sqrt $frq_mhz) + (0.00572 * $frq_mhz)) / 100;
    $loss_per_meter = $loss_per_foot * 3.2808399;
    $cab_desc1 = "<a href=\"$pdfdir/9258.pdf\" target=\"_blank\">Belden 9258</a><br>RG-8X, #16 Strd. Core, PE Dielc.";
    $cab_desc2 = "Belden 9258<br>RG-8X, #16 Strnd. Core, PE Dielc.";
  }
  elsif ($val eq "Belden 8240 (RG-58)") {
    $loss_per_foot = ((0.34190 * sqrt $frq_mhz) + (0.00377 * $frq_mhz)) / 100;
    $loss_per_meter = $loss_per_foot * 3.2808399;
    $cab_desc1 = "<a href=\"$pdfdir/8240.pdf\" target=\"_blank\">Belden 8240</a><br>RG-58, #20 Solid Core, PE Dielc.";
    $cab_desc2 = "Belden 8240<br>RG-58, #20 Solid Core, PE Dielc.";
  }
  elsif ($val eq "M&P AIRBORNE 10") {
    if ($frq_mhz <= 12000) {
      $loss_per_foot = (1.242 + 0.001312 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/MP-Airborne10.pdf\" target=\"_blank\">M&amp;P AIRBORNE 10</a><br>3/8\" PE Dielectric";
      $cab_desc2 = "M&amp;P AIRBORNE 10<br>3/8\" PE Dielectric";
   }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/MP-Airborne10.pdf\" target=\"_blank\">M&amp;P AIRBORNE 10</a><br>Exceeds Frequency Limit";
	  $cab_desc2 = "M&amp;P AIRBORNE 10<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "M&P BROAD PRO 50") {
    if ($frq_mhz <= 12000) {
      $loss_per_foot =  (1.3126 + 0.00135 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/MP-BroadPro-50.pdf\" target=\"_blank\">M&amp;P BROAD PRO 50</a><br>3/8\" PE Dielectric";
      $cab_desc2 = "M&amp;P BROAD PRO 50<br>3/8\" PE Dielectric";
	}
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/MP-BroadPro-50.pdf\" target=\"_blank\">M&amp;P BROAD PRO 50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "M&amp;P BROAD PRO 50<br>Exceeds Frequency Limit";
    }
  }

  elsif ($val eq "RFS HELIFLEX HCA78-50") {
    if ($frq_mhz <= 3000) {
      $loss_per_foot =  (0.3049 + 0.000751 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA78-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA78-50</a><br>7/8\" Air Dielectric";
      $cab_desc2 = "RFS HELIFLEX HCA78-50<br>7/8\" Air Dielectric";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA78-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA78-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS HELIFLEX HCA78-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS HELIFLEX HCA118-50") {
    if ($frq_mhz <= 3000) {
      $loss_per_foot =  (0.2343 + 0.0005971 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA118-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA118-50</a><br>1-1/8\" Air Dielectric";
      $cab_desc2 = "RFS HELIFLEX HCA118-50<br>1-1/8\" Air Dielectric";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA118-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA118-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS HELIFLEX HCA118-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS HELIFLEX HCA158-50") {
    if ($frq_mhz <= 3000) {
      $loss_per_foot =  (0.1645 + 0.0003985 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA158-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA158-50</a><br>1-5/8\" Air Dielectric";
      $cab_desc2 = "RFS HELIFLEX HCA158-50<br>1-5/8\" Air Dielectric";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA158-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA158-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS HELIFLEX HCA158-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS HELIFLEX HCA214-50") {
    if ($frq_mhz <= 2300) {
      $loss_per_foot =  (0.1288 + 0.0004053 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA214-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA214-50</a><br>2-1/4\" Air Dielectric";
      $cab_desc2 = "RFS HELIFLEX HCA214-50<br>2-1/4\" Air Dielectric";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/HCA214-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA214-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS HELIFLEX HCA214-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS HELIFLEX HCA300-50") {
    if ($frq_mhz <= 1700) {
      $loss_per_foot =  (0.0792 + 0.0003667 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA300-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA300-50</a><br>3\" Air Dielectric";
      $cab_desc2 = "RFS HELIFLEX HCA300-50<br>3\" Air Dielectric";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA300-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA300-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS HELIFLEX HCA300-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS HELIFLEX HCA400-50") {
    if ($frq_mhz <= 1000) {
      $loss_per_foot =  (0.05606 + 0.0003561 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA400-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA400-50</a><br>4\" Air Dielectric";
      $cab_desc2 = "RFS HELIFLEX HCA400-50<br>4\" Air Dielectric";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA400-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA400-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS HELIFLEX HCA400-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS HELIFLEX HCA495-50") {
    if ($frq_mhz <= 1000) {
      $loss_per_foot =  (0.04487 + 0.0002695 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA495-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA495-50</a><br>5\" Air Dielectric";
      $cab_desc2 = "RFS HELIFLEX HCA495-50<br>5\" Air Dielectric";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/HCA495-50.pdf\" target=\"_blank\">RFS HELIFLEX HCA495-50</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS HELIFLEX HCA495-50<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E38") {
    if ($frq_mhz <= 4200 && $frq_mhz >= 3100) {
      $loss_per_foot = (1.5089 - 0.0002136 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E38.pdf\" target=\"_blank\">RFS FLEXWELL E38</a><br>Elliptical Waveguide, 3.1-4.2 GHz";
      $cab_desc2 = "RFS FLEXWELL E38<br>Elliptical Waveguide, 3.1-4.2 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E38.pdf\" target=\"_blank\">RFS FLEXWELL E38</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E38<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL EP38") {
    if ($frq_mhz <= 4200 && $frq_mhz >= 3100) {
      $loss_per_foot = (1.5089 - 0.0002136 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP38.pdf\" target=\"_blank\">RFS FLEXWELL EP38</a><br>Elliptical Waveguide, 3.1-4.2 GHz";
      $cab_desc2 = "RFS FLEXWELL EP38<br>Elliptical Waveguide, 3.1-4.2 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP38.pdf\" target=\"_blank\">RFS FLEXWELL EP38</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL EP38<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL ES46") {
    if ($frq_mhz <= 5000 && $frq_mhz >= 4400) {
      $loss_per_foot = (1.1888 - 0.00002256 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/ES46.pdf\" target=\"_blank\">RFS FLEXWELL ES46</a><br>Elliptical Waveguide, 4.4-5.0 GHz";
      $cab_desc2 = "RFS FLEXWELL ES46<br>Elliptical Waveguide, 4.4-5.0 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/ES46.pdf\" target=\"_blank\">RFS FLEXWELL ES46</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL ES46<br>Exceeds Frequency Limit";
    }
  }
 elsif ($val eq "RFS FLEXWELL ESP46") {
    if ($frq_mhz <= 5000 && $frq_mhz >= 4400) {
      $loss_per_foot = (1.1888 - 0.00002256 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/ESP46.pdf\" target=\"_blank\">RFS FLEXWELL ESP46</a><br>Elliptical Waveguide, 4.4-5.0 GHz";
      $cab_desc2 = "RFS FLEXWELL ESP46<br>Elliptical Waveguide, 4.4-5.0 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/ESP46.pdf\" target=\"_blank\">RFS FLEXWELL ESP46</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL ESP46<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E60") {
    if ($frq_mhz <= 6425 && $frq_mhz >= 5600) {
      $loss_per_foot = (1.9547 - 0.0001242 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E60.pdf\" target=\"_blank\">RFS FLEXWELL E60</a><br>Elliptical Waveguide, 5.6-6.4 GHz";
      $cab_desc2 = "RFS FLEXWELL E60<br>Elliptical Waveguide, 5.6-6.4 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
	  $cab_desc1 = "<a href=\"$pdfdir/E60.pdf\" target=\"_blank\">RFS FLEXWELL E60</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E60<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL EP60") {
    if ($frq_mhz <= 6425 && $frq_mhz >= 5600) {
      $loss_per_foot = (2.0029 - 0.0001325 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP60.pdf\" target=\"_blank\">RFS FLEXWELL EP60</a><br>Elliptical Waveguide, 5.6-6.4 GHz";
      $cab_desc2 = "RFS FLEXWELL EP60<br>Elliptical Waveguide, 5.6-6.4 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP60.pdf\" target=\"_blank\">RFS FLEXWELL EP60</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL EP60<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E65") {
    if ($frq_mhz <= 7125 && $frq_mhz >= 5900) {
      $loss_per_foot = (2.4509 - 0.0001643 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E65.pdf\" target=\"_blank\">RFS FLEXWELL E65</a><br>Elliptical Waveguide, 5.9-7.1 GHz";
      $cab_desc2 = "RFS FLEXWELL E65<br>Elliptical Waveguide, 5.9-7.1 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E65.pdf\" target=\"_blank\">RFS FLEXWELL E65</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E65<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL EP65") {
    if ($frq_mhz <= 7125 && $frq_mhz >= 5900) {
      $loss_per_foot = (2.4509 - 0.0001643 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP65.pdf\" target=\"_blank\">RFS FLEXWELL EP65</a><br>Elliptical Waveguide, 5.9-7.1 GHz";
      $cab_desc2 = "RFS FLEXWELL EP65<br>Elliptical Waveguide, 5.9-7.1 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP65.pdf\" target=\"_blank\">RFS FLEXWELL EP65</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL EP65<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL EP70") {
    if ($frq_mhz <= 7800 && $frq_mhz >= 6400) {
      $loss_per_foot = (2.5967 - 0.0001489 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP70.pdf\" target=\"_blank\">RFS FLEXWELL EP70</a><br>Elliptical Waveguide, 6.4-7.8 GHz";
      $cab_desc2 = "RFS FLEXWELL EP70<br>Elliptical Waveguide, 6.4-7.8 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP70.pdf\" target=\"_blank\">RFS FLEXWELL EP70</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL EP70<br>Exceeds Frequency Limit";
    }
  }

  elsif ($val eq "RFS FLEXWELL E78") {
    if ($frq_mhz <= 8500 && $frq_mhz >= 7100) {
      $loss_per_foot = (2.746 - 0.0001239 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E78.pdf\" target=\"_blank\">RFS FLEXWELL E78</a><br>Elliptical Waveguide, 7.1-8.5 GHz";
      $cab_desc2 = "RFS FLEXWELL E78<br>Elliptical Waveguide, 7.1-8.5 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E78.pdf\" target=\"_blank\">RFS FLEXWELL E78</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E78<br>Exceeds Frequency Limit";
    }
  }
 elsif ($val eq "RFS FLEXWELL EP78") {
    if ($frq_mhz <= 8500 && $frq_mhz >= 7100) {
      $loss_per_foot = (2.746 - 0.0001239 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP78.pdf\" target=\"_blank\">RFS FLEXWELL EP78</a><br>Elliptical Waveguide, 7.1-8.5 GHz";
      $cab_desc2 = "RFS FLEXWELL EP78<br>Elliptical Waveguide, 7.1-8.5 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP78.pdf\" target=\"_blank\">RFS FLEXWELL EP78</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL EP78<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL EP100") {
    if ($frq_mhz <= 10000 && $frq_mhz >= 8500) {
      $loss_per_foot = (6.5049 - 0.0003982 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP100.pdf\" target=\"_blank\">RFS FLEXWELL EP100</a><br>Elliptical Waveguide, 8.5-10.0 GHz";
      $cab_desc2 = "RFS FLEXWELL EP100<br>Elliptical Waveguide, 8.5-10.0 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP100.pdf\" target=\"_blank\">RFS FLEXWELL EP100</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL EP100<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E105") {
    if ($frq_mhz <= 11700 && $frq_mhz >= 10000) {
      $loss_per_foot = (4.0994 - 0.00012 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E105.pdf\" target=\"_blank\">RFS FLEXWELL E105</a><br>Elliptical Waveguide, 10.0-11.7 GHz";
      $cab_desc2 = "RFS FLEXWELL E105<br>Elliptical Waveguide, 10.0-11.7 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E105.pdf\" target=\"_blank\">RFS FLEXWELL E105</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E105<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL EP105") {
    if ($frq_mhz <= 11700 && $frq_mhz >= 10000) {
      $loss_per_foot = (4.0994 - 0.00012 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP105.pdf\" target=\"_blank\">RFS FLEXWELL EP105</a><br>Elliptical Waveguide, 10.0-11.7 GHz";
      $cab_desc2 = "RFS FLEXWELL EP105<br>Elliptical Waveguide, 10.0-11.7 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP105.pdf\" target=\"_blank\">RFS FLEXWELL EP105</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL EP105<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E130") {
    if ($frq_mhz <= 13300 && $frq_mhz >= 10700) {
      $loss_per_foot = (5.5306 - 0.0001649 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E130.pdf\" target=\"_blank\">RFS FLEXWELL E130</a><br>Elliptical Waveguide, 10.7-13.3 GHz";
      $cab_desc2 = "RFS FLEXWELL E130<br>Elliptical Waveguide, 10.7-13.3 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E130.pdf\" target=\"_blank\">RFS FLEXWELL E130</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E130<br>Exceeds Frequency Limit";
    }
  }
 elsif ($val eq "RFS FLEXWELL EP130") {
    if ($frq_mhz <= 13300 && $frq_mhz >= 10700) {
      $loss_per_foot = (5.5306 - 0.0001649 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP130.pdf\" target=\"_blank\">RFS FLEXWELL EP130</a><br>Elliptical Waveguide, 10.7-13.3 GHz";
      $cab_desc2 = "RFS FLEXWELL EP130<br>Elliptical Waveguide, 10.7-13.3 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP130.pdf\" target=\"_blank\">RFS FLEXWELL EP130</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL EP130<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E150") {
    if ($frq_mhz <= 15400 && $frq_mhz >= 13400) {
      $loss_per_foot = (6.3048 - 0.0001409 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E150.pdf\" target=\"_blank\">RFS FLEXWELL E150</a><br>Elliptical Waveguide, 13.4-15.4 GHz";
      $cab_desc2 = "RFS FLEXWELL E150<br>Elliptical Waveguide, 13.4-15.4 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E150.pdf\" target=\"_blank\">RFS FLEXWELL E150</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E150<br>Exceeds Frequency Limit";
    }
  }
 elsif ($val eq "RFS FLEXWELL EP150") {
    if ($frq_mhz <= 15400 && $frq_mhz >= 13400) {
      $loss_per_foot = (6.3048 - 0.0001409 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP150.pdf\" target=\"_blank\">RFS FLEXWELL EP150</a><br>Elliptical Waveguide, 13.4-15.4 GHz";
      $cab_desc2 = "RFS FLEXWELL EP150<br>Elliptical Waveguide, 13.4-15.4 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP150.pdf\" target=\"_blank\">RFS FLEXWELL EP150</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL EP150<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E185") {
    if ($frq_mhz <= 19700 && $frq_mhz >= 17300) {
      $loss_per_foot = (9.1257 - 0.0001725 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E185.pdf\" target=\"_blank\">RFS FLEXWELL E185</a><br>Elliptical Waveguide, 17.3-19.7 GHz";
      $cab_desc2 = "RFS FLEXWELL E185<br>Elliptical Waveguide, 17.3-19.7 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E185.pdf\" target=\"_blank\">RFS FLEXWELL E185</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E185<br>Exceeds Frequency Limit";
    }
  }
 elsif ($val eq "RFS FLEXWELL EP185") {
    if ($frq_mhz <= 19700 && $frq_mhz >= 17300) {
      $loss_per_foot = (9.1257 - 0.0001725 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP185.pdf\" target=\"_blank\">RFS FLEXWELL EP185</a><br>Elliptical Waveguide, 17.3-19.7 GHz";
      $cab_desc2 = "RFS FLEXWELL EP185<br>Elliptical Waveguide, 17.3-19.7 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/EP185.pdf\" target=\"_blank\">RFS FLEXWELL EP185</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL EP185<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E220") {
    if ($frq_mhz <= 23600 && $frq_mhz >= 21200) {
      $loss_per_foot = (10.5428 - 0.00008492 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E220.pdf\" target=\"_blank\">RFS FLEXWELL E220</a><br>Elliptical Waveguide, 21.2-23.6 GHz";
      $cab_desc2 = "RFS FLEXWELL E220<br>Elliptical Waveguide, 21.2-23.6 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E220.pdf\" target=\"_blank\">RFS FLEXWELL E220</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E220<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E250") {
    if ($frq_mhz <= 26500 && $frq_mhz >= 24200) {
      $loss_per_foot = (13.944 - 0.0001594 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E250.pdf\" target=\"_blank\">RFS FLEXWELL E250</a><br>Elliptical Waveguide, 24.2-26.5 GHz";
      $cab_desc2 = "RFS FLEXWELL E250<br>Elliptical Waveguide, 24.2-26.5 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E250.pdf\" target=\"_blank\">RFS FLEXWELL E250</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E250<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E300") {
    if ($frq_mhz <= 33400 && $frq_mhz >= 27500) {
      $loss_per_foot = (24.9143 - 0.0003569 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E300.pdf\" target=\"_blank\">RFS FLEXWELL E300</a><br>Elliptical Waveguide, 27.5-33.4 GHz";
      $cab_desc2 = "RFS FLEXWELL E300<br>Elliptical Waveguide, 27.5-33.4 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E300.pdf\" target=\"_blank\">RFS FLEXWELL E300</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E300<br>Exceeds Frequency Limit";
    }
  }
  elsif ($val eq "RFS FLEXWELL E380") {
    if ($frq_mhz <= 39500 && $frq_mhz >= 37000) {
      $loss_per_foot = (27.2057 - 0.0002269 * $frq_mhz) / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E380.pdf\" target=\"_blank\">RFS FLEXWELL E380</a><br>Elliptical Waveguide, 37.0-39.5 GHz";
      $cab_desc2 = "RFS FLEXWELL E380<br>Elliptical Waveguide, 37.0-39.5 GHz";
    }
    else {
      $loss_per_foot = 15;
      $loss_per_meter = $loss_per_foot * 3.2808399;
      $cab_desc1 = "<a href=\"$pdfdir/E380.pdf\" target=\"_blank\">RFS FLEXWELL E380</a><br>Exceeds Frequency Limit";
      $cab_desc2 = "RFS FLEXWELL E380<br>Exceeds Frequency Limit";
    }
  }

  elsif ($val eq "Crap RG-8") {
    $loss_per_foot = ((0.21 * sqrt $frq_mhz) + (0.00026 * $frq_mhz)) / 100;
    $loss_per_meter = $loss_per_foot * 3.2808399;
	$cab_desc1 = "Crap RG-8<br>Stuff I found at a hamfest";
	$cab_desc2 = "Crap RG-8<br>Stuff I found at a hamfest";
  }
  elsif ($val eq "Other") {
    if (!defined $val2 || $val2 eq "") {
      $val2 = 1; 
	  $val1 = "feet";
    }

    $val1 = (defined $val1 && $val1 eq "meters") ? "meters" : "feet";

    if ($val1 eq "meters") {
      $loss_per_meter = $val2 / 100;
      $loss_per_foot  = $loss_per_meter / 3.2808399;
    }
    else {
      $loss_per_foot  = $val2 / 100;
      $loss_per_meter = $loss_per_foot * 3.2808399;
    }
    $cab_desc1 = "User Supplied";
    $cab_desc2 = "User Supplied";
  }
  else {
    $loss_per_foot  = 0;
    $loss_per_meter = 0;
    $cab_desc1      = "Unknown Cable (" . html_esc($val // "None") . ")";
    $cab_desc2      = "Unknown Cable";
    warn "Cable(): unrecognized cable type '" . ($val // "") . "'\n";
  }
}

## Transmitter Transmission Line
#
&Cable($val = $tx_cab, $val1 = $check1, $val2 = $tx_cab_other);

if ($tx_len_val eq "meters") {
  $tx_cab_desc1       = $cab_desc1;
  $tx_cab_desc2       = $cab_desc2;
  $tx_cab_loss       = sprintf "%.2f", $tx_len * $loss_per_meter;
  $tx_length_m       = sprintf "%.2f", $tx_len;
  $tx_length_ft      = sprintf "%.2f", $tx_len / 0.3048;
  $tx_loss_per_meter = sprintf "%.2f", $loss_per_meter;
  $tx_loss_per_foot  = sprintf "%.2f", $loss_per_foot;
  $tx_loss_per_100m  = sprintf "%.2f", $loss_per_meter * 100;
  $tx_loss_per_100f  = sprintf "%.2f", $loss_per_foot * 100;
}
elsif ($tx_len_val eq "feet") {
  $tx_cab_desc1       = $cab_desc1;
  $tx_cab_desc2       = $cab_desc2;
  $tx_cab_loss       = sprintf "%.2f", $tx_len * $loss_per_foot;
  $tx_length_m       = sprintf "%.2f", $tx_len * 0.3048; # ft to m
  $tx_length_ft      = sprintf "%.2f", $tx_len;
  $tx_loss_per_meter = sprintf "%.2f", $loss_per_meter;
  $tx_loss_per_foot  = sprintf "%.2f", $loss_per_foot;
  $tx_loss_per_100m  = sprintf "%.2f", $loss_per_meter * 100;
  $tx_loss_per_100f  = sprintf "%.2f", $loss_per_foot * 100;
}

## Transmitter Transmission Line Efficiency
#
$tx_eff = sprintf "%.f", 100 / (10 ** ($tx_cab_loss / 10)); # percent

if ($tx_eff < 50) {
  $tx_eff_message = "Unacceptable Line Loss";
  $tx_eff_color = "red";
}
else {
  $tx_eff_message = "Acceptable Line Loss";
  $tx_eff_color = "blue";
}

## Transmitter Connector and/or Adapter Loss
#
#$tx_con_loss = $con_tx * 0.025 * $frq_ghz;

## Total Transmitter Transmission Line Loss
#
$tx_total_cable_loss = sprintf "%.2f", $tx_cab_loss + $tx_misc_cab_loss;
$tx_misc_cab_loss    = sprintf "%.2f", $tx_misc_cab_loss;
$tx_misc_loss        = sprintf "%.3f", $tx_misc_loss;
$tx_misc_gain        = sprintf "%.2f", $tx_misc_gain;


## Receiver Transmission Line
#
&Cable($val = $rx_cab, $val1 = $check2, $val2 = $rx_cab_other);

if ($rx_len_val eq "meters") {
  $rx_cab_desc1       = $cab_desc1;
  $rx_cab_desc2       = $cab_desc2;
  $rx_cab_loss       = sprintf "%.2f", $rx_len * $loss_per_meter;
  $rx_length_m       = sprintf "%.2f", $rx_len;
  $rx_length_ft      = sprintf "%.2f", $rx_len / 0.3048; # m to ft
  $rx_loss_per_meter = sprintf "%.2f", $loss_per_meter;
  $rx_loss_per_foot  = sprintf "%.2f", $loss_per_foot;
  $rx_loss_per_100m  = sprintf "%.2f", $loss_per_meter * 100;
  $rx_loss_per_100f  = sprintf "%.2f", $loss_per_foot * 100;
}
elsif ($rx_len_val eq "feet") {
  $rx_cab_desc1       = $cab_desc1;
  $rx_cab_desc2       = $cab_desc2;
  $rx_cab_loss       = sprintf "%.2f", $rx_len * $loss_per_foot;
  $rx_length_m       = sprintf "%.2f", $rx_len * 0.3048; # ft to m
  $rx_length_ft      = sprintf "%.2f", $rx_len;
  $rx_loss_per_meter = sprintf "%.2f", $loss_per_meter;
  $rx_loss_per_foot  = sprintf "%.2f", $loss_per_foot;
  $rx_loss_per_100m  = sprintf "%.2f", $loss_per_meter * 100;
  $rx_loss_per_100f  = sprintf "%.2f", $loss_per_foot * 100;
}

## Diversity Antenna Transmission Line Loss
#
if ($do_div eq "yes") {
  if ($rx_div_len_val eq "feet") {
    $rx_div_loss = sprintf "%.2f", ($rx_div_len * $rx_loss_per_foot) + $rx_div_misc_cab_loss;
  }
  elsif ($rx_div_len_val eq "meters") {
    $rx_div_loss = sprintf "%.2f", ($rx_div_len * $rx_loss_per_meter) + $rx_div_misc_cab_loss;
  }
}
elsif ($do_div eq "no")  {
  $rx_div_loss = sprintf "%.2f", 0;
}

$rx_div_misc_cab_loss = sprintf "%.2f", $rx_div_misc_cab_loss;

# Receiver Transmission Line Efficiency
#
$rx_eff = sprintf "%.f", 100 / (10 ** ($rx_cab_loss / 10)); # percent

if ($rx_eff < 50) {
  $rx_eff_message = "Unacceptable Line Loss";
  $rx_eff_color = "red";
}
else {
  $rx_eff_message = "Acceptable Line Loss";
  $rx_eff_color = "blue";
}

## Receiver Connector and/or Adapter Loss
#
#$rx_con_loss = $con_rx * 0.025 * $frq_ghz;

## Total Receiver Transmission Line Loss
#
$rx_total_cable_loss = sprintf "%.2f", $rx_cab_loss + $rx_misc_cab_loss;
$rx_misc_cab_loss    = sprintf "%.2f", $rx_misc_cab_loss;
$rx_misc_gain       = sprintf "%.2f", $rx_misc_gain;

## Calculate rain absorption
#
$rate =~ tr/0-9.//csd;

if ($rain eq "A: Polar Tundra") {
  $rate = sprintf "%.1f", 15.0;
  $region = "A: Polar Tundra";
}
elsif ($rain eq "B: Polar Taiga - Moderate") {
  $rate = sprintf "%.1f", 19.0;
  $region = "B: Polar Taiga - Moderate";
}
elsif ($rain eq "C: Temperate Maritime") {
  $rate = sprintf "%.1f", 28.0;
  $region = "C: Temperate Maritime";
}
elsif ($rain eq "D1: Temperate Continental - Dry") {
  $rate = sprintf "%.1f", 37.0;
  $region = "D1: Temperate Continental - Dry";
}
elsif ($rain eq "D2: Temperate Continental - Mid") {
  $rate = sprintf "%.1f", 49.0;
  $region = "D2: Temperate Continental - Mid";
}
elsif ($rain eq "D3: Temperate Continental - Wet") {
  $rate = sprintf "%.1f", 63.0;
  $region = "D3: Temperate Continental - Wet";
}
elsif ($rain eq "E: Subtropical - Wet") {
  $rate = sprintf "%.1f", 98.0;
  $region = "E: Subtropical - Wet";
}
elsif ($rain eq "F: Subtropical - Arid") {
  $rate = sprintf "%.1f", 23.0;
  $region = "F: Subtropical - Arid";
}
elsif ($rain eq "G: Tropical - Moderate") {
  $rate = sprintf "%.1f", 67.0;
  $region = "G: Tropical - Moderate";
}
elsif ($rain eq "H: Tropical - Wet") {
  $rate = sprintf "%.1f", 147.0;
  $region = "H: Tropical - Wet";
}
else {
   $rate = sprintf "%.1f", $rate;
   $region = "User Supplied";

   if ($rate > 200) {
     $rate = 200;
   }
}

## Effective Rain Distance, ITU P.530
#
$rain_eff_km = sprintf "%.2f", (1 / (1 + ($dist_km / (35 * exp(-0.015 * $rate))))) * $dist_km;
$rain_eff_mi = sprintf "%.2f", $rain_eff_km / 1.609344;
 
## NASA Simplified Rain Attenuation
#
if ($frq_ghz >= 2.0 && $frq_ghz <= 54) {
  $nasa_a = (4.21 * (10 ** -5)) * ($frq_ghz ** 2.42);
}
elsif ($frq_ghz > 54 && $frq_ghz <= 180)  {
  $nasa_a = (4.09 * (10 ** -2)) * ($frq_ghz ** 0.669);
}
else {
  $nasa_a = 0;
}

if ($frq_ghz >= 2.0 && $frq_ghz <= 25) {
  $nasa_b = 1.41 * ($frq_ghz ** -0.0779);
}
elsif ($frq_ghz > 25 && $frq_ghz <= 164) {
  $nasa_b = 2.63 * ($frq_ghz ** -0.272);
}
else {
  $nasa_b = 0;
}

$nasa_rain_att_total = sprintf "%.3f", ($nasa_a * ($rate ** $nasa_b)) * $rain_eff_km;

## Crane Rain Attenuation Model
#
my @CRANE_TABLE = (
  [ 1000, 0.0000352, 0.880, 0.0000387, 0.912],
  [ 2000, 0.0001380, 0.923, 0.0001540, 0.963],
  [ 4000, 0.0005910, 1.075, 0.0006500, 1.121],
  [ 6000, 0.0015500, 1.265, 0.0017500, 1.308],
  [ 7000, 0.0026500, 1.312, 0.0030100, 1.332],
  [ 8000, 0.0039500, 1.310, 0.0045400, 1.327],
  [10000, 0.0088700, 1.264, 0.0101000, 1.276],
  [12000, 0.0168000, 1.200, 0.0188000, 1.217],
  [15000, 0.0335000, 1.128, 0.0367000, 1.154],
  [20000, 0.0691000, 1.065, 0.0751000, 1.099],
  [25000, 0.1130000, 1.030, 0.1240000, 1.061],
  [30000, 0.1670000, 1.000, 0.1870000, 1.021],
  [35000, 0.2330000, 0.963, 0.2630000, 0.979],
  [40000, 0.3100000, 0.929, 0.3500000, 0.939],
);

$A = 0;
$K = 0;
if ($frq_mhz >= 1000 && $frq_mhz <= 40000) {
  for my $idx (0 .. $#CRANE_TABLE - 1) {
    my ($f1, $kv1, $av1, $kh1, $ah1) = @{$CRANE_TABLE[$idx]};
    my ($f2, $kv2, $av2, $kh2, $ah2) = @{$CRANE_TABLE[$idx + 1]};
    if ($frq_mhz >= $f1 && $frq_mhz <= $f2) {
      my $frac = ($frq_mhz - $f1) / ($f2 - $f1);
      if ($polar eq "Vertical") {
        $A = $av1 + $frac * ($av2 - $av1);
        $K = 10 ** (log10($kv1) + $frac * (log10($kv2) - log10($kv1)));
      }
      else {
        $A = $ah1 + $frac * ($ah2 - $ah1);
        $K = 10 ** (log10($kh1) + $frac * (log10($kh2) - log10($kh1)));
      }
      last;
    }
  }
}

if ($rate > 0 && $A > 0 && $K > 0 && $dist_km > 0) {
  $Do = 3.8 - (0.6 * log($rate));
  $B  = 2.3 * ($rate ** -0.17);
  $c  = 0.026 - (0.03 * log($rate));
  $u  = ($Do != 0) ? (log($B * exp($c * $Do))) / $Do : 0;

  if ($dist_km <= $Do && $u != 0) {
    $VAR_A = ((exp($u * $A * $dist_km) - 1) / ($u * $A));
    $Ar = ($K * ($rate ** $A)) * $VAR_A;
    $crane_rain_att_total = sprintf "%.3f", $Ar;
    $crane_rain_att_mi    = sprintf "%.3f", $Ar / $dist_mi;
    $crane_rain_att_km    = sprintf "%.3f", $Ar / $dist_km;
  }
  elsif ($dist_km <= 22.5 && $u != 0) {
    $VAR_A = ((exp($u * $A * $Do) - 1) / ($u * $A));
    if (abs($c) < 1e-6) {
      $Ar = ($K * ($rate ** $A)) * ($VAR_A + ($B ** $A) * ($dist_km - $Do));
    }
    else {
      $VAR_B = ((($B ** $A) * exp($c * $A * $Do)) / ($c * $A));
      $VAR_C = ((($B ** $A) * exp($c * $A * $dist_km)) / ($c * $A));
      $Ar = ($K * ($rate ** $A)) * (($VAR_A - $VAR_B) + $VAR_C);
    }
    $crane_rain_att_total = sprintf "%.3f", $Ar;
    $crane_rain_att_mi    = sprintf "%.3f", $Ar / $dist_mi;
    $crane_rain_att_km    = sprintf "%.3f", $Ar / $dist_km;
  }
  elsif ($u != 0) {
    $VAR_A = ((exp($u * $A * $Do) - 1) / ($u * $A));
    if (abs($c) < 1e-6) {
      $Ar = ($K * ($rate ** $A)) * ($VAR_A + ($B ** $A) * (22.5 - $Do));
    }
    else {
      $VAR_B = ((($B ** $A) * exp($c * $A * $Do)) / ($c * $A));
      $VAR_C = ((($B ** $A) * exp($c * $A * 22.5)) / ($c * $A));
      $Ar = ($K * ($rate ** $A)) * (($VAR_A - $VAR_B) + $VAR_C);
    }
    my $Ar_total = $Ar * ($dist_km / 22.5);
    $crane_rain_att_total = sprintf "%.3f", $Ar_total;
    $crane_rain_att_mi    = sprintf "%.3f", $Ar_total / $dist_mi;
    $crane_rain_att_km    = sprintf "%.3f", $Ar_total / $dist_km;
  }
  else {
    $crane_rain_att_mi    = sprintf "%.3f", 0;
    $crane_rain_att_km    = sprintf "%.3f", 0;
    $crane_rain_att_total = sprintf "%.3f", 0;
  }
}
else {
  $crane_rain_att_mi    = sprintf "%.3f", 0;
  $crane_rain_att_km    = sprintf "%.3f", 0;
  $crane_rain_att_total = sprintf "%.3f", 0;
}

## ITU-R P.838-3 + P.530-18/19 Rain Attenuation
#
my ($itu_gamma_km, $itu_gamma_mi, $itu_r_fac, $itu_rain_eff_km, $itu_rain_eff_mi, $itu_rain_att_total) =
  (0, 0, 1.0, $dist_km, $dist_mi, 0);
my ($itu_alpha, $itu_A001, $itu_A001_circ, $itu_C0, $itu_C1, $itu_C2, $itu_C3) = (0, 0, 0, 0.12, 0, 0, 0);
my $itu_rain_valid = 0;

if ($frq_ghz >= 1.0 && $frq_ghz <= 1000.0 && $rate > 0 && $dist_km > 0) {
  $itu_rain_valid = 1;
  my $lf = log10($frq_ghz);

  my $p838_sum = sub {
    my ($terms, $m_c, $c_c) = @_;
    my $s = $m_c * $lf + $c_c;
    for my $t (@$terms) {
      my $u = ($lf - $t->[1]) / $t->[2];
      $s += $t->[0] * exp(-($u * $u));
    }
    return $s;
  };

  my @KH_T = (
    [-5.33980, -0.10008, 1.13098],
    [-0.35351,  1.26970, 0.45400],
    [-0.23789,  0.86036, 0.15354],
    [-0.94158,  0.64552, 0.16817],
  );
  my @KV_T = (
    [-3.80595,  0.56934, 0.81061],
    [-3.44965, -0.22911, 0.51059],
    [-0.39902,  0.73042, 0.11899],
    [ 0.50167,  1.07319, 0.27195],
  );
  my @AH_T = (
    [-0.14318,  1.82442, -0.55187],
    [ 0.29591,  0.77564,  0.19822],
    [ 0.32177,  0.63773,  0.13164],
    [-5.37610, -0.96230,  1.47828],
    [16.1721,  -3.29980,  3.43990],
  );
  my @AV_T = (
    [-0.07771,  2.33840, -0.76284],
    [ 0.56727,  0.95545,  0.54039],
    [-0.20238,  1.14520,  0.26809],
    [-48.2991,  0.791669, 0.116226],
    [ 48.5833,  0.791459, 0.116479],
  );

  my $kh = 10 ** $p838_sum->(\@KH_T, -0.18961,  0.71147);
  my $kv = 10 ** $p838_sum->(\@KV_T, -0.16398,  0.63297);
  my $ah =       $p838_sum->(\@AH_T,  0.67849, -1.95537);
  my $av =       $p838_sum->(\@AV_T, -0.053739, 0.83433);

  my $theta_rad = deg2rad($tr_deg // 0);
  my $cos2_th   = cos($theta_rad) ** 2;
  my $cos_2tau  = ($polar eq "Vertical") ? -1.0 : 1.0;

  my $k_p838 = ($kh + $kv + ($kh - $kv) * $cos2_th * $cos_2tau) / 2.0;
  $itu_alpha = ($kh * $ah + $kv * $av + ($kh * $ah - $kv * $av) * $cos2_th * $cos_2tau) / (2.0 * $k_p838);

  my $gamma = $k_p838 * ($rate ** $itu_alpha);
  my $denom = 0.477 * ($dist_km ** 0.633) * ($rate ** (0.073 * $itu_alpha)) * ($frq_ghz ** 0.123)
            - 10.579 * (1.0 - exp(-0.024 * $dist_km));
  my $r_fac = ($denom < 0.4) ? 2.5 : (1.0 / $denom);
  $r_fac    = 2.5 if $r_fac > 2.5;
  $r_fac    = 0.0 if $r_fac < 0.0;

  $itu_r_fac          = $r_fac;
  $itu_gamma_km       = sprintf "%.3f", $gamma;
  $itu_gamma_mi       = sprintf "%.3f", $gamma * 1.609344;
  $itu_rain_eff_km    = sprintf "%.2f", $dist_km * $r_fac;
  $itu_rain_eff_mi    = sprintf "%.2f", ($dist_km * $r_fac) / 1.609344;
  $itu_A001           = $gamma * $dist_km * $r_fac;
  my $kc_p838         = ($kh + $kv) / 2.0;
  my $ac_p838         = ($kh * $ah + $kv * $av) / (2.0 * $kc_p838);
  my $gamma_circ      = $kc_p838 * ($rate ** $ac_p838);
  my $denom_circ      = 0.477 * ($dist_km ** 0.633) * ($rate ** (0.073 * $ac_p838)) * ($frq_ghz ** 0.123)
                      - 10.579 * (1.0 - exp(-0.024 * $dist_km));
  my $r_circ          = ($denom_circ < 0.4) ? 2.5 : (1.0 / $denom_circ);
  $r_circ             = 2.5 if $r_circ > 2.5;
  $r_circ             = 0.0 if $r_circ < 0.0;
  $itu_A001_circ      = $gamma_circ * $dist_km * $r_circ;

  $itu_rain_att_total = sprintf "%.3f", $itu_A001;

  $itu_C0 = ($frq_ghz >= 10.0) ? (0.12 + 0.4 * ((log10($frq_ghz / 10.0)) ** 0.8)) : 0.12;
  $itu_C1 = (0.07 ** $itu_C0) * (0.12 ** (1.0 - $itu_C0));
  $itu_C2 = 0.855 * $itu_C0 + 0.546 * (1.0 - $itu_C0);
  $itu_C3 = 0.139 * $itu_C0 + 0.043 * (1.0 - $itu_C0);
}
else {
  $itu_gamma_km       = "0.000";
  $itu_gamma_mi       = "0.000";
  $itu_rain_eff_km    = sprintf "%.2f", 0;
  $itu_rain_eff_mi    = sprintf "%.2f", 0;
  $itu_rain_att_total = ($frq_ghz < 1.0) ? "N/A (&lt; 1 GHz)" : "0.000";
}

## Atmospheric Attenuation (oxygen loss)

#
# ITU-R P.676-3
$rt = 288.15 / (273.15 + $temp_c);
$rp = $atmos_p / 1013.25;

if ($frq_ghz <= 57) {
  # Below 57 GHz
  $oxya = (7.27 * $rt) / (($frq_ghz ** 2) + (0.351 * ($rp ** 2) * ($rt ** 2)));
  $oxyb = 7.50 / ((abs($frq_ghz - 57) ** 2) + (2.44 * ($rp ** 2) * ($rt ** 5)));
  $oxy_att_km = ($oxya + $oxyb) * ($frq_ghz ** 2) * ($rp ** 2) * ($rt ** 2) * (10 ** -3);
  $oxy_att_mi    = $oxy_att_km / 1.609344;
  $oxy_att_total = sprintf "%.3f", $oxy_att_mi * $dist_mi;
  $oxy_att_mi    = sprintf "%.4f", $oxy_att_mi;
  $oxy_att_km    = sprintf "%.4f", $oxy_att_km;

}
elsif (57 < $frq_ghz && $frq_ghz <= 63) {
  # Between 57 and 63 GHz
  $oxy_att_km    = 14.9;  # 14.9 dB per km at 60 GHz
  $oxy_att_mi    = $oxy_att_km / 1.609344;
  $oxy_att_total = sprintf "%.3f", $oxy_att_mi * $dist_mi;
  $oxy_att_mi    = sprintf "%.4f", $oxy_att_mi;
  $oxy_att_km    = sprintf "%.4f", $oxy_att_km;
}
elsif (63 <= $frq_ghz && $frq_ghz <= 350) {
  # Above 63 GHz
  $oxya = (2 * (10 ** -4)) * ($rt ** 1.5) * (1 - ((1.2 * (10 ** -5)) * ($frq_ghz ** 1.5)));
  $oxyb = 4 / (((abs($frq_ghz - 63) ** 2) + 1.5) * ($rp ** 2) * ($rt ** 5));
  $oxyc = (0.28 * ($rt ** 2)) / (((($frq_ghz - 118.75) ** 2) + 2.84) * ($rp ** 2) * ($rt ** 2));
  $oxy_att_km = ($oxya + $oxyb + $oxyc) * ($frq_ghz ** 2) * ($rp ** 2) * ($rt ** 2) * (10 ** -3);
  $oxy_att_mi = $oxy_att_km / 1.609344;
  $oxy_att_total = sprintf "%.3f", $oxy_att_mi * $dist_mi;
  $oxy_att_mi    = sprintf "%.4f", $oxy_att_mi;
  $oxy_att_km    = sprintf "%.4f", $oxy_att_km;
}

## Water Vapor Attenuation
#
$wvd =~ tr/0-9.//csd;

if (!$wvd || $wvd == 0.0) {
  my $vp_calc = ($vapor_p ne "Not Applicable") ? $vapor_p : (($rh / 100) * $es);
  $wvd = ($temp_k > 0) ? sprintf("%.2f", (216.7 * $vp_calc) / $temp_k) : sprintf("%.2f", 7.5);
}

if ($frq_ghz <= 350) {
  # ITU-R P.676-3
  $wvpa = 0.0327 * $rt;
  $wvpb = 0.00167 * (($wvd * ($rt ** 7)) / $rp);
  $wvpc = 0.00077 * ($frq_ghz ** 0.5);
  $wvpd = 3.79 / ((($frq_ghz - 22.235) ** 2) + 9.81 * ($rp ** 2) * $rt);
  $wvpe = 11.73 * $rt / ((($frq_ghz - 183.31) ** 2) + 11.85 * ($rp ** 2) * $rt);
  $wvpf = 4.01 * $rt / ((($frq_ghz - 325.153) ** 2) + 10.44 * ($rp ** 2) * $rt);

  $water_att_km    = ($wvpa + $wvpb + $wvpc + $wvpd + $wvpe + $wvpf) * ($frq_ghz ** 2) * $wvd * $rp * $rt * 0.0001;
  $water_att_mi    = $water_att_km / 1.609344;
  $water_att_total = sprintf "%.3f", $water_att_mi * $dist_mi;
  $water_att_mi    = sprintf "%.4f", $water_att_mi;
  $water_att_km    = sprintf "%.4f", $water_att_km;
}

## Fog Attenuation - NASA / 10-100 GHz 
#
if ($frq_ghz >= 5.0) {
  # Fog density, dB/km/g/m3
  $af = -1.347 + (11.152 / $frq_ghz) + (0.060 * $frq_ghz) - (0.022 * $temp_c);
  # Fog density for km visibility, g/m3
  $vis = 0.1; # visibility in km
  $M = (0.024 / $vis) ** 1.54; 
  # Total fog attenation, use same as effective rain distance
  $extent = $rain_eff_km;
  $AF = $af * $M * $extent;
  $fog_att = sprintf "%.3f", $AF;
  $fvis = sprintf "%.f", $vis * 3280.8399;
  #$fdis = sprintf "%.f", $extent / 1.609344;
  $fog_message = "(Visibility: <font color=\"blue\">$fvis</font> ft / Coverage: <font color=\"blue\">$rain_eff_mi</font> mi)";
}
elsif ($frq_ghz < 5.0) {
  $fog_att = sprintf "%.3f", 0;
  $fog_message = "";
}

# Total Atmospheric Attenuation
#
$atmos_norain = sprintf "%.2f", $oxy_att_total + $water_att_total;
$atmos_rain   = sprintf "%.2f", $oxy_att_total + $water_att_total + $crane_rain_att_total;

## Effective Isotropic Radiated Power (EIRP)
#
$eirp     = sprintf "%.2f", ($pwr_out_dbm - $tx_total_cable_loss) + $tx_misc_gain + $tx_ant_gain_dbi;
$eirp_mw  = sprintf "%.2f", 10 ** ($eirp / 10);
$eirp_w   = sprintf "%.2f", 10 ** (($eirp - 30) / 10);
$eirp_dbw = sprintf "%.2f", 10 * log10((10 ** (($eirp - 30) / 10)));
$eirp_kw  = sprintf "%.2f", (10 ** (($eirp - 30) / 10)) / 1000;
$eirp_dbk = sprintf "%.2f", (10 * log10((10 ** (($eirp - 30) / 10)))) - 30;

## RF Input to the Antenna
#
$tx_ant_input_mw = sprintf "%.2f", 10 ** ((($pwr_out_dbm - $tx_total_cable_loss) + $tx_misc_gain) / 10);
$tx_ant_input    = sprintf "%.2f", ($pwr_out_dbm - $tx_total_cable_loss) + $tx_misc_gain;

## RF Input Power, FCC Part 15.247
#
if ($tx_ant_gain_dbi == 0 || $tx_ant_gain_dbi <= 6) {
  $max_ant_pwr    = sprintf "%.2f", 30;
  $max_ant_pwr_mw = sprintf "%.2f", 10 ** (30 / 10);
}

if ($tx_ant_gain_dbi > 6) {
  $max_ant_pwr    = sprintf "%.2f", 30 - (($tx_ant_gain_dbi - 6) / 3);
  $max_ant_pwr_mw = sprintf "%.2f", 10 ** ($max_ant_pwr / 10);
}

# FCC Part 74.644/74.636 Max EIRP Check
#
# https://www.ecfr.gov/current/title-47/chapter-I/subchapter-C/part-74/subpart-F/section-74.636
if ($frq_mhz >= 2025 && $frq_mhz <= 2110) {
  $MAXEIRP = 45; # dBW
}
elsif ($frq_mhz >= 2450 && $frq_mhz <= 2484) {
  $MAXEIRP = 45; # dBW
}
elsif ($frq_mhz >= 6875 && $frq_mhz <= 7125) {
  $MAXEIRP = 55; # dBW
}
elsif ($frq_mhz >= 12700 && $frq_mhz <= 13250) {
  $MAXEIRP = 55; # dBW
}
elsif ($frq_mhz >= 17700 && $frq_mhz < 18600) {
  $MAXEIRP = 55; # dBW
}
elsif ($frq_mhz >= 18600 && $frq_mhz <= 18800) {
  $MAXEIRP = 35; # dBW
}
elsif ($frq_mhz > 18800 && $frq_mhz <= 19700) {
  $MAXEIRP = 55; # dBW
}
else {
  $MAXEIRP = "N/A";
}

if ($frq_mhz >= 1990 && $frq_mhz <= 7125) {
  $path_min = 17; # Minimum path length in kilometers
}
elsif ($frq_mhz >= 12200 && $frq_mhz <= 13250) {
  $path_min = 5; # Minimum path length in kilometers
}
else {
  $path_min = "N/A";
}

if ($path_min eq "N/A") {
  if ($MAXEIRP eq "N/A") {
    $fcc_eirp_dbm = "N/A";
    $fcc_eirp_mw  = "N/A";
    $fcc_check    = "";
  }
  else {
    $fcc_eirp_dbm = sprintf "%.2f", $MAXEIRP + 30;
    $fcc_eirp_mw  = sprintf "%.2f", 10 ** (($MAXEIRP + 30) / 10);
    $fcc_check    = ($eirp <= $fcc_eirp_dbm) ? "(EIRP Pass)" : "(EIRP Fail)";
  }
}
elsif ($path_min > 0) {
  if ($MAXEIRP eq "N/A") {
    $fcc_eirp_dbm = "N/A";
    $fcc_eirp_mw  = "N/A";
    $fcc_check    = "";
  }
  else {
    $fcc_eirp     = ($dist_km < $path_min) ? ($MAXEIRP - 20 * log10($path_min / $dist_km)) : $MAXEIRP;
    $fcc_eirp_dbm = sprintf "%.2f", $fcc_eirp + 30;
    $fcc_eirp_mw  = sprintf "%.2f", 10 ** (($fcc_eirp + 30) / 10);
    $fcc_check    = ($eirp <= $fcc_eirp_dbm) ? "(EIRP Pass)" : "(EIRP Fail)";
  }
}


## Calculate Free-Space and ITM Losses
#
$fs           = sprintf "%.2f", (20 * (log10 $frq_mhz)) + (20 * (log10 $dist_km)) + 32.447782;
$fs_rain      = sprintf "%.2f", ((20 * (log10 $frq_mhz)) + (20 * (log10 $dist_km)) + 32.447782) + $crane_rain_att_total;
$itm_rain     = sprintf "%.2f", $itm + $crane_rain_att_total;

if ($do_div eq "yes") {
  $div_itm_rain = sprintf "%.2f", $div_itm + $crane_rain_att_total;
}
else {
  $div_itm_rain = sprintf "%.2f", 0;
}

# Total Free-Space Path Loss = Free-Space + Atmospheric Losses + Misc.
$fs_pl      = sprintf "%.2f", $fs + $atmos_norain + $tx_misc_loss;
$fs_pl_rain = sprintf "%.2f", $fs + $atmos_rain + $tx_misc_loss;

# Total ITWOM Path Loss = ITM + Atmospheric Losses + Misc
if ($do_div eq "no") {
  $itm_pl          = sprintf "%.2f", $itm + $atmos_norain + $tx_misc_loss;
  $itm_pl_rain     = sprintf "%.2f", $itm + $atmos_rain + $tx_misc_loss;
  $div_itm_pl      = sprintf "%.2f", 0;
  $div_itm_pl_rain = sprintf "%.2f", 0;
}
elsif ($do_div eq "yes") {
  $itm_pl          = sprintf "%.2f", $itm + $atmos_norain + $tx_misc_loss;
  $itm_pl_rain     = sprintf "%.2f", $itm + $atmos_rain + $tx_misc_loss;
  $div_itm_pl      = sprintf "%.2f", $div_itm + $atmos_norain + $tx_misc_loss;
  $div_itm_pl_rain = sprintf "%.2f", $div_itm + $atmos_rain + $tx_misc_loss;
}

## Received Power Level - Free-Space
#
$rx_pwr       = sprintf "%.2f", ($eirp - $fs_pl) + (($rx_ant_gain_dbi + $rx_misc_gain) - $rx_total_cable_loss);
$rx_pwr_uvolt = sprintf "%.2f", (sqrt(( 10 ** ($rx_pwr / 10) / 1000) * 50)) * 1000000;

$rx_pwr_rain       = sprintf "%.2f", ($eirp - $fs_pl_rain) + (($rx_ant_gain_dbi + $rx_misc_gain) - $rx_total_cable_loss);
$rx_pwr_rain_uvolt = sprintf "%.2f", (sqrt(( 10 ** ($rx_pwr_rain / 10) / 1000) * 50)) * 1000000;

$rx_div_pwr        = sprintf "%.2f", ($eirp - $fs_pl) + (($div_ant_dbi + $rx_misc_gain) - $rx_div_loss);
$rx_div_pwr_rain   = sprintf "%.2f", ($eirp - $fs_pl_rain) + (($div_ant_dbi + $rx_misc_gain) - $rx_div_loss);

## Received Power Level - ITM
#
$rx_pwr_itm       = sprintf "%.2f", ($eirp - $itm_pl) + (($rx_ant_gain_dbi + $rx_misc_gain) - $rx_total_cable_loss);
$rx_pwr_itm_uvolt = sprintf "%.2f", (sqrt(( 10 ** ($rx_pwr_itm / 10) / 1000) * 50)) * 1000000;

$rx_pwr_itm_rain       = sprintf "%.2f", ($eirp - $itm_pl_rain) + (($rx_ant_gain_dbi + $rx_misc_gain) - $rx_total_cable_loss);
$rx_pwr_itm_rain_uvolt = sprintf "%.2f", (sqrt(( 10 ** ($rx_pwr_itm_rain / 10) / 1000) * 50)) * 1000000;

if ($do_div eq "yes") {
  $rx_div_pwr_itm       = sprintf "%.2f", ($eirp - $div_itm_pl) + (($div_ant_dbi + $rx_misc_gain) - $rx_div_loss);
  $rx_div_pwr_itm_rain  = sprintf "%.2f", ($eirp - $div_itm_pl_rain) + (($div_ant_dbi + $rx_misc_gain) - $rx_div_loss);

  $rx_div_pwr_itm_uvolt      = sprintf "%.2f", (sqrt(( 10 ** ($rx_div_pwr_itm / 10) / 1000) * 50)) * 1000000;
  $rx_div_pwr_itm_rain_uvolt = sprintf "%.2f", (sqrt(( 10 ** ($rx_div_pwr_itm_rain / 10) / 1000) * 50)) * 1000000;

}
elsif ($do_div eq "no") {
  $rx_div_pwr_itm            = "Not Applicable";
  $rx_div_pwr_itm_rain       = "Not Applicable";
  $rx_div_pwr_itm_uvolt      = "N/A";
  $rx_div_pwr_itm_rain_uvolt = "N/A";
}

## Receiver Threshold
#
$BER =~ tr/0-9.-//csd;
$BER_crit =~ tr/A-Za-z0-9.\-\ //csd;

$BER_dbm   = sprintf "%.2f", $BER; # dBm
$BER_uvolt = sprintf "%.2f", (sqrt((10 ** ($BER / 10) / 1000) * 50)) * 1000000; # dBm to uV

## Directional ITM Received Power Coverage Map (-dbm)
#
my $dir_bw = ($tx_ant_bw < 10) ? 10 : $tx_ant_bw;
my $dir_bw_note = ($tx_ant_bw < 10) ? "10° Min. Display Lobe; Actual 3 dB BW: $tx_ant_bw°" : "3 dB BW: $tx_ant_bw°";

open(my $dq, ">", "tx-dir.qth") or die "Can't open tx-dir.qth: $!\n";
  print $dq "$tx_name\n$LAT1\n$LON1\n$tx_ant_ht_ft\n";
close $dq;

open(my $dl, ">", "tx-dir.lrp") or die "Can't open tx-dir.lrp: $!\n";
  print $dl "$diecon\n$earcon\n$nunits\n$frq_mhz\n$cli\n$ant\n$si\n$ti\n$eirp dBm\n";
close $dl;

open(my $daz_fh, ">", "tx-dir.az") or die "Can't open tx-dir.az: $!\n";
  printf $daz_fh "%.2f\n", $AZSP;
  for my $deg (0 .. 360) {
    my $off = ($deg > 180) ? ($deg - 360) : $deg;
    my $v = exp(-2.0 * log(2.0) * (($off / $dir_bw) ** 2));
    $v = 0.001 if $v < 0.001;
    printf $daz_fh "%d\t%.6f\n", $deg, $v;
  }
close $daz_fh;

my $splat_tilt = -$tr_deg;
$splat_tilt = -10.0 if $splat_tilt < -10.0;
$splat_tilt =  90.0 if $splat_tilt >  90.0;
open(my $del_fh, ">", "tx-dir.el") or die "Can't open tx-dir.el: $!\n";
  printf $del_fh "%.2f\t%.2f\n", $splat_tilt, $AZSP;
  for (my $el = -10.0; $el <= 90.05; $el += 0.5) {
    my $v = exp(-2.0 * log(2.0) * (($el / $dir_bw) ** 2));
    $v = 0.001 if $v < 0.001;
    printf $del_fh "%.1f\t%.6f\n", $el, $v;
  }
close $del_fh;

my $dir_db_floor = sprintf "%.0f", ($BER_dbm - ($rx_ant_gain_dbi + $rx_misc_gain - $rx_total_cable_loss)) - 10;
$dir_db_floor = -200 if $dir_db_floor < -200;
$dir_db_floor =   40 if $dir_db_floor >   40;

my $dir_job = sub {
  open(STDOUT, ">", "/dev/null");
  open(STDERR, ">&STDOUT");
  if ($country_tx eq "United States") {
    my $hd_flag = ($quality eq "High / Slow") ? "-hd " : "";
    my $s_dir   = ($quality eq "High / Slow") ? $splatdirhd : $splatdir;
	run_splat_topo(
      "${hd_flag}-t tx-dir.qth -L $rx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -dbm -db $dir_db_floor -o DirMap -sc -png -imperial -itwom -d $s_dir",
      "$tx_name - Directional Rx Power (dBm)   $dir_bw_note   Azimuth: $AZSP°"
    );
  }
  else {
    eval {
      run_command(
        $splat, "-t", "tx-dir.qth", "-L", $rx_ant_ht_ft, "-m", $k,
        "-R", $pathdist, "-gc", $gc_ft, "-dbm", "-db", $dir_db_floor,
        "-o", "DirMap", "-sc", "-png", "-imperial", "-itwom", "-kml", "-d", $splatdir);
    };
    warn "DirMap splat failed: $@" if $@;
  }
};

my $dir_pid = fork();
if (defined $dir_pid && $dir_pid == 0) { $dir_job->(); _exit(0); }
elsif (!defined $dir_pid) { $dir_job->(); }
else { push @bg_pids, $dir_pid; }

## Directional ITM Received Power Coverage Map from RX Site (Reciprocal)
#
my $rx_dir_bw      = ($rx_ant_bw < 10) ? 10 : $rx_ant_bw;
my $rx_dir_bw_note = ($rx_ant_bw < 10) ? "10° Min. Display Lobe; Actual 3 dB BW: $rx_ant_bw°" : "3 dB BW: $rx_ant_bw°";
my $rx_eirp        = sprintf "%.2f", ($pwr_out_dbm - $rx_total_cable_loss) + $rx_misc_gain + $rx_ant_gain_dbi;

open(my $rdq, ">", "rx-dir.qth") or die "Can't open rx-dir.qth: $!\n";
  print $rdq "$rx_name\n$LAT2\n$LON2\n$rx_ant_ht_ft\n";
close $rdq;

open(my $rdl, ">", "rx-dir.lrp") or die "Can't open rx-dir.lrp: $!\n";
  print $rdl "$diecon\n$earcon\n$nunits\n$frq_mhz\n$cli\n$ant\n$si\n$ti\n$rx_eirp dBm\n";
close $rdl;

open(my $rdaz_fh, ">", "rx-dir.az") or die "Can't open rx-dir.az: $!\n";
  printf $rdaz_fh "%.2f\n", $AZLP;
  for my $deg (0 .. 360) {
    my $off = ($deg > 180) ? ($deg - 360) : $deg;
    my $v = exp(-2.0 * log(2.0) * (($off / $rx_dir_bw) ** 2));
    $v = 0.001 if $v < 0.001;
    printf $rdaz_fh "%d\t%.6f\n", $deg, $v;
  }
close $rdaz_fh;

my $rx_splat_tilt = -$rt_deg;
$rx_splat_tilt = -10.0 if $rx_splat_tilt < -10.0;
$rx_splat_tilt =  90.0 if $rx_splat_tilt >  90.0;
open(my $rdel_fh, ">", "rx-dir.el") or die "Can't open rx-dir.el: $!\n";
  printf $rdel_fh "%.2f\t%.2f\n", $rx_splat_tilt, $AZLP;
  for (my $el = -10.0; $el <= 90.05; $el += 0.5) {
    my $v = exp(-2.0 * log(2.0) * (($el / $rx_dir_bw) ** 2));
    $v = 0.001 if $v < 0.001;
    printf $rdel_fh "%.1f\t%.6f\n", $el, $v;
  }
close $rdel_fh;

my $rx_dir_db_floor = sprintf "%.0f", ($BER_dbm - ($tx_ant_gain_dbi + $tx_misc_gain - $tx_total_cable_loss)) - 10;
$rx_dir_db_floor = -200 if $rx_dir_db_floor < -200;
$rx_dir_db_floor =   40 if $rx_dir_db_floor >   40;

my $rx_dir_job = sub {
  open(STDOUT, ">", "/dev/null");
  open(STDERR, ">&STDOUT");
  if ($country_tx eq "United States") {
    my $hd_flag = ($quality eq "High / Slow") ? "-hd " : "";
    my $s_dir   = ($quality eq "High / Slow") ? $splatdirhd : $splatdir;
    run_splat_topo(
      "${hd_flag}-t rx-dir.qth -L $tx_ant_ht_ft -m $k -R $pathdist -gc $gc_ft -dbm -db $rx_dir_db_floor -o DirMapRx -sc -png -imperial -itwom -d $s_dir",
      "$rx_name - Directional Rx Power (dBm)   $rx_dir_bw_note   Azimuth: $AZLP°"
    );
  }
  else {                                                                                                                                                             
    eval {
      run_command(
        $splat, "-t", "rx-dir.qth", "-L", $tx_ant_ht_ft, "-m", $k,
        "-R", $pathdist, "-gc", $gc_ft, "-dbm", "-db", $rx_dir_db_floor,
        "-o", "DirMapRx", "-sc", "-png", "-imperial", "-itwom", "-kml", "-d", $splatdir
      );
    };
    warn "DirMapRx splat failed: $@" if $@;
  }
};

my $rx_dir_pid = fork();
if (defined $rx_dir_pid && $rx_dir_pid == 0) { $rx_dir_job->(); _exit(0); }
elsif (!defined $rx_dir_pid) { $rx_dir_job->(); }
else { push @bg_pids, $rx_dir_pid; }

## Thermal Fade Margin - Free-Space
#
if ($rx_pwr >= $BER_dbm) {
  $tfm = sprintf "%.2f", abs($BER_dbm - $rx_pwr);
}
else {
  $tfm = sprintf "%.2f", abs($BER_dbm - $rx_pwr) * -1;
}

if ($rx_pwr_rain >= $BER_dbm) {
  $tfm_rain = sprintf "%.2f", abs($BER_dbm - $rx_pwr_rain);
}
else {
  $tfm_rain = sprintf "%.2f", abs($BER_dbm - $rx_pwr_rain) * -1;
}

if ($tfm <= 0) {
  $tfm_color = "red";
}
else {
  $tfm_color = "blue";
}

if ($tfm_rain <= 0) {
  $tfm_color_rain = "red";
}
else {
  $tfm_color_rain = "blue";
}

if ($do_div eq "yes") {
  if ($rx_div_pwr >= $BER_dbm) {
    $div_tfm = sprintf "%.2f", abs($BER_dbm - $rx_div_pwr);
  }
  else {
    $div_tfm = sprintf "%.2f", abs($BER_dbm - $rx_div_pwr) * -1;
  }

  if ($rx_div_pwr_rain >= $BER_dbm) {
    $div_tfm_rain = sprintf "%.2f", abs($BER_dbm - $rx_div_pwr_rain);
  }
  else {
    $div_tfm_rain = sprintf "%.2f", abs($BER_dbm - $rx_div_pwr_rain) * -1;
  }

  if ($div_tfm <= 0) {
    $div_tfm_color = "red";
  }
  else {
    $div_tfm_color = "blue";
  }

  if ($div_tfm_rain <= 0) {
    $div_tfm_color_rain = "red";
  }
  else {
    $div_tfm_color_rain = "blue";
  }

}
else {
  $div_tfm = sprintf "%.2f", 0;
  $div_tfm_rain = sprintf "%.2f", 0;
}

## Thermal Fade Margin - ITM
#
if ($rx_pwr_itm >= $BER_dbm) {
  $tfm_itm = sprintf "%.2f", abs($BER_dbm - $rx_pwr_itm);
 }
else {
  $tfm_itm = sprintf "%.2f", ($BER_dbm - $rx_pwr_itm) * -1;
}

if ($rx_pwr_itm_rain >= $BER_dbm) {
  $tfm_itm_rain = sprintf "%.2f", abs($BER_dbm - $rx_pwr_itm_rain);
}
else {
  $tfm_itm_rain = sprintf "%.2f", ($BER_dbm - $rx_pwr_itm_rain) * -1;
}

if ($tfm_itm <= 0) {
  $tfm_itm_color = "red";
}
else {
  $tfm_itm_color = "blue";
}

if ($tfm_itm_rain <= 0) {
  $tfm_itm_color_rain = "red";
}
else {
  $tfm_itm_color_rain = "blue";
}


if ($do_div eq "yes") {
  if ($rx_div_pwr_itm >= $BER_dbm) {
    $div_tfm_itm = sprintf "%.2f", abs($BER_dbm - $rx_div_pwr_itm);
  }
  else {
    $div_tfm_itm = sprintf "%.2f", ($BER_dbm - $rx_div_pwr_itm) * -1;
  }

  if ($rx_div_pwr_itm_rain >= $BER_dbm) {
    $div_tfm_itm_rain = sprintf "%.2f", abs($BER_dbm - $rx_div_pwr_itm_rain);
  }
  else {
    $div_tfm_itm_rain = sprintf "%.2f", ($BER_dbm - $rx_div_pwr_itm_rain) * -1;
  }
   $div_tfm_color      = ($div_tfm_itm      <= 0) ? "red" : "blue";
   $div_tfm_color_rain = ($div_tfm_itm_rain <= 0) ? "red" : "blue";
}
else {
  $div_tfm_itm        = "Not Applicable";
  $div_tfm_itm_rain   = "Not Applicable";
  $div_tfm_color      = "blue";
  $div_tfm_color_rain = "blue";
}

## Vigants Composite, Dispersive, External Interference, Adjacent Channel Fade Margins - Free-Space and ITM
# 
$dfm  =~ tr/0-9.//csd;
$eifm =~ tr/0-9.//csd;
$aifm =~ tr/0-9.//csd;

$dfm  ||= 0;
$eifm ||= 0;
$aifm ||= 0;
$dfm_fs  = sprintf "%.2f", $dfm;
$eifm_fs = sprintf "%.2f", $eifm;
$aifm_fs = sprintf "%.2f", $aifm;

$cmp_fs             = composite_fm($tfm, $dfm, $eifm, $aifm);
$cmp_fs_rain        = composite_fm($tfm_rain, $dfm, $eifm, $aifm);
$cmp_itm            = composite_fm($tfm_itm, $dfm, $eifm, $aifm);
$cmp_itm_rain       = composite_fm($tfm_itm_rain, $dfm, $eifm, $aifm);
$cmp_fs_color       = ($cmp_fs <= 0) ? "red" : "blue";
$cmp_fs_rain_color  = ($cmp_fs_rain <= 0) ? "red" : "blue";
$cmp_itm_color      = ($cmp_itm <= 0) ? "red" : "blue";
$cmp_itm_rain_color = ($cmp_itm_rain <= 0) ? "red" : "blue";

if ($do_div eq "no") {
  $cmp_div_itm            = "Not Applicable";
  $cmp_div_itm_color      = "blue";
  $cmp_div_itm_rain       = "Not Applicable";
  $cmp_div_itm_rain_color = "blue";
}
elsif ($do_div eq "yes") {
  $cmp_div_itm            = composite_fm($div_tfm_itm, $dfm, $eifm, $aifm);
  $cmp_div_itm_rain       = composite_fm($div_tfm_itm_rain, $dfm, $eifm, $aifm);
  $cmp_div_itm_color      = ($cmp_div_itm <= 0) ? "red" : "blue";
  $cmp_div_itm_rain_color = ($cmp_div_itm_rain <= 0) ? "red" : "blue";
}

#################################################################################

#################################################################################
## North American Outage Calculations - Vigants
#
## One-Way - WITHOUT Spaced Vertical Antenna Diversity (Vigants/Free-Space)
# AAA
# One-way probability of outage (SES/year) for a non-diversity path
$Und_nodiv_fs = $cli_vig * ($frq_ghz / 4) * (10 ** -5) * ($dist_mi ** 3) * 10 ** -($cmp_fs / 10);
$Und_nodiv_fs_per = 100 * (1 - $Und_nodiv_fs);
$Und_nodiv_fs_rain = $cli_vig * ($frq_ghz / 4) * (10 ** -5) * ($dist_mi ** 3) * 10 ** -($cmp_fs_rain / 10); 
$Und_nodiv_fs_per_rain = 100 * (1 - $Und_nodiv_fs_rain);

if ($Und_nodiv_fs_per <= 0) {
  $Und_nodiv_fs_per = 0.00000000000;
}

if ($Und_nodiv_fs_per > 100) {
  $Und_nodiv_fs_per = 99.9999999999;
}

if ($Und_nodiv_fs_per_rain <= 0) {
  $Und_nodiv_fs_per_rain = 0.00000000000;
}

if ($Und_nodiv_fs_per_rain > 100) {
  $Und_nodiv_fs_per_rain = 99.9999999999;
}

# Bell System short-haul one-way outage objective, SES/year
$obj_nodiv_fs = 1600 * ($dist_mi / 250);
$obj_nodiv_fs_per = 100 - (100 * ($obj_nodiv_fs / 31557600));
$obj_nodiv_fs_two = (1600 * ($dist_mi / 250)) * 2;
$obj_nodiv_fs_per_two = 100 - (100 * ($obj_nodiv_fs_two / 31557600));

if ($obj_nodiv_fs_per <= 0) {
  $obj_nodiv_fs_per = 0.00000000000;
}

if ($obj_nodiv_fs_per > 100) {
  $obj_nodiv_fs_per = 99.9999999999;
}

if ($obj_nodiv_fs_per_two <= 0) {
  $obj_nodiv_fs_per_two = 0.00000000000;
}

if ($obj_nodiv_fs_per_two > 100) {
  $obj_nodiv_fs_per_two = 99.9999999999;
}

my $cfm_tmp;
$cfm_tmp = -10 * log10($obj_nodiv_fs / (0.4 * $cli_vig * $frq_ghz * $vig_temp_f * ($dist_mi ** 3)));
$obj_nodiv_fs_cfm = sprintf "%.2f", ($cfm_tmp < 0 ? 0 : $cfm_tmp);
$cfm_tmp = -10 * log10($obj_nodiv_fs_two / (0.4 * $cli_vig * $frq_ghz * $vig_temp_f * ($dist_mi ** 3)));
$obj_nodiv_fs_cfm_two = sprintf "%.2f", ($cfm_tmp < 0 ? 0 : $cfm_tmp);

# Bell System long-haul one-way outage objective, SES/year
#$obj1_nodiv_fs = 1600 * ($dist_mi / 2000);
$obj1_nodiv_fs = 1600 * ($dist_mi / 4000);
$obj1_nodiv_fs_per = 100 - (100 * ($obj1_nodiv_fs / 31557600));
#$obj1_nodiv_fs_two = (1600 * ($dist_mi / 2000)) * 2;
$obj1_nodiv_fs_two = (1600 * ($dist_mi / 4000)) * 2;
$obj1_nodiv_fs_per_two = 100 - (100 * ($obj1_nodiv_fs_two / 31557600));

if ($obj1_nodiv_fs_per <= 0) {
  $obj1_nodiv_fs_per = 0.00000000000;
}

if ($obj1_nodiv_fs_per > 100) {
  $obj1_nodiv_fs_per = 99.9999999999;
}

if ($obj1_nodiv_fs_per_two <= 0) {
  $obj1_nodiv_fs_per_two = 0.00000000000;
}

if ($obj1_nodiv_fs_per_two > 100) {
  $obj1_nodiv_fs_per_two = 99.9999999999;
}

$cfm_tmp = -10 * log10($obj1_nodiv_fs / (0.4 * $cli_vig * $frq_ghz * $vig_temp_f * ($dist_mi ** 3)));
$obj1_nodiv_fs_cfm = sprintf "%.2f", ($cfm_tmp < 0 ? 0 : $cfm_tmp);
$cfm_tmp = -10 * log10($obj1_nodiv_fs_two / (0.4 * $cli_vig * $frq_ghz * $vig_temp_f * ($dist_mi ** 3)));
$obj1_nodiv_fs_cfm_two = sprintf "%.2f", ($cfm_tmp < 0 ? 0 : $cfm_tmp);

# ITU-R high-grade reference one-way outage objective, SES/year
$obj2_nodiv_fs = ((0.00054 * ($dist_km / 2500)) * 2680000) * 3 * ($vig_temp_f / 50);
$obj2_nodiv_fs_per = 100 - (100 * ($obj2_nodiv_fs / 31557600));
$obj2_nodiv_fs_two = (((0.00054 * ($dist_km / 2500)) * 2680000) * 3 * ($vig_temp_f / 50)) * 2;
$obj2_nodiv_fs_per_two = 100 - (100 * ($obj2_nodiv_fs_two / 31557600));

if ($obj2_nodiv_fs_per <= 0) {
  $obj2_nodiv_fs_per = 0.00000000000;
}

if ($obj2_nodiv_fs_per > 100) {
  $obj2_nodiv_fs_per = 99.9999999999;
}

if ($obj2_nodiv_fs_per_two <= 0) {
  $obj2_nodiv_fs_per_two = 0.00000000000;
}

if ($obj2_nodiv_fs_per_two > 100) {
  $obj2_nodiv_fs_per_two = 99.9999999999;
}

$cfm_tmp = -10 * log10($obj2_nodiv_fs / (0.4 * $cli_vig * $frq_ghz * $vig_temp_f * ($dist_mi ** 3)));
$obj2_nodiv_fs_cfm = sprintf "%.2f", ($cfm_tmp < 0 ? 0 : $cfm_tmp);
$cfm_tmp = -10 * log10($obj2_nodiv_fs_two / (0.4 * $cli_vig * $frq_ghz * $vig_temp_f * ($dist_mi ** 3)));
$obj2_nodiv_fs_cfm_two = sprintf "%.2f", ($cfm_tmp < 0 ? 0 : $cfm_tmp);

# Annual outage, SES/yr, assume an approx 3 month fade season 
$SES_nodiv_fs_mo = $Und_nodiv_fs * 2680000; # SES per month (2680000 seconds)
$SES_nodiv_fs_yr = $SES_nodiv_fs_mo * 3 * ($vig_temp_f / 50); # SES per year over a 3-month fade season
$SES_nodiv_fs_per = 100 - (100 * ($SES_nodiv_fs_yr / 31557600));
$SES_nodiv_fs_mo_rain = $Und_nodiv_fs_rain * 2680000; # SES per month (2680000 seconds)
$SES_nodiv_fs_yr_rain = $SES_nodiv_fs_mo_rain * 3 * ($vig_temp_f / 50); # SES per year over a 3-month fade season
$SES_nodiv_fs_per_rain = 100 - (100 * ($SES_nodiv_fs_yr_rain / 31557600));

if ($SES_nodiv_fs_per <= 0) {
  $SES_nodiv_fs_per = "0.00000000000";
  $SES_nodiv_fs_yr = 31557600;
}

if ($SES_nodiv_fs_per >= 100) {
  $SES_nodiv_fs_per = "99.9999999999";
  $SES_nodiv_fs_yr = 0;
}

if ($SES_nodiv_fs_per_rain <= 0) {
  $SES_nodiv_fs_per_rain = "0.00000000000";
  $SES_nodiv_fs_yr_rain = 31557600;
}

if ($SES_nodiv_fs_per_rain >= 100) {
  $SES_nodiv_fs_per_rain = "99.9999999999";
  $SES_nodiv_fs_yr_rain = 0;
}

# Turn SES into minutes/hours/days
if ($SES_nodiv_fs_yr < 60) {
  $worst_nodiv_fs_yr =  sprintf "%.2f", $SES_nodiv_fs_yr;
  $worst_nodiv_fs_yr_val = "seconds";
}
elsif ($SES_nodiv_fs_yr >= 60 && $SES_nodiv_fs_yr < 3600) {
  $worst_nodiv_fs_yr =  sprintf "%.2f", $SES_nodiv_fs_yr / 60;
  $worst_nodiv_fs_yr_val = "minutes";
}
elsif ($SES_nodiv_fs_yr >= 3600 && $SES_nodiv_fs_yr < 86400) {
  $worst_nodiv_fs_yr =  sprintf "%.2f", $SES_nodiv_fs_yr / 3600;
  $worst_nodiv_fs_yr_val = "hours";

}
elsif ($SES_nodiv_fs_yr >= 86400) {
  $worst_nodiv_fs_yr =  sprintf "%.2f", $SES_nodiv_fs_yr / 86400;
  $worst_nodiv_fs_yr_val = "days";
}

# Turn SES into minutes/hours/days
if ($SES_nodiv_fs_yr_rain < 60) {
  $worst_nodiv_fs_yr_rain =  sprintf "%.2f", $SES_nodiv_fs_yr_rain;
  $worst_nodiv_fs_yr_val_rain = "seconds";
}
elsif ($SES_nodiv_fs_yr_rain >= 60 && $SES_nodiv_fs_yr_rain < 3600) {
  $worst_nodiv_fs_yr_rain =  sprintf "%.2f", $SES_nodiv_fs_yr_rain / 60;
  $worst_nodiv_fs_yr_val_rain = "minutes";
}
elsif ($SES_nodiv_fs_yr_rain >= 3600 && $SES_nodiv_fs_yr_rain < 86400) {
  $worst_nodiv_fs_yr_rain =  sprintf "%.2f", $SES_nodiv_fs_yr_rain / 3600;
  $worst_nodiv_fs_yr_val_rain = "hours";

}
elsif ($SES_nodiv_fs_yr_rain >= 86400) {
  $worst_nodiv_fs_yr_rain =  sprintf "%.2f", $SES_nodiv_fs_yr_rain / 86400;
  $worst_nodiv_fs_yr_val_rain = "days";
}

$SES_nodiv_fs_yr = sprintf "%.2f", $SES_nodiv_fs_yr;
$SES_nodiv_fs_per = sprintf "%.10f", $SES_nodiv_fs_per;
$SES_nodiv_fs_yr_rain = sprintf "%.2f", $SES_nodiv_fs_yr_rain;
$SES_nodiv_fs_per_rain = sprintf "%.10f", $SES_nodiv_fs_per_rain;
$obj_nodiv_fs = sprintf "%.2f", $obj_nodiv_fs;
$obj_nodiv_fs_per = sprintf "%.10f", $obj_nodiv_fs_per;
$obj_nodiv_fs_two = sprintf "%.2f", $obj_nodiv_fs_two;
$obj_nodiv_fs_per_two = sprintf "%.10f", $obj_nodiv_fs_per_two;
$obj1_nodiv_fs = sprintf "%.2f", $obj1_nodiv_fs;
$obj1_nodiv_fs_per = sprintf "%.10f", $obj1_nodiv_fs_per;
$obj1_nodiv_fs_two = sprintf "%.2f", $obj1_nodiv_fs_two;
$obj1_nodiv_fs_per_two = sprintf "%.10f", $obj1_nodiv_fs_per_two;
$obj2_nodiv_fs = sprintf "%.2f", $obj2_nodiv_fs;
$obj2_nodiv_fs_per = sprintf "%.10f", $obj2_nodiv_fs_per;
$obj2_nodiv_fs_two = sprintf "%.2f", $obj2_nodiv_fs_two;
$obj2_nodiv_fs_per_two = sprintf "%.10f", $obj2_nodiv_fs_per_two;
$Und_nodiv_fs_per = sprintf "%.10f", $Und_nodiv_fs_per;
$Und_nodiv_fs_per_rain = sprintf "%.10f", $Und_nodiv_fs_per_rain;

##############################################################################################################################
## One-Way - WITHOUT Spaced Vertical Antenna Diversity (Vigants/ITWOMv3)
# BBB 
# One-way probability of outage (SES/year) for a non-diversity path
$Und_nodiv_itm          = $cli_vig * ($frq_ghz / 4) * (10 ** -5) * ($dist_mi ** 3) * 10 ** -($cmp_itm / 10);
$Und_nodiv_itm_per      = 100 * (1 - $Und_nodiv_itm);
$Und_nodiv_itm_rain     = $cli_vig * ($frq_ghz / 4) * (10 ** -5) * ($dist_mi ** 3) * 10 ** -($cmp_itm_rain / 10);
$Und_nodiv_itm_per_rain = 100 * (1 - $Und_nodiv_itm_rain);

if ($Und_nodiv_itm_per <= 0) {
  $Und_nodiv_itm_per = "0.00000000000";
}

if ($Und_nodiv_itm_per > 100) {
  $Und_nodiv_itm_per = "99.9999999999";
}

if ($Und_nodiv_itm_per_rain <= 0) {
  $Und_nodiv_itm_per_rain = "0.00000000000";
}

if ($Und_nodiv_itm_per_rain > 100) {
  $Und_nodiv_itm_per_rain = "99.9999999999";
}

# Annual outage, SES/yr, assume an approx 3 month fade season 
$SES_nodiv_itm_mo = $Und_nodiv_itm * 2680000; # SES per month (2680000 seconds)
$SES_nodiv_itm_yr = $SES_nodiv_itm_mo * 3 * ($vig_temp_f / 50); # SES per year over a 3-month fade season
$SES_nodiv_itm_per = 100 - (100 * ($SES_nodiv_itm_yr / 31557600));

$SES_nodiv_itm_mo_rain  = $Und_nodiv_itm_rain * 2680000; # SES per month (2680000 seconds)
$SES_nodiv_itm_yr_rain  = $SES_nodiv_itm_mo_rain * 3 * ($vig_temp_f / 50); # SES per year over a 3-month fade season
$SES_nodiv_itm_per_rain = 100 - (100 * ($SES_nodiv_itm_yr_rain / 31557600));

if ($SES_nodiv_itm_per <= 0) {
  $SES_nodiv_itm_per = "0.00000000000";
  $SES_nodiv_itm_yr = 31557600;
}

if ($SES_nodiv_itm_per > 100) {
  $SES_nodiv_itm_per = "99.9999999999";
  $SES_nodiv_itm_yr = 0;
}

if ($SES_nodiv_itm_per_rain <= 0) {
  $SES_nodiv_itm_per_rain = "0.00000000000";
  $SES_nodiv_itm_yr_rain = 31557600;
}

if ($SES_nodiv_itm_per_rain > 100) {
  $SES_nodiv_itm_per_rain = "99.9999999999";
  $SES_nodiv_itm_yr_rain = 0;
}

# Turn SES into minutes/hours/days - no rain
if ($SES_nodiv_itm_yr < 60) {
  $worst_nodiv_itm_yr =  sprintf "%.2f", $SES_nodiv_itm_yr;
  $worst_nodiv_itm_yr_val = "seconds";
}
elsif ($SES_nodiv_itm_yr >= 60 && $SES_nodiv_itm_yr < 3600) {
  $worst_nodiv_itm_yr =  sprintf "%.2f", $SES_nodiv_itm_yr / 60;
  $worst_nodiv_itm_yr_val = "minutes";
}
elsif ($SES_nodiv_itm_yr >= 3600 && $SES_nodiv_itm_yr < 86400) {
  $worst_nodiv_itm_yr =  sprintf "%.2f", $SES_nodiv_itm_yr / 3600;
  $worst_nodiv_itm_yr_val = "hours";

}
elsif ($SES_nodiv_itm_yr >= 86400) {
  $worst_nodiv_itm_yr =  sprintf "%.2f", $SES_nodiv_itm_yr / 86400;
  $worst_nodiv_itm_yr_val = "days";
}

# Turn SES into minutes/hours/days - rain
if ($SES_nodiv_itm_yr_rain < 60) {
  $worst_nodiv_itm_yr_rain =  sprintf "%.2f", $SES_nodiv_itm_yr_rain;
  $worst_nodiv_itm_yr_val_rain = "seconds";
}
elsif ($SES_nodiv_itm_yr_rain >= 60 && $SES_nodiv_itm_yr_rain < 3600) {
  $worst_nodiv_itm_yr_rain =  sprintf "%.2f", $SES_nodiv_itm_yr_rain / 60;
  $worst_nodiv_itm_yr_val_rain = "minutes";
}
elsif ($SES_nodiv_itm_yr_rain >= 3600 && $SES_nodiv_itm_yr_rain < 86400) {
  $worst_nodiv_itm_yr_rain =  sprintf "%.2f", $SES_nodiv_itm_yr_rain / 3600;
  $worst_nodiv_itm_yr_val_rain = "hours";

}
elsif ($SES_nodiv_itm_yr_rain >= 86400) {
  $worst_nodiv_itm_yr_rain =  sprintf "%.2f", $SES_nodiv_itm_yr_rain / 86400;
  $worst_nodiv_itm_yr_val_rain = "days";
}

$SES_nodiv_itm_yr       = sprintf "%.2f", $SES_nodiv_itm_yr;
$SES_nodiv_itm_per      = sprintf "%.10f", $SES_nodiv_itm_per;
$SES_nodiv_itm_yr_rain  = sprintf "%.2f", $SES_nodiv_itm_yr_rain;
$SES_nodiv_itm_per_rain = sprintf "%.10f", $SES_nodiv_itm_per_rain;

## Impossible Links
#
if ($cmp_itm <= 0) {
  $SES_nodiv_itm_yr = sprintf "%.2f", 31557600;
  $SES_nodiv_itm_per = sprintf "%.10f", 0;
  $worst_nodiv_itm_yr = "365.25";
  $worst_nodiv_itm_yr_val = "days";
}

if ($cmp_itm_rain <= 0) {
  $SES_nodiv_itm_yr_rain = sprintf "%.2f", 31557600;
  $SES_nodiv_itm_per_rain = sprintf "%.10f", 0;
  $worst_nodiv_itm_yr_rain = "365.25";
  $worst_nodiv_itm_yr_val_rain = "days";
}

if ($do_div eq "yes") {
  if ($div_tfm_itm <= 0) {
    $div_tfm_color = "red";
  }
  if ($div_tfm_itm_rain <= 0) {
    $div_tfm_color_rain = "red";
  }
}
elsif ($do_div eq "no") {
  $div_tfm_color = "blue";
  $div_tfm_color_rain = "blue";
}

## One-Way - WITH Spaced Vertical Antenna Diversity (Vigants/ITWOMv3)
# DDD
# One-way probability of outage (SES/year) for a space diversity path
if ($do_div eq "yes") {
        
  # Vigants space diversity improvement factor
  # $V = 1 for same gain antennas
  $V = ($div_ant_dbi == $rx_ant_gain_dbi) ? 1 : (10 ** (($div_ant_dbi - $rx_ant_gain_dbi) / 20));

  # No Rain
  $Und_nodiv_itm = $cli_vig * ($frq_ghz / 4) * (10 ** -5) * ($dist_mi ** 3) * 10 ** -($cmp_itm / 10);
  $Isd_itm = 7 * (10 ** -5) * $frq_ghz * ($V ** 2) * ($div_ft ** 2) * (10 ** ($cmp_div_itm / 10)) / $dist_mi;
  $Isd_itm_db = (10 * log10($frq_ghz)) + (20 * log10($div_ft)) + (20 * log10($V)) - (10 * log10($dist_mi)) - 41.55 + $cmp_div_itm;
  $Isd_itm = sprintf "%.1f", $Isd_itm;
  $Isd_itm_db = sprintf "%.1f", $Isd_itm_db;

  if ($Isd_itm > 1.0) {
    
    $Isd_message_itm = "(Will Improve Reliability)";
    $Und_div_itm = $Und_nodiv_itm / $Isd_itm;

    # Annual outage, SES/yr, assume an approx 3 month fade season
    $SES_div_itm_mo = $Und_div_itm * 2680000; # SES per month (2680000 seconds)
    $SES_div_itm_yr = $SES_div_itm_mo * 3 * ($vig_temp_f / 50); # SES per year over a 3-month fade season
    $SES_div_itm_per = 100 - (100 * ($SES_div_itm_yr / 31557600));

    if ($SES_div_itm_per <= 0) {
     $SES_div_itm_per = 0.00000000000;
	 $SES_div_itm_yr = 31557600;
    }

    if ($SES_div_itm_per >= 100) {
      $SES_div_itm_per = 99.9999999999;
	  $SES_div_itm_yr = 0;
    }

	# Turn SES into minutes/hours/days
    if ($SES_div_itm_yr < 60) {
      $worst_div_itm_yr =  sprintf "%.2f", $SES_div_itm_yr;
      $worst_div_itm_yr_val = "seconds";
    }
    elsif ($SES_div_itm_yr >= 60 && $SES_div_itm_yr < 3600) {
      $worst_div_itm_yr =  sprintf "%.2f", $SES_div_itm_yr / 60;
      $worst_div_itm_yr_val = "minutes";
    }
    elsif ($SES_div_itm_yr >= 3600 && $SES_div_itm_yr < 86400) {
      $worst_div_itm_yr =  sprintf "%.2f", $SES_div_itm_yr / 3600;
      $worst_div_itm_yr_val = "hours";
    }
    elsif ($SES_div_itm_yr >= 86400) {
      $worst_div_itm_yr =  sprintf "%.2f", $SES_div_itm_yr / 86400;
      $worst_div_itm_yr_val = "days";
    }

	$SES_div_itm_yr = sprintf "%.2f", $SES_div_itm_yr;
    $SES_div_itm_per = sprintf "%.10f", $SES_div_itm_per;
	$Isd_color = "blue";
  }
  elsif ($Isd_itm <= 1.0) {
    # Use One-Way - WITHOUT Spaced Vertical Antenna Diversity (Vigants/ITWOMv3) values
    $Isd_message_itm = "(Will Not Improve Reliability)";
	$Isd_itm = sprintf "%.1f", $Isd_itm;
	$Isd_itm_db = sprintf "%.1f", $Isd_itm_db;
    $SES_div_itm_yr = $SES_nodiv_itm_yr;
    $SES_div_itm_per = $SES_nodiv_itm_per;
    $worst_div_itm_yr = $worst_nodiv_itm_yr; 
    $worst_div_itm_yr_val = $worst_nodiv_itm_yr_val;
	$Isd_color = "red";
  }
  
  # With Rain

  $Und_nodiv_itm_rain = $cli_vig * ($frq_ghz / 4) * (10 ** -5) * ($dist_mi ** 3) * 10 ** -($cmp_itm_rain / 10);
  $Isd_itm_rain = 7 * (10 ** -5) * $frq_ghz * ($V ** 2) * ($div_ft ** 2) * (10 ** ($cmp_div_itm_rain / 10)) / $dist_mi;
  $Isd_itm_db_rain = (10 * log10($frq_ghz)) + (20 * log10($div_ft)) + (20 * log10($V)) - (10 * log10($dist_mi)) - 41.55 + $cmp_div_itm_rain;
  $Isd_itm_rain = sprintf "%.1f", $Isd_itm_rain;
  $Isd_itm_db_rain = sprintf "%.1f", $Isd_itm_db_rain;

  if ($Isd_itm_rain > 1.0) {

    $Isd_message_itm_rain = "(Will Improve Reliability)";
    $Und_div_itm_rain = $Und_nodiv_itm_rain / $Isd_itm_rain;

    # Annual outage, SES/yr, assume an approx 3 month fade season
    $SES_div_itm_mo_rain = $Und_div_itm_rain * 2680000; # SES per month (2680000 seconds)
    $SES_div_itm_yr_rain = $SES_div_itm_mo_rain * 3 * ($vig_temp_f / 50); # SES per year over a 3-month fade season
    $SES_div_itm_per_rain = 100 - (100 * ($SES_div_itm_yr_rain / 31557600));

    if ($SES_div_itm_per_rain <= 0) {
     $SES_div_itm_per_rain = 0.00000000000;
     $SES_div_itm_yr_rain = 31557600;
    }

    if ($SES_div_itm_per_rain >= 100) {
      $SES_div_itm_per_rain = 99.9999999999;
      $SES_div_itm_yr_rain = 0;
    }

    # Turn SES into minutes/hours/days
    if ($SES_div_itm_yr_rain < 60) {
      $worst_div_itm_yr_rain =  sprintf "%.2f", $SES_div_itm_yr_rain;
      $worst_div_itm_yr_val_rain = "seconds";
    }
    elsif ($SES_div_itm_yr_rain >= 60 && $SES_div_itm_yr_rain < 3600) {
      $worst_div_itm_yr_rain =  sprintf "%.2f", $SES_div_itm_yr_rain / 60;
      $worst_div_itm_yr_val_rain = "minutes";
    }
    elsif ($SES_div_itm_yr_rain >= 3600 && $SES_div_itm_yr_rain < 86400) {
      $worst_div_itm_yr_rain =  sprintf "%.2f", $SES_div_itm_yr_rain / 3600;
      $worst_div_itm_yr_val_rain = "hours";
    }
    elsif ($SES_div_itm_yr_rain >= 86400) {
      $worst_div_itm_yr_rain =  sprintf "%.2f", $SES_div_itm_yr_rain / 86400;
      $worst_div_itm_yr_val_rain = "days";
    }

    $Isd_itm_rain = sprintf "%.1f", $Isd_itm_rain;
	$Isd_itm_db_rain = sprintf "%.1f", $Isd_itm_db_rain;
    $SES_div_itm_yr_rain = sprintf "%.2f", $SES_div_itm_yr_rain;
    $SES_div_itm_per_rain = sprintf "%.10f", $SES_div_itm_per_rain;
	$Isd_color_rain = "blue";

  }
  elsif ($Isd_itm_rain <= 1.0) {
    # Use One-Way - WITHOUT Spaced Vertical Antenna Diversity (Vigants/ITWOMv3) values
    $Isd_message_itm_rain = "(Will Not Improve Reliability)";
    $SES_div_itm_yr_rain = $SES_nodiv_itm_yr_rain;
    $SES_div_itm_per_rain = $SES_nodiv_itm_per_rain;
    $worst_div_itm_yr_rain = $worst_nodiv_itm_yr_rain; 
    $worst_div_itm_yr_val_rain = $worst_nodiv_itm_yr_val_rain;
	$Isd_color_rain = "red";
  }
}
elsif ($do_div eq "no") {
  $Isd_itm = "Not Applicable";
  $Isd_message_itm = "";
  $Isd_itm_db_rain = "N/A";
  $Isd_itm_db = "N/A";
  $SES_div_itm_yr = "Not Applicable";
  $SES_div_itm_per = "Not Applicable";
  $worst_div_itm_yr = "Not Applicable";
  $worst_div_itm_yr_val = "";
  $Isd_itm_rain = "Not Applicable";
  $Isd_message_itm_rain = "";
  $SES_div_itm_yr_rain = "Not Applicable";
  $SES_div_itm_per_rain = "Not Applicable";
  $worst_div_itm_yr_rain = "Not Applicable";
  $worst_div_itm_yr_val_rain = "";
  $Isd_color = "blue";
  $Isd_color_rain = "blue";
}

## Frequency Diversity Improvement Factor - Vigants
# EEE
#
if ($frq_ghz_div >= 0.020 && $frq_ghz_div <= 2.0) {
		
  # Frequency diversity is mostly used above 2 GHz
  $do_frq_div = "no";
  $frq_ghz_div = "(Must Be Above 2 GHz)";
  $Ifd_itm = "Not Applicable";
  $Ifd_message_itm = "";
  $Ifd_color = "blue";
  $df = "N/A";
}
elsif ($frq_ghz_div > 2.0) {

  $do_frq_div = "yes";

  $df = sprintf "%.4f", abs($frq_ghz_div - $frq_ghz);

  if ($df > 0.5) {
    $df = 0.5; # use 0.5 GHz deltaF
  }

  $df_mhz = sprintf "%.2f", $df * 1000;

  # No Rain
  $Ifd_itm = 50 * $df * (10 ** ($cmp_itm / 10)) / (($frq_ghz ** 2) * $dist_mi);

  if ($Ifd_itm > 1.0) {

    $Und_nodiv_itm = $cli_vig * ($frq_ghz / 4) * (10 ** -5) * ($dist_mi ** 3) * 10 ** -($cmp_itm / 10);
    $Und_frq_div_itm = $Und_nodiv_itm / $Ifd_itm;
    $SES_frq_div_mo_itm = $Und_frq_div_itm * 2680000; # SES per month (2680000 seconds)
    $SES_frq_div_yr_itm =  $SES_frq_div_mo_itm * 3 * ($vig_temp_f / 50); # SES per year over a 3-month fade season
    $SES_frq_div_itm_per = 100 - (100 * ($SES_frq_div_yr_itm / 31557600));

	if ($SES_frq_div_itm_per <= 0) {
      $SES_frq_div_itm_per = sprintf "%.10f", 0.0;
	  $SES_frq_div_yr_itm = 31557600;
    }

    if ($SES_frq_div_itm_per >= 100) {
      $SES_frq_div_itm_per = sprintf "%.10f", 99.999999999;
	  $SES_frq_div_yr_itm = 0;
    }

	# Turn SES into minutes/hours/days
    if ($SES_frq_div_yr_itm < 60) {
      $worst_frq_div_mo_itm =  sprintf "%.2f", $SES_frq_div_yr_itm;
      $worst_frq_div_mo_itm_val = "seconds";
    }
    elsif ($SES_frq_div_yr_itm >= 60 && $SES_frq_div_yr_itm < 3600) {
      $worst_frq_div_mo_itm =  sprintf "%.2f", $SES_frq_div_yr_itm / 60;
      $worst_frq_div_mo_itm_val = "minutes";
    }
    elsif ($SES_frq_div_yr_itm >= 3600 && $SES_frq_div_yr_itm < 86400) {
      $worst_frq_div_mo_itm =  sprintf "%.2f", $SES_frq_div_yr_itm / 3600;
      $worst_frq_div_mo_itm_val = "hours";
    }
    elsif ($SES_frq_div_yr_itm >= 86400) {
      $worst_frq_div_mo_itm =  sprintf "%.2f", $SES_frq_div_yr_itm / 86400;
      $worst_frq_div_mo_itm_val = "days";
    }

	$SES_frq_div_itm_per = sprintf "%.10f", abs($SES_frq_div_itm_per);
	$SES_frq_div_yr_itm = sprintf "%.2f", $SES_frq_div_yr_itm;
    $Ifd_message_itm = "(Will Improve Reliability)";
    $Ifd_itm = sprintf "%.1f", $Ifd_itm;
	$Ifd_color = "blue";
  }
  elsif ($Ifd_itm <= 1.0) {
    $Ifd_message_itm = "(Will Not Improve Reliability)";
    $Ifd_itm = sprintf "%.1f", $Ifd_itm;
	$Ifd_color = "red";
	$df_mhz = sprintf "%.2f", $df * 1000;
	$SES_frq_div_itm_per = $SES_nodiv_itm_per;
	$SES_frq_div_yr_itm = $SES_nodiv_itm_yr;
	$worst_frq_div_mo_itm = $worst_nodiv_itm_yr;
	$worst_frq_div_mo_itm_val = $worst_nodiv_itm_yr_val;
  }
  
  # With Rain
  $Ifd_itm_rain = 50 * $df * (10 ** ($cmp_itm_rain / 10)) / (($frq_ghz ** 2) * $dist_mi);

  if ($Ifd_itm_rain > 1.0) {

    $Und_nodiv_itm_rain = $cli_vig * ($frq_ghz / 4) * (10 ** -5) * ($dist_mi ** 3) * 10 ** -($cmp_itm_rain / 10);
    $Und_frq_div_itm_rain = $Und_nodiv_itm_rain / $Ifd_itm_rain;
    $SES_frq_div_mo_itm_rain = $Und_frq_div_itm_rain * 2680000; # SES per month (2680000 seconds)
    $SES_frq_div_yr_itm_rain =  $SES_frq_div_mo_itm_rain * 3 * ($vig_temp_f / 50); # SES per year over a 3-month fade season
    $SES_frq_div_itm_per_rain = 100 - (100 * ($SES_frq_div_yr_itm_rain / 31557600));

    if ($SES_frq_div_itm_per_rain <= 0) {
      $SES_frq_div_itm_per_rain = sprintf "%.10f", 0.0;
      $SES_frq_div_yr_itm_rain = 31557600;
    }

    if ($SES_frq_div_itm_per_rain >= 100) {
      $SES_frq_div_itm_per_rain = sprintf "%.10f", 99.999999999;
      $SES_frq_div_yr_itm_rain = 0;
    }

    # Turn SES into minutes/hours/days
    if ($SES_frq_div_yr_itm_rain < 60) {
      $worst_frq_div_mo_itm_rain =  sprintf "%.2f", $SES_frq_div_yr_itm_rain;
      $worst_frq_div_mo_itm_val_rain = "seconds";
    }
    elsif ($SES_frq_div_yr_itm_rain >= 60 && $SES_frq_div_yr_itm_rain < 3600) {
      $worst_frq_div_mo_itm_rain =  sprintf "%.2f", $SES_frq_div_yr_itm_rain / 60;
      $worst_frq_div_mo_itm_val_rain = "minutes";
    }
    elsif ($SES_frq_div_yr_itm_rain >= 3600 && $SES_frq_div_yr_itm_rain < 86400) {
      $worst_frq_div_mo_itm_rain =  sprintf "%.2f", $SES_frq_div_yr_itm_rain / 3600;
      $worst_frq_div_mo_itm_val_rain = "hours";
    }
    elsif ($SES_frq_div_yr_itm_rain >= 86400) {
      $worst_frq_div_mo_itm_rain =  sprintf "%.2f", $SES_frq_div_yr_itm_rain / 86400;
      $worst_frq_div_mo_itm_val_rain = "days";
    }

    $SES_frq_div_itm_per_rain = sprintf "%.10f", abs($SES_frq_div_itm_per_rain);
    $SES_frq_div_yr_itm_rain = sprintf "%.2f", $SES_frq_div_yr_itm_rain;
    $Ifd_message_itm_rain = "(Will Improve Reliability)";
    $Ifd_itm_rain = sprintf "%.1f", $Ifd_itm_rain;
    $Ifd_color_rain = "blue";
  }
  elsif ($Ifd_itm_rain <= 1.0) {
    $Ifd_message_itm_rain = "(Will Not Improve Reliability)";
    $Ifd_itm_rain = sprintf "%.1f", $Ifd_itm_rain;
    $Ifd_color_rain = "red";
    $SES_frq_div_itm_per_rain = $SES_nodiv_itm_per_rain;
    $SES_frq_div_yr_itm_rain = $SES_nodiv_itm_yr_rain;
    $worst_frq_div_mo_itm_rain = $worst_nodiv_itm_yr_rain;
    $worst_frq_div_mo_itm_val_rain = $worst_nodiv_itm_yr_val_rain;
  }
}
else {
  $do_frq_div = "no";
  $frq_ghz_div = "Not Applicable";
  $df_mhz = "N/A";
  $Ifd_itm = "Not Applicable";
  $Ifd_message_itm = "";
  $Ifd_color = "blue";
  $SES_frq_div_yr_itm = "Not Applicable";
  $SES_frq_div_itm_per = "Not Applicable";
  $worst_frq_div_mo_itm = "Not Applicable";
  $worst_frq_div_mo_itm_val = "";
  $Ifd_itm_rain = "Not Applicable";
  $Ifd_color_rain = "blue";
  $Ifd_message_itm_rain = "";
  $SES_frq_div_yr_itm_rain = "Not Applicable";
  $SES_frq_div_itm_per_rain = "Not Applicable";
  $worst_frq_div_mo_itm_rain = "Not Applicable";
  $worst_frq_div_mo_itm_val_rain = "";
}

if ($do_frq_div eq "yes") {

  if ($do_div eq "yes") {
    # Hybrid (Space+Frequency) Improvement Factor
    $Ihd_itm = sprintf "%.1f", $Ifd_itm * $Isd_itm;  

    if ($Ihd_itm > 1) {

      $Und_hyb_div_itm = $Und_nodiv_itm / $Ihd_itm;
      $SES_hyb_div_mo_itm = $Und_hyb_div_itm * 2680000; # SES per month (2680000 seconds)
      $SES_hyb_div_yr_itm = $SES_hyb_div_mo_itm * 3 * ($vig_temp_f / 50); # SES per year over a 3-month fade season
      $SES_hyb_div_itm_per = 100 - (100 * ($SES_hyb_div_yr_itm / 31557600));

	  if ($SES_hyb_div_itm_per < 0) {
        $SES_hyb_div_itm_per = sprintf "%.10f", 0.0;
		$SES_hyb_div_yr_itm = 31557600;
      }

      if ($SES_hyb_div_itm_per > 100) {
        $SES_hyb_div_itm_per = sprintf "%.10f", 99.999999999;
		$SES_hyb_div_yr_itm = 0;
      }

	  # Turn SES into minutes/hours/days
      if ($SES_hyb_div_yr_itm < 60) {
        $worst_hyb_div_yr_itm =  sprintf "%.2f", $SES_hyb_div_yr_itm;
        $worst_hyb_div_yr_itm_val = "seconds";
      }
      elsif ($SES_hyb_div_yr_itm >= 60 && $SES_hyb_div_yr_itm < 3600) {
        $worst_hyb_div_yr_itm =  sprintf "%.2f", $SES_hyb_div_yr_itm / 60;
        $worst_hyb_div_yr_itm_val = "minutes";
      }
      elsif ($SES_hyb_div_yr_itm >= 3600 && $SES_hyb_div_yr_itm < 86400) {
        $worst_hyb_div_yr_itm =  sprintf "%.2f", $SES_hyb_div_yr_itm / 3600;
        $worst_hyb_div_yr_itm_val = "hours";
      }
      elsif ($SES_hyb_div_yr_itm >= 86400) {
        $worst_hyb_div_yr_itm =  sprintf "%.2f", $SES_hyb_div_yr_itm / 86400;
        $worst_hyb_div_yr_itm_val = "days";
      }

	  $SES_hyb_div_itm_per = sprintf "%.10f", abs($SES_hyb_div_itm_per);
      $SES_hyb_div_yr_itm = sprintf "%.2f", $SES_hyb_div_yr_itm;
	  $Ihd_itm = sprintf "%.1f", $Ihd_itm;
	  $Ihd_message = "(Will Improve Reliability)";
	  $Ihd_color = "blue";
    }
	elsif ($Ihd_itm <= 1) {
	  $Ihd_message = "(Will Not Improve Reliability)";
	  $Ihd_itm = sprintf "%.1f", $Ihd_itm;
	  $SES_hyb_div_yr_itm = "Not Applicable";
	  $SES_hyb_div_itm_per = "Not Applicable";
	  $worst_hyb_div_yr_itm = "Not Applicable";
	  $worst_hyb_div_yr_itm_val = "";
	  $Ihd_color = "red";
    }
  }
  elsif ($do_div eq "no") {
    $SES_hyb_div_itm_per = "Not Applicable";
    $SES_hyb_div_yr_itm = "Not Applicable";
    $Ihd_itm = "Not Applicable";
    $Ihd_message = "";
    $worst_hyb_div_yr_itm = "Not Applicable";
    $worst_hyb_div_yr_itm_val = "";
	$Ihd_color = "blue";
  }
}

if ($do_frq_div eq "no") {
  $SES_hyb_div_itm_per = "Not Applicable";
  $SES_hyb_div_yr_itm = "Not Applicable";
  $Ihd_itm = "Not Applicable";
  $Ihd_message = "";
  $worst_hyb_div_yr_itm = "Not Applicable";
  $worst_hyb_div_yr_itm_val = "";
  $Ihd_color = "blue";
}

## ITU-R P.530-18/19 Multipath Fade Occurrence Factor & Outage
#  (Uses LogK.csv & dN75.csv in $p530_dir when present; falls back to P.530-15/16 analytical formula)
#
my ($p530_method, $p530_K, $p530_p0, $p530_dn75, $p530_hc, $p530_ht, $p530_vsr) = ("", 0, 0, 0, 0, 0, 0);

my $mid_lat = ($LAT1 + $LAT2) / 2.0;
my $mid_lon = ($LON1_geo + $LON2_geo) / 2.0;

# Mean raw terrain elevation ht (m AMSL, excluding Earth bulge) from profile-k.gp
my ($ht_sum_ft, $ht_cnt) = (0, 0);
if (open(my $pkf, "<", "profile-k.gp")) {
  while (<$pkf>) {
    chomp;
    my (undef, $elev_ft) = split;
    if (defined $elev_ft) {
      $ht_sum_ft += $elev_ft;
      $ht_cnt++;
    }
  }
  close $pkf;
}
$p530_ht = ($ht_cnt > 0) ? (($ht_sum_ft / $ht_cnt) * 0.3048) : (($tx_elv_m + $rx_elv_m) / 2.0);

# Lower antenna altitude hL (m AMSL) & path inclination |ep| (mrad)
my $p530_hl = ($tx_ant_ht_ov_m < $rx_ant_ht_ov_m) ? $tx_ant_ht_ov_m : $rx_ant_ht_ov_m;
my $p530_ep = ($dist_km > 0) ? (abs($tx_ant_ht_ov_m - $rx_ant_ht_ov_m) / $dist_km) : 0;

# Mean path terrain clearance hc (m), ITU-R P.530 Eq. (6)
$p530_hc = (($tx_ant_ht_ov_m + $rx_ant_ht_ov_m) / 2.0) - (($dist_km ** 2) / 102.0) - $p530_ht;

# Bilinear lookup helper for ITU-R P.530 0.25-deg CSV grids
my $p530_csv_lookup = sub {
  my ($dir, $lat, $lon) = @_;
  my $logk_file = "$dir/LogK.csv";
  my $dn75_file = "$dir/dN75.csv";
  return undef unless -f $logk_file && -f $dn75_file;

  my (@lats, @lons);
  if (-f "$dir/LatitudeQuarterDegree.csv" && open(my $laf, "<", "$dir/LatitudeQuarterDegree.csv")) {
    while (<$laf>) {
      chomp;
      s/\r//g;
      my ($v) = split(/[,;\s]+/, $_, 2);
      push @lats, ($v + 0) if defined $v && $v ne "";
    }
    close $laf;
  }
  else {
    @lats = map { 90.0 - 0.25 * $_ } (0 .. 720);
  }

  if (-f "$dir/LongitudeQuarterDegree.csv" && open(my $lof, "<", "$dir/LongitudeQuarterDegree.csv")) {
    chomp(my $line = <$lof> // "");
    $line =~ s/\r//g;
    close $lof;
    @lons = map { $_ + 0 } grep { $_ ne "" } split(/[,;\s]+/, $line);
  }
  else {
    @lons = map { -180.0 + 0.25 * $_ } (0 .. 1440);
  }

  return undef unless @lats >= 2 && @lons >= 2;

  # Normalize longitude to match grid convention (-180..180 vs 0..360)
  my $q_lon = $lon;
  if ($lons[0] >= 0 && $lons[-1] > 180) {
    $q_lon += 360.0 while $q_lon < 0;
    $q_lon -= 360.0 while $q_lon >= 360.0;
  }

  my $find_bracket = sub {
    my ($arr, $val) = @_;
    my $n = $#$arr;
    my $asc = ($arr->[-1] >= $arr->[0]) ? 1 : 0;
    if ($asc) {
      return (0, 0, 0.0)   if $val <= $arr->[0];
      return ($n, $n, 0.0) if $val >= $arr->[$n];
      for my $i (0 .. $n - 1) {
        if ($val >= $arr->[$i] && $val <= $arr->[$i + 1]) {
          my $span = $arr->[$i + 1] - $arr->[$i];
          my $frac = ($span != 0) ? (($val - $arr->[$i]) / $span) : 0.0;
          return ($i, $i + 1, $frac);
        }
      }
    }
    else {
      return (0, 0, 0.0)   if $val >= $arr->[0];
      return ($n, $n, 0.0) if $val <= $arr->[$n];
      for my $i (0 .. $n - 1) {
        if ($val <= $arr->[$i] && $val >= $arr->[$i + 1]) {
          my $span = $arr->[$i] - $arr->[$i + 1];
          my $frac = ($span != 0) ? (($arr->[$i] - $val) / $span) : 0.0;
          return ($i, $i + 1, $frac);
        }
      }
    }
    return (0, 0, 0.0);
  };

  my ($r0, $r1, $tr) = $find_bracket->(\@lats, $lat);
  my ($c0, $c1, $tc) = $find_bracket->(\@lons, $q_lon);

  my $interp_file = sub {
    my ($path) = @_;
    open(my $fh, "<", $path) or return undef;
    my ($row0_vals, $row1_vals);
    my $idx = 0;
    while (my $ln = <$fh>) {
      if ($idx == $r0 || $idx == $r1) {
        chomp $ln;
        $ln =~ s/\r//g;
        my @cols = split(/,/, $ln);
        $row0_vals = \@cols if $idx == $r0;
        $row1_vals = \@cols if $idx == $r1;
        last if $idx >= $r1;
      }
      $idx++;
    }
    close $fh;
    return undef unless $row0_vals && $row1_vals;
    return undef unless defined $row0_vals->[$c0] && defined $row0_vals->[$c1]
                     && defined $row1_vals->[$c0] && defined $row1_vals->[$c1];

    my $q00 = $row0_vals->[$c0] + 0;
    my $q01 = $row0_vals->[$c1] + 0;
    my $q10 = $row1_vals->[$c0] + 0;
    my $q11 = $row1_vals->[$c1] + 0;
    return (1 - $tr) * (1 - $tc) * $q00
         + (1 - $tr) * $tc       * $q01
         + $tr       * (1 - $tc) * $q10
         + $tr       * $tc       * $q11;
  };

  my $logk = $interp_file->($logk_file);
  my $dn75 = $interp_file->($dn75_file);
  return undef unless defined $logk && defined $dn75;
  return ($logk, $dn75);
};

my $scalar_tanh = sub {
  my ($x) = @_;
  return  1.0 if $x > 20.0;
  return -1.0 if $x < -20.0;
  my $e2 = exp(2.0 * $x);
  return ($e2 - 1.0) / ($e2 + 1.0);
};

my ($grid_logk, $grid_dn75) = $p530_csv_lookup->($p530_dir, $mid_lat, $mid_lon);

if (defined $grid_logk && defined $grid_dn75) {
  $p530_method = "ITU-R P.530-18/19 (LogK/dN75 Grid)";
  $p530_K      = 10 ** $grid_logk;
  $p530_dn75   = ($grid_dn75 > 0) ? $grid_dn75 : 0.0;

  if ($dist_km > 5.0) {
    my $vsr_lim = ($p530_dn75 * ($dist_km ** 1.5) * ($frq_ghz ** 0.5)) / 24730.0;
    my $vsr_raw = ($p530_dn75 > 0)
      ? ((($p530_dn75 / 50.0) ** 1.8) * exp(-$p530_hc / (2.5 * sqrt($dist_km))))
      : 0.0;
    $p530_vsr = ($vsr_raw < $vsr_lim) ? $vsr_raw : $vsr_lim;
    $p530_vsr = 0.0 if $p530_vsr < 0.0;

    my $exp_term = -0.376 * $scalar_tanh->(($p530_hc - 147.0) / 125.0)
                   - 0.334 * ($p530_ep ** 0.39)
                   - 0.00027 * $p530_hl
                   + 17.85 * $p530_vsr;

    $p530_p0 = $p530_K * ($dist_km ** 3.51) * (($frq_ghz ** 2 + 13.0) ** 0.447) * (10 ** $exp_term);
  }
}
else {
  # Analytical fallback (ITU-R P.530-15/16) when LogK.csv / dN75.csv are not installed
  $p530_method = "ITU-R P.530-15/16 (Analytical Fallback)";
  my $cli_s = $climate   // "";
  my $hum_s = $rough_hum // "";
  my $est_dn1;
  if ($cli_s eq "Equatorial" || $hum_s eq "Coastal, Very Humid Areas") {
    $est_dn1 = -600;
  }
  elsif ($cli_s eq "Maritime Subtropical" || $cli_s eq "Maritime Temperate, Oversea" || $hum_s eq "Non-Coastal, Humid Areas") {
    $est_dn1 = -450;
  }
  elsif ($cli_s eq "Desert" || $hum_s eq "Dry Areas") {
    $est_dn1 = -200;
  }
  else {
    $est_dn1 = -350;
  }
  my $p530_sa = ($check4 eq "yes" && $rough_m > 0) ? $rough_m : $rough_calc_m;
  $p530_K = (10 ** (-4.4 - 0.0027 * $est_dn1)) * ((10.0 + $p530_sa) ** -0.46);
  if ($dist_km > 5.0) {
    $p530_p0 = $p530_K * ($dist_km ** 3.4) * ((1.0 + $p530_ep) ** -1.03) * ($frq_ghz ** 0.8) * (10 ** (-0.00076 * $p530_hl));
  }
}

# Worst-month to average annual conversion DeltaG (ITU-R P.530 §2.3.4)
my $mid_lat_abs = abs($mid_lat);
my $cos2lat     = abs(cos(deg2rad(2.0 * $mid_lat_abs))) ** 0.7;
my $lat_term    = ($mid_lat_abs <= 45.0) ? (1.1 + $cos2lat) : (1.1 - $cos2lat);
$lat_term       = 0.01 if $lat_term < 0.01;
my $p530_dG     = 10.5 - 5.6 * log10($lat_term) - 2.7 * log10($dist_km > 0 ? $dist_km : 1.0) + 1.7 * log10(1.0 + $p530_ep);
$p530_dG        = 10.8 if $p530_dG > 10.8;

my $calc_p530_outage = sub {
  my ($p0_pct, $fade_margin_db) = @_;
  return (0.0, 100.0, 0.0, 100.0, "0.00", "seconds", 0.0) if $p0_pct <= 0 || $dist_km <= 5.0;

  my $pw_pct = $p0_pct * (10 ** (-$fade_margin_db / 10.0));
  $pw_pct = 100.0 if $pw_pct > 100.0;
  $pw_pct = 0.0   if $pw_pct < 0.0;

  my $pa_pct = $pw_pct * (10 ** (-$p530_dG / 10.0));
  $pa_pct = 100.0 if $pa_pct > 100.0;
  $pa_pct = 0.0   if $pa_pct < 0.0;

  my $wm_rel   = 100.0 - $pw_pct;
  my $ann_rel  = 100.0 - $pa_pct;
  my $ann_secs = ($pa_pct / 100.0) * 31557600.0;

  my ($dur_val, $dur_unit);
  if ($ann_secs < 60) {
    $dur_val = sprintf "%.2f", $ann_secs;          $dur_unit = "seconds";
  }
  elsif ($ann_secs < 3600) {
    $dur_val = sprintf "%.2f", $ann_secs / 60;     $dur_unit = "minutes";
  }
  elsif ($ann_secs < 86400) {
    $dur_val = sprintf "%.2f", $ann_secs / 3600;   $dur_unit = "hours";
  }
  else {
    $dur_val = sprintf "%.2f", $ann_secs / 86400;  $dur_unit = "days";
  }

  return ($pw_pct, $wm_rel, $pa_pct, $ann_rel, $dur_val, $dur_unit, $ann_secs);
};

my ($p530_pw, $p530_wm_rel, $p530_pa, $p530_ann_rel, $p530_dur, $p530_dur_unit, $p530_ann_s) =
  $calc_p530_outage->($p530_p0, $cmp_itm);
my ($p530_pw_rain, $p530_wm_rel_rain, $p530_pa_rain, $p530_ann_rel_rain, $p530_dur_rain, $p530_dur_unit_rain, $p530_ann_s_rain) =
  $calc_p530_outage->($p530_p0, $cmp_itm_rain);

my $p530_K_str      = sprintf "%.3E", $p530_K;
my $p530_p0_str     = sprintf "%.4f", $p530_p0;
my $p530_ep_str     = sprintf "%.2f", $p530_ep;
my $p530_hl_str     = sprintf "%.1f", $p530_hl;
my $p530_hc_str     = sprintf "%.1f", $p530_hc;
my $p530_dn75_str   = sprintf "%.2f", $p530_dn75;
my $p530_vsr_str    = sprintf "%.4f", $p530_vsr;
my $p530_dG_str     = sprintf "%.2f", $p530_dG;
my $p530_wm_rel_s   = sprintf "%.8f", $p530_wm_rel;
my $p530_wm_rel_rs  = sprintf "%.8f", $p530_wm_rel_rain;
my $p530_ann_rel_s  = sprintf "%.8f", $p530_ann_rel;
my $p530_ann_rel_rs = sprintf "%.8f", $p530_ann_rel_rain;
my $p530_ann_s_str  = sprintf "%.2f", $p530_ann_s;
my $p530_ann_rs_str = sprintf "%.2f", $p530_ann_s_rain;
my $p530_geom_note  = (defined $grid_logk)
  ? "dN75: <font color=\"blue\">$p530_dn75_str</font>, v<sub>sr</sub>: <font color=\"blue\">$p530_vsr_str</font>, h<sub>c</sub>: <font color=\"blue\">$p530_hc_str</font> m, |&epsilon;<sub>p</sub>|: <font color=\"blue\">$p530_ep_str</font> mrad, h<sub>L</sub>: <font color=\"blue\">$p530_hl_str</font> m"
  : "|&epsilon;<sub>p</sub>|: <font color=\"blue\">$p530_ep_str</font> mrad, h<sub>L</sub>: <font color=\"blue\">$p530_hl_str</font> m (Fallback - install LogK.csv/dN75.csv in $p530_dir)";

## Foliage Loss
# ITU
$depth = 5; # Foliage depth in meters
$foli_loss = 0.2 * ($frq_mhz ** 0.3) * ($depth ** 0.6); # Loss in dB
$foli_m  = sprintf "%.3f", ($foli_loss / 5); # Loss in dB/m
$foli_ft = sprintf "%.3f", ($foli_loss / 5) / 3.2808399;

## RF Safety - FCC Limits for General Population/Uncontrolled Exposure and Occupational/Controlled Exposure
#
if ($frq_mhz >= 0.3 && $frq_mhz <= 1.34) {
  $std1 = 100.0; # Power Density (S) mW/cm2 - General
  $std2 = 100.0; # Power Density (S) mW/cm2 - Occupational
}
elsif ($frq_mhz > 1.34 && $frq_mhz <= 30.0) {
  $std1 = 180.0 / ($frq_mhz ** 2); # Power Density (S) mW/cm2 - General
  $std2 = 900.0 / ($frq_mhz ** 2);
}
elsif ($frq_mhz > 30.0 && $frq_mhz <= 300.0) {
  $std1 = 0.2; # Power Density (S) mW/cm2 - General
  $std2 = 1.0;
}
elsif ($frq_mhz > 300.0 && $frq_mhz <= 1500.0) {
  $std1 = $frq_mhz / 1500; # Power Density (S) mW/cm2 - General
  $std2 = $frq_mhz / 300; 
}
elsif ($frq_mhz > 1500.0 && $frq_mhz < 100000.0) {
  $std1 = 1.0; # Power Density (S) mW/cm2 - General
  $std2 = 5.0;
}
else {
  $std1 = 1.0; # Power Density (S) mW/cm2 - General
  $std2 = 5.0;
}

$rf_safe_eirp    = $tx_ant_input_mw * (10 ** ($tx_ant_gain_dbi / 10));
$rf_safe_dx      = $tx_ant_ht_ft * 30.48; # ft to cm
$pwrdens         = (0.64 * $rf_safe_eirp) / (pi * ($rf_safe_dx ** 2));
$rf_safe_pwrdens = sprintf "%.4f", int(($pwrdens * 10000) + 0.5) / 10000;

$dx1    = (sqrt((0.64 * $rf_safe_eirp) / ($std1 * pi))) / 30.48;
$dx1    = int(($dx1 * 10) + 0.5) / 10;
$dx1_ft = sprintf "%.2f", $dx1;
$dx1_m  = sprintf "%.2f", $dx1 * 0.3048;
$std1   = sprintf "%.2f", int(($std1 * 100) + 0.5) / 100;

$dx2    = (sqrt((0.64 * $rf_safe_eirp) / ($std2 * pi))) / 30.48;
$dx2    = int(($dx2 * 10) + 0.5) / 10;
$dx2_ft = sprintf "%.2f", $dx2;
$dx2_m  = sprintf "%.2f", $dx2 * 0.3048;
$std2   = sprintf "%.2f", int(($std2 * 100) + 0.5) / 100;


## Grazing Angle
#
$ae   = 6378.137 * $k; # Earth radius with k-factor, km
$gr_m = ($dist_km ** 2) / (4 * $ae * (($tx_ant_ht_ov_m / 1000) + ($rx_ant_ht_ov_m / 1000)));
$gr_c = abs($tx_ant_ht_ov_m - $rx_ant_ht_ov_m) / ($tx_ant_ht_ov_m + $rx_ant_ht_ov_m);        

$gr_x = ((3 * $gr_c) / 2) * sqrt(($gr_m * 3) / (($gr_m + 1) ** 3));
$gr_y = cos((pi / 3) + (1 / 3) * safe_acos($gr_x));
$gr_b = (2 * sqrt(($gr_m + 1) / ($gr_m * 3))) * $gr_y;

$graze    = (($tx_ant_ht_ov_m + $rx_ant_ht_ov_m) / $dist_km) * ((1 - $gr_m) * (1 + ($gr_b ** 2)));
$graze_mr = sprintf "%.2f", $graze; # millirad
$graze_dg = sprintf "%.2f", $graze * 0.0572958; # millirad to degree

## GTE Lenkurt - Path Reflection Point
#
if ($k_str eq "Infinity") {
  if ($tx_ant_ht_ft >= $rx_ant_ht_ft) {
    $grazing_dis    = ($rx_ant_ht_ft / ($rx_ant_ht_ft + $tx_ant_ht_ft)) * $dist_mi;
	$grazing_k      = "Not Applicable";
    $grazing_dis_mi = sprintf "%.2f", $grazing_dis;
    $grazing_dis_km = sprintf "%.2f", $grazing_dis * 1.609344;
  }
  elsif ($rx_ant_ht_ft > $tx_ant_ht_ft) {
    $grazing_dis    = ($tx_ant_ht_ft / ($tx_ant_ht_ft + $rx_ant_ht_ft)) * $dist_mi;
	$grazing_k      = "Not Applicable";
    $grazing_dis_mi = sprintf "%.2f", $grazing_dis;
    $grazing_dis_km = sprintf "%.2f", $grazing_dis * 1.609344;
  }
}
else {
  if ($tx_ant_ht_ft >= $rx_ant_ht_ft) {
	$X = $tx_ant_ht_ft / ($dist_mi ** 2);
    $Y = $rx_ant_ht_ft / ($dist_mi ** 2);
    $grazing_k      = sprintf "%.2f", 1 / (1.5 * ($X + $Y + 2 * sqrt($X * $Y)));
    $grazing_dis    = (1 / (1 + sqrt($Y / $X))) * $dist_mi;
    $grazing_dis_mi = sprintf "%.2f", $grazing_dis;
    $grazing_dis_km = sprintf "%.2f", $grazing_dis * 1.609344;
  }
  elsif ($rx_ant_ht_ft > $tx_ant_ht_ft) {
    $X = $tx_ant_ht_ft / ($dist_mi ** 2);
    $Y = $rx_ant_ht_ft / ($dist_mi ** 2);
    $grazing_k      = sprintf "%.2f", 1 / (1.5 * ($X + $Y + 2 * sqrt($X * $Y)));
    $grazing_dis    = (1 / (1 + sqrt($Y / $X))) * $dist_mi;
    $grazing_dis_mi = sprintf "%.2f", $grazing_dis;
    $grazing_dis_km = sprintf "%.2f", $grazing_dis * 1.609344;
  }
}

## Path Reflection Point
#
# From Boithias (1987) and George Kizer's book
# 
# h1 = physical height of the antenna at one end of the path above the reflection point physical height
# h1 = physical height of the antenna at the other end of the path above the reflection point physical height
# D = total path distance
# d1 = distance from one end of the path to the reflection point
# d2 =  distance from the other end of the path to the reflection point
# B = normalized distance from the center of the path to the reflection  point (-1 to +1)
# units should be in meters and radians

if ($tx_ant_ht_m >= $rx_ant_ht_m) {
  $h1 = $tx_ant_ht_m;
  $h2 = $rx_ant_ht_m
}
elsif ($rx_ant_ht_m > $tx_ant_ht_m) {
  $h1 = $rx_ant_ht_m;
  $h2 = $tx_ant_ht_m
}

$C = ($h1 - $h2) / ($h1 + $h2);
$M = (($dist_km * 1000) ** 2) / (4 * 6378137 * $k * ($h1 + $h2));
$B = (2 * sqrt(($M + 1) / (3 * $M))) * (cos((pi / 3) + ((1 / 3) * safe_acos(((3 * $C) / 2) * sqrt((3 * $M) / (($M + 1) ** 3))))));
$d1 = (($dist_km * 1000) / 2) * (1 + $B);
$d2 = ($dist_km * 1000) - $d1;

my $d1_tx = ($tx_ant_ht_m >= $rx_ant_ht_m) ? $d1 : $d2;
$grazing_dis_mi = sprintf "%.2f", $d1_tx * 0.0006213712;
$grazing_dis_km = sprintf "%.2f", $d1_tx / 1000;


#$angle_of_incid = sprintf "%.2f", rad2deg((($h1 + $h2) / ($dist_km * 1000)) * (1 - $M * (1 + ($B ** 2))));

# Direct path
$Id = sqrt((($dist_km * 1000) ** 2) + (($h1 - $h2) ** 2));
# Indirect path
$Ii = sqrt((($dist_km * 1000) ** 2) + (($h1 + $h2) ** 2));
# Phase difference between paths
$phase_delta = (($Ii - $Id) / $wav_m) * (2 * pi);

# Relative signal amplitude
$L = 1; # reflection coefficient
$Arx = sqrt(((1 + $L * cos($phase_delta)) ** 2) + (($L * sin($phase_delta)) ** 2));

if ($Arx >= 1) {
  $Arx_mess = "(Received Signal O.K.)";
}
elsif ($Arx < 1) {
  $Arx_mess = "(Received Signal Diminished)";
}

$fade_depth = sprintf "%.2f", ($Arx > 0 ? (20 * log10($Arx)) : -99.99);
$phase_delta = sprintf "%.2f", rad2deg($phase_delta);

## Smooth Earth Diffraction Loss
# ITU Rec. P.526-14

# For horizontal polarization at all frequencies, and for vertical polarization above 20 MHz over land
# or 300 MHz over sea, Beta may be taken as equal to 1
$Beta = 1;
$ae   = 6378.137 * $k; # Earth radius with k-factor, km

$X  = 2.188 * $Beta * ($frq_mhz ** (1/3)) * ($ae ** -(2/3)) * $dist_km;
$Y1 = 0.009575 * $Beta * ($frq_mhz ** (2/3)) * ($ae ** -(1/3)) * $rx_ant_ht_m;
$Y2 = 0.009575 * $Beta * ($frq_mhz ** (2/3)) * ($ae ** -(1/3)) * $tx_ant_ht_m;

if ($X >= 1.6) {
  $FX = 11 + (10 * log10($X)) - (17.6 * $X);
}
elsif ($X < 1.6) {
  $FX = (-20 * log10($X)) - (5.6488 * ($X ** 1.425));
}

$B1 = $Beta * $Y1;
$B2 = $Beta * $Y2;

if ($B1 > 2) {
  $GY1 = 17.6 * (($B1 - 1.1) ** (1/2)) - (5 * log10($B1 - 1.1)) - 8;
}
elsif ($B1 <= 2) {
  $GY1 = 20 * log10($B1 + (0.1 * ($B1 ** 3)));
}

if ($B2 > 2) {
  $GY2 = 17.6 * (($B2 - 1.1) ** (1/2)) - (5 * log10($B2 - 1.1)) - 8;
}
elsif ($B2 <= 2) {
  $GY2 = 20 * log10($B2 + (0.1 * ($B2 ** 3)));
}

my $raw_diff = -($FX + $GY1 + $GY2);
$diff_loss = sprintf "%.2f", ($raw_diff > 0 ? $raw_diff : 0);


## Ideal Fade Margin
#
my $min_fade_raw = log10(((0.9995 - 1) / (-2.5 * 2 * $cli_vig * $frq_ghz * ($dist_mi ** 3) * (10 ** -6)))) * -10;
$min_fade = sprintf "%.2f", ($min_fade_raw < 0 ? 0 : $min_fade_raw);

## Amplitude Dispersion Fading
# 
# From "Digital Microave Radio - Engineering Fundamentals" NEC, MSD-3003
# Relates to fading prediction on FDM/video (analog) links
if ($check4 eq "yes") {
  $fade_rough_calc_m = $rough_m;
}
elsif ($check4 eq "no") {
  if ($rough_calc_m < 6) {
    $fade_rough_calc_m = 6;
  }
  elsif ($rough_calc_m > 42) {
    $fade_rough_calc_m = 42;
  }
  else {
    $fade_rough_calc_m = $rough_calc_m;
  }
}

my $d_den = ($dist_km > 10.5) ? log10($dist_km / 10) : log10(1.05);

# ITM Non-Div - Without Rain Loss
$amp1 = 0.002088 * ((10 ** -($cmp_itm / 20)) ** 2) * $frq_ghz * ($dist_km ** 3) * ($fade_rough_calc_m ** -1.27) * $cli_vig;

if ($amp1 >= 99) {
  $amp1 = (100 - (2.37 * ($fade_rough_calc_m ** -1.27) * $cli_vig * (10 ** ($cmp_itm / 7.88)))) / $d_den;
}

# ITM Non-Div - With Rain Loss
$amp2 = 0.002088 * ((10 ** -($cmp_itm_rain / 20)) ** 2) * $frq_ghz * ($dist_km ** 3) * ($fade_rough_calc_m ** -1.27) * $cli_vig;

if ($amp2 >= 99) {
  $amp2 = (100 - (2.37 * ($fade_rough_calc_m ** -1.27) * $cli_vig * (10 ** ($cmp_itm_rain / 7.88)))) / $d_den;
}

# Free-Space Non-Div - Without Rain Loss
$amp3 = 0.002088 * ((10 ** -($cmp_fs / 20)) ** 2) * $frq_ghz * ($dist_km ** 3) * ($fade_rough_calc_m ** -1.27) * $cli_vig;

if ($amp3 >= 99) {
  $amp3 = (100 - (2.37 * ($fade_rough_calc_m ** -1.27) * $cli_vig * (10 ** ($cmp_fs / 7.88)))) / $d_den;
}

# Free-Space Non-Div - With Rain Loss
$amp4 = 0.002088 * ((10 ** -($cmp_fs_rain / 20)) ** 2) * $frq_ghz * ($dist_km ** 3) * ($fade_rough_calc_m ** -1.27) * $cli_vig;

if ($amp4 >= 99) {
  $amp4 = (100 - (2.37 * ($fade_rough_calc_m ** -1.27) * $cli_vig * (10 ** ($cmp_fs_rain / 7.88)))) / $d_den;
}

$amp1_fade_s = ($amp1 / 100) * 31557600;
$amp2_fade_s = ($amp2 / 100) * 31557600;
$amp3_fade_s = ($amp3 / 100) * 31557600;
$amp4_fade_s = ($amp4 / 100) * 31557600;

# Turn amplitude dispersion fade outage into minutes/hours/days
if ($amp1_fade_s < 60) {
  $worst_amp_fade  = sprintf "%.2f", $amp1_fade_s;
  $worst_amp_fade_val = "seconds";
}
elsif ($amp1_fade_s >= 60 && $amp1_fade_s < 3600) {
  $worst_amp_fade = sprintf "%.2f", $amp1_fade_s / 60;
  $worst_amp_fade_val = "minutes";
}
elsif ($amp1_fade_s >= 3600 && $amp1_fade_s < 86400) {
  $worst_amp_fade =  sprintf "%.2f", $amp1_fade_s / 3600;
  $worst_amp_fade_val = "hours";

}
elsif ($amp1_fade_s >= 86400) {
  $worst_amp_fade =  sprintf "%.2f", $amp1_fade_s / 86400;
  $worst_amp_fade_val = "days";
}

# Turn amplitude dispersion fade outage into minutes/hours/days
if ($amp2_fade_s < 60) {
  $worst_amp_fade_rain  = sprintf "%.2f", $amp2_fade_s;
  $worst_amp_fade_rain_val = "seconds";
}
elsif ($amp2_fade_s >= 60 && $amp2_fade_s < 3600) {
  $worst_amp_fade_rain = sprintf "%.2f", $amp2_fade_s / 60;
  $worst_amp_fade_rain_val = "minutes";
}
elsif ($amp2_fade_s >= 3600 && $amp2_fade_s < 86400) {
  $worst_amp_fade_rain =  sprintf "%.2f", $amp2_fade_s / 3600;
  $worst_amp_fade_rain_val = "hours";

}
elsif ($amp2_fade_s >= 86400) {
  $worst_amp_fade_rain =  sprintf "%.2f", $amp2_fade_s / 86400;
  $worst_amp_fade_rain_val = "days";
}

# Turn amplitude dispersion fade outage into minutes/hours/days
if ($amp3_fade_s < 60) {
  $worst_amp_fade_fs = sprintf "%.2f", $amp3_fade_s;
  $worst_amp_fade_fs_val = "seconds";
}
elsif ($amp3_fade_s >= 60 && $amp3_fade_s < 3600) {
  $worst_amp_fade_fs = sprintf "%.2f", $amp3_fade_s / 60;
  $worst_amp_fade_fs_val = "minutes";
}
elsif ($amp3_fade_s >= 3600 && $amp3_fade_s < 86400) {
  $worst_amp_fade_fs = sprintf "%.2f", $amp3_fade_s / 3600;
  $worst_amp_fade_fs_val = "hours";

}
elsif ($amp3_fade_s >= 86400) {
  $worst_amp_fade_fs = sprintf "%.2f", $amp3_fade_s / 86400;
  $worst_amp_fade_fs_val = "days";
}

# Turn amplitude dispersion fade outage into minutes/hours/days
if ($amp4_fade_s < 60) {
  $worst_amp_fade_fs_rain = sprintf "%.2f", $amp4_fade_s;
  $worst_amp_fade_fs_rain_val = "seconds";
}
elsif ($amp4_fade_s >= 60 && $amp4_fade_s < 3600) {
  $worst_amp_fade_fs_rain = sprintf "%.2f", $amp4_fade_s / 60;
  $worst_amp_fade_fs_rain_val = "minutes";
}
elsif ($amp4_fade_s >= 3600 && $amp4_fade_s < 86400) {
  $worst_amp_fade_fs_rain = sprintf "%.2f", $amp4_fade_s / 3600;
  $worst_amp_fade_fs_rain_val = "hours";

}
elsif ($amp4_fade_s >= 86400) {
  $worst_amp_fade_fs_rain = sprintf "%.2f", $amp4_fade_s / 86400;
  $worst_amp_fade_fs_rain_val = "days";
}

if ($do_div eq "yes") {
  # Space Diversity Improvement - ITM - Without Rain
  $X = (830 * $dist_km * (10 ** -($cmp_itm / 10))) / ($frq_ghz * $div_m * $div_m);
  $amp1_itm_div = ($amp1 * $X) / sqrt(1 + ($X * $X));

  $amp1_itm_div_s = ($amp1_itm_div / 100) * 31557600;

  # Turn amplitude dispersion fade outage into minutes/hours/days
  if ($amp1_itm_div_s < 60) {
    $worst_amp_fade_itm_div = sprintf "%.2f", $amp1_itm_div_s;
    $worst_amp_fade_itm_div_val = "seconds";
  }
  elsif ($amp1_itm_div_s >= 60 && $amp1_itm_div_s < 3600) {
    $worst_amp_fade_itm_div = sprintf "%.2f", $amp1_itm_div_s / 60;
    $worst_amp_fade_itm_div_val = "minutes";
  }
  elsif ($amp1_itm_div_s >= 3600 && $amp1_itm_div_s < 86400) {
    $worst_amp_fade_itm_div = sprintf "%.2f", $amp1_itm_div_s / 3600;
    $worst_amp_fade_itm_div_val = "hours";
  }
  elsif ($amp1_itm_div_s >= 86400) {
    $worst_amp_fade_itm_div = sprintf "%.2f", $amp1_itm_div_s / 86400;
    $worst_amp_fade_itm_div_val = "days";
  }
}

## Potential Upfade
#
# If two signals reach the receiver in phase, then the signal amplifies. This is called upfade
$upfade = sprintf "%.2f", (10 * log10($dist_mi)) - (0.03 * $dist_mi);

## Mean Path Time Delay
#
$time_delay = sprintf "%.2f", 0.7 * ($dist_km / 50) ** 1.3; # nanoseconds

print "<script>document.getElementById('status_msg').textContent='Analyzing NLCD Land Cover & Generating PDF Report...';</script>";

## National Land Cover Map - Experimental / Requires 'ptelev' and NLCD 2021 data from the FCC's TVStudy program
#
$do_template = "no";

if ($do_lulc eq "yes" && $country_tx eq "United States") {

  $LULC_LAT1 = abs($LAT1);
  $LULC_LON1 = abs($LON1);
  $LULC_LAT2 = abs($LAT2);
  $LULC_LON2 = abs($LON2);
  $do_duck   = "no";

  my @lulc_pts;
  my $lulc_step_min = ($dist_mi > 0) ? ($dist_mi / 200.0) : 0;
  my $lulc_last_d   = -999;
  open(F2, "<", "profile2.gp") or die "Can't open profile2.gp: $!\n";
  while (<F2>) {
    chomp;
    ($dist, $elev) = split;
    if (($dist - $lulc_last_d) < $lulc_step_min && ($dist_mi - $dist) > $lulc_step_min) { next; }
    $lulc_last_d = $dist;
    $step_km = $dist * 1.609344;
    $step_km = 0.01 if $step_km == 0;
    ($lat, $lon) = _direct_point($LULC_LAT1, $LULC_LON1, $step_km, $AZSP);
    push @lulc_pts, [$dist, $elev, $lat, $lon];
  }
  close F2;

  my $n_workers = 8;
  $n_workers = scalar(@lulc_pts) if @lulc_pts < $n_workers;
  my @lpids;
  for my $w (0 .. $n_workers - 1) {
    my $pid = fork();
    if (defined $pid && $pid == 0) {
      open(my $wfh, ">", "_lulc_w_$w.tmp") or _exit(1);
      for (my $idx = $w; $idx < @lulc_pts; $idx += $n_workers) {
        my (undef, undef, $plat, $plon) = @{$lulc_pts[$idx]};
		
		my $pland = "";
        if (open(my $ph, "-|", "lib/ptelev", "15", $plat, $plon, "2021")) {
          chomp($pland = <$ph> // "");
          close $ph;
        }

        print $wfh "$idx\t$pland\n";
      }
      close $wfh;
      _exit(0);
    }
    elsif (!defined $pid) {
      open(my $wfh, ">", "_lulc_w_$w.tmp");
      for (my $idx = $w; $idx < @lulc_pts; $idx += $n_workers) {
        my (undef, undef, $plat, $plon) = @{$lulc_pts[$idx]};

		my $pland = "";
        if (open(my $ph, "-|", "lib/ptelev", "15", $plat, $plon, "2021")) {
          chomp($pland = <$ph> // "");
          close $ph;
        }

        print $wfh "$idx\t$pland\n" if $wfh;
      }
      close $wfh if $wfh;
    }
    else {
      push @lpids, $pid;
    }
  }
  waitpid($_, 0) for @lpids;

  my @lulc_lands;
  for my $w (0 .. $n_workers - 1) {
    if (open(my $rfh, "<", "_lulc_w_$w.tmp")) {
      while (<$rfh>) {
        chomp;
        my ($idx, $pland) = split(/\t/, $_, 2);
        $lulc_lands[$idx] = $pland if defined $idx;
      }
      close $rfh;
      unlink "_lulc_w_$w.tmp";
    }
  }

  open(F1, ">", "lulc1.gp") or die "Can't open lulc1.gp: $!\n";
  for my $idx (0 .. $#lulc_pts) {
    ($dist, $elev) = @{$lulc_pts[$idx]};
    $land = $lulc_lands[$idx] // "";


    if ($land eq "Open Water") {
      $color = "0x486DA2";
    }
    elsif ($land eq "Perennial Ice/Snow") {
      $color = "0xE7EFFC";
    }
    elsif ($land eq "Developed, Low Intensity") {
      $color = "0xDC9881";
    }
    elsif ($land eq "Developed, Medium Intensity") {
      $color = "0xF10100";
    }
    elsif ($land eq "Developed, High Intensity") {
      $color = "0xAB0101";
    }
    elsif ($land eq "Developed, Open Space") {
      $color = "0xE1CDCE";
    }
    elsif ($land eq "Barren Land (Rock/Sand/Clay)") {
      $color = "0xB3AFA4";
    }
    elsif ($land eq "Deciduous Forest") {
      $color = "0x6BA966";
    }
    elsif ($land eq "Evergreen Forest") {
      $color = "0x1D6533";
    }
    elsif ($land eq "Mixed Forest") {
      $color = "0xBDCC93";
    }
    elsif ($land eq "Grassland/Herbaceous") {
      $color = "0xEDECCD";
    }
    elsif ($land eq "Shrub/Scrub") {
      $color = "0xD1BB82";
    }
    elsif ($land eq "Pasture/Hay") {
      $color = "0xDDD83E";
    }
    elsif ($land eq "Cultivated Crops") {
      $color = "0xAE7229";
    }
    elsif ($land eq "Woody Wetlands") {
      $color = "0xBBD7ED";
      if ($do_duck eq "no") {
	    $do_duck   = "yes";
	    $duck_dist = $dist;
	    $duck_elev = $elev;
	  }
    }
    elsif ($land eq "Emergent Herbaceous Wetland") {
      $color = "0x71A4C1";
    }
    else {
      $color = "0xE1CDCE"; # Developed, Open Space
	  $land  = "Developed, Open Space" if $land eq "";
    }
   
    $dist = sprintf "%.6f", $dist;
    $elev = sprintf "%.6f", $elev;
	print F1 "$dist\t$elev\t$color\n";
    $color =~ s/0x/#/g;  # Turn 0x into # for gnuplot key color codes
    $data = $land . ":" . $color;
    push(@DATA, $data);
  }

  close F1;

  # Generate Land Usage Key Boxes for GNUPlot
  %unique = ();
  foreach my $item (@DATA) {
    $unique{$item} ++;
  }

  @DATA_UNIQUE = keys %unique;

  foreach my $x (@DATA_UNIQUE) {
    ($land_new, $color_new) = split ':', $x;
    $var = ", keyentry with boxes lc rgb " . "'" . $color_new . "'" . " title " . "'" . $land_new . "'";
    push(@KEY, $var);
  }

  # Generate Land Clutter Height Template
  $land_clutter =~ tr/A-Za-z//csd;
  $ht_water  =~ tr/0-9.//csd;
  $ht_ice    =~ tr/0-9.//csd;
  $ht_devlow =~ tr/0-9.//csd;
  $ht_devmed =~ tr/0-9.//csd;
  $ht_devhgh =~ tr/0-9.//csd;
  $ht_devspc =~ tr/0-9.//csd;
  $ht_barrn  =~ tr/0-9.//csd;
  $ht_dedfor =~ tr/0-9.//csd;
  $ht_evrfor =~ tr/0-9.//csd;
  $ht_mxdfor =~ tr/0-9.//csd;
  $ht_grass  =~ tr/0-9.//csd;
  $ht_shrub  =~ tr/0-9.//csd;
  $ht_hay    =~ tr/0-9.//csd;
  $ht_crop   =~ tr/0-9.//csd;
  $ht_wood   =~ tr/0-9.//csd;
  $ht_hrbwet =~ tr/0-9.//csd;
  $ht_water_val  =~ tr/A-Za-z//csd;
  $ht_ice_val    =~ tr/A-Za-z//csd;
  $ht_devlow_val =~ tr/A-Za-z//csd;
  $ht_devmed_val =~ tr/A-Za-z//csd;
  $ht_devhgh_val =~ tr/A-Za-z//csd;
  $ht_devspc_val =~ tr/A-Za-z//csd;
  $ht_barrn_val  =~ tr/A-Za-z//csd;
  $ht_dedfor_val =~ tr/A-Za-z//csd;
  $ht_evrfor_val =~ tr/A-Za-z//csd;
  $ht_mxdfor_val =~ tr/A-Za-z//csd;
  $ht_grass_val  =~ tr/A-Za-z//csd;
  $ht_shrub_val  =~ tr/A-Za-z//csd;
  $ht_hay_val    =~ tr/A-Za-z//csd;
  $ht_crop_val   =~ tr/A-Za-z//csd;
  $ht_wood_val   =~ tr/A-Za-z//csd;
  $ht_hrbwet_val =~ tr/A-Za-z//csd;

  if ($land_clutter eq "Yes") {
    $do_template = "yes";
  }
  elsif ($land_clutter eq "No") {
    $do_template = "no";
  }

  # Open Water
  if ($ht_water_val eq "meters") {
    $ht_water_ft = sprintf "%.1f", $ht_water * 3.2808399;
	$ht_water_m  = sprintf "%.1f", $ht_water;
  }
  elsif ($ht_water_val eq "feet") {
    $ht_water_ft = sprintf "%.1f", $ht_water; 
	$ht_water_m  = sprintf "%.1f", $ht_water * 0.3048;
  }
  # Perennial Ice/Snow
  if ($ht_ice_val eq "meters") {
    $ht_ice_ft = sprintf "%.1f", $ht_ice * 3.2808399;
	$ht_ice_m = sprintf "%.1f", $ht_ice;
  }
  elsif ($ht_ice_val eq "feet") {
    $ht_ice_ft = sprintf "%.1f", $ht_ice;
	$ht_ice_m = sprintf "%.1f", $ht_ice * 0.3048;
  }
  # Developed, Low Intensity
  if ($ht_devlow_val eq "meters") {
    $ht_devlow_ft = sprintf "%.1f", $ht_devlow * 3.2808399;
	$ht_devlow_m = sprintf "%.1f", $ht_devlow;
  }
  elsif ($ht_devlow_val eq "feet") {
    $ht_devlow_ft = sprintf "%.1f", $ht_devlow;
	$ht_devlow_m = sprintf "%.1f", $ht_devlow * 0.3048;
  }
  # Developed, Medium Intensity
  if ($ht_devmed_val eq "meters") {
    $ht_devmed_ft = sprintf "%.1f", $ht_devmed * 3.2808399;
	$ht_devmed_m = sprintf "%.1f", $ht_devmed;
  }
  elsif ($ht_devmed_val eq "feet") {
    $ht_devmed_ft = sprintf "%.1f", $ht_devmed;
	$ht_devmed_m = sprintf "%.1f", $ht_devmed * 0.3048;
  }
  # Developed, High Intensity
  if ($ht_devhgh_val eq "meters") {
    $ht_devhgh_ft = sprintf "%.1f", $ht_devhgh * 3.2808399;
	$ht_devhgh_m = sprintf "%.1f", $ht_devhgh;
  }
  elsif ($ht_devhgh_val eq "feet") {
    $ht_devhgh_ft = sprintf "%.1f", $ht_devhgh;
	$ht_devhgh_m = sprintf "%.1f", $ht_devhgh * 0.3048;
  }
  # Developed, Open Space
  if ($ht_devspc_val eq "meters") {
    $ht_devspc_ft = sprintf "%.1f", $ht_devspc * 3.2808399;
	$ht_devspc_m = sprintf "%.1f", $ht_devspc;
  }
  elsif ($ht_devspc_val eq "feet") {
    $ht_devspc_ft = sprintf "%.1f", $ht_devspc;
	$ht_devspc_m = sprintf "%.1f", $ht_devspc * 0.3048;
  }
  # Barren Land (Rock/Sand/Clay)
  if ($ht_barrn_val eq "meters") {
    $ht_barrn_ft = sprintf "%.1f", $ht_barrn * 3.2808399;
	$ht_barrn_m = sprintf "%.1f", $ht_barrn;
  }
  elsif ($ht_barrn_val eq "feet") {
    $ht_barrn_ft = sprintf "%.1f", $ht_barrn;
	$ht_barrn_m = sprintf "%.1f", $ht_barrn * 0.3048;
  }
  # Deciduous Forest 
  if ($ht_dedfor_val eq "meters") {
    $ht_dedfor_ft = sprintf "%.1f", $ht_dedfor * 3.2808399;
	$ht_dedfor_m = sprintf "%.1f", $ht_dedfor;
  }
  elsif ($ht_dedfor_val eq "feet") {
    $ht_dedfor_ft = sprintf "%.1f", $ht_dedfor;
	$ht_dedfor_m = sprintf "%.1f", $ht_dedfor * 0.3048;
  }
  # Evergreen Forest
  if ($ht_evrfor_val eq "meters") {
    $ht_evrfor_ft = sprintf "%.1f", $ht_evrfor * 3.2808399;
	$ht_evrfor_m = sprintf "%.1f", $ht_evrfor;
  }
  elsif ($ht_evrfor_val eq "feet") {
    $ht_evrfor_ft = sprintf "%.1f", $ht_evrfor;
	$ht_evrfor_m = sprintf "%.1f", $ht_evrfor * 0.3048;
  }
  # Mixed Forest
  if ($ht_mxdfor_val eq "meters") {
    $ht_mxdfor_ft = sprintf "%.1f", $ht_mxdfor * 3.2808399;
	$ht_mxdfor_m = sprintf "%.1f", $ht_mxdfor;
  }
  elsif ($ht_mxdfor_val eq "feet") {
    $ht_mxdfor_ft = sprintf "%.1f", $ht_mxdfor;
	$ht_mxdfor_m = sprintf "%.1f", $ht_mxdfor * 0.3048;
  }
  # Grassland/Herbaceous
  if ($ht_grass_val eq "meters") {
    $ht_grass_ft = sprintf "%.1f", $ht_grass * 3.2808399;
	$ht_grass_m = sprintf "%.1f", $ht_grass;
  }
  elsif ($ht_grass_val eq "feet") {
    $ht_grass_ft = sprintf "%.1f", $ht_grass;
	$ht_grass_m = sprintf "%.1f", $ht_grass * 0.3048;
  }
  # Shrub/Scrub
  if ($ht_shrub_val eq "meters") {
    $ht_shrub_ft = sprintf "%.1f", $ht_shrub * 3.2808399;
	$ht_shrub_m = sprintf "%.1f", $ht_shrub;
  }
  elsif ($ht_shrub_val eq "feet") {
    $ht_shrub_ft = sprintf "%.1f", $ht_shrub;
	$ht_shrub_m = sprintf "%.1f", $ht_shrub * 0.3048;
  }
  # Pasture/Hay
  if ($ht_hay_val eq "meters") {
    $ht_hay_ft = sprintf "%.1f", $ht_hay * 3.2808399;
	$ht_hay_m = sprintf "%.1f", $ht_hay;
  }
  elsif ($ht_hay_val eq "feet") {
    $ht_hay_ft = sprintf "%.1f", $ht_hay;
	$ht_hay_m = sprintf "%.1f", $ht_hay * 0.3048;
  }
  # Cultivated Crops
  if ($ht_crop_val eq "meters") {
    $ht_crop_ft = sprintf "%.1f", $ht_crop * 3.2808399;
	$ht_crop_m = sprintf "%.1f", $ht_crop;
  }
  elsif ($ht_crop_val eq "feet") {
    $ht_crop_ft = sprintf "%.1f", $ht_crop;
	$ht_crop_m = sprintf "%.1f", $ht_crop * 0.3048;
  }
  # Woody Wetlands
  if ($ht_wood_val eq "meters") {
    $ht_wood_ft = sprintf "%.1f", $ht_wood * 3.2808399;
	$ht_wood_m = sprintf "%.1f", $ht_wood;
  }
  elsif ($ht_wood_val eq "feet") {
    $ht_wood_ft = sprintf "%.1f", $ht_wood;
	$ht_wood_m = sprintf "%.1f", $ht_wood * 0.3048;
  }
  # Emergent Herbaceous Wetland
  if ($ht_hrbwet_val eq "meters") {
    $ht_hrbwet_ft = sprintf "%.1f", $ht_hrbwet * 3.2808399;
	$ht_hrbwet_m = sprintf "%.1f", $ht_hrbwet;
  }
  elsif ($ht_hrbwet_val eq "feet") {
    $ht_hrbwet_ft = sprintf "%.1f", $ht_hrbwet;
	$ht_hrbwet_m = sprintf "%.1f", $ht_hrbwet * 0.3048;
  }

  open(F1, ">", "lulc2.gp") or die "Can't open lulc2.gp: $!\n";
  open(F2, "<", "lulc1.gp") or die "Can't open lulc1.gp: $!\n";
    my $max_lulc_elev = 0;
    while (<F2>) {
      chomp;
      ($dist, $elev, $land) = split '\t';
	  
	  # Additional clutter heights in feet
      if ($land eq "0x486DA2") {
	    # Open Water
	    $elev = $elev + $ht_water_ft;
      }
      elsif ($land eq "0xE7EFFC") {
	    # Perennial Ice/Snow
	    $elev = $elev + $ht_ice_ft;
      }
      elsif ($land eq "0xDC9881") {
        # Developed, Low Intensity
	    $elev = $elev + $ht_devlow_ft;
      }
      elsif ($land eq "0xF10100") {
	    # Developed, Medium Intensity
	    $elev = $elev + $ht_devmed_ft;
      }
      elsif ($land eq "0xAB0101") {
	    # Developed, High Intensity
	    $elev = $elev + $ht_devhgh_ft;
      }
      elsif ($land eq "0xE1CDCE") {
	    # Developed, Open Space
	    $elev = $elev + $ht_devspc_ft;
      }
      elsif ($land eq "0xB3AFA4") {
	    # Barren Land (Rock/Sand/Clay)
	    $elev = $elev + $ht_barrn_ft;
      }
      elsif ($land eq "0x6BA966") {
	    # Deciduous Forest
	    $elev = $elev + $ht_dedfor_ft;
      }
      elsif ($land eq "0x1D6533") {
	    # Evergreen Forest
	    $elev = $elev + $ht_evrfor_ft;
      }
      elsif ($land eq "0xBDCC93") {
	    # Mixed Forest
	    $elev = $elev + $ht_mxdfor_ft;
      }
      elsif ($land eq "0xEDECCD") {
	    # Grassland/Herbaceous
	    $elev = $elev + $ht_grass_ft;
      }
      elsif ($land eq "0xD1BB82") {
	    # Shrub/Scrub
	    $elev = $elev + $ht_shrub_ft;
      }
      elsif ($land eq "0xDDD83E") {
	    # Pasture/Hay
	    $elev = $elev + $ht_hay_ft;
      }
      elsif ($land eq "0xAE7229") {
	    # Cultivated Crops
	    $elev = $elev + $ht_crop_ft;
      }
      elsif ($land eq "0xBBD7ED") {
	    # Woody Wetlands
	    $elev = $elev + $ht_wood_ft;
      }
      elsif ($land eq "0x71A4C1") {
	    # Emergent Herbaceous Wetland
	    $elev = $elev + $ht_hrbwet_ft;
      }

	  $dist = sprintf "%.6f", $dist;
	  $elev = sprintf "%.6f", $elev;
	  $max_lulc_elev = $elev if $elev > $max_lulc_elev;
	  print F1 "$dist\t$elev\t$land\n";
    }
  if ($do_template eq "yes" && open(my $lfh, "<", "lulc2.gp")) {
    my ($ml_pct, $ml_mi) = (9999, 0);
    while (<$lfh>) {
      chomp;
      my ($d1, $elev) = split /\t/;
      next unless defined $d1 && defined $elev;
      my $d2 = $dist_mi - $d1;
      next if $d1 <= 0.05 || $d2 <= 0.05;
      my $ref = $tx_ant_ht_ov_ft + ($rx_ant_ht_ov_ft - $tx_ant_ht_ov_ft) * ($d1 / $dist_mi);
      my $r1  = 72.05 * sqrt(($d1 * $d2) / ($frq_ghz * $dist_mi));
      next unless $r1 > 0;
      my $pct = (($ref - $elev) / $r1) * 100.0;
      if ($pct < $ml_pct) {
        $ml_pct = $pct;
        $ml_mi  = $d1;
      }
    }
    close $lfh;
    if ($ml_pct < 9999) {
      $min_lulc_str   = sprintf("%.1f%% at %.2f mi", $ml_pct, $ml_mi);
      $min_lulc_color = ($ml_pct >= 60) ? "green" : "red";
    }
  }
  close F1;
  close F2;
 
  open(F, ">", "splat3.gp") or die "Can't open splat3.gp: $!\n";
    print F "set encoding utf8\n";
	print F "set term pngcairo enhanced size 2000,1600\n";
    print F "set clip\n";
    print F "set border 7\n";
	print F "set key below enhanced font \"Helvetica,18\"\n";
	print F "set key noautotitle\n";
	print F "set grid back mxtics mytics\n";
	print F "set ytics nomirror\n";
	print F "set xtics\n";
	print F "set mxtics 10\n";
	print F "set mytics 10\n";
	print F "set tics out\n";
    print F "set tics scale 2, 1\n";
	#print F "set yrange [($min_elev - 15) to ($ymax + 20)]\n";
	my $lulc_ymax = ($do_template eq "yes" && $max_lulc_elev > $ymax) ? $max_lulc_elev : $ymax;
	print F "set yrange [($min_elev - 15) to ($lulc_ymax + 20)]\n";
	print F "set xrange [0.0 to $dist_mi]\n";
	print F "set label 1 '\\U+1F985'\n"; # eagle
    print F "set label 2 '\\U+1F983'\n"; # turkey
	print F "set label 3 '\\U+1F6F8'\n"; # ufo
	print F "set label 4 '\\U+1F986'\n"; # duck
    $eagle  = sprintf "%.2f", rand(0.87-0.60) + 0.61;
    $turkey = sprintf "%.2f", rand(0.81-0.55) + 0.54;
    print F "set label 1 at screen 0.5, screen $eagle front font ',30'\n";
    print F "set label 2 at screen 0.35, screen $turkey front font ',30'\n";
    print F "set label 3 at screen 0.015, screen 0.97 font ',30'\n";

	if ($do_duck eq "yes") {
      print F "set label 4 at $duck_dist,$duck_elev front font ',30'\n";
	}

	(my $safe_tx = $tx_name) =~ s/([\\{}_^@&~"])/\\$1/g;
	(my $safe_rx = $rx_name) =~ s/([\\{}_^@&~"])/\\$1/g;

	if ($do_template eq "no") {
	  print F qq{set title "{/:Bold Path Profile Between $safe_tx and $safe_rx}\\n{/:Bold U.S. National Land Cover Data (2021)}" font "Helvetica,30"\n};
	}
	elsif ($do_template eq "yes") {
	  print F qq{set title "{/:Bold Path Profile Between $safe_tx and $safe_rx}\\n{/:Bold U.S. National Land Cover Data (2021) + Clutter Heights}" font "Helvetica,30"\n};
	}

    print F "set xlabel \"Distance Between {/:Bold $tx_name } and {/:Bold $rx_name } ($dist_mi miles)\\n\" font \"Helvetica,22\"\n";
	print F "set x2label \"{/:Bold Frequency:} $frq_mhz MHz \t\t{/:Bold Azimuth: } $AZSP\\U+00B0 TN / $AZSP_MN\\U+00B0 MN  ($AZLP\\U+00B0 TN / $AZLP_MN\\U+00B0 MN)\" font \"Helvetica,20\" tc rgb \"blue\"\n";
    print F "set ylabel \"Elevation - Above Mean Sea Level (feet)\" font \"Helvetica,22\"\n";
    print F "set timestamp '%d-%b-%Y %H:%M CST' bottom font \"Helvetica\"\n";
	print F "set style fill solid\n";
    print F "set arrow from 0,$tx_elv_ft to 0,$tx_ant_ht_ov_ft front head size screen 0.008,45.0,30.0 filled lw 3\n";
    print F "set arrow from $dist_mi,$rx_elv_ft to $dist_mi,$rx_ant_ht_ov_ft front head size screen 0.008,45.0,30.0 filled lw 3\n";

	if ($do_div eq "yes") {
      my $a = $rx_ant_ht_ov_ft + $div_ft;
      print F "set arrow from $dist_mi,$rx_ant_ht_ov_ft to $dist_mi,$a front head size screen 0.008,40.0,30.0 filled lw 3\n";
      print F "set label \"Div. $a     \\n\\n\" right front at $dist_mi,$a tc rgb \"gray60\"\n";
    }

    if ($do_lulc eq "yes" && $country_tx eq "United States") {
      ($lat, $lon) = _direct_point($LULC_LAT1, $LULC_LON1, $grazing_dis_km, $AZSP);
        my $graze_elev = "";
        if (open(my $ph, "-|", "lib/ptelev", "-t", "0", "1", $lat, $lon)) {
          chomp($graze_elev = <$ph> // "");
          close $ph;
        }

	  if ($graze_elev =~ /^-?\d+(?:\.\d+)?$/) {
        $graze_elev_ft = sprintf "%.2f", $graze_elev * 3.2808399;
      } 
	  else {
        warn "ptelev returned invalid elevation for $lat, $lon: '$graze_elev'\n";
        $graze_elev_ft = "N/A";
      }

	  #my $graze_land = "";
	  #  if (open(my $ph, "-|", "lib/ptelev", "15", $lat, $lon, 2021)) {
	  #chomp($graze_land = <$ph> // "");
	  #    close $ph;
	  #  }
 
	  #print F "set arrow from 0,$tx_ant_ht_ov_ft to $grazing_dis_mi,$graze_elev_ft nohead lw 1 lt 0 dashtype 3\n";
	  #print F "set arrow from $grazing_dis_mi,$graze_elev_ft to $dist_mi,$rx_ant_ht_ov_ft nohead lw 1 lt 0 dashtype 3\n";
	  #print F "set arrow from $grazing_dis_mi,$min_elev to $grazing_dis_mi,$graze_elev_ft front lw 6\n";
	  #print F "set label \"     Reflection Point\" front at $grazing_dis_mi,$graze_elev_ft left rotate by 90\n";
	}
    elsif ($do_lulc eq "no") {
	  $graze_elev_ft = "N/A";
	  $graze_land  = "N/A";
	}

	if ($country_tx ne "United States") {
      $graze_land  = "N/A";
    }

    print F "set label \"     $tx_ant_ht_ov_ft\" left front at 0,$tx_ant_ht_ov_ft tc rgb \"gray60\"\n";
    print F "set label \"Pri. $rx_ant_ht_ov_ft     \" right front at $dist_mi,$rx_ant_ht_ov_ft tc rgb \"gray60\"\n";
    print F "set label '{/:Bold Lat: } $LAT1_D\\U+00B0 $LAT1_M\\U+0027 $LAT1_S\" $LAT1_gnu' left at 0,graph 1.08 tc rgb \"blue\"\n";
    print F "set label '{/:Bold Lon: } $LON1_D\\U+00B0 $LON1_M\\U+0027 $LON1_S\" $LON1_gnu' left at 0,graph 1.06 tc rgb \"blue\"\n";
    print F "set label '{/:Bold Gnd Elv: } $tx_elv_ft ft' left at 0,graph 1.04 tc rgb \"blue\"\n";
    print F "set label '{/:Bold Ant Hgt: } $tx_ant_ht_ft ft' left at 0,graph 1.02 tc rgb \"blue\"\n";
    print F "set label '{/:Bold Lat: } $LAT2_D\\U+00B0 $LAT2_M\\U+0027 $LAT2_S\" $LAT2_gnu' right at $dist_mi,graph 1.08 tc rgb \"blue\"\n";
    print F "set label '{/:Bold Lon: } $LON2_D\\U+00B0 $LON2_M\\U+0027 $LON2_S\" $LON2_gnu' right at $dist_mi,graph 1.06 tc rgb \"blue\"\n";
    print F "set label '{/:Bold Gnd Elv: } $rx_elv_ft ft' right at $dist_mi,graph 1.04 tc rgb \"blue\"\n";
    print F "set label '{/:Bold Ant Hgt: } $rx_ant_ht_ft ft' right at $dist_mi,graph 1.02 tc rgb \"blue\"\n";
    print F "set output \"LULCProfile1.png\"\n";

    $size = @KEY;
    $i = 0;
    $keyentry = "";

    while($i < $size) {
      $x = shift(@KEY);
      $keyentry = $keyentry.$x;
      $i++;
    }

	if ($do_div eq "no") {
	  if ($do_template eq "no") {
		# No Diversity, No Land Clutter
	    print F "plot \"lulc1.gp\" using 1:2:3 with boxes lc rgb variable, \"reference.gp\" with lines lt 1 lw 1 linecolor rgb \"blue\", \"fresnel_smooth.gp\" using 1:2 with lines lt 1 lw 1 linecolor rgb \"green\", \"fresnel_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1 linecolor rgb \"green\", \"fresnel_nth_smooth.gp\" using 1:2:3 notitle with filledcurves fs transparent solid 0.15 noborder lc rgb \"red\", \"fresnel_nth_smooth.gp\" using 1:2 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", \"fresnel_nth_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\"$keyentry\n";
      }

	  if ($do_template eq "yes") {
		# No Diversity, With Land Clutter
		print F "plot \"lulc2.gp\" using 1:2:3 with boxes lc rgb variable, \"profile-terr.gp\" title \"$k_str Earth Terrain Profile\" with filledcurves above fc \"grey80\" fs transparent solid 0.5, \"profile-terr.gp\" with lines lt 1 lw 1 linecolor rgb \"black\", \"reference.gp\" with lines lt 1 lw 1 linecolor rgb \"blue\", \"fresnel_smooth.gp\" using 1:2 with lines lt 1 lw 1 linecolor rgb \"green\", \"fresnel_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1 linecolor rgb \"green\", \"fresnel_nth_smooth.gp\" using 1:2:3 notitle with filledcurves fs transparent solid 0.15 noborder lc rgb \"red\", \"fresnel_nth_smooth.gp\" using 1:2 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", \"fresnel_nth_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\"$keyentry\n";
	  }
	}
	elsif  ($do_div eq "yes") {
	  if ($do_template eq "no") {
		# With Diversity, No Land Clutter
        print F "plot \"lulc1.gp\" using 1:2:3 with boxes lc rgb variable, \"reference.gp\" with lines lt 1 lw 1 linecolor rgb \"blue\", \"fresnel_smooth.gp\" using 1:2 with lines lt 1 lw 1 linecolor rgb \"green\", \"fresnel_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1 linecolor rgb \"green\", \"fresnel_nth_smooth.gp\" using 1:2:3 notitle with filledcurves fs transparent solid 0.15 noborder lc rgb \"red\", \"fresnel_nth_smooth.gp\" using 1:2 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", \"fresnel_nth_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", \"reference2-div.gp\" with lines lt 1 lw 1 linecolor rgb \"blue\" dashtype 5, \"fresnel-div-nth.gp\" smooth csplines lt 1 lw 1 linecolor rgb \"red\" dashtype 5$keyentry\n";
	  }

	  if ($do_template eq "yes") {
		# With Diversity, With Land Clutter
	    print F "plot \"lulc2.gp\" using 1:2:3 with boxes lc rgb variable, \"profile-terr.gp\" title \"$k_str Earth Terrain Profile\" with lines lt 1 lw 2 linecolor rgb \"black\", \"reference.gp\" with lines lt 1 lw 1 linecolor rgb \"blue\", \"fresnel_smooth.gp\" using 1:2 with lines lt 1 lw 1 linecolor rgb \"green\", \"fresnel_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1 linecolor rgb \"green\", \"fresnel_nth_smooth.gp\" using 1:2:3 notitle with filledcurves fs transparent solid 0.15 noborder lc rgb \"red\", \"fresnel_nth_smooth.gp\" using 1:2 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", \"fresnel_nth_smooth.gp\" using 1:3 notitle with lines lt 1 lw 1.2 linecolor rgb \"red\", \"reference2-div.gp\" with lines lt 1 lw 1 linecolor rgb \"blue\" dashtype 5, \"fresnel-div-nth.gp\" smooth csplines lt 1 lw 1 linecolor rgb \"red\" dashtype 5$keyentry\n";
	  }
	}
  close F;

  $ENV{'LC_ALL'} = 'en_US.UTF-8';
  $ENV{'LANG'}   = 'en_US.UTF-8';
  system($gnuplot, "splat3.gp");

  # Get TX & RX Site Land Cover
  
  $tx_land = "";
  if (open(my $ph, "-|", "lib/ptelev", "15", $LULC_LAT1, $LULC_LON1, "2021")) {
    chomp($tx_land = <$ph> // "");
    close $ph;
  }

  $rx_land = "";
  if (open(my $ph, "-|", "lib/ptelev", "15", $LULC_LAT2, $LULC_LON2, "2021")) {
    chomp($rx_land = <$ph> // "");
    close $ph;
  }

  ## TIA TR8 (May 20, 1997) Loss Estimates, in dB
  # These are mostly just guesses LOL
  if ($frq_mhz <= 50) {
    if ($rx_land eq "Developed, Low Intensity") {
	  $rx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($rx_land eq "Developed, Medium Intensity") {
	  $rx_land_loss = sprintf "%.2f", 4;
    }
    elsif ($rx_land eq "Developed, High Intensity") {
	  $rx_land_loss = sprintf "%.2f", 4;
    }
    elsif ($rx_land eq "Developed, Open Space") {
	  $rx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($rx_land eq "Deciduous Forest") {
	  $rx_land_loss = sprintf "%.2f", 2;
    }
    elsif ($rx_land eq "Evergreen Forest") {
	  $rx_land_loss = sprintf "%.2f", 2;
    }
    elsif ($rx_land eq "Mixed Forest") {
	  $rx_land_loss = sprintf "%.2f", 2;
    }
    elsif ($rx_land eq "Grassland/Herbaceous") {
	  $rx_land_loss = sprintf "%.2f", 2;
    }
    elsif ($rx_land eq "Shrub/Scrub") {
	  $rx_land_loss = sprintf "%.2f", 2;
    }
    elsif ($rx_land eq "Woody Wetlands") {
      $rx_land_loss = sprintf "%.2f", 2; 	
    }
    elsif ($rx_land eq "Emergent Herbaceous Wetland") {
	  $rx_land_loss = sprintf "%.2f", 3;
    }
    else {
	  $rx_land_loss = sprintf "%.2f", 0;
    }
  }
  elsif ($frq_mhz > 50 && $frq_mhz <= 100) {
    if ($rx_land eq "Developed, Low Intensity") {
      $rx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($rx_land eq "Developed, Medium Intensity") {
      $rx_land_loss = sprintf "%.2f", 6;
    }
    elsif ($rx_land eq "Developed, High Intensity") {
      $rx_land_loss = sprintf "%.2f", 6;
    }
    elsif ($rx_land eq "Developed, Open Space") {
      $rx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($rx_land eq "Deciduous Forest") {
      $rx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($rx_land eq "Evergreen Forest") {
      $rx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($rx_land eq "Mixed Forest") {
      $rx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($rx_land eq "Grassland/Herbaceous") {
      $rx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($rx_land eq "Shrub/Scrub") {
      $rx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($rx_land eq "Woody Wetlands") {
      $rx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($rx_land eq "Emergent Herbaceous Wetland") {
      $rx_land_loss = sprintf "%.2f", 3;
    }
    else {
      $rx_land_loss = sprintf "%.2f", 0;
    }
  }
  elsif ($frq_mhz > 100 && $frq_mhz <= 200) {
    if ($rx_land eq "Developed, Low Intensity") {
      $rx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($rx_land eq "Developed, Medium Intensity") {
      $rx_land_loss = sprintf "%.2f", 9;
    }
    elsif ($rx_land eq "Developed, High Intensity") {
      $rx_land_loss = sprintf "%.2f", 9;
    }
    elsif ($rx_land eq "Developed, Open Space") {
      $rx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($rx_land eq "Deciduous Forest") {
      $rx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($rx_land eq "Evergreen Forest") {
      $rx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($rx_land eq "Mixed Forest") {
      $rx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($rx_land eq "Grassland/Herbaceous") {
      $rx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($rx_land eq "Shrub/Scrub") {
      $rx_land_loss = sprintf "%.2f", 4;
    }
    elsif ($rx_land eq "Woody Wetlands") {
      $rx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($rx_land eq "Emergent Herbaceous Wetland") {
      $rx_land_loss = sprintf "%.2f", 5;
    }
    else {
      $rx_land_loss = sprintf "%.2f", 0;
    }
  }
  elsif ($frq_mhz > 200 && $frq_mhz <= 500) {
    if ($rx_land eq "Developed, Low Intensity") {
      $rx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($rx_land eq "Developed, Medium Intensity") {
      $rx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($rx_land eq "Developed, High Intensity") {
      $rx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($rx_land eq "Developed, Open Space") {
      $rx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($rx_land eq "Deciduous Forest") {
      $rx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($rx_land eq "Evergreen Forest") {
      $rx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($rx_land eq "Mixed Forest") {
      $rx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($rx_land eq "Grassland/Herbaceous") {
      $rx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($rx_land eq "Shrub/Scrub") {
      $rx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($rx_land eq "Woody Wetlands") {
      $rx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($rx_land eq "Emergent Herbaceous Wetland") {
      $rx_land_loss = sprintf "%.2f", 7;
    }
    else {
      $rx_land_loss = sprintf "%.2f", 0;
    }
  } 
  elsif ($frq_mhz > 500 && $frq_mhz <= 1000) {
    if ($rx_land eq "Developed, Low Intensity") {
      $rx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($rx_land eq "Developed, Medium Intensity") {
      $rx_land_loss = sprintf "%.2f", 15;
    }
    elsif ($rx_land eq "Developed, High Intensity") {
      $rx_land_loss = sprintf "%.2f", 15;
    }
    elsif ($rx_land eq "Developed, Open Space") {
      $rx_land_loss = sprintf "%.2f", 15;
    }
    elsif ($rx_land eq "Deciduous Forest") {
      $rx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($rx_land eq "Evergreen Forest") {
      $rx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($rx_land eq "Mixed Forest") {
      $rx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($rx_land eq "Grassland/Herbaceous") {
      $rx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($rx_land eq "Shrub/Scrub") {
      $rx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($rx_land eq "Woody Wetlands") {
      $rx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($rx_land eq "Emergent Herbaceous Wetland") {
      $rx_land_loss = sprintf "%.2f", 10;
    }
    else {
      $rx_land_loss = sprintf "%.2f", 0;
    }
  }
  elsif ($frq_mhz > 1000) {
    if ($rx_land eq "Developed, Low Intensity") {
      $rx_land_loss = sprintf "%.2f", 15;
    }
    elsif ($rx_land eq "Developed, Medium Intensity") {
      $rx_land_loss = sprintf "%.2f", 17;
    }
    elsif ($rx_land eq "Developed, High Intensity") {
      $rx_land_loss = sprintf "%.2f", 17;
    }
    elsif ($rx_land eq "Developed, Open Space") {
      $rx_land_loss = sprintf "%.2f", 17;
    }
    elsif ($rx_land eq "Deciduous Forest") {
      $rx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($rx_land eq "Evergreen Forest") {
      $rx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($rx_land eq "Mixed Forest") {
      $rx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($rx_land eq "Grassland/Herbaceous") {
      $rx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($rx_land eq "Shrub/Scrub") {
      $rx_land_loss = sprintf "%.2f", 9;
    }
    elsif ($rx_land eq "Woody Wetlands") {
      $rx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($rx_land eq "Emergent Herbaceous Wetland") {
      $rx_land_loss = sprintf "%.2f", 12;
    }
    else {
      $rx_land_loss = sprintf "%.2f", 0;
    }
  }

  if ($frq_mhz <= 50) {
    if ($tx_land eq "Developed, Low Intensity") {
	  $tx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($tx_land eq "Developed, Medium Intensity") {
	  $tx_land_loss = sprintf "%.2f", 4;
    }
    elsif ($tx_land eq "Developed, High Intensity") {
	  $tx_land_loss = sprintf "%.2f", 4;
    }
    elsif ($tx_land eq "Developed, Open Space") {
	  $tx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($tx_land eq "Deciduous Forest") {
	  $tx_land_loss = sprintf "%.2f", 2;
    }
    elsif ($tx_land eq "Evergreen Forest") {
	  $tx_land_loss = sprintf "%.2f", 2;
    }
    elsif ($tx_land eq "Mixed Forest") {
	  $tx_land_loss = sprintf "%.2f", 2;
    }
    elsif ($tx_land eq "Grassland/Herbaceous") {
	  $tx_land_loss = sprintf "%.2f", 2;
    }
    elsif ($tx_land eq "Shrub/Scrub") {
	  $tx_land_loss = sprintf "%.2f", 2;
    }
    elsif ($tx_land eq "Woody Wetlands") {
      $tx_land_loss = sprintf "%.2f", 2; 	
    }
    elsif ($tx_land eq "Emergent Herbaceous Wetland") {
	  $tx_land_loss = sprintf "%.2f", 3;
    }
    else {
	  $tx_land_loss = sprintf "%.2f", 0;
    }
  }
  elsif ($frq_mhz > 50 && $frq_mhz <= 100) {
    if ($tx_land eq "Developed, Low Intensity") {
      $tx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($tx_land eq "Developed, Medium Intensity") {
      $tx_land_loss = sprintf "%.2f", 6;
    }
    elsif ($tx_land eq "Developed, High Intensity") {
      $tx_land_loss = sprintf "%.2f", 6;
    }
    elsif ($tx_land eq "Developed, Open Space") {
      $tx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($tx_land eq "Deciduous Forest") {
      $tx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($tx_land eq "Evergreen Forest") {
      $tx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($tx_land eq "Mixed Forest") {
      $tx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($tx_land eq "Grassland/Herbaceous") {
      $tx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($tx_land eq "Shrub/Scrub") {
      $tx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($tx_land eq "Woody Wetlands") {
      $tx_land_loss = sprintf "%.2f", 3;
    }
    elsif ($tx_land eq "Emergent Herbaceous Wetland") {
      $tx_land_loss = sprintf "%.2f", 3;
    }
    else {
      $tx_land_loss = sprintf "%.2f", 0;
    }
  }
  elsif ($frq_mhz > 100 && $frq_mhz <= 200) {
    if ($tx_land eq "Developed, Low Intensity") {
      $tx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($tx_land eq "Developed, Medium Intensity") {
      $tx_land_loss = sprintf "%.2f", 9;
    }
    elsif ($tx_land eq "Developed, High Intensity") {
      $tx_land_loss = sprintf "%.2f", 9;
    }
    elsif ($tx_land eq "Developed, Open Space") {
      $tx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($tx_land eq "Deciduous Forest") {
      $tx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($tx_land eq "Evergreen Forest") {
      $tx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($tx_land eq "Mixed Forest") {
      $tx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($tx_land eq "Grassland/Herbaceous") {
      $tx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($tx_land eq "Shrub/Scrub") {
      $tx_land_loss = sprintf "%.2f", 4;
    }
    elsif ($tx_land eq "Woody Wetlands") {
      $tx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($tx_land eq "Emergent Herbaceous Wetland") {
      $tx_land_loss = sprintf "%.2f", 5;
    }
    else {
      $tx_land_loss = sprintf "%.2f", 0;
    }
  }
  elsif ($frq_mhz > 200 && $frq_mhz <= 500) {
    if ($tx_land eq "Developed, Low Intensity") {
      $tx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($tx_land eq "Developed, Medium Intensity") {
      $tx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($tx_land eq "Developed, High Intensity") {
      $tx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($tx_land eq "Developed, Open Space") {
      $tx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($tx_land eq "Deciduous Forest") {
      $tx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($tx_land eq "Evergreen Forest") {
      $tx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($tx_land eq "Mixed Forest") {
      $tx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($tx_land eq "Grassland/Herbaceous") {
      $tx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($tx_land eq "Shrub/Scrub") {
      $tx_land_loss = sprintf "%.2f", 5;
    }
    elsif ($tx_land eq "Woody Wetlands") {
      $tx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($tx_land eq "Emergent Herbaceous Wetland") {
      $tx_land_loss = sprintf "%.2f", 7;
    }
    else {
      $tx_land_loss = sprintf "%.2f", 0;
    }
  } 
  elsif ($frq_mhz > 500 && $frq_mhz <= 1000) {
    if ($tx_land eq "Developed, Low Intensity") {
      $tx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($tx_land eq "Developed, Medium Intensity") {
      $tx_land_loss = sprintf "%.2f", 15;
    }
    elsif ($tx_land eq "Developed, High Intensity") {
      $tx_land_loss = sprintf "%.2f", 15;
    }
    elsif ($tx_land eq "Developed, Open Space") {
      $tx_land_loss = sprintf "%.2f", 15;
    }
    elsif ($tx_land eq "Deciduous Forest") {
      $tx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($tx_land eq "Evergreen Forest") {
      $tx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($tx_land eq "Mixed Forest") {
      $tx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($tx_land eq "Grassland/Herbaceous") {
      $tx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($tx_land eq "Shrub/Scrub") {
      $tx_land_loss = sprintf "%.2f", 7;
    }
    elsif ($tx_land eq "Woody Wetlands") {
      $tx_land_loss = sprintf "%.2f", 10;
    }
    elsif ($tx_land eq "Emergent Herbaceous Wetland") {
      $tx_land_loss = sprintf "%.2f", 10;
    }
    else {
      $tx_land_loss = sprintf "%.2f", 0;
    }
  }
  elsif ($frq_mhz > 1000) {
    if ($tx_land eq "Developed, Low Intensity") {
      $tx_land_loss = sprintf "%.2f", 15;
    }
    elsif ($tx_land eq "Developed, Medium Intensity") {
      $tx_land_loss = sprintf "%.2f", 17;
    }
    elsif ($tx_land eq "Developed, High Intensity") {
      $tx_land_loss = sprintf "%.2f", 17;
    }
    elsif ($tx_land eq "Developed, Open Space") {
      $tx_land_loss = sprintf "%.2f", 17;
    }
    elsif ($tx_land eq "Deciduous Forest") {
      $tx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($tx_land eq "Evergreen Forest") {
      $tx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($tx_land eq "Mixed Forest") {
      $tx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($tx_land eq "Grassland/Herbaceous") {
      $tx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($tx_land eq "Shrub/Scrub") {
      $tx_land_loss = sprintf "%.2f", 9;
    }
    elsif ($tx_land eq "Woody Wetlands") {
      $tx_land_loss = sprintf "%.2f", 12;
    }
    elsif ($tx_land eq "Emergent Herbaceous Wetland") {
      $tx_land_loss = sprintf "%.2f", 12;
    }
    else {
      $tx_land_loss = sprintf "%.2f", 0;
    }
  }}
elsif ($country_tx ne "United States") {
  $graze_land   = "N/A";
  $tx_land      = "N/A";
  $rx_land      = "N/A";
  $rx_land_loss = "N/A";
  $tx_land_loss = "N/A";
}

## Terrain Specular Reflection Scanner & Test Plots (-ref.png)
#
# Initialize alongside $refl_summary so it is never undef:
my $refl_summary    = "None (no unobstructed specular ground reflection in K=[0.67..1.33])";
my $refl_summary_file = $refl_summary;
my $refl_color      = "green";
my $refl_phase_html = "N/A";
my $refl_los_html   = "N/A";
my $refl_best;
my $refl_fallback;
my $refl_point = "";

my $calc_fresnel_phase = sub {
  my ($psi_rad) = @_;
  my $sin_p  = sin($psi_rad);
  my $cos2_p = cos($psi_rad) ** 2;
  my $eta    = Math::Complex->make($diecon + 0, -17975.1 * $earcon / $frq_mhz);
  my $sq     = sqrt($eta - $cos2_p);
  my $gamma  = ($polar eq "Vertical")
    ? (($eta * $sin_p - $sq) / ($eta * $sin_p + $sq))
    : (($sin_p - $sq) / ($sin_p + $sq));
  my $rad = atan2($gamma->Im, $gamma->Re);
  my $deg = rad2deg($rad);
  $deg += 360 while $deg < 0;
  $deg -= 360 while $deg >= 360;
  return ($rad, $deg);
};

my @prof_raw;
my @blk_pts;

if (open(my $rk_fh, "<", "profile-k.gp")) {
  while (<$rk_fh>) {
    chomp;
    my ($d, $z) = split;
    push @prof_raw, [$d + 0, $z + 0] if defined $d && defined $z;
  }
  close $rk_fh;

  # Peak-preserving downsampled profile (~300 bins) for fast blockage checks
  if (@prof_raw > 300) {
    my $bins  = 300;
    my $bsize = @prof_raw / $bins;
    for my $b (0 .. $bins - 1) {
      my $i0 = int($b * $bsize);
      my $i1 = int(($b + 1) * $bsize) - 1;
      $i1 = $#prof_raw if $i1 > $#prof_raw;
      my $best_p = $prof_raw[$i0];
      for my $idx ($i0 .. $i1) {
        $best_p = $prof_raw[$idx] if $prof_raw[$idx][1] > $best_p->[1];
      }
      push @blk_pts, $best_p;
    }
  }
  else {
    @blk_pts = @prof_raw;
  }

  # Optional NLCD reflectivity lookup from lulc1.gp (US only)
  my %nlcd_rho = (
    '0x486DA2' => [0.90, 'Open Water'],
    '0xE7EFFC' => [0.70, 'Perennial Ice/Snow'],
    '0x71A4C1' => [0.65, 'Emergent Herbaceous Wetland'],
    '0xBBD7ED' => [0.45, 'Woody Wetlands'],
    '0xB3AFA4' => [0.40, 'Barren Land'],
    '0xE1CDCE' => [0.30, 'Developed, Open Space'],
    '0xDC9881' => [0.25, 'Developed, Low Intensity'],
    '0xF10100' => [0.25, 'Developed, Medium Intensity'],
    '0xAB0101' => [0.25, 'Developed, High Intensity'],
    '0xDDD83E' => [0.30, 'Pasture/Hay'],
    '0xAE7229' => [0.30, 'Cultivated Crops'],
    '0xEDECCD' => [0.25, 'Grassland/Herbaceous'],
    '0xD1BB82' => [0.15, 'Shrub/Scrub'],
    '0x6BA966' => [0.05, 'Deciduous Forest'],
    '0xBDCC93' => [0.05, 'Mixed Forest'],
    '0x1D6533' => [0.05, 'Evergreen Forest'],
  );

  my @lulc_lut;
  if ($do_lulc eq "yes" && $country_tx eq "United States" && open(my $lf, "<", "lulc1.gp")) {
    while (<$lf>) {
      chomp;
      my ($ld, undef, $lhex) = split /\t/;
      push @lulc_lut, [$ld + 0, $lhex] if defined $ld && defined $lhex;
    }
    close $lf;
  }

  my $k_min = ($k_str ne "Infinity" && $k < 0.667) ? $k : 0.667;
  my $k_max = ($k_str ne "Infinity" && $k > 1.333 && $k <= 4.0) ? $k : 1.333;
  my $l_idx = 0;
  my ($worst_fade_cand, $strongest_rho_cand);

  for my $pt (@prof_raw) {
    my ($d1, $zi) = @$pt;
    my $d2 = $dist_mi - $d1;
    next if $d1 < 0.1 || $d2 < 0.1;

    my $denom = 1.5 * ($d2 * ($tx_ant_ht_ov_ft - $zi) - $d1 * ($rx_ant_ht_ov_ft - $zi));
    my $numer = $d1 * $d2 * ($d1 - $d2);
    my $k_spec;

    if (abs($denom) < 1e-6) {
      next unless abs($numer) < 1e-3;
      $k_spec = ($k_str eq "Infinity") ? 1.333 : $k;
      $k_spec = $k_min if $k_spec < $k_min;
      $k_spec = $k_max if $k_spec > $k_max;
    }
    else {
      $k_spec = $numer / $denom;
      next if $k_spec < $k_min || $k_spec > $k_max;
    }

    my $h1_t = ($tx_ant_ht_ov_ft - $zi) - ($d1 ** 2) / (1.5 * $k_spec);
    my $h2_t = ($rx_ant_ht_ov_ft - $zi) - ($d2 ** 2) / (1.5 * $k_spec);
    next if $h1_t <= 0 || $h2_t <= 0;

    # Evaluate TX -> Refl and Refl -> RX LOS separately in K_spec-curved coordinates
    my $zi_c = $zi + ($d1 * $d2) / (1.5 * $k_spec);
    my ($leg1_min_ft, $leg2_min_ft) = (999999, 999999);
    for my $bp (@blk_pts) {
      my ($xj, $zj) = @$bp;
      next if abs($xj - $d1) < 0.05 || $xj < 0.05 || ($dist_mi - $xj) < 0.05;
      my $zj_c = $zj + ($xj * ($dist_mi - $xj)) / (1.5 * $k_spec);
      if ($xj < $d1) {
        my $ray_h = $tx_ant_ht_ov_ft + ($zi_c - $tx_ant_ht_ov_ft) * ($xj / $d1);
        my $clr   = $ray_h - $zj_c;
        $leg1_min_ft = $clr if $clr < $leg1_min_ft;
      }
      else {
        my $ray_h = $zi_c + ($rx_ant_ht_ov_ft - $zi_c) * (($xj - $d1) / $d2);
        my $clr   = $ray_h - $zj_c;
        $leg2_min_ft = $clr if $clr < $leg2_min_ft;
      }
    }
    my $leg1_clear = ($leg1_min_ft > 0) ? 1 : 0;
    my $leg2_clear = ($leg2_min_ft > 0) ? 1 : 0;
    my $blocked    = (!$leg1_clear || !$leg2_clear) ? 1 : 0;

    my $dir_h = $tx_ant_ht_ov_ft + ($rx_ant_ht_ov_ft - $tx_ant_ht_ov_ft) * ($d1 / $dist_mi);
    my $ci    = $dir_h - $zi_c;
    next if $ci <= 0;

    my $r1     = 72.05 * sqrt(($d1 * $d2) / ($frq_ghz * $dist_mi));
    my $n_fres = ($r1 > 0) ? (($ci / $r1) ** 2) : 0;

    my $psi = atan2($h1_t, 5280.0 * $d1);
    my ($surf_phase_rad, $surf_phase_deg) = $calc_fresnel_phase->($psi);
    my $phi = ($n_fres * 3.14159265358979) + $surf_phase_rad;

    # Antenna vertical pattern discrimination
    my $dir_ang_tx = rad2deg(atan(($rx_ant_ht_ov_ft - $tx_ant_ht_ov_ft) / (5280 * $dist_mi)));
    my $ref_ang_tx = rad2deg(atan(($zi_c - $tx_ant_ht_ov_ft) / (5280 * $d1)));
    my $dth_tx     = abs($ref_ang_tx - $dir_ang_tx);

    my $dir_ang_rx = -$dir_ang_tx;
    my $ref_ang_rx = rad2deg(atan(($zi_c - $rx_ant_ht_ov_ft) / (5280 * $d2)));
    my $dth_rx     = abs($ref_ang_rx - $dir_ang_rx);

    my $g_tx = ($tx_ant_bw > 0) ? exp(-2.0 * log(2.0) * (($dth_tx / $tx_ant_bw) ** 2)) : 1.0;
    my $g_rx = ($rx_ant_bw > 0) ? exp(-2.0 * log(2.0) * (($dth_rx / $rx_ant_bw) ** 2)) : 1.0;

    my ($rho0, $lc_name) = (0.70, "Default Terrain");
    if (@lulc_lut) {
      while ($l_idx < $#lulc_lut && abs($lulc_lut[$l_idx + 1][0] - $d1) <= abs($lulc_lut[$l_idx][0] - $d1)) {
        $l_idx++;
      }
      my $hex = $lulc_lut[$l_idx][1];
      if (exists $nlcd_rho{$hex}) {
        ($rho0, $lc_name) = @{$nlcd_rho{$hex}};
      }
    }

    my $rho_eff = $rho0 * $g_tx * $g_rx;
    my $amp     = sqrt(((1.0 + $rho_eff * cos($phi)) ** 2) + (($rho_eff * sin($phi)) ** 2));
    my $fade_db = ($amp > 0) ? (20.0 * log10($amp)) : -99.9;

    my $cand = {
      d1 => $d1, d2 => $d2, zi => $zi, k_spec => $k_spec,
      n_fres => $n_fres, rho_eff => $rho_eff, fade_db => $fade_db,
      lc => $lc_name, surf_phase_deg => $surf_phase_deg,
      leg1_clear => $leg1_clear, leg1_min_ft => $leg1_min_ft,
      leg2_clear => $leg2_clear, leg2_min_ft => $leg2_min_ft,
    };

    if ($blocked) {
      my $k_ref = ($k_str eq "Infinity") ? 1.333 : $k;
      if (!defined $refl_fallback || abs($k_spec - $k_ref) < abs($refl_fallback->{k_spec} - $k_ref)) {
        $refl_fallback = $cand;
      }
      next;
    }

    if (!defined $worst_fade_cand || $fade_db < $worst_fade_cand->{fade_db}) {
      $worst_fade_cand = $cand;
    }
    if (!defined $strongest_rho_cand || $rho_eff > $strongest_rho_cand->{rho_eff}) {
      $strongest_rho_cand = $cand;
    }
  }

  $refl_best = (defined $worst_fade_cand && $worst_fade_cand->{fade_db} < -0.5)
    ? $worst_fade_cand
    : $strongest_rho_cand;
}

my $format_los_leg = sub {
  my ($label, $is_clr, $min_ft) = @_;
  if ($min_ft >= 999998) {
    return "$label: <font color=\"red\">Clear (Multipath Active)</font>";
  }
  elsif ($is_clr) {
    return sprintf("%s: <font color=\"red\">Clear (Multipath Active)</font> (+%.1f ft)", $label, $min_ft);
  }
  else {
    return sprintf("%s: <font color=\"green\">Blocked (Shielded)</font> (%.1f ft)", $label, $min_ft);
  }
};

my $format_phase_info = sub {
  my ($n_fres, $surf_deg) = @_;
  my $path_deg = $n_fres * 180.0;
  my $path_mod = $path_deg - 360.0 * int($path_deg / 360.0);
  my $tot_deg  = $path_deg + $surf_deg;
  my $tot_mod  = $tot_deg - 360.0 * int($tot_deg / 360.0);
  my $type     = ($tot_mod >= 120 && $tot_mod <= 240) ? "Destructive" : (($tot_mod <= 60 || $tot_mod >= 300) ? "Constructive" : "Partial");
  return sprintf("%.1f&deg; at Refl. Point&nbsp;&nbsp;(Path &Delta;&phi;: %.1f&deg; &rarr; Total at RX: %.1f&deg;, %s)", $surf_deg, $path_mod, $tot_mod, $type);
};

if (defined $refl_best) {
  my $rd1   = $refl_best->{d1};
  my $rd2   = $refl_best->{d2};
  my $rz_k  = ($k_str eq "Infinity") ? $refl_best->{zi} : ($refl_best->{zi} + ($rd1 * $rd2) / (1.5 * $k));

  open(my $rfh, ">", "ref_ray.gp") or die "Can't open ref_ray.gp: $!\n";
  printf $rfh "0.000000\t%.6f\n%.6f\t%.6f\n%.6f\t%.6f\n",
    $tx_ant_ht_ov_ft, $rd1, $rz_k, $dist_mi, $rx_ant_ht_ov_ft;
  close $rfh;

  open(my $pfh, ">", "ref_pt.gp") or die "Can't open ref_pt.gp: $!\n";
  printf $pfh "%.6f\t%.6f\n", $rd1, $rz_k;
  close $pfh;

  my $rd1_s  = sprintf "%.2f", $rd1;
  my $rks_s  = sprintf "%.2f", $refl_best->{k_spec};
  my $rn_s   = sprintf "%.1f", $refl_best->{n_fres};
  my $rrho_s = sprintf "%.2f", $refl_best->{rho_eff};
  my $rf_s   = sprintf "%+.2f", $refl_best->{fade_db};
  my $rlc_s  = $refl_best->{lc};
  $refl_point = $rd1_s;

  $refl_summary      = "$rd1_s mi ($rlc_s)&nbsp;&bull;&nbsp;K = $rks_s&nbsp;&bull;&nbsp;Fresnel N = $rn_s&nbsp;&bull;&nbsp;&rho;<sub>eff</sub> = $rrho_s&nbsp;&bull;&nbsp;Fade: $rf_s dB";
  $refl_summary_file = "$rd1_s mi ($rlc_s)&nbsp;&bull;&nbsp;K = $rks_s&nbsp;&bull;&nbsp;Fresnel N = $rn_s&nbsp;&bull;&nbsp;<font face=\"Symbol\">r</font><sub>eff</sub> = $rrho_s&nbsp;&bull;&nbsp;Fade: $rf_s dB";

  $refl_color      = ($refl_best->{fade_db} <= -3.0) ? "red" : "blue";
  $refl_phase_html = $format_phase_info->($refl_best->{n_fres}, $refl_best->{surf_phase_deg});
  $refl_los_html   = $format_los_leg->("TX &rarr; Refl.", $refl_best->{leg1_clear}, $refl_best->{leg1_min_ft})
                   . " &nbsp;&bull;&nbsp; "
                   . $format_los_leg->("Refl. &rarr; RX", $refl_best->{leg2_clear}, $refl_best->{leg2_min_ft});

  my $ref_title = "Reflected Path ($rd1_s mi, K=$rks_s, N=$rn_s, $rf_s dB)";
  # Change "black" below to "#FF6600" or "#CC00CC" if you want a colored dash line
  my $ref_plot_tail = qq{, "ref_ray.gp" title "$ref_title" with lines lw 3.5 lc rgb "black" dashtype 2, "ref_pt.gp" notitle with points pt 7 ps 2.2 lc rgb "#FF6600"};

  if (-f "splat2.gp" && open(my $s2in, "<", "splat2.gp")) {
    my @lines = <$s2in>;
    close $s2in;
    open(my $s2out, ">", "splat2-ref.gp") or die "Can't open splat2-ref.gp: $!\n";
    for my $ln (@lines) {
      $ln =~ s{set output "TerrainProfile1\.png"}{set output "TerrainProfile-ref.png"};
      if ($ln =~ /^plot /) {
        print $s2out sprintf("set arrow from %.6f,%.2f to %.6f,%.2f front head size screen 0.008,30.0,20.0 filled lw 2 lc rgb \"#FF6600\"\n", $rd1, $min_elev, $rd1, $rz_k);
        print $s2out sprintf("set label \"Refl. %s mi\" center front at %.6f,%.2f tc rgb \"black\" offset 0,1.2\n", $rd1_s, $rd1, $min_elev);
        chomp $ln;
        print $s2out "$ln$ref_plot_tail\n";
      }
      else {
        print $s2out $ln;
      }
    }
    close $s2out;

	$ENV{'LC_ALL'} = 'en_US.UTF-8';
    $ENV{'LANG'}   = 'en_US.UTF-8';
    system($gnuplot, "splat2-ref.gp");
  }

  if ($do_lulc eq "yes" && $country_tx eq "United States" && -f "splat3.gp" && open(my $s3in, "<", "splat3.gp")) {
    my @lines = <$s3in>;
    close $s3in;
    open(my $s3out, ">", "splat3-ref.gp") or die "Can't open splat3-ref.gp: $!\n";
    for my $ln (@lines) {
      $ln =~ s{set output "LULCProfile1\.png"}{set output "LULCProfile1-ref.png"};
      if ($ln =~ /^plot /) {
        print $s3out sprintf("set arrow from %.6f,%.2f to %.6f,%.2f front head size screen 0.008,30.0,20.0 filled lw 2 lc rgb \"#FF6600\"\n", $rd1, $min_elev, $rd1, $rz_k);
        print $s3out sprintf("set label \"Refl. %s mi\" center front at %.6f,%.2f tc rgb \"black\" offset 0,1.2\n", $rd1_s, $rd1, $min_elev);
        chomp $ln;
        print $s3out "$ln$ref_plot_tail\n";
      }
      else {
        print $s3out $ln;
      }
    }
    close $s3out;

	$ENV{'LC_ALL'} = 'en_US.UTF-8';
    $ENV{'LANG'}   = 'en_US.UTF-8';
    system($gnuplot, "splat3-ref.gp");
  }
}
else {
  # No unobstructed specular reflection found; evaluate best blocked specular candidate or Boithias point at $k
  if (defined $refl_fallback) {
    my $rd1_s = sprintf "%.2f", $refl_fallback->{d1};
    my $rks_s = sprintf "%.2f", $refl_fallback->{k_spec};
    $refl_summary      = "Blocked Specular Candidate at $rd1_s mi ($refl_fallback->{lc}, K=$rks_s)";
	$refl_summary_file = $refl_summary;
    $refl_color      = "green";
    $refl_phase_html = $format_phase_info->($refl_fallback->{n_fres}, $refl_fallback->{surf_phase_deg});
    $refl_los_html   = $format_los_leg->("TX &rarr; Refl", $refl_fallback->{leg1_clear}, $refl_fallback->{leg1_min_ft})
                     . " &nbsp;&bull;&nbsp; "
                     . $format_los_leg->("Refl &rarr; RX", $refl_fallback->{leg2_clear}, $refl_fallback->{leg2_min_ft});
  }
  elsif (@prof_raw >= 2 && $grazing_dis_mi > 0.05 && $grazing_dis_mi < ($dist_mi - 0.05)) {
    my $rd1 = $grazing_dis_mi;
    my $rd2 = $dist_mi - $rd1;
    my $zi  = $prof_raw[0][1];
    my $best_diff = 999999;
    for my $pt (@prof_raw) {
      my $df = abs($pt->[0] - $rd1);
      if ($df < $best_diff) { $best_diff = $df; $zi = $pt->[1]; }
    }
    my $k_eval = ($k_str eq "Infinity") ? 1e6 : $k;
    my $zi_c   = $zi + ($rd1 * $rd2) / (1.5 * $k_eval);
    my $h1_t   = ($tx_ant_ht_ov_ft - $zi) - ($rd1 ** 2) / (1.5 * $k_eval);
    my $h2_t   = ($rx_ant_ht_ov_ft - $zi) - ($rd2 ** 2) / (1.5 * $k_eval);
    my ($leg1_min_ft, $leg2_min_ft) = (999999, 999999);
    for my $bp (@blk_pts) {
      my ($xj, $zj) = @$bp;
      next if abs($xj - $rd1) < 0.05 || $xj < 0.05 || ($dist_mi - $xj) < 0.05;
      my $zj_c = $zj + ($xj * ($dist_mi - $xj)) / (1.5 * $k_eval);
      if ($xj < $rd1) {
        my $ray_h = $tx_ant_ht_ov_ft + ($zi_c - $tx_ant_ht_ov_ft) * ($xj / $rd1);
        my $clr   = $ray_h - $zj_c;
        $leg1_min_ft = $clr if $clr < $leg1_min_ft;
      }
      else {
        my $ray_h = $zi_c + ($rx_ant_ht_ov_ft - $zi_c) * (($xj - $rd1) / $rd2);
        my $clr   = $ray_h - $zj_c;
        $leg2_min_ft = $clr if $clr < $leg2_min_ft;
      }
    }
    my $l1_ok = ($h1_t > 0 && $leg1_min_ft > 0) ? 1 : 0;
    my $l2_ok = ($h2_t > 0 && $leg2_min_ft > 0) ? 1 : 0;
    $leg1_min_ft = -1.0 if $h1_t <= 0 && $leg1_min_ft > 0;
    $leg2_min_ft = -1.0 if $h2_t <= 0 && $leg2_min_ft > 0;

    my $dir_h  = $tx_ant_ht_ov_ft + ($rx_ant_ht_ov_ft - $tx_ant_ht_ov_ft) * ($rd1 / $dist_mi);
    my $ci     = $dir_h - $zi_c;
    my $r1     = 72.05 * sqrt(($rd1 * $rd2) / ($frq_ghz * $dist_mi));
    my $n_fres = ($r1 > 0 && $ci > 0) ? (($ci / $r1) ** 2) : 0;
    my $psi    = atan2(($h1_t > 0 ? $h1_t : 1.0), 5280.0 * $rd1);
    my (undef, $surf_deg) = $calc_fresnel_phase->($psi);

    $refl_phase_html = $format_phase_info->($n_fres, $surf_deg);
    $refl_los_html   = $format_los_leg->("TX &rarr; Refl", $l1_ok, $leg1_min_ft)
                     . " &nbsp;&bull;&nbsp; "
                     . $format_los_leg->("Refl &rarr; RX", $l2_ok, $leg2_min_ft);
  }

  # Ensure -ref.png files still exist cleanly when no ray is plotted
  copy("TerrainProfile1.png", "TerrainProfile-ref.png") if -f "TerrainProfile1.png" && !-f "TerrainProfile-ref.png";
  copy("LULCProfile1.png", "LULCProfile1-ref.png")       if -f "LULCProfile1.png"    && !-f "LULCProfile1-ref.png";
}

# Add Image Watermark (single pass)
if (-f "LULCProfile1-ref.png") {
  if (-f "../../../../pics/logo.gif") {
    system("/usr/bin/convert", "LULCProfile1-ref.png",
         "(", "../../../../pics/logo.gif", "-alpha", "set", "-channel", "A", "-evaluate", "multiply", "0.10", "+channel", ")",
         "-gravity", "center", "-compose", "Over", "-composite",
         "-pointsize", "40", "-gravity", "center", "-fill", "rgba(0,0,0,0.1)", "-annotate", "+50+50", "GBPPR",
         "LULCProfile1-ref.png");
  }
  else {
    system("/usr/bin/convert", "LULCProfile1-ref.png",
         "-pointsize", "40", "-gravity", "center", "-fill", "rgba(0,0,0,0.1)", "-annotate", "+50+50", "GBPPR",
         "LULCProfile1-ref.png");
  }
}
############################################################################################
## Print Output HTML
#
$outpdf = "$rx_name" . "-to-" . "$tx_name" . ".pdf";

# Add Image Watermark (single pass)
if (-f "../../../../pics/logo.gif") {
  system("/usr/bin/convert", "TerrainProfile1.png",
         "(", "../../../../pics/logo.gif", "-alpha", "set", "-channel", "A", "-evaluate", "multiply", "0.10", "+channel", ")",
         "-gravity", "center", "-compose", "Over", "-composite",
         "-pointsize", "40", "-gravity", "center", "-fill", "rgba(0,0,0,0.1)", "-annotate", "+50+50", "GBPPR",
         "TerrainProfile1.png");
}
else {
  system("/usr/bin/convert", "TerrainProfile1.png",
         "-pointsize", "40", "-gravity", "center", "-fill", "rgba(0,0,0,0.1)", "-annotate", "+50+50", "GBPPR",
         "TerrainProfile1.png");
}

# Wait for all background coverage maps & AI report before generating PDF and showing results
waitpid($_, 0) for @bg_pids;
my ($has_lidar, $lidar_fres_str, $lidar_fres_at, $lidar_fres_color, $lidar_fres_stat, $lidar_fres_detail, $lidar_clutter_str) =
  (0, "N/A", "", "blue", "", "", "");

if (-s "lidar_profile.tsv" && open(my $lfh, "<", "lidar_profile.tsv")) {
  my $hdr = <$lfh>;
  my @lrows;
  while (<$lfh>) {
    chomp;
    my ($d1, $g_ft, $dsm_ft, $bldg_ft, $veg_ft, $hag_ft, $feat, $npts) = split /\t/;
    push @lrows, [$d1 + 0, $g_ft + 0, $dsm_ft + 0, $bldg_ft + 0, $hag_ft + 0, $feat] if defined $dsm_ft;
  }
  close $lfh;

  if (@lrows >= 2 && $dist_mi > 0) {
    $has_lidar = 1;
    my $l_tx_ov = $lrows[0][1] + $tx_ant_ht_ft;
    my $l_rx_ov = $lrows[-1][1] + $rx_ant_ht_ft;
    my ($min_pct, $min_mi, $min_feat, $min_hag) = (9999, 0, "", 0);
    my ($max_bldg_hag, $max_bldg_mi) = (0, 0);
    my ($max_hag, $max_hag_mi, $max_hag_feat) = (0, 0, "");

    for my $r (@lrows) {
      my ($d1, $g_ft, $dsm_ft, $bldg_ft, $hag_ft, $feat) = @$r;
      my $bldg_hag = $bldg_ft - $g_ft;
      if ($bldg_hag > $max_bldg_hag) { ($max_bldg_hag, $max_bldg_mi) = ($bldg_hag, $d1); }
      if ($hag_ft   > $max_hag)      { ($max_hag, $max_hag_mi, $max_hag_feat) = ($hag_ft, $d1, $feat); }

      my $d2 = $dist_mi - $d1;
      next if $d1 <= 0.02 || $d2 <= 0.02;
      my $h_lin = $l_tx_ov + ($l_rx_ov - $l_tx_ov) * ($d1 / $dist_mi);
      my $bulge = ($k_str eq "Infinity") ? 0 : (($d1 * $d2) / (1.5 * $k));
      my $r1    = 72.05 * sqrt(($d1 * $d2) / ($frq_ghz * $dist_mi));
      next unless $r1 > 0;
      my $pct = ((($h_lin - $bulge) - $dsm_ft) / $r1) * 100.0;
      if ($pct < $min_pct) {
        ($min_pct, $min_mi, $min_feat, $min_hag) = ($pct, $d1, $feat, $hag_ft);
      }
    }

    if ($min_pct < 9999) {
      $lidar_fres_str    = sprintf "%.1f%%", $min_pct;
      $lidar_fres_at     = sprintf "%.2f mi", $min_mi;
      $lidar_fres_color  = ($min_pct >= 60) ? "green" : "red";
      $lidar_fres_stat   = ($min_pct >= 60) ? "Pass (&ge; 60%)" : "Obstructed (&lt; 60%)";
      $lidar_fres_detail = sprintf "%s %.1f ft AGL", $min_feat, $min_hag;
      $lidar_clutter_str = sprintf "Max Clutter: %.1f ft AGL (%s at %.2f mi)&nbsp;&nbsp;&bull;&nbsp;&nbsp;Tallest Bldg: %.1f ft AGL (at %.2f mi)",
        $max_hag, $max_hag_feat, $max_hag_mi, $max_bldg_hag, $max_bldg_mi;
    }
  }
}


## ITU-R P.526-15 Diffraction Loss (§4.5 Complete Delta-Bullington + §4.1 Single Knife-Edge)
#
my $p526_J = sub {
  my ($nu) = @_;
  return 0.0 if !defined($nu) || $nu <= -0.78;
  my $t = $nu - 0.1;
  return 6.9 + 20.0 * log10(sqrt($t * $t + 1.0) + $t);
};

my $p526_spherical = sub {
  my ($d_km, $h1_m, $h2_m, $ae_km) = @_;
  return 0.0 if $d_km <= 0 || $ae_km > 1e7;
  $h1_m = 0.01 if $h1_m < 0.01;
  $h2_m = 0.01 if $h2_m < 0.01;

  my $er = $diecon + 0;
  my $sg = $earcon + 0;
  my $k_adm;
  if ($polar eq "Vertical") {
    my $kh = 0.36 * (($ae_km * $frq_mhz) ** (-1.0 / 3.0)) * (((($er - 1.0) ** 2) + ((18000.0 * $sg / $frq_mhz) ** 2)) ** -0.25);
    $k_adm = $kh * sqrt(($er ** 2) + ((18000.0 * $sg / $frq_mhz) ** 2));
  }
  else {
    $k_adm = 0.36 * (($ae_km * $frq_mhz) ** (-1.0 / 3.0)) * (((($er - 1.0) ** 2) + ((18000.0 * $sg / $frq_mhz) ** 2)) ** -0.25);
  }
  my $k2   = $k_adm * $k_adm;
  my $k4   = $k2 * $k2;
  my $beta = (1.0 + 1.6 * $k2 + 0.67 * $k4) / (1.0 + 4.5 * $k2 + 1.53 * $k4);

  my $X  = 2.188 * $beta * ($frq_mhz ** (1.0 / 3.0)) * ($ae_km ** (-2.0 / 3.0)) * $d_km;
  my $Y1 = 0.009575 * $beta * ($frq_mhz ** (2.0 / 3.0)) * ($ae_km ** (-1.0 / 3.0)) * $h1_m;
  my $Y2 = 0.009575 * $beta * ($frq_mhz ** (2.0 / 3.0)) * ($ae_km ** (-1.0 / 3.0)) * $h2_m;

  my $FX = ($X >= 1.6)
    ? (11.0 + 10.0 * log10($X) - 17.6 * $X)
    : (-20.0 * log10($X) - 5.6488 * ($X ** 1.425));

  my $B1  = $beta * $Y1;
  my $B2  = $beta * $Y2;
  my $GY1 = ($B1 > 2.0) ? (17.6 * sqrt($B1 - 1.1) - 5.0 * log10($B1 - 1.1) - 8.0) : (20.0 * log10($B1 + 0.1 * ($B1 ** 3)));
  my $GY2 = ($B2 > 2.0) ? (17.6 * sqrt($B2 - 1.1) - 5.0 * log10($B2 - 1.1) - 8.0) : (20.0 * log10($B2 + 0.1 * ($B2 ** 3)));

  my $lsph = -($FX + $GY1 + $GY2);
  return ($lsph > 0.0) ? $lsph : 0.0;
};

my $p526_bullington = sub {
  my ($pts_ref, $hts_m, $hrs_m, $ae_km, $lam_m) = @_;
  my $n = scalar(@$pts_ref);
  return (0.0, 0.0, -999.0, 0.0) if $n < 3;
  my $d = $pts_ref->[-1][0];
  return (0.0, 0.0, -999.0, 0.0) if $d <= 0.0;

  my $ce_half = ($ae_km > 1e7) ? 0.0 : (500.0 / $ae_km);
  my $str = ($hrs_m - $hts_m) / $d;
  my $stim = -1e18;
  my ($nu_max, $d_worst_km) = (-999.0, 0.0);

  for my $i (1 .. $n - 2) {
    my ($di, $hi) = @{$pts_ref->[$i]};
    next if $di <= 0.0 || $di >= $d;
    my $d2    = $d - $di;
    my $bulge = $ce_half * $di * $d2;
    my $s_i   = ($hi + $bulge - $hts_m) / $di;
    $stim     = $s_i if $s_i > $stim;

    my $hobs = $hi + $bulge - (($hts_m * $d2 + $hrs_m * $di) / $d);
    my $nu_i = $hobs * sqrt((0.002 * $d) / ($lam_m * $di * $d2));
    if ($nu_i > $nu_max) {
      $nu_max     = $nu_i;
      $d_worst_km = $di;
    }
  }

  my $l_ke = $p526_J->($nu_max);
  my $luc  = 0.0;

  if ($stim < $str) {
    $luc = $l_ke;
  }
  else {
    my $srim = -1e18;
    for my $i (1 .. $n - 2) {
      my ($di, $hi) = @{$pts_ref->[$i]};
      next if $di <= 0.0 || $di >= $d;
      my $d2  = $d - $di;
      my $s_r = ($hi + ($ce_half * $di * $d2) - $hrs_m) / $d2;
      $srim   = $s_r if $s_r > $srim;
    }
    my $denom = $stim + $srim;
    if ($denom > 1e-9) {
      my $db = ($hrs_m - $hts_m + $srim * $d) / $denom;
      if ($db > 0.001 && $db < ($d - 0.001)) {
        my $hb  = $hts_m + $stim * $db - (($hts_m * ($d - $db) + $hrs_m * $db) / $d);
        my $nub = $hb * sqrt((0.002 * $d) / ($lam_m * $db * ($d - $db)));
        $luc = $p526_J->($nub);
      }
      else {
        $luc = $l_ke;
      }
    }
  }

  my $lb = $luc + (1.0 - exp(-$luc / 6.0)) * (10.0 + 0.02 * $d);
  return ($lb, $l_ke, $nu_max, $d_worst_km);
};

my $calc_p526_15 = sub {
  my ($pts_ref, $hts_m, $hrs_m, $k_val_eval) = @_;
  my $n = scalar(@$pts_ref);
  return (0.0, 0.0, -999.0, 0.0, 0.0) if $n < 3;
  my $d = $pts_ref->[-1][0];
  return (0.0, 0.0, -999.0, 0.0, 0.0) if $d <= 0.0;

  my $ae_km = (!defined($k_val_eval) || $k_val_eval <= 0 || $k_val_eval >= 99) ? 1e9 : (6378.137 * $k_val_eval);
  my $lam_m = 299.792458 / $frq_mhz;

  # Step 1: Actual terrain Bullington loss Lba + Single Knife-Edge Lke
  my ($lba, $l_ke, $nu_max, $d_worst_km) = $p526_bullington->($pts_ref, $hts_m, $hrs_m, $ae_km, $lam_m);

  # Step 2: Smooth-Earth fit (ITU-R P.526-15 §4.5.2 Eqs. 58-64)
  my ($v1, $v2) = (0.0, 0.0);
  for my $i (1 .. $n - 1) {
    my ($d_prev, $h_prev) = @{$pts_ref->[$i - 1]};
    my ($d_curr, $h_curr) = @{$pts_ref->[$i]};
    my $dd = $d_curr - $d_prev;
    next if $dd <= 0.0;
    $v1 += $dd * ($h_curr + $h_prev);
    $v2 += $dd * ($h_curr * (2.0 * $d_curr + $d_prev) + $h_prev * ($d_curr + 2.0 * $d_prev));
  }
  my $hstip = (2.0 * $v1 * $d - $v2) / ($d * $d);
  my $hsrip = ($v2 - $v1 * $d) / ($d * $d);

  my ($hobs, $aobt, $aobr) = (0.0, 0.0, 0.0);
  for my $i (1 .. $n - 2) {
    my ($di, $hi) = @{$pts_ref->[$i]};
    next if $di <= 0.0 || $di >= $d;
    my $d2   = $d - $di;
    my $hobi = $hi - (($hts_m * $d2 + $hrs_m * $di) / $d);
    $hobs = $hobi if $hobi > $hobs;
    my $at = $hobi / $di;
    my $ar = $hobi / $d2;
    $aobt = $at if $at > $aobt;
    $aobr = $ar if $ar > $aobr;
  }

  my ($hstp, $hsrp);
  if ($hobs <= 0.0 || ($aobt + $aobr) <= 1e-12) {
    $hstp = $hstip;
    $hsrp = $hsrip;
  }
  else {
    my $gt = $aobt / ($aobt + $aobr);
    my $gr = $aobr / ($aobt + $aobr);
    $hstp  = $hstip - $hobs * $gt;
    $hsrp  = $hsrip - $hobs * $gr;
  }

  my $h0   = $pts_ref->[0][1];
  my $hn   = $pts_ref->[-1][1];
  my $hstd = ($hstp > $h0) ? $h0 : $hstp;
  my $hsrd = ($hsrp > $hn) ? $hn : $hsrp;

  my $hts_p = $hts_m - $hstd;
  my $hrs_p = $hrs_m - $hsrd;
  $hts_p = 0.01 if $hts_p < 0.01;
  $hrs_p = 0.01 if $hrs_p < 0.01;

  # Step 3: Smooth-profile Bullington Lbs + Spherical-Earth Lsph
  my @smooth_pts = map { [$_->[0], 0.0] } @$pts_ref;
  my ($lbs) = $p526_bullington->(\@smooth_pts, $hts_p, $hrs_p, $ae_km, $lam_m);
  my $lsph  = $p526_spherical->($d, $hts_p, $hrs_p, $ae_km);

  my $ld = $lba + (($lsph > $lbs) ? ($lsph - $lbs) : 0.0);
  $ld = 0.0 if $ld < 0.0;
  return ($ld, $l_ke, $nu_max, ($d_worst_km * 0.62137119), $lsph);
};

# Evaluate on SPLAT! bare terrain (profile-k.gp)
my @p526_terr_pts = map { [ $_->[0] * 1.609344, $_->[1] * 0.3048 ] } @prof_raw;
my $k_active_eval = ($k_str eq "Infinity") ? 1e9 : $k;

my ($p526_terr_db, $p526_terr_ke_db, $p526_terr_nu, $p526_terr_mi) = (0.0, 0.0, -999.0, 0.0);
my $p526_terr_k23_db = 0.0;
if (@p526_terr_pts >= 3) {
  ($p526_terr_db, $p526_terr_ke_db, $p526_terr_nu, $p526_terr_mi) =
    $calc_p526_15->(\@p526_terr_pts, $tx_ant_ht_ov_m, $rx_ant_ht_ov_m, $k_active_eval);
  ($p526_terr_k23_db) =
    $calc_p526_15->(\@p526_terr_pts, $tx_ant_ht_ov_m, $rx_ant_ht_ov_m, 0.667);
}

my $p526_terr_str     = sprintf "%.2f", $p526_terr_db;
my $p526_terr_ke_str  = sprintf "%.2f", $p526_terr_ke_db;
my $p526_terr_k23_str = sprintf "%.2f", $p526_terr_k23_db;
my $p526_terr_nu_str  = ($p526_terr_nu > -900) ? sprintf("%.2f", $p526_terr_nu) : "N/A";
my $p526_terr_mi_str  = sprintf "%.2f", $p526_terr_mi;
my $p526_terr_color   = ($p526_terr_db >= 3.0) ? "red" : (($p526_terr_db > 0.1) ? "#CC6600" : "green");

# Evaluate on 3DEP LiDAR DSM (buildings + trees) if available
my ($p526_lidar_db, $p526_lidar_ke_db, $p526_lidar_nu, $p526_lidar_mi, $p526_lidar_k23_db) = (0.0, 0.0, -999.0, 0.0, 0.0);
if ($has_lidar && -s "lidar_profile.tsv" && open(my $plfh, "<", "lidar_profile.tsv")) {
  my $lhdr = <$plfh>;
  my @lpts_km_m;
  my ($l_g_first, $l_g_last);
  while (<$plfh>) {
    chomp;
    my ($d1_m, $g_f, $dsm_f) = split /\t/;
    next unless defined $d1_m && defined $g_f && defined $dsm_f;
    $l_g_first //= $g_f;
    $l_g_last    = $g_f;
    push @lpts_km_m, [ $d1_m * 1.609344, $dsm_f * 0.3048 ];
  }
  close $plfh;
  if (@lpts_km_m >= 2) {
    unshift @lpts_km_m, [ 0.0, $l_g_first * 0.3048 ] if $lpts_km_m[0][0] > 0.001;
    push @lpts_km_m, [ $dist_km, $l_g_last * 0.3048 ] if $lpts_km_m[-1][0] < ($dist_km - 0.001);
    $lpts_km_m[0][1]  = $l_g_first * 0.3048;
    $lpts_km_m[-1][1] = $l_g_last  * 0.3048;
    my $l_hts_m = ($l_g_first + $tx_ant_ht_ft) * 0.3048;
    my $l_hrs_m = ($l_g_last  + $rx_ant_ht_ft) * 0.3048;
    ($p526_lidar_db, $p526_lidar_ke_db, $p526_lidar_nu, $p526_lidar_mi) =
      $calc_p526_15->(\@lpts_km_m, $l_hts_m, $l_hrs_m, $k_active_eval);
    ($p526_lidar_k23_db) =
      $calc_p526_15->(\@lpts_km_m, $l_hts_m, $l_hrs_m, 0.667);
  }
}

my $p526_lidar_str     = sprintf "%.2f", $p526_lidar_db;
my $p526_lidar_ke_str  = sprintf "%.2f", $p526_lidar_ke_db;
my $p526_lidar_k23_str = sprintf "%.2f", $p526_lidar_k23_db;
my $p526_lidar_nu_str  = ($p526_lidar_nu > -900) ? sprintf("%.2f", $p526_lidar_nu) : "N/A";
my $p526_lidar_mi_str  = sprintf "%.2f", $p526_lidar_mi;
my $p526_lidar_color   = ($p526_lidar_db >= 3.0) ? "red" : (($p526_lidar_db > 0.1) ? "#CC6600" : "green");


## ITU-R P.530-18/19 Annual Rain Availability (against Composite Fade Margin)
#
my $itu_rain_avail_html = "N/A";
if ($itu_rain_valid && $itu_A001 > 0) {
  my $itu_ap = sub {
    my ($p_pct) = @_;
    my $lp = log10($p_pct);
    return $itu_A001 * $itu_C1 * ($p_pct ** -($itu_C2 + $itu_C3 * $lp));
  };
  if ($cmp_itm <= 0) {
    $itu_rain_avail_html = "<font color=\"red\">0.00000%</font> (Composite Fade Margin &le; 0 dB)";
  }
  else {
    my $a_0001 = $itu_ap->(0.001);
    my $a_100  = $itu_ap->(1.0);
    if ($cmp_itm >= $a_0001) {
      $itu_rain_avail_html = "<font color=\"green\">&gt; 99.999%</font> (&lt; 5.26 min/yr rain outage)";
    }
    elsif ($cmp_itm <= $a_100) {
      $itu_rain_avail_html = "<font color=\"red\">&lt; 99.0%</font> (&gt; 87.66 hr/yr rain outage)";
    }
    else {
      my ($lo, $hi) = (-3.0, 0.0);
      for (1 .. 32) {
        my $mid = 0.5 * ($lo + $hi);
        if ($itu_ap->(10 ** $mid) > $cmp_itm) { $lo = $mid; }
        else { $hi = $mid; }
      }
      my $p_out = 10 ** (0.5 * ($lo + $hi));
      my $rel   = 100.0 - $p_out;
      my $secs  = ($p_out / 100.0) * 31557600.0;
      my $dur_s = ($secs < 60) ? sprintf("%.1f sec/yr", $secs)
                : ($secs < 3600) ? sprintf("%.1f min/yr", $secs / 60.0)
                : sprintf("%.2f hr/yr", $secs / 3600.0);
      $itu_rain_avail_html = sprintf("<font color=\"blue\">%.5f%%</font> (<font color=\"blue\">%s</font> rain outage)", $rel, $dur_s);
    }
  }
}
elsif ($frq_ghz < 1.0) {
  $itu_rain_avail_html = "Not Applicable (&lt; 1 GHz)";
}

## Antenna Pointing / Tower-Sway Loss Sensitivity
#
my $sway05_tx = ($tx_ant_bw > 0) ? (12.0 * ((0.5 / $tx_ant_bw) ** 2)) : 0.0;
my $sway10_tx = ($tx_ant_bw > 0) ? (12.0 * ((1.0 / $tx_ant_bw) ** 2)) : 0.0;
my $sway05_rx = ($rx_ant_bw > 0) ? (12.0 * ((0.5 / $rx_ant_bw) ** 2)) : 0.0;
my $sway10_rx = ($rx_ant_bw > 0) ? (12.0 * ((1.0 / $rx_ant_bw) ** 2)) : 0.0;
my $sway05_tot = $sway05_tx + $sway05_rx;
my $sway10_tot = $sway10_tx + $sway10_rx;

my $sway05_tx_s  = sprintf "%.2f", $sway05_tx;
my $sway10_tx_s  = sprintf "%.2f", $sway10_tx;
my $sway05_rx_s  = sprintf "%.2f", $sway05_rx;
my $sway10_rx_s  = sprintf "%.2f", $sway10_rx;
my $sway05_tot_s = sprintf "%.2f", $sway05_tot;
my $sway10_tot_s = sprintf "%.2f", $sway10_tot;

my $sway_denom = ($tx_ant_bw > 0 && $rx_ant_bw > 0) ? (12.0 * ((1.0 / ($tx_ant_bw ** 2)) + (1.0 / ($rx_ant_bw ** 2)))) : 0.0;
my $sway_max_deg = ($cmp_itm > 0 && $sway_denom > 0) ? sprintf("%.2f", sqrt($cmp_itm / $sway_denom)) : "0.00";
my $sway_color   = ($sway10_tot >= 6.0) ? "red" : (($sway10_tot >= 2.0) ? "#CC6600" : "green");
my $sway_flag    = ($sway10_tot >= 6.0) ? "HIGH SWAY SENSITIVITY" : (($sway10_tot >= 2.0) ? "Moderate Sway Sensitivity" : "Low Sway Sensitivity");

## Sub-Refractive Clearance (K=2/3 & K=1/2) & Diffraction Fade Check
#
my $calc_k_fres_clearance = sub {
  my ($pts_ref, $hts_m, $hrs_m, $k_val_eval, $extra_clutter_m) = @_;
  my $n = scalar(@$pts_ref);
  return (9999.0, 0.0) if $n < 3;
  my $d = $pts_ref->[-1][0];
  return (9999.0, 0.0) if $d <= 0.0;

  my $ae_km  = ($k_val_eval <= 0 || $k_val_eval >= 99) ? 1e9 : (6378.137 * $k_val_eval);
  my $ce_half = ($ae_km > 1e7) ? 0.0 : (500.0 / $ae_km);
  my $d_mi_tot = $d * 0.62137119;
  my ($min_pct, $min_mi) = (9999.0, 0.0);

  for my $i (1 .. $n - 2) {
    my ($di, $hi) = @{$pts_ref->[$i]};
    my $d1_mi = $di * 0.62137119;
    my $d2_mi = $d_mi_tot - $d1_mi;
    next if $d1_mi <= 0.05 || $d2_mi <= 0.05;
    my $d2    = $d - $di;
    my $bulge = $ce_half * $di * $d2;
    my $ray_m = ($hts_m * $d2 + $hrs_m * $di) / $d;
    my $r1_m  = 21.96084 * sqrt(($d1_mi * $d2_mi) / ($frq_ghz * $d_mi_tot));
    next unless $r1_m > 0;
    my $pct = (($ray_m - ($hi + $extra_clutter_m + $bulge)) / $r1_m) * 100.0;
    if ($pct < $min_pct) {
      $min_pct = $pct;
      $min_mi  = $d1_mi;
    }
  }
  return ($min_pct, $min_mi);
};

my ($sub_terr_k23_pct, $sub_terr_k23_mi) = $calc_k_fres_clearance->(\@p526_terr_pts, $tx_ant_ht_ov_m, $rx_ant_ht_ov_m, 0.667, ($clutter == 1 ? $gc_m : 0.0));
my ($sub_terr_k12_pct, $sub_terr_k12_mi) = $calc_k_fres_clearance->(\@p526_terr_pts, $tx_ant_ht_ov_m, $rx_ant_ht_ov_m, 0.500, ($clutter == 1 ? $gc_m : 0.0));

my ($sub_lidar_k23_pct, $sub_lidar_k23_mi, $sub_lidar_k12_pct, $sub_lidar_k12_mi) = (9999.0, 0.0, 9999.0, 0.0);
if ($has_lidar && -s "lidar_profile.tsv" && open(my $slfh, "<", "lidar_profile.tsv")) {
  my $shdr = <$slfh>;
  my @slpts;
  my ($sg0, $sg1);
  while (<$slfh>) {
    chomp;
    my ($d1_m, $g_f, $dsm_f) = split /\t/;
    next unless defined $d1_m && defined $g_f && defined $dsm_f;
    $sg0 //= $g_f;
    $sg1   = $g_f;
    push @slpts, [ $d1_m * 1.609344, $dsm_f * 0.3048 ];
  }
  close $slfh;
  if (@slpts >= 2) {
    unshift @slpts, [ 0.0, $sg0 * 0.3048 ] if $slpts[0][0] > 0.001;
    push @slpts, [ $dist_km, $sg1 * 0.3048 ] if $slpts[-1][0] < ($dist_km - 0.001);
    $slpts[0][1]  = $sg0 * 0.3048;
    $slpts[-1][1] = $sg1 * 0.3048;
    my $sl_hts = ($sg0 + $tx_ant_ht_ft) * 0.3048;
    my $sl_hrs = ($sg1 + $rx_ant_ht_ft) * 0.3048;
    ($sub_lidar_k23_pct, $sub_lidar_k23_mi) = $calc_k_fres_clearance->(\@slpts, $sl_hts, $sl_hrs, 0.667, 0.0);
    ($sub_lidar_k12_pct, $sub_lidar_k12_mi) = $calc_k_fres_clearance->(\@slpts, $sl_hts, $sl_hrs, 0.500, 0.0);
  }
}

my $worst_k23_diff_db = ($has_lidar && $p526_lidar_k23_db > $p526_terr_k23_db) ? $p526_lidar_k23_db : $p526_terr_k23_db;
my $norm_diff_db      = ($has_lidar && $p526_lidar_db     > $p526_terr_db)     ? $p526_lidar_db     : $p526_terr_db;
my $sub_diff_penalty  = ($worst_k23_diff_db > $norm_diff_db) ? ($worst_k23_diff_db - $norm_diff_db) : 0.0;
my $sub_rem_fm        = sprintf "%.2f", ($cmp_itm - $sub_diff_penalty);

my $fmt_sub_clr = sub {
  my ($pct, $mi) = @_;
  return "N/A" unless $pct < 9999;
  my $col = ($pct < 0) ? "red" : "blue"; # Change 0 to 30 if <30% should also be red
  return sprintf("<font color=\"%s\">%.1f</font>%% at <font color=\"blue\">%.2f</font> mi", $col, $pct, $mi);
};

my $sub_terr_k23_s    = $fmt_sub_clr->($sub_terr_k23_pct, $sub_terr_k23_mi);
my $sub_terr_k12_s    = $fmt_sub_clr->($sub_terr_k12_pct, $sub_terr_k12_mi);
my $sub_worst_pct     = ($has_lidar && $sub_lidar_k23_pct < $sub_terr_k23_pct) ? $sub_lidar_k23_pct : $sub_terr_k23_pct;
my $sub_risk_color    = ($sub_worst_pct < 0 || $sub_rem_fm <= 0) ? "red" : (($sub_worst_pct < 30) ? "#CC6600" : "green");
my $sub_risk_stat     = ($sub_worst_pct < 0 || $sub_rem_fm <= 0) ? "Sub-Refractive Risk" : (($sub_worst_pct < 30) ? "Marginal (&lt; 30%)" : "Clear");
my $sub_lidar_html    = ($has_lidar && $sub_lidar_k23_pct < 9999)
  ? ("<br>LiDAR DSM: " . $fmt_sub_clr->($sub_lidar_k23_pct, $sub_lidar_k23_mi) . " (K=&frac23;) &bull; " . $fmt_sub_clr->($sub_lidar_k12_pct, $sub_lidar_k12_mi) . " (K=&frac12;)")
  : "";

## Dual-Polarization XPD (Cross-Polarization Discrimination) Rain Check (ITU-R P.530 §4.2.1)
#
my ($xpd_mean_db, $xpd_min_db, $xpd_status, $xpd_color, $xpd_html) = ("N/A", "N/A", "N/A", "blue", "N/A");
if ($frq_ghz >= 4.0 && $frq_ghz <= 40.0 && $itu_A001_circ > 0.1) {
  my $vf = ($frq_ghz <= 20.0) ? (12.8 * ($frq_ghz ** 0.19)) : 22.6;
  my $log_cpa = log10($itu_A001_circ);
  my $u_mean  = 15.0 + 30.0 * log10($frq_ghz);
  my $u_min   =  9.0 + 30.0 * log10($frq_ghz);
  my $x_mean  = $u_mean - $vf * $log_cpa;
  my $x_min   = $u_min  - $vf * $log_cpa;
  $xpd_mean_db = sprintf "%.2f", $x_mean;
  $xpd_min_db  = sprintf "%.2f", $x_min;
  if ($x_min < 15.0) {
    $xpd_color  = "red";
    $xpd_status = "HIGH DUAL-POL / XPIC RISK";
  }
  elsif ($x_mean < 22.0) {
    $xpd_color  = "#CC6600";
    $xpd_status = "Moderate XPD Degradation";
  }
  else {
    $xpd_color  = "green";
    $xpd_status = "Good XPD Margin";
  }
  $xpd_html = sprintf(
    "Mean: <font color=\"blue\">%s dB</font> / Lower Bound: <font color=\"%s\">%s dB</font> (at CPA<sub>0.01</sub>=%.2f dB &mdash; <font color=\"%s\">%s</font>)",
    $xpd_mean_db, $xpd_color, $xpd_min_db, $itu_A001_circ, $xpd_color, $xpd_status
  );
}
elsif ($frq_ghz < 4.0) {
  $xpd_html = "Minimal (&lt; 4 GHz rain depolarization negligible)";
}
else {
  $xpd_html = "N/A (CPA<sub>0.01</sub> &le; 0.1 dB)";
}

## ACM (Adaptive Coding & Modulation) Step-Down Table
#
my $calc_rain_rel_for_fm = sub {
  my ($fm_val) = @_;
  return ("N/A", "N/A") unless $itu_rain_valid && $itu_A001 > 0;
  return ("0.00000%", "All Year") if $fm_val <= 0;
  my $itu_ap = sub {
    my ($p_pct) = @_;
    return $itu_A001 * $itu_C1 * ($p_pct ** -($itu_C2 + $itu_C3 * log10($p_pct)));
  };
  return ("&gt; 99.999%", "&lt; 5.3 min/yr") if $fm_val >= $itu_ap->(0.001);
  return ("&lt; 99.0%",    "&gt; 87.7 hr/yr") if $fm_val <= $itu_ap->(1.0);
  my ($lo, $hi) = (-3.0, 0.0);
  for (1 .. 32) {
    my $mid = 0.5 * ($lo + $hi);
    if ($itu_ap->(10 ** $mid) > $fm_val) { $lo = $mid; } else { $hi = $mid; }
  }
  my $p_out = 10 ** (0.5 * ($lo + $hi));
  my $secs  = ($p_out / 100.0) * 31557600.0;
  my $dur   = ($secs < 60) ? sprintf("%.1f s/yr", $secs)
            : ($secs < 3600) ? sprintf("%.1f min/yr", $secs / 60.0)
            : sprintf("%.2f hr/yr", $secs / 3600.0);
  return (sprintf("%.5f%%", 100.0 - $p_out), $dur);
};

my @ACM_SPEC = (
  ["Target Mode ($BER_crit)", 0,  "100%"],
  ["ACM Step -1",            4,  "~75%"],
  ["ACM Step -2",            8,  "~55%"],
  ["ACM Step -3",            13, "~35%"],
  ["ACM Step -4",            18, "~20%"],
  ["ACM Base (QPSK-tier)",   22, "~10%"],
);

my @acm_rows;
my ($acm_html_rows, $acm_pdf_rows) = ("", "");
for my $tier (@ACM_SPEC) {
  my ($t_name, $gain_db, $cap_pct) = @$tier;
  my $t_thresh = sprintf "%.2f", ($BER_dbm - $gain_db);
  my $t_tfm    = $tfm_itm + $gain_db;
  my $t_cfm    = composite_fm($t_tfm, $dfm, $eifm, $aifm);

  # Vigants ITWOM Annual Availability
  my ($vig_rel_s, $vig_out_s);
  if ($t_tfm <= 0) {
    $vig_rel_s = "0.00000%";
    $vig_out_s = "365.25 days/yr";
  }
  else {
    my $u_v = $cli_vig * ($frq_ghz / 4.0) * (10 ** -5) * ($dist_mi ** 3) * (10 ** -($t_cfm / 10.0));
    my $s_v = $u_v * 2680000.0 * 3.0 * ($vig_temp_f / 50.0);
    $s_v    = 31557600.0 if $s_v > 31557600.0;
    my $r_v = 100.0 - (100.0 * ($s_v / 31557600.0));
    $r_v    = 99.9999999 if $r_v > 99.9999999;
    $vig_rel_s = sprintf "%.6f%%", $r_v;
    $vig_out_s = ($s_v < 60) ? sprintf("%.2f s/yr", $s_v)
               : ($s_v < 3600) ? sprintf("%.2f min/yr", $s_v / 60.0)
               : ($s_v < 86400) ? sprintf("%.2f hr/yr", $s_v / 3600.0)
               : sprintf("%.2f days/yr", $s_v / 86400.0);
  }

  # ITU-R P.530 Annual Availability
  my (undef, undef, undef, $p530_r, $p530_d, $p530_u) = $calc_p530_outage->($p530_p0, $t_cfm);
  my $p530_rel_s = sprintf "%.6f%%", $p530_r;
  my $p530_out_s = "$p530_d $p530_u/yr";

  # ITU-R P.530 Rain Availability
  my ($rain_rel_s, $rain_out_s) = $calc_rain_rel_for_fm->($t_cfm);

  my $fm_col = ($t_cfm <= 0) ? "red" : (($t_cfm < 10) ? "#CC6600" : "blue");
  my $row_str = sprintf(
    "<tr><td><b>%s</b> (+%d dB)</td><td align=\"center\">%s</td><td align=\"center\"><font color=\"blue\">%s</font></td><td align=\"center\"><font color=\"%s\">%s</font></td><td align=\"center\"><font color=\"blue\">%s</font><br>(%s)</td><td align=\"center\"><font color=\"blue\">%s</font><br>(%s)</td><td align=\"center\">%s<br>(%s)</td></tr>\n",
    $t_name, $gain_db, $cap_pct, $t_thresh, $fm_col, $t_cfm,
    $vig_rel_s, $vig_out_s, $p530_rel_s, $p530_out_s, $rain_rel_s, $rain_out_s
  );
  $acm_html_rows .= $row_str;
  $acm_pdf_rows  .= "  " . $row_str;

  push @acm_rows, {
    tier => $t_name, gain_db => $gain_db, capacity => $cap_pct,
    threshold_dbm => $t_thresh + 0, composite_fm_db => $t_cfm + 0,
    vigants_avail_pct => $vig_rel_s, p530_avail_pct => sprintf("%.6f", $p530_r) + 0,
  };
}

## Color-Coded Fresnel Clearance Segments for Leaflet Maps
#
my ($dir_path_js, $topo_path_js);
{
  my @clr_pts;
  my $clr_src_label = "SPLAT! Terrain";

  if ($has_lidar && -s "lidar_profile.tsv" && open(my $cfh, "<", "lidar_profile.tsv")) {
    my $hdr = <$cfh>;
    my @raw_l;
    while (<$cfh>) {
      chomp;
      my ($d1_m, $g_f, $dsm_f) = split /\t/;
      push @raw_l, [$d1_m + 0, $g_f + 0, $dsm_f + 0] if defined $d1_m && defined $g_f && defined $dsm_f;
    }
    close $cfh;
    if (@raw_l >= 2) {
      $clr_src_label = "3DEP LiDAR DSM";
      my $tx_ov = $raw_l[0][1] + $tx_ant_ht_ft;
      my $rx_ov = $raw_l[-1][1] + $rx_ant_ht_ft;
      for my $r (@raw_l) {
        my ($d1_m, $g_f, $dsm_f) = @$r;
        my $d2_m = $dist_mi - $d1_m;
        my $pct = 100.0;
        if ($d1_m > 0.03 && $d2_m > 0.03) {
          my $h_lin = $tx_ov + ($rx_ov - $tx_ov) * ($d1_m / $dist_mi);
          my $bulge = ($k_str eq "Infinity") ? 0.0 : (($d1_m * $d2_m) / (1.5 * $k));
          my $r1    = 72.05 * sqrt(($d1_m * $d2_m) / ($frq_ghz * $dist_mi));
          $pct = ($r1 > 0) ? (((($h_lin - $bulge) - $dsm_f) / $r1) * 100.0) : 100.0;
        }
        push @clr_pts, [$d1_m, $pct];
      }
    }
  }

  if (!@clr_pts && open(my $pf, "<", "profile2.gp")) {
    while (<$pf>) {
      chomp;
      my ($d1_m, $elev_f) = split;
      next unless defined $d1_m && defined $elev_f;
      my $d2_m = $dist_mi - $d1_m;
      my $pct  = 100.0;
      if ($d1_m > 0.03 && $d2_m > 0.03) {
        my $ref = $tx_ant_ht_ov_ft + ($rx_ant_ht_ov_ft - $tx_ant_ht_ov_ft) * ($d1_m / $dist_mi);
        my $r1  = 72.05 * sqrt(($d1_m * $d2_m) / ($frq_ghz * $dist_mi));
        my $eff = $elev_f + ($clutter == 1 ? $gc_ft : 0);
        $pct    = ($r1 > 0) ? ((($ref - $eff) / $r1) * 100.0) : 100.0;
      }
      push @clr_pts, [$d1_m, $pct];
    }
    close $pf;
  }

  my @segs;
  if (@clr_pts >= 2 && $dist_mi > 0) {
    # Downsample to ~120 sample points preserving worst clearance per bin
    my @samp;
    if (@clr_pts > 120) {
      my $bins = 120;
      my $bsz  = @clr_pts / $bins;
      for my $b (0 .. $bins - 1) {
        my $i0 = int($b * $bsz);
        my $i1 = int(($b + 1) * $bsz) - 1;
        $i1 = $#clr_pts if $i1 > $#clr_pts;
        my $worst = $clr_pts[$i0];
        for my $k_i ($i0 .. $i1) {
          $worst = $clr_pts[$k_i] if $clr_pts[$k_i][1] < $worst->[1];
        }
        push @samp, $worst;
      }
    }
    else {
      @samp = @clr_pts;
    }

    unshift @samp, [0.0, 100.0] if $samp[0][0] > 0.01;
    push @samp, [$dist_mi, 100.0] if $samp[-1][0] < $dist_mi - 0.01;

    my $color_for = sub {
      my ($pct) = @_;
      return "#FF1E1E" if $pct < 0.0;
      return "#FFC800" if $pct < 60.0;
      return "#00E600";
    };

    my ($cur_col, $cur_start, $cur_worst, $cur_worst_mi) = ($color_for->($samp[0][1]), 0, $samp[0][1], $samp[0][0]);
    for my $i (1 .. $#samp) {
      my ($d_i, $p_i) = @{$samp[$i]};
      my $col_i = $color_for->($p_i);
      if ($col_i ne $cur_col) {
        push @segs, [$samp[$cur_start][0], $d_i, $cur_col, $cur_worst, $cur_worst_mi];
        $cur_col      = $col_i;
        $cur_start    = $i;
        $cur_worst    = $p_i;
        $cur_worst_mi = $d_i;
      }
      elsif ($p_i < $cur_worst) {
        $cur_worst    = $p_i;
        $cur_worst_mi = $d_i;
      }
    }
    push @segs, [$samp[$cur_start][0], $samp[-1][0], $cur_col, $cur_worst, $cur_worst_mi];
  }

  if (@segs) {
    my @js_segs;
    for my $sg (@segs) {
      my ($d0, $d1, $col, $wpct, $wmi) = @$sg;
      my ($la0, $lw0) = ($d0 <= 0.001) ? ($LAT1, -$LON1_geo) : _direct_point($LAT1, -$LON1_geo, $d0 * 1.609344, $AZSP);
      my ($la1, $lw1) = ($d1 >= $dist_mi - 0.001) ? ($LAT2, -$LON2_geo) : _direct_point($LAT1, -$LON1_geo, $d1 * 1.609344, $AZSP);
      my $lo0 = -$lw0;
      my $lo1 = -$lw1;
      my $st_lbl = ($col eq "#FF1E1E") ? "OBSTRUCTED (&lt; 0%)" : (($col eq "#FFC800") ? "MARGINAL (0-60%)" : "CLEAR (&ge; 60%)");
      my $pop = sprintf("<b>Path Span: %.2f &ndash; %.2f mi</b><br>Status: <b>%s</b><br>Worst 1st Fresnel: %.1f%% at %.2f mi<br>Source: %s",
                        $d0, $d1, $st_lbl, $wpct, $wmi, $clr_src_label);
      push @js_segs, "L.polyline([[$la0, $lo0], [$la1, $lo1]], { color: '$col', weight: 4 }).bindPopup('$pop')";
    }
    my $seg_list = join(",\n    ", @js_segs);
    $dir_path_js  = "  var pathLine = L.layerGroup([\n    L.polyline([[$LAT1, $LON1_geo], [$LAT2, $LON2_geo]], { color: '#000000', weight: 6 }),\n    $seg_list\n  ]).addTo(map);";
    $topo_path_js = "  var pathBorder = L.polyline([[$LAT1, $LON1_geo], [$LAT2, $LON2_geo]], { color: '#000000', weight: 6 });\n  var pathGroup  = L.layerGroup([\n    pathBorder,\n    $seg_list\n  ]).addTo(map);";
  }
  else {
    $dir_path_js  = "  var pathLine = L.polyline([[$LAT1, $LON1_geo], [$LAT2, $LON2_geo]], { color: '#00E600', weight: 3 }).addTo(map);";
    $topo_path_js = "  var pathBorder = L.polyline([[$LAT1, $LON1_geo], [$LAT2, $LON2_geo]], { color: '#000000', weight: 5 }).addTo(map);\n  var pathLine   = L.polyline([[$LAT1, $LON1_geo], [$LAT2, $LON2_geo]], { color: '#00E600', weight: 3 }).addTo(map);\n  var pathGroup  = L.layerGroup([pathBorder, pathLine]).addTo(map);";
  }
}

## JSON Link Summary Export (summary.json)
#
{
  my $json_str;
  $json_str = sub {
    my ($v) = @_;
    return "null" unless defined $v;
    if (ref($v) eq "HASH") {
      my @kv = map { $json_str->($_) . ": " . $json_str->($v->{$_}) } sort keys %$v;
      return "{" . join(", ", @kv) . "}";
    }
    if (ref($v) eq "ARRAY") {
      return "[" . join(", ", map { $json_str->($_) } @$v) . "]";
    }
    if ($v =~ /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$/) {
      return $v;
    }
    my $s = "$v";
    $s =~ s/\\/\\\\/g;
    $s =~ s/"/\\"/g;
    $s =~ s/\r/\\r/g;
    $s =~ s/\n/\\n/g;
    $s =~ s/\t/\\t/g;
    return qq{"$s"};
  };

  my $summary_obj = {
    meta => {
      version       => $ver,
      timestamp_utc => sprintf("%04d-%02d-%02dT%02d:%02d:%02dZ", $year, $mon, $mday, $hour, $min, $sec),
      project       => $project,
      quality       => $qual,
    },
    tx => {
      name           => $tx_name,
      lat            => $LAT1 + 0,
      lon            => $LON1_geo + 0,
      country        => $country_tx,
      state          => $state_tx,
      city           => $city_tx,
      ground_ft      => $tx_elv_ft + 0,
      ant_agl_ft     => $tx_ant_ht_ft + 0,
      ant_amsl_ft    => $tx_ant_ht_ov_ft + 0,
      azimuth_tn_deg => $AZSP + 0,
      azimuth_mn_deg => $AZSP_MN + 0,
      pwr_out_dbm    => $pwr_out_dbm + 0,
      cable_loss_db  => $tx_total_cable_loss + 0,
      ant_gain_dbi   => $tx_ant_gain_dbi + 0,
      ant_bw_deg     => $tx_ant_bw + 0,
      eirp_dbm       => $eirp + 0,
      sway_05_db     => $sway05_tx_s + 0,
      sway_10_db     => $sway10_tx_s + 0,
    },
    rx => {
      name           => $rx_name,
      lat            => $LAT2 + 0,
      lon            => $LON2_geo + 0,
      country        => $country_rx,
      state          => $state_rx,
      city           => $city_rx,
      ground_ft      => $rx_elv_ft + 0,
      ant_agl_ft     => $rx_ant_ht_ft + 0,
      ant_amsl_ft    => $rx_ant_ht_ov_ft + 0,
      azimuth_tn_deg => $AZLP + 0,
      azimuth_mn_deg => $AZLP_MN + 0,
      cable_loss_db  => $rx_total_cable_loss + 0,
      ant_gain_dbi   => $rx_ant_gain_dbi + 0,
      ant_bw_deg     => $rx_ant_bw + 0,
      threshold_dbm  => $BER_dbm + 0,
      sway_05_db     => $sway05_rx_s + 0,
      sway_10_db     => $sway10_rx_s + 0,
    },
    path => {
      distance_mi                => $dist_mi + 0,
      distance_km                => $dist_km + 0,
      freq_mhz                   => $frq_mhz + 0,
      freq_ghz                   => $frq_ghz + 0,
      k_factor                   => $k_dec + 0,
      polarization               => $polar,
      worst_terrain_fresnel_pct  => ($min_fres_pct < 9999 ? sprintf("%.2f", $min_fres_pct) + 0 : undef),
      worst_terrain_fresnel_mi   => ($min_fres_pct < 9999 ? sprintf("%.2f", $min_fres_mi) + 0 : undef),
      subref_k23_terrain_pct     => ($sub_terr_k23_pct < 9999 ? sprintf("%.2f", $sub_terr_k23_pct) + 0 : undef),
      subref_k12_terrain_pct     => ($sub_terr_k12_pct < 9999 ? sprintf("%.2f", $sub_terr_k12_pct) + 0 : undef),
      max_sym_sway_deg           => $sway_max_deg + 0,
    },
    losses_db => {
      free_space            => $fs + 0,
      itwom                 => $itm + 0,
      oxygen                => $oxy_att_total + 0,
      water_vapor           => $water_att_total + 0,
      crane_rain            => $crane_rain_att_total + 0,
      nasa_rain             => $nasa_rain_att_total + 0,
      itu_p530_rain_001     => ($itu_rain_valid ? $itu_A001 + 0 : undef),
      smooth_earth_diff     => $diff_loss + 0,
      p526_15_terrain       => $p526_terr_db + 0,
      p526_15_terrain_ke    => $p526_terr_ke_db + 0,
      p526_15_terrain_k23   => $p526_terr_k23_db + 0,
    },
    fade_margins_db => {
      fs_thermal           => $tfm + 0,
      itm_thermal          => $tfm_itm + 0,
      fs_composite         => $cmp_fs + 0,
      itm_composite        => $cmp_itm + 0,
      itm_composite_rain   => $cmp_itm_rain + 0,
      subref_k23_remaining => $sub_rem_fm + 0,
    },
    reliability => {
      vigants_itm_avail_pct => $SES_nodiv_itm_per + 0,
      vigants_itm_outage_s  => $SES_nodiv_itm_yr + 0,
      p530_method           => $p530_method,
      p530_k                => $p530_K + 0,
      p530_p0_pct           => $p530_p0 + 0,
      p530_wm_avail_pct     => $p530_wm_rel + 0,
      p530_ann_avail_pct    => $p530_ann_rel + 0,
      p530_ann_outage_s     => $p530_ann_s + 0,
      itu_xpd_001_mean_db   => ($xpd_mean_db ne "N/A" ? $xpd_mean_db + 0 : undef),
      itu_xpd_001_min_db    => ($xpd_min_db  ne "N/A" ? $xpd_min_db  + 0 : undef),
    },
    lidar => ($has_lidar ? {
      p526_15_db        => $p526_lidar_db + 0,
      p526_15_ke_db     => $p526_lidar_ke_db + 0,
      p526_15_k23_db    => $p526_lidar_k23_db + 0,
      subref_k23_pct    => ($sub_lidar_k23_pct < 9999 ? sprintf("%.2f", $sub_lidar_k23_pct) + 0 : undef),
      subref_k12_pct    => ($sub_lidar_k12_pct < 9999 ? sprintf("%.2f", $sub_lidar_k12_pct) + 0 : undef),
    } : undef),
    acm_tiers => \@acm_rows,
  };

  if (open(my $jfh, ">", "summary.json")) {
    print $jfh $json_str->($summary_obj) . "\n";
    close $jfh;
  }
}

# Generate DirMap.kml, DirMap.kmz, and interactive Leaflet viewer (DirMap_viewer.html)
if (!-f "DirMap.bounds" && -f "DirMap.kml" && -f "DirMap.png") {
  if (open(my $kf, "<", "DirMap.kml")) {
    my $kml = do { local $/; <$kf> };
    close $kf;
    my ($n) = $kml =~ /<north>\s*([^<\s]+)\s*<\/north>/i;
    my ($s) = $kml =~ /<south>\s*([^<\s]+)\s*<\/south>/i;
    my ($e) = $kml =~ /<east>\s*([^<\s]+)\s*<\/east>/i;
    my ($w) = $kml =~ /<west>\s*([^<\s]+)\s*<\/west>/i;
    if (defined $n && defined $s && defined $e && defined $w) {
      system("/usr/bin/convert", "DirMap.png", "-fuzz", "5%", "-transparent", "#FFFFFF", "DirMap-overlay.png");
      system("/usr/bin/convert", "DirMap-ck.png", "-fuzz", "8%", "-transparent", "#FFFFFF", "DirMap-legend.png") if -f "DirMap-ck.png";
      if (open(my $bfh, ">", "DirMap.bounds")) {
        print $bfh "$s\t$w\t$n\t$e\n";
        close $bfh;
      }
    }
  }
}

if (!-f "DirMapRx.bounds" && -f "DirMapRx.kml" && -f "DirMapRx.png") {
  if (open(my $kf, "<", "DirMapRx.kml")) {
    my $kml = do { local $/; <$kf> };
    close $kf;
    my ($n) = $kml =~ /<north>\s*([^<\s]+)\s*<\/north>/i;
    my ($s) = $kml =~ /<south>\s*([^<\s]+)\s*<\/south>/i;
    my ($e) = $kml =~ /<east>\s*([^<\s]+)\s*<\/east>/i;
    my ($w) = $kml =~ /<west>\s*([^<\s]+)\s*<\/west>/i;
    if (defined $n && defined $s && defined $e && defined $w) {
      system("/usr/bin/convert", "DirMapRx.png", "-fuzz", "5%", "-transparent", "#FFFFFF", "DirMapRx-overlay.png");
      system("/usr/bin/convert", "DirMapRx-ck.png", "-fuzz", "8%", "-transparent", "#FFFFFF", "DirMapRx-legend.png") if -f "DirMapRx-ck.png";
      if (open(my $bfh, ">", "DirMapRx.bounds")) {
        print $bfh "$s\t$w\t$n\t$e\n";
        close $bfh;
      }
    }
  }
}

if (-f "DirMap.bounds" && -f "DirMap-overlay.png" && open(my $bf, "<", "DirMap.bounds")) {
  chomp(my $bline = <$bf> // "");
  close $bf;
  my ($dm_s, $dm_w, $dm_n, $dm_e) = split(/\t/, $bline);
  if (defined $dm_s && defined $dm_w && defined $dm_n && defined $dm_e) {
    my $xml_esc = sub {
      my ($v) = @_;
      $v //= "";
      $v =~ s/&/&amp;/g;
      $v =~ s/</&lt;/g;
      $v =~ s/>/&gt;/g;
      return $v;
    };
    my $xtx = $xml_esc->($tx_name);
    my $xrx = $xml_esc->($rx_name);
    my $xpr = $xml_esc->($project || "$tx_name to $rx_name");
    my $leg_kml = (-f "DirMap-legend.png")
      ? qq{    <ScreenOverlay>\n      <name>Rx Power Scale (dBm)</name>\n      <Icon><href>DirMap-legend.png</href></Icon>\n      <overlayXY x="0" y="0" xunits="fraction" yunits="fraction"/>\n      <screenXY x="0.02" y="0.03" xunits="fraction" yunits="fraction"/>\n      <size x="0" y="0" xunits="fraction" yunits="fraction"/>\n    </ScreenOverlay>\n}
      : "";

    if (open(my $kout, ">", "DirMap.kml")) {
      print $kout <<"KML";
<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>$xpr - Directional Rx Power ($xtx)</name>
    <GroundOverlay>
      <name>$xtx Directional ITWOM Rx Power (dBm)</name>
      <color>a6ffffff</color>
      <Icon><href>DirMap-overlay.png</href></Icon>
      <LatLonBox>
        <north>$dm_n</north>
        <south>$dm_s</south>
        <east>$dm_e</east>
        <west>$dm_w</west>
      </LatLonBox>
    </GroundOverlay>
$leg_kml    <Placemark>
      <name>$xtx (TX)</name>
      <description>Freq: $frq_mhz MHz | EIRP: $eirp dBm | Azimuth: $AZSP deg | Actual 3 dB BW: $tx_ant_bw deg</description>
      <Point><coordinates>$LON1_geo,$LAT1,0</coordinates></Point>
    </Placemark>
    <Placemark>
      <name>$xrx (RX)</name>
      <description>Dist: $dist_mi mi | ITWOM Rx: $rx_pwr_itm dBm | Threshold: $BER_dbm dBm</description>
      <Point><coordinates>$LON2_geo,$LAT2,0</coordinates></Point>
    </Placemark>
    <Placemark>
      <name>Path ($dist_mi mi)</name>
      <Style><LineStyle><color>ff00e600</color><width>3</width></LineStyle></Style>
      <LineString><tessellate>1</tessellate><coordinates>$LON1_geo,$LAT1,0 $LON2_geo,$LAT2,0</coordinates></LineString>
    </Placemark>
  </Document>
</kml>
KML
      close $kout;
    }

    # Build self-contained DirMap.kmz if zip is installed
    my $has_kmz = 0;
    if (-x "/usr/bin/zip" && -f "DirMap.kml") {
      copy("DirMap.kml", "doc.kml");
      my @zfiles = ("doc.kml", "DirMap-overlay.png");
      push @zfiles, "DirMap-legend.png" if -f "DirMap-legend.png";
      system("/usr/bin/zip", "-q", "DirMap.kmz", @zfiles);
      unlink "doc.kml";
      $has_kmz = 1 if -f "DirMap.kmz";
    }

    # Precompute 3 dB beamwidth edge rays for Leaflet overlay
    my $r_beam_km = ($pathdist * 1.609344);
    my $half_bw   = $tx_ant_bw / 2.0;
    my ($b1_lat, $b1_lonw) = _direct_point($LAT1, -$LON1_geo, $r_beam_km, $AZSP - $half_bw);
    my ($b2_lat, $b2_lonw) = _direct_point($LAT1, -$LON1_geo, $r_beam_km, $AZSP + $half_bw);
    my $b1_lon = -$b1_lonw;
    my $b2_lon = -$b2_lonw;
    my $kmz_btn = $has_kmz ? q{<a class="btn" href="DirMap.kmz" target="_blank">Download KMZ</a> } : "";
    my $leg_html = (-f "DirMap-legend.png") ? q{<div id="legbox"><img src="DirMap-legend.png" alt="dBm Color Scale"></div>} : "";
	my $js_esc = sub { my ($v) = @_; $v //= ""; $v =~ s/\\/\\\\/g; $v =~ s/'/\\'/g; $v =~ s/</\\u003c/g; $v =~ s/>/\\u003e/g; return $v; };
    my $jtx = $js_esc->($tx_name);
    my $jrx = $js_esc->($rx_name);
    my $jpr = $js_esc->($project || "$tx_name to $rx_name");
    my $jbw = $js_esc->($dir_bw_note);
    my ($has_rx_dir, $dmr_s, $dmr_w, $dmr_n, $dmr_e) = (0, $dm_s, $dm_w, $dm_n, $dm_e);
    if (-f "DirMapRx.bounds" && -f "DirMapRx-overlay.png" && open(my $rbf, "<", "DirMapRx.bounds")) {
      chomp(my $rbline = <$rbf> // "");
      close $rbf;
      my ($rs, $rw, $rn, $re) = split(/\t/, $rbline);
      if (defined $rs && defined $rw && defined $rn && defined $re) {
        ($has_rx_dir, $dmr_s, $dmr_w, $dmr_n, $dmr_e) = (1, $rs, $rw, $rn, $re);
      }
    }
    my $rx_half_bw = $rx_ant_bw / 2.0;
    my ($rb1_lat, $rb1_lonw) = _direct_point($LAT2, -$LON2_geo, $r_beam_km, $AZLP - $rx_half_bw);
    my ($rb2_lat, $rb2_lonw) = _direct_point($LAT2, -$LON2_geo, $r_beam_km, $AZLP + $rx_half_bw);
    my $rb1_lon     = -$rb1_lonw;
    my $rb2_lon     = -$rb2_lonw;
    my $jrbw        = $js_esc->($rx_dir_bw_note);
    my $rx_leg_url  = (-f "DirMapRx-legend.png") ? "DirMapRx-legend.png" : ((-f "DirMap-legend.png") ? "DirMap-legend.png" : "");
    my $tx_leg_url  = (-f "DirMap-legend.png")   ? "DirMap-legend.png"   : "";
    my $toggle_html = $has_rx_dir
      ? qq{<span style="margin-left:8px;">View: <label><input type="radio" name="dirview" value="tx" checked> $jtx (TX)</label> <label><input type="radio" name="dirview" value="rx"> $jrx (RX)</label> <label><input type="radio" name="dirview" value="both"> Both</label></span>}
      : "";

    if (open(my $vh, ">", "DirMap_viewer.html")) {
      print $vh <<"HTML";
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>$xtx / $xrx Directional Coverage Map</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet\@1.9.4/dist/leaflet.css">
<style>
  html, body, #map { margin: 0; padding: 0; width: 100%; height: 100%; font-family: Helvetica, Arial, sans-serif; }
  #hdr { position: absolute; top: 10px; left: 54px; z-index: 1000; background: rgba(255,255,255,0.92);
         padding: 8px 12px; border: 2px solid #3498DB; border-radius: 6px; box-shadow: 0 2px 8px rgba(0,0,0,0.25); font-size: 13px; }
  #hdr b { font-size: 14px; }
  .btn { display: inline-block; margin-left: 8px; padding: 2px 7px; background: #3498DB; color: #fff; text-decoration: none; border-radius: 4px; font-size: 12px; }
  button.btn { border: none; cursor: pointer; font-family: inherit; }
  button.btn:disabled { background: #7faec9; cursor: wait; }
  #legbox { position: absolute; bottom: 20px; left: 14px; z-index: 1000; background: rgba(255,255,255,0.85);
            padding: 6px; border: 1px solid #666; border-radius: 5px; max-width: 320px; }
  #legbox img { display: block; max-width: 100%; height: auto; }
</style>
</head>
<body>
<div id="hdr">
  <b>$jpr</b> &mdash; <span id="hdr-sub">$jtx Directional Rx Power ($frq_mhz MHz, Az: $AZSP&deg;, $jbw)</span><br>
  <label>RF Opacity: <input id="op" type="range" min="0" max="100" value="65" style="vertical-align:middle"> <span id="opv">65%</span></label>

  $toggle_html

  <a class="btn" href="DirMap.kml" target="_blank">Download KML</a> $kmz_btn
 <button class="btn" id="savejpg" type="button">Save JPEG</button>
</div>

$leg_html

<div id="map"></div>
<script src="https://unpkg.com/leaflet\@1.9.4/dist/leaflet.js"></script>
<script>
  var sat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxZoom: 19, attribution: 'Esri World Imagery' });
  var usgsTopo = L.tileLayer('https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}', { maxZoom: 16, attribution: 'USGS National Map' });
  var usgsHybrid = L.layerGroup([
    L.tileLayer('https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}', { maxZoom: 16, attribution: 'USGS The National Map' }),
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, attribution: 'Esri' }),
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, attribution: 'Esri' })
  ]);
  var otm = L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', { maxZoom: 17, attribution: 'OpenTopoMap' });
  var osm = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: 'OpenStreetMap' });

   var txBounds = [[$dm_s, $dm_w], [$dm_n, $dm_e]];                                                                                                                                                          var rxBounds = [[$dmr_s, $dmr_w], [$dmr_n, $dmr_e]];
   var bothBounds = [
     [Math.min($dm_s, $dmr_s), Math.min($dm_w, $dmr_w)],
     [Math.max($dm_n, $dmr_n), Math.max($dm_e, $dmr_e)]
   ];
   var map = L.map('map', { layers: [sat], preferCanvas: true }).fitBounds(txBounds);

   var rfLayer = L.imageOverlay('DirMap-overlay.png', txBounds, { opacity: 0.65, interactive: false }).addTo(map);                                                                                           var hasRxDir = $has_rx_dir;
   var rxRfLayer = hasRxDir ? L.imageOverlay('DirMapRx-overlay.png', rxBounds, { opacity: 0.65, interactive: false }) : null;

 $dir_path_js

   var bwEdges = L.layerGroup([
     L.polyline([[$LAT1, $LON1_geo], [$b1_lat, $b1_lon]], { color: '#FFFF00', weight: 1.5, dashArray: '6,5' }),
     L.polyline([[$LAT1, $LON1_geo], [$b2_lat, $b2_lon]], { color: '#FFFF00', weight: 1.5, dashArray: '6,5' })
   ]).addTo(map);
   var rxBwEdges = hasRxDir ? L.layerGroup([
    L.polyline([[$LAT2, $LON2_geo], [$rb1_lat, $rb1_lon]], { color: '#00FFFF', weight: 1.5, dashArray: '6,5' }),
    L.polyline([[$LAT2, $LON2_geo], [$rb2_lat, $rb2_lon]], { color: '#00FFFF', weight: 1.5, dashArray: '6,5' })
  ]) : null;

$dir_path_js

  var bwEdges = L.layerGroup([
    L.polyline([[$LAT1, $LON1_geo], [$b1_lat, $b1_lon]], { color: '#FFFF00', weight: 1.5, dashArray: '6,5' }),
    L.polyline([[$LAT1, $LON1_geo], [$b2_lat, $b2_lon]], { color: '#FFFF00', weight: 1.5, dashArray: '6,5' })
  ]).addTo(map);

  var txMark = L.circleMarker([$LAT1, $LON1_geo], { radius: 7, color: '#fff', weight: 2, fillColor: '#ff0000', fillOpacity: 1 })
    .bindPopup('<b>$jtx (TX)</b><br>EIRP: $eirp dBm<br>Azimuth: $AZSP&deg;<br>Actual 3 dB BW: $tx_ant_bw&deg;').addTo(map);
  var rxMark = L.circleMarker([$LAT2, $LON2_geo], { radius: 7, color: '#fff', weight: 2, fillColor: '#0055ff', fillOpacity: 1 })
    .bindPopup('<b>$jrx (RX)</b><br>Dist: $dist_mi mi<br>Azimuth to TX: $AZLP&deg;<br>Actual 3 dB BW: $rx_ant_bw&deg;<br>ITWOM Rx: $rx_pwr_itm dBm<br>Threshold: $BER_dbm dBm').addTo(map);

  var ovCtrl = {
    'TX Directional ($jtx)': rfLayer,
    'TX-RX Path (Fresnel Clearance)': pathLine,
    'TX 3 dB Beamwidth': bwEdges
  };
  if (hasRxDir) {
    ovCtrl['RX Directional ($jrx)'] = rxRfLayer;
    ovCtrl['RX 3 dB Beamwidth'] = rxBwEdges;
  }
  L.control.layers(
    { 'Satellite (Esri)': sat, 'USGS Topo': usgsTopo, 'USGS Imagery+Labels': usgsHybrid, 'OpenTopoMap': otm, 'OpenStreetMap': osm },
    ovCtrl
  ).addTo(map);

  var activeView = 'tx';
  var txSub = '$jtx Directional Rx Power ($frq_mhz MHz, Az: $AZSP°, $jbw)';
  var rxSub = '$jrx Directional Coverage ($frq_mhz MHz, Az: $AZLP°, $jrbw)';
  var bothSub = '$jtx & $jrx Directional Coverage ($frq_mhz MHz, $dist_mi mi)';
 
  function setDirView(mode) {                                                                                                                                                                                 activeView = mode;
    var subEl = document.getElementById('hdr-sub');
    var legEl = document.querySelector('#legbox img');
    if (mode === 'tx') {
      if (!map.hasLayer(rfLayer)) map.addLayer(rfLayer);
      if (!map.hasLayer(bwEdges)) map.addLayer(bwEdges);
      if (rxRfLayer && map.hasLayer(rxRfLayer)) map.removeLayer(rxRfLayer);
     if (rxBwEdges && map.hasLayer(rxBwEdges)) map.removeLayer(rxBwEdges);
      if (legEl && '$tx_leg_url') legEl.src = '$tx_leg_url';
      if (subEl) subEl.textContent = txSub;
      map.fitBounds(txBounds);
    } else if (mode === 'rx' && hasRxDir) {
      if (map.hasLayer(rfLayer)) map.removeLayer(rfLayer);
      if (map.hasLayer(bwEdges)) map.removeLayer(bwEdges);
      if (!map.hasLayer(rxRfLayer)) map.addLayer(rxRfLayer);
      if (!map.hasLayer(rxBwEdges)) map.addLayer(rxBwEdges);
      if (legEl && '$rx_leg_url') legEl.src = '$rx_leg_url';
      if (subEl) subEl.textContent = rxSub;
      map.fitBounds(rxBounds); 
    } else if (mode === 'both' && hasRxDir) {
      if (!map.hasLayer(rfLayer)) map.addLayer(rfLayer);
      if (!map.hasLayer(bwEdges)) map.addLayer(bwEdges);
      if (!map.hasLayer(rxRfLayer)) map.addLayer(rxRfLayer);
      if (!map.hasLayer(rxBwEdges)) map.addLayer(rxBwEdges);
      if (legEl && '$tx_leg_url') legEl.src = '$tx_leg_url';
      if (subEl) subEl.textContent = bothSub;
      map.fitBounds(bothBounds);
    }
  }
  
  document.querySelectorAll('input[name="dirview"]').forEach(function(rb) {
    rb.addEventListener('change', function() { setDirView(this.value); });
  });
 
  document.getElementById('op').addEventListener('input', function(e) {
    var v = parseInt(e.target.value, 10);
    rfLayer.setOpacity(v / 100);
	if (rxRfLayer) rxRfLayer.setOpacity(v / 100);
    document.getElementById('opv').textContent = v + '%';
  });
  function loadCorsImg(url) {
    return fetch(url, { mode: 'cors', credentials: 'omit' })
      .then(function(r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.blob();
      })
      .then(function(blob) {
        return new Promise(function(resolve, reject) {
          var objUrl = URL.createObjectURL(blob);
          var im = new Image();
          im.onload = function() { URL.revokeObjectURL(objUrl); resolve(im); };
          im.onerror = function() { URL.revokeObjectURL(objUrl); reject(new Error('img')); };
          im.src = objUrl;
        });
      });
  }

  document.getElementById('savejpg').addEventListener('click', async function() {
    var btn = this;
    btn.disabled = true;
    btn.textContent = 'Saving...';
    try {
      var mapEl = document.getElementById('map');
      var mRect = mapEl.getBoundingClientRect();
      var dpr = Math.min(window.devicePixelRatio || 1, 2);
      var w = Math.round(mRect.width);
      var h = Math.round(mRect.height);

      var out = document.createElement('canvas');
      out.width  = Math.round(w * dpr);
      out.height = Math.round(h * dpr);
      var ctx = out.getContext('2d');
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = '#dcdcdc';
      ctx.fillRect(0, 0, w, h);

      // 1. Draw visible basemap tiles via CORS fetch
      var tileImgs = Array.prototype.slice.call(mapEl.querySelectorAll('.leaflet-tile-pane img'));
      var corsBlocked = 0;
      var tileDraws = tileImgs.map(function(t) {
        var layer = t.closest('.leaflet-layer');
        if (!t.complete || t.naturalWidth === 0) return Promise.resolve();
        if (layer && getComputedStyle(layer).opacity === '0') return Promise.resolve();
        var tr = t.getBoundingClientRect();
        var dx = tr.left - mRect.left;
        var dy = tr.top  - mRect.top;
        if (dx + tr.width < 0 || dy + tr.height < 0 || dx > w || dy > h) return Promise.resolve();
        var lop = layer ? parseFloat(getComputedStyle(layer).opacity) : 1;
        return loadCorsImg(t.src).then(function(im) {
          return { im: im, dx: dx, dy: dy, dw: tr.width, dh: tr.height, op: isNaN(lop) ? 1 : lop };
        }).catch(function() {
          corsBlocked++;
          return null;
        });
      });

      var loadedTiles = await Promise.all(tileDraws);
      loadedTiles.forEach(function(td) {
        if (!td) return;
        ctx.save();
        ctx.globalAlpha = td.op;
        ctx.drawImage(td.im, td.dx, td.dy, td.dw, td.dh);
        ctx.restore();
      });

      // 2. Draw RF coverage overlay (DirMap-overlay.png, same origin)
      var rfImgs = mapEl.querySelectorAll('.leaflet-overlay-pane img');
      rfImgs.forEach(function(rfImg) {
        if (rfImg && rfImg.complete && rfImg.naturalWidth > 0) {
          var rr = rfImg.getBoundingClientRect();
          var rop = parseFloat(getComputedStyle(rfImg).opacity);
          ctx.save();
          ctx.globalAlpha = isNaN(rop) ? 0.65 : rop;
          ctx.drawImage(rfImg, rr.left - mRect.left, rr.top - mRect.top, rr.width, rr.height);
          ctx.restore();
        }
      });

      // 3. Draw Leaflet vector canvas (path, 3 dB beamwidth edges, TX/RX markers)
      var vecCanvas = mapEl.querySelector('.leaflet-overlay-pane canvas');
      if (vecCanvas) {
        var vr = vecCanvas.getBoundingClientRect();
        ctx.drawImage(vecCanvas, vr.left - mRect.left, vr.top - mRect.top, vr.width, vr.height);
      }

      // 4. Draw color legend (bottom-left)
      var legImg = document.querySelector('#legbox img');
      if (legImg && legImg.complete && legImg.naturalWidth > 0) {
        var lr = document.getElementById('legbox').getBoundingClientRect();
        var lx = lr.left - mRect.left;
        var ly = lr.top  - mRect.top;
        ctx.fillStyle = 'rgba(255,255,255,0.88)';
        ctx.fillRect(lx, ly, lr.width, lr.height);
        ctx.strokeStyle = '#666';
        ctx.lineWidth = 1;
        ctx.strokeRect(lx, ly, lr.width, lr.height);
        var ir = legImg.getBoundingClientRect();
        ctx.drawImage(legImg, ir.left - mRect.left, ir.top - mRect.top, ir.width, ir.height);
      }

      // 5. Draw clean title strip (top-left)
	  var activeLabel = (activeView === 'rx') ? rxSub : ((activeView === 'both') ? bothSub : txSub);
      var titleText = '$jpr — ' + activeLabel;
      ctx.font = 'bold 14px Helvetica, Arial, sans-serif';
      var tw = Math.min(ctx.measureText(titleText).width + 24, w - 28);
      ctx.fillStyle = 'rgba(255,255,255,0.92)';
      ctx.fillRect(14, 12, tw, 30);
      ctx.strokeStyle = '#3498DB';
      ctx.lineWidth = 2;
      ctx.strokeRect(14, 12, tw, 30);
      ctx.fillStyle = '#111111';
      ctx.textBaseline = 'middle';
      ctx.fillText(titleText, 26, 27, tw - 24);

      if (corsBlocked > 0 && loadedTiles.every(function(x) { return !x; })) {
        alert('Note: The selected basemap tile server blocked cross-origin export; RF overlay and markers were still saved. Try Satellite (Esri) or USGS Topo for full background capture.');
      }

      out.toBlob(function(blob) {
        if (!blob) { alert('JPEG export failed.'); return; }
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'DirMap_' + '$jtx'.replace(/[^A-Za-z0-9_-]+/g, '_') + '.jpg';
		var suffix = (activeView === 'rx') ? '$jrx' : ((activeView === 'both') ? '${jtx}_${jrx}' : '$jtx');
        a.download = 'DirMap_' + suffix.replace(/[^A-Za-z0-9_-]+/g, '_') + '.jpg';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(function() { URL.revokeObjectURL(a.href); }, 2000);
      }, 'image/jpeg', 0.92);
    } catch (err) {
      alert('Screenshot error: ' + err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = 'Save JPEG';
    }
  });
</script>

</body>
</html>
HTML
      close $vh;
    }
  }
}


# Generate TopoMap.kml, TopoMap.kmz, and interactive Leaflet viewer (TopoMap_viewer.html)
{
  my ($tm_s, $tm_w, $tm_n, $tm_e);
  if (-f "TopoMap.bounds" && open(my $tbf, "<", "TopoMap.bounds")) {
    chomp(my $tbline = <$tbf> // "");
    close $tbf;
    ($tm_s, $tm_w, $tm_n, $tm_e) = split(/\t/, $tbline);
  }
  if (!defined $tm_s || !defined $tm_w || !defined $tm_n || !defined $tm_e) {
    my $dlat    = abs($LAT1 - $LAT2);
    my $dlon    = abs($LON1_geo - $LON2_geo);
    my $pad_lat = $dlat * 0.55; $pad_lat = 0.08 if $pad_lat < 0.08;
    my $pad_lon = $dlon * 0.55; $pad_lon = 0.12 if $pad_lon < 0.12;
    $tm_s = (($LAT1 < $LAT2) ? $LAT1 : $LAT2) - $pad_lat;
    $tm_n = (($LAT1 > $LAT2) ? $LAT1 : $LAT2) + $pad_lat;
    $tm_w = (($LON1_geo < $LON2_geo) ? $LON1_geo : $LON2_geo) - $pad_lon;
    $tm_e = (($LON1_geo > $LON2_geo) ? $LON1_geo : $LON2_geo) + $pad_lon;
  }

  my $xml_esc = sub {
    my ($v) = @_;
    $v //= "";
    $v =~ s/&/&amp;/g;
    $v =~ s/</&lt;/g;
    $v =~ s/>/&gt;/g;
    return $v;
  };

  my $js_esc = sub {
    my ($v) = @_;
    $v //= "";
    $v =~ s/\\/\\\\/g;
    $v =~ s/'/\\'/g;
    $v =~ s/</\\u003c/g;
    $v =~ s/>/\\u003e/g;
    return $v;
  };

  my $xtx = $xml_esc->($tx_name);
  my $xrx = $xml_esc->($rx_name);
  my $xpr = $xml_esc->($project || "$tx_name to $rx_name");
  my $jtx = $js_esc->($tx_name);
  my $jrx = $js_esc->($rx_name);
  my $jpr = $js_esc->($project || "$tx_name to $rx_name");
  my ($refl_kml, $refl_js) = ("", "");

  if (defined $refl_best && defined $refl_best->{d1}) {
    my ($rlat, $rlonw) = _direct_point($LAT1, -$LON1_geo, $refl_best->{d1} * 1.609344, $AZSP);
    my $rlon  = -$rlonw;
    my $rd1_s = sprintf "%.2f", $refl_best->{d1};
    my $rks_s = sprintf "%.2f", $refl_best->{k_spec};
    my $rf_s  = sprintf "%+.2f", $refl_best->{fade_db};
    my $xlc   = $xml_esc->($refl_best->{lc});
    my $jlc   = $js_esc->($refl_best->{lc});

    $refl_kml = <<"RKML";
    <Placemark>
      <name>Reflection Point ($rd1_s mi)</name>
      <description>$xlc | K=$rks_s | Fade: $rf_s dB</description>
      <Point><coordinates>$rlon,$rlat,0</coordinates></Point>
    </Placemark>
RKML
    $refl_js = qq{  var reflMark = L.circleMarker([$rlat, $rlon], { radius: 6, color: '#fff', weight: 2, fillColor: '#ff6600', fillOpacity: 1 }).bindPopup('<b>Specular Reflection Point</b><br>Dist from TX: $rd1_s mi<br>Land Cover: $jlc<br>K=$rks_s | Fade: $rf_s dB').addTo(map);\n  overlays['Reflection Point'] = reflMark;\n};
  }

  if (open(my $tkout, ">", "TopoMap.kml")) {
    print $tkout <<"KML";
<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>$xpr - Path Topographical Map ($xtx to $xrx)</name>
    <Placemark>
      <name>$xtx (TX)</name>
      <description>Elev: $tx_elv_ft ft AMSL | Ant: $tx_ant_ht_ft ft AGL | Freq: $frq_mhz MHz | Azimuth: $AZSP deg</description>
      <Point><coordinates>$LON1_geo,$LAT1,0</coordinates></Point>
    </Placemark>
    <Placemark>
      <name>$xrx (RX)</name>
      <description>Elev: $rx_elv_ft ft AMSL | Ant: $rx_ant_ht_ft ft AGL | Dist: $dist_mi mi | Azimuth: $AZLP deg</description>
      <Point><coordinates>$LON2_geo,$LAT2,0</coordinates></Point>
    </Placemark>
$refl_kml    <Placemark>
      <name>Path ($dist_mi mi)</name>
      <Style><LineStyle><color>ff00e600</color><width>3</width></LineStyle></Style>
      <LineString><tessellate>1</tessellate><coordinates>$LON1_geo,$LAT1,0 $LON2_geo,$LAT2,0</coordinates></LineString>
    </Placemark>
  </Document>
</kml>
KML
    close $tkout;
  }

  my $has_kmz = 0;
  if (-x "/usr/bin/zip" && -f "TopoMap.kml") {
    copy("TopoMap.kml", "doc.kml");
    system("/usr/bin/zip", "-q", "TopoMap.kmz", "doc.kml");
    unlink "doc.kml";
    $has_kmz = 1 if -f "TopoMap.kmz";
  }

  my $kmz_btn     = $has_kmz ? q{<a class="btn" href="TopoMap.kmz" target="_blank">Download KMZ</a> } : "";
  my $default_var = ($country_tx eq "United States") ? "usgsTopo" : "otm";

  if (open(my $tvh, ">", "TopoMap_viewer.html")) {
    print $tvh <<"HTML";
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>$xtx to $xrx Path Topographical Map</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet\@1.9.4/dist/leaflet.css">
<style>
  html, body, #map { margin: 0; padding: 0; width: 100%; height: 100%; font-family: Helvetica, Arial, sans-serif; }
  #hdr { position: absolute; top: 10px; left: 54px; z-index: 1000; background: rgba(255,255,255,0.92);
         padding: 8px 12px; border: 2px solid #3498DB; border-radius: 6px; box-shadow: 0 2px 8px rgba(0,0,0,0.25); font-size: 13px; }
  #hdr b { font-size: 14px; }
  .btn { display: inline-block; margin-left: 8px; padding: 2px 7px; background: #3498DB; color: #fff; text-decoration: none; border-radius: 4px; font-size: 12px; }
  button.btn { border: none; cursor: pointer; font-family: inherit; }
  button.btn:disabled { background: #7faec9; cursor: wait; }
</style>
</head>
<body>
<div id="hdr">
  <b>$jpr</b> &mdash; $jtx to $jrx ($dist_mi mi / $dist_km km, $frq_mhz MHz, Az: $AZSP&deg; / $AZLP&deg;)
  <a class="btn" href="TopoMap.kml" target="_blank">Download KML</a> $kmz_btn
  <button class="btn" id="savejpg" type="button">Save JPEG</button><br><span style="font-size:11px;">Fresnel Clearance: <span style="color:#00B000;font-weight:bold;">&#9632; &ge;60% Clear</span> &nbsp; <span style="color:#D4A000;font-weight:bold;">&#9632; 0&ndash;60%</span> &nbsp; <span style="color:#E00000;font-weight:bold;">&#9632; &lt;0% Blocked</span></span>
</div>
<div id="map"></div>
<script src="https://unpkg.com/leaflet\@1.9.4/dist/leaflet.js"></script>
<script>
  var usgsTopo   = L.tileLayer('https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}', { maxZoom: 16, attribution: 'USGS National Map' });
  var usgsHybrid = L.layerGroup([
    L.tileLayer('https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}', { maxZoom: 16, attribution: 'USGS The National Map' }),
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, attribution: 'Esri' }),
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, attribution: 'Esri' })
  ]);
  var sat        = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxZoom: 19, attribution: 'Esri World Imagery' });
  var otm        = L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', { maxZoom: 17, attribution: 'OpenTopoMap' });
  var osm        = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: 'OpenStreetMap' });

  var bounds = [[$tm_s, $tm_w], [$tm_n, $tm_e]];
  var map = L.map('map', { layers: [$default_var], preferCanvas: true }).fitBounds(bounds);

$topo_path_js

  var txMark = L.circleMarker([$LAT1, $LON1_geo], { radius: 7, color: '#fff', weight: 2, fillColor: '#ff0000', fillOpacity: 1 })
    .bindPopup('<b>$jtx (TX)</b><br>Lat/Lon: $LAT1, $LON1_geo<br>Ground: $tx_elv_ft ft AMSL<br>Antenna: $tx_ant_ht_ft ft AGL<br>Azimuth to RX: $AZSP&deg;').addTo(map);
  var rxMark = L.circleMarker([$LAT2, $LON2_geo], { radius: 7, color: '#fff', weight: 2, fillColor: '#0055ff', fillOpacity: 1 })
    .bindPopup('<b>$jrx (RX)</b><br>Lat/Lon: $LAT2, $LON2_geo<br>Ground: $rx_elv_ft ft AMSL<br>Antenna: $rx_ant_ht_ft ft AGL<br>Azimuth to TX: $AZLP&deg;<br>ITWOM Rx: $rx_pwr_itm dBm').addTo(map);

  var overlays = { 'TX-RX Path (Fresnel Clearance)': pathGroup };

$refl_js

  L.control.layers(
	{ 'USGS Topo': usgsTopo, 'USGS Imagery+Labels': usgsHybrid, 'Satellite (Esri)': sat, 'OpenTopoMap': otm, 'OpenStreetMap': osm },
    overlays
  ).addTo(map);

  function loadCorsImg(url) {
    return fetch(url, { mode: 'cors', credentials: 'omit' })
      .then(function(r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.blob();
      })
      .then(function(blob) {
        return new Promise(function(resolve, reject) {
          var objUrl = URL.createObjectURL(blob);
          var im = new Image();
          im.onload = function() { URL.revokeObjectURL(objUrl); resolve(im); };
          im.onerror = function() { URL.revokeObjectURL(objUrl); reject(new Error('img')); };
          im.src = objUrl;
        });
      });
  }

  document.getElementById('savejpg').addEventListener('click', async function() {
    var btn = this;
    btn.disabled = true;
    btn.textContent = 'Saving...';
    try {
      var mapEl = document.getElementById('map');
      var mRect = mapEl.getBoundingClientRect();
      var dpr = Math.min(window.devicePixelRatio || 1, 2);
      var w = Math.round(mRect.width);
      var h = Math.round(mRect.height);

      var out = document.createElement('canvas');
      out.width  = Math.round(w * dpr);
      out.height = Math.round(h * dpr);
      var ctx = out.getContext('2d');
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = '#dcdcdc';
      ctx.fillRect(0, 0, w, h);

      var tileImgs = Array.prototype.slice.call(mapEl.querySelectorAll('.leaflet-tile-pane img'));
      var corsBlocked = 0;
      var tileDraws = tileImgs.map(function(t) {
        var layer = t.closest('.leaflet-layer');
        if (!t.complete || t.naturalWidth === 0) return Promise.resolve();
        if (layer && getComputedStyle(layer).opacity === '0') return Promise.resolve();
        var tr = t.getBoundingClientRect();
        var dx = tr.left - mRect.left;
        var dy = tr.top  - mRect.top;
        if (dx + tr.width < 0 || dy + tr.height < 0 || dx > w || dy > h) return Promise.resolve();
        var lop = layer ? parseFloat(getComputedStyle(layer).opacity) : 1;
        return loadCorsImg(t.src).then(function(im) {
          return { im: im, dx: dx, dy: dy, dw: tr.width, dh: tr.height, op: isNaN(lop) ? 1 : lop };
        }).catch(function() {
          corsBlocked++;
          return null;
        });
      });

      var loadedTiles = await Promise.all(tileDraws);
      loadedTiles.forEach(function(td) {
        if (!td) return;
        ctx.save();
        ctx.globalAlpha = td.op;
        ctx.drawImage(td.im, td.dx, td.dy, td.dw, td.dh);
        ctx.restore();
      });

      var vecCanvas = mapEl.querySelector('.leaflet-overlay-pane canvas');
      if (vecCanvas) {
        var vr = vecCanvas.getBoundingClientRect();
        ctx.drawImage(vecCanvas, vr.left - mRect.left, vr.top - mRect.top, vr.width, vr.height);
      }

      var titleText = '$jpr — $jtx to $jrx ($dist_mi mi, $frq_mhz MHz, Az: $AZSP° / $AZLP°)';
      ctx.font = 'bold 14px Helvetica, Arial, sans-serif';
      var tw = Math.min(ctx.measureText(titleText).width + 24, w - 28);
      ctx.fillStyle = 'rgba(255,255,255,0.92)';
      ctx.fillRect(14, 12, tw, 30);
      ctx.strokeStyle = '#3498DB';
      ctx.lineWidth = 2;
      ctx.strokeRect(14, 12, tw, 30);
      ctx.fillStyle = '#111111';
      ctx.textBaseline = 'middle';
      ctx.fillText(titleText, 26, 27, tw - 24);

      if (corsBlocked > 0 && loadedTiles.every(function(x) { return !x; })) {
        alert('Note: The selected basemap tile server blocked cross-origin export; path and markers were still saved. Try USGS Topo or Satellite (Esri) for full background capture.');
      }

      out.toBlob(function(blob) {
        if (!blob) { alert('JPEG export failed.'); return; }
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'TopoMap_' + '$jtx'.replace(/[^A-Za-z0-9_-]+/g, '_') + '_to_' + '$jrx'.replace(/[^A-Za-z0-9_-]+/g, '_') + '.jpg';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(function() { URL.revokeObjectURL(a.href); }, 2000);
      }, 'image/jpeg', 0.92);
    } catch (err) {
      alert('Screenshot error: ' + err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = 'Save JPEG';
    }
  });
</script>

</body>
</html>
HTML
    close $tvh;
  }
}


## Print File HTML
#
my $h_project      = html_esc($project);
my $h_tx_notes     = html_esc($tx_notes);
my $h_rx_notes     = html_esc($rx_notes);
my $h_tx_ant_notes = html_esc($tx_ant_notes);
my $h_rx_ant_notes = html_esc($rx_ant_notes);
my $h_country_tx   = html_esc($country_tx);
my $h_state_tx     = html_esc($state_tx);
my $h_city_tx      = html_esc($city_tx);
my $h_country_rx   = html_esc($country_rx);
my $h_state_rx     = html_esc($state_rx);
my $h_city_rx      = html_esc($city_rx);
my $h_tx_land      = html_esc($tx_land);
my $h_rx_land      = html_esc($rx_land);

open(F, ">", "index1.html") or die "Can't open index1.html: $!\n" ;
print F "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.01 Transitional//EN\">\n";
print F "<html><head>\n";
print F "<title>Path Analysis Results</title>\n";
print F "<meta http-equiv=\"Content-Type\" content=\"text/html; charset=utf-8\"></head>\n";
print F "<body bgcolor=\"#D3D3D3\" text=\"#000000\" link=\"blue\">\n";
print F "<font face=\"Helvetica\"><font size=\"-1\">\n";
print F "<center><table border=\"2\" cellpadding=\"8\"><tr><td align=\"center\" bgcolor=\"#7EBDE5\"><font size=\"6\"><b>Microwave Radio Path Analysis Results</b></font></td></tr></table></center>\n";
print F "<center><p><img src=\"TerrainProfile1.png\" height=\"480\" width=\"640\"></p>\n";

if ($do_lulc eq "yes" && $country_tx eq "United States") {
  print F "<p><img src=\"LULCProfile1-ref.png\" height=\"480\" width=\"640\"></p>\n";

  if ($do_template eq "yes") {
    print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
	#print F "<tr><td align=\"right\" bgcolor=\"#7EBDE5\"><b>Additional Land Clutter Height Template</b></td><td bgcolor=\"#7EBDE5\"></td></tr>\n";
	print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><b>Additional Land Clutter Height Template</b></td></tr>\n";
    print F "<tr><td align=\"right\"><b>Open Water</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_water_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_water_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Perennial Ice/Snow</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_ice_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_ice_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Developed, Low Intensity</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_devlow_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_devlow_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Developed, Medium Intensity</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_devmed_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_devmed_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Developed, High Intensity</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_devhgh_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_devhgh_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Developed, Open Space</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_devspc_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_devspc_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Barren Land (Rock/Sand/Clay)</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_barrn_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_barrn_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Deciduous Forest</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_dedfor_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_dedfor_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Evergreen Forest</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_evrfor_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_evrfor_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Mixed Forest</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_mxdfor_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_mxdfor_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Grassland/Herbaceous</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_grass_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_grass_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Shrub/Scrub</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_shrub_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_shrub_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Pasture/Hay</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_hay_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_hay_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Cultivated Crops</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_crop_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_crop_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Woody Wetlands</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_wood_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_wood_m</font> meters)</td></tr>\n";
    print F "<tr><td align=\"right\"><b>Emergent Herbaceous Wetland</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_hrbwet_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_hrbwet_m</font> meters)</td></tr>\n";
    print F "</table>\n";
  }
}

# print F "<p><img src=\"PathProfile1.png\" height=\"480\" width=\"640\">\n";

# Add Image Watermark (single pass)
if (-f "LiDARProfile1.png") {
  if (-f "../../../../pics/logo.gif") {
    system("/usr/bin/convert", "LiDARProfile1.png",
         "(", "../../../../pics/logo.gif", "-alpha", "set", "-channel", "A", "-evaluate", "multiply", "0.10", "+channel", ")",
         "-gravity", "center", "-compose", "Over", "-composite",
         "-pointsize", "40", "-gravity", "center", "-fill", "rgba(0,0,0,0.1)", "-annotate", "+50+50", "GBPPR",
         "LiDARProfile1.png");
  }
  else {
    system("/usr/bin/convert", "LiDARProfile1.png",
         "-pointsize", "40", "-gravity", "center", "-fill", "rgba(0,0,0,0.1)", "-annotate", "+50+50", "GBPPR",
         "LiDARProfile1.png");
  }
}

if ($has_lidar && -f "LiDARProfile1.png") {
  print F "<p><img src=\"LiDARProfile1.png\" height=\"480\" width=\"640\"></p>\n";
}


if ($do_div eq "yes") {
  print F "<p><img src=\"PathProfile1-div.png\" height=\"480\" width=\"640\"></p>\n";
}

print F "</center></font></body></html>\n";
close F;

open(F, ">", "index2.html") or die "Can't open index2.html: $!\n" ;
  print F "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.01 Transitional//EN\">\n";
  print F "<html><head><title>Path Profile Report</title><meta http-equiv=\"Content-Type\" content=\"text/html; charset=utf-8\"></head>\n";
  print F "<body bgcolor=\"#D3D3D3\" text=\"#000000\" link=\"blue\">\n";
  print F "<font face=\"Helvetica\"><font size=\"-1\">\n";

  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"2\"><font size=\"4\"><b>Link Budget Summary: $h_project</b></font></td></tr>\n";
  print F "<tr><td align=\"right\" width=\"45%\"><b>Path Distance &amp; True Bearings</b></td><td><font color=\"blue\">$dist_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$dist_km</font> km)<br>$tx_name --&gt; $rx_name: <font color=\"blue\">$AZSP</font>&deg; / $rx_name --&gt; $tx_name: <font color=\"blue\">$AZLP</font>&deg;</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Worst-Case Terrain Fresnel Clearance</b></td><td><font color=\"$min_fres_color\">$min_fres_str</font> at <font color=\"blue\">$min_fres_at</font>&nbsp;&nbsp;(<font color=\"$min_fres_color\">$min_fres_stat</font>)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Worst-Case Terrain Reflection</b></td><td><font color=\"$refl_color\">$refl_summary_file</font></td></tr>\n";

  # Fix for HTMLDOC rho
  ($refl_phase_html_file = $refl_phase_html) =~ s/&Delta;/<font face="Symbol">D<\/font>/g;

  print F "<tr><td align=\"right\"><b>Reflection Point Phase Change</b></td><td><font color=\"blue\">$refl_phase_html_file</font></td></tr>\n";

  # Fix for HTMLDOC arrow
  ($refl_los_html_file = $refl_los_html) =~ s/&rarr;/--&gt;/g;

  print F "<tr><td align=\"right\"><b>Reflected Path Line-of-Sight</b></td><td>$refl_los_html_file</td></tr>\n";

  if ($do_template eq "yes") {
    print F "<tr><td align=\"right\"><b>Worst-Case NLCD Clutter Fresnel Clearance</b></td><td><font color=\"$min_lulc_color\"><b>$min_lulc_str</b></font></td></tr>\n";
  }

  if ($has_lidar) {
    print F "<tr><td align=\"right\"><b>(3DEP LiDAR) Worst-Case Fresnel Clearance</b></td><td bgcolor=\"#BBCCBB\"><font color=\"$lidar_fres_color\">$lidar_fres_str</font> at <font color=\"blue\">$lidar_fres_at</font>&nbsp;&nbsp;(<font color=\"$lidar_fres_color\">$lidar_fres_stat</font> - $lidar_fres_detail)<br>$lidar_clutter_str</td></tr>\n";
  }

  print F "<tr><td align=\"right\"><b>ITU-R P.526-15 Terrain Diffraction</b></td><td>Delta-Bullington: <font color=\"$p526_terr_color\">$p526_terr_str dB</font>&nbsp;&nbsp;|&nbsp;&nbsp;Single Knife-Edge: <font color=\"blue\">$p526_terr_ke_str</font> dB (v=$p526_terr_nu_str at $p526_terr_mi_str mi)<br>Sub-Refractive K=2/3 Delta-Bullington: <font color=\"blue\">$p526_terr_k23_str dB</font></td></tr>\n";

  if ($has_lidar) {
    print F "<tr><td align=\"right\"><b>ITU-R P.526-15 3DEP LiDAR Diffraction</b></td><td bgcolor=\"#BBCCBB\">Delta-Bullington: <font color=\"$p526_lidar_color\">$p526_lidar_str dB</font>&nbsp;&nbsp;|&nbsp;&nbsp;Single Knife-Edge: <font color=\"blue\">$p526_lidar_ke_str</font> dB (v=$p526_lidar_nu_str at $p526_lidar_mi_str mi)<br>Sub-Refractive K=2/3 Delta-Bullington: <font color=\"blue\">$p526_lidar_k23_str dB</font></td></tr>\n";
  }

  ($sub_lidar_html_file = $sub_lidar_html) =~ s/&frac23;/2\/3/g;

  print F "<tr><td align=\"right\"><b>Sub-Refractive Clearance (K=2/3 / K=1/2)</b></td><td>Terrain: $sub_terr_k23_s (K=2/3) &bull; $sub_terr_k12_s (K=1/2)$sub_lidar_html_file<br>Remaining Fade Margin (K=2/3): <font color=\"$sub_risk_color\">$sub_rem_fm dB ($sub_risk_stat)</font></td></tr>\n";

  print F "<tr><td align=\"right\"><b>Antenna Pointing / Tower-Sway Loss</b></td><td>0.5&deg; Sway: <font color=\"blue\">$sway05_tot_s</font> dB (TX $sway05_tx_s / RX $sway05_rx_s) &bull; 1.0&deg; Sway: <font color=\"$sway_color\">$sway10_tot_s</font> dB ($sway_flag)<br>Max Symmetric Sway Within Margin: &plusmn;<font color=\"blue\">$sway_max_deg&deg;</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b>ITWOM Received Signal vs. Threshold</b></td><td><font color=\"blue\">$rx_pwr_itm</font> dBm (Clear) / <font color=\"blue\">$rx_pwr_itm_rain</font> dBm (Rain)&nbsp;&nbsp;vs.&nbsp;&nbsp;<font color=\"blue\">$BER_dbm</font> dBm</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Composite Fade Margin</b></td><td><font color=\"$cmp_itm_color\">$cmp_itm dB</font> (Clear) / <font color=\"$cmp_itm_rain_color\">$cmp_itm_rain dB</font> (With Rain)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Dual-Pol Rain XPD (ITU-R P.530)</b></td><td>$xpd_html</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Annual Multipath Reliability (ITWOM)</b></td><td><font color=\"blue\">$SES_nodiv_itm_per%</font> (<font color=\"blue\">$worst_nodiv_itm_yr $worst_nodiv_itm_yr_val</font>/yr outage) &bull; Rain: <font color=\"blue\">$SES_nodiv_itm_per_rain%</font></td></tr>\n";
  print F "</table><br>\n";
  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"7\"><font size=\"4\"><b>ACM (Adaptive Coding &amp; Modulation) Step-Down Estimate</b></font></td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b>Modulation Tier</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>Rel. Rate</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>Threshold</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>Comp. FM</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>Vigants Avail.</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>ITU-R P.530</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>Rain Avail.</b></td></tr>\n";
  print F $acm_pdf_rows;
  print F "</table>\n<!-- PAGE BREAK -->\n";

  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"4\"><b>Path Profile Report: $h_project</b></font></td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>$tx_name&nbsp;&nbsp;(TX)</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>$rx_name&nbsp;&nbsp;(RX)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Site Equipment Notes</b></td><td><font color=\"blue\">$h_tx_notes</font></td><td><font color=\"blue\">$h_rx_notes</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b>(WGS84)&nbsp;&nbsp;Latitude</b></td><td><font color=\"blue\">$LAT1_D</font>&deg; <font color=\"blue\">$LAT1_M</font>' <font color=\"blue\">$LAT1_S</font>&quot; $LAT1_val&nbsp;&nbsp;(<font color=\"blue\">$LAT1</font>&deg;)</td><td><font color=\"blue\">$LAT2_D</font>&deg; <font color=\"blue\">$LAT2_M</font>' <font color=\"blue\">$LAT2_S</font>&quot; $LAT2_val&nbsp;&nbsp;(<font color=\"blue\">$LAT2</font>&deg;)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>(WGS84)&nbsp;&nbsp;Longitude</b></td><td><font color=\"blue\">$LON1_D</font>&deg; <font color=\"blue\">$LON1_M</font>' <font color=\"blue\">$LON1_S</font>&quot; $LON1_val&nbsp;&nbsp;(<font color=\"blue\">$LON1_geo</font>&deg;)</td><td><font color=\"blue\">$LON2_D</font>&deg; <font color=\"blue\">$LON2_M</font>' <font color=\"blue\">$LON2_S</font>&quot; $LON2_val&nbsp;&nbsp;(<font color=\"blue\">$LON2_geo</font>&deg;)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Land Cover</b></td><td><font color=\"blue\">$h_tx_land</font></td><td><font color=\"blue\">$h_rx_land</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b><a href=\"https://en.wikipedia.org/wiki/Universal_Transverse_Mercator_coordinate_system\">UTM</a> Zone / Easting / Northing Coordinates</b></td><td><font color=\"blue\">$utm_zone_tx</font> / <font color=\"blue\">$easting_tx</font> / <font color=\"blue\">$northing_tx</font> kilometers</td><td><font color=\"blue\">$utm_zone_rx</font> / <font color=\"blue\">$easting_rx</font> / <font color=\"blue\">$northing_rx</font> kilometers</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Local Ground Elevation (AMSL)</b></td><td><font color=\"blue\">$tx_elv_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$tx_elv_m</font> meters)</td><td><font color=\"blue\">$rx_elv_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rx_elv_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Antenna Height (Center-of-Radiation)</b></td><td><font color=\"blue\">$tx_ant_ht_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$tx_ant_ht_m</font> meters)</td><td><font color=\"blue\">$rx_ant_ht_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rx_ant_ht_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Overall Antenna Height (AMSL)</b></td><td><font color=\"blue\">$tx_ant_ht_ov_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$tx_ant_ht_ov_m</font> meters)</td><td><font color=\"blue\">$rx_ant_ht_ov_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rx_ant_ht_ov_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b><a href=\"https://en.wikipedia.org/wiki/True_north\">True North</a> Azimuth</b></td><td><font color=\"blue\">$AZSP</font>&deg; to RX</td><td><font color=\"blue\">$AZLP</font>&deg; to TX</td></tr>\n";
  print F "<tr><td align=\"right\"><b><a href=\"https://en.wikipedia.org/wiki/North_magnetic_pole\">Magnetic North</a> Azimuth</b></td><td><font color=\"blue\">$AZSP_MN</font>&deg; to RX</td><td><font color=\"blue\">$AZLP_MN</font>&deg; to TX</td></tr>\n";
  print F "<tr><td align=\"right\"><b><a href=\"https://en.wikipedia.org/wiki/Magnetic_declination\">Magnetic Declination</a></b></td><td><font color=\"blue\">$magdec_tx</font>&deg; $magdir_tx</td><td><font color=\"blue\">$magdec_rx</font>&deg; $magdir_rx</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Transmission Line Type</b></td><td><font color=\"blue\">$tx_cab_desc2</font></td><td><font color=\"blue\">$rx_cab_desc2</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Transmission Line Length</b></td><td><font color=\"blue\">$tx_length_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$tx_length_m</font> meters)</td><td><font color=\"blue\">$rx_length_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rx_length_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Transmission Line Loss Specification</b></td><td><font color=\"blue\">$tx_loss_per_100f</font> dB/100 feet&nbsp;&nbsp;(<font color=\"blue\">$tx_loss_per_100m</font> dB/100 meters)</td><td><font color=\"blue\">$rx_loss_per_100f</font> dB/100 feet&nbsp;&nbsp;(<font color=\"blue\">$rx_loss_per_100m</font> dB/100 meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Transmission Line Loss Specification</b></td><td><font color=\"blue\">$tx_loss_per_foot</font> dB/foot&nbsp;&nbsp;&nbsp;&nbsp;(<font color=\"blue\">$tx_loss_per_meter</font> dB/meter)</td><td><font color=\"blue\">$rx_loss_per_foot</font> dB/foot&nbsp;&nbsp;(<font color=\"blue\">$rx_loss_per_meter</font> dB/meter)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Calculated Transmission Line Loss</b></td><td><font color=\"blue\">$tx_cab_loss</font> dB</td><td><font color=\"blue\">$rx_cab_loss</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Transmission Line Efficiency</b></td><td><font color=\"$tx_eff_color\">$tx_eff</font>%&nbsp;&nbsp;($tx_eff_message)</td><td><font color=\"$rx_eff_color\">$rx_eff</font>%&nbsp;&nbsp;($rx_eff_message)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Transmission Line Miscellaneous Loss</b></td><td><font color=\"blue\">$tx_misc_cab_loss</font> dB</td><td><font color=\"blue\">$rx_misc_cab_loss</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Total Transmission Line Loss</b></td><td><font color=\"blue\">$tx_total_cable_loss</font> dB</td><td><font color=\"blue\">$rx_total_cable_loss</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Miscellaneous Gain</b></td><td><font color=\"blue\">$tx_misc_gain</font> dB</td><td><font color=\"blue\">$rx_misc_gain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Antenna Model / Notes</b></td><td><font color=\"blue\">$h_tx_ant_notes</font></td><td><font color=\"blue\">$h_rx_ant_notes</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Antenna Gain</b></td><td><font color=\"blue\">$tx_ant_gain_dbi</font> dBi<br>Radome Loss: <font color=\"blue\">$tx_ant_gain_radome</font> dB</td><td><font color=\"blue\">$rx_ant_gain_dbi</font> dBi<br>Radome Loss: <font color=\"blue\">$rx_ant_gain_radome</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Antenna Mechanical Tilt</b></td><td><font color=\"blue\">$tilt_tr</font>&deg;</td><td><font color=\"blue\">$tilt_rt</font>&deg;</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Antenna (Parabolic) 3 dB Beamwidth</b></td><td><font color=\"blue\">$tx_ant_bw</font>&deg;</td><td><font color=\"blue\">$rx_ant_bw</font>&deg;</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Pointing Loss (0.5&deg; / 1.0&deg; Sway)</b></td><td><font color=\"blue\">$sway05_tx_s</font> dB / <font color=\"blue\">$sway10_tx_s</font> dB</td><td><font color=\"blue\">$sway05_rx_s</font> dB / <font color=\"blue\">$sway10_rx_s</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Antenna Coverage 3 dB Radius</b></td><td>Inner: <font color=\"blue\">$inner_mi</font> miles&nbsp;&nbsp;&nbsp;&nbsp;Outer: <font color=\"blue\">$outer_mi</font> miles</td><td></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Highest Transmitted Frequency</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$frq_ghz</font> GHz&nbsp;&nbsp;(<font color=\"blue\">$frq_mhz</font> MHz)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>RF Power Output - dBx</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$pwr_out_dbm</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$pwr_out_dbw</font> dBW)&nbsp;&nbsp;(<font color=\"blue\">$pwr_out_dbk</font> dBk)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>RF Power Output - Watts</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$pwr_out_mw</font> mW&nbsp;&nbsp;(<font color=\"blue\">$pwr_out_w</font> W)&nbsp;&nbsp;(<font color=\"blue\">$pwr_out_kw</font> kW)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Wavelength</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$wav_in</font> inches&nbsp;&nbsp;(<font color=\"blue\">$wav_cm</font> cm)&nbsp;&nbsp;(<font color=\"blue\">$wav_ft</font> feet)&nbsp;&nbsp;(<font color=\"blue\">$wav_m</font> m)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Effective Isotropic Radiated Power</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$eirp</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$eirp_dbw</font> dBW)&nbsp;&nbsp;(<font color=\"blue\">$eirp_dbk</font> dBk)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Effective Isotropic Radiated Power</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$eirp_mw</font> mW&nbsp;&nbsp;(<font color=\"blue\">$eirp_w</font> W)&nbsp;&nbsp;(<font color=\"blue\">$eirp_kw</font> kW)</td></tr>\n";
  print F "</table>\n<!-- PAGE BREAK -->\n";
  
  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"4\"><b>Terrain &amp; Atmospheric Conditions</b></font></td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\" colspan=\"3\"><b><i>Specifications</i></b></td></tr>\n";
  if ($check3 eq "no") {
    print F "<tr><td align=\"right\"><b>Effective Earth Radius (K-Factor)</b></td><td colspan=\"2\"><font color=\"blue\">$k_str</font>&nbsp;&nbsp;(<font color=\"blue\">$k_dec</font> - $k_val)</td></tr>\n";
  }
  if ($check3 eq "yes") {
    print F "<tr><td align=\"right\"><b>Effective Earth Radius (K-Factor)</b></td><td colspan=\"2\"><font color=\"blue\">$k_str</font>&nbsp;&nbsp;($k_val)&nbsp;&nbsp;&nbsp;&nbsp;(Local Elevation: <font color=\"blue\">$k_ht_ft</font> feet / <font color=\"blue\">$k_ht_m</font> m)</td></tr>\n";
  }
  print F "<tr><td align=\"right\"><b>Grazing Angle</b></td><td colspan=\"2\"><font color=\"blue\">$graze_dg</font>&deg;&nbsp;&nbsp;(<font color=\"blue\">$graze_mr</font> milliradians)</td></tr>\n";
  #print F "<tr><td align=\"right\"><b>Approximate Distance to Reflection Point</b></td><td colspan=\"2\"><font color=\"blue\">$grazing_dis_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$grazing_dis_km</font> kilometers)&nbsp;&nbsp;(Phase Change: <font color=\"blue\">$phase_delta</font>&deg;)<br>Land Cover: <font color=\"blue\">$graze_land</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Terrain Roughness</b></td><td colspan=\"2\">Supplied: <font color=\"blue\">$rough_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rough_m</font> meters)<br>Calculated: <font color=\"blue\">$rough_calc_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rough_calc_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Average Annual Temperature</b></td><td colspan=\"2\"><font color=\"blue\">$temp_f</font>&deg; F&nbsp;&nbsp;(<font color=\"blue\">$temp_c</font>&deg; C)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Atmospheric Pressure (Sea Level Corrected)</b></td><td colspan=\"2\"><font color=\"blue\">$atmos_p</font> millibars</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Saturation Vapor Pressure</b></td><td colspan=\"2\"><font color=\"blue\">$es</font> millibars</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Partial Vapor Pressure</b></td><td colspan=\"2\"><font color=\"blue\">$vapor_p</font> millibars</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Ground Dielectric Constant</b></td><td colspan=\"2\"><font color=\"blue\">$diecon</font>&nbsp;&nbsp;($diecon_desc)</td></tr>\n";
  printf F "<tr><td align=\"right\"><b>Ground Conductivity</b></td><td colspan=\"2\"><font color=\"blue\">%.3f</font> Siemens/meter</td></tr>\n", $earcon;
  print F "<tr><td align=\"right\"><b>Vigants-Barnett Climate Factor</b></td><td colspan=\"2\">Supplied: <font color=\"blue\">$cli_vig</font>&nbsp;&nbsp;($vig_val)<br>Calculated: <font color=\"blue\">$cli_vig_calc</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Longley-Rice Climate Type</b></td><td colspan=\"2\"><font color=\"blue\">$climate</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Crane Rain Region</b></td><td colspan=\"2\"><font color=\"blue\">$region</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Local Area Humidity Type</b></td><td colspan=\"2\"><font color=\"blue\">$rough_hum</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Index of Surface Refraction</b></td><td colspan=\"2\"><font color=\"blue\">$nunits</font> N-units (parts per million)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Antenna Polarization</b></td><td colspan=\"2\"><font color=\"blue\">$polar</font></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Longley-Rice Situation Variability</b></td><td colspan=\"2\"><font color=\"blue\">$sit</font>% Confidence</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Longley-Rice Time Variability</b></td><td colspan=\"2\"><font color=\"blue\">$time</font>% Reliability</td></tr>\n";
  print F "</table><br><br>\n";
  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"4\"><b>Terrain Plotting Parameters</b></font></td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>$tx_name&nbsp;&nbsp;(TX)</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>$rx_name&nbsp;&nbsp;(RX)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Region for Terrain Plotting</b></td><td><font color=\"blue\">$h_city_tx</font>, <font color=\"blue\">$h_state_tx</font><br>(<font color=\"blue\">$h_country_tx</font>)</td><td><font color=\"blue\">$h_city_rx</font>, <font color=\"blue\">$h_state_rx</font><br>(<font color=\"blue\">$h_country_rx</font>)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Distance to the Radio Horizon</b></td><td><font color=\"blue\">$tx_rad_hor_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$tx_rad_hor_km</font> km)</td><td><font color=\"blue\">$rx_rad_hor_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$rx_rad_hor_km</font> km)</tr>\n";
  print F "<tr><td align=\"right\"><b>Path Minimum Elevation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$min_elev_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$min_elev_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Path Average Elevation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$avg_ht_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$avg_ht_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Path Maximum Elevation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$max_elev_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$max_elev_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Earth Bulge at Path Midpoint</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$bulge_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$bulge_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Maximum Fresnel Zone Radius</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$max_fres_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$max_fres_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Additional Ground Clutter</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$gc_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$gc_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Ideal Distance With These Antenna Heights</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$distance_max_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$distance_max_km</font> km)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Total Path Distance</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$dist_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$dist_km</font> km)</td></tr>\n";
  print F "</table>\n<!-- PAGE BREAK -->\n";

  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"4\"><b>Free-Space, ITM, Atmospheric, Rain, Misc. Losses</b></font></td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>$tx_name&nbsp;&nbsp;(TX)</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>$rx_name&nbsp;&nbsp;(RX)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Temperate Climate Foliage Loss</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$foli_ft</font> dB/foot&nbsp;&nbsp;(<font color=\"blue\">$foli_m</font> dB/meter)&nbsp;&nbsp;(Dense, Dry, In-Leaf)</td></tr>\n";
  print F "<tr><td align=\"right\">(Rain Rate: <font color=\"blue\">$rate</font> mm/hr)&nbsp;&nbsp;<b>Crane Rain Model Attenuation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$crane_rain_att_total</font> dB&nbsp;&nbsp;(<font color=\"blue\">$crane_rain_att_mi</font> dB/mile)&nbsp;&nbsp;(<font color=\"blue\">$crane_rain_att_km</font> dB/km)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>NASA Simplified Rain Model Attenuation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$nasa_rain_att_total</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>ITU-R P.838-3 / P.530-19 Rain Attenuation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$itu_rain_att_total</font> dB&nbsp;&nbsp;(<font color=\"blue\">$itu_gamma_mi</font> dB/mi, <font color=\"blue\">$itu_gamma_km</font> dB/km &bull; d<sub>eff</sub>=<font color=\"blue\">$itu_rain_eff_mi</font> mi)<br>Annual Rain Availability: $itu_rain_avail_html</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Dual-Pol Rain XPD (ITU-R P.530 &sect;4.2)</b></td><td align=\"center\" colspan=\"2\">$xpd_html</td></tr>\n";

  print F "<tr><td align=\"right\"><b>Effective Rain Path Distance</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$rain_eff_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$rain_eff_km</font> km)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Estimated Attenuation Due to Water Vapor</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$water_att_total</font> dB&nbsp;&nbsp;(<font color=\"blue\">$water_att_mi</font> dB/mile)&nbsp;&nbsp;(<font color=\"blue\">$water_att_km</font> dB/km)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Estimated Attenuation Due to Oxygen Loss</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$oxy_att_total</font> dB&nbsp;&nbsp;(<font color=\"blue\">$oxy_att_mi</font> dB/mile)&nbsp;&nbsp;(<font color=\"blue\">$oxy_att_km</font> dB/km)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Miscellaneous Path Losses</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$tx_misc_loss</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Potential Smooth Earth Diffraction Loss</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$diff_loss</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>ITU-R P.526-15 Terrain Diffraction (SPLAT!)</b></td><td align=\"center\" colspan=\"2\">Delta-Bullington: <font color=\"$p526_terr_color\">$p526_terr_str</font> dB&nbsp;&nbsp;|&nbsp;&nbsp;Knife-Edge: <font color=\"blue\">$p526_terr_ke_str</font> dB&nbsp;&nbsp;|&nbsp;&nbsp;K=2/3: <font color=\"blue\">$p526_terr_k23_str</font> dB</td></tr>\n";
  if ($has_lidar) {
    print F "<tr><td align=\"right\"><b>ITU-R P.526-15 Structure/Tree Diffraction (LiDAR)</b></td><td align=\"center\" colspan=\"2\">Delta-Bullington: <font color=\"$p526_lidar_color\">$p526_lidar_str</font> dB&nbsp;&nbsp;|&nbsp;&nbsp;Knife-Edge: <font color=\"blue\">$p526_lidar_ke_str</font> dB&nbsp;&nbsp;|&nbsp;&nbsp;K=2/3: <font color=\"blue\">$p526_lidar_k23_str</font> dB</td></tr>\n";
  }

  print F "<tr><td align=\"right\"><b>Potential Depth of Fade</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$fade_depth</font> dB&nbsp;&nbsp;$Arx_mess</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Potential Additional Land Cover Loss</b></td><td><font color=\"blue\">$tx_land_loss</font> dB</td><td><font color=\"blue\">$rx_land_loss</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\" bgcolor=\"#7EBDE5\"><b><i>Ideal vs. Realistic Expectations</i></b></td><td align=\"center\" bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td><td align=\"center\" bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Friis Free-Space Path Loss</b></td><td><font color=\"blue\">$fs</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$fs_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>ITWOMv3 Primary Path Loss</b></td><td><font color=\"blue\">$itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$itm_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>ITWOMv3 Diversity Path Loss</b></td><td><font color=\"blue\">$div_itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$div_itm_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Total Atmospheric + Rain Path Losses</b></td><td><font color=\"blue\">$atmos_norain</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$atmos_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Free-Space + Atmospheric + Misc. Losses</b></td><td><font color=\"blue\">$fs_pl</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$fs_pl_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>(Primary Path)&nbsp;&nbsp;ITWOMv3 + Atmospheric + Misc. Losses</b></td><td><font color=\"blue\">$itm_pl</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$itm_pl_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>(Diversity Path)&nbsp;&nbsp;ITWOMv3 + Atmospheric + Misc. Losses</b></td><td><font color=\"blue\">$div_itm_pl</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$div_itm_pl_rain</font> dB</td></tr>\n";
  print F "</table><br><br>\n";
  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"4\"><b>Calculated Fade Margins</b></font></td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>$tx_name&nbsp;&nbsp;(TX)</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>$rx_name&nbsp;&nbsp;(RX)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Receiver Threshold</b></td><td></td><td><font color=\"blue\">$BER_dbm</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$BER_uvolt</font> &micro;V)&nbsp;&nbsp;&nbsp;&nbsp;($BER_crit)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Dispersive Fade Margin</b></td><td></td><td><font color=\"blue\">$dfm_fs</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>External Interference Fade Margin</b></td><td></td><td><font color=\"blue\">$eifm_fs</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Adjacent Channel Interference Fade Margin</b></td><td></td><td><font color=\"blue\">$aifm_fs</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Minimum Composite Fade Margin for This Climate</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$min_fade</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Potential Upfade</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$upfade</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Path Mean Time Delay</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$time_delay</font> nanoseconds</td></tr>\n";
  print F "<tr><td align=\"right\" bgcolor=\"#7EBDE5\"><b><i>Unfaded Values</i></b></td><td align=\"center\" bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td><td align=\"center\" bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Free-Space Loss Received Signal Level</b></td><td><font color=\"blue\">$rx_pwr</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_pwr_uvolt</font> &micro;V)</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$rx_pwr_rain</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_pwr_rain_uvolt</font> &micro;V)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Free-Space Thermal Fade Margin</b></td><td><font color=\"$tfm_color\">$tfm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$tfm_color_rain\">$tfm_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>ITWOMv3 Loss Received Signal Level</b></td><td><font color=\"blue\">$rx_pwr_itm</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_pwr_itm_uvolt</font> &micro;V)</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$rx_pwr_itm_rain</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_pwr_itm_rain_uvolt</font> &micro;V)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>ITWOMv3 Thermal Fade Margin</b></td><td><font color=\"$tfm_itm_color\">$tfm_itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$tfm_itm_color_rain\">$tfm_itm_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Space Diversity ITWOMv3 Received Signal Level</b></td><td><font color=\"blue\">$rx_div_pwr_itm</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_div_pwr_itm_uvolt</font> &micro;V)</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$rx_div_pwr_itm_rain</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_div_pwr_itm_rain_uvolt</font> &micro;V)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Space Diversity ITWOMv3 Thermal Fade Margin</b></td><td><font color=\"$div_tfm_color\">$div_tfm_itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$div_tfm_color_rain\">$div_tfm_itm_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Free-Space Loss Composite Fade Margin</b></td><td><font color=\"$cmp_fs_color\">$cmp_fs</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$cmp_fs_rain_color\">$cmp_fs_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Non-Diversity ITWOMv3 Loss Composite Fade Margin</b></td><td><font color=\"$cmp_itm_color\">$cmp_itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$cmp_itm_rain_color\">$cmp_itm_rain</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Space Diversity ITWOMv3 Loss Composite Fade Margin</b></td><td><font color=\"$cmp_div_itm_color\">$cmp_div_itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$cmp_div_itm_rain_color\">$cmp_div_itm_rain</font> dB</td></tr>\n";
  print F "</table>\n<!-- PAGE BREAK -->\n";

  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"4\"><b>Transmitter Site RF Safety</b></font></td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>General</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>Occupational</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Maximum Permissible Exposure</b></td><td><font color=\"blue\">$std1</font> mW/cm<sup>2</sup></td><td><font color=\"blue\">$std2</font> mW/cm<sup>2</sup></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Distance to RF Safety Compliance</b></td><td><font color=\"blue\">$dx1_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$dx1_m</font> meters)</td><td><font color=\"blue\">$dx2_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$dx2_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\">(<a href=\"https://transition.fcc.gov/Bureaus/Engineering_Technology/Documents/bulletins/oet65/oet65.pdf\" target=\"_blank\">FCC OET Bulletin 65</a>)&nbsp;&nbsp;<b>Estimated RF Power Density</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$rf_safe_pwrdens</font> mW/cm<sup>2</sup>&nbsp;&nbsp;&nbsp;&nbsp;(Directly Below the Radiating Antenna)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Total RF Input Power to the Antenna</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$tx_ant_input</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$tx_ant_input_mw</font> mW)</td></tr>\n";
  print F "<tr><td align=\"right\">(<a href=\"https://www.ecfr.gov/current/title-47/chapter-I/subchapter-A/part-15/subpart-C/subject-group-ECFR2f2e5828339709e/section-15.247\">FCC Part 15.247</a>)&nbsp;&nbsp;<b>Allowed RF Input Power to Antenna</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$max_ant_pwr</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$max_ant_pwr_mw</font> mW)</td></tr>\n";
  print F "<tr><td align=\"right\">(<a href=\"https://www.ecfr.gov/current/title-47/chapter-I/subchapter-C/part-74/subpart-F/section-74.644\">FCC Part 74.644</a>)&nbsp;&nbsp;<b>Maximum Allowable EIRP</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$fcc_eirp_dbm</font> dBm&nbsp;&nbsp;$fcc_check</td></tr>\n";
  print F "</table><br>\n";

  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"2\"><font size=\"4\"><b>Vertical Space Diversity Antenna Parameters</b></font></td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>$rx_name&nbsp;&nbsp;(RX-DIV)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Local Ground Elevation (AMSL)</b></td><td><font color=\"blue\">$rx_elv_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rx_elv_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>User Supplied Spacing for Diversity Antenna</b></td><td><font color=\"blue\">$div_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$div_m</font> meters)&nbsp;&nbsp;&nbsp;&nbsp;$div_ft_check</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Adjusted Spacing for Diversity Antenna</b></td><td><font color=\"blue\">$div_calc_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$div_calc_m</font> meters)&nbsp;&nbsp;&nbsp;&nbsp;(Odd Multiple 1/2 wav.)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Calculated Ideal Spacing for Diversity Antenna</b></td><td><font color=\"blue\">$div_space_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$div_space_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Diversity Antenna Height (AGL)</b></td><td><font color=\"blue\">$div_ant_ht_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$div_ant_ht_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Overall Diversity Receiver Antenna Height (AMSL)</b></td><td><font color=\"blue\">$div_rx_ant_ht_ov_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$div_rx_ant_ht_ov_m</font> meters)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Diversity Antenna Gain</b></td><td><font color=\"blue\">$div_ant_dbi</font> dBi&nbsp;&nbsp;(<font color=\"blue\">$div_ant_dbd</font> dBd)&nbsp;&nbsp;$div_gain_check<br>Radome Loss: <font color=\"blue\">$rx_div_ant_gain_radome</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Diversity Antenna Mechanical Tilt</b></td><td><font color=\"blue\">$tilt_rtd</font>&deg; to TX</td></tr>\n";
  print F "</table><br><br>\n";
  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"4\"><font size=\"4\"><b>Target Outage Objectives &amp; Probabilities</b></font></td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>Outage Objective</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>Reliability</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>Required Composite Fade Margin</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Bell System Short-Haul</b></td><td><font color=\"blue\">$obj_nodiv_fs</font> SES/year</td><td><font color=\"blue\">$obj_nodiv_fs_per</font>%</td><td><font color=\"blue\">$obj_nodiv_fs_cfm</font> dB</td></tr>\n";   
  print F "<tr><td align=\"right\"><b>One-Way Bell System Long-Haul</b></td><td><font color=\"blue\">$obj1_nodiv_fs</font> SES/year</td><td><font color=\"blue\">$obj1_nodiv_fs_per</font>%</td><td><font color=\"blue\">$obj1_nodiv_fs_cfm</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way ITU-R High-Grade</b></td><td><font color=\"blue\">$obj2_nodiv_fs</font> SES/year</td><td><font color=\"blue\">$obj2_nodiv_fs_per</font>%</td><td><font color=\"blue\">$obj2_nodiv_fs_cfm</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\" bgcolor=\"#BBCCBB\"><b>Two-Way Bell System Short-Haul</b></td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj_nodiv_fs_two</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj_nodiv_fs_per_two</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj_nodiv_fs_cfm_two</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\" bgcolor=\"#BBCCBB\"><b>Two-Way Bell System Long-Haul</b></td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj1_nodiv_fs_two</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj1_nodiv_fs_per_two</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj1_nodiv_fs_cfm_two</font> dB</td></tr>\n";
  print F "<tr><td align=\"right\" bgcolor=\"#BBCCBB\"><b>Two-Way ITU-R High-Grade</b></td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj2_nodiv_fs_two</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj2_nodiv_fs_per_two</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj2_nodiv_fs_cfm_two</font> dB</td></tr>\n";
  print F "</table><br><br></font></body></html>\n";
close F;

open(F, ">", "index3.html") or die "Can't open index3.html: $!\n" ;
  print F "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.01 Transitional//EN\">\n";
  print F "<html><head><title>Reliability Report</title><meta http-equiv=\"Content-Type\" content=\"text/html; charset=utf-8\"></head>\n";
  print F "<body bgcolor=\"#D3D3D3\" text=\"#000000\" link=\"blue\">\n";
  print F "<font face=\"Helvetica\"><font size=\"-1\">\n";
  print F "<table border=\"1\" cellspacing=\"0\" cellpadding=\"2\" width=\"100%\">\n";
  print F "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"5\"><b>Calculated Outage Objectives &amp; Probabilities</b></font></td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>Without Spaced Vertical Antenna Diversity (Vigants/Free-Space)</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Multipath Probability of Outage</b></td><td><font color=\"blue\">$SES_nodiv_fs_yr</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_nodiv_fs_yr_rain</font> SES/year</td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Multipath Reliability</b></td><td><font color=\"blue\">$SES_nodiv_fs_per</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_nodiv_fs_per_rain</font>%</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Annual Multipath Severely Errored Seconds</b></td><td><font color=\"blue\">$worst_nodiv_fs_yr</font>&nbsp;&nbsp;$worst_nodiv_fs_yr_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_nodiv_fs_yr_rain</font>&nbsp;&nbsp;$worst_nodiv_fs_yr_val_rain</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Annual Amplitude Dispersion Fading Outage</b></td><td><font color=\"blue\">$worst_amp_fade_fs</font> $worst_amp_fade_fs_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_amp_fade_fs_rain</font> $worst_amp_fade_fs_rain_val</td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>Without Spaced Vertical Antenna Diversity (Vigants/ITWOMv3)</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Multipath Probability of Outage</b></td><td><font color=\"blue\">$SES_nodiv_itm_yr</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_nodiv_itm_yr_rain</font> SES/year</td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Multipath Reliability</b></td><td><font color=\"blue\">$SES_nodiv_itm_per</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_nodiv_itm_per_rain</font>%</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Annual Multipath Severely Errored Seconds</b></td><td><font color=\"blue\">$worst_nodiv_itm_yr</font>&nbsp;&nbsp;$worst_nodiv_itm_yr_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_nodiv_itm_yr_rain</font>&nbsp;&nbsp;$worst_nodiv_itm_yr_val_rain</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Annual Amplitude Dispersion Fading Outage</b></td><td><font color=\"blue\">$worst_amp_fade</font> $worst_amp_fade_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_amp_fade_rain</font> $worst_amp_fade_rain_val</td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>With Spaced Vertical Antenna Diversity (Vigants/ITWOMv3)</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Space Diversity Improvement Factor</b></td><td><font color=\"$Isd_color\">$Isd_itm</font>&nbsp;&nbsp;(<font color=\"blue\">$Isd_itm_db</font> dB)</td><td bgcolor=\"#BBCCBB\"><font color=\"$Isd_color_rain\">$Isd_itm_rain</font>&nbsp;&nbsp;(<font color=\"blue\">$Isd_itm_db_rain</font> dB)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Multipath Probability of Outage</b></td><td><font color=\"blue\">$SES_div_itm_yr</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_div_itm_yr_rain</font> SES/year</td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Multipath Reliability</b></td><td><font color=\"blue\">$SES_div_itm_per</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_div_itm_per_rain</font>%</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Annual Multipath Severely Errored Seconds</b></td><td><font color=\"blue\">$worst_div_itm_yr</font>&nbsp;&nbsp;$worst_div_itm_yr_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_div_itm_yr_rain</font>&nbsp;&nbsp;$worst_div_itm_yr_val_rain</td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>With Frequency Diversity (Vigants/ITWOMv3)</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Diversity Frequency</b></td><td colspan=\"2\"><font color=\"blue\">$frq_ghz_div</font> GHz&nbsp;&nbsp;&nbsp;&nbsp;(&Delta;F: <font color=\"blue\">$df_mhz</font> MHz)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Frequency Diversity Improvement Factor</b></td><td><font color=\"$Ifd_color\">$Ifd_itm</font>&nbsp;&nbsp;&nbsp;&nbsp;$Ifd_message_itm</td><td bgcolor=\"#BBCCBB\"><font color=\"$Ifd_color_rain\">$Ifd_itm_rain</font>&nbsp;&nbsp;&nbsp;&nbsp;$Ifd_message_itm_rain</td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Multipath Probability of Outage</b></td><td><font color=\"blue\">$SES_frq_div_yr_itm</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_frq_div_yr_itm_rain</font> SES/year</td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Multipath Reliability</b></td><td><font color=\"blue\">$SES_frq_div_itm_per</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_frq_div_itm_per_rain</font>%</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Annual Multipath Severely Errored Seconds</b></td><td><font color=\"blue\">$worst_frq_div_mo_itm</font>&nbsp;&nbsp;$worst_frq_div_mo_itm_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_frq_div_mo_itm_rain</font>&nbsp;&nbsp;$worst_frq_div_mo_itm_val_rain</td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>With Hybrid Diversity (Vigants/ITWOMv3)</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Hybrid (Space + Frequency) Diversity Improvement Factor</b></td><td><font color=\"$Ihd_color\">$Ihd_itm</font>&nbsp;&nbsp;&nbsp;&nbsp;$Ihd_message</td><td bgcolor=\"#BBCCBB\">&nbsp;</td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Multipath Probability of Outage</b></td><td><font color=\"blue\">$SES_hyb_div_yr_itm</font> SES/year</td><td bgcolor=\"#BBCCBB\">&nbsp;</td></tr>\n";
  print F "<tr><td align=\"right\"><b>One-Way Multipath Reliability</b></td><td><font color=\"blue\">$SES_hyb_div_itm_per</font>%</td><td bgcolor=\"#BBCCBB\">&nbsp;</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Annual Multipath Severely Errored Seconds</b></td><td><font color=\"blue\">$worst_hyb_div_yr_itm</font>&nbsp;&nbsp;$worst_hyb_div_yr_itm_val</td><td bgcolor=\"#BBCCBB\">&nbsp;</td></tr>\n";
  print F "<tr><td bgcolor=\"#7EBDE5\"><b><i>$p530_method</i></b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
  print F "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
  print F "<tr><td align=\"right\"><b>Geoclimatic Factor (K)</b></td><td colspan=\"2\"><font color=\"blue\">$p530_K_str</font>&nbsp;&nbsp;($p530_geom_note)</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Fade Occurrence Factor (p<sub>0</sub>)</b></td><td colspan=\"2\"><font color=\"blue\">$p530_p0_str</font>%</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Worst-Month Multipath Availability</b></td><td><font color=\"blue\">$p530_wm_rel_s</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$p530_wm_rel_rs</font>%</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Annual Multipath Availability (&Delta;G = $p530_dG_str dB)</b></td><td><font color=\"blue\">$p530_ann_rel_s</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$p530_ann_rel_rs</font>%</td></tr>\n";
  print F "<tr><td align=\"right\"><b>Annual Multipath Outage</b></td><td><font color=\"blue\">$p530_ann_s_str</font> s/yr (<font color=\"blue\">$p530_dur</font> $p530_dur_unit)</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$p530_ann_rs_str</font> s/yr (<font color=\"blue\">$p530_dur_rain</font> $p530_dur_unit_rain)</td></tr>\n";
  print F "</table><br><br></font></body></html>\n";
close F;

open(F, ">", "haat.html") or die "Can't open haat.html: $!\n" ;
  print F "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.01 Transitional//EN\">\n";
  print F "<html><head><title>HAAT Calculations</title><meta http-equiv=\"Content-Type\" content=\"text/html; charset=utf-8\"></head>\n";
  print F "<body bgcolor=\"#D3D3D3\" text=\"#000000\" link=\"blue\">\n";
  print F "<font face=\"Helvetica\"><font size=\"-1\">\n";
  print F "<center><table border=\"2\" cellpadding=\"8\"><tr><td colspan=\"15\" bgcolor=\"#7EBDE5\" align=\"center\"><font size=\"4\"><b>SPLAT! Terrain Analysis Reports</b></font></td></tr></table></center><br>\n";
  print F "<pre><font color=\"maroon\"><b>SPLAT! HAAT Calculation</b></font>\n\n";

  open(F1, "<", "$tx_name-site_report.txt") or die "Can't open file $tx_name-site_report.txt: $!\n";
    while (<F1>) {
      chomp;
      print F "$_\n";
    }
  close F1;

  print F "\n<font color=\"maroon\"><b>SPLAT! HAAT Calculation</b></font>\n\n";

  open(F1, "<", "$rx_name-site_report.txt") or die "Can't open file $rx_name-site_report.txt: $!\n";
    while (<F1>) {
      chomp;
      print F "$_\n";
   }
  close F1;

  if ($do_div eq "yes") {
    print F "<font color=\"maroon\"><b>SPLAT! HAAT Calculation</b></font>\n\n";

    open(F1, "<", "$rx_div_name-site_report.txt") or die "Can't open file $rx_div_name-site_report.txt: $!\n";
      while (<F1>) {
        chomp;
        print F "$_\n";
      }
    close F1;
  }

  print F "</pre></body></html>\n";
close F;

open(F, ">", "splat.html") or die "Can't open splat.html: $!\n" ;
  print F "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.01 Transitional//EN\">\n";
  print F "<html><head><title>SPLAT! Calculations</title><meta http-equiv=\"Content-Type\" content=\"text/html; charset=utf-8\"></head>\n";
  print F "<body bgcolor=\"#D3D3D3\" text=\"#000000\" link=\"blue\">\n";
  print F "<font face=\"Helvetica\"><font size=\"-1\">\n";
  print F "<center><table border=\"2\" cellpadding=\"8\"><tr><td colspan=\"15\" bgcolor=\"#7EBDE5\" align=\"center\"><font size=\"4\"><b>SPLAT! Terrain Analysis Reports</b></font></td></tr></table></center><br>\n";
  print F "\n<pre><font color=\"maroon\"><b>SPLAT! Path Profile Calculations</b></font>\n\n";

  $found = 0;
  open(F1, "<", "$rx_name-to-$tx_name.txt") or die "Can't open file $rx_name-to-$tx_name.txt: $!\n";
    while ($line = <F1>) {
      chomp $line;
      if ($line =~ /Site Name/) {
        $found = 1;
      }
      if ($found) {
        print F "$line\n";
      }
    }
  close F1;

  if ($do_div eq "yes") {
    print F "\n<font color=\"maroon\"><b>SPLAT! Path Profile Calculations</b></font>\n\n";

    $found = 0;
    open(F1, "<", "$rx_div_name-to-$tx_name.txt") or die "Can't open file $rx_div_name-to-$tx_name.txt: $!\n";
      while ($line = <F1>) {
        chomp $line;
        if ($line =~ /Site Name/) {
          $found = 1;
        }
        if ($found) {
          print F "$line\n";
        }
      }
    close F1;
  }

  print F "\n<font color=\"maroon\"><b>SPLAT! Path Profile Calculations</b></font>\n\n";

  $found = 0;
  open(F1, "<", "$tx_name-to-$rx_name.txt") or die "Can't open file $tx_name-to-$rx_name.txt: $!\n";
    while ($line = <F1>) {
      chomp $line;
      if ($line =~ /Site Name/) {
        $found = 1;
      }
      if ($found) {
        print F "$line\n";
      }
    }
  close F1;

  print F "</pre></body></html>\n"; 
close F;

open(F, ">", "index5.html") or die "Can't open index5.html: $!\n" ;
  print F "<!DOCTYPE html PUBLIC \"-//W3C//DTD HTML 4.01 Transitional//EN\">\n";
  print F "<html><head><title>SPLAT! Coverage Reports</title><meta http-equiv=\"Content-Type\" content=\"text/html; charset=utf-8\"></head>\n";
  print F "<body bgcolor=\"#D3D3D3\" text=\"#000000\" link=\"blue\">\n";
  print F "<font face=\"Helvetica\"><font size=\"-1\">\n";
  print F "<center><table border=\"2\" cellpadding=\"8\"><tr><td colspan=\"10\" bgcolor=\"#7EBDE5\" align=\"center\"><font size=\"4\"><b>SPLAT! Coverage Reports</b></font></td></tr></table></center><br>\n";
  print F "<center>\n";
  print F "<p><img src=\"TopoMap.png\" height=\"480\" width=\"640\"><br><b>General Coverage Topographical Map<br>$h_country_tx ($h_city_tx, $h_state_tx)</b></p>\n";

  print F "<p><img src=\"HAATMap_tx.png\" height=\"480\" width=\"640\"><br><b>$tx_name HAAT &amp; Azimuth Topographical Map</b></p>\n" if -f "HAATMap_tx.png";
  print F "<p><img src=\"HAATMap_rx.png\" height=\"480\" width=\"640\"><br><b>$rx_name HAAT &amp; Azimuth Topographical Map</b></p>\n" if -f "HAATMap_rx.png";

  if ($do_div eq "no") {
    print F "<p><img src=\"LOSMap.png\" height=\"480\" width=\"640\"><br><b>Approximate Line-of-Sight Radio Coverage with a <font color=\"blue\">$tx_ant_ht_ft</font> ft Receive Antenna Height<br><font color=\"#00FF00\">$tx_name</font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#00FFFF\">$rx_name </font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#FFFF00\">$tx_name+$rx_name</font></b></p>\n";
  }
  elsif ($do_div eq "yes") {
    print F "<p><img src=\"LOSMap.png\" height=\"480\" width=\"640\"><br><b>Approximate Line-of-Sight Radio Coverage with a <font color=\"blue\">$tx_ant_ht_ft</font> ft Receive Antenna Height<br><font color=\"#00FF00\">$tx_name</font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#00FFFF\">$rx_name </font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#FFFF00\">$tx_name+$rx_name</font></b></p>\n";
    print F "<p><img src=\"LOSMap-div.png\" height=\"480\" width=\"640\"><br><b>Approximate Line-of-Sight Radio Coverage with a <font color=\"blue\">$tx_ant_ht_ft</font> ft Receive Antenna Height<br><font color=\"#00FF00\">$tx_name</font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#00FFFF\">$rx_div_name </font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#FFFF00\">$tx_name+$rx_div_name</font></b></p>\n";
  }

  print F "<p><img src=\"LossMap1.png\" height=\"480\" width=\"640\"><br><b>Approximate Omnidirectional ITWOM Path Loss Coverage at $tx_name</b></p>\n";
  print F "<p><img src=\"DirMap.png\" height=\"480\" width=\"640\"><br><b>Approximate Directional ITWOM Received Power Coverage at $tx_name</b></p>\n";
  print F "<p><img src=\"DirMapRx.png\" height=\"480\" width=\"640\"><br><b>Approximate Directional ITWOM Received Power Coverage at $rx_name</b></p>\n" if -f "DirMapRx.png";

  if ($do_div eq "no") {
    print F "<p><img src=\"LossMap2.png\" height=\"480\" width=\"640\"><br><b>Approximate Omnidirectional ITWOM Path Loss Coverage at $rx_name</b></p>\n";
  }
  elsif ($do_div eq "yes") {
    print F "<p><img src=\"LossMap2.png\" height=\"480\" width=\"640\"><br><b>Approximate Omnidirectional ITWOM Path Loss Coverage at $rx_name</b></p>\n";
    print F "<p><img src=\"LossMap-div.png\" height=\"480\" width=\"640\"><br><b>Approximate Omnidirectional ITWOM Path Loss Coverage at $rx_div_name</b></p>\n";
  }
  print F "<br><br><font size=\"-1\">\n";
  print F "<table border=\"1\" cellpadding=\"3\"><tr><td bgcolor=\"#BABBBE\"><center>\n";
 
  # Logo Version
  print F "These calculations are only estimates based on the provided data.<br>There is no guarantee that a microwave link is possible, even if it \"looks\" O.K.<br>This is mostly just for fun and I have no idea if it's accurate.<br><img src=\"../../../../gbppr-4.jpg\" height=\"210\"><br><a href=\"http://www.gbppr.net\">GBPPR Radiation Laboratory</a> $ver</center></font>\n";
  # No Logo Version
  #print F "These calculations are only estimates based on the provided data.<br>There is no guarantee that a microwave link is possible, even if it \"looks\" O.K.<br>This is mostly just for fun and I have no idea if it's accurate.<br><a href=\"http://www.gbppr.net\">GBPPR Radiation Laboratory</a> $ver</center></font>\n";

  print F "</center></font></body></html>\n";
close F;

## Make PDF output
#
$ENV{HTMLDOC_NOCGI}=1;
system(
  $htmldoc, 
  "--links", 
  "--header", "...", 
  "--linkcolor", "blue", 
  "--linkstyle", "plain", 
  "--left", "0.25in", 
  "--footer", "..1", 
  "--quiet", 
  "--webpage", 
  "--charset", "utf-8", 
  "--embedfonts",
  "--bodyfont", "DejaVuSans",
  "--headingfont", "DejaVuSans",
  "-f", $outpdf, 
  "index1.html", "index2.html", "index3.html", "index5.html"
);

print "<script>document.getElementById('loading_box').style.display='none';</script>\n";
print "<center><table border=\"2\" cellpadding=\"8\"><tr><td align=\"center\" bgcolor=\"#7EBDE5\"><font size=\"6\"><b>Microwave Radio Path Analysis Results</b></font></td></tr></table></center>\n";
print "<center>\n";

if (-f "TerrainProfile1.png") {
  print "<p><a href=\"tmp/$mon-$mday/$RAN/TerrainProfile1.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/TerrainProfile1.png\" height=\"480\" width=\"640\"></a></p>\n";
}
else {
  print "<p>TerrainProfile1.png Creation Failed!</p>\n";
}

if (-f "LULCProfile1-ref.png") {
  print "<p><a href=\"tmp/$mon-$mday/$RAN/LULCProfile1-ref.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/LULCProfile1-ref.png\" height=\"480\" width=\"640\"></a></p>\n";
}
else {
  print "<p>LULCProfile1-ref.png Creation Failed!</p>\n";
}

if (-f "LiDARProfile1.png") {
  print "<p><a href=\"tmp/$mon-$mday/$RAN/LiDARProfile1.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/LiDARProfile1.png\" height=\"480\" width=\"640\"></a></p>";
}
else {
  print "<p>LiDARProfile1.png Creation Failed!</p>\n";
}

if ($do_div eq "yes" && -f "PathProfile1-div.png") {
  print "<p><a href=\"tmp/$mon-$mday/$RAN/PathProfile1-div.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/PathProfile1-div.png\" height=\"480\" width=\"640\"></a></p>\n";
}
if (! -f "PathProfile1-div.png" && $do_div eq "yes") {
  print "<p>PathProfile1-div.png Creation Failed!</p>\n";
}

print "</center><br><br><center>\n";
print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"90%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"2\"><font size=\"5\"><b>Link Budget Summary: $h_project</b></font></td></tr>\n";
print "<tr><td align=\"right\" width=\"45%\"><b>Path Distance &amp; True Bearings</b></td><td><font color=\"blue\">$dist_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$dist_km</font> km)<br>$tx_name &rarr; $rx_name: <font color=\"blue\">$AZSP</font>&deg;&nbsp;&nbsp;&bull;&nbsp;&nbsp;$rx_name &rarr; $tx_name: <font color=\"blue\">$AZLP</font>&deg;</td></tr>\n";
print "<tr><td align=\"right\"><b>(Terrain) Worst-Case Fresnel Clearance</b></td><td><font color=\"$min_fres_color\">$min_fres_str</font> at <font color=\"blue\">$min_fres_at</font>&nbsp;&nbsp;(<font color=\"$min_fres_color\">$min_fres_stat</font>)</td></tr>\n";
print "<tr><td align=\"right\"><b>(Terrain) Worst-Case Reflection</b></td><td><font color=\"$refl_color\">$refl_summary</font></td></tr>\n";
print "<tr><td align=\"right\"><b>(Terrain) Reflection Point Phase Change</b></td><td><font color=\"blue\">$refl_phase_html</font></td></tr>\n";
print "<tr><td align=\"right\"><b>(Terrain) Reflected Path Line-of-Sight</b></td><td>$refl_los_html</td></tr>\n";
print "<tr><td align=\"right\"><b><a href=\"$pdfdir/R-REC-P.526-16-2025.pdf\" target=\"_blank\">ITU-R P.526-15</a> Terrain Diffraction</b></td><td>Delta-Bullington: <font color=\"$p526_terr_color\">$p526_terr_str</font> dB&nbsp;&nbsp;|&nbsp;&nbsp;Single Knife-Edge: <font color=\"blue\">$p526_terr_ke_str</font> dB (&nu;=$p526_terr_nu_str at $p526_terr_mi_str mi)<br>Sub-Refractive K=&frac23; Delta-Bullington: <font color=\"blue\">$p526_terr_k23_str</font> dB</td></tr>\n";

if ($do_template eq "yes") {
  print "<tr><td align=\"right\"><b>Worst-Case NLCD Clutter Fresnel Clearance</b></td><td><font color=\"$min_lulc_color\"><b>$min_lulc_str</b></font></td></tr>\n";
}

if ($has_lidar) {
  print "<tr><td align=\"right\"><b>(3DEP LiDAR) Worst-Case Fresnel Clearance</b></td><td bgcolor=\"#BBCCBB\"><font color=\"$lidar_fres_color\">$lidar_fres_str</font> at <font color=\"blue\">$lidar_fres_at</font>&nbsp;&nbsp;(<font color=\"$lidar_fres_color\">$lidar_fres_stat</font> - $lidar_fres_detail)<br>$lidar_clutter_str</td></tr>\n";
}

if ($has_lidar) {
  print "<tr><td align=\"right\"><b><a href=\"$pdfdir/R-REC-P.526-16-2025.pdf\" target=\"_blank\">ITU-R P.526-15</a> 3DEP LiDAR Diffraction</b></td><td bgcolor=\"#BBCCBB\">Delta-Bullington: <font color=\"$p526_lidar_color\">$p526_lidar_str</font> dB&nbsp;&nbsp;|&nbsp;&nbsp;Single Knife-Edge: <font color=\"blue\">$p526_lidar_ke_str</font> dB (&nu;=$p526_lidar_nu_str at $p526_lidar_mi_str mi)<br>Sub-Refractive K=&frac23; Delta-Bullington: <font color=\"blue\">$p526_lidar_k23_str</font> dB</td></tr>\n";
}

print "<tr><td align=\"right\"><b>Sub-Refractive Clearance (K=&frac23; / K=&frac12;)</b></td><td>Terrain: $sub_terr_k23_s (K=&frac23;) &bull; $sub_terr_k12_s (K=&frac12;)$sub_lidar_html<br>Remaining Fade Margin (K=&frac23;): <font color=\"$sub_risk_color\">$sub_rem_fm</font> dB (<font color=\"$sub_risk_color\">$sub_risk_stat</font>)</td></tr>\n";
print "<tr><td align=\"right\"><b>Antenna Pointing / Tower-Sway Loss</b></td><td>0.5&deg; Sway: <font color=\"blue\">$sway05_tot_s</font> dB (TX $sway05_tx_s / RX $sway05_rx_s) &bull; 1.0&deg; Sway: <font color=\"$sway_color\">$sway10_tot_s</font> dB ($sway_flag)<br>Max Symmetric Sway Within Margin: &plusmn;<font color=\"blue\">$sway_max_deg&deg;</font></td></tr>\n";
print "<tr><td align=\"right\"><b>ITWOM Received Signal vs. Threshold</b></td><td><font color=\"blue\">$rx_pwr_itm</font> dBm (Clear) / <font color=\"blue\">$rx_pwr_itm_rain</font> dBm (Rain)&nbsp;&nbsp;vs.&nbsp;&nbsp;<font color=\"blue\">$BER_dbm</font> dBm</td></tr>\n";
print "<tr><td align=\"right\"><b>Composite Fade Margin</b></td><td><font color=\"$cmp_itm_color\">$cmp_itm dB</font> (Clear) / <font color=\"$cmp_itm_rain_color\">$cmp_itm_rain dB</font> (With Rain)</td></tr>\n";
print "<tr><td align=\"right\"><b>Annual Multipath Reliability (ITWOM)</b></td><td><font color=\"blue\">$SES_nodiv_itm_per%</font> &bull; With Rain: <font color=\"blue\">$SES_nodiv_itm_per_rain%</font></td></tr>\n";
print "</table><br>\n";
print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"6\" width=\"90%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"7\"><font size=\"5\"><b>ACM (Adaptive Coding &amp; Modulation) Step-Down Estimate</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><b>Modulation Tier</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>Rel. Rate</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>Threshold (dBm)</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>Comp. Fade Margin (dB)</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>Vigants Avail.</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>ITU-R P.530</b></td><td bgcolor=\"#7EBDE5\" align=\"center\"><b>Rain Avail.</b></td></tr>\n";
print $acm_html_rows;
print "</table><br>\n";
print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"70%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"5\"><b>Path Profile Report: $h_project</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>$tx_name&nbsp;&nbsp;(TX)</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>$rx_name&nbsp;&nbsp;(RX)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Site Equipment Notes</b></td><td><font color=\"blue\">$h_tx_notes</font></td><td><font color=\"blue\">$h_rx_notes</font></td></tr>\n";
print "<tr><td align=\"right\"><b>(WGS84)&nbsp;&nbsp;Latitude</b></td><td><font color=\"blue\">$LAT1_D</font>&deg; <font color=\"blue\">$LAT1_M</font>' <font color=\"blue\">$LAT1_S</font>&quot; $LAT1_val&nbsp;&nbsp;&nbsp;&nbsp;(<font color=\"blue\">$LAT1</font>&deg;)</td><td><font color=\"blue\">$LAT2_D</font>&deg; <font color=\"blue\">$LAT2_M</font>' <font color=\"blue\">$LAT2_S</font>&quot; $LAT2_val&nbsp;&nbsp;&nbsp;&nbsp;(<font color=\"blue\">$LAT2</font>&deg;)</td></tr>\n";
print "<tr><td align=\"right\"><b>(WGS84)&nbsp;&nbsp;Longitude</b></td><td><font color=\"blue\">$LON1_D</font>&deg; <font color=\"blue\">$LON1_M</font>' <font color=\"blue\">$LON1_S</font>&quot; $LON1_val&nbsp;&nbsp;&nbsp;&nbsp;(<font color=\"blue\">$LON1_geo</font>&deg;)</td><td><font color=\"blue\">$LON2_D</font>&deg; <font color=\"blue\">$LON2_M</font>' <font color=\"blue\">$LON2_S</font>&quot; $LON2_val&nbsp;&nbsp;&nbsp;&nbsp;(<font color=\"blue\">$LON2_geo</font>&deg;)</td></tr>\n";
print "<tr><td align=\"right\"><a href=\"https://www.mrlc.gov/data/legends/national-land-cover-database-class-legend-and-description\"><b>Land Cover</b></a></td><td><font color=\"blue\">$h_tx_land</font></td><td><font color=\"blue\">$h_rx_land</font></td></tr>\n";
print "<tr><td align=\"right\"><b><a href=\"https://en.wikipedia.org/wiki/Universal_Transverse_Mercator_coordinate_system\">UTM</a> Zone / Easting / Northing Coordinates</b></td><td><font color=\"blue\">$utm_zone_tx</font> / <font color=\"blue\">$easting_tx</font> / <font color=\"blue\">$northing_tx</font> kilometers</td><td><font color=\"blue\">$utm_zone_rx</font> / <font color=\"blue\">$easting_rx</font> / <font color=\"blue\">$northing_rx</font> kilometers</td></tr>\n";
print "<tr><td align=\"right\"><b>Local Ground Elevation (AMSL)</b></td><td><font color=\"blue\">$tx_elv_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$tx_elv_m</font> meters)</td><td><font color=\"blue\">$rx_elv_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rx_elv_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Antenna Height (Center-of-Radiation)</b></td><td><font color=\"blue\">$tx_ant_ht_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$tx_ant_ht_m</font> meters)</td><td><font color=\"blue\">$rx_ant_ht_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rx_ant_ht_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Overall Antenna Height (AMSL)</b></td><td><font color=\"blue\">$tx_ant_ht_ov_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$tx_ant_ht_ov_m</font> meters)</td><td><font color=\"blue\">$rx_ant_ht_ov_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rx_ant_ht_ov_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b><a href=\"https://en.wikipedia.org/wiki/True_north\">True North</a> Azimuth</b></td><td><font color=\"blue\">$AZSP</font>&deg; to RX</td><td><font color=\"blue\">$AZLP</font>&deg; to TX</td></tr>\n";
print "<tr><td align=\"right\"><b><a href=\"https://en.wikipedia.org/wiki/North_magnetic_pole\">Magnetic North</a> Azimuth</b></td><td><font color=\"blue\">$AZSP_MN</font>&deg; to RX</td><td><font color=\"blue\">$AZLP_MN</font>&deg; to TX</td></tr>\n";
print "<tr><td align=\"right\"><b><a href=\"https://en.wikipedia.org/wiki/Magnetic_declination\">Magnetic Declination</a></b></td><td><font color=\"blue\">$magdec_tx</font>&deg; $magdir_tx</td><td><font color=\"blue\">$magdec_rx</font>&deg; $magdir_rx</td></tr>\n";
print "<tr><td align=\"right\"><b>Transmission Line Type</b></td><td><font color=\"blue\">$tx_cab_desc1</font></td><td><font color=\"blue\">$rx_cab_desc1</font></td></tr>\n";
print "<tr><td align=\"right\"><b>Transmission Line Length</b></td><td><font color=\"blue\">$tx_length_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$tx_length_m</font> meters)</td><td><font color=\"blue\">$rx_length_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rx_length_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Transmission Line Loss Specification</b></td><td><font color=\"blue\">$tx_loss_per_100f</font> dB/100 feet&nbsp;&nbsp;(<font color=\"blue\">$tx_loss_per_100m</font> dB/100 meters)</td><td><font color=\"blue\">$rx_loss_per_100f</font> dB/100 feet&nbsp;&nbsp;(<font color=\"blue\">$rx_loss_per_100m</font> dB/100 meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Transmission Line Loss Specification</b></td><td><font color=\"blue\">$tx_loss_per_foot</font> dB/foot&nbsp;&nbsp;(<font color=\"blue\">$tx_loss_per_meter</font> dB/meter)</td><td><font color=\"blue\">$rx_loss_per_foot</font> dB/foot&nbsp;&nbsp;(<font color=\"blue\">$rx_loss_per_meter</font> dB/meter)</td></tr>\n";
print "<tr><td align=\"right\"><b>Calculated Transmission Line Loss</b></td><td><font color=\"blue\">$tx_cab_loss</font> dB</td><td><font color=\"blue\">$rx_cab_loss</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Transmission Line Efficiency</b></td><td><font color=\"$tx_eff_color\">$tx_eff</font>%&nbsp;&nbsp;($tx_eff_message)</td><td><font color=\"$rx_eff_color\">$rx_eff</font>%&nbsp;&nbsp;($rx_eff_message)</td></tr>\n";
print "<tr><td align=\"right\"><b>Transmission Line Miscellaneous Loss</b></td><td><font color=\"blue\">$tx_misc_cab_loss</font> dB</td><td><font color=\"blue\">$rx_misc_cab_loss</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Total Transmission Line Loss</b></td><td><font color=\"blue\">$tx_total_cable_loss</font> dB</td><td><font color=\"blue\">$rx_total_cable_loss</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Miscellaneous Gain</b></td><td><font color=\"blue\">$tx_misc_gain</font> dB</td><td><font color=\"blue\">$rx_misc_gain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Antenna Model / Notes</b></td><td><font color=\"blue\">$h_tx_ant_notes</font></td><td><font color=\"blue\">$h_rx_ant_notes</font></td></tr>\n";
print "<tr><td align=\"right\"><b>Antenna Gain</b></td><td><font color=\"blue\">$tx_ant_gain_dbi</font> dBi&nbsp;&nbsp;(<font color=\"blue\">$tx_ant_gain_dbd</font> dBd)<br>Radome Loss: <font color=\"blue\">$tx_ant_gain_radome</font> dB</td><td><font color=\"blue\">$rx_ant_gain_dbi</font> dBi&nbsp;&nbsp;(<font color=\"blue\">$rx_ant_gain_dbd</font> dBd)<br>Radome Loss: <font color=\"blue\">$rx_ant_gain_radome</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Antenna Mechanical Tilt</b></td><td><font color=\"blue\">$tilt_tr</font>&deg;</td><td><font color=\"blue\">$tilt_rt</font>&deg;</td></tr>\n";
print "<tr><td align=\"right\"><b>Antenna (Parabolic) 3 dB Beamwidth</b></td><td><font color=\"blue\">$tx_ant_bw</font>&deg;</td><td><font color=\"blue\">$rx_ant_bw</font>&deg;</td></tr>\n";
print "<tr><td align=\"right\"><b>Pointing Loss (0.5&deg; / 1.0&deg; Sway)</b></td><td><font color=\"blue\">$sway05_tx_s</font> dB / <font color=\"blue\">$sway10_tx_s</font> dB</td><td><font color=\"blue\">$sway05_rx_s</font> dB / <font color=\"blue\">$sway10_rx_s</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Antenna Coverage 3 dB Radius</b></td><td>Inner: <font color=\"blue\">$inner_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$inner_km</font> km)<br>Outer: <font color=\"blue\">$outer_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$outer_km</font> km)</td><td></td></tr>\n";
print "<tr><td align=\"right\"><b>Highest Transmitted Frequency</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$frq_ghz</font> GHz&nbsp;&nbsp;(<font color=\"blue\">$frq_mhz</font> MHz)</td></tr>\n";
print "<tr><td align=\"right\"><b>RF Power Output - dBx</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$pwr_out_dbm</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$pwr_out_dbw</font> dBW)&nbsp;&nbsp;(<font color=\"blue\">$pwr_out_dbk</font> dBk)</td></tr>\n";
print "<tr><td align=\"right\"><b>RF Power Output - Watts</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$pwr_out_mw</font> mW&nbsp;&nbsp;(<font color=\"blue\">$pwr_out_w</font> W)&nbsp;&nbsp;(<font color=\"blue\">$pwr_out_kw</font> kW)</td></tr>\n";
print "<tr><td align=\"right\"><b>Wavelength</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$wav_in</font> inches&nbsp;&nbsp;(<font color=\"blue\">$wav_cm</font> cm)&nbsp;&nbsp;(<font color=\"blue\">$wav_ft</font> feet)&nbsp;&nbsp;(<font color=\"blue\">$wav_m</font> m)</td></tr>\n";
print "<tr><td align=\"right\"><b>Effective Isotropic Radiated Power - dBx</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$eirp</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$eirp_dbw</font> dBW)&nbsp;&nbsp;(<font color=\"blue\">$eirp_dbk</font> dBk)</td></tr>\n";
print "<tr><td align=\"right\"><b>Effective Isotropic Radiated Power - Watts</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$eirp_mw</font> mW&nbsp;&nbsp;(<font color=\"blue\">$eirp_w</font> W)&nbsp;&nbsp;(<font color=\"blue\">$eirp_kw</font> kW)</td></tr>\n";
print "</table><br><br>\n";

print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"70%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"5\"><b>Transmitter Site RF Safety</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>General</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Occupational</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Maximum Permissible Exposure</b></td><td><font color=\"blue\">$std1</font> mW/cm<sup>2</sup></td><td><font color=\"blue\">$std2</font> mW/cm<sup>2</sup></td></tr>\n";
print "<tr><td align=\"right\"><b>Distance to RF Safety Compliance</b></td><td><font color=\"blue\">$dx1_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$dx1_m</font> meters)</td><td><font color=\"blue\">$dx2_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$dx2_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\">(<a href=\"https://transition.fcc.gov/Bureaus/Engineering_Technology/Documents/bulletins/oet65/oet65.pdf\" target=\"_blank\">FCC OET Bulletin 65</a>)&nbsp;&nbsp;<b>Estimated RF Power Density</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$rf_safe_pwrdens</font> mW/cm<sup>2</sup>&nbsp;&nbsp;&nbsp;&nbsp;(Directly Below the Radiating Antenna)</td></tr>\n";
print "<tr><td align=\"right\"><b>Total RF Input Power to the Antenna</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$tx_ant_input</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$tx_ant_input_mw</font> mW)</td></tr>\n";
print "<tr><td align=\"right\">(<a href=\"https://www.ecfr.gov/current/title-47/chapter-I/subchapter-A/part-15/subpart-C/subject-group-ECFR2f2e5828339709e/section-15.247\">FCC Part 15.247</a>)&nbsp;&nbsp;<b>Allowed RF Input Power to Antenna</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$max_ant_pwr</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$max_ant_pwr_mw</font> mW)</td></tr>\n";
print "<tr><td align=\"right\">(<a href=\"https://www.ecfr.gov/current/title-47/chapter-I/subchapter-C/part-74/subpart-F/section-74.644\">FCC Part 74.644</a>)&nbsp;&nbsp;<b>Maximum Allowable EIRP</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$fcc_eirp_dbm</font> dBm&nbsp;&nbsp;$fcc_check</td></tr>\n";
print "</table><br><br>\n";

print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"70%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"5\"><b>Terrain &amp; Atmospheric Conditions</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\" colspan=\"3\"><b><i>Specifications</i></b></td></tr>\n";

if ($check3 eq "no") {
  print "<tr><td align=\"right\"><b>Effective Earth Radius (K-Factor)</b></td><td colspan=\"2\"><font color=\"blue\">$k_str</font>&nbsp;&nbsp;(<font color=\"blue\">$k_dec</font> - $k_val)</td></tr>\n";
}

if ($check3 eq "yes") {
  print "<tr><td align=\"right\"><b>Effective Earth Radius (K-Factor)</b></td><td colspan=\"2\"><font color=\"blue\">$k_str</font>&nbsp;&nbsp;($k_val)&nbsp;&nbsp;&nbsp;&nbsp;(Local Elevation: <font color=\"blue\">$k_ht_ft</font> feet / <font color=\"blue\">$k_ht_m</font> m)</td></tr>\n";
}

print "<tr><td align=\"right\"><b>Grazing Angle</b></td><td colspan=\"2\"><font color=\"blue\">$graze_dg</font>&deg;&nbsp;&nbsp;(<font color=\"blue\">$graze_mr</font> milliradians)</td></tr>\n";
print "<tr><td align=\"right\"><b>Terrain Roughness</b></td><td colspan=\"2\">Supplied: <font color=\"blue\">$rough_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rough_m</font> meters)<br>Calculated: <font color=\"blue\">$rough_calc_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rough_calc_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Average Annual Temperature</b></td><td colspan=\"2\"><font color=\"blue\">$temp_f</font>&deg; F&nbsp;&nbsp;(<font color=\"blue\">$temp_c</font>&deg; C)</td></tr>\n";
print "<tr><td align=\"right\"><b>Atmospheric Pressure</b></td><td colspan=\"2\"><font color=\"blue\">$atmos_p</font> millibars&nbsp;&nbsp;(Sea Level Corrected)</td></tr>\n";
print "<tr><td align=\"right\"><b>Saturation Vapor Pressure</b></td><td colspan=\"2\"><font color=\"blue\">$es</font> millibars</td></tr>\n";
print "<tr><td align=\"right\"><b>Partial Vapor Pressure</b></td><td colspan=\"2\"><font color=\"blue\">$vapor_p</font> millibars</td></tr>\n";
print "<tr><td align=\"right\"><b>Ground Dielectric Constant</b></td><td colspan=\"2\"><font color=\"blue\">$diecon</font>&nbsp;&nbsp;($diecon_desc)</td></tr>\n";
printf "<tr><td align=\"right\"><b>Ground Conductivity</b></td><td colspan=\"2\"><font color=\"blue\">%.3f</font> Siemens/meter</td></tr>\n", $earcon;
print "<tr><td align=\"right\"><b>Vigants-Barnett Climate Factor</b></td><td colspan=\"2\">Supplied: <font color=\"blue\">$cli_vig</font>&nbsp;&nbsp;($vig_val)<br>Calculated: <font color=\"blue\">$cli_vig_calc</font></td></tr>\n";
print "<tr><td align=\"right\"><b>Longley-Rice Climate Type</b></td><td colspan=\"2\"><font color=\"blue\">$climate</font></td></tr>\n";
print "<tr><td align=\"right\"><b>Crane Rain Region</b></td><td colspan=\"2\"><font color=\"blue\">$region</font></td></tr>\n";
print "<tr><td align=\"right\"><b>Local Area Humidity Type</b></td><td colspan=\"2\"><font color=\"blue\">$rough_hum</font></td></tr>\n";
print "<tr><td align=\"right\"><b>Index of Surface Refraction</b></td><td colspan=\"2\"><font color=\"blue\">$nunits</font> N-units (parts per million)</td></tr>\n";
print "<tr><td align=\"right\"><b>Antenna Polarization</b></td><td colspan=\"2\"><font color=\"blue\">$polar</font></td></tr>\n";
print "<tr><td align=\"right\"><b>Longley-Rice Situation Variability</b></td><td colspan=\"2\"><font color=\"blue\">$sit</font>% Confidence</td></tr>\n";
print "<tr><td align=\"right\"><b>Longley-Rice Time Variability</b></td><td colspan=\"2\"><font color=\"blue\">$time</font>% Reliability</td></tr>\n";
print "</table><br><br>\n";

print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"70%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"5\"><b>Terrain Plotting Parameters</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>$tx_name&nbsp;&nbsp;(TX)</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>$rx_name&nbsp;&nbsp;(RX)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Region for Terrain Plotting</b></td><td><font color=\"blue\">$h_city_tx</font>, <font color=\"blue\">$h_state_tx</font><br>(<font color=\"blue\">$h_country_tx</font>)</td><td><font color=\"blue\">$h_city_rx</font>, <font color=\"blue\">$h_state_rx</font><br>(<font color=\"blue\">$h_country_rx</font>)</td></tr>\n";
print "<tr><td align=\"right\"><b>Distance to the Radio Horizon</b></td><td><font color=\"blue\">$tx_rad_hor_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$tx_rad_hor_km</font> km)</td><td><font color=\"blue\">$rx_rad_hor_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$rx_rad_hor_km</font> km)</tr>\n";
print "<tr><td align=\"right\"><b>Path Minimum Elevation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$min_elev_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$min_elev_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Path Average Elevation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$avg_ht_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$avg_ht_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Path Maximum Elevation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$max_elev_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$max_elev_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Earth Bulge at Path Midpoint</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$bulge_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$bulge_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Maximum Fresnel Zone Radius</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$max_fres_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$max_fres_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Additional Ground Clutter</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$gc_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$gc_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Ideal Distance With These Antenna Heights</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$distance_max_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$distance_max_km</font> km)</td></tr>\n";
print "<tr><td align=\"right\"><b>Total Path Distance</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$dist_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$dist_km</font> km)</td></tr>\n";

if ($do_template eq "yes") {
  print "<tr><td align=\"right\" bgcolor=\"#7EBDE5\"><b><i>Additional Land Clutter Height Template</i></b></td><td colspan=\"2\" bgcolor=\"#7EBDE5\"></td></tr>\n";
  print "<tr><td align=\"right\"><b>Open Water</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_water_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_water_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Perennial Ice/Snow</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_ice_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_ice_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Developed, Low Intensity</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_devlow_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_devlow_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Developed, Medium Intensity</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_devmed_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_devmed_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Developed, High Intensity</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_devhgh_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_devhgh_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Developed, Open Space</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_devspc_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_devspc_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Barren Land (Rock/Sand/Clay)</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_barrn_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_barrn_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Deciduous Forest</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_dedfor_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_dedfor_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Evergreen Forest</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_evrfor_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_evrfor_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Mixed Forest</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_mxdfor_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_mxdfor_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Grassland/Herbaceous</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_grass_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_grass_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Shrub/Scrub</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_shrub_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_shrub_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Pasture/Hay</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_hay_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_hay_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Cultivated Crops</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_crop_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_crop_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Woody Wetlands</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_wood_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_wood_m</font> meters)</td></tr>\n";
  print "<tr><td align=\"right\"><b>Emergent Herbaceous Wetland</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$ht_hrbwet_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$ht_hrbwet_m</font> meters)</td></tr>\n";
}

print "</table><br><br>\n";

print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"70%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"5\"><b>Free-Space, ITM, Atmospheric, Rain, Misc. Losses</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>$tx_name&nbsp;&nbsp;(TX)</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>$rx_name&nbsp;&nbsp;(RX)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Temperate Climate Foliage Loss</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$foli_ft</font> dB/foot&nbsp;&nbsp;(<font color=\"blue\">$foli_m</font> dB/meter)&nbsp;&nbsp;(Dense, Dry, In-Leaf)</td></tr>\n";
print "<tr><td align=\"right\"><b>Crane Rain Model Attenuation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$crane_rain_att_total</font> dB&nbsp;&nbsp;(<font color=\"blue\">$crane_rain_att_mi</font> dB/mile)&nbsp;&nbsp;(<font color=\"blue\">$crane_rain_att_km</font> dB/km)<br>Rain Rate: <font color=\"blue\">$rate</font> mm/hr</td></tr>\n";
print "<tr><td align=\"right\"><b>NASA Simplified Rain Model Attenuation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$nasa_rain_att_total</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>ITU-R P.838-3 / P.530-19 Rain Attenuation</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$itu_rain_att_total</font> dB&nbsp;&nbsp;(<font color=\"blue\">$itu_gamma_mi</font> dB/mi, <font color=\"blue\">$itu_gamma_km</font> dB/km &bull; d<sub>eff</sub>=<font color=\"blue\">$itu_rain_eff_mi</font> mi)<br>Annual Rain Availability: $itu_rain_avail_html</td></tr>\n";
print "<tr><td align=\"right\"><b><a href=\"$pdfdir/R-REC-P.530-19-2025.pdf\" target=\"_blank\">ITU-R P.530</a> Dual-Polarity Rain XPD</b></td><td align=\"center\" colspan=\"2\">$xpd_html</td></tr>\n";

print "<tr><td align=\"right\"><b>Effective Rain Path Distance</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$rain_eff_mi</font> miles&nbsp;&nbsp;(<font color=\"blue\">$rain_eff_km</font> km)</td></tr>\n";
print "<tr><td align=\"right\"><b>Estimated Attenuation Due to Water Vapor</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$water_att_total</font> dB&nbsp;&nbsp;(<font color=\"blue\">$water_att_mi</font> dB/mile)&nbsp;&nbsp;(<font color=\"blue\">$water_att_km</font> dB/km)<br>Water Vapor Density: <font color=\"blue\">$wvd</font> gm/m<sup>3</sup></td></tr>\n";
print "<tr><td align=\"right\"><b>Estimated Attenuation Due to Oxygen Loss</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$oxy_att_total</font> dB&nbsp;&nbsp;(<font color=\"blue\">$oxy_att_mi</font> dB/mile)&nbsp;&nbsp;(<font color=\"blue\">$oxy_att_km</font> dB/km)</td></tr>\n";
print "<tr><td align=\"right\"><b>Miscellaneous Path Losses</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$tx_misc_loss</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Potential Smooth Earth Diffraction Loss</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$diff_loss</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>ITU-R P.526-15 Terrain Diffraction (SPLAT!)</b></td><td align=\"center\" colspan=\"2\">Delta-Bullington: <font color=\"$p526_terr_color\">$p526_terr_str</font> dB&nbsp;&nbsp;|&nbsp;&nbsp;Knife-Edge: <font color=\"blue\">$p526_terr_ke_str</font> dB&nbsp;&nbsp;|&nbsp;&nbsp;K=&frac23;: <font color=\"blue\">$p526_terr_k23_str</font> dB</td></tr>\n";
if ($has_lidar) {
  print "<tr><td align=\"right\"><b>ITU-R P.526-15 Structure/Tree Diffraction (LiDAR)</b></td><td align=\"center\" colspan=\"2\">Delta-Bullington: <font color=\"$p526_lidar_color\">$p526_lidar_str</font> dB&nbsp;&nbsp;|&nbsp;&nbsp;Knife-Edge: <font color=\"blue\">$p526_lidar_ke_str</font> dB&nbsp;&nbsp;|&nbsp;&nbsp;K=&frac23;: <font color=\"blue\">$p526_lidar_k23_str</font> dB</td></tr>\n";
}

print "<tr><td align=\"right\"><b>Potential Depth of Fade</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$fade_depth</font> dB&nbsp;&nbsp;$Arx_mess</td></tr>\n";
print "<tr><td align=\"right\"><b>Potential Additional Land Cover Loss</b></td><td><font color=\"blue\">$tx_land_loss</font> dB</td><td><font color=\"blue\">$rx_land_loss</font> dB</td></tr>\n";
print "<tr><td align=\"right\" bgcolor=\"#7EBDE5\"><b><i>Ideal vs. Realistic Expectations</i></b></td><td align=\"center\" bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td><td align=\"center\" bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Friis Free-Space Path Loss</b></td><td><font color=\"blue\">$fs</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$fs_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>ITWOMv3 Primary Path Loss</b></td><td><font color=\"blue\">$itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$itm_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>ITWOMv3 Diversity Path Loss</b></td><td><font color=\"blue\">$div_itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$div_itm_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Total Atmospheric + Rain Path Losses</b></td><td><font color=\"blue\">$atmos_norain</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$atmos_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Free-Space + Atmospheric + Misc. Losses</b></td><td><font color=\"blue\">$fs_pl</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$fs_pl_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>(Primary Path)&nbsp;&nbsp;ITWOMv3 + Atmospheric + Misc. Losses</b></td><td><font color=\"blue\">$itm_pl</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$itm_pl_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>(Diversity Path)&nbsp;&nbsp;ITWOMv3 + Atmospheric + Misc. Losses</b></td><td><font color=\"blue\">$div_itm_pl</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$div_itm_pl_rain</font> dB</td></tr>\n";
print "</table><br><br>\n";

print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"70%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"5\"><b>Calculated Fade Margins</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>$tx_name&nbsp;&nbsp;(TX)</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>$rx_name&nbsp;&nbsp;(RX)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Receiver Threshold</b></td><td></td><td><font color=\"blue\">$BER_dbm</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$BER_uvolt</font> &micro;V)&nbsp;&nbsp;&nbsp;&nbsp;($BER_crit)</td></tr>\n";
print "<tr><td align=\"right\"><b>Dispersive Fade Margin</b></td><td>&nbsp;</td><td><font color=\"blue\">$dfm_fs</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>External Interference Fade Margin</b></td><td>&nbsp;</td><td><font color=\"blue\">$eifm_fs</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Adjacent Channel Interference Fade Margin</b></td><td>&nbsp;</td><td><font color=\"blue\">$aifm_fs</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Minimum Composite Fade Margin for This Climate</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$min_fade</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Potential Upfade</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$upfade</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Path Mean Time Delay</b></td><td align=\"center\" colspan=\"2\"><font color=\"blue\">$time_delay</font> nanoseconds</td></tr>\n";
print "<tr><td align=\"right\" bgcolor=\"#7EBDE5\"><b><i>Unfaded Values</i></b></td><td align=\"center\" bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td><td align=\"center\" bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Free-Space Loss Received Signal Level</b></td><td><font color=\"blue\">$rx_pwr</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_pwr_uvolt</font> &micro;V)</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$rx_pwr_rain</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_pwr_rain_uvolt</font> &micro;V)</td></tr>\n";
print "<tr><td align=\"right\"><b>Free-Space Thermal Fade Margin</b></td><td><font color=\"$tfm_color\">$tfm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$tfm_color_rain\">$tfm_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>ITWOMv3 Loss Received Signal Level</b></td><td><font color=\"blue\">$rx_pwr_itm</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_pwr_itm_uvolt</font> &micro;V)</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$rx_pwr_itm_rain</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_pwr_itm_rain_uvolt</font> &micro;V)</td></tr>\n";
print "<tr><td align=\"right\"><b>ITWOMv3 Thermal Fade Margin</b></td><td><font color=\"$tfm_itm_color\">$tfm_itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$tfm_itm_color_rain\">$tfm_itm_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Space Diversity ITWOMv3 Received Signal Level</b></td><td><font color=\"blue\">$rx_div_pwr_itm</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_div_pwr_itm_uvolt</font> &micro;V)</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$rx_div_pwr_itm_rain</font> dBm&nbsp;&nbsp;(<font color=\"blue\">$rx_div_pwr_itm_rain_uvolt</font> &micro;V)</td></tr>\n";
print "<tr><td align=\"right\"><b>Space Diversity ITWOMv3 Thermal Fade Margin</b></td><td><font color=\"$div_tfm_color\">$div_tfm_itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$div_tfm_color_rain\">$div_tfm_itm_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Free-Space Loss Composite Fade Margin</b></td><td><font color=\"$cmp_fs_color\">$cmp_fs</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$cmp_fs_rain_color\">$cmp_fs_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Non-Diverstiy ITWOMv3 Loss Composite Fade Margin</b></td><td><font color=\"$cmp_itm_color\">$cmp_itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$cmp_itm_rain_color\">$cmp_itm_rain</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Space Diversity ITWOMv3 Loss Composite Fade Margin</b></td><td><font color=\"$cmp_div_itm_color\">$cmp_div_itm</font> dB</td><td bgcolor=\"#BBCCBB\"><font color=\"$cmp_div_itm_rain_color\">$cmp_div_itm_rain</font> dB</td></tr>\n";
print "</table><br><br>\n";

print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"70%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"2\"><font size=\"5\"><b>Vertical Space Diversity Antenna Parameters</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>$rx_name&nbsp;&nbsp;(RX-DIV)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Local Ground Elevation (AMSL)</b></td><td><font color=\"blue\">$rx_elv_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$rx_elv_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>User Supplied Spacing for Diversity Antenna</b></td><td><font color=\"blue\">$div_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$div_m</font> meters)&nbsp;&nbsp;&nbsp;&nbsp;$div_ft_check</td></tr>\n";
print "<tr><td align=\"right\"><b>Adjusted Spacing for Diversity Antenna</b></td><td><font color=\"blue\">$div_calc_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$div_calc_m</font> meters)&nbsp;&nbsp;&nbsp;&nbsp;(Odd Multiple 1/2&lambda;)</td></tr>\n";
print "<tr><td align=\"right\"><b>Calculated Ideal Spacing for Diversity Antenna</b></td><td><font color=\"blue\">$div_space_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$div_space_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Diversity Antenna Height (AGL)</b></td><td><font color=\"blue\">$div_ant_ht_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$div_ant_ht_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Overall Diversity Receiver Antenna Height (AMSL)</b></td><td><font color=\"blue\">$div_rx_ant_ht_ov_ft</font> feet&nbsp;&nbsp;(<font color=\"blue\">$div_rx_ant_ht_ov_m</font> meters)</td></tr>\n";
print "<tr><td align=\"right\"><b>Diversity Antenna Gain</b></td><td><font color=\"blue\">$div_ant_dbi</font> dBi&nbsp;&nbsp;(<font color=\"blue\">$div_ant_dbd</font> dBd)&nbsp;&nbsp;$div_gain_check<br>Radome Loss: <font color=\"blue\">$rx_div_ant_gain_radome</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>Diversity Antenna Mechanical Tilt</b></td><td><font color=\"blue\">$tilt_rtd</font>&deg; to TX</td></tr>\n";
print "</table><br><br>\n";

print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"70%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"4\"><font size=\"5\"><b>Target Outage Objectives &amp; Probabilities</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>Specifications</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Outage Objective</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Reliability</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Required Composite Fade Margin</b></td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Bell System Short-Haul</b></td><td><font color=\"blue\">$obj_nodiv_fs</font> SES/year</td><td><font color=\"blue\">$obj_nodiv_fs_per</font>%</td><td><font color=\"blue\">$obj_nodiv_fs_cfm</font> dB</td></tr>\n";   
print "<tr><td align=\"right\"><b>One-Way Bell System Long-Haul</b></td><td><font color=\"blue\">$obj1_nodiv_fs</font> SES/year</td><td><font color=\"blue\">$obj1_nodiv_fs_per</font>%</td><td><font color=\"blue\">$obj1_nodiv_fs_cfm</font> dB</td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way ITU-R High-Grade</b></td><td><font color=\"blue\">$obj2_nodiv_fs</font> SES/year</td><td><font color=\"blue\">$obj2_nodiv_fs_per</font>%</td><td><font color=\"blue\">$obj2_nodiv_fs_cfm</font> dB</td></tr>\n";
print "<tr><td align=\"right\" bgcolor=\"#BBCCBB\"><b>Two-Way Bell System Short-Haul</b></td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj_nodiv_fs_two</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj_nodiv_fs_per_two</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj_nodiv_fs_cfm_two</font> dB</td></tr>\n";
print "<tr><td align=\"right\" bgcolor=\"#BBCCBB\"><b>Two-Way Bell System Long-Haul</b></td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj1_nodiv_fs_two</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj1_nodiv_fs_per_two</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj1_nodiv_fs_cfm_two</font> dB</td></tr>\n";
print "<tr><td align=\"right\" bgcolor=\"#BBCCBB\"><b>Two-Way ITU-R High-Grade</b></td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj2_nodiv_fs_two</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj2_nodiv_fs_per_two</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$obj2_nodiv_fs_cfm_two</font> dB</td></tr>\n";
print "</table><br><br>\n";

# AAA
print "<table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"70%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"3\"><font size=\"5\"><b>Calculated Outage Objectives &amp; Probabilities</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>Without Spaced Vertical Antenna Diversity (Vigants/Free-Space)</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Multipath Probability of Outage</b></td><td><font color=\"blue\">$SES_nodiv_fs_yr</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_nodiv_fs_yr_rain</font> SES/year</td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Multipath Reliability</b></td><td><font color=\"blue\">$SES_nodiv_fs_per</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_nodiv_fs_per_rain</font>%</td></tr>\n";
print "<tr><td align=\"right\"><b>Annual Multipath Severely Errored Seconds</b></td><td><font color=\"blue\">$worst_nodiv_fs_yr</font>&nbsp;&nbsp;$worst_nodiv_fs_yr_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_nodiv_fs_yr_rain</font>&nbsp;&nbsp;$worst_nodiv_fs_yr_val_rain</td></tr>\n";
print "<tr><td align=\"right\"><b>Annual Amplitude Dispersion Fading Outage</b></td><td><font color=\"blue\">$worst_amp_fade_fs</font> $worst_amp_fade_fs_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_amp_fade_fs_rain</font> $worst_amp_fade_fs_rain_val</td></tr>\n";

# BBB
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>Without Spaced Vertical Antenna Diversity (Vigants/ITWOMv3)</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Multipath Probability of Outage</b></td><td><font color=\"blue\">$SES_nodiv_itm_yr</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_nodiv_itm_yr_rain</font> SES/year</td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Multipath Reliability</b></td><td><font color=\"blue\">$SES_nodiv_itm_per</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_nodiv_itm_per_rain</font>%</td></tr>\n";
print "<tr><td align=\"right\"><b>Annual Multipath Severely Errored Seconds</b></td><td><font color=\"blue\">$worst_nodiv_itm_yr</font>&nbsp;&nbsp;$worst_nodiv_itm_yr_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_nodiv_itm_yr_rain</font>&nbsp;&nbsp;$worst_nodiv_itm_yr_val_rain</td></tr>\n";
print "<tr><td align=\"right\"><b>Annual Amplitude Dispersion Fading Outage</b></td><td><font color=\"blue\">$worst_amp_fade</font> $worst_amp_fade_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_amp_fade_rain</font> $worst_amp_fade_rain_val</td></tr>\n";

# DDD
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>With Spaced Vertical Antenna Diversity (Vigants/ITWOMv3)</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Space Diversity Improvement Factor</b></td><td><font color=\"$Isd_color\">$Isd_itm</font>&nbsp;&nbsp;(<font color=\"blue\">$Isd_itm_db</font> dB)&nbsp;&nbsp;$Isd_message_itm</td><td bgcolor=\"#BBCCBB\"><font color=\"$Isd_color_rain\">$Isd_itm_rain</font>&nbsp;&nbsp;(<font color=\"blue\">$Isd_itm_db_rain</font> dB)&nbsp;&nbsp;$Isd_message_itm_rain</td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Multipath Probability of Outage</b></td><td><font color=\"blue\">$SES_div_itm_yr</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_div_itm_yr_rain</font> SES/year</td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Multipath Reliability</b></td><td><font color=\"blue\">$SES_div_itm_per</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_div_itm_per_rain</font>%</td></tr>\n";
print "<tr><td align=\"right\"><b>Annual Multipath Severely Errored Seconds</b></td><td><font color=\"blue\">$worst_div_itm_yr</font>&nbsp;&nbsp;$worst_div_itm_yr_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_div_itm_yr_rain</font>&nbsp;&nbsp;$worst_div_itm_yr_val_rain</td></tr>\n";

# EEE
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>With Frequency Diversity (Vigants/ITWOMv3)</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Diversity Frequency</b></td><td colspan=\"2\"><font color=\"blue\">$frq_ghz_div</font> GHz&nbsp;&nbsp;&nbsp;&nbsp;(&Delta;F: <font color=\"blue\">$df_mhz</font> MHz)</td></tr>\n";
print "<tr><td align=\"right\"><b>Frequency Diversity Improvement Factor</b></td><td><font color=\"$Ifd_color\">$Ifd_itm</font>&nbsp;&nbsp;&nbsp;&nbsp;$Ifd_message_itm</td><td bgcolor=\"#BBCCBB\"><font color=\"$Ifd_color_rain\">$Ifd_itm_rain</font>&nbsp;&nbsp;&nbsp;&nbsp;$Ifd_message_itm_rain</td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Multipath Probability of Outage</b></td><td><font color=\"blue\">$SES_frq_div_yr_itm</font> SES/year</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_frq_div_yr_itm_rain</font> SES/year</td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Multipath Reliability</b></td><td><font color=\"blue\">$SES_frq_div_itm_per</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$SES_frq_div_itm_per_rain</font>%</td></tr>\n";
print "<tr><td align=\"right\"><b>Annual Multipath Severely Errored Seconds</b></td><td><font color=\"blue\">$worst_frq_div_mo_itm</font>&nbsp;&nbsp;$worst_frq_div_mo_itm_val</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$worst_frq_div_mo_itm_rain</font>&nbsp;&nbsp;$worst_frq_div_mo_itm_val_rain</td></tr>\n";

# FFF
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>With Hybrid Diversity (Vigants/ITWOMv3)</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Hybrid (Space + Frequency) Diversity Improvement Factor</b></td><td><font color=\"$Ihd_color\">$Ihd_itm</font>&nbsp;&nbsp;&nbsp;&nbsp;$Ihd_message</td><td bgcolor=\"#BBCCBB\">&nbsp;</td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Multipath Probability of Outage</b></td><td><font color=\"blue\">$SES_hyb_div_yr_itm</font> SES/year</td><td bgcolor=\"#BBCCBB\">&nbsp;</td></tr>\n";
print "<tr><td align=\"right\"><b>One-Way Multipath Reliability</b></td><td><font color=\"blue\">$SES_hyb_div_itm_per</font>%</td><td bgcolor=\"#BBCCBB\">&nbsp;</td></tr>\n";
print "<tr><td align=\"right\"><b>Annual Multipath Severely Errored Seconds</b></td><td><font color=\"blue\">$worst_hyb_div_yr_itm</font>&nbsp;&nbsp;$worst_hyb_div_yr_itm_val</td><td bgcolor=\"#BBCCBB\">&nbsp;</td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><b><i>$p530_method</i></b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Without Rain Loss</b></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>With Rain Loss (Crane)</b></td></tr>\n";
print "<tr><td align=\"right\"><b>Geoclimatic Factor (K)</b></td><td colspan=\"2\"><font color=\"blue\">$p530_K_str</font>&nbsp;&nbsp;($p530_geom_note)</td></tr>\n";
print "<tr><td align=\"right\"><b>Fade Occurrence Factor (p<sub>0</sub>)</b></td><td colspan=\"2\"><font color=\"blue\">$p530_p0_str</font>%</td></tr>\n";
print "<tr><td align=\"right\"><b>Worst-Month Multipath Availability</b></td><td><font color=\"blue\">$p530_wm_rel_s</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$p530_wm_rel_rs</font>%</td></tr>\n";
print "<tr><td align=\"right\"><b>Annual Multipath Availability (&Delta;G = $p530_dG_str dB)</b></td><td><font color=\"blue\">$p530_ann_rel_s</font>%</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$p530_ann_rel_rs</font>%</td></tr>\n";
print "<tr><td align=\"right\"><b>Annual Multipath Outage</b></td><td><font color=\"blue\">$p530_ann_s_str</font> s/yr (<font color=\"blue\">$p530_dur</font> $p530_dur_unit)</td><td bgcolor=\"#BBCCBB\"><font color=\"blue\">$p530_ann_rs_str</font> s/yr (<font color=\"blue\">$p530_dur_rain</font> $p530_dur_unit_rain)</td></tr>\n";
print "</table><br><br>\n";

# CCC
#print "\n<font color=\"maroon\"><b>&nbsp;&nbsp;&nbsp;&nbsp;<i>WITH</i> Spaced Vertical Antenna Diversity (Free-Space)</b></font>\n\n";
#print "<b>               Space Diversity Improvement Factor :</b> <font color=\"blue\">$Isd</font>  ($Isd_message)\n";
#print "<b>          One-Way Multipath Probability of Outage :</b> <font color=\"blue\">$SES_div_fs_yr</font> SES/year  (<font color=\"blue\">$SES_div_fs_per</font>%)\n";
#print "<b>        Annual Multipath Severely Errored Seconds :</b> <font color=\"blue\">$worst_div_fs_yr</font> $worst_div_fs_yr_val\n";

print "<table border=\"2\" cellpadding=\"8\"><tr><td colspan=\"10\" bgcolor=\"#7EBDE5\" align=\"center\"><font size=\"5\"><b>SPLAT! Coverage Reports</b></font></td></tr></table>\n";
print "<br><b>General Coverage Topographical Map<br>$h_country_tx ($h_city_tx, $h_state_tx)</b><br><a href=\"tmp/$mon-$mday/$RAN/TopoMap.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/TopoMap.png\" height=\"480\" width=\"640\"></a>\n";

if (-f "HAATMap_tx.png") {
  print "<br><br><b>$tx_name HAAT &amp; Azimuth Topographical Map</b><br><a href=\"tmp/$mon-$mday/$RAN/HAATMap_tx.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/HAATMap_tx.png\" height=\"480\" width=\"640\"></a>\n";
}
if (-f "HAATMap_rx.png") {
  print "<br><br><b>$rx_name HAAT &amp; Azimuth Topographical Map</b><br><a href=\"tmp/$mon-$mday/$RAN/HAATMap_rx.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/HAATMap_rx.png\" height=\"480\" width=\"640\"></a>\n";
}

if ($do_div eq "no") {
  print "<br><br><b>Approximate Line-of-Sight Radio Coverage with a <font color=\"blue\">$tx_ant_ht_ft</font> ft Receive Antenna Height<br><font color=\"#00FF00\">$tx_name</font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#00FFFF\">$rx_name </font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#FFFF00\">$tx_name+$rx_name</font></b><br><a href=\"tmp/$mon-$mday/$RAN/LOSMap.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/LOSMap.png\" height=\"480\" width=\"640\"></a>\n";
}
elsif ($do_div eq "yes") {
  print "<br><br><b>Approximate Line-of-Sight Radio Coverage with a <font color=\"blue\">$tx_ant_ht_ft</font> ft Receive Antenna Height<br><font color=\"#00FF00\">$tx_name</font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#00FFFF\">$rx_name </font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#FFFF00\">$tx_name+$rx_name</font></b><br><a href=\"tmp/$mon-$mday/$RAN/LOSMap.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/LOSMap.png\" height=\"480\" width=\"640\"></a>\n";
  print "<br><br><b>Approximate Line-of-Sight Radio Coverage with a <font color=\"blue\">$tx_ant_ht_ft</font> ft Receive Antenna Height<br><font color=\"#00FF00\">$tx_name</font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#00FFFF\">$rx_div_name </font>&nbsp;&nbsp;&nbsp;&nbsp;<font color=\"#FFFF00\">$tx_name+$rx_div_name</font></b><br><a href=\"tmp/$mon-$mday/$RAN/LOSMap-div.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/LOSMap-div.png\" height=\"480\" width=\"640\"></a>\n";
}

print "<br><br><b>Approximate Omnidirectional ITWOM Path Loss Coverage at $tx_name</b><br><a href=\"tmp/$mon-$mday/$RAN/LossMap1.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/LossMap1.png\" height=\"480\" width=\"640\"></a>\n";

if ($do_div eq "no") {
  print "<br><br><b>Approximate Omnidirectional ITWOM Path Loss Coverage at $rx_name</b><br><a href=\"tmp/$mon-$mday/$RAN/LossMap2.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/LossMap2.png\" height=\"480\" width=\"640\"></a>\n";
}
elsif ($do_div eq "yes") {
  print "<br><br><b>Approximate Omnidirectional ITWOM Path Loss Coverage at $rx_name</b><br><a href=\"tmp/$mon-$mday/$RAN/LossMap2.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/LossMap2.png\" height=\"480\" width=\"640\"></a>\n";
  print "<br><br><b>Approximate Omnidirectional ITWOM Path Loss Coverage at $rx_div_name</b><br><a href=\"tmp/$mon-$mday/$RAN/LossMap-div.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/LossMap-div.png\" height=\"480\" width=\"640\"></a>\n";
}

if (-f "DirMap.png") {
  print "<br><br><b>Approximate Directional ITWOM Received Power Coverage at $tx_name</b><br><a href=\"tmp/$mon-$mday/$RAN/DirMap.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/DirMap.png\" height=\"480\" width=\"640\"></a>\n";
}

if (-f "DirMapRx.png") {
  print "<br><br><b>Approximate Directional ITWOM Received Power Coverage at $rx_name</b><br><a href=\"tmp/$mon-$mday/$RAN/DirMapRx.png\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/DirMapRx.png\" height=\"480\" width=\"640\"></a>\n";
}

## Report Table
#
print "<br><br><table border=\"1\" cellspacing=\"0\" cellpadding=\"8\" width=\"70%\">\n";
print "<tr><td align=\"center\" bgcolor=\"#3498DB\" colspan=\"2\"><font size=\"5\"><b>Final Reports</b></font></td></tr>\n";
print "<tr><td bgcolor=\"#7EBDE5\"><i><b>Report Name</b></i></td>\n";
print "<td bgcolor=\"#7EBDE5\"><b>Link</b></td></tr>\n";

if (-f "$outpdf") {
  print "<tr><td align=\"right\"><b>Microwave Radio Path Analysis</b></td><td><a href=\"tmp/$mon-$mday/$RAN/$outpdf\" target=\"_blank\"><b>Download PDF</b></a></td></tr>\n";
}

if (-f "TopoMap_viewer.html") {
  print "<tr><td align=\"right\"><b>Interactive Path Topographical Map (Satellite / Topo)</b></td><td><a href=\"tmp/$mon-$mday/$RAN/TopoMap_viewer.html\" target=\"_blank\" rel=\"noopener\"><b>Open TopoMap Viewer</b></a></td></tr>\n";
}

if (-f "DirMap_viewer.html") {
  print "<tr><td align=\"right\"><b>Interactive Directional Rx Power Map (Satellite / Topo)</b></td><td><a href=\"tmp/$mon-$mday/$RAN/DirMap_viewer.html\" target=\"_blank\" rel=\"noopener\"><b>Open DirMap Viewer</b></a></td></tr>\n";
}

## Create 3D Microwave Radio Path Analysis
# 
system(
  "/usr/local/bin/splat_kml_to_3d.py",
  "--tx-name", $tx_name, "--rx-name", $rx_name,
  "--tx-ground", $tx_elv_ft, "--rx-ground", $rx_elv_ft,
  "--tx-agl", $tx_ant_ht_ft, "--rx-agl", $rx_ant_ht_ft,
  "--units", "feet", "-f", $frq_mhz, "-k", $k_dec,
  ($refl_point ne "" ? ("--refl-point", $refl_point) : ()),
  "-o", "$tx_name-to-$rx_name-3D.kml", "$tx_name-to-$rx_name.kml"
);

if (-f "$tx_name-to-$rx_name-3D.kml") {
  print "<tr><td align=\"right\"><b>GBPPR 3D Microwave Radio Path Analysis</b></td><td><a href=\"http://gbppr.ddns.net/view3d.cgi?kml=/cgi-bin/tmp/$mon-$mday/$RAN/$tx_name-to-$rx_name-3D.kml\" target=\"_blank\" rel=\"noopener\"><b>Open Viewer</b></a></td></tr>\n";
}

print "<tr><td align=\"right\"><b>GBPPR 3D Microwave Radio Path Viewer</b></td><td><a href=\"http://gbppr.ddns.net/rf3d.cgi?lat1=$LAT1&lon1=$LON1_geo&h1=$tx_ant_ht_m&name1=$tx_name&lat2=$LAT2&lon2=$LON2_geo&h2=$rx_ant_ht_m&name2=$rx_name&freq=$frq_ghz&k=$k_dec\" rel=\"noopener\" target=\"_blank\"><b>Open Viewer</b></a></td></tr>";

# Call TSV-to-HTML
if (-s "lidar_profile.tsv") {
  tsv_to_html(
      "lidar_profile.tsv",
      "lidar_profile.html",
      "GBPPR LiDAR Microwave Path Survey"
  );
}
if (-f "lidar_profile.html") {
  print "<tr><td align=\"right\"><b>Raw LiDAR Data</b></td><td><a href=\"tmp/$mon-$mday/$RAN/lidar_profile.html\" target=\"_blank\" rel=\"noopener\"><b>HTML</b></a> / <a href=\"tmp/$mon-$mday/$RAN/lidar_profile.tsv\" target=\"_blank\" rel=\"noopener\"><b>TSV</b></td></tr>\n";
}

# Generate Pathloss-style Google Earth 3D Fresnel Curtain + 60%/100% Fresnel Cones KML/KMZ
{
  my $ge_kml = "$tx_name-to-$rx_name-GoogleEarth3D.kml";
  my $ge_kmz = "$tx_name-to-$rx_name-GoogleEarth3D.kmz";
  my @pts;

  if (open(my $pkf, "<", "profile-k.gp")) {
    while (<$pkf>) {
      chomp;
      my ($d1_mi, $elev_ft) = split;
      push @pts, [$d1_mi + 0, $elev_ft + 0] if defined $d1_mi && defined $elev_ft;
    }
    close $pkf;
  }

  if (@pts >= 2 && $dist_mi > 0) {
    my $dms_str = sub {
      my ($deg_val, $pos_hem, $neg_hem, $pad_deg) = @_;
      my $hem = ($deg_val >= 0) ? $pos_hem : $neg_hem;
      my $a   = abs($deg_val);
      my $d   = int($a);
      my $m_f = ($a - $d) * 60.0;
      my $m   = int($m_f);
      my $s   = ($m_f - $m) * 60.0;
	  if ($s >= 59.99995) { $s = 0; $m++; if ($m >= 60) { $m = 0; $d++; } }
      return sprintf("%0${pad_deg}d:%02d:%07.4f %s", $d, $m, $s, $hem);
    };

    my $xml_esc = sub {
      my ($v) = @_;
      $v //= "";
      $v =~ s/&/&amp;/g;
      $v =~ s/</&lt;/g;
      $v =~ s/>/&gt;/g;
      return $v;
    };

    my $xtx = $xml_esc->($tx_name);
    my $xrx = $xml_esc->($rx_name);
    my $xpr = $xml_esc->($project || "$tx_name to $rx_name");

    # Downsample to ~100 evenly spaced profile sticks/dots so Google Earth stays crisp
    my $target_sticks = 100;
    my $step = int(@pts / $target_sticks);
    $step = 1 if $step < 1;

    # Downsample to ~50 longitudinal slices for smooth, lightweight 3D Fresnel cones
    my $target_cone_slices = 50;
    my $cone_step = int(@pts / $target_cone_slices);
    $cone_step = 1 if $cone_step < 1;

    my (@ground_coords, @los_coords, @fres_bot_coords, @cone_samples);
    my (@blocked_runs, @cur_blocked);
    my ($sticks_kml, $blocked_sticks_kml, $dots_kml) = ("", "", "");
    my $pt_num = 0;

    for my $i (0 .. $#pts) {
      my ($d1_mi, $elev_ft) = @{$pts[$i]};
      my $d2_mi = $dist_mi - $d1_mi;
      $d2_mi = 0 if $d2_mi < 0;

      my ($plat, $plonw) = _direct_point($LAT1, -$LON1_geo, $d1_mi * 1.609344, $AZSP);
      my $plon = -$plonw;

      my $h_lin_ft = $tx_ant_ht_ov_ft + ($rx_ant_ht_ov_ft - $tx_ant_ht_ov_ft) * ($d1_mi / $dist_mi);
      my $bulge_ft = ($k_str eq "Infinity") ? 0.0 : (($d1_mi * $d2_mi) / (1.5 * $k));
      my $los_ft   = $h_lin_ft - $bulge_ft;

      my $r1_ft = ($d1_mi > 0 && $d2_mi > 0)
        ? (72.05 * sqrt(($d1_mi * $d2_mi) / ($frq_ghz * $dist_mi)))
        : 0.0;
      my $rn_ft       = $r1_ft * ($fres / 100.0);
      my $fres_bot_ft = $los_ft - $rn_ft;

      my $elev_m     = $elev_ft * 0.3048;
      my $los_m      = $los_ft * 0.3048;
      my $fres_bot_m = $fres_bot_ft * 0.3048;
      my $r1_m       = $r1_ft * 0.3048;
      my $clr_ft     = $fres_bot_ft - $elev_ft;

      push @ground_coords,   sprintf("%.6f,%.6f,0",    $plon, $plat);
      push @los_coords,      sprintf("%.6f,%.6f,%.2f", $plon, $plat, $los_m);
      push @fres_bot_coords, sprintf("%.6f,%.6f,%.2f", $plon, $plat, $fres_bot_m);

      # Track contiguous blocked ground spans (excluding exact antenna endpoints)
      if ($i > 0 && $i < $#pts && $clr_ft < 0) {
        push @cur_blocked, sprintf("%.6f,%.6f,0", $plon, $plat);
      }
      elsif (@cur_blocked) {
        push @blocked_runs, [@cur_blocked] if @cur_blocked >= 2;
        @cur_blocked = ();
      }

      if ($i == 0 || $i == $#pts || ($i % $cone_step == 0)) {
        push @cone_samples, [$plat, $plon, $los_m, $r1_m];
      }

      if ($i == 0 || $i == $#pts || ($i % $step == 0)) {
        $pt_num++;
        my $clr_m  = $clr_ft * 0.3048;
        my $d1_km  = $d1_mi * 1.609344;
        my $d2_km  = $d2_mi * 1.609344;

        my $lat_dms = $dms_str->($plat, 'N', 'S', 2);
        my $lon_dms = $dms_str->($plon, 'E', 'W', 3);

        if ($clr_ft < 0 && $i > 0 && $i < $#pts) {
          # Draw a visible red obstruction stick from terrain up to LOS (or +10m if LOS is below ground)
          my $top_m = ($los_m > $elev_m + 10.0) ? $los_m : ($elev_m + 10.0);
          $blocked_sticks_kml .= sprintf(
            "      <Placemark><styleUrl>#blockedStick</styleUrl><LineString><altitudeMode>absolute</altitudeMode><coordinates>%.6f,%.6f,%.2f %.6f,%.6f,%.2f</coordinates></LineString></Placemark>\n",
            $plon, $plat, ($elev_m - 5.0), $plon, $plat, $top_m
          );
        }
        else {
          # Anchor yellow stick 5 m below SPLAT terrain so it meets Google Earth ground cleanly
          my $base_m = (($elev_m < $fres_bot_m) ? $elev_m : $fres_bot_m) - 5.0;
          $sticks_kml .= sprintf(
            "      <Placemark><styleUrl>#stickYellow</styleUrl><LineString><altitudeMode>absolute</altitudeMode><coordinates>%.6f,%.6f,%.2f %.6f,%.6f,%.2f</coordinates></LineString></Placemark>\n",
            $plon, $plat, $base_m, $plon, $plat, $fres_bot_m
          );
        }

        my $is_blocked = ($clr_ft < 0 && $i > 0 && $i < $#pts) ? 1 : 0;
        my $dot_style  = $is_blocked ? "#dotBlocked" : "#dotYellow";
        my $clr_color  = $is_blocked ? "#cc0000" : "#000000";
        my $clr_label  = $is_blocked ? "Blocked" : "Clearance";

        my $balloon_html = sprintf(
          "<div style=\"font-family:'Times New Roman',serif;font-size:13px;min-width:255px;color:#000;\">"
          . "<div style=\"text-align:center;font-weight:bold;text-decoration:underline;margin-bottom:6px;\">Fresnel - Ground Clearance</div>"
          . "<div><b>Profile Point #%d</b><br>"
          . "%s: %.2f mi / %.2f km<br>"
          . "%s: %.2f mi / %.2f km</div>"
          . "<hr style=\"border:0;border-top:1px dashed #666;margin:5px 0;\">"
          . "<pre style=\"margin:0;font-family:'Courier New',monospace;font-size:12px;\">"
          . "Latitude:  %s\nLongitude: %s</pre>"
          . "<hr style=\"border:0;border-top:1px dashed #666;margin:5px 0;\">"
          . "<pre style=\"margin:0;font-family:'Courier New',monospace;font-size:12px;\">"
          . "Latitude:  %11.7f\nLongitude: %11.7f</pre>"
          . "<hr style=\"border:0;border-top:1px dashed #666;margin:5px 0;\">"
          . "<pre style=\"margin:0;font-family:'Courier New',monospace;font-size:12px;\">"
          . "Elevation: %7.2f ft / %6.2f m\n"
          . "<span style=\"color:%s;font-weight:bold;\">%s: %7.2f ft / %6.2f m</span></pre>"
          . "</div>",
          $pt_num,
          $xtx, $d1_mi, $d1_km,
          $xrx, $d2_mi, $d2_km,
          $lat_dms, $lon_dms,
          $plat, $plon,
          $elev_ft, $elev_m,
          $clr_color, $clr_label, $clr_ft, $clr_m
        );

        $dots_kml .= <<"DOT";
      <Placemark>
        <name>Point #$pt_num</name>
        <styleUrl>$dot_style</styleUrl>
        <description><![CDATA[$balloon_html]]></description>
        <Point><altitudeMode>clampToGround</altitudeMode><coordinates>$plon,$plat,0</coordinates></Point>
      </Placemark>
DOT
      }
    }
    push @blocked_runs, [@cur_blocked] if @cur_blocked >= 2;

    my $blocked_lines_kml = "";
    for my $idx (0 .. $#blocked_runs) {
      my $b_str = join(" ", @{$blocked_runs[$idx]});
      my $b_num = $idx + 1;
      $blocked_lines_kml .= <<"BLK";
      <Placemark>
        <name>Blocked Span #$b_num (&lt; ${fres}% Fresnel)</name>
        <styleUrl>#blockedLine</styleUrl>
        <LineString><tessellate>1</tessellate><altitudeMode>clampToGround</altitudeMode><coordinates>$b_str</coordinates></LineString>
      </Placemark>
BLK
    }

    # Build 3D Fresnel cone mesh (<MultiGeometry> of <Polygon> facets)
    my $build_fresnel_cone = sub {
      my ($fraction) = @_;
      my $facets    = 16;
      my $perp_rad  = deg2rad($AZSP + 90.0);
      my $sin_p     = sin($perp_rad);
      my $cos_p     = cos($perp_rad);
      my $m_per_deg = 111194.9266;
      my $two_pi    = 2.0 * 3.14159265358979;

      my @rings;
      for my $s (@cone_samples) {
        my ($clat, $clon, $calt, $r1_m) = @$s;
        my $rad_m = $r1_m * $fraction;
        if ($rad_m <= 0.01) {
          push @rings, [ sprintf("%.6f,%.6f,%.2f", $clon, $clat, $calt) ];
        }
        else {
          my $cos_lat = cos(deg2rad($clat));
          $cos_lat = 0.1 if abs($cos_lat) < 0.1;
          my @ring;
          for my $j (0 .. $facets - 1) {
            my $ang   = ($j / $facets) * $two_pi;
            my $horiz = $rad_m * cos($ang);
            my $vert  = $rad_m * sin($ang);
            my $dlat  = ($horiz * $cos_p) / $m_per_deg;
            my $dlon  = ($horiz * $sin_p) / ($m_per_deg * $cos_lat);
            push @ring, sprintf("%.6f,%.6f,%.2f", ($clon + $dlon), ($clat + $dlat), ($calt + $vert));
          }
          push @rings, \@ring;
        }
      }

      my $polys = "";
      for my $idx (0 .. $#rings - 1) {
        my $rA = $rings[$idx];
        my $rB = $rings[$idx + 1];
        if (@$rA == 1 && @$rB > 1) {
          for my $j (0 .. $facets - 1) {
            my $jn = ($j + 1) % $facets;
            $polys .= "          <Polygon><altitudeMode>absolute</altitudeMode><outerBoundaryIs><LinearRing><coordinates>$rA->[0] $rB->[$jn] $rB->[$j] $rA->[0]</coordinates></LinearRing></outerBoundaryIs></Polygon>\n";
          }
        }
        elsif (@$rA > 1 && @$rB == 1) {
          for my $j (0 .. $facets - 1) {
            my $jn = ($j + 1) % $facets;
            $polys .= "          <Polygon><altitudeMode>absolute</altitudeMode><outerBoundaryIs><LinearRing><coordinates>$rA->[$j] $rA->[$jn] $rB->[0] $rA->[$j]</coordinates></LinearRing></outerBoundaryIs></Polygon>\n";
          }
        }
        elsif (@$rA > 1 && @$rB > 1) {
          for my $j (0 .. $facets - 1) {
            my $jn = ($j + 1) % $facets;
            $polys .= "          <Polygon><altitudeMode>absolute</altitudeMode><outerBoundaryIs><LinearRing><coordinates>$rA->[$j] $rA->[$jn] $rB->[$jn] $rB->[$j] $rA->[$j]</coordinates></LinearRing></outerBoundaryIs></Polygon>\n";
          }
        }
      }
      return $polys;
    };

    my $cone60_polys  = $build_fresnel_cone->(0.60);
    my $cone100_polys = $build_fresnel_cone->(1.00);

    my $gnd_str = join(" ", @ground_coords);
    my $los_str = join(" ", @los_coords);
    my $frb_str = join(" ", @fres_bot_coords);

    if (open(my $gk, ">", $ge_kml)) {
      print $gk <<"KML";
<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>$xpr - 3D Fresnel Path ($xtx to $xrx)</name>
    <Style id="groundCyan">
      <LineStyle><color>ffffff00</color><width>3</width></LineStyle>
    </Style>
    <Style id="losRed">
      <LineStyle><color>ff0000ff</color><width>3</width></LineStyle>
    </Style>
    <Style id="curtainGrey">
      <LineStyle><color>ff00ffff</color><width>2.5</width></LineStyle>
      <PolyStyle><color>ec585858</color><outline>0</outline></PolyStyle>
    </Style>
    <Style id="cone60Style">
      <LineStyle><color>b3000080</color><width>1.2</width></LineStyle>
      <PolyStyle><color>b00000b4</color><outline>1</outline></PolyStyle>
    </Style>
    <Style id="cone100Style">
      <LineStyle><color>99004d00</color><width>1.2</width></LineStyle>
      <PolyStyle><color>88006e00</color><outline>1</outline></PolyStyle>
    </Style>
    <Style id="stickYellow">
      <LineStyle><color>ff00ffff</color><width>1.5</width></LineStyle>
    </Style>
    <Style id="blockedLine">
      <LineStyle><color>ff0000cc</color><width>6</width></LineStyle>
    </Style>
    <Style id="blockedStick">
      <LineStyle><color>ff0000dd</color><width>2.5</width></LineStyle>
    </Style>
    <Style id="dotYellow">
      <IconStyle>
        <color>ff00ffff</color>
        <scale>0.45</scale>
        <Icon><href>http://maps.google.com/mapfiles/kml/shapes/shaded_dot.png</href></Icon>
      </IconStyle>
      <LabelStyle><scale>0</scale></LabelStyle>
    </Style>
    <Style id="dotBlocked">
      <IconStyle>
        <color>ff0000ff</color>
        <scale>0.65</scale>
        <Icon><href>http://maps.google.com/mapfiles/kml/shapes/shaded_dot.png</href></Icon>
      </IconStyle>
      <LabelStyle><scale>0</scale></LabelStyle>
    </Style>
    <Style id="sitePin">
      <IconStyle>
        <scale>0.9</scale>
        <Icon><href>http://maps.google.com/mapfiles/kml/pushpin/red-pushpin.png</href></Icon>
      </IconStyle>
      <LineStyle><color>ff0000ff</color><width>3</width></LineStyle>
    </Style>

    <Folder>
      <name>Site Antennas</name>
      <Placemark>
        <name>$xtx (TX)</name>
        <styleUrl>#sitePin</styleUrl>
        <description>Ground: $tx_elv_ft ft AMSL | Ant: $tx_ant_ht_ft ft AGL | Total: $tx_ant_ht_ov_ft ft AMSL</description>
        <Point><extrude>1</extrude><altitudeMode>absolute</altitudeMode><coordinates>$LON1_geo,$LAT1,$tx_ant_ht_ov_m</coordinates></Point>
      </Placemark>
      <Placemark>
        <name>$xrx (RX)</name>
        <styleUrl>#sitePin</styleUrl>
        <description>Ground: $rx_elv_ft ft AMSL | Ant: $rx_ant_ht_ft ft AGL | Total: $rx_ant_ht_ov_ft ft AMSL</description>
        <Point><extrude>1</extrude><altitudeMode>absolute</altitudeMode><coordinates>$LON2_geo,$LAT2,$rx_ant_ht_ov_m</coordinates></Point>
      </Placemark>
    </Folder>

    <Placemark>
      <name>Ground Path ($dist_mi mi)</name>
      <styleUrl>#groundCyan</styleUrl>
      <LineString><tessellate>1</tessellate><altitudeMode>clampToGround</altitudeMode><coordinates>$gnd_str</coordinates></LineString>
    </Placemark>

    <Placemark>
      <name>Direct LOS Beam ($frq_mhz MHz, K=$k_dec)</name>
      <styleUrl>#losRed</styleUrl>
      <LineString><altitudeMode>absolute</altitudeMode><coordinates>$los_str</coordinates></LineString>
    </Placemark>

    <Placemark>
      <name>${fres}% Fresnel Zone Bottom Curtain</name>
      <styleUrl>#curtainGrey</styleUrl>
      <LineString><extrude>1</extrude><altitudeMode>absolute</altitudeMode><coordinates>$frb_str</coordinates></LineString>
    </Placemark>

    <Folder>
      <name>Fresnel Blockage / Obstructions</name>
$blocked_lines_kml$blocked_sticks_kml    </Folder>

    <Folder>
      <name>60% Fresnel Zone Cone (3D)</name>
      <Placemark>
        <name>60% Fresnel Zone ($frq_mhz MHz)</name>
        <styleUrl>#cone60Style</styleUrl>
        <MultiGeometry>
$cone60_polys        </MultiGeometry>
      </Placemark>
    </Folder>

    <Folder>
      <name>100% First Fresnel Zone Cone (3D)</name>
      <Placemark>
        <name>100% First Fresnel Zone ($frq_mhz MHz)</name>
        <styleUrl>#cone100Style</styleUrl>
        <MultiGeometry>
$cone100_polys        </MultiGeometry>
      </Placemark>
    </Folder>

    <Folder>
      <name>Fresnel Vertical Clearance Sticks</name>
$sticks_kml    </Folder>

    <Folder>
      <name>Profile Clearance Points</name>
$dots_kml    </Folder>
  </Document>
</kml>
KML
      close $gk;
    }

	#if (-x "/usr/bin/zip" && -f $ge_kml) {
	#  copy($ge_kml, "doc.kml");
	#  system("/usr/bin/zip", "-q", $ge_kmz, "doc.kml");
	#  unlink "doc.kml";
	#}
  }

  if (-f $ge_kml) {
    print "<tr><td align=\"right\"><b>Google Earth 3D Path Analysis</b></td><td><a href=\"tmp/$mon-$mday/$RAN/$ge_kml\" target=\"_blank\"><b>KML</b></a></td></tr>\n";
  }
}

if (-f "summary.json") {
  print "<tr><td align=\"right\"><b>Profile Parameter Summary</b></td><td><a href=\"tmp/$mon-$mday/$RAN/summary.json\" target=\"_blank\"><b>Download JSON</b></a></td></tr>\n";
}

print "<tr><td align=\"right\"><b>Links to USGS topoView</b></td><td><a href=\"https://ngmdb.usgs.gov/topoview/viewer/#11/$LAT1/$LON1_geo\" target=\"_blank\"><b>$tx_name</b></a>&nbsp;&nbsp;-&nbsp;&nbsp;<a href=\"https://ngmdb.usgs.gov/topoview/viewer/#11/$LAT2/$LON2_geo\" target=\"_blank\"><b>$rx_name</b></a></td></tr>\n";

print "<tr><td align=\"right\"><b>Links to CalTopo</b></td><td><a href=\"https://caltopo.com/map.html#ll=$LAT1,$LON1_geo&z=15&b=mbt\" target=\"_blank\"><b>$tx_name</b></a>&nbsp;&nbsp;-&nbsp;&nbsp;<a href=\"https://caltopo.com/map.html#ll=$LAT2,$LON2_geo&z=15&b=mbt\" target=\"_blank\"><b>$rx_name</b></a></td></tr>\n";

print "<tr><td align=\"right\"><b>Links to OpenStreetMap</b></td><td><a href=\"https://www.openstreetmap.org/?mlat=$LAT1&mlon=$LON1_geo#map=16/$LAT1/$LON1_geo\" target=\"_blank\"><b>$tx_name</b></a>&nbsp;&nbsp;-&nbsp;&nbsp;<a href=\"https://www.openstreetmap.org/?mlat=$LAT2&mlon=$LON2_geo#map=16/$LAT2/$LON2_geo\" target=\"_blank\"><b>$rx_name</b></a></td></tr>\n";

print "<tr><td align=\"right\"><b>Links to Google Maps</b></td><td><a href=\"https://www.google.com/maps/search/?api=1&query=$LAT1,$LON1_geo\" target=\"_blank\"><b>$tx_name</b></a>&nbsp;&nbsp;&nbsp;&nbsp;<a href=\"https://www.google.com/maps/search/?api=1&query=$LAT2,$LON2_geo\" target=\"_blank\"><b>$rx_name</b></a></td></tr>\n";

print "</table><br><br>\n";

## Fancy AI Experiments
#
if ($do_ai eq "yes") {
  print "<br><br><br><br>EXPERIMENTAL BELOW<br>\n";  
  print "<br><a href=\"tmp/$mon-$mday/$RAN/rf_report_topo.jpg\" target=\"_blank\"><img src=\"tmp/$mon-$mday/$RAN/rf_report_topo.jpg\" height=\"480\" width=\"640\"></a>\n";
}

print "<br><br><font size=\"-1\"><a href=\"http://www.gbppr.net\" target=\"_blank\">GBPPR Radiation Laboratory</a> $ver</font>\n";
print "<br><br>\n";
print "<hr noshade size=\"10\">\n";
print "<h3><p><i>Knowledge is Power</i></p></h3>\n";
print "<hr noshade size=\"10\">\n";
print "</center></font></body></html>\n";

## Done
#
if ($DEBUG == 1) {
  unlink "curvature.gp", "elev1", "elev.gp", "fresnel.gp", "fresnel_pt_6.gp", "loss.png";
  unlink "loss-profile.gp", "profile2.gp", "profile.gp", "pro.png", "reference.gp";
  unlink "rx.lrp", "rx.qth", "$rx_name-site_report.txt", "$rx_name-to-$tx_name.txt", "$tx_name-to-$rx_name.txt", "splat2.gp";
  unlink "splat3.gp", "splat.gp", "tx.lcf", "tx.lrp", "tx.qth", "$tx_name-site_report.txt", "tx-dir.qth", "tx-dir.lrp", "tx-dir.az", "tx-dir.el";
  unlink "rx-dir.qth", "rx-dir.lrp", "rx-dir.az", "rx-dir.el", "DirMapRx.bounds";
  unlink "DirMap.bounds", "TopoMap.bounds";
}

exit 0;

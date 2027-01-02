#!/usr/bin/perl

## --> Line-of-Sight Path Analysis, linesite.cgi
## --> Green Bay Professional Packet Radio, www.gbppr.net

## This file Copyright 2003-2026 <gbppr@gbppr.net> under the GPL.
## NO WARRANTY.  Please send bug reports / patches.

# Setup
#
use strict;
use warnings;

$ENV{PATH} = "/bin:/usr/bin:/usr/local/bin";
select STDOUT;
$| = 1;

use CGI;
use File::Copy qw(move);
use File::Path qw(mkpath);
use File::Temp qw(tempdir);
use Geo::Coder::OSM; # for lat/lon to state decoding / Install: sudo cpan Geo::Coder::OSM
use IPC::Open2 qw(open2);
use JSON::PP qw(decode_json encode_json);
use LWP::UserAgent;
use Math::Trig;
use POSIX ();

my $splat      = "/usr/local/bin/splat";
my $splatdir   = "/usr/splat/sdf";
my $splatdirhd = "/usr/splat/sdf-hd";

# Limit POST payload size and disable file uploads to prevent DoS
$CGI::POST_MAX        = 1024 * 100;
$CGI::DISABLE_UPLOADS = 1;

sub html_escape {
  my ($str) = @_;
  return '' unless defined $str;
  $str =~ s/&/&amp;/g;
  $str =~ s/</&lt;/g;
  $str =~ s/>/&gt;/g;
  $str =~ s/"/&quot;/g;
  $str =~ s/'/&#39;/g;
  return $str;
}

sub json_str {
  my ($s) = @_;
  $s //= '';
  $s =~ s/\\/\\\\/g;
  $s =~ s/"/\\"/g;
  $s =~ s/\r/\\r/g;
  $s =~ s/\n/\\n/g;
  $s =~ s/\t/\\t/g;
  $s =~ s/([\x00-\x1f])/sprintf("\\u%04x", ord($1))/ge;
  return '"' . $s . '"';
}

sub parse_float {
  my ($val, $default) = @_;
  return $default unless defined $val;
  $val =~ s/^\s+|\s+$//g;
  return ($val =~ /\A(\d+(?:\.\d+)?)\z/) ? ($1 + 0) : $default;
}

sub has_text {
  my ($val) = @_;
  return (defined $val && $val =~ /\S/) ? 1 : 0;
}

sub norm_deg {
  my ($d) = @_;
  $d = $d - 360 * int($d / 360);
  $d += 360 if $d < 0;
  return $d;
}

sub great_circle_dist_bearing {
  my ($lat1_deg, $lon1_deg, $lat2_deg, $lon2_deg) = @_;
  my $lat1 = deg2rad($lat1_deg);
  my $lon1 = deg2rad($lon1_deg);
  my $lat2 = deg2rad($lat2_deg);
  my $lon2 = deg2rad($lon2_deg);

  my $dlat = $lat2 - $lat1;
  my $dlon = $lon2 - $lon1;

  my $a = sin($dlat / 2) ** 2 + cos($lat1) * cos($lat2) * (sin($dlon / 2) ** 2);
  $a = 1 if $a > 1;
  my $c = 2 * atan2(sqrt($a), sqrt(1 - $a));

  my $dist_km = 6371.0088 * $c;
  my $dist_mi = $dist_km / 1.609344;

  my $y   = sin($dlon) * cos($lat2);
  my $x   = cos($lat1) * sin($lat2) - sin($lat1) * cos($lat2) * cos($dlon);
  my $brg = norm_deg(rad2deg(atan2($y, $x)));

  return ($dist_mi, $dist_km, $brg);
}

sub format_deg {
  my ($deg) = @_;
  my $s = sprintf("%.1f", norm_deg($deg));
  $s = "0.0" if ($s + 0) >= 360;
  return sprintf("%05.1f", $s);
}

sub run_quiet {
  my (@cmd) = @_;
  my $pid = fork();
  return -1 unless defined $pid;
  if ($pid == 0) {
    open(STDIN,  "<", "/dev/null");
    open(STDOUT, ">", "/dev/null");
    open(STDERR, ">", "/dev/null");
    exec { $cmd[0] } @cmd;
    exit 127;
  }
  waitpid($pid, 0);
  return $?;
}

sub run_log {
  my (@cmd) = @_;
  my $pid = fork();
  return (-1, "fork failed: $!") unless defined $pid;
  if ($pid == 0) {
    open(STDIN,  "<", "/dev/null");
    open(STDOUT, ">", "/dev/null");
    open(STDERR, ">", "cmd_err.log");
    exec { $cmd[0] } @cmd;
	warn "exec $cmd[0] failed: $!\n";
    exit 127;
  }
  waitpid($pid, 0);
  my $rc  = $?;
  my $err = '';
  if ($rc != 0 && -f "cmd_err.log" && open(my $efh, "<", "cmd_err.log")) {
    local $/ = undef;
    $err = <$efh>;
    close($efh);
    $err =~ s/\s+/ /g;
    $err = substr($err, 0, 220);
  }
  unlink "cmd_err.log";
  return ($rc, $err);
}

sub find_bin {
  for my $name (@_) {
    for my $dir ('/usr/bin', '/usr/local/bin', '/bin') {
      my $p = "$dir/$name";
      return $p if -x $p;
    }
  }
  return undef;
}

sub write_status {
  my ($msg) = @_;
  if (open(my $fh, ">", "status.txt.tmp")) {
    print {$fh} $msg;
    close($fh);
    rename("status.txt.tmp", "status.txt");
  }
}

sub transform_coords {
  my ($gdaltransform, $src_srs, $dst_srs, $points_ref) = @_;
  my ($out_fh, $in_fh);
  my $pid = open2($out_fh, $in_fh, $gdaltransform, "-s_srs", $src_srs, "-t_srs", $dst_srs);
  for my $pt (@$points_ref) {
    print {$in_fh} "$pt->[0] $pt->[1]\n";
  }
  close($in_fh);
  my @res;
  while (my $line = <$out_fh>) {
    chomp $line;
    if ($line =~ /^\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s+([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)/) {
      push @res, [ $1 + 0, $2 + 0 ];
    }
  }
  close($out_fh);
  waitpid($pid, 0);
  return @res;
}

sub read_pgm_p5 {
  my ($file) = @_;
  open(my $fh, "<:raw", $file) or return undef;
  local $/ = undef;
  my $data = <$fh>;
  close($fh);
  return undef unless defined $data;
  my $pos = 0;
  my @tokens;
  while (@tokens < 4 && $pos < length($data)) {
    if (substr($data, $pos) =~ /\A\s*(?:#[^\n]*\n\s*)*/) {
      $pos += $+[0];
    }
    last if @tokens == 4;
    if (substr($data, $pos) =~ /\A(\S+)/) {
      push @tokens, $1;
      $pos += $+[0];
    }
    else {
      last;
    }
  }
  return undef unless @tokens == 4 && $tokens[0] eq 'P5';
  $pos += 1 if $pos < length($data) && substr($data, $pos, 1) =~ /\s/;
  my ($w, $h) = ($tokens[1] + 0, $tokens[2] + 0);
  my $pixels = substr($data, $pos);
  return undef unless length($pixels) == $w * $h;
  return ($w, $h, $pixels);
}

sub fetch_3dep_dtm_utm {
  my ($ua, $utm_epsg, $xmin, $ymin, $xmax, $ymax, $w, $h, $out_tif) = @_;
  my $url = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"
          . "?bbox=$xmin,$ymin,$xmax,$ymax"
          . "&bboxSR=$utm_epsg&imageSR=$utm_epsg"
          . "&size=$w,$h"
          . "&format=tiff&pixelType=F32&noDataInterpretation=esriNoDataMatchAny"
          . "&interpolation=RSP_BilinearInterpolation&f=image";
  my $resp = $ua->get($url);
  if (!$resp->is_success) {
    return (0, "3DEP HTTP " . $resp->status_line);
  }
  my $body = $resp->content // '';
  if (length($body) < 1000 || (substr($body, 0, 2) ne 'II' && substr($body, 0, 2) ne 'MM')) {
    my $snip = $body;
    $snip =~ s/\s+/ /g;
    return (0, "3DEP non-TIFF response: " . substr($snip, 0, 140));
  }
  open(my $tfh, ">:raw", $out_tif) or return (0, "Cannot write $out_tif: $!");
  print {$tfh} $body;
  close($tfh);
  return (1, '');
}

sub run_lidar_box {
  my ($ctx, $sites_ref, $radius_mi, $max_px, $pfx, $out_png, $static_out) = @_;
  my $ua             = $ctx->{ua};
  my $gdaltransform  = $ctx->{gdaltransform};
  my $gdalwarp       = $ctx->{gdalwarp};
  my $gdal_viewshed  = $ctx->{gdal_viewshed};
  my $gdal_translate = $ctx->{gdal_translate};
  my $gdaldem        = $ctx->{gdaldem};
  my $gdallocation   = $ctx->{gdallocation};
  my $gdal_fill      = $ctx->{gdal_fill};
  my $magick         = $ctx->{magick};

  my $anchor   = $sites_ref->[0];
  my $utm_zone = int(($anchor->{lon_geo} + 180) / 6) + 1;
  $utm_zone = 1  if $utm_zone < 1;
  $utm_zone = 60 if $utm_zone > 60;
  my $utm_epsg = (($anchor->{lat} + 0) >= 0 ? 32600 : 32700) + $utm_zone;

  my @site_pts = map { [ $_->{lon_geo}, $_->{lat} ] } @$sites_ref;
  my @utm_pts  = transform_coords($gdaltransform, "EPSG:4326", "EPSG:$utm_epsg", \@site_pts);
  return { ok => 0, err => "gdaltransform WGS84->UTM:$utm_epsg failed" } unless @utm_pts == @$sites_ref;

  my ($min_e, $max_e, $min_n, $max_n) = ($utm_pts[0][0], $utm_pts[0][0], $utm_pts[0][1], $utm_pts[0][1]);
  for my $i (0 .. $#$sites_ref) {
    $sites_ref->[$i]{utm_e} = $utm_pts[$i][0];
    $sites_ref->[$i]{utm_n} = $utm_pts[$i][1];
    $min_e = $utm_pts[$i][0] if $utm_pts[$i][0] < $min_e;
    $max_e = $utm_pts[$i][0] if $utm_pts[$i][0] > $max_e;
    $min_n = $utm_pts[$i][1] if $utm_pts[$i][1] < $min_n;
    $max_n = $utm_pts[$i][1] if $utm_pts[$i][1] > $max_n;
  }

  my $rad_m    = $radius_mi * 1609.344;
  my $utm_xmin = $min_e - $rad_m;
  my $utm_ymin = $min_n - $rad_m;
  my $span_x   = ($max_e + $rad_m) - $utm_xmin;
  my $span_y   = ($max_n + $rad_m) - $utm_ymin;
  my $max_span = ($span_x > $span_y) ? $span_x : $span_y;

  my $res_m = $max_span / $max_px;
  $res_m = 2.0 if $res_m < 2.0;
  my $grid_w = int($span_x / $res_m + 0.5);
  my $grid_h = int($span_y / $res_m + 0.5);
  $grid_w = $max_px if $grid_w > $max_px;
  $grid_h = $max_px if $grid_h > $max_px;
  $grid_w = 100     if $grid_w < 100;
  $grid_h = 100     if $grid_h < 100;
  my $utm_xmax = $utm_xmin + $grid_w * $res_m;
  my $utm_ymax = $utm_ymin + $grid_h * $res_m;

  my @wgs_pts = transform_coords($gdaltransform, "EPSG:$utm_epsg", "EPSG:4326", [
    [$utm_xmin, $utm_ymin],
    [$utm_xmax, $utm_ymin],
    [$utm_xmax, $utm_ymax],
    [$utm_xmin, $utm_ymax],
  ]);
  return { ok => 0, err => "gdaltransform UTM:$utm_epsg->WGS84 failed" } unless @wgs_pts == 4;

  my ($wgs_w, $wgs_e, $wgs_s, $wgs_n) = ($wgs_pts[0][0], $wgs_pts[0][0], $wgs_pts[0][1], $wgs_pts[0][1]);
  for my $p (@wgs_pts) {
    $wgs_w = $p->[0] if $p->[0] < $wgs_w;
    $wgs_e = $p->[0] if $p->[0] > $wgs_e;
    $wgs_s = $p->[1] if $p->[1] < $wgs_s;
    $wgs_n = $p->[1] if $p->[1] > $wgs_n;
  }

  my @merc_pts = transform_coords($gdaltransform, "EPSG:4326", "EPSG:3857", [
    [$wgs_w, $wgs_s],
    [$wgs_e, $wgs_n],
  ]);
  return { ok => 0, err => "gdaltransform WGS84->3857 failed" } unless @merc_pts == 2;
  my ($m_xmin, $m_ymin) = ($merc_pts[0][0], $merc_pts[0][1]);
  my ($m_xmax, $m_ymax) = ($merc_pts[1][0], $merc_pts[1][1]);

  my $dtm_tif = "${pfx}_dtm.tif";
  my $dem_tif = "${pfx}_dem.tif";
  my $tag     = (@$sites_ref == 1) ? $anchor->{short_label} : "combined";

  write_status(sprintf("Fetching 3DEP Elevation (%s, %.1fm/px)...", $tag, $res_m));
  my ($dtm_ok, $dtm_err) = fetch_3dep_dtm_utm($ua, $utm_epsg, $utm_xmin, $utm_ymin, $utm_xmax, $utm_ymax, $grid_w, $grid_h, $dtm_tif);
  return { ok => 0, err => $dtm_err } unless $dtm_ok;

  # Fill any open-water NoData pixels (e.g., Great Lakes / coasts) from shoreline elevation
  if ($gdal_fill && -f $dtm_tif) {
    my $filled_tif = "${pfx}_dtm_filled.tif";
    my ($rc_fn, undef) = run_log($gdal_fill, "-q", "-md", "500", $dtm_tif, $filled_tif);
    if ($rc_fn == 0 && -f $filled_tif) {
      move($filled_tif, $dtm_tif);
    }
    else {
      unlink $filled_tif;
    }
  }

  my $used_dsm = 0;
  my $dsm_err  = '';
  if ($radius_mi <= 5.01 && $max_span <= 25_000) {
    write_status("Querying 2m LiDAR DSM ($tag)...");
    my $stac_payload = encode_json({
      collections => ['3dep-lidar-dsm'],
      bbox        => [$wgs_w, $wgs_s, $wgs_e, $wgs_n],
      limit       => 24,
    });
    my $stac_resp = $ua->post(
      "https://planetarycomputer.microsoft.com/api/stac/v1/search",
      'Content-Type' => 'application/json',
      Content        => $stac_payload
    );
    if ($stac_resp->is_success) {
      my $stac_data = eval { decode_json($stac_resp->decoded_content(charset => 'none')) };
      my $features  = ($stac_data && ref($stac_data->{features}) eq 'ARRAY') ? $stac_data->{features} : [];
      if (@$features) {
        my $sas_resp = $ua->get("https://planetarycomputer.microsoft.com/api/sas/v1/token/3dep-lidar-dsm");
        my $sas_data = ($sas_resp->is_success) ? eval { decode_json($sas_resp->decoded_content(charset => 'none')) } : undef;
        my $token    = ($sas_data && $sas_data->{token}) ? $sas_data->{token} : '';
        if ($token) {
          my @sorted = sort {
            ($a->{properties}{datetime} // '') cmp ($b->{properties}{datetime} // '')
          } @$features;
          my @cog_urls;
          for my $f (@sorted) {
            my $href = $f->{assets}{data}{href} // next;
            my $sep  = ($href =~ /\?/) ? '&' : '?';
            push @cog_urls, "/vsicurl/${href}${sep}${token}";
          }
          if (@cog_urls) {
            write_status(sprintf("Streaming %d LiDAR DSM tile(s) (%s)...", scalar(@cog_urls), $tag));
            local $ENV{GDAL_DISABLE_READDIR_ON_OPEN}     = "EMPTY_DIR";
            local $ENV{CPL_VSIL_CURL_ALLOWED_EXTENSIONS} = ".tif";
            my ($rc_dsm, $gw_err) = run_log(
              $gdalwarp, "-multi", "-wo", "NUM_THREADS=ALL_CPUS", "-t_srs", "EPSG:$utm_epsg",
              "-te", $utm_xmin, $utm_ymin, $utm_xmax, $utm_ymax,
              "-ts", $grid_w, $grid_h,
              "-r", "bilinear", "-overwrite",
              $dtm_tif, @cog_urls, $dem_tif
            );
            if ($rc_dsm == 0 && -f $dem_tif) {
              $used_dsm = 1;
            }
            else {
              $dsm_err = $gw_err;
            }
          }
        }
        else {
          $dsm_err = "SAS token failed";
        }
      }
      else {
        $dsm_err = "no DSM tiles cover area";
      }
    }
    else {
      $dsm_err = "STAC HTTP " . $stac_resp->status_line;
    }
  }

  if (!$used_dsm) {
    rename($dtm_tif, $dem_tif);
  }
  else {
    unlink $dtm_tif;
  }

  if (!-f $dem_tif) {
    return { ok => 0, err => "Missing DEM raster $dem_tif" };
  }

  my $md_m = sprintf("%.1f", $rad_m);
  my ($mw, $mh, $mask_bytes);

  for my $i (0 .. $#$sites_ref) {
    my $s   = $sites_ref->[$i];
    my $bit = 1 << ($s->{idx} - 1);
    $s->{lidar_is_dsm} = $used_dsm;
    write_status(sprintf("Running %s Viewshed (%s)...", ($used_dsm ? "LiDAR DSM" : "3DEP DTM"), $s->{short_label}));

    my $vs_raw = "${pfx}_vs${i}_raw.tif";
    my $vs_tif = "${pfx}_vs${i}.tif";
    my $vs_pgm = "${pfx}_vs${i}.pgm";

    my ($rc_vs, $vs_err) = run_log(
      $gdal_viewshed, "-b", "1",
      "-ox", $s->{utm_e}, "-oy", $s->{utm_n},
      "-oz", $s->{ht_m}, "-tz", $ctx->{rx_ant_ht_m},
      "-md", $md_m, "-cc", $ctx->{cc},
      "-vv", $bit, "-iv", "0", "-ov", "0",
      $dem_tif, $vs_raw
    );
    if ($rc_vs != 0 || !-f $vs_raw) {
      unlink $dem_tif, $vs_raw;
      return { ok => 0, err => "gdal_viewshed: $vs_err" };
    }

    my ($rc_vw, $vw_err) = run_log(
      $gdalwarp, "-multi", "-wo", "NUM_THREADS=ALL_CPUS", "-t_srs", "EPSG:$utm_epsg",
      "-te", $utm_xmin, $utm_ymin, $utm_xmax, $utm_ymax,
      "-ts", $grid_w, $grid_h,
      "-r", "near", "-wo", "INIT_DEST=0", "-overwrite",
      $vs_raw, $vs_tif
    );
    unlink $vs_raw;
    if ($rc_vw != 0 || !-f $vs_tif) {
      unlink $dem_tif, $vs_tif;
      return { ok => 0, err => "gdalwarp viewshed: $vw_err" };
    }

    my ($rc_pnm, $pnm_err) = run_log($gdal_translate, "-of", "PNM", $vs_tif, $vs_pgm);
    unlink $vs_tif;
    if ($rc_pnm != 0 || !-f $vs_pgm) {
      unlink $dem_tif, $vs_pgm;
      return { ok => 0, err => "gdal_translate PNM: $pnm_err" };
    }

    my ($pw, $ph, $pbytes) = read_pgm_p5($vs_pgm);
    unlink $vs_pgm, "${vs_pgm}.aux.xml";
    if (!defined $pw) {
      unlink $dem_tif;
      return { ok => 0, err => "Invalid PNM output" };
    }
    if ($i == 0) {
      ($mw, $mh, $mask_bytes) = ($pw, $ph, $pbytes);
    }
    elsif ($pw == $mw && $ph == $mh) {
      $mask_bytes |= $pbytes;
    }
    else {
      unlink $dem_tif;
      return { ok => 0, err => "Viewshed grid mismatch ($pw x $ph vs $mw x $mh)" };
    }

    if ($gdallocation && !defined $s->{lidar_elev_m} && open(my $gl_fh, "-|", $gdallocation, "-valonly", "-geoloc", $dem_tif, $s->{utm_e}, $s->{utm_n})) {
      my $elev = <$gl_fh>;
      close($gl_fh);
      if (defined $elev && $elev =~ /^\s*([-+]?\d+(?:\.\d+)?)/) {
        my $elev_m = $1 + 0;
        if ($elev_m > -500 && $elev_m < 9000) {
          $s->{lidar_elev_m}  = sprintf("%.1f", $elev_m);
          $s->{lidar_elev_ft} = sprintf("%.1f", $elev_m / 0.3048);
        }
      }
    }
  }

  write_status("Colorizing & Projecting LiDAR Coverage ($tag)...");
  my $mask_pgm   = "${pfx}_mask.pgm";
  my $colors_txt = "${pfx}_colors.txt";
  my $mask_utm   = "${pfx}_mask_utm.tif";
  my $color_utm  = "${pfx}_color_utm.tif";
  my $color_3857 = "${pfx}_color_3857.tif";

  open(my $mfh, ">:raw", $mask_pgm) or do { unlink $dem_tif; return { ok => 0, err => "Cannot write $mask_pgm: $!" }; };
  print {$mfh} "P5\n$mw $mh\n255\n" . $mask_bytes;
  close($mfh);

  open(my $cfh, ">", $colors_txt) or do { unlink $dem_tif, $mask_pgm; return { ok => 0, err => "Cannot write $colors_txt: $!" }; };
  print {$cfh} <<'COLORS';
0  0 0 0 0
1  0 255 0 255
2  0 255 255 255
3  255 255 0 255
4  147 112 219 255
5  255 192 203 255
6  255 165 0 255
7  0 100 0 255
8  255 130 71 255
9  173 255 47 255
10 193 255 193 255
11 255 235 205 255
12 0 206 209 255
13 0 250 154 255
14 210 180 140 255
15 238 201 0 255
COLORS
  close($cfh);

  my $step_err = '';
  for my $step (
    [ "gdal_translate mask",  $gdal_translate, "-a_srs", "EPSG:$utm_epsg", "-a_ullr", $utm_xmin, $utm_ymax, $utm_xmax, $utm_ymin, $mask_pgm, $mask_utm ],
    [ "gdaldem color-relief", $gdaldem, "color-relief", "-exact_color_entry", "-alpha", $mask_utm, $colors_txt, $color_utm ],
    [ "gdalwarp 3857",        $gdalwarp, "-multi", "-wo", "NUM_THREADS=ALL_CPUS", "-t_srs", "EPSG:3857", "-te", $m_xmin, $m_ymin, $m_xmax, $m_ymax, "-r", "near", "-overwrite", $color_utm, $color_3857 ],
    [ "gdal_translate PNG",   $gdal_translate, "-of", "PNG", $color_3857, $out_png ],
  ) {
    my ($sname, @scmd) = @$step;
    my ($rc, $serr) = run_log(@scmd);
    if ($rc != 0) {
      $step_err ||= "$sname: $serr";
    }
  }

  if (defined $static_out && $static_out ne '' && -f $out_png) {
    my $hs_tif = "${pfx}_hs.tif";
    my $hs_png = "${pfx}_hs.png";
    my $cu_png = "${pfx}_cu.png";
    run_quiet($gdaldem, "hillshade", $dem_tif, $hs_tif);
    if ($magick && -f $hs_tif) {
      run_quiet($gdal_translate, "-of", "PNG", $hs_tif, $hs_png);
      run_quiet($gdal_translate, "-of", "PNG", $color_utm, $cu_png);
      run_quiet(
        $magick, $hs_png, "-colorspace", "sRGB",
        "(", $cu_png, "-colorspace", "sRGB", "-alpha", "set", "-channel", "A", "-evaluate", "multiply", "0.65", "+channel", ")",
        "-compose", "Over", "-composite", "PNG24:$static_out"
      );
    }
    if (!-f $static_out) {
      run_quiet($gdal_translate, "-of", "PNG", $color_3857, $static_out);
    }
    unlink $hs_tif, $hs_png, $cu_png, "${static_out}.aux.xml";
  }

  unlink $dem_tif, $mask_pgm, $colors_txt, $mask_utm, $color_utm, $color_3857, "${out_png}.aux.xml";

  if (!-f $out_png) {
    return { ok => 0, err => $step_err || "Failed to generate $out_png" };
  }

  return {
    ok       => 1,
    north    => sprintf("%.6f", $wgs_n),
    south    => sprintf("%.6f", $wgs_s),
    east     => sprintf("%.6f", $wgs_e),
    west     => sprintf("%.6f", $wgs_w),
    used_dsm => $used_dsm,
    res_m    => $res_m,
    dsm_err  => $dsm_err,
  };
}

my $q = CGI->new();
if (my $err = $q->cgi_error()) {
  print "Content-Type: text/html; charset=utf-8\n\n";
  print "<b>Request error: " . html_escape($err) . "</b>\n";
  exit 1;
}

## Handle status polling (?poll=MM-DD/XXXXXXXXXX)
#
if (defined(my $poll_id = scalar $q->param('poll'))) {
  print "Content-Type: application/json; charset=utf-8\n";
  print "Cache-Control: no-store, no-cache, must-revalidate\n\n";
  if ($poll_id !~ /\A(\d{2}-\d{2}\/[A-Za-z0-9_]{10})\z/) {
    print '{"done":true,"error":"Invalid job ID."}';
    exit 0;
  }
  my $job_dir = "tmp/$1";
  if (!-d $job_dir) {
    print '{"done":true,"error":"Job directory not found."}';
    exit 0;
  }
  if (-f "$job_dir/error.txt" && open(my $efh, "<", "$job_dir/error.txt")) {
    local $/ = undef;
    my $emsg = <$efh>;
    close($efh);
    print '{"done":true,"error":' . json_str($emsg) . '}';
    exit 0;
  }
  if (-f "$job_dir/page.html") {
    print '{"done":true}';
    exit 0;
  }
  my $status = "Working...";
  if (-f "$job_dir/status.txt" && open(my $sfh, "<", "$job_dir/status.txt")) {
    local $/ = undef;
    $status = <$sfh>;
    close($sfh);
  }
  print '{"done":false,"status":' . json_str($status) . '}';
  exit 0;
}

## Handle finished results view (?view=MM-DD/XXXXXXXXXX)
#
if (defined(my $view_id = scalar $q->param('view'))) {
  print "Content-Type: text/html; charset=utf-8\n\n";
  if ($view_id !~ /\A(\d{2}-\d{2}\/[A-Za-z0-9_]{10})\z/) {
    print "<b>Invalid job ID.</b>\n";
    exit 1;
  }
  my $page_file = "tmp/$1/page.html";
  my $pfh;
  if (!-f $page_file || !open($pfh, "<", $page_file)) {
    print "<b>Analysis results not ready or expired.</b>\n";
    exit 1;
  }
  local $/ = undef;
  print <$pfh>;
  close($pfh);
  exit 0;
}

# Print MIME for main form submission
#
print "Content-Type: text/html; charset=utf-8\n\n";

my @site_names = ("Site One", "Site Two", "Site Three", "Site Four");
my @active_sites;

for my $i (1 .. 4) {
  my $raw_lat_d = scalar $q->param("LAT${i}_D");
  my $raw_lat_m = scalar $q->param("LAT${i}_M");
  my $raw_lat_s = scalar $q->param("LAT${i}_S");
  my $lat_dir   = scalar $q->param("LAT${i}_val") // 'North';

  my $raw_lon_d = scalar $q->param("LON${i}_D");
  my $raw_lon_m = scalar $q->param("LON${i}_M");
  my $raw_lon_s = scalar $q->param("LON${i}_S");
  my $lon_dir   = scalar $q->param("LON${i}_val") // 'West';

  my $any_input = grep { has_text($_) } ($raw_lat_d, $raw_lat_m, $raw_lat_s, $raw_lon_d, $raw_lon_m, $raw_lon_s);

  if ($i > 1 && !$any_input) {
    next;
  }
  if ($i == 1 && !$any_input) {
    print "<b>BAD COORDINATES! - Site 1 coordinates are required.</b>\n";
    exit 1;
  }

  my $lat_d = parse_float($raw_lat_d, has_text($raw_lat_d) ? -1 : 0);
  my $lat_m = parse_float($raw_lat_m, has_text($raw_lat_m) ? -1 : 0);
  my $lat_s = parse_float($raw_lat_s, has_text($raw_lat_s) ? -1 : 0);

  my $lon_d = parse_float($raw_lon_d, has_text($raw_lon_d) ? -1 : 0);
  my $lon_m = parse_float($raw_lon_m, has_text($raw_lon_m) ? -1 : 0);
  my $lon_s = parse_float($raw_lon_s, has_text($raw_lon_s) ? -1 : 0);

  if ($lat_d > 90 || $lat_d < 0) {
    print "<b>BAD COORDINATES (Site $i)! - " . html_escape($lat_d) . " &gt; 90 or &lt; 0</b>\n";
    exit 1;
  }
  if ($lat_m >= 60 || $lat_m < 0) {
    print "<b>BAD COORDINATES (Site $i)! - " . html_escape($lat_m) . " &gt;= 60 or &lt; 0</b>\n";
    exit 1;
  }
  if ($lat_s >= 60 || $lat_s < 0) {
    print "<b>BAD COORDINATES (Site $i)! - " . html_escape($lat_s) . " &gt;= 60 or &lt; 0</b>\n";
    exit 1;
  }
  if ($lon_d > 180 || $lon_d < 0) {
    print "<b>BAD COORDINATES (Site $i)! - " . html_escape($lon_d) . " &gt; 180 or &lt; 0</b>\n";
    exit 1;
  }
  if ($lon_m >= 60 || $lon_m < 0) {
    print "<b>BAD COORDINATES (Site $i)! - " . html_escape($lon_m) . " &gt;= 60 or &lt; 0</b>\n";
    exit 1;
  }
  if ($lon_s >= 60 || $lon_s < 0) {
    print "<b>BAD COORDINATES (Site $i)! - " . html_escape($lon_s) . " &gt;= 60 or &lt; 0</b>\n";
    exit 1;
  }

  my $lat_dec = $lat_d + ($lat_m / 60) + ($lat_s / 3600);
  my $lon_dec = $lon_d + ($lon_m / 60) + ($lon_s / 3600);

  if ($lat_dec > 90) {
    print "<b>BAD COORDINATES (Site $i)! - Latitude exceeds 90 degrees</b>\n";
    exit 1;
  }
  if ($lon_dec > 180) {
    print "<b>BAD COORDINATES (Site $i)! - Longitude exceeds 180 degrees</b>\n";
    exit 1;
  }

  # Treat all-zero optional sites (2..4) as omitted (matches legacy form defaults)
  if ($i > 1 && $lat_dec == 0 && $lon_dec == 0) {
    next;
  }

  $lat_dir = ($lat_dir eq 'South') ? 'South' : 'North';
  $lon_dir = ($lon_dir eq 'East')  ? 'East'  : 'West';

  my $lat_signed = ($lat_dir eq 'South') ? sprintf("-%.6f", $lat_dec) : sprintf("%.6f", $lat_dec);
  my $lon_splat  = ($lon_dir eq 'East')  ? sprintf("-%.6f", $lon_dec) : sprintf("%.6f", $lon_dec);
  my $lon_geo    = ($lon_dir eq 'West')  ? sprintf("-%.6f", $lon_dec) : sprintf("%.6f", $lon_dec);

  my $ht     = parse_float(scalar $q->param("tx${i}_ant_ht"), 0);
  my $ht_val = scalar $q->param("tx${i}_ant_ht_val") // 'feet';
  if ($ht <= 0) {
    $ht     = 50;
    $ht_val = 'feet';
  }
  my ($ht_m, $ht_ft);
  if ($ht_val eq 'feet') {
    $ht_m  = sprintf "%.1f", $ht * 0.3048;
    $ht_ft = sprintf "%.1f", $ht;
  }
  else {
    $ht_m  = sprintf "%.1f", $ht;
    $ht_ft = sprintf "%.1f", $ht / 0.3048;
  }

  my $name = $site_names[$i - 1];
  (my $report_base = $name) =~ s/\s+/_/g;

  push @active_sites, {
    idx         => $i,
    name        => $name,
    short_label => "Site $i",
    qth_file    => "tx${i}.qth",
    report_file => "${report_base}-site_report.txt",
    lat_d       => int($lat_d),
    lon_d       => int($lon_d),
    lat_abs     => sprintf("%.6f", $lat_dec),
    lon_abs     => sprintf("%.6f", $lon_dec),
    lat_dir     => $lat_dir,
    lon_dir     => $lon_dir,
    lat         => $lat_signed,
    lon         => $lon_splat,
    lon_geo     => $lon_geo,
    ht_ft       => $ht_ft,
    ht_m        => $ht_m,
  };
}

if (!@active_sites) {
  print "<b>BAD COORDINATES! - At least one valid site is required.</b>\n";
  exit 1;
}

my $MAX_SITE_SPREAD_MI = 100;
my $max_pair_dist_mi   = 0;
if (@active_sites >= 2) {
  for my $i (0 .. $#active_sites - 1) {
    for my $j ($i + 1 .. $#active_sites) {
      my $a = $active_sites[$i];
      my $b = $active_sites[$j];
      my ($d_mi) = great_circle_dist_bearing($a->{lat}, $a->{lon_geo}, $b->{lat}, $b->{lon_geo});
      $max_pair_dist_mi = $d_mi if $d_mi > $max_pair_dist_mi;
      if ($d_mi >= $MAX_SITE_SPREAD_MI) {
        printf(
          "<b>SITES TOO FAR APART! - %s and %s are %.1f miles apart (maximum allowed separation is %d miles).</b>\n",
          html_escape($a->{name}), html_escape($b->{name}), $d_mi, $MAX_SITE_SPREAD_MI
        );
        exit 1;
      }
    }
  }
}

my $k_in          = scalar $q->param('k') // '4/3';
my $geo           = scalar $q->param('geo') // '';
my $rx_ant_ht     = parse_float(scalar $q->param('rx_ant_ht'), 0);
my $rx_ant_ht_val = scalar $q->param('rx_ant_ht_val') // 'feet';
my $coverage      = parse_float(scalar $q->param('coverage'), 20);
my $coverage_val  = scalar $q->param('coverage_val') // 'miles';
my $quality       = scalar $q->param('quality') // 'Low / Fast';

## Secure directory for working files
#
my ($sec, $min, $hour, $mday, $mon, $year) = gmtime;
$mon  = sprintf "%02d", $mon + 1;
$mday = sprintf "%02d", $mday;
$year = 1900 + $year;

my $day_dir = "tmp/$mon-$mday";
if (!-d $day_dir) {
  mkpath($day_dir) or die "Cannot create $day_dir: $!";
}
my $work_dir = tempdir("XXXXXXXXXX", DIR => $day_dir);
chmod 0755, $work_dir;
chdir $work_dir or die "Cannot chdir to $work_dir: $!";

(my $job_id = $work_dir) =~ s{\Atmp/}{};
write_status("Starting Line-of-Sight analysis...");

## Double-fork background worker so parent returns the spinner page immediately
#
my $pid1 = fork();
die "Cannot fork worker: $!" unless defined $pid1;
if ($pid1 > 0) {
  waitpid($pid1, 0);
  my $esc_job  = html_escape($job_id);
  my $esc_mode = html_escape($quality);
  print <<"SPINNER_HTML";
<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html>
<head>
<title>Line-of-Sight Path Analysis - Processing</title>
<meta http-equiv="Content-Type" content="text/html; charset=utf-8">
<style>
  body { background: #D3D3D3; color: #000; font-family: Helvetica, Arial, sans-serif; text-align: center; }
  .lr-card { margin: 48px auto; padding: 28px; max-width: 520px; background: #CCCCBB; border: 1px solid #666; border-radius: 8px; }
  .lr-spinner { margin: 0 auto; width: 48px; height: 48px; border: 5px solid #e0e0e0; border-top: 5px solid #2c5aa0; border-radius: 50%; animation: lr-spin 0.9s linear infinite; }
  \@keyframes lr-spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }
</style>
</head>
<body>
<h1>Line-of-Sight Path Analysis</h1>
<div class="lr-card" id="lr-card" data-job="$esc_job">
  <div class="lr-spinner" id="lr-spin"></div>
  <div style="font-size:17px; font-weight:bold; margin-top:16px;">Analyzing Terrain &amp; Generating Line-of-Sight Map...</div>
  <div id="lr-status" style="font-size:14px; margin-top:10px; color:#222;">Starting Line-of-Sight analysis...</div>
  <div id="lr-elapsed" style="font-size:12px; margin-top:8px; color:#555;">Elapsed: 0s (Mode: $esc_mode)</div>
</div>
<script>
(function() {
  var card = document.getElementById('lr-card');
  var jobId = card.dataset.job;
  var statusEl = document.getElementById('lr-status');
  var elapsedEl = document.getElementById('lr-elapsed');
  var spinEl = document.getElementById('lr-spin');
  var start = Date.now();
  var timer = setInterval(function() {
    var s = Math.floor((Date.now() - start) / 1000);
    elapsedEl.textContent = 'Elapsed: ' + s + 's';
  }, 1000);
  function poll() {
    fetch('/cgi-bin/linesite.cgi?poll=' + encodeURIComponent(jobId), { cache: 'no-store' })
      .then(function(r) { return r.json(); })
      .then(function(data) {
        if (data.error) {
          clearInterval(timer);
          spinEl.style.display = 'none';
          statusEl.style.color = '#a00';
          statusEl.textContent = 'Error: ' + data.error;
          return;
        }
        if (data.done) {
          clearInterval(timer);
          statusEl.textContent = 'Analysis Complete! Loading Results...';
          window.location.replace('/cgi-bin/linesite.cgi?view=' + encodeURIComponent(jobId));
          return;
        }
        if (data.status) statusEl.textContent = data.status;
        setTimeout(poll, 1000);
      })
      .catch(function() {
        setTimeout(poll, 2000);
      });
  }
  setTimeout(poll, 500);
})();
</script>
</body>
</html>
SPINNER_HTML
  exit 0;
}

POSIX::setsid();
open(STDIN,  "<", "/dev/null");
open(STDOUT, ">", "/dev/null");
open(STDERR, ">", "/dev/null");

my $pid2 = fork();
if (!defined $pid2) {
  POSIX::_exit(1);
}
if ($pid2 > 0) {
  POSIX::_exit(0);
}

## Grandchild worker runs detached in $work_dir
#
eval {
  if ($rx_ant_ht <= 0) {
    $rx_ant_ht     = 6;
    $rx_ant_ht_val = 'feet';
  }
  my ($rx_ant_ht_m, $rx_ant_ht_ft);
  if ($rx_ant_ht_val eq 'feet') {
    $rx_ant_ht_m  = sprintf "%.1f", $rx_ant_ht * 0.3048;
    $rx_ant_ht_ft = sprintf "%.1f", $rx_ant_ht;
  }
  else {
    $rx_ant_ht_m  = sprintf "%.1f", $rx_ant_ht;
    $rx_ant_ht_ft = sprintf "%.1f", $rx_ant_ht / 0.3048;
  }

  my %K_MAP = (
    "5/12"     => 0.417,
    "1/2"      => 0.500,
    "2/3"      => 0.667,
    "1.0"      => 1.000,
    "7/6"      => 1.167,
    "4/3"      => 1.333,
    "5/3"      => 1.667,
    "7/4"      => 1.750,
    "2.0"      => 2.000,
    "4.0"      => 4.000,
    "Infinity" => 100.0,
  );
  my $k_str = exists $K_MAP{$k_in} ? $k_in : '4/3';
  my $k     = sprintf "%.3f", $K_MAP{$k_str};

  if ($coverage <= 0 || $coverage > 100) {
    $coverage     = 20;
    $coverage_val = 'miles';
  }
  my ($cov_mi, $cov_km);
  if ($coverage_val eq 'miles') {
    $cov_mi = sprintf "%.1f", $coverage;
    $cov_km = sprintf "%.1f", $coverage * 1.609344;
  }
  else {
    $cov_mi = sprintf "%.1f", $coverage / 1.609344;
    $cov_km = sprintf "%.1f", $coverage;
  }

  write_status("Looking Up Transmitter Location...");
  my $primary = $active_sites[0];
  my ($state, $country, $city) = ('', 'N/A', 'N/A');
  eval {
    my $geocoder = Geo::Coder::OSM->new();
    if ($geocoder && $geocoder->can('ua') && $geocoder->ua) {
      $geocoder->ua->timeout(5);
      $geocoder->ua->agent("GBPPR-SPLAT-CGI/1.0 (+https://www.gbppr.net)");
    }
    my $result = $geocoder->reverse_geocode(lat => $primary->{lat}, lon => $primary->{lon_geo});
    if ($result && ref($result->{address}) eq 'HASH') {
      $state   = $result->{address}{state}   // '';
      $country = $result->{address}{country} // 'N/A';
      $city    = $result->{address}{city}
              // $result->{address}{town}
              // $result->{address}{village}
              // 'N/A';
    }
  };
  if (!$state) {
    $geo =~ tr/A-Za-z //csd;
    $state = $geo || 'N/A';
  }

  my %STATE_CODES = (
    "Alabama"              => "AL",
    "Alaska"               => "AK",
    "Arizona"              => "AZ",
    "Arkansas"             => "AR",
    "California"           => "CA",
    "Colorado"             => "CO",
    "Connecticut"          => "CT",
    "Delaware"             => "DE",
    "District of Columbia" => "DC",
    "Florida"              => "FL",
    "Georgia"              => "GA",
    "Hawaii"               => "HI",
    "Idaho"                => "ID",
    "Illinois"             => "IL",
    "Indiana"              => "IN",
    "Iowa"                 => "IA",
    "Kansas"               => "KS",
    "Kentucky"             => "KY",
    "Louisiana"            => "LA",
    "Maine"                => "ME",
    "Maryland"             => "MD",
    "Massachusetts"        => "MA",
    "Michigan"             => "MI",
    "Minnesota"            => "MN",
    "Mississippi"          => "MS",
    "Missouri"             => "MO",
    "Montana"              => "MT",
    "Nebraska"             => "NE",
    "Nevada"               => "NV",
    "New Hampshire"        => "NH",
    "New Jersey"           => "NJ",
    "New Mexico"           => "NM",
    "New York"             => "NY",
    "North Carolina"       => "NC",
    "North Dakota"         => "ND",
    "Ohio"                 => "OH",
    "Oklahoma"             => "OK",
    "Oregon"               => "OR",
    "Pennsylvania"         => "PA",
    "Rhode Island"         => "RI",
    "South Carolina"       => "SC",
    "South Dakota"         => "SD",
    "Tennessee"            => "TN",
    "Texas"                => "TX",
    "Utah"                 => "UT",
    "Vermont"              => "VT",
    "Virginia"             => "VA",
    "Washington"           => "WA",
    "West Virginia"        => "WV",
    "Wisconsin"            => "WI",
    "Wyoming"              => "WY",
  );
  my $state_name = $STATE_CODES{$state} // "NONE";

  my $gdal_viewshed  = find_bin('gdal_viewshed');
  my $gdal_translate = find_bin('gdal_translate');
  my $gdalwarp       = find_bin('gdalwarp');
  my $gdaldem        = find_bin('gdaldem');
  my $gdaltransform  = find_bin('gdaltransform');
  my $gdallocation   = find_bin('gdallocationinfo');
  my $gdal_fill      = find_bin('gdal_fillnodata');
  my $magick         = find_bin('convert', 'magick');

  my $has_gdal_lidar = ($gdal_viewshed && $gdal_translate && $gdalwarp && $gdaldem && $gdaltransform) ? 1 : 0;

  my @warnings;
  my ($kml_north, $kml_south, $kml_east, $kml_west);
  my ($outer_north, $outer_south, $outer_east, $outer_west);
  my $overlay_file        = '';
  my $overlay_transparent = 0;
  my $qual                = '';
  my $run_splat_outer     = 1;
  my @lidar_patches;
  my @static_plots;

  my $ua = LWP::UserAgent->new(timeout => 45, agent => "GBPPR-SPLAT-CGI/1.0 (+https://www.gbppr.net)");
  my $cc = ($k_str eq 'Infinity') ? "0" : sprintf("%.4f", 1.0 / ($k + 0));
  my %lidar_ctx = (
    ua             => $ua,
    gdaltransform  => $gdaltransform,
    gdalwarp       => $gdalwarp,
    gdal_viewshed  => $gdal_viewshed,
    gdal_translate => $gdal_translate,
    gdaldem        => $gdaldem,
    gdallocation   => $gdallocation,
    gdal_fill      => $gdal_fill,
    magick         => $magick,
    rx_ant_ht_m    => $rx_ant_ht_m,
    cc             => $cc,
  );

  ## Mode 1: Radius <= 5 mi (US) -> 100% LiDAR (unified if sites <= 10 mi apart, else per-site)
  ## Mode 2: Radius > 5 mi (US)  -> SPLAT! outer + 5-mile LiDAR near sites
  #
  if ($country eq "United States" && $has_gdal_lidar && ($cov_mi + 0) <= 5) {
    if ($max_pair_dist_mi <= 10.0) {
      my $res = run_lidar_box(\%lidar_ctx, \@active_sites, ($cov_mi + 0), 1500, "lb_all", "LOSMap-map.png", "LOSMap.png");
      if ($res->{ok}) {
        $overlay_file        = "LOSMap-map.png";
        $overlay_transparent = 1;
        $kml_north           = $res->{north};
        $kml_south           = $res->{south};
        $kml_east            = $res->{east};
        $kml_west            = $res->{west};
        $outer_north         = $kml_north;
        $outer_south         = $kml_south;
        $outer_east          = $kml_east;
        $outer_west          = $kml_west;
        $run_splat_outer     = 0;
        push @static_plots, { file => "LOSMap.png", title => "Combined Coverage" } if -f "LOSMap.png";
        $qual = $res->{used_dsm}
          ? sprintf("USGS 3DEP 2m LiDAR DSM w/ Buildings & Trees (%.1fm/px)", $res->{res_m})
          : sprintf("USGS 3DEP Bare-Earth LiDAR DTM (%.1fm/px)", $res->{res_m});
        if (!$res->{used_dsm} && $res->{dsm_err}) {
          push @warnings, "<p><font color=\"#8a4500\"><b>Notice: 2m LiDAR DSM unavailable (" . html_escape($res->{dsm_err}) . "); using USGS 3DEP bare-earth LiDAR DTM instead.</b></font></p>\n";
        }
        if (open(my $kfh, ">", "LOSMap.kml")) {
          print {$kfh} "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
                     . "<kml xmlns=\"http://www.opengis.net/kml/2.2\">\n"
                     . "<GroundOverlay><name>LiDAR Line-of-Sight Coverage</name>\n"
                     . "<Icon><href>LOSMap-map.png</href></Icon>\n"
                     . "<LatLonBox><north>$kml_north</north><south>$kml_south</south>"
                     . "<east>$kml_east</east><west>$kml_west</west></LatLonBox>\n"
                     . "</GroundOverlay></kml>\n";
          close($kfh);
        }
      }
      else {
        push @warnings, "<p><font color=\"#8a4500\"><b>Notice: LiDAR elevation fetch/processing failed (" . html_escape($res->{err}) . "); falling back to SPLAT! SDF terrain.</b></font></p>\n";
      }
    }
    else {
      my $all_ok  = 1;
      my $any_dsm = 0;
      my @tmp_patches;
      my @tmp_statics;
      for my $i (0 .. $#active_sites) {
        my $s     = $active_sites[$i];
        my $png   = "lidar_s${i}.png";
        my $stpng = "LOSMap_s${i}.png";
        my $res   = run_lidar_box(\%lidar_ctx, [$s], ($cov_mi + 0), 1200, "lb_s${i}", $png, $stpng);
        if (!$res->{ok}) {
          $all_ok = 0;
          push @warnings, "<p><font color=\"#8a4500\"><b>Notice: LiDAR failed for $s->{name} (" . html_escape($res->{err}) . "); falling back to SPLAT! SDF terrain.</b></font></p>\n";
          last;
        }
        $any_dsm ||= $res->{used_dsm};
        push @tmp_statics, { file => $stpng, title => $s->{name} } if -f $stpng;
        push @tmp_patches, {
          file  => $png,
          north => $res->{north},
          south => $res->{south},
          east  => $res->{east},
          west  => $res->{west},
          c_lat => $s->{lat},
          c_lon => $s->{lon_geo},
          r_km  => sprintf("%.4f", $cov_km + 0),
          draw  => 1,
        };
      }
      if ($all_ok && @tmp_patches) {
        @lidar_patches   = @tmp_patches;
        @static_plots    = @tmp_statics;
        $run_splat_outer = 0;
        $qual = $any_dsm
          ? "Per-Site USGS 3DEP 2m LiDAR DSM (Buildings & Trees)"
          : "Per-Site USGS 3DEP Bare-Earth LiDAR DTM";
        $kml_north = $lidar_patches[0]{north};
        $kml_south = $lidar_patches[0]{south};
        $kml_east  = $lidar_patches[0]{east};
        $kml_west  = $lidar_patches[0]{west};
        for my $p (@lidar_patches) {
          $kml_north = $p->{north} if $p->{north} > $kml_north;
          $kml_south = $p->{south} if $p->{south} < $kml_south;
          $kml_east  = $p->{east}  if $p->{east}  > $kml_east;
          $kml_west  = $p->{west}  if $p->{west}  < $kml_west;
        }
      }
      else {
        unlink $_->{file} for @tmp_patches;
        unlink $_->{file} for @tmp_statics;
      }
    }
  }

  ## SPLAT! SDF Workflow (Outer >5 mi coverage, non-US, or fallback)
  #
  if ($run_splat_outer) {
    my ($cities, $counties) = ("", "");
    if ($country eq "United States" && $state_name ne "NONE") {
      $cities   = "$state_name.dat";
      $counties = "$state_name.co.dat";
    }
    my @extra_geo_args;
    if ($cities ne "" && -f "$splatdir/$cities") {
      push @extra_geo_args, "-s", "$splatdir/$cities";
    }
    if ($counties ne "" && -f "$splatdir/$counties") {
      push @extra_geo_args, "-b", "$splatdir/$counties";
    }

    my @qth_files;
    for my $s (@active_sites) {
      open(my $qth_fh, ">", $s->{qth_file}) or die "Can't open $s->{qth_file}: $!\n";
      print {$qth_fh} "$s->{name}\n$s->{lat}\n$s->{lon}\n$s->{ht_ft}\n";
      close($qth_fh) or die "Can't close $s->{qth_file}: $!\n";
      push @qth_files, $s->{qth_file};
    }

    my $use_hd     = ($country eq "United States" && $quality eq "High / Slow" && -d $splatdirhd) ? 1 : 0;
    my $active_dir = $use_hd ? $splatdirhd : $splatdir;
    my @hd_args    = $use_hd ? ("-hd", "-sdelim", "_") : ();
    $qual          = $use_hd
      ? "SRTMv3 1 Arc-Second Resolution (HD)"
      : "SRTMv3 3 Arc-Second Resolution (Standard)";

    if ($country eq "United States") {
      my %seen_tile;
      for my $s (@active_sites) {
        my $check = $use_hd
          ? sprintf("%s/%d_%d_%d_%d-hd.sdf", $splatdirhd, $s->{lat_d}, ($s->{lat_d} + 1), $s->{lon_d}, ($s->{lon_d} + 1))
          : sprintf("%s/%d_%d_%d_%d.sdf",    $splatdir,   $s->{lat_d}, ($s->{lat_d} + 1), $s->{lon_d}, ($s->{lon_d} + 1));
        next if $seen_tile{$check}++;
        if (!-f $check) {
          push @warnings, "<p><font color=\"red\"><b>Elevation Data Unavailable for: " . html_escape($check) . " ($s->{name})</b></font></p>\n";
        }
      }
    }

    if (@active_sites >= 2) {
      for my $i (1 .. $#active_sites) {
        my ($dist_from_p) = great_circle_dist_bearing($primary->{lat}, $primary->{lon_geo}, $active_sites[$i]{lat}, $active_sites[$i]{lon_geo});
        if ($dist_from_p > ($cov_mi + 0)) {
          push @warnings, sprintf(
            "<p><font color=\"#8a4500\"><b>Notice: %s is %.1f mi from %s (outside the %.1f mi SPLAT! map radius centered on %s). Increase Coverage Radius above %.0f mi to include both sites in the outer SPLAT! plot.</b></font></p>\n",
            html_escape($active_sites[$i]{name}), $dist_from_p, html_escape($primary->{name}), $cov_mi, html_escape($primary->{name}), $dist_from_p + 5
          );
        }
      }
    }

    write_status("Generating Line-of-Sight Plot (1/2)...");
    run_quiet(
      $splat, @hd_args,
      "-t", @qth_files,
      "-c", $rx_ant_ht_ft, "-R", $cov_mi, "-m", $k,
      "-png", "-o", "LOSMap", "-sc", "-imperial", "-kml",
      "-d", $active_dir, @extra_geo_args
    );
    if (!-f "LOSMap.png") {
      push @warnings, "<p><font color=\"red\"><b>SPLAT! did not generate LOSMap.png. Verify elevation data and coordinates.</b></font></p>\n";
    }
    else {
      push @static_plots, { file => "LOSMap.png", title => "SPLAT! Coverage" };
    }

    write_status("Generating Line-of-Sight Map Overlay (2/2)...");
    run_quiet(
      $splat, @hd_args,
      "-t", @qth_files,
      "-c", $rx_ant_ht_ft, "-R", $cov_mi, "-m", $k,
      "-ngs", "-png", "-o", "LOSMap-ngs", "-sc", "-imperial", "-kml",
      "-d", $active_dir
    );

    my $kml_src = (-f "LOSMap-ngs.kml") ? "LOSMap-ngs.kml" : "LOSMap.kml";
    if (-f $kml_src && open(my $kml_fh, "<", $kml_src)) {
      local $/ = undef;
      my $kml = <$kml_fh>;
      close($kml_fh);
      ($outer_north) = $kml =~ m{<north>\s*([-+]?\d+(?:\.\d+)?)\s*</north>}i;
      ($outer_south) = $kml =~ m{<south>\s*([-+]?\d+(?:\.\d+)?)\s*</south>}i;
      ($outer_east)  = $kml =~ m{<east>\s*([-+]?\d+(?:\.\d+)?)\s*</east>}i;
      ($outer_west)  = $kml =~ m{<west>\s*([-+]?\d+(?:\.\d+)?)\s*</west>}i;
      ($kml_north, $kml_south, $kml_east, $kml_west) = ($outer_north, $outer_south, $outer_east, $outer_west);
    }

    if (!-f "LOSMap.kml" && -f "LOSMap-ngs.kml") {
      move("LOSMap-ngs.kml", "LOSMap.kml");
    }
    elsif (-f "LOSMap.kml" && -f "LOSMap-ngs.kml") {
      unlink "LOSMap-ngs.kml";
    }

    $overlay_file = "LOSMap-ngs.png";
    if (-f $overlay_file && defined $outer_north && defined $outer_south && defined $outer_east && defined $outer_west) {
      write_status("Preparing Map Overlay Image...");
      my $src_png = $overlay_file;

      if ($gdal_translate && $gdalwarp) {
        my $rc1 = run_quiet(
          $gdal_translate, "-of", "GTiff",
          "-a_srs", "EPSG:4326",
          "-a_ullr", $outer_west, $outer_north, $outer_east, $outer_south,
          $overlay_file, "overlay_4326.tif"
        );
        if ($rc1 == 0 && -f "overlay_4326.tif") {
          my $rc2 = run_quiet(
            $gdalwarp, "-multi", "-wo", "NUM_THREADS=ALL_CPUS", "-t_srs", "EPSG:3857", "-r", "near",
            "-te_srs", "EPSG:4326",
            "-te", $outer_west, $outer_south, $outer_east, $outer_north,
            "-overwrite", "overlay_4326.tif", "overlay_3857.tif"
          );
          if ($rc2 == 0 && -f "overlay_3857.tif") {
            my $rc3 = run_quiet($gdal_translate, "-of", "PNG", "overlay_3857.tif", "LOSMap-3857.png");
            if ($rc3 == 0 && -f "LOSMap-3857.png") {
              $src_png = "LOSMap-3857.png";
            }
          }
        }
      }

      if ($magick) {
        my $bg_color = "white";
        if (open(my $ph, "-|", $magick, $src_png, "-format", "%[pixel:p{4,4}]", "info:")) {
          my $px = <$ph>;
          close($ph);
          if (defined $px) {
            chomp $px;
            $px =~ s/^\s+|\s+$//g;
            $bg_color = $px if $px =~ /\A(s?rgba?\([^)]+\)|#[0-9a-fA-F]+|[a-zA-Z]+)\z/;
          }
        }

        my $rc4 = run_quiet($magick, $src_png, "-fuzz", "4%", "-transparent", $bg_color, "-transparent", "white", "LOSMap-map.png");
        if ($rc4 == 0 && -f "LOSMap-map.png") {
          $overlay_file        = "LOSMap-map.png";
          $overlay_transparent = 1;
        }
        else {
          $overlay_file = $src_png;
        }
      }
      else {
        $overlay_file = $src_png;
      }

      unlink "overlay_4326.tif", "overlay_3857.tif";
      if ($overlay_file eq "LOSMap-map.png") {
        unlink "LOSMap-ngs.png", "LOSMap-3857.png";
      }
      elsif ($overlay_file eq "LOSMap-3857.png") {
        unlink "LOSMap-ngs.png";
      }
    }

    ## Hybrid Enhancement: When US radius > 5 mi, generate crisp 5-mi LiDAR inner circles per site
    #
    if ($country eq "United States" && $has_gdal_lidar && ($cov_mi + 0) > 5 && -f $overlay_file) {
      my $inner_mi = 5.0;
      my $inner_km = $inner_mi * 1.609344;
      my $any_dsm  = 0;
      my $any_ok   = 0;

      if ($max_pair_dist_mi <= 10.0) {
        my $res = run_lidar_box(\%lidar_ctx, \@active_sites, $inner_mi, 1200, "lb_inner", "lidar_inner.png", "");
        if ($res->{ok}) {
          $any_ok  = 1;
          $any_dsm = $res->{used_dsm};
          for my $s (@active_sites) {
            push @lidar_patches, {
              file  => "lidar_inner.png",
              north => $res->{north},
              south => $res->{south},
              east  => $res->{east},
              west  => $res->{west},
              c_lat => $s->{lat},
              c_lon => $s->{lon_geo},
              r_km  => sprintf("%.4f", $inner_km),
              draw  => ($s == $active_sites[0]) ? 1 : 0,
            };
          }
        }
        else {
          push @warnings, "<p><font color=\"#8a4500\"><b>Notice: 5-mile inner LiDAR pass skipped (" . html_escape($res->{err}) . "); showing full SPLAT! SDF coverage.</b></font></p>\n";
        }
      }
      else {
        for my $i (0 .. $#active_sites) {
          my $s   = $active_sites[$i];
          my $png = "lidar_s${i}.png";
          my $res = run_lidar_box(\%lidar_ctx, [$s], $inner_mi, 1000, "lb_s${i}", $png, "");
          if ($res->{ok}) {
            $any_ok   = 1;
            $any_dsm ||= $res->{used_dsm};
            push @lidar_patches, {
              file  => $png,
              north => $res->{north},
              south => $res->{south},
              east  => $res->{east},
              west  => $res->{west},
              c_lat => $s->{lat},
              c_lon => $s->{lon_geo},
              r_km  => sprintf("%.4f", $inner_km),
              draw  => 1,
            };
          }
          else {
            push @warnings, "<p><font color=\"#8a4500\"><b>Notice: 5-mile inner LiDAR skipped for $s->{name} (" . html_escape($res->{err}) . ").</b></font></p>\n";
          }
        }
      }

      if ($any_ok) {
        $qual .= $any_dsm
          ? " + 5-mi 3DEP 2m LiDAR DSM (Near)"
          : " + 5-mi 3DEP Bare-Earth LiDAR (Near)";
        for my $p (@lidar_patches) {
          $kml_north = $p->{north} if !defined $kml_north || $p->{north} > $kml_north;
          $kml_south = $p->{south} if !defined $kml_south || $p->{south} < $kml_south;
          $kml_east  = $p->{east}  if !defined $kml_east  || $p->{east}  > $kml_east;
          $kml_west  = $p->{west}  if !defined $kml_west  || $p->{west}  < $kml_west;
        }
      }
    }
  }

  ## Build pairwise site-to-site distance/bearing summary (when 2+ sites active)
  #
  my $link_table_html = '';
  if (@active_sites >= 2) {
    $link_table_html  = "<p><b>Site-to-Site Path Summary</b></p>\n";
    $link_table_html .= "<table border=\"1\" cellspacing=\"0\" cellpadding=\"5\" style=\"margin:6px auto 14px auto; border-collapse:collapse; background:#CCCCBB; font-family:Helvetica,Arial,sans-serif; font-size:12px;\">\n";
    $link_table_html .= "<tr bgcolor=\"#b8b8b8\"><th>From</th><th>To</th><th>Distance</th><th>Forward Bearing</th><th>Reverse Bearing</th></tr>\n";
    for my $i (0 .. $#active_sites - 1) {
      for my $j ($i + 1 .. $#active_sites) {
        my $a = $active_sites[$i];
        my $b = $active_sites[$j];
        my ($d_mi, $d_km, $fwd) = great_circle_dist_bearing($a->{lat}, $a->{lon_geo}, $b->{lat}, $b->{lon_geo});
        my (undef, undef, $rev)  = great_circle_dist_bearing($b->{lat}, $b->{lon_geo}, $a->{lat}, $a->{lon_geo});
        $link_table_html .= sprintf(
          "<tr><td><b>%s</b></td><td><b>%s</b></td><td align=\"right\">%.2f mi (%.2f km)</td><td align=\"center\">%s&deg;</td><td align=\"center\">%s&deg;</td></tr>\n",
          html_escape($a->{name}),
          html_escape($b->{name}),
          $d_mi, $d_km,
          format_deg($fwd),
          format_deg($rev)
        );
      }
    }
    $link_table_html .= "</table>\n";
  }

  ## Build LOS color legend swatches matching the active number of sites (1..4)
  #
  my @site_labels = map { $_->{short_label} } @active_sites;
  my $num_sites   = scalar(@site_labels);
  my @los_swatches;
  if ($num_sites >= 1) {
    push @los_swatches, { label => $site_labels[0], hex => "#00FF00", fg => "#000000" };
  }
  if ($num_sites >= 2) {
    push @los_swatches, { label => $site_labels[1], hex => "#00FFFF", fg => "#000000" };
  }
  if ($num_sites >= 3) {
    push @los_swatches, { label => $site_labels[2], hex => "#9370DB", fg => "#000000" };
  }
  if ($num_sites >= 4) {
    push @los_swatches, { label => $site_labels[3], hex => "#FF8247", fg => "#000000" };
  }
  if ($num_sites >= 2) {
    push @los_swatches, { label => "$site_labels[0] + $site_labels[1]", hex => "#FFFF00", fg => "#000000" };
  }
  if ($num_sites >= 3) {
    push @los_swatches, { label => "$site_labels[0] + $site_labels[2]", hex => "#FFC0CB", fg => "#000000" };
  }
  if ($num_sites >= 4) {
    push @los_swatches, { label => "$site_labels[0] + $site_labels[3]", hex => "#ADFF2F", fg => "#000000" };
  }
  if ($num_sites >= 3) {
    push @los_swatches, { label => "$site_labels[1] + $site_labels[2]", hex => "#FFA500", fg => "#000000" };
  }
  if ($num_sites >= 4) {
    push @los_swatches, { label => "$site_labels[1] + $site_labels[3]", hex => "#C1FFC1", fg => "#000000" };
    push @los_swatches, { label => "$site_labels[2] + $site_labels[3]", hex => "#00CED1", fg => "#000000" };
  }
  if ($num_sites >= 3) {
    push @los_swatches, { label => "$site_labels[0]+$site_labels[1]+$site_labels[2]", hex => "#006400", fg => "#ffffff" };
  }
  if ($num_sites >= 4) {
    push @los_swatches, { label => "$site_labels[0]+$site_labels[1]+$site_labels[3]", hex => "#FFEBCD", fg => "#000000" };
    push @los_swatches, { label => "$site_labels[0]+$site_labels[2]+$site_labels[3]", hex => "#00FA9A", fg => "#000000" };
    push @los_swatches, { label => "$site_labels[1]+$site_labels[2]+$site_labels[3]", hex => "#D2B48C", fg => "#000000" };
    push @los_swatches, { label => "All 4 Sites", hex => "#EEC900", fg => "#000000" };
  }

  my $legend_table_html = "<table border=\"1\" cellspacing=\"0\" cellpadding=\"4\" style=\"margin:8px auto; border-collapse:collapse; font-family:Helvetica,Arial,sans-serif; font-size:11px;\"><tr>\n";
  my $half = (@los_swatches > 8) ? int((@los_swatches + 1) / 2) : scalar(@los_swatches);
  for my $i (0 .. $#los_swatches) {
    $legend_table_html .= "</tr><tr>\n" if ($i > 0 && $i == $half && @los_swatches > 8);
    my $sw = $los_swatches[$i];
    $legend_table_html .= "  <td bgcolor=\"$sw->{hex}\" align=\"center\"><font color=\"$sw->{fg}\" size=\"1\"><b>" . html_escape($sw->{label}) . "</b></font></td>\n";
  }
  $legend_table_html .= "</tr></table>\n";

  my $dcf_data_str     = join(',', map { "$_->{label}|$_->{hex}|$_->{fg}" } @los_swatches);
  my $sites_data_str   = join(';', map { "$_->{name}|$_->{lat}|$_->{lon_geo}" } @active_sites);
  my $patches_data_str = join(';', map {
    join('|', "$work_dir/$_->{file}", $_->{south}, $_->{west}, $_->{north}, $_->{east}, $_->{c_lat}, $_->{c_lon}, $_->{r_km}, ($_->{draw} // 1))
  } @lidar_patches);

  ## Build final results web page atomically into page.html
  #
  my $esc_dir = html_escape($work_dir);
  open(my $page_fh, ">", "page.html.tmp") or die "Can't open page.html.tmp: $!\n";
  print {$page_fh} <<'WEB_HEAD';
<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html>
<head>
<title>Line-of-Sight Path Analysis Results</title>
<meta http-equiv="Content-Type" content="text/html; charset=utf-8">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  .lr-tabs { margin: 16px auto 0 auto; max-width: 960px; text-align: center; }
  .lr-tab-btn { background: #b8b8b8; border: 1px solid #666; border-bottom: none; padding: 8px 16px; cursor: pointer; font-family: Helvetica, Arial, sans-serif; font-weight: bold; font-size: 14px; margin: 0 2px; border-radius: 6px 6px 0 0; }
  .lr-tab-btn.active { background: #CCCCBB; border-color: #333; }
  .lr-tab-panel { display: none; max-width: 960px; margin: 0 auto; background: #CCCCBB; border: 1px solid #666; padding: 12px; text-align: center; }
  .lr-tab-panel.active { display: block; }
  .lr-controls { margin-bottom: 10px; font-family: Helvetica, Arial, sans-serif; font-size: 13px; display: flex; flex-wrap: wrap; gap: 12px; justify-content: center; align-items: center; }
  #lrloss-map { width: 100%; height: 600px; border: 1px solid #555; background: #e5e5e5; }
  #lrloss-map.hide-labels .tx-site-label { display: none; }
  #shot-preview { max-width: 100%; border: 1px solid #444; background: #fff; margin-top: 8px; }
  .lr-btn { background: #2c5aa0; color: #fff; border: none; padding: 7px 14px; border-radius: 4px; cursor: pointer; font-weight: bold; text-decoration: none; display: inline-block; font-family: Helvetica, Arial, sans-serif; font-size: 13px; }
  .lr-btn:hover { background: #1e4278; }
  .tx-site-label { background: rgba(255,255,255,0.90); border: 1px solid #cc0000; border-radius: 4px; color: #990000; font-family: Helvetica, Arial, sans-serif; font-size: 12px; font-weight: bold; padding: 3px 6px; white-space: nowrap; box-shadow: 1px 1px 3px rgba(0,0,0,0.4); }
  .ring-label { background: rgba(255,255,255,0.80); border: 1px solid #444; border-radius: 3px; color: #111; font-family: Helvetica, Arial, sans-serif; font-size: 10px; font-weight: bold; padding: 1px 4px; white-space: nowrap; }
</style>
</head>
<body bgcolor="#D3D3D3" text="#000000" link="blue">
<font face="Helvetica">
<center><h1>Line-of-Sight Path Analysis Results</h1></center>
<blockquote>
WEB_HEAD

  print {$page_fh} $_ for @warnings;

  for my $s (@active_sites) {
    my $esc_name    = html_escape($s->{name});
    my $esc_lat_abs = html_escape($s->{lat_abs});
    my $esc_lon_abs = html_escape($s->{lon_abs});
    my $esc_lat_dir = html_escape($s->{lat_dir});
    my $esc_lon_dir = html_escape($s->{lon_dir});

    if ($run_splat_outer && -f $s->{report_file} && open(my $rep_fh, "<", $s->{report_file})) {
      local $/ = undef;
      my $report = <$rep_fh>;
      close($rep_fh);

      print {$page_fh} "<b><u>$esc_name</u></b><br><br>\n";
      print {$page_fh} "<blockquote>\n";
      print {$page_fh} "<table border=\"0\" cellpadding=\"2\">\n";
      print {$page_fh} "<tr>\n<td bgcolor=\"#CCCCBB\">\n<pre>\n";
	  #print {$page_fh} "<b>   User Supplied Site Location :</b> <font color=\"blue\">$esc_lat_abs</font> $esc_lat_dir / <font color=\"blue\">$esc_lon_abs</font> $esc_lon_dir\n";
	  if (defined $s->{lidar_elev_ft}) {
	    my $elev_lbl = $s->{lidar_is_dsm} ? "LiDAR 2m Surface Elevation   :" : "3DEP LiDAR Terrain Elevation :";
		#print {$page_fh} "<b>  $elev_lbl</b> <font color=\"blue\">" . html_escape($s->{lidar_elev_ft}) . "</font> feet (" . html_escape($s->{lidar_elev_m}) . " meters) AMSL<br>\n";
	  }
      print {$page_fh} $report;
	  print {$page_fh} "</pre>\n</td></tr></table></blockquote><br>\n";
    }
    else {
      print {$page_fh} "<b><u>$esc_name</u></b><br><br>\n";
      print {$page_fh} "<blockquote>\n";
      print {$page_fh} "<table border=\"0\" cellpadding=\"2\">\n";
      print {$page_fh} "<tr>\n<td bgcolor=\"#CCCCBB\">\n<pre>\n";
	  #print {$page_fh} "<b>   User Supplied Site Location :</b> <font color=\"blue\">$esc_lat_abs</font> $esc_lat_dir / <font color=\"blue\">$esc_lon_abs</font> $esc_lon_dir\n";
      if (defined $s->{lidar_elev_ft}) {
        my $amsl_ft = sprintf("%.1f", $s->{lidar_elev_ft} + $s->{ht_ft});
        my $amsl_m  = sprintf("%.1f", $s->{lidar_elev_m}  + $s->{ht_m});
        print {$page_fh} "<b>          LiDAR Base Elevation :</b> <font color=\"blue\">" . html_escape($s->{lidar_elev_ft}) . "</font> feet (" . html_escape($s->{lidar_elev_m}) . " meters) AMSL\n";
        print {$page_fh} "<b>                Antenna Height :</b> <font color=\"blue\">" . html_escape($s->{ht_ft}) . "</font> feet (" . html_escape($s->{ht_m}) . " m) AGL / <font color=\"blue\">$amsl_ft</font> feet ($amsl_m m) AMSL\n";
      }
      else {
        print {$page_fh} "<b>                Antenna Height :</b> <font color=\"blue\">" . html_escape($s->{ht_ft}) . "</font> feet (" . html_escape($s->{ht_m}) . " m) AGL\n";
      }
	  print {$page_fh} "</pre>\n</td></tr></table></blockquote><br>\n";
    }
  }

  print {$page_fh} "<blockquote><table border=\"0\" cellpadding=\"2\">";
  print {$page_fh} "<tr><td bgcolor=\"#CCCCBB\">\n<pre>";
  print {$page_fh} "<b>K-Factor :</b> <font color=\"blue\">" . html_escape($k_str) . "</font><br><b>  Radius :</b> <font color=\"blue\">" . html_escape($cov_mi) . "</font> miles (" . html_escape($cov_km) . " km)<br>";
  print {$page_fh} "<b>  Region :</b> <font color=\"blue\">" . html_escape("$country ($city, $state)") . "</font><br><b> Terrain :</b> <font color=\"blue\">" . html_escape($qual) . "</font></b>\n";
  print {$page_fh} "</pre>\n</td></tr></table></blockquote><br>\n";

  print {$page_fh} "<center>\n";
  print {$page_fh} $link_table_html;
  print {$page_fh} "<b>Approximate Line-of-Sight Radio Coverage with <font color=\"blue\">" . html_escape($rx_ant_ht_ft) . "</font> ft (" . html_escape($rx_ant_ht_m) . " m) Receive Antenna Height<br>";

  my $has_outer_overlay = ($overlay_file ne '' && -f $overlay_file && defined $outer_north && defined $outer_south && defined $outer_east && defined $outer_west) ? 1 : 0;
  my $has_map_overlay   = ($has_outer_overlay || (@lidar_patches > 0 && defined $kml_north)) ? 1 : 0;
  if ($has_map_overlay) {
    my $esc_overlay = $has_outer_overlay ? "$esc_dir/" . html_escape($overlay_file) : '';
    my $esc_meta    = html_escape("Site 1: $primary->{lat}, $primary->{lon_geo} | K: $k_str | Radius: $cov_mi mi | Rx Ht: $rx_ant_ht_ft ft | $qual | GBPPR RadLab");
    my $def_base    = ($country eq "United States") ? "usgs" : "esri";
    print {$page_fh} qq{<div class="lr-tabs" id="lrloss-app"\n};
    print {$page_fh} qq{  data-overlay="$esc_overlay"\n};
    print {$page_fh} qq{  data-transparent="$overlay_transparent"\n};
    print {$page_fh} qq{  data-outer-north="} . html_escape($outer_north // $kml_north) . qq{"\n};
    print {$page_fh} qq{  data-outer-south="} . html_escape($outer_south // $kml_south) . qq{"\n};
    print {$page_fh} qq{  data-outer-east="}  . html_escape($outer_east  // $kml_east)  . qq{"\n};
    print {$page_fh} qq{  data-outer-west="}  . html_escape($outer_west  // $kml_west)  . qq{"\n};
    print {$page_fh} qq{  data-patches="}     . html_escape($patches_data_str)          . qq{"\n};
    print {$page_fh} qq{  data-north="}       . html_escape($kml_north)                 . qq{"\n};
    print {$page_fh} qq{  data-south="}       . html_escape($kml_south)                 . qq{"\n};
    print {$page_fh} qq{  data-east="}        . html_escape($kml_east)                  . qq{"\n};
    print {$page_fh} qq{  data-west="}        . html_escape($kml_west)                  . qq{"\n};
    print {$page_fh} qq{  data-lat="}         . html_escape($primary->{lat})            . qq{"\n};
    print {$page_fh} qq{  data-lon="}         . html_escape($primary->{lon_geo})        . qq{"\n};
    print {$page_fh} qq{  data-cov-mi="}      . html_escape($cov_mi)                    . qq{"\n};
    print {$page_fh} qq{  data-cov-km="}      . html_escape($cov_km)                    . qq{"\n};
    print {$page_fh} qq{  data-sites="}       . html_escape($sites_data_str)            . qq{"\n};
    print {$page_fh} qq{  data-meta="$esc_meta"\n};
    print {$page_fh} qq{  data-dcf="}         . html_escape($dcf_data_str)              . qq{"\n};
    print {$page_fh} qq{  data-default-base="$def_base">\n};
    print {$page_fh} <<'MAP_HTML';
  <button type="button" class="lr-tab-btn active" data-tab="map" onclick="lrSwitchTab('map')">Interactive Topo Map</button>
  <button type="button" class="lr-tab-btn" data-tab="static" onclick="lrSwitchTab('static')">Static Plot</button>
  <button type="button" class="lr-tab-btn" data-tab="shot" onclick="lrCaptureAndShow()">Screenshot (JPEG)</button>
</div>
<div id="tab-map" class="lr-tab-panel active">
  <div class="lr-controls">
    <label>Opacity: <input type="range" id="lr-opacity" min="0" max="100" value="65"> <span id="lr-opacity-val">65%</span></label>
    <label><input type="checkbox" id="lr-show-labels" checked> Show Site Labels</label>
MAP_HTML
    if (@active_sites == 1) {
      print {$page_fh} "    <label><input type=\"checkbox\" class=\"lr-ring-chk\" data-site-idx=\"0\"> Show Range Rings</label>\n";
    }
    else {
      print {$page_fh} "    <span>Range Rings:\n";
      for my $idx (0 .. $#active_sites) {
        my $lbl = html_escape($active_sites[$idx]{short_label});
        print {$page_fh} "      <label><input type=\"checkbox\" class=\"lr-ring-chk\" data-site-idx=\"$idx\"> $lbl</label>\n";
      }
      print {$page_fh} "    </span>\n";
    }
    if (@active_sites >= 2) {
      print {$page_fh} "    <label><input type=\"checkbox\" id=\"lr-show-links\"> Show Site Links</label>\n";
    }
    print {$page_fh} <<'MAP_HTML_CONT';
    <label><input type="checkbox" id="lr-shot-ck" checked> Color Key in JPEG</label>
    <button type="button" class="lr-btn" onclick="lrCaptureAndShow()">Save JPEG</button>
  </div>
  <div id="lrloss-map"></div>
  <div style="font-family:Helvetica,Arial,sans-serif; font-size:12px; color:#333; margin-top:5px;">
    Tip: Click anywhere on the map to measure distance and bearing from active transmitter sites.
  </div>
  <div style="margin-top:8px;">
    <b>Map Coverage Colors</b>
MAP_HTML_CONT
    print {$page_fh} $legend_table_html;
    print {$page_fh} <<'MAP_HTML2';
  </div>
</div>
<div id="tab-static" class="lr-tab-panel">
MAP_HTML2
  }

  print {$page_fh} "<p><b>Map Coverage Colors</b></p>\n$legend_table_html";
  for my $sp (@static_plots) {
    my $esc_st_file  = html_escape($sp->{file});
    my $esc_st_title = html_escape($sp->{title});
    print {$page_fh} "<p><b>$esc_st_title</b><br><a href=\"$esc_dir/$esc_st_file\"><img src=\"$esc_dir/$esc_st_file\" height=\"480\" width=\"640\"></a></p>\n";
  }
  if (-f "LOSMap.kml") {
    print {$page_fh} "<p><a href=\"$esc_dir/LOSMap.kml\"><font face=\"Helvetica\"><b>Google Earth KML File</b></font></a></p>\n";
  }

  if ($has_map_overlay) {
    print {$page_fh} <<'SHOT_HTML';
</div>
<div id="tab-shot" class="lr-tab-panel">
  <div class="lr-controls">
    <a id="shot-download" class="lr-btn" href="#" download="LOSMap-topo.jpg">Download JPEG</a>
    <button type="button" class="lr-btn" onclick="lrCaptureAndShow()">Re-capture Current Map View</button>
  </div>
  <div id="shot-status" style="font-family:Helvetica,Arial,sans-serif; font-size:13px; color:#333;"></div>
  <img id="shot-preview" alt="Map Screenshot Preview">
</div>
<script>
(function() {
  var app = document.getElementById('lrloss-app');
  if (!app || typeof L === 'undefined') return;
  var bounds = L.latLngBounds([parseFloat(app.dataset.south), parseFloat(app.dataset.west)], [parseFloat(app.dataset.north), parseFloat(app.dataset.east)]);
  var outerBounds = L.latLngBounds([parseFloat(app.dataset.outerSouth), parseFloat(app.dataset.outerWest)], [parseFloat(app.dataset.outerNorth), parseFloat(app.dataset.outerEast)]);
  var sites = (app.dataset.sites || '').split(';').filter(Boolean).map(function(item) {
    var p = item.split('|');
    return { name: p[0], lat: parseFloat(p[1]), lon: parseFloat(p[2]) };
  });
  var lidarPatches = (app.dataset.patches || '').split(';').filter(Boolean).map(function(item) {
    var p = item.split('|');
    return {
      url: p[0],
      south: parseFloat(p[1]), west: parseFloat(p[2]),
      north: parseFloat(p[3]), east: parseFloat(p[4]),
      cLat: parseFloat(p[5]), cLon: parseFloat(p[6]),
      rKm: parseFloat(p[7]), draw: p[8] !== '0'
    };
  });
  var covMi = parseFloat(app.dataset.covMi || '20');
  var covKm = parseFloat(app.dataset.covKm || '32.2');

  var baseLayers = {
    "USGS US Topo": L.tileLayer('https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}', { maxZoom: 16, crossOrigin: 'anonymous', attribution: 'USGS The National Map' }),
    "USGS Imagery + Labels": L.layerGroup([
      L.tileLayer('https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}', { maxZoom: 16, crossOrigin: 'anonymous', attribution: 'USGS The National Map' }),
      L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, crossOrigin: 'anonymous', attribution: 'Esri' }),
      L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, crossOrigin: 'anonymous', attribution: 'Esri' })
    ]),
    "Esri World Imagery": L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, crossOrigin: 'anonymous', attribution: 'Esri, Maxar, Earthstar Geographics' }),
    "Esri World Topo": L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, crossOrigin: 'anonymous', attribution: 'Esri, HERE, Garmin' }),
    "OpenStreetMap": L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, crossOrigin: 'anonymous', attribution: '&copy; OpenStreetMap contributors' })
  };
  var activeBase = (app.dataset.defaultBase === 'usgs') ? baseLayers["Esri World Imagery"] : baseLayers["Esri World Topo"];
  var map = L.map('lrloss-map', { layers: [activeBase] });
  map.fitBounds(bounds);
  map.on('baselayerchange', function(e) { activeBase = e.layer; });
  L.control.layers(baseLayers, null, { collapsed: false }).addTo(map);
  L.control.scale({ imperial: true, metric: true }).addTo(map);

  sites.forEach(function(s) {
    var marker = L.circleMarker([s.lat, s.lon], {
      radius: 6, color: '#ffffff', weight: 2, fillColor: '#ff2222', fillOpacity: 1
    }).addTo(map);
    marker.bindTooltip(s.name, {
      permanent: true, direction: 'right', offset: [10, 0], className: 'tx-site-label'
    });
    marker.bindPopup('<b>' + s.name + '</b><br>' + s.lat.toFixed(6) + ', ' + s.lon.toFixed(6));
  });

  // Concentric range rings per active site
  var ringColors = ['#222222', '#005577', '#4B0082', '#8B3A00'];
  var siteRings = sites.map(function(s, sIdx) {
    var grp = L.layerGroup();
    var items = [];
    var color = ringColors[sIdx % ringColors.length];
    if (covKm > 0) {
      [0.25, 0.5, 0.75, 1.0].forEach(function(frac) {
        var rMeters = covKm * 1000 * frac;
        var labelTxt = (sites.length > 1 ? ('S' + (sIdx + 1) + ': ') : '') + (covMi * frac).toFixed(1) + ' mi';
        var circle = L.circle([s.lat, s.lon], {
          radius: rMeters, color: color, weight: 1.5, dashArray: '5, 5', fill: false, interactive: false
        });
        circle.addTo(grp);
        var northLat = s.lat + (rMeters / 111320);
        var lbl = L.marker([northLat, s.lon], {
          interactive: false,
          icon: L.divIcon({
            className: 'ring-label',
            html: labelTxt,
            iconSize: [sites.length > 1 ? 64 : 44, 16],
            iconAnchor: [sites.length > 1 ? 32 : 22, 8]
          })
        });
        lbl.addTo(grp);
        items.push({ circle: circle, label: labelTxt });
      });
    }
    return { idx: sIdx, site: s, color: color, group: grp, items: items, enabled: false };
  });

  // Site-to-site link lines (off by default)
  var linksGroup = L.layerGroup();
  var linkPairs = [];
  if (sites.length >= 2) {
    for (var i = 0; i < sites.length - 1; i++) {
      for (var j = i + 1; j < sites.length; j++) {
        L.polyline([[sites[i].lat, sites[i].lon], [sites[j].lat, sites[j].lon]], {
          color: '#990000', weight: 2, dashArray: '6, 4', opacity: 0.85, interactive: false
        }).addTo(linksGroup);
        linkPairs.push([sites[i], sites[j]]);
      }
    }
  }

  // Click-anywhere distance & bearing measurement
  function distAndBearing(lat1, lon1, lat2, lon2) {
    var rad = Math.PI / 180;
    var p1 = lat1 * rad, p2 = lat2 * rad, dp = (lat2 - lat1) * rad, dl = (lon2 - lon1) * rad;
    var a = Math.sin(dp / 2) * Math.sin(dp / 2) + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) * Math.sin(dl / 2);
    var km = 6371.0088 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    var mi = km / 1.609344;
    var y = Math.sin(dl) * Math.cos(p2);
    var x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
    var brg = ((Math.atan2(y, x) / rad) + 360) % 360;
    return { mi: mi, km: km, brg: brg };
  }
  map.on('click', function(e) {
    var html = '<b>Point:</b> ' + e.latlng.lat.toFixed(6) + ', ' + e.latlng.lng.toFixed(6) + '<br>';
    sites.forEach(function(s) {
      var m = distAndBearing(s.lat, s.lon, e.latlng.lat, e.latlng.lng);
      html += '<b>From ' + s.name + ':</b> ' + m.mi.toFixed(2) + ' mi (' + m.km.toFixed(2) + ' km) @ ' + m.brg.toFixed(1) + '&deg;<br>';
    });
    L.popup().setLatLng(e.latlng).setContent(html).openOn(map);
  });

  var mapEl = document.getElementById('lrloss-map');
  var showLabelsChk = document.getElementById('lr-show-labels');
  var showLinksChk  = document.getElementById('lr-show-links');

  if (showLabelsChk) {
    showLabelsChk.addEventListener('change', function() {
      mapEl.classList.toggle('hide-labels', !this.checked);
    });
  }
  document.querySelectorAll('.lr-ring-chk').forEach(function(chk) {
    chk.addEventListener('change', function() {
      var idx = parseInt(this.dataset.siteIdx, 10);
      var sr = siteRings[idx];
      if (!sr) return;
      sr.enabled = this.checked;
      if (this.checked) sr.group.addTo(map);
      else map.removeLayer(sr.group);
    });
  });
  if (showLinksChk) {
    showLinksChk.addEventListener('change', function() {
      if (this.checked) linksGroup.addTo(map);
      else map.removeLayer(linksGroup);
    });
  }

  function lonToMercX(lon) { return lon * 20037508.342789244 / 180; }
  function latToMercY(lat) {
    var r = Math.max(-85.05112878, Math.min(85.05112878, lat)) * Math.PI / 180;
    return Math.log(Math.tan(Math.PI / 4 + r / 2)) * 6378137.0;
  }

  var rfOverlay = null;
  var lidarOverlays = [];
  var opacitySlider = document.getElementById('lr-opacity');
  var opacityVal = document.getElementById('lr-opacity-val');

  function currentOpacity() { return parseInt(opacitySlider.value, 10) / 100; }

  if (app.dataset.overlay) {
    if (app.dataset.transparent === '1' && lidarPatches.length === 0) {
      rfOverlay = L.imageOverlay(app.dataset.overlay, outerBounds, { opacity: currentOpacity() }).addTo(map);
    } else {
      var rawImg = new Image();
      rawImg.onload = function() {
        var c = document.createElement('canvas');
        c.width = rawImg.naturalWidth; c.height = rawImg.naturalHeight;
        var cx = c.getContext('2d');
        cx.drawImage(rawImg, 0, 0);
        if (app.dataset.transparent !== '1') {
          var imgData = cx.getImageData(0, 0, c.width, c.height);
          var d = imgData.data;
          var sx = Math.min(4, c.width - 1), sy = Math.min(4, c.height - 1);
          var bgIdx = (sy * c.width + sx) * 4;
          var bgR = d[bgIdx], bgG = d[bgIdx + 1], bgB = d[bgIdx + 2];
          for (var i = 0; i < d.length; i += 4) {
            var r = d[i], g = d[i + 1], b = d[i + 2];
            if ((r >= 245 && g >= 245 && b >= 245) ||
                (Math.abs(r - bgR) <= 15 && Math.abs(g - bgG) <= 15 && Math.abs(b - bgB) <= 15)) {
              d[i + 3] = 0;
            }
          }
          cx.putImageData(imgData, 0, 0);
        }
        if (lidarPatches.length > 0) {
          var bMinX = lonToMercX(parseFloat(app.dataset.outerWest));
          var bMaxX = lonToMercX(parseFloat(app.dataset.outerEast));
          var bMinY = latToMercY(parseFloat(app.dataset.outerSouth));
          var bMaxY = latToMercY(parseFloat(app.dataset.outerNorth));
          if (bMaxX > bMinX && bMaxY > bMinY) {
            cx.save();
            cx.globalCompositeOperation = 'destination-out';
            cx.fillStyle = '#000000';
            lidarPatches.forEach(function(lp) {
              var mX = lonToMercX(lp.cLon);
              var mY = latToMercY(lp.cLat);
              var rMerc = (lp.rKm * 1000) / Math.cos(lp.cLat * Math.PI / 180);
              var px = ((mX - bMinX) / (bMaxX - bMinX)) * c.width;
              var py = ((bMaxY - mY) / (bMaxY - bMinY)) * c.height;
              var pr = (rMerc / (bMaxX - bMinX)) * c.width;
              cx.beginPath();
              cx.arc(px, py, pr, 0, Math.PI * 2);
              cx.fill();
            });
            cx.restore();
          }
        }
        rfOverlay = L.imageOverlay(c.toDataURL('image/png'), outerBounds, { opacity: currentOpacity() }).addTo(map);
      };
      rawImg.src = app.dataset.overlay;
    }
  }

  lidarPatches.forEach(function(lp) {
    if (!lp.draw) return;
    var lpBounds = L.latLngBounds([lp.south, lp.west], [lp.north, lp.east]);
    var lo = L.imageOverlay(lp.url, lpBounds, { opacity: currentOpacity() }).addTo(map);
    lidarOverlays.push(lo);
  });

  opacitySlider.addEventListener('input', function() {
    opacityVal.textContent = this.value + '%';
    var op = currentOpacity();
    if (rfOverlay) rfOverlay.setOpacity(op);
    lidarOverlays.forEach(function(lo) { lo.setOpacity(op); });
  });
  window.lrSwitchTab = function(name) {
    document.querySelectorAll('.lr-tab-btn').forEach(function(b) {
      b.classList.toggle('active', b.dataset.tab === name);
    });
    ['map', 'static', 'shot'].forEach(function(t) {
      var el = document.getElementById('tab-' + t);
      if (el) el.classList.toggle('active', t === name);
    });
    if (name === 'map') { setTimeout(function() { map.invalidateSize(); }, 50); }
  };
  window.lrCaptureAndShow = function() {
    var wasMapHidden = !document.getElementById('tab-map').classList.contains('active');
    if (wasMapHidden) {
      lrSwitchTab('map');
      map.invalidateSize();
    }
    setTimeout(function() {
      var w = mapEl.clientWidth, h = mapEl.clientHeight;
      var ckChk = document.getElementById('lr-shot-ck');
      var dcfRaw = app.dataset.dcf || '';
      var levels = dcfRaw ? dcfRaw.split(',').map(function(item) {
        var p = item.split('|');
        return { label: p[0], bg: p[1], fg: p[2] };
      }) : [];
      var ckRows = (ckChk && ckChk.checked && levels.length > 0) ? (levels.length > 8 ? 2 : 1) : 0;
      var barH = ckRows * 22;
      var footerH = 26;
      var canvas = document.createElement('canvas');
      canvas.width = w; canvas.height = h + barH + footerH;
      var ctx = canvas.getContext('2d');
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      var mapRect = mapEl.getBoundingClientRect();
      ctx.save();
      ctx.beginPath(); ctx.rect(0, 0, w, h); ctx.clip();

      var pendingTiles = 0;
      var layersToDraw = (typeof activeBase.getLayers === 'function') ? activeBase.getLayers() : [activeBase];
      layersToDraw.forEach(function(lyr) {
        var tileContainer = (typeof lyr.getContainer === 'function') ? lyr.getContainer() : null;
        if (tileContainer) {
          tileContainer.querySelectorAll('img.leaflet-tile').forEach(function(tile) {
            if (tile.complete && tile.naturalWidth > 0) {
              var r = tile.getBoundingClientRect();
              ctx.drawImage(tile, r.left - mapRect.left, r.top - mapRect.top, r.width, r.height);
            } else {
              pendingTiles++;
            }
          });
        }
      });
      if (rfOverlay) {
        var ov = rfOverlay.getElement();
        if (ov && ov.complete && ov.naturalWidth > 0) {
          var ro = ov.getBoundingClientRect();
          ctx.save();
          ctx.globalAlpha = currentOpacity();
          ctx.drawImage(ov, ro.left - mapRect.left, ro.top - mapRect.top, ro.width, ro.height);
          ctx.restore();
        }
      }
      lidarOverlays.forEach(function(lo) {
        var lov = lo.getElement();
        if (lov && lov.complete && lov.naturalWidth > 0) {
          var lro = lov.getBoundingClientRect();
          ctx.save();
          ctx.globalAlpha = currentOpacity();
          ctx.drawImage(lov, lro.left - mapRect.left, lro.top - mapRect.top, lro.width, lro.height);
          ctx.restore();
        }
      });

      // Draw range rings for enabled sites
      siteRings.forEach(function(sr) {
        if (!sr.enabled || sr.items.length === 0) return;
        var cPt = map.latLngToContainerPoint([sr.site.lat, sr.site.lon]);
        ctx.save();
        ctx.strokeStyle = sr.color;
        ctx.lineWidth = 1.5;
        ctx.setLineDash([5, 5]);
        sr.items.forEach(function(item) {
          var b = item.circle.getBounds();
          var ne = map.latLngToContainerPoint(b.getNorthEast());
          var sw = map.latLngToContainerPoint(b.getSouthWest());
          var rx = Math.abs(ne.x - sw.x) / 2;
          var ry = Math.abs(sw.y - ne.y) / 2;
          ctx.beginPath();
          ctx.ellipse(cPt.x, cPt.y, rx, ry, 0, 0, Math.PI * 2);
          ctx.stroke();
          ctx.setLineDash([]);
          ctx.font = 'bold 10px Helvetica, Arial, sans-serif';
          var lw = ctx.measureText(item.label).width;
          ctx.fillStyle = 'rgba(255,255,255,0.85)';
          ctx.fillRect(cPt.x - lw / 2 - 3, ne.y - 8, lw + 6, 14);
          ctx.strokeStyle = sr.color;
          ctx.strokeRect(cPt.x - lw / 2 - 3, ne.y - 8, lw + 6, 14);
          ctx.fillStyle = sr.color;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(item.label, cPt.x, ne.y - 1);
          ctx.setLineDash([5, 5]);
        });
        ctx.restore();
      });

      // Draw site-to-site links if enabled
      if (showLinksChk && showLinksChk.checked && linkPairs.length > 0) {
        ctx.save();
        ctx.strokeStyle = '#990000';
        ctx.lineWidth = 2;
        ctx.globalAlpha = 0.85;
        ctx.setLineDash([6, 4]);
        linkPairs.forEach(function(pair) {
          var p1 = map.latLngToContainerPoint([pair[0].lat, pair[0].lon]);
          var p2 = map.latLngToContainerPoint([pair[1].lat, pair[1].lon]);
          ctx.beginPath();
          ctx.moveTo(p1.x, p1.y);
          ctx.lineTo(p2.x, p2.y);
          ctx.stroke();
        });
        ctx.restore();
      }

      // Draw site markers and optional labels
      var drawLabels = !showLabelsChk || showLabelsChk.checked;
      sites.forEach(function(s) {
        var pt = map.latLngToContainerPoint([s.lat, s.lon]);
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 6, 0, Math.PI * 2);
        ctx.fillStyle = '#ff2222';
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#ffffff';
        ctx.stroke();

        if (drawLabels) {
          ctx.save();
          ctx.font = 'bold 12px Helvetica, Arial, sans-serif';
          ctx.textBaseline = 'middle';
          var label = s.name;
          var tw = ctx.measureText(label).width;
          var lx = pt.x + 11;
          if (lx + tw + 8 > w) {
            lx = pt.x - 11 - tw;
          }
          var boxY = pt.y - 9;
          ctx.fillStyle = 'rgba(255,255,255,0.90)';
          ctx.fillRect(lx - 4, boxY, tw + 8, 18);
          ctx.strokeStyle = '#cc0000';
          ctx.lineWidth = 1;
          ctx.strokeRect(lx - 4, boxY, tw + 8, 18);
          ctx.fillStyle = '#990000';
          ctx.fillText(label, lx, pt.y);
          ctx.restore();
        }
      });

      ctx.restore();
      if (barH > 0) {
        var perRow = Math.ceil(levels.length / ckRows);
        var rowH = 22;
        for (var rIdx = 0; rIdx < ckRows; rIdx++) {
          var slice = levels.slice(rIdx * perRow, (rIdx + 1) * perRow);
          var cellW = w / slice.length;
          var y0 = h + rIdx * rowH;
          var fontPx = Math.max(8, Math.min(11, Math.floor(cellW / 7)));
          ctx.font = 'bold ' + fontPx + 'px Helvetica, Arial, sans-serif';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          for (var cIdx = 0; cIdx < slice.length; cIdx++) {
            var x0 = cIdx * cellW;
            ctx.fillStyle = slice[cIdx].bg;
            ctx.fillRect(x0, y0, cellW, rowH);
            ctx.strokeStyle = '#444444';
            ctx.lineWidth = 1;
            ctx.strokeRect(x0, y0, cellW, rowH);
            ctx.fillStyle = slice[cIdx].fg;
            ctx.fillText(slice[cIdx].label, x0 + cellW / 2, y0 + rowH / 2);
          }
        }
        ctx.textAlign = 'left';
        ctx.textBaseline = 'alphabetic';
      }
      ctx.fillStyle = '#222222';
      ctx.fillRect(0, h + barH, w, footerH);
      ctx.fillStyle = '#ffffff';
      ctx.font = '12px Helvetica, Arial, sans-serif';
      ctx.fillText(app.dataset.meta, 10, h + barH + 17);
      var statusEl = document.getElementById('shot-status');
      try {
        var jpegUrl = canvas.toDataURL('image/jpeg', 0.92);
        document.getElementById('shot-preview').src = jpegUrl;
        var dl = document.getElementById('shot-download');
        dl.href = jpegUrl;
        dl.download = 'LOSMap-topo-' + app.dataset.lat + '_' + app.dataset.lon + '.jpg';
        var msg = 'Captured ' + w + 'x' + (h + barH + footerH) + ' JPEG.';
        if (pendingTiles > 0) {
          msg += ' (' + pendingTiles + ' map tile(s) still loading — click Re-capture if blanks appear.)';
        }
        statusEl.textContent = msg;
      } catch (err) {
        statusEl.textContent = 'Unable to export JPEG (CORS blocked by active tile server): ' + err.message;
      }
      lrSwitchTab('shot');
    }, wasMapHidden ? 350 : 20);
  };
})();
</script>
SHOT_HTML
  }

  print {$page_fh} "</center></font></body></html>\n";
  close($page_fh) or die "Can't close page.html.tmp: $!\n";
  rename("page.html.tmp", "page.html") or die "Can't rename page.html: $!\n";
  write_status("DONE");
};

if ($@) {
  my $err = "$@";
  if (open(my $efh, ">", "error.txt")) {
    print {$efh} $err;
    close($efh);
  }
}

POSIX::_exit(0);

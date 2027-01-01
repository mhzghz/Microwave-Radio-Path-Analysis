#!/usr/bin/perl

## --> Longley-Rice Path Loss Analysis, longley.cgi
## --> Green Bay Professional Packet Radio, www.gbppr.net

## This file Copyright 2003-2027 <contact@gbppr.net> under the GPL.
## NO WARRANTY.  Please send bug reports / patches.

# Setup
#
use strict;
use warnings;

$ENV{PATH} = "/bin:/usr/bin:/usr/local/bin";
select STDOUT;
$| = 1;

use CGI;
use File::Copy qw(copy move);
use File::Path qw(mkpath);
use File::Temp qw(tempdir);
use Geo::Coder::OSM; # for lat/lon to state decoding / Install: sudo cpan Geo::Coder::OSM
use Math::Complex;
use Math::Trig;
use POSIX ();

my $splat      = "/usr/local/bin/splat";
my $splatdir   = "/usr/splat/sdf";
my $splatdirhd = "/usr/splat/sdf-hd";
my $htmldoc    = "/usr/bin/htmldoc";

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

sub run_splat_parallel {
  my ($jobs_ref) = @_;
  my $total = scalar(@$jobs_ref);
  return unless $total > 0;

  my %pids;
  for my $j (0 .. $#$jobs_ref) {
    my $jdir = "_j$j";
    mkdir $jdir or die "Can't mkdir $jdir: $!";
    copy("tx.qth", "$jdir/tx.qth") or die "Can't copy tx.qth to $jdir: $!";
    copy("tx.lrp", "$jdir/tx.lrp") or die "Can't copy tx.lrp to $jdir: $!";

    my @args = @{$jobs_ref->[$j]{args}};
    my $pid  = fork();
    if (!defined $pid) {
      die "Can't fork splat job $j: $!";
    }
    if ($pid == 0) {
      chdir $jdir or POSIX::_exit(1);
      open(STDIN,  "<", "/dev/null");
      open(STDOUT, ">", "/dev/null");
      open(STDERR, ">", "/dev/null");
      exec { $splat } $splat, @args;
      exit 127;
    }
    $pids{$pid} = $j;
  }

  my $done = 0;
  write_status("Running $total SPLAT! Plots in Parallel (0/$total complete)...");
  while (%pids) {
    my $kid = waitpid(-1, 0);
    last if $kid <= 0;
    if (exists $pids{$kid}) {
      delete $pids{$kid};
      $done++;
      write_status("Running $total SPLAT! Plots in Parallel ($done/$total complete)...");
    }
  }

  for my $j (0 .. $#$jobs_ref) {
    my $jdir = "_j$j";
    if (opendir(my $dh, $jdir)) {
      while (my $f = readdir($dh)) {
        next if $f eq '.' || $f eq '..' || $f eq 'tx.qth' || $f eq 'tx.lrp';
        my $src = "$jdir/$f";
        next unless -f $src;
        if (($f eq 'Transmitter-site_report.txt' || $f eq 'tx.dcf') && -f $f) {
          unlink $src;
          next;
        }
        move($src, $f);
      }
      closedir($dh);
    }
    unlink "$jdir/tx.qth", "$jdir/tx.lrp";
    rmdir $jdir;
  }
}

sub parse_splat_palette {
  my ($file, $unit) = @_;
  my @levels;
  if (-f $file && open(my $fh, "<", $file)) {
    while (<$fh>) {
      next if /^\s*(?:;|$)/;
      if (/^\s*([-+]?\d+(?:\.\d+)?)\s*:\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/) {
        my ($val, $r, $g, $b) = ($1, $2 + 0, $3 + 0, $4 + 0);
        $r = 255 if $r > 255;
        $g = 255 if $g > 255;
        $b = 255 if $b > 255;
        my $hex  = sprintf("#%02x%02x%02x", $r, $g, $b);
        my $luma = 0.299 * $r + 0.587 * $g + 0.114 * $b;
        my $fg   = ($luma < 70) ? "#ffffff" : "#000000";
        push @levels, { label => "${val}${unit}", hex => $hex, fg => $fg };
      }
    }
    close($fh);
  }
  my $table_html = '';
  if (@levels) {
    $table_html = "<table border=\"1\" cellspacing=\"0\" cellpadding=\"4\" style=\"margin:8px auto; border-collapse:collapse; font-family:Helvetica,Arial,sans-serif; font-size:11px;\"><tr>\n";
    my $half = (@levels > 16) ? int((@levels + 1) / 2) : scalar(@levels);
    for my $i (0 .. $#levels) {
      $table_html .= "</tr><tr>\n" if ($i > 0 && $i == $half && @levels > 16);
      my $lvl = $levels[$i];
      $table_html .= "  <td bgcolor=\"$lvl->{hex}\" align=\"center\"><font color=\"$lvl->{fg}\" size=\"1\"><b>" . html_escape($lvl->{label}) . "</b></font></td>\n";
    }
    $table_html .= "</tr></table>\n";
  }
  my $data_str = join(',', map { "$_->{label}|$_->{hex}|$_->{fg}" } @levels);
  return ($table_html, $data_str);
}

sub png_dimensions {
  my ($file) = @_;
  open(my $fh, "<:raw", $file) or return undef;
  read($fh, my $hdr, 24);
  close($fh);
  return undef unless defined $hdr && length($hdr) == 24;
  return undef unless substr($hdr, 0, 8) eq "\x89PNG\r\n\x1a\n";
  return unpack("NN", substr($hdr, 16, 8));
}

sub crop_static_png {
  my ($file, $kw, $ks, $ke, $kn, $cw, $cs, $ce, $cn, $gdal_translate, $magick) = @_;
  return unless -f $file && defined $kn && defined $ks && defined $ke && defined $kw && ($ke > $kw) && ($kn > $ks);
  my ($w, $h) = png_dimensions($file);
  return unless defined $w && $w > 0 && $h > 0;
  my $xoff = int((($cw - $kw) / ($ke - $kw)) * $w + 0.5);
  my $xend = int((($ce - $kw) / ($ke - $kw)) * $w + 0.5);
  my $yoff = int((($kn - $cn) / ($kn - $ks)) * $h + 0.5);
  my $yend = int((($kn - $cs) / ($kn - $ks)) * $h + 0.5);
  $xoff = 0  if $xoff < 0;
  $yoff = 0  if $yoff < 0;
  $xend = $w if $xend > $w;
  $yend = $h if $yend > $h;
  my $xs = $xend - $xoff;
  my $ys = $yend - $yoff;
  return if $xs < 50 || $ys < 50 || ($xs >= $w - 2 && $ys >= $h - 2);
  my $tmp = "${file}.crop.png";
  my $rc  = -1;
  if ($gdal_translate) {
    $rc = run_quiet($gdal_translate, "-of", "PNG", "-srcwin", $xoff, $yoff, $xs, $ys, $file, $tmp);
  }
  elsif ($magick) {
    $rc = run_quiet($magick, $file, "-crop", "${xs}x${ys}+${xoff}+${yoff}", "+repage", $tmp);
  }
  if ($rc == 0 && -f $tmp) {
    move($tmp, $file);
    unlink "${file}.aux.xml";
  }
  else {
    unlink $tmp;
  }
}

sub prep_overlay_png {
  my ($raw_png, $out_prefix, $kw, $ks, $ke, $kn, $cw, $cs, $ce, $cn, $gdal_translate, $gdalwarp, $magick) = @_;
  return ('', 0) unless -f $raw_png && defined $kn && defined $ks && defined $ke && defined $kw;
  my $src_png = $raw_png;

  if ($gdal_translate && $gdalwarp) {
    my $t4326 = "${out_prefix}_4326.tif";
    my $t3857 = "${out_prefix}_3857.tif";
    my $p3857 = "${out_prefix}-3857.png";
    my $rc1 = run_quiet(
      $gdal_translate, "-of", "GTiff",
      "-a_srs", "EPSG:4326", "-a_ullr", $kw, $kn, $ke, $ks,
      $raw_png, $t4326
    );
    if ($rc1 == 0 && -f $t4326) {
      my $rc2 = run_quiet(
        $gdalwarp, "-multi", "-wo", "NUM_THREADS=ALL_CPUS",
        "-t_srs", "EPSG:3857", "-r", "near",
        "-te_srs", "EPSG:4326", "-te", $cw, $cs, $ce, $cn,
        "-overwrite", $t4326, $t3857
      );
      if ($rc2 == 0 && -f $t3857) {
        my $rc3 = run_quiet($gdal_translate, "-of", "PNG", $t3857, $p3857);
        if ($rc3 == 0 && -f $p3857) {
          $src_png = $p3857;
        }
      }
    }
    unlink $t4326, $t3857;
  }
  elsif ($magick) {
    crop_static_png($raw_png, $kw, $ks, $ke, $kn, $cw, $cs, $ce, $cn, undef, $magick);
  }

  if ($magick) {
    my $map_png = "${out_prefix}-map.png";
    my $rc4 = run_quiet($magick, $src_png, "-fuzz", "2%", "-transparent", "white", $map_png);
    if ($rc4 == 0 && -f $map_png) {
      unlink "${out_prefix}-3857.png", $raw_png;
      return ($map_png, 1);
    }
  }
  return ($src_png, 0);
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

my $LAT1_D   = scalar $q->param('LAT1_D');
my $LAT1_M   = scalar $q->param('LAT1_M');
my $LAT1_S   = scalar $q->param('LAT1_S');
my $LAT1_val = scalar $q->param('LAT1_val') // 'North';

my $LON1_D   = scalar $q->param('LON1_D');
my $LON1_M   = scalar $q->param('LON1_M');
my $LON1_S   = scalar $q->param('LON1_S');
my $LON1_val = scalar $q->param('LON1_val') // 'West';

my $tx_ant_ht_val = scalar $q->param('tx_ant_ht_val') // 'feet';
my $tx_ant_ht     = scalar $q->param('tx_ant_ht');

my $frq     = scalar $q->param('frq');
my $frq_val = scalar $q->param('frq_val') // 'MHz';

my $polar = scalar $q->param('polar') // 'Horizontal';

my $coverage     = scalar $q->param('coverage');
my $coverage_val = scalar $q->param('coverage_val') // 'miles';

my $erp     = scalar $q->param('erp');
my $erp_val = scalar $q->param('erp_val') // 'watts';

my $geo = scalar $q->param('geo') // '';

my $rx_ant_ht_val = scalar $q->param('rx_ant_ht_val') // 'feet';
my $rx_ant_ht     = scalar $q->param('rx_ant_ht');

my $diecon  = scalar $q->param('diecon')  // '';
my $earcon  = scalar $q->param('earcon');
my $climate = scalar $q->param('climate') // '';
my $sit     = scalar $q->param('sit')     // '';
my $time    = scalar $q->param('time')    // '';
my $nunits  = scalar $q->param('nunits');

my $k_in    = scalar $q->param('k') // '4/3';

my $gc     = scalar $q->param('gc');
my $gc_val = scalar $q->param('gc_val') // 'feet';

my $quality = scalar $q->param('quality') // 'Low / Fast';

## Validate coordinates and frequency
#
$LAT1_D   = parse_float($LAT1_D, -1);
$LAT1_M   = parse_float($LAT1_M, -1);
$LAT1_S   = parse_float($LAT1_S, -1);
$LAT1_val = ($LAT1_val eq 'South') ? 'South' : 'North';

$LON1_D   = parse_float($LON1_D, -1);
$LON1_M   = parse_float($LON1_M, -1);
$LON1_S   = parse_float($LON1_S, -1);
$LON1_val = ($LON1_val eq 'East') ? 'East' : 'West';

if ($LAT1_D > 90 || $LAT1_D < 0) {
  print "<b>BAD COORDINATES! - " . html_escape($LAT1_D) . " &gt; 90 or &lt; 0</b>\n";
  exit 1;
}
if ($LAT1_M >= 60 || $LAT1_M < 0) {
  print "<b>BAD COORDINATES! - " . html_escape($LAT1_M) . " &gt;= 60 or &lt; 0</b>\n";
  exit 1;
}
if ($LAT1_S >= 60 || $LAT1_S < 0) {
  print "<b>BAD COORDINATES! - " . html_escape($LAT1_S) . " &gt;= 60 or &lt; 0</b>\n";
  exit 1;
}
if ($LON1_D > 180 || $LON1_D < 0) {
  print "<b>BAD COORDINATES! - " . html_escape($LON1_D) . " &gt; 180 or &lt; 0</b>\n";
  exit 1;
}
if ($LON1_M >= 60 || $LON1_M < 0) {
  print "<b>BAD COORDINATES! - " . html_escape($LON1_M) . " &gt;= 60 or &lt; 0</b>\n";
  exit 1;
}
if ($LON1_S >= 60 || $LON1_S < 0) {
  print "<b>BAD COORDINATES! - " . html_escape($LON1_S) . " &gt;= 60 or &lt; 0</b>\n";
  exit 1;
}
my $lat_dec = $LAT1_D + ($LAT1_M / 60) + ($LAT1_S / 3600);
my $lon_dec = $LON1_D + ($LON1_M / 60) + ($LON1_S / 3600);
if ($lat_dec > 90) {
  print "<b>BAD COORDINATES! - Latitude exceeds 90 degrees</b>\n";
  exit 1;
}
if ($lon_dec > 180) {
  print "<b>BAD COORDINATES! - Longitude exceeds 180 degrees</b>\n";
  exit 1;
}

## Frequency
#
$frq = parse_float($frq, 0);
if ($frq <= 0) {
  print "<b>ENTER A VALID FREQUENCY!!!</b>\n";
  exit 1;
}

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
write_status("Starting Longley-Rice analysis...");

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
<title>Longley-Rice Path Loss Analysis - Processing</title>
<meta http-equiv="Content-Type" content="text/html; charset=utf-8">
<style>
  body { background: #D3D3D3; color: #000; font-family: Helvetica, Arial, sans-serif; text-align: center; }
  .lr-card { margin: 48px auto; padding: 28px; max-width: 520px; background: #CCCCBB; border: 1px solid #666; border-radius: 8px; }
  .lr-spinner { margin: 0 auto; width: 48px; height: 48px; border: 5px solid #e0e0e0; border-top: 5px solid #2c5aa0; border-radius: 50%; animation: lr-spin 0.9s linear infinite; }
  \@keyframes lr-spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }
</style>
</head>
<body>
<h1>Longley-Rice Path Loss Analysis</h1>
<div class="lr-card" id="lr-card" data-job="$esc_job">
  <div class="lr-spinner" id="lr-spin"></div>
  <div style="font-size:17px; font-weight:bold; margin-top:16px;">Analyzing Terrain &amp; Generating Plots...</div>
  <div id="lr-status" style="font-size:14px; margin-top:10px; color:#222;">Starting Longley-Rice analysis...</div>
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
    fetch('/cgi-bin/longley.cgi?poll=' + encodeURIComponent(jobId), { cache: 'no-store' })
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
          window.location.replace('/cgi-bin/longley.cgi?view=' + encodeURIComponent(jobId));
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
  my $LAT1 = ($LAT1_val eq 'South')
    ? sprintf("-%.6f", $lat_dec)
    : sprintf("%.6f", $lat_dec);

  my ($LON1, $LON1_geo);
  if ($LON1_val eq 'West') {
    $LON1     = sprintf "%.6f", $lon_dec;
    $LON1_geo = sprintf "-%.6f", $lon_dec;
  }
  else {
    $LON1     = sprintf "-%.6f", $lon_dec;
    $LON1_geo = sprintf "+%.6f", $lon_dec;
  }

  $LAT1_D = sprintf "%02.0f", $LAT1_D;
  $LAT1_M = sprintf "%02.0f", $LAT1_M;
  $LAT1_S = sprintf "%04.1f", $LAT1_S;

  $LON1_D = sprintf "%03.0f", $LON1_D;
  $LON1_M = sprintf "%02.0f", $LON1_M;
  $LON1_S = sprintf "%04.1f", $LON1_S;

  $rx_ant_ht = parse_float($rx_ant_ht, 0);
  $tx_ant_ht = parse_float($tx_ant_ht, 0);

  if ($rx_ant_ht <= 0) {
    $rx_ant_ht     = 3;
    $rx_ant_ht_val = "feet";
  }
  if ($tx_ant_ht <= 0) {
    $tx_ant_ht     = 50;
    $tx_ant_ht_val = "feet";
  }

  my ($rx_ant_ht_m, $rx_ant_ht_ft);
  if ($rx_ant_ht_val eq "feet") {
    $rx_ant_ht_m  = sprintf "%.1f", $rx_ant_ht * 0.3048;
    $rx_ant_ht_ft = sprintf "%.1f", $rx_ant_ht;
  }
  else {
    $rx_ant_ht_val = "meters";
    $rx_ant_ht_m   = sprintf "%.1f", $rx_ant_ht;
    $rx_ant_ht_ft  = sprintf "%.1f", $rx_ant_ht / 0.3048;
  }

  my ($tx_ant_ht_m, $tx_ant_ht_ft);
  if ($tx_ant_ht_val eq "feet") {
    $tx_ant_ht_m  = sprintf "%.1f", $tx_ant_ht * 0.3048;
    $tx_ant_ht_ft = sprintf "%.1f", $tx_ant_ht;
  }
  else {
    $tx_ant_ht_val = "meters";
    $tx_ant_ht_m   = sprintf "%.1f", $tx_ant_ht;
    $tx_ant_ht_ft  = sprintf "%.1f", $tx_ant_ht / 0.3048;
  }

  my ($frq_mhz, $frq_ghz);
  if ($frq_val eq "GHz") {
    $frq_mhz = sprintf "%.4f", $frq * 1000;
    $frq_ghz = sprintf "%.4f", $frq;
  }
  else {
    $frq_mhz = sprintf "%.4f", $frq;
    $frq_ghz = sprintf "%.4f", $frq / 1000;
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

  ## Get ground clutter
  #
  $gc = parse_float($gc, 0);
  my ($gc_ft, $gc_m);
  if ($gc_val eq "feet") {
    $gc_ft = sprintf "%.1f", $gc;
    $gc_m  = sprintf "%.1f", $gc * 0.3048;
  }
  else {
    $gc_m  = sprintf "%.1f", $gc;
    $gc_ft = sprintf "%.1f", $gc / 0.3048;
  }
  if ($gc_ft > 300 || $gc_ft < 0) {
    $gc_ft = sprintf "%.1f", 50.0;
    $gc_m  = sprintf "%.1f", 50.0 * 0.3048;
  }

  ## Get Earth Dielectric Constant
  #
  $diecon =~ tr/0-9A-Za-z,: //csd;
  my %DIECON_MAP = (
    "81 : Salt Water"                                => [ 81.0, "Salt Water" ],
    "80 : Fresh Water"                               => [ 80.0, "Fresh Water" ],
    "30 : Wet Ground"                                => [ 30.0, "Wet Ground" ],
    "25 : Good Ground"                               => [ 25.0, "Good Ground" ],
    "20 : Pastoral, Low Hills, Rich Soil"            => [ 20.0, "Pastoral, Low Hills, Rich Soil" ],
    "15 : Average Ground, Farmland, Forest"          => [ 15.0, "Average Ground, Farmland, Forest" ],
    "13 : Pastoral, Medium Hills, Forestation"       => [ 13.0, "Pastoral, Medium Hills, Forestation" ],
    "12 : Marshy Land, Flat Country, Densely Wooded" => [ 12.0, "Marshy Land, Flat Country, Densely Wooded" ],
    "11 : Rocky Soil, Steep Hills, Mountainous"      => [ 11.0, "Rocky Soil, Steep Hills, Mountainous" ],
    "10 : Sandy, Dry, Flat, Coastal"                 => [ 10.0, "Sandy, Dry, Flat, Coastal" ],
    "5 : Industrial Areas, Residential Areas"        => [  5.0, "Industrial Areas, Cities" ],
    "4 : Poor Ground"                                => [  4.0, "Poor Ground" ],
    "3 : Heavy Industrial Areas, Very Dry Ground"    => [  3.0, "Heavy Industrial Areas" ],
  );
  my $diecon_entry = $DIECON_MAP{$diecon} // $DIECON_MAP{"15 : Average Ground, Farmland, Forest"};
  $diecon          = sprintf "%.1f", $diecon_entry->[0];
  my $diecon_desc  = $diecon_entry->[1];

  ## Get Earth conductivity
  #
  $earcon = parse_float($earcon, 5);
  if ($earcon <= 0 || $earcon > 30) {
    $earcon = 5;
  }
  $earcon = sprintf "%.3f", $earcon / 1000;

  ## Climate
  #
  my %CLIMATE_MAP = (
    "Equatorial"                   => 1,
    "Continental Subtropical"      => 2,
    "Maritime Subtropical"         => 3,
    "Desert"                       => 4,
    "Continental Temperate"        => 5,
    "Maritime Temperate, Overland" => 6,
    "Maritime Temperate, Oversea"  => 7,
  );
  if (!exists $CLIMATE_MAP{$climate}) {
    $climate = "Continental Temperate";
  }
  my $cli = $CLIMATE_MAP{$climate};

  $nunits = parse_float($nunits, 301);
  if ($nunits <= 0) {
    $nunits = 301;
  }
  $nunits = sprintf "%.f", $nunits;

  ## Antenna Polarization
  #
  my $ant;
  if ($polar eq "Vertical") {
    $ant = 1;
  }
  else {
    $polar = "Horizontal";
    $ant   = 0;
  }

  ## Coverage Area
  #
  $coverage = parse_float($coverage, 20);
  if ($coverage <= 0 || $coverage > 300) {
    $coverage     = 20;
    $coverage_val = "miles";
  }
  my ($cov_mi, $cov_km);
  if ($coverage_val eq "miles") {
    $cov_mi = sprintf "%.2f", $coverage;
    $cov_km = sprintf "%.2f", $coverage * 1.609344;
  }
  else {
    $cov_mi = sprintf "%.2f", $coverage / 1.609344;
    $cov_km = sprintf "%.2f", $coverage;
  }

  ## ERP
  #
  $erp = parse_float($erp, 0);
  my $erp_w;
  if ($erp_val eq "watts") {
    $erp_w = $erp;
  }
  elsif ($erp_val eq "kilowatts") {
    $erp_w = $erp * 1000;
  }
  elsif ($erp_val eq "dBm") {
    $erp_w = 10 ** (($erp - 30) / 10);
  }
  else {
    $erp_w = $erp;
  }
  if (!defined $erp_w || $erp_w <= 0) {
    $erp_w = 1.0;
  }

  my $erp_dbm = sprintf "%.3f", 10 * log10($erp_w / 0.001);
  my $erp_dbw = sprintf "%.3f", 10 * log10($erp_w);
  my $erp_dbk = sprintf "%.3f", (10 * log10($erp_w)) - 30;
  my $erp_mw  = sprintf "%.3f", $erp_w * 1000;
  $erp_w      = sprintf "%.3f", $erp_w;
  my $erp_kw  = sprintf "%.3f", $erp_w / 1000;

  ## Situations
  #
  my %PERCENT_MAP = (
    "3%"  => 0.03,
    "10%" => 0.10,
    "20%" => 0.20,
    "30%" => 0.30,
    "40%" => 0.40,
    "50%" => 0.50,
    "60%" => 0.60,
    "70%" => 0.70,
    "80%" => 0.80,
    "90%" => 0.90,
    "97%" => 0.97,
  );
  if (!exists $PERCENT_MAP{$sit}) {
    $sit = "50%";
  }
  if (!exists $PERCENT_MAP{$time}) {
    $time = "50%";
  }
  my $si = $PERCENT_MAP{$sit};
  my $ti = $PERCENT_MAP{$time};

  write_status("Looking Up Transmitter Location...");
  my ($state, $country, $city) = ('', 'N/A', 'N/A');
  eval {
    my $geocoder = Geo::Coder::OSM->new();
    if ($geocoder && $geocoder->can('ua') && $geocoder->ua) {
      $geocoder->ua->timeout(5);
      $geocoder->ua->agent("GBPPR-SPLAT-CGI/1.0 (+https://www.gbppr.net)");
    }
    my $result = $geocoder->reverse_geocode(lat => $LAT1, lon => $LON1_geo);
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

  open(my $tx_fh, ">", "tx.qth") or die "Can't open tx.qth: $!\n";
  print {$tx_fh} "Transmitter\n$LAT1\n$LON1\n$tx_ant_ht_ft\n";
  close($tx_fh) or die "Can't close tx.qth: $!\n";

  open(my $lr_fh, ">", "tx.lrp") or die "Can't open tx.lrp: $!\n";
  print {$lr_fh} "$diecon\n$earcon\n$nunits\n$frq_mhz\n$cli\n$ant\n$si\n$ti\n$erp_w\n";
  close($lr_fh) or die "Can't close tx.lrp: $!\n";

  ## Run SPLAT! jobs in parallel across isolated scratch subdirs
  #
  my @warnings;
  my $is_hd = ($country eq "United States" && $quality eq "High / Slow") ? 1 : 0;
  my $qual;
  my @splat_jobs;

  if ($is_hd) {
    my $check = sprintf "%s/%.f_%.f_%.f_%.f-hd.sdf",
      $splatdirhd, $LAT1_D, ($LAT1_D + 1), $LON1_D, ($LON1_D + 1);
    if (!-f $check) {
      push @warnings, "<p><font color=\"red\"><b>HD Elevation Data Unavailable for: " . html_escape($check) . "</b></font></p>\n";
    }
    push @splat_jobs,
      { args => [ "-hd", "-sdelim", "_", "-t", "tx.qth", "-L", $rx_ant_ht_ft, "-R", $cov_mi, "-gc", $gc_ft, "-sc", "-dbm", "-kml", "-png", "-imperial", "-m", $k, "-o", "LRLoss1", "-d", $splatdirhd, @extra_geo_args ] },
      { args => [ "-hd", "-sdelim", "_", "-t", "tx.qth", "-L", $rx_ant_ht_ft, "-R", $cov_mi, "-gc", $gc_ft, "-sc", "-png", "-imperial", "-m", $k, "-o", "LRLoss2", "-d", $splatdirhd, @extra_geo_args ] },
      { args => [ "-hd", "-sdelim", "_", "-t", "tx.qth", "-L", $rx_ant_ht_ft, "-R", $cov_mi, "-gc", $gc_ft, "-ngs", "-sc", "-dbm", "-kml", "-png", "-imperial", "-m", $k, "-o", "LRLoss1-ngs", "-d", $splatdirhd ] },
      { args => [ "-hd", "-sdelim", "_", "-t", "tx.qth", "-L", $rx_ant_ht_ft, "-R", $cov_mi, "-gc", $gc_ft, "-ngs", "-sc", "-png", "-imperial", "-m", $k, "-o", "LRLoss2-ngs", "-d", $splatdirhd ] },
      { args => [ "-t", "tx.qth", "-L", $rx_ant_ht_ft, "-R", $cov_mi, "-gc", $gc_ft, "-ngs", "-sc", "-dbm", "-png", "-imperial", "-m", $k, "-o", "LRLoss1-std-ngs", "-d", $splatdir ] };
    $qual = "SRTMv3 1 Arc-Second Resolution (HD)";
  }
  else {
    if ($country eq "United States") {
      my $check = sprintf "%s/%.f_%.f_%.f_%.f.sdf",
        $splatdir, $LAT1_D, ($LAT1_D + 1), $LON1_D, ($LON1_D + 1);
      if (!-f $check) {
        push @warnings, "<p><font color=\"red\"><b>Elevation Data Unavailable for: " . html_escape($check) . "</b></font></p>\n";
      }
    }
    push @splat_jobs,
      { args => [ "-t", "tx.qth", "-L", $rx_ant_ht_ft, "-R", $cov_mi, "-gc", $gc_ft, "-sc", "-dbm", "-kml", "-png", "-imperial", "-m", $k, "-o", "LRLoss1", "-d", $splatdir, @extra_geo_args ] },
      { args => [ "-t", "tx.qth", "-L", $rx_ant_ht_ft, "-R", $cov_mi, "-gc", $gc_ft, "-sc", "-png", "-imperial", "-m", $k, "-o", "LRLoss2", "-d", $splatdir, @extra_geo_args ] },
      { args => [ "-t", "tx.qth", "-L", $rx_ant_ht_ft, "-R", $cov_mi, "-gc", $gc_ft, "-ngs", "-sc", "-dbm", "-kml", "-png", "-imperial", "-m", $k, "-o", "LRLoss1-ngs", "-d", $splatdir ] },
      { args => [ "-t", "tx.qth", "-L", $rx_ant_ht_ft, "-R", $cov_mi, "-gc", $gc_ft, "-ngs", "-sc", "-png", "-imperial", "-m", $k, "-o", "LRLoss2-ngs", "-d", $splatdir ] };
    $qual = "SRTMv3 3 Arc-Second Resolution (Standard)";
  }

  run_splat_parallel(\@splat_jobs);

  my ($kml_north, $kml_south, $kml_east, $kml_west);
  my $kml_src = (-f "LRLoss1-ngs.kml") ? "LRLoss1-ngs.kml" : "LRLoss1.kml";
  if (-f $kml_src && open(my $kml_fh, "<", $kml_src)) {
    local $/ = undef;
    my $kml = <$kml_fh>;
    close($kml_fh);
    ($kml_north) = $kml =~ m{<north>\s*([-+]?\d+(?:\.\d+)?)\s*</north>}i;
    ($kml_south) = $kml =~ m{<south>\s*([-+]?\d+(?:\.\d+)?)\s*</south>}i;
    ($kml_east)  = $kml =~ m{<east>\s*([-+]?\d+(?:\.\d+)?)\s*</east>}i;
    ($kml_west)  = $kml =~ m{<west>\s*([-+]?\d+(?:\.\d+)?)\s*</west>}i;
  }

  write_status("Cropping & Preparing Map Overlay Images...");
  my $gdal_translate = find_bin('gdal_translate');
  my $gdalwarp       = find_bin('gdalwarp');
  my $magick         = find_bin('convert', 'magick');

  my ($cw, $cs, $ce, $cn) = ($kml_west, $kml_south, $kml_east, $kml_north);
  if (defined $kml_north && defined $kml_south && defined $kml_east && defined $kml_west) {
    my $pad_km  = ($cov_km + 0) * 1.05;
    my $dlat    = $pad_km / 111.132;
    my $cos_lat = cos(deg2rad($LAT1 + 0));
    $cos_lat    = 0.1 if $cos_lat < 0.1;
    my $dlon    = $pad_km / (111.320 * $cos_lat);
    $cw = $LON1_geo - $dlon; $cw = $kml_west  if $cw < $kml_west;
    $ce = $LON1_geo + $dlon; $ce = $kml_east  if $ce > $kml_east;
    $cs = $LAT1     - $dlat; $cs = $kml_south if $cs < $kml_south;
    $cn = $LAT1     + $dlat; $cn = $kml_north if $cn > $kml_north;
  }

  my ($ov1_file, $ov1_trans)       = prep_overlay_png("LRLoss1-ngs.png",     "LRLoss1",     $kml_west, $kml_south, $kml_east, $kml_north, $cw, $cs, $ce, $cn, $gdal_translate, $gdalwarp, $magick);
  my ($ov2_file, $ov2_trans)       = prep_overlay_png("LRLoss2-ngs.png",     "LRLoss2",     $kml_west, $kml_south, $kml_east, $kml_north, $cw, $cs, $ce, $cn, $gdal_translate, $gdalwarp, $magick);
  my ($ov_std_file, $ov_std_trans) = prep_overlay_png("LRLoss1-std-ngs.png", "LRLoss1-std", $kml_west, $kml_south, $kml_east, $kml_north, $cw, $cs, $ce, $cn, $gdal_translate, $gdalwarp, $magick);

  my $did_crop = 0;
  if ($gdal_translate || $magick) {
    crop_static_png("LRLoss1.png", $kml_west, $kml_south, $kml_east, $kml_north, $cw, $cs, $ce, $cn, $gdal_translate, $magick);
    crop_static_png("LRLoss2.png", $kml_west, $kml_south, $kml_east, $kml_north, $cw, $cs, $ce, $cn, $gdal_translate, $magick);
    if ((($gdal_translate && $gdalwarp) || $magick) && defined $cn) {
      ($kml_west, $kml_south, $kml_east, $kml_north) = (sprintf("%.6f", $cw), sprintf("%.6f", $cs), sprintf("%.6f", $ce), sprintf("%.6f", $cn));
      $did_crop = 1;
    }
  }

  ## Parse tx.dcf (dBm) and tx.lcf (Path Loss dB) color keys
  #
  my ($dcf_table_html, $dcf_data_str) = parse_splat_palette("tx.dcf", "dBm");
  my ($lcf_table_html, $lcf_data_str) = parse_splat_palette("tx.lcf", "dB");

  my $site_report = '';
  my $report_file = "Transmitter-site_report.txt";
  if (-f $report_file && open(my $rep_fh, "<", $report_file)) {
    local $/ = undef;
    $site_report = <$rep_fh>;
    close($rep_fh);
  }

  ## Parse HAAT & 8-azimuth average terrain from Transmitter-site_report.txt
  #
  my ($ant_amsl_ft) = $site_report =~ m{Antenna\s+Height\s*:\s*(?:<[^>]+>|\s)*[-+]?\d+(?:\.\d+)?(?:<[^>]+>|\s)*feet\s+AGL\s*/\s*(?:<[^>]+>|\s)*([-+]?\d+(?:\.\d+)?)\s*(?:<[^>]+>|\s)*feet\s+AMSL}is;
  my ($haat_ft)     = $site_report =~ m{Antenna\s+Height\s+Above\s+Average\s+Terrain\s*:\s*(?:<[^>]+>|\s)*([-+]?\d+(?:\.\d+)?)\s*(?:<[^>]+>|\s)*feet\s*\(HAAT\)}is;
  my @haat_radials;
  while ($site_report =~ m{Average\s+Terrain\s+at(?:<[^>]+>|\s)*(\d+)\s*(?:&deg;|°)?(?:<[^>]+>|\s)*Azimuth\s*:(?:<[^>]+>|\s)*([-+]?\d+(?:\.\d+)?)\s*(?:<[^>]+>|\s)*feet\s+AMSL}gis) {
    push @haat_radials, { az => $1 + 0, terr_ft => $2 + 0 };
  }
  my $haat_data_str = '';
  my $haat_table_html = '';
  if (defined $ant_amsl_ft && @haat_radials) {
    @haat_radials = sort { $a->{az} <=> $b->{az} } @haat_radials;
    $haat_data_str = join(',', map {
      my $r_haat = sprintf("%.1f", $ant_amsl_ft - $_->{terr_ft});
      "$_->{az}|$_->{terr_ft}|$r_haat";
    } @haat_radials);

    $haat_table_html  = "<table border=\"1\" cellspacing=\"0\" cellpadding=\"4\" style=\"border-collapse:collapse; background:#fff; font-family:Helvetica,Arial,sans-serif; font-size:12px;\">\n";
    $haat_table_html .= "<tr bgcolor=\"#b8b8b8\"><th>Azimuth</th><th>Avg Terrain (2&ndash;10 mi)</th><th>Radial HAAT</th></tr>\n";
    for my $rad (@haat_radials) {
      my $r_haat = $ant_amsl_ft - $rad->{terr_ft};
      my $col    = ($r_haat > 50) ? "#007700" : (($r_haat >= 0) ? "#996600" : "#aa0000");
      my $sign   = ($r_haat > 0) ? "+" : "";
      $haat_table_html .= sprintf(
        "<tr><td align=\"center\"><b>%d&deg;</b></td><td align=\"right\">%.1f ft AMSL</td><td align=\"right\" style=\"color:%s;\"><b>%s%.1f ft</b></td></tr>\n",
        $rad->{az}, $rad->{terr_ft}, $col, $sign, $r_haat
      );
    }
    $haat_table_html .= "</table>\n";
  }

  my $summary_pre = sprintf(
    "<b>                            Latitude :</b> <font color=\"blue\">%s</font>&deg; (<font color=\"blue\">%s</font>&deg; <font color=\"blue\">%s</font>' <font color=\"blue\">%s</font>\") %s\n"
  . "<b>                           Longitude :</b> <font color=\"blue\">%s</font>&deg; (<font color=\"blue\">%s</font>&deg; <font color=\"blue\">%s</font>' <font color=\"blue\">%s</font>\") %s\n"
  . "<b>                      Antenna Height :</b> <font color=\"blue\">%s</font> feet  (<font color=\"blue\">%s</font> meters) AGL Center-of-Radiation\n"
  . "<b>       Highest Transmitted Frequency :</b> <font color=\"blue\">%s</font> MHz  (<font color=\"blue\">%s</font> GHz)\n"
  . "<b>                Antenna Polarization :</b> <font color=\"blue\">%s</font>\n"
  . "<b>                     Coverage Radius :</b> <font color=\"blue\">%s</font> miles  (<font color=\"blue\">%s</font> kilometers)\n"
  . "<b>             Receiver Antenna Height :</b> <font color=\"blue\">%s</font> feet  (<font color=\"blue\">%s</font> meters) AGL Center-of-Radiation\n"
  . "<b>          Ground Dielectric Constant :</b> <font color=\"blue\">%s</font>&nbsp;&nbsp;(%s)\n"
  . "<b>                 Ground Conductivity :</b> <font color=\"blue\">%s</font> Siemens per meter\n"
  . "<b>                        Climate Type :</b> <font color=\"blue\">%s</font>\n"
  . "<b>  Atmospheric Radio Refractive Index :</b> <font color=\"blue\">%s</font> N-units (parts per million)\n"
  . "<b>  Confidence / Situation Variability :</b> <font color=\"blue\">%s</font>\n"
  . "<b>      Reliability / Time Variability :</b> <font color=\"blue\">%s</font>\n"
  . "<b>                            K-Factor :</b> <font color=\"blue\">%s</font>\n"
  . "<b>                      Ground Clutter :</b> <font color=\"blue\">%s</font> feet  (<font color=\"blue\">%s</font> meters)\n"
  . "<b>Transmitter Effective Radiated Power :</b> <font color=\"blue\">%s</font> dBm  (<font color=\"blue\">%s</font> milliwatts)\n"
  . "<b>                                     :</b> <font color=\"blue\">%s</font> dBW  (<font color=\"blue\">%s</font> Watts)\n"
  . "<b>                                     :</b> <font color=\"blue\">%s</font> dBk  (<font color=\"blue\">%s</font> kilowatts)\n"
  . "<b>Detected Region for Terrain Plotting :</b> <font color=\"blue\">%s (%s, %s)</font>\n"
  . "                        <b>Terrain Mode :</b> <font color=\"blue\">%s</font>\n\n%s",
    (map { html_escape($_) } (
      $LAT1, $LAT1_D, $LAT1_M, $LAT1_S, $LAT1_val,
      $LON1, $LON1_D, $LON1_M, $LON1_S, $LON1_val,
      $tx_ant_ht_ft, $tx_ant_ht_m,
      $frq_mhz, $frq_ghz,
      $polar,
      $cov_mi, $cov_km,
      $rx_ant_ht_ft, $rx_ant_ht_m,
      $diecon, $diecon_desc,
      $earcon,
      $climate,
      $nunits,
      $sit,
      $time,
      $k_str,
      $gc_ft, $gc_m,
      $erp_dbm, $erp_mw,
      $erp_dbw, $erp_w,
      $erp_dbk, $erp_kw,
      $country, $city, $state,
      $qual,
    )),
    $site_report
  );

  ## Make a HTML file for PDF conversion
  #
  open(my $html_fh, ">", "index.html") or die "Can't open index.html: $!\n";
  print {$html_fh} <<'HTML_HEAD';
<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html>
<head>
<title>Longley-Rice Path Loss Analysis Results</title>
<meta http-equiv="Content-Type" content="text/html; charset=utf-8">
</head>
<body bgcolor="#D3D3D3" text="#000000" link="blue">
<font face="Helvetica">
<center><h1>Longley-Rice Path Loss Analysis Results</h1></center>
</font>
<center>
<table border="0" cellpadding="6">
<tr>
<td>
<pre>
HTML_HEAD
  print {$html_fh} $summary_pre;
  print {$html_fh} "</pre></td></tr></table>\n";
  if ($dcf_table_html) {
    print {$html_fh} "<br><center><b>Received Signal Power (dBm)</b>$dcf_table_html</center>\n";
    print {$html_fh} "<center><img src=\"LRLoss1.png\" height=\"480\"></center>\n";
  }
  else {
    print {$html_fh} "<br><center><b>Received Signal Power (dBm)</b><br><img src=\"LRLoss1-ck.png\" height=\"480\"><img src=\"LRLoss1.png\" height=\"480\"></center>\n";
  }
  if ($lcf_table_html) {
    print {$html_fh} "<br><center><b>Path Loss (dB)</b>$lcf_table_html</center>\n";
    print {$html_fh} "<center><img src=\"LRLoss2.png\" height=\"480\"></center>\n";
  }
  elsif (-f "LRLoss2-ck.png") {
    print {$html_fh} "<br><center><b>Path Loss (dB)</b><br><img src=\"LRLoss2-ck.png\" height=\"480\"><img src=\"LRLoss2.png\" height=\"480\"></center>\n";
  }
  else {
    print {$html_fh} "<br><center><b>Path Loss (dB)</b><br><img src=\"LRLoss2.png\" height=\"480\"></center>\n";
  }
  print {$html_fh} "</center></body></html>\n";
  close($html_fh) or die "Can't close index.html: $!\n";

  ## Make PDF output
  #
  $ENV{HTMLDOC_NOCGI} = 1;
  write_status("Generating PDF Report...");
  run_quiet(
    $htmldoc, "--links", "--header", "...", "--linkcolor", "blue",
    "--linkstyle", "plain", "--left", "0.25in", "--footer", "..1",
    "--quiet", "--webpage", "-f", "LRLoss.pdf", "index.html"
  );
  if ($did_crop && $ov1_file ne '' && -f $ov1_file && open(my $okml_fh, ">", "LRLoss.kml")) {
    print {$okml_fh} "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
                   . "<kml xmlns=\"http://www.opengis.net/kml/2.2\">\n"
                   . "<GroundOverlay><name>Longley-Rice Coverage</name>\n"
                   . "<Icon><href>$ov1_file</href></Icon>\n"
                   . "<LatLonBox><north>$kml_north</north><south>$kml_south</south>"
                   . "<east>$kml_east</east><west>$kml_west</west></LatLonBox>\n"
                   . "</GroundOverlay></kml>\n";
    close($okml_fh);
  }
  elsif (-f "LRLoss1.kml") {
    move("LRLoss1.kml", "LRLoss.kml");
  }

  ## Build available interactive overlays list
  #
  my @overlays;
  if ($ov1_file ne '' && -f $ov1_file) {
    push @overlays, {
      key   => 'dbm_primary',
      label => $is_hd ? 'Signal Power (dBm) - HD 1"' : 'Signal Power (dBm) - Standard 3"',
      url   => "$work_dir/$ov1_file",
      trans => $ov1_trans,
      ck    => 'dcf',
    };
  }
  if ($ov_std_file ne '' && -f $ov_std_file) {
    push @overlays, {
      key   => 'dbm_std',
      label => 'Signal Power (dBm) - Standard 3"',
      url   => "$work_dir/$ov_std_file",
      trans => $ov_std_trans,
      ck    => 'dcf',
    };
  }
  if ($ov2_file ne '' && -f $ov2_file) {
    push @overlays, {
      key   => 'db_loss',
      label => $is_hd ? 'Path Loss (dB) - HD 1"' : 'Path Loss (dB) - Standard 3"',
      url   => "$work_dir/$ov2_file",
      trans => $ov2_trans,
      ck    => 'lcf',
    };
  }

  ## Build final results web page atomically into page.html
  #
  my $esc_dir = html_escape($work_dir);
  open(my $page_fh, ">", "page.html.tmp") or die "Can't open page.html.tmp: $!\n";
  print {$page_fh} <<'WEB_HEAD';
<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html>
<head>
<title>Longley-Rice Path Loss Analysis Results</title>
<meta http-equiv="Content-Type" content="text/html; charset=utf-8">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  .lr-tabs { margin: 16px auto 0 auto; max-width: 960px; text-align: center; }
  .lr-tab-btn { background: #b8b8b8; border: 1px solid #666; border-bottom: none; padding: 8px 16px; cursor: pointer; font-family: Helvetica, Arial, sans-serif; font-weight: bold; font-size: 14px; margin: 0 2px; border-radius: 6px 6px 0 0; }
  .lr-tab-btn.active { background: #CCCCBB; border-color: #333; }
  .lr-tab-panel { display: none; max-width: 960px; margin: 0 auto; background: #CCCCBB; border: 1px solid #666; padding: 12px; text-align: center; }
  .lr-tab-panel.active { display: block; }
  .lr-controls { margin-bottom: 10px; font-family: Helvetica, Arial, sans-serif; font-size: 13px; display: flex; flex-wrap: wrap; gap: 14px; justify-content: center; align-items: center; }
  #lrloss-map { width: 100%; height: 600px; border: 1px solid #555; background: #e5e5e5; }
  #shot-preview { max-width: 100%; border: 1px solid #444; background: #fff; margin-top: 8px; }
  .lr-btn { background: #2c5aa0; color: #fff; border: none; padding: 7px 14px; border-radius: 4px; cursor: pointer; font-weight: bold; text-decoration: none; display: inline-block; font-family: Helvetica, Arial, sans-serif; font-size: 13px; }
  .lr-btn:hover { background: #1e4278; }
  .haat-card { margin: 14px auto 4px auto; padding: 12px; background: #e6e6da; border: 1px solid #888; border-radius: 6px; font-family: Helvetica, Arial, sans-serif; }
  .haat-flex { display: flex; flex-wrap: wrap; gap: 18px; justify-content: center; align-items: center; margin-top: 8px; }
  .haat-radial-lbl { background: rgba(255,255,255,0.90); border: 1px solid #444; border-radius: 3px; font-family: Helvetica, Arial, sans-serif; font-size: 10px; font-weight: bold; padding: 1px 4px; white-space: nowrap; }
</style>
</head>
<body bgcolor="#D3D3D3" text="#000000" link="blue">
<font face="Helvetica">
<center><h1>Longley-Rice Path Loss Analysis Results</h1></center>
</font>
<center>
WEB_HEAD
  print {$page_fh} $_ for @warnings;
  print {$page_fh} "<table border=\"0\" cellpadding=\"6\">\n<tr>\n<td bgcolor=\"#CCCCBB\">\n<pre>\n";
  print {$page_fh} $summary_pre;
  print {$page_fh} "</pre></td></tr></table>\n";

  my $has_map_overlay = (@overlays > 0 && defined $kml_north && defined $kml_south && defined $kml_east && defined $kml_west) ? 1 : 0;
  if ($has_map_overlay) {
    my $overlays_str = join(';', map {
      join('|', $_->{key}, $_->{label}, $_->{url}, $_->{trans}, $_->{ck})
    } @overlays);
    my $esc_ck   = html_escape("$work_dir/LRLoss1-ck.png");
    my $esc_meta = html_escape("Lat: $LAT1 | Lon: $LON1_geo | Freq: $frq_mhz MHz | ERP: $erp_w W | GBPPR Radiation Laboratory");
    my $def_base = ($country eq "United States") ? "usgs" : "esri";

    print {$page_fh} qq{<div class="lr-tabs" id="lrloss-app"\n};
    print {$page_fh} qq{  data-overlays="}     . html_escape($overlays_str) . qq{"\n};
    print {$page_fh} qq{  data-north="}        . html_escape($kml_north)    . qq{"\n};
    print {$page_fh} qq{  data-south="}        . html_escape($kml_south)    . qq{"\n};
    print {$page_fh} qq{  data-east="}         . html_escape($kml_east)     . qq{"\n};
    print {$page_fh} qq{  data-west="}         . html_escape($kml_west)     . qq{"\n};
    print {$page_fh} qq{  data-lat="}          . html_escape($LAT1)         . qq{"\n};
    print {$page_fh} qq{  data-lon="}          . html_escape($LON1_geo)     . qq{"\n};
    print {$page_fh} qq{  data-ck="$esc_ck"\n};
    print {$page_fh} qq{  data-meta="$esc_meta"\n};
    print {$page_fh} qq{  data-dcf="}          . html_escape($dcf_data_str)       . qq{"\n};
    print {$page_fh} qq{  data-lcf="}          . html_escape($lcf_data_str)       . qq{"\n};
    print {$page_fh} qq{  data-haat="}         . html_escape($haat_ft // '')      . qq{"\n};
    print {$page_fh} qq{  data-ant-amsl="}     . html_escape($ant_amsl_ft // '')  . qq{"\n};
    print {$page_fh} qq{  data-haat-radials="} . html_escape($haat_data_str)      . qq{"\n};
    print {$page_fh} qq{  data-default-base="$def_base">\n};
    print {$page_fh} <<'MAP_HTML';
  <button type="button" class="lr-tab-btn active" data-tab="map" onclick="lrSwitchTab('map')">Interactive Topo Map</button>
  <button type="button" class="lr-tab-btn" data-tab="static" onclick="lrSwitchTab('static')">Static SPLAT! Plots</button>
  <button type="button" class="lr-tab-btn" data-tab="shot" onclick="lrCaptureAndShow()">Screenshot (JPEG)</button>
</div>
<div id="tab-map" class="lr-tab-panel active">
  <div class="lr-controls">
    <label>Overlay:
      <select id="lr-overlay-select" style="font-size:13px; padding:2px 4px;">
MAP_HTML
    for my $i (0 .. $#overlays) {
      my $ov  = $overlays[$i];
      my $sel = ($i == 0) ? " selected" : "";
      print {$page_fh} "        <option value=\"" . html_escape($ov->{key}) . "\"$sel>" . html_escape($ov->{label}) . "</option>\n";
    }
    print {$page_fh} <<'MAP_HTML_MID';
      </select>
    </label>
    <label>Opacity: <input type="range" id="lr-opacity" min="0" max="100" value="65"> <span id="lr-opacity-val">65%</span></label>
MAP_HTML_MID
    if ($haat_data_str ne '') {
      print {$page_fh} "    <label><input type=\"checkbox\" id=\"lr-show-haat\"> Show HAAT Radials (2&ndash;10 mi)</label>\n";
    }
    print {$page_fh} <<'MAP_HTML_MID2';
    <label><input type="checkbox" id="lr-shot-ck" checked> Color Key in JPEG</label>
    <button type="button" class="lr-btn" onclick="lrCaptureAndShow()">Save JPEG Screenshot</button>
  </div>
  <div id="lrloss-map"></div>
  <div style="margin-top:8px;">
MAP_HTML_MID2
    if ($dcf_table_html) {
      print {$page_fh} "    <div id=\"lr-ck-dcf\">$dcf_table_html</div>\n";
    }
    else {
      print {$page_fh} "    <div id=\"lr-ck-dcf\"><img id=\"ck-legend-img\" src=\"$esc_dir/LRLoss1-ck.png\" height=\"180\" alt=\"Signal Level Color Key\"></div>\n";
    }
    if ($lcf_table_html) {
      print {$page_fh} "    <div id=\"lr-ck-lcf\" style=\"display:none;\">$lcf_table_html</div>\n";
    }
    elsif (-f "LRLoss2-ck.png") {
      print {$page_fh} "    <div id=\"lr-ck-lcf\" style=\"display:none;\"><img src=\"$esc_dir/LRLoss2-ck.png\" height=\"180\" alt=\"Path Loss Color Key\"></div>\n";
    }
    if ($haat_data_str ne '') {
      my $esc_haat = html_escape($haat_ft // 'N/A');
      my $esc_amsl = html_escape($ant_amsl_ft);
      print {$page_fh} <<"HAAT_CARD";
    <div class="haat-card">
      <div style="font-size:14px; font-weight:bold;">
        FCC Part 73.313(d) HAAT Polar Plot &mdash; Overall HAAT: <font color="blue">$esc_haat ft</font> &nbsp;|&nbsp; TX Antenna: <font color="blue">$esc_amsl ft AMSL</font>
      </div>
      <div class="haat-flex">
        <div>
          <canvas id="haat-polar-canvas" width="380" height="380" style="background:#fff; border:1px solid #999; border-radius:4px;"></canvas>
          <div style="margin-top:6px;">
            <a id="haat-png-dl" class="lr-btn" href="#" download="HAAT-polar.png" style="font-size:12px; padding:5px 10px;">Download HAAT Chart (PNG)</a>
          </div>
        </div>
        <div>$haat_table_html</div>
      </div>
    </div>
HAAT_CARD
    }
    print {$page_fh} <<'MAP_HTML2';
  </div>
</div>
<div id="tab-static" class="lr-tab-panel">
MAP_HTML2
  }

  my $esc_qual = html_escape($qual);
  if ($dcf_table_html) {
    print {$page_fh} "<br><center><b>Received Signal Power (dBm)</b>$dcf_table_html</center>\n";
    print {$page_fh} "<center><a href=\"$esc_dir/LRLoss1.png\"><img src=\"$esc_dir/LRLoss1.png\" height=\"480\"></a><br><b>$esc_qual</b></center>\n";
  }
  else {
    print {$page_fh} "<br><center><b>Received Signal Power (dBm)</b><br><img src=\"$esc_dir/LRLoss1-ck.png\" height=\"480\"><a href=\"$esc_dir/LRLoss1.png\"><img src=\"$esc_dir/LRLoss1.png\" height=\"480\"></a><br><b>$esc_qual</b></center>\n";
  }
  if ($lcf_table_html) {
    print {$page_fh} "<br><center><b>Path Loss (dB)</b>$lcf_table_html</center>\n";
    print {$page_fh} "<center><a href=\"$esc_dir/LRLoss2.png\"><img src=\"$esc_dir/LRLoss2.png\" height=\"480\"></a><br><b>$esc_qual</b></center>\n";
  }
  elsif (-f "LRLoss2-ck.png") {
    print {$page_fh} "<br><center><b>Path Loss (dB)</b><br><img src=\"$esc_dir/LRLoss2-ck.png\" height=\"480\"><a href=\"$esc_dir/LRLoss2.png\"><img src=\"$esc_dir/LRLoss2.png\" height=\"480\"></a><br><b>$esc_qual</b></center>\n";
  }
  else {
    print {$page_fh} "<br><center><b>Path Loss (dB)</b><br><a href=\"$esc_dir/LRLoss2.png\"><img src=\"$esc_dir/LRLoss2.png\" height=\"480\"></a><br><b>$esc_qual</b></center>\n";
  }

  if ($has_map_overlay) {
    print {$page_fh} <<'SHOT_HTML';
</div>
<div id="tab-shot" class="lr-tab-panel">
  <div class="lr-controls">
    <a id="shot-download" class="lr-btn" href="#" download="LRLoss-topo-map.jpg">Download JPEG</a>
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
  var txLat = parseFloat(app.dataset.lat);
  var txLon = parseFloat(app.dataset.lon);
  var overlaysMap = {};
  var overlayList = (app.dataset.overlays || '').split(';').filter(Boolean).map(function(item) {
    var p = item.split('|');
    var o = { key: p[0], label: p[1], url: p[2], trans: p[3] === '1', ck: p[4] };
    overlaysMap[o.key] = o;
    return o;
  });
  if (overlayList.length === 0) return;

  var antAmsl = parseFloat(app.dataset.antAmsl || '');
  var haatOverall = app.dataset.haat || '';
  var haatRadials = (app.dataset.haatRadials || '').split(',').filter(Boolean).map(function(item) {
    var p = item.split('|');
    var rHaat = parseFloat(p[2]);
    var color = (rHaat > 50) ? '#00aa00' : ((rHaat >= 0) ? '#cc8800' : '#cc2222');
    return { az: parseFloat(p[0]), terr: parseFloat(p[1]), rHaat: rHaat, color: color };
  });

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
  L.circleMarker([txLat, txLon], { radius: 6, color: '#ffffff', weight: 2, fillColor: '#ff2222', fillOpacity: 1 }).addTo(map).bindPopup('Transmitter');

  function destPoint(latDeg, lonDeg, brgDeg, distKm) {
    var R = 6371.0088;
    var rad = Math.PI / 180;
    var brg = brgDeg * rad;
    var lat1 = latDeg * rad;
    var lon1 = lonDeg * rad;
    var dr = distKm / R;
    var lat2 = Math.asin(Math.sin(lat1) * Math.cos(dr) + Math.cos(lat1) * Math.sin(dr) * Math.cos(brg));
    var lon2 = lon1 + Math.atan2(Math.sin(brg) * Math.sin(dr) * Math.cos(lat1), Math.cos(dr) - Math.sin(lat1) * Math.sin(lat2));
    return [lat2 / rad, lon2 / rad];
  }

  // HAAT 2-10 mi Leaflet layer group
  var haatGroup = L.layerGroup();
  var haatDrawItems = [];
  if (haatRadials.length > 0 && !isNaN(antAmsl)) {
    var r2Km  = 2 * 1.609344;
    var r10Km = 10 * 1.609344;
    L.circle([txLat, txLon], { radius: r2Km * 1000,  color: '#444444', weight: 1, dashArray: '4, 4', fill: false, interactive: false }).addTo(haatGroup);
    L.circle([txLat, txLon], { radius: r10Km * 1000, color: '#444444', weight: 1.5, dashArray: '4, 4', fill: false, interactive: false }).addTo(haatGroup);
    haatRadials.forEach(function(r) {
      var p2  = destPoint(txLat, txLon, r.az, r2Km);
      var p10 = destPoint(txLat, txLon, r.az, r10Km);
      L.polyline([[txLat, txLon], p2], { color: '#777777', weight: 1, dashArray: '3, 3', interactive: false }).addTo(haatGroup);
      var line = L.polyline([p2, p10], { color: r.color, weight: 3, opacity: 0.9 }).addTo(haatGroup);
      var sign = (r.rHaat > 0) ? '+' : '';
      var lblTxt = r.az + '&deg;: ' + sign + r.rHaat.toFixed(1) + "'";
      line.bindPopup(
        '<b>Azimuth ' + r.az + '&deg;</b><br>'
        + 'Avg Terrain (2&ndash;10 mi): ' + r.terr.toFixed(1) + ' ft AMSL<br>'
        + 'TX Antenna: ' + antAmsl.toFixed(1) + ' ft AMSL<br>'
        + 'Directional HAAT: <b>' + sign + r.rHaat.toFixed(1) + ' ft</b>'
      );
      L.marker(p10, {
        interactive: false,
        icon: L.divIcon({
          className: 'haat-radial-lbl',
          html: '<span style="color:' + r.color + ';">' + lblTxt + '</span>',
          iconSize: [74, 16],
          iconAnchor: [37, 8]
        })
      }).addTo(haatGroup);
      haatDrawItems.push({ az: r.az, p2: p2, p10: p10, color: r.color, lbl: r.az + '\u00B0: ' + sign + r.rHaat.toFixed(1) + "'" });
    });
  }

  var showHaatChk = document.getElementById('lr-show-haat');
  if (showHaatChk) {
    showHaatChk.addEventListener('change', function() {
      if (this.checked) haatGroup.addTo(map);
      else map.removeLayer(haatGroup);
    });
  }

  // Draw HAAT Polar Chart onto #haat-polar-canvas
  (function drawHaatPolar() {
    var pc = document.getElementById('haat-polar-canvas');
    if (!pc || haatRadials.length === 0 || isNaN(antAmsl)) return;
    var pctx = pc.getContext('2d');
    var pw = pc.width, ph = pc.height;
    var cx = pw / 2, cy = ph / 2;
    var maxR = 132, minR = 24;

    var vals = haatRadials.map(function(r) { return r.terr; });
    vals.push(antAmsl);
    var minV = Math.min.apply(null, vals);
    var maxV = Math.max.apply(null, vals);
    var lo = Math.floor((minV - 30) / 50) * 50;
    var hi = Math.ceil((maxV + 30) / 50) * 50;
    if (hi <= lo) hi = lo + 100;

    function valToR(v) {
      return minR + ((v - lo) / (hi - lo)) * (maxR - minR);
    }

    pctx.fillStyle = '#ffffff';
    pctx.fillRect(0, 0, pw, ph);

    // Elevation rings
    var step = (hi - lo <= 200) ? 50 : ((hi - lo <= 500) ? 100 : 200);
    pctx.font = '10px Helvetica, Arial, sans-serif';
    for (var rv = lo; rv <= hi; rv += step) {
      var rr = valToR(rv);
      pctx.beginPath();
      pctx.arc(cx, cy, rr, 0, Math.PI * 2);
      pctx.strokeStyle = '#dddddd';
      pctx.lineWidth = 1;
      pctx.stroke();
      pctx.fillStyle = '#666666';
      pctx.fillText(rv + "'", cx + 3, cy - rr + 10);
    }

    // Compass spokes & labels
    var dirs = ['N (0\u00B0)', '45\u00B0', 'E (90\u00B0)', '135\u00B0', 'S (180\u00B0)', '225\u00B0', 'W (270\u00B0)', '315\u00B0'];
    pctx.font = 'bold 11px Helvetica, Arial, sans-serif';
    pctx.textAlign = 'center';
    pctx.textBaseline = 'middle';
    for (var i = 0; i < 8; i++) {
      var az = i * 45;
      var th = (az - 90) * Math.PI / 180;
      pctx.beginPath();
      pctx.moveTo(cx + minR * Math.cos(th), cy + minR * Math.sin(th));
      pctx.lineTo(cx + maxR * Math.cos(th), cy + maxR * Math.sin(th));
      pctx.strokeStyle = '#cccccc';
      pctx.lineWidth = 1;
      pctx.stroke();
      pctx.fillStyle = '#222222';
      pctx.fillText(dirs[i], cx + (maxR + 24) * Math.cos(th), cy + (maxR + 20) * Math.sin(th));
    }

    // Filled average terrain polygon
    pctx.beginPath();
    haatRadials.forEach(function(r, idx) {
      var th = (r.az - 90) * Math.PI / 180;
      var radR = valToR(r.terr);
      var x = cx + radR * Math.cos(th);
      var y = cy + radR * Math.sin(th);
      if (idx === 0) pctx.moveTo(x, y);
      else pctx.lineTo(x, y);
    });
    pctx.closePath();
    pctx.fillStyle = 'rgba(160, 110, 50, 0.30)';
    pctx.fill();
    pctx.strokeStyle = '#7a4b1e';
    pctx.lineWidth = 2;
    pctx.stroke();

    // Dashed TX Antenna AMSL reference circle
    var antR = valToR(antAmsl);
    pctx.save();
    pctx.beginPath();
    pctx.arc(cx, cy, antR, 0, Math.PI * 2);
    pctx.setLineDash([6, 4]);
    pctx.strokeStyle = '#1d5bbf';
    pctx.lineWidth = 2;
    pctx.stroke();
    pctx.restore();

    // Colored dots on each radial vertex
    haatRadials.forEach(function(r) {
      var th = (r.az - 90) * Math.PI / 180;
      var radR = valToR(r.terr);
      var x = cx + radR * Math.cos(th);
      var y = cy + radR * Math.sin(th);
      pctx.beginPath();
      pctx.arc(x, y, 4, 0, Math.PI * 2);
      pctx.fillStyle = r.color;
      pctx.fill();
      pctx.strokeStyle = '#ffffff';
      pctx.lineWidth = 1;
      pctx.stroke();
    });

    // Legend strip at bottom of polar chart
    pctx.textAlign = 'left';
    pctx.textBaseline = 'alphabetic';
    pctx.font = '10px Helvetica, Arial, sans-serif';
    pctx.fillStyle = '#7a4b1e';
    pctx.fillRect(12, ph - 18, 12, 8);
    pctx.fillStyle = '#222222';
    pctx.fillText('Avg Terrain (AMSL)', 28, ph - 10);
    pctx.strokeStyle = '#1d5bbf';
    pctx.lineWidth = 2;
    pctx.beginPath(); pctx.moveTo(138, ph - 14); pctx.lineTo(154, ph - 14); pctx.stroke();
    pctx.fillText('Ant: ' + antAmsl.toFixed(1) + "' AMSL", 158, ph - 10);
    pctx.fillText('HAAT: ' + haatOverall + "'", 275, ph - 10);

    var dlBtn = document.getElementById('haat-png-dl');
    if (dlBtn) {
      dlBtn.href = pc.toDataURL('image/png');
      dlBtn.download = 'HAAT-' + app.dataset.lat + '_' + app.dataset.lon + '.png';
    }
  })();

  var rfOverlay = null;
  var processedUrls = {};
  var activeOv = overlayList[0];
  var opacitySlider = document.getElementById('lr-opacity');
  var opacityVal = document.getElementById('lr-opacity-val');
  var ovSelect = document.getElementById('lr-overlay-select');

  function updateLegendVisibility(ckType) {
    var dcfDiv = document.getElementById('lr-ck-dcf');
    var lcfDiv = document.getElementById('lr-ck-lcf');
    if (dcfDiv) dcfDiv.style.display = (ckType === 'lcf' && lcfDiv) ? 'none' : 'block';
    if (lcfDiv) lcfDiv.style.display = (ckType === 'lcf') ? 'block' : 'none';
  }

  function applyOverlayUrl(url) {
    var op = parseInt(opacitySlider.value, 10) / 100;
    if (rfOverlay) {
      rfOverlay.setUrl(url);
      rfOverlay.setOpacity(op);
    } else {
      rfOverlay = L.imageOverlay(url, bounds, { opacity: op }).addTo(map);
    }
  }

  function loadOverlay(ov) {
    activeOv = ov;
    updateLegendVisibility(ov.ck);
    if (ov.trans) {
      applyOverlayUrl(ov.url);
      return;
    }
    if (processedUrls[ov.key]) {
      applyOverlayUrl(processedUrls[ov.key]);
      return;
    }
    var rawImg = new Image();
    rawImg.onload = function() {
      var c = document.createElement('canvas');
      c.width = rawImg.naturalWidth; c.height = rawImg.naturalHeight;
      var cx = c.getContext('2d');
      cx.drawImage(rawImg, 0, 0);
      var imgData = cx.getImageData(0, 0, c.width, c.height);
      var d = imgData.data;
      for (var i = 0; i < d.length; i += 4) {
        if (d[i] >= 245 && d[i + 1] >= 245 && d[i + 2] >= 245) d[i + 3] = 0;
      }
      cx.putImageData(imgData, 0, 0);
      processedUrls[ov.key] = c.toDataURL('image/png');
      if (activeOv.key === ov.key) {
        applyOverlayUrl(processedUrls[ov.key]);
      }
    };
    rawImg.src = ov.url;
  }

  loadOverlay(activeOv);
  if (ovSelect) {
    ovSelect.addEventListener('change', function() {
      var ov = overlaysMap[this.value];
      if (ov) loadOverlay(ov);
    });
  }
  opacitySlider.addEventListener('input', function() {
    opacityVal.textContent = this.value + '%';
    if (rfOverlay) rfOverlay.setOpacity(parseInt(this.value, 10) / 100);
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
      var mapEl = document.getElementById('lrloss-map');
      var w = mapEl.clientWidth, h = mapEl.clientHeight;
      var ckChk = document.getElementById('lr-shot-ck');
      var paletteRaw = (activeOv && activeOv.ck === 'lcf') ? (app.dataset.lcf || '') : (app.dataset.dcf || '');
      var levels = paletteRaw ? paletteRaw.split(',').map(function(item) {
        var p = item.split('|');
        return { label: p[0], bg: p[1], fg: p[2] };
      }) : [];
      var ckRows = (ckChk && ckChk.checked && levels.length > 0) ? (levels.length > 16 ? 2 : 1) : 0;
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
      var layersToDraw = (typeof activeBase.getLayers === 'function') ? activeBase.getLayers() : [activeBase];
      layersToDraw.forEach(function(lyr) {
        var tileContainer = (typeof lyr.getContainer === 'function') ? lyr.getContainer() : null;
        if (tileContainer) {
          tileContainer.querySelectorAll('img.leaflet-tile').forEach(function(tile) {
            if (tile.complete && tile.naturalWidth > 0) {
              var r = tile.getBoundingClientRect();
              ctx.drawImage(tile, r.left - mapRect.left, r.top - mapRect.top, r.width, r.height);
            }
          });
        }
      });
      if (rfOverlay) {
        var ov = rfOverlay.getElement();
        if (ov && ov.complete && ov.naturalWidth > 0) {
          var ro = ov.getBoundingClientRect();
          ctx.save();
          ctx.globalAlpha = parseInt(opacitySlider.value, 10) / 100;
          ctx.drawImage(ov, ro.left - mapRect.left, ro.top - mapRect.top, ro.width, ro.height);
          ctx.restore();
        }
      }
      if (showHaatChk && showHaatChk.checked && haatDrawItems.length > 0) {
        var txPt = map.latLngToContainerPoint([txLat, txLon]);
        haatDrawItems.forEach(function(hd) {
          var p2  = map.latLngToContainerPoint(hd.p2);
          var p10 = map.latLngToContainerPoint(hd.p10);
          ctx.save();
          ctx.strokeStyle = '#777777';
          ctx.lineWidth = 1;
          ctx.setLineDash([3, 3]);
          ctx.beginPath(); ctx.moveTo(txPt.x, txPt.y); ctx.lineTo(p2.x, p2.y); ctx.stroke();
          ctx.setLineDash([]);
          ctx.strokeStyle = hd.color;
          ctx.lineWidth = 3;
          ctx.beginPath(); ctx.moveTo(p2.x, p2.y); ctx.lineTo(p10.x, p10.y); ctx.stroke();
          ctx.font = 'bold 10px Helvetica, Arial, sans-serif';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          var lw = ctx.measureText(hd.lbl).width;
          ctx.fillStyle = 'rgba(255,255,255,0.90)';
          ctx.fillRect(p10.x - lw / 2 - 3, p10.y - 8, lw + 6, 15);
          ctx.strokeStyle = '#444444';
          ctx.lineWidth = 1;
          ctx.strokeRect(p10.x - lw / 2 - 3, p10.y - 8, lw + 6, 15);
          ctx.fillStyle = hd.color;
          ctx.fillText(hd.lbl, p10.x, p10.y);
          ctx.restore();
        });
      }
      var pt = map.latLngToContainerPoint([txLat, txLon]);
      ctx.beginPath(); ctx.arc(pt.x, pt.y, 6, 0, Math.PI * 2);
      ctx.fillStyle = '#ff2222'; ctx.fill();
      ctx.lineWidth = 2; ctx.strokeStyle = '#ffffff'; ctx.stroke();
      var ckImg = document.getElementById('ck-legend-img');
      if (ckChk && ckChk.checked && levels.length === 0 && ckImg && ckImg.complete && ckImg.naturalWidth > 0) {
        var maxH = Math.min(180, h - 20);
        var scale = maxH / ckImg.naturalHeight;
        var cw = ckImg.naturalWidth * scale, ch = ckImg.naturalHeight * scale;
        ctx.fillStyle = 'rgba(255,255,255,0.85)';
        ctx.fillRect(8, h - ch - 12, cw + 8, ch + 8);
        ctx.drawImage(ckImg, 12, h - ch - 8, cw, ch);
      }
      ctx.restore();
      if (barH > 0) {
        var perRow = Math.ceil(levels.length / ckRows);
        var rowH = 22;
        for (var rIdx = 0; rIdx < ckRows; rIdx++) {
          var slice = levels.slice(rIdx * perRow, (rIdx + 1) * perRow);
          var cellW = w / slice.length;
          var y0 = h + rIdx * rowH;
          var fontPx = Math.max(8, Math.min(11, Math.floor(cellW / 5.5)));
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
      var footerTxt = app.dataset.meta + (activeOv ? (' | ' + activeOv.label) : '');
      ctx.fillText(footerTxt, 10, h + barH + 17);
      var statusEl = document.getElementById('shot-status');
      try {
        var jpegUrl = canvas.toDataURL('image/jpeg', 0.92);
        document.getElementById('shot-preview').src = jpegUrl;
        var dl = document.getElementById('shot-download');
        dl.href = jpegUrl;
        dl.download = 'LRLoss-' + (activeOv ? activeOv.key : 'topo') + '-' + app.dataset.lat + '_' + app.dataset.lon + '.jpg';
        statusEl.textContent = 'Captured ' + w + 'x' + (h + barH + footerH) + ' JPEG.';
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

  print {$page_fh} "<br><center><a href=\"$esc_dir/LRLoss.pdf\"><font face=\"Helvetica\" target=\"_blank\"><b>PDF File</b></font></a></center>\n";
  print {$page_fh} "</center></body></html>\n";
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

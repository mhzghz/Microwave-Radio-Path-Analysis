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
    lat_d       => sprintf("%02.0f", $lat_d),
    lon_d       => sprintf("%03.0f", $lon_d),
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
          statusEl.textContent = 'Analysis complete! Loading results...';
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
    $rx_ant_ht     = 3;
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

  write_status("Looking up transmitter location...");
  my $primary = $active_sites[0];
  my ($state, $country, $city) = ('', 'N/A', 'N/A');
  eval {
    my $geocoder = Geo::Coder::OSM->new();
    if ($geocoder && $geocoder->can('ua') && $geocoder->ua) {
      $geocoder->ua->timeout(5);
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

  my $use_hd = ($country eq "United States" && $quality eq "High / Slow" && -d $splatdirhd) ? 1 : 0;
  my $active_dir = $use_hd ? $splatdirhd : $splatdir;
  my @hd_args    = $use_hd ? ("-hd", "-sdelim", "_") : ();
  my $qual       = $use_hd
    ? "SRTMv3 1 Arc-Second Resolution (HD)"
    : "SRTMv3 3 Arc-Second Resolution (Standard)";

  my @warnings;
  if ($country eq "United States") {
    my $check = $use_hd
      ? sprintf("%s/%.f_%.f_%.f_%.f-hd.sdf", $splatdirhd, $primary->{lat_d}, ($primary->{lat_d} + 1), $primary->{lon_d}, ($primary->{lon_d} + 1))
      : sprintf("%s/%.f_%.f_%.f_%.f.sdf",    $splatdir,   $primary->{lat_d}, ($primary->{lat_d} + 1), $primary->{lon_d}, ($primary->{lon_d} + 1));
    if (!-f $check) {
      push @warnings, "<p><font color=\"red\"><b>Elevation Data Unavailable for: " . html_escape($check) . "</b></font></p>\n";
    }
  }

  ## Run SPLAT! (Standard Plot + RF-Only -ngs Overlay)
  #
  write_status("Generating Line-of-Sight plot (1/2)...");
  run_quiet(
    $splat, @hd_args,
    "-t", @qth_files,
    "-c", $rx_ant_ht_ft, "-R", $cov_mi, "-m", $k,
    "-png", "-o", "LOSMap", "-sc", "-imperial", "-kml",
    "-d", $active_dir, @extra_geo_args
  );

  write_status("Generating Line-of-Sight Map Overlay (2/2)...");
  run_quiet(
    $splat, @hd_args,
    "-t", @qth_files,
    "-c", $rx_ant_ht_ft, "-R", $cov_mi, "-m", $k,
    "-ngs", "-png", "-o", "LOSMap-ngs", "-sc", "-imperial", "-kml",
    "-d", $active_dir
  );

  my ($kml_north, $kml_south, $kml_east, $kml_west);
  my $kml_src = (-f "LOSMap-ngs.kml") ? "LOSMap-ngs.kml" : "LOSMap.kml";
  if (-f $kml_src && open(my $kml_fh, "<", $kml_src)) {
    local $/ = undef;
    my $kml = <$kml_fh>;
    close($kml_fh);
    ($kml_north) = $kml =~ m{<north>\s*([-+]?\d+(?:\.\d+)?)\s*</north>}i;
    ($kml_south) = $kml =~ m{<south>\s*([-+]?\d+(?:\.\d+)?)\s*</south>}i;
    ($kml_east)  = $kml =~ m{<east>\s*([-+]?\d+(?:\.\d+)?)\s*</east>}i;
    ($kml_west)  = $kml =~ m{<west>\s*([-+]?\d+(?:\.\d+)?)\s*</west>}i;
  }

  my $overlay_file        = "LOSMap-ngs.png";
  my $overlay_transparent = 0;
  if (-f $overlay_file && defined $kml_north && defined $kml_south && defined $kml_east && defined $kml_west) {
    write_status("Preparing Map Overlay Image...");
    my $gdal_translate = find_bin('gdal_translate');
    my $gdalwarp       = find_bin('gdalwarp');
    my $magick         = find_bin('convert', 'magick');
    my $src_png        = $overlay_file;

    if ($gdal_translate && $gdalwarp) {
      my $rc1 = run_quiet(
        $gdal_translate, "-of", "GTiff",
        "-a_srs", "EPSG:4326",
        "-a_ullr", $kml_west, $kml_north, $kml_east, $kml_south,
        $overlay_file, "overlay_4326.tif"
      );
      if ($rc1 == 0 && -f "overlay_4326.tif") {
        my $rc2 = run_quiet(
          $gdalwarp, "-t_srs", "EPSG:3857", "-r", "near",
          "-te_srs", "EPSG:4326",
          "-te", $kml_west, $kml_south, $kml_east, $kml_north,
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

  my $dcf_data_str   = join(',', map { "$_->{label}|$_->{hex}|$_->{fg}" } @los_swatches);
  my $sites_data_str = join(';', map { "$_->{name}|$_->{lat}|$_->{lon_geo}" } @active_sites);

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
  .lr-controls { margin-bottom: 10px; font-family: Helvetica, Arial, sans-serif; font-size: 13px; display: flex; flex-wrap: wrap; gap: 14px; justify-content: center; align-items: center; }
  #lrloss-map { width: 100%; height: 600px; border: 1px solid #555; background: #e5e5e5; }
  #shot-preview { max-width: 100%; border: 1px solid #444; background: #fff; margin-top: 8px; }
  .lr-btn { background: #2c5aa0; color: #fff; border: none; padding: 7px 14px; border-radius: 4px; cursor: pointer; font-weight: bold; text-decoration: none; display: inline-block; font-family: Helvetica, Arial, sans-serif; font-size: 13px; }
  .lr-btn:hover { background: #1e4278; }
  .tx-site-label { background: rgba(255,255,255,0.90); border: 1px solid #cc0000; border-radius: 4px; color: #990000; font-family: Helvetica, Arial, sans-serif; font-size: 12px; font-weight: bold; padding: 3px 6px; white-space: nowrap; box-shadow: 1px 1px 3px rgba(0,0,0,0.4); }
</style>
</head>
<body bgcolor="#D3D3D3" text="#000000" link="blue">
<font face="Helvetica">
<center><h1>Line-of-Sight Path Analysis Results</h1></center>
<blockquote>
WEB_HEAD

  print {$page_fh} $_ for @warnings;

  for my $s (@active_sites) {
    if (-f $s->{report_file} && open(my $rep_fh, "<", $s->{report_file})) {
      local $/ = undef;
      my $report = <$rep_fh>;
      close($rep_fh);

      my $esc_name    = html_escape($s->{name});
      my $esc_lat_abs = html_escape($s->{lat_abs});
      my $esc_lon_abs = html_escape($s->{lon_abs});
      my $esc_lat_dir = html_escape($s->{lat_dir});
      my $esc_lon_dir = html_escape($s->{lon_dir});

      print {$page_fh} "<b><u>$esc_name</u></b><br><br>\n";
      print {$page_fh} "<blockquote>\n";
      print {$page_fh} "<table border=\"0\" cellpadding=\"2\">\n";
      print {$page_fh} "<tr>\n<td bgcolor=\"#CCCCBB\">\n<pre>\n";
      print {$page_fh} "<b>   User Supplied Site Location :</b> <font color=\"blue\">$esc_lat_abs</font> $esc_lat_dir / <font color=\"blue\">$esc_lon_abs</font> $esc_lon_dir\n";
      print {$page_fh} $report;
      print {$page_fh} "</pre>\n</td></tr></table></blockquote><br>\n";
    }
  }

  print {$page_fh} "</blockquote><center>\n";
  print {$page_fh} "<b>Approximate Line-of-Sight Radio Coverage with " . html_escape($rx_ant_ht_ft) . " ft (" . html_escape($rx_ant_ht_m) . " m) Receive Antenna Height<br>";
  print {$page_fh} "K-Factor: " . html_escape($k_str) . "&nbsp;&nbsp;Radius: " . html_escape($cov_mi) . " miles (" . html_escape($cov_km) . " km)&nbsp;&nbsp;";
  print {$page_fh} "Region: " . html_escape("$country ($city, $state)") . "&nbsp;&nbsp;Terrain: " . html_escape($qual) . "</b>\n";

  my $has_map_overlay = (-f $overlay_file && defined $kml_north && defined $kml_south && defined $kml_east && defined $kml_west) ? 1 : 0;
  if ($has_map_overlay) {
    my $esc_overlay = html_escape($overlay_file);
    my $esc_meta    = html_escape("Site 1: $primary->{lat}, $primary->{lon_geo} | K: $k_str | Radius: $cov_mi mi | Rx Ht: $rx_ant_ht_ft ft | GBPPR Radiation Laboratory");
    my $def_base    = ($country eq "United States") ? "usgs" : "esri";
    print {$page_fh} qq{<div class="lr-tabs" id="lrloss-app"\n};
    print {$page_fh} qq{  data-overlay="$esc_dir/$esc_overlay"\n};
    print {$page_fh} qq{  data-transparent="$overlay_transparent"\n};
    print {$page_fh} qq{  data-north="} . html_escape($kml_north) . qq{"\n};
    print {$page_fh} qq{  data-south="} . html_escape($kml_south) . qq{"\n};
    print {$page_fh} qq{  data-east="}  . html_escape($kml_east)  . qq{"\n};
    print {$page_fh} qq{  data-west="}  . html_escape($kml_west)  . qq{"\n};
    print {$page_fh} qq{  data-lat="}   . html_escape($primary->{lat})     . qq{"\n};
    print {$page_fh} qq{  data-lon="}   . html_escape($primary->{lon_geo}) . qq{"\n};
    print {$page_fh} qq{  data-sites="} . html_escape($sites_data_str)     . qq{"\n};
    print {$page_fh} qq{  data-meta="$esc_meta"\n};
    print {$page_fh} qq{  data-dcf="}   . html_escape($dcf_data_str)       . qq{"\n};
    print {$page_fh} qq{  data-default-base="$def_base">\n};
    print {$page_fh} <<'MAP_HTML';
  <button type="button" class="lr-tab-btn active" data-tab="map" onclick="lrSwitchTab('map')">Interactive Topo Map</button>
  <button type="button" class="lr-tab-btn" data-tab="static" onclick="lrSwitchTab('static')">Static SPLAT! Plot</button>
  <button type="button" class="lr-tab-btn" data-tab="shot" onclick="lrCaptureAndShow()">Screenshot (JPEG)</button>
</div>
<div id="tab-map" class="lr-tab-panel active">
  <div class="lr-controls">
    <label>Overlay Opacity: <input type="range" id="lr-opacity" min="0" max="100" value="65"> <span id="lr-opacity-val">65%</span></label>
    <label><input type="checkbox" id="lr-shot-ck" checked> Include Color Key in Screenshot</label>
    <button type="button" class="lr-btn" onclick="lrCaptureAndShow()">Save JPEG Screenshot</button>
  </div>
  <div id="lrloss-map"></div>
  <div style="margin-top:8px;">
    <b>Map Coverage Colors</b>
MAP_HTML
    print {$page_fh} $legend_table_html;
    print {$page_fh} <<'MAP_HTML2';
  </div>
</div>
<div id="tab-static" class="lr-tab-panel">
MAP_HTML2
  }

  print {$page_fh} "<p><b>Map Coverage Colors</b></p>\n$legend_table_html";
  print {$page_fh} "<p><a href=\"$esc_dir/LOSMap.png\"><img src=\"$esc_dir/LOSMap.png\" height=\"480\" width=\"640\"></a></p>\n";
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
  var sites = (app.dataset.sites || '').split(';').filter(Boolean).map(function(item) {
    var p = item.split('|');
    return { name: p[0], lat: parseFloat(p[1]), lon: parseFloat(p[2]) };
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
  var activeBase = (app.dataset.defaultBase === 'usgs') ? baseLayers["USGS US Topo"] : baseLayers["Esri World Topo"];
  var map = L.map('lrloss-map', { layers: [activeBase] });
  map.fitBounds(bounds);
  map.on('baselayerchange', function(e) { activeBase = e.layer; });
  L.control.layers(baseLayers, null, { collapsed: false }).addTo(map);

  sites.forEach(function(s, index) {

    // TX site marker
    var marker = L.circleMarker([s.lat, s.lon], {
        radius: 6,
        color: '#ffffff',
        weight: 2,
        fillColor: '#ff2222',
        fillOpacity: 1
    }).addTo(map);

    // Permanent TX site label
    marker.bindTooltip(s.name, {
        permanent: true,
        direction: 'right',
        offset: [10, 0],
        className: 'tx-site-label'
    });

    // Retain clickable popup
    marker.bindPopup(
        '<b>' + s.name + '</b><br>' +
        s.lat.toFixed(6) + ', ' + s.lon.toFixed(6)
    );

  });

  var rfOverlay = null;
  var opacitySlider = document.getElementById('lr-opacity');
  var opacityVal = document.getElementById('lr-opacity-val');
  function addOverlay(url) {
    rfOverlay = L.imageOverlay(url, bounds, { opacity: parseInt(opacitySlider.value, 10) / 100 }).addTo(map);
  }
  if (app.dataset.transparent === '1') {
    addOverlay(app.dataset.overlay);
  } else {
    var rawImg = new Image();
    rawImg.onload = function() {
      var c = document.createElement('canvas');
      c.width = rawImg.naturalWidth; c.height = rawImg.naturalHeight;
      var cx = c.getContext('2d');
      cx.drawImage(rawImg, 0, 0);
      var imgData = cx.getImageData(0, 0, c.width, c.height);
      var d = imgData.data;
	  var sx = Math.min(4, c.width - 1), sy = Math.min(4, c.height - 1);
	  var bgIdx = (sy * c.width + sx) * 4;
	  var bgR = d[bgIdx], bgG = d[bgIdx + 1], bgB = d[bgIdx + 2];
      for (var i = 0; i < d.length; i += 4) {
		var r = d[i], g = d[i + 1], b = d[i + 2];
		if ((r >= 245 && g >= 245 && b >= 245) || (Math.abs(r - bgR) <= 15 && Math.abs(g - bgG) <= 15 && Math.abs(b - bgB) <= 15)) {
          d[i + 3] = 0;
        }
      }
      cx.putImageData(imgData, 0, 0);
      addOverlay(c.toDataURL('image/png'));
    };
    rawImg.src = app.dataset.overlay;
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

    sites.forEach(function(s) {

    var pt = map.latLngToContainerPoint([s.lat, s.lon]);

    // TX marker
    ctx.beginPath();
    ctx.arc(pt.x, pt.y, 6, 0, Math.PI * 2);
    ctx.fillStyle = '#ff2222';
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = '#ffffff';
    ctx.stroke();

    // TX label
    var label = s.name;

    ctx.font = 'bold 12px Helvetica, Arial, sans-serif';

    var tw = ctx.measureText(label).width;

    var lx = pt.x + 11;
    var ly = pt.y - 7;

    ctx.fillStyle = 'rgba(255,255,255,0.90)';
    ctx.fillRect(lx - 3, ly - 12, tw + 6, 18);

    ctx.strokeStyle = '#cc0000';
    ctx.lineWidth = 1;
    ctx.strokeRect(lx - 3, ly - 12, tw + 6, 18);

    ctx.fillStyle = '#990000';
    ctx.fillText(label, lx, ly + 1);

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

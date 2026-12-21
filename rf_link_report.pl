#!/usr/bin/perl

## --> Microwave Radio Path Analysis - Satellite Overview, rf_link_report.pl
## --> Green Bay Professional Packet Radio, www.gbppr.net
#
# Visit 'www.gbppr.net/splat' for more information.
#
## This file Copyright 2003,2026 <contact@gbppr.net> under the GPL.
## NO WARRANTY.  Please send bug reports / patches. | Human + AI (Gemini)

use strict;
use warnings;
use Getopt::Long qw(GetOptions);
use POSIX qw(floor ceil);
use File::Path qw(make_path);
use LWP::UserAgent;
use GD;

use constant PI             => 4 * atan2(1, 1);
use constant EARTH_RADIUS_M => 6_378_137.0;   # Earth radius in meters: 6_378_137.0 (WGS84) or 6_371_000.0 (mean)
use constant C_GHZ_M        => 0.299792458;

my %LAYERS = (
    topo => {
        id       => 'opentopomap',
        url      => 'https://tile.opentopomap.org/{z}/{x}/{y}.png',
        max_zoom => 15,
        attr     => 'Map: (c) OpenStreetMap contributors, SRTM | OpenTopoMap (CC-BY-SA)',
        halo     => [255, 255, 255],
        line     => [220, 30, 30],
    },
    usgs => {
        id       => 'usgstopo',
        url      => 'https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}',
        max_zoom => 15,
        attr     => 'Map: U.S. Geological Survey (The National Map)',
        halo     => [255, 255, 255],
        line     => [210, 20, 20],
    },
    sat => {
        id       => 'esri_imagery',
        url      => 'https://services.arcgisonline.com/arcgis/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
        max_zoom => 16,
        attr     => 'Imagery: Esri, Maxar, Earthstar Geographics, GIS User Community',
        halo     => [0, 0, 0],
        line     => [255, 225, 0],
    },
);

my $TERRARIUM_URL = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';

# Defaults
my ($lat1, $lon1, $lat2, $lon2);
my $name1          = 'TX';
my $name2          = 'RX';
my $h1             = 25.0;          # TX antenna height AGL (m)
my $h2             = 25.0;          # RX antenna height AGL (m)
my $freq_ghz       = 5.8;           # Frequency (GHz)
my $k_factor       = 4.0 / 3.0;     # Effective Earth radius factor
my $map_type       = 'sat';         # sat | topo | usgs
my $clutter_mode   = 'auto';        # auto | none
my $tree_h         = 15.0;          # Estimated forest canopy height (m)
my $bldg_h         = 10.0;          # Estimated urban building height (m)
my $out_file       = 'rf_report.jpg';
my $width          = 1200;
my $map_height     = 700;
my $profile_height = 560;
my $quality        = 92;
my $samples        = 240;
my $cache_dir      = './tile_cache';
my $max_zoom_override;

GetOptions(
    'lat1=f'           => \$lat1,
    'lon1=f'           => \$lon1,
    'lat2=f'           => \$lat2,
    'lon2=f'           => \$lon2,
    'name1=s'          => \$name1,
    'name2=s'          => \$name2,
    'h1=f'             => \$h1,
    'h2=f'             => \$h2,
    'freq=f'           => \$freq_ghz,
    'k=f'              => \$k_factor,
    'map=s'            => \$map_type,
    'clutter=s'        => \$clutter_mode,
    'tree-h=f'         => \$tree_h,
    'bldg-h=f'         => \$bldg_h,
    'out=s'            => \$out_file,
    'width=i'          => \$width,
    'map-height=i'     => \$map_height,
    'profile-height=i' => \$profile_height,
    'quality=i'        => \$quality,
    'samples=i'        => \$samples,
    'cache=s'          => \$cache_dir,
    'max-zoom=i'       => \$max_zoom_override,
) or die usage();

die usage() unless defined $lat1 && defined $lon1 && defined $lat2 && defined $lon2;
die "Unknown --map '$map_type'. Use: sat, topo, or usgs\n" unless exists $LAYERS{$map_type};
die "Unknown --clutter '$clutter_mode'. Use: auto or none\n" unless $clutter_mode =~ /^(?:auto|none)$/i;
die "--freq must be > 0\n" unless $freq_ghz > 0;
die "--k must be > 0\n"    unless $k_factor > 0;

my $ua = LWP::UserAgent->new(
    timeout => 15,
    agent   => 'RFLinkReport/1.0 (local-perl-script)',
);
my %mem_tiles;

# =========================================================================
# 1. PATH GEOMETRY, DEM ELEVATION & SATELLITE CLUTTER ANALYSIS
# =========================================================================
my ($dist_m, $az_tx_rx, $az_rx_tx) = link_metrics($lat1, $lon1, $lat2, $lon2);
die "TX and RX coordinates are identical.\n" if $dist_m < 1.0;
my $dist_km = $dist_m / 1000.0;
my $dist_mi = $dist_km * 0.621371;

my $dem_zoom = ($dist_km > 150) ? 11 : ($dist_km > 60) ? 12 : ($dist_km > 25) ? 13 : 14;
my $sat_zoom = ($dist_km > 80)  ? 14 : 15;

my @pts = great_circle_points($lat1, $lon1, $lat2, $lon2, $samples);

my @ground_m;
for my $pt (@pts) {
    push @ground_m, sample_terrarium_m($ua, $dem_zoom, $pt->[0], $pt->[1], $cache_dir, \%mem_tiles);
}

# Estimate clutter along path using high-res Esri satellite imagery + DEM slope
my @clutter_m   = (0.0) x scalar(@pts);
my @clutter_cls = ('open') x scalar(@pts);

if (lc($clutter_mode) eq 'auto') {
    my $step_m = $dist_m / $#pts;
    for my $i (0 .. $#pts) {
        my $slope;
        if ($i == 0) {
            $slope = abs($ground_m[1] - $ground_m[0]) / $step_m;
        } elsif ($i == $#pts) {
            $slope = abs($ground_m[-1] - $ground_m[-2]) / $step_m;
        } else {
            $slope = abs($ground_m[$i+1] - $ground_m[$i-1]) / (2.0 * $step_m);
        }
        my ($ch, $cls) = estimate_sat_clutter(
            $ua, $LAYERS{sat}, $sat_zoom, $pts[$i][0], $pts[$i][1],
            $slope, $tree_h, $bldg_h, $cache_dir, \%mem_tiles
        );
        $clutter_m[$i]   = $ch;
        $clutter_cls[$i] = $cls;
    }

    # 3-point median filter to remove single-pixel noise (e.g. vehicles/shadows)
    my @sm_h   = @clutter_m;
    my @sm_cls = @clutter_cls;
    for my $i (1 .. $#pts - 1) {
        my @idx = sort { $clutter_m[$a] <=> $clutter_m[$b] } ($i - 1, $i, $i + 1);
        $sm_h[$i]   = $clutter_m[$idx[1]];
        $sm_cls[$i] = $clutter_cls[$idx[1]];
    }
    @clutter_m   = @sm_h;
    @clutter_cls = @sm_cls;
    # Do not apply artificial clutter on top of TX/RX tower pads
    $clutter_m[0] = 0.0;  $clutter_cls[0] = 'open';
    $clutter_m[-1] = 0.0; $clutter_cls[-1] = 'open';
}

my $tx_total_m = $ground_m[0]  + $h1;
my $rx_total_m = $ground_m[-1] + $h2;
my $lambda_m   = C_GHZ_M / $freq_ghz;

my (@d_km, @eff_ground, @eff_top, @los_m, @r1_m);
my ($min_pct, $min_m, $worst_idx)       = (1e9, 1e9, -1);
my ($min_bare_pct, $min_bare_m)        = (1e9, 1e9);

for my $i (0 .. $#pts) {
    my $f     = $i / $#pts;
    my $d1    = $f * $dist_m;
    my $d2    = (1.0 - $f) * $dist_m;
    my $bulge = ($d1 * $d2) / (2.0 * $k_factor * EARTH_RADIUS_M);

    my $bare  = $ground_m[$i] + $bulge;
    my $top   = $bare + $clutter_m[$i];
    my $los   = (1.0 - $f) * $tx_total_m + $f * $rx_total_m;
    my $r1    = sqrt($lambda_m * $d1 * $d2 / $dist_m);

    push @d_km,       $d1 / 1000.0;
    push @eff_ground, $bare;
    push @eff_top,    $top;
    push @los_m,      $los;
    push @r1_m,       $r1;

    if ($r1 > 0.05 && $i > 0 && $i < $#pts) {
        my $clear_c = $los - $top;
        my $pct_c   = ($clear_c / $r1) * 100.0;
        if ($pct_c < $min_pct) {
            $min_pct   = $pct_c;
            $min_m     = $clear_c;
            $worst_idx = $i;
        }
        my $clear_b = $los - $bare;
        my $pct_b   = ($clear_b / $r1) * 100.0;
        if ($pct_b < $min_bare_pct) {
            $min_bare_pct = $pct_b;
            $min_bare_m   = $clear_b;
        }
    }
}

# =========================================================================
# 2. TOP PANEL: TOPO / SATELLITE MAP
# =========================================================================
my $map_img = render_map_panel(
    ua          => $ua,
    mem         => \%mem_tiles,
    layer       => $LAYERS{$map_type},
    max_zoom    => $max_zoom_override // $LAYERS{$map_type}{max_zoom},
    width       => $width,
    height      => $map_height,
    lat1        => $lat1,
    lon1        => $lon1,
    lat2        => $lat2,
    lon2        => $lon2,
    name1       => $name1,
    name2       => $name2,
    h1          => $h1,
    h2          => $h2,
    freq_ghz    => $freq_ghz,
    dist_km     => $dist_km,
    dist_mi     => $dist_mi,
    az1         => $az_tx_rx,
    az2         => $az_rx_tx,
    pts         => \@pts,
    worst_idx   => $worst_idx,
    min_pct     => $min_pct,
    cache_dir   => $cache_dir,
);

# =========================================================================
# 3. BOTTOM PANEL: TERRAIN + CLUTTER + FRESNEL PROFILE
# =========================================================================
my $prof_img = render_profile_panel(
    width        => $width,
    height       => $profile_height,
    name1        => $name1,
    name2        => $name2,
    h1           => $h1,
    h2           => $h2,
    freq_ghz     => $freq_ghz,
    k_factor     => $k_factor,
    dist_km      => $dist_km,
    dist_m       => $dist_m,
    lambda_m     => $lambda_m,
    clutter_mode => $clutter_mode,
    ground_m     => \@ground_m,
    eff_ground   => \@eff_ground,
    eff_top      => \@eff_top,
    clutter_m    => \@clutter_m,
    clutter_cls  => \@clutter_cls,
    d_km         => \@d_km,
    los_m        => \@los_m,
    r1_m         => \@r1_m,
    tx_total_m   => $tx_total_m,
    rx_total_m   => $rx_total_m,
    worst_idx    => $worst_idx,
    min_pct      => $min_pct,
    min_m        => $min_m,
    min_bare_pct => $min_bare_pct,
    min_bare_m   => $min_bare_m,
);

# =========================================================================
# 4. COMBINE INTO SINGLE JPEG / PNG
# =========================================================================
my $total_h   = $map_height + $profile_height;
my $final_img = GD::Image->new($width, $total_h, 1);
$final_img->copy($map_img,  0, 0,           0, 0, $width, $map_height);
$final_img->copy($prof_img, 0, $map_height, 0, 0, $width, $profile_height);

my $div_col = $final_img->colorAllocate(30, 38, 46);
$final_img->filledRectangle(0, $map_height - 1, $width - 1, $map_height + 1, $div_col);

open my $out, '>:raw', $out_file or die "Cannot write '$out_file': $!\n";
if ($out_file =~ /\.png$/i) {
    print $out $final_img->png;
} else {
    print $out $final_img->jpeg($quality);
}
close $out;

printf "Saved %s (%dx%d) | Dist: %.2f km | Min Clear: %.1f m (%.0f%% F1)\n",
    $out_file, $width, $total_h, $dist_km, $min_m, $min_pct;

# ---------------- Panel Renderers ----------------

sub render_map_panel {
    my (%arg) = @_;
    my ($w, $h) = ($arg{width}, $arg{height});
    my ($la1, $lo1, $la2, $lo2) = ($arg{lat1}, $arg{lon1}, $arg{lat2}, $arg{lon2});

    my ($plo1, $plo2) = ($lo1, $lo2);
    if (abs($plo2 - $plo1) > 180.0) {
        if ($plo1 < 0) { $plo1 += 360.0; } else { $plo2 += 360.0; }
    }

    my $zoom = 2;
    for (my $z = $arg{max_zoom}; $z >= 2; $z--) {
        my ($px1, $py1) = latlon_to_pixel($la1, $plo1, $z);
        my ($px2, $py2) = latlon_to_pixel($la2, $plo2, $z);
        if (abs($px2 - $px1) <= $w * 0.65 && abs($py2 - $py1) <= $h * 0.65) {
            $zoom = $z;
            last;
        }
    }

    my ($px1, $py1) = latlon_to_pixel($la1, $plo1, $zoom);
    my ($px2, $py2) = latlon_to_pixel($la2, $plo2, $zoom);
    my $left_px   = int(($px1 + $px2) / 2.0 - $w / 2.0);
    my $top_px    = int(($py1 + $py2) / 2.0 - $h / 2.0);
    my $right_px  = $left_px + $w - 1;
    my $bottom_px = $top_px + $h - 1;

    my $img = GD::Image->new($w, $h, 1);
    $img->alphaBlending(1);
    my $bg = $img->colorAllocate(225, 225, 225);
    $img->filledRectangle(0, 0, $w - 1, $h - 1, $bg);

    for my $ty (floor($top_px / 256) .. floor($bottom_px / 256)) {
        for my $tx (floor($left_px / 256) .. floor($right_px / 256)) {
            my $tile = fetch_map_tile($arg{ua}, $arg{layer}, $zoom, $tx, $ty, $arg{cache_dir}, $arg{mem});
            next unless $tile;
            $img->copy($tile, $tx * 256 - $left_px, $ty * 256 - $top_px, 0, 0, 256, 256);
        }
    }

    my @screen_pts;
    for my $pt (@{ $arg{pts} }) {
        my ($plat, $plon) = @$pt;
        $plon += 360.0 if ($plo1 > 180 || $plo2 > 180) && $plon < 0;
        my ($gx, $gy) = latlon_to_pixel($plat, $plon, $zoom);
        push @screen_pts, [ int($gx - $left_px + 0.5), int($gy - $top_px + 0.5) ];
    }

    my $halo_col = $img->colorAllocate(@{ $arg{layer}{halo} });
    my $line_col = $img->colorAllocate(@{ $arg{layer}{line} });

    $img->setThickness(6);
    for my $i (0 .. $#screen_pts - 1) {
        $img->line($screen_pts[$i][0], $screen_pts[$i][1], $screen_pts[$i+1][0], $screen_pts[$i+1][1], $halo_col);
    }
    $img->setThickness(3);
    for my $i (0 .. $#screen_pts - 1) {
        $img->line($screen_pts[$i][0], $screen_pts[$i][1], $screen_pts[$i+1][0], $screen_pts[$i+1][1], $line_col);
    }
    $img->setThickness(1);

    my $white      = $img->colorAllocate(255, 255, 255);
    my $black      = $img->colorAllocate(0, 0, 0);
    my $tx_fill    = $img->colorAllocate(0, 175, 65);
    my $rx_fill    = $img->colorAllocate(0, 115, 235);
    my $panel_bg   = $img->colorAllocateAlpha(15, 20, 25, 30);
    my $panel_edge = $img->colorAllocate(180, 190, 200);

    my ($sx1, $sy1) = @{ $screen_pts[0] };
    my ($sx2, $sy2) = @{ $screen_pts[-1] };
    draw_marker($img, $sx1, $sy1, $tx_fill, $white, $black);
    draw_marker($img, $sx2, $sy2, $rx_fill, $white, $black);

    draw_multiline_box($img, $sx1 + 12, $sy1 - 12, [ "$arg{name1} ($arg{h1}m)" ], GD::gdMediumBoldFont, $panel_bg, $white, $panel_edge);
    draw_multiline_box($img, $sx2 + 12, $sy2 - 12, [ "$arg{name2} ($arg{h2}m)" ], GD::gdMediumBoldFont, $panel_bg, $white, $panel_edge);

    # Mark worst Fresnel pinch point on the map
    if ($arg{worst_idx} >= 0) {
        my ($wx, $wy) = @{ $screen_pts[$arg{worst_idx}] };
        my $pin_col = ($arg{min_pct} < 0) ? $img->colorAllocate(235, 35, 35)
                    : ($arg{min_pct} < 60) ? $img->colorAllocate(245, 165, 0)
                    : $img->colorAllocate(20, 190, 90);
        my $dia = GD::Polygon->new;
        $dia->addPt($wx, $wy - 8);
        $dia->addPt($wx + 8, $wy);
        $dia->addPt($wx, $wy + 8);
        $dia->addPt($wx - 8, $wy);
        $img->filledPolygon($dia, $pin_col);
        $img->polygon($dia, $white);
        my $plbl = sprintf('Pinch (%.0f%% F1)', $arg{min_pct});
        draw_multiline_box($img, $wx + 10, $wy + 6, [$plbl], GD::gdSmallFont, $panel_bg, $white, $pin_col);
    }

    my @info = (
        sprintf('%s: %.5f, %.5f (AGL %.0fm)', $arg{name1}, $la1, $lo1, $arg{h1}),
        sprintf('%s: %.5f, %.5f (AGL %.0fm)', $arg{name2}, $la2, $lo2, $arg{h2}),
        sprintf('Path: %.2f km (%.2f mi) | %.2f GHz | Az: %.1f / %.1f deg',
            $arg{dist_km}, $arg{dist_mi}, $arg{freq_ghz}, $arg{az1}, $arg{az2}),
    );
    draw_multiline_box($img, 12, 12, \@info, GD::gdMediumBoldFont, $panel_bg, $white, $panel_edge);

    my $attr = $arg{layer}{attr};
    my $aw   = length($attr) * GD::gdSmallFont->width + 14;
    my $ah   = GD::gdSmallFont->height + 8;
    draw_multiline_box($img, $w - $aw - 8, $h - $ah - 8, [$attr], GD::gdSmallFont, $panel_bg, $white, undef);

    return $img;
}

sub render_profile_panel {
    my (%arg) = @_;
    my ($w, $h) = ($arg{width}, $arg{height});
    my @d_km        = @{ $arg{d_km} };
    my @eff_ground  = @{ $arg{eff_ground} };
    my @eff_top     = @{ $arg{eff_top} };
    my @clutter_m   = @{ $arg{clutter_m} };
    my @clutter_cls = @{ $arg{clutter_cls} };
    my @los_m       = @{ $arg{los_m} };
    my @r1_m        = @{ $arg{r1_m} };
    my $n_pts       = scalar(@d_km);

    my ($y_dmin, $y_dmax) = (1e9, -1e9);
    for my $i (0 .. $n_pts - 1) {
        for my $v ($eff_ground[$i], $eff_top[$i], $los_m[$i] + $r1_m[$i], $los_m[$i] - $r1_m[$i]) {
            $y_dmin = $v if $v < $y_dmin;
            $y_dmax = $v if $v > $y_dmax;
        }
    }
    my $y_pad = ($y_dmax - $y_dmin) * 0.12;
    $y_pad = 15.0 if $y_pad < 15.0;
    my $y_min = $y_dmin - $y_pad * 0.45;
    my $y_max = $y_dmax + $y_pad;

    my $img = GD::Image->new($w, $h, 1);
    $img->alphaBlending(1);

    my $bg_col       = $img->colorAllocate(248, 250, 252);
    my $plot_bg      = $img->colorAllocate(255, 255, 255);
    my $grid_col     = $img->colorAllocate(226, 232, 238);
    my $axis_col     = $img->colorAllocate(90, 100, 110);
    my $text_dark    = $img->colorAllocate(25, 32, 40);
    my $text_muted   = $img->colorAllocate(95, 105, 115);

    my $f100_fill    = $img->colorAllocateAlpha(65, 145, 235, 96);
    my $f60_fill     = $img->colorAllocateAlpha(255, 185, 35, 82);
    my $f100_edge    = $img->colorAllocate(35, 110, 200);
    my $f60_edge     = $img->colorAllocate(210, 130, 0);

    my $terrain_fill = $img->colorAllocate(175, 165, 130);
    my $terrain_edge = $img->colorAllocate(98, 86, 56);
    my $forest_col   = $img->colorAllocate(38, 118, 52);
    my $scrub_col    = $img->colorAllocate(105, 148, 72);
    my $urban_col    = $img->colorAllocate(105, 115, 128);

    my $los_col      = $img->colorAllocate(210, 35, 35);
    my $tower_col    = $img->colorAllocate(35, 45, 55);
    my $ok_col       = $img->colorAllocate(15, 145, 65);
    my $warn_col     = $img->colorAllocate(205, 120, 0);
    my $bad_col      = $img->colorAllocate(205, 30, 30);

    $img->filledRectangle(0, 0, $w - 1, $h - 1, $bg_col);

    my ($px1, $py1, $px2, $py2) = (82, 74, $w - 40, $h - 62);
    my ($pw, $ph) = ($px2 - $px1, $py2 - $py1);
    $img->filledRectangle($px1, $py1, $px2, $py2, $plot_bg);

    my $to_x = sub { int($px1 + ($_[0] / $arg{dist_km}) * $pw + 0.5) };
    my $to_y = sub {
        my $py = $py2 - (($_[0] - $y_min) / ($y_max - $y_min)) * $ph;
        $py = $py1 if $py < $py1;
        $py = $py2 if $py > $py2;
        return int($py + 0.5);
    };

    # Gridlines & axis ticks
    my $y_step = nice_step($y_max - $y_min, 6);
    my $y_tick = ceil($y_min / $y_step) * $y_step;
    while ($y_tick <= $y_max) {
        my $gy  = $to_y->($y_tick);
        $img->line($px1, $gy, $px2, $gy, $grid_col);
        my $lbl = ($y_step < 1) ? sprintf('%.1f', $y_tick) : sprintf('%d', int($y_tick + 0.5));
        $img->string(GD::gdSmallFont, $px1 - 8 - length($lbl) * GD::gdSmallFont->width,
            $gy - int(GD::gdSmallFont->height / 2), $lbl, $text_dark);
        $y_tick += $y_step;
    }

    my $x_step = nice_step($arg{dist_km}, 8);
    my $x_tick = 0;
    while ($x_tick <= $arg{dist_km} + 1e-6) {
        my $gx  = $to_x->($x_tick);
        $img->line($gx, $py1, $gx, $py2, $grid_col);
        my $lbl = ($x_step < 1) ? sprintf('%.1f', $x_tick) : sprintf('%g', $x_tick);
        $img->string(GD::gdSmallFont, $gx - int(length($lbl) * GD::gdSmallFont->width / 2),
            $py2 + 8, $lbl, $text_dark);
        $x_tick += $x_step;
    }

    # Fresnel fill polygons
    my ($poly_100, $poly_60) = (GD::Polygon->new, GD::Polygon->new);
    for my $i (0 .. $n_pts - 1) {
        $poly_100->addPt($to_x->($d_km[$i]), $to_y->($los_m[$i] + $r1_m[$i]));
        $poly_60->addPt( $to_x->($d_km[$i]), $to_y->($los_m[$i] + 0.6 * $r1_m[$i]));
    }
    for my $i (reverse 0 .. $n_pts - 1) {
        $poly_100->addPt($to_x->($d_km[$i]), $to_y->($los_m[$i] - $r1_m[$i]));
        $poly_60->addPt( $to_x->($d_km[$i]), $to_y->($los_m[$i] - 0.6 * $r1_m[$i]));
    }
    $img->filledPolygon($poly_100, $f100_fill);
    $img->filledPolygon($poly_60,  $f60_fill);

    # Bare-earth terrain + Earth bulge polygon
    my $poly_terr = GD::Polygon->new;
    $poly_terr->addPt($px1, $py2);
    for my $i (0 .. $n_pts - 1) {
        $poly_terr->addPt($to_x->($d_km[$i]), $to_y->($eff_ground[$i]));
    }
    $poly_terr->addPt($px2, $py2);
    $img->filledPolygon($poly_terr, $terrain_fill);

    # Estimated clutter bars stacked on bare-earth terrain
    for my $i (0 .. $n_pts - 1) {
        next unless $clutter_m[$i] > 0.1;
        my $x_mid = $to_x->($d_km[$i]);
        my $xa = ($i == 0) ? $px1 : int(($to_x->($d_km[$i-1]) + $x_mid) / 2);
        my $xb = ($i == $n_pts - 1) ? $px2 : int(($x_mid + $to_x->($d_km[$i+1])) / 2);
        my $yt = $to_y->($eff_top[$i]);
        my $yb = $to_y->($eff_ground[$i]);
        my $ccol = ($clutter_cls[$i] eq 'forest') ? $forest_col
                 : ($clutter_cls[$i] eq 'urban')  ? $urban_col
                 : $scrub_col;
        $img->filledRectangle($xa, $yt, $xb, $yb, $ccol) if $yb > $yt;
    }

    # Bare-earth contour line
    $img->setThickness(2);
    for my $i (0 .. $n_pts - 2) {
        $img->line($to_x->($d_km[$i]), $to_y->($eff_ground[$i]),
                   $to_x->($d_km[$i+1]), $to_y->($eff_ground[$i+1]), $terrain_edge);
    }
    $img->setThickness(1);

    # Fresnel boundaries drawn on top of terrain/clutter
    for my $i (0 .. $n_pts - 2) {
        my ($xa, $xb) = ($to_x->($d_km[$i]), $to_x->($d_km[$i+1]));
        $img->line($xa, $to_y->($los_m[$i] + $r1_m[$i]), $xb, $to_y->($los_m[$i+1] + $r1_m[$i+1]), $f100_edge);
        $img->line($xa, $to_y->($los_m[$i] - $r1_m[$i]), $xb, $to_y->($los_m[$i+1] - $r1_m[$i+1]), $f100_edge);
        next if $i % 3 == 2;
        $img->line($xa, $to_y->($los_m[$i] + 0.6 * $r1_m[$i]), $xb, $to_y->($los_m[$i+1] + 0.6 * $r1_m[$i+1]), $f60_edge);
        $img->line($xa, $to_y->($los_m[$i] - 0.6 * $r1_m[$i]), $xb, $to_y->($los_m[$i+1] - 0.6 * $r1_m[$i+1]), $f60_edge);
    }

    # LOS ray and TX/RX towers
    $img->setThickness(2);
    $img->line($px1, $to_y->($arg{tx_total_m}), $px2, $to_y->($arg{rx_total_m}), $los_col);
    $img->setThickness(3);
    $img->line($px1, $to_y->($arg{ground_m}[0]),  $px1, $to_y->($arg{tx_total_m}), $tower_col);
    $img->line($px2, $to_y->($arg{ground_m}[-1]), $px2, $to_y->($arg{rx_total_m}), $tower_col);
    $img->setThickness(1);
    $img->filledEllipse($px1, $to_y->($arg{tx_total_m}), 8, 8, $los_col);
    $img->filledEllipse($px2, $to_y->($arg{rx_total_m}), 8, 8, $los_col);

    # Highlight worst clearance point
    if ($arg{worst_idx} >= 0) {
        my $wx     = $to_x->($d_km[$arg{worst_idx}]);
        my $wy_los = $to_y->($los_m[$arg{worst_idx}]);
        my $wy_top = $to_y->($eff_top[$arg{worst_idx}]);
        my $pcol   = ($arg{min_pct} < 0) ? $bad_col : ($arg{min_pct} < 60) ? $warn_col : $ok_col;
        $img->line($wx, $wy_los, $wx, $wy_top, $pcol);
        $img->filledEllipse($wx, $wy_top, 8, 8, $pcol);
    }

    $img->rectangle($px1, $py1, $px2, $py2, $axis_col);

    # Headers
    my ($status_txt, $status_col) =
        ($arg{min_pct} < 0)  ? ('OBSTRUCTED', $bad_col) :
        ($arg{min_pct} < 60) ? ('LOW CLEARANCE (<60% F1)', $warn_col) :
                               ('CLEAR (>=60% F1)', $ok_col);

    my $title = sprintf(
        'Elevation & Clutter Profile: %s (%.0fm+%.0fm) -> %s (%.0fm+%.0fm) | %.2f km | %.2f GHz | K=%.2f',
        $arg{name1}, $arg{ground_m}[0], $arg{h1}, $arg{name2}, $arg{ground_m}[-1], $arg{h2},
        $arg{dist_km}, $arg{freq_ghz}, $arg{k_factor}
    );
    $img->string(GD::gdLargeFont, $px1, 14, $title, $text_dark);

    my $max_r1 = 0.5 * sqrt($arg{lambda_m} * $arg{dist_m});
    my $sub;
    if (lc($arg{clutter_mode}) eq 'auto') {
        $sub = sprintf(
            '%s | With Est. Clutter: %.1fm (%.0f%% F1) | Bare-Earth: %.1fm (%.0f%% F1) | Max F1: %.1fm',
            $status_txt, $arg{min_m}, $arg{min_pct}, $arg{min_bare_m}, $arg{min_bare_pct}, $max_r1
        );
    } else {
        $sub = sprintf(
            '%s | Bare-Earth Clearance: %.1fm (%.0f%% F1) | Max F1 Radius: %.1fm',
            $status_txt, $arg{min_m}, $arg{min_pct}, $max_r1
        );
    }
    $img->string(GD::gdMediumBoldFont, $px1, 40, $sub, $status_col);

    my $x_title = 'Distance from TX (km)';
    $img->string(GD::gdMediumBoldFont,
        int(($px1 + $px2 - length($x_title) * GD::gdMediumBoldFont->width) / 2),
        $h - 28, $x_title, $text_dark);

    my $y_title = 'Elevation (m AMSL)';
    $img->stringUp(GD::gdMediumBoldFont, 14,
        int(($py1 + $py2 + length($y_title) * GD::gdMediumBoldFont->width) / 2),
        $y_title, $text_dark);

    my $legend = 'Red: LOS | Amber: 60% F1 | Blue: 100% F1 | Tan: Bare-Earth+Bulge | Green/Gray: Est. Forest/Urban Clutter';
    $img->string(GD::gdSmallFont, $px1, $h - 14, $legend, $text_muted);

    my $attr = 'DEM: AWS Terrarium | Clutter: Esri RGB Heuristic';
    $img->string(GD::gdSmallFont, $px2 - length($attr) * GD::gdSmallFont->width, $h - 14, $attr, $text_muted);

    return $img;
}

# ---------------- Clutter, DEM & Geometry Helpers ----------------

sub estimate_sat_clutter {
    my ($ua, $sat_layer, $z, $lat, $lon, $slope, $t_h, $b_h, $cache, $mem) = @_;
    $lat =  85.05112878 if $lat >  85.05112878;
    $lat = -85.05112878 if $lat < -85.05112878;

    my ($gx, $gy) = latlon_to_pixel($lat, $lon, $z);
    my ($cx, $cy) = (int($gx), int($gy));
    my $n = 2 ** $z;
    my $max_y = $n * 256 - 1;

    my ($sr, $sg, $sb, $sy, $sy2, $cnt) = (0, 0, 0, 0, 0, 0);
    for my $dy (-3 .. 3) {
        my $py_g = $cy + $dy;
        $py_g = 0      if $py_g < 0;
        $py_g = $max_y if $py_g > $max_y;
        my $ty = floor($py_g / 256);
        my $py = $py_g - $ty * 256;

        for my $dx (-3 .. 3) {
            my $px_g = $cx + $dx;
            my $tx   = floor($px_g / 256);
            my $px   = $px_g - $tx * 256;
            $tx = (($tx % $n) + $n) % $n;

            my $tile = fetch_map_tile($ua, $sat_layer, $z, $tx, $ty, $cache, $mem);
            next unless $tile;
            my ($r, $g, $b) = $tile->rgb($tile->getPixel($px, $py));
            my $lum = 0.299 * $r + 0.587 * $g + 0.114 * $b;

            $sr  += $r;
            $sg  += $g;
            $sb  += $b;
            $sy  += $lum;
            $sy2 += $lum * $lum;
            $cnt++;
        }
    }
    return (0.0, 'open') unless $cnt > 0;

    my ($mr, $mg, $mb, $my) = ($sr / $cnt, $sg / $cnt, $sb / $cnt, $sy / $cnt);
    my $var_y   = ($sy2 / $cnt) - ($my * $my);
    $var_y      = 0 if $var_y < 0;
    my $sigma_y = sqrt($var_y);

    my $exg = (2.0 * $mg - $mr - $mb) / ($mr + $mg + $mb + 1.0);
    my $cmax = ($mr > $mg) ? (($mr > $mb) ? $mr : $mb) : (($mg > $mb) ? $mg : $mb);
    my $cmin = ($mr < $mg) ? (($mr < $mb) ? $mr : $mb) : (($mg < $mb) ? $mg : $mb);
    my $span = $cmax - $cmin;

    # 1. Water
    return (0.0, 'open') if $mb > $mr + 6 && $mb >= $mg && $my < 100 && $sigma_y < 12;
    # 2. Bright cloud / snow / bare pavement
    return (0.0, 'open') if $my > 210 && $span < 25;
    # 3. Forest / Dense canopy (dark green or textured green)
    if (($exg > 0.035 && $my < 125 && ($sigma_y >= 8 || $my < 85))
        || ($mg > $mr + 3 && $mg > $mb + 3 && $my < 95)) {
        return ($t_h, 'forest');
    }
    # 4. Sparse trees / hedgerow / scrub
    if (($exg > 0.015 && $sigma_y >= 13 && $my < 145)
        || ($mg >= $mr && $exg > 0.05 && $sigma_y >= 11)) {
        return ($t_h * 0.4, 'scrub');
    }
    # 5. Smooth bright grass / crops
    return (0.0, 'open') if $exg > 0.04;
    # 6. Urban / buildings (high edge contrast on relatively flat ground)
    if ($slope < 0.18 && $sigma_y >= 22 && $my >= 75 && $my <= 210 && $exg < 0.025) {
        return ($b_h, 'urban');
    }
    return (0.0, 'open');
}

sub usage {
    return <<"END_USAGE";
Usage:
  $0 --lat1 <lat> --lon1 <lon> --lat2 <lat> --lon2 <lon> [options]

Options:
  --h1 <m>             TX antenna height AGL in meters (default: 25)
  --h2 <m>             RX antenna height AGL in meters (default: 25)
  --freq <GHz>         Microwave frequency in GHz (default: 5.8)
  --k <factor>         Effective Earth radius K-factor (default: 1.3333)
  --map <type>         Top map layer: sat, topo, or usgs (default: sat)
  --clutter <mode>     Satellite clutter estimation: auto or none (default: auto)
  --tree-h <m>         Forest clutter height estimate (default: 15)
  --bldg-h <m>         Urban clutter height estimate (default: 10)
  --name1 <str>        TX label (default: TX)
  --name2 <str>        RX label (default: RX)
  --out <file>         Output .jpg or .png (default: rf_report.jpg)
  --cache <dir>        Tile cache directory (default: ./tile_cache)
END_USAGE
}

sub latlon_to_pixel {
    my ($lat, $lon, $z) = @_;
    $lat =  85.05112878 if $lat >  85.05112878;
    $lat = -85.05112878 if $lat < -85.05112878;
    my $n       = 2 ** $z;
    my $lat_rad = $lat * PI / 180.0;
    my $x_tile  = ($lon + 180.0) / 360.0 * $n;
    my $y_tile  = (1.0 - log(sin($lat_rad) / cos($lat_rad) + 1.0 / cos($lat_rad)) / PI) / 2.0 * $n;
    return ($x_tile * 256.0, $y_tile * 256.0);
}

sub link_metrics {
    my ($la1, $lo1, $la2, $lo2) = map { $_ * PI / 180.0 } @_;
    my ($dlat, $dlon) = ($la2 - $la1, $lo2 - $lo1);
    my $a = sin($dlat / 2) ** 2 + cos($la1) * cos($la2) * sin($dlon / 2) ** 2;
    my $dist_m = 2.0 * EARTH_RADIUS_M * atan2(sqrt($a), sqrt(1.0 - $a));
    return ($dist_m, initial_bearing($la1, $lo1, $la2, $lo2), initial_bearing($la2, $lo2, $la1, $lo1));
}

sub initial_bearing {
    my ($la1, $lo1, $la2, $lo2) = @_;
    my $dlon = $lo2 - $lo1;
    my $deg  = atan2(sin($dlon) * cos($la2), cos($la1) * sin($la2) - sin($la1) * cos($la2) * cos($dlon)) * 180.0 / PI;
    $deg += 360.0 if $deg < 0;
    return $deg;
}

sub great_circle_points {
    my ($la1_d, $lo1_d, $la2_d, $lo2_d, $n_steps) = @_;
    my ($la1, $lo1, $la2, $lo2) = map { $_ * PI / 180.0 } ($la1_d, $lo1_d, $la2_d, $lo2_d);
    my ($dlat, $dlon) = ($la2 - $la1, $lo2 - $lo1);
    my $a = sin($dlat / 2) ** 2 + cos($la1) * cos($la2) * sin($dlon / 2) ** 2;
    my $d = 2.0 * atan2(sqrt($a), sqrt(1.0 - $a));

    my @pts;
    my $sin_d = sin($d);
    for my $i (0 .. $n_steps) {
        my $f = $i / $n_steps;
        my $A = sin((1 - $f) * $d) / $sin_d;
        my $B = sin($f * $d) / $sin_d;
        my $x = $A * cos($la1) * cos($lo1) + $B * cos($la2) * cos($lo2);
        my $y = $A * cos($la1) * sin($lo1) + $B * cos($la2) * sin($lo2);
        my $z = $A * sin($la1) + $B * sin($la2);
        push @pts, [ atan2($z, sqrt($x*$x + $y*$y)) * 180.0 / PI, atan2($y, $x) * 180.0 / PI ];
    }
    return @pts;
}

sub sample_terrarium_m {
    my ($ua, $z, $lat, $lon, $cache, $mem) = @_;
    $lat =  85.05112878 if $lat >  85.05112878;
    $lat = -85.05112878 if $lat < -85.05112878;
    my ($gx, $gy) = latlon_to_pixel($lat, $lon, $z);
    my ($x0, $y0) = (floor($gx), floor($gy));
    my ($fx, $fy) = ($gx - $x0, $gy - $y0);

    my $e00 = terrarium_px($ua, $z, $x0,     $y0,     $cache, $mem);
    my $e10 = terrarium_px($ua, $z, $x0 + 1, $y0,     $cache, $mem);
    my $e01 = terrarium_px($ua, $z, $x0,     $y0 + 1, $cache, $mem);
    my $e11 = terrarium_px($ua, $z, $x0 + 1, $y0 + 1, $cache, $mem);

    return (1 - $fx)*(1 - $fy)*$e00 + $fx*(1 - $fy)*$e10 + (1 - $fx)*$fy*$e01 + $fx*$fy*$e11;
}

sub terrarium_px {
    my ($ua, $z, $gx, $gy, $cache, $mem) = @_;
    my $n   = 2 ** $z;
    my $max = $n * 256 - 1;
    $gy = 0 if $gy < 0; $gy = $max if $gy > $max;
    my ($tx, $ty) = (floor($gx / 256), floor($gy / 256));
    my ($px, $py) = ($gx - $tx * 256, $gy - $ty * 256);
    $tx = (($tx % $n) + $n) % $n;

    my $dem_layer = { id => 'terrarium', url => $TERRARIUM_URL };
    my $tile = fetch_map_tile($ua, $dem_layer, $z, $tx, $ty, $cache, $mem);
    return 0.0 unless $tile;
    my ($r, $g, $b) = $tile->rgb($tile->getPixel($px, $py));
    return ($r * 256.0 + $g + $b / 256.0) - 32768.0;
}

sub fetch_map_tile {
    my ($ua, $layer_cfg, $z, $tx, $ty, $cache, $mem) = @_;
    my $n = 2 ** $z;
    return undef if $ty < 0 || $ty >= $n;
    my $wx  = (($tx % $n) + $n) % $n;
    my $key = "$layer_cfg->{id}/$z/$wx/$ty";
    return $mem->{$key} if exists $mem->{$key};

    my $url = $layer_cfg->{url};
    $url =~ s/\{z\}/$z/g;
    $url =~ s/\{x\}/$wx/g;
    $url =~ s/\{y\}/$ty/g;

    my ($data, $cache_file);
    if ($cache) {
        my $dir = "$cache/$layer_cfg->{id}/$z/$wx";
        make_path($dir) unless -d $dir;
        $cache_file = "$dir/$ty.tile";
        if (-f $cache_file && -s $cache_file) {
            open my $cfh, '<:raw', $cache_file or die "Cache read error: $!\n";
            local $/;
            $data = <$cfh>;
            close $cfh;
        }
    }

    if (!defined $data) {
        my $resp = $ua->get($url);
        if (!$resp->is_success) {
            warn "Warning: tile failed ($url): " . $resp->status_line . "\n";
            $mem->{$key} = undef;
            return undef;
        }
        $data = $resp->content;
        if ($cache_file && defined $data && length($data) > 0) {
            if (open my $cfh, '>:raw', $cache_file) {
                print $cfh $data;
                close $cfh;
            }
        }
    }

    my $img;
    if (defined $data && length($data) > 8) {
        if (substr($data, 0, 8) eq "\x89PNG\r\n\x1a\n") {
            $img = GD::Image->newFromPngData($data, 1);
        } elsif (substr($data, 0, 3) eq "\xff\xd8\xff") {
            $img = GD::Image->newFromJpegData($data, 1);
        }
    }
    $mem->{$key} = $img;
    return $img;
}

sub draw_marker {
    my ($img, $x, $y, $fill, $ring, $outline) = @_;
    $img->filledEllipse($x, $y, 18, 18, $outline);
    $img->filledEllipse($x, $y, 14, 14, $ring);
    $img->filledEllipse($x, $y, 9, 9, $fill);
}

sub draw_multiline_box {
    my ($img, $x, $y, $lines, $font, $bg, $fg, $border) = @_;
    my ($fw, $fh) = ($font->width, $font->height);
    my ($px, $py, $gap) = (7, 4, 2);
    my $max_len = 0;
    for my $l (@$lines) { $max_len = length($l) if length($l) > $max_len; }

    my $bw = $max_len * $fw + 2 * $px;
    my $bh = scalar(@$lines) * $fh + (scalar(@$lines) - 1) * $gap + 2 * $py;
    my ($iw, $ih) = $img->getBounds();
    $x = $iw - $bw - 4 if $x + $bw >= $iw;
    $y = $ih - $bh - 4 if $y + $bh >= $ih;
    $x = 4 if $x < 4;
    $y = 4 if $y < 4;

    $img->filledRectangle($x, $y, $x + $bw, $y + $bh, $bg);
    $img->rectangle($x, $y, $x + $bw, $y + $bh, $border) if defined $border;
    my $cy = $y + $py;
    for my $l (@$lines) {
        $img->string($font, $x + $px, $cy, $l, $fg);
        $cy += $fh + $gap;
    }
}

sub nice_step {
    my ($range, $target_ticks) = @_;
    return 10 if $range <= 0;
    my $raw  = $range / $target_ticks;
    my $mag  = 10 ** floor(log($raw) / log(10));
    my $norm = $raw / $mag;
    my $step = ($norm <= 1.5) ? 1 : ($norm <= 3) ? 2 : ($norm <= 7) ? 5 : 10;
    return $step * $mag;
}

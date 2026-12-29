#!/usr/bin/env python3
"""
USGS 3DEP Airborne LiDAR Corridor Extractor (laspy[lazrs] edition)
Traverses EPT octree & streams .laz tiles along a microwave path.
"""

import argparse
import cmath
import concurrent.futures
import csv
import gzip
import http.client
import io
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

import laspy
import numpy as np

RESOURCES_URL = "https://raw.githubusercontent.com/hobuinc/usgs-lidar/master/boundaries/resources.geojson"
DEFAULT_CACHE = "/var/cache/usgs-lidar/usgs_lidar_resources.geojson"
CACHE_MAX_AGE = 30 * 86400
EARTH_R_M     = 6378137.0

_tls = threading.local()


def parse_k_factor(val):
    s = str(val).strip().lower()
    if s in ("inf", "infinity", "flat"):
        return 0.0
    if "/" in s:
        num, den = s.split("/", 1)
        d = float(den)
        if d == 0:
            return 0.0
        return float(num) / d
    return float(s)


def lonlat_to_3857(lon, lat):
    x = EARTH_R_M * math.radians(lon)
    lat_c = max(-85.05112878, min(85.05112878, lat))
    y = EARTH_R_M * math.log(math.tan(math.pi / 4.0 + math.radians(lat_c) / 2.0))
    return x, y


def fetch_bytes(url, timeout=60):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        conns = getattr(_tls, "conns", None)
        if conns is None:
            conns = _tls.conns = {}
        path_q = parts.path + (f"?{parts.query}" if parts.query else "")
        for attempt in range(2):
            conn = conns.get(parts.netloc)
            if conn is None:
                conn = http.client.HTTPSConnection(parts.netloc, timeout=timeout)
                conns[parts.netloc] = conn
            try:
                conn.request("GET", path_q, headers={"User-Agent": "GBPPR-PathAnalysis-LiDAR/1.0"})
                resp = conn.getresponse()
                data = resp.read()
                if resp.status == 200:
                    return data
                if resp.status in (301, 302, 307, 308):
                    break
                raise RuntimeError(f"HTTP {resp.status} for {url}")
            except (http.client.HTTPException, OSError):
                try:
                    conn.close()
                except Exception:
                    pass
                conns.pop(parts.netloc, None)
                if attempt == 1:
                    break

    req = urllib.request.Request(url, headers={"User-Agent": "GBPPR-PathAnalysis-LiDAR/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def load_resources_geojson(cache_path, refresh=False):
    if not refresh and os.path.isfile(cache_path):
        age = time.time() - os.path.getmtime(cache_path)
        if age < CACHE_MAX_AGE and os.path.getsize(cache_path) > 10000:
            with open(cache_path, "r", encoding="utf-8") as f:
                return json.load(f)
    print(f"Downloading USGS 3DEP boundaries index to {cache_path} ...")
    data = fetch_bytes(RESOURCES_URL, timeout=60).decode("utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        f.write(data)
    return json.loads(data)


def point_in_ring(x, y, ring):
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-18) + xi):
            inside = not inside
        j = i
    return inside


def point_in_geom(lon, lat, geom):
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    if gtype == "Polygon":
        if not coords or not point_in_ring(lon, lat, coords[0]):
            return False
        return not any(point_in_ring(lon, lat, hole) for hole in coords[1:])
    elif gtype == "MultiPolygon":
        for poly in coords:
            if poly and point_in_ring(lon, lat, poly[0]):
                if not any(point_in_ring(lon, lat, hole) for hole in poly[1:]):
                    return True
    return False


def geom_bbox(geom):
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    xs, ys = [], []
    if gtype == "Polygon":
        for ring in coords:
            for pt in ring:
                xs.append(pt[0]); ys.append(pt[1])
    elif gtype == "MultiPolygon":
        for poly in coords:
            for ring in poly:
                for pt in ring:
                    xs.append(pt[0]); ys.append(pt[1])
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def extract_year(name):
    years = re.findall(r"(?:19|20)\d{2}", name or "")
    return int(years[-1]) if years else 0


def find_matching_datasets(geojson, lat1, lon1, lat2, lon2, all_surveys=False):
    p_min_x, p_max_x = min(lon1, lon2) - 0.01, max(lon1, lon2) + 0.01
    p_min_y, p_max_y = min(lat1, lat2) - 0.01, max(lat1, lat2) + 0.01
    n_samples = 60
    sample_pts = [
        (lon1 + (lon2 - lon1) * (i / n_samples), lat1 + (lat2 - lat1) * (i / n_samples))
        for i in range(n_samples + 1)
    ]

    candidates = []
    for feat in geojson.get("features", []):
        geom = feat.get("geometry")
        props = feat.get("properties") or {}
        url = props.get("url") or ""
        name = props.get("name") or ""
        if not geom or not url:
            continue
        bb = geom_bbox(geom)
        if not bb or bb[2] < p_min_x or bb[0] > p_max_x or bb[3] < p_min_y or bb[1] > p_max_y:
            continue
        covered = {idx for idx, (sx, sy) in enumerate(sample_pts) if point_in_geom(sx, sy, geom)}
        if covered:
            if url.startswith("s3://usgs-lidar-public/"):
                url = url.replace("s3://usgs-lidar-public/", "https://s3-us-west-2.amazonaws.com/usgs-lidar-public/", 1)
            candidates.append({
                "name": name, "url": url, "year": extract_year(name),
                "count": int(props.get("count") or 0), "covered": covered
            })

    candidates.sort(key=lambda c: (c["year"], len(c["covered"]), c["count"]), reverse=True)
    if all_surveys:
        return candidates

    selected, uncovered = [], set(range(len(sample_pts)))
    for c in candidates:
        newly = c["covered"] & uncovered
        if newly:
            selected.append(c)
            uncovered -= newly
            if not uncovered:
                break
    return selected


def box_intersects_corridor(bxmin, bymin, bxmax, bymax, ax, ay, ux, uy, length_m, hw_m):
    cx, cy = (bxmin + bxmax) * 0.5, (bymin + bymax) * 0.5
    hx, hy = (bxmax - bxmin) * 0.5, (bymax - bymin) * 0.5
    dx, dy = cx - ax, cy - ay
    px, py = -uy, ux

    proj_along = dx * ux + dy * uy
    proj_perp  = dx * px + dy * py
    rad_along  = hx * abs(ux) + hy * abs(uy)
    rad_perp   = hx * abs(px) + hy * abs(py)

    if proj_along + rad_along < 0.0 or proj_along - rad_along > length_m:
        return False
    if abs(proj_perp) - rad_perp > hw_m:
        return False
    return True


def collect_ept_tiles(ept_url, lat1, lon1, lat2, lon2, half_w_m, res_m):
    base_url = ept_url.rsplit("/", 1)[0]
    ept = json.loads(fetch_bytes(ept_url).decode("utf-8"))
    if ept.get("dataType") != "laszip":
        raise RuntimeError(f"Unsupported EPT dataType: {ept.get('dataType')}")

    bounds = ept["bounds"]
    rxmin, rymin, _, rxmax, rymax, _ = bounds
    span = float(ept.get("span", 256))
    is_gzip = (ept.get("hierarchyType") == "gzip")

    x1, y1 = lonlat_to_3857(lon1, lat1)
    x2, y2 = lonlat_to_3857(lon2, lat2)
    mid_lat = (lat1 + lat2) / 2.0
    merc_scale = 1.0 / max(0.2, math.cos(math.radians(mid_lat)))
    hw_merc = half_w_m * merc_scale

    dx, dy = x2 - x1, y2 - y1
    length_merc = math.hypot(dx, dy)
    ux, uy = dx / length_merc, dy / length_merc

    root_width_m = (rxmax - rxmin) / merc_scale
    d_max = 0
    while (root_width_m / span) / (2 ** d_max) > res_m and d_max < 14:
        d_max += 1

    def load_hier(key_str):
        ext = ".json.gz" if is_gzip else ".json"
        raw = fetch_bytes(f"{base_url}/ept-hierarchy/{key_str}{ext}")
        if is_gzip:
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8"))

    tiles = []
    stack = [(0, 0, 0, 0, load_hier("0-0-0-0"))]
    while stack:
        d, x, y, z, hdict = stack.pop()
        kstr = f"{d}-{x}-{y}-{z}"
        val = hdict.get(kstr, 0)
        if val == 0:
            continue
        if val == -1:
            hdict = load_hier(kstr)
            val = hdict.get(kstr, 0)
            if val <= 0:
                continue

        sx = (rxmax - rxmin) / (2 ** d)
        sy = (rymax - rymin) / (2 ** d)
        bx0 = rxmin + x * sx
        by0 = rymin + y * sy
        if not box_intersects_corridor(bx0, by0, bx0 + sx, by0 + sy, x1, y1, ux, uy, length_merc, hw_merc):
            continue

        tiles.append(f"{base_url}/ept-data/{kstr}.laz")
        if d < d_max:
            nd = d + 1
            nsx, nsy = sx * 0.5, sy * 0.5
            for cx_off in (0, 1):
                nx = 2 * x + cx_off
                nbx0 = rxmin + nx * nsx
                for cy_off in (0, 1):
                    ny = 2 * y + cy_off
                    nby0 = rymin + ny * nsy
                    if box_intersects_corridor(nbx0, nby0, nbx0 + nsx, nby0 + nsy, x1, y1, ux, uy, length_merc, hw_merc):
                        for cz_off in (0, 1):
                            stack.append((nd, nx, ny, 2 * z + cz_off, hdict))
    return tiles


def read_laz_corridor_points(tile_url, lon1, lat1, m_per_deg_lon, m_per_deg_lat, ue, un, path_len_m, half_w_m):
    raw = fetch_bytes(tile_url, timeout=90)
    las = laspy.read(io.BytesIO(raw))

    xs = np.asarray(las.x, dtype=np.float64)
    ys = np.asarray(las.y, dtype=np.float64)
    zs = np.asarray(las.z, dtype=np.float64)
    cls = np.asarray(las.classification, dtype=np.int32)

    lons = np.degrees(xs / EARTH_R_M)
    lats = np.degrees(2.0 * np.arctan(np.exp(ys / EARTH_R_M)) - math.pi / 2.0)

    pe = (lons - lon1) * m_per_deg_lon
    pn = (lats - lat1) * m_per_deg_lat
    d_along = pe * ue + pn * un
    d_perp  = -pe * un + pn * ue

    mask = (cls != 7) & (cls != 18) & (d_along >= 0.0) & (d_along <= path_len_m) & (np.abs(d_perp) <= half_w_m)
    return d_along[mask], zs[mask], cls[mask]


def find_specular_reflection(rows_out, dist_mi, frq_ghz, h1_ft, h2_ft, k_eval, force_refl_mi=None, step_m=10.0, pol="H"):
    if len(rows_out) < 4 or dist_mi <= 0:
        return None, None

    tx_ov = rows_out[0][1] + h1_ft
    rx_ov = rows_out[-1][1] + h2_ft
    k_ref = k_eval if (k_eval > 0 and not math.isinf(k_eval)) else 1.333
    k_min = min(0.667, k_ref)
    k_max = max(1.333, min(4.0, k_ref))

    rho_map = {
        "Water":    0.90,
        "Ground":   0.70,
        "Building": 0.65,
        "Bridge":   0.55,
    }
    # Dielectric constants (relative permittivity eps_r, conductivity sigma [S/m])
    diel_map = {
        "Water":    (80.0, 0.010),
        "Ground":   (15.0, 0.005),
        "Building": (6.0,  0.005),
        "Bridge":   (10.0, 0.010),
    }

    # Precompute flat-roof span (meters) for Building / Bridge bins
    n_rows = len(rows_out)
    roof_spans = [(0.0, 0.0)] * n_rows
    for idx, r in enumerate(rows_out):
        feat = r[6]
        if feat in ("Building", "Bridge"):
            z_roof = r[3] if feat == "Building" else r[2]
            j_l, j_r = idx, idx
            while j_l > 0 and rows_out[j_l - 1][6] == feat:
                zr_l = rows_out[j_l - 1][3] if feat == "Building" else rows_out[j_l - 1][2]
                if abs(zr_l - z_roof) <= 5.0:
                    j_l -= 1
                else:
                    break
            while j_r + 1 < n_rows and rows_out[j_r + 1][6] == feat:
                zr_r = rows_out[j_r + 1][3] if feat == "Building" else rows_out[j_r + 1][2]
                if abs(zr_r - z_roof) <= 5.0:
                    j_r += 1
                else:
                    break
            span_m = (j_r - j_l + 1) * step_m
            half_mi = ((span_m * 0.5) / 1609.344) + 0.01
            roof_spans[idx] = (span_m, half_mi)

    # Downsample blockage check points (~250 bins) for speed
    if len(rows_out) > 250:
        bsize = len(rows_out) / 250.0
        blk = []
        for b in range(250):
            bi0 = int(b * bsize)
            bi1 = min(len(rows_out) - 1, int((b + 1) * bsize) - 1)
            seg = rows_out[bi0:bi1 + 1]
            best_g = max(seg, key=lambda r: r[1])
            best_d = max(seg, key=lambda r: r[2])
            blk.append((best_g[0], best_g[1], best_d[2]))
    else:
        blk = [(r[0], r[1], r[2]) for r in rows_out]

    worst_fade, strongest_rho, fallback = None, None, None

    for idx, r in enumerate(rows_out):
        d1, g_ft, dsm_ft, bldg_ft, _, hag_ft, feat, _ = r
        d2 = dist_mi - d1
        if d1 < 0.05 or d2 < 0.05:
            continue

        # Only allow realistic exposed specular surfaces unless --refl-mi forces a point
        if force_refl_mi is None:
            if feat in ("Trees", "Trees/Unclass", "Unclassified"):
                continue
            if feat in ("Building", "Bridge") and roof_spans[idx][0] < 25.0:
                continue

        if feat == "Building":
            zi = bldg_ft
            surf_desc = f"Building Roof, {max(0.0, bldg_ft - g_ft):.1f} ft AGL"
            skip_half_mi = max(0.03, roof_spans[idx][1])
        elif feat == "Bridge":
            zi = dsm_ft
            surf_desc = f"Bridge Deck, {hag_ft:.1f} ft AGL"
            skip_half_mi = max(0.03, roof_spans[idx][1])
        elif feat == "Water":
            zi = g_ft
            surf_desc = "Water"
            skip_half_mi = 0.03
        else:
            zi = g_ft
            surf_desc = feat
            skip_half_mi = 0.03

        if force_refl_mi is not None:
            k_spec = k_ref
        else:
            denom = 1.5 * (d2 * (tx_ov - zi) - d1 * (rx_ov - zi))
            numer = d1 * d2 * (d1 - d2)
            if abs(denom) < 1e-6:
                if abs(numer) >= 1e-3:
                    continue
                k_spec = max(k_min, min(k_max, k_ref))
            else:
                k_spec = numer / denom
                if k_spec < k_min or k_spec > k_max:
                    continue

        h1_t = (tx_ov - zi) - (d1 ** 2) / (1.5 * k_spec)
        h2_t = (rx_ov - zi) - (d2 ** 2) / (1.5 * k_spec)
        if h1_t <= 0 or h2_t <= 0:
            if force_refl_mi is None:
                continue

        zi_c = zi + (d1 * d2) / (1.5 * k_spec)
        dir_h = tx_ov + (rx_ov - tx_ov) * (d1 / dist_mi)
        ci = dir_h - zi_c
        if ci <= 0 and force_refl_mi is None:
            continue

        g_leg1_min, g_leg2_min = 999999.0, 999999.0
        d_leg1_min, d_leg2_min = 999999.0, 999999.0

        for xj, zj_g, zj_d in blk:
            if abs(xj - d1) < skip_half_mi or xj < 0.03 or (dist_mi - xj) < 0.03:
                continue
            bulge_j = (xj * (dist_mi - xj)) / (1.5 * k_spec)
            zg_c = zj_g + bulge_j
            zd_c = zj_d + bulge_j
            if xj < d1:
                ray_h = tx_ov + (zi_c - tx_ov) * (xj / d1)
                g_leg1_min = min(g_leg1_min, ray_h - zg_c)
                d_leg1_min = min(d_leg1_min, ray_h - zd_c)
            else:
                ray_h = zi_c + (rx_ov - zi_c) * ((xj - d1) / d2)
                g_leg2_min = min(g_leg2_min, ray_h - zg_c)
                d_leg2_min = min(d_leg2_min, ray_h - zd_c)

        r1_ft = 72.05 * math.sqrt((d1 * d2) / (frq_ghz * dist_mi))
        n_fres = ((ci / r1_ft) ** 2) if (r1_ft > 0 and ci > 0) else 0.0
        rho0 = rho_map.get(feat, 0.25)

        # Grazing angle and complex Fresnel surface reflection phase/magnitude
        slope1 = max(0.0, h1_t) / (5280.0 * d1)
        slope2 = max(0.0, h2_t) / (5280.0 * d2)
        psi_rad = math.atan(0.5 * (slope1 + slope2))
        psi_deg = math.degrees(psi_rad)

        eps_r, sigma = diel_map.get(feat, (10.0, 0.005))
        eps_c = complex(eps_r, -17.975 * sigma / max(0.01, frq_ghz))
        sin_p, cos_p = math.sin(psi_rad), math.cos(psi_rad)
        root = cmath.sqrt(eps_c - (cos_p * cos_p))
        if pol == "V":
            gamma = (eps_c * sin_p - root) / (eps_c * sin_p + root)
        else:
            gamma = (sin_p - root) / (sin_p + root)

        surf_phase_deg = abs(math.degrees(cmath.phase(gamma)))
        rho_eff = rho0 * abs(gamma)
        wavelengths = n_fres * 0.5
        delay_ns = wavelengths / frq_ghz
        path_phase_deg = n_fres * 180.0
        total_phase_deg = (path_phase_deg + surf_phase_deg) % 360.0

        signed_deg = ((total_phase_deg + 180.0) % 360.0) - 180.0
        if abs(signed_deg) <= 60.0:
            phase_state = "In-Phase / Constructive"
        elif abs(signed_deg) >= 120.0:
            phase_state = "Out-of-Phase / Destructive"
        else:
            phase_state = "Intermediate"

        phi = math.radians(total_phase_deg)
        amp = math.sqrt(((1.0 + rho_eff * math.cos(phi)) ** 2) + ((rho_eff * math.sin(phi)) ** 2))
        fade_db = 20.0 * math.log10(amp) if amp > 0 else -99.9

        cand = {
            "d1": d1, "d2": d2, "zi": zi, "k_spec": k_spec, "n_fres": n_fres,
            "rho0": rho0, "rho_eff": rho_eff, "fade_db": fade_db,
            "feat": feat, "surf_desc": surf_desc, "hag_ft": hag_ft,
            "pol": pol, "psi_deg": psi_deg,
            "wavelengths": wavelengths, "delay_ns": delay_ns,
            "path_phase_deg": path_phase_deg, "surf_phase_deg": surf_phase_deg,
            "total_phase_deg": total_phase_deg, "phase_state": phase_state,
            "g_leg1_clr": g_leg1_min > 0, "g_leg1_min": g_leg1_min,
            "g_leg2_clr": g_leg2_min > 0, "g_leg2_min": g_leg2_min,
            "d_leg1_clr": d_leg1_min > 0, "d_leg1_min": d_leg1_min,
            "d_leg2_clr": d_leg2_min > 0, "d_leg2_min": d_leg2_min,
        }

        if force_refl_mi is not None:
            if fallback is None or abs(d1 - force_refl_mi) < abs(fallback["d1"] - force_refl_mi):
                fallback = cand
            continue

        # Require full LiDAR DSM clearance (buildings + trees + ground) to be unobstructed
        if not (cand["d_leg1_clr"] and cand["d_leg2_clr"]):
            # Prefer bare-earth-clear candidates in fallback over completely terrain-blocked ones
            g_ok = (cand["g_leg1_clr"] and cand["g_leg2_clr"])
            fb_g_ok = (fallback["g_leg1_clr"] and fallback["g_leg2_clr"]) if fallback else False
            if fallback is None or (g_ok and not fb_g_ok) or (g_ok == fb_g_ok and abs(k_spec - k_ref) < abs(fallback["k_spec"] - k_ref)):
                fallback = cand
            continue

        if worst_fade is None or fade_db < worst_fade["fade_db"]:
            worst_fade = cand
        if strongest_rho is None or rho_eff > strongest_rho["rho_eff"]:
            strongest_rho = cand

    if force_refl_mi is not None:
        return fallback, None

    best = worst_fade if (worst_fade and worst_fade["fade_db"] < -0.5) else strongest_rho
    return best, fallback


def fmt_los_leg(label, is_clr, min_ft):
    if min_ft >= 999998.0:
        return f"{label}: CLEAR"
    if is_clr:
        return f"{label}: CLEAR (+{min_ft:.1f} ft)"
    return f"{label}: BLOCKED ({min_ft:.1f} ft)"


def resolve_mono_bold_font():
    fc_match = shutil.which("fc-match")
    if fc_match:
        try:
            out = subprocess.check_output(
                [fc_match, "-f", "%{file}", "DejaVu Sans Mono:bold"],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            if out and os.path.isfile(out) and "bold" in os.path.basename(out).lower():
                return out
        except Exception:
            pass
    return "DejaVu-Sans-Mono-Bold"


def esc_im_label(s, escape_leading_space=False):
    s = s.replace("\\", "\\\\").replace("%", "%%")
    if s.startswith("@"):
        s = " " + s
    if escape_leading_space and s.startswith(" "):
        s = "\\" + s
    return s

def append_footer_block(png_path, summary_lines):
    convert_bin = shutil.which("convert") or "/usr/bin/convert"
    if not summary_lines or not os.path.isfile(png_path) or not os.path.isfile(convert_bin):
        return

    footer_png = os.path.join(tempfile.gettempdir(), f"_lidar_footer_{os.getpid()}.png")
    bold_font = resolve_mono_bold_font()
    reg_font = "DejaVu-Sans-Mono"

    cmd = [
        convert_bin,
        "-background", "#F4F6F8",
        "-fill", "#111111",
        "-pointsize", "20",
    ]

    plain_buf = []

    def flush_plain():
        if not plain_buf:
            return
        block = "\n".join(plain_buf)
        cmd.extend(["(", "-font", reg_font, "-gravity", "West", f"label:{esc_im_label(block, escape_leading_space=True)}", ")"])
        plain_buf.clear()

    for line in summary_lines:
        left, sep, right = line.partition(" : ")
        if sep and not line.lstrip().startswith("-"):
            flush_plain()
            cmd.extend([
                "(",
                "(", "-font", bold_font, f"label:{esc_im_label(left + ' ', escape_leading_space=True)}", ")",
                "(", "-font", reg_font, f"label:{esc_im_label(': ' + right)}", ")",
                "-gravity", "South", "+append",
                "-gravity", "North", "-splice", "0x6",
                ")",
            ])
        else:
            plain_buf.append(line)
    flush_plain()

    cmd.extend([
        "-gravity", "West", "-append",
        "-bordercolor", "#F4F6F8", "-border", "28x16",
        "-gravity", "West", "-background", "#F4F6F8", "-extent", "2000x",
        "-gravity", "North", "-background", "#666666", "-splice", "0x3",
        footer_png,
    ])

    try:
        rc1 = subprocess.run(cmd, check=False).returncode
        if rc1 != 0 or not os.path.isfile(footer_png):
            label_text = esc_im_label("\n".join(summary_lines))
            rc1 = subprocess.run([
                convert_bin,
                "-background", "#F4F6F8",
                "-fill", "#111111",
                "-font", reg_font,
                "-pointsize", "20",
                "-gravity", "West",
                f"label:{label_text}",
                "-bordercolor", "#F4F6F8", "-border", "28x16",
                "-gravity", "West", "-background", "#F4F6F8", "-extent", "2000x",
                "-gravity", "North", "-background", "#666666", "-splice", "0x3",
                footer_png,
            ], check=False).returncode

        if rc1 == 0 and os.path.isfile(footer_png):
            subprocess.run([convert_bin, png_path, footer_png, "-append", png_path], check=False)
    finally:
        if os.path.isfile(footer_png):
            os.remove(footer_png)

def calc_azimuths_deg(lat1, lon1, lat2, lon2):
    if abs(lat1 - lat2) < 1e-9 and abs(lon1 - lon2) < 1e-9:
        return 0.0, 180.0
    la1, lo1 = math.radians(lat1), math.radians(lon1)
    la2, lo2 = math.radians(lat2), math.radians(lon2)
    cosd = max(-1.0, min(1.0, math.sin(la2) * math.sin(la1) + math.cos(la1) * math.cos(la2) * math.cos(lo1 - lo2)))
    d = math.acos(cosd)
    if d == 0.0:
        return 0.0, 180.0
    cosb = max(-1.0, min(1.0, (math.sin(la2) - math.sin(la1) * math.cos(d)) / (math.cos(la1) * math.sin(d))))
    az_sp = math.degrees(math.acos(cosb))
    if math.sin(lo2 - lo1) < 0:
        az_sp = 360.0 - az_sp
    cosb_lp = max(-1.0, min(1.0, (math.sin(la1) - math.sin(la2) * math.cos(d)) / (math.cos(la2) * math.sin(d))))
    az_lp = math.degrees(math.acos(cosb_lp))
    if math.sin(lo1 - lo2) < 0:
        az_lp = 360.0 - az_lp
    return az_sp, az_lp


def fmt_dms_gp(deg_val, pos_hem, neg_hem):
    hem = pos_hem if deg_val >= 0 else neg_hem
    a = abs(deg_val)
    d = int(a)
    m_f = (a - d) * 60.0
    m = int(m_f)
    s = (m_f - m) * 60.0
    return f"{d:03d}\\U+00B0 {m:02d}\\U+0027 {s:05.2f}\" {hem}"


def filter_bin_spikes(vals, is_bldg=False):
    if not vals:
        return []
    s = sorted(vals, reverse=True)
    # Remove isolated 1-2 point spikes (e.g. birds/clouds) jumping > 11 m above supported points
    while len(s) >= 4 and (s[0] - s[2]) > 11.0:
        if is_bldg and (s[0] - s[2]) <= 15.0:
            break
        s.pop(0)
    while len(s) in (2, 3) and (s[0] - s[1]) > 14.0:
        s.pop(0)
    return s


def make_gnuplot_preview(tsv_path, png_path, args, dist_mi, summary_lines=None, refl_best=None, refl_blocked=False):
    if not shutil.which("gnuplot"):
        print("gnuplot not found; skipping --plot.")
        return

    def bulge_at(d1_val):
        if args.k <= 0 or math.isinf(args.k):
            return 0.0
        d2_val = max(0.0, dist_mi - d1_val)
        return (d1_val * d2_val) / (1.5 * args.k)

    tmpdir = tempfile.gettempdir()
    pid = os.getpid()
    gp_script = os.path.join(tmpdir, f"_lidar_prev_{pid}.gp")
    terr_gp   = os.path.join(tmpdir, f"_lidar_terr_{pid}.gp")
    has_los = args.freq and args.h1 is not None and args.h2 is not None
    with open(tsv_path, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    if not rows:
        return

    g_first = float(rows[0]["ground_ft"])
    g_last  = float(rows[-1]["ground_ft"])

    # Extend ground cleanly to exact 0.0 / dist_mi endpoints if survey boundary stopped short
    plot_rows = list(rows)
    if float(plot_rows[0]["dist_mi"]) > 0.005:
        plot_rows.insert(0, {
            "dist_mi": "0.000000", "ground_ft": f"{g_first:.2f}",
            "dsm_ft": f"{g_first:.2f}", "bldg_ft": f"{g_first:.2f}",
            "hag_ft": "0.00", "feature": "Ground"
        })
    if float(plot_rows[-1]["dist_mi"]) < dist_mi - 0.005:
        plot_rows.append({
            "dist_mi": f"{dist_mi:.6f}", "ground_ft": f"{g_last:.2f}",
            "dsm_ft": f"{g_last:.2f}", "bldg_ft": f"{g_last:.2f}",
            "hag_ft": "0.00", "feature": "Ground"
        })

    d_first = 0.0
    d_last  = dist_mi
    g_first_k = g_first + bulge_at(d_first)
    g_last_k  = g_last  + bulge_at(d_last)

    y_min = 999999.0
    y_max = -999999.0
    with open(terr_gp, "w", encoding="utf-8") as tf:
        for r in plot_rows:
            d1 = float(r["dist_mi"])
            b  = bulge_at(d1)
            gk = float(r["ground_ft"]) + b
            dk = float(r["dsm_ft"]) + b
            bk = float(r["bldg_ft"]) + b
            y_min = min(y_min, gk)
            y_max = max(y_max, dk)
            tf.write(f"{d1:.6f}\t{gk:.3f}\t{dk:.3f}\t{bk:.3f}\n")

    fres_gp, refl_gp, refl_pt_gp = None, None, None
    if has_los:
        fres_gp = os.path.join(tmpdir, f"_lidar_fres_{pid}.gp")
        tx_ov = g_first + args.h1
        rx_ov = g_last + args.h2
        y_max = max(y_max, tx_ov, rx_ov)
        with open(fres_gp, "w", encoding="utf-8") as ff:
            for r in plot_rows:
                d1 = float(r["dist_mi"])
                d2 = max(0.0, dist_mi - d1)
                los = tx_ov + (rx_ov - tx_ov) * (d1 / dist_mi)
                r1 = 72.05 * math.sqrt((d1 * d2) / (args.freq * dist_mi)) if (d1 > 0 and d2 > 0) else 0.0
                y_max = max(y_max, los + r1)
                ff.write(
                    f"{d1:.6f}\t{los:.3f}\t{los - 0.6 * r1:.3f}\t{los + 0.6 * r1:.3f}"
                    f"\t{los - r1:.3f}\t{los + r1:.3f}\n"
                )

        if refl_best is not None:
            refl_gp    = os.path.join(tmpdir, f"_lidar_refl_{pid}.gp")
            refl_pt_gp = os.path.join(tmpdir, f"_lidar_rpt_{pid}.gp")
            rd1  = refl_best["d1"]
            rzi  = refl_best["zi"]
            zi_k = rzi + bulge_at(rd1)

            with open(refl_gp, "w", encoding="utf-8") as rf:
                rf.write(f"0.000000\t{tx_ov:.3f}\n{rd1:.6f}\t{zi_k:.3f}\n{dist_mi:.6f}\t{rx_ov:.3f}\n")
            with open(refl_pt_gp, "w", encoding="utf-8") as rpf:
                rpf.write(f"{rd1:.6f}\t{zi_k:.3f}\n")

    y_span = max(100.0, y_max - y_min)
    arrow_len = max(15.0, 0.10 * y_span)

    mid_tree_rows = [
        r for r in rows
        if r.get("feature") in ("Trees", "Trees/Unclass")
        and (dist_mi * 0.18) <= float(r["dist_mi"]) <= (dist_mi * 0.82)
    ]
    tree_rows = mid_tree_rows or [r for r in rows if r.get("feature") in ("Trees", "Trees/Unclass")]
    tallest_tree = max(tree_rows, key=lambda r: float(r["hag_ft"])) if tree_rows else None
    tx_t = float(tallest_tree["dist_mi"]) if tallest_tree else None
    ty_t = (float(tallest_tree["dsm_ft"]) + bulge_at(tx_t)) if tallest_tree else None

    bldg_peak_row = max(rows, key=lambda r: float(r["bldg_ft"]) - float(r["ground_ft"]))
    bldg_peak_hag = max(0.0, float(bldg_peak_row["bldg_ft"]) - float(bldg_peak_row["ground_ft"]))
    veg_peak_row  = max(rows, key=lambda r: float(r["veg_ft"]) - float(r["ground_ft"]))
    veg_peak_hag  = max(0.0, float(veg_peak_row["veg_ft"]) - float(veg_peak_row["ground_ft"]))

    bldg_annot, veg_annot = None, None
    if bldg_peak_hag > 0.0:
        bx = float(bldg_peak_row["dist_mi"])
        by = float(bldg_peak_row["bldg_ft"]) + bulge_at(bx)
        bldg_annot = [bx, by, by + arrow_len, bldg_peak_hag]

    if veg_peak_hag > 0.0:
        vx = float(veg_peak_row["dist_mi"])
        vy = float(veg_peak_row["veg_ft"]) + bulge_at(vx)
        vy_tip = vy + (0.05 * y_span if (tx_t is not None and abs(vx - tx_t) < dist_mi * 0.015) else 0.0)
        veg_annot = [vx, vy_tip, vy_tip + arrow_len, veg_peak_hag]

    if bldg_annot and veg_annot:
        if abs(bldg_annot[0] - veg_annot[0]) < dist_mi * 0.18 and abs(bldg_annot[2] - veg_annot[2]) < 0.14 * y_span:
            if veg_annot[2] >= bldg_annot[2]:
                veg_annot[2] = bldg_annot[2] + 0.14 * y_span
            else:
                bldg_annot[2] = veg_annot[2] + 0.14 * y_span

    y_low  = y_min - 15.0
    y_high = y_max + 28.0
    for annot in (bldg_annot, veg_annot):
        if annot is not None:
            y_high = max(y_high, annot[2] + 0.12 * y_span)

    k_lbl  = "Infinity" if (args.k <= 0 or math.isinf(args.k)) else f"{args.k:.2f}"

    az_tx_calc, az_rx_calc = calc_azimuths_deg(args.lat1, args.lon1, args.lat2, args.lon2)
    az_tx = args.az_tx if args.az_tx is not None else az_tx_calc
    az_rx = args.az_rx if args.az_rx is not None else az_rx_calc
    if args.az_mn_tx is not None and args.az_mn_rx is not None:
        az_str = f"{az_tx:.2f}\\U+00B0 TN / {args.az_mn_tx:.2f}\\U+00B0 MN  ({az_rx:.2f}\\U+00B0 TN / {args.az_mn_rx:.2f}\\U+00B0 MN)"
    else:
        az_str = f"{az_tx:.2f}\\U+00B0 TN  ({az_rx:.2f}\\U+00B0 TN)"

    freq_str = f"{args.freq * 1000.0:.4f} MHz" if args.freq else "N/A"
    lat1_gp = fmt_dms_gp(args.lat1, "N", "S")
    lon1_gp = fmt_dms_gp(args.lon1, "E", "W")
    lat2_gp = fmt_dms_gp(args.lat2, "N", "S")
    lon2_gp = fmt_dms_gp(args.lon2, "E", "W")
    h1_lbl  = f"{args.h1:.2f} ft" if args.h1 is not None else "N/A"
    h2_lbl  = f"{args.h2:.2f} ft" if args.h2 is not None else "N/A"

    with open(gp_script, "w", encoding="utf-8") as gp:
        gp.write("set encoding utf8\n")
        gp.write("set term pngcairo enhanced size 2000,1600\n")
        gp.write(f"set output '{png_path}'\n")
        gp.write("set clip\nset border 7\n")
        gp.write(f"set xrange [0:{dist_mi:.6f}]\n")
        gp.write(f"set yrange [{y_low:.2f}:{y_high:.2f}]\n")
        gp.write("set tics out\nset tics scale 2, 1\nset mxtics 10\nset mytics 10\n")
        gp.write("set grid back xtics ytics mxtics mytics\n")
        gp.write("set key below enhanced font 'Helvetica,16'\n")
        gp.write("set style textbox 1 opaque fc rgb 'white' border lc rgb '#444444' lw 1.2 margins 3.0, 1.5\n")
        gp.write(f'set title "{{/:Bold USGS 3DEP Airborne LiDAR Corridor Profile ({args.tx_name} to {args.rx_name})}}\\n({dist_mi:.2f} mi / width {args.width:.0f} m / res {args.res:.1f} m)\\n " font "Helvetica,26"\n')
        gp.write(f'set xlabel "Distance Between {{/:Bold {args.tx_name}}} and {{/:Bold {args.rx_name}}} ({dist_mi:.2f} miles)\\n" font "Helvetica,20"\n')
        gp.write(f'set x2label "{{/:Bold Frequency: }} {freq_str}      {{/:Bold Azimuth: }} {az_str}" font "Helvetica,18" tc rgb "blue"\n')
        gp.write("set ylabel 'Elevation - Above Mean Sea Level (feet)' font 'Helvetica,20'\n")
        gp.write("set timestamp '%d-%b-%Y %H:%M CST' bottom font 'Helvetica'\n")
        gp.write("set style fill solid 0.90 noborder\n")

        gp.write(f"set label '{{/:Bold Lat: }} {lat1_gp}' left at 0,graph 1.095 font 'Helvetica,13' tc rgb 'blue'\n")
        gp.write(f"set label '{{/:Bold Lon: }} {lon1_gp}' left at 0,graph 1.070 font 'Helvetica,13' tc rgb 'blue'\n")
        gp.write(f"set label '{{/:Bold Gnd Elv: }} {g_first:.2f} ft' left at 0,graph 1.045 font 'Helvetica,13' tc rgb 'blue'\n")
        gp.write(f"set label '{{/:Bold Ant Hgt: }} {h1_lbl}' left at 0,graph 1.020 font 'Helvetica,13' tc rgb 'blue'\n")

        gp.write(f"set label '{{/:Bold Lat: }} {lat2_gp}' right at {dist_mi:.6f},graph 1.095 font 'Helvetica,13' tc rgb 'blue'\n")
        gp.write(f"set label '{{/:Bold Lon: }} {lon2_gp}' right at {dist_mi:.6f},graph 1.070 font 'Helvetica,13' tc rgb 'blue'\n")
        gp.write(f"set label '{{/:Bold Gnd Elv: }} {g_last:.2f} ft' right at {dist_mi:.6f},graph 1.045 font 'Helvetica,13' tc rgb 'blue'\n")
        gp.write(f"set label '{{/:Bold Ant Hgt: }} {h2_lbl}' right at {dist_mi:.6f},graph 1.020 font 'Helvetica,13' tc rgb 'blue'\n")

        if has_los:
            tx_ov_a = g_first_k + args.h1
            rx_ov_a = g_last_k + args.h2
            gp.write(f"set arrow from {d_first:.6f},{g_first_k:.2f} to {d_first:.6f},{tx_ov_a:.2f} front head size screen 0.008,45.0,30.0 filled lw 3 lc rgb '#111111'\n")
            gp.write(f"set arrow from {d_last:.6f},{g_last_k:.2f} to {d_last:.6f},{rx_ov_a:.2f} front head size screen 0.008,45.0,30.0 filled lw 3 lc rgb '#111111'\n")
            gp.write(f"set label '{tx_ov_a:.2f}' left front boxed bs 1 at 0,{tx_ov_a:.2f} offset 0.8,0 font 'Helvetica,13' tc rgb '#111111'\n")
            gp.write(f"set label '{rx_ov_a:.2f}' right front boxed bs 1 at {dist_mi:.6f},{rx_ov_a:.2f} offset -0.8,0 font 'Helvetica,13' tc rgb '#111111'\n")
            if refl_best is not None:
                rd1  = refl_best["d1"]
                zi_k = refl_best["zi"] + bulge_at(rd1)
                rlbl = f"Blocked Refl. {rd1:.2f} mi" if refl_blocked else f"Refl. {rd1:.2f} mi"
                gp.write(f"set arrow from {rd1:.6f},{y_low + 2.0:.2f} to {rd1:.6f},{zi_k:.2f} front head size screen 0.008,30.0,20.0 filled lw 2 lc rgb '#FF6600'\n")
                gp.write(f"set label '{rlbl}' center front at {rd1:.6f},{y_low + 2.0:.2f} tc rgb 'black' offset 0,1.2\n")

        def lbl_align(x_pos):
            if x_pos < dist_mi * 0.15:
                return "left"
            if x_pos > dist_mi * 0.85:
                return "right"
            return "center"

        if bldg_annot:
            bx, by, by_lbl, b_hag = bldg_annot
            ba = lbl_align(bx)
            gp.write(f"set arrow from {bx:.6f},{by_lbl:.2f} to {bx:.6f},{by:.2f} front head size screen 0.008,30.0,20.0 filled lw 2 lc rgb '#36454F'\n")
            gp.write(f'set label "Tallest Building (Class 6)\\n{b_hag:.1f} ft AGL ({bx:.2f} mi)" {ba} front boxed bs 1 at {bx:.6f},{by_lbl:.2f} offset 0,0.8 font "Helvetica,13" tc rgb "#111111"\n')

        if veg_annot:
            vx, vy_tip, vy_lbl, v_hag = veg_annot
            va = lbl_align(vx)
            gp.write(f"set arrow from {vx:.6f},{vy_lbl:.2f} to {vx:.6f},{vy_tip:.2f} front head size screen 0.008,30.0,20.0 filled lw 2 lc rgb '#2E8B57'\n")
            gp.write(f'set label "Tallest Trees (Class 3-5)\\n{v_hag:.1f} ft AGL ({vx:.2f} mi)" {va} front boxed bs 1 at {vx:.6f},{vy_lbl:.2f} offset 0,0.8 font "Helvetica,13" tc rgb "#111111"\n')

        # Turkey perched on the highest tree (AGL) in the middle portion of the plot
        if tallest_tree is not None:
            gp.write(f"set label '\\U+1F983' at {tx_t:.6f},{ty_t:.2f} center front offset 0,0.6 font ',30'\n")

        # Eagle flying in an open area with maximum sky clearance
        best_eagle = None
        for r in rows:
            d1 = float(r["dist_mi"])
            if d1 < dist_mi * 0.12 or d1 > dist_mi * 0.88:
                continue
            dsm_v = float(r["dsm_ft"]) + bulge_at(d1)
            hag_v = float(r["hag_ft"])
            sky_floor = dsm_v
            if has_los:
                d2 = max(0.0, dist_mi - d1)
                h_lin = (g_first + args.h1) + ((g_last + args.h2) - (g_first + args.h1)) * (d1 / dist_mi)
                r1 = 72.05 * math.sqrt((d1 * d2) / (args.freq * dist_mi)) if (d1 > 0 and d2 > 0) else 0.0
                sky_floor = max(sky_floor, h_lin + r1)
            gap = y_high - sky_floor
            score = (1 if hag_v < 5.0 else 0, gap)
            if best_eagle is None or score > best_eagle[0]:
                ey = sky_floor + 0.50 * max(0.0, gap)
                ey = min(ey, y_high - 6.0)
                best_eagle = (score, d1, ey)
        if best_eagle:
            gp.write(f"set label '\\U+1F985' at {best_eagle[1]:.6f},{best_eagle[2]:.2f} center front font ',30'\n")

        # Duck on water if ASPRS Class 9 water was detected
        water_runs, cur_run = [], []
        for r in rows:
            if r.get("feature") == "Water":
                cur_run.append(r)
            elif cur_run:
                water_runs.append(cur_run)
                cur_run = []
        if cur_run:
            water_runs.append(cur_run)
        if water_runs:
            widest = max(water_runs, key=len)
            mid_r  = widest[len(widest) // 2]
            dx_d   = float(mid_r["dist_mi"])
            dy_d   = float(mid_r["ground_ft"]) + bulge_at(dx_d)
            gp.write(f"set label '\\U+1F986' at {dx_d:.6f},{dy_d:.2f} center front offset 0,0.4 font ',30'\n")

        cmd = (
            f"plot '{terr_gp}' using 1:3 title 'Trees / Above-Ground Clutter (DSM)' with filledcurves x1 lc rgb '#2E8B57', "
            f"'{terr_gp}' using 1:4 title 'Buildings (Class 6)' with filledcurves x1 lc rgb '#36454F', "
            f"'{terr_gp}' using 1:2 title 'Bare Earth Ground (Class 2, K={k_lbl})' with filledcurves x1 lc rgb '#8B5A2B', "
            f"'{terr_gp}' using 1:3 title 'DSM Max Surface' with lines lw 1.2 lc rgb '#1A331A'"
        )
        if has_los and fres_gp:
            cmd += (
                f", '{fres_gp}' using 1:2 title 'LOS Beam (K={k_lbl})' with lines lw 2.2 lc rgb 'blue', "
                f"'{fres_gp}' using 1:3 notitle with lines lw 2.0 lc rgb 'red', "
                f"'{fres_gp}' using 1:3:4 title '60% First Fresnel Zone' with filledcurves fs transparent solid 0.15 lc rgb 'red', "
                f"'{fres_gp}' using 1:4 notitle with lines lw 2.0 lc rgb 'red', "
                f"'{fres_gp}' using 1:5 title '100% First Fresnel Zone' with lines lw 1.8 lc rgb '#00CC00', "
                f"'{fres_gp}' using 1:6 notitle with lines lw 1.8 lc rgb '#00CC00'"
            )
            if refl_gp and refl_pt_gp:
                if refl_blocked:
                    rtitle = f"Blocked Refl. Candidate ({refl_best['d1']:.2f} mi, K={refl_best['k_spec']:.2f})"
                    cmd += (
                        f", '{refl_gp}' using 1:2 title '{rtitle}' with lines lw 2.2 lc rgb '#CC5500' dashtype 3, "
                        f"'{refl_pt_gp}' using 1:2 notitle with points pt 6 ps 2.0 lw 2 lc rgb '#CC5500'"
                    )
                else:
                    rtitle = f"Reflected Path ({refl_best['d1']:.2f} mi, K={refl_best['k_spec']:.2f}, N={refl_best['n_fres']:.1f}, {refl_best['fade_db']:+.1f} dB)"
                    cmd += (
                        f", '{refl_gp}' using 1:2 title '{rtitle}' with lines lw 3.0 lc rgb 'black' dashtype 2, "
                        f"'{refl_pt_gp}' using 1:2 notitle with points pt 7 ps 2.2 lc rgb '#FF6600'"
                    )
        gp.write(cmd + "\n")

    subprocess.run(["gnuplot", gp_script], check=False)
    for tmpf in (gp_script, terr_gp, fres_gp, refl_gp, refl_pt_gp):
        if tmpf and os.path.isfile(tmpf):
            os.remove(tmpf)

    if summary_lines:
        append_footer_block(png_path, summary_lines)

    print(f"Saved preview plot: {png_path}")


def main():
    ap = argparse.ArgumentParser(description="Extract USGS 3DEP LiDAR buildings/trees along a microwave path (laspy).")
    ap.add_argument("--lat1", type=float, required=True)
    ap.add_argument("--lon1", type=float, required=True)
    ap.add_argument("--lat2", type=float, required=True)
    ap.add_argument("--lon2", type=float, required=True)
    ap.add_argument("--tx-name", default="TX")
    ap.add_argument("--rx-name", default="RX")
    ap.add_argument("--width", type=float, default=30.0)
    ap.add_argument("--res", type=float, default=2.0)
    ap.add_argument("--step", type=float, default=10.0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--cache", default=DEFAULT_CACHE)
    ap.add_argument("--all-surveys", action="store_true")
    ap.add_argument("--refresh-index", action="store_true")
    ap.add_argument("--h1", type=float, default=None)
    ap.add_argument("--h2", type=float, default=None)
    ap.add_argument("--freq", type=float, default=None)
    ap.add_argument("--pol", choices=["H", "V"], default="H", help="Antenna polarization for reflection phase/coefficient: H or V (default: H)")
    ap.add_argument("--k", type=parse_k_factor, default=1.333, help="Effective Earth radius K-factor: float (1.333), fraction (4/3, 2/3), or Infinity/0 (default: 1.333)")
    ap.add_argument("--refl-mi", type=float, default=None, help="Optional reflection distance from TX (miles) to evaluate/plot")
    ap.add_argument("--az-tx", type=float, default=None, help="True North TX->RX azimuth (deg)")
    ap.add_argument("--az-rx", type=float, default=None, help="True North RX->TX azimuth (deg)")
    ap.add_argument("--az-mn-tx", type=float, default=None, help="Magnetic North TX->RX azimuth (deg)")
    ap.add_argument("--az-mn-rx", type=float, default=None, help="Magnetic North RX->TX azimuth (deg)")
    ap.add_argument("--out", default="lidar_profile.tsv")
    ap.add_argument("--out-plot", default="lidar_preview.png")
    ap.add_argument("--plot", action="store_true")
    ap.add_argument("--no-despike", action="store_true", help="Keep isolated 1-2 point bird/noise spikes")
    args = ap.parse_args()

    t_start = time.time()
    mid_lat_rad = math.radians((args.lat1 + args.lat2) / 2.0)
    m_per_deg_lat = 111132.92 - 559.82 * math.cos(2.0 * mid_lat_rad) + 1.175 * math.cos(4.0 * mid_lat_rad)
    m_per_deg_lon = 111412.84 * math.cos(mid_lat_rad) - 93.5 * math.cos(3.0 * mid_lat_rad)

    path_east_m  = (args.lon2 - args.lon1) * m_per_deg_lon
    path_north_m = (args.lat2 - args.lat1) * m_per_deg_lat
    path_len_m   = math.hypot(path_east_m, path_north_m)
    if path_len_m < 1.0:
        sys.exit("Error: TX and RX points are too close.")

    dist_mi = path_len_m / 1609.344
    dist_km = path_len_m / 1000.0
    ue, un = path_east_m / path_len_m, path_north_m / path_len_m
    half_w = args.width / 2.0

    summary_lines = []
    path_line = f"Path: ({args.lat1:.6f}, {args.lon1:.6f}) -> ({args.lat2:.6f}, {args.lon2:.6f}) | {dist_mi:.2f} mi ({dist_km:.2f} km)"
    print(path_line)
    summary_lines.append(path_line)

    geojson = load_resources_geojson(args.cache, refresh=args.refresh_index)
    datasets = find_matching_datasets(geojson, args.lat1, args.lon1, args.lat2, args.lon2, all_surveys=args.all_surveys)
    if not datasets:
        sys.exit("No USGS 3DEP EPT LiDAR datasets found covering this path.")

    tile_urls = []
    for ds in datasets:
        ds_line = f"  - {ds['name']} (year={ds['year'] or 'N/A'}) -> {ds['url']}"
        print(ds_line)
        summary_lines.append(ds_line)
        tile_urls.extend(collect_ept_tiles(ds["url"], args.lat1, args.lon1, args.lat2, args.lon2, half_w, args.res))

    print(f"Streaming {len(tile_urls)} EPT .laz tile(s) (width={args.width:.1f}m, res~={args.res:.1f}m) ...")

    n_bins = max(2, int(math.ceil(path_len_m / args.step)))
    bins = [{"gnd": [], "all": [], "bldg": [], "veg": [], "bridge": [], "water": []} for _ in range(n_bins)]
    total_pts = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [
            pool.submit(read_laz_corridor_points, u, args.lon1, args.lat1, m_per_deg_lon, m_per_deg_lat, ue, un, path_len_m, half_w)
            for u in tile_urls
        ]
        for fut in concurrent.futures.as_completed(futs):
            d_arr, z_arr, c_arr = fut.result()
            total_pts += len(d_arr)
            b_idxs = np.minimum(n_bins - 1, (d_arr / args.step).astype(np.int32))
            for bidx, z_m, c_val in zip(b_idxs.tolist(), z_arr.tolist(), c_arr.tolist()):
                b = bins[bidx]
                b["all"].append(z_m)
                if c_val == 2:
                    b["gnd"].append(z_m)
                elif c_val == 6:
                    b["bldg"].append(z_m)
                elif c_val in (3, 4, 5):
                    b["veg"].append(z_m)
                elif c_val == 17:
                    b["bridge"].append(z_m)
                elif c_val == 9:
                    b["water"].append(z_m)

    elapsed = time.time() - t_start
    proc_line = f"Processed {total_pts:,} corridor points in {elapsed:.1f}s ({len(tile_urls)} EPT .laz tiles, width={args.width:.1f}m, res~={args.res:.1f}m)."
    print(proc_line)
    summary_lines.append(proc_line)

    ground_arr = [statistics.median(b["gnd"]) if b["gnd"] else (statistics.median(b["water"]) if b["water"] else None) for b in bins]
    valid_idx = [i for i, v in enumerate(ground_arr) if v is not None]
    if valid_idx:
        for i in range(n_bins):
            if ground_arr[i] is not None:
                continue
            prev_i = max((j for j in valid_idx if j < i), default=None)
            next_i = min((j for j in valid_idx if j > i), default=None)
            if prev_i is not None and next_i is not None:
                ground_arr[i] = ground_arr[prev_i] + ((i - prev_i) / (next_i - prev_i)) * (ground_arr[next_i] - ground_arr[prev_i])
            elif prev_i is not None:
                ground_arr[i] = ground_arr[prev_i]
            else:
                ground_arr[i] = ground_arr[next_i]
    else:
        for i, b in enumerate(bins):
            ground_arr[i] = min(b["all"]) if b["all"] else None

    M_TO_FT = 3.2808399
    rows_out = []
    tallest_bldg = (0.0, 0.0)
    tallest_veg  = (0.0, 0.0)
    tallest_any  = (0.0, 0.0, "")

    raw_bins = []
    for i, b in enumerate(bins):
        if not b["all"] or ground_arr[i] is None:
            continue
        d1_mi = min(dist_mi, ((i + 0.5) * args.step) / 1609.344)
        g_m   = ground_arr[i]

        if args.no_despike:
            c_all  = b["all"]
            c_bldg = b["bldg"]
            c_veg  = b["veg"]
            c_brg  = b["bridge"]
        else:
            c_all  = filter_bin_spikes(b["all"], is_bldg=False) or b["all"]
            c_bldg = filter_bin_spikes(b["bldg"], is_bldg=True) if b["bldg"] else []
            c_veg  = filter_bin_spikes(b["veg"], is_bldg=False) if b["veg"] else []
            c_brg  = filter_bin_spikes(b["bridge"], is_bldg=False) if b["bridge"] else []

        dsm_m  = max(g_m, max(c_all))
        bldg_m = max(g_m, max(c_bldg)) if c_bldg else g_m
        veg_m  = max(g_m, max(c_veg))  if c_veg  else g_m
        brg_m  = max(g_m, max(c_brg))  if c_brg  else g_m
        top_support = sum(1 for z in c_all if (dsm_m - z) <= 10.0)
        bldg_support = sum(1 for z in c_bldg if (bldg_m - z) <= 10.0)

        raw_bins.append([d1_mi, g_m, dsm_m, bldg_m, veg_m, brg_m, len(b["water"]), len(c_all), top_support, bldg_support])

    # Cross-bin 1-bucket isolated needle suppression (unless backed by >= 3 building roof points)
    if not args.no_despike and len(raw_bins) >= 3:
        hags = [rb[2] - rb[1] for rb in raw_bins]
        for idx in range(1, len(raw_bins) - 1):
            nb_max = max(hags[idx - 1], hags[idx + 1])
            if (hags[idx] - nb_max) > 15.0 and raw_bins[idx][9] < 3 and raw_bins[idx][8] < 3:
                cap_m = raw_bins[idx][1] + nb_max
                raw_bins[idx][2] = min(raw_bins[idx][2], cap_m)
                raw_bins[idx][3] = min(raw_bins[idx][3], cap_m)
                raw_bins[idx][4] = min(raw_bins[idx][4], cap_m)

    for d1_mi, g_m, dsm_m, bldg_m, veg_m, brg_m, w_cnt, n_pts, _, _ in raw_bins:
        g_ft, dsm_ft, bldg_ft, veg_ft = g_m * M_TO_FT, dsm_m * M_TO_FT, bldg_m * M_TO_FT, veg_m * M_TO_FT
        hag_ft = max(0.0, dsm_ft - g_ft)
        bldg_hag, veg_hag, brg_hag = max(0.0, bldg_ft - g_ft), max(0.0, veg_ft - g_ft), max(0.0, (brg_m - g_m) * M_TO_FT)

        if hag_ft < 3.0:
            feat = "Water" if w_cnt >= 2 else "Ground"
        elif brg_hag >= max(bldg_hag, veg_hag) and brg_hag >= 3.0:
            feat = "Bridge"
        elif bldg_hag >= veg_hag and bldg_hag >= 3.0:
            feat = "Building"
        elif veg_hag >= 3.0:
            feat = "Trees"
        else:
            feat = "Trees/Unclass"

        if bldg_hag > tallest_bldg[0]: tallest_bldg = (bldg_hag, d1_mi)
        if veg_hag  > tallest_veg[0]:  tallest_veg  = (veg_hag,  d1_mi)
        if hag_ft   > tallest_any[0]:  tallest_any  = (hag_ft,   d1_mi, feat)
        rows_out.append((d1_mi, g_ft, dsm_ft, bldg_ft, veg_ft, hag_ft, feat, n_pts))

    if not rows_out:
        sys.exit("No valid points landed inside the corridor.")

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("dist_mi\tground_ft\tdsm_ft\tbldg_ft\tveg_ft\thag_ft\tfeature\tpts\n")
        for r in rows_out:
            f.write(f"{r[0]:.6f}\t{r[1]:.2f}\t{r[2]:.2f}\t{r[3]:.2f}\t{r[4]:.2f}\t{r[5]:.2f}\t{r[6]}\t{r[7]}\n")

    print(f"\nWrote {len(rows_out)} profile bins to: {args.out}")

    LBL_W = 29
    bldg_line = f"{'Tallest Building (Class 6)':<{LBL_W}} : {tallest_bldg[0]:.1f} ft AGL at {tallest_bldg[1]:.2f} mi"
    print(bldg_line)
    summary_lines.append(bldg_line)

    if tallest_veg[0] > 0:
        veg_line = f"{'Tallest Trees (Class 3-5)':<{LBL_W}} : {tallest_veg[0]:.1f} ft AGL at {tallest_veg[1]:.2f} mi"
        print(veg_line)
        summary_lines.append(veg_line)

    clut_line = f"{'Max Clutter HAG (All DSM)':<{LBL_W}} : {tallest_any[0]:.1f} ft AGL ({tallest_any[2]}) at {tallest_any[1]:.2f} mi"
    print(clut_line)
    summary_lines.append(clut_line)

    refl_best, refl_fb = None, None
    if args.freq and args.h1 is not None and args.h2 is not None:
        tx_ov_ft = rows_out[0][1] + args.h1
        rx_ov_ft = rows_out[-1][1] + args.h2
        min_fres_pct, min_fres_info = 9999.0, None
        for d1_mi, g_ft, dsm_ft, _, _, hag_ft, feat, _ in rows_out:
            d2_mi = dist_mi - d1_mi
            if d1_mi <= 0.02 or d2_mi <= 0.02:
                continue
            h_lin = tx_ov_ft + (rx_ov_ft - tx_ov_ft) * (d1_mi / dist_mi)
            bulge = 0.0 if (args.k <= 0 or math.isinf(args.k)) else (d1_mi * d2_mi) / (1.5 * args.k)
            r1_ft = 72.05 * math.sqrt((d1_mi * d2_mi) / (args.freq * dist_mi))
            if r1_ft > 0:
                pct = (((h_lin - bulge) - dsm_ft) / r1_ft) * 100.0
                if pct < min_fres_pct:
                    min_fres_pct = pct
                    min_fres_info = (d1_mi, pct, dsm_ft, g_ft, hag_ft, feat)
        if min_fres_info:
            d1_m, pct, dsm_ft, g_ft, hag_ft, feat = min_fres_info
            status = "PASS (>= 60%)" if pct >= 60.0 else "OBSTRUCTED (< 60%)"
            k_str = "Infinity" if (args.k <= 0 or math.isinf(args.k)) else f"{args.k:.2f}"
            fres_line = (
                f"{'Worst LiDAR Fresnel':<{LBL_W}} : {pct:.1f}% at {d1_m:.2f} mi "
                f"({status}) -> {feat} {hag_ft:.1f} ft AGL (DSM {dsm_ft:.1f} ft / Gnd {g_ft:.1f} ft) K={k_str}"
            )
            print(fres_line)
            summary_lines.append(fres_line)

        refl_best, refl_fb = find_specular_reflection(
            rows_out, dist_mi, args.freq, args.h1, args.h2, args.k,
            force_refl_mi=args.refl_mi, step_m=args.step, pol=args.pol
        )
        r_info = refl_best or refl_fb
        if refl_best is not None:
            r_line = (
                f"{'Specular Reflection':<{LBL_W}} : {refl_best['d1']:.2f} mi ({refl_best['surf_desc']}) | "
                f"K_spec={refl_best['k_spec']:.2f} | N={refl_best['n_fres']:.1f} | Fade={refl_best['fade_db']:+.2f} dB"
            )
        elif refl_fb is not None:
            r_line = f"{'Specular Reflection':<{LBL_W}} : Blocked Candidate at {refl_fb['d1']:.2f} mi ({refl_fb['surf_desc']}, K_spec={refl_fb['k_spec']:.2f})"
        else:
            r_line = f"{'Specular Reflection':<{LBL_W}} : None (no specular reflection point in K=[0.67..1.33])"
        print(r_line)
        summary_lines.append(r_line)

        if r_info is not None:
            phase_line = (
                f"{'Reflection Point Phase Change':<{LBL_W}} : "
                f"Total {r_info['total_phase_deg']:.1f}° ({r_info['phase_state']}) | "
                f"Path {r_info['path_phase_deg']:.1f}° ({r_info['wavelengths']:.2f} wl, {r_info['delay_ns']:.2f} ns) + "
                f"Surf {r_info['surf_phase_deg']:.1f}° ({r_info['pol']}-pol, psi={r_info['psi_deg']:.2f}°)"
            )
            g_los_line = f"{'Reflected Path (Ground)':<{LBL_W}} : " + fmt_los_leg("TX->Refl", r_info["g_leg1_clr"], r_info["g_leg1_min"]) + " | " + fmt_los_leg("Refl->RX", r_info["g_leg2_clr"], r_info["g_leg2_min"])
            d_los_line = f"{'Reflected Path (LiDAR DSM)':<{LBL_W}} : " + fmt_los_leg("TX->Refl", r_info["d_leg1_clr"], r_info["d_leg1_min"]) + " | " + fmt_los_leg("Refl->RX", r_info["d_leg2_clr"], r_info["d_leg2_min"])
            print(phase_line)
            print(g_los_line)
            print(d_los_line)
            summary_lines.append(phase_line)
            summary_lines.append(g_los_line)
            summary_lines.append(d_los_line)

    if args.plot:
        make_gnuplot_preview(args.out, args.out_plot, args, dist_mi, summary_lines=summary_lines, refl_best=(refl_best or refl_fb), refl_blocked=(refl_best is None and refl_fb is not None))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Fix SPLAT! TX-to-RX.kml XML issues and convert it into a 3D KML 2.2 profile
with TX/RX tower lines, curved-Earth LOS ray, 3D Fresnel zone shell, and
optional reflection point marker.
"""

import argparse
import math
import os
import re
import sys
from xml.sax.saxutils import escape

R_EARTH = 6371000.0
C_MPS = 299792458.0
FT_TO_M = 0.3048
MI_TO_M = 1609.344


def read_text_safe(path):
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def clean_description(desc):
    desc = desc.replace("&deg;", "°")
    desc = re.sub(r"<BR>\s*(.*?)\s*</BR>", r"\1<br/>", desc, flags=re.IGNORECASE)
    lines = [ln.strip() for ln in desc.strip().splitlines() if ln.strip()]
    return "\n".join(lines)


def parse_splat_kml(kml_path):
    text = read_text_safe(kml_path)
    placemarks = re.findall(r"<Placemark>(.*?)</Placemark>", text, flags=re.DOTALL | re.IGNORECASE)
    sites = []
    for pm in placemarks:
        pt_match = re.search(
            r"<Point>.*?<coordinates>\s*([^<\s]+)\s*</coordinates>.*?</Point>",
            pm, flags=re.DOTALL | re.IGNORECASE
        )
        if not pt_match:
            continue
        parts = pt_match.group(1).split(",")
        lon = float(parts[0])
        lat = float(parts[1])
        alt = float(parts[2]) if len(parts) >= 3 else 30.0
        name_m = re.search(r"<name>\s*(.*?)\s*</name>", pm, flags=re.DOTALL | re.IGNORECASE)
        desc_m = re.search(r"<description>\s*(.*?)\s*</description>", pm, flags=re.DOTALL | re.IGNORECASE)
        sites.append({
            "name": name_m.group(1).strip() if name_m else f"Site{len(sites) + 1}",
            "desc": clean_description(desc_m.group(1)) if desc_m else "",
            "lat": lat,
            "lon": lon,
            "alt": alt,
        })
    if len(sites) < 2:
        raise ValueError(f"Expected at least 2 Point placemarks (TX and RX) in {kml_path}")
    return sites[0], sites[1]


def haversine_dist_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_EARTH * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def interpolate_gc(lat1, lon1, lat2, lon2, f):
    p1, l1 = math.radians(lat1), math.radians(lon1)
    p2, l2 = math.radians(lat2), math.radians(lon2)
    d = 2 * math.asin(math.sqrt(
        math.sin((p2 - p1) / 2) ** 2 +
        math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2
    ))
    if d == 0:
        return lat1, lon1
    a = math.sin((1 - f) * d) / math.sin(d)
    b = math.sin(f * d) / math.sin(d)
    x = a * math.cos(p1) * math.cos(l1) + b * math.cos(p2) * math.cos(l2)
    y = a * math.cos(p1) * math.sin(l1) + b * math.cos(p2) * math.sin(l2)
    z = a * math.sin(p1) + b * math.sin(p2)
    return math.degrees(math.atan2(z, math.sqrt(x * x + y * y))), math.degrees(math.atan2(y, x))


def initial_bearing_rad(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.atan2(y, x)


def offset_point(lat, lon, bearing_rad, dist_m):
    p1, l1 = math.radians(lat), math.radians(lon)
    ad = dist_m / R_EARTH
    p2 = math.asin(math.sin(p1) * math.cos(ad) + math.cos(p1) * math.sin(ad) * math.cos(bearing_rad))
    l2 = l1 + math.atan2(
        math.sin(bearing_rad) * math.sin(ad) * math.cos(p1),
        math.cos(ad) - math.sin(p1) * math.sin(p2),
    )
    return math.degrees(p2), math.degrees(l2)


def build_fresnel_shell_polygons(rings):
    polys = []
    sides = len(rings[0])
    for i in range(len(rings) - 1):
        r1 = rings[i]
        r2 = rings[i + 1]
        for k in range(sides):
            kn = (k + 1) % sides
            p1, p2, p3, p4 = r1[k], r2[k], r2[kn], r1[kn]
            polys.append(
                f"      <Polygon><altitudeMode>absolute</altitudeMode>"
                f"<outerBoundaryIs><LinearRing><coordinates>"
                f"{p1} {p2} {p3} {p4} {p1}"
                f"</coordinates></LinearRing></outerBoundaryIs></Polygon>"
            )
    return "\n".join(polys)


def build_3d_kml(tx, rx, tx_ground_m, tx_top_m, rx_ground_m, rx_top_m,
                 freq_mhz, k_factor=4.0 / 3.0, clearance=0.6, steps=200,
                 refl_m=None, refl_label="", doc_name="SPLAT 3D Profile"):
    total_dist = haversine_dist_m(tx["lat"], tx["lon"], rx["lat"], rx["lon"])
    wavelength = C_MPS / (freq_mhz * 1e6)
    r_eff = R_EARTH * k_factor

    los_coords, f_bot_coords, f_left_coords, f_right_coords = [], [], [], []
    shell_rings = []
    shell_step = max(1, steps // 40)
    sides = 8

    for i in range(steps + 1):
        f = i / steps
        lat, lon = interpolate_gc(tx["lat"], tx["lon"], rx["lat"], rx["lon"], f)
        d1 = f * total_dist
        d2 = total_dist - d1

        curv_drop = (d1 * d2) / (2.0 * r_eff)
        los_alt = tx_top_m + (rx_top_m - tx_top_m) * f - curv_drop
        r_f = clearance * math.sqrt((wavelength * d1 * d2) / total_dist) if total_dist > 0 else 0.0

        if i < steps:
            lat_n, lon_n = interpolate_gc(tx["lat"], tx["lon"], rx["lat"], rx["lon"], (i + 1) / steps)
            brg = initial_bearing_rad(lat, lon, lat_n, lon_n)
        else:
            lat_p, lon_p = interpolate_gc(tx["lat"], tx["lon"], rx["lat"], rx["lon"], (i - 1) / steps)
            brg = initial_bearing_rad(lat_p, lon_p, lat, lon)

        l_lat, l_lon = offset_point(lat, lon, brg - math.pi / 2.0, r_f)
        r_lat, r_lon = offset_point(lat, lon, brg + math.pi / 2.0, r_f)

        los_coords.append(f"        {lon:.9f},{lat:.9f},{los_alt:.3f}")
        f_bot_coords.append(f"        {lon:.9f},{lat:.9f},{los_alt - r_f:.3f}")
        f_left_coords.append(f"        {l_lon:.9f},{l_lat:.9f},{los_alt:.3f}")
        f_right_coords.append(f"        {r_lon:.9f},{r_lat:.9f},{los_alt:.3f}")

        if i % shell_step == 0 or i == steps:
            ring = []
            for k in range(sides):
                ang = (2.0 * math.pi * k) / sides
                lat_off = r_f * math.cos(ang)
                alt_off = r_f * math.sin(ang)
                if abs(lat_off) > 0.01:
                    s_lat, s_lon = offset_point(lat, lon, brg + math.pi / 2.0, lat_off)
                else:
                    s_lat, s_lon = lat, lon
                ring.append(f"{s_lon:.7f},{s_lat:.7f},{los_alt + alt_off:.2f}")
            shell_rings.append(ring)

    refl_placemark = ""
    if refl_m is not None and total_dist > 0:
        f_refl = max(0.0, min(1.0, refl_m / total_dist))
        r_lat, r_lon = interpolate_gc(tx["lat"], tx["lon"], rx["lat"], rx["lon"], f_refl)
        refl_placemark = f"""
  <Placemark>
    <name>Reflection Point</name>
    <description><![CDATA[Reflection point: {escape(refl_label)}]]></description>
    <Point>
      <altitudeMode>clampToGround</altitudeMode>
      <coordinates>{r_lon:.6f},{r_lat:.6f},0</coordinates>
    </Point>
  </Placemark>"""

    tx_name = escape(tx["name"])
    rx_name = escape(rx["name"])
    safe_doc = escape(doc_name)
    pct_label = f"{int(round(clearance * 100))}% F1" if clearance != 1.0 else "1st Fresnel"
    shell_polys = build_fresnel_shell_polygons(shell_rings)

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document>
  <name>{safe_doc}</name>
  <open>1</open>
  <Style id="linestyleTX"><LineStyle><color>ff000000</color><width>4</width></LineStyle></Style>
  <Style id="linestyleRX"><LineStyle><color>ff000000</color><width>4</width></LineStyle></Style>
  <Style id="linestyleLOSseg"><LineStyle><color>ff0000ff</color><width>5</width></LineStyle></Style>
  <Style id="linestyleFres"><LineStyle><color>ffff0000</color><width>4</width></LineStyle></Style>
  <Style id="polyFresShell"><PolyStyle><color>4cff901e</color><outline>0</outline></PolyStyle></Style>

  <Placemark>
    <name>{tx_name}</name>
    <description><![CDATA[{tx["desc"]}]]></description>
    <Point>
      <altitudeMode>absolute</altitudeMode>
      <coordinates>{tx["lon"]:.6f},{tx["lat"]:.6f},{tx_top_m:.3f}</coordinates>
    </Point>
  </Placemark>

  <Placemark>
    <name>{tx_name} Tower</name>
    <styleUrl>#linestyleTX</styleUrl>
    <LineString>
      <extrude>0</extrude>
      <tessellate>0</tessellate>
      <altitudeMode>absolute</altitudeMode>
      <coordinates>
        {tx["lon"]:.6f},{tx["lat"]:.6f},{tx_ground_m:.3f} {tx["lon"]:.6f},{tx["lat"]:.6f},{tx_top_m:.3f}
      </coordinates>
    </LineString>
  </Placemark>

  <Placemark>
    <name>Line of Sight - segments</name>
    <styleUrl>#linestyleLOSseg</styleUrl>
    <LineString>
      <extrude>0</extrude>
      <tessellate>0</tessellate>
      <altitudeMode>absolute</altitudeMode>
      <coordinates>
{chr(10).join(los_coords)}
      </coordinates>
    </LineString>
  </Placemark>

  <Placemark>
    <name>Fresnel ({pct_label} @ {freq_mhz:g} MHz)</name>
    <styleUrl>#linestyleFres</styleUrl>
    <LineString>
      <extrude>0</extrude>
      <tessellate>0</tessellate>
      <altitudeMode>absolute</altitudeMode>
      <coordinates>
{chr(10).join(f_bot_coords)}
      </coordinates>
    </LineString>
  </Placemark>

  <Placemark>
    <name>Fresnel - Left</name>
    <styleUrl>#linestyleFres</styleUrl>
    <LineString>
      <extrude>0</extrude>
      <tessellate>0</tessellate>
      <altitudeMode>absolute</altitudeMode>
      <coordinates>
{chr(10).join(f_left_coords)}
      </coordinates>
    </LineString>
  </Placemark>

  <Placemark>
    <name>Fresnel - Right</name>
    <styleUrl>#linestyleFres</styleUrl>
    <LineString>
      <extrude>0</extrude>
      <tessellate>0</tessellate>
      <altitudeMode>absolute</altitudeMode>
      <coordinates>
{chr(10).join(f_right_coords)}
      </coordinates>
    </LineString>
  </Placemark>

  <Placemark>
    <name>Fresnel Zone Shell</name>
    <styleUrl>#polyFresShell</styleUrl>
    <MultiGeometry>
{shell_polys}
    </MultiGeometry>
  </Placemark>{refl_placemark}

  <Placemark>
    <name>{rx_name}</name>
    <description><![CDATA[{rx["desc"]}]]></description>
    <Point>
      <altitudeMode>absolute</altitudeMode>
      <coordinates>{rx["lon"]:.6f},{rx["lat"]:.6f},{rx_top_m:.3f}</coordinates>
    </Point>
  </Placemark>

  <Placemark>
    <name>{rx_name} Tower</name>
    <styleUrl>#linestyleRX</styleUrl>
    <LineString>
      <extrude>0</extrude>
      <tessellate>0</tessellate>
      <altitudeMode>absolute</altitudeMode>
      <coordinates>
        {rx["lon"]:.6f},{rx["lat"]:.6f},{rx_ground_m:.3f} {rx["lon"]:.6f},{rx["lat"]:.6f},{rx_top_m:.3f}
      </coordinates>
    </LineString>
  </Placemark>
</Document>
</kml>
"""


def main():
    ap = argparse.ArgumentParser(description="Fix SPLAT! KML and add 3D LOS + Fresnel zone.")
    ap.add_argument("kml", help="Input SPLAT! KML file (e.g., TX-to-RX.kml)")
    ap.add_argument("--tx-name", help="Override TX placemark name")
    ap.add_argument("--rx-name", help="Override RX placemark name")
    ap.add_argument("--tx-ground", type=float, default=0.0, help="TX ground elevation AMSL (default 0)")
    ap.add_argument("--tx-agl", type=float, help="TX antenna height AGL (defaults to KML Point altitude)")
    ap.add_argument("--rx-ground", type=float, default=0.0, help="RX ground elevation AMSL (default 0)")
    ap.add_argument("--rx-agl", type=float, help="RX antenna height AGL (defaults to KML Point altitude)")
    ap.add_argument("--units", choices=["meters", "feet"], default="meters",
                    help="Units for --tx-*/--rx-* heights (and mi/km for --refl-point)")
    ap.add_argument("--refl-point", type=float, default=None,
                    help="Reflection point distance from TX (miles if --units feet, km if --units meters)")
    ap.add_argument("-f", "--freq", type=float, default=915.0, help="Frequency in MHz (default 915)")
    ap.add_argument("-k", "--k-factor", type=float, default=4.0 / 3.0, help="Earth radius multiplier (default 1.333)")
    ap.add_argument("-fz", "--fresnel-pct", type=float, default=60.0, help="Fresnel clearance %% (default 60)")
    ap.add_argument("-n", "--steps", type=int, default=200, help="Number of segments (default 200)")
    ap.add_argument("-o", "--output", default="-", help="Output KML file, or '-' for stdout (default)")
    args = ap.parse_args()

    tx, rx = parse_splat_kml(args.kml)

    if args.tx_name:
        tx["name"] = args.tx_name
    if args.rx_name:
        rx["name"] = args.rx_name

    scale = FT_TO_M if args.units == "feet" else 1.0
    tx_g = args.tx_ground * scale
    rx_g = args.rx_ground * scale
    tx_agl = (args.tx_agl * scale) if args.tx_agl is not None else tx["alt"]
    rx_agl = (args.rx_agl * scale) if args.rx_agl is not None else rx["alt"]

    refl_m = None
    refl_label = ""
    if args.refl_point is not None:
        if args.units == "feet":
            refl_m = args.refl_point * MI_TO_M
            refl_label = f"{args.refl_point:.2f} mi from TX"
        else:
            refl_m = args.refl_point * 1000.0
            refl_label = f"{args.refl_point:.2f} km from TX"

    out_kml = build_3d_kml(
        tx, rx,
        tx_ground_m=tx_g,
        tx_top_m=tx_g + tx_agl,
        rx_ground_m=rx_g,
        rx_top_m=rx_g + rx_agl,
        freq_mhz=args.freq,
        k_factor=args.k_factor,
        clearance=args.fresnel_pct / 100.0,
        steps=args.steps,
        refl_m=refl_m,
        refl_label=refl_label,
        doc_name=os.path.basename(args.output if args.output != "-" else args.kml),
    )

    if args.output == "-":
        sys.stdout.write(out_kml)
    else:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(out_kml)


if __name__ == "__main__":
    main()

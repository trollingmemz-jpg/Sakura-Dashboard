import csv, math, os, shutil, struct
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def extract_photo_meta(path):
    try:
        data = path.read_bytes()[:131072]
        xmp_txt = data.decode("utf-8", errors="ignore")
        fy, gy = 0.0, 0.0
        for tag, key in (("FlightYawDegree", "fy"), ("GimbalYawDegree", "gy")):
            idx = xmp_txt.find(tag)
            if idx != -1:
                num = "".join(c for c in xmp_txt[idx:idx+45].split("=")[-1][:12] if c in "0123456789.-+")
                try:
                    if key == "fy": fy = float(num)
                    else: gy = float(num)
                except Exception: pass
        pos = data.find(b"Exif\x00\x00")
        if pos == -1: return None
        tiff = data[pos + 6:]
        endian = "<" if tiff[:2] == b"II" else ">"
        ifd0 = struct.unpack(endian + "I", tiff[4:8])[0]
        def read_ifd(off):
            tags = {}
            if off + 2 > len(tiff): return tags
            cnt = struct.unpack(endian + "H", tiff[off:off+2])[0]
            for i in range(cnt):
                e = off + 2 + i * 12
                if e + 12 > len(tiff): break
                tag, typ, num, val_off = struct.unpack(endian + "HHII", tiff[e:e+12])
                sz = {1:1, 2:1, 3:2, 4:4, 5:8, 7:1, 9:4, 10:8}.get(typ, 1) * num
                raw = tiff[e+8:e+12] if sz <= 4 else tiff[val_off:val_off+sz]
                if typ == 2: tags[tag] = raw.rstrip(b"\x00").decode("ascii", errors="ignore")
                elif typ == 5 and len(raw) >= 8 * num:
                    tags[tag] = [struct.unpack(endian + "II", raw[k*8:k*8+8]) for k in range(num)]
                elif typ in (1, 3, 4): tags[tag] = val_off
            return tags
        t0 = read_ifd(ifd0)
        gps_off = t0.get(0x8825)
        if not isinstance(gps_off, int): return None
        gps = read_ifd(gps_off)
        if 2 not in gps or 4 not in gps: return None
        lat = sum(n / d for n, d in gps[2] if d)
        if str(gps.get(1, "N")).startswith("S"): lat = -lat
        lon = sum(n / d for n, d in gps[4] if d)
        if str(gps.get(3, "E")).startswith("W"): lon = -lon
        alt = (gps[6][0][0] / gps[6][0][1]) if (6 in gps and gps[6][0][1]) else 0.0
        if gps.get(5, 0) == 1: alt = -alt
        ts = 0.0
        dt_str = str(t0.get(306, "")).strip()
        try: ts = datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S").timestamp()
        except Exception: pass
        return {"FileName": path.name, "GPSLatitude": f"{lat:.7f}", "GPSLongitude": f"{lon:.7f}", "GPSAltitude": f"{alt:.1f}", "FlightYawDegree": f"{fy:.1f}", "GimbalYawDegree": f"{gy or fy:.1f}", "FOV": "73.7", "_lat": lat, "_lon": lon, "_ts": ts}
    except Exception:
        return None

def sync_and_cluster(store_dir, media_roots, radius_m=250.0, max_gap_s=1800.0):
    media_dir = store_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    records, seen = [], set()
    for base in media_roots:
        if not base.exists(): continue
        for rd, dirs, files in os.walk(base, onerror=lambda _: None):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("System Volume Information", "tiles", "THM")]
            for fn in sorted(files):
                low, fp = fn.lower(), Path(rd) / fn
                if low.endswith(".csv"):
                    try: shutil.copy2(fp, store_dir / fn)
                    except Exception: pass
                elif low.endswith((".jpg", ".jpeg")) and fn.upper() not in seen:
                    seen.add(fn.upper())
                    dst = media_dir / fn
                    if not dst.exists():
                        try: shutil.copy2(fp, dst)
                        except Exception: pass
                    meta = extract_photo_meta(fp)
                    if meta: records.append(meta)
    records.sort(key=lambda r: (r["_ts"] or 0.0, r["FileName"]))
    clusters = []
    for rec in records:
        placed = False
        for cl in clusters:
            last = cl[-1]
            if haversine_m(last["_lat"], last["_lon"], rec["_lat"], rec["_lon"]) <= radius_m and (rec["_ts"] == 0 or last["_ts"] == 0 or abs(rec["_ts"] - last["_ts"]) <= max_gap_s):
                cl.append(rec); placed = True; break
        if not placed: clusters.append([rec])
    for old in store_dir.glob("session_*.csv"):
        try: old.unlink()
        except Exception: pass
    cols = ["FileName", "GPSLatitude", "GPSLongitude", "GPSAltitude", "FlightYawDegree", "GimbalYawDegree", "FOV"]
    for i, cl in enumerate(clusters, 1):
        clat = sum(x["_lat"] for x in cl) / len(cl); clon = sum(x["_lon"] for x in cl) / len(cl)
        out = store_dir / f"session_{i:02d}_{clat:.4f}_{clon:.4f}_{len(cl)}pics.csv"
        with out.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(cl)
    return len(records), len(clusters)

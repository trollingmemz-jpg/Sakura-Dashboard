import csv, math, os, re, shutil, subprocess, threading, time
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSlider, QComboBox, QCheckBox
from inline_panel import InlinePanel
from drone_map import FlightRadar
from drone_sync import sync_and_cluster

def parse_dms(val):
    if not val: return None
    s = str(val).strip().strip('"')
    m = re.match(r"([+-]?\d+(?:\.\d+)?)\s*deg\s*(\d+(?:\.\d+)?)'\s*(\d+(?:\.\d+)?)\"?\s*([NSEW])?", s, re.I)
    if not m:
        try: return float(s)
        except ValueError: return None
    deg, mins, secs, hemi = float(m.group(1)), float(m.group(2)), float(m.group(3)), (m.group(4) or "").upper()
    dec = abs(deg) + mins / 60.0 + secs / 3600.0
    return -dec if (deg < 0 or hemi in ("S", "W")) else dec

def parse_num(val, default=0.0):
    if val is None: return default
    m = re.search(r"[+-]?\d+(?:\.\d+)?", str(val))
    return float(m.group(0)) if m else default

def lerp_angle(a, b, t):
    return a + (((b - a + 180.0) % 360.0) - 180.0) * t

def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))

class DronePage(InlinePanel):
    def __init__(self, owner):
        super().__init__(owner)
        self.setWindowTitle("Mavic Air Flight Deck — Melksham")
        self.owner = owner; self.store = Path.home() / ".config/sakura-drone"; self.store.mkdir(parents=True, exist_ok=True)
        self.logs, self.log_files, self.points, self.playing, self.pos_f, self.last_hw, self._hw_busy = {}, {}, [], False, 0.0, 0.0, False
        self.media_index = {}; self._last_photo = ""; self._photo_cache = {}; self._sync_done = None
        root = QVBoxLayout(self); self.status = QLabel("Ready"); root.addWidget(self.status)
        act = QHBoxLayout()
        for lbl, fn in [("Import CSV...", self.import_csv), ("Mount & Sync Mavic Air", self.mount_and_sync), ("Safely Unmount", self.unmount_drone), ("Play / Pause", self.toggle_play), ("Stop RGB Telemetry", self.stop_rgb)]:
            b = QPushButton(lbl); b.clicked.connect(fn); act.addWidget(b)
        root.addLayout(act)
        r2 = QHBoxLayout(); r2.addWidget(QLabel("Flight Log:"))
        self.log_box = QComboBox(); self.log_box.currentTextChanged.connect(self.select_log); r2.addWidget(self.log_box, 1)
        self.rgb_live = QCheckBox("Drive Desk RGB (RAM=Alt/Speed, Mouse=Bat, KB=Heading/FOV)"); self.rgb_live.setChecked(True); r2.addWidget(self.rgb_live); root.addLayout(r2)
        mid = QHBoxLayout()
        self.radar = FlightRadar(self); mid.addWidget(self.radar, 3)
        pbox = QVBoxLayout()
        self.photo_lbl = QLabel("Capture Preview\n(Mount Mavic Air for photos)"); self.photo_lbl.setAlignment(Qt.AlignCenter); self.photo_lbl.setMinimumSize(260, 190); self.photo_lbl.setMaximumWidth(320)
        self.photo_lbl.setStyleSheet("background:#160e20;border:1px solid #5c3a66;border-radius:10px;color:#c89ec2;padding:6px")
        self.photo_cap = QLabel("No photo at waypoint"); self.photo_cap.setAlignment(Qt.AlignCenter); self.photo_cap.setStyleSheet("color:#d6b4d2;font-size:11px")
        pbox.addWidget(self.photo_lbl, 1); pbox.addWidget(self.photo_cap); mid.addLayout(pbox, 1)
        root.addLayout(mid, 1)
        sc = QHBoxLayout(); self.slider = QSlider(Qt.Horizontal); self.slider.setRange(0, 1000); self.slider.valueChanged.connect(self.on_slider); sc.addWidget(self.slider, 1)
        self.readout = QLabel("Alt: - | Bat: - | Yaw: -"); sc.addWidget(self.readout); root.addLayout(sc)
        self.play_timer = QTimer(self); self.play_timer.timeout.connect(self.step_playback); self.play_timer.start(33)
        self.index_media(); self.reload_logs()
    def done(self, result):
        if getattr(self, "play_timer", None): self.play_timer.stop()
        super().done(result)
    def index_media(self):
        self.media_index.clear()
        roots = [self.store]
        um = Path("/run/media") / Path.home().name
        if um.exists(): roots.append(um)
        for base in roots:
            for rd, dirs, files in os.walk(base, onerror=lambda _: None):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("System Volume Information", "tiles", "THM")]
                for fn in files:
                    if fn.lower().endswith((".jpg", ".jpeg", ".png")):
                        self.media_index[fn.upper()] = Path(rd) / fn
    def import_csv(self):
        from PySide6.QtWidgets import QFileDialog
        fn, _ = QFileDialog.getOpenFileName(self, "Import Airdata or DJI Flight CSV", str(Path.home() / "Downloads"), "CSV Files (*.csv)")
        if not fn: return
        src = Path(fn); shutil.copy2(src, self.store / src.name)
        self.reload_logs(); self.log_box.setCurrentText(src.name); self.select_log(src.name)
        self.status.setText("Imported " + src.name)
    def mount_and_sync(self):
        for dev in ("/dev/sdb1", "/dev/sdb", "/dev/sdc1", "/dev/sdc"):
            if Path(dev).exists():
                try: subprocess.run(["udisksctl", "mount", "-b", dev], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4)
                except Exception: pass
        self.status.setText("Scanning Mavic Air photos & clustering flight sessions...")
        def work():
            roots = [self.store]
            um = Path("/run/media") / Path.home().name
            if um.exists(): roots.append(um)
            n_pics, n_sess = sync_and_cluster(self.store, roots)
            self._sync_done = (n_pics, n_sess)
        threading.Thread(target=work, daemon=True).start()

    def _after_sync(self, n_pics, n_sess):
        self.index_media(); self.reload_logs()
        self.status.setText(f"Grouped {n_pics} geotagged photo(s) into {n_sess} flight session(s)!")
    def unmount_drone(self):
        for dev in ("/dev/sdb1", "/dev/sdb", "/dev/sdc1", "/dev/sdc"):
            if Path(dev).exists():
                try: subprocess.run(["udisksctl", "unmount", "-b", dev], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4)
                except Exception: pass
        self.status.setText("Mavic Air unmounted - safe to power off.")
    def parse_csv_file(self, f):
        if f.name in self.logs: return self.logs[f.name]
        pts = []
        try:
            b = f.read_bytes()
            raw = b.decode("utf-16" if b.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig", errors="replace").replace("\x00", "")
            rows = list(csv.DictReader(raw.splitlines())); n = max(1, len(rows))
            is_airdata = any("latitude" in k.lower() for k in (rows[0].keys() if rows else []))
            if not is_airdata: rows = sorted(rows, key=lambda x: x.get("FileName", ""))
            for idx, r in enumerate(rows):
                rk = {k.strip().lower(): v for k, v in r.items() if k}
                lat, lon = parse_dms(rk.get("gpslatitude") or rk.get("latitude")), parse_dms(rk.get("gpslongitude") or rk.get("longitude"))
                if lat is None or lon is None or (abs(lat) < 0.01 and abs(lon) < 0.01): continue
                alt = parse_num(rk.get("gpsaltitude") or rk.get("height_above_takeoff(m)") or rk.get("height_above_takeoff(feet)") or rk.get("altitude(m)"), 0.0)
                fy = parse_num(rk.get("flightyawdegree") or rk.get("compass_heading(degrees)"), 0.0)
                gy = parse_num(rk.get("gimbalyawdegree") or rk.get("gimbal_heading(degrees)"), fy)
                fv = parse_num(rk.get("fov"), 73.7)
                bt = parse_num(rk.get("battery") or rk.get("battery_percent") or rk.get("battery_level"), max(12.0, 96.0 - (idx / n) * 68.0))
                spd = parse_num(rk.get("speed(m/s)") or rk.get("speed(mph)"), -1.0)
                t_ms = parse_num(rk.get("time(millisecond)"), idx * 1000.0)
                if spd < 0 and pts:
                    dt = max(0.2, (t_ms - pts[-1]["t_ms"]) / 1000.0)
                    spd = min(20.0, haversine_m(pts[-1]["lat"], pts[-1]["lon"], lat, lon) / dt)
                vspd = (alt - pts[-1]["alt"]) / max(0.2, (t_ms - pts[-1]["t_ms"]) / 1000.0) if pts else 0.0
                t_lbl = rk.get("filename") or (f"T+{t_ms/1000:.1f}s" if is_airdata else f"WP {idx+1}")
                pts.append({"file": t_lbl, "lat": lat, "lon": lon, "alt": alt, "flight_yaw": fy, "gimbal_yaw": gy, "fov": fv, "battery": bt, "speed": max(0.0, spd), "vspeed": vspd, "t_ms": t_ms})
        except Exception: pass
        self.logs[f.name] = pts; return pts
    def reload_logs(self):
        self.logs.clear()
        self.log_files = {f.name: f for f in sorted(self.store.glob("*.csv")) if f.name != "video_gps.csv"}
        self.log_box.blockSignals(True); self.log_box.clear(); self.log_box.addItems(list(self.log_files.keys())); self.log_box.blockSignals(False)
        if self.log_files:
            sess = sorted(k for k in self.log_files if k.startswith("session_")); pref = sess[0] if sess else ("gps_full.csv" if "gps_full.csv" in self.log_files else next(iter(self.log_files)))
            self.log_box.setCurrentText(pref); self.select_log(pref)
    def select_log(self, name):
        f = self.log_files.get(name); self.points = self.parse_csv_file(f) if f else []
        self._max_alt = max((p["alt"] for p in self.points), default=180.0) or 180.0
        self.pos_f = 0.0; self.slider.blockSignals(True); self.slider.setValue(0); self.slider.blockSignals(False); self.render_at(0.0)
    def toggle_play(self): self.playing = not self.playing
    def step_playback(self):
        if self._sync_done is not None:
            res, self._sync_done = self._sync_done, None
            self._after_sync(*res)
        if not self.playing or len(self.points) < 2: return
        self.pos_f = (self.pos_f + 0.03) % (len(self.points) - 1)
        self.slider.blockSignals(True); self.slider.setValue(int(round(self.pos_f / (len(self.points) - 1) * 1000))); self.slider.blockSignals(False)
        self.render_at(self.pos_f)
    def on_slider(self, val):
        if self.points: self.pos_f = (val / 1000.0) * max(0, len(self.points) - 1); self.render_at(self.pos_f)
    def stop_rgb(self):
        self.rgb_live.setChecked(False); self.owner._api_manual_color = None; self.owner._api_manual_devices = None; self.status.setText("Handed RGB back to Sakura.")
    def update_photo(self, fname):
        key = str(fname).strip().upper()
        if key == self._last_photo: return
        self._last_photo = key; path = self.media_index.get(key)
        if path and path.exists():
            pm = self._photo_cache.get(key)
            if pm is None:
                pm = QPixmap(str(path))
                if not pm.isNull(): self._photo_cache[key] = pm
            if pm and not pm.isNull():
                self.photo_lbl.setPixmap(pm.scaled(self.photo_lbl.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.photo_cap.setText("Captured: " + path.name); return
        self.photo_lbl.setPixmap(QPixmap()); self.photo_lbl.setText(fname + "\n(Mount Mavic Air for photo)"); self.photo_cap.setText(fname)
    def render_at(self, pos_f):
        if not self.points: return
        i0 = max(0, min(int(math.floor(pos_f)), len(self.points) - 1)); i1 = min(i0 + 1, len(self.points) - 1); t = max(0.0, min(1.0, pos_f - i0))
        a, b = self.points[i0], self.points[i1]
        cur = {"file": a["file"], "lat": a["lat"] + (b["lat"] - a["lat"]) * t, "lon": a["lon"] + (b["lon"] - a["lon"]) * t, "alt": a["alt"] + (b["alt"] - a["alt"]) * t, "flight_yaw": lerp_angle(a["flight_yaw"], b["flight_yaw"], t), "gimbal_yaw": lerp_angle(a["gimbal_yaw"], b["gimbal_yaw"], t), "fov": a["fov"] + (b["fov"] - a["fov"]) * t, "battery": a["battery"] + (b["battery"] - a["battery"]) * t, "speed": a["speed"] + (b["speed"] - a["speed"]) * t, "vspeed": a["vspeed"] + (b["vspeed"] - a["vspeed"]) * t}
        max_alt = getattr(self, "_max_alt", 180.0)
        self.radar.set_data(self.points, cur, self.owner.accent); self.update_photo(cur["file"])
        self.readout.setText(f"{cur['file']} | Alt: {cur['alt']:.1f}m | Spd: {cur['speed']:.1f}m/s | Bat: {cur['battery']:.0f}% | Yaw: {cur['flight_yaw']:+.0f}°")
        if self.rgb_live.isChecked() and not self._hw_busy and time.monotonic() - self.last_hw >= 0.08:
            self.last_hw = time.monotonic(); self._hw_busy = True
            threading.Thread(target=self._push_hw_bg, args=(cur, max_alt), daemon=True).start()
    def _push_hw_bg(self, pt, max_alt):
        try: self.push_hw(pt, max_alt)
        finally: self._hw_busy = False
    def push_hw(self, pt, max_alt):
        ef = getattr(self.owner, "sakura_effects", None)
        if ef is None or ef.engine is None: return
        if any(ef.device_map.get(k) is None for k in ("keyboard", "ram1", "ram2", "mouse")):
            try: ef._discover_devices()
            except Exception: pass
        self.owner._api_manual_color = (255, 110, 210); sc, now = ef.safety.max_brightness, time.monotonic()
        exact_lit = max(0.0, min(10.0, (pt["alt"] / max(30.0, max_alt)) * 10.0)); peak_z = min(9, int(exact_lit))
        v_dir = 1.0 if pt["vspeed"] > 0.3 else (-1.0 if pt["vspeed"] < -0.3 else 0.0)
        wave1 = (now * (3.0 + abs(pt["vspeed"])) * (v_dir or 1.0)) % 10.0; ram1_cols = []
        for z in range(10):
            if z == peak_z and exact_lit > 0.3: ram1_cols.append((int(255 * sc), int(235 * sc), int(255 * sc)))
            elif z < exact_lit:
                frac = min(1.0, exact_lit - z); pulse = 0.75 + 0.25 * math.cos((z - wave1) * 0.9) if v_dir != 0 else 0.9
                c = QColor.fromHsvF(max(0.0, 0.52 * (1.0 - z / 9.0)), 0.9, min(1.0, frac * pulse))
                ram1_cols.append((int(c.red() * sc), int(c.green() * sc), int(c.blue() * sc)))
            else: ram1_cols.append((int(10 * sc), int(6 * sc), int(18 * sc)))
        spd_norm = min(1.0, pt["speed"] / 14.0); wave2 = (now * (2.0 + spd_norm * 10.0)) % 10.0; ram2_cols = []
        for z in range(10):
            if z < exact_lit:
                frac = min(1.0, exact_lit - z); pulse = 0.70 + 0.30 * math.sin((z - wave2) * 1.1)
                c = QColor.fromHsvF(max(0.0, (0.52 - 0.35 * spd_norm) * (1.0 - z / 9.0)), 0.92, min(1.0, frac * pulse))
                ram2_cols.append((int(c.red() * sc), int(c.green() * sc), int(c.blue() * sc)))
            else: ram2_cols.append((int(10 * sc), int(6 * sc), int(18 * sc)))
        for rk, cols in (("ram1", ram1_cols), ("ram2", ram2_cols)):
            dev = ef.device_map.get(rk)
            if dev is not None:
                try: ef.engine.ram_zones(dev, cols); ef.safety.note_write(rk, now)
                except Exception: pass
        bat_r = max(0.0, min(1.0, pt["battery"] / 100.0))
        val = (0.45 + 0.55 * (0.5 + 0.5 * math.sin(now * 8.0))) if bat_r < 0.25 else 0.95
        bc = QColor.fromHsvF(0.33 * bat_r, 0.95, val); md = ef.device_map.get("mouse")
        if md is not None:
            try: ef.engine.write_mouse(md, (int(bc.red() * sc), int(bc.green() * sc), int(bc.blue() * sc))); ef.safety.note_write("mouse", now)
            except Exception: pass
        f_idx = ((pt["flight_yaw"] + 180.0) % 360.0) / 360.0 * 9.0; g_idx = ((pt["gimbal_yaw"] + 180.0) % 360.0) / 360.0 * 9.0; fov_half = max(0.9, (pt["fov"] / 360.0) * 5.0); kb_cols = []
        for z in range(10):
            g_w = math.exp(-0.5 * ((z - g_idx) / (fov_half * 0.65)) ** 2); f_w = math.exp(-0.5 * ((z - f_idx) / 0.75) ** 2)
            kb_cols.append((min(255, int((14 + 241 * g_w + 40 * f_w) * sc)), min(255, int((10 + 85 * g_w + 180 * f_w) * sc)), min(255, int((26 + 190 * g_w + 229 * f_w) * sc))))
        kd = ef.device_map.get("keyboard")
        if kd is not None:
            try: ef.engine.keyboard_zones(kd, kb_cols); ef.safety.note_write("keyboard", now)
            except Exception: pass

import math, os, subprocess, threading
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QPainter, QColor, QPen, QPolygonF, QPixmap
from PySide6.QtWidgets import QWidget

TILE_DIR = Path.home() / ".config/sakura-drone/tiles"
TILE_DIR.mkdir(parents=True, exist_ok=True)

def load_stadia_key():
    key = os.environ.get("STADIA_API_KEY", "").strip()
    if key:
        return key
    bashrc = Path.home() / ".bashrc"
    if bashrc.exists():
        for line in bashrc.read_text(errors="ignore").splitlines():
            if "STADIA_API_KEY" in line and "=" in line:
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""

def latlon_to_tile(lat, lon, z):
    lat_r = math.radians(max(-85.0511, min(85.0511, lat)))
    n = 2.0 ** z
    return (lon + 180.0) / 360.0 * n, (1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n

class FlightRadar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.points, self.cur, self.accent = [], None, QColor("#f478d7")
        self.tiles, self.fetching = {}, set()
        self.api_key = load_stadia_key()
        self._cache_key = None
        self._cached_poly = QPolygonF()
        self.setMinimumHeight(260)

    def set_data(self, points, cur, accent):
        if points is not self.points:
            self.points = points
            self._cache_key = None
        self.cur = cur
        self.accent = QColor(accent)
        self.update()

    def get_tile(self, z, tx, ty):
        n = 1 << z; tx = tx % n
        if ty < 0 or ty >= n: return None
        key = (z, tx, ty)
        if key in self.tiles: return self.tiles[key]
        path = TILE_DIR / f"stadia_{z}_{tx}_{ty}.png"
        if path.exists() and path.stat().st_size > 200:
            pm = QPixmap(str(path))
            if not pm.isNull():
                self.tiles[key] = pm
                return pm
        if key not in self.fetching:
            self.fetching.add(key)
            api_key = self.api_key
            def work():
                try:
                    if api_key:
                        url = "/".join(["https:/", "tiles.stadiamaps.com", "tiles", "alidade_smooth_dark", str(z), str(tx), f"{ty}@2x.png"]) + f"?api_key={api_key}"
                    else:
                        url = "/".join(["https:/", "tile.openstreetmap.org", str(z), str(tx), f"{ty}.png"])
                    subprocess.run(["curl", "-sSL", "--max-time", "6", "-A", "SakuraDashboard/1.0", url, "-o", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
                except Exception: pass
                finally: self.fetching.discard(key)
            threading.Thread(target=work, daemon=True).start()
        return None
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(6, 6, -6, -6)
        p.setClipRect(r)
        p.setBrush(QColor("#160e20"))
        p.setPen(QPen(QColor("#5c3a66"), 1))
        p.drawRoundedRect(r, 10, 10)
        if not self.points or self.cur is None:
            p.setPen(QColor("#c89ec2"))
            p.drawText(r, Qt.AlignCenter, "No GPS telemetry loaded yet")
            return

        if self._cache_key is None or self._cache_key[0] != (r.width(), r.height()):
            lats = [pt["lat"] for pt in self.points]
            lons = [pt["lon"] for pt in self.points]
            min_lat, max_lat, min_lon, max_lon = min(lats), max(lats), min(lons), max(lons)
            mid_lat, mid_lon, zoom = (min_lat + max_lat) / 2.0, (min_lon + max_lon) / 2.0, 15
            for z in range(17, 12, -1):
                x0, y0 = latlon_to_tile(max_lat, min_lon, z)
                x1, y1 = latlon_to_tile(min_lat, max_lon, z)
                if (x1 - x0) * 256 < r.width() * 0.72 and (y1 - y0) * 256 < r.height() * 0.72:
                    zoom = z; break
            cx_t, cy_t = latlon_to_tile(mid_lat, mid_lon, zoom)
            cx, cy = r.center().x(), r.center().y()
            step = max(1, len(self.points) // 400)
            self._cached_poly = QPolygonF([
                QPointF(cx + (latlon_to_tile(pt["lat"], pt["lon"], zoom)[0] - cx_t) * 256.0,
                        cy + (latlon_to_tile(pt["lat"], pt["lon"], zoom)[1] - cy_t) * 256.0)
                for pt in self.points[::step]
            ])
            self._cache_key = ((r.width(), r.height()), zoom, cx_t, cy_t, cx, cy)

        _, zoom, cx_t, cy_t, cx, cy = self._cache_key
        for tx in range(int(math.floor(cx_t - r.width() / 512.0)) - 1, int(math.ceil(cx_t + r.width() / 512.0)) + 2):
            for ty in range(int(math.floor(cy_t - r.height() / 512.0)) - 1, int(math.ceil(cy_t + r.height() / 512.0)) + 2):
                pm = self.get_tile(zoom, tx, ty)
                if pm:
                    p.drawPixmap(QRectF(cx + (tx - cx_t) * 256.0, cy + (ty - cy_t) * 256.0, 256.0, 256.0), pm, QRectF(0, 0, pm.width(), pm.height()))

        if not self.api_key:
            p.fillRect(r, QColor(20, 10, 32, 130))

        p.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 220), 2.5))
        p.drawPolyline(self._cached_poly)

        tx_c, ty_c = latlon_to_tile(self.cur["lat"], self.cur["lon"], zoom)
        pos = QPointF(cx + (tx_c - cx_t) * 256.0, cy + (ty_c - cy_t) * 256.0)
        yr = math.radians(self.cur["gimbal_yaw"] - 90.0)
        fr = math.radians(max(20.0, self.cur["fov"])) / 2.0
        p1 = QPointF(pos.x() + 48.0 * math.cos(yr - fr), pos.y() + 48.0 * math.sin(yr - fr))
        p2 = QPointF(pos.x() + 48.0 * math.cos(yr + fr), pos.y() + 48.0 * math.sin(yr + fr))
        cone = QColor(self.accent); cone.setAlpha(110)
        p.setBrush(cone); p.setPen(QPen(self.accent, 1.5))
        p.drawPolygon(QPolygonF([pos, p1, p2]))
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(pos, 5.0, 5.0)

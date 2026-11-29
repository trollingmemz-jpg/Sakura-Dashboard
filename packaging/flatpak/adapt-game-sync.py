"""Adapt the pinned Game Sync source for the read-only Flatpak."""
import sys
from pathlib import Path

root = Path(sys.argv[1])
app = root / 'app.py'
source = app.read_text()
start = source.index(' def update_app(self):')
end = source.index(' def reference_dir(self):', start)
app.write_text(source[:start] + ''' def update_app(self):
  self.log.setText('Install the latest Sakura beta Flatpak bundle to update Game Sync.')
 def install_vision(self):
  self.vision_status.setText('Vision dependencies are included. Ready to import.')
''' + source[end:])

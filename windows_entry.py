"""Single executable entry for the packaged Dashboard and background Game Sync."""
import sys,os,runpy,traceback
from pathlib import Path
def main():
 root=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Sakura'/'state';root.mkdir(parents=True,exist_ok=True)
 if '--smoke-test' in sys.argv:
  import PySide6,psutil,numpy,soundcard,cv2,PIL,openrgb,hid
  import rgb_sync,windows_native_rgb
  import winrt.windows.foundation,winrt.windows.foundation.collections
  from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager
  from winrt.windows.storage.streams import DataReader
  from winrt.windows.ui.notifications.management import UserNotificationListener
  import windows_mobile,qrcode,cryptography
  from pycaw.pycaw import AudioUtilities
  import source_volume
  from PySide6.QtWidgets import QApplication,QWidget
  from windows_theme import apply_theme
  from inline_panel import InlinePanel,PanelSurface
  from PySide6.QtGui import QColor
  app=QApplication([]);apply_theme(app)
  host=QWidget();panel=InlinePanel(host);panel.resize(200,120);surface=PanelSurface(panel);surface.resize(100,80)
  for widget in (panel,surface):
   if widget.grab().toImage().pixelColor(20,20)!=QColor('#201329'):raise RuntimeError('Sakura panel background smoke test failed')
  from PySide6.QtWebSockets import QWebSocket
  from PySide6.QtNetwork import QNetworkRequest,QSslSocket
  import tempfile,support_panel
  with tempfile.TemporaryDirectory() as folder:
   support_panel.ROOT=Path(folder)
   support_panel.FILE=support_panel.ROOT/'support-preview.json'
   data=support_panel.load()
   assert not data.get('token') and not data.get('auto')
   support_panel.save(data)
   assert support_panel.load()==data
   assert QWebSocket().isValid() is False and QNetworkRequest().url().isEmpty()
   assert QSslSocket.supportsSsl(), "Qt TLS backend is unavailable"
  import bloom,layout_editor,desktop_notifications,live_lyrics,responsive_layout,windows_notifications
  return
 try:
  if '--game-sync' in sys.argv:
   sys.argv.remove('--game-sync')
   base=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))
   sys.path.insert(0,str(base/'game_sync'))
   runpy.run_path(str(base/'game_sync'/'app.py'),run_name='__main__')
  else:
   from PySide6.QtWidgets import QApplication
   from PySide6.QtCore import QLockFile
   # Dashboard creates the QApplication itself.
   import dashboard
 except Exception:
  (root/'crash.log').write_text(traceback.format_exc(),encoding='utf-8')
  import ctypes
  ctypes.windll.user32.MessageBoxW(None,'Sakura encountered an error. See '+str(root/'crash.log'),'Sakura',0x10)
if __name__=='__main__':main()

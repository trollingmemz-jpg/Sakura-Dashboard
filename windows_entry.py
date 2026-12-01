"""Single executable entry for the packaged Dashboard and background Game Sync."""
import sys,os,runpy,traceback
from pathlib import Path
def main():
 root=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Sakura'/'state';root.mkdir(parents=True,exist_ok=True)
 if '--smoke-test' in sys.argv:
  import faulthandler, ctypes
  log_path=Path(os.environ.get('SAKURA_SMOKE_LOG',str(root/'smoke-test.log')))
  # Suppress OS crash dialog boxes only in the CI smoke-test process.
  ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)
  with log_path.open('w',encoding='utf-8',buffering=1) as log:
   def mark(message):
    print(message,file=log,flush=True)
   faulthandler.enable(file=log)
   faulthandler.dump_traceback_later(40,file=log)
   try:
    mark('Dependency imports')
    import PySide6,psutil,numpy,soundcard,cv2,PIL,openrgb,hid
    import rgb_sync,windows_native_rgb
    from cuesdk import CueSdk
    mark('Corsair iCUE SDK DLL import')
    cue_test=CueSdk();del cue_test
    import winrt.windows.foundation,winrt.windows.foundation.collections
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager
    from winrt.windows.storage.streams import DataReader
    from winrt.windows.ui.notifications.management import UserNotificationListener
    import windows_mobile,qrcode,cryptography
    mark('Audio COM dependency import on separate STA thread')
    import threading
    errors=[]
    def check_audio_com():
     try:
      from pycaw.pycaw import AudioUtilities
      import source_volume
     except BaseException:
      errors.append(traceback.format_exc())
    audio_check=threading.Thread(target=check_audio_com,daemon=True)
    audio_check.start();audio_check.join(15)
    if audio_check.is_alive():raise RuntimeError('Audio COM import timed out')
    if errors:raise RuntimeError(errors[0])
    from PySide6.QtWidgets import QApplication,QWidget
    from windows_theme import apply_theme
    from inline_panel import InlinePanel,PanelSurface
    from PySide6.QtGui import QColor
    mark('Qt application and theme'); app=QApplication([]);apply_theme(app)
    host=QWidget();panel=InlinePanel(host);panel.resize(200,120);surface=PanelSurface(panel);surface.resize(100,80)
    mark('Panel rendering')
    for widget in (panel,surface):
     if widget.grab().toImage().pixelColor(20,20)!=QColor('#201329'):raise RuntimeError('Sakura panel background smoke test failed')
    mark('Support WebSockets and TLS imports')
    from PySide6.QtWebSockets import QWebSocket
    from PySide6.QtNetwork import QNetworkRequest,QSslSocket
    import tempfile,support_panel
    mark('Support state roundtrip and TLS')
    with tempfile.TemporaryDirectory() as folder:
     support_panel.ROOT=Path(folder)
     support_panel.FILE=support_panel.ROOT/'support-preview.json'
     data=support_panel.load()
     assert not data.get('token') and not data.get('auto')
     support_panel.save(data)
     assert support_panel.load()==data
     socket = QWebSocket()
     assert not socket.isValid() and QNetworkRequest().url().isEmpty()
     socket.abort()
     del socket
     assert QSslSocket.supportsSsl(), "Qt TLS backend is unavailable"
    mark('Updater certificate verification')
    import ssl
    from windows_update import updater_tls_context
    ctx=updater_tls_context()
    assert ctx.verify_mode==ssl.CERT_REQUIRED and ctx.check_hostname
    mark('Remaining module imports')
    import bloom,layout_editor,desktop_notifications,live_lyrics,responsive_layout,windows_notifications
    mark('Explicit Qt widget teardown')
    del widget, surface, panel, host
    app.processEvents()
    app.quit()
    mark('All smoke assertions passed')
   except BaseException:
    traceback.print_exc(file=log)
    return 1
   finally:
    faulthandler.cancel_dump_traceback_later()
    faulthandler.disable()
  return 0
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
if __name__=='__main__':sys.exit(main())

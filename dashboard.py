import sys, math, random, time, subprocess, threading, os, glob, json
from pathlib import Path
from PySide6.QtCore import Qt,QTimer,QRectF,Signal,QSignalBlocker,QSize
from PySide6.QtGui import QPainter,QColor,QFont,QLinearGradient,QConicalGradient,QRadialGradient,QBrush,QPen
from PySide6.QtWidgets import QApplication,QWidget,QDialog,QVBoxLayout,QFormLayout,QComboBox,QSlider,QCheckBox,QPushButton,QColorDialog,QDialogButtonBox,QLabel,QMessageBox,QTabWidget,QLineEdit,QSpinBox
from PySide6.QtCore import QProcess
import psutil
import urllib.request
from bloom import Bloom, paint_settings_petal
from layout_editor import LayoutEditor
from desktop_notifications import Notifications
from live_lyrics import LyricsWindow, paint_lyrics
from spotify_connect import Connect
from inline_panel import InlinePanel
from sakura_sounds import SakuraSounds
from support_panel import support_panel, SupportReplyMonitor
from source_volume import add_volume
from discord_connection import DiscordConnection
from feature_panels import read_profiles,profiles_panel,discord_panel
from responsive_layout import paint_responsive,draw_fitted_text,draw_square_art,track_elapsed
from PySide6.QtWidgets import QTableWidget,QTableWidgetItem,QFileDialog,QHeaderView
from PySide6.QtGui import QPainterPath
from PySide6.QtGui import QImage
from PySide6.QtCore import QPointF
from local_spectrum import LiveSpectrum, RATE
from windows_audio import WindowsAudio
from windows_stats import GPUStats
from windows_media import LocalMedia
from windows_update import Updater
from windows_mobile import MobileCompanion
from game_autohide import AutoHide
from PySide6.QtWidgets import QSystemTrayIcon,QMenu
from PySide6.QtGui import QIcon,QPixmap
class LightingColourWheel(QWidget):
 changed=Signal(QColor)
 def __init__(self,color,parent=None):
  super().__init__(parent);self.hue=0.;self.saturation=0.;self.value=1.;self.setMinimumSize(180,180);self.setMaximumHeight(245);self.set_color(color)
 def sizeHint(self):return QSize(240,240)
 def set_color(self,color):
  h,s,v,_=color.getHsvF()
  if h>=0:self.hue=h
  self.saturation=s;self.value=v;self.update()
 def colour(self):return QColor.fromHsvF(self.hue,self.saturation,self.value)
 def set_value(self,value):
  self.value=value/100;self.update();self.changed.emit(self.colour())
 def geometry_for_wheel(self):
  return QPointF(self.width()/2,self.height()/2),max(1,min(self.width(),self.height())/2-14)
 def paintEvent(self,event):
  p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
  center,r=self.geometry_for_wheel()
  hue=QConicalGradient(center,0)
  for i in range(7):hue.setColorAt(i/6,QColor.fromHsvF((i%6)/6,1,1))
  p.setPen(Qt.PenStyle.NoPen);p.setBrush(QBrush(hue));p.drawEllipse(center,r,r)
  saturation=QRadialGradient(center,r);saturation.setColorAt(0,QColor(255,255,255));saturation.setColorAt(1,QColor(255,255,255,0))
  p.setBrush(QBrush(saturation));p.drawEllipse(center,r,r)
  p.setBrush(QColor(0,0,0,round((1-self.value)*255)));p.drawEllipse(center,r,r)
  angle=self.hue*math.tau;marker=center+QPointF(math.cos(angle)*r*self.saturation,-math.sin(angle)*r*self.saturation)
  p.setBrush(Qt.BrushStyle.NoBrush);p.setPen(QPen(QColor('#101010'),4));p.drawEllipse(marker,7,7)
  p.setPen(QPen(QColor('#ffffff'),2));p.drawEllipse(marker,7,7)
 def pick(self,pos):
  center,r=self.geometry_for_wheel();dx=pos.x()-center.x();dy=pos.y()-center.y()
  self.saturation=min(1.,math.hypot(dx,dy)/r)
  if self.saturation>0:self.hue=(math.atan2(-dy,dx)/math.tau)%1.
  self.update();self.changed.emit(self.colour())
 def mousePressEvent(self,event):
  if event.button()==Qt.MouseButton.LeftButton:self.pick(event.position());event.accept()
 def mouseMoveEvent(self,event):
  if event.buttons()&Qt.MouseButton.LeftButton:self.pick(event.position());event.accept()

class Dashboard(QWidget):
 def __init__(self):
  super().__init__(); self.setWindowTitle('Sakura Dashboard'); self.resize(1280,480); self.setWindowFlags(Qt.Window); self.bars=[0]*80; self.stats=(0,0,'—','—'); self.track=('Nothing playing',''); self.petals=[(random.random()*1920,random.random()*720,random.uniform(.2,1.2)) for _ in range(45)]
  self.sync_root=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Sakura'/'state';self.sync_root.mkdir(parents=True,exist_ok=True); self.sync_status={}; self.sync_started=False; self.sync_process=None; self.sync_retry_at=0.; self.sync_error=''; self.sync_timer=QTimer(self); self.sync_timer.timeout.connect(self.refresh_sync); self.sync_timer.start(1000); self.refresh_sync(); self.ensure_sync()
  self.discord=DiscordConnection();self.game_profile={};self.hit_regions={}
  self.connect=Connect(self.sync_root);self.media=LocalMedia();self.updater=Updater(self.sync_root);self.media_key=None
  self.mobile=MobileCompanion(self)
  self.player={};self.devices=[];self.art_url='';self.art=QImage();self.art_accent=QColor('#f478d7');self.accent=QColor('#f478d7');self.circle_points=[];self.local_playing=None;self.panel_active=False
  self.spectrum = LiveSpectrum();self.win_audio=WindowsAudio();self.audio_generation=-1;self.gpu_stats=GPUStats()
  self.spotify_target=None; self.capture_target=None; self.next_capture=0.; self.audio_status='Waiting for Spotify audio'
  self.capture = QProcess(self)
  self.capture.readyReadStandardOutput.connect(self.audio)
  self.capture.readyReadStandardError.connect(self.audio_error)
  self.audio_timer = QTimer(self)
  self.audio_timer.timeout.connect(self.update_spectrum)
  self.audio_timer.start(17)
  self.timer = QTimer(self)
  self.timer.timeout.connect(self.update)
  self.timer.start(16)
  self.load_display()
  self.sounds=SakuraSounds(self);QTimer.singleShot(250,self.sounds.startup)
  self.game_autohide=AutoHide(self)
  self.tray=None;self.tray_hidden=False;self.tray_lyrics=False
  self.settings_hit=QRectF();self.editor=LayoutEditor(self);self.notifications=Notifications(self);self.notifications.enabled=False
  self.support_reply_monitor=SupportReplyMonitor(self)
  self.profile_timer=QTimer(self);self.profile_timer.timeout.connect(self.refresh_profile);self.profile_timer.start(1000);self.refresh_profile()
  self.update_check_timer=QTimer(self);self.update_check_timer.timeout.connect(self.updater.check);self.update_check_timer.start(1800000)
  if not self.display_options.get('welcome_seen'):QTimer.singleShot(600,self.welcome)
  self.poll_stop=threading.Event()
  threading.Thread(target=self.poll, daemon=True).start()
  threading.Thread(target=self.poll_artwork,daemon=True).start()

 def welcome(self):
  dlg=InlinePanel(self);dlg.setWindowTitle('Welcome to Sakura');layout=QVBoxLayout(dlg)
  for line in ('Your music, games and system in one dashboard.','Play music in Spotify or another Windows media app. Basic playback needs no Premium account.','Click the blossom in the lower-right corner to open settings.','Optional: connect Spotify Premium for remote devices and automatic playlists.','Optional: enable the system audio visualiser or OpenRGB lighting in settings.'):
   label=QLabel(line);label.setWordWrap(True);layout.addWidget(label)
  done=QPushButton('Get started');done.clicked.connect(dlg.accept);layout.addWidget(done)
  dlg.exec();self.display_options['welcome_seen']=True;self.write_setting('dashboard-display.json',self.display_options)
 def open_updates(self):
  dlg=InlinePanel(self);dlg.setWindowTitle('Sakura updates');layout=QVBoxLayout(dlg)
  status=QLabel(self.updater.status);status.setWordWrap(True);layout.addWidget(status)
  check=QPushButton('Check for updates');check.clicked.connect(self.updater.check);layout.addWidget(check)
  download=QPushButton('Download update');download.clicked.connect(self.updater.download);layout.addWidget(download)
  install=QPushButton('Install update and restart');layout.addWidget(install)
  def apply():
   try:self.updater.launch();dlg.accept();self.request_quit()
   except OSError as e:status.setText(str(e))
  install.clicked.connect(apply)
  def update():
   status.setText(self.updater.status);check.setEnabled(not self.updater.busy);download.setEnabled(bool(self.updater.asset) and not self.updater.busy and not self.updater.ready);install.setEnabled(bool(self.updater.ready))
  timer=QTimer(dlg);timer.timeout.connect(update);timer.start(500);update();dlg.exec();timer.stop()
 def refresh_profile(self):
  name=self.sync_status.get('detected_game','Desktop');profile=read_profiles(self.sync_root).get(name,{})
  self.game_profile=profile if isinstance(profile,dict) and profile.get('enabled') else {}
  fps=self.game_profile.get('fps') or self.display_options.get('fps',60)
  interval=33 if fps==30 else 16
  if self.timer.interval()!=interval:self.timer.setInterval(interval)
 def open_profiles(self):profiles_panel(self);self.refresh_profile()
 def open_discord(self):discord_panel(self)
 def responsive(self):return self.width()/max(1,self.height())<2.2
 def wide_blossom_geometry(self):
  # Work in widget coordinates, not the stretched 1920x720 canvas.
  sx=self.width()/1920;sy=self.height()/720
  r=max(12.,min(28.,22*min(sx,sy)))
  x=min(self.width()-r-6,max(r+6,1850*sx))
  y=min(self.height()-r-6,max(r+6,665*sy))
  return x,y,r
 def blossom_hit_rect(self):
  if self.responsive():
   w,h=self.width(),self.height();pad=max(12,min(w,h)*.045)
   x,y,r=w-pad-18,h-pad-18,18
  else:x,y,r=self.wide_blossom_geometry()
  return QRectF(x-r-5,y-r-5,2*r+10,2*r+10)
 def refresh_sync(self):
  try:
   state=json.loads((self.sync_root/'dashboard-status.json').read_text())
   self.sync_status=state if abs(time.time()-state['time'])<5 else {}
  except (OSError,ValueError,KeyError,TypeError):self.sync_status={}
  if not self.sync_status and not getattr(self,'_closing_sakura',False) and time.monotonic()>=self.sync_retry_at:
   if self.sync_process is not None and self.sync_process.poll() is not None:self.sync_started=False;self.sync_process=None
   if not self.sync_started:self.ensure_sync()
 def ensure_sync(self):
  if self.sync_status or self.sync_started:return
  self.sync_retry_at=time.monotonic()+3
  root=Path(__file__).resolve().parent/'game_sync'
  python=Path(sys.executable); entry=root/'app.py'
  if getattr(sys,'frozen',False):root=Path(sys.executable).resolve().parent;python=Path(sys.executable);entry=python
  if not python.is_file() or not entry.is_file():
   self.sync_error='Game Sync installation not found';return
  try:
   self.sync_process=subprocess.Popen(([str(python),'--game-sync','--background'] if getattr(sys,'frozen',False) else [str(python),str(entry),'--background']),cwd=root,creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   self.sync_started=True
  except OSError as e:self.sync_error=str(e)
 def open_sync_settings(self):
  dlg=InlinePanel(self);dlg.setWindowTitle('Advanced settings');layout=QVBoxLayout(dlg)
  def request(action,**data):
   try:
    if not self.sync_status:self.sync_started=False;self.ensure_sync()
    self.write_setting('dashboard-advanced.request',dict(action=action,**data));status.setText('Request queued: '+action)
   except OSError as e:status.setText(str(e))
  table=QTableWidget(0,4);table.setHorizontalHeaderLabels(['Game','Steam ID','Process match','Playlist']);table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch);layout.addWidget(table)
  try:rows=json.loads((self.sync_root/'games.json').read_text())
  except (OSError,ValueError):rows=[]
  def add(row):
   i=table.rowCount();table.insertRow(i)
   for j,value in enumerate(row):table.setItem(i,j,QTableWidgetItem(str(value)))
  for row in rows:add(row)
  if not rows:add(['Trailmakers','585420','trailmakers.exe','0WJzQWmJyamJTDxct2Tzw8'])
  hint=QLabel('Steam games are detected automatically. Import installed games, then optionally paste a Spotify playlist link for each game. Blank playlists leave music unchanged.');hint.setWordWrap(True);layout.addWidget(hint)
  def discover():
   try:library=json.loads((self.sync_root/'steam-library.json').read_text())
   except (OSError,ValueError):library={}
   existing={table.item(i,1).text() for i in range(table.rowCount()) if table.item(i,1)}
   count=0
   for appid,(name,folder) in sorted(library.items(),key=lambda x:x[1][0].casefold()):
    if appid not in existing:
     add([name,appid,'','']);count+=1
   status.setText(f'Added {count} installed games. Save game mappings to keep them.' if library else 'No Steam library found yet. Open Steam and try again.')
  button=QPushButton('Import installed Steam games');button.clicked.connect(discover);layout.addWidget(button)
  button=QPushButton('Refresh Steam library');button.clicked.connect(lambda:request('discover'));layout.addWidget(button)
  for label,fn in [('Add game',lambda:add(['New game','','',''])),('Remove selected game',lambda:table.removeRow(table.currentRow()) if table.currentRow()>=0 else None),('Save game mappings',lambda:request('mappings',rows=[[table.item(i,j).text() if table.item(i,j) else '' for j in range(4)] for i in range(table.rowCount())])),('Start scanner',lambda:request('start')),('Stop scanner',lambda:request('stop')),('Install vision dependencies',lambda:request('dependencies'))]:
   button=QPushButton(label);button.clicked.connect(fn);layout.addWidget(button)
  def images():
   paths,_=QFileDialog.getOpenFileNames(self,'Select mech references',str(Path.home()),'Images (*.png *.jpg *.jpeg *.webp)')
   if paths:request('images',paths=paths)
  def archive():
   path,_=QFileDialog.getOpenFileName(self,'Select blueprint archive',str(Path.home()),'Archives (*.tar.gz *.tgz *.tar)')
   if path:request('archive',path=path)
  for label,fn in [('Import reference images',images),('Import blueprint archive',archive)]:
   button=QPushButton(label);button.clicked.connect(fn);layout.addWidget(button)
  status=QLabel('');status.setWordWrap(True);layout.addWidget(status)
  dlg.exec()
 def bloom_menu(self):
  if self.panel_active:return
  self.panel_active=True
  action=None
  try:
   if self.editor.active:
    options=[('Finish editing',self.editor.toggle),('Reset layout',self.editor.reset),('Cancel',lambda:None)]
   else:
    groups=[
     [('Playback devices',self.open_player),('Spotify account',self.open_account),('Hide lyrics' if getattr(self,'lyrics_window',None) else 'Live lyrics',self.open_lyrics)],
     [('Lighting settings',self.open_rgb_settings)],
     [('Game settings',lambda:self.open_settings(0)),('Game profiles',self.open_profiles),('Game mappings',self.open_sync_settings),('Restart Game Sync',self.restart_game_sync)],
     [('Display settings',lambda:self.open_settings(2)),('Edit layout',self.editor.toggle),('Windowed' if self.isFullScreen() else 'Fullscreen',self.toggle_fullscreen)],
     [('Discord',self.open_discord),('Pair phone',self.mobile.show_pairing)],
     [('System settings',self.open_system),('Updates',self.open_updates),('Sakura Support',lambda:support_panel(self)),('Hide to tray',self.hide_to_tray),('Quit Sakura',self.request_quit)]
    ]
    choice=Bloom(self,self.accent,['Music','Lighting','Game Sync','Appearance','Connections','System'],main_menu=True).exec()-2
    if not 0<=choice<len(groups):return
    options=groups[choice]
    if len(options)==1:
     action=options[0][1]
   if action is None:
    selection=Bloom(self,self.accent,[label for label,fn in options]).exec()-2
    if selection==-1 and not self.editor.active:action=self.bloom_again
    elif 0<=selection<len(options):action=options[selection][1]
  finally:self.panel_active=False
  if action:action()
 def restart_game_sync(self):
  try:
   if self.sync_status:self.write_setting('dashboard-advanced.request',dict(action='quit'));self.sync_started=False;QTimer.singleShot(2500,self.ensure_sync)
   else:self.sync_started=False;self.ensure_sync()
   QMessageBox.information(self,'Game Sync','Game Sync restart requested.')
  except OSError as exc:QMessageBox.warning(self,'Game Sync',str(exc))
 def hide_to_tray(self):
  if not QSystemTrayIcon.isSystemTrayAvailable():
   QMessageBox.information(self,'Sakura','System tray is unavailable. Sakura will stay visible.');return
  if self.tray is None:
   pix=QPixmap(64,64);pix.fill(Qt.GlobalColor.transparent)
   p=QPainter(pix);p.setRenderHint(QPainter.RenderHint.Antialiasing);paint_settings_petal(p,32,32,27,QColor('#f478d7'));p.end()
   self.tray=QSystemTrayIcon(QIcon(pix),self);self.tray.setToolTip('Sakura Dashboard')
   self.tray_menu=QMenu(self)
   self.tray_menu.addAction('Restore Sakura',self.restore_from_tray)
   self.tray_menu.addAction('Exit Sakura',self.exit_from_tray)
   self.tray.setContextMenu(self.tray_menu)
   self.tray.activated.connect(self.tray_activated)
  self.tray_hidden=True
  self.game_autohide.hidden=False;self.game_autohide.misses=0
  QApplication.instance().setQuitOnLastWindowClosed(False)
  self.tray.show()
  lyrics=getattr(self,'lyrics_window',None)
  self.tray_lyrics=bool(lyrics and lyrics.isVisible())
  if self.tray_lyrics:lyrics.hide()
  self.hide()
 def tray_activated(self,reason):
  if reason in (QSystemTrayIcon.ActivationReason.Trigger,QSystemTrayIcon.ActivationReason.DoubleClick):self.restore_from_tray()
 def recover_existing_window(self):
  if getattr(self,'_closing_sakura',False):return
  if self.tray_hidden:self.restore_from_tray();return
  self.game_autohide.hidden=False;self.game_autohide.misses=0
  self.tray_restore_until=time.monotonic()+5
  self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,False)
  if self.isMinimized():self.showNormal()
  else:self.show()
  # Recover windows stranded by disconnected or rearranged monitors.
  if not any(screen.availableGeometry().intersects(self.frameGeometry()) for screen in QApplication.screens()):
   screen=QApplication.primaryScreen()
   if screen:self.move(screen.availableGeometry().center()-self.rect().center())
  self.raise_();self.activateWindow()
 def restore_from_tray(self):
  if not self.tray_hidden:return
  self.tray_hidden=False
  self.tray_restore_until=time.monotonic()+5
  self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,False)
  self.show();self.raise_();self.activateWindow()
  QApplication.instance().setQuitOnLastWindowClosed(True)
  lyrics=getattr(self,'lyrics_window',None)
  if self.tray_lyrics and lyrics:lyrics.show()
  self.tray_lyrics=False
  if self.tray:self.tray.hide()
 def request_quit(self):
  self._force_quit=True
  if self.close():QApplication.instance().quit()
 def exit_from_tray(self):
  self.request_quit()
 def bloom_again(self):QTimer.singleShot(0,self.bloom_menu)
 def toggle_fullscreen(self):
  self.showNormal() if self.isFullScreen() else self.showFullScreen()


 def open_diagnostics(self, attach=False):
  from PySide6.QtWidgets import QPlainTextEdit
  import platform, socket, re
  dlg=QDialog(self);dlg.setWindowTitle('Help & Diagnostics');dlg.resize(680,520);layout=QVBoxLayout(dlg)
  hint=QLabel('Generate a support report, review it, then copy or save it to send to support. No account tokens, song titles, usernames, serial numbers or raw logs are included. Nothing is uploaded automatically.');hint.setWordWrap(True);layout.addWidget(hint)
  report=QPlainTextEdit();report.setReadOnly(True);layout.addWidget(report)
  generate=QPushButton('Generate support report');layout.addWidget(generate)
  copy=QPushButton('Copy report');copy.setEnabled(False);layout.addWidget(copy)
  save=QPushButton('Save report');save.setEnabled(False);layout.addWidget(save)
  use=None
  if attach:
   use=QPushButton('Add to support draft');use.setEnabled(False);layout.addWidget(use)
   use.clicked.connect(dlg.accept)
  def collect():
   lines=['Sakura Windows support report','Build: '+str(self.updater.build),'Windows version: '+platform.version(),'Architecture: '+platform.machine(),'Game Sync: '+('Running' if self.sync_status else 'Offline'),'Local media detected: '+('Yes' if self.media.state else 'No'),'Local playback active: '+('Yes' if self.media.state.get('playing') else 'No'),'Audio visualiser enabled: '+str(bool(self.display_options.get('visualiser',False)))]
   app=str(self.media.state.get('app','')).lower()
   lines.append('Media source: '+('Spotify' if 'spotify' in app else 'Other media app' if app else 'None'))
   lines.append('Windows media sessions: '+str(self.media.session_count))
   lines.append('Spotify media sessions: '+str(self.media.spotify_sessions))
   lines.append('Media worker error: '+(self.media.error_type or 'None'))
   lines.append('Audio output selection: '+('Manual' if self.win_audio.target else 'Automatic'))
   lines.append('Audio output count: '+str(len(self.win_audio.outputs)))
   lines.append('Audio capture: '+('Connected' if self.win_audio.active_name else 'Not connected'))
   lines.append('Audio signal: '+('Silent' if 'no audio signal' in self.win_audio.status else 'Available or waiting'))
   for port in (6742,6743):
    try:
     with socket.create_connection(('127.0.0.1',port),timeout=.3):lines.append(f'OpenRGB port {port}: reachable (TCP only)')
    except OSError:lines.append(f'OpenRGB port {port}: unavailable')
   rgb=str(self.sync_status.get('rgb',''))
   match=re.fullmatch(r'OpenRGB: (\d+) selected devices; (\d+) detected; port (6742|6743)',rgb)
   lines.append('RGB selected devices: '+(match.group(1) if match else 'Unknown'))
   lines.append('RGB detected devices: '+(match.group(2) if match else 'Unknown'))
   lines.append('OpenRGB SDK connected port: '+(match.group(3) if match else 'Not connected or lighting disabled'))
   for name in ('crash.log','media.log','audio.log','update.log'):
    lines.append(name+': '+('Present' if (self.sync_root/name).is_file() else 'Not found'))
   return '\n'.join(lines)
  result=[]
  def worker():
   try:
    base=collect()
    # Read only device hardware IDs; never include instance paths or serials.
    command="Get-PnpDevice -PresentOnly -Class Keyboard,Mouse,HIDClass | ForEach-Object { if ($_.InstanceId -match 'VID_[0-9A-F]{4}&PID_[0-9A-F]{4}') { $Matches[0] } } | Sort-Object -Unique"
    try:
     p=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],capture_output=True,text=True,timeout=12,creationflags=subprocess.CREATE_NO_WINDOW)
     ids=sorted(set(re.findall(r'VID_[0-9A-F]{4}&PID_[0-9A-F]{4}',p.stdout.upper())))
     base+='\nUSB HID hardware IDs: '+(', '.join(ids) if ids else 'None reported' if p.returncode==0 else 'Unavailable')
    except (OSError,subprocess.TimeoutExpired):base+='\nUSB HID hardware IDs: unavailable'
    result.append(base)
   except Exception:result.append('Support report could not be generated. Please retry.')
  def start():
   result.clear();generate.setEnabled(False);copy.setEnabled(False);save.setEnabled(False)
   if use:use.setEnabled(False)
   report.setPlainText('Collecting diagnostics…');threading.Thread(target=worker,daemon=True).start()
  def check():
   if result and not generate.isEnabled():
    report.setPlainText(result[0]);generate.setEnabled(True);copy.setEnabled(True);save.setEnabled(True)
    if use:use.setEnabled(result[0].startswith('Sakura Windows support report\n'))
  def export():
   path,_=QFileDialog.getSaveFileName(dlg,'Save support report','Sakura-support.txt','Text files (*.txt)')
   if path:
    try:Path(path).write_text(report.toPlainText(),encoding='utf-8')
    except OSError:QMessageBox.warning(dlg,'Support report','Unable to save report.')
  generate.clicked.connect(start);copy.clicked.connect(lambda:QApplication.clipboard().setText(report.toPlainText()));save.clicked.connect(export)
  timer=QTimer(dlg);timer.timeout.connect(check);timer.start(150);start();outcome=dlg.exec();timer.stop()
  if not attach and outcome==QDialog.DialogCode.Rejected:
   from inline_panel import reopen_blossom
   reopen_blossom(self)
  if use and use.isEnabled() and outcome==QDialog.DialogCode.Accepted:return report.toPlainText()

 def open_system(self):
  dlg=InlinePanel(self);dlg.setWindowTitle('Sakura / System');layout=QVBoxLayout(dlg)
  info=QLabel();info.setWordWrap(True);layout.addWidget(info)
  log=QLabel();log.setWordWrap(True);layout.addWidget(log)
  state=self.sync_root
  def update():
   info.setText('Game Sync: '+('Running' if self.sync_status else 'Offline')+'\nSpotify: '+(self.connect.state.get('device_error') or ('Connected' if self.connect.state.get('time') else 'Connecting'))+'\n'+self.audio_status+'\n'+str(self.sync_status.get('scanner','Scanner offline'))+'\n'+str(self.sync_status.get('rgb','Lighting offline')))
  def logs():
   try:log.setText('\n'.join((state/'update.log').read_text().splitlines()[-12:]))
   except OSError:log.setText('No update log available.')
  def relaunch():
   try:
    subprocess.Popen([sys.executable] if getattr(sys,'frozen',False) else [sys.executable,str(Path(__file__).resolve())],creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    self._relaunching=True;dlg.accept();self.request_quit()
   except OSError as e:log.setText(str(e))
  def history():
   panel=InlinePanel(self);panel.setWindowTitle('Notifications');items=QVBoxLayout(panel)
   toggle=QCheckBox('Mirror Windows notifications');toggle.setChecked(self.notifications.enabled);items.addWidget(toggle)
   def change(value):
    self.notifications.enabled=value
    if value:self.notifications.backend.enable()
    else:self.notifications.backend.close()
   toggle.toggled.connect(change)
   status=QLabel();status.setWordWrap(True);items.addWidget(status)
   timer=QTimer(panel);timer.timeout.connect(lambda:status.setText(self.notifications.backend.status));timer.start(500);status.setText(self.notifications.backend.status)
   for app,title,body,stamp in self.notifications.history:
    label=QLabel(time.strftime('%H:%M',time.localtime(stamp))+'  ·  '+app+'\n'+title+'\n'+body);label.setTextFormat(Qt.TextFormat.PlainText);label.setWordWrap(True);items.addWidget(label)
   panel.exec();timer.stop()
  for label,fn in [('Notifications',history),('Relaunch Sakura',relaunch),('Getting started',lambda:dlg.done(4)),('View update log',logs),('Help & Diagnostics',lambda:dlg.done(5))]:
   button=QPushButton(label);button.clicked.connect(fn);layout.addWidget(button)
  timer=QTimer(dlg);timer.timeout.connect(update);timer.start(1000);update();result=dlg.exec();timer.stop()
  if result==4:self.welcome()
  elif result==5:self.open_diagnostics()
 def open_account(self):
  dlg=InlinePanel(self);dlg.setWindowTitle('Spotify account');layout=QFormLayout(dlg)
  client=QLineEdit(str(self.connect.read('settings.json').get('client','')));layout.addRow('Spotify client ID',client)
  hint=QLabel('Use your Spotify developer application with redirect URI http://127.0.0.1:8700/callback. Authorisation opens in your browser.');hint.setWordWrap(True);layout.addRow(hint)
  link=QPushButton('Open Spotify developer dashboard');link.clicked.connect(lambda:__import__('webbrowser').open('https://developer.spotify.com/dashboard'));layout.addRow(link)
  status=QLabel('Spotify account connected' if self.connect.read('token.json').get('refresh_token') else 'Not connected');status.setWordWrap(True);layout.addRow(status)
  pending=[0.]
  def login():
   pending[0]=time.time();button.setEnabled(False);status.setText('Complete sign-in in your browser.');self.connect.submit('login',client=client.text())
  def update():
   result=self.connect.result
   if pending[0] and result.get('action')=='login' and result.get('time',0)>=pending[0]:
    pending[0]=0.;button.setEnabled(True);status.setText(result.get('error') or 'Spotify connected successfully.')
  button=QPushButton('Connect Spotify');button.clicked.connect(login);layout.addRow(button)
  timer=QTimer(dlg);timer.timeout.connect(update);timer.start(500);dlg.exec();timer.stop()
 def selected_local_media(self):
  local=self.media.state
  # Active local playback takes priority; a paused local session must not hide active Connect playback.
  return local if local and (local.get('playing') or not self.player.get('is_playing')) else {}
 def playing(self):
  local=self.selected_local_media()
  return bool(local.get('playing')) if local else bool(self.player.get('is_playing'))
 def command(self,action,**data):
  if action in ('play','pause','previous','next') and self.selected_local_media():self.media.submit(action)
  else:self.connect.submit(action,**data)
 def spotify_device_label(self):
  device=self.player.get('device') or {}
  if device.get('name'):return str(device['name'])
  active=next((x for x in self.devices if x.get('is_active') and x.get('name')),None)
  if active:return str(active['name'])
  return 'Spotify devices'
 def open_player(self):
  dlg=InlinePanel(self);dlg.setWindowTitle('Music / Spotify');layout=QFormLayout(dlg)
  hint=QLabel('Local playback works without an account. Remote Spotify devices and automatic playlists require Premium.');hint.setWordWrap(True);layout.addRow(hint)
  local_status=QLabel(self.media.status);local_status.setWordWrap(True);layout.addRow('Local Windows media',local_status)
  audio_status=QLabel(self.win_audio.status);audio_status.setWordWrap(True);layout.addRow('Audio capture',audio_status)
  status=QLabel('Discovering Spotify Connect devices…');status.setWordWrap(True);layout.addRow(status)
  devices=QComboBox();layout.addRow('Playback device',devices)
  transfer=QPushButton('Transfer playback');transfer.setEnabled(False);layout.addRow(transfer)
  refresh=QPushButton('Refresh devices');layout.addRow(refresh)
  add_volume(self,layout)
  playlist=QLineEdit();playlist.setPlaceholderText('Spotify playlist link or ID');layout.addRow('Playlist',playlist)
  play=QPushButton('Play playlist');layout.addRow(play)
  shuffle=QCheckBox('Shuffle');shuffle.setChecked(bool(self.player.get('shuffle_state',False)));layout.addRow(shuffle)
  repeat=QComboBox();repeat.addItems(['off','context','track']);repeat.setCurrentText(self.player.get('repeat_state','off'));layout.addRow('Repeat',repeat)
  pending=[0.];seen=[None]
  def send(action,**data):
   pending[0]=time.time();status.setText('Requesting '+action+'…');self.command(action,**data)
  def update():
   local_status.setText(self.media.status);audio_status.setText(self.win_audio.status)
   state=self.connect.state
   if state.get('time',0)!=seen[0]:
    seen[0]=state.get('time',0);old=devices.currentData();devices.clear()
    available=[d for d in state.get('devices',[]) if d.get('id') and not d.get('is_restricted')]
    for d in available:devices.addItem(d.get('name','Device')+(' • active' if d.get('is_active') else ''),d['id'])
    for i,d in enumerate(available):
     if d['id']==old or (not old and d.get('is_active')):devices.setCurrentIndex(i)
    transfer.setEnabled(bool(available))
    if not pending[0]:status.setText(state.get('device_error') or (str(len(available))+' available devices' if available else 'No devices found. Open Spotify on the target device.'))
   result=self.connect.result
   if pending[0] and result.get('time',0)>=pending[0]:
    pending[0]=0.;status.setText(result.get('error') or (str(devices.count())+' available devices' if result.get('action')=='refresh' else 'Spotify request completed'))
   elif pending[0] and time.time()-pending[0]>30:
    pending[0]=0.;status.setText('Spotify did not respond. Check your network and account connection.')
  transfer.clicked.connect(lambda:send('transfer',device=devices.currentData()) if devices.currentData() else None)
  refresh.clicked.connect(lambda:send('refresh'))
  play.clicked.connect(lambda:send('playlist',value=playlist.text()))
  shuffle.toggled.connect(lambda value:send('shuffle',value=value))
  repeat.activated.connect(lambda _:send('repeat',value=repeat.currentText()))
  timer=QTimer(dlg);timer.timeout.connect(update);timer.start(500);update()
  if self.connect.read('token.json').get('refresh_token'):send('refresh')
  else:status.setText('Optional Spotify connection: use Music → Spotify account to sign in.')
  result=dlg.exec();timer.stop()

 def poll_player(self):
  try:
   state=self.connect.state
   if abs(time.time()-state.get('time',0))<45:self.player=state.get('player') or {};self.devices=state.get('devices',[])
   else:self.player={};self.devices=[]
   local=self.selected_local_media()
   if local:
    self.track=(local.get('title') or 'Nothing playing',local.get('artist',''))
    if (local.get('key'),local.get('art'))!=self.media_key:
     self.media_key=(local.get('key'),local.get('art'));self.art=QImage.fromData(local.get('art',b''));self.art_url=''
     if not self.art.isNull():
      c=self.art.scaled(1,1,Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation).pixelColor(0,0);h,s,v,_=c.getHsvF();self.art_accent=QColor.fromHsvF(max(0,h),max(.35,min(.8,s)),.95)
    return
   if self.media_key is not None:self.art=QImage();self.art_url='';self.art_accent=QColor('#f478d7')
   self.media_key=None;self.track=('Nothing playing','')
   item=self.player.get('item') or {};images=(item.get('album') or {}).get('images',[]);url=images[0].get('url','') if images else ''
   if url.startswith('https://open.spotify.com/image/'):url=url.replace('https://open.spotify.com/image/','https://i.scdn.co/image/',1)
   if url and url!=self.art_url and url.startswith(('https://','http://','file://')):
    with urllib.request.urlopen(url,timeout=4) as response:raw=response.read(4000000)
    image=QImage.fromData(raw)
    if not image.isNull():
     small=image.scaled(24,24);colors=[small.pixelColor(x,y) for x in range(24) for y in range(24)];colors.sort(key=lambda c:c.saturationF()*min(1,c.valueF()*2),reverse=True);c=colors[:100];avg=QColor(*(int(sum(getattr(v,k)() for v in c)/len(c)) for k in ('red','green','blue')));h,s,v,_=avg.getHsvF();self.art_accent=QColor.fromHsvF(max(0,h),max(.35,min(.8,s)),.95);self.art=image;self.art_url=url
   if not url:self.art=QImage();self.art_url='';self.art_accent=QColor('#f478d7')
  except (OSError,ValueError,TypeError,KeyError):pass
 def open_rgb_settings(self):
  self.open_settings(1)
 def open_settings(self,index=0):
  dlg=InlinePanel(self);dlg.setWindowTitle('Sakura • Lighting' if index==1 else 'Sakura • Settings');dlg.setMinimumWidth(560)
  dlg.setStyleSheet('QDialog{background:#201329;color:#f5d9ef} QLabel,QCheckBox{color:#f5d9ef} QPushButton,QComboBox{background:#39253e;color:#f5d9ef;padding:8px;border-radius:5px}')
  outer=QVBoxLayout(dlg);tabs=QTabWidget();outer.addWidget(tabs)
  general=QWidget();g=QFormLayout(general);tabs.addTab(general,'Game Sync');tabs.setTabVisible(0,index==0)
  rgb=QWidget();layout=QVBoxLayout(rgb);form=QFormLayout();layout.addLayout(form);tabs.addTab(rgb,'Lighting')
  display=QWidget();dform=QFormLayout(display);tabs.addTab(display,'Display')
  edit_layout=QPushButton('Edit layout');edit_layout.clicked.connect(lambda:dlg.done(4));dform.addRow(edit_layout)
  try:profile=json.loads((self.sync_root/'dashboard-rgb.json').read_text())
  except (OSError,ValueError):profile={}
  if not isinstance(profile,dict):profile={}
  try:legacy=json.loads((self.sync_root/'settings.json').read_text())
  except (OSError,ValueError):legacy={}
  if not isinstance(legacy,dict):legacy={}
  controls={}
  for key,label,default in [('enabled','Automatic soundtrack switching',False),('shuffle','Shuffle playlists',True),('fallback','Desktop playlist on game exit',True),('adaptive','Automatic Trailmakers scanning',False),('hud_enabled','Combat overlay',True)]:
   box=QCheckBox();box.setChecked(bool(legacy.get(key,default)));controls[key]=box;g.addRow(label,box)
  combat=QLineEdit(str(legacy.get('combat','')));g.addRow('Combat playlist',combat)
  device=QComboBox();device.setEditable(True);device.addItem('');device.addItems([d.get('name','') for d in self.devices if d.get('name')]);device.setCurrentText(str(legacy.get('device','')));g.addRow('Playback device (blank = active)',device)
  threshold=QSpinBox();threshold.setRange(8,100);threshold.setValue(int(legacy.get('threshold',12)));g.addRow('Matching threshold',threshold)
  advanced=QPushButton('Advanced: game mappings and mech references')
  g.addRow(advanced)
  advanced.clicked.connect(lambda:dlg.done(2))
  profiles=QPushButton('Game profiles');profiles.clicked.connect(lambda:dlg.done(3));g.addRow(profiles)
  try:view=json.loads((self.sync_root/'dashboard-display.json').read_text())
  except (OSError,ValueError):view={}
  if not isinstance(view,dict):view={}
  sounds_enabled=QCheckBox();sounds_enabled.setChecked(bool(view.get('sounds_enabled',True)));dform.addRow('Sakura startup and shutdown sounds',sounds_enabled)
  sounds_volume=QSlider(Qt.Orientation.Horizontal);sounds_volume.setRange(0,100);sounds_volume.setValue(int(view.get('sounds_volume',70)));dform.addRow('Sakura sounds volume',sounds_volume)
  close_action=QComboBox();close_action.addItems(['Ask every time','Hide to tray','Quit Sakura']);close_action.setCurrentIndex({'ask':0,'tray':1,'quit':2}.get(view.get('close_action'),0));dform.addRow('When closing Sakura',close_action)
  auto_hide=QCheckBox();auto_hide.setChecked(bool(view.get('game_autohide',True)));dform.addRow('Hide dashboard when a game is on this monitor',auto_hide)
  petals=QCheckBox();petals.setChecked(bool(view.get('petals',True)));dform.addRow('Animated petals',petals)
  visual=QCheckBox();visual.setChecked(bool(view.get('visualiser',False)));dform.addRow('System audio visualiser (WASAPI)',visual)
  audio_output=QComboBox();audio_output.addItem('Automatic — follow Windows default output','')
  saved_output=str(view.get('audio_output','') or '')
  for endpoint,name in self.win_audio.outputs:audio_output.addItem(name,endpoint)
  if saved_output and audio_output.findData(saved_output)<0:audio_output.addItem('Previously selected output (disconnected)',saved_output)
  audio_output.setCurrentIndex(max(0,audio_output.findData(saved_output)));dform.addRow('Visualiser audio output',audio_output)
  audio_hint=QLabel('Captures PC playback only, including Bluetooth output. Remote Spotify Connect speakers do not send audio through this PC.');audio_hint.setWordWrap(True);dform.addRow(audio_hint)
  audio_state=QLabel(self.win_audio.status);audio_state.setWordWrap(True);dform.addRow('Audio capture status',audio_state)
  audio_timer=QTimer(dlg);audio_timer.timeout.connect(lambda:audio_state.setText(self.win_audio.status));audio_timer.start(500)
  adaptive_theme=QCheckBox();adaptive_theme.setChecked(bool(view.get('album_theme',False)));dform.addRow('Colours from album artwork',adaptive_theme)
  fps=QComboBox();fps.addItems(['30 FPS','60 FPS']);fps.setCurrentIndex(0 if view.get('fps',60)==30 else 1);dform.addRow('Refresh rate',fps)
  bloom_speed=QSlider(Qt.Orientation.Horizontal);bloom_speed.setRange(50,150);bloom_speed.setValue(max(50,min(150,int(view.get('bloom_speed',100)))));bloom_label=QLabel();bloom_speed.valueChanged.connect(lambda v:bloom_label.setText(f'Bloom animation speed: {v}% (right = faster)'));bloom_label.setText(f'Bloom animation speed: {bloom_speed.value()}% (right = faster)');dform.addRow(bloom_label,bloom_speed)
  for tab_index in range(tabs.count()):tabs.setTabVisible(tab_index,tab_index==index)
  tabs.setCurrentIndex(index)
  mode=QComboBox();mode.addItems(['Automatic game effects','Manual static colour','Off (release control)','Chroma — audio reactive'])
  mode.setCurrentIndex({'auto':0,'manual':1,'off':2,'chroma':3}.get(profile.get('mode'),0 if legacy.get('rgb_enabled',False) else 2));form.addRow('Lighting mode',mode)
  brightness=QSlider(Qt.Orientation.Horizontal);brightness.setRange(0,100);brightness.setValue(int(profile.get('brightness',100)));level=QLabel(str(brightness.value())+'%');brightness.valueChanged.connect(lambda v:level.setText(str(v)+'%'));form.addRow('Brightness',brightness);form.addRow('',level)
  colors={}
  for key,label,default in [('idle','Desktop',(244,120,215)),('scanning','Normal gameplay',(179,108,255)),('combat','Combat pulse',(240,24,134)),('manual','Manual colour',(244,120,215))]:
   value=profile.get(key,default);colors[key]=QColor(*value);btn=QPushButton()
   def paint_button(button,color):
    button.setText(color.name().upper());button.setStyleSheet('background:'+color.name()+';color:'+('#19101f' if color.lightness()>135 else '#ffffff')+';padding:8px;border-radius:5px')
   paint_button(btn,colors[key])
   def choose(checked=False,k=key,b=btn):
    picker=InlinePanel(self);picker.setWindowTitle('Choose Sakura colour');f=QFormLayout(picker)
    wheel=LightingColourWheel(colors[k],picker);f.addRow(wheel)
    intensity=QSlider(Qt.Orientation.Horizontal);intensity.setRange(0,100);intensity.setValue(round(wheel.value*100));f.addRow('Colour intensity',intensity)
    hexfield=QLineEdit(colors[k].name().upper());hexfield.setMaxLength(7);f.addRow('Hex colour',hexfield)
    preview=QLabel('Selected colour');preview.setAlignment(Qt.AlignmentFlag.AlignCenter);f.addRow(preview)
    def refresh(c,from_hex=False):
     preview.setStyleSheet('background:'+c.name()+';color:'+('#19101f' if c.lightness()>135 else '#ffffff')+';padding:10px;border-radius:5px')
     if not from_hex:
      with QSignalBlocker(hexfield):hexfield.setText(c.name().upper())
     with QSignalBlocker(intensity):intensity.setValue(round(wheel.value*100))
    def hex_changed(value):
     import re
     if re.fullmatch(r'#[0-9a-fA-F]{6}',value):
      c=QColor(value);wheel.set_color(c);refresh(c,True);ok.setEnabled(True)
     else:ok.setEnabled(False)
    def wheel_changed(c):
     refresh(c);ok.setEnabled(True)
    ok=QPushButton('Apply colour');ok.clicked.connect(picker.accept);f.addRow(ok)
    wheel.changed.connect(wheel_changed);intensity.valueChanged.connect(wheel.set_value);hexfield.textChanged.connect(hex_changed);refresh(colors[k])
    if picker.exec()==1:
     c=QColor(hexfield.text())
     if c.isValid():colors[k]=c;paint_button(b,c)
   btn.clicked.connect(choose);form.addRow(label,btn)
  checks={}
  for key,label in [('keyboard','Keyboard'),('ram','RAM'),('mouse','Mouse'),('mousemat','RGB mousemat')]:
   box=QCheckBox(label);box.setChecked(bool(profile.get(key,legacy.get('rgb_'+key,key!='mousemat'))));checks[key]=box;layout.addWidget(box)
  engine_title=QLabel('Sakura RGB Engine (Windows beta)');engine_title.setStyleSheet('font-weight:bold;color:#f478d7');layout.addWidget(engine_title)
  backend=QComboBox();backend.addItems(['OpenRGB SDK','Sakura native HID (K55 CORE / Harpoon)','Corsair iCUE SDK (compatible Corsair devices)'])
  saved_backend=profile.get('backend','native' if profile.get('native_hid',False) else 'openrgb')
  backend.setCurrentIndex({'openrgb':0,'native':1,'icue':2}.get(saved_backend,0));form.addRow('RGB controller',backend)
  native_hint=QLabel('For K95, Sabre and RGB mousemat, select Corsair iCUE SDK and keep iCUE running with SDK integrations enabled. OpenRGB is also available. Sakura native HID currently supports only K55 CORE and wired Harpoon; RAM and mousemat use OpenRGB in native mode. Never run competing lighting controllers on the same devices.');native_hint.setWordWrap(True);layout.addWidget(native_hint)
  engine_status=QLabel();engine_status.setWordWrap(True);layout.addWidget(engine_status)
  def update_engine_status():engine_status.setText('Current RGB output: '+str(self.sync_status.get('rgb','Waiting for Game Sync')))
  update_engine_status();engine_timer=QTimer(dlg);engine_timer.timeout.connect(update_engine_status);engine_timer.start(500)
  scan_result=QLabel('Scanning connected Corsair HID devices…');scan_result.setWordWrap(True);layout.addWidget(scan_result)
  scan_button=QPushButton('Rescan Corsair devices');layout.addWidget(scan_button)
  results=[]
  scan_timer=QTimer(dlg)
  def finish_scan():
   if not results:return
   scan_timer.stop();scan_result.setText(results.pop());scan_button.setEnabled(True)
  scan_timer.timeout.connect(finish_scan)
  def scan_devices():
   scan_button.setEnabled(False);scan_result.setText('Scanning connected Corsair HID devices…')
   def worker():
    try:
     import hid
     devices={}
     for row in hid.enumerate(0x1b1c,0):
      if row.get('vendor_id')!=0x1b1c:continue
      pid=row.get('product_id',0);name=row.get('product_string') or 'Corsair HID device'
      devices.setdefault(pid,name)
     lines=[]
     for pid,name in sorted(devices.items()):
      support='native candidate (K55 CORE)' if pid==0x1bfe else 'native candidate (Harpoon RGB)' if pid==0x1b3c else 'use iCUE / OpenRGB if supported'
      lines.append(f'{name} — VID 1B1C, PID {pid:04X} — {support}')
     results.append('\n'.join(lines) if lines else 'No Corsair HID devices detected.')
    except Exception as exc:results.append('HID discovery unavailable: '+str(exc))
   threading.Thread(target=worker,daemon=True).start();scan_timer.start(100)
  scan_button.clicked.connect(scan_devices)
  if index==1:scan_devices()
  hint=QLabel('Automatic mode follows game detection. Manual mode overrides game lighting only. Brightness 0 turns selected LEDs black; Off releases control.');hint.setWordWrap(True);layout.addWidget(hint)
  buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(dlg.accept);buttons.rejected.connect(dlg.reject);outer.addWidget(buttons)
  result=dlg.exec()
  if result==2:self.open_sync_settings();return
  if result==3:self.open_profiles();return
  if result==4:self.editor.toggle();return
  if result!=QDialog.DialogCode.Accepted:return
  data=dict(mode=('auto','manual','off','chroma')[mode.currentIndex()],brightness=brightness.value(),backend=('openrgb','native','icue')[backend.currentIndex()],native_hid=backend.currentIndex()==1)
  data.update({k:[v.red(),v.green(),v.blue()] for k,v in colors.items()});data.update({k:v.isChecked() for k,v in checks.items()})
  try:
   self.sync_root.mkdir(parents=True,exist_ok=True);tmp=self.sync_root/'dashboard-rgb.tmp';tmp.write_text(json.dumps(data,indent=2));tmp.replace(self.sync_root/'dashboard-rgb.json')
   game={k:v.isChecked() for k,v in controls.items()};game.update(combat=combat.text().strip(),device=device.currentText().strip(),threshold=threshold.value())
   self.write_setting('dashboard-game.request',game)
   self.write_setting('dashboard-display.json',dict(self.display_options,close_action=('ask','tray','quit')[close_action.currentIndex()],sounds_enabled=sounds_enabled.isChecked(),sounds_volume=sounds_volume.value(),petals=petals.isChecked(),game_autohide=auto_hide.isChecked(),visualiser=visual.isChecked(),audio_output=audio_output.currentData() or '',fps=30 if fps.currentIndex()==0 else 60,bloom_speed=bloom_speed.value(),album_theme=adaptive_theme.isChecked()));self.load_display()
  except OSError as e:QMessageBox.warning(self,'RGB settings',str(e))
  if not self.sync_status:self.sync_started=False;self.ensure_sync()
 def write_setting(self,name,data):
  self.sync_root.mkdir(parents=True,exist_ok=True)
  tmp=self.sync_root/(name+'.tmp');tmp.write_text(json.dumps(data,indent=2));tmp.replace(self.sync_root/name)
 def load_display(self):
  try:v=json.loads((self.sync_root/'dashboard-display.json').read_text())
  except (OSError,ValueError):v={}
  self.display_options=v if isinstance(v,dict) else {}
  try:self.chroma_enabled=json.loads((self.sync_root/'dashboard-rgb.json').read_text()).get('mode')=='chroma'
  except (OSError,ValueError,AttributeError):self.chroma_enabled=False
  self.chroma_last=0.
  self.timer.setInterval(33 if self.display_options.get('fps')==30 else 16)
 def audio(self):pass
 def audio_error(self):pass
 def update_spectrum(self):
  self.win_audio.target=str(self.display_options.get('audio_output','') or '')
  self.win_audio.enabled=bool(self.display_options.get('visualiser',False) or self.chroma_enabled)
  if self.audio_generation!=self.win_audio.generation:
   self.audio_generation=self.win_audio.generation;self.spectrum.reset()
  if not self.win_audio.enabled:
   self.spectrum.reset();self.bars=[0]*80;self.audio_status='System audio visualiser disabled';return
  self.spectrum.feed(self.win_audio.read());self.bars=self.spectrum.tick();self.audio_status=self.win_audio.status
  if self.chroma_enabled and time.monotonic()-self.chroma_last>=.030:
   self.chroma_last=time.monotonic()
   try:self.write_setting('dashboard-chroma.json',dict(enabled=True,heartbeat=time.time(),color=list(self.theme_target().getRgb()[:3]),bars=[float(v) for v in self.bars],rate=self.display_options.get('fps',60)))
   except OSError:pass

 def stop_game_sync_on_exit(self):
  if getattr(self,'_relaunching',False):return
  pid=self.sync_status.get('pid')
  if not isinstance(pid,int) and self.sync_process is not None and self.sync_process.poll() is None:pid=self.sync_process.pid
  if isinstance(pid,int) and pid>0:
   try:self.write_setting('dashboard-quit.request',dict(pid=pid,time=time.time()))
   except OSError:pass
 def closeEvent(self, event):
  if getattr(self,'_closing_sakura',False) or getattr(self,'_close_prompt_open',False):event.ignore();return
  if not getattr(self,'_force_quit',False):
   action=self.display_options.get('close_action','ask')
   tray_available=QSystemTrayIcon.isSystemTrayAvailable()
   if action not in ('tray','quit') or (action=='tray' and not tray_available):
    self._close_prompt_open=True
    try:
     box=QMessageBox(self);box.setWindowTitle('Close Sakura');box.setText('What would you like Sakura to do?')
     box.setInformativeText('Hide to tray keeps lighting, music and Game Sync running.' if tray_available else 'The system tray is unavailable.')
     hide=box.addButton('Hide to tray',QMessageBox.ButtonRole.ActionRole);hide.setEnabled(tray_available)
     quit_button=box.addButton('Quit Sakura',QMessageBox.ButtonRole.DestructiveRole)
     cancel=box.addButton(QMessageBox.StandardButton.Cancel);box.setDefaultButton(cancel);box.setEscapeButton(cancel)
     remember=QCheckBox('Remember my choice');box.setCheckBox(remember)
     box.exec()
     clicked=box.clickedButton()
     if clicked is hide and tray_available:action='tray'
     elif clicked is quit_button:action='quit'
     else:event.ignore();return
     if remember.isChecked():
      try:
       updated=dict(self.display_options,close_action=action)
       self.write_setting('dashboard-display.json',updated);self.display_options=updated
      except OSError as exc:QMessageBox.warning(self,'Sakura','Could not save close preference: '+str(exc))
    finally:self._close_prompt_open=False
   if action=='tray':
    event.ignore();self.hide_to_tray();return
  self._closing_sakura=True
  self.hide();self.sounds.shutdown()
  QApplication.instance().setQuitOnLastWindowClosed(True)
  if self.tray:self.tray.hide()
  self.poll_stop.set();self.support_reply_monitor.close();self.notifications.close()
  if getattr(self,'lyrics_window',None):self.lyrics_window.close()
  self.discord.disconnect();self.connect.closed=True;self.win_audio.closed=True;self.media.closed=True
  self.stop_game_sync_on_exit()
  self.sync_timer.stop()
  self.audio_timer.stop()
  if self.capture.state() != QProcess.NotRunning:
   self.capture.kill()
   self.capture.waitForFinished(500)
  super().closeEvent(event)

 def theme_target(self):
  return QColor(self.game_profile.get('accent','#f478d7')) if self.game_profile else self.art_accent if self.display_options.get('album_theme',False) else QColor('#f478d7')
 def now_playing(self):
  local=self.selected_local_media()
  if local:return (local.get('title') or 'Nothing playing',local.get('artist',''))
  state=self.connect.state
  item=(state.get('player') or {}).get('item') or {} if abs(time.time()-state.get('time',0))<45 else {}
  return (item.get('name') or 'Nothing playing',', '.join(a.get('name','') for a in item.get('artists',[])))
 def poll_artwork(self):
  while not self.poll_stop.is_set():
   self.poll_player();self.poll_stop.wait(.25)
 def poll(self):
  while not self.poll_stop.is_set():
   try:self.stats=(psutil.cpu_percent(),psutil.virtual_memory().percent,'—',self.gpu_stats.read())
   except Exception:pass
   self.poll_stop.wait(2)
 def open_lyrics(self):
  panel=getattr(self,'lyrics_window',None)
  if panel is not None:
   self.lyrics_window=None;panel.close();self.update();return
  panel=LyricsWindow(self);self.lyrics_window=panel
  self.update()
 def mousePressEvent(self,e):
  if self.editor.active:
   if e.button()==Qt.MouseButton.LeftButton:
    if self.blossom_hit_rect().contains(e.position()):self.bloom_menu()
    else:self.editor.press(e.position())
   return
  if e.button()==Qt.MouseButton.LeftButton and self.notifications.hit.contains(e.position()):
   self.notifications.dismiss();self.update();return
  if any(isinstance(c,InlinePanel) and c.isVisible() for c in self.children()):return
  if e.button()==Qt.MouseButton.LeftButton and self.blossom_hit_rect().contains(e.position()):
   self.bloom_menu();return
  if self.responsive():
   for action,rect in self.hit_regions.items():
    if action=='settings':continue
    if rect.contains(e.position()):
     if action=='connections':self.open_player()
     elif action=='discord':self.open_discord()
     elif action=='toggle':self.command('pause' if self.playing() else 'play')
     else:self.command(action)
     return
   return
  x=e.position().x()*1920/max(1,self.width());y=e.position().y()*720/max(1,self.height())
  if e.button()==Qt.MouseButton.RightButton:self.circle_points=[(x,y)]
  else:
   for action,rect in self.hit_regions.items():
    if rect.contains(e.position()):
     if action=='connections':self.open_player()
     else:self.command(('pause' if self.playing() else 'play') if action=='toggle' else action)
     return
  super().mousePressEvent(e)
 def mouseMoveEvent(self,e):
  if self.editor.move(e.position()):return
  if self.circle_points:self.circle_points.append((e.position().x()*1920/max(1,self.width()),e.position().y()*720/max(1,self.height())))
 def mouseReleaseEvent(self,e):
  if self.editor.release():return
  pts=self.circle_points;self.circle_points=[]
  if len(pts)<12:return
  cx=sum(x for x,y in pts)/len(pts);cy=sum(y for x,y in pts)/len(pts);r=[math.hypot(x-cx,y-cy) for x,y in pts];avg=sum(r)/len(r)
  angles=[math.atan2(y-cy,x-cx) for x,y in pts];travel=sum(math.atan2(math.sin(b-a),math.cos(b-a)) for a,b in zip(angles,angles[1:]))
  if 65<avg<280 and abs(travel)>5.35 and max(r)-min(r)<avg*.85 and math.dist(pts[0],pts[-1])<avg*.5:self.bloom_menu()
 def paintEvent(self,e):
  self.editor.begin()
  target=self.theme_target()
  if self.responsive():
   self.accent=QColor(*(round(a+(b-a)*.10) for a,b in zip(self.accent.getRgb()[:3],target.getRgb()[:3])));paint_responsive(self)
   return
  p=QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.scale(self.width()/1920,self.height()/720); g=QLinearGradient(0,0,1920,720); self.accent=QColor(*(round(a+(b-a)*.10) for a,b in zip(self.accent.getRgb()[:3],target.getRgb()[:3])));g.setColorAt(0,QColor('#100b20'));g.setColorAt(1,self.accent.darker(430) if self.game_profile or self.display_options.get('album_theme',False) else QColor('#32132e'));p.fillRect(QRectF(0,0,1920,720),g)
  def text(x,y,w,h,s,size,color='#f5d9ef',weight=400):
   draw_fitted_text(p,QRectF(x,y,w,h),s,size*4/3,color,weight=weight)
  p.setPen(Qt.NoPen)
  for i,(x,y,v) in enumerate(self.petals if (self.game_profile.get('petals') if self.game_profile.get('petals') is not None else self.display_options.get('petals',True)) else []):
   petal=QColor(self.accent);petal.setAlpha(45);p.setBrush(petal);p.save();p.translate(x,y);p.rotate(y/4);p.drawEllipse(QRectF(-5,-2,10,4));p.restore();self.petals[i]=((x+v*.4)%1920,(y+v)%720,v)
  text(70,40,900,55,'桜  /  SAKURA',23,self.accent,500)
  with self.editor.section(p,'clock',QRectF(1300,14,550,76)):
   text(1300,14,550,76,time.strftime('%H:%M'),46)
  with self.editor.section(p,'date',QRectF(1300,89,550,38)):
   text(1300,89,550,38,time.strftime('%A  •  %d %B'),16,'#a982b5')
  with self.editor.section(p,'artwork',QRectF(70,125,255,255)) as artwork_map:
   draw_square_art(p,QRectF(70,125,255,255),self.art)
  title,artist=self.now_playing()
  with self.editor.section(p,'track',QRectF(365,170,815,145)) as track_map:
   draw_fitted_text(p,QRectF(365,170,815,88),title,62,weight=600,marquee=track_elapsed(self,title))
   draw_fitted_text(p,QRectF(365,260,815,48),artist,36,'#c393cc')
  with self.editor.section(p,'playback',QRectF(365,330,815,60)) as playback_map:
   p.setBrush(QColor('#f5d9ef'));p.setPen(Qt.NoPen)
   for x,direction in ((400,-1),(560,1)):
    path=QPainterPath();path.moveTo(x-12*direction,348);path.lineTo(x+9*direction,360);path.lineTo(x-12*direction,372);path.closeSubpath();p.drawPath(path);p.drawRoundedRect(QRectF(x+11*direction-2,348,4,24),1,1)
   if self.playing():
    p.drawRoundedRect(QRectF(470,347,7,26),2,2);p.drawRoundedRect(QRectF(484,347,7,26),2,2)
   else:
    path=QPainterPath();path.moveTo(470,345);path.lineTo(495,360);path.lineTo(470,375);path.closeSubpath();p.drawPath(path)
   text(615,330,565,60,self.spotify_device_label(),18,self.accent)
  self.hit_regions={a:playback_map.mapRect(QRectF(*r)) for a,r in [('previous',(365,330,70,60)),('toggle',(445,330,70,60)),('next',(525,330,70,60)),('connections',(615,330,565,60))]}
  lyrics=getattr(self,'lyrics_window',None)
  notice_active=(self.notifications.visible() or self.editor.active) and not self.editor.has_custom('notifications')
  if lyrics:
   with self.editor.section(p,'lyrics',QRectF(1270,135,600,310)):
    paint_lyrics(p,lyrics,QRectF(1270,135,600,310),self.accent)
  with self.editor.section(p,'visualiser',QRectF(70,410,1080,190)) as visualiser_map:
   for i,b in enumerate(self.bars):
    base=505 if lyrics and notice_active else 600;h=max(2,min(1,b)*(95 if lyrics and notice_active else 190));c=QColor(self.accent);c.setAlpha(185);p.setBrush(c);p.setPen(Qt.NoPen);p.drawRoundedRect(QRectF(70+i*13.5,base-h,5,h),2,2)
  import re
  gpu=re.match(r'\s*(\d+(?:\.\d+)?)\s*/\s*(.*)',str(self.stats[3]))
  entries=[('CPU',self.stats[0],self.stats[2]),('GPU',float(gpu.group(1)) if gpu else float(str(self.stats[3]).rstrip('%')) if str(self.stats[3]).rstrip('%').isdigit() else None,gpu.group(2) if gpu else ''),('MEMORY',self.stats[1],'')]
  with self.editor.section(p,'resources',QRectF(1300,(460 if lyrics else 220),530,(135 if lyrics else 180))) as resources_map:
   for i,(label,value,detail) in enumerate(entries):
    y=(460 if lyrics else 220)+i*(48 if lyrics else 72)
    text(1300,y,160,30,label,15,'#a982b5')
    reading=(f'{value:.0f}%' if value is not None else '—')+('  ·  '+str(detail) if detail and detail!='—' else '')
    text(1480,y,350,30,reading,20)
    p.fillRect(QRectF(1300,y+34,500,2),QColor('#352b40'))
    if value is not None:p.fillRect(QRectF(1300,y+34,5*max(0,min(100,value)),2),self.accent)
  sync=self.sync_status
  text(70,605,1100,30,('Game: '+sync.get('detected_game','Desktop') if sync.get('detected_game','Desktop')!='Desktop' else '')+('  •  Discord: '+self.discord.state.get('channel','') if self.discord.state.get('channel') else ''),13,'#a982b5')
  mode='COMBAT LOCKED' if sync.get('combat') else 'SCANNING' if sync.get('scanning') else 'IDLE' if sync else 'OFFLINE'
  accent='#F01886' if sync.get('combat') else '#B36CFF' if sync.get('scanning') else '#F478D7'
  if self.updater.asset:text(70,645,1100,35,'Update available — open System',13,self.accent)
  elif not sync:text(70,645,1100,35,'Game Sync offline',13,'#a982b5')
  p.save();p.resetTransform()
  bx,by,br=self.wide_blossom_geometry()
  self.settings_hit=paint_settings_petal(p,bx,by,br,self.accent)
  p.restore()
  slot=QRectF(70,515,1080,80) if lyrics else QRectF(1300,420,500,120)
  slot=p.transform().mapRect(slot)
  p.resetTransform();self.notifications.paint(p,slot,self.accent,self.editor)
  p.scale(self.width()/1920,self.height()/720)
  self.editor.overlay(p,self.accent)
  if self.circle_points:
   p.setPen(QPen(self.accent,2))
   for a,b in zip(self.circle_points,self.circle_points[1:]):p.drawLine(QPointF(*a),QPointF(*b))
app=QApplication(sys.argv)
from windows_theme import apply_theme
apply_theme(app)
from PySide6.QtCore import QLockFile
state=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Sakura'/'state';state.mkdir(parents=True,exist_ok=True)
lock=QLockFile(str(state/'dashboard.lock'));lock.setStaleLockTime(0)
restore_request=state/'dashboard-restore.request'
if not lock.tryLock(0):
 try:restore_request.touch()
 except OSError:pass
 sys.exit(0)
w=Dashboard();w.show()
def check_restore_request():
 try:restore_request.unlink()
 except OSError:return
 w.recover_existing_window()
restore_timer=QTimer(w);restore_timer.timeout.connect(check_restore_request);restore_timer.start(500)
sys.exit(app.exec())

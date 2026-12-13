import sys, math, random, time, subprocess, threading, os, glob, json, socket, colorsys
from pathlib import Path
from PySide6.QtCore import Qt,QTimer,QRectF,Signal,QSignalBlocker,QSize
from PySide6.QtGui import QPainter,QColor,QFont,QLinearGradient,QConicalGradient,QRadialGradient,QBrush,QPen
from PySide6.QtWidgets import QApplication,QWidget,QDialog,QVBoxLayout,QFormLayout,QComboBox,QSlider,QCheckBox,QPushButton,QColorDialog,QDialogButtonBox,QLabel,QMessageBox,QTabWidget,QLineEdit,QSpinBox
from PySide6.QtCore import QProcess
import psutil
import urllib.request
from bloom import Bloom, paint_settings_petal
from spotify_connect import Connect
from inline_panel import InlinePanel
from sakura_sounds import SakuraSounds
from source_volume import add_volume, visor_penalty
from media_direction import MediaDirection
from mobile_panel import MobileCompanion
from discord_connection import DiscordConnection
from feature_panels import read_profiles,profiles_panel,discord_panel
from responsive_layout import paint_responsive
from media_bridge import MediaBridge
from media_page import MediaPage
from live_lyrics import LyricsWindow, paint_lyrics
from desktop_notifications import Notifications
from layout_editor import LayoutEditor
from PySide6.QtWidgets import QTableWidget,QTableWidgetItem,QFileDialog,QHeaderView
from PySide6.QtGui import QPainterPath
from PySide6.QtGui import QImage
from PySide6.QtCore import QPointF
from local_spectrum import LiveSpectrum, RATE
from game_autohide import AutoHide
from PySide6.QtWidgets import QSystemTrayIcon,QMenu
from PySide6.QtGui import QIcon,QPixmap
from sakura_effects.hardware_runner import HardwareRunner
from sakura_core_api import SakuraCoreAPI
from drone_page import DronePage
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
  super().__init__(); self.setWindowTitle('Sakura Dashboard'); self.resize(1920,720); self.setWindowFlags(Qt.Window|Qt.FramelessWindowHint); self.bars=[0]*80; self.stats=(0,0,'—','—'); self.track=('Nothing playing',''); self.petals=[(random.random()*1920,random.random()*720,random.uniform(.2,1.2)) for _ in range(45)]
  self.sync_root=Path.home()/'.config/sakura-game-sync'; self.sync_status={}; self.sync_started=False; self.sync_process=None; self.sync_retry_at=0.; self.sync_error=''; self.sync_timer=QTimer(self); self.sync_timer.timeout.connect(self.refresh_sync); self.sync_timer.start(1000); self.refresh_sync(); self.ensure_sync()
  self.sync_root.mkdir(parents=True,exist_ok=True);self.media_bridge=MediaBridge(self.sync_root);self.media_bridge.start();self.media_page=None
  self.discord=DiscordConnection();self.game_profile={};self.hit_regions={};self.settings_hit=QRectF()
  self.connect=Connect(self.sync_root)
  self.player={};self.devices=[];self.art_url='';self.art=QImage();self.art_accent=QColor('#f478d7');self.art_palette=[];self.accent=QColor('#f478d7');self.circle_points=[];self.local_playing=None;self.panel_active=False
  self.spectrum = LiveSpectrum()
  self.sakura_effects=None;self.sakura_effect_timer=QTimer(self);self.sakura_effect_timer.timeout.connect(self.run_sakura_effect);self.sakura_effect_timer.setTimerType(Qt.TimerType.PreciseTimer);self.sakura_effect_timer.start(100)
  try:self.sakura_effects=HardwareRunner(status_path=Path.home()/'.config/sakura-game-sync/dashboard-status.json')
  except Exception as e:self.chroma_error='Sakura effects unavailable: '+str(e)
  self.spotify_target=None; self.capture_target=None; self.next_capture=0.; self.audio_status='Waiting for Spotify audio'
  self.capture = QProcess(self)
  self.capture.readyReadStandardOutput.connect(self.audio)
  self.capture.readyReadStandardError.connect(self.audio_error)
  self.audio_timer = QTimer(self)
  self.audio_timer.timeout.connect(self.update_spectrum)
  self.audio_timer.setTimerType(Qt.TimerType.PreciseTimer);self.audio_timer.start(17)
  self.timer = QTimer(self)
  self.timer.timeout.connect(self.update)
  self.timer.start(16)
  self.load_display()
  self.sounds=SakuraSounds(self);QTimer.singleShot(250,self.sounds.startup)
  self.game_autohide=AutoHide(self)
  self.tray=None;self.tray_hidden=False;self.tray_lyrics=False
  self.notifications=Notifications(self)
  self.mobile_control_path=Path.home()/'.config/sakura-lighting/mobile-control.json'
  self.mobile_control_state={}
  self.mobile_control_track=None
  self.mobile_control_timer=QTimer(self);self.mobile_control_timer.timeout.connect(self.refresh_mobile_control);self.mobile_control_timer.start(250)
  from support_panel import SupportReplyMonitor
  self.support_reply_monitor=SupportReplyMonitor(self)
  self.editor=LayoutEditor(self)
  self.room_stop=threading.Event();self.room_pending=None;self.room_status='Room sync disabled';threading.Thread(target=self.room_worker,daemon=True).start()
  self.visor_direction=1;self.visor_command_at=0.
  self.media_direction=MediaDirection(self.note_visor_direction)
  self.chroma_socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM);self.chroma_socket.setblocking(False);self.chroma_heartbeat=0.;self.chroma_process=None;self.chroma_retry=0.;self.chroma_error='';self.chroma_was_enabled=None;self.chroma_timer=QTimer(self);self.chroma_timer.timeout.connect(self.publish_chroma);self.chroma_timer.setTimerType(Qt.TimerType.PreciseTimer);self.chroma_timer.start(17);self.publish_chroma()
  self.profile_timer=QTimer(self);self.profile_timer.timeout.connect(self.refresh_profile);self.profile_timer.start(1000);self.refresh_profile()
  self.metadata_stop=threading.Event();self.local_art_url=''
  threading.Thread(target=self.poll_metadata,daemon=True).start()
  threading.Thread(target=self.poll, daemon=True).start()
  threading.Thread(target=self.poll_artwork,daemon=True).start()
  self.mobile=MobileCompanion(self)
  self.visor_score_label=QLabel(self);self.visor_score_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents);self.visor_score_label.setAlignment(Qt.AlignmentFlag.AlignCenter);self.visor_score_label.setStyleSheet('QLabel { background: #241b31; color: #f5d9ef; border: 1px solid #815c87; border-radius: 10px; padding: 7px 14px; font-weight: 600; font-size: 14px; }');self.visor_score_label.hide()
  self.visor_failure_seen='';self.visor_penalty_busy=False
  self.visor_score_timer=QTimer(self);self.visor_score_timer.timeout.connect(self.refresh_visor_score);self.visor_score_timer.start(150)
  self._api_manual_color=None;self._api_manual_devices=None;self._api_manual_brightness=100
  self.api=SakuraCoreAPI(self);self.api.start()

 def refresh_visor_score(self):
  label=self.visor_score_label
  if not self.display_options.get('hardware_visualiser') or not self.display_options.get('visor_challenge'):
   label.hide();return
  try:
   data=json.loads((Path.home()/'.config/sakura-lighting/visualiser-status.json').read_text());game=data.get('challenge',{})
   if abs(time.time()-float(data['heartbeat']))>2:raise ValueError('stale status')
   phase=game.get('phase','idle');score=int(game.get('score',0));level=int(game.get('level',1));ms=int(game.get('window_ms',1000))
  except (OSError,ValueError,TypeError,KeyError,AttributeError):label.hide();return
  failure=game.get('failure_id','')
  if failure and failure!=self.visor_failure_seen:
   self.visor_failure_seen=failure
   if phase=='finished' and not self.visor_penalty_busy:
    self.visor_penalty_busy=True
    threading.Thread(target=visor_penalty,args=(self,),daemon=False).start()
  if phase not in ('playing','hit','miss','finished'):label.hide();return
  caption=f'VISOR  /  FINAL SCORE {score}  ·  Skip to retry' if phase=='finished' else f'VISOR  /  LEVEL {level}  ·  SCORE {score}  ·  {ms} ms'
  if label.text()!=caption:label.setText(caption);label.adjustSize()
  label.move(max(8,(self.width()-label.width())//2),max(8,round(self.height()*.025)));label.raise_();label.show()

 def room_worker(self):
  def request(payload):
   with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
    client.settimeout(15);client.connect(str(Path.home()/'.local/run/lightctl/lightctl.sock'))
    client.sendall(json.dumps(payload).encode())
    buf=b''
    while True:
     chunk=client.recv(65536)
     if not chunk:break
     buf+=chunk
     try:
      reply=json.loads(buf.decode());break
     except ValueError:continue
    if len(buf)>16*1024*1024:raise ValueError('Lightctl response too large')
   if not reply.get('ok'):raise RuntimeError(str(reply.get('error','Lightctl rejected command')))
  active=False
  try:
   while not self.room_stop.wait(.04):
    pending=self.room_pending
    try:
     if pending is None:
      if active:request(dict(action='sakura_stop'));active=False
      continue
     rgb,devices,level=pending
     request(dict(action='sakura_frame',colour=rgb,devices=devices,level=level))
     active=True;self.room_status='Room sync active — '+', '.join(devices)
    except (OSError,ValueError,RuntimeError,AttributeError) as e:
     self.room_status='Lightctl: '+str(e)
     self.room_stop.wait(1)
  finally:
   if active:
    try:request(dict(action='sakura_stop'))
    except (OSError,ValueError,RuntimeError):pass
 def run_sakura_effect(self):
  if self.sakura_effects is None or not self.display_options.get('hardware_visualiser',False) or not self.sync_status:return
  try:
   playing=self.playing()
   if getattr(self,'_api_manual_color',None) is not None:
    color=self._api_manual_color
   else:
    color=tuple(self.theme_target().getRgb()[:3])
   self.sakura_effects.set_color(color)
   previous=self.sakura_effects.state_machine.last_audio
   self.sakura_effects.state_machine.set_audio_playing(playing)
   # Never let the native engine and the standalone visualiser own the LEDs together.
   if previous != playing and self.chroma_process and self.chroma_process.poll() is None:
    try:
     self.chroma_process.terminate()
     self.chroma_process.wait(timeout=.5)
    except (OSError,subprocess.TimeoutExpired):
     try:self.chroma_process.kill()
     except OSError:pass
    self.chroma_process=None
   mode=self.sakura_effects.step()
   if not previous and playing and mode.name=='AUDIO':
    self.chroma_was_enabled=None
    self.publish_chroma()
  except Exception as e:self.chroma_error='Sakura effects: '+str(e)

 def apply_lighting(self,rgb,brightness,device):
    self._api_manual_color=tuple(rgb)
    self._api_manual_brightness=brightness
    self._api_manual_devices=None if device=='all' else {device}
    effects=self.sakura_effects
    if effects is None:
        raise RuntimeError('RGB hardware not available')
    scale=min(1.0,max(0.0,brightness/100.0))*effects.safety.max_brightness
    rgb_tuple=tuple(int(round(c*scale)) for c in rgb)
    targets=('keyboard','ram1','ram2','mouse') if device=='all' else (('ram1','ram2') if device=='ram' else (device,))
    if any(effects.device_map.get(k) is None for k in targets) and hasattr(effects, '_discover_devices'):
        try: effects._discover_devices()
        except Exception: pass
    errors=[]
    applied=[]
    for key in targets:
        eng_dev=effects.device_map.get(key)
        if eng_dev is None:
            errors.append(f'{key}: not discovered')
            continue
        if effects.engine is None:
            errors.append(f'{key}: engine is None')
            continue
        zone_count={
            'keyboard':effects.canvas.keyboard_zones,
            'ram1':effects.canvas.ram1_zones,
            'ram2':effects.canvas.ram2_zones,
            'mouse':effects.canvas.mouse_zones,
        }.get(key,0)
        if zone_count==0:
            errors.append(f'{key}: zone_count=0')
            continue
        device_colors=[rgb_tuple]*zone_count
        try:
            if key=='keyboard':
                effects.engine.keyboard_zones(eng_dev,device_colors)
            elif key=='mouse':
                effects.engine.write_mouse(eng_dev,device_colors[0])
            elif key in ('ram1','ram2'):
                effects.engine.ram_zones(eng_dev,device_colors)
            effects.safety.note_write(key,time.monotonic())
        except Exception as exc:
            errors.append(f'{key}: {exc}')
            effects.safety.note_error(key)
        applied.append(key)
    if errors and (device != 'all' or not applied):
        raise RuntimeError('; '.join(errors))
    return {'applied': tuple(applied), 'color': list(rgb), 'brightness': brightness}

 def publish_chroma(self):
  enabled=bool(self.display_options.get('hardware_visualiser',False) and self.playing() and self.sync_status and getattr(self,'_api_manual_color',None) is None)
  color=self.theme_target().name()
  try:
   hint=json.loads((self.sync_root/'visor-command.json').read_text())
   stamp=float(hint.get('time',0))
   if self.visor_command_at<stamp<=time.time()+1:
    self.visor_command_at=stamp;self.visor_direction=-1 if hint.get('direction')==-1 else 1
  except (OSError,ValueError,TypeError):pass
  room_enabled=bool(self.display_options.get('room_sync',False))
  room_devices=tuple(dict.fromkeys(n.strip() for n in str(self.display_options.get('room_device','bulb,cupboard')).split(',') if n.strip()))
  room_level=min(1.,max(self.bars[:24],default=0.)*1.35) if enabled else 1.
  self.room_pending=(tuple(QColor(color).getRgb()[:3]),room_devices,room_level) if room_enabled and room_devices else None
  if not room_enabled:self.room_status='Room sync disabled'
  try:
   payload=dict(enabled=enabled,color=color,heartbeat=time.time(),bars=self.bars,bass_energy=self.spectrum.bass_energy,effect=self.display_options.get('chroma_effect') if self.display_options.get('chroma_effect') in ('Spectrum','Bass shockwave','Centre ripple','Custom path','Canvas ripple','Volume-paced ripple','Ambient flow','Album palette','Automatic') else 'Spectrum',palette=self.art_palette if self.display_options.get('album_theme') and not self.game_profile else [],adaptive=self.display_options.get('chroma_adaptive',True),rate=self.display_options.get('chroma_rate',30),ripple_duration=self.display_options.get('ripple_duration',.75),sensitivity=self.display_options.get('chroma_sensitivity',1.0),visor=self.display_options.get('chroma_visor',True),visor_direction=self.visor_direction,visor_command_at=self.visor_command_at,visor_challenge=self.display_options.get('visor_challenge',False))
   if self.chroma_was_enabled!=enabled or (enabled and time.monotonic()-self.chroma_heartbeat>=.5):
    self.write_setting('dashboard-chroma.json',payload);self.chroma_heartbeat=time.monotonic()
   if enabled:
    try:self.chroma_socket.sendto(json.dumps(payload,separators=(',',':')).encode(),str(Path.home()/'.config/sakura-lighting/chroma.sock'))
    except OSError:pass
   self.chroma_was_enabled=enabled
   if not enabled:
    if self.chroma_process and self.chroma_process.poll() is None:
     try:self.chroma_process.terminate();self.chroma_process.wait(timeout=1)
     except (OSError,subprocess.TimeoutExpired):pass
    self.chroma_process=None
    return
   if self.chroma_process and self.chroma_process.poll() is None:return
   if time.monotonic()<self.chroma_retry:return
   self.chroma_retry=time.monotonic()+5
   interpreter=Path.home()/'.local/share/sakura-game-sync/venv/bin/python'
   if not interpreter.is_file():interpreter=Path(sys.executable)
   package=Path(__file__).resolve().parent/'optional/lighting.py'
   installed=Path.home()/'.local/share/sakura-lighting/lighting.py'
   # The old standalone GUI has no IPC. Release only that exact user-owned process.
   for proc in psutil.process_iter(['pid','cmdline','uids']):
    try:
     argv=proc.info.get('cmdline') or [];uids=proc.info.get('uids')
     if uids and uids.real==os.getuid() and len(argv)>1 and argv[1]==str(installed) and '--visualiser' not in argv:
      proc.terminate();self.chroma_error='Handing control over from standalone Sakura Lighting';return
    except (psutil.NoSuchProcess,psutil.AccessDenied):continue
   self.chroma_error='';self.chroma_process=subprocess.Popen([str(interpreter),str(package),'--visualiser'],start_new_session=True)
  except OSError as e:self.chroma_error=str(e)
 def theme_target(self):
  return QColor(self.game_profile.get('accent','#f478d7')) if self.game_profile else self.art_accent if self.display_options.get('album_theme',False) else QColor('#f478d7')
 def refresh_profile(self):
  name=self.sync_status.get('detected_game','Desktop');profile=read_profiles(self.sync_root).get(name,{})
  self.game_profile=profile if isinstance(profile,dict) and profile.get('enabled') else {}
  fps=self.game_profile.get('fps') or self.display_options.get('fps',60)
  interval=33 if fps==30 else 16
  if self.timer.interval()!=interval:self.timer.setInterval(interval)
 def open_profiles(self):profiles_panel(self);self.refresh_profile()
 def open_discord(self):discord_panel(self)
 def open_media(self):
  if self.media_page is None:self.media_page=MediaPage(self)
  else:self.media_page.fold()
 def resizeEvent(self,event):
  if getattr(self,'media_page',None):self.media_page.fit()
  super().resizeEvent(event)
 def responsive(self):return self.width()/max(1,self.height())<2.2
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
  root=Path.home()/'.local/share/sakura-game-sync'
  python=root/'venv/bin/python'; entry=root/'app.py'
  if not python.is_file() or not entry.is_file():
   self.sync_error='Game Sync installation not found';return
  try:
   self.sync_process=subprocess.Popen([str(python),str(entry),'--background'],cwd=root,start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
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
 def bloom_menu(self,center=None):
  if self.panel_active:return
  self._bloom_center=center
  self.panel_active=True
  action=None
  try:
   if self.editor.active:
    options=[('Finish editing',self.editor.toggle),('Reset layout',self.editor.reset),('Cancel',lambda:None)]
   else:
    groups=[
     [('Playback devices',self.open_player),('Spotify account',self.open_account),('Hide lyrics' if getattr(self,'lyrics_window',None) else 'Live lyrics',self.open_lyrics),('Media library',self.open_media)],
     [('Device lighting',lambda:self.open_settings(1)),('Lighting effects',lambda:self.open_settings(3)),('Effect Maker',self.open_effect_maker),('Lighting Studio',self.open_lighting_studio),('RGB testing',lambda:self.open_settings(4))],
     [('Game settings',lambda:self.open_settings(0)),('Game profiles',self.open_profiles),('Game mappings',self.open_sync_settings),('Restart Game Sync',self.restart_game_sync)],
     [('Display settings',lambda:self.open_settings(2)),('Edit layout',self.editor.toggle),('Windowed' if self.isFullScreen() else 'Fullscreen',self.toggle_fullscreen)],
     [('Discord',self.open_discord),('Pair phone',self.mobile.show_pairing),('Mavic Air',self.open_drone)],
     [('System settings',self.open_system),('Sakura Support',self.open_support),('Hide to tray',self.hide_to_tray),('Quit Sakura',self.close)]
    ]
    choice=Bloom(self,self.accent,['Music','Lighting','Game Sync','Appearance','Connections','System'],main_menu=True,center=getattr(self,'_bloom_center',None)).exec()-2
    if not 0<=choice<len(groups):return
    options=groups[choice]
    if len(options)==1:
     action=options[0][1]
   if action is None:
    selection=Bloom(self,self.accent,[label for label,fn in options],center=getattr(self,'_bloom_center',None)).exec()-2
    if selection==-1 and not self.editor.active:action=self.bloom_again
    elif 0<=selection<len(options):action=options[selection][1]
  finally:self.panel_active=False
  if action:action()
 def open_drone(self):
  DronePage(self).exec()
 def restart_game_sync(self):
  try:
   if self.sync_status:self.write_setting('dashboard-restart.request',{})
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
 def exit_from_tray(self):
  if self.close():QApplication.instance().quit()
 def bloom_again(self):QTimer.singleShot(0,lambda c=getattr(self,'_bloom_center',None):self.bloom_menu(c))
 def toggle_fullscreen(self):
  self.showNormal() if self.isFullScreen() else self.showFullScreen()

 def open_support(self):
  from support_panel import support_panel
  support_panel(self)

 def open_system(self):
  dlg=InlinePanel(self);dlg.setWindowTitle('Sakura / System');layout=QVBoxLayout(dlg)
  info=QLabel();info.setWordWrap(True);layout.addWidget(info)
  log=QLabel();log.setWordWrap(True);layout.addWidget(log)
  state=Path(os.environ.get('XDG_STATE_HOME',str(Path.home()/'.local/state')))/'sakura'
  def update():
   info.setText('Game Sync: '+('Running' if self.sync_status else 'Offline')+'\nSpotify: '+(self.connect.state.get('device_error') or ('Connected' if self.connect.state.get('time') else 'Connecting'))+'\n'+self.audio_status+'\n'+str(self.sync_status.get('scanner','Scanner offline'))+'\n'+str(self.sync_status.get('rgb','Lighting offline')))
  def logs():
   try:log.setText('\n'.join((state/'update.log').read_text().splitlines()[-12:]))
   except OSError:log.setText('No update log available.')
  def relaunch():
   try:
    subprocess.Popen(['bash',str(Path(__file__).resolve().parent/'run.sh')],start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    self._relaunching=True;dlg.accept();self.close()
   except OSError as e:log.setText(str(e))
  def history():
   panel=InlinePanel(self);panel.setWindowTitle('Notifications');items=QVBoxLayout(panel)
   toggle=QCheckBox('Mirror desktop notifications');toggle.setChecked(self.notifications.enabled);toggle.toggled.connect(lambda value:setattr(self.notifications,'enabled',value));items.addWidget(toggle)
   for app,title,body,stamp,*_ in self.notifications.history:
    label=QLabel(time.strftime('%H:%M',time.localtime(stamp))+'  ·  '+app+'\n'+title+'\n'+body);label.setTextFormat(Qt.TextFormat.PlainText);label.setWordWrap(True);items.addWidget(label)
   panel.exec()
  for label,fn in [('Notifications',history),('Check for updates and relaunch',relaunch),('View update log',logs),('Copy diagnostics',lambda:QApplication.clipboard().setText(info.text()+'\n'+log.text()))]:
   button=QPushButton(label);button.clicked.connect(fn);layout.addWidget(button)
  timer=QTimer(dlg);timer.timeout.connect(update);timer.start(1000);update();dlg.exec();timer.stop()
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
 def read_mobile_control(self):
  try:
   data=json.loads(self.mobile_control_path.read_text())
   return data if isinstance(data,dict) and data.get('owner')=='mobile' else {}
  except (OSError,ValueError,TypeError):
   return {}

 def release_mobile_control(self,reason='manual'):
  state=self.read_mobile_control()
  if not state:return False
  try:
   profile=json.loads((self.sync_root/'dashboard-rgb.json').read_text())
  except (OSError,ValueError):
   profile={}
  if not isinstance(profile,dict):profile={}
  previous=state.get('previous_overrides',{})
  overrides=profile.get('mobile_overrides',{})
  if not isinstance(overrides,dict):overrides={}
  devices=state.get('devices',{})
  if not isinstance(devices,dict):devices={}
  for device in devices:
   if device in previous and previous[device] is not None:
    overrides[device]=previous[device]
   else:
    overrides.pop(device,None)
  if overrides:profile['mobile_overrides']=overrides
  else:profile.pop('mobile_overrides',None)
  try:
   tmp=self.sync_root/'dashboard-rgb.tmp';tmp.write_text(json.dumps(profile,indent=2));tmp.replace(self.sync_root/'dashboard-rgb.json')
   self.mobile_control_path.unlink(missing_ok=True)
  except OSError as exc:
   self.notifications.push_control('RGB device')
   self.chroma_error='RGB control release failed: '+str(exc)
   return False
  self.mobile_control_state={}
  self.mobile_control_track=None
  self.notifications.clear_controls()
  self.notifications.dismiss()
  self.publish_chroma()
  return True

 def refresh_mobile_control(self):
  state=self.read_mobile_control()
  if not state:
   if self.mobile_control_state:
    self.mobile_control_state={}
    self.mobile_control_track=None
    self.notifications.clear_controls()
   return
  track=self.now_playing()
  track_key='|'.join(track)
  if self.mobile_control_state:
   if self.mobile_control_track and track_key and track_key!=self.mobile_control_track:
    self.release_mobile_control('track-skip')
    return
  else:
   self.mobile_control_state=state
   self.mobile_control_track=track_key
   devices=state.get('devices',{})
   if isinstance(devices,dict):
    for device in devices:self.notifications.push_control({'keyboard':'K55 Core RGB','ram':'Corsair Vengeance RGB Pro','mouse':'Corsair Harpoon RGB'}.get(device,device))
 def playing(self):
  if self.local_playing is not None and (self.spotify_target or not self.player.get('device')):return self.local_playing
  return bool(self.player.get('is_playing'))
 def note_visor_direction(self,direction):
  self.visor_direction=direction;self.visor_command_at=time.time()
 def command(self,action,**data):
  if action in ('previous','next'):
   self.release_mobile_control('track-skip')
   self.note_visor_direction(-1 if action=='previous' else 1)
  if action in ('play','pause','previous','next') and self.spotify_target and self.local_playing is not None:
   subprocess.Popen(['playerctl','--player=spotify',action],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   if action in ('play','pause'):self.local_playing=action=='play'
   return
  self.connect.submit(action,**data)
 def open_player(self):
  dlg=InlinePanel(self);dlg.setWindowTitle('Music / Spotify');layout=QFormLayout(dlg)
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
  timer=QTimer(dlg);timer.timeout.connect(update);timer.start(500);update();send('refresh')
  result=dlg.exec();timer.stop()

 def now_playing(self):
  item=self.player.get('item') or {}
  if self.track[0]!='Nothing playing' and (self.local_playing is True or self.spotify_target or not item):return self.track
  return (item.get('name') or self.track[0],', '.join(a.get('name','') for a in item.get('artists',[])) or self.track[1])
 def _precache_queue(self, items):
  for it in items[:5]:
   if self.metadata_stop.is_set():break
   tid=it.get('id');purl=it.get('preview_url')
   if tid and purl:
    try:precache_url(purl,tid)
    except Exception:pass

 def poll_metadata(self):
  while not self.metadata_stop.is_set():
   state=self.connect.state
   if abs(time.time()-state.get('time',0))<45:self.player=state.get('player') or {};self.devices=state.get('devices',[])
   else:self.player={};self.devices=[]
   try:
    raw=subprocess.check_output(['playerctl','--player=spotify','metadata','--format','{{status}}\\n{{title}}\\n{{artist}}\\n{{mpris:artUrl}}'.replace('\\n','\n')],text=True,stderr=subprocess.DEVNULL,timeout=1).splitlines()
    if len(raw)>=3 and raw[1]:
     self.track=(raw[1],raw[2]);self.local_playing=raw[0]=='Playing';self.local_art_url=raw[3] if len(raw)>3 else ''
    else:self.track=('Nothing playing','');self.local_playing=None;self.local_art_url=''
   except (OSError,subprocess.SubprocessError):self.track=('Nothing playing','');self.local_playing=None;self.local_art_url=''
   self.metadata_stop.wait(.25)
 def poll_artwork(self):
  while not self.metadata_stop.is_set():
   self.poll_player();self.metadata_stop.wait(.35)
 def poll_player(self):
  try:
   item=self.player.get('item') or {};images=(item.get('album') or {}).get('images',[]);url=images[0].get('url','') if images else ''
   local_url=self.local_art_url
   if local_url and (self.local_playing is True or self.spotify_target or not url):url=local_url
   if url.startswith('https://open.spotify.com/image/'):url=url.replace('https://open.spotify.com/image/','https://i.scdn.co/image/',1)
   if url and url!=self.art_url and url.startswith(('https://','http://','file://')):
    with urllib.request.urlopen(url,timeout=4) as response:raw=response.read(4000000)
    image=QImage.fromData(raw)
    if not image.isNull():
     small=image.scaled(24,24);colors=[small.pixelColor(x,y) for x in range(24) for y in range(24)];colors.sort(key=lambda c:c.saturationF()*min(1,c.valueF()*2),reverse=True);c=colors[:100];avg=QColor(*(int(sum(getattr(v,k)() for v in c)/len(c)) for k in ('red','green','blue')));h,s,v,_=avg.getHsvF();self.art_accent=QColor.fromHsvF(max(0,h),max(.35,min(.8,s)),.95);self.art=image;self.art_url=url
     buckets={}
     for pixel in colors:
      ph,ps,pv,_=pixel.getHsvF()
      if ph<0 or ps<.25 or pv<.18:continue
      bin=int(ph*18)%18;buckets[bin]=buckets.get(bin,0)+ps*pv
     self.art_palette=[QColor.fromHsvF((k+.5)/18,.95,.95).name() for k in sorted(buckets,key=buckets.get,reverse=True)[:4]]
   if not url:self.art=QImage();self.art_url='';self.art_accent=QColor('#f478d7');self.art_palette=[]
  except (OSError,ValueError,TypeError,KeyError):pass
  def open_effect_maker(self):
   from effect_maker import open_effect_maker
   open_effect_maker(self)
 def open_lighting_studio(self):
  from lighting_studio import open_studio
  open_studio(self)
 def open_rgb_settings(self):
  self.open_settings(1)
 def open_settings(self,index=0):
  dlg=InlinePanel(self);dlg.setWindowTitle('Sakura • Settings');dlg.setMinimumWidth(560)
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
  auto_hide=QCheckBox();auto_hide.setChecked(bool(view.get('game_autohide',True)));dform.addRow('Hide dashboard when a game is on this monitor',auto_hide)
  petals=QCheckBox();petals.setChecked(bool(view.get('petals',True)));dform.addRow('Animated petals',petals)
  visual=QCheckBox();visual.setChecked(bool(view.get('visualiser',True)));dform.addRow('Spotify visualiser',visual)
  adaptive_theme=QCheckBox();adaptive_theme.setChecked(bool(view.get('album_theme',False)));dform.addRow('Colours from album artwork',adaptive_theme)
  bloom_circle=QCheckBox();bloom_circle.setChecked(bool(view.get('bloom_at_circle',False)));dform.addRow('Open blossom at drawn circle centre',bloom_circle)
  fps=QComboBox();fps.addItems(['30 FPS','60 FPS']);fps.setCurrentIndex(0 if view.get('fps',60)==30 else 1);dform.addRow('Refresh rate',fps)
  optional=QWidget();features=QVBoxLayout(optional);tabs.addTab(optional,'Lighting effects')
  heading=QLabel('Sakura Lighting');heading.setStyleSheet('font-size:20px;font-weight:bold;color:#f478d7');features.addWidget(heading)
  desc=QLabel('Standalone RGB controller for your keyboard, both RAM sticks and mouse. Uses the native Sakura RGB Engine when available; legacy mode is also supported.');desc.setWordWrap(True);features.addWidget(desc)
  installed=Path.home()/'.local/share/sakura-lighting/lighting.py'
  package=Path(__file__).resolve().parent/'optional/lighting.py'
  interpreter=Path.home()/'.local/share/sakura-game-sync/venv/bin/python'
  if not interpreter.is_file():interpreter=Path(sys.executable)
  hardware_visualiser=QCheckBox('Enable media-reactive hardware lighting');hardware_visualiser.setChecked(bool(view.get('hardware_visualiser',False)));features.addWidget(hardware_visualiser)
  native_ram=QCheckBox('Enable native RAM lighting (supported Corsair DDR4 controllers)');native_ram.setChecked(bool(view.get('native_ram',False)));features.addWidget(native_ram)
  testing=QWidget();testing_layout=QVBoxLayout(testing);testing_index=tabs.addTab(testing,'Testing')
  testing_button=QPushButton('Open Testing');testing_button.clicked.connect(lambda:tabs.setCurrentIndex(testing_index));features.addWidget(testing_button)
  testing_heading=QLabel('Sakura Lighting — Testing');testing_heading.setStyleSheet('font-size:20px;font-weight:bold;color:#76d6ce');testing_layout.addWidget(testing_heading)
  testing_note=QLabel('Linux development diagnostics and experimental engine controls. Changes take effect after saving Settings.');testing_note.setWordWrap(True);testing_layout.addWidget(testing_note)
  backend_status=QLabel('RGB backend: waiting for lighting status');backend_status.setWordWrap(True);backend_status.setStyleSheet('color:#76d6ce;font-weight:600');testing_layout.addWidget(backend_status)
  verification=QComboBox();verification.addItems(['Full verification — compatibility','Cached verification — experimental']);verification.setCurrentIndex(1 if view.get('rgb_verification')=='cached' else 0);testing_layout.addWidget(QLabel('Native RGB verification'));testing_layout.addWidget(verification)
  verification_hint=QLabel('Cached mode rechecks device identities every 2 seconds and on reconnect. Required protocol replies remain enabled.');verification_hint.setWordWrap(True);testing_layout.addWidget(verification_hint)
  saved_minimal=view.get('rgb_minimal_devices',[])
  minimal_devices=set(k for k in ('keyboard','mouse','ram') if isinstance(saved_minimal,list) and k in saved_minimal)
  critical_button=QPushButton('Critical Engine Settings');critical_button.setStyleSheet('color:#ff9292;font-weight:bold;padding:8px');testing_layout.addWidget(critical_button)
  critical_summary=QLabel();critical_summary.setWordWrap(True);testing_layout.addWidget(critical_summary)
  def refresh_critical():
   critical_summary.setText('Minimal verification: '+(', '.join({'keyboard':'Keyboard','mouse':'Mouse','ram':'Both RAM sticks'}[k] for k in ('keyboard','mouse','ram') if k in minimal_devices) or 'Disabled'))
  def open_critical():
   dialog=QDialog(dlg);dialog.setWindowTitle('Critical Engine Settings');dialog.resize(510,300)
   panel=QVBoxLayout(dialog)
   warning=QLabel('Experimental hardware settings. Minimal verification skips periodic identity reads after a verified connection. Device generation, permissions and required protocol replies remain checked. A device that changes identity without reconnecting may not be detected immediately.');warning.setWordWrap(True);warning.setStyleSheet('color:#ff9292');panel.addWidget(warning)
   controls={}
   for key,label in [('keyboard','Keyboard'),('mouse','Mouse'),('ram','Both RAM sticks')]:
    check=QCheckBox('Minimal verification — '+label);check.setChecked(key in minimal_devices);panel.addWidget(check);controls[key]=check
   reset=QPushButton('Restore safe defaults');reset.clicked.connect(lambda:[check.setChecked(False) for check in controls.values()]);panel.addWidget(reset)
   buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);panel.addWidget(buttons);buttons.rejected.connect(dialog.reject)
   def confirm():
    selected={k for k,check in controls.items() if check.isChecked()}
    if selected-minimal_devices:
     labels=', '.join({'keyboard':'Keyboard','mouse':'Mouse','ram':'Both RAM sticks'}[k] for k in ('keyboard','mouse','ram') if k in selected-minimal_devices)
     if QMessageBox.warning(dialog,'Confirm experimental verification','Enable minimal verification for '+labels+'? Other devices keep their normal verification setting.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
    minimal_devices.clear();minimal_devices.update(selected);refresh_critical();dialog.accept()
   buttons.accepted.connect(confirm);dialog.exec()
  critical_button.clicked.connect(open_critical);refresh_critical()
  chroma_effect=QComboBox();chroma_effect.addItems(['Spectrum','Bass shockwave','Centre ripple','Custom path','Canvas ripple','Volume-paced ripple','Ambient flow','Album palette','Automatic']);chroma_effect.setCurrentText(view.get('chroma_effect') if view.get('chroma_effect') in ('Spectrum','Bass shockwave','Centre ripple','Custom path','Canvas ripple','Volume-paced ripple','Ambient flow','Album palette','Automatic') else 'Spectrum');features.addWidget(QLabel('Media lighting effect'));features.addWidget(chroma_effect)
  ripple_speed=QSlider(Qt.Orientation.Horizontal);ripple_speed.setRange(25,200);ripple_speed.setValue(round(100*float(view.get('ripple_duration',.75))))
  ripple_label=QLabel();ripple_speed.valueChanged.connect(lambda v:ripple_label.setText(f'Ripple travel time: {v/100:.2f} s (left = faster)'));ripple_label.setText(f'Ripple travel time: {ripple_speed.value()/100:.2f} s (left = faster)');features.addWidget(ripple_label);features.addWidget(ripple_speed)
  sensitivity=QSlider(Qt.Orientation.Horizontal);sensitivity.setRange(25,200);sensitivity.setValue(round(100*float(view.get('chroma_sensitivity',1.0))));sensitivity_label=QLabel();sensitivity.valueChanged.connect(lambda v:sensitivity_label.setText(f'Lighting sensitivity: {v}% (higher = reacts to quieter audio)'));sensitivity_label.setText(f'Lighting sensitivity: {sensitivity.value()}% (higher = reacts to quieter audio)');features.addWidget(sensitivity_label);features.addWidget(sensitivity)
  studio_button=QPushButton('Open Lighting Studio');features.addWidget(studio_button)
  studio_button.clicked.connect(self.open_lighting_studio)
  path_button=QPushButton('Edit custom lighting path');features.addWidget(path_button)
  def edit_light_path():
   from PySide6.QtWidgets import QListWidget,QHBoxLayout
   root=Path.home()/'.config/sakura-lighting';target=root/'light-path.json'
   labels={'keyboard':'Keyboard','mouse':'Mouse','ram1':'RAM 1','ram2':'RAM 2'}
   try:counts=json.loads((root/'path-devices.json').read_text())
   except (OSError,ValueError):counts={}
   try:segments=json.loads(target.read_text())
   except (OSError,ValueError):segments=[dict(device=k,start=0,end=0,reverse=False) for k in labels]
   if not isinstance(segments,list):segments=[]
   segments=[x for x in segments if isinstance(x,dict) and x.get('device') in labels]
   editor=QDialog(dlg);editor.setWindowTitle('Sakura Lighting Path Editor');editor.resize(550,480)
   outer=QVBoxLayout(editor)
   note=QLabel('Build a continuous path across devices. Select a device and LED range, then add it to the path. LED numbers use hardware order. Zero to zero selects the entire device.');note.setWordWrap(True);outer.addWidget(note)
   if not counts:
    note2=QLabel('Enable media lighting first to discover actual LED counts. Whole-device paths can still be saved now.');note2.setWordWrap(True);outer.addWidget(note2)
   listing=QListWidget();outer.addWidget(listing)
   def redraw(index=-1):
    listing.clear()
    for j,item in enumerate(segments):
     first=item.get('start',0);last=item.get('end',0)
     detail='All LEDs' if first==last==0 else f'LED {first} to {last}'
     listing.addItem(f"{j+1}. {labels[item['device']]} — {detail}"+(' (reversed)' if item.get('reverse') else ''))
    if 0<=index<len(segments):listing.setCurrentRow(index)
   form=QFormLayout();outer.addLayout(form)
   device=QComboBox()
   for k,label in labels.items():device.addItem(label+(' — '+str(counts[k])+' LEDs' if k in counts else ''),k)
   form.addRow('Device',device)
   first=QSpinBox();last=QSpinBox()
   def limits():
    n=max(0,int(counts.get(device.currentData(),0)))
    for spin in (first,last):spin.setRange(0,n);spin.setValue(0)
   device.currentIndexChanged.connect(limits);limits()
   form.addRow('First LED (0 = all)',first);form.addRow('Last LED (0 = all)',last)
   reverse=QCheckBox('Reverse this section');form.addRow(reverse)
   controls=QHBoxLayout();outer.addLayout(controls)
   def add_section():
    if (first.value()==0)!=(last.value()==0):
     QMessageBox.warning(editor,'LED range','Select two LED numbers or set both to zero.');return
    if len(segments)>=128:return
    segments.append(dict(device=device.currentData(),start=first.value(),end=last.value(),reverse=reverse.isChecked()));redraw(len(segments)-1)
   def move(delta):
    i=listing.currentRow();j=i+delta
    if 0<=i<len(segments) and 0<=j<len(segments):
     segments[i],segments[j]=segments[j],segments[i];redraw(j)
   def remove():
    i=listing.currentRow()
    if 0<=i<len(segments):segments.pop(i);redraw(min(i,len(segments)-1))
   for label,fn in [('Add section',add_section),('Move up',lambda:move(-1)),('Move down',lambda:move(1)),('Remove',remove)]:
    button=QPushButton(label);button.clicked.connect(fn);controls.addWidget(button)
   actions=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);outer.addWidget(actions)
   def save_path():
    if not segments:
     QMessageBox.warning(editor,'Empty path','Add at least one section.');return
    try:
     root.mkdir(parents=True,exist_ok=True);tmp=target.with_suffix('.tmp');tmp.write_text(json.dumps(segments,indent=2));tmp.replace(target)
    except OSError as exc:QMessageBox.warning(editor,'Cannot save path',str(exc));return
    chroma_effect.setCurrentText('Custom path');editor.accept()
   actions.accepted.connect(save_path);actions.rejected.connect(editor.reject);redraw();editor.exec()
  path_button.clicked.connect(edit_light_path)
  chroma_rate=QComboBox();chroma_rate.addItems(['30 FPS — compatibility','60 FPS — low latency']);chroma_rate.setCurrentIndex(1 if view.get('chroma_rate',30)==60 else 0);features.addWidget(chroma_rate)
  room_sync=QCheckBox('Sync room lights with Chroma (album colours and audio)');room_sync.setChecked(bool(view.get('room_sync',False)));features.addWidget(room_sync)
  room_device=QLineEdit(str(view.get('room_device','bulb,cupboard')));features.addWidget(QLabel('Lightctl device names (comma-separated)'));features.addWidget(room_device)
  room_status=QLabel(self.room_status);room_status.setWordWrap(True);features.addWidget(room_status)
  room_timer=QTimer(dlg);room_timer.timeout.connect(lambda:room_status.setText(self.room_status));room_timer.start(500)
  chroma_visor=QCheckBox('Visor sweep on colour changes');chroma_visor.setChecked(bool(view.get('chroma_visor',True)));features.addWidget(chroma_visor)
  visor_challenge=QCheckBox('Visor Challenge — reaction minigame (optional)');visor_challenge.setChecked(bool(view.get('visor_challenge',False)));features.addWidget(visor_challenge)
  calibration_root=Path.home()/'.config/sakura-lighting'
  calibration_file=calibration_root/'visor-zones.json'
  def calibrated():
   try:
    data=json.loads(calibration_file.read_text());keys=data.get('keys',[])
    return data.get('schema')==1 and len(keys)==10 and all(isinstance(k,list) and k for k in keys)
   except (OSError,ValueError,TypeError,AttributeError):return False
  def calibrate():
   if not self.display_options.get('hardware_visualiser',False):
    QMessageBox.information(dlg,'Zone calibration','Enable media-reactive hardware lighting, save Settings, then reopen Settings and enable Visor Challenge.')
    return False
   from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPushButton
   import uuid
   token=uuid.uuid4().hex;groups=[set() for _ in range(10)];zone=0;ack=None
   request=calibration_root/'visor-calibration-request.json';reply=calibration_root/'visor-calibration-status.json'
   calibration_root.mkdir(parents=True,exist_ok=True)
   def atomic(path,data):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(data));tmp.replace(path)
   class CalibrationDialog(QDialog):
    def keyPressEvent(self,event):
     if event.isAutoRepeat():return
     if ack is None:return
     # Qt on Linux reports XKB native scan codes (evdev + 8).
     code=int(event.nativeScanCode())-8
     if 0<code<768:
      groups[zone].add(code);label.setText(f'Zone {zone+1}/10 — {len(groups[zone])} keys registered')
      advance.setEnabled(True)
     event.accept()
   page=CalibrationDialog(dlg);page.setWindowTitle('Sakura — Visor zone calibration');page.resize(520,240)
   panel=QVBoxLayout(page);panel.addWidget(QLabel('Press all keys in the white zone, then click Next using your mouse.'))
   label=QLabel('Waiting for zone 1…');label.setWordWrap(True);panel.addWidget(label)
   advance=QPushButton('Next zone');advance.setEnabled(False);panel.addWidget(advance)
   cancel=QPushButton('Cancel');panel.addWidget(cancel);cancel.clicked.connect(page.reject)
   for button in (advance,cancel):button.setFocusPolicy(Qt.FocusPolicy.NoFocus);button.setAutoDefault(False)
   def refresh():
    nonlocal ack
    try:
     atomic(request,dict(token=token,zone=zone,expires=time.time()+3))
     try:result=json.loads(reply.read_text())
     except (OSError,ValueError):return
     if result.get('token')!=token or result.get('zone')!=zone:return
     if result.get('error'):
      label.setText(result['error']);advance.setEnabled(False);ack=None;return
     if ack is None:ack=result;label.setText(f'Zone {zone+1}/10 — press every white key')
    except OSError as exc:label.setText(str(exc));advance.setEnabled(False);ack=None
   def next_zone():
    nonlocal zone,ack
    if ack is None or not groups[zone]:return
    if zone==9:
     try:atomic(calibration_file,dict(schema=1,keyboard=ack['keyboard'],serial=ack['serial'],keys=[sorted(g) for g in groups]))
     except (OSError,KeyError) as exc:label.setText(str(exc));return
     page.accept();return
    zone+=1;ack=None;advance.setEnabled(False);advance.setText('Finish calibration' if zone==9 else 'Next zone');label.setText(f'Waiting for zone {zone+1}…');refresh()
   advance.clicked.connect(next_zone)
   heartbeat=QTimer(page);heartbeat.timeout.connect(refresh);heartbeat.start(250);refresh()
   try:return page.exec()==QDialog.DialogCode.Accepted
   finally:
    heartbeat.stop();request.unlink(missing_ok=True);reply.unlink(missing_ok=True)
  def challenge_toggled(enabled):
   if enabled and not calibrated() and not calibrate():
    visor_challenge.blockSignals(True);visor_challenge.setChecked(False);visor_challenge.blockSignals(False)
  visor_challenge.toggled.connect(challenge_toggled)
  recalibrate=QPushButton('Calibrate Visor zones');features.addWidget(recalibrate)
  recalibrate.clicked.connect(lambda:calibrate())
  if visor_challenge.isChecked() and not calibrated():visor_challenge.setChecked(False)
  challenge_hint=QLabel('Requires Chroma, individually named keyboard LEDs and existing read access to the K55 keyboard. Only checks a target key for 600 ms after a track skip; normal typing is not blocked.');challenge_hint.setWordWrap(True);features.addWidget(challenge_hint)
  chroma_adaptive=QCheckBox('Adaptive audio sensitivity');chroma_adaptive.setChecked(bool(view.get('chroma_adaptive',True)));features.addWidget(chroma_adaptive)
  reactive_hint=QLabel('Automatically runs Sakura Lighting in the background. Keyboard, RAM and mouse react to local Spotify audio; album colours are used when enabled.');reactive_hint.setWordWrap(True);features.addWidget(reactive_hint)
  feature_status=QLabel();feature_status.setWordWrap(True);features.addWidget(feature_status)
  reactive_status=QLabel();reactive_status.setWordWrap(True);testing_layout.addWidget(reactive_status)
  def refresh_reactive():
   if not self.display_options.get('hardware_visualiser',False):backend_status.setText('Media RGB backend: inactive');reactive_status.setText('Media lighting is disabled');return
   try:
    state=json.loads((Path.home()/'.config/sakura-lighting/visualiser-status.json').read_text())
    if abs(time.time()-state['heartbeat'])<3:
     backends=state.get('backends',{})
     names={'keyboard':'Keyboard','mouse':'Mouse','ram1':'RAM 1','ram2':'RAM 2'}
     backend_status.setText('RGB backend: '+state.get('backend_mode','Unknown')+'\n'+'\n'.join(label+': '+backends.get(key,'Not active') for key,label in names.items()))
     reactive_status.setText(state['status']);return
   except (OSError,ValueError,KeyError,TypeError):pass
   backend_status.setText('RGB backend: waiting for live status')
   reactive_status.setText(self.chroma_error or 'Starting media lighting / waiting for hardware')
  testing_layout.addStretch()
  reactive_timer=QTimer(dlg);reactive_timer.timeout.connect(refresh_reactive);reactive_timer.start(500);refresh_reactive()
  install_btn=QPushButton('Install / update Sakura Lighting');launch_btn=QPushButton('Open Sakura Lighting');remove_btn=QPushButton('Uninstall Sakura Lighting')
  def refresh_feature():
   feature_status.setText('Installed' if installed.is_file() else 'Not installed');launch_btn.setEnabled(installed.is_file());remove_btn.setEnabled(installed.is_file())
  def manage_feature(action):
   try:
    result=subprocess.run([str(interpreter),str(package),action],capture_output=True,text=True,timeout=10,check=True)
    refresh_feature()
   except (OSError,subprocess.SubprocessError) as e:feature_status.setText(str(e))
  def launch_feature():
   try:subprocess.Popen([str(interpreter),str(installed)],start_new_session=True)
   except OSError as e:feature_status.setText(str(e))
  install_btn.clicked.connect(lambda:manage_feature('--install'));launch_btn.clicked.connect(launch_feature)
  def remove_feature():
   if QMessageBox.question(dlg,'Uninstall Sakura Lighting','Close Sakura Lighting first. Remove its application files? Your saved profile will be retained.')==QMessageBox.StandardButton.Yes:manage_feature('--uninstall')
  remove_btn.clicked.connect(remove_feature)
  for b in (install_btn,launch_btn,remove_btn):features.addWidget(b)
  features.addStretch();refresh_feature()
  visible_tabs=(1,3,4) if index in (1,3,4) else (index,)
  for tab_index in range(tabs.count()):tabs.setTabVisible(tab_index,tab_index in visible_tabs)
  tabs.setCurrentIndex(index)
  mode=QComboBox();mode.addItems(['Automatic game effects','Manual static colour','Off (release control)'])
  mode.setCurrentIndex({'auto':0,'manual':1,'off':2}.get(profile.get('chroma_previous_mode',profile.get('mode')),0 if legacy.get('rgb_enabled',False) else 2));form.addRow('Lighting mode',mode)
  mode.setEnabled(not hardware_visualiser.isChecked());hardware_visualiser.toggled.connect(lambda enabled:mode.setEnabled(not enabled))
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
  for key,label in [('keyboard','Keyboard'),('ram','Both RAM sticks'),('mouse','Harpoon mouse')]:
   box=QCheckBox(label);box.setChecked(bool(profile.get(key,legacy.get('rgb_'+key,True))));checks[key]=box;layout.addWidget(box)
  hint=QLabel('Automatic mode follows game detection. Manual mode overrides game lighting only. Brightness 0 turns selected LEDs black; Off releases control.');hint.setWordWrap(True);layout.addWidget(hint)
  buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(dlg.accept);buttons.rejected.connect(dlg.reject);outer.addWidget(buttons)
  result=dlg.exec()
  if result==2:self.open_sync_settings();return
  if result==3:self.open_profiles();return
  if result==4:self.editor.toggle();return
  if result!=QDialog.DialogCode.Accepted:return
  selected_mode=('auto','manual','off')[mode.currentIndex()]
  data=dict(mode='off' if hardware_visualiser.isChecked() else selected_mode,brightness=brightness.value())
  if hardware_visualiser.isChecked():data['chroma_previous_mode']=selected_mode
  data.update({k:[v.red(),v.green(),v.blue()] for k,v in colors.items()});data.update({k:v.isChecked() for k,v in checks.items()})
  try:
   self.sync_root.mkdir(parents=True,exist_ok=True);tmp=self.sync_root/'dashboard-rgb.tmp';tmp.write_text(json.dumps(data,indent=2));tmp.replace(self.sync_root/'dashboard-rgb.json')
   game={k:v.isChecked() for k,v in controls.items()};game.update(combat=combat.text().strip(),device=device.currentText().strip(),threshold=threshold.value())
   self.write_setting('dashboard-game.request',game)
   self.write_setting('dashboard-display.json',dict(self.display_options,sounds_enabled=sounds_enabled.isChecked(),sounds_volume=sounds_volume.value(),petals=petals.isChecked(),game_autohide=auto_hide.isChecked(),visualiser=visual.isChecked(),fps=30 if fps.currentIndex()==0 else 60,album_theme=adaptive_theme.isChecked(),bloom_at_circle=bloom_circle.isChecked(),hardware_visualiser=hardware_visualiser.isChecked(),native_ram=native_ram.isChecked(),chroma_effect=chroma_effect.currentText(),ripple_duration=ripple_speed.value()/100,chroma_sensitivity=sensitivity.value()/100,chroma_rate=60 if chroma_rate.currentIndex()==1 else 30,rgb_verification='cached' if verification.currentIndex()==1 else 'full',rgb_minimal_devices=sorted(minimal_devices),chroma_adaptive=chroma_adaptive.isChecked(),chroma_visor=chroma_visor.isChecked(),visor_challenge=visor_challenge.isChecked(),room_sync=room_sync.isChecked(),room_device=room_device.text().strip() or 'bulb,cupboard'));self.load_display();self.publish_chroma()
  except OSError as e:QMessageBox.warning(self,'RGB settings',str(e))
  if not self.sync_status:self.sync_started=False;self.ensure_sync()
 def write_setting(self,name,data):
  self.sync_root.mkdir(parents=True,exist_ok=True)
  tmp=self.sync_root/(name+'.tmp');tmp.write_text(json.dumps(data,indent=2));tmp.replace(self.sync_root/name)
 def load_display(self):
  try:v=json.loads((self.sync_root/'dashboard-display.json').read_text())
  except (OSError,ValueError):v={}
  self.display_options=v if isinstance(v,dict) else {}
  self.timer.setInterval(33 if self.display_options.get('fps')==30 else 16)
 def discover_spotify(self):
  try:
   def pulse(kind):
    return json.loads(subprocess.check_output(['pactl','-f','json','list',kind],text=True,stderr=subprocess.DEVNULL,timeout=2))
   streams=pulse('sink-inputs')
   candidates=[]
   for stream in streams:
    props=stream.get('properties',{})
    binary=str(props.get('application.process.binary','')).lower()
    name=str(props.get('application.name','')).lower()
    appid=str(props.get('application.id','')).lower()
    if binary=='spotify' or name=='spotify' or appid=='com.spotify.client':candidates.append(stream)
   if not candidates:return None
   stream=next((v for v in candidates if not v.get('corked',False)),candidates[0])
   sink=next((v for v in pulse('sinks') if str(v.get('index'))==str(stream.get('sink'))),None)
   if not sink:return None
   monitor=sink.get('monitor_source_name') or sink.get('name','')+'.monitor'
   return (str(stream['index']),monitor)
  except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):return None
 def start_capture(self):
  if not self.spotify_target:return
  index,source=self.spotify_target
  self.capture_target=self.spotify_target
  self.next_capture=time.monotonic()+3
  self.capture.start('parec',['--raw','--format=s16le',f'--rate={RATE}','--channels=2','--latency-msec=25','--device='+source,'--monitor-stream='+index])
  self.audio_status='Spotify audio • local capture'

 def audio(self):
  self.spectrum.feed(bytes(self.capture.readAllStandardOutput()))

 def audio_error(self):
  message=bytes(self.capture.readAllStandardError()).decode(errors='replace').strip()
  if message:self.audio_status='Spotify capture: '+message.splitlines()[-1];sys.stderr.write(message+'\n')

 def update_spectrum(self):
  if not (self.display_options.get('visualiser',True) or self.display_options.get('hardware_visualiser',False)):
   if self.capture.state()!=QProcess.NotRunning:self.capture.kill()
   self.spectrum.reset();self.bars=[0]*80;self.audio_status='Visualiser disabled';return
  if self.spotify_target!=self.capture_target:
   if self.capture.state()!=QProcess.NotRunning:
    self.capture.kill()
    return
   self.capture_target=self.spotify_target
   self.spectrum.reset()
   self.next_capture=0.
  if self.capture.state()==QProcess.NotRunning:
   if self.spotify_target and time.monotonic()>=self.next_capture:self.start_capture()
   elif not self.spotify_target:self.audio_status='Waiting for Spotify audio'
  self.bars=self.spectrum.tick()

 def stop_game_sync_on_exit(self):
  if getattr(self,'_relaunching',False):return
  pid=self.sync_status.get('pid')
  if not isinstance(pid,int) and self.sync_process is not None and self.sync_process.poll() is None:pid=self.sync_process.pid
  if isinstance(pid,int) and pid>0:
   try:self.write_setting('dashboard-quit.request',dict(pid=pid,time=time.time()))
   except OSError:pass
 def closeEvent(self, event):
  if getattr(self,'_closing_sakura',False):event.ignore();return
  self._closing_sakura=True
  self.api.stop()
  self.media_direction.close()
  self.hide();self.sounds.shutdown()
  QApplication.instance().setQuitOnLastWindowClosed(True)
  if self.tray:self.tray.hide()
  self.metadata_stop.set()
  self.support_reply_monitor.close()
  self.notifications.close()
  self.media_bridge.stop();self.discord.disconnect();self.connect.closed=True
  self.stop_game_sync_on_exit()
  self.sync_timer.stop()
  self.audio_timer.stop()
  self.chroma_timer.stop()
  self.chroma_socket.close()
  self.room_stop.set()
  if getattr(self,'lyrics_window',None):self.lyrics_window.close()
  try:self.write_setting('dashboard-chroma.json',dict(enabled=False,heartbeat=time.time()))
  except OSError:pass
  if self.chroma_process and self.chroma_process.poll() is None:
   try:self.chroma_process.wait(timeout=.8)
   except subprocess.TimeoutExpired:self.chroma_process.terminate()
  if self.capture.state() != QProcess.NotRunning:
   self.capture.kill()
   self.capture.waitForFinished(500)
  super().closeEvent(event)

 def poll(self):
  while not self.metadata_stop.is_set():
   self.spotify_target=self.discover_spotify()
   def cmd(a):
    try:return subprocess.check_output(a,text=True,stderr=subprocess.DEVNULL,timeout=2).strip()
    except Exception:return ''
   gpu=cmd(['nvidia-smi','--query-gpu=utilization.gpu,temperature.gpu','--format=csv,noheader,nounits']).split(','); temps=psutil.sensors_temperatures(); cpu=next((v.current for k,vs in temps.items() for v in vs if v.label=='Tctl'),None); self.stats=(psutil.cpu_percent(),psutil.virtual_memory().percent, f'{cpu:.0f}°C' if cpu is not None else '—', (' / '.join(x.strip() for x in gpu)+'°C') if len(gpu)==2 else '—'); self.metadata_stop.wait(2)
 def open_lyrics(self):
  panel=getattr(self,'lyrics_window',None)
  if panel is not None:
   self.lyrics_window=None;panel.close();self.update();return
  panel=LyricsWindow(self);self.lyrics_window=panel
  self.update()
 def mousePressEvent(self,e):
  if self.editor.active:
   if e.button()==Qt.MouseButton.LeftButton:
    if self.settings_hit.contains(e.position()):self.bloom_menu()
    else:self.editor.press(e.position())
   return
  if e.button()==Qt.MouseButton.LeftButton and self.notifications.hit.contains(e.position()):
   if self.notifications.control_device() is not None:self.release_mobile_control('notification')
   else:self.notifications.dismiss()
   self.update();return
  if any(isinstance(c,InlinePanel) and c.isVisible() for c in self.children()):return
  if self.responsive():
   for action,rect in self.hit_regions.items():
    if rect.contains(e.position()):
     if action=='settings':self.bloom_menu()
     elif action=='connections':self.open_player()
     elif action=='discord':self.open_discord()
     elif action=='media':self.open_media()
     elif action=='toggle':self.command('pause' if self.playing() else 'play')
     else:self.command(action)
     return
   return
  x=e.position().x()*1920/max(1,self.width());y=e.position().y()*720/max(1,self.height())
  if e.button()==Qt.MouseButton.RightButton:self.circle_points=[(x,y)]
  elif 1120<=x<=1260 and 640<=y<=695:self.open_media()
  elif math.hypot(x-1850,y-665)<32:self.bloom_menu()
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
  if len(pts)<8:return
  cx=sum(x for x,y in pts)/len(pts);cy=sum(y for x,y in pts)/len(pts);r=[math.hypot(x-cx,y-cy) for x,y in pts];avg=sum(r)/len(r)
  angles=[math.atan2(y-cy,x-cx) for x,y in pts];travel=sum(math.atan2(math.sin(b-a),math.cos(b-a)) for a,b in zip(angles,angles[1:]))
  if 40<avg<360 and abs(travel)>4.1 and max(r)-min(r)<avg*1.15 and math.dist(pts[0],pts[-1])<avg*.95:self.bloom_menu((cx*self.width()/1920,cy*self.height()/720) if self.display_options.get('bloom_at_circle',False) else None)
 def paintEvent(self,e):
  self.editor.begin()
  target=self.theme_target()
  if self.responsive():
   self.accent=QColor(*(round(a+(b-a)*.10) for a,b in zip(self.accent.getRgb()[:3],target.getRgb()[:3])));paint_responsive(self)
   return
  p=QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.scale(self.width()/1920,self.height()/720); g=QLinearGradient(0,0,1920,720); self.accent=QColor(*(round(a+(b-a)*.10) for a,b in zip(self.accent.getRgb()[:3],target.getRgb()[:3])));g.setColorAt(0,QColor('#100b20'));g.setColorAt(1,self.accent.darker(430) if self.game_profile or self.display_options.get('album_theme',False) else QColor('#32132e'));p.fillRect(QRectF(0,0,1920,720),g)
  def text(x,y,w,h,s,size,color='#f5d9ef',weight=400):
   p.setPen(QColor(color));f=QFont('Sans Serif',size);f.setWeight(QFont.Weight(weight));p.setFont(f);p.drawText(QRectF(x,y,w,h),Qt.AlignVCenter|Qt.AlignLeft,p.fontMetrics().elidedText(str(s),Qt.ElideRight,int(w)))
  p.setPen(Qt.NoPen)
  for i,(x,y,v) in enumerate(self.petals if (self.game_profile.get('petals') if self.game_profile.get('petals') is not None else self.display_options.get('petals',True)) else []):
   petal=QColor(self.accent);petal.setAlpha(45);p.setBrush(petal);p.save();p.translate(x,y);p.rotate(y/4);p.drawEllipse(QRectF(-5,-2,10,4));p.restore();self.petals[i]=((x+v*.4)%1920,(y+v)%720,v)
  text(70,40,900,55,'桜  /  SAKURA',23,self.accent,500)
  with self.editor.section(p,'clock',QRectF(1300,14,550,76)):
   text(1300,14,550,76,time.strftime('%H:%M'),46)
  with self.editor.section(p,'artwork',QRectF(70,150,200,200)) as artwork_map:
   if not self.art.isNull():p.drawImage(QRectF(70,150,200,200),self.art)
   else:p.fillRect(QRectF(70,150,200,200),QColor('#39253e'))
  title,artist=self.now_playing()
  with self.editor.section(p,'track',QRectF(300,195,880,130)) as track_map:
   text(300,195,880,90,title,40);text(300,280,880,45,artist,23,'#c393cc')
  with self.editor.section(p,'playback',QRectF(300,330,880,60)) as playback_map:
   p.setBrush(QColor('#f5d9ef'));p.setPen(Qt.NoPen)
   for x,direction in ((335,-1),(495,1)):
    path=QPainterPath();path.moveTo(x-12*direction,348);path.lineTo(x+9*direction,360);path.lineTo(x-12*direction,372);path.closeSubpath();p.drawPath(path);p.drawRoundedRect(QRectF(x+11*direction-2,348,4,24),1,1)
   if self.playing():
    p.drawRoundedRect(QRectF(405,347,7,26),2,2);p.drawRoundedRect(QRectF(419,347,7,26),2,2)
   else:
    path=QPainterPath();path.moveTo(405,345);path.lineTo(430,360);path.lineTo(405,375);path.closeSubpath();p.drawPath(path)
   text(550,330,630,60,(self.player.get('device') or {}).get('name','Spotify devices'),18,self.accent)
  self.hit_regions={a:playback_map.mapRect(QRectF(*r)) for a,r in [('previous',(300,330,70,60)),('toggle',(380,330,70,60)),('next',(460,330,70,60)),('connections',(550,330,630,60))]}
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
  entries=[('CPU',self.stats[0],self.stats[2]),('GPU',float(gpu.group(1)) if gpu else None,gpu.group(2) if gpu else ''),('MEMORY',self.stats[1],'')]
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
  if not sync:text(70,645,1100,35,'Game Sync offline',13,'#a982b5')
  text(1120,640,140,45,'MEDIA ↗',18,self.accent)
  text(1300,640,470,45,time.strftime('%A  •  %d %B'),16,'#a982b5')
  self.settings_hit=p.transform().mapRect(paint_settings_petal(p,1850,665,22,self.accent))
  slot=QRectF(70,515,1080,80) if lyrics else QRectF(1300,420,500,120)
  slot=p.transform().mapRect(slot)
  p.resetTransform();self.notifications.paint(p,slot,self.accent,self.editor)
  p.scale(self.width()/1920,self.height()/720)
  self.editor.overlay(p,self.accent)
  if self.circle_points:
   p.setPen(QPen(self.accent,2))
   for a,b in zip(self.circle_points,self.circle_points[1:]):p.drawLine(QPointF(*a),QPointF(*b))
app=QApplication(sys.argv);w=Dashboard();w.show();sys.exit(app.exec())

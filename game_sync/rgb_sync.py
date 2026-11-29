"""Windows RGB rendering with independent latest-frame output workers."""
import math,time,threading,json,os
from pathlib import Path
from PySide6.QtCore import QObject,Signal

ROOT=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Sakura'/'state'

def connect_sdk(factory):
 for port in (6742,6743):
  try:return factory('127.0.0.1',port),port
  except Exception:continue
 return None,None

class Output:
 def __init__(self,kind,selection):
  self.kind=kind;self.selection=selection;self.cv=threading.Condition();self.frame=None;self.stopped=False;self.status='Connecting';self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
 def submit(self,frame):
  with self.cv:self.frame=frame;self.cv.notify()
 def stop(self):
  with self.cv:self.stopped=True;self.cv.notify()
 def run(self):
  client=None;native=None;devices=[];last=None;retry=0.;last_write=0.
  try:
   while True:
    with self.cv:
     self.cv.wait(.10)
     if self.stopped:return
     frame=self.frame
    if frame is None:continue
    now=time.monotonic()
    if now<retry:continue
    try:
     if self.kind!='sdk':
      if native is None:
       from windows_native_rgb import NativeHID
       native=NativeHID(self.kind)
      colors=frame[self.kind]
      if colors!=last or (self.kind=='keyboard' and now-last_write>.15):
       native.write(colors);last=colors;last_write=now
      self.status='Native '+self.kind+' active'
     else:
      if client is None:
       from openrgb import OpenRGBClient
       client,port=connect_sdk(OpenRGBClient)
       if client is None:raise OSError('OpenRGB SDK unavailable (6742/6743)')
       detected=len(client.devices)
       devices=[(d,{5:'keyboard',1:'ram',6:'mouse'}[int(d.type)]) for d in client.devices if int(d.type) in (5,1,6) and {5:'keyboard',1:'ram',6:'mouse'}[int(d.type)] in self.selection and d.leds]
       self.status=f'OpenRGB: {len(devices)} selected devices; {detected} detected; port {port}'
      if frame!=last:
       from openrgb.utils import RGBColor
       for dev,key in devices:
        colors=frame[key];dev.set_colors([RGBColor(*colors[min(len(colors)-1,i*len(colors)//len(dev.leds))]) for i in range(len(dev.leds))],fast=True)
       last=frame
    except Exception as exc:
     self.status=self.kind+': '+str(exc);retry=now+3;last=None
     if native:native.close();native=None
     if client:
      try:client.disconnect()
      except Exception:pass
      client=None
  finally:
   if native:native.close()
   if client:
    try:client.disconnect()
    except Exception:pass

class RGBSync(QObject):
 report=Signal(str)
 def __init__(self,parent=None):
  super().__init__(parent);self.state=(False,False,True,True,True,False,{});self.stop=threading.Event()
  threading.Thread(target=self.run,daemon=True).start()
 def update(self,enabled,locked,keyboard,ram,mouse,scanning=True,profile=None):
  self.state=(enabled,locked,keyboard,ram,mouse,scanning,profile or {})
 def run(self):
  workers=[];retired=[];previous=None;mix=0.;base=(244.,120.,215.);last_status='';packet={};checked=0.;last_packet=0.;rate=30
  try:
   while not self.stop.wait(1/rate):
    enabled,locked,keyboard,ram,mouse,scanning,profile=self.state;now=time.monotonic()
    if now-checked>=.025:
     checked=now
     try:
      path=ROOT/'dashboard-chroma.json';stamp=path.stat().st_mtime_ns
      if stamp!=last_packet:packet=json.loads(path.read_text());last_packet=stamp
     except (OSError,ValueError):pass
    chroma=enabled and profile.get('mode')=='chroma' and packet.get('enabled') is True and 0<=time.time()-packet.get('heartbeat',0)<2
    rate=60 if chroma and packet.get('rate')==60 else 30
    selected=tuple(k for k,on in [('keyboard',keyboard),('ram',ram),('mouse',mouse)] if on)
    direct=tuple(k for k in selected if k in ('keyboard','mouse') and profile.get('native_hid',False))
    selection=(selected,direct) if enabled else ((),())
    if selection!=previous:
     for worker in workers:worker.stop()
     retired.extend(workers);workers=[];previous=selection
    retired=[w for w in retired if w.thread.is_alive()]
    if enabled and not workers and not retired:
     for k in direct:workers.append(Output(k,()))
     sdk=tuple(k for k in selected if k not in direct)
     if sdk:workers.append(Output('sdk',sdk))
    if not enabled:
     status='RGB sync off'
    else:
     locked=locked and profile.get('mode','auto')=='auto'
     mix+=((1. if locked else 0.)-mix)*.35
     pulse=(1+math.sin(now*math.tau/2.4))/2
     target=profile.get('manual',(244,120,215)) if profile.get('mode')=='manual' else profile.get('scanning',(179,108,255)) if scanning else profile.get('idle',(244,120,215))
     if chroma:target=packet.get('color',target)
     base=tuple(a+(b-a)*.35 for a,b in zip(base,target))
     brightness=profile.get('brightness',100)/100
     rgb=tuple(max(0,min(255,round((a*(1-mix)+b*mix*(.4+.6*pulse))*brightness))) for a,b in zip(base,profile.get('combat',(240,24,134))))
     bars=packet.get('bars',[]) if chroma else []
     def colors(n):
      if not bars:return tuple(rgb for _ in range(n))
      result=[]
      for i in range(n):
       band=bars[i*len(bars)//n:(i+1)*len(bars)//n] or bars
       energy=max(0.,min(1.,max(band)));result.append(tuple(round(v*(.08+.92*energy)) for v in rgb))
      return tuple(result)
     frame={'keyboard':colors(10),'ram':colors(10),'mouse':colors(1)}
     if profile.get('mode')=='chroma' and not chroma:
      frame={k:tuple((0,0,0) for _ in v) for k,v in frame.items()}
     for worker in workers:worker.submit(frame)
     status=' | '.join(w.status for w in workers) or 'Waiting for RGB output'
    if status!=last_status:self.report.emit(status);last_status=status
  finally:
   for w in workers:w.stop()

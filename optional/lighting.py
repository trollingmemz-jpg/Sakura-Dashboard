"""Sakura Lighting: standalone user-space RGB controller."""
import sys, os, json, math, time, colorsys, stat, shutil, threading, fcntl, socket, random, re, struct, select, traceback, logging
from pathlib import Path
HOME=Path.home()
LOG=HOME/'.config/sakura-lighting'
LOG.mkdir(parents=True,exist_ok=True)
logging.basicConfig(filename=LOG/'engine.log',level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
def log_err(msg):
    logging.exception(msg)
def _thread_exc_hook(args):
    log_err('Uncaught thread exception: '+(args.exc_value and str(args.exc_value) or 'unknown'))
threading.excepthook=_thread_exc_hook
ROOT=HOME/'.local/share/sakura-lighting'
CONFIG=HOME/'.config/sakura-lighting'
SYNC=HOME/'.config/sakura-game-sync/dashboard-rgb.json'
CHROMA=SYNC.with_name('dashboard-chroma.json')
ENTRY=ROOT/'lighting.py'
DESKTOP=HOME/'.local/share/applications/sakura-lighting.desktop'
def native_engine_path():
    candidates=(Path(__file__).resolve().parent.parent/'Sakura-RGB-Engine'/'engine.py', ROOT/'native_engine.py')
    return next((p for p in candidates if p.is_file()),None)

def load_native():
    import importlib.util
    path=native_engine_path()
    if path is None:raise RuntimeError('Native engine not installed')
    spec=importlib.util.spec_from_file_location('sakura_native_engine',path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module.Engine()

class NativeDevice:
    def __init__(self,engine,device,count):
        from types import SimpleNamespace
        self.engine,self.device=engine,device
        self.name=device.name
        self.leds=list(range(count))
        self.metadata=SimpleNamespace(serial=device.identifier)
    def write(self,values):
        if self.device.kind=='RAM RGB':self.engine.ram_zones(self.device,values)
        elif self.engine.keyboard_path(self.device) is not None:self.engine.keyboard_zones(self.device,values)
        else:self.engine.set_color(self.device,values[0])

class NativeOutput:
    """Latest-frame mailbox for one transport; both DIMMs share one worker."""
    def __init__(self,engine,devices):
        self.engine,self.devices=engine,devices
        self.cv=threading.Condition();self.pending={};self.closed=False
        self.stats={};self.error=None;self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def submit(self,key,values,calibration=None):
        with self.cv:
            if not self.closed:
                self.pending[key]=(tuple(values),calibration);self.cv.notify()
    def discard(self,key):
        with self.cv:self.pending.pop(key,None)
    def snapshot(self):
        with self.cv:return dict(self.stats),self.error
    def stop(self):
        with self.cv:self.closed=True;self.pending.clear();self.cv.notify_all()
    def run(self):
        try:
            while True:
                with self.cv:
                    if not self.pending and not self.closed:self.cv.wait(.05)
                    if self.closed:return
                    batch=self.pending;self.pending={}
                for key,(values,calibration) in batch.items():
                    with self.cv:
                        if self.closed:return
                    start=time.monotonic()
                    self.devices[key].write(values)
                    end=time.monotonic();ms=(end-start)*1000
                    with self.cv:
                        old=self.stats.get(key)
                        self.stats[key]=(ms if old is None else .85*old[0]+.15*ms,end,0 if old is None else .85*old[2]+.15/max(.001,end-old[1]))
                    if calibration is not None:save(CONFIG/'visor-calibration-status.json',calibration)
                self.engine.maintain(poll_dpi=False)
        except Exception as exc:
            with self.cv:self.error=str(exc);self.closed=True;self.pending.clear()
        finally:self.engine.close()

def install():
    ROOT.mkdir(parents=True,exist_ok=True)
    if Path(__file__).resolve()!=ENTRY.resolve():
        tmp=ENTRY.with_suffix('.tmp'); shutil.copyfile(__file__,tmp); tmp.replace(ENTRY)
    source=Path(__file__).resolve().parent.parent/'Sakura-RGB-Engine'/'engine.py'
    if source.is_file():
        tmp=ROOT/'native_engine.tmp';shutil.copyfile(source,tmp);tmp.replace(ROOT/'native_engine.py')
    DESKTOP.parent.mkdir(parents=True,exist_ok=True)
    def quote(s): return '"'+str(s).replace('\\','\\\\').replace('"','\\"').replace('$','\\$').replace('`','\\`').replace('%','%%')+'"'
    DESKTOP.write_text('[Desktop Entry]\nType=Application\nName=Sakura Lighting\nExec='+quote(sys.executable)+' '+quote(ENTRY)+'\nIcon=preferences-desktop-color\nCategories=Settings;Utility;\nTerminal=false\n')
def uninstall():
    DESKTOP.unlink(missing_ok=True)
    ENTRY.unlink(missing_ok=True)
    (ROOT/'native_engine.py').unlink(missing_ok=True)
def read(path,default):
    try: return json.loads(path.read_text())
    except (OSError,ValueError): return default
def released(): return read(SYNC,{}).get('mode')=='off'

def studio_frames(packet,counts,now=None):
    """Accept only fresh, bounded RGB frames matching discovered LED counts."""
    now=time.monotonic() if now is None else now
    if not isinstance(packet,dict) or packet.get('active') is not True:return {}
    stamp=packet.get('time');token=packet.get('token')
    if not isinstance(token,str) or not re.fullmatch(r'[0-9a-f]{32}',token) or type(stamp) not in (int,float) or not 0<=now-stamp<=.5:return {}
    frames=packet.get('frames')
    if not isinstance(frames,dict):return {}
    out={}
    for key,values in frames.items():
        if key not in ('keyboard','mouse','ram1','ram2') or not isinstance(values,list) or not 0<len(values)<=512 or len(values)!=counts.get(key):continue
        if all(isinstance(rgb,list) and len(rgb)==3 and all(type(v) is int and 0<=v<=255 for v in rgb) for rgb in values):out[key]=[tuple(rgb) for rgb in values]
    return out
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(data,indent=2)); tmp.replace(path)
class DropAccent:
    """Detect major bass/energy onsets, not every ordinary beat."""
    def __init__(self):self.reset()
    def reset(self):
        self.last=None;self.bass_floor=0.;self.energy_floor=0.;self.prev_bass=0.;self.prev_energy=0.;self.started=-100.;self.ready_at=0.
    def update(self,bars,bass,now):
        energy=math.sqrt(sum(float(v)**2 for v in bars)/max(1,len(bars)))
        if self.last is None:
            self.last=now;self.bass_floor=self.prev_bass=bass;self.energy_floor=self.prev_energy=energy;self.ready_at=now+.35
            return 0.
        dt=max(.001,min(.1,now-self.last));self.last=now
        bass_jump=bass-self.bass_floor;energy_jump=energy-self.energy_floor
        attack=(bass-self.prev_bass>=.045 or energy-self.prev_energy>=.035)
        strong=(bass>=.46 and bass_jump>=.135 and energy>=.18 and energy_jump>=.035) or (bass>=.72 and bass_jump>=.24)
        if now>=self.ready_at and now-self.started>=1.15 and attack and strong:self.started=now
        # A slower background follows the section, preventing repeated hits on sustained notes.
        alpha=1-math.exp(-dt/.65)
        self.bass_floor+=(bass-self.bass_floor)*alpha;self.energy_floor+=(energy-self.energy_floor)*alpha
        self.prev_bass+=(bass-self.prev_bass)*(1-math.exp(-dt/.075));self.prev_energy+=(energy-self.prev_energy)*(1-math.exp(-dt/.075))
        age=now-self.started
        return 1. if 0<=age<=.055 else math.exp(-(age-.055)/.105) if 0<age<.5 else 0.

def music_brightness_gain(bars,bass,previous,dt):
    loudness=max(math.sqrt(sum(float(v)**2 for v in bars)/max(1,len(bars))),bass*.68)
    if loudness<.045:target=0.
    else:
        level=max(0.,min(1.,(loudness-.045)/.55));level=level*level*(3-2*level)
        target=.48+.52*level
    tau=.055 if target>previous else .30
    return previous+(target-previous)*(1-math.exp(-max(.001,min(.1,dt))/tau))

def apply_drop_accent(values,base,brightness,amount):
    if amount<=0:return values
    target=[round(c*max(0.,min(100.,brightness))/100) for c in base]
    return [tuple(max(0,min(255,round(v+max(0,t-v)*amount))) for v,t in zip(rgb,target)) for rgb in values]

def lighting_bass_level(bars,measured=None):
    if type(measured) in (int,float) and math.isfinite(measured):
        return max(0.,min(1.,measured))
    peak=max(bars[:18],default=0.)
    return max(0.,min(1.,(peak*60+13)/65)) if peak>0 else 0.

def chroma_data(now=None,data=None):
    if data is None:data=read(CHROMA,{})
    try:
        if not data.get('enabled') or abs((time.time() if now is None else now)-float(data['heartbeat']))>3:return None
        color=data['color']
        if not isinstance(color,str) or len(color)!=7 or color[0]!='#':return None
        rgb=tuple(int(color[i:i+2],16) for i in (1,3,5))
        # Keep the artwork hue, but remove the pastel washout on physical LEDs.
        h,s,v=colorsys.rgb_to_hsv(*(c/255 for c in rgb))
        if s>0.025:rgb=tuple(round(c*255) for c in colorsys.hsv_to_rgb(h,min(1.,max(.90,s*1.45)),v))
        bars=data.get('bars',[])
        if not isinstance(bars,list) or len(bars)!=80:return None
        bars=[max(0.,min(1.,float(x))) for x in bars]
        palette=[]
        for c in data.get('palette',[])[:4]:
            if isinstance(c,str) and len(c)==7 and c.startswith('#'):palette.append(tuple(int(c[i:i+2],16) for i in (1,3,5)))
        return rgb,bars,dict(bass_energy=lighting_bass_level(bars,data.get('bass_energy')),effect=data.get('effect') if data.get('effect') in ('Spectrum','Bass shockwave','Centre ripple','Custom path','Canvas ripple','Volume-paced ripple','Ambient flow','Album palette','Automatic') else 'Spectrum',palette=palette,adaptive=bool(data.get('adaptive',True)),sensitivity=max(.25,min(2.,float(data.get('sensitivity',1.0)))),rate=60 if data.get('rate')==60 else 30,ripple_duration=max(.25,min(2.,float(data.get('ripple_duration',.75)))),sensitivity=max(.25,min(2.,float(data.get('sensitivity',1.0)))),visor=bool(data.get('visor',True)),direction=-1 if data.get('visor_direction')==-1 else 1,command_at=float(data.get('visor_command_at',0)),challenge=bool(data.get('visor_challenge',False)),heartbeat=float(data['heartbeat']))
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError):return None
def reactive_frame(base,bars,key,count,brightness,effect='Spectrum',palette=(),beat_age=10.,now=0.,ripples=None,duration=.75):
    def level(lo,hi):
        values=bars[lo:hi]
        return sum(values)/len(values) if values else 0.
    def rgb(v,color=base):return tuple(round(c*brightness/100*(.08+.92*max(0.,min(1.,v)))) for c in color)
    if effect=='Ambient flow':
        energy=level(0,65);return [rgb(.2+.55*energy+.25*(1+math.sin(now*2-i*math.tau/max(1,count)))/2) for i in range(count)]
    if effect=='Bass shockwave':
        return [rgb(max(level(0,12)*.35,max(0.,1-abs(i/max(1,count-1)-beat_age*2.5)*5)*max(0.,1-beat_age))) for i in range(count)]
    if effect=='Centre ripple':
        waves=((now-beat_age,1.),) if ripples is None else ripples
        # One normalized two-sided wave, with a soft crest and trailing glow.
        positions={i:[abs(i/max(1,count-1)-.5)*2 if count>1 else 0.] for i in range(count)}
        return path_ripple_frame(base,count,brightness,positions,waves,now,duration)
    if effect=='Album palette' and palette:
        return [rgb(level(i*80//count,max(i*80//count+1,(i+1)*80//count)),palette[min(len(palette)-1,i*len(palette)//count)]) for i in range(count)]
    if key=='mouse':return [rgb(level(0,12))]
    if key in ('ram1','ram2'):
        energy=level(0,20) if key=='ram1' else level(20,65)
        return [rgb(max(0.,min(1.,energy*count-i))) for i in range(count)]
    return [rgb(level(i*80//count,max(i*80//count+1,(i+1)*80//count))) for i in range(count)]
def canvas_led_point(key,index,count):
    # K55 CORE exposes ten horizontal lighting zones, not ten individual keys.
    if key=='keyboard':
        if count<=10:return (index+.5)/count,.5
        cols=max(1,math.ceil(count/5));rows=math.ceil(count/cols)
        return (index%cols+.5)/cols,(index//cols+.5)/rows
    return .5,(index+.5)/count

def visor_duration(layout):
    try:
        value=float(layout.get('visor_duration',1.2))
        return max(.25,min(3.,value)) if math.isfinite(value) else 1.2
    except (AttributeError,ValueError,TypeError):return 1.2

def canvas_positions(layout,counts):
    defaults={'keyboard':[.10,.55,.62,.22,0],'mouse':[.79,.54,.10,.22,0],'ram1':[.68,.13,.045,.30,0],'ram2':[.76,.13,.045,.30,0]}
    if not isinstance(layout,dict):layout={}
    items=layout.get('devices',{})
    if not isinstance(items,dict):items={}
    points={}
    for k,n in counts.items():
        if n<=0 or k not in defaults:continue
        item=items.get(k,{})
        if not isinstance(item,dict):item={}
        try:
            x,y,w,h,angle=map(float,item.get('rect',defaults[k]))
            if not all(math.isfinite(v) for v in (x,y,w,h,angle)):raise ValueError()
        except (ValueError,TypeError):x,y,w,h,angle=defaults[k]
        a=math.radians(angle);cs=math.cos(a);sn=math.sin(a)
        custom=item.get('points',{})
        if not isinstance(custom,dict):custom={}
        for i in range(n):
            u,v=canvas_led_point(k,i,n)
            try:
                cu,cv=map(float,custom.get(str(i),[u,v]))
                if math.isfinite(cu) and math.isfinite(cv):u,v=max(0,min(1,cu)),max(0,min(1,cv))
            except (ValueError,TypeError):pass
            # The editor is 900x600; rotation occurs in scene pixels.
            dx=(u-.5)*w;dy=(v-.5)*h*(600/900)
            px=x+w/2+dx*cs-dy*sn
            points.setdefault(k,{})[i]=px
    flat=[x for p in points.values() for x in p.values()]
    lo=min(flat,default=0.);hi=max(flat,default=1.)
    return {k:[(p[i]-lo)/max(.001,hi-lo) for i in range(len(p))] for k,p in points.items()}

def ripple_canvas_positions(layout,counts):
    defaults={'keyboard':[.10,.55,.62,.22,0],'mouse':[.79,.54,.10,.22,0],'ram1':[.68,.13,.045,.30,0],'ram2':[.76,.13,.045,.30,0]}
    if not isinstance(layout,dict):layout={}
    try:ox,oy=map(float,layout.get('origin',[.43,.65]))
    except (ValueError,TypeError):ox,oy=.43,.65
    items=layout.get('devices',{})
    if not isinstance(items,dict):items={}
    points={}
    for k,n in counts.items():
        if n<=0 or k not in defaults:continue
        item=items.get(k,{})
        if not isinstance(item,dict):item={}
        try:x,y,w,h,angle=map(float,item.get('rect',defaults[k]))
        except (ValueError,TypeError):x,y,w,h,angle=defaults[k]
        a=math.radians(angle);cs=math.cos(a);sn=math.sin(a)
        custom=item.get('points',{})
        if not isinstance(custom,dict):custom={}
        for i in range(n):
            u,v=canvas_led_point(k,i,n)
            try:u,v=map(float,custom.get(str(i),[u,v]))
            except (ValueError,TypeError):pass
            dx=(u-.5)*w;dy=(v-.5)*h
            px=x+w/2+dx*cs-dy*(600/900)*sn;py=y+h/2+dx*(900/600)*sn+dy*cs
            points.setdefault(k,{})[i]=math.hypot((px-ox)*1.5,py-oy)
    far=max((d for p in points.values() for d in p.values()),default=1.)
    return {k:{i:[d/max(.15,far)] for i,d in p.items()} for k,p in points.items()}

def build_light_path(segments,counts):
    """Map each selected LED to a position along one shared timeline."""
    if not isinstance(segments,list) or not segments:
        segments=[dict(device=k,start=0,end=0) for k in counts]
    groups=[]
    for item in segments[:128]:
        try:
            k=item['device'];n=counts.get(k,0)
            if not n:continue
            first=int(item.get('start',0));last=int(item.get('end',0))
            if first==last==0:indices=list(range(n))
            elif 1<=first<=n and 1<=last<=n:
                indices=list(range(first-1,last-1+(1 if last>=first else -1),1 if last>=first else -1))
            else:continue
            if item.get('reverse'):indices.reverse()
            groups.append((k,indices,max(8,len(indices))))
        except (KeyError,ValueError,TypeError,AttributeError):continue
    total=sum(w for _,_,w in groups)
    positions={};offset=0
    for k,indices,w in groups:
        for j,index in enumerate(indices):
            x=(offset+w*(j+.5)/len(indices))/total
            positions.setdefault(k,{}).setdefault(index,[]).append(x)
        offset+=w
    return positions

def ripple_lifetime(duration):
    return duration+max(.18,duration*.35)

def paced_ripple_update(waves,bars,dt,duration,speed):
    dt=max(0.,min(.1,dt))
    loudness=math.sqrt(sum(v*v for v in bars)/max(1,len(bars)))
    target=.55+2.1*min(1.,loudness/.65)
    speed+=(target-speed)*(1-math.exp(-dt/.18))
    return [(phase+dt*speed/duration,power) for phase,power in waves if phase*duration<ripple_lifetime(duration)],speed

def ripple_sample(x,age,duration,strength,width):
    lifetime=ripple_lifetime(duration)
    if not 0<=age<lifetime:return 0.,0.
    front=age/duration
    distance=x-front
    # Narrow, soft leading edge; a wider tail lingers behind the crest.
    sigma=width*(1.9 if distance<0 else .75)
    shape=math.exp(-.5*(distance/max(.01,sigma))**2)
    attack=min(1.,age/.065);release=min(1.,max(0.,(lifetime-age)/max(.12,duration*.25)))
    envelope=(attack*attack*(3-2*attack))*(release*release*(3-2*release))
    energy=max(0.,min(1.,shape*strength*envelope))
    crest=energy*math.exp(-.5*(distance/max(.02,width*.55))**2)
    return energy,crest

def path_ripple_frame(base,count,brightness,positions,waves,now,duration=.75):
    values=[(0,0,0)]*count
    levels=[0.]*count;crests=[0.]*count
    width=max(.12,min(.24,1.1/max(1,count-1)))
    for started,strength in waves:
        age=now-started
        if not 0<=age<ripple_lifetime(duration):continue
        for i,points in positions.items():
            if not 0<=i<count:continue
            samples=[ripple_sample(x,age,duration,strength,width) for x in points]
            if not samples:continue
            amount=max(v[0] for v in samples);crest=max(v[1] for v in samples)
            levels[i]=1-(1-levels[i])*(1-amount)
            crests[i]=max(crests[i],crest)
    for i,(energy,crest) in enumerate(zip(levels,crests)):
        # Keep the chosen hue; only the very centre of the crest is softly illuminated.
        glow=.18*crest
        values[i]=tuple(round((c+(255-c)*glow)*brightness/100*energy) for c in base)
    return values

def visor_frame(old,new,progress,brightness,direction=1,positions=None):
    """Sweep a narrow illuminated leading edge across the LED order."""
    if progress>=1 or len(old)!=len(new):return new
    t=max(0.,progress);u=(1-math.cos(math.pi*t))/2
    valid_positions=positions is not None and len(positions)==len(new)
    if len(new)==1 and not valid_positions:
        return [tuple(round(a+(b-a)*u) for a,b in zip(old[0],new[0]))]
    front=-.18+1.36*u
    result=[]
    for i,(a,b) in enumerate(zip(old,new)):
        x=positions[i] if valid_positions else i/max(1,len(new)-1)
        if direction<0:x=1-x
        mix=max(0.,min(1.,(front-x)/.10+.5))
        edge=max(0.,1-abs(x-front)/.12)*math.sin(math.pi*t)*.48
        base=[v+(w-v)*mix for v,w in zip(a,b)]
        ceiling=max(max(a),max(b),min(255,brightness*2.55))
        result.append(tuple(max(0,min(255,round(v+(ceiling-v)*edge))) for v in base))
    return result
def enqueue_visor(stack,old,target,now,duration,direction):
    """Append rather than resetting an in-flight sweep."""
    if not stack or len(stack['base'])!=len(target):
        stack={'base':list(old),'waves':[]}
    stack['waves'].append(dict(start=now,duration=duration,direction=direction,target=list(target)))
    # Bound pathological rapid artwork churn without restarting newer waves.
    if len(stack['waves'])>32:
        stack['base']=stack['waves'].pop(0)['target']
    return stack

def render_visor_stack(stack,target,now,brightness,positions=None):
    if not stack or not stack['waves'] or len(stack['base'])!=len(target):return target,False
    waves=stack['waves'];waves[-1]['target']=list(target)
    # A completed newer sweep supersedes all earlier layers.
    completed=-1
    for i,wave in enumerate(waves):
        if now-wave['start']>=wave['duration']:completed=i
    if completed>=0:
        stack['base']=waves[completed]['target'];del waves[:completed+1]
    values=stack['base']
    for wave in waves:
        progress=(now-wave['start'])/wave['duration']
        values=visor_frame(values,wave['target'],progress,brightness,wave['direction'],positions)
    return (values,True) if waves else (target,False)

# Physical K55 CORE zones: OpenLinkHub database/keyboard/k55core.json.
# SDK LEDData.value is the physical key ID (OpenLinkHub k55core.go).
ZONE_IDS=[[1,23,24,44,65,81,98],[2,3,25,26,45,46,66,67,82,83,99,100],[4,5,27,28,47,48,49,68,69,70,84,85,101],[6,7,29,30,50,51,71,72,86,87,102],[8,9,31,32,33,52,53,73,74,88,89,103],[10,11,34,35,54,55,75,76,90,91,104,105],[12,13,36,56,57,77,92,106,107],[14,15,16,37,38,39,58,59,60,93,108,109,110],[40,41,61,62,78,79,94,95,111],[42,43,63,64,80,96,97,112]]
def challenge_zones(device):
    if isinstance(device,NativeDevice):return [[i] for i in range(10)] if len(device.leds)==10 else None
    if 'k55' not in device.name.lower() or 'core' not in device.name.lower():return None
    try:ids=[int(x.value) for x in device.data.leds]
    except (AttributeError,TypeError,ValueError):return None
    if len(ids)!=len(device.leds) or len(set(ids))!=len(ids):return None
    if set(ids)!=set(x for group in ZONE_IDS for x in group):return None
    return [[i for i,v in enumerate(ids) if v in group] for group in ZONE_IDS]
def challenge_mapping(device):
    zones=challenge_zones(device)
    data=read(CONFIG/'visor-zones.json',{})
    if not zones or not isinstance(data,dict):return None
    if data.get('schema')!=1 or data.get('keyboard')!=device.name or data.get('serial')!=str(getattr(device.metadata,'serial','')):return None
    keys=data.get('keys')
    if not isinstance(keys,list) or len(keys)!=10:return None
    if not all(isinstance(g,list) and g and all(type(k) is int and 0<k<768 for k in g) for g in keys):return None
    return list(zip(zones,keys))

class VisorChallenge:
    """Read only a selected target key during a short, explicitly enabled round.
    No device grab, persistent key history, or privilege changes."""
    KEY_CODES=dict(zip('QWERTYUIOP',range(16,26)))
    KEY_CODES.update(zip('ASDFGHJKL',range(30,39)))
    KEY_CODES.update(zip('ZXCVBNM',range(44,51)))
    EVENT=struct.Struct('@llHHi')
    def __init__(self):
        self.fd=None;self.target=None;self.deadline=0.;self.flash_until=0.;self.hit=False
        self.score=0;self.streak=0;self.seen=0.;self.note='Waiting for a track skip';self.candidates=[];self.last_zone=None;self.failure_id='';self.demo_key=None;self.demo_zone=None
    def close(self):
        if self.fd is not None:
            try:os.close(self.fd)
            except OSError:pass
        self.fd=None
    def cancel(self):
        self.close();self.target=None;self.flash_until=0.;self.candidates=[];self.last_zone=None
    def start(self,device,stamp,now):
        self.cancel();self.seen=stamp
        candidates=challenge_mapping(device)
        if not candidates:
            self.note='Challenge unavailable: calibrate keyboard zones first';return
        self.demo_key=None;self.demo_zone=None;self.demo_zones={tuple(indices):i for i,(indices,codes) in enumerate(candidates)};self.candidates=[(indices,[k for k in codes if k not in (58,69,70)]) for indices,codes in candidates];self.candidates=[(indices,codes) for indices,codes in self.candidates if codes];self.score=0;self.streak=0
        if not self.candidates:self.note='No playable calibrated keys';return
        self.next_round(now)
    def round_seconds(self):return max(.35,1.0-.025*self.score)
    def public_status(self):
        phase='playing' if self.fd is not None else ('hit' if self.hit else 'miss') if self.target is not None else 'finished' if self.note.startswith('Game over') else 'idle'
        return dict(demo_zone=self.demo_zone if self.target is not None else None,demo_key=self.demo_key, failure_id=self.failure_id,phase=phase,score=self.score,level=self.score+1 if phase=='playing' else max(1,self.score+(0 if phase=='hit' else 1)),window_ms=round(self.round_seconds()*1000),note=self.note)
    def next_round(self,now):
        # Reopen for each round so presses during the result flash cannot score.
        self.close()
        # Restrict input to the K55 keyboard; never open unrelated keyboards.
        for path in sorted(Path('/dev/input/by-id').glob('*event-kbd')):
            if 'k55' not in path.name.lower():continue
            try:self.fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC);break
            except OSError:pass
        if self.fd is None:
            self.cancel();self.note='Challenge unavailable: K55 input not readable';return False
        choices=[i for i in range(len(self.candidates)) if i!=self.last_zone] or list(range(len(self.candidates)))
        self.last_zone=random.choice(choices)
        indices,codes=self.candidates[self.last_zone];self.demo_zone=self.demo_zones[tuple(indices)];self.target=(indices,set(codes));self.deadline=now+self.round_seconds();self.hit=False;self.flash_until=0.
        self.note=f'Hit any key in the white zone! | Score {self.score}';return True
    def frame(self,values,now,brightness):
        if self.target is None:return values
        indices,codes=self.target
        if not indices or max(indices)>=len(values):self.cancel();return values
        if self.fd is not None:
            try:
                while select.select([self.fd],[],[],0)[0]:
                    raw=os.read(self.fd,self.EVENT.size*32)
                    if not raw:break
                    for _,_,kind,k,value in self.EVENT.iter_unpack(raw):
                        if kind==1 and k in codes and value==1 and now<=self.deadline:
                            self.demo_key=k;self.hit=True;self.score+=1;self.streak+=1;self.flash_until=now+.24;self.close();break
                    if self.fd is None:break
            except (OSError,ValueError):self.cancel();return values
            if self.fd is not None and now>=self.deadline:
                self.hit=False;self.streak=0;self.flash_until=now+.24;self.close()
        if self.fd is None and now>=self.flash_until:
            if not self.hit:
                self.cancel();self.failure_id=str(time.time_ns());self.note=f'Game over | Final score: {self.score}';return values
            if not self.next_round(now):return values
            indices,codes=self.target
        values=list(values);level=max(0,min(255,round(brightness*2.55)))
        # Black out other zones so the target is unambiguous.
        values=[(0,0,0)]*len(values)
        for i in indices:values[i]=(level,level,level) if self.fd is not None else (0,level,0) if self.hit else (level,0,0)
        self.note=f'Score {self.score} | Streak {self.streak}' if self.fd is None else f'Hit any key in the white zone! | Score {self.score}'
        return values

def frame(rgb,mode,brightness,t,index=0):
    if mode=='Rainbow': rgb=tuple(round(x*255) for x in colorsys.hsv_to_rgb((t/8+index*.12)%1,1,1))
    scale=brightness/100
    if mode=='Breathing': scale*=.15+.85*(1+math.sin(t*math.tau/3))/2
    if mode=='Blackout': scale=0
    return tuple(round(x*scale) for x in rgb)
def mouse_write(rgb):
    for p in Path('/dev/input').glob('ckb*/model'):
        if 'harpoon' not in p.read_text().lower(): continue
        path=p.parent/'cmd'
        if not stat.S_ISFIFO(path.stat().st_mode): raise RuntimeError('Not a ckb command FIFO')
        fd=os.open(path,os.O_WRONLY|os.O_NONBLOCK)
        try: os.write(fd,('rgb %02x%02x%02x\n'%rgb).encode())
        finally: os.close(fd)
        return
    raise RuntimeError('Harpoon not found')
def main():
    from PySide6.QtCore import Qt,QTimer
    from PySide6.QtDBus import QDBusConnection,QDBusInterface
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,QSlider,QColorDialog,QCheckBox,QMessageBox
    headless='--visualiser' in sys.argv
    app=QApplication(sys.argv); CONFIG.mkdir(parents=True,exist_ok=True)
    lock=open(CONFIG/'instance.lock','a')
    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        if headless:print('Sakura Lighting is already running; visualiser will retry.',file=sys.stderr)
        return
    receiver=None;socket_path=CONFIG/'chroma.sock'
    if headless:
        try:
            socket_path.unlink(missing_ok=True);receiver=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM);receiver.bind(str(socket_path));socket_path.chmod(0o600);receiver.setblocking(False)
        except OSError:
            if receiver:receiver.close()
            receiver=None
    studio_socket=None;studio_path=CONFIG/'studio-preview.sock'
    try:
        studio_path.unlink(missing_ok=True);studio_socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM);studio_socket.bind(str(studio_path));studio_path.chmod(0o600);studio_socket.setblocking(False)
    except OSError:
        if studio_socket:studio_socket.close()
        studio_socket=None
    win=QWidget(); win.setWindowTitle('Sakura Lighting'); win.resize(720,540)
    win.setStyleSheet('QWidget{background:#19141f;color:#f4e5f1;font-size:14px} QPushButton,QComboBox{background:#38283f;border:1px solid #59415c;border-radius:8px;padding:10px} QPushButton:hover{background:#56334e} QPushButton:disabled{color:#817683} QSlider::groove:horizontal{height:6px;background:#514052;border-radius:3px} QSlider::handle:horizontal{background:#f478d7;width:16px;margin:-5px 0;border-radius:8px}')
    layout=QVBoxLayout(win);layout.setContentsMargins(28,24,28,24);layout.setSpacing(14)
    title=QLabel('SAKURA  /  LIGHTING');title.setStyleSheet('font-size:26px;font-weight:700;color:#f478d7');layout.addWidget(title)
    layout.addWidget(QLabel('Keyboard • Memory • Mouse'))
    hint=QLabel('Set Dashboard → Settings → Lighting to Off (release control) before starting.');hint.setWordWrap(True);layout.addWidget(hint)
    cfg=read(CONFIG/'profile.json',{}); rows={}
    for key,label in [('keyboard','K55 CORE keyboard'),('ram1','Vengeance RGB Pro — DIMM 1'),('ram2','Vengeance RGB Pro — DIMM 2'),('mouse','Harpoon mouse')]:
        row=QHBoxLayout(); check=QCheckBox(label);check.setChecked(cfg.get(key,{}).get('enabled',True));row.addWidget(check,1)
        color=QPushButton(); c=QColor(cfg.get(key,{}).get('color','#f478d7'))
        def paint(b,c): b.setText(c.name());b.setStyleSheet('background:'+c.name()+';color:'+('#17111c' if c.lightness()>130 else 'white')+';padding:10px;border-radius:8px')
        paint(color,c)
        def choose(_,b=color):
            c=QColorDialog.getColor(QColor(b.text()),win)
            if c.isValid(): paint(b,c)
        color.clicked.connect(choose);row.addWidget(color);layout.addLayout(row);rows[key]=(check,color)
    sync=QPushButton('Match all colours to keyboard');sync.clicked.connect(lambda:[paint(b,QColor(rows['keyboard'][1].text())) for _,b in rows.values()]);layout.addWidget(sync)
    mode=QComboBox();mode.addItems(['Static','Breathing','Rainbow','Blackout']);mode.setCurrentText(cfg.get('mode','Static'));layout.addWidget(mode)
    level=QLabel();brightness=QSlider(Qt.Orientation.Horizontal);brightness.setRange(0,100);brightness.setValue(cfg.get('brightness',100));brightness.valueChanged.connect(lambda v:level.setText('Brightness  '+str(v)+'%'));level.setText('Brightness  '+str(brightness.value())+'%');layout.addWidget(level);layout.addWidget(brightness)
    dim=QCheckBox('Dim existing lighting when PC locks');dim.setChecked(cfg.get('dim_on_lock',True));layout.addWidget(dim)
    dimlevel=QSlider(Qt.Orientation.Horizontal);dimlevel.setRange(0,100);dimlevel.setValue(cfg.get('locked_brightness',15))
    dimlabel=QLabel('Locked brightness multiplier: '+str(dimlevel.value())+'%');dimlevel.valueChanged.connect(lambda v:dimlabel.setText('Locked brightness multiplier: '+str(v)+'%'));layout.addWidget(dimlabel);layout.addWidget(dimlevel)
    visor=QCheckBox('Visor sweep on colour changes');visor.setChecked(cfg.get('visor',True));layout.addWidget(visor)
    status=QLabel('Idle — no hardware writes');status.setWordWrap(True);layout.addWidget(status)
    buttons=QHBoxLayout();start=QPushButton('Start lighting');stop=QPushButton('Release control');stop.setEnabled(False);buttons.addWidget(start);buttons.addWidget(stop);layout.addLayout(buttons)
    state={'active':False,'profile':{},'status':'Idle — no hardware writes'};halt=threading.Event()
    screen=QDBusInterface('org.freedesktop.ScreenSaver','/ScreenSaver','org.freedesktop.ScreenSaver',QDBusConnection.sessionBus())
    screen.setTimeout(250)
    state['locked']=False
    shutdown={'fn':lambda:None}
    def check_lock():
        reply=screen.call('GetActive')
        if reply.arguments() and isinstance(reply.arguments()[0],bool):state['locked']=reply.arguments()[0]
    locktimer=QTimer(win);locktimer.timeout.connect(check_lock);locktimer.start(750);check_lock()
    remote=CONFIG/'mobile-command.json'
    mobile_status=CONFIG/'mobile-status.json'
    offsets={k:cfg.get(k,{}).get('brightness',100) for k in rows}
    mobile_overrides=set()  # Session-scoped manual ownership per device.
    def snapshot():
        p={k:{'enabled':a.isChecked(),'color':b.text(),'brightness':offsets[k],'mobile_override':headless and k in mobile_overrides} for k,(a,b) in rows.items()};p.update(mode=mode.currentText(),brightness=brightness.value(),dim_on_lock=dim.isChecked(),locked_brightness=dimlevel.value(),visor=visor.isChecked());state['profile']=p
        return p
    def begin():
        if not released(): QMessageBox.warning(win,'Release Game Sync','Set Dashboard lighting mode to Off and save first.');return
        try:
            if native_engine_path() is None or os.environ.get('SAKURA_RGB_BACKEND')=='legacy':import openrgb
        except ImportError: QMessageBox.warning(win,'Missing dependency','Install openrgb-python in the Python environment used to launch Sakura Lighting.');return
        save(CONFIG/'profile.json',snapshot());state['active']=True;start.setEnabled(False);stop.setEnabled(True)
    def end():
        state['active']=False;start.setEnabled(True);stop.setEnabled(False)
    start.clicked.connect(begin);stop.clicked.connect(end)
    def tick():
        if remote.exists():
            claimed=remote.with_suffix('.processing')
            try:
                remote.replace(claimed)
                cmd=read(claimed,{})
                keys=['ram1','ram2'] if cmd.get('device')=='ram' else [cmd.get('device')]
                if state['active'] and released():
                    for k in keys:
                        if k in rows and rows[k][0].isChecked():
                            paint(rows[k][1],QColor(cmd['color']))
                            offsets[k]=max(0,min(100,int(cmd['brightness'])))
                            if headless:mobile_overrides.add(k)
                            state['published']=0.  # Reflect the accepted command on the next status update.
            except (OSError,KeyError,TypeError,ValueError):pass
            finally:claimed.unlink(missing_ok=True)
        p=snapshot();status.setText(state['status']+'\nBackend: '+state.get('backend_mode','Idle')+'\n'+' | '.join(k+': '+v for k,v in state.get('backends',{}).items()))
        if headless:
            if chroma_data() is None:app.quit();return
            state['active']=released()
            if time.monotonic()-state.get('visualiser_published',0)>=.15:
                save(CONFIG/'visualiser-status.json',dict(status=state['status'],heartbeat=time.time(),challenge=state.get('challenge',{}),backends=state.get('backends',{}),backend_mode=state.get('backend_mode','Starting')));state['visualiser_published']=time.monotonic()
        if state['active'] and released():
            payload=dict(p,heartbeat=time.time())
            # Advertise only devices that actually have an active lighting output.
            for k in rows:
                payload[k]=dict(p[k],enabled=bool(p[k].get('enabled') and k in state.get('backends',{})))
            if time.monotonic()-state.get('published',0)>=1:
                save(mobile_status,payload);state['published']=time.monotonic()
        else:mobile_status.unlink(missing_ok=True)
        if not state['active'] and not start.isEnabled(): end()
    timer=QTimer(win);timer.timeout.connect(tick);timer.start(150)
    def worker():
        native=None; native_mode=native_engine_path() is not None and os.environ.get('SAKURA_RGB_BACKEND')!='legacy'
        outputs={}; groups=[]; retired=[]; verification='full';minimal_devices=set();ram_enabled=None;verification_checked=-100.
        client=None; mouse_client=None;mouse_device=None;mouse_retry=0.;mouse_error=''; devices={}; last={};retry=0
        def disconnect():
            nonlocal client,devices,native
            write_ms.clear()
            if groups:
                for group in groups:group.stop()
                retired.extend(groups);groups.clear();outputs.clear()
                native=None
            elif native is not None:
                native.close();native=None
            if client:
                try: client.disconnect()
                except Exception: pass
            client=None;devices={};last.clear()
        def disconnect_mouse():
            nonlocal mouse_client,mouse_device
            if mouse_client:
                try:mouse_client.disconnect()
                except Exception:pass
            mouse_client=None;mouse_device=None;last.pop('mouse',None)
        def full_shutdown():
            disconnect();disconnect_mouse()
            for g in retired:
                if g.thread.is_alive():
                    g.thread.join(timeout=2)
        shutdown['fn']=full_shutdown
        write_ms={};maintenance_ms=0.
        multiplier=1.0; blended={};deadline=time.monotonic();fps=0.;previous_frame=0.;packet=None;rate=30;last_write={};bass_avg=0.;beat_at=-100.;ripples=[];dynamic_waves=[];dynamic_speed=1.;dynamic_at=None;ripple_level=0.;ripple_floor=0.;path_segments=[];path_checked=-100.;path_inventory=None;canvas_layout={};canvas_checked=-100.;visor_layout_cache=None;visor_counts_cache=None;visor_positions={};gain_peak=.5; transitions={}; targets={}; consumed_commands={};challenge=VisorChallenge();studio_packet=None;studio_was_active=False;studio_status_at=0.;drop_accent=DropAccent();music_gain=0.;music_gain_at=None
        while not halt.wait(max(0.,deadline-time.monotonic())):
            now=time.monotonic()
            if studio_socket:
                for _ in range(32):
                    try:incoming=json.loads(studio_socket.recv(65536))
                    except (BlockingIOError,OSError):break
                    except ValueError:continue
                    if isinstance(incoming,dict):studio_packet=incoming
            now=time.monotonic()
            studio_fresh=isinstance(studio_packet,dict) and studio_packet.get('active') is True and type(studio_packet.get('time')) in (int,float) and 0<=now-studio_packet['time']<=.5
            deadline=now+(1/rate if headless else 1/30 if transitions or studio_fresh else .12)
            if not state['active'] or not released():
                studio_was_active=False;drop_accent.reset();music_gain=0.;music_gain_at=None
                if state['active']:state['active']=False;state['status']='Released: Game Sync lighting is not off.'
                if client or native or last:disconnect()
                if mouse_client:disconnect_mouse()
                state['backends']={};state['backend_mode']='Released';state['challenge']={};blended.clear();transitions.clear();targets.clear();consumed_commands.clear();challenge.cancel();ripples.clear();dynamic_waves.clear();dynamic_at=None;beat_at=-100.;bass_avg=0.;ripple_level=0.;ripple_floor=0.
                continue
            p=state['profile'];errors=[]
            if previous_frame:fps=.85*fps+.15/max(.001,now-previous_frame) if fps else 1/max(.001,now-previous_frame)
            previous_frame=now
            target=p.get('locked_brightness',15)/100 if state['locked'] and p.get('dim_on_lock',True) else 1.0
            step=.035 if headless else .12
            multiplier += max(-step,min(step,target-multiplier))
            if now-verification_checked>=.5:
                verification_checked=now
                config=read(SYNC.with_name('dashboard-display.json'),{})
                requested_ram=os.environ.get('SAKURA_RAM_TEST')=='1' or (isinstance(config,dict) and config.get('native_ram') is True)
                if requested_ram!=ram_enabled:
                    ram_enabled=requested_ram;disconnect();retry=now
                requested='cached' if isinstance(config,dict) and config.get('rgb_verification')=='cached' else 'full'
                raw_minimal=config.get('rgb_minimal_devices',[]) if isinstance(config,dict) else []
                requested_minimal=set(k for k in ('keyboard','mouse','ram') if isinstance(raw_minimal,list) and k in raw_minimal)
                if requested!=verification or requested_minimal!=minimal_devices:
                    verification=requested;minimal_devices=requested_minimal;disconnect();retry=now
            retired[:]=[g for g in retired if g.thread.is_alive()]
            if native_mode and native is None and not retired and now>=retry:
                retry=now+5
                try:
                    native=load_native();native.ram_enabled=ram_enabled;native.verification_mode=verification;native.minimal_devices=set(minimal_devices)
                    result=native.initialise()
                    if result['status']!='ready':raise RuntimeError('Native engine: '+result['status']+'; '+ '; '.join(native.notes))
                    ram=[]
                    for d in result['devices']:
                        if native.keyboard_path(d) is not None:devices['keyboard']=NativeDevice(native,d,10)
                        elif native.harpoon_path(d) is not None:devices['mouse']=NativeDevice(native,d,1)
                        elif d.kind=='RAM RGB':ram.append(d)
                    for i,d in enumerate(sorted(ram,key=lambda d:d.identifier)[:2]):devices['ram'+str(i+1)]=NativeDevice(native,d,10)
                    if not devices:raise RuntimeError('No supported native dashboard devices')
                    if headless:
                        for keys in (('keyboard',),('mouse',),('ram1','ram2')):
                            subset={k:devices[k] for k in keys if k in devices}
                            if not subset:continue
                            engine=native if 'keyboard' in subset else type(native)(native.led_root)
                            if engine is not native:
                                engine.devices=[d.device for d in subset.values()]
                                engine.ram_devices={d.device.identifier:native.ram_devices[d.device.identifier] for d in subset.values() if d.device.kind=='RAM RGB'}
                                for d in subset.values():d.engine=engine
                            engine.verification_mode=verification;engine.minimal_devices=set(minimal_devices)
                            group=NativeOutput(engine,subset);groups.append(group)
                            for k in subset:outputs[k]=group
                        if 'keyboard' not in devices:native.close()
                except Exception as e:disconnect();errors.append(str(e))
            actual_stats={}
            for group in groups:
                stats,error=group.snapshot();actual_stats.update(stats)
                if error:errors.append('Native transport: '+error)
            if groups and errors:
                disconnect();retry=now+5;actual_stats={}
            if native is not None and not groups:
                started=time.monotonic()
                try:native.maintain(poll_dpi=not headless)
                except Exception as e:errors.append(str(e));disconnect();retry=now+5
                maintenance_ms=.85*maintenance_ms+.15*(time.monotonic()-started)*1000
            if not native_mode and client is None and now>=retry:
                retry=now+5
                try:
                    from openrgb import OpenRGBClient
                    client=OpenRGBClient('127.0.0.1',6743)
                    ks=[d for d in client.devices if int(d.type)==5 and 'k55' in d.name.lower()]
                    rs=sorted([d for d in client.devices if int(d.type)==1],key=lambda d:str(getattr(d,'serial','')))
                    if ks:devices['keyboard']=ks[0]
                    for i,d in enumerate(rs[:2]):devices['ram'+str(i+1)]=d
                except Exception as e:disconnect();errors.append(str(e))
            if not native_mode and p.get('mouse',{}).get('enabled') and mouse_device is None and now>=mouse_retry:
                mouse_retry=now+5
                try:
                    from openrgb import OpenRGBClient
                    mouse_client=OpenRGBClient('127.0.0.1',6742)
                    matches=[d for d in mouse_client.devices if int(d.type)==6 and 'harpoon' in d.name.lower() and len(d.leds)>0]
                    if len(matches)!=1:raise RuntimeError('Harpoon not uniquely detected on SDK 6742')
                    mouse_device=matches[0];mouse_error='';last.pop('mouse',None)
                except Exception as e:
                    disconnect_mouse();mouse_error=str(e)
            if receiver:
                for _ in range(16):
                    try:packet=json.loads(receiver.recv(16384))
                    except (BlockingIOError,OSError):break
                    except ValueError:continue
            chroma=chroma_data(data=packet) if packet is not None else None
            if chroma is None:chroma=chroma_data()
            effect_name='Spectrum';palette=[];bars=[];latency=0.;duration=.75;drop_hit=0.
            if chroma:
                bars=chroma[1];meta=chroma[2];rate=meta['rate'];duration=meta['ripple_duration'];sensitivity=meta.get('sensitivity',1.0);effect_name=meta['effect'];palette=meta['palette'];latency=max(0.,(time.time()-meta['heartbeat'])*1000)
                drop_hit=drop_accent.update(bars,meta.get('bass_energy',0.),now)
                dt=1/max(1,rate) if music_gain_at is None else now-music_gain_at;music_gain_at=now
                music_gain=music_brightness_gain(bars,meta.get('bass_energy',0.),music_gain,dt)
                bass=max(sum(bars[:12])/12,meta.get('bass_energy',0.)*.65);energy=max(bars);gain_peak=max(.25,energy,gain_peak*.998)
                # Centre ripple responds to concentrated low-end energy as well
                # as attacks; sustained bass can emit a spaced train of waves.
                if effect_name in ('Centre ripple','Custom path','Canvas ripple','Volume-paced ripple'):
                    # Dedicated bass measurement detects quiet fundamentals even under louder harmonics.
                    low=meta.get('bass_energy',0.)
                    bass_present=low>=.20/max(.25,sensitivity)
                    raw=min(1.,max(0.,(low-.16/max(.25,sensitivity))/(.64/max(.25,sensitivity)))) if bass_present else 0.
                    ripple_level+=(raw-ripple_level)*(1-math.exp(-1/(max(1,rate)*.045)))
                    ripple_floor+=(ripple_level-ripple_floor)*(1-math.exp(-1/(max(1,rate)*.45)))
                    strength=ripple_level
                    onset=strength>max(.055,ripple_floor+.03)
                    trigger=bass_present and ((onset and now-beat_at>=.18) or (strength>=.075 and now-beat_at>=.36))
                    if trigger:strength=max(.18,strength)
                else:
                    trigger=bass>max(.16/max(.25,sensitivity),bass_avg+.075/max(.25,sensitivity)) and now-beat_at>.10
                    strength=max(0.,min(1.,bass/max(.45,gain_peak)))
                if effect_name=='Volume-paced ripple':
                    # Integrate wave phase so changing audio level changes velocity, not position.
                    dt=0. if dynamic_at is None else max(0.,min(.1,now-dynamic_at));dynamic_at=now
                    dynamic_waves,dynamic_speed=paced_ripple_update(dynamic_waves,bars,dt,duration,dynamic_speed)
                    if trigger:dynamic_waves.append((0.,strength));dynamic_waves=dynamic_waves[-12:]
                else:dynamic_waves.clear();dynamic_at=None
                if trigger:
                    beat_at=now
                    ripples.append((now,strength))
                    ripples=ripples[-12:]
                ripples=[wave for wave in ripples if now-wave[0]<ripple_lifetime(duration)]
                bass_avg+=.04*(bass-bass_avg)
                if meta['adaptive']:bars=[min(1.,v/max(.45,gain_peak)) for v in bars]
                if effect_name=='Automatic':effect_name='Bass shockwave' if bass_avg>.42 else 'Ambient flow' if energy<.38 else 'Spectrum'
            if chroma is None:
                drop_accent.reset();music_gain=0.;music_gain_at=None;ripples.clear();dynamic_waves.clear();dynamic_at=None;beat_at=-100.;bass_avg=0.;ripple_level=0.;ripple_floor=0.
            counts={k:(1 if k=='mouse' else len(devices[k].leds)) for k in rows if k=='mouse' or k in devices}
            if counts!=path_inventory:
                try:save(CONFIG/'path-devices.json',counts);path_inventory=counts
                except OSError:pass
            if now-canvas_checked>=.5:
                canvas_layout=read(CONFIG/'lighting-canvas.json',{});canvas_checked=now
            if effect_name=='Custom path' and now-path_checked>=.5:
                path_segments=read(CONFIG/'light-path.json',[]);path_checked=now
            enabled_counts={k:n for k,n in counts.items() if p.get(k,{}).get('enabled')}
            if canvas_layout!=visor_layout_cache or enabled_counts!=visor_counts_cache:
                visor_positions=canvas_positions(canvas_layout,enabled_counts);visor_layout_cache=canvas_layout;visor_counts_cache=enabled_counts.copy()
            travel=visor_duration(canvas_layout)
            previews=studio_frames(studio_packet,enabled_counts,now) if not state['locked'] else {}
            if bool(previews)!=studio_was_active:
                transitions.clear();targets.clear();blended.clear();challenge.cancel();studio_was_active=bool(previews)
            path_positions=build_light_path(path_segments,enabled_counts) if effect_name=='Custom path' else ripple_canvas_positions(canvas_layout,enabled_counts) if effect_name in ('Canvas ripple','Volume-paced ripple') else {}
            calibration=read(CONFIG/'visor-calibration-request.json',{})
            cal_zone=None
            if not previews and isinstance(calibration,dict) and isinstance(calibration.get('token'),str) and type(calibration.get('zone')) is int and 0<=calibration['zone']<10 and isinstance(calibration.get('expires'),(int,float)) and time.time()<calibration['expires']<=time.time()+5 and not state['locked'] and p.get('keyboard',{}).get('enabled') and 'keyboard' in devices:
                cal_zone=calibration['zone']
                cal_groups=challenge_zones(devices['keyboard'])
                if not cal_groups:
                    save(CONFIG/'visor-calibration-status.json',dict(token=calibration['token'],zone=cal_zone,error='Unsupported SDK LED mapping; no calibration writes sent'))
                    cal_zone=None
            challenge_enabled=bool(not previews and cal_zone is None and effect_name not in ('Centre ripple','Custom path','Canvas ripple','Volume-paced ripple') and chroma is not None and meta.get('challenge') and meta.get('visor') and not state['locked'] and p.get('mode') not in ('Blackout','Rainbow') and p.get('keyboard',{}).get('enabled') and not p.get('keyboard',{}).get('mobile_override') and 'keyboard' in devices)
            if not challenge_enabled:challenge.cancel()
            elif 0<=time.time()-meta['command_at']<1.5 and meta['command_at']>challenge.seen:
                # Ignore duplicate transport observations of the same skip.
                if meta['command_at']-challenge.seen>.25:
                    if challenge.target is not None:challenge.cancel();challenge.note='Cancelled by track change';challenge.seen=meta['command_at']
                    else:challenge.start(devices['keyboard'],meta['command_at'],now)
                else:challenge.seen=meta['command_at']
            for k in rows:
                if headless and k.startswith('ram') and now-last_write.get(k,-100)<1/30:continue
                if not p.get(k,{}).get('enabled'):
                    if k in outputs:outputs[k].discard(k);last.pop(k,None)
                    continue
                h=p[k]['color'];manual=tuple(int(h[i:i+2],16) for i in (1,3,5));phone_override=bool(p[k].get('mobile_override'));target_color=chroma[0] if chroma is not None and not phone_override else manual
                use_visor=not phone_override and (meta.get('visor',True) if chroma is not None else p.get('visor',True)) and p['mode'] not in ('Blackout','Rainbow') and effect_name not in ('Centre ripple','Custom path','Canvas ripple','Volume-paced ripple')
                old_target=targets.get(k);targets[k]=target_color
                pending_visor=None
                if use_visor and old_target is not None and old_target!=target_color and k in last:
                    # Artwork can briefly disappear or change multiple times during a skip.
                    # Keep the requested direction for the whole artwork settling window.
                    direction=meta['direction'] if chroma is not None and 0<=time.time()-meta['command_at']<30 else 1
                    pending_visor=direction
                elif not use_visor:transitions.pop(k,None)
                previous=blended.get(k,manual);base=target_color if use_visor or phone_override else tuple(a+(b-a)*.35 for a,b in zip(previous,target_color));blended[k]=base
                effect='Static' if chroma is not None and p['mode']=='Rainbow' else p['mode']
                max_power=p['brightness']*multiplier*p[k].get('brightness',100)/100
                power=max_power*max(music_gain,drop_hit) if chroma is not None else max_power
                if phone_override:
                    count=1 if k=='mouse' else len(devices[k].leds) if k in devices else 0
                    # Phone brightness is absolute; preserve lock dimming, but bypass media effects.
                    rgb=frame(manual,'Static',p[k].get('brightness',100)*multiplier,now);values=[rgb]*count
                elif chroma is not None:
                    count=1 if k=='mouse' else len(devices[k].leds) if k in devices else 0
                    if not count:continue
                    if p['mode']=='Blackout':values=[(0,0,0)]*count
                    elif effect_name in ('Custom path','Canvas ripple','Volume-paced ripple'):
                        waves=[(now-phase*duration,strength) for phase,strength in dynamic_waves] if effect_name=='Volume-paced ripple' else ripples
                        values=path_ripple_frame(base,count,power,path_positions.get(k,{}),waves,now,duration)
                    else:values=reactive_frame(base,bars,k,count,power,effect_name,palette,now-beat_at,now,ripples,duration)
                else:
                    rgb=frame(base,effect,power,now);values=[rgb]*(1 if k=='mouse' else len(devices[k].leds) if k in devices else 0)
                if k in previews:
                    values=previews[k];transitions.pop(k,None);pending_visor=None
                if not values:continue
                if pending_visor is not None:
                    transitions[k]=enqueue_visor(transitions.get(k),last[k],values,now,travel,pending_visor)
                if k in transitions:
                    values,active=render_visor_stack(transitions[k],values,now,power,visor_positions.get(k))
                    if not active:transitions.pop(k,None)
                if chroma is not None and k not in previews and not p.get(k,{}).get('mobile_override') and p['mode']!='Blackout' and not state['locked']:
                    values=apply_drop_accent(values,base,max_power,drop_hit)
                if k=='keyboard' and cal_zone is not None:
                    values=[(255,255,255) if i in cal_groups[cal_zone] else (0,0,0) for i in range(len(values))]
                elif k=='keyboard' and challenge_enabled:values=challenge.frame(values,now,power)
                signature=tuple(values)
                if last.get(k)==signature and not (k=='keyboard' and cal_zone is not None and (read(CONFIG/'visor-calibration-status.json',{}).get('token'),read(CONFIG/'visor-calibration-status.json',{}).get('zone'))!=(calibration['token'],cal_zone)):continue
                try:
                    if native_mode:
                        if k not in devices:continue
                        if k in outputs:
                            ack=dict(token=calibration['token'],zone=cal_zone,keyboard=devices[k].name,serial=str(getattr(devices[k].metadata,'serial',''))) if k=='keyboard' and cal_zone is not None else None
                            outputs[k].submit(k,values,ack)
                            last[k]=signature;last_write[k]=now
                            continue
                        started=time.monotonic()
                        devices[k].write(values)
                        elapsed=(time.monotonic()-started)*1000
                        write_ms[k]=.85*write_ms.get(k,elapsed)+.15*elapsed
                    elif k=='mouse':
                        if mouse_device is not None:
                            from openrgb.utils import RGBColor
                            mouse_device.set_colors([RGBColor(*values[0]) for _ in mouse_device.leds],fast=True)
                        else:
                            # Preserve the existing CKB-Next path when no OpenRGB mouse is available.
                            mouse_write(values[0])
                    elif k in devices:
                        from openrgb.utils import RGBColor
                        d=devices[k];d.set_colors([RGBColor(*rgb) for rgb in values],fast=True)
                    else:continue
                    last[k]=signature;last_write[k]=now
                    if k=='keyboard' and cal_zone is not None:
                        save(CONFIG/'visor-calibration-status.json',dict(token=calibration['token'],zone=cal_zone,keyboard=devices[k].name,serial=str(getattr(devices[k].metadata,'serial',''))))
                except Exception as e:
                    errors.append(k+': '+str(e))
                    if native_mode:
                        disconnect();transitions.clear();targets.clear();challenge.cancel();retry=now+5
                    elif k=='mouse':
                        if mouse_client:disconnect_mouse();mouse_retry=now+5
                        mouse_error=str(e);last.pop('mouse',None)
                    else:disconnect();transitions.clear();targets.clear();challenge.cancel();retry=now+5
            if groups:
                write_ms={k:v[0] for k,v in actual_stats.items()}
            state['backend_mode']='Sakura RGB Engine' if native_mode else 'Legacy drivers'
            state['backends']={k:('Sakura RGB Engine' if native_mode else ('OpenRGB :6742' if mouse_device is not None else 'CKB-Next') if k=='mouse' else 'OpenRGB :6743') for k in last if (not groups or k in actual_stats) and p.get(k,{}).get('enabled') and (k in devices or (k=='mouse' and not native_mode))}
            state['challenge']=challenge.public_status() if challenge_enabled else {}
            if studio_fresh and now-studio_status_at>=.25:
                studio_status_at=now
                try:save(CONFIG/'studio-preview-status.json',dict(token=studio_packet.get('token'),heartbeat=time.time(),devices=[k for k in previews if k in state['backends']]))
                except OSError:pass
            state['status']=(f'Chroma Sync active | {fps:.0f} FPS worker | {latency:.0f} ms packet age | {effect_name} | ' if chroma is not None else '')+'Detected: '+(', '.join(devices) or ('no native devices' if native_mode else 'no SDK devices'))+(' | Visor Challenge: '+challenge.note if challenge_enabled else '')+((' | Mobile manual: '+', '.join(k for k in rows if p.get(k,{}).get('mobile_override'))) if any(p.get(k,{}).get('mobile_override') for k in rows) else '')+' | Mouse: '+('Native RGB' if native_mode and 'mouse' in last else 'not active' if native_mode else 'OpenRGB 6742' if mouse_device is not None and 'mouse' in last else 'CKB-Next' if 'mouse' in last else 'not active'+(' ('+mouse_error+')' if mouse_error else ''))+(' | '+'; '.join(errors) if errors else '')
            if native_mode:
                state['status']+=' | Verification: '+verification+(' (minimal: '+', '.join(sorted(minimal_devices))+')' if minimal_devices else '')+' | Native write ms: '+(', '.join(k+' '+format(v,'.1f') for k,v in write_ms.items()) or 'waiting')+' | Maintenance '+format(maintenance_ms,'.1f')+' ms'+(' | Device FPS: '+', '.join(k+' '+format(v[2],'.0f') for k,v in actual_stats.items()) if groups else '')
        challenge.cancel();disconnect();disconnect_mouse()
        for group in retired:group.thread.join()
    thread=threading.Thread(target=worker,daemon=True);thread.start()
    def close():
        halt.set();state['active']=False
        try: shutdown['fn']()
        except Exception: log_err('Engine shutdown cleanup failed')
        if studio_socket:studio_socket.close();studio_path.unlink(missing_ok=True)
        (CONFIG/'studio-preview-status.json').unlink(missing_ok=True)
        if headless:
            (CONFIG/'visualiser-status.json').unlink(missing_ok=True)
            if receiver:receiver.close();socket_path.unlink(missing_ok=True)
        else:save(CONFIG/'profile.json',snapshot())
    app.aboutToQuit.connect(close)
    if headless:snapshot();state['active']=released();app.setQuitOnLastWindowClosed(False)
    else:win.show()
    app.exec();thread.join()
if __name__=='__main__':
    if '--install' in sys.argv:install()
    elif '--uninstall' in sys.argv:uninstall()
    else:main()

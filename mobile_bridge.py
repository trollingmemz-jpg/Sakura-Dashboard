"""Sakura Mobile v1 LAN bridge. Run as the logged-in desktop user."""
import argparse
import hashlib
import hmac
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess
import time
import threading

ROOT = Path.home() / '.config/sakura-mobile'
LIGHT = Path.home() / '.config/sakura-lighting'
SYNC = Path.home() / '.config/sakura-game-sync/dashboard-rgb.json'
CONTROL = LIGHT / 'mobile-control.json'
LIGHT_COMMAND_LOCK=threading.Lock()

def run(*args):
    return subprocess.check_output(args, text=True, timeout=2).strip()

def read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}

def atomic(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.bridge-tmp')
    tmp.write_text(json.dumps(obj))
    tmp.replace(path)

def lighting():
    p = read(LIGHT / 'mobile-status.json')
    if time.time() - p.get('heartbeat', 0) > 4 or read(SYNC).get('mode') != 'off':
        return {}
    return p

def mobile_control():
    p=read(CONTROL)
    return p if p.get('owner')=='mobile' else {}

def begin_mobile_control(device, profile):
    state=mobile_control()
    if not state:
        state={'version':1,'owner':'mobile','started':time.time(),'devices':{},'previous_overrides':{}}
    devices=state.setdefault('devices',{})
    previous=state.setdefault('previous_overrides',{})
    if device not in devices:
        old=profile.get('mobile_overrides',{}).get(device) if isinstance(profile.get('mobile_overrides'),dict) else None
        previous[device]=old
        devices[device]={'started':time.time()}
    atomic(CONTROL,state)

def end_mobile_control():
    state=mobile_control()
    if not state:return False
    try:
        profile=read(SYNC)
        if not isinstance(profile,dict):return False
        overrides=profile.get('mobile_overrides',{})
        if not isinstance(overrides,dict):overrides={}
        previous=state.get('previous_overrides',{})
        devices=state.get('devices',{})
        if not isinstance(devices,dict):devices={}
        for device in devices:
            if device in previous and previous[device] is not None:
                overrides[device]=previous[device]
            else:
                overrides.pop(device,None)
        if overrides:profile['mobile_overrides']=overrides
        else:profile.pop('mobile_overrides',None)
        atomic(SYNC,profile)
        return True
    finally:
        try:CONTROL.unlink()
        except OSError:pass

def dashboard_lighting():
    p=read(SYNC)
    if p.get('mode') not in ('manual','auto'):
        return {}
    live=read(SYNC.parent/'dashboard-status.json')
    if abs(time.time()-live.get('time',0))>5:
        return {}
    return p

def dashboard_devices(p):
    out={}
    overrides=p.get('mobile_overrides',{})
    live=read(SYNC.parent/'dashboard-status.json')
    key='manual' if p.get('mode')=='manual' else 'combat' if live.get('combat') else 'scanning' if live.get('scanning') else 'idle'
    defaults={'manual':[244,120,215],'combat':[240,24,134],'scanning':[179,108,255],'idle':[244,120,215]}
    color=p.get(key,defaults[key])
    if p.get('mode')=='auto' and key!='combat':
        game=read(SYNC.parent/'game-profiles.json').get(live.get('detected_game','Desktop'),{})
        if game.get('enabled') and game.get('rgb_enabled') and re.fullmatch(r'#[0-9a-fA-F]{6}',str(game.get('rgb',''))):
            color=[int(game['rgb'][i:i+2],16) for i in (1,3,5)]
    for device in ('keyboard','ram','mouse'):
        if not p.get(device,True):continue
        override=overrides.get(device,{})
        rgb=override.get('color',color)
        out[device]={'color':'#%02x%02x%02x'%tuple(rgb),'brightness':override.get('brightness',p.get('brightness',100))}
    return out

def optional(*args):
    try:
        return run(*args)
    except (OSError, subprocess.SubprocessError):
        return ''

def status():
    out = {'name': socket.gethostname(), 'stats': {}, 'media': {}, 'lighting': {}, 'mobile_control': mobile_control()}
    try:
        m = dict((line.split(':')[0], int(line.split()[1])) for line in Path('/proc/meminfo').read_text().splitlines())
        out['stats']['memory'] = round(100 * (1 - m['MemAvailable']/m['MemTotal']))
    except (OSError, ValueError, KeyError, IndexError):
        pass
    try:
        a = list(map(int, Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
        time.sleep(.15)
        b = list(map(int, Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
        delta = [y-x for x,y in zip(a,b)]
        if sum(delta)>0:
            out['stats']['cpu'] = round(100*(1-(delta[3]+delta[4])/sum(delta)))
    except (OSError, ValueError, IndexError):
        pass
    gpu = optional('nvidia-smi','--query-gpu=utilization.gpu','--format=csv,noheader,nounits').splitlines()
    if gpu and gpu[0].isdigit():
        out['stats']['gpu'] = int(gpu[0])
    for key in ('title','artist'):
        value = optional('playerctl','metadata','xesam:'+key)
        if value:
            out['media'][key] = value
    vol = optional('wpctl','get-volume','@DEFAULT_AUDIO_SINK@')
    match = re.search(r'Volume: ([0-9.]+)',vol)
    if match:
        out['media']['volume'] = 0 if 'MUTED' in vol else min(100,round(float(match[1])*100))
    p=lighting()
    for key, local in [('keyboard','keyboard'),('ram','ram1'),('mouse','mouse')]:
        d=p.get(local,{})
        if key=='ram' and not d.get('enabled'):d=p.get('ram2',{})
        if d.get('enabled'):
            out['lighting'][key]={'color':d.get('color','#000000'),'brightness':d.get('brightness',100)}
    if not out['lighting']:
        profile=dashboard_lighting()
        if profile:out['lighting']=dashboard_devices(profile)
    return out

def percent(value):
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError('Invalid percentage')
    return value

def command(data):
    action=data.get('action')
    media={'previous':'previous','next':'next','play_pause':'play-pause'}
    if action in media:
        if action in ('previous','next'):
            end_mobile_control()
            atomic(Path.home()/'.config/sakura-game-sync/visor-command.json',{'time':time.time(),'direction':-1 if action=='previous' else 1})
        run('playerctl',media[action])
    elif action=='volume':
        run('wpctl','set-volume','@DEFAULT_AUDIO_SINK@',str(percent(data.get('percent')))+'%')
    elif action=='end_control':
        end_mobile_control()
    elif action=='lock':
        run('loginctl','lock-session')
    elif action=='sleep':
        subprocess.Popen(['systemctl','suspend'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    elif action=='lighting':
        device=data.get('device')
        color=data.get('color')
        if device not in ('keyboard','ram','mouse') or not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color):
            raise ValueError('Invalid lighting request')
        level=percent(data.get('brightness'))
        profile=dashboard_lighting()
        if profile:
            if device not in dashboard_devices(profile):
                raise RuntimeError('Lighting device disabled')
            begin_mobile_control(device,profile)
            # Only update the selected device; retain the active controller and all other settings.
            profile.setdefault('mobile_overrides',{})[device]={'color':[int(color[i:i+2],16) for i in (1,3,5)],'brightness':level}
            if read(SYNC).get('mode')!=profile['mode']:
                raise RuntimeError('Lighting ownership changed; retry')
            atomic(SYNC,profile)
            return
        p=lighting()
        keys=('ram1','ram2') if device=='ram' else (device,)
        if not any(p.get(k,{}).get('enabled') for k in keys):
            raise RuntimeError('Lighting unavailable')
        pending=LIGHT/'mobile-command.json'
        with LIGHT_COMMAND_LOCK:
            deadline=time.monotonic()+.8
            while pending.exists() and time.monotonic()<deadline:time.sleep(.025)
            if pending.exists():raise RuntimeError('Lighting busy')
            atomic(pending,{'device':device,'color':color,'brightness':level})
    else:
        raise ValueError('Unknown action')

class Handler(http.server.BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(4)
    def log_message(self,*args):
        pass
    def reply(self,code,data=None):
        payload=json.dumps(data).encode() if data is not None else b''
        self.send_response(code)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(payload)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        if payload:
            self.wfile.write(payload)
    def authorized(self):
        return hmac.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+self.server.token).encode())
    def do_GET(self):
        if not self.authorized():
            return self.reply(401)
        if self.path!='/v1/status':
            return self.reply(404)
        try:
            self.reply(200,status())
            (ROOT/'paired').touch()
        except Exception:
            self.reply(503)
    def do_POST(self):
        if not self.authorized():
            return self.reply(401)
        if self.path!='/v1/command':
            return self.reply(404)
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=4096:
                return self.reply(400)
            data=json.loads(self.rfile.read(n))
            if not isinstance(data,dict):
                raise ValueError('Expected object')
            command(data)
            self.reply(204)
        except (ValueError,TypeError):
            self.reply(400)
        except (RuntimeError,OSError,subprocess.SubprocessError):
            self.reply(503)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--host',required=True,help='PC LAN IPv4 address (not 0.0.0.0)')
    parser.add_argument('--mac',required=True,help='Wake-on-LAN adapter MAC address')
    parser.add_argument('--port',type=int,default=8743)
    parser.add_argument('--pair-json',action='store_true',help='Output pairing JSON locally then exit')
    parser.add_argument('--pair',action='store_true',help='Display pairing QR locally then exit')
    args=parser.parse_args()
    import ipaddress
    host=ipaddress.IPv4Address(args.host)
    if not host.is_private or host.is_unspecified or host.is_loopback or host.is_link_local:
        parser.error('Use the PC private LAN address')
    if not re.fullmatch(r'(?i)([0-9a-f]{2}:){5}[0-9a-f]{2}',args.mac):
        parser.error('Invalid MAC')
    os.umask(0o077)
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    ROOT.chmod(0o700)
    cert,key,tokenfile=(ROOT/x for x in ('cert.pem','key.pem','token'))
    if not cert.exists() or not key.exists():
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','3650','-subj','/CN=Sakura-Mobile','-keyout',str(key),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if not tokenfile.exists():
        tokenfile.write_text(secrets.token_urlsafe(48))
    token=tokenfile.read_text().strip()
    fingerprint=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
    pairing=json.dumps({'version':1,'host':args.host,'port':args.port,'fingerprint':fingerprint,'token':token,'mac':args.mac})
    if args.pair_json:
        print(pairing)
        return
    if args.pair:
        try:
            subprocess.run(['qrencode','-t','ANSIUTF8'],input=pairing,text=True,check=True)
        except FileNotFoundError:
            print(pairing)
        return
    server=http.server.HTTPServer((args.host,args.port),Handler)
    server.token=token
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert,key)
    server.socket=ctx.wrap_socket(server.socket,server_side=True)
    advertiser=None
    try:
        try:
            advertiser=subprocess.Popen(['avahi-publish-service','Sakura-'+fingerprint[:16],'_sakura-mobile._tcp',str(args.port)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            print('Avahi unavailable; QR pairing still works.')
        print('Sakura Mobile listening on '+args.host+':'+str(args.port),flush=True)
        server.serve_forever()
    finally:
        server.server_close()
        if advertiser:
            advertiser.terminate()

if __name__=='__main__':
    main()

"""Native discovery and Linux multicolour LED control; no OpenRGB dependency."""
from dataclasses import dataclass, asdict
from pathlib import Path
import platform
import json
import subprocess
import os
import stat
import select
import time
import threading

TARGETS = {(0x09DA,0xFAEF): 'A4Tech controller / possible Monoprice MP810',
           (0x258A,0x0027): 'Sino Wealth controller',
           (0x1B1C,0x1B3C): 'Corsair Harpoon RGB'}
@dataclass
class Device:
    name: str
    kind: str
    identifier: str
    status: str
    channels: str = ''
    interface: int = -1
    usage_page: int = 0
    usage: int = 0
    path: str = ''

# Wire protocol reference: OpenRGB CorsairDRAMController, Adam Honse and Erik Gilling.
# Direct RGB frames only; no SPD or persistent configuration writes.
def crc8(data):
    crc=0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc=((crc<<1)^0x07)&255 if crc&128 else (crc<<1)&255
    return crc

def ram_packet(zones):
    if len(zones)!=10 or any(len(rgb)!=3 or any(type(v) is not int or not 0<=v<=255 for v in rgb) for rgb in zones):
        raise ValueError('Expected ten RGB LED colours')
    data=bytes([10])+bytes(v for rgb in zones for v in rgb)
    return data+bytes([crc8(data)])

class Engine:
    def __init__(self, led_root='/sys/class/leds'):
        self.led_root = Path(led_root)
        self.devices = []
        self.notes = []
        self.sessions = {}
        self.keyboard_frames = {}
        self.keyboard_refresh = {}
        self.ram_devices = {}
        self.ram_enabled=None
        self.verification_mode='full'
        self.minimal_devices=set()
        self.hid_verified={};self.ram_verified={};self.mouse_verified={}
        self.mouse_sessions = {}
        self.mouse_frames = {}
        self.mouse_rows = {}
        self.mouse_restore = set()
        self.mouse_restore_attempts = {}
        self.sleep_offset = self.suspend_offset()
        self.resume_at = 0.0
        self.dpi_feedback = {}
        self.g413_frames = {}
        self.g413_next = 0.0
        self.lock = threading.RLock()
    def initialise(self, attempts=3, delay=.5):
        """Discover and initialise supported devices; CLI scan remains read-only."""
        for attempt in range(1, attempts+1):
            try:
                self.scan()
                if platform.system()=='Linux':self.scan_ram()
                ready=[d for d in self.devices if self.writable(d)]
                for d in ready:
                    if self.keyboard_path(d) is not None:
                        self.keyboard_session(d)
                        d.status='K55 CORE native RGB — 10 zones ready'
                if ready:
                    return {'status':'ready','attempts':attempt,'devices':ready}
                if not self.notes and not any(d.kind=='Linux LED' for d in self.devices):
                    return {'status':'unsupported','attempts':attempt,'devices':[]}
            except (OSError, ValueError, RuntimeError) as exc:
                self.notes.append('Initialisation failed: '+type(exc).__name__)
            if attempt<attempts:
                time.sleep(delay)
        return {'status':'failed','attempts':attempts,'devices':[]}

    def verification_for(self,device):
        key='ram' if device.kind=='RAM RGB' else 'keyboard' if device.identifier=='1B1C:1BFE' else 'mouse' if device.identifier=='1B1C:1B3C' else None
        return 'minimal' if key in self.minimal_devices else self.verification_mode

    def identity_fresh(self,device,stamp):
        mode=self.verification_for(device)
        return mode=='minimal' or (mode=='cached' and time.monotonic()-stamp<2)

    def hid_output_path(self, device, product):
        # Exact wired Harpoon ID, vendor output interface only.
        if platform.system()!='Linux' or device.identifier!=f'1B1C:{product:04X}' or device.interface!=1:
            return None
        p=Path(device.path)
        if p.parent!=Path('/dev') or not p.name.startswith('hidraw') or not p.name[6:].isdigit():
            return None
        try:
            node=Path('/sys/class/hidraw')/p.name/'device'
            generation=(str(node.resolve(strict=True)),p.stat().st_rdev,p.stat().st_ino)
            key=(str(p),product)
            cached=self.hid_verified.get(key)
            if cached and cached[0]==generation and self.identity_fresh(device,cached[1]) and os.access(p,os.W_OK):return p
            fields=dict(line.split('=',1) for line in (node/'uevent').read_text().splitlines() if '=' in line)
            bus,vendor,actual_product=(int(x,16) for x in fields['HID_ID'].split(':'))
            if (bus,vendor,actual_product)!=(3,0x1b1c,product):return None
            iface=next((parent for parent in node.resolve().parents if (parent/'bInterfaceNumber').is_file()),None)
            if iface is None or int((iface/'bInterfaceNumber').read_text().strip(),16)!=1:return None
            if not stat.S_ISCHR(p.stat().st_mode) or not os.access(p,os.W_OK):return None
            self.hid_verified[key]=(generation,time.monotonic())
            return p
        except (OSError,ValueError,KeyError):return None

    def g413_path(self, device):
        if platform.system()!='Linux' or device.identifier!='046D:C33A' or device.interface!=1:return None
        p=Path(device.path)
        if p.parent!=Path('/dev') or not p.name.startswith('hidraw') or not p.name[6:].isdigit():return None
        try:
            node=Path('/sys/class/hidraw')/p.name/'device'
            fields=dict(line.split('=',1) for line in (node/'uevent').read_text().splitlines() if '=' in line)
            if tuple(int(x,16) for x in fields['HID_ID'].split(':'))!=(3,0x046d,0xc33a):return None
            iface=next((parent for parent in node.resolve().parents if (parent/'bInterfaceNumber').is_file()),None)
            if iface is None or int((iface/'bInterfaceNumber').read_text().strip(),16)!=1:return None
            if not stat.S_ISCHR(p.stat().st_mode) or not os.access(p,os.W_OK):return None
            return p
        except (OSError,ValueError,KeyError):return None

    def g413_identity(self,device):
        p=self.g413_path(device)
        if p is None:return None
        try:
            node=(Path('/sys/class/hidraw')/p.name/'device').resolve(strict=True)
            fields=dict(line.split('=',1) for line in (node/'uevent').read_text().splitlines() if '=' in line)
            serial=fields.get('HID_UNIQ','').strip()
            if not serial:return None
            return serial,(str(node),str(p),p.stat().st_rdev)
        except (OSError,ValueError):return None

    def g413_brightness(self,device,level):
        if not any(d is device for d in self.devices):raise ValueError('Unknown device')
        if type(level) is not int or not 0<=level<=255:raise ValueError('Expected brightness 0–255')
        with self.lock:
            p=self.g413_path(device)
            if p is None:raise OSError('G413 lighting interface unavailable')
            identity=self.g413_identity(device)
            if identity is None:raise OSError('G413 identity unavailable')
            # HID++ static keys effect, volatile storage. Protocol reference:
            # https://github.com/MatMoul/g810-led/blob/master/src/classes/Keyboard.cpp
            report=bytes((0x11,0xff,0x0c,0x3c,0,1 if level else 0,level,0,0,0,0,0,0,0,0x64,0,0,0,0,0))
            fd=os.open(p,os.O_WRONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
            try:
                if os.fstat(fd).st_rdev!=p.stat().st_rdev or self.g413_path(device)!=p:raise OSError('G413 interface changed')
                if os.write(fd,report)!=len(report):raise OSError('Incomplete G413 report')
            finally:os.close(fd)
            serial,generation=identity
            self.g413_frames[serial]={'level':level,'generation':generation,'row':device}

    def harpoon_path(self, device):
        return self.hid_output_path(device,0x1b3c)

    def keyboard_path(self, device):
        return self.hid_output_path(device,0x1bfe)

    def exchange(self, fd, command, payload=b''):
        packet=(bytes((0,8))+command+payload).ljust(65,b'\0')
        if len(packet)!=65:raise ValueError('Invalid keyboard report')
        if os.write(fd,packet)!=65:raise OSError('Incomplete keyboard report')
        if not select.select([fd],[],[],.6)[0]:raise OSError('Keyboard reply timed out')
        if len(os.read(fd,64))!=64:raise OSError('Incomplete keyboard reply')

    def keyboard_session(self, device):
        with self.lock:
            path=self.keyboard_path(device)
            if path is None:raise OSError('Keyboard output interface unavailable')
            key=str(path)
            if key in self.sessions:
                session=self.sessions[key]
                # A matching device number alone cannot prove a live software-mode session.
                try:
                    if os.fstat(session['fd']).st_rdev==path.stat().st_rdev and time.monotonic()-session['last']<2:return session
                except OSError:pass
                self.drop_session(key)
            fd=os.open(path,os.O_RDWR|os.O_NONBLOCK|os.O_NOFOLLOW)
            try:
                if os.fstat(fd).st_rdev!=path.stat().st_rdev or self.keyboard_path(device)!=path:
                    raise OSError('Keyboard interface changed')
                self.exchange(fd,bytes((1,3,0,2)))
                self.exchange(fd,bytes((13,1,34)))
                time.sleep(.5)
            except BaseException:
                os.close(fd)
                raise
            session={'fd':fd,'device':device,'zones':None,'last':time.monotonic()}
            self.sessions[key]=session
            return session

    def drop_session(self, key):
        with self.lock:
            session=self.sessions.pop(key,None)
            if session:
                os.close(session['fd'])

    def close_mouse_sessions(self):
        with self.lock:
            for fd,generation in self.mouse_sessions.values():
                try:os.close(fd)
                except OSError:pass
            self.mouse_sessions.clear()

    def close(self):
        with self.lock:
            self.close_mouse_sessions()
            self.hid_verified.clear();self.ram_verified.clear();self.mouse_verified.clear()
            self.dpi_feedback.clear()
            self.g413_frames.clear()
            self.mouse_frames.clear()
            self.mouse_rows.clear()
            self.mouse_restore.clear()
            self.mouse_restore_attempts.clear()
            self.keyboard_frames.clear()
            self.keyboard_refresh.clear()
            for key in list(self.sessions):self.drop_session(key)

    def keyboard_zones(self, device, zones):
        if not any(d is device for d in self.devices):raise ValueError('Unknown device')
        if len(zones)!=10 or any(len(rgb)!=3 or any(type(v) is not int or not 0<=v<=255 for v in rgb) for rgb in zones):
            raise ValueError('Expected ten RGB zone colours')
        with self.lock:
            key=str(device.path)
            self.keyboard_frames[key]=tuple(tuple(rgb) for rgb in zones)
            session=self.keyboard_session(device)
            data=bytes((35,0,0,0,18,0))+bytes(3)+bytes(v for rgb in zones for v in rgb)+bytes(5)
            try:
                self.exchange(session['fd'],bytes((6,1)),data)
            except OSError:
                self.drop_session(str(device.path))
                raise
            session['zones']=tuple(tuple(rgb) for rgb in zones)
            session['last']=time.monotonic()
            self.keyboard_refresh[key]=session['last']

    def keyboard_color(self, device, rgb):
        with self.lock:
            # Explicit user change reacquires software mode even if firmware
            # silently reverted to onboard lighting.
            self.drop_session(str(device.path))
            self.keyboard_zones(device,[rgb]*10)

    @staticmethod
    def suspend_offset():
        # Linux CLOCK_BOOTTIME includes suspend; CLOCK_MONOTONIC excludes it.
        if not hasattr(time,'CLOCK_BOOTTIME'):return None
        try:return time.clock_gettime(time.CLOCK_BOOTTIME)-time.monotonic()
        except OSError:return None

    def mouse_identity(self, device):
        path=self.harpoon_path(device)
        if path is None:return None
        try:
            node=(Path('/sys/class/hidraw')/path.name/'device').resolve()
            parent=next(p for p in node.parents if (p/'idVendor').is_file() and (p/'idProduct').is_file())
            if (parent/'idVendor').read_text().strip().lower()!='1b1c' or (parent/'idProduct').read_text().strip().lower()!='1b3c':return None
            st=path.stat();generation=(str(node),st.st_ino,st.st_rdev)
            cached=self.mouse_verified.get(str(path))
            if cached and cached[0]==generation and self.identity_fresh(device,cached[1]):return cached[2]
            serial=(parent/'serial').read_text().strip() if (parent/'serial').is_file() else ''
            identity=(str(parent),serial)
            self.mouse_verified[str(path)]=(generation,time.monotonic(),identity)
            return identity
        except (OSError,StopIteration):return None

    def restore_mice(self):
        offset=self.suspend_offset()
        if offset is not None:
            if self.sleep_offset is not None and offset-self.sleep_offset>.5:
                self.dpi_feedback.clear()
                self.mouse_restore=set(self.mouse_frames)
                self.mouse_restore_attempts={}
                self.resume_at=time.monotonic()+1.0
            self.sleep_offset=offset
        if not self.mouse_restore or time.monotonic()<self.resume_at:return
        # Rediscover USB interfaces without probing RAM or changing keyboard mode.
        # Preserve device list and UI row identities.
        probe=Engine(self.led_root)
        probe.scan_linux_hid()
        for key in list(self.mouse_restore):
            candidates=[d for d in probe.devices if probe.mouse_identity(d)==key]
            attempt=self.mouse_restore_attempts.get(key,0)+1
            self.mouse_restore_attempts[key]=attempt
            try:
                if len(candidates)!=1:raise OSError('Mouse not ready after resume')
                fresh=candidates[0]
                self.write_mouse(fresh,self.mouse_frames[key])
                old=self.mouse_rows.get(key)
                if old is not None and any(d is old for d in self.devices):old.path=fresh.path
                self.notes.append(f'Mouse resume attempt {attempt}/3: lighting report sent')
            except OSError as exc:
                self.notes.append(f'Mouse resume attempt {attempt}/3 failed: {exc}')
            # A successful write is not proof that firmware has finished
            # restoring its onboard DPI profile. Reapply at 1, 3 and 5 seconds.
            if attempt>=3:
                self.mouse_restore.discard(key)
                self.mouse_restore_attempts.pop(key,None)
        if self.mouse_restore:self.resume_at=time.monotonic()+2.0

    def maintain(self, poll_dpi=True):
        # Desired frame survives a failed transport session.
        with self.lock:
            offset=self.suspend_offset()
            if offset is not None and self.sleep_offset is not None and offset-self.sleep_offset>.5:
                self.close_mouse_sessions()
                self.hid_verified.clear();self.ram_verified.clear();self.mouse_verified.clear()
            self.restore_mice()
            for key,zones in list(self.keyboard_frames.items()):
                if time.monotonic()-self.keyboard_refresh.get(key,0)<.15:continue
                device=next((d for d in self.devices if d.path==key and d.identifier=='1B1C:1BFE'),None)
                if device is None:
                    raise OSError('Keyboard disconnected; rescan hardware')
                self.keyboard_zones(device,zones)
            if poll_dpi:self.maintain_dpi_feedback()
            self.maintain_g413()

    def maintain_g413(self):
        # Only restore previously assigned brightness, never initialise unrelated devices.
        now=time.monotonic()
        if not self.g413_frames or now<self.g413_next:return
        self.g413_next=now+1.0
        probe=Engine(self.led_root)
        probe.scan_linux_hid()
        for serial,state in list(self.g413_frames.items()):
            matches=[]
            for fresh in probe.devices:
                ident=probe.g413_identity(fresh)
                if ident is not None and ident[0]==serial:matches.append((fresh,ident[1]))
            if len(matches)!=1:
                state['generation']=None
                continue
            fresh,generation=matches[0]
            if generation==state['generation']:continue
            row=state['row']
            if not any(d is row for d in self.devices):
                candidates=[d for d in self.devices if self.g413_identity(d)==(serial,generation)]
                if len(candidates)!=1:continue
                row=candidates[0]
            row.path=fresh.path
            try:
                self.g413_brightness(row,state['level'])
                self.notes.append('G413 reconnected: previous brightness report sent')
            except (OSError,ValueError) as exc:
                state['generation']=None
                self.notes.append('G413 reconnect restoration failed: '+str(exc))
                self.g413_next=now+3.0

    def maintain_dpi_feedback(self):
        # Leave the firmware's own DPI stage colour visible before restoring RGB.
        for key,rgb in list(self.mouse_frames.items()):
            if key in self.mouse_restore:continue
            d=self.mouse_rows.get(key)
            if d is None or not any(row is d for row in self.devices):continue
            state=self.dpi_feedback.setdefault(key,{'stage':None,'due':None,'next':0.,'failures':0})
            now=time.monotonic()
            if now>=state['next']:
                try:
                    stage=self.harpoon_dpi_query(d,2,1,timeout=.12,quiet=True)[4]
                    if not 0<=stage<6:raise OSError('Invalid DPI stage response')
                    if state['stage'] is not None and stage!=state['stage']:
                        state['due']=time.monotonic()+1.0
                        self.notes.append(f'Harpoon DPI stage {stage}: native colour feedback for one second')
                    state['stage']=stage
                    state['failures']=0
                    state['next']=time.monotonic()+.20
                except (OSError,ValueError,StopIteration) as exc:
                    state['failures']+=1
                    state['next']=time.monotonic()+min(5.,.5*state['failures'])
                    if state['failures']==3:self.notes.append('DPI feedback polling unavailable: '+str(exc))
            if state['due'] is not None and time.monotonic()>=state['due']:
                try:
                    self.write_mouse(d,self.mouse_frames[key])
                    state['due']=None
                except OSError as exc:
                    state['due']=None
                    self.notes.append('DPI feedback restoration failed: '+str(exc))

    def ram_bus_name(self, number):
        for path in (Path('/sys/bus/i2c/devices')/f'i2c-{number}'/'name',
                     Path('/sys/class/i2c-dev')/f'i2c-{number}'/'name',
                     Path('/sys/class/i2c-dev')/f'i2c-{number}'/'device'/'name',
                     Path('/sys/class/i2c-adapter')/f'i2c-{number}'/'name'):
            try:return path.read_text().strip()
            except OSError:continue
        raise OSError('Adapter name unavailable')

    def ram_bus_allowed(self, number):
        try:
            name=self.ram_bus_name(number)
            return name.startswith('SMBus PIIX4 adapter port ') and os.access(f'/dev/i2c-{number}',os.R_OK|os.W_OK)
        except OSError:return False

    def ram_identity(self,bus,address):
        if bus.read_byte_data(address,0x43) not in (0x1a,0x1b,0x1c):return None
        if bus.read_byte_data(address,0x44) not in (1,3,4):return None
        bus.write_byte_data(address,0x61,0)
        bus.write_byte_data(address,0x21,0)
        info=bytes(bus.read_byte_data(address,0x40) for _ in range(32))
        if crc8(info)!=bus.read_byte_data(address,0x42):return None
        if int.from_bytes(info[:2],'little')!=0x1b1c or int.from_bytes(info[2:4],'little') not in (0x0100,0x0101):return None
        return info[28]

    def scan_ram(self):
        self.ram_devices.clear();self.ram_verified.clear()
        if self.ram_enabled is not True and os.environ.get('SAKURA_RAM_TEST')!='1':return
        try:
            from smbus2 import SMBus
        except ImportError:
            self.notes.append('RAM test requires smbus2')
            return
        for adapter in sorted(Path('/dev').glob('i2c-*')):
            if not adapter.name[4:].isdigit():continue
            number=int(adapter.name[4:])
            try:name=self.ram_bus_name(number)
            except OSError:
                self.notes.append(f'RAM bus {number}: adapter name unavailable')
                continue
            if not self.ram_bus_allowed(number):
                if name.startswith('SMBus PIIX4'):self.notes.append(f'RAM bus {number}: rejected ({name}, check permissions)')
                continue
            self.notes.append(f'RAM bus {number}: probing {name}')
            try:
                with SMBus(number) as bus:
                    for address in (*range(0x58,0x60),*range(0x18,0x20)):
                        try:
                            protocol=self.ram_identity(bus,address)
                            if protocol is None:
                                self.notes.append(f'RAM bus {number} address {address:02X}: signature or identity mismatch')
                                continue
                            ident=f'{number}:{address:02X}'
                            device=Device('Corsair Vengeance RGB Pro DDR4','RAM RGB',ident,
                                f'Native RGB — 10 LEDs, protocol {protocol}' if protocol>=4 else f'Unsupported direct protocol {protocol}')
                            self.devices.append(device)
                            if protocol>=4:self.ram_devices[ident]=(number,address,device)
                        except OSError as exc:
                            self.notes.append(f'RAM bus {number} address {address:02X}: {exc}')
                        finally:time.sleep(.01)
            except OSError as exc:self.notes.append(f'RAM bus {number}: {exc}')

    def ram_zones(self, device, zones):
        packet=ram_packet(zones)
        with self.lock:
            entry=self.ram_devices.get(device.identifier)
            if entry is None or entry[2] is not device:raise ValueError('Unverified RAM controller')
            number,address,_=entry
            if not self.ram_bus_allowed(number) or address not in (*range(0x58,0x60),*range(0x18,0x20)):
                raise OSError('RAM bus unavailable')
            from smbus2 import SMBus
            with SMBus(number) as bus:
                key=(number,address)
                node=Path(f'/dev/i2c-{number}');st=node.stat()
                generation=(st.st_dev,st.st_ino,st.st_rdev,str((Path('/sys/bus/i2c/devices')/f'i2c-{number}').resolve(strict=True)))
                cached=self.ram_verified.get(key)
                try:
                    if not cached or cached[0]!=generation or not self.identity_fresh(device,cached[1]):
                        protocol=self.ram_identity(bus,address)
                        if protocol is None or protocol<4:raise OSError('RAM identity verification failed')
                        self.ram_verified[key]=(generation,time.monotonic())
                    bus.write_block_data(address,0x31,list(packet))
                except Exception:
                    self.ram_verified.pop(key,None);raise

    def writable(self, device):
        if self.g413_path(device) is not None:return True
        if device.kind=='RAM RGB':
            entry=self.ram_devices.get(device.identifier)
            return entry is not None and entry[2] is device
        if self.keyboard_path(device) is not None:return True

        if self.harpoon_path(device) is not None:return True
        if device.kind!='Linux LED':
            return False
        p=Path(device.path)
        try:
            return (p.parent==self.led_root and p.name==device.identifier
                    and sorted((p/'multi_index').read_text().split())==['blue','green','red']
                    and 1<=int((p/'max_brightness').read_text())<=65535
                    and all(os.access(p/name,os.W_OK) for name in ('multi_intensity','brightness')))
        except (OSError, ValueError):
            return False

    def set_color_retry(self, device, rgb, attempts=3, delay=.5):
        if not self.writable(device):
            raise ValueError('No verified writable driver for this device')
        if len(rgb)!=3 or any(type(v) is not int or not 0<=v<=255 for v in rgb):
            raise ValueError('Expected RGB bytes')
        for attempt in range(attempts):
            try:
                self.set_color(device,rgb)
                return
            except OSError:
                if attempt+1==attempts:
                    raise
                time.sleep(delay)

    def scan(self):
        self.hid_verified.clear();self.ram_verified.clear();self.mouse_verified.clear()
        self.devices, self.notes = [], []
        if platform.system() == 'Linux':
            self.scan_linux_hid()
            self.scan_leds()
            return self.devices
        try:
            import hid
            for item in hid.enumerate():
                v,p = item['vendor_id'],item['product_id']
                name=TARGETS.get((v,p)) or item.get('product_string') or 'USB HID device'
                self.devices.append(Device(name,'USB HID',f'{v:04X}:{p:04X}', 'Protocol unverified — read-only',interface=item.get('interface_number',-1),usage_page=item.get('usage_page',0),usage=item.get('usage',0)))
        except Exception as e:
            self.notes.append('HID discovery unavailable: '+type(e).__name__)
        if platform.system() == 'Windows':
            self.scan_memory()
        return self.devices
    def scan_linux_hid(self, root='/sys/bus/hid/devices'):
        for entry in sorted(Path(root).glob('*')):
            try:
                fields=dict(line.split('=',1) for line in (entry/'uevent').read_text().splitlines() if '=' in line)
                bus, vendor, product=fields['HID_ID'].split(':')
                v,p=int(vendor,16),int(product,16)
                name=TARGETS.get((v,p)) or fields.get('HID_NAME') or 'HID device'
                interface=-1
                for parent in entry.resolve().parents:
                    if (parent/'bInterfaceNumber').is_file():
                        interface=int((parent/'bInterfaceNumber').read_text().strip(),16)
                        break
                device=Device(name,'USB HID' if int(bus,16)==3 else 'HID',f'{v:04X}:{p:04X}','Protocol unverified — read-only',interface=interface)
                if v==0x1b1c and p in (0x1b3c,0x1bfe) and interface==1:
                    nodes=list((entry/'hidraw').glob('hidraw*'))
                    if len(nodes)==1:device.path='/dev/'+nodes[0].name
                    label='Harpoon' if p==0x1b3c else 'K55 CORE'
                    device.status=label+' native RGB — experimental' if self.hid_output_path(device,p) else label+' RGB — output interface unavailable'
                if (v,p,interface)==(0x046d,0xc33a,1):
                    nodes=list((entry/'hidraw').glob('hidraw*'))
                    if len(nodes)==1:device.path='/dev/'+nodes[0].name
                    device.status='G413 red backlight — experimental' if self.g413_path(device) else 'G413 lighting interface unavailable'
                self.devices.append(device)
            except (OSError,ValueError,KeyError):
                continue
    def scan_memory(self):
        command = 'Get-CimInstance Win32_PhysicalMemory | Select-Object Manufacturer,PartNumber | ConvertTo-Json -Compress'
        try:
            p=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],capture_output=True,text=True,timeout=10,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),check=True)
            rows=json.loads(p.stdout or '[]')
            if isinstance(rows,dict): rows=[rows]
            for row in rows or []:
                manufacturer=str(row.get('Manufacturer') or '').strip()
                part=str(row.get('PartNumber') or '').strip()
                self.devices.append(Device((manufacturer+' '+part).strip() or 'Memory module','RAM','DIMM','Inventory only — SMBus lighting driver pending'))
        except Exception as e:
            self.notes.append('RAM inventory unavailable: '+type(e).__name__)
    def scan_leds(self):
        for entry in sorted(self.led_root.glob('*')):
            try:
                channels=(entry/'multi_index').read_text().split()
                if sorted(channels)!=['blue','green','red']: continue
                if not (entry/'multi_intensity').is_file(): continue
                device=Device(entry.name,'Linux LED',entry.name,'Native RGB control available',' '.join(channels),path=str(entry))
                if not self.writable(device):device.status='Native RGB unavailable — permission or device error'
                self.devices.append(device)
            except OSError: continue
    def harpoon_dpi_query(self, device, field, storage=1, timeout=.8, quiet=False):
        # ckb-next NXP protocol: GET mouse field, onboard profile selector 1.
        # Read only; do not claim onboard stage is the live hardware stage.
        if field not in (2,5,*range(0xd0,0xd6)):raise ValueError('Unknown DPI field')
        with self.lock:
            p=self.harpoon_path(device)
            if p is None:raise OSError('Harpoon interface unavailable')
            if storage not in (0,1):raise ValueError('Invalid DPI storage selector')
            header=bytes((0x0e,0x13,field,storage))
            fds=[]
            observed=set()
            try:
                fd=os.open(p,os.O_RDWR|os.O_NONBLOCK|os.O_NOFOLLOW)
                fds.append(fd)
                if os.fstat(fd).st_rdev!=p.stat().st_rdev or self.harpoon_path(device)!=p:raise OSError('Mouse interface changed')
                node=(Path('/sys/class/hidraw')/p.name/'device').resolve()
                usb=next(parent for parent in node.parents if (parent/'idVendor').is_file() and (parent/'idProduct').is_file())
                # Interface zero declares vendor report ID 0x0e. Only open
                # a sibling belonging to the exact same physical USB device.
                for entry in Path('/sys/class/hidraw').glob('hidraw*'):
                    sibling=(entry/'device').resolve()
                    if usb not in sibling.parents:continue
                    iface=next((parent for parent in sibling.parents if (parent/'bInterfaceNumber').is_file()),None)
                    if iface is None or (iface/'bInterfaceNumber').read_text().strip()!='00':continue
                    fields=dict(line.split('=',1) for line in (sibling/'uevent').read_text().splitlines() if '=' in line)
                    if fields.get('HID_ID','').upper()!='0003:00001B1C:00001B3C':continue
                    q=Path('/dev')/entry.name
                    try:
                        reader=os.open(q,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
                        if not stat.S_ISCHR(os.fstat(reader).st_mode) or os.fstat(reader).st_rdev!=q.stat().st_rdev:
                            os.close(reader)
                            continue
                        fds.append(reader)
                    except OSError as exc:
                        if not quiet:self.notes.append('DPI sibling unavailable: '+str(exc))
                packet=bytes((0,))+header+bytes(60)
                if os.write(fd,packet)!=len(packet):raise OSError('Incomplete DPI query')
                deadline=time.monotonic()+timeout
                while time.monotonic()<deadline:
                    ready=select.select(fds,[],[],max(0,deadline-time.monotonic()))[0]
                    if not ready:break
                    for reader in ready:
                        try:reply=os.read(reader,65)
                        except BlockingIOError:continue
                        if len(reply)==65 and reply[0]==0:reply=reply[1:]
                        # Never log ordinary mouse movement or button data.
                        if len(reply)==64 and reply[0] in (0x0e,0x07):
                            observed.add(f'interface {1 if reader==fd else 0}: {reply[:4].hex()}')
                        if len(reply)==64 and reply[:4]==header:
                            if not quiet:self.notes.append(f'DPI field {field:02x} reply on interface {1 if reader==fd else 0}')
                            return reply
                if not quiet:self.notes.append('DPI reply headers: '+(', '.join(sorted(observed)) or 'none'))
                raise OSError(f'No matching DPI reply for field {field:02x}')
            finally:
                for reader in fds:os.close(reader)

    def harpoon_dpi_read(self,device):
        with self.lock:
            mask=self.harpoon_dpi_query(device,5)[4]&63
            current=self.harpoon_dpi_query(device,2)[4]
            stages=[]
            for i in range(6):
                reply=self.harpoon_dpi_query(device,0xd0+i)
                stages.append({'stage':i,'enabled':bool(mask&(1<<i)),
                    'x':int.from_bytes(reply[5:7],'little'),'y':int.from_bytes(reply[7:9],'little'),
                    'rgb':list(reply[9:12])})
            self.notes.append('Harpoon onboard DPI read: '+json.dumps({'stage':current,'stages':stages}))
            return current,stages

    def harpoon_dpi_write(self,device,stage,x,y):
        """Volatile DPI profile update, using ckb-next NXP DPI field layout."""
        if type(stage) is not int or not 0<=stage<6 or any(type(v) is not int or not 100<=v<=6000 for v in (x,y)):
            raise ValueError('Stage 0–5, DPI 100–6000 required')
        with self.lock:
            if not any(d is device for d in self.devices):raise ValueError('Unknown device')
            p=self.harpoon_path(device)
            if p is None:raise OSError('Harpoon interface unavailable')
            # Read existing volatile settings before writing; preserve stage colour.
            old=self.harpoon_dpi_query(device,0xd0+stage,0)
            payload=bytes((7,0x13,0xd0+stage,0,int(x!=y)))+x.to_bytes(2,'little')+y.to_bytes(2,'little')+old[9:12]
            fd=os.open(p,os.O_WRONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
            try:
                if os.fstat(fd).st_rdev!=p.stat().st_rdev or self.harpoon_path(device)!=p:raise OSError('Mouse interface changed')
                packet=(bytes((0,))+payload).ljust(65,bytes((0,)))
                if os.write(fd,packet)!=65:raise OSError('Incomplete DPI write')
            finally:os.close(fd)
            time.sleep(.1)
            reply=self.harpoon_dpi_query(device,0xd0+stage,0)
            if (int.from_bytes(reply[5:7],'little'),int.from_bytes(reply[7:9],'little'))!=(x,y):
                raise OSError('DPI readback differs from requested settings')
            self.notes.append(f'Harpoon volatile stage {stage}: {x} x {y} DPI verified by readback')
            key=self.mouse_identity(device)
            if key in self.mouse_frames:self.write_mouse(device,self.mouse_frames[key])

    def harpoon_dpi_runtime(self,device):
        with self.lock:
            return [(int.from_bytes(r[5:7],'little'),int.from_bytes(r[7:9],'little'))
                    for r in (self.harpoon_dpi_query(device,0xd0+i,0) for i in range(6))]

    def write_mouse(self, device, rgb):
        # Reuse a verified, write-only HID descriptor for live frames.
        with self.lock:
            harpoon=self.harpoon_path(device)
            key=str(device.path)
            try:
                if harpoon is None:raise OSError('Mouse interface unavailable')
                node=Path('/sys/class/hidraw')/harpoon.name/'device'
                st=harpoon.stat()
                generation=(str(node.resolve(strict=True)),st.st_dev,st.st_ino,st.st_rdev)
                session=self.mouse_sessions.get(key)
                if session is not None and session[1]!=generation:
                    self.close_mouse_sessions()
                    session=None
                if session is None:
                    fd=os.open(harpoon,os.O_WRONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
                    try:
                        opened=os.fstat(fd)
                        if (opened.st_dev,opened.st_ino,opened.st_rdev)!=(st.st_dev,st.st_ino,st.st_rdev) or self.harpoon_path(device)!=harpoon:
                            raise OSError('Mouse interface changed')
                    except BaseException:
                        os.close(fd);raise
                    self.mouse_sessions[key]=(fd,generation)
                else:fd=session[0]
                report=bytes((0,7,0x22,1,1,3,*rgb))+bytes(56)
                if os.write(fd,report)!=len(report):raise OSError('Incomplete HID output report')
            except (OSError,ValueError):
                self.close_mouse_sessions()
                self.hid_verified.pop((key,0x1b3c),None)
                self.mouse_verified.pop(key,None)
                raise

    def set_color(self, device, rgb):
        if not any(d is device for d in self.devices) or not self.writable(device):
            raise ValueError('No verified writable driver for this device')
        if len(rgb)!=3 or any(type(v) is not int or not 0<=v<=255 for v in rgb):
            raise ValueError('Expected RGB bytes')
        if self.g413_path(device) is not None:
            self.g413_brightness(device,rgb[0])
            return
        if device.kind=='RAM RGB':
            self.ram_zones(device,[rgb]*10)
            return
        if self.keyboard_path(device) is not None:
            self.keyboard_color(device,rgb)
            return
        harpoon=self.harpoon_path(device)
        if harpoon is not None:
            with self.lock:
                key=self.mouse_identity(device)
                self.write_mouse(device,rgb)
                if key is not None:
                    self.mouse_frames[key]=tuple(rgb)
                    self.mouse_rows[key]=device
                    self.mouse_restore.discard(key)
            return
        if device.kind!='Linux LED':raise ValueError('No verified writable driver')
        p=Path(device.path)
        if p.parent != self.led_root or p.name!=device.identifier: raise ValueError('Invalid LED path')
        channels=(p/'multi_index').read_text().split()
        if sorted(channels)!=['blue','green','red']: raise ValueError('Unexpected LED channels')
        maximum=int((p/'max_brightness').read_text())
        if not 1<=maximum<=65535: raise ValueError('Unexpected brightness range')
        values=dict(zip(('red','green','blue'),rgb))
        (p/'multi_intensity').write_text(' '.join(str(round(values[c]*maximum/255)) for c in channels)+'\n')
        (p/'brightness').write_text(str(maximum if any(rgb) else 0)+'\n')
    def report(self):
        rows=[]
        for d in self.devices:
            row=asdict(d); row.pop('path'); rows.append(row)
        return json.dumps({'engine':'Sakura RGB Engine 0.8.2','os':platform.system(),'devices':rows,'notes':self.notes},indent=2)

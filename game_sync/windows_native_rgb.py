"""Windows HID output for verified wired Corsair devices."""
import time
import hid

PRODUCTS={'keyboard':0x1bfe,'mouse':0x1b3c}

class NativeHID:
 def __init__(self,kind):
  self.kind=kind;self.handle=None;self.path=None;self.checked=0.;self.last=0.
 def discover(self):
  rows=[r for r in hid.enumerate(0x1b1c,PRODUCTS[self.kind]) if r.get('vendor_id')==0x1b1c and r.get('product_id')==PRODUCTS[self.kind] and r.get('interface_number')==1 and r.get('usage_page',0)>=0xff00]
  paths={r['path'] for r in rows if r.get('path')}
  if len(paths)!=1:raise OSError('No unique verified vendor HID interface for '+self.kind)
  return next(iter(paths))
 def exchange(self,cmd,data=b''):
  packet=(bytes((0,8))+cmd+data).ljust(65,b'\0')
  if len(packet)!=65 or self.handle.write(packet)!=65:raise OSError('Incomplete keyboard output')
  if len(self.handle.read(65,600)) not in (64,65):raise OSError('Keyboard reply unavailable')
 def ensure(self):
  now=time.monotonic()
  if self.handle is not None and now-self.checked<2:return
  path=self.discover()
  if self.handle is not None and self.path==path:
   self.checked=now;return
  self.close();self.handle=hid.device()
  try:
   self.handle.open_path(path);self.path=path
   if self.kind=='keyboard':
    self.exchange(bytes((1,3,0,2)));self.exchange(bytes((13,1,34)));time.sleep(.5)
   self.checked=time.monotonic()
  except Exception:self.close();raise
 def write(self,colors):
  try:
   self.ensure()
   if self.kind=='mouse':
    report=bytes((0,7,0x22,1,1,3,*colors[0]))+bytes(56)
    if self.handle.write(report)!=len(report):raise OSError('Incomplete mouse output')
   else:
    data=bytes((35,0,0,0,18,0))+bytes(3)+bytes(v for rgb in colors for v in rgb)+bytes(5)
    self.exchange(bytes((6,1)),data)
   self.last=time.monotonic()
  except Exception:self.close();raise
 def close(self):
  if self.handle is not None:
   try:self.handle.close()
   except Exception:pass
  self.handle=None;self.path=None;self.checked=0.

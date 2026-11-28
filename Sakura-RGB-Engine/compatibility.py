"""Exclusive OpenRGB SDK compatibility backend (no native hardware writes)."""
from dataclasses import dataclass

@dataclass
class RGBDevice:
    name: str
    identifier: str
    led_count: int
    handle: object
    direct: bool

class CompatibilityBackend:
    def __init__(self, client_factory=None):
        self.client=None
        self.devices=[]
        self.client_factory=client_factory

    def connect(self):
        if self.client is not None:
            self.close()
        factory=self.client_factory
        if factory is None:
            from openrgb import OpenRGBClient
            factory=OpenRGBClient
        client=factory(address='127.0.0.1',port=6742,name='Sakura RGB Engine')
        try:
            devices=[]
            for i,device in enumerate(client.devices):
                modes=getattr(device,'modes',[])
                direct=any(str(m.name).strip().lower()=='direct' for m in modes)
                devices.append(RGBDevice(str(device.name),str(i),len(device.leds),device,direct))
        except Exception:
            client.disconnect()
            raise
        self.client=client
        self.devices=devices
        return devices

    def set_colors(self, device, colors):
        if self.client is None or not any(d is device for d in self.devices):
            raise ValueError('Device no longer connected')
        if not device.direct or device.led_count<1:
            raise ValueError('Direct lighting mode not advertised by this device')
        if len(colors)!=device.led_count or any(len(c)!=3 or any(type(v) is not int or not 0<=v<=255 for v in c) for c in colors):
            raise ValueError('Invalid LED frame')
        from openrgb.utils import RGBColor
        device.handle.set_mode('Direct')
        device.handle.set_colors([RGBColor(*c) for c in colors])

    def close(self):
        client,self.client=self.client,None
        self.devices=[]
        if client is not None:
            client.disconnect()

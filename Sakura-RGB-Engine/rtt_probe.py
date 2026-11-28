"""RTT3168 candidate transport, based on https://github.com/AzaOne/rtt3168ctl/blob/main/SPEC.md.
Read-only first: no unlock, bank writes, reset or commit until transport is verified.
Never detach, replace, or install drivers. No MSI access.
"""
import platform
def probe():
    if platform.system()!='Windows':raise RuntimeError('Windows only')
    import usb.core
    import usb.util
    import usb.backend.libusb1
    import libusb_package
    backend=usb.backend.libusb1.get_backend(find_library=libusb_package.find_library)
    if backend is None:raise RuntimeError('Bundled libusb backend unavailable')
    devices=list(usb.core.find(find_all=True,idVendor=0x093a,idProduct=0x2533,backend=backend))
    result={'device':'093A:2533','transport':'vendor USB control transfer','reference':'https://github.com/AzaOne/rtt3168ctl/blob/main/SPEC.md','stage':'transport probe only','reads':{},'errors':{},'initialisation_sent':False}
    if len(devices)!=1:
        result['errors']['discovery']=f'Expected one target, found {len(devices)}'
        return result
    dev=devices[0]
    try:
        if int(dev.idVendor)!=0x093a or int(dev.idProduct)!=0x2533 or int(dev.bcdDevice)!=0x0100:
            result['errors']['identity']='Unexpected USB revision'
            return result
        # Bank0 reference defaults at 0x00 and 0x01 are 0x31 and 0xA1.
        # Current bank is unknown; values are diagnostic, not proof of identity.
        for reg in (0,1):
            try:
                data=bytes(dev.ctrl_transfer(0xc0,0x01,0x0100,reg,1,timeout=1000))
                if len(data)!=1:raise ValueError('Unexpected response length')
                result['reads'][str(reg)]=data[0]
            except Exception as exc:
                result['errors'][str(reg)]={'type':type(exc).__name__,'message':str(exc),'errno':getattr(exc,'errno',None),'backend_error_code':getattr(exc,'backend_error_code',None)}
                break
    finally:
        usb.util.dispose_resources(dev)
    return result

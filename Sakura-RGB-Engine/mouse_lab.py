"""Experimental read-only CyberPowerPC M1-131 lab. No SET_REPORT calls."""
import platform
import ctypes as C
from ctypes import wintypes as W
from keyboard_probe import capabilities

def report_ids(path):
    # Windows HIDP_VALUE_CAPS is 72 bytes; ReportID is the third byte.
    kernel=C.WinDLL('kernel32',use_last_error=True)
    dll=C.WinDLL('hid',use_last_error=True)
    kernel.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,C.c_void_p,W.DWORD,W.DWORD,W.HANDLE]
    kernel.CreateFileW.restype=W.HANDLE
    kernel.CloseHandle.argtypes=[W.HANDLE]
    dll.HidD_GetPreparsedData.argtypes=[W.HANDLE,C.POINTER(C.c_void_p)]
    dll.HidD_GetPreparsedData.restype=C.c_ubyte
    dll.HidD_FreePreparsedData.argtypes=[C.c_void_p]
    dll.HidP_GetValueCaps.argtypes=[C.c_int,C.c_void_p,C.POINTER(W.USHORT),C.c_void_p]
    dll.HidP_GetValueCaps.restype=C.c_long
    handle=kernel.CreateFileW(path,0,3,None,3,0,None)
    if handle in (None,C.c_void_p(-1).value):raise OSError('Metadata handle unavailable')
    try:
        data=C.c_void_p()
        if not dll.HidD_GetPreparsedData(handle,C.byref(data)):raise OSError('No preparsed data')
        try:
            count=W.USHORT(16)
            buf=(C.c_ubyte*(72*16))()
            if dll.HidP_GetValueCaps(2,buf,C.byref(count),data)!=0x00110000:
                raise OSError('Cannot enumerate feature value capabilities')
            if count.value>16:raise ValueError('Unexpected capability count')
            return sorted({buf[i*72+2] for i in range(count.value)})
        finally:dll.HidD_FreePreparsedData(data)
    finally:kernel.CloseHandle(handle)

def snapshot():
    if platform.system()!='Windows':raise RuntimeError('Windows only')
    import hid
    matches=[d for d in hid.enumerate(0x093a,0x2533)
             if (d.get('vendor_id'),d.get('product_id'),d.get('manufacturer_string'),
                 d.get('release_number'),d.get('interface_number'),d.get('usage_page'),d.get('usage'))
             ==(0x093a,0x2533,'PixArt',256,1,0xff00,1)]
    if len(matches)!=1:raise RuntimeError('Expected exactly one matching PixArt mouse vendor collection')
    path=matches[0]['path']
    caps=capabilities(path.decode('utf-8') if isinstance(path,bytes) else path)
    if caps.get('FeatureReportByteLength')!=325 or caps.get('NumberFeatureValueCaps')!=3:
        raise RuntimeError('Unexpected mouse report layout')
    ids=report_ids(path.decode('utf-8') if isinstance(path,bytes) else path)
    if not ids or len(ids)>3:raise RuntimeError('Unexpected report IDs')
    result={'device':'093A:2533','revision':256,'report_ids':ids,'reports':{},'errors':{}}
    dev=hid.device()
    try:
        dev.open_path(path)
        for rid in ids:
            try:
                raw=bytes(dev.get_feature_report(rid,325))
                if not raw or raw[0]!=rid:raise ValueError('Unexpected report ID')
                result['reports'][str(rid)]=raw.hex()
            except Exception as exc:result['errors'][str(rid)]=type(exc).__name__+': '+str(exc)
    finally:dev.close()
    return result

def compare(before,after):
    changes={}
    for rid in before['reports'].keys() & after['reports'].keys():
        a=bytes.fromhex(before['reports'][rid]); b=bytes.fromhex(after['reports'][rid])
        if len(a)!=len(b):
            changes[rid]={'length_before':len(a),'length_after':len(b)}
        else:
            changes[rid]=[{'offset':i,'before':x,'after':y} for i,(x,y) in enumerate(zip(a,b)) if x!=y]
    return {'before':before,'after':after,'changes':changes}

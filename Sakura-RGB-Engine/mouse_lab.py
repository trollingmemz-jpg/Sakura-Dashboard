"""Experimental read-only CyberPowerPC M1-131 lab. No SET_REPORT calls."""
import platform
import ctypes as C
from ctypes import wintypes as W
from keyboard_probe import capabilities

def report_layout(path):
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
            rows=[]
            for i in range(count.value):
                b=bytes(buf[i*72:(i+1)*72])
                rows.append({'report_id':b[2],
                             'bit_size':int.from_bytes(b[18:20],'little'),
                             'report_count':int.from_bytes(b[20:22],'little'),
                             'bit_field':int.from_bytes(b[4:6],'little'),
                             'usage_page':int.from_bytes(b[:2],'little')})
            return rows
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
    path=path.decode('utf-8') if isinstance(path,bytes) else path
    layout=report_layout(path)
    ids=sorted({row['report_id'] for row in layout})
    if ids!=[16,17,18]:raise RuntimeError('Unexpected mouse report IDs')
    result={'device':'093A:2533','revision':256,'report_ids':ids,
            'feature_layout':layout,'feature_buffer_length':325,'reports':{},'errors':{}}
    # Static analysis of the supplied OEM hiddriver.dll (PE32, 2014-10-08).
    # SetFeature/GetFeature wrappers call HidD_SetFeature/GetFeature with
    # report ID zero and a fixed nine-byte buffer. Do not replay these on
    # a numbered-report device: the transport signatures do not match.
    result['oem_dll_baseline']={
        'sha256':'d0079da9a3305d08898328680c39ac5993fd4b5461939d019494b8ac4ba01d21',
        'architecture':'x86',
        'feature_report_id':0,
        'feature_buffer_length':9,
        'match':False,
        'reason':'OEM wrapper uses unnumbered nine-byte reports; target advertises numbered reports 16–18 and 325-byte feature buffer.',
        'write_enabled':False
    }
    kernel=C.WinDLL('kernel32',use_last_error=True)
    dll=C.WinDLL('hid',use_last_error=True)
    kernel.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,C.c_void_p,W.DWORD,W.DWORD,W.HANDLE]
    kernel.CreateFileW.restype=W.HANDLE
    kernel.CloseHandle.argtypes=[W.HANDLE]
    dll.HidD_GetFeature.argtypes=[W.HANDLE,C.c_void_p,W.ULONG]
    dll.HidD_GetFeature.restype=C.c_ubyte
    def error_info():
        code=C.get_last_error()
        return {'winerror':code,'message':C.FormatError(code).strip() if code else 'No extended error available'}
    handle=kernel.CreateFileW(path,0x80000000,3,None,3,0,None)
    if handle in (None,C.c_void_p(-1).value):
        result['open_error']=error_info()
        return result
    try:
        for rid in ids:
            buf=(C.c_ubyte*325)()
            buf[0]=rid
            C.set_last_error(0)
            if dll.HidD_GetFeature(handle,buf,len(buf)):
                result['reports'][str(rid)]=bytes(buf).hex()
            else:
                result['errors'][str(rid)]=error_info()
    finally:kernel.CloseHandle(handle)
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

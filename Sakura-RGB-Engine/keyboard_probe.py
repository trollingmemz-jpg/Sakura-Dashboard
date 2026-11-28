"""Read-only HID metadata. No input reports, output reports, or feature commands."""
import ctypes as C
from ctypes import wintypes as W
import platform
import subprocess
import json

class Caps(C.Structure):
    _fields_ = [('Usage',W.USHORT),('UsagePage',W.USHORT),
        ('InputReportByteLength',W.USHORT),('OutputReportByteLength',W.USHORT),
        ('FeatureReportByteLength',W.USHORT),('Reserved',W.USHORT*17)] + [
        (name,W.USHORT) for name in ('NumberLinkCollectionNodes','NumberInputButtonCaps',
        'NumberInputValueCaps','NumberInputDataIndices','NumberOutputButtonCaps',
        'NumberOutputValueCaps','NumberOutputDataIndices','NumberFeatureButtonCaps',
        'NumberFeatureValueCaps','NumberFeatureDataIndices')]

def capabilities(path):
    kernel=C.WinDLL('kernel32',use_last_error=True)
    dll=C.WinDLL('hid',use_last_error=True)
    kernel.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,C.c_void_p,W.DWORD,W.DWORD,W.HANDLE]
    kernel.CreateFileW.restype=W.HANDLE
    kernel.CloseHandle.argtypes=[W.HANDLE]
    dll.HidD_GetPreparsedData.argtypes=[W.HANDLE,C.POINTER(C.c_void_p)]
    dll.HidD_GetPreparsedData.restype=C.c_ubyte
    dll.HidD_FreePreparsedData.argtypes=[C.c_void_p]
    dll.HidP_GetCaps.argtypes=[C.c_void_p,C.POINTER(Caps)]
    dll.HidP_GetCaps.restype=C.c_long
    handle=kernel.CreateFileW(path,0,3,None,3,0,None)
    if handle==C.c_void_p(-1).value or handle is None:
        return {'metadata_error':C.get_last_error()}
    try:
        data=C.c_void_p()
        if not dll.HidD_GetPreparsedData(handle,C.byref(data)):
            return {'metadata_error':C.get_last_error()}
        try:
            caps=Caps()
            status=dll.HidP_GetCaps(data,C.byref(caps))
            if status!=0x00110000:return {'caps_status':hex(status & 0xffffffff)}
            return {name:int(getattr(caps,name)) for name,_ in Caps._fields_ if name!='Reserved'}
        finally:dll.HidD_FreePreparsedData(data)
    finally:kernel.CloseHandle(handle)

def collect():
    if platform.system()!='Windows':raise RuntimeError('Windows only')
    import hid
    devices=hid.enumerate()
    targets={(0x30fa,0x2350),(0x093a,0x2533)}
    targets.update((d['vendor_id'],d['product_id']) for d in devices
                   if d.get('usage_page')==1 and d.get('usage')==6)
    rows=[]
    for d in devices:
        v,p=d['vendor_id'],d['product_id']
        if (v,p) not in targets or v==0x1462:continue
        row={k:d.get(k) for k in ('manufacturer_string','product_string','release_number','interface_number','usage_page','usage')}
        row['identifier']=f'{v:04X}:{p:04X}'
        path=d.get('path')
        try:
            if isinstance(path,bytes):path=path.decode('utf-8')
            row['capabilities']=capabilities(path) if path else {'metadata_error':'No path'}
        except Exception as exc:row['capabilities']={'metadata_error':type(exc).__name__}
        rows.append(row)
    # Restrict PnP inventory to the known CyberPower controllers. Never export instance paths or serials.
    command=r"Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match 'VID_30FA&PID_2350|VID_093A&PID_2533' } | Select-Object FriendlyName,Class,Manufacturer,Status | ConvertTo-Json -Compress"
    try:
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],capture_output=True,text=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),check=True)
        pnp=json.loads(result.stdout or '[]')
    except Exception as exc:pnp={'error':type(exc).__name__}
    return {'os':platform.system(),'windows_version':platform.release(),'collections':rows,'cyberpower_pnp':pnp,
            'limitations':'HID metadata only; does not reveal proprietary RGB commands. No keystrokes, device paths or serial numbers collected.'}

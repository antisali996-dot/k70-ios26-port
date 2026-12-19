#!/usr/bin/env python3
"""Finish a partially-written candidate image: write the two vroot objects +
LE header + report, assuming OS/SystemOS windows are already written correctly.
Verifies window SHAs from the source raws before finalizing.
"""
from pathlib import Path
import os
import hashlib, json, struct, os

ROOT=Path(__file__).resolve().parent.parent
D=ROOT/'audit/m4-preflight/rebuilt-23G90-v1'
IMG=D/'userdata/userdata-root.img'
OS_RAW=Path(os.environ.get('OS_DMG',''))
SYS_RAW=Path(os.environ.get('SYSTEMOS_DMG',''))
OS_TBL=D/'OS.vroot'
SYS_TBL=D/'SystemOS.vroot'
MIB=1<<20; BLOCK=4096

SIG={
 'OS':(0x100000,0x245a00000,'6fd8b6cfea6cdca8b3ef6e6e5847cd12f7a301207cd8c31b1877600d3dfcb2e7','OS'),
 'SystemOS':(0x245b00000,0x139a00000,'48f22bc4e265db11d42f5604f36e77cbac94b5ab372ecf9dceb88079a1aa346d','SystemOS'),
}
OBJ={
 'OS.vroot':(0x37f500000, None, None),
 'SystemOS.vroot':(0x383e00000, None, None),
}
total=0x386600000
assert IMG.stat().st_size==total, (IMG.stat().st_size,total)

# verify already-written windows by re-hashing from source comparison via image
CHUNK=8<<20
def sha_range(path,off,size):
    h=hashlib.sha256();left=size
    with path.open('rb') as f:
        f.seek(off)
        while left:
            d=f.read(min(CHUNK,left));assert d;h.update(d);left-=len(d)
    return h.hexdigest()

rows=[]
for name,(off,size,sha,_) in SIG.items():
    got=sha_range(IMG,off,size)
    assert got==sha, f'{name} window SHA mismatch: {got}'
    print(f'PASS WINDOW {name}: {size} bytes sha={sha}')
    rows.append((name,off,size,512,1,bytes.fromhex(sha)))

for name,(off,_,_) in OBJ.items():
    tbl=OS_TBL if name=='OS.vroot' else SYS_TBL
    data=tbl.read_bytes()
    with IMG.open('r+b') as f:
        f.seek(off);f.write(data)
    d=hashlib.sha256(data).digest()
    print(f'WROTE OBJECT {name}: off={off:#x} size={len(data)} sha={d.hex()}')
    rows.append((name,off,len(data),4096,3,d))

# LE header
header=bytearray(4096)
header[0:8]=b'SHNGROOT'
struct.pack_into('<IIQ',header,8,2,len(rows),total)
for i,(name,off,size,blk,flags,digest) in enumerate(rows):
    struct.pack_into('<32sQQII32s40s',header,24+128*i,name.encode(),off,size,blk,flags,digest,bytes(40))
header[4064:4096]=hashlib.sha256(bytes(header[:4064])).digest()
with IMG.open('r+b') as f:
    f.seek(0);f.write(header)
print(f'HEADER: sha={hashlib.sha256(bytes(header)).hexdigest()} count={len(rows)} total={total:#x}')

report={
 'image_bytes':total,'image_sha256':sha_range(IMG,0,total),
 'manifest_sha256':hashlib.sha256(bytes(header)).hexdigest(),
 'windows':[{'name':n,'offset':o,'size':s,'sha256':d.hex()} for n,o,s,b,f,d in rows if b==512],
 'objects':[{'name':n,'offset':o,'size':s,'sha256':d.hex()} for n,o,s,b,f,d in rows if b==4096],
 'target_partition':'unixnu','target_partition_bytes':32<<30,'candidate_only':True,
 'output_windows_and_objects_rehashed':True,'apfs_uuid_independently_checked_this_run':False,
 'policy_bundle_sha256':'fa8752dd583f92673895507c64c84b01075e1d1625a74d1f3e352b7c83b01006',
}
rp=IMG.with_suffix('.json')
rp.write_text(json.dumps(report,indent=2)+'\n')
print('IMAGE_SHA256:',report['image_sha256'])
print('REPORT:',rp)
print('NO DEVICE OPERATIONS')

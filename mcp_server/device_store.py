"""Persist credentials for this OS user and this platform only."""
import base64
import json
import os
from pathlib import Path
import tempfile
from datetime import datetime


def save_device(identity, api, data, paired):
    record = dict(username=data['username'],role=data.get('role') or '',api=api.rstrip('/'),
                  paired=paired,device_id=data.get('id'),bound_at=datetime.now().isoformat(timespec='seconds'))
    if os.name=='nt':
        import win32crypt
        encrypted=win32crypt.CryptProtectData(data['token'].encode(), 'Team Project', None, None, None, 1)
        record['protected']=base64.b64encode(encrypted).decode('ascii')
    else:
        record['token']=data['token']
    identity.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=identity.parent,mode='w',encoding='utf8',delete=False) as f:
        json.dump(record,f,ensure_ascii=False)
    try:
        os.replace(f.name,identity)
    finally:
        Path(f.name).unlink(missing_ok=True)


def load_device(identity, api):
    try:
        record=json.loads(identity.read_text('utf8'))
        if not isinstance(record,dict) or record.get('api',api.rstrip('/'))!=api.rstrip('/'):
            return {}
        if record.get('protected'):
            import win32crypt
            encrypted=base64.b64decode(record['protected'],validate=True)
            record['token']=win32crypt.CryptUnprotectData(encrypted,None,None,None,1)[1].decode()
        return record
    except Exception:
        # A missing, damaged or foreign Windows profile requires a new binding.
        return {}

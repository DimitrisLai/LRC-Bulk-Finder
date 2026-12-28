"""Crash-tolerant, append-only per-song stage checkpoints for v2.1.21.

Only local metadata/diagnostics; no lyrics, audio or ID3 bytes are changed.
A partial final JSONL line is ignored, and all entries require unchanged
file identity, size, timestamps and identical search configuration.
"""
from __future__ import annotations
import hashlib
import json
import math
import os
import uuid
from pathlib import Path
from startup_io import read_jsonl_snapshot, StartupBudgetExceeded


SCHEMA = 2


def file_stamp(stat):
    """Match the metadata index identity in addition to size and mtime."""
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns



def checkpoint_signature(version, settings, config_files=(), snapshot=None):
    inputs=[]
    for filename in config_files:
        path=Path(filename)
        if path.is_file():
            inputs.append((path.name, hashlib.sha256(path.read_bytes()).hexdigest()))
        else:
            inputs.append((path.name, None))
    dbinfo=None
    if snapshot:
        db=Path(snapshot)
        try:
            info=db.stat()
            dbinfo=(str(db.resolve()), file_stamp(info))
        except OSError:
            dbinfo=(str(db), 'missing')
    source=json.dumps([version,settings,inputs,dbinfo],
                      sort_keys=True,ensure_ascii=False,default=str)
    return hashlib.sha256(source.encode('utf-8')).hexdigest()


class SearchCheckpoint:
    """The newest fully written event for a particular MP3 and stage wins."""
    def __init__(self, folder, version, signature):
        self.path=Path(folder)/('LRC_Run_Checkpoint_v'+version.replace('.','_')+'.jsonl')
        self.signature=signature
        self.run_id=uuid.uuid4().hex  # stable on restart; new after journal reset
        self.attempt_id=uuid.uuid4().hex  # never mix retry chains across launches
        self.entries={}
        self.loaded=0
        self.invalid_lines=0
        def consume(data,record):
            if record.get('signature')!=signature or record.get('schema')!=SCHEMA:
                return
            path=record['path']
            stage=record['round']
            if not isinstance(path,str) or not path or type(stage) is not int or stage not in (1,2,3):
                raise ValueError('Invalid checkpoint track or round')
            if not isinstance(record.get('status'),str) or not record['status']:
                raise ValueError('Missing checkpoint status')
            row=record.get('row',[])
            if not isinstance(row,list) or (len(row)>5 and not isinstance(row[5],str)):
                raise ValueError('Invalid checkpoint result')
            for key in ('provider_rows','review_rows','http_rows'):
                rows=record.get(key,[])
                if not isinstance(rows,list) or any(not isinstance(item,list) for item in rows):
                    raise ValueError('Invalid checkpoint details')
            for item in record.get('provider_rows',[]):
                if (len(item)!=8 or not isinstance(item[0],str) or item[1]!=stage or
                        not all(isinstance(item[i],str) for i in (2,3,4,6)) or
                        type(item[5]) not in (int,float) or not 0<=item[5]<math.inf or
                        type(item[7]) is not int or item[7]<0):
                    raise ValueError('Invalid checkpoint provider result')
            retry=record.get('retry_targets',[])
            if not isinstance(retry,list) or any(not isinstance(item,str) for item in retry):
                raise ValueError('Invalid checkpoint retry list')
            data['entries'][(path,stage)]=record
            if isinstance(record.get('run_id'),str):data['run_id']=record['run_id']
        try:
            data=read_jsonl_snapshot(self.path,lambda:{'entries':{},'run_id':self.run_id,'invalid':0},consume,
                label='PREFLIGHT CHECKPOINT',progress=lambda msg:print(msg,flush=True),
                max_record_bytes=4*1024*1024,on_invalid=lambda data:data.update(invalid=data['invalid']+1))
            self.entries=data['entries']
            self.run_id=data['run_id']
            self.loaded=len(self.entries)
            self.invalid_lines=data['invalid']
        except (OSError,StartupBudgetExceeded) as error:
            print('Resume cache unavailable this run; original checkpoint preserved:',error,flush=True)

    def get(self, song, stage):
        path=Path(song)
        record=self.entries.get((str(path.resolve()),stage))
        if record is None:return None
        try:
            stat=path.stat()
            # Leave old entries on disk but never replay unidentifiable files.
            if (not stat.st_ino or record.get('file_stamp')!=list(file_stamp(stat)) or
                    record.get('file_size')!=stat.st_size or record.get('file_mtime_ns')!=stat.st_mtime_ns):
                return None
            if record.get('status') in ('SAVED','EXISTS') and not path.with_suffix('.lrc').is_file():
                return None
            # A failed, skipped or rate-limited provider can recover on a later
            # search. Its partial result is never a completed stage.
            if record.get('metadata_deferred'):return None
            if record.get('status')=='TIMEOUT':
                # Only replay a timeout as a link to a completed retry from
                # that same execution. Never replay a final failed attempt.
                if stage>=3 or not record.get('retry_targets') or not record.get('attempt_id'):
                    return None
                after=self.get(path,stage+1)
                if after is None or after.get('attempt_id')!=record['attempt_id']:
                    return None
            if record.get('status') in ('INTERRUPTED','SERVER_ERROR','DEFERRED_RATE_LIMIT',
                                        'NOT_FOUND_PARTIAL','REVIEW_PARTIAL'):
                return None
        except OSError:
            return None
        return record

    def _repair_incomplete_tail(self):
        """Do not append to half-written JSON that would corrupt the next event.

        Keep intact newline-delimited records. The interrupted final fragment
        is discarded only when it cannot parse; valid no-newline JSON is kept.
        """
        if not self.path.is_file():
            return
        with self.path.open("rb+") as stream:
            stream.seek(0,os.SEEK_END)
            size=stream.tell()
            if not size:
                return
            stream.seek(-1,os.SEEK_END)
            if stream.read(1)==b"\n":
                return
            chunk=min(size,1024*1024)
            stream.seek(-chunk,os.SEEK_END)
            tail=stream.read(chunk)
            cut=tail.rfind(b"\n")
            last=tail[cut+1:]
            try:
                json.loads(last.decode("utf-8"))
            except (ValueError,UnicodeError):
                if cut<0 and size>chunk:
                    # Oversize final line: don't risk wiping valid history.
                    raise OSError("checkpoint has an oversized unterminated line")
                stream.truncate(size-len(last))
            else:
                stream.seek(0,os.SEEK_END)
                stream.write(b"\n")

    def save(self, song, stage, status, detail, retry_targets, reviewed,
             row, review_rows, provider_rows, http_rows, *, expected_stamp=None, metadata_deferred=False):
        try:
            path=Path(song).resolve()
            stat=path.stat()
        except OSError as error:
            print('WARNING: cannot checkpoint unavailable audio:',error)
            return False
        if expected_stamp is not None and expected_stamp!=file_stamp(stat):
            print('WARNING: skipping checkpoint for changed audio:',path)
            return False
        record={
            'schema':SCHEMA,'file_stamp':list(file_stamp(stat)),'signature':self.signature,'run_id':self.run_id,'attempt_id':self.attempt_id,
            'path':str(path),
            'round':int(stage),'file_size':stat.st_size,
            'file_mtime_ns':stat.st_mtime_ns,
            'status':status,'detail':detail,'metadata_deferred':bool(metadata_deferred),
            'retry_targets':sorted(retry_targets),'reviewed':bool(reviewed),
            'row':row,'review_rows':review_rows,
            'provider_rows':provider_rows,'http_rows':http_rows,
        }
        try:
            self._repair_incomplete_tail()
            with self.path.open('a',encoding='utf-8',newline='\n') as output:
                output.write(json.dumps(record,ensure_ascii=False,separators=(',',':'))+'\n')
                output.flush()
                os.fsync(output.fileno())
        except OSError as error:
            print('WARNING: per-song checkpoint write failed:',error)
            return False
        self.entries[(str(path),int(stage))]=record
        return True

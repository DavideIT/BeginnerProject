"""Result cache is scoped to the current job. Failures are never promoted to passes."""
import hashlib,json,os,tempfile
from pathlib import Path
class Cache:
    def __init__(self,path,group,versions):
        self.base=Path(path)/group
        self.base.mkdir(exist_ok=True,parents=True)
        self.versions=json.dumps(versions,sort_keys=True).encode()
        self.hits=self.misses=0

    def call(self,inputs,fn,force=False):
        h=hashlib.sha256(self.versions)
        for src in inputs:
            with Path(src).open("rb") as f:h.update(hashlib.file_digest(f,"sha256").digest())
        path=self.base/(h.hexdigest()+".json")
        if not force and path.is_file():
            try:
                doc=json.loads(path.read_text())
                if hashlib.sha256(doc["result"].encode()).hexdigest()==doc["digest"]:
                    result=json.loads(doc["result"])
                    self.hits+=1
                    return result
            except (OSError,ValueError,TypeError,KeyError):pass
        self.misses+=1
        value=fn()
        data=json.dumps(value,allow_nan=False)
        with tempfile.NamedTemporaryFile(dir=self.base,mode="w",delete=False) as t:
            json.dump({"result":data,"digest":hashlib.sha256(data.encode()).hexdigest()},t)
        os.replace(t.name,path)
        return value

def select(targets,changed,full=False):
    """Unknown files conservatively invalidate all targets."""
    from fnmatch import fnmatchcase
    result=[]
    for f in changed:
        affected=[t["id"] for t in targets if any(fnmatchcase(f,p) for p in t["depends"])]
        if not affected:full=True
        result.extend(affected)
    return [t["id"] for t in targets if full or t["id"] in result]

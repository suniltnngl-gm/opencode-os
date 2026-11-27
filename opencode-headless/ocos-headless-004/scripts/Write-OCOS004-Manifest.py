import hashlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "MANIFEST.sha256"
def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()
files=sorted(
    p for p in ROOT.rglob("*")
    if p.is_file()
    and p != MANIFEST
    and "__pycache__" not in p.parts
    and p.suffix.lower() not in {".pyc",".pyo"}
)
lines=[f"{digest(p)}  {p.relative_to(ROOT).as_posix()}" for p in files]
MANIFEST.write_text("\n".join(lines)+"\n",encoding="utf-8")
failures=[]
for line in MANIFEST.read_text(encoding="utf-8").splitlines():
    expected,rel=line.split("  ",1)
    target=(ROOT/rel).resolve(strict=True)
    try:
        target.relative_to(ROOT.resolve())
    except ValueError:
        failures.append(rel+":path_escape")
        continue
    if digest(target)!=expected:
        failures.append(rel+":hash_mismatch")
print({"entries":len(lines),"verified":len(lines)-len(failures),"failures":failures})
if failures:
    raise SystemExit(1)

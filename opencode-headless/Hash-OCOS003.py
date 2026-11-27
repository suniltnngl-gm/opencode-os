import hashlib, json
from pathlib import Path
root=Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\ocos-headless-003")
paths=[
 root/"MANIFEST.sha256",
 root/"README.md",
 root/"config.json",
 root/"ocosctl.py",
 root/"ocos_coordinator"/"session_coordinator.py",
 root/"tests"/"test_session_coordinator.py",
 root/"docs"/"WORKFLOW.md",
 root/"schemas"/"coordinator-run-record.schema.json",
 root/"tracking"/"verification.json",
 root/"tracking"/"implementation.json",
 root/"tracking"/"synthetic-tests.txt",
 root/"tracking"/"live-v024-validation.json",
]
for p in paths:
    b=p.read_bytes()
    print(json.dumps({"path":p.relative_to(root).as_posix(),"bytes":len(b),"sha256":hashlib.sha256(b).hexdigest()}))

import json, sys
from pathlib import Path
root=Path(r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless")
sys.path.insert(0,str(root/"aether-foundation"))
sys.path.insert(0,str(root/"ocos-headless-003"))
from ocos_coordinator import OpenCodeSessionCoordinator
result=OpenCodeSessionCoordinator.validate_run_evidence(
 root/"runs-v0.2.4"/"20261103-122758-842",
 evidence_root=root/"runs-v0.2.4"
)
print(json.dumps(result,indent=2))

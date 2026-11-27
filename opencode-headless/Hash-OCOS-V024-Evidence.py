import hashlib, json, os
paths = [
r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\Invoke-OpenCodeHeadless-v024.ps1",
r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\Test-OpenCodeHeadless-v024.ps1",
r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\V0.2.4-SESSION-IDENTITY-ISOLATION.md",
r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\runs-v0.2.4\OCOS-HEADLESS-002-verification.json",
r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\runs-v0.2.4\20261103-122758-842\run-metadata.json",
r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\runs-v0.2.4\20261103-122758-842\session-link.json",
]
for p in paths:
    with open(p, "rb") as f:
        b = f.read()
    print(json.dumps({"path": p, "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}))

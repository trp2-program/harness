"""Start a Cloudflare quick tunnel to the local harness and print its https address."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

PORT = sys.argv[1] if len(sys.argv) > 1 else "8080"
CANDIDATES = [shutil.which("cloudflared"), r"C:\Program Files (x86)\cloudflared\cloudflared.exe"]
exe = next((c for c in CANDIDATES if c and Path(c).exists()), None)
if not exe:
    sys.exit("cloudflared not found; install it (winget install Cloudflare.cloudflared)")

proc = subprocess.Popen(
    [exe, "tunnel", "--no-autoupdate", "--url", f"http://localhost:{PORT}"],
    stderr=subprocess.STDOUT,
    stdout=subprocess.PIPE,
    text=True,
)
out = Path("state/tunnel_url.txt")
out.parent.mkdir(exist_ok=True)
for line in proc.stdout:
    m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
    if m:
        out.write_text(m.group(0) + "/mcp\n")
        print(f"Front door: {m.group(0)}/mcp", flush=True)
proc.wait()

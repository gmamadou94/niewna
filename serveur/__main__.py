"""python -m serveur [--port 8502] : démarre Nieuwna sur le réseau local."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn  # noqa: E402

if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=8502)
    a.add_argument("--hote", default="0.0.0.0")
    o = a.parse_args()
    uvicorn.run("serveur.app:app", host=o.hote, port=o.port, log_level="warning", proxy_headers=False)

"""Convenience launcher: python run.py  ->  http://127.0.0.1:8000

Environment variables:
  HOST / WAVETUBE_HOST    bind address (default 127.0.0.1, or 0.0.0.0 when RENDER is set)
  PORT / WAVETUBE_PORT    port (default 8000)
  WAVETUBE_RELOAD         set to 0 to disable auto-reload (always disabled on Render)
"""
import os

import uvicorn

if __name__ == "__main__":
    on_render = bool(os.environ.get("RENDER"))
    host = os.environ.get("HOST") or os.environ.get("WAVETUBE_HOST") or ("0.0.0.0" if on_render else "127.0.0.1")
    port = int(os.environ.get("PORT") or os.environ.get("WAVETUBE_PORT") or "8000")
    reload = (not on_render) and os.environ.get("WAVETUBE_RELOAD", "1") != "0"
    print(f"WaveTube running at http://{host}:{port}")
    uvicorn.run("app.main:app", host=host, port=port, reload=reload)

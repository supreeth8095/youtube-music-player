"""Convenience launcher: python run.py  ->  http://127.0.0.1:8000"""
import os

import uvicorn

if __name__ == "__main__":
    host = os.environ.get("WAVETUBE_HOST", "127.0.0.1")
    port = int(os.environ.get("WAVETUBE_PORT", os.environ.get("PORT", "8000")))
    reload = os.environ.get("WAVETUBE_RELOAD", "1") != "0"
    print(f"WaveTube running at http://{host}:{port}")
    uvicorn.run("app.main:app", host=host, port=port, reload=reload)

"""Optional web dashboard for OLMON.

This subpackage provides a FastAPI/Uvicorn server, HTTP endpoints and a
WebSocket telemetry stream. It is only imported when web mode is requested, so
terminal mode never depends on these optional packages.
"""

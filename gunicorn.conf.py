"""Gunicorn settings for local runs and Render deployments.

Render injects GUNICORN_CMD_ARGS (including --bind=0.0.0.0:10000) for Python
services, and those arguments override this file. Locally, this keeps plain
`gunicorn app:app` listening on 0.0.0.0:$PORT with one worker and a few
threads, which suits SQLite's single-writer model.
"""
from __future__ import annotations

import os

bind = f"0.0.0.0:{os.getenv('PORT', '10000')}"
workers = 1
threads = 4
timeout = 60

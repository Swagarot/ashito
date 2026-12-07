"""Gunicorn settings (loaded automatically from the working directory)."""
import os

bind = "0.0.0.0:8080"
# One worker on purpose: rate-limit counters, caches and the AI jobs live in
# this process's memory. Threads handle the concurrent requests.
workers = 1
# Each open AI chat polls every 1.5 s, next to syncing and photo uploads:
# 8 is plenty for a handful of people. WEB_THREADS in .env changes it. The
# database pool allows 15 connections (threads + AI_MAX_JOBS must fit).
threads = max(2, min(int(os.environ.get("WEB_THREADS") or 8), 12))
accesslog = "-"
# Unused, and the container's files are read-only (compose: read_only).
control_socket_disable = True

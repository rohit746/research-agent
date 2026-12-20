#!/usr/bin/env python3
"""PreToolUse hook for Read: steer agents to passage retrieval on long saved source pages.

Reading a 100k-char page end to end burns context (and Pro usage). When an agent Reads a saved page
under research/*/sources/ or .cache/pages/ that is longer than LIMIT without offset/limit, block it and
say how to get the relevant passages instead. Reads with offset/limit (e.g. around a find hit) pass.
"""
import json
import os
import re
import sys

LIMIT = 12000  # chars, matches LONG_PAGE in web.py

try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)
if data.get("tool_name") != "Read":
    sys.exit(0)
inp = data.get("tool_input") or {}
path = inp.get("file_path") or ""
if inp.get("limit") or inp.get("offset"):
    sys.exit(0)
if not re.search(r"/research/[^/]+/sources/|/\.cache/pages/", path) or not path.endswith(".md"):
    sys.exit(0)
try:
    size = os.path.getsize(path)
except OSError:
    sys.exit(0)
if size <= LIMIT:
    sys.exit(0)

folder = os.path.dirname(path)
print(
    f"This saved page is {size:,} bytes, too long to read end to end. Get just the relevant passages "
    f"(with line numbers) instead:\n"
    f'  tools/web.py find "<your question>" "{path}"\n'
    f'  or across the whole folder: tools/web.py find "<your question>" "{folder}"\n'
    f"  (MCP: find_passages(query, paths=[...]))\n"
    f"Then Read with offset/limit around the hits. If you really need all of it, Read it in parts with offset/limit.",
    file=sys.stderr,
)
sys.exit(2)

"""Lists only the commands an agent has run, not what they returned, to see whether a reviewer keeps to its files.

    agent-commands.py <the output_file its start named> [how many of the last]
"""

import json
import os
import sys

seen = []
ids = set()
for line in open(os.path.realpath(sys.argv[1])):
    try:
        content = (json.loads(line).get("message") or {}).get("content")
    except ValueError:
        continue
    for block in content if isinstance(content, list) else []:
        if block.get("type") == "tool_use" and block["id"] not in ids:
            ids.add(block["id"])
            asked = block["input"]
            what = str(asked.get("command") or asked.get("file_path") or asked).replace("\n", " ; ")
            seen.append(f"{len(ids)} {block['name']} {what[:200]}")
print("\n".join(seen[-int(sys.argv[2]) :] if len(sys.argv) > 2 else seen))

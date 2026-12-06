#!/usr/bin/env python3
"""Convert ABP domain rules (||domain^) into Chrome Manifest V3 declarativeNetRequest rules.json."""
import json
import sys
from pathlib import Path


def convert_abp_to_dnr(input_path: Path, output_path: Path, limit: int = 25000) -> int:
    rules = []
    rule_id = 1
    for raw in input_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith(("!", "#", "[")) or "##" in line:
            continue
        if line.startswith("@@||"):
            domain = line[4:].split("$")[0].rstrip("^")
            if domain and "/" not in domain:
                rules.append({
                    "id": rule_id,
                    "priority": 2,
                    "action": {"type": "allow"},
                    "condition": {"urlFilter": f"||{domain}^"},
                })
                rule_id += 1
        elif line.startswith("||"):
            domain = line[2:].split("$")[0].rstrip("^")
            if domain and "/" not in domain:
                rules.append({
                    "id": rule_id,
                    "priority": 1,
                    "action": {"type": "block"},
                    "condition": {"urlFilter": f"||{domain}^"},
                })
                rule_id += 1
        if len(rules) >= limit:
            break

    output_path.write_text(json.dumps(rules, indent=2), encoding="utf-8")
    return len(rules)


if __name__ == "__main__":
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("lists/custom-rules.txt")
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("extension/rules.json")
    count = convert_abp_to_dnr(src, dst)
    print(f"Generated {count} MV3 DNR rules -> {dst}")

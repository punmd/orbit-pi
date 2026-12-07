#!/usr/bin/env python3
"""
Shared ABP Filter Parser -> Manifest V3 declarativeNetRequest rules.json generator.
Supports local ABP files (lists/custom-rules.txt) and optional remote URLs
(EasyList / Thai Adblock List).
"""
import argparse
import json
import urllib.request
from pathlib import Path
from typing import Iterable, List, Tuple


def parse_abp_lines(lines: Iterable[str]) -> Tuple[List[str], List[str]]:
    blocked: List[str] = []
    allowed: List[str] = []
    seen_blk = set()
    seen_alw = set()

    for raw in lines:
        line = raw.strip()
        if not line or line.startswith(("!", "#", "[")) or any(m in line for m in ("##", "#@#", "#?#")):
            continue
        if line.startswith("@@||"):
            dom = line[4:].split("$")[0].rstrip("^").lower()
            if dom and "/" not in dom and "*" not in dom and "." in dom and dom not in seen_alw:
                seen_alw.add(dom)
                allowed.append(dom)
        elif line.startswith("||"):
            dom = line[2:].split("$")[0].rstrip("^").lower()
            if dom and "/" not in dom and "*" not in dom and "." in dom and dom not in seen_blk:
                seen_blk.add(dom)
                blocked.append(dom)
    return blocked, allowed


def build_dnr_rules(sources: List[str], output_path: Path, limit: int = 25000) -> int:
    all_lines: List[str] = []
    for src in sources:
        if src.startswith(("http://", "https://")):
            try:
                req = urllib.request.Request(src, headers={"User-Agent": "OrbitPi-ABP/1.0"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    lines = resp.read().decode("utf-8", errors="ignore").splitlines()
                    all_lines.extend(lines)
                    print(f"[OK] Fetched {src} ({len(lines)} lines)")
            except Exception as exc:
                print(f"[WARN] Skipping {src}: {exc}")
        else:
            p = Path(src)
            if p.is_file():
                lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
                all_lines.extend(lines)
                print(f"[OK] Loaded {src} ({len(lines)} lines)")

    blocked, allowed = parse_abp_lines(all_lines)
    rules = []
    rule_id = 1

    for dom in allowed:
        rules.append({
            "id": rule_id,
            "priority": 2,
            "action": {"type": "allow"},
            "condition": {"urlFilter": f"||{dom}^"},
        })
        rule_id += 1
        if len(rules) >= limit:
            break

    for dom in blocked:
        if len(rules) >= limit:
            break
        rules.append({
            "id": rule_id,
            "priority": 1,
            "action": {"type": "block"},
            "condition": {"urlFilter": f"||{dom}^"},
        })
        rule_id += 1

    output_path.write_text(json.dumps(rules, indent=2), encoding="utf-8")
    return len(rules)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Convert ABP filter lists to Chrome MV3 rules.json")
    parser.add_argument("sources", nargs="*", default=["lists/custom-rules.txt"], help="Local paths or URLs")
    parser.add_argument("-o", "--output", default="extension/rules.json", help="Output rules.json path")
    parser.add_argument("--limit", type=int, default=25000, help="Max DNR static rules")
    args = parser.parse_args()

    count = build_dnr_rules(args.sources, Path(args.output), limit=args.limit)
    print(f"Generated {count} MV3 DNR rules -> {args.output}")

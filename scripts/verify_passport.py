#!/usr/bin/env python3
"""离线验证 AIOps 证据护照（zip 或解压目录）。不依赖后端与数据库。

用法：python scripts/verify_passport.py <passport.zip|dir> [--hmac-key KEY]
退出码：0 PASS；1 FAIL；2 用法/文件错误。
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import sys
import tempfile
import zipfile
from pathlib import Path


def canonical(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify(root: Path, hmac_key: str | None) -> list[str]:
    problems: list[str] = []
    manifest_path = root / "manifest.json"
    timeline_path = root / "timeline.jsonl"
    incident_path = root / "incident.json"
    for path in (manifest_path, timeline_path, incident_path):
        if not path.is_file():
            return [f"缺少 {path.name}"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    core = {k: v for k, v in manifest.items() if k not in {"manifest_sha256", "hmac_sha256"}}
    if sha(canonical(core)) != manifest.get("manifest_sha256"):
        problems.append("manifest_sha256 不匹配：manifest 被改动")
    prev = "0" * 64
    records = []
    for line_no, line in enumerate(timeline_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            problems.append(f"timeline.jsonl 第 {line_no} 行不是 JSON")
            break
        data = {k: rec.get(k) for k in ("seq", "id", "kind", "created_at", "payload")}
        entry_hash = sha(prev.encode("ascii") + b"\n" + canonical(data))
        expected = (
            manifest.get("records", [])[len(records)]
            if len(records) < len(manifest.get("records", []))
            else None
        )
        if (
            expected is None
            or expected.get("hash") != entry_hash
            or expected.get("prev_hash") != prev
        ):
            problems.append(
                f"审计链断裂于 seq={rec.get('seq')}（第 {line_no} 行）: 期望 hash 不匹配"
            )
            break
        records.append(entry_hash)
        prev = entry_hash
    if not problems:
        if len(records) != manifest.get("record_count"):
            problems.append(
                f"记录条数不符：timeline {len(records)} != manifest {manifest.get('record_count')}"
            )
        elif prev != manifest.get("root_hash"):
            problems.append("root_hash 不匹配")
    incident = json.loads(incident_path.read_text(encoding="utf-8"))
    snap = {
        k: incident.get(k)
        for k in ("id", "scenario_key", "mode", "status", "created_at", "updated_at", "finished_at")
    }
    snap["detail"] = incident.get("detail")
    # 计算时与生成端保持同一投影字段顺序无关（sort_keys）。
    if sha(canonical(snap)) != manifest.get("incident_snapshot_sha256"):
        problems.append("incident_snapshot_sha256 不匹配：工单快照被改动")
    if manifest.get("hmac_sha256"):
        if hmac_key is None:
            print("[提示] 本护照带 HMAC 签名；未提供 --hmac-key，仅验证了哈希链。")
        else:
            want = hmac.new(
                hmac_key.encode("utf-8"),
                manifest["manifest_sha256"].encode("ascii"),
                hashlib.sha256,
            ).hexdigest()
            if not hmac.compare_digest(want, manifest["hmac_sha256"]):
                problems.append("hmac_sha256 不匹配：签名密钥不对或 manifest 被重签")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="离线验证 AIOps 证据护照")
    parser.add_argument("target", help="passport.zip 或解压目录")
    parser.add_argument("--hmac-key", default=None, help="可选：若生成时设置了 PASSPORT_HMAC_KEY")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    target = Path(args.target)
    if not target.exists():
        print("FAIL: 文件不存在", file=sys.stderr)
        return 2
    tmp = None
    try:
        if target.is_file() and target.suffix.lower() == ".zip":
            tmp = tempfile.TemporaryDirectory(prefix="passport-verify-")
            with zipfile.ZipFile(target) as archive:
                archive.extractall(tmp.name)
            root = Path(tmp.name)
        elif target.is_dir():
            root = target
        else:
            print("FAIL: 需要 .zip 或解压目录", file=sys.stderr)
            return 2
        problems = verify(root, args.hmac_key)
        if problems:
            print("FAIL")
            for p in problems:
                print(" -", p)
            return 1
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        if not args.quiet:
            print("PASS")
            print("incident:", manifest.get("incident_id"))
            print("records:", manifest.get("record_count"), "root_hash:", manifest.get("root_hash"))
            print("warning: 哈希链只能证明与生成时一致；外部可信时间戳/公证不在本工具范围。")
        return 0
    finally:
        if tmp is not None:
            tmp.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())

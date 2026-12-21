#!/usr/bin/env python3
"""章法 · 开源前敏感信息扫描（只读，无第三方依赖）。

用途：在 git add / git push 之前，对仓库自有文本做一次轻量审计：
  1. 高置信度密钥形态（常见 API Key、私钥头、Bearer token 等）
  2. URL 内嵌凭据、`api_key = "..."` / JSON 风格密钥字段
  3. 可能含密钥的配置文件名、.env / 私钥文件
  4. 名称关键词命中的人工复核清单（token / secret / password 等）
  5. 本机绝对路径与邮箱（隐私 / 可移植性提示，不一定是密钥）

用法（仓库根目录）：
    python -X utf8 scripts/secret_scan.py
输出仅打印到 stdout；命中结果需人工逐条复核，不能代替 gitleaks 等专业扫描。
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 第三方依赖 / 生成物 / 二进制不纳入“自有源码”扫描；Git 历史需另行用专用工具检查。
EXCLUDED_DIRS = {
    ".git", "vendor", "node_modules", "build", "release", "dist",
    "__pycache__", ".venv", "venv", "env", "_qa",
}
EXCLUDED_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".zip", ".exe", ".pyc",
    ".woff", ".woff2", ".map", ".dll", ".pyd", ".pdf", ".7z",
}
# 专用于 .env / 私钥 / 证书类的检查（与源码文本扫描分开）。
SENSITIVE_NAMES = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\..+)?|\.secrets?|secrets?\.(?:json|ya?ml|toml)|"
    r".+\.(?:pem|key|p12|pfx|jks|keystore))$"
)
ALLOWED_EXAMPLES = {".env.example", "env.example"}

SECRET_PATTERNS = [
    ("provider-key", re.compile(
        r"(?:sk-[A-Za-z0-9_-]{16,}|sk-ant-[A-Za-z0-9_-]{16,}|"
        r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
        r"AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|xox[baprs]-[A-Za-z0-9-]{10,})"
    )),
    ("private-key-block", re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----")),
    ("bearer-header-value", re.compile(r"Bearer\s+[A-Za-z0-9._-]{10,}")),
    ("url-embedded-credentials", re.compile(r"https?://[^\s/:@]+:[^\s/@]+@")),
]
ASSIGNMENT_PATTERN = re.compile(
    r"(?i)(api[_-]?key|token|secret|password|passwd|bearer|credential|"
    r"private[_-]?key|client[_-]?secret)\s*[:=]\s*['\"][^'\"]{4,}"
)
JSON_KEY_PATTERN = re.compile(
    r"(?i)['\"](?:api[_-]?key|token|secret|password|authorization)['\"]\s*:"
)
KEYWORD_PATTERN = re.compile(
    r"(?i)(api[_-]?key|secret|token|passw(?:or)?d|passwd|pwd|auth(?:orization)?|"
    r"bearer|access[_-]?key|private[_-]?key|client[_-]?secret|credential|webhook)"
)
LOCAL_PATH_PATTERN = re.compile(
    r"(?i)(?:[A-Za-z]:\\\\[^\s`'\"<>|]+|[A-Za-z]:\\[^\s`'\"<>|]+)"
)
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def iter_text_files() -> list[Path]:
    files: list[Path] = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if any(part in EXCLUDED_DIRS for part in rel.parts[:-1]):
            continue
        if rel.parts and rel.parts[0].startswith("章法-"):  # 解压态发布目录（如 章法-v1.0.0-win64/）
            continue
        if any(part.startswith(".tmp") for part in rel.parts[:-1]):
            continue
        if "screenshots" in rel.parts[:-1]:  # 截图二进制所在目录
            continue
        if p.suffix.lower() in EXCLUDED_SUFFIXES:
            continue
        files.append(p)
    return sorted(files)


def main() -> int:
    files = iter_text_files()
    print(f"ROOT: {ROOT}")
    print(f"SCANNED FILES: {len(files)}  BYTES: {sum(p.stat().st_size for p in files)}")
    print("EXCLUDED: vendor/, node_modules/, build/, release/, web/dist/, screenshots, binaries, .tmp*")
    print()

    findings: list[tuple[str, str, int, str]] = []
    url_creds: list[tuple[str, int, str]] = []
    assignments: list[tuple[str, int, str]] = []
    keyword_hits: list[tuple[str, int, str]] = []
    local_paths: Counter[str] = Counter()
    emails: list[tuple[str, int, str]] = []
    sensitive_names: list[str] = []

    for p in files:
        rel = p.relative_to(ROOT).as_posix()
        if SENSITIVE_NAMES.search(rel) and p.name.lower() not in ALLOWED_EXAMPLES:
            sensitive_names.append(rel)
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for name, pat in SECRET_PATTERNS:
                if pat.search(line):
                    findings.append((name, rel, i, line.strip()[:240]))
            if ASSIGNMENT_PATTERN.search(line) or JSON_KEY_PATTERN.search(line):
                assignments.append((rel, i, line.strip()[:240]))
            if KEYWORD_PATTERN.search(line):
                keyword_hits.append((rel, i, line.strip()[:200]))
            if LOCAL_PATH_PATTERN.search(line):
                local_paths[rel] += 1
            for m in EMAIL_PATTERN.findall(line):
                if not any(x in m.lower() for x in ("example", "git@github", "noreply")):
                    emails.append((rel, i, m))

    print("=== 1. 高置信度密钥命中 ===")
    print("count:", len(findings))
    for name, rel, i, line in findings[:40]:
        print(f"  [{name}] {rel}:{i}: {line}")
    print("URL embedded credentials:", len(url_creds))
    print("KEY=VALUE / JSON secret candidates:", len(assignments))
    for rel, i, line in assignments[:20]:
        print(f"  [candidate] {rel}:{i}: {line}")
    print("Sensitive filenames (.env / key / pem ...):", len(sensitive_names))
    for rel in sensitive_names[:20]:
        print("  [sensitive-name]", rel)
    print()

    print("=== 2. 名称关键词命中（均为良性则无需处理） ===")
    print("keyword lines:", len(keyword_hits))
    for rel, n in Counter(f for f, _, _ in keyword_hits).most_common(30):
        print(f"  {n:3d}  {rel}")
    print("（需要逐条看可运行：python -X utf8 scripts/secret_scan.py --verbose）")
    if "--verbose" in __import__("sys").argv:
        for rel, i, line in keyword_hits:
            print(f"  {rel}:{i}: {line}")
    print()

    print("=== 3. 本机绝对路径命中（隐私/可移植性提示） ===")
    for rel, n in local_paths.most_common(40):
        print(f"  {n:3d}  {rel}")
    print("email candidates:", len(emails))
    for rel, i, m in emails[:20]:
        print(f"  {rel}:{i}: {m}")
    print()
    print("提示：自动扫描只能发现常见形态；推送前仍建议运行 gitleaks / trufflehog 并检查 git 历史。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

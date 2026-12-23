"""命令行治理受控词表：validate / add-tag / set-active。

示例（只新增数据，不改源码枚举；默认写 backend/taxonomy_registry.json）：
  python -X utf8 scripts/taxonomy_registry_admin.py add-tag --dimension domainSubdomains \
    --code marketplace --label 市集 --axis subdivision --parent society \
    --definition "以交易、摊贩和人群往来为核心的公共市集空间。" --includes "庙会、墟市" \
    --excludes "纯室内店铺" --actor curator --reason "覆盖集市题材"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import taxonomy, taxonomy_registry_admin as admin  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", default=str(admin.DEFAULT_PATH), help="词表 JSON 路径")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate", help="校验当前词表")
    add = sub.add_parser("add-tag", help="新增一个细分标签并追加历史")
    add.add_argument("--dimension", required=True, choices=taxonomy.DIMENSION_KEYS)
    add.add_argument("--code", required=True)
    add.add_argument("--label", required=True)
    add.add_argument("--axis", required=True)
    add.add_argument("--parent", dest="parent_id")
    add.add_argument("--definition", required=True)
    add.add_argument("--includes", required=True)
    add.add_argument("--excludes", required=True)
    add.add_argument("--actor", required=True)
    add.add_argument("--reason", required=True)
    change = sub.add_parser("set-active", help="启用或停用标签")
    change.add_argument("--dimension", required=True, choices=taxonomy.DIMENSION_KEYS)
    change.add_argument("--code", required=True)
    flag = change.add_mutually_exclusive_group(required=True)
    flag.add_argument("--active", dest="active", action="store_true")
    flag.add_argument("--inactive", dest="active", action="store_false")
    change.add_argument("--actor", required=True)
    change.add_argument("--reason", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = Path(args.file)
    try:
        if args.command == "validate":
            taxonomy.validate_registry_document(json.loads(path.read_text(encoding="utf-8")))
            print(f"OK {path}")
        elif args.command == "add-tag":
            doc = admin.add_tag(
                path, dimension=args.dimension, code=args.code, label=args.label, axis=args.axis,
                parent_id=args.parent_id, definition=args.definition, includes=args.includes,
                excludes=args.excludes, actor=args.actor, reason=args.reason,
            )
            print(f"added {args.dimension}/{args.code}; version={doc['version']}")
        else:
            doc = admin.set_active(
                path, dimension=args.dimension, code=args.code, active=args.active,
                actor=args.actor, reason=args.reason,
            )
            print(f"{'activated' if args.active else 'deactivated'} {args.dimension}/{args.code}; version={doc['version']}")
    except (OSError, ValueError, argparse.ArgumentError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

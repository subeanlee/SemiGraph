"""질문을 쓸 때 참고하는 표: 그래프에 있는 (기업, 공시 유형) 조합과 각 조합에서 물어볼 수 있는 것을 보여 준다.
사용: python scripts/list_groups.py [--graph-dir data/processed/graph] [--min-rows 2]
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_heldout import GOLDEN_GROUPS, label_of, load_groups  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--graph-dir", type=Path, default=Path("data/processed/graph"))
    p.add_argument("--min-rows", type=int, default=1)
    a = p.parse_args()
    groups = load_groups(a.graph_dir)
    print("group | 유형이름 | 본사공시 | 정정 | 유효 | 첫공시일 | 금액있음 | 골든사용 | 물어볼 수 있는 kind")
    for (company, etype), allrows in sorted(groups.items()):
        rows = sorted((r for r in allrows if r["scope"] == "self"), key=lambda r: (r["date"], r["id"]))
        if not company or len(rows) < a.min_rows:
            continue
        eff = [r for r in rows if not r["sup"]]
        corr = [r for r in rows if r["corr"]]
        kinds = ["count_all", "first_date"]
        if len(eff) < len(rows):
            kinds.append("count_effective")
        if corr and len(corr) < len(rows):
            kinds.append("list_corrections")
        if any(r["amount"] is not None for r in eff):
            kinds.append("latest_amount")
        sub = len(allrows) - len(rows)
        print(f"{company}/{etype} | {label_of(rows) or '-'} | {len(rows)}{f' (+종속 {sub})' if sub else ''} | {len(corr)} | {len(eff)} | {rows[0]['date'] if rows else '-'} | "
              f"{'O' if any(r['amount'] is not None for r in rows) else '-'} | {'O' if (company, etype) in GOLDEN_GROUPS else '-'} | {','.join(kinds)}")  # fmt: skip


if __name__ == "__main__":
    main()

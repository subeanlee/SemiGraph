"""그래프 CSV에 저장된 공시 정보를 접수번호로 찾아 보여 준다. DART 화면과 대조할 때 쓴다.

사용: python scripts/show_events.py 20250317000576 20250328000083 [--graph-dir data/processed/graph]
"""

import argparse
import csv
from pathlib import Path


def read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--graph-dir", type=Path, default=Path("data/processed/graph"))
    a = ap.parse_args()
    events = {r["event_id"]: r for r in read(a.graph_dir / "event.csv")}
    names = {r["corp_code"]: r["name"] for r in read(a.graph_dir / "company.csv")}
    owner = {r["to_id"]: names.get(r["from_id"], r["from_id"]) for r in read(a.graph_dir / "announced.csv")}
    corrects = read(a.graph_dir / "corrects.csv")
    for eid in a.ids:
        e = events.get(eid)
        if not e:
            print(f"{eid}: 그래프에 없음\n")
            continue
        print(eid)
        print("  기업:", owner.get(eid), "| 유형:", e["event_type"])
        print("  범위(scope):", e.get("scope"), "| 종속회사:", e.get("subsidiary") or "-")
        print("  공시일:", e["announced_on"], "| 정정 여부(is_correction):", e["is_correction"])
        print("  정정 상태:", e.get("correction_status") or "-")
        print("  보고서명:", e["report_nm"])
        print("  정정으로 대체한 공시(superseded_by):", e.get("superseded_by") or "-")
        links = [f"{r['from_id']} → {r['to_id']} ({r.get('basis', '')})"
                 for r in corrects if eid in (r["from_id"], r["to_id"])]
        print("  정정 관계(CORRECTS):", "; ".join(links) or "-")
        print()


if __name__ == "__main__":
    main()

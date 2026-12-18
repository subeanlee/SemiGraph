"""events.jsonl 등 가공 결과를 그래프(노드 CSV·관계 CSV·Neo4j 적재 스크립트)로 바꾼다.

규칙 기반 변환만 한다: 같은 입력이면 항상 같은 그래프가 나오고, 모든 노드·관계는 접수번호로 추적된다.
LLM을 쓰는 추출(MENTIONS)은 여기에 없다.
"""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from semigraph.dart.master import read_corp_codes
from semigraph.events import CORRECTION_FIELDS, FIELD_MAP, NUMERIC, UNNAMED
from semigraph.io_utils import norm_name, read_csv, read_jsonl
from semigraph.settings import DataPaths

DART_VIEW = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="

DATE_FIELDS = {
    "start", "end", "board_date", "contract_date", "corrected_on", "original_filed_on", "acquire_on",
    "payment_date", "effective_date", "acquired_on",
}  # fmt: skip

# 사건 유형이 곧 기본 주제다(주제는 키워드보다 사건 성격이 더 믿을 만하다). 키워드는 세부 주제를 보조로 붙인다.
EVENT_DEFAULT_TOPICS = {
    "facility_investment": "fab_expansion",
    "capital_increase": "funding",
    "equity_investment": "strategic_investment",
    "merger_split": "restructuring",
    "asset_transaction": "restructuring",
    "business_acquisition": "restructuring",
    "business_disposal": "restructuring",
    "stock_split": "shareholder_return",
}
KEYWORD_FIELDS = ("target", "purpose", "category", "detail", "method", "asset", "issuer")
INVOLVES_ROLE = {"supply_contract": "counterparty", "equity_investment": "investee", "merger_split": "merger_partner"}
INVOLVES_FIELD = {"supply_contract": "counterparty", "equity_investment": "issuer", "merger_split": "counterparty"}


# ---------------------------------------------------------------- 정규화


def to_iso_date(text: str | None) -> str:
    """'2026.07.01', '2025-06-20', '2025년 06월 30일', '20250728' -> '2025-06-20'. 읽을 수 없으면 ''."""
    m = re.search(r"(\d{4})\D{0,3}?(\d{1,2})\D{0,3}?(\d{1,2})", text or "")
    if not m:
        return ""
    y, mo, d = (int(g) for g in m.groups())
    return f"{y:04d}-{mo:02d}-{d:02d}" if 1 <= mo <= 12 and 1 <= d <= 31 else ""


def primary_name(raw: str) -> str:
    """'삼성전기 (SAMSUNG ELECTRO-MECHANICS CO., LTD.)' -> '삼성전기'. 괄호·대괄호 앞부분만 이름으로 본다."""
    text = re.sub(r"\(주\)|㈜|주식회사", "", raw or "")
    opener = re.search(r"[\(\[]", text)
    head = text[: opener.start()] if opener else text
    if opener:
        closer = re.search(r"[\)\]]", text[opener.start() :])
        tail = text[opener.start() + closer.end() :] if closer else ""
        # 영문 이름 속 괄호("SK hynix Semiconductor (China) Ltd.")는 번역 표기가 아니라 이름의 일부다
        if not re.search("[가-힣]", head) and re.search("[A-Za-z]", tail):
            head = text
    head = re.sub(r"\s+", " ", head).strip(" .,")
    return head or (raw or "").strip()


@dataclass
class NameIndex:
    """이름 -> 기업 해소. 우선순위: 사람 결정 > 수집 대상 8개사(별칭 포함) > DART 상장사 마스터 > 외부 조직."""

    tracked: dict[str, str] = field(default_factory=dict)  # 정규화 이름 -> corp_code
    master: dict[str, list[dict]] = field(default_factory=dict)  # 정규화 이름 -> 상장사 목록
    decided: dict[str, str] = field(default_factory=dict)  # 사람이 정한 이름 -> corp_code
    corp_by_code: dict[str, dict] = field(default_factory=dict)

    def resolve(self, raw: str) -> tuple[str, str]:
        """('company', corp_code) 또는 ('external', 정규화 이름). 같은 이름이 둘 이상이면 external로 둔다."""
        key = norm_name(primary_name(raw))
        if key in self.decided:
            return "company", self.decided[key]
        if key in self.tracked:
            return "company", self.tracked[key]
        hits = self.master.get(key, [])
        if len(hits) == 1:
            return "company", hits[0]["corp_code"]
        return "external", key


def build_name_index(paths: DataPaths, companies_csv: Path, decisions: list[dict]) -> NameIndex:
    idx = NameIndex()
    resolved = (
        [r for r in read_csv(paths.companies_resolved) if r.get("status") == "OK"]
        if paths.companies_resolved.exists()
        else []
    )
    aliases = (
        {r["name"]: [a for a in (r.get("aliases") or "").split("|") if a] for r in read_csv(companies_csv)}
        if companies_csv.exists()
        else {}
    )
    for r in resolved:
        for name in [r["name"], r["corp_name"], *aliases.get(r["name"], [])]:
            idx.tracked[norm_name(name)] = r["corp_code"]
        idx.corp_by_code[r["corp_code"]] = {
            "corp_code": r["corp_code"],
            "corp_name": r["corp_name"] or r["name"],
            "stock_code": r["stock_code"],
            "role": r["role"],
            "tracked": True,
        }
    if paths.corpcode_zip().exists():
        for c in read_corp_codes(paths):
            if c["stock_code"]:
                idx.master.setdefault(norm_name(c["corp_name"]), []).append(c)
                idx.corp_by_code.setdefault(c["corp_code"], {**c, "role": "", "tracked": False})
    for d in decisions:
        if d.get("kind") == "company_alias" and d.get("key") and d.get("value"):
            idx.decided[norm_name(d["key"])] = d["value"].strip()
    return idx


# ---------------------------------------------------------------- 주제 태깅


def load_topics(path: Path) -> list[dict]:
    topics = read_csv(path) if path.exists() else []
    for t in topics:
        t["kw"] = [k for k in (t.get("keywords") or "").split("|") if k.strip()]
    return topics


def _kw_pattern(kw: str) -> re.Pattern:
    """영문 키워드는 단어 경계로만(AI가 'MAIN' 안에서 걸리지 않게), 한글은 부분 문자열로 찾는다.
    키워드가 문자로 끝나면 뒤에 숫자가 붙은 세대 표기(HBM4, HBM3E)도 같은 키워드로 본다."""
    if re.fullmatch(r"[A-Za-z0-9 \-]+", kw):
        after = r"(?![A-Za-z0-9])" if kw[-1].isdigit() else r"(?![A-Za-z])"
        return re.compile(rf"(?<![A-Za-z0-9]){re.escape(kw)}{after}", re.IGNORECASE)
    return re.compile(re.escape(kw))


def tag_topics(event: dict, topics: list[dict]) -> list[dict]:
    """[{topic_id, basis: primary|keyword, matched}]. primary=사건 유형 기본 주제, keyword=핵심 필드 문구에서 보조로 찾음."""
    tags: dict[str, dict] = {}
    known = {t["topic_id"] for t in topics}
    base = EVENT_DEFAULT_TOPICS.get(event["event_type"])
    if base and base in known:
        tags[base] = {"topic_id": base, "basis": "primary", "matched": event["event_type"]}
    text = " ".join(str(event["fields"].get(f, "")) for f in KEYWORD_FIELDS)
    for t in topics:
        if t["topic_id"] in tags:
            continue
        for kw in t["kw"]:
            if _kw_pattern(kw).search(text):
                tags[t["topic_id"]] = {"topic_id": t["topic_id"], "basis": "keyword", "matched": kw}
                break
    return list(tags.values())


# ---------------------------------------------------------------- 변환


@dataclass
class Graph:
    nodes: dict[str, dict[str, dict]] = field(default_factory=lambda: defaultdict(dict))  # label -> id -> props
    rels: dict[str, list[dict]] = field(default_factory=lambda: defaultdict(list))  # 파일 이름 -> 행
    review: list[dict] = field(default_factory=list)
    stats: Counter = field(default_factory=Counter)


MAX_TEXT = 300  # 방식·목적 같은 긴 서술 필드는 그래프 속성에서 자른다(전문은 events.jsonl의 kv에 있다)


def _clip(value):
    return value if not isinstance(value, str) or len(value) <= MAX_TEXT else value[:MAX_TEXT].rstrip() + "…"


def _scope_key(rec: dict) -> str:
    """정정과 원공시를 맞출 때 쓰는 주체 구분. 본사 공시와 종속회사 공시, 서로 다른 종속회사는 같은 사건으로 보지 않는다."""
    f = rec["fields"]
    return f"{f.get('scope', 'self')}|{norm_name(primary_name(f.get('subsidiary') or ''))}"


def _has_corrected_body(rec: dict) -> bool:
    """정정공시가 정정 후 본문의 핵심 값을 담고 있는가. 공급계약은 SUPPLIES_TO를 대신 만들 계약상대가 있어야 한다."""
    f = rec["fields"]
    if rec["event_type"] == "supply_contract":
        return bool(f.get("counterparty"))
    return any(f.get(k) not in (None, "") for k in ("amount_krw", "target", "counterparty", "issuer", "method"))


def _event_props(rec: dict) -> dict:
    f = rec["fields"]
    props = {
        "event_id": rec["rcept_no"],
        "event_type": rec["event_type"],
        "announced_on": to_iso_date(rec["rcept_dt"]),
        "is_correction": "true" if rec["is_correction"] else "false",
        "report_nm": rec["report_nm"],
        "scope": "self",  # 종속회사 공시면 아래 필드 루프에서 "subsidiary"로 바뀐다
    }
    for k, v in f.items():
        props[k] = to_iso_date(v) if k in DATE_FIELDS else ("" if v is None else _clip(v))
    return props


def build_graph(paths: DataPaths, companies_csv: Path, topics_csv: Path, decisions_csv: Path) -> Graph:
    g = Graph()
    decisions = read_csv(decisions_csv) if decisions_csv.exists() else []
    idx = build_name_index(paths, companies_csv, decisions)
    topics = load_topics(topics_csv)
    all_events = read_jsonl(paths.events_jsonl)
    events = [e for e in all_events if not e.get("skipped")]
    g.stats["이벤트(건너뜀 제외)"] = len(events)
    g.stats["이벤트(건너뜀)"] = len(all_events) - len(events)

    # --- Company / Document / Topic
    def company_node(code: str) -> None:
        c = idx.corp_by_code.get(code)
        if c and code not in g.nodes["Company"]:
            g.nodes["Company"][code] = {"corp_code": code, "name": c["corp_name"], "stock_code": c.get("stock_code", ""),
                                        "value_chain_role": c.get("role", ""), "tracked": "true" if c["tracked"] else "false"}  # fmt: skip

    for code, c in idx.corp_by_code.items():
        if c["tracked"]:
            company_node(code)
    for t in topics:
        g.nodes["Topic"][t["topic_id"]] = {
            "topic_id": t["topic_id"],
            "label": t["label"],
            "kind": t["kind"],
            "keywords": "|".join(t["kw"]),
        }
    if paths.target_docs_csv.exists():
        for d in read_csv(paths.target_docs_csv):
            g.nodes["Document"][d["rcept_no"]] = {"rcept_no": d["rcept_no"], "report_nm": d["report_nm"].strip(), "rcept_dt": to_iso_date(d["rcept_dt"]),
                                                  "doc_type": d["category"], "source_url": DART_VIEW + d["rcept_no"]}  # fmt: skip

    # --- Event, ANNOUNCED, REPORTED_IN, ABOUT
    by_key: dict[tuple, list[dict]] = defaultdict(list)  # (corp, type, 접수일 ISO) -> 이벤트
    for rec in events:
        eid = rec["rcept_no"]
        g.nodes["Event"][eid] = _event_props(rec)
        by_key[(rec["corp_code"], rec["event_type"], to_iso_date(rec["rcept_dt"]), _scope_key(rec))].append(rec)
        if rec["corp_code"] in idx.corp_by_code:
            company_node(rec["corp_code"])
            g.rels["announced"].append({"from_id": rec["corp_code"], "to_id": eid})
        if eid not in g.nodes["Document"]:
            g.nodes["Document"][eid] = {"rcept_no": eid, "report_nm": rec["report_nm"], "rcept_dt": to_iso_date(rec["rcept_dt"]), "doc_type": "event", "source_url": DART_VIEW + eid}  # fmt: skip
        g.rels["reported_in"].append({"from_id": eid, "to_id": eid})
        for tag in tag_topics(rec, topics):
            g.rels["about"].append(
                {"from_id": eid, "to_id": tag["topic_id"], "basis": tag["basis"], "matched": tag["matched"]}
            )

    # --- CORRECTS: 같은 기업·유형·원공시 제출일의 이벤트를 찾는다
    superseded: dict[str, str] = {}
    by_id = {rec["rcept_no"]: rec for rec in events}
    for rec in events:
        if not rec["is_correction"]:
            continue
        eid, f = rec["rcept_no"], rec["fields"]
        orig_date = to_iso_date(f.get("original_filed_on"))
        own_date = to_iso_date(rec["rcept_dt"])
        # 원공시는 정정공시보다 먼저 제출된다. 적힌 원공시 제출일이 정정 접수일보다 늦으면 공시 자체가 잘못 적힌 것이다.
        # 같은 날이면 그날 먼저 접수된 같은 유형의 공시를 찾고(DB하이텍 합병 정정), 없으면 잘못 적힌 것(한미반도체, 재공시일을
        # 적음)으로 보아 그 값으로 찾지 않고 추정 경로로 보낸다.
        same_day = bool(orig_date) and orig_date == own_date
        date_unreliable = bool(orig_date) and orig_date > own_date
        basis = "explicit"
        cands = [] if date_unreliable else [
            c for c in by_key.get((rec["corp_code"], rec["event_type"], orig_date, _scope_key(rec)), [])
            if c["rcept_no"] != eid and (not same_day or c["rcept_no"] < eid)
        ]
        status = "resolved" if len(cands) == 1 else ("ambiguous" if cands else "unresolved")
        if not orig_date or date_unreliable or (same_day and not cands):
            date_unreliable = date_unreliable or same_day
            # 원공시 제출일을 읽지 못한 정정공시(주요사항보고서 정정 등): 같은 기업·유형의 이전 비정정 공시가 정확히 1건이면 추정 연결
            earlier = [c for c in events if c["corp_code"] == rec["corp_code"] and c["event_type"] == rec["event_type"]
                       and not c["is_correction"] and _scope_key(c) == _scope_key(rec)
                       and to_iso_date(c["rcept_dt"]) < to_iso_date(rec["rcept_dt"])]  # fmt: skip
            cands = earlier
            status, basis = ("inferred", "inferred") if len(earlier) == 1 else ("unresolved", "explicit")
        g.nodes["Event"][eid]["correction_status"] = status
        g.stats[f"정정 {status}"] += 1
        if status in ("resolved", "inferred"):
            orig = cands[0]["rcept_no"]
            g.rels["corrects"].append({"from_id": eid, "to_id": orig, "basis": basis})
            if status == "resolved" and _has_corrected_body(rec):  # 추정(inferred) 연결은 대체로 보지 않는다
                # 정정 후 본문을 읽었을 때만 원공시를 대체한 것으로 본다. 정정이 여러 번이면 가장 늦은 것이 대체한다
                prev = superseded.get(orig)
                if prev is None or (own_date, eid) >= (to_iso_date(by_id[prev]["rcept_dt"]), prev):
                    superseded[orig] = eid
                    g.nodes["Event"][orig]["superseded_by"] = eid
            if status == "inferred":
                g.review.append({"kind": "correction_inferred", "key": eid, "event_id": eid, "company": rec["name"],
                                 "detail": f"{rec['report_nm']} | " + (f"공시에 적힌 원공시 제출일 {orig_date}이 정정 접수일 {own_date}과 같거나 늦어 신뢰하지 않음" if date_unreliable else "원공시 제출일을 읽지 못함") + f" | 이전 공시 {orig}로 추정", "url": DART_VIEW + eid})  # fmt: skip
        else:
            g.review.append({"kind": f"correction_{status}", "key": eid, "event_id": eid, "company": rec["name"],
                             "detail": f"{rec['report_nm']} | 원공시 제출일 {orig_date or '없음'} | 후보 {[c['rcept_no'] for c in cands]}", "url": DART_VIEW + eid})  # fmt: skip

    # --- INVOLVES / SUPPLIES_TO
    for rec in events:
        etype, eid, f = rec["event_type"], rec["rcept_no"], rec["fields"]
        field_name = INVOLVES_FIELD.get(etype)
        raw = (f.get(field_name) or "").strip() if field_name else ""
        if not raw or (etype == "merger_split" and "분할" in rec["report_nm"]):
            continue  # 분할로 새로 생기는 법인은 기존 기업과 같다고 볼 수 없어 연결하지 않는다
        role = INVOLVES_ROLE[etype]
        anonymous = bool(UNNAMED.search(raw))
        if anonymous:
            oid = f"anon:{eid}"
            kind, target = "external", oid
            g.nodes["ExternalOrganization"][oid] = {"org_id": oid, "name": raw, "name_raw": raw, "anonymized": "true"}
            g.review.append({"kind": "anonymous_counterparty", "key": oid, "event_id": eid, "company": rec["name"], "detail": f"{raw} | 금액 {f.get('amount_krw', '')}", "url": DART_VIEW + eid})  # fmt: skip
        else:
            kind, key = idx.resolve(raw)
            if kind == "company" and key not in idx.corp_by_code:  # 결정이 가리키는 corp_code를 마스터에서 찾지 못함
                g.review.append({"kind": "decision_unknown_corp", "key": key, "event_id": eid, "company": rec["name"], "detail": f"{raw} -> {key}", "url": DART_VIEW + eid})  # fmt: skip
                kind, key = "external", norm_name(primary_name(raw))
            if kind == "company":
                target = key
                company_node(key)
            else:
                target = f"ext:{key}"
                g.nodes["ExternalOrganization"].setdefault(
                    target, {"org_id": target, "name": primary_name(raw), "name_raw": raw, "anonymized": "false"}
                )
                g.review.append({"kind": "external_name", "key": target, "event_id": eid, "company": rec["name"], "detail": f"{raw} ({role})", "url": DART_VIEW + eid})  # fmt: skip
        suffix = "company" if kind == "company" else "external"
        g.rels[f"involves_{suffix}"].append({"from_id": eid, "to_id": target, "role": role, "raw_name": raw})
        if etype == "supply_contract" and eid not in superseded and f.get("scope") != "subsidiary":
            g.rels[f"supplies_to_{suffix}"].append({"from_id": rec["corp_code"], "to_id": target, "via_event": eid, "amount_krw": f.get("amount_krw", ""),
                                                   "start": to_iso_date(f.get("start")), "end": to_iso_date(f.get("end"))})  # fmt: skip
        g.stats[f"INVOLVES→{suffix}"] += 1

    # --- 종속회사 공시: 사건의 주체인 종속회사를 연결하고, 공시한 회사의 종속회사임을 SUBSIDIARY_OF로 남긴다
    sub_pairs: dict[tuple[str, str], dict] = {}
    for rec in sorted(events, key=lambda r: (to_iso_date(r["rcept_dt"]), r["rcept_no"])):
        f, eid = rec["fields"], rec["rcept_no"]
        raw = (f.get("subsidiary") or "").strip()
        if not raw or rec["corp_code"] not in idx.corp_by_code:
            continue
        kind, key = idx.resolve(raw)
        if kind == "company" and key not in idx.corp_by_code:
            kind, key = "external", norm_name(primary_name(raw))
        if kind == "company":
            target = key
            company_node(key)
        else:
            target = f"ext:{key}"
            g.nodes["ExternalOrganization"].setdefault(
                target, {"org_id": target, "name": primary_name(raw), "name_raw": raw, "anonymized": "false"}
            )
            g.review.append({"kind": "external_name", "key": target, "event_id": eid, "company": rec["name"], "detail": f"{raw} (subsidiary)", "url": DART_VIEW + eid})  # fmt: skip
        suffix = "company" if kind == "company" else "external"
        g.rels[f"involves_{suffix}"].append({"from_id": eid, "to_id": target, "role": "subsidiary", "raw_name": raw})
        g.stats[f"INVOLVES→{suffix}"] += 1
        if target != rec["corp_code"]:
            pair = sub_pairs.setdefault((target, rec["corp_code"]), {"suffix": suffix, "first_event": eid, "n": 0})
            pair["n"] += 1
    for (sub, parent), info in sub_pairs.items():
        g.rels[f"subsidiary_of_{info['suffix']}"].append(
            {"from_id": sub, "to_id": parent, "basis": "disclosure", "first_event": info["first_event"], "n_events": info["n"]}
        )  # fmt: skip

    # --- 재무 사실
    if paths.metrics_csv.exists():
        for m in read_csv(paths.metrics_csv):
            fid = f"{m['corp_code']}|{m['year']}|{m['metric']}|{m['fs_div']}"
            g.nodes["FinancialFact"][fid] = {"fact_id": fid, "year": m["year"], "metric": m["metric"], "value": m["value"], "unit": m["unit"], "fs_div": m["fs_div"], "concept_id": m["account_id"]}  # fmt: skip
            g.rels["has_fact"].append({"from_id": m["corp_code"], "to_id": fid})
            if m.get("rcept_no"):
                g.nodes["Document"].setdefault(m["rcept_no"], {"rcept_no": m["rcept_no"], "report_nm": "", "rcept_dt": "", "doc_type": "periodic", "source_url": DART_VIEW + m["rcept_no"]})  # fmt: skip
                g.rels["fact_reported_in"].append({"from_id": fid, "to_id": m["rcept_no"]})

    # --- 사람이 볼 항목: 비율 불일치, 사건 유형별 표본
    confirmed = {
        d["key"] for d in decisions if d.get("kind") == "ratio_confirmed"
    }  # 사람이 공시 화면과 대조해 "공시 자체가 그렇다"고 확인
    for rec in events:
        ok = rec["checks"].get("ratio_ok")
        if ok is None:
            continue
        if ok:
            g.nodes["Event"][rec["rcept_no"]]["ratio_check"] = "ok"
        elif rec["rcept_no"] in confirmed:
            g.nodes["Event"][rec["rcept_no"]]["ratio_check"] = "confirmed_inconsistent"
        else:
            g.nodes["Event"][rec["rcept_no"]]["ratio_check"] = "mismatch"
            g.review.append({"kind": "ratio_mismatch", "key": rec["rcept_no"], "event_id": rec["rcept_no"], "company": rec["name"], "detail": str({k: rec["fields"].get(k) for k in ("amount_krw", "base_krw", "ratio_pct")}), "url": DART_VIEW + rec["rcept_no"]})  # fmt: skip
    seen: Counter = Counter()
    for rec in sorted(events, key=lambda e: e["rcept_no"]):
        if seen[rec["event_type"]] < 2 and not rec["is_correction"]:
            seen[rec["event_type"]] += 1
            brief = {
                k: v
                for k, v in rec["fields"].items()
                if k
                in ("target", "amount_krw", "ratio_pct", "counterparty", "issuer", "method", "price_krw", "new_shares")
            }
            g.review.append({"kind": "spot_check", "key": rec["rcept_no"], "event_id": rec["rcept_no"], "company": rec["name"], "detail": f"{rec['event_type']} | {brief}", "url": DART_VIEW + rec["rcept_no"]})  # fmt: skip
    for label, nodes in g.nodes.items():
        g.stats[f"노드 {label}"] = len(nodes)
    for name, rows in g.rels.items():
        g.stats[f"관계 {name}"] = len(rows)
    return g


# ---------------------------------------------------------------- 출력

# 노드 파일: label -> (파일 이름, id 열, [(열, 타입)], 추가 레이블)
EVENT_COLUMNS = (
    [("event_id", "str"), ("event_type", "str"), ("announced_on", "date"), ("is_correction", "bool"), ("report_nm", "str"), ("correction_status", "str"), ("superseded_by", "str"), ("ratio_check", "str"), ("scope", "str"), ("subsidiary", "str")]
    + [(k, "int" if k in NUMERIC else "float" if k == "ratio_pct" else "date" if k in DATE_FIELDS else "str")
       for k in dict.fromkeys([*(f for m in FIELD_MAP.values() for f in m), *CORRECTION_FIELDS, "price_krw"])]
)  # fmt: skip
NODE_SPECS = {
    "Company": ("company.csv", "corp_code", [("corp_code", "str"), ("name", "str"), ("stock_code", "str"), ("value_chain_role", "str"), ("tracked", "bool")], ["Organization"]),
    "ExternalOrganization": ("external_org.csv", "org_id", [("org_id", "str"), ("name", "str"), ("name_raw", "str"), ("anonymized", "bool")], ["Organization"]),
    "Document": ("document.csv", "rcept_no", [("rcept_no", "str"), ("report_nm", "str"), ("rcept_dt", "date"), ("doc_type", "str"), ("source_url", "str")], []),
    "Event": ("event.csv", "event_id", EVENT_COLUMNS, []),
    "Topic": ("topic.csv", "topic_id", [("topic_id", "str"), ("label", "str"), ("kind", "str"), ("keywords", "str")], []),
    "FinancialFact": ("fact.csv", "fact_id", [("fact_id", "str"), ("year", "int"), ("metric", "str"), ("value", "int"), ("unit", "str"), ("fs_div", "str"), ("concept_id", "str")], []),
}  # fmt: skip
# 관계 파일: 파일 이름 -> (관계 유형, 시작 레이블, 끝 레이블, [(열, 타입)])
# 같은 두 노드 사이에 여러 건이 있을 수 있는 관계는 MERGE 키에 이 속성을 넣어 하나로 합쳐지지 않게 한다
REL_MERGE_KEYS = {"supplies_to_company": "via_event", "supplies_to_external": "via_event"}
REL_SPECS = {
    "announced": ("ANNOUNCED", "Company", "Event", []),
    "reported_in": ("REPORTED_IN", "Event", "Document", []),
    "fact_reported_in": ("REPORTED_IN", "FinancialFact", "Document", []),
    "has_fact": ("HAS_FACT", "Company", "FinancialFact", []),
    "about": ("ABOUT", "Event", "Topic", [("basis", "str"), ("matched", "str")]),
    "corrects": ("CORRECTS", "Event", "Event", [("basis", "str")]),
    "involves_company": ("INVOLVES", "Event", "Company", [("role", "str"), ("raw_name", "str")]),
    "involves_external": ("INVOLVES", "Event", "ExternalOrganization", [("role", "str"), ("raw_name", "str")]),
    "supplies_to_company": ("SUPPLIES_TO", "Company", "Company", [("via_event", "str"), ("amount_krw", "int"), ("start", "date"), ("end", "date")]),
    "supplies_to_external": ("SUPPLIES_TO", "Company", "ExternalOrganization", [("via_event", "str"), ("amount_krw", "int"), ("start", "date"), ("end", "date")]),
    "subsidiary_of_company": ("SUBSIDIARY_OF", "Company", "Company", [("basis", "str"), ("first_event", "str"), ("n_events", "int")]),
    "subsidiary_of_external": ("SUBSIDIARY_OF", "ExternalOrganization", "Company", [("basis", "str"), ("first_event", "str"), ("n_events", "int")]),
}  # fmt: skip
ID_KEY = {label: spec[1] for label, spec in NODE_SPECS.items()}


def _set_expr(var: str, col: str, typ: str) -> str:
    ref = f"row.{col}"
    if typ == "int":
        val = f"CASE {ref} WHEN '' THEN null ELSE toInteger({ref}) END"
    elif typ == "float":
        val = f"CASE {ref} WHEN '' THEN null ELSE toFloat({ref}) END"
    elif typ == "date":
        val = f"CASE {ref} WHEN '' THEN null ELSE date({ref}) END"
    elif typ == "bool":
        val = f"({ref} = 'true')"
    else:
        val = f"CASE {ref} WHEN '' THEN null ELSE {ref} END"
    return f"{var}.{col} = {val}"


def cypher_script() -> str:
    """CSV 파일들을 읽어 그래프를 만드는 Cypher. 같은 데이터를 다시 올려도 MERGE라 중복되지 않는다."""
    out = [
        "// 자동 생성: semigraph graph. CSV 파일을 Neo4j import 폴더에 복사한 뒤 실행한다.",
        "// 먼저 neo4j/constraints.cypher를 실행할 것. 이 스크립트는 아직 실제 Neo4j에서 실행해 보지 않았다(검증 전).",
        "",
    ]
    for label, (fname, idcol, cols, extra) in NODE_SPECS.items():
        sets = ", ".join(_set_expr("n", c, t) for c, t in cols if c != idcol)
        labels = "".join(f"SET n:{x}\n" for x in extra)
        out.append(
            f"LOAD CSV WITH HEADERS FROM 'file:///{fname}' AS row\nMERGE (n:{label} {{{idcol}: row.{idcol}}})\n{labels}SET {sets};\n"
        )
    for fname, (rtype, a, b, cols) in REL_SPECS.items():
        key = REL_MERGE_KEYS.get(fname)
        sets = ("\nSET " + ", ".join(_set_expr("r", c, t) for c, t in cols if c != key)) if len(cols) > (1 if key else 0) else ""
        pattern = f"[r:{rtype} {{{key}: row.{key}}}]" if key else f"[r:{rtype}]"
        out.append(
            f"LOAD CSV WITH HEADERS FROM 'file:///{fname}.csv' AS row\n"
            f"MATCH (a:{a} {{{ID_KEY[a]}: row.from_id}}) MATCH (b:{b} {{{ID_KEY[b]}: row.to_id}})\n"
            f"MERGE (a)-{pattern}->(b){sets};\n"
        )
    return "\n".join(out)


def write_graph(g: Graph, paths: DataPaths) -> None:
    out_dir = paths.graph_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    def write(fname: str, cols: list[str], rows) -> None:
        with open(out_dir / fname, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    for label, (fname, _, cols, _extra) in NODE_SPECS.items():
        write(fname, [c for c, _ in cols], g.nodes.get(label, {}).values())
    for fname, (_, _, _, cols) in REL_SPECS.items():
        write(f"{fname}.csv", ["from_id", "to_id", *(c for c, _ in cols)], g.rels.get(fname, []))
    (out_dir / "load.cypher").write_text(cypher_script(), encoding="utf-8")
    cols = ["kind", "key", "event_id", "company", "detail", "url", "decision", "note"]
    order = {
        "anonymous_counterparty": 0,
        "external_name": 1,
        "ratio_mismatch": 2,
        "correction_ambiguous": 3,
        "correction_unresolved": 4,
        "spot_check": 5,
    }
    rows = sorted(g.review, key=lambda r: (order.get(r["kind"], 9), r["key"]))
    with open(paths.review_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def graph_report(g: Graph) -> str:
    lines = ["# 그래프 변환 요약", ""]
    lines += [f"- {k}: {v}" for k, v in sorted(g.stats.items())]
    kinds = Counter(r["kind"] for r in g.review)
    lines += ["", "## 사람이 볼 항목 (review.csv)", ""] + [f"- {k}: {v}건" for k, v in sorted(kinds.items())]
    return "\n".join(lines) + "\n"

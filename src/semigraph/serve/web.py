"""질문을 넣고 답을 확인하는 단일 HTML 페이지(외부 라이브러리·CDN 없음).

FastAPI의 `/`에서 내려준다. 화면은 `/health`로 백엔드·LLM 상태를, `/ask`로 답을 받아 그린다.
서버가 보낸 값은 모두 textContent로만 넣어 HTML로 해석되지 않는다.
"""

from __future__ import annotations

# 예시 질문은 골든셋(eval/golden_set_v1.csv)의 문항이다. 개발 중 오류 분석에 쓴 문항이므로 화면에도 그렇게 밝힌다.
EXAMPLES = [
    "하나마이크론 회사분할결정 공시를 정정한 공시는 모두 몇 건이고 접수번호는?",
    "SK하이닉스가 2026년 6월 24일에 공시한 유상증자결정의 정정공시는 몇 건이고 접수번호는?",
    "한미반도체 7공장 시설투자의 정정 반영 후 최종 투자금액은?",
    "한미반도체의 신규시설투자 공시는 정정 포함 총 몇 건이고, 정정으로 대체된 것을 제외한 유효 건수는?",
    "삼성전자의 22.76조원 규모 공급계약의 계약상대는 누구로 확정되었나?",
    "수집 범위(2024년 12월 11일~2026년 12월 10일)에서 한미반도체가 현대자동차와 체결한 공급계약 공시가 있는가?",
]

INDEX_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SemiGraph Demo</title>
<style>
  :root { --ink:#1a1a1a; --mute:#6b6b6b; --line:#e3e3e3; --bg:#f6f6f4; --panel:#fff; --acc:#e8892b; --acc2:#fff3e0; --ok:#1f7a3d; --bad:#b3261e; }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body { margin:0; background:var(--bg); color:var(--ink); font:15.5px/1.6 -apple-system,"Apple SD Gothic Neo","Noto Sans KR","Malgun Gothic",sans-serif; }
  .wrap { max-width: 1280px; margin: 0 auto; padding: 22px 28px 14px; min-height: 100%; display:flex; flex-direction: column; }
  header h1 { font-size: 26px; margin: 0 0 2px; letter-spacing: -0.5px; }
  header p { color: var(--mute); margin: 0 0 14px; font-size: 14.5px; }
  .grid { display:grid; grid-template-columns: minmax(0,5fr) minmax(0,6fr); gap: 20px; flex: 1; min-height: 0; }
  .panel { background: var(--panel); border:1px solid var(--line); border-radius: 16px; padding: 18px 20px; }
  .left { display:flex; flex-direction: column; }
  .right { display:flex; flex-direction: column; max-height: calc(100vh - 128px); min-height: 520px; }
  .rhead { font-size: 13.5px; color: var(--mute); font-weight: 700; margin-bottom: 10px; display:flex; justify-content: space-between; align-items:center; }
  #result { overflow-y: auto; flex: 1; padding-right: 4px; }
  .badges { display:flex; gap:6px; flex-wrap:wrap; margin-bottom: 12px; }
  .badge { font-size: 12.5px; padding: 2px 10px; border-radius: 999px; border:1px solid var(--line); background:#fafafa; color:var(--mute); }
  .badge.on { border-color: var(--acc); background: var(--acc2); color: #8a4b00; }
  label.t { display:block; font-weight: 700; font-size: 14px; margin: 2px 0 6px; }
  textarea { width:100%; min-height: 96px; padding: 11px 13px; font: inherit; border:1px solid #cfcfcf; border-radius: 12px; resize: vertical; background:#fcfcfc; }
  textarea:focus { outline: 2px solid var(--acc); border-color: transparent; }
  .row { display:flex; justify-content: space-between; align-items:center; margin: 6px 0 10px; }
  .count { color: var(--mute); font-size: 12.5px; }
  button.go { width:100%; background: var(--ink); color:#fff; border:0; border-radius: 12px; padding: 13px; font: inherit; font-weight: 700; cursor: pointer; }
  button.go:disabled { opacity: .5; cursor: wait; }
  .ex-title { margin: 18px 0 6px; font-weight: 700; font-size: 14px; }
  .ex { display:block; width:100%; text-align:left; background:#fff; border:1px solid var(--line); border-radius: 10px; padding: 7px 11px; margin-bottom: 5px; font: inherit; font-size: 13.5px; line-height: 1.45; cursor: pointer; }
  .ex:hover { border-color: var(--acc); background: var(--acc2); }
  .hint { color: var(--mute); font-size: 12.5px; margin-top: 6px; }
  .empty { color: #9a9a9a; text-align:center; margin-top: 90px; font-size: 14.5px; }
  .block { margin-bottom: 14px; }
  .block h2 { margin:0 0 6px; font-size: 12.5px; color: var(--mute); font-weight: 700; }
  .answer { font-size: 19px; font-weight: 700; line-height: 1.5; background:#fafaf8; border:1px solid var(--line); border-radius: 12px; padding: 14px 16px; }
  .chips { display:flex; gap:6px; flex-wrap:wrap; margin-top: 8px; }
  .chip { font: 12.5px ui-monospace,SFMono-Regular,Menlo,monospace; padding: 2px 9px; border-radius: 6px; background:#f0f0ee; color:var(--ink); text-decoration:none; }
  a.chip:hover { background: var(--acc2); }
  .kv { display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 6px; }
  .kv div { background:#fafaf8; border:1px solid var(--line); border-radius: 10px; padding: 6px 10px; min-width:0; }
  .kv b { display:block; font-size: 11.5px; color: var(--mute); font-weight: 600; }
  .kv span { font-size: 13.5px; word-break: break-all; }
  .kv .wide { grid-column: 1 / -1; }
  ul { margin: 0; padding-left: 18px; font-size: 13.5px; }
  .ok { color: var(--ok); font-weight: 700; } .bad { color: var(--bad); font-weight: 700; }
  .tag { font-size: 11.5px; padding: 1px 8px; border-radius: 999px; background: var(--acc2); color:#8a4b00; font-weight: 700; margin-left: 6px; }
  .err { color: var(--bad); }
  footer { margin-top: 10px; color: var(--mute); font-size: 12px; }
  @media (max-width: 900px) {
    .grid { grid-template-columns: 1fr; }
    .right { max-height: none; min-height: 0; }
    .kv { grid-template-columns: repeat(2, minmax(0,1fr)); }
  }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>SemiGraph Demo</h1>
    <p>반도체 8개사의 DART 공시 지식그래프에 질문하면, 근거 접수번호와 함께 답합니다.</p>
  </header>

  <div class="grid">
    <section class="panel left">
      <div class="badges" id="badges"></div>
      <label class="t" for="q">질문</label>
      <textarea id="q" maxlength="500" placeholder="예: 한미반도체 7공장 시설투자의 정정 반영 후 최종 투자금액은?"></textarea>
      <div class="row"><span class="count" id="count">0 / 500</span></div>
      <button class="go" id="go">질문하기</button>

      <div class="ex-title">예시 질문</div>
      <div id="examples"></div>
      <div class="hint">예시는 개발에 사용한 골든셋 문항입니다. 자유로운 문장은 지원하지 못하는 경우가 있습니다(docs/06 참고).</div>
    </section>

    <section class="panel right">
      <div class="rhead"><span>답변</span><span id="meta"></span></div>
      <div id="result" aria-live="polite"><div class="empty">질문을 입력하거나 예시를 누르면 여기에 답이 표시됩니다.</div></div>
    </section>
  </div>

  <footer>
    자료: 금융감독원 DART 공시정보(OpenDART) · 수집 기간 2024-12-11 ~ 2026-12-10, 대상 8개사 ·
    LLM은 질문에서 조건을 뽑는 데만 쓰고, 조회·계산·근거 확인은 코드가 합니다 · 투자 조언이 아닙니다.
  </footer>
</div>
<script>
const EXAMPLES = __EXAMPLES__;
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const show = (v) => {
  if (v === null || v === undefined || v === "") return "-";
  if (Array.isArray(v)) return v.length ? v.map(show).join(", ") : "-";
  if (typeof v === "object") return Object.entries(v).map(([k, x]) => k + ": " + show(x)).join(" · ");
  return String(v);
};

EXAMPLES.forEach((t) => {
  const b = el("button", "ex", t); b.type = "button";
  b.onclick = () => { $("q").value = t; $("count").textContent = t.length + " / 500"; ask(); };
  $("examples").appendChild(b);
});
$("q").addEventListener("input", () => { $("count").textContent = $("q").value.length + " / 500"; });
$("q").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) ask(); });
$("go").onclick = ask;

let LLM_NAME = null;
fetch("/health").then((r) => r.json()).then((h) => {
  LLM_NAME = h.llm || null;
  const b = $("badges");
  b.appendChild(el("span", "badge", "그래프: " + show(h.backend)));
  b.appendChild(h.llm ? el("span", "badge on", "LLM: " + h.llm) : el("span", "badge", "LLM 없음(규칙 모드)"));
}).catch(() => $("badges").appendChild(el("span", "badge", "서버 상태를 읽지 못했습니다")));

function block(title) { const c = el("div", "block"); c.appendChild(el("h2", null, title)); return c; }

function render(d) {
  const r = $("result"); r.replaceChildren();
  $("meta").textContent = "조회 공시 " + show(d.retrieved_count) + "건 · 서버 처리 " + show(d.seconds) + "초";

  const a = block("답");
  a.appendChild(el("div", "answer", d.answer_sentence || d.answer));
  if (d.answer_sentence && d.answer_sentence !== d.answer) a.appendChild(el("div", "hint", "계산 결과 원문: " + d.answer));
  if (d.cited && d.cited.length) {
    const chips = el("div", "chips");
    d.cited.forEach((id) => {
      const s = String(id);
      if (/^[0-9]{14}$/.test(s)) {
        const l = el("a", "chip", s); l.href = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + s; l.target = "_blank"; l.rel = "noopener noreferrer"; chips.appendChild(l);
      } else chips.appendChild(el("span", "chip", s));
    });
    a.appendChild(chips);
  }
  r.appendChild(a);

  const p = block(LLM_NAME ? "LLM이 추출하고 코드가 보정한 조건" : "규칙으로 읽은 조건");
  p.firstChild.appendChild(el("span", "tag", d.intent_source === "rules" ? "의도 해석: 규칙" : "의도 해석: LLM 보완"));
  const kv = el("div", "kv");
  const add = (k, v, wide) => { const d1 = el("div", wide ? "wide" : null); d1.appendChild(el("b", null, k)); d1.appendChild(el("span", null, show(v))); kv.appendChild(d1); };
  add("의도", d.intent, true);
  Object.entries(d.plan || {}).forEach(([k, v]) => add(k, v));
  p.appendChild(kv); r.appendChild(p);

  const c = block("코드 검증");
  const ul = el("ul");
  Object.entries(d.checks || {}).forEach(([k, v]) => {
    const li = el("li");
    if (v === true || v === false) { li.appendChild(el("span", v ? "ok" : "bad", v ? "통과 " : "실패 ")); li.appendChild(document.createTextNode(k)); }
    else li.appendChild(document.createTextNode(k + ": " + show(v)));
    ul.appendChild(li);
  });
  c.appendChild(ul); r.appendChild(c);

  const notes = Array.isArray(d.notes) ? d.notes : (d.notes ? [d.notes] : []);
  if (notes.length) { const n = block("참고"); const u = el("ul"); notes.forEach((t) => u.appendChild(el("li", null, show(t)))); n.appendChild(u); r.appendChild(n); }
  r.scrollTop = 0;
}

async function ask() {
  const q = $("q").value.trim(); if (!q) return;
  const r = $("result"); r.replaceChildren(el("div", "empty", "답을 찾는 중입니다. LLM을 쓰는 서버는 몇 초 걸릴 수 있습니다."));
  $("meta").textContent = "";
  $("go").disabled = true;
  try {
    const res = await fetch("/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q }) });
    const data = await res.json();
    if (!res.ok) { r.replaceChildren(el("div", "err", "오류: " + show(data.detail))); }
    else render(data);
  } catch (e) { r.replaceChildren(el("div", "err", "서버에 연결하지 못했습니다.")); }
  finally { $("go").disabled = false; }
}
</script>
</body>
</html>
"""


def index_html() -> str:
    import json

    return INDEX_HTML.replace("__EXAMPLES__", json.dumps(EXAMPLES, ensure_ascii=False))

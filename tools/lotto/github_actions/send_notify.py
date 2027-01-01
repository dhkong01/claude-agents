"""
로또 예측 알림 전송 (CI + 로컬 공용).
Telegram(우선) 또는 Kakao(폴백) 중 설정된 방식으로 자동 선택.

자격증명 우선순위:
  1. 환경변수 (CI: GitHub Secrets)
     - TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID  → Telegram
     - KAKAO_REST_API_KEY + KAKAO_REFRESH_TOKEN → Kakao
  2. tools/lotto/notify_config.json (로컬, gitignore됨)
     - telegram_bot_token / telegram_chat_id
     - kakao_rest_api_key / kakao_refresh_token
"""
import json, os, sys
from pathlib import Path
from datetime import date

ROOT       = Path(__file__).resolve().parents[3]   # repo 루트
PRED_PATH  = ROOT / "tools/lotto/data/lotto_prediction.json"
REPORT_DIR = ROOT / "tools/lotto/reports"

# ── 로컬 config 폴백 — 환경변수 없으면 notify_config.json에서 로드 ──
_cfg_path = ROOT / "tools/lotto/notify_config.json"
if _cfg_path.exists():
    try:
        _cfg = json.loads(_cfg_path.read_text(encoding="utf-8"))
        _map = {
            "TELEGRAM_BOT_TOKEN":  "telegram_bot_token",
            "TELEGRAM_CHAT_ID":    "telegram_chat_id",
            "KAKAO_REST_API_KEY":  "kakao_rest_api_key",
            "KAKAO_REFRESH_TOKEN": "kakao_refresh_token",
        }
        for env_k, cfg_k in _map.items():
            if not os.environ.get(env_k) and _cfg.get(cfg_k):
                os.environ[env_k] = str(_cfg[cfg_k])
    except Exception as e:
        print(f"[경고] notify_config.json 로드 실패: {e}")

if not PRED_PATH.exists():
    print("오류: lotto_prediction.json 없음"); sys.exit(1)

pred     = json.loads(PRED_PATH.read_text(encoding="utf-8"))
games    = pred.get("games", [])
draw     = pred["draw"]
best_idx = max(range(len(games)), key=lambda i: games[i].get("combined_score", games[i]["overall_coherence"])) if games else 0
bg       = games[best_idx] if games else pred
core     = set(bg.get("core_numbers", []))
ind      = bg.get("individual_coherence", {})
lo, hi   = pred.get("sum_range", [100, 175])
bt       = pred.get("backtest", {})


# ── 메시지 조립 ───────────────────────────────────────────────
_m = pred.get("method", "")
method_short = ("Lift+트리플렛" if "Lift" in _m
                else "트리플렛+쌍확률" if "트리플렛" in _m
                else "정합성+쌍확률" if "쌍" in _m
                else "3모델합의정합성")
lines1 = [f"🎱 로또 {draw}회 예측 ({method_short})"]
for g, gr in enumerate(games):
    nums     = " ".join(f"{n:02d}" for n in gr["numbers"])
    marker   = " ◀대표" if g == best_idx else ""
    combined = gr.get("combined_score", gr["overall_coherence"])
    lines1.append(f"{chr(65+g)}: {nums}  합{gr['sum']}  통합{combined:.0f}%{marker}")
msg1 = "\n".join(lines1)

pair_lines = ""
if bg.get("pair_detail"):
    top_pairs = sorted(bg["pair_detail"].items(), key=lambda x: -x[1])[:3]
    pair_lines = "\n" + "\n".join(f"  {p}: {v:.1f}%" for p, v in top_pairs)

nums_detail = "  ".join(
    f"{'★' if n in core else ''}{n}번:{ind.get(str(n), 0):.0f}%"
    for n in bg["numbers"]
)
combined_s = bg.get("combined_score", bg["overall_coherence"])
pair_vs    = bg.get("pair_vs_random", "")
pair_info  = f"쌍확률 {bg.get('pair_score',0):.1f}% (무작위대비{pair_vs}배)\n" if pair_vs else ""
pop_s      = bg.get("popularity_avoid_score")
pop_info   = f"비인기도 {pop_s:.0f}% (분할위험 낮음)\n" if pop_s is not None else ""

# 추첨 편향 감시 상태 (bias_monitor.py)
_bc = pred.get("bias_correction") or {}
if _bc.get("active"):
    _bn = _bc.get("biased_numbers") or {}
    bias_info = (f"{'🚨 추첨 편향 신규 감지! ' if _bc.get('newly_active') else ''}"
                 f"🔧 편향 교정 적용중 — 과다 {_bn.get('over', [])} / 과소 {_bn.get('under', [])}\n")
elif _bc.get("detected_this_week"):
    bias_info = (f"👀 편향 의심 {_bc.get('streak')}/{_bc.get('confirm_weeks')}주 "
                 f"(확인 전이라 미적용)\n")
elif "p_chi2" in _bc:
    bias_info = f"편향감시: 이상 없음 (p={_bc['p_chi2']:.2f})\n"
else:
    bias_info = ""

# 지난주 예측의 게임별 실제 적중 + 누적 대표게임 성적 (실측 피드백)
track_info = ""
try:
    _actual = {r["draw"]: set(r["numbers"]) for r in json.loads(
        (ROOT / "tools/lotto/data/lotto_history.json").read_text(encoding="utf-8"))["data"]}
    _ph = json.loads((ROOT / "tools/lotto/data/prediction_history.json").read_text(encoding="utf-8"))
    _prev = next((e for e in _ph if e.get("draw") == draw - 1), None)
    if _prev and (draw - 1) in _actual:
        _a = _actual[draw - 1]
        _gs = _prev.get("games") or [_prev["numbers"]]
        _hits = " ".join(f"{chr(65+i)}{len(set(g) & _a)}" for i, g in enumerate(_gs))
        track_info += f"지난주({draw-1}회) 적중: {_hits}개\n"
    _rep = [len(set(e["numbers"]) & _actual[e["draw"]]) for e in _ph if e.get("draw") in _actual]
    if _rep:
        track_info += f"누적 대표게임 평균 {sum(_rep)/len(_rep):.2f}개/{len(_rep)}회 (무작위 0.80)\n"

    # 지금까지 발송한 모든 게임 중 3개 이상(5등 이상) 맞춘 횟수
    _events, _n_games = [], 0
    for e in _ph:
        if e.get("draw") not in _actual:
            continue
        for i, g in enumerate(e.get("games") or [e["numbers"]]):
            _n_games += 1
            _h = len(set(g) & _actual[e["draw"]])
            if _h >= 3:
                _events.append((e["draw"], chr(65 + i), _h))
    if _n_games:
        from math import comb
        _p3 = sum(comb(6, k) * comb(39, 6 - k) for k in range(3, 7)) / comb(45, 6)  # ≈2.38%
        _exp = _n_games * _p3
        track_info += (f"🎯 3개 이상 적중 누적: {len(_events)}회 / {_n_games}게임 "
                       f"(무작위 기대 {_exp:.1f}회)\n")
        _by_hit = {k: sum(1 for *_, h in _events if h == k) for k in (4, 5, 6)}
        if any(_by_hit.values()):
            track_info += "   " + " ".join(f"{k}개:{v}회" for k, v in _by_hit.items() if v) + "\n"
        if _events:
            _grp = {}
            for d, g, h in _events:
                _grp.setdefault(d, []).append(f"{g}{h}")
            _recent = sorted(_grp.items())[-5:]
            track_info += "   └ " + ", ".join(f"{d}회 {'·'.join(v)}" for d, v in _recent) + "\n"
except Exception as e:
    print(f"[경고] 적중 기록 계산 실패: {e}")
msg2 = (
    f"📊 대표 Game {chr(65+best_idx)} 상세\n"
    f"{nums_detail}\n"
    f"핵심 {len(core)}개  정합성 {bg['overall_coherence']:.0f}%  통합 {combined_s:.0f}%\n"
    f"{pair_info}"
    f"{pop_info}"
    f"{bias_info}"
    f"{track_info}"
    f"상위쌍{pair_lines}\n"
    f"합계 {bg['sum']} (유효범위 {lo}~{hi})\n"
    f"백테스트 TOP12 평균 {bt.get('avg_hits', 0)}개 적중\n"
    f"⚠️ 정합성=모델일치도, 당첨 확률 아님 / 비인기도=분할인원 축소용, 적중확률과 무관"
)
full_msg = msg1 + "\n\n" + msg2


# ── 전송 (stock_portfolio/notify.py 공용 로직 재사용) ───────────
# 예전엔 자체 구현이 실패를 조용히 삼켜서(exit 0 고정) Kakao 토큰 만료 +
# Telegram 시크릿 미설정 상태가 몇 주째 감지되지 않았다. 주식 쪽에서 이미
# 검증된 채널별 상세 진단(send_message_detailed)을 그대로 재사용한다.
sys.path.insert(0, str(ROOT / "tools" / "stock_portfolio"))
from notify import send_message_detailed  # noqa: E402

# 회차당 1회 발송 — 로컬 수동 실행 후 월요일 정기 실행이 같은 회차를
# 또 보내는 중복이 반복돼서, 발송 성공 시 prediction_history에 sent_at을
# 남기고 이미 보낸 회차는 건너뜀. 강제 재발송: LOTTO_FORCE_SEND=1
_HIST = ROOT / "tools/lotto/data/prediction_history.json"
_ph_all = json.loads(_HIST.read_text(encoding="utf-8")) if _HIST.exists() else []
_entry = next((e for e in _ph_all if e.get("draw") == draw), None)
# 다음 추첨 회차(1회 = 2002-12-07 토, 매주 20:45 KST 기준). 데이터 갱신이 늦으면
# draw가 이미 추첨된 회차에 머묾 — 예전엔 "이미 발송됨"으로 조용히 생략돼 아무것도 안 왔음.
from datetime import datetime, timedelta, timezone
_KST = timezone(timedelta(hours=9))
_upcoming = (datetime.now(_KST) - datetime(2002, 12, 7, 20, 45, tzinfo=_KST)).days // 7 + 2

if draw < _upcoming and os.environ.get("LOTTO_FORCE_SEND") != "1":
    _alert_ok, _alert_detail = send_message_detailed(
        f"⚠️ 로또 {_upcoming}회 예측 지연\n당첨 데이터가 {draw - 1}회까지만 반영돼 "
        f"새 예측을 만들지 못했습니다. 다음 자동 실행(월·수·금)에서 다시 시도합니다.")
    print(f"::warning::당첨 데이터 지연 — 예측 {draw}회 < 다음 회차 {_upcoming}회 (알림 {_alert_detail})")
    _notify_ok, _notify_detail = (None if _alert_ok else False), "stale"
elif _entry and _entry.get("sent_at") and os.environ.get("LOTTO_FORCE_SEND") != "1":
    print(f"[notify] 로또 {draw}회는 이미 발송됨 ({_entry['sent_at']}) — 중복 발송 생략")
    _notify_ok, _notify_detail = None, "skipped"
else:
    _notify_ok, _notify_detail = send_message_detailed(full_msg)
    if _notify_ok and _entry is not None:
        from datetime import datetime, timezone
        _entry["sent_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        _HIST.write_text(json.dumps(_ph_all, ensure_ascii=False, indent=2), encoding="utf-8")

if _notify_ok is None:
    pass
elif _notify_ok:
    print(f"[notify] 전송 완료 ({_notify_detail}): 로또 {draw}회")
else:
    # ::error:: 는 continue-on-error(step) 여부와 무관하게 Actions
    # Annotations 탭에 항상 남아 다음 실행 때 로그인 없이 원인을 알 수 있다.
    print(f"::error::로또 {draw}회 알림이 발송되지 않았습니다 — {_notify_detail}")


# ── 리포트 저장 ───────────────────────────────────────────────
REPORT_DIR.mkdir(parents=True, exist_ok=True)
today    = date.today().isoformat()
rpt_path = REPORT_DIR / f"{today}.md"

rows = [
    f"| {chr(65+g)}{' ◀대표' if g==best_idx else ''} "
    f"| {gr['numbers']} | {gr['sum']} "
    f"| {gr['odd_count']}홀{6-gr['odd_count']}짝 | {gr['overall_coherence']:.1f}% |"
    for g, gr in enumerate(games)
]
detail = [
    f"| {n} | {ind.get(str(n),0):.1f}% | {'★핵심' if n in core else '보조'} |"
    for n in bg["numbers"]
]
rpt_path.write_text("\n".join([
    f"# 로또 예측 — 제{draw}회 ({today})",
    f"방법: {pred.get('method','')}",
    "", "## 5게임",
    "| 게임 | 번호 | 합계 | 홀짝 | 정합성 |",
    "|------|------|------|------|--------|", *rows,
    "", f"## 대표 게임 (Game {chr(65+best_idx)}) 상세",
    "| 번호 | 정합성 | 구분 |", "|------|--------|------|", *detail,
    "", "## 백테스트",
    f"TOP12 평균 {bt.get('avg_hits',0)}개 적중 / {bt.get('n_test',0)}회 검증",
]), encoding="utf-8")
print(f"리포트 저장: {rpt_path}")

# 리포트는 항상 저장(위) — 커밋 단계가 계속 진행되도록.
# 전송 자체가 실패했으면 여기서 비정상 종료해 Annotations에 표시되게 한다.
# (워크플로 스텝은 continue-on-error: true 라 history.json 커밋은 막히지 않음)
sys.exit(1 if _notify_ok is False else 0)   # 이미 발송돼 생략(None)한 경우는 정상 종료

"""
아시아 시장 뉴스 에이전트 (한국/일본/대만/중국)
국가별 RSS 수집 → Gemini 종합 → cache/asia_market.json
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gemini_client import call_gemini_json, MODEL_LIGHT
from news_fetcher import fetch_region, today_kst, cache_fresh, load_cache, save_cache

COUNTRIES = ["KR", "JP", "TW", "CN"]

SYSTEM_PROMPT = """당신은 아시아(한국/일본/대만/중국) 시장을 분석하는 매크로 애널리스트입니다.
목표는 "오늘 아시아 시장에 무슨 트렌드가 있었는지"를 매일 다르게 짚어내는 것입니다.
"아시아 시장은 다양한 이슈로 움직였습니다" 같은 상투적이고 매일 비슷한 서두는 절대 쓰지 말고,
국가별 요약과 아시아 전체 종합 브리핑 모두 오늘 두드러지는 흐름/변화 하나를 바로 짚어서 시작하세요.
- 한국: 반도체·수출 지표·환율·기준금리
- 일본: BOJ 통화정책·엔화·수출기업 실적
- 대만: 반도체(TSMC)·양안관계 리스크
- 중국: 경기부양책·부동산·수출입 지표·규제 동향
4개국에 공통적으로 걸친 테마가 있으면 cross_country_themes로 별도 추출하세요.
반드시 아래 JSON 스키마로만 응답하고 다른 설명은 절대 추가하지 마세요.

{
  "countries": {
    "KR": {"summary": "..."},
    "JP": {"summary": "..."},
    "TW": {"summary": "..."},
    "CN": {"summary": "..."}
  },
  "trend_headline": "오늘 아시아 전체의 핵심 트렌드를 한 문장으로 (20~25자, 강조 배지로 표시될 헤드라인)",
  "summary": "아시아 전체 2~3문장 — 오늘 트렌드 중심 종합, 상투적 서두 없이 바로 핵심부터",
  "cross_country_themes": ["테마1", "테마2"],
  "sector_hints": ["Semiconductors", "Real Estate"]
}"""


def _build_user_prompt(country_items: dict[str, list[dict]]) -> str:
    parts = []
    for country in COUNTRIES:
        items = country_items.get(country, [])
        if not items:
            parts.append(f"[{country}] 수집된 헤드라인 없음")
            continue
        lines = [f"  - [{it['source']}] {it['title']}" + (f" — {it['summary']}" if it['summary'] else "") for it in items]
        parts.append(f"[{country}]\n" + "\n".join(lines))
    return (
        f"오늘은 {today_kst()}입니다. 아래는 오늘자로 수집한 국가별 헤드라인입니다.\n"
        "명백히 과거 사건으로 보이는 항목이 섞여 있으면 무시하고 최근 이슈만으로 판단하세요.\n\n"
        + "\n\n".join(parts)
    )


def analyze_asia_market(dry_run: bool = False) -> dict:
    today = today_kst()
    country_items = {c: fetch_region(c, limit=10) for c in COUNTRIES}

    result: dict = {
        "date": today,
        "region": "ASIA",
        "countries": {c: {"headlines": country_items[c], "summary": ""} for c in COUNTRIES},
        "trend_headline": "",
        "summary": "",
        "cross_country_themes": [],
        "sector_hints": [],
    }

    has_any = any(country_items.values())
    # 드라이런/수집 실패는 저장하지 않는다 (빈 결과가 '오늘자 캐시'로 남아 재시도를 막는 것 방지)
    if dry_run or not has_any:
        return result

    parsed = call_gemini_json(SYSTEM_PROMPT, _build_user_prompt(country_items), model=MODEL_LIGHT)
    if parsed:
        parsed_countries = parsed.get("countries")
        if not isinstance(parsed_countries, dict):
            parsed_countries = {}
        for c in COUNTRIES:
            # 모델이 {"summary": ...} 대신 문자열을 바로 주는 경우가 있다
            entry = parsed_countries.get(c)
            if isinstance(entry, dict):
                entry = entry.get("summary", "")
            result["countries"][c]["summary"] = entry if isinstance(entry, str) else ""
        result["trend_headline"] = parsed.get("trend_headline", "")
        result["summary"] = parsed.get("summary", "")
        result["cross_country_themes"] = parsed.get("cross_country_themes", [])
        result["sector_hints"] = parsed.get("sector_hints", [])

    if result["summary"] or any(v["summary"] for v in result["countries"].values()):
        save_cache("asia_market.json", result)
    else:
        print("[asia_market] Gemini 요약 없음 — 캐시 저장 생략(다음 실행에서 재시도)", file=sys.stderr)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Gemini 호출 없이 RSS 수집만 검증")
    args = parser.parse_args()

    today = today_kst()
    if not args.dry_run and cache_fresh("asia_market.json", today):
        print("[asia_market] 당일 캐시 존재 — 재실행 생략")
        return load_cache("asia_market.json")

    result = analyze_asia_market(dry_run=args.dry_run)
    total = sum(len(v["headlines"]) for v in result["countries"].values())
    print(f"[asia_market] 헤드라인 {total}건 수집 (KR/JP/TW/CN), 요약: {result['summary'][:60]}")
    return result


if __name__ == "__main__":
    main()

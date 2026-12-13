"""강사 공고 판별과 분야·기관유형 분류."""
from __future__ import annotations

import re

from .config import Rules


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _has_any(text: str, terms: list[str]) -> str | None:
    t = _squash(text)
    for term in terms:
        if _squash(term) and _squash(term) in t:
            return term
    return None


def _without(text: str, terms: list[str]) -> str:
    """포함 검사 전에 다른 뜻의 낱말을 지운다 ('청년마음건강사업' 속 '강사'). 지운 자리가 붙지 않게 '|' 로."""
    t = _squash(text)
    for term in terms:
        if _squash(term):
            t = t.replace(_squash(term), "|")
    return t


def judge(
    title: str, rules: Rules, keyword_filter: bool, label: str = "", *, keep_results: bool | None = None
) -> str | None:
    """강사 공고면 상태('모집중' 또는 '결과공고'), 아니면 None.

    포함 키워드는 제목과 게시판 구분값(label, 예: '방과후강사(관련)')에서 찾고,
    제외·결과 키워드는 제목에서만 찾는다. 공백은 무시한다 ('회원 모집' == '회원모집').
    keep_results 를 주면 rules.keep_result_notices 대신 그 값으로 결과공고를 남길지 정한다.
    """
    keep = rules.keep_result_notices if keep_results is None else keep_results
    if _has_any(title, rules.exclude):
        return None
    if keyword_filter and not _has_any(_without(f"{title} {label}", rules.include_ignore), rules.include):
        return None
    if _has_any(title, rules.result_notice):
        return "결과공고" if keep else None
    return "모집중"


# 업체(법인·단체)에 맡기는 위탁·용역 공고. 강사 개인이 지원하는 공고가 아니라 강사잇다에 올리지 않고 따로 알린다
# ('개인위탁 외부강사 모집'은 개인 공고. '용역 강사 채용'·'사단법인 ○○ 지도자 모집'처럼 개인을 뽑는 글은 걸리지 않게 좁힌다)
_COMPANY = re.compile(
    r"업체\s*위탁|위탁\s*업체|업체\s*모집|운영\s*용역|용역\s*(?:입찰|공고|제안)|입찰\s*(?:재)?공고|"
    r"규격\s*[·･ㆍ.]?\s*가격|수의\s*계약|위탁\s*운영\s*기관|운영\s*기관\s*(?:모집|선정)"
)


def is_company_contract(title: str, source_options: dict | None = None) -> bool:
    """업체위탁(법인·단체 대상 위탁·용역) 공고인가. 게시판 전체가 업체위탁이면 sources.yaml 의 company_contract: true."""
    if source_options and source_options.get("company_contract"):
        return True
    if "개인위탁" in _squash(title):
        return False
    return bool(_COMPANY.search(title or ""))


def categorize(title: str, org_name: str, rules: Rules) -> str:
    """위에서부터 먼저 맞는 분야. '!' 로 시작하는 단어가 있으면 그 분야는 건너뛴다."""
    text = f"{title} {org_name}"
    for category, terms in rules.categories.items():
        negatives = [t[1:] for t in terms if t.startswith("!")]
        positives = [t for t in terms if not t.startswith("!")]
        if _has_any(text, negatives):
            continue
        if _has_any(text, positives):
            return category
    return "기타"


_ORG_TYPES = [
    ("교육청·학교", r"학교|교육청|교육지원청|유치원|교육원"),
    ("공단(체육시설)", r"공단|체육회|체육센터|스포츠센터|수영장"),
    ("여성·가족", r"여성|새일|가족"),
    ("청소년", r"청소년"),
    ("평생교육·도서관", r"도서관|평생|문화원|문화의집|박물관"),
    ("지자체", r"구청|군청|시청|행정복지센터|주민센터|보건소|부산광역시"),
]


def infer_org_type(org_name: str, default: str = "") -> str:
    for org_type, pattern in _ORG_TYPES:
        if re.search(pattern, org_name or ""):
            return org_type
    return default


# 부산 16개 구·군. 글자로 찾으므로 다른 이름을 품은 이름을 먼저 본다 (강서구 ⊃ 서구)
DISTRICTS = [
    "강서구", "중구", "서구", "동구", "영도구", "부산진구", "동래구", "남구", "북구",
    "해운대구", "사하구", "금정구", "연제구", "수영구", "사상구", "기장군",
]


def infer_district(text: str, default: str = "") -> str:
    for d in DISTRICTS:
        if d in (text or ""):
            return d
    return default

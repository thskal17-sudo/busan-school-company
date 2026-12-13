"""메일 발송 (Gmail SMTP + 앱 비밀번호 기본).

환경변수
    SMTP_USER          보내는 계정 (예: someone@gmail.com)
    SMTP_APP_PASSWORD  앱 비밀번호 (Gmail: 2단계 인증 후 발급)
    MAIL_TO            받는 주소, 여러 명이면 쉼표로 구분 (없으면 SMTP_USER)
    SMTP_HOST          기본 smtp.gmail.com
    SMTP_PORT          기본 465 (SSL). 587 이면 STARTTLS
"""
from __future__ import annotations

import os
import re
import smtplib
import ssl
from dataclasses import dataclass
from datetime import date
from email.message import EmailMessage
from html import escape
from pathlib import Path

from .dates import dday_label
from .models import Posting, SourceResult

WEEKDAYS = "월화수목금토일"
XLSX_MIME = ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@dataclass
class MailConfig:
    user: str
    password: str
    to: list[str]
    host: str = "smtp.gmail.com"
    port: int = 465

    @classmethod
    def from_env(cls) -> "MailConfig":
        user = os.environ.get("SMTP_USER", "").strip()
        password = os.environ.get("SMTP_APP_PASSWORD", "").replace(" ", "")
        if not user or not password:
            raise RuntimeError("메일 설정이 없습니다: SMTP_USER, SMTP_APP_PASSWORD 환경변수(GitHub Secrets)를 등록하세요.")
        to = [a.strip() for a in os.environ.get("MAIL_TO", user).split(",") if a.strip()]
        return cls(
            user=user,
            password=password,
            to=to,
            host=os.environ.get("SMTP_HOST", "smtp.gmail.com"),
            port=int(os.environ.get("SMTP_PORT", "465")),
        )


def subject_line(today: date, new_count: int, soon_count: int, *, catch_up: bool = False) -> str:
    day = f"{today.month}/{today.day}({WEEKDAYS[today.weekday()]})"
    if catch_up:
        return f"[부산 강사구인] {day} 보충 신규 {new_count}건"
    return f"[부산 강사구인] {day} 신규 {new_count}건 · 마감임박 {soon_count}건"


def short_name(name: str) -> str:
    """'나라일터 모집공고 (기관명에 '부산' 포함)' → '나라일터 모집공고' (끝의 괄호 설명을 뺌)."""
    return re.sub(r"\s+\([^()]*\)$", "", name)


# 데일리 리포트 꾸밈 (메일 프로그램은 <style> 을 지우는 곳이 많아 모두 인라인 스타일, 배치는 표로)
NAVY = "#1f3a5f"
ORANGE = "#e8731c"
INK = "#222222"
MUTED = "#6b7280"
LINE = "#e5e7eb"
SOFT = "#f6f7f9"
FONT = "'Malgun Gothic','Apple SD Gothic Neo',sans-serif"
CHART_ROWS = 8  # 막대그림 한쪽에 보일 줄 수 (나머지는 '그 외')


def html_body(
    today: date,
    new: list[Posting],
    closing_soon: list[Posting],
    active_count: int,
    results: list[SourceResult],
    limit: int = 30,
    *,
    catch_up: bool = False,
    attachment_note: str = "전체 목록은 첨부 엑셀을 확인하세요.",
    active: list[Posting] | None = None,
) -> str:
    """울산판과 같은 꼴의 '데일리 리포트' 메일 (머리말·숫자 카드·신규·3일 안 마감·한눈에 보기·수집 현황·알림)."""
    day = f"{today.year}년 {today.month}월 {today.day}일 ({WEEKDAYS[today.weekday()]})"
    parts = [
        f"<div style=\"background:{SOFT};padding:16px 0;font-family:{FONT};color:{INK}\">",
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='max-width:680px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb'>",
        "<tr><td style='padding:22px 24px 10px;text-align:center'>"
        f"<div style='color:{ORANGE};font-size:12px;font-weight:bold;letter-spacing:1px'>강사잇다 · DAILY REPORT</div>"
        f"<div style='font-size:22px;font-weight:bold;margin:6px 0 4px'>부산 강사 공고 데일리 리포트</div>"
        f"<div style='color:{MUTED};font-size:13px'>{day} {'보충 수집' if catch_up else '수집'}</div>"
        "</td></tr>",
    ]
    if catch_up:
        cards = [("보충 신규", len(new), ORANGE)]
        intro = (
            f"앞선 수집 때 접속되지 않은 사이트 {len(results)}곳을 다른 수집 서버에서 다시 읽어"
            f" 새로 찾은 공고 {len(new)}건입니다."
        )
    else:
        cards = [("신규 공고", len(new), ORANGE), ("모집 중 공고", active_count, NAVY), ("3일 안 마감", len(closing_soon), NAVY)]
        intro = ""
    parts.append(_row(_cards(cards)))
    if intro:
        parts.append(_row(f"<p style='margin:0;font-size:14px'>{escape(intro)}</p>"))
    parts.append(_row(_section("신규 공고") + _new_table(new, today, limit)))
    if closing_soon and not catch_up:
        parts.append(_row(_section("3일 안에 마감") + _soon_table(closing_soon, today, limit)))
    if active and not catch_up:
        parts.append(_row(_section(f"모집 중 공고 {len(active)}건 한눈에 보기") + _overview(active)))
    parts.append(_row(_section("수집 현황") + _status(results, catch_up=catch_up)))
    notes = [
        attachment_note,
        "마감일을 찾지 못한 공고는 '원문확인'으로 표시했습니다. 지원 전 반드시 원문 공고를 확인해 주세요.",
        "원문 링크는 원래 기관 게시판 주소를 먼저 씁니다 (모음 게시판은 마감 뒤 글을 내리기도 함).",
    ]
    parts.append(_row(
        f"<div style='background:#fff7ed;border:1px solid #fed7aa;padding:12px 14px;font-size:13px;line-height:1.6'>"
        f"<b style='color:{ORANGE}'>유념해 주세요</b>"
        + "".join(f"<div>· {escape(n)}</div>" for n in notes)
        + "</div>"
    ))
    parts.append(
        f"<tr><td style='background:{NAVY};color:#cbd5e1;text-align:center;font-size:12px;padding:12px'>"
        "강사잇다 · gangsaitda.com · 매일 자동 생성 메일</td></tr></table></div>"
    )
    return "".join(parts)


def _row(inner: str) -> str:
    return f"<tr><td style='padding:8px 24px'>{inner}</td></tr>"


def _section(title: str) -> str:
    return (
        f"<div style='background:{NAVY};color:#ffffff;font-weight:bold;font-size:15px;"
        f"padding:8px 12px;margin:10px 0 6px'>{escape(title)}</div>"
    )


def _cards(cards: list[tuple[str, int, str]]) -> str:
    cells = "".join(
        f"<td style='border:1px solid {LINE};padding:10px 12px;width:{100 // len(cards)}%'>"
        f"<div style='color:{MUTED};font-size:12px'>{escape(label)}</div>"
        f"<div style='color:{color};font-size:24px;font-weight:bold'>{value}<span style='font-size:14px'>건</span></div></td>"
        for label, value, color in cards
    )
    return f"<table role='presentation' width='100%' cellspacing='6' cellpadding='0'><tr>{cells}</tr></table>"


def _th(text: str, align: str = "left") -> str:
    return (
        f"<th style='background:{SOFT};color:{MUTED};font-size:12px;font-weight:normal;text-align:{align};"
        f"padding:6px 8px;border-bottom:1px solid {LINE}'>{text}</th>"
    )


def _td(inner: str, extra: str = "") -> str:
    return f"<td style='padding:7px 8px;border-bottom:1px solid {LINE};font-size:13px;vertical-align:top;{extra}'>{inner}</td>"


def _title_link(p: Posting) -> str:
    return (
        f"{escape(p.title)} <a href='{escape(p.url, quote=True)}' "
        f"style='color:{ORANGE};font-size:12px;text-decoration:none;white-space:nowrap'>원문 ↗</a>"
    )


def _place(p: Posting) -> str:
    d = (p.district or "").strip()
    d = re.sub(r"^부산(광역시)?\s*", "", d)
    return d if d and d != "전체" else "부산 전체"


def _deadline(p: Posting, today: date) -> str:
    if p.deadline is None:
        return f"<span style='color:{MUTED}'>원문확인</span>"
    return f"{p.deadline.month}/{p.deadline.day}"


def _table(head: str, rows: list[str]) -> str:
    return (
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' style='border-collapse:collapse'>"
        f"<tr>{head}</tr>" + "".join(rows) + "</table>"
    )


def _new_table(postings: list[Posting], today: date, limit: int) -> str:
    if not postings:
        return f"<p style='color:{MUTED};font-size:13px;margin:6px 0'>오늘 새로 올라온 공고가 없습니다.</p>"
    rows = [
        "<tr>"
        + _td(escape(p.org_name or p.org_type), "width:24%")
        + _td(_title_link(p))
        + _td(escape(_place(p)), "white-space:nowrap")
        + _td(_deadline(p, today), "white-space:nowrap;text-align:right")
        + "</tr>"
        for p in postings[:limit]
    ]
    more = (
        f"<p style='color:{MUTED};font-size:12px;margin:6px 0'>…외 {len(postings) - limit}건 (첨부 엑셀 참고)</p>"
        if len(postings) > limit else ""
    )
    return _table(_th("기관") + _th("공고") + _th("지역") + _th("마감", "right"), rows) + more


def _soon_table(postings: list[Posting], today: date, limit: int) -> str:
    rows = []
    for p in postings[:limit]:
        label = dday_label(p.deadline, today)
        color = "#dc2626" if label in ("D-day", "D-1") else ORANGE
        badge = (
            f"<span style='display:inline-block;min-width:38px;text-align:center;background:{color};color:#fff;"
            f"font-size:11px;font-weight:bold;padding:2px 4px;border-radius:3px'>{escape(label)}</span>"
        )
        rows.append(
            "<tr>" + _td(badge, "width:50px") + _td(escape(p.org_name or p.org_type), "width:24%")
            + _td(_title_link(p)) + _td(_deadline(p, today), "white-space:nowrap;text-align:right") + "</tr>"
        )
    return _table(_th("D-day") + _th("기관") + _th("공고") + _th("마감", "right"), rows)


def _bars(title: str, counts: list[tuple[str, int]], color: str) -> str:
    top = max((n for _, n in counts), default=1) or 1
    rows = "".join(
        "<tr>"
        f"<td style='font-size:12px;padding:3px 6px 3px 0;white-space:nowrap;width:34%'>{escape(name)}</td>"
        "<td style='padding:3px 0'>"
        f"<div style='background:{color};height:12px;width:{max(4, round(n / top * 100))}%'></div></td>"
        f"<td style='font-size:12px;padding:3px 0 3px 6px;text-align:right;width:28px'>{n}</td>"
        "</tr>"
        for name, n in counts
    )
    return (
        f"<div style='font-size:13px;font-weight:bold;margin:4px 0'>{escape(title)}</div>"
        f"<table role='presentation' width='100%' cellspacing='0' cellpadding='0'>{rows}</table>"
    )


def _top(values: list[str]) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    if len(ranked) > CHART_ROWS:
        rest = sum(n for _, n in ranked[CHART_ROWS - 1:])
        ranked = ranked[:CHART_ROWS - 1] + [("그 외", rest)]
    return ranked


def _overview(active: list[Posting]) -> str:
    by_place = _bars("지역별", _top([_place(p) for p in active]), ORANGE)
    by_type = _bars("기관 유형별", _top([p.org_type or "기타" for p in active]), NAVY)
    return (
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0'><tr>"
        f"<td style='width:50%;vertical-align:top;padding-right:10px'>{by_place}</td>"
        f"<td style='width:50%;vertical-align:top;padding-left:10px'>{by_type}</td>"
        "</tr></table>"
    )


def _status(results: list[SourceResult], *, catch_up: bool) -> str:
    groups: dict[str, list[SourceResult]] = {}
    for r in results:
        groups.setdefault(r.org_type or "기타", []).append(r)
    rows = []
    for name, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        bad = sum(1 for r in rs if r.state != "정상")
        rows.append(
            "<tr>" + _td(escape(name)) + _td(str(len(rs)), "text-align:right")
            + _td(str(len(rs) - bad), "text-align:right")
            + _td(str(bad), f"text-align:right;{'color:#dc2626;font-weight:bold' if bad else ''}") + "</tr>"
        )
    bad_all = sum(1 for r in results if r.state != "정상")
    rows.append(
        "<tr>" + _td("<b>합계</b>") + _td(f"<b>{len(results)}</b>", "text-align:right")
        + _td(f"<b>{len(results) - bad_all}</b>", "text-align:right") + _td(f"<b>{bad_all}</b>", "text-align:right") + "</tr>"
    )
    out = [_table(_th("구분") + _th("수집처", "right") + _th("정상", "right") + _th("오류", "right"), rows)]
    problems = [r for r in results if r.is_problem]
    unreachable = [r for r in results if r.is_unreachable]
    if problems:
        items = "".join(f"<li>{escape(short_name(r.name))}: {escape(r.error[:200])}</li>" for r in problems)
        out.append(
            "<div style='background:#fdecea;border:1px solid #f5c2c0;padding:8px 12px;margin:8px 0;font-size:13px'>"
            f"<b>⚠ 확인이 필요한 사이트 {len(problems)}곳</b> (사이트 개편 등으로 공고를 놓쳤을 수 있음)"
            f"<ul style='margin:4px 0;padding-left:18px'>{items}</ul></div>"
        )
    if unreachable:
        names = " · ".join(escape(short_name(r.name)) for r in unreachable)
        out.append(
            f"<div style='background:{SOFT};border:1px solid #d1d5db;padding:8px 12px;margin:8px 0;color:#444;font-size:13px'>"
            f"<b>접속 안 된 사이트 {len(unreachable)}곳</b> — 수집 서버(해외)의 접속을 막거나 일시 장애인 곳입니다."
            " 다른 서버와 다음 실행에서 다시 수집하므로 따로 할 일은 없습니다."
            f"<div style='font-size:12px;margin-top:4px'>{names}</div></div>"
        )
    return "".join(out)


def company_subject(today: date, new_count: int, *, catch_up: bool = False) -> str:
    day = f"{today.month}/{today.day}({WEEKDAYS[today.weekday()]})"
    return f"[부산 업체위탁] {day} {'보충 ' if catch_up else ''}신규 {new_count}건"


def company_html_body(today: date, new: list[Posting], active: list[Posting], limit: int = 50) -> str:
    """업체위탁(법인·단체 대상 위탁·용역) 공고만 따로 알리는 메일. 강사잇다에 올리지 않는 공고라 첨부 양식이 없다."""
    day = f"{today.year}년 {today.month}월 {today.day}일 ({WEEKDAYS[today.weekday()]})"
    others = [p for p in active if p not in new]
    parts = [
        f"<div style=\"background:{SOFT};padding:16px 0;font-family:{FONT};color:{INK}\">",
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='max-width:680px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb'>",
        "<tr><td style='padding:22px 24px 10px;text-align:center'>"
        f"<div style='color:{ORANGE};font-size:12px;font-weight:bold;letter-spacing:1px'>강사잇다 · 업체위탁 알림</div>"
        "<div style='font-size:22px;font-weight:bold;margin:6px 0 4px'>부산 업체위탁 공고</div>"
        f"<div style='color:{MUTED};font-size:13px'>{day} 수집</div></td></tr>",
        _row(_cards([("신규 업체위탁", len(new), ORANGE), ("모집 중 업체위탁", len(active), NAVY)])),
        _row(
            f"<p style='margin:0;font-size:13px;color:{MUTED}'>법인·단체에 맡기는 위탁·용역(입찰·수의계약) 공고입니다. "
            "강사 개인이 지원하는 공고가 아니라 강사잇다 올리기 양식과 데일리 리포트에서는 뺐습니다.</p>"
        ),
        _row(_section("신규 업체위탁 공고") + _new_table(new, today, limit)),
    ]
    if others:
        parts.append(_row(_section(f"그 밖에 모집 중인 업체위탁 공고 {len(others)}건") + _new_table(others, today, limit)))
    parts.append(
        f"<tr><td style='background:{NAVY};color:#cbd5e1;text-align:center;font-size:12px;padding:12px'>"
        "강사잇다 · gangsaitda.com · 매일 자동 생성 메일</td></tr></table></div>"
    )
    return "".join(parts)


def company_text_body(today: date, new: list[Posting]) -> str:
    lines = [f"부산 업체위탁 공고 {today.isoformat()} - 신규 {len(new)}건", ""]
    for p in new:
        lines.append(f"- [{dday_label(p.deadline, today)}] {p.org_name} | {p.title}\n  {p.url}")
    return "\n".join(lines)


def text_body(today: date, new: list[Posting], attachment_note: str = "전체 목록은 첨부 엑셀을 확인하세요.") -> str:
    lines = [f"부산 강사 구인공고 {today.isoformat()} - 신규 {len(new)}건", ""]
    for p in new:
        lines.append(f"- [{dday_label(p.deadline, today)}] {p.org_name} | {p.title}\n  {p.url}")
    lines.append("\n" + attachment_note)
    return "\n".join(lines)


def build_message(cfg: MailConfig, subject: str, html: str, text: str, attachment: Path | None) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.user
    msg["To"] = ", ".join(cfg.to)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    if attachment is not None:
        msg.add_attachment(
            attachment.read_bytes(), maintype=XLSX_MIME[0], subtype=XLSX_MIME[1], filename=attachment.name
        )
    return msg


def send(cfg: MailConfig, msg: EmailMessage) -> None:
    context = ssl.create_default_context()
    if cfg.port == 465:
        with smtplib.SMTP_SSL(cfg.host, cfg.port, context=context, timeout=60) as smtp:
            smtp.login(cfg.user, cfg.password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(cfg.host, cfg.port, timeout=60) as smtp:
            smtp.starttls(context=context)
            smtp.login(cfg.user, cfg.password)
            smtp.send_message(msg)

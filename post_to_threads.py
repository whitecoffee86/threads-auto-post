import os
import html
import json
import re
import time
import random
import subprocess
import feedparser
import anthropic
import requests
from pathlib import Path
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

import blog_source  # RSS 최신 글 + 사이트맵 전체 글 (2026-10-20)

# ── 설정 ──────────────────────────────────────────
TISTORY_RSS   = "https://ideas07576.tistory.com/rss"
POSTS_PER_RUN = 1
HISTORY_FILE  = "published_history.json"
SHORT_TERM_CATEGORY = "단기 투자"

REPO_OWNER  = "whitecoffee86"
REPO_NAME   = "threads-auto-post"
REPO_BRANCH = "main"
IMAGES_DIR  = Path("images")

BRAND_NAVY = "#1e2d4f"
BRAND_NAVY_DEEP = "#12192c"
BRAND_GOLD = "#c9a84b"
BRAND_GOLD_LIGHT = "#e8cf8a"
BRAND_GOLD_DIM = "#8a7238"
FONT = "'Pretendard', 'Noto Sans KR', 'Malgun Gothic', sans-serif"

# ── 링크 정책 (팔로워 성장 우선) ─────────────────────
# "off": 링크 완전 배제 (2026-10-11~, 팔로워 5명에서 시작)
# "on" : 내 글의 첫 답글에만 링크, LINK_EVERY_N개 중 1개 꼴로만
# 재개 기준: 팔로워 100명 이상 또는 글당 답글이 꾸준히 붙을 때 (약 4주 뒤 점검)
ACCOUNT_HANDLE = "@ayunfafa"

# 자율 운영 설정 (growth_config.json — 매주 성과를 보고 조정됨)
try:
    _CFG = json.loads(Path("growth_config.json").read_text(encoding="utf-8")).get("threads", {})
except Exception:
    _CFG = {}

# 저장소 변수 THREADS_LINK_MODE가 있으면 그게 우선, 없으면 growth_config의 link_mode
LINK_MODE    = (os.environ.get("THREADS_LINK_MODE") or _CFG.get("link_mode") or "off").lower()
LINK_EVERY_N = int(_CFG.get("link_every_n", 5))

# 블로그 글과 무관한 스레드 전용 글(일상·질문) 비율: N개 중 1개
STANDALONE_EVERY_N = int(_CFG.get("standalone_every_n", 3))
# 블로그 기반 글의 카드 이미지: "needed"(정보가 더해질 때만) / "always" / "alternate"(텍스트만인 글과 번갈아, A/B 비교용) / "never"
# 2026-12-08 사용자: "쓰잘데기 없는 그림 한 장은 빼고 꼭 필요할 때만, 캐러셀은 필요시 유지"
# → "needed": 후킹 문구 카드·숫자 하나 카드는 안 붙이고, 본문이 말하는 비교 3개 이상(막대·추이·구성비)·
#   비교표·단계일 때만 카드. 스레드 전용 글·재활용 글·매매 일기는 이미지 없음. 12시 캐러셀 슬롯은 그대로.
CARD_IMAGE_MODE = _CFG.get("card_image", "needed")
INFO_CARD_TYPES = ("bar", "line", "donut", "table", "process")  # "needed" 에서 붙여도 되는 카드

ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
THREADS_USER_ID   = os.environ["THREADS_USER_ID"]
THREADS_TOKEN     = os.environ["THREADS_ACCESS_TOKEN"]
# 테스트: 컨테이너 생성·처리까지만 하고 게시·기록은 안 함 (auto_post.yml 수동 실행 dry_run)
DRY_RUN           = os.environ.get("THREADS_DRY_RUN") == "1"
# 테스트: 지금 시각과 무관하게 이 슬롯 종류로 실행 (carousel/blog/video/standalone/recycle/diary)
FORCE_KIND        = os.environ.get("THREADS_FORCE_KIND", "").strip()
# ─────────────────────────────────────────────────

KST = timezone(timedelta(hours=9))
# ── Claude 호출 (2026-12-08 claude-opus-4-5 → claude-opus-5-5) ─────────────
# opus-4-5 는 2027-01-22 지원 종료 예정(실행 로그 경고). opus-5-5 는 생각(thinking)이 항상 켜져 있어서
# ① 응답 맨 앞에 thinking 블록이 올 수 있음 → text 블록만 모아 씀 ② max_tokens 가 생각+답을 함께 세므로 넉넉히
# ③ effort 로 생각 깊이 조절(분류·짧은 판정은 low). output_config 는 SDK 버전과 무관하게 extra_body 로 보냄.
# 2026-12-11 크레딧 소진이 빨라져서: 본문도 effort low(짧은 글이라 깊게 생각할 필요 없음),
# 번호 하나만 고르는 판정(소재 반복)은 싼 모델(JUDGE_MODEL)로.
MODEL = "claude-opus-5-6"  # 2026-12-22 opus-5-5 → opus-5-6 (사용자 요청, 호출 방식·단가 동일)
JUDGE_MODEL = "claude-haiku-5-5"


def claude_text(prompt: str, max_tokens: int = 8000, effort: str = "low", client=None,
                model: str = MODEL) -> str:
    client = client or anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    extra = {"output_config": {"effort": effort}} if model == MODEL else None
    msg = client.messages.create(model=model, max_tokens=max_tokens,
                                 messages=[{"role": "user", "content": prompt}],
                                 extra_body=extra)
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
    if not text:
        raise RuntimeError(f"Claude 응답에 글이 없음(stop_reason={getattr(msg, 'stop_reason', '?')})")
    return text



RECENT_POSTS_KEEP = 120  # 반복 방지용으로 기억할 최근 발행문 개수


def load_data() -> dict:
    if Path(HISTORY_FILE).exists():
        with open(HISTORY_FILE) as f:
            data = json.load(f)
            return {
                "cycle_published": set(data.get("cycle_published", [])),
                "short_term_done": set(data.get("short_term_done", [])),
                "recent_posts": data.get("recent_posts", []),
                "threads_carousels": data.get("threads_carousels", []),  # 스레드에 올린 인스타 장표 묶음(stamp)
                "threads_videos": data.get("threads_videos", []),        # 스레드에 올린 영상 id
                "recycled": data.get("recycled", []),                    # 재활용한 원글 [{id, at}]
                "diaries_done": data.get("diaries_done", []),            # 스레드에 쓴 네이버 매매일지 링크
            }
    return {"cycle_published": set(), "short_term_done": set(), "recent_posts": [],
            "threads_carousels": [], "threads_videos": [], "recycled": [], "diaries_done": []}


def save_data(data: dict):
    with open(HISTORY_FILE, "w") as f:
        json.dump({
            "cycle_published": list(data["cycle_published"]),
            "short_term_done": list(data["short_term_done"]),
            "recent_posts": data.get("recent_posts", [])[-RECENT_POSTS_KEEP:],
            "threads_carousels": data.get("threads_carousels", [])[-60:],
            "threads_videos": data.get("threads_videos", [])[-60:],
            "recycled": data.get("recycled", [])[-100:],
            "diaries_done": data.get("diaries_done", [])[-60:],
        }, f, ensure_ascii=False, indent=2)


def fetch_rss() -> list:
    feed = feedparser.parse(TISTORY_RSS)
    posts = []
    for entry in feed.entries:
        tags = [t.term for t in getattr(entry, "tags", [])]
        pub_date = None
        if hasattr(entry, "published_parsed") and entry.published_parsed:
            pub_date = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc).astimezone(KST).date()
        # RSS에 &middot; 같은 HTML 기호와 태그가 섞여 오므로 순수 텍스트로 정리한 뒤 자르기
        raw_summary = re.sub(r"<[^>]+>", " ", entry.get("summary", ""))
        summary = re.sub(r"\s+", " ", html.unescape(raw_summary)).strip()
        posts.append({
            "title":    html.unescape(entry.title),
            "link":     entry.link,
            "summary":  summary[:800],
            "category": tags[0] if tags else "",
            "pub_date": pub_date,
        })
    return posts


# ── 말투·틀 (2026-11-10 사용자 결정: "그냥 공손하게") ─────────────────────
# 10/11부터 쓴 반말·음슴체("~임/~함") + 매 글 양자택일 질문 끝맺음은 5주 동안 글당 조회 중앙값이
# 제자리(10→3·3·7·14·9)였고, 질문은 46개 전부 붙었는데 답글은 글당 0.2개. 연달아 보면 자동 계정 티가 남.
# → 공손한 해요체로 바꾸고, 끝 질문은 질문형 포맷에서만, 길이는 글마다 섞고, 1인칭 경험은 실제 방식만.
VOICE_RULES = (
    "- 말투는 공손한 해요체 ('~해요', '~더라고요', '~거든요', '~했어요'). 반말·음슴체('~임', '~함', '~음', '~더라', '~거든')는 한 문장도 쓰지 말 것\n"
    "- 30대 남자 직장인이 차분하게 말하듯 담백하게. '~답니다', 물결(~), 느낌표 연발, 애교·과한 감탄, "
    "'감사합니다'·'좋은 하루 되세요' 같은 인사 멘트, 홍보·광고 톤 금지\n"
    "- 문장 끝이 '~요'로만 똑같이 이어지지 않게 '~거든요', '~더라고요', '~죠', '~습니다'를 자연스럽게 섞을 것\n"
    "- 아래 '이미 올린 글'이 반말로 쓰여 있어도 그건 예전 말투라서 따라 하지 말 것\n"
    # 2026-12-08 사용자: "정보형 글은 그냥 담백하게 줄 수 있는 거 아닌가? 가르치듯이 말고"
    "- 가르치는 말투 금지: 강의·훈계처럼 들리는 '꼭', '반드시', '알아두세요', '기억하세요', '주의하세요', "
    "'~하셔야 해요', '~하는 게 좋아요', '~해 보세요', '여러분', '초보라면' 같은 표현을 쓰지 말 것. "
    "아는 사람이 슬쩍 알려 주듯 사실과 숫자를 그대로 말하고, 필요하면 마지막에 '저는 ~해요' 한 줄만"
)

EXPERIENCE_RULE = (
    "- 1인칭 경험은 실제로 하는 방식(레버리지 ETF를 8개 계좌로 나눠 분할매수·분할매도, ETF 적립식 장기 계좌, "
    "출퇴근길에 시장 확인)과 참고 글에 1인칭으로 나온 내용만 쓸 것. 그 밖의 과거 매매 사건·손실·감정"
    "('계좌가 다 녹아 있었어요', '그때 멘탈이 나갔어요', '~를 기다렸어요')은 지어내지 말 것. "
    "시장 상황은 '그때 주식·채권이 같이 빠졌어요'처럼 사실로만 쓰고 내 경험으로 바꾸지 말 것\n"
    "- 지금 방식이 어떻게 생겼는지 같은 과거 사연('처음엔 계좌 두 개로 시작했는데 하나씩 늘렸어요')도 지어내지 말 것. "
    "지금 하는 방식과 그 이유만 쓸 것\n"
    "- 참고 글의 계산·통계 결과는 '계산해 보면 ~예요', '~라고 해요'처럼 쓰고, '~더라고요'로 내가 직접 겪은 것처럼 쓰지 말 것"
)

# 글 길이를 섞어서 매번 '훅 한 줄 + 3문장 + 질문' 같은 똑같은 모양이 되지 않게
POST_SHAPES = [
    ("짧게", "첫 줄 포함 1~2문장, 40~110자. 이유 한 문장이면 충분", 3),
    ("보통", "3~4문장, 120~230자", 4),
    ("길게", "5~7문장, 250~400자. 원리를 차근차근 풀어서", 3),
]
_rng = random.Random()  # 카드 렌더링이 전역 random 을 시드로 고정하므로 따로 씀


def pick_shape() -> tuple:
    name, rule, _ = _rng.choices(POST_SHAPES, weights=[w for *_, w in POST_SHAPES])[0]
    return name, rule


def ending_rule(ask: bool = False) -> str:
    # 2026-12-08 사용자와 함께: 답글을 받으려고 일부러 넣는 끝 질문은 모든 글에서 뺌.
    # 요즘 스레드는 소통 장치보다 자기고백·일기처럼 '그냥 내 얘기'가 읽힌다는 판단 — ask 인자는 호환용으로만 남김.
    return ("- 질문으로 끝내지 말 것 ('~하세요?', '어떠세요?', '~하시나요?', '여러분은요?' 같은 문장 금지). "
            "독자에게 답을 청하거나 생각을 묻는 문장도 본문 어디에도 넣지 말 것. "
            "마지막 문장은 핵심 사실 한 줄이나 내 방식 한 줄로 담백하게 끝내고, 교훈·다짐·당부로 마무리하지 말 것. "
            "직전 글들과 다른 방식으로 자연스럽게 끝낼 것. "
            "'저는 ~해요'로 끝낼 거면 위에 적힌 실제 방식(8개 계좌 분할매매, ETF 적립식)만 쓰고, 새 계획·습관을 지어내지 말 것")


# ── 첫 줄 틀 섞기 (2026-11-23 주간 점검) ─────────────────────────────
# 11/16~22 첫 줄이 '~라는 말, 절반만 맞아요'(4번)·'예전엔 ~줄 알았어요'(8번)·'A쪽이에요, 아니면 B쪽이에요?'(9번)로
# 굳음 — 프롬프트 예시 문장을 모델이 그대로 따라 씀. 같은 주 글당 조회 24→10.6.
# → 포맷마다 첫 줄 틀 여러 개 중 무작위 하나를 주고, 최근 24개 첫 줄을 보여 주고, 끝맺음이 2번 이상 겹치면 한 번 다시 씀.
FIRST_LINE_STYLES = {
    "opinion": ["'~라고들 하는데, 실제로는 반대예요'", "'~는 생각보다 위험해요'", "'~해도 괜찮다는 건 오해예요'",
                "'~는 맞는 말인데 순서가 틀렸어요'", "흔히 듣는 말을 따옴표로 그대로 인용한 한 줄(다음 줄에서 뒤집기)"],
    "confession": ["'예전엔 ~인 줄 알았어요'", "'~라고 생각했던 게 제일 큰 착각이었어요'",
                   "'처음 ~ 볼 때 제일 헷갈렸던 건 ~예요'", "'~를 알고 나서 ~ 보는 눈이 바뀌었어요'"],
    "number": ["숫자를 문장 맨 앞에('~원, ~하면 이만큼 차이 나요')", "'~하면 ~원이에요'", "숫자 두 개 비교('~는 ~, ~는 ~')"],
    "routine": ["'저는 ~할 때 ~만 봐요'", "'~는 일부러 안 해요'", "'제가 ~를 정해둔 이유가 있어요'", "'~할 때 제 규칙은 하나예요'"],
}
# 2026-12-28 주간 점검: 틀 5개를 돌려 쓰니 '제일 헷갈렸던 건'·'제일 큰 착각'·'생각보다 위험해요'가 한 주에 3~4번씩 나옴
# (이번 주 틀로 시작한 글 7.0 vs 틀 없는 글 11.9 — 그 전 2주는 13.3 vs 12.7로 차이 없었으니 노이즈일 수 있음, 주 이유는 반복 느낌). → 최근 7일에 안 나온 틀만 후보로 주고, 다 나왔으면 틀 없이 쓰게 함.
FIRST_LINE_MARKS = (
    r"라고들 하는데|실제로는 반대", r"생각보다 위험", r"오해예요", r"순서가 틀렸", r"^[\"“']",
    r"줄 알았", r"착각이", r"헷갈렸던", r"보는 눈이 바뀌",
    r"만 봐요", r"일부러 안", r"정해둔 이유", r"규칙은 하나", r"절반만 맞",
)
FIRST_LINE_QUOTE = FIRST_LINE_MARKS[4]  # 따옴표 인용 — 3주 평균 14대로 꾸준해서 2일만 쉬면 다시 씀
FIRST_LINE_WINDOW_DAYS = 7
FIRST_LINE_FREE = "정해진 틀 없이, 이 글에서 가장 구체적인 사실이나 숫자를 평범한 한 문장으로"
CONNECTIVE_START = ("그럼", "그래서", "그런데", "그러면", "그렇다면", "근데")


def first_line(text: str) -> str:
    return next((l.strip() for l in (text or "").strip().split("\n") if l.strip()), "")


def _tail(line: str) -> str:
    return re.sub(r"[\s.?!,…~\"'”’)]+$", "", line)[-5:]


def first_line_marks(line: str) -> set:
    return {m for m in FIRST_LINE_MARKS if re.search(m, line)}


def used_marks(recent_posts: list, days: int = FIRST_LINE_WINDOW_DAYS) -> set:
    """최근 며칠 첫 줄에 이미 나온 틀."""
    now = datetime.now(KST)
    used = set()
    for r in recent_posts:
        try:
            at = datetime.fromisoformat(r.get("at", ""))
        except Exception:
            continue
        age = now - (at if at.tzinfo else at.replace(tzinfo=KST))
        used |= {m for m in first_line_marks(first_line(r.get("text", "")))
                 if age <= timedelta(days=2 if m == FIRST_LINE_QUOTE else days)}
    return used


def pick_first_line_style(fmt: str, recent_posts: list) -> str:
    used = used_marks(recent_posts)

    def marks(style):  # 따옴표 인용 틀은 설명문이라 정규식에 안 걸려 따로 봄
        if "따옴표로" in style:
            return {FIRST_LINE_QUOTE}
        return first_line_marks(style.strip("'")) - {FIRST_LINE_QUOTE}
    fresh = [s for s in FIRST_LINE_STYLES[fmt] if not marks(s) & used]
    return _rng.choice(fresh + [FIRST_LINE_FREE])


def first_line_rule(fmt: str | None, recent_posts: list) -> str:
    firsts = [first_line(r.get("text", "")) for r in recent_posts[-24:]]
    listing = "\n".join(f"  · {f}" for f in firsts if f)
    rule = ""
    if fmt in FIRST_LINE_STYLES:
        rule = f"- 이번 첫 줄 틀: {pick_first_line_style(fmt, recent_posts)}. 포맷 설명의 예시보다 이 틀을 우선할 것\n"
    return rule + f"- 최근 3일 첫 줄들(아래)과 끝맺음 표현·문장 틀이 겹치면 안 됨:\n{listing}"


def worn_first_line(text: str, recent_posts: list) -> bool:
    line = first_line(text)
    if line.startswith(CONNECTIVE_START):
        return True
    if first_line_marks(line) & used_marks(recent_posts):  # 최근 7일에 나온 틀이면 다시 씀
        return True
    t = _tail(line)
    if len(t) < 4:
        return False
    return sum(1 for r in recent_posts[-24:] if _tail(first_line(r.get("text", ""))) == t) >= 2


# ── 소재 반복 막기 (2026-12-03 사용자와 함께) ─────────────────────
# 12/2 글당 조회 3.4(2주 최저). 레버리지 비판·나스닥 −35%·달걀 바구니가 며칠 간격으로 다시 나옴.
# → 최근 14일 글의 핵심 문장을 프롬프트에 넣고, 쓴 뒤 같은 소재·같은 핵심 숫자인지 한 번 판정해 겹치면 다시 씀.
TOPIC_WINDOW_DAYS = 14


def _gist(text: str) -> str:
    lines = [l.strip() for l in (text or "").split("\n") if l.strip() and not l.strip().startswith("#")]
    return " / ".join(lines[:2])[:140]


def recent_gists(recent_posts: list, days: int = TOPIC_WINDOW_DAYS) -> list:
    cutoff = datetime.now(KST) - timedelta(days=days)
    out = []
    for r in recent_posts:
        try:
            at = datetime.fromisoformat(r.get("at", ""))
        except Exception:
            continue
        if (at if at.tzinfo else at.replace(tzinfo=KST)) >= cutoff:
            out.append(_gist(r.get("text", "")))
    return [g for g in out if g]


def topic_block(recent_posts: list) -> str:
    gists = recent_gists(recent_posts)
    if not gists:
        return ""
    listing = "\n".join(f"  · {g}" for g in gists)
    return ("\n\n[최근 14일에 이미 다룬 소재 — 같은 소재·같은 주장·같은 핵심 숫자(예: −35%, 2배)를 다시 쓰지 말 것. "
            "원문에서 이 목록과 겹치지 않는 포인트를 고를 것]\n" + listing)


def repeated_topic(client, text: str, recent_posts: list) -> str | None:
    """새 글이 최근 14일 글과 사실상 같은 소재·주장이면 그 글의 핵심 문장을 돌려줌. 판정 실패면 None."""
    gists = recent_gists(recent_posts)
    if not gists:
        return None
    listing = "\n".join(f"{i}. {g}" for i, g in enumerate(gists, 1))
    q = (f"[최근 글 목록]\n{listing}\n\n[새 글]\n{text}\n\n"
         "새 글의 핵심 주장이나 소재가 목록의 어떤 글과 사실상 같은가? "
         "(같은 오해를 같은 이유로 반박, 같은 핵심 숫자·사례 재사용, 같은 비유면 같음. 넓은 주제(ETF, 연금)만 같은 건 다름) "
         "같으면 그 번호 하나만, 아니면 0 만 출력.")
    try:
        # 2026-12-21: max_tokens 1000 → 4000. haiku-5-5 도 생각 토큰을 써서 1000이면 답 전에 끊김(14번 중 3번 '판정 실패')
        m = re.search(r"\d+", claude_text(q, max_tokens=4000, client=client, model=JUDGE_MODEL))
        n = int(m.group()) if m else 0
    except Exception as e:
        print(f"소재 반복 판정 실패(그대로 진행): {e}")
        return None
    return gists[n - 1] if 1 <= n <= len(gists) else None


class TopicRepeat(Exception):
    """다시 써도 최근 글과 소재가 겹침 — 블로그 슬롯이면 다음 후보 글로 넘어감."""


def generate_fresh(client, prompt: str, recent_posts: list, check_topic: bool = True,
                   strict: bool = False) -> str:
    """생성 후 첫 줄이 최근 글과 같은 틀이면(또는 '그럼/그래서'로 시작하면) 한 번만 다시 씀.
    check_topic 이면 최근 14일 글과 소재가 겹칠 때도 한 번 다시 씀(재활용 글은 원글 소재를 일부러 쓰므로 끔)."""
    def once(p):
        return claude_text(p, max_tokens=8000, effort="low", client=client)
    if check_topic:
        prompt = prompt + topic_block(recent_posts)
    text = once(prompt)
    fix = []
    if worn_first_line(text, recent_posts):
        print(f"첫 줄 틀이 최근 글과 겹쳐 다시 씀: {first_line(text)}")
        fix.append(f"첫 줄을 '{first_line(text)}'처럼 쓰면 최근 글과 틀이 겹쳐. "
                   "첫 줄을 완전히 다른 틀로, '그럼/그래서'로 시작하지 말고 다시 써.")
    dup = repeated_topic(client, text, recent_posts) if check_topic else None
    if dup:
        print(f"최근 글과 소재가 겹쳐 다시 씀: {first_line(text)} ≈ {dup}")
        fix.append(f"방금 쓴 글은 최근 글 '{dup}' 과 소재·주장이 겹쳐. 이 소재와 그 숫자는 빼고, 다른 포인트로 다시 써.")
    if fix:
        text = once(prompt + "\n\n※ " + "\n※ ".join(fix))
        if dup and strict:
            again = repeated_topic(client, text, recent_posts)
            if again:
                raise TopicRepeat(f"다시 써도 소재가 겹침: {first_line(text)} ≈ {again}")
    return text


def drop_trailing_question(text: str) -> str:
    """질문 없이 끝내야 하는 글인데 마지막 줄이 질문이면 그 줄만 뺌 (해시태그 줄은 유지)."""
    lines = text.strip().split("\n")
    tags = []
    while lines and (not lines[-1].strip() or lines[-1].strip().startswith("#")):
        tags.insert(0, lines.pop())
    body = [l for l in lines if l.strip()]
    if len(body) >= 2 and body[-1].strip().endswith("?"):
        idx = max(i for i, l in enumerate(lines) if l.strip())
        lines = lines[:idx]
    out = "\n".join(lines).rstrip()
    tag_text = "\n".join(t for t in tags if t.strip())
    return f"{out}\n\n{tag_text}" if tag_text else out


# 스레드 전용 포맷 — 발행할 때마다 돌아가며 사용 (같은 틀의 글이 연달아 나가지 않게)
# 2026-12-08 사용자와 함께: question(질문형) 포맷 삭제 — 답글을 받으려고 일부러 묻는 글은 쓰지 않음.
# 여기서 지운 포맷은 growth_config format_order 에 다시 넣어도 걸러짐(FORMAT_ORDER).
POST_FORMATS = {
    "opinion": (
        "통념 뒤집기형",
        "첫 줄에 초보들이 흔히 믿는 말을 평서문으로 꺼내고 바로 뒤집기(예: '레버리지 ETF를 오래 들면 복리로 불어난다는 말, 실제로는 반대예요'). "
        "왜 반대인지 구조적인 이유·원문 사실로 쉽게(지어낸 경험담 말고 원리로). "
        "첫 줄 표현은 아래 '이번 첫 줄 틀'을 따르고 직전 글들과 겹치지 않게.",
    ),
    "confession": (
        "생각이 바뀐 것형",
        "내가 잘못 알고 있던 생각으로 시작(첫 줄 표현은 아래 '이번 첫 줄 틀'을 따를 것). 뭘 잘못 알았고 실제로는 어떤지. "
        "손해 본 금액·날짜·매매 사건 같은 구체적 에피소드는 지어내지 말고 '생각이 바뀐 것'만.",
    ),
    "number": (
        "숫자 하나형",
        "글에 실제로 나오는 숫자 하나를 첫 줄에 그대로(예: '3년 방치하면 800만원 차이예요'). 그 숫자가 어떻게 나오는지 "
        "사실로 한두 문장, 필요하면 내 방식 한 줄. 숫자는 절대 지어내지 말고 글에 없으면 의견형처럼 쓸 것.",
    ),
    "routine": (
        "내 방식형",
        "직장인인 내가 실제로 하는 방식 위주(8개 계좌 분할매매, 매달 같은 날 적립, 출퇴근길 시장 확인 중 글에 맞는 것). "
        "그 방식을 왜 쓰는지 이유와 함께. 실제로 안 하는 습관을 지어내지 말 것.",
    ),
}
FORMAT_ORDER = [f for f in _CFG.get("format_order", []) if f in POST_FORMATS] or \
    ["opinion", "number", "routine", "confession"]

# 투자 콘텐츠에서 나오면 안 되는 표현 (자본시장법·광고 리스크)
RISKY_FINANCE_WORDS = ("수익 보장", "원금 보장", "무조건 오", "무조건 수익", "100% 수익", "매수 추천", "사세요", "꼭 사", "리딩")


PERSONA = (
    "너는 'WhiteCoffee'야. 회사 다니면서 재테크하는 30대 남자 직장인이고, 출퇴근 광역버스에서 시장을 확인해. "
    "'주식농사'라는 이름으로 투자를 농사처럼 길게 봐. 단기로는 레버리지 ETF를 8개 계좌로 나눠 "
    "분할매수·분할매도하고, 장기로는 ETF 적립식 포트폴리오를 굴려. 스레드에는 공손한 해요체로 써."
)

# 블로그와 무관한 스레드 전용 소재 — 같은 사람이 같은 주제로 말하되, 링크·원문 없이 완결
STANDALONE_TOPICS = [
    ("분할매수", "하락장에서 한 번에 안 사고 나눠 사는 이유, 그때의 마음가짐"),
    ("직장인 루틴", "출근길·점심시간·퇴근 후 중 언제 시장을 보고 언제 안 보는지"),
    ("멘탈", "계좌가 파랗게 물든 날 내가 하는 일과 하지 않는 일"),
    ("레버리지", "레버리지 ETF를 오래 들고 가면 안 되는 이유에 대한 내 생각"),
    ("현금 비중", "늘 현금을 일부 남겨두는 이유"),
    ("매도", "사는 것보다 파는 게 어려운 이유, 나눠 파는 습관"),
    ("적립식", "매달 같은 날 기계적으로 사는 장기 계좌 이야기"),
    ("실수", "초보들이 흔히 하는 투자 실수 하나와, 그걸 피하려고 내가 정해둔 원칙"),
    ("직장인 vs 전업", "직장인이라서 오히려 유리한 투자 방식"),
    ("시장 소음", "뉴스·유튜브 전망을 얼마나 믿는지"),
    ("목표", "투자로 이루고 싶은 현실적인 목표와 숫자보다 중요한 것"),
    # 2026-11-09: '…라고? 반대임' 통념 뒤집기 글(레버리지 장기 보유)이 809 조회 → 초보가 흔히 믿는 말 소재 추가
    ("배당 오해", "배당 많이 주는 ETF가 무조건 좋은 거라는 생각"),
    ("물타기 오해", "떨어질 때 물타면 평단이 낮아져서 무조건 유리하다는 생각"),
    ("예금 오해", "예금은 손해 볼 일이 전혀 없다는 생각(물가·세금)"),
    ("분산 오해", "ETF 여러 개 사면 저절로 분산된다는 생각(겹치는 종목)"),
    ("수수료 오해", "보수 0.1% 차이는 신경 쓸 필요 없다는 생각(긴 기간 복리)"),
    ("환율 오해", "미국 ETF는 환율 상관없이 지수만 보면 된다는 생각"),
    ("적립 오해", "적립식은 시장이 오를 때만 의미 있다는 생각"),
    ("고점 오해", "지수가 신고가면 이제 늦었다는 생각"),
]


def pick_standalone_topic(recent_posts: list, skip: tuple = ()) -> tuple:
    used = [r.get("topic") for r in recent_posts if r.get("kind") == "standalone"]
    for topic in STANDALONE_TOPICS:
        if topic[0] in skip:
            continue
        if topic[0] not in used[-len(STANDALONE_TOPICS) + 1:]:
            return topic
    left = [t for t in STANDALONE_TOPICS if t[0] not in skip] or STANDALONE_TOPICS
    return left[len(used) % len(left)]


def should_post_standalone(recent_posts: list) -> bool:
    """최근 (N-1)개가 모두 블로그 기반이면 이번엔 스레드 전용 글."""
    tail = recent_posts[-(STANDALONE_EVERY_N - 1):]
    return len(tail) == STANDALONE_EVERY_N - 1 and all(r.get("kind") != "standalone" for r in tail)


def generate_standalone_post(recent_posts: list, fmt: str, topic: tuple, strict: bool = False) -> str:
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    fmt_name, fmt_rule = POST_FORMATS[fmt]
    shape_name, shape_rule = pick_shape()
    latest = "\n---\n".join(r["text"] for r in recent_posts[-6:])
    prompt = f"""{PERSONA}
오늘은 블로그 글 없이, 스레드에만 올리는 짧은 글을 써줘.

[주제] {topic[0]} — {topic[1]}

[이미 올린 글들 — 첫 문장·주장·표현이 겹치면 안 됨]
{latest}

[이번 포맷: {fmt_name}]
{fmt_rule}

[이번 길이: {shape_name}]
{shape_rule}

[작성 규칙]
{VOICE_RULES}
- 첫 줄은 30자 안팎 한 문장, 그 뒤 줄바꿈. 이 글의 핵심 사실·숫자·주장을 첫 줄에 바로 말할 것. '~일까요?', '~아닌가요?' 같은 질문형 첫 줄 금지. '~고민해봤는데', '~정리', '~비교' 같은 분석·설명형 시작 금지
- 같은 틀 반복 금지: 위에 이미 올린 글에 나온 문장 틀('~라고요? 반대예요', 'A vs B, 어느 쪽이세요?' 등)·소재(광역버스, 출근길/퇴근 후, 점심시간, 8개 계좌)는 이번 글에 쓰지 말 것. 첫 줄 시작 방식도 직전 글들과 다르게
{first_line_rule(fmt, recent_posts)}
{ending_rule()}
- 이모지는 0~1개, 해시태그는 맨 끝에 딱 1개 (#재테크 #주식 #직장인투자 #ETF 중)
- 구체적인 수익률·금액·날짜·종목 매매 결과는 지어내지 말 것 (생각·원칙·태도 위주)
{EXPERIENCE_RULE}
- 특정 종목을 사라/팔라고 권하거나 수익을 장담하는 표현 금지
- 숫자 하나형 포맷이면 실제 데이터 대신 '8개 계좌', '매달 같은 날'처럼 내 방식에 이미 있는 숫자만 사용

[절대 금지]
- URL, "링크", "프로필", "댓글", "블로그" 같은 단어

본문만 출력해. 다른 말 없이."""
    text = remove_risky_sentences(remove_link_mentions(generate_fresh(client, prompt, recent_posts, strict=strict)))
    return drop_trailing_question(text)[:490]


def pick_format(recent_posts: list) -> str:
    """최근에 쓴 포맷과 겹치지 않게 다음 포맷을 순서대로 고름.
    format_order 에 같은 포맷이 여러 번 들어 있어도(잘 되는 포맷 비중 늘리기) 순서가 끊기지 않게,
    최근 포맷 흐름과 가장 길게 맞는 위치를 찾아 그다음 것을 고른다."""
    if not recent_posts:
        return FORMAT_ORDER[0]
    n = len(FORMAT_ORDER)
    fmts = [r.get("format") for r in recent_posts]
    best, best_score = None, 0
    for p in range(n):
        score = 0
        for k in range(min(n, len(fmts))):
            if FORMAT_ORDER[(p - k) % n] == fmts[-1 - k]:
                score += 1
            else:
                break
        if score > best_score:
            best, best_score = p, score
    if best is None:
        return FORMAT_ORDER[len(recent_posts) % n]
    nxt = FORMAT_ORDER[(best + 1) % n]
    if nxt == fmts[-1]:  # 같은 포맷 연속 방지
        nxt = FORMAT_ORDER[(best + 2) % n]
    return nxt


def generate_threads_post(post: dict, recent_posts: list, fmt: str, strict: bool = False) -> str:
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    fmt_name, fmt_rule = POST_FORMATS[fmt]
    shape_name, shape_rule = pick_shape()

    # 같은 원문으로 예전에 쓴 글 + 최근 발행문 → 같은 각도·같은 첫 문장 반복 금지
    same_link = [r["text"] for r in recent_posts if r.get("link") == post["link"]][-3:]
    latest = [r["text"] for r in recent_posts[-5:] if r.get("link") != post["link"]]
    avoid_block = ""
    if same_link or latest:
        avoid_lines = "\n---\n".join(same_link + latest)
        avoid_block = f"""
[이미 올린 글들 — 이 글들과 첫 문장·주장·표현이 겹치면 안 됨]
{avoid_lines}
"""
        if same_link:
            avoid_block += "\n※ 위 글 중 일부는 같은 원문으로 쓴 거야. 이번엔 원문에서 '다른 포인트' 하나를 골라서 써.\n"

    prompt = f"""{PERSONA}
스레드(Threads)에 직접 쓰는 짧은 글을 써줘.
블로그 요약문이 아니라, 아래 글을 바탕으로 스레드에서 자기 생각을 툭 던지는 느낌이어야 해.
이 글만 읽어도 완결돼야 하고, 다른 곳으로 이동하라는 느낌이 조금도 없어야 해.

[참고할 내 블로그 글]
제목: {post['title']}
내용: {post['summary']}
{avoid_block}
[이번 포맷: {fmt_name}]
{fmt_rule}

[이번 길이: {shape_name}]
{shape_rule}

[작성 규칙]
- 원문 내용을 요약하지 말고, 그중 핵심 포인트 '딱 하나'만 골라서 쓸 것
{VOICE_RULES}
- 첫 줄은 30자 안팎 한 문장, 그 뒤 줄바꿈. 이 글의 핵심 사실·숫자·주장을 첫 줄에 바로 말할 것. '~일까요?', '~아닌가요?' 같은 질문형 첫 줄 금지. '~고민해봤는데', '~정리', '~비교' 같은 분석·설명형 시작 금지
- 같은 틀 반복 금지: 위에 이미 올린 글에 나온 문장 틀('~라고요? 반대예요', 'A vs B, 어느 쪽이세요?' 등)·소재(광역버스, 출근길/퇴근 후, 점심시간, 8개 계좌)는 이번 글에 쓰지 말 것. 첫 줄 시작 방식도 직전 글들과 다르게
{first_line_rule(fmt, recent_posts)}
{ending_rule()}
- 이모지는 0~1개
- 해시태그는 맨 끝에 딱 1개만 (#재테크 #주식 #직장인투자 #ETF 중 글에 맞는 것)
- 원문에 없는 숫자·사실은 지어내지 말 것
{EXPERIENCE_RULE}
- 특정 종목을 사라/팔라고 권하거나 수익을 장담하는 표현 금지

[절대 금지]
- URL, "링크", "프로필", "댓글", "블로그" 같은 단어
- "정리해봤어요", "올려뒀어요", "확인해보세요", "궁금하면" 같은 유도 문구

본문만 출력해. 다른 말 없이."""

    text = remove_risky_sentences(remove_link_mentions(generate_fresh(client, prompt, recent_posts, strict=strict)))
    text = drop_trailing_question(text)
    if len(text) > 490:
        text = text[:490]
    return text


def _is_risky(sentence: str) -> bool:
    """해요체에선 '몇 번에 나눠서 사세요?'처럼 '사세요'가 질문으로도 쓰임 → 물음표로 끝나는 질문의 '사세요'는 권유가 아님."""
    s = sentence.strip()
    for w in RISKY_FINANCE_WORDS:
        if w not in s:
            continue
        if w == "사세요" and s.endswith("?") and "꼭 사" not in s:
            continue
        return True
    return False


def remove_risky_sentences(text: str) -> str:
    """수익 장담·매수 권유 같은 문장이 섞이면 그 문장만 제거."""
    out = []
    for line in text.split("\n"):
        sentences = re.split(r"(?<=[.!?~])\s+", line)
        kept = [s for s in sentences if not _is_risky(s)]
        if len(kept) != len(sentences):
            print(f"투자 권유성 문장 제거: {[s for s in sentences if s not in kept]}")
        out.append(" ".join(kept))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


# 본문에 남으면 광고처럼 보이거나 사실과 달라지는 표현 (링크는 댓글로 따로 달림)
LINK_MENTION_WORDS = ("프로필", "링크", "댓글", "블로그", "http", "올려뒀", "올려놨", "올려놓", "정리해뒀", "정리해 뒀")


def remove_link_mentions(text: str) -> str:
    """프롬프트로 막았는데도 링크 유도 문장이 섞여 나오면 그 문장만 제거. 해시태그 줄은 건드리지 않음."""
    cleaned_lines = []
    for line in text.split("\n"):
        if line.strip().startswith("#"):
            cleaned_lines.append(line)
            continue
        sentences = re.split(r"(?<=[.!?~])\s+", line)
        kept = [s for s in sentences if not any(w in s for w in LINK_MENTION_WORDS)]
        if len(kept) != len(sentences):
            print(f"링크 유도 문장 제거: {[s for s in sentences if s not in kept]}")
        cleaned_lines.append(" ".join(kept))
    # 문장 제거로 생긴 빈 줄이 3줄 이상 연달아 생기지 않게 정리
    return re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned_lines)).strip()


def generate_card_hook(post: dict) -> str:
    """카드 이미지에 크게 들어갈 한 줄 후킹 문구 생성 (이모지 포함, 짧고 임팩트 있게)."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    prompt = f"""아래 블로그 글을 SNS 카드 이미지에 큼직하게 넣을 한 줄 후킹 문구로 요약해줘.

글 제목: {post['title']}
내용 요약: {post['summary']}

조건:
- 반드시 한 문장, 25자 이내 (띄어쓰기 포함)
- 이모지 포함, 해시태그, 따옴표 없이 텍스트만
- 궁금증이나 공감을 유발하는 임팩트 있는 문구
- 반말·음슴체('~임', '~함', '~했음') 금지. 명사형으로 끝내거나 공손한 해요체로
- 광고 카피처럼 과장하지 말 것

문구만 출력해줘. 다른 말 없이."""

    hook = claude_text(prompt, max_tokens=3000, effort="low", client=client).strip('"').strip("'")
    if len(hook) > 40:
        hook = hook[:40]
    return hook


CONTENT_TYPES = ("bar", "line", "donut", "stat", "table", "process")


def _esc(value, max_len: int) -> str:
    """LLM이 준 문자열을 길이 제한 후 HTML 이스케이프 (<, & 등으로 카드 레이아웃이 깨지는 것 방지)."""
    return html.escape(str(value).strip()[:max_len])


def extract_visual_content(post: dict, threads_text: str = "") -> dict | None:
    """글 내용에 가장 잘 맞는 카드 형태를 자동으로 골라 데이터를 추출.

    후보 형태 (content_type):
    - "bar":     서로 다른 대상 간의 수치 비교 (지역/상품/연도 등, 2개 이상)
    - "line":    시간 흐름에 따른 추이 (최소 3개 시점)
    - "donut":   전체 대비 구성비/배분 (합쳐서 의미 있는 비율)
    - "stat":    비교 데이터는 없지만 임팩트 있는 숫자 하나가 핵심인 글 ("이것 하나만 기억해" 류)
    - "table":   두 대상을 여러 항목에 걸쳐 비교하는 글 (A vs B, Before/After)
    - "process": 단계/순서가 있는 글 (절차, 체크리스트, 확인 방법 등)

    데이터도 표도 순서도 아무것도 못 만들 만큼 내용이 빈약하면 None 반환
    (이 경우 호출부에서 기존 후킹 문구 카드로 폴백).

    반환 형식은 content_type에 따라 다름 — 아래 각 렌더 함수의 docstring 참고.
    """
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    body_block = ""
    if threads_text:
        # 2026-12-08: 카드가 스레드 본문과 따로 노는 일(본문은 포인트 하나인데 카드는 글 전체) 막기
        body_block = f"""
이 카드와 함께 올라갈 스레드 본문:
{threads_text}

※ 카드는 이 스레드 본문이 말하는 내용을 그림으로 보여 줘야 해. 본문에 나오지 않는 숫자·항목·단계는 넣지 마.
※ 본문 글만으로 충분히 전달되면(숫자 한두 개, 한 줄 요약) 카드는 필요 없으니 "none".
"""
    prompt = f"""아래 블로그 글을 SNS 카드 이미지로 만들려고 해. 글 내용에 가장 잘 맞는 형태를 하나만 골라서
데이터를 뽑아줘.

글 제목: {post['title']}
내용 요약: {post['summary']}
{body_block}
선택 가능한 content_type과 형식:

1. "bar" — 서로 다른 대상 간 수치 비교 (2~6개)
   {{"content_type": "bar", "hook": "...", "labels": ["...", "..."], "values": [0, 0], "unit": "...", "is_approx": false}}

2. "line" — 시간 흐름에 따른 추이 (최소 3개 시점)
   {{"content_type": "line", "hook": "...", "labels": ["...", "..."], "values": [0, 0, 0], "unit": "...", "is_approx": false}}

3. "donut" — 전체 대비 구성비/배분 (합쳐서 의미 있는 비율, 2~4개)
   {{"content_type": "donut", "hook": "...", "labels": ["...", "..."], "values": [0, 0], "unit": "...", "is_approx": false}}

4. "stat" — 비교 데이터는 없지만 임팩트 있는 숫자/사실 하나가 핵심인 글
   {{"content_type": "stat", "hook": "...", "stat_value": "800만원", "stat_label": "3년 방치하면 나는 차이", "stat_icon": "💰"}}

5. "table" — 두 대상을 여러 항목으로 비교하는 글 (2~5개 행, 2개 열)
   {{"content_type": "table", "hook": "...", "table_columns": ["A안", "B안"],
     "table_rows": [{{"label": "수수료", "values": ["0.03%", "0.15%"]}}, ...]}}

6. "process" — 단계/순서/절차가 있는 글 (3~5단계)
   {{"content_type": "process", "hook": "...", "process_steps": [{{"emoji": "🔍", "title": "...", "desc": "..."}}, ...]}}

데이터/근거가 전혀 없으면:
   {{"content_type": "none"}}

규칙:
- 글에 실제로 언급된 내용만 사용해. 숫자든 절차든 지어내지 마.
- "절반을 넘긴", "두 배 가까이" 같은 정성적 비교 표현은 맥락을 벗어나지 않는 선에서 근사치로 변환 가능
  (bar/line/donut에서 이 경우 is_approx를 true로). stat/table/process는 텍스트 그대로 요약하면 되므로
  is_approx가 필요 없음.
- 후보가 여러 개 가능하면 가장 읽는 사람이 이해하기 쉽고 글의 핵심을 잘 담는 것 하나만 선택해.
- hook은 카드 제목 역할, 25자 이내, 이모지 1개 포함. 반말·음슴체('~임', '~함') 말고 명사형이나 해요체로.
- stat_value는 "800만원", "3배", "1위"처럼 단위까지 포함한 문자열로.
- table_rows는 2~5개, table_columns는 정확히 2개.
- process_steps는 3~5개, 각 title은 10자 이내, desc는 20자 이내, emoji는 단계 내용에 맞는 것 1개.
- 막대(bar)는 비교 대상이 3개 이상일 때만. 숫자 두 개 비교(A 7% vs B 2.96%)는 bar 로 만들지 말고
  "stat"(더 센 숫자 하나)이나 "table"로. donut 은 실제 구성비 3~4조각이고 합이 100% 일 때만
  ('A 40% + 나머지 60%' 같은 두 조각 금지). 의미 있는 그림이 안 나오면 "none".
- 형태 선택 우선순위: 방법/확인법/절차 글이면 process, 두 대상 비교면 table, 대표 숫자 하나면 stat,
  비교 가능한 수치 세트가 있으면 bar/line/donut. 글의 핵심 메시지를 가장 잘 보여주는 것을 골라.

아래 JSON 형식으로만 답해. 다른 설명 없이 JSON만 출력."""

    try:
        raw = claude_text(prompt, max_tokens=6000, effort="low", client=client)
        # 코드블록으로 감싸져 오는 경우 방어
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.strip()
        data = json.loads(raw)

        content_type = data.get("content_type")
        if content_type not in CONTENT_TYPES:
            return None

        hook = _esc(data.get("hook", ""), 40)

        if content_type in ("bar", "line", "donut"):
            labels = data.get("labels") or []
            values = data.get("values") or []
            if len(labels) < 2 or len(labels) != len(values):
                return None
            # 2026-12-03 사용자: 막대 2개짜리 무의미한 그래프가 많음 → 막대·추이는 3개 이상, 도넛은 3조각 이상·합 100% 근처
            if len(values) < 3:
                print(f"{content_type} 값이 {len(values)}개뿐 — 그래프 안 씀")
                return None
            if content_type == "donut" and "%" in str(data.get("unit", "")) \
                    and not 95 <= sum(float(v) for v in values) <= 105:
                print(f"도넛 합이 {sum(float(v) for v in values)}% — 그래프 안 씀")
                return None
            return {
                "content_type": content_type,
                "hook": hook,
                "labels": [_esc(l, 14) for l in labels],
                "values": [float(v) for v in values],
                "unit": _esc(data.get("unit", ""), 6),
                "is_approx": bool(data.get("is_approx", False)),
            }

        if content_type == "stat":
            stat_value = str(data.get("stat_value", "")).strip()
            stat_label = str(data.get("stat_label", "")).strip()
            if not stat_value or not stat_label:
                return None
            return {
                "content_type": "stat",
                "hook": hook,
                "stat_value": _esc(stat_value, 16),
                "stat_label": _esc(stat_label, 30),
                "stat_icon": _esc(data.get("stat_icon", "📌"), 8) or "📌",
            }

        if content_type == "table":
            columns = data.get("table_columns") or []
            rows = data.get("table_rows") or []
            if len(columns) != 2 or not (2 <= len(rows) <= 5):
                return None
            clean_rows = []
            for r in rows:
                vals = r.get("values") or []
                if len(vals) != 2:
                    return None
                clean_rows.append({"label": _esc(r.get("label", ""), 14), "values": [_esc(v, 14) for v in vals]})
            return {
                "content_type": "table",
                "hook": hook,
                "table_columns": [_esc(c, 10) for c in columns],
                "table_rows": clean_rows,
            }

        if content_type == "process":
            steps = data.get("process_steps") or []
            if not (3 <= len(steps) <= 5):
                return None
            clean_steps = [
                {
                    "emoji": _esc(s.get("emoji", ""), 8),
                    "title": _esc(s.get("title", ""), 12),
                    "desc": _esc(s.get("desc", ""), 24),
                }
                for s in steps
            ]
            return {
                "content_type": "process",
                "hook": hook,
                "process_steps": clean_steps,
            }

        return None
    except Exception as e:
        print(f"시각 콘텐츠 추출 실패(폴백 예정): {e}")
        return None


# ── 차트 렌더링 (SVG) ────────────────────────────────

NEG_BLUE = "#4f86e8"        # 음수(하락) 막대 — 국내 관례대로 파란 계열
NEG_BLUE_LIGHT = "#9cc2ff"


def _render_bar_chart_svg(labels: list, values: list, unit: str,
                           w: int = 920, h: int = 460, x0: int = 0, y0: int = 0) -> str:
    """막대 차트. 음수 값은 0 기준선 아래로 내려 그린다(수익률 비교처럼 +/-가 섞인 데이터 대응)."""
    n = len(values)
    pos_max = max(max(values), 0)
    neg_min = min(min(values), 0)
    has_neg = neg_min < 0

    label_area = 90                      # 하단 항목명 영역
    top_pad = 64 if pos_max > 0 else 16  # 양수 막대 위 값 라벨 자리
    bot_pad = 56 if has_neg else 0       # 음수 막대 아래 값 라벨 자리
    avail = h - label_area - top_pad - bot_pad
    scale = avail / ((pos_max - neg_min) or 1)
    zero_y = y0 + top_pad + pos_max * scale

    # 강조 막대: 절댓값이 가장 큰 막대 (음수가 핵심인 카드에서도 손실이 강조되도록)
    hl_idx = max(range(n), key=lambda i: abs(values[i]))
    gap = 28
    bar_w = (w - gap * (n - 1)) / n

    defs = []
    bars = []
    for i, (label, v) in enumerate(zip(labels, values)):
        bar_h = max(abs(v) * scale, 4)
        x = x0 + i * (bar_w + gap)
        is_neg = v < 0
        y = zero_y if is_neg else zero_y - bar_h
        is_hl = i == hl_idx
        gid = f"barGrad{i}"

        if is_neg:
            # 0선에서 멀어질수록 진해지도록 위→아래 방향
            top_c, bot_c = (NEG_BLUE_LIGHT, NEG_BLUE) if is_hl else ("rgba(156,194,255,0.30)", "rgba(156,194,255,0.14)")
            glow_c, value_fill_hl = NEG_BLUE, NEG_BLUE_LIGHT
        else:
            top_c, bot_c = (BRAND_GOLD_LIGHT, BRAND_GOLD) if is_hl else ("rgba(255,255,255,0.28)", "rgba(255,255,255,0.12)")
            glow_c, value_fill_hl = BRAND_GOLD, BRAND_GOLD_LIGHT

        defs.append(f'''
            <linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="{top_c}"/>
                <stop offset="100%" stop-color="{bot_c}"/>
            </linearGradient>
        ''')
        if is_hl:
            glow = f'<rect x="{x-10:.1f}" y="{y-10:.1f}" width="{bar_w+20:.1f}" height="{bar_h+20:.1f}" rx="16" fill="{glow_c}" opacity="0.35" filter="blur(20px)"/>'
            value_fill, value_size = value_fill_hl, 44
        else:
            glow = ""
            value_fill = "rgba(156,194,255,0.85)" if is_neg else "rgba(255,255,255,0.75)"
            value_size = 36

        # 값 라벨: 양수는 막대 위, 음수는 막대 아래. +/-가 섞이면 양수에 + 표시
        value_text = f"+{v:g}" if (has_neg and v > 0) else f"{v:g}"
        value_y = y + bar_h + value_size + 8 if is_neg else y - 20

        bars.append(f'''
            {glow}
            <rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" rx="12" fill="url(#{gid})"/>
            <text x="{x + bar_w/2:.1f}" y="{value_y:.1f}" text-anchor="middle"
                  font-family="{FONT}" font-size="{value_size}" font-weight="800" fill="{value_fill}">{value_text}{unit}</text>
            <text x="{x + bar_w/2:.1f}" y="{y0 + h - 44}" text-anchor="middle"
                  font-family="{FONT}" font-size="27" font-weight="600" fill="rgba(255,255,255,0.6)">{label}</text>
        ''')

    baseline = f'<line x1="{x0}" y1="{zero_y:.1f}" x2="{x0+w}" y2="{zero_y:.1f}" stroke="rgba(255,255,255,0.18)" stroke-width="2"/>'
    return f"<defs>{''.join(defs)}</defs>" + baseline + "".join(bars)


def _render_line_chart_svg(labels: list, values: list, unit: str,
                            w: int = 920, h: int = 460, x0: int = 0, y0: int = 0) -> str:
    n = len(values)
    max_v = max(values)
    min_v = min(values)
    span = (max_v - min_v) or 1
    plot_h = h - 90
    pad = 0.15 * span
    lo, hi = min_v - pad, max_v + pad

    def px(i):
        return x0 + (i / (n - 1)) * w if n > 1 else x0 + w / 2

    def py(v):
        return y0 + plot_h - ((v - lo) / (hi - lo)) * plot_h

    pts = [(px(i), py(v)) for i, v in enumerate(values)]
    path_d = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    area_d = path_d + f" L {pts[-1][0]:.1f} {y0+plot_h} L {pts[0][0]:.1f} {y0+plot_h} Z"

    dots = []
    labels_svg = []
    for i, ((x, y), label, v) in enumerate(zip(pts, labels, values)):
        is_last = i == n - 1
        r = 13 if is_last else 7
        fill = BRAND_GOLD_LIGHT if is_last else "rgba(255,255,255,0.85)"
        if is_last:
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="26" fill="{BRAND_GOLD}" opacity="0.4" filter="blur(12px)"/>')
        dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill}"/>')
        if is_last:
            dots.append(
                f'<text x="{x:.1f}" y="{y-30:.1f}" text-anchor="end" '
                f'font-family="{FONT}" font-size="46" font-weight="800" fill="{BRAND_GOLD_LIGHT}">{v:g}{unit}</text>'
            )
        labels_svg.append(
            f'<text x="{x:.1f}" y="{y0+plot_h+44}" text-anchor="middle" '
            f'font-family="{FONT}" font-size="24" font-weight="500" fill="rgba(255,255,255,0.6)">{label}</text>'
        )

    baseline = f'<line x1="{x0}" y1="{y0+plot_h}" x2="{x0+w}" y2="{y0+plot_h}" stroke="rgba(255,255,255,0.18)" stroke-width="2"/>'

    return f'''
        <defs>
            <linearGradient id="areaFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="{BRAND_GOLD}" stop-opacity="0.55"/>
                <stop offset="55%" stop-color="{BRAND_GOLD}" stop-opacity="0.12"/>
                <stop offset="100%" stop-color="{BRAND_GOLD}" stop-opacity="0"/>
            </linearGradient>
            <linearGradient id="lineStroke" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stop-color="{BRAND_GOLD_DIM}"/>
                <stop offset="100%" stop-color="{BRAND_GOLD_LIGHT}"/>
            </linearGradient>
        </defs>
        <path d="{area_d}" fill="url(#areaFill)"/>
        <path d="{path_d}" fill="none" stroke="url(#lineStroke)" stroke-width="7" stroke-linejoin="round" stroke-linecap="round"
              filter="drop-shadow(0 0 14px rgba(201,168,75,0.55))"/>
        {"".join(dots)}
        {baseline}
        {"".join(labels_svg)}
    '''


def _render_donut_chart_svg(labels: list, values: list, unit: str,
                             cx: int = 230, cy: int = 250, r: int = 180) -> str:
    # 2026-12-03: 범례 줄 간격(56px)이 두 줄 글자보다 좁아 겹치고 오른쪽 끝을 넘었음 → 도넛을 왼쪽으로, 줄 간격 92px
    total = sum(values) or 1
    colors = [BRAND_GOLD, "rgba(255,255,255,0.55)", BRAND_GOLD_DIM, "rgba(255,255,255,0.28)"]

    segs = []
    glow = f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{BRAND_GOLD}" stroke-width="74" opacity="0.25" filter="blur(18px)"/>'
    start_angle = -90
    stroke_w = 64
    circumference = 2 * 3.14159265 * r

    labels_svg = []
    for i, (label, v) in enumerate(zip(labels[:4], values[:4])):
        frac = v / total
        seg_len = frac * circumference
        gap_len = circumference - seg_len
        rotate = start_angle
        seg_gap = max(circumference * 0.006, 3)
        segs.append(f'''
            <circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{colors[i % len(colors)]}"
                    stroke-width="{stroke_w}" stroke-dasharray="{seg_len - seg_gap:.1f} {gap_len + seg_gap:.1f}"
                    transform="rotate({rotate} {cx} {cy})" stroke-linecap="round"/>
        ''')
        start_angle += frac * 360
        n = min(len(labels), 4)
        ly = cy - (n - 1) * 46 + i * 92
        lx = cx + r + 70
        labels_svg.append(f'''
            <rect x="{lx}" y="{ly-24}" width="26" height="26" rx="6" fill="{colors[i % len(colors)]}"/>
            <text x="{lx+40}" y="{ly-3}" font-family="{FONT}" font-size="30" font-weight="700" fill="#ffffff">{label}</text>
            <text x="{lx+40}" y="{ly+28}" font-family="{FONT}" font-size="26" font-weight="500" fill="rgba(255,255,255,0.6)">{v:g}{unit}</text>
        ''')

    center_label = f'''
        <text x="{cx}" y="{cy+4}" text-anchor="middle" font-family="{FONT}" font-size="52" font-weight="800" fill="#ffffff">{max(values[:4]):g}{unit}</text>
        <text x="{cx}" y="{cy+44}" text-anchor="middle" font-family="{FONT}" font-size="24" font-weight="600" fill="rgba(255,255,255,0.6)">{labels[values[:4].index(max(values[:4]))][:8]}</text>
    '''

    return glow + "".join(segs) + center_label + "".join(labels_svg)


def _screenshot(html: str, out_path: Path):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1080})
        page.set_content(html)
        page.screenshot(path=str(out_path))
        browser.close()


def _card_shell(hook: str, category: str, middle_html: str, extra_style: str = "",
                 approx_note: bool = False) -> str:
    """모든 인포그래픽 카드가 공유하는 배경/헤더/푸터 틀. middle_html만 형태별로 달라짐."""
    return f"""
    <html>
    <head>
    <style>
        body {{ margin: 0; }}
        .card {{
            position: relative;
            width: 1080px;
            height: 1080px;
            background:
                radial-gradient(ellipse 900px 600px at 50% 68%, rgba(201,168,75,0.16) 0%, rgba(201,168,75,0) 65%),
                radial-gradient(ellipse 700px 500px at 90% 5%, rgba(255,255,255,0.06) 0%, rgba(255,255,255,0) 60%),
                linear-gradient(160deg, #2c4270 0%, {BRAND_NAVY} 45%, {BRAND_NAVY_DEEP} 100%);
            overflow: hidden;
            box-sizing: border-box;
            font-family: {FONT};
        }}
        .content {{
            position: relative;
            height: 100%;
            display: flex;
            flex-direction: column;
            padding: 64px 80px 56px;
            box-sizing: border-box;
        }}
        .eyebrow {{
            display: flex;
            align-items: center;
            gap: 14px;
            color: {BRAND_GOLD};
            font-size: 28px;
            font-weight: 700;
            letter-spacing: 0.5px;
        }}
        .eyebrow .dot {{ width: 9px; height: 9px; border-radius: 50%; background: {BRAND_GOLD}; }}
        .hook {{
            color: #ffffff;
            font-size: 54px;
            font-weight: 800;
            line-height: 1.32;
            word-break: keep-all;
            letter-spacing: -1px;
            margin-top: 22px;
            max-width: 920px;
        }}
        .mid-wrap {{
            flex: 1;
            display: flex;
            align-items: center;
            justify-content: center;
            margin-top: 20px;
        }}
        .footer {{
            display: flex;
            align-items: center;
            justify-content: space-between;
        }}
        .badge {{
            background: {BRAND_GOLD};
            color: {BRAND_NAVY_DEEP};
            font-size: 26px;
            font-weight: 700;
            padding: 12px 28px;
            border-radius: 999px;
        }}
        .wordmark {{ color: rgba(255,255,255,0.5); font-size: 24px; font-weight: 500; }}
        .approx-note {{ color: rgba(255,255,255,0.4); font-size: 20px; font-weight: 500; margin-top: 6px; }}
        {extra_style}
    </style>
    </head>
    <body>
        <div class="card">
            <div class="content">
                <div class="eyebrow"><span class="dot"></span>WhiteCoffee · 주식농사</div>
                <div class="hook">{hook}</div>
                <div class="mid-wrap">
                    {middle_html}
                </div>
                <div class="footer">
                    <div>
                        <div class="badge">{category}</div>
                        {'<div class="approx-note">* 본문 내용을 바탕으로 한 추정치</div>' if approx_note else ''}
                    </div>
                    <div class="wordmark">{ACCOUNT_HANDLE}</div>
                </div>
            </div>
        </div>
    </body>
    </html>
    """


def render_data_card(hook: str, category: str, chart: dict, out_path: Path):
    """막대/라인/도넛 차트 카드. chart: extract_visual_content가 content_type in (bar,line,donut)일 때 반환한 dict."""
    content_type = chart["content_type"]
    labels, values, unit = chart["labels"], chart["values"], chart["unit"]

    if content_type == "bar":
        chart_svg = _render_bar_chart_svg(labels, values, unit)
        chart_viewbox, chart_h_css = "0 0 920 460", 460
    elif content_type == "line":
        chart_svg = _render_line_chart_svg(labels, values, unit)
        chart_viewbox, chart_h_css = "0 0 920 460", 460
    else:
        chart_svg = _render_donut_chart_svg(labels, values, unit)
        chart_viewbox, chart_h_css = "0 0 920 500", 500

    middle_html = f'''
        <svg width="920" height="{chart_h_css}" viewBox="{chart_viewbox}" xmlns="http://www.w3.org/2000/svg" style="overflow:visible">
            {chart_svg}
        </svg>
    '''
    html = _card_shell(hook, category, middle_html, approx_note=chart.get("is_approx", False))
    _screenshot(html, out_path)


def render_stat_card(hook: str, category: str, stat: dict, out_path: Path):
    """핵심 지표 강조형 카드. stat: {"stat_value", "stat_label", "stat_icon"}."""
    extra_style = f"""
        .stat-box {{ display: flex; flex-direction: column; align-items: center; text-align: center; gap: 20px; }}
        .stat-icon {{ font-size: 160px; line-height: 1; filter: drop-shadow(0 0 40px rgba(201,168,75,0.45)); }}
        .stat-value {{
            font-size: 140px; font-weight: 800; color: {BRAND_GOLD_LIGHT};
            text-shadow: 0 0 50px rgba(201,168,75,0.5); letter-spacing: -2px; line-height: 1;
        }}
        .stat-label {{ font-size: 34px; font-weight: 600; color: rgba(255,255,255,0.75); max-width: 760px; word-break: keep-all; }}
    """
    middle_html = f'''
        <div class="stat-box">
            <div class="stat-icon">{stat["stat_icon"]}</div>
            <div class="stat-value">{stat["stat_value"]}</div>
            <div class="stat-label">{stat["stat_label"]}</div>
        </div>
    '''
    html = _card_shell(hook, category, middle_html, extra_style=extra_style)
    _screenshot(html, out_path)


def render_table_card(hook: str, category: str, table: dict, out_path: Path):
    """비교표 카드. table: {"table_columns": [2개], "table_rows": [{"label","values":[2개]}, ...]}."""
    cols = table["table_columns"]
    rows = table["table_rows"]

    extra_style = f"""
        .cmp-table {{ width: 900px; border-collapse: separate; border-spacing: 0 14px; }}
        .cmp-table th {{
            font-size: 28px; font-weight: 700; color: {BRAND_NAVY_DEEP}; text-align: center;
            background: {BRAND_GOLD}; padding: 18px 0; border-radius: 12px;
        }}
        .cmp-table th:first-child {{ background: transparent; }}
        .cmp-table td {{
            font-size: 30px; font-weight: 600; color: #ffffff; text-align: center;
            background: rgba(255,255,255,0.08); padding: 22px 12px;
        }}
        .cmp-table td:first-child {{
            text-align: left; padding-left: 28px; color: rgba(255,255,255,0.6); font-weight: 500; font-size: 26px;
            background: transparent;
        }}
        .cmp-table tr td:nth-child(2) {{ border-radius: 12px 0 0 12px; }}
        .cmp-table tr td:last-child {{ border-radius: 0 12px 12px 0; }}
    """
    header = f"<th></th><th>{cols[0]}</th><th>{cols[1]}</th>"
    body_rows = "".join(
        f'<tr><td>{r["label"]}</td><td>{r["values"][0]}</td><td>{r["values"][1]}</td></tr>'
        for r in rows
    )
    middle_html = f'''
        <table class="cmp-table">
            <thead><tr>{header}</tr></thead>
            <tbody>{body_rows}</tbody>
        </table>
    '''
    html = _card_shell(hook, category, middle_html, extra_style=extra_style)
    _screenshot(html, out_path)


def render_process_card(hook: str, category: str, process: dict, out_path: Path):
    """순서도/체크리스트 카드. process: {"process_steps": [{"title","desc"}, ...]} (3~5단계)."""
    steps = process["process_steps"]

    extra_style = f"""
        .steps {{ display: flex; flex-direction: column; gap: 0; width: 880px; }}
        .step {{ display: flex; align-items: flex-start; gap: 28px; position: relative; padding-bottom: 44px; }}
        .step:last-child {{ padding-bottom: 0; }}
        .step-num {{
            flex-shrink: 0; width: 64px; height: 64px; border-radius: 50%;
            background: linear-gradient(160deg, {BRAND_GOLD_LIGHT}, {BRAND_GOLD});
            color: {BRAND_NAVY_DEEP}; font-size: 30px; font-weight: 800;
            display: flex; align-items: center; justify-content: center;
            box-shadow: 0 0 24px rgba(201,168,75,0.4); z-index: 1;
        }}
        .step-connector {{
            position: absolute; left: 31px; top: 64px; width: 2px; bottom: -8px;
            background: rgba(201,168,75,0.35);
        }}
        .step-text {{ padding-top: 10px; }}
        .step-title {{ font-size: 34px; font-weight: 700; color: #ffffff; }}
        .step-desc {{ font-size: 25px; font-weight: 500; color: rgba(255,255,255,0.6); margin-top: 6px; }}
    """
    step_html = []
    for i, s in enumerate(steps):
        is_last = i == len(steps) - 1
        connector = "" if is_last else '<div class="step-connector"></div>'
        step_html.append(f'''
            <div class="step">
                <div class="step-num">{i + 1}</div>
                {connector}
                <div class="step-text">
                    <div class="step-title">{(s.get("emoji") + " ") if s.get("emoji") else ""}{s["title"]}</div>
                    <div class="step-desc">{s["desc"]}</div>
                </div>
            </div>
        ''')
    middle_html = f'<div class="steps">{"".join(step_html)}</div>'
    html = _card_shell(hook, category, middle_html, extra_style=extra_style)
    _screenshot(html, out_path)


def render_card_image(hook: str, category: str, out_path: Path):
    """차트로 만들 데이터가 없을 때 쓰는 기존 방식(후킹 문구 카드) — 폴백용."""
    import random
    random.seed(hook)
    bars = []
    x = 0
    bar_w = 46
    gap = 22
    base_y = 1080
    for i in range(16):
        h = random.randint(90, 420)
        wick_h = h + random.randint(20, 60)
        y = base_y - h
        wick_x = x + bar_w / 2
        bars.append(
            f'<line x1="{wick_x}" y1="{base_y - wick_h}" x2="{wick_x}" y2="{base_y}" '
            f'stroke="{BRAND_GOLD}" stroke-width="2" opacity="0.10"/>'
            f'<rect x="{x}" y="{y}" width="{bar_w}" height="{h}" fill="{BRAND_GOLD}" opacity="0.08"/>'
        )
        x += bar_w + gap
    # 2026-12-03 사용자: "무의미한 막대그래프" — 배경 장식 막대(가짜 캔들)를 뺌. 글자만 남긴 깔끔한 카드
    candlesticks_svg = ""

    html = f"""
    <html>
    <head>
    <style>
        body {{ margin: 0; }}
        .card {{
            position: relative;
            width: 1080px;
            height: 1080px;
            background: linear-gradient(160deg, #24365c 0%, {BRAND_NAVY} 55%, #16223b 100%);
            overflow: hidden;
            box-sizing: border-box;
            font-family: {FONT};
        }}
        .bg-chart {{
            position: absolute;
            bottom: 0;
            left: 0;
            width: 1080px;
            height: 1080px;
        }}
        .content {{
            position: relative;
            z-index: 2;
            height: 100%;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            padding: 80px 76px;
            box-sizing: border-box;
        }}
        .eyebrow {{
            display: flex;
            align-items: center;
            gap: 14px;
            color: {BRAND_GOLD};
            font-size: 30px;
            font-weight: 700;
            letter-spacing: 1px;
        }}
        .eyebrow .dot {{
            width: 10px;
            height: 10px;
            border-radius: 50%;
            background: {BRAND_GOLD};
        }}
        .hook-wrap {{
            display: flex;
            flex-direction: column;
            gap: 28px;
        }}
        .hook {{
            color: #ffffff;
            font-size: 72px;
            font-weight: 800;
            line-height: 1.42;
            word-break: keep-all;
            letter-spacing: -1px;
        }}
        .underline {{
            width: 120px;
            height: 8px;
            background: {BRAND_GOLD};
            border-radius: 4px;
        }}
        .footer {{
            display: flex;
            align-items: center;
            justify-content: space-between;
        }}
        .badge {{
            background: {BRAND_GOLD};
            color: {BRAND_NAVY};
            font-size: 28px;
            font-weight: 700;
            padding: 14px 30px;
            border-radius: 999px;
        }}
        .wordmark {{
            color: rgba(255,255,255,0.55);
            font-size: 26px;
            font-weight: 500;
        }}
    </style>
    </head>
    <body>
        <div class="card">
            <svg class="bg-chart" viewBox="0 0 1080 1080" xmlns="http://www.w3.org/2000/svg">
                {candlesticks_svg}
            </svg>
            <div class="content">
                <div class="eyebrow"><span class="dot"></span>WhiteCoffee · 주식농사</div>
                <div class="hook-wrap">
                    <div class="hook">{hook}</div>
                    <div class="underline"></div>
                </div>
                <div class="footer">
                    <div class="badge">{category}</div>
                    <div class="wordmark">{ACCOUNT_HANDLE}</div>
                </div>
            </div>
        </div>
    </body>
    </html>
    """

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1080})
        page.set_content(html)
        page.screenshot(path=str(out_path))
        browser.close()


def commit_and_push_image(path: Path) -> bool:
    """생성된 카드 이미지를 리포지토리에 커밋 + 푸시. Threads가 URL로 접근하려면 푸시가 먼저 끝나 있어야 함."""
    try:
        subprocess.run(["git", "add", str(path)], check=True)
        result = subprocess.run(
            ["git", "commit", "-m", f"카드 이미지 추가: {path.name}"],
            capture_output=True, text=True
        )
        if result.returncode != 0 and "nothing to commit" not in result.stdout:
            print(f"커밋 실패: {result.stdout}\n{result.stderr}")
            return False
        # 인스타 워크플로가 그사이 main 에 푸시했을 수 있어 먼저 받아서 올림
        subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", REPO_BRANCH], check=True)
        subprocess.run(["git", "push"], check=True)
        return True
    except subprocess.CalledProcessError as e:
        print(f"git 커밋/푸시 실패: {e}")
        return False


def build_raw_url(path: Path) -> str:
    return f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{REPO_BRANCH}/{path.as_posix()}"


def has_korean_font() -> bool:
    """러너에 한글 글꼴이 없으면 카드가 □□□ 로 깨짐(12/1 23시). 없으면 이미지 없이 발행."""
    try:
        out = subprocess.run(["fc-list", ":lang=ko"], capture_output=True, text=True, timeout=20).stdout
        return bool(out.strip())
    except Exception:
        return True


def make_card_image_url(post: dict, threads_text: str = "") -> str | None:
    """카드 이미지 생성 파이프라인.

    1) 글 내용에 맞는 인포그래픽 형태(차트/숫자/비교표/단계) 추출 → 해당 카드로 렌더링
    2) 어떤 형태도 못 만들면 기존 후킹 문구 카드로 폴백
    3) 렌더링 → 커밋/푸시 → 공개 URL 반환 (실패 시 None)
    """
    if not has_korean_font():
        print("한글 글꼴 없음 — 깨진 카드 대신 텍스트만")
        return None
    try:
        IMAGES_DIR.mkdir(exist_ok=True)
        filename = f"{datetime.now(KST).strftime('%Y%m%d_%H%M%S')}.png"
        out_path = IMAGES_DIR / filename
        category = post.get("category", "")

        visual = extract_visual_content(post, threads_text)
        if CARD_IMAGE_MODE == "needed" and (not visual or visual["content_type"] not in INFO_CARD_TYPES):
            print(f"그림으로 더할 정보 없음({visual['content_type'] if visual else 'none'}) — 텍스트만")
            return None
        rendered = False
        if visual:
            ctype = visual["content_type"]
            print(f"카드 형태 선택됨: {ctype}")
            try:
                if ctype in ("bar", "line", "donut"):
                    render_data_card(visual["hook"], category, visual, out_path)
                elif ctype == "stat":
                    render_stat_card(visual["hook"], category, visual, out_path)
                elif ctype == "table":
                    render_table_card(visual["hook"], category, visual, out_path)
                elif ctype == "process":
                    render_process_card(visual["hook"], category, visual, out_path)
                rendered = out_path.exists()
            except Exception as e:
                print(f"인포그래픽 렌더링 실패(폴백 예정): {e}")

        if not rendered and CARD_IMAGE_MODE == "needed":
            print("인포그래픽 렌더링 실패 — 텍스트만")
            return None
        if not rendered:
            print("인포그래픽으로 만들 내용 없음 — 후킹 문구 카드로 폴백")
            hook = html.escape(generate_card_hook(post))
            render_card_image(hook, category, out_path)

        if not commit_and_push_image(out_path):
            return None

        return build_raw_url(out_path)
    except Exception as e:
        print(f"카드 이미지 생성 실패: {e}")
        return None


def wait_until_ready(container_id: str, max_wait_sec: int = 60, interval_sec: int = 5) -> bool:
    """컨테이너가 FINISHED 상태가 될 때까지 폴링. 링크 미리보기 생성 등 비동기 처리를 기다림."""
    status_url = f"https://graph.threads.net/v1.0/{container_id}"
    waited = 0
    time.sleep(5)
    waited += 5
    while waited <= max_wait_sec:
        res = requests.get(status_url, params={
            "fields":       "status,error_message",
            "access_token": THREADS_TOKEN,
        })
        if res.status_code == 200:
            status = res.json().get("status")
            if status == "FINISHED":
                return True
            if status == "ERROR":
                print(f"컨테이너 처리 오류: {res.json().get('error_message')}")
                return False
        else:
            print(f"상태 조회 실패: {res.text}")
        time.sleep(interval_sec)
        waited += interval_sec
    print("컨테이너 처리 시간 초과")
    return False


def split_topic_tag(text: str) -> tuple:
    """본문 끝의 해시태그를 떼어 (본문, 주제태그)로 돌려준다.
    본문에 '#직장인투자'를 남기면 스레드가 글 맨 끝에 '직장인 투자' 단어로 보여주므로,
    태그는 API의 topic_tag 로 따로 보낸다(사용자 이름 옆에 표시)."""
    tags = re.findall(r"#([^\s#.&]+)", text)
    body = re.sub(r"[ \t]*#[^\s#]+", "", text)
    body = re.sub(r"[ \t]+\n", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    tag = tags[-1][:50] if tags else None
    return body, tag


def _wait_url(url: str, tries: int = 12):
    """raw.githubusercontent 반영 대기 (푸시 직후엔 잠깐 404)."""
    for _ in range(tries):
        try:
            if requests.head(url, timeout=15).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(5)
    print(f"주소 확인 실패(그대로 시도): {url}")
    return False


def create_and_publish(text: str, reply_to_id: str = None, image_url: str = None,
                       video_url: str = None, carousel_urls: list = None) -> str | None:
    """미디어 컨테이너 생성 → 상태 대기 → 발행. 성공 시 발행된 게시물 id 반환, 실패 시 None.
    carousel_urls: 이미지 2~20장 캐러셀 / video_url: MP4 영상 (2026-10-20 추가)."""
    create_url = f"https://graph.threads.net/v1.0/{THREADS_USER_ID}/threads"
    payload = {
        "access_token": THREADS_TOKEN,
    }
    if not reply_to_id:
        text, topic = split_topic_tag(text)
        if topic:
            payload["topic_tag"] = topic
    max_wait = 60
    if carousel_urls:
        children = []
        for u in carousel_urls[:20]:
            _wait_url(u)
            r = requests.post(create_url, data={"access_token": THREADS_TOKEN, "media_type": "IMAGE",
                                                "image_url": u, "is_carousel_item": "true"})
            if r.status_code != 200:
                print(f"캐러셀 장표 컨테이너 실패: {r.text}")
                return None
            children.append(r.json()["id"])
        for cid in children:
            if not wait_until_ready(cid):
                return None
        payload.update(media_type="CAROUSEL", children=",".join(children), text=text)
    elif video_url:
        _wait_url(video_url)
        payload.update(media_type="VIDEO", video_url=video_url, text=text)
        max_wait = 300  # 영상 인코딩 대기
    elif image_url:
        payload["media_type"] = "IMAGE"
        payload["image_url"] = image_url
        payload["text"] = text
    else:
        payload["media_type"] = "TEXT"
        payload["text"] = text
    if reply_to_id:
        payload["reply_to_id"] = reply_to_id

    res = requests.post(create_url, data=payload)
    if res.status_code != 200:
        print(f"컨테이너 생성 실패: {res.text}")
        return None

    container_id = res.json().get("id")

    if not wait_until_ready(container_id, max_wait_sec=max_wait):
        return None

    if DRY_RUN:
        print(f"DRY RUN — 컨테이너 처리까지 성공({payload['media_type']}), 게시 안 함")
        return "dry-run"

    publish_url = f"https://graph.threads.net/v1.0/{THREADS_USER_ID}/threads_publish"
    res2 = requests.post(publish_url, data={
        "creation_id":  container_id,
        "access_token": THREADS_TOKEN,
    })
    if res2.status_code != 200:
        print(f"발행 실패: {res2.text}")
        return None

    return res2.json().get("id")


def post_to_threads(text: str, link: str | None = None, image_url: str = None,
                    video_url: str = None, carousel_urls: list = None) -> bool:
    """본문 발행. link가 있을 때만 내 글의 첫 답글로 링크를 붙임 (LINK_MODE=on일 때만 전달됨)."""
    post_id = create_and_publish(text, image_url=image_url, video_url=video_url, carousel_urls=carousel_urls)
    if not post_id:
        return False

    if link and not DRY_RUN:
        reply_id = create_and_publish(link, reply_to_id=post_id)
        if not reply_id:
            print("본문은 발행됐지만 링크 답글 발행에 실패했습니다.")

    return True


def with_utm(link: str, fmt: str) -> str:
    """블로그 유입을 티스토리/GA에서 스레드발로 구분하기 위한 UTM 파라미터."""
    sep = "&" if "?" in link else "?"
    return f"{link}{sep}utm_source=threads&utm_medium=social&utm_campaign={fmt}"


def should_attach_link(recent_posts: list) -> bool:
    """LINK_MODE=on일 때만, 링크 없이 나간 글이 (N-1)개 쌓였으면 이번 글에 링크 답글."""
    if LINK_MODE != "on":
        return False
    since_last = 0
    for r in reversed(recent_posts):
        if r.get("linked"):
            break
        since_last += 1
    return since_last >= LINK_EVERY_N - 1


def want_card_image(recent_posts: list, decorative: bool = False) -> bool:
    """decorative=True: 정보 없이 후킹 문구만 담는 카드(스레드 전용·재활용 글) — "needed" 모드에선 안 붙임."""
    if CARD_IMAGE_MODE == "never":
        return False
    if CARD_IMAGE_MODE == "needed":
        return not decorative
    if CARD_IMAGE_MODE == "always":
        return True
    last_blog = next((r for r in reversed(recent_posts) if r.get("kind", "blog") == "blog"), None)
    return not (last_blog and last_blog.get("image", True))


def _record(data: dict, entry: dict):
    recent = data.get("recent_posts", [])
    entry["at"] = datetime.now(KST).isoformat(timespec="minutes")
    recent.append(entry)
    data["recent_posts"] = recent[-RECENT_POSTS_KEEP:]


def publish_one(post: dict, data: dict, strict: bool = False) -> bool:
    print(f"\n처리 중: {post['title']} [{post.get('category', '')}]")
    try:
        recent = data.get("recent_posts", [])
        fmt = pick_format(recent)
        threads_text = generate_threads_post(post, recent, fmt, strict=strict)
        print(f"포맷: {POST_FORMATS[fmt][0]}\n생성된 글:\n{threads_text}\n")

        use_image = want_card_image(recent)
        image_url = make_card_image_url(post, threads_text) if use_image else None
        if image_url:
            print(f"카드 이미지 URL: {image_url}")
        elif use_image:
            print("카드 이미지 없음(필요 없거나 생성 실패) — 텍스트만 발행합니다.")
        else:
            print(f"이번 글은 텍스트만 (CARD_IMAGE_MODE={CARD_IMAGE_MODE})")

        attach = should_attach_link(recent)
        link = with_utm(post["link"], fmt) if attach else None
        print(f"링크 답글: {'첨부' if attach else '없음'} (LINK_MODE={LINK_MODE})")

        success = post_to_threads(threads_text, link, image_url=image_url)
        if success:
            print(f"발행 완료: {post['title']}")
            _record(data, {"kind": "blog", "link": post["link"], "format": fmt,
                           "text": threads_text, "linked": attach, "image": bool(image_url)})
        else:
            print(f"발행 실패: {post['title']}")
        return success
    except TopicRepeat as e:
        print(f"{e} — 다음 후보 글로")
        return False
    except Exception as e:
        print(f"오류: {e}")
        return False


def make_standalone_image_url(text: str, label: str) -> str | None:
    """스레드 전용 글용 후킹 문구 카드 (2026-10-15 매일 점검: 텍스트 글 조회 0대 → 이미지 붙임).
    숫자 차트는 만들지 않음(글에 없는 숫자를 지어낼 수 있어서) — 후킹 문구 카드만."""
    if not has_korean_font():
        print("한글 글꼴 없음 — 깨진 카드 대신 텍스트만")
        return None
    try:
        IMAGES_DIR.mkdir(exist_ok=True)
        out_path = IMAGES_DIR / f"{datetime.now(KST).strftime('%Y%m%d_%H%M%S')}_s.png"
        first = next((l for l in text.splitlines() if l.strip()), text)[:80]
        hook = html.escape(generate_card_hook({"title": first, "summary": text[:400]}))
        render_card_image(hook, html.escape(label), out_path)
        if not commit_and_push_image(out_path):
            return None
        return build_raw_url(out_path)
    except Exception as e:
        print(f"스레드 전용 글 카드 이미지 실패(텍스트만 발행): {e}")
        return None


def publish_standalone(data: dict) -> bool:
    """블로그와 무관한 스레드 전용 글 (링크 없음, card_image 설정에 따라 후킹 카드)."""
    try:
        recent = data.get("recent_posts", [])
        fmt = pick_format(recent)
        # 2026-12-07 주간 점검: 주제가 정해진 채 다시 쓰면 같은 소재가 그대로 나옴
        # (12/5 'S&P500·나스닥 겹침', 12/6 '보수 0.1%' — 다시 써도 거의 같은 글, 조회 1~8).
        # 다시 써도 겹치면 다른 주제로 바꿔 최대 3번 시도, 끝까지 겹치면 블로그 카드로 대신.
        tried = []
        text = ""
        for attempt in range(3):
            topic = pick_standalone_topic(recent, skip=tuple(tried))
            tried.append(topic[0])
            print(f"\n스레드 전용 글: 주제={topic[0]} / 포맷={POST_FORMATS[fmt][0]}")
            try:
                text = generate_standalone_post(recent, fmt, topic, strict=True)
                break
            except TopicRepeat as e:
                print(f"{e} → 다른 주제로")
                text = ""
        print(f"생성된 글:\n{text}\n")
        if not text:
            return False
        image_url = make_standalone_image_url(text, topic[0]) if want_card_image(recent, decorative=True) else None
        print(f"카드 이미지: {image_url or '없음(텍스트만)'}")
        if post_to_threads(text, image_url=image_url):
            print("발행 완료: 스레드 전용 글")
            _record(data, {"kind": "standalone", "topic": topic[0], "format": fmt,
                           "text": text, "linked": False, "image": bool(image_url)})
            return True
        return False
    except Exception as e:
        print(f"오류: {e}")
        return False


# ── 슬롯별 발행 (2026-10-20) ─────────────────────────
# 발행 시계는 Claude 예약 작업 '스레드 정시 발행' 하나(각 슬롯 :12 KST, 2026-11-09부터 하루 8개).
# GitHub 자체 예약은 몇 시간씩 늦게 도착해 엉뚱한 시각에 글을 내보내서 auto_post.yml 에서 뺐다.
# 슬롯마다 글 종류를 정해 하루 4개가 서로 다른 모양으로 나가게 한다.
SLOT_HOURS = tuple(int(h) for h in _CFG.get("slots", [12, 18, 21, 23]))
SLOT_KIND = {int(k): v for k, v in (_CFG.get("slot_kinds") or
             {"12": "carousel", "18": "blog", "21": "video", "23": "standalone"}).items()}
DAILY_MAX_POSTS = int(_CFG.get("daily_max_posts", 4))   # 하루 최대 발행 수 (모든 실행 합산)
MIN_GAP_HOURS = float(_CFG.get("min_gap_hours", 1.5))   # 글 사이 최소 간격
SCHEDULE_LATE_HOURS = 2      # (GitHub 예약을 다시 켤 경우) 슬롯 뒤 이 시간 안에 도착했을 때만 발행
IG_HISTORY = Path("instagram_history.json")
IG_IMAGES = Path("ig_images")
VIDEO_BRANCH = "threads-video"  # 인스타 릴스 발행 후 같은 영상을 여기에 남김(post_to_instagram.py)


def current_slot(now: datetime) -> int | None:
    """지금 시각에 가장 가까운 슬롯(슬롯 30분 전 ~ 2시간 뒤). 범위 밖(수동 실행 등)이면 None."""
    t = now.hour + now.minute / 60
    near = [h for h in SLOT_HOURS if h - 0.5 <= t < h + 2]
    return min(near, key=lambda h: abs(t - h)) if near else None


def late_schedule_guard(data):
    """발행량 가드. 실행 종류와 관계없이: 오늘(KST) 이미 DAILY_MAX_POSTS개 올렸거나,
    마지막 글이 MIN_GAP_HOURS 안이면 건너뜀. GitHub 예약 실행이 슬롯 밖에 늦게 오면 건너뜀."""
    if DRY_RUN:
        return False
    now = datetime.now(KST)
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule" and not any(
            h <= now.hour < h + SCHEDULE_LATE_HOURS for h in SLOT_HOURS):
        print(f"⏭️ 예약 실행이 {now:%H:%M}에 늦게 도착 — 발행 슬롯({SLOT_HOURS}시 +{SCHEDULE_LATE_HOURS}h) 밖이라 건너뜀")
        return True
    times = []
    for r in data.get("recent_posts") or []:
        try:
            t = datetime.fromisoformat(r["at"])
            times.append(t if t.tzinfo else t.replace(tzinfo=KST))
        except Exception:
            pass
    if times:
        last = max(times)
        if now - last < timedelta(hours=MIN_GAP_HOURS):
            print(f"⏭️ 최근 발행({last:%H:%M})이 {MIN_GAP_HOURS}시간 안이라 건너뜀")
            return True
        today_n = sum(1 for t in times if t.astimezone(KST).date() == now.date())
        if today_n >= DAILY_MAX_POSTS:
            print(f"⏭️ 오늘 이미 {today_n}개 발행 — 하루 최대 {DAILY_MAX_POSTS}개")
            return True
    return False


def _source_post(link: str, title: str, summary: str = "") -> dict:
    """캐러셀·영상 글의 재료: 블로그 글 본문(있으면) → 없으면 제목·요약만."""
    d = blog_source.fetch_detail(link) if link else None
    if d:
        return d
    return {"title": title, "link": link or "", "summary": summary or title, "category": ""}


def _norm(link: str) -> str:
    return (link or "").rstrip("/")


def _recent_thread_links(data: dict, hours: int = 72) -> set:
    """최근 hours 시간 안에 스레드에 올린 글의 블로그 링크."""
    cutoff = datetime.now(KST) - timedelta(hours=hours)
    out = set()
    for r in data.get("recent_posts") or []:
        try:
            if datetime.fromisoformat(r["at"]) >= cutoff and r.get("link"):
                out.add(_norm(r["link"]))
        except Exception:
            continue
    return out


def _ig_links(days: int = 5, pending_only: bool = False, data: dict | None = None) -> set:
    """인스타가 최근 days 일 안에 쓴 글 링크. pending_only 면 아직 스레드 캐러셀로 안 나간 장표의 링크만
    (= 다음 날 12시 캐러셀 슬롯 몫)."""
    try:
        h = json.loads(IG_HISTORY.read_text(encoding="utf-8")) if IG_HISTORY.exists() else {}
    except Exception:
        return set()
    used = set((data or {}).get("threads_carousels", []))
    cutoff = datetime.now(KST) - timedelta(days=days)
    out = set()
    for x in h.get("log", []):
        try:
            if datetime.fromisoformat(x["at"]) < cutoff or not x.get("link"):
                continue
        except Exception:
            continue
        if pending_only and (not x.get("images") or str(x["images"]) in used):
            continue
        out.add(_norm(x["link"]))
    return out


def publish_carousel_slot(data: dict) -> bool:
    """인스타에 올린 캐러셀 장표(ig_images/<stamp>/1.jpg…)를 스레드 캐러셀로. 최근 것부터, 한 번씩만."""
    try:
        h = json.loads(IG_HISTORY.read_text(encoding="utf-8")) if IG_HISTORY.exists() else {}
    except Exception:
        h = {}
    used = set(data.get("threads_carousels", []))
    cutoff = datetime.now(KST) - timedelta(days=5)
    for x in reversed(h.get("log", [])):
        stamp = str(x.get("images") or "")
        d = IG_IMAGES / stamp
        try:
            at = datetime.fromisoformat(x["at"])
        except Exception:
            continue
        if not stamp or stamp in used or at < cutoff or not d.is_dir():
            continue
        if _norm(x.get("link", "")) in _recent_thread_links(data, hours=48):
            continue  # 이틀 안에 같은 글이 스레드에 나갔으면 다음 장표로
        paths = sorted(d.glob("*.jpg"), key=lambda q: int(q.stem) if q.stem.isdigit() else 99)
        if len(paths) < 2:
            continue
        post = _source_post(x.get("link", ""), x.get("title", ""))
        recent = data.get("recent_posts", [])
        fmt = pick_format(recent)
        text = generate_threads_post(post, recent, fmt)
        print(f"\n캐러셀 글: {x.get('title')} ({stamp}, {len(paths)}장)\n포맷: {POST_FORMATS[fmt][0]}\n{text}\n")
        urls = [build_raw_url(p) for p in paths]
        if not post_to_threads(text, carousel_urls=urls):
            print("캐러셀 발행 실패")
            return False
        print("발행 완료: 캐러셀")
        data.setdefault("threads_carousels", []).append(stamp)
        if post.get("link"):
            data["cycle_published"].add(post["link"])
        _record(data, {"kind": "carousel", "link": post.get("link", ""), "format": fmt, "text": text,
                       "linked": False, "image": True, "stamp": stamp})
        return True
    print("스레드에 안 올린 최근 캐러셀 장표 없음")
    return False


def publish_video_slot(data: dict) -> bool:
    """인스타에 올린 최신 릴스 영상(threads-video 브랜치)을 스레드 영상으로. 16시간 안의 새 영상만."""
    base = f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{VIDEO_BRANCH}"
    try:
        r = requests.get(f"{base}/meta.json", timeout=20, params={"t": int(time.time())})
        if r.status_code != 200:
            print("스레드용 영상 없음(threads-video 브랜치 비어 있음)")
            return False
        meta = r.json()
    except Exception as e:
        print(f"영상 정보 읽기 실패: {e}")
        return False
    vid = str(meta.get("id") or "")
    try:
        fresh = datetime.now(KST) - datetime.fromisoformat(meta["at"]) < timedelta(hours=16)
    except Exception:
        fresh = False
    if not vid or vid in data.get("threads_videos", []) or not fresh:
        print(f"새 영상 없음(id={vid or '-'}, 16시간 안: {fresh})")
        return False
    # 2026-11-10: 쿼카 공감 코미디 릴스(폴더 이름 *_skit-*)는 블로그 글이 아니라 개그라서,
    # 블로그(홈 주소)를 읽어 정보형 글을 만들면 영상과 따로 논다 → meta 의 summary(상황+공감 한 줄)를 그대로 쓴다.
    if "_skit-" in vid:
        text = (meta.get("summary") or meta.get("title") or "").strip()
        if not text:
            print(f"쿼카 릴스({vid})에 summary·title 이 없어 건너뜀")
            return False
        print(f"\n쿼카 릴스 글: {meta.get('title')} ({vid})\n{text}\n")
        if not post_to_threads(text, video_url=f"{base}/{meta.get('file', 'video.mp4')}"):
            print("영상 발행 실패")
            return False
        print("발행 완료: 영상(쿼카 릴스)")
        data.setdefault("threads_videos", []).append(vid)
        _record(data, {"kind": "video", "link": "", "format": "skit", "text": text,
                       "linked": False, "image": True, "video": vid})
        return True
    # 2026-10-25: 같은 글이 21시 영상 → 다음 날 12시 캐러셀로 15시간 만에 또 나가던 것 막기.
    # 캐러셀(글당 조회 최고) 몫이거나 최근 3일 안에 스레드에 나간 글이면 영상은 건너뛰고 블로그 카드(과거 글)로.
    vlink = _norm(meta.get("link", ""))
    if vlink and (vlink in _ig_links(5, pending_only=True, data=data) or vlink in _recent_thread_links(data)):
        print(f"영상 글이 캐러셀 몫이거나 최근 스레드에 나간 글({vlink}) — 같은 소재 반복 방지로 건너뜀")
        return False
    post = _source_post(meta.get("link", ""), meta.get("title", ""), meta.get("summary", ""))
    recent = data.get("recent_posts", [])
    fmt = pick_format(recent)
    text = generate_threads_post(post, recent, fmt)
    print(f"\n영상 글: {meta.get('title')} ({vid})\n포맷: {POST_FORMATS[fmt][0]}\n{text}\n")
    if not post_to_threads(text, video_url=f"{base}/{meta.get('file', 'video.mp4')}"):
        print("영상 발행 실패")
        return False
    print("발행 완료: 영상")
    data.setdefault("threads_videos", []).append(vid)
    if post.get("link"):
        data["cycle_published"].add(post["link"])
    _record(data, {"kind": "video", "link": post.get("link", ""), "format": fmt, "text": text,
                   "linked": False, "image": True, "video": vid})
    return True


def publish_blog_slot(data: dict, today) -> bool:
    """블로그 기반 카드 글. 오늘 네이버 매매일지(아직 안 쓴 것) → 오늘 티스토리 단기 글 → 새 글(RSS) → 과거 글(사이트맵, 무작위)."""
    if publish_diary_slot(data):  # 2026-12-08: 18시 일기 슬롯 뒤에 일지가 올라온 날은 다음 블로그 슬롯이 대신 씀
        return True
    rss = blog_source.rss_posts()
    for p in rss:  # 1) 오늘 올라온 단기투자(매매 일지) 글이 있으면 최우선
        if p["category"] == SHORT_TERM_CATEGORY and p["link"] not in data["short_term_done"] \
                and p["pub_date"] == today:
            if publish_one(p, data):
                data["short_term_done"].add(p["link"])
                return True
    done = data["cycle_published"]
    # 2026-10-25: 새 글(RSS)은 인스타 → 다음 날 12시 캐러셀로 어차피 나감. 블로그 카드는 과거 글로 돌려
    # 하루 세 슬롯이 같은 글·같은 소재(10/23~25 유가 3연속)로 겹치지 않게. 과거 글이 없을 때만 새 글.
    avoid = _recent_thread_links(data) | _ig_links(5) | {_norm(p["link"]) for p in rss}
    cands = blog_source.candidates(set(done) | avoid, {SHORT_TERM_CATEGORY}, k=3, rss=rss)
    if not cands:
        cands = blog_source.candidates(set(done) | _recent_thread_links(data), {SHORT_TERM_CATEGORY}, k=2, rss=rss)
    if not cands:
        # 2026-12-06: 티스토리 접속 실패(사이트맵·RSS 0개)를 '한 바퀴 다 씀'으로 오인해 기록 200여 개가 지워짐 → 초기화 금지
        if blog_source.total_posts() == 0 or not rss:
            print("블로그 재료를 못 읽음(티스토리 접속 실패) — 사용 기록은 그대로 두고 이번 슬롯은 건너뜀")
            return False
        print(f"블로그 글 {blog_source.total_posts()}개를 한 바퀴 다 씀 — 기록 초기화 후 다시 시작")
        data["cycle_published"] = set()
        cands = blog_source.candidates(set(), {SHORT_TERM_CATEGORY}, k=2, rss=rss)
    for i, post in enumerate(cands):
        print(f"재료: {'과거 글' if post.get('past') else '새 글'} {post['link']}")
        # 2026-12-03: 최근 14일 글과 소재가 겹치면 다음 후보로(마지막 후보는 그대로 발행해 슬롯을 비우지 않음)
        if publish_one(post, data, strict=i < len(cands) - 1):
            data["cycle_published"].add(post["link"])
            return True
    return False


# ── 매매 일기 (2026-12-08 사용자와 함께) ─────────────────────────────
# 사용자: "요즘 스레드는 소통하려고 일부러 뭘 하는 게 아니라 자기고백·일기 컨셉으로 가는 것 같다."
# 지어낸 경험은 금지라서, 재료는 그날 장 마감 뒤 네이버 블로그에 올린 실제 매매일지(단기 투자) 하나뿐.
# 일지에 없는 매매·숫자·감정은 쓰지 않고, 총자산·평가금액·잔고는 원화로 쓰지 않는다(실현손익만 원 단위).
NAVER_RSS = "https://rss.blog.naver.com/whitecoffee0528.xml"
DASH_DAILY = "https://raw.githubusercontent.com/whitecoffee86/dashboard-daily-/main/data/daily.json"
DIARY_MARKERS = ("실현손익", "시장 흐름", "매매일지", "매매 일지")
DIARY_SHAPES = [
    ("짧게", "2~3문장, 60~150자", 4),
    ("보통", "4~6문장, 150~300자", 5),
]


def _naver_diaries() -> list:
    """네이버 블로그 RSS 에서 단기 투자 매매일지만 (최신순). 실패하면 빈 목록."""
    try:
        r = requests.get(NAVER_RSS, timeout=20, headers={"User-Agent": "Mozilla/5.0 (WhiteCoffee auto-post)"})
        feed = feedparser.parse(r.content)
    except Exception as e:
        print(f"네이버 RSS 읽기 실패: {e}")
        return []
    out = []
    for e in feed.entries:
        cats = [t.term for t in getattr(e, "tags", [])]
        summary = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", e.get("summary", "")))).strip()
        title = html.unescape(e.get("title", "")).strip()
        if SHORT_TERM_CATEGORY not in cats:
            continue
        if not any(m in summary or m in title for m in DIARY_MARKERS):
            continue  # 단기 투자 카테고리의 정보 글(공매도·반대매매 등)은 제외
        pub = None
        if getattr(e, "published_parsed", None):
            pub = datetime(*e.published_parsed[:6], tzinfo=timezone.utc).astimezone(KST).date()
        link = (e.get("link") or "").split("?")[0].rstrip("/")
        out.append({"title": title, "link": link, "summary": summary.rstrip(". ")[:900], "pub_date": pub})
    return out


def _pct(a, b) -> str | None:
    try:
        return f"{(float(a) / float(b) - 1) * 100:+.1f}%"
    except Exception:
        return None


def _dash_numbers(day) -> str:
    """공개 대시보드 data/daily.json 에서 그날 종가 등락률만 (원화 금액은 안 씀). 없으면 빈 문자열."""
    try:
        rows = requests.get(DASH_DAILY, timeout=20, params={"t": int(time.time())}).json()
        idx = next(i for i in range(len(rows) - 1, 0, -1) if rows[i].get("d") == day.isoformat())
    except Exception:
        return ""
    cur, prev = rows[idx], rows[idx - 1]
    parts = []
    for key, name in (("kospiVal", "코스피"), ("leverClose", "KODEX 레버리지"), ("kosdaqClose", "KODEX 코스닥150레버리지")):
        p = _pct(cur.get(key), prev.get(key))
        if p:
            parts.append(f"{name} {p}")
    return " / ".join(parts)


def generate_diary_post(diary: dict, recent_posts: list) -> str:
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    name, rule, _ = _rng.choices(DIARY_SHAPES, weights=[w for *_, w in DIARY_SHAPES])[0]
    nums = _dash_numbers(diary["pub_date"]) if diary.get("pub_date") else ""
    nums_block = f"\n[대시보드 종가 기준 오늘 등락 — 써도 되는 숫자]\n{nums}\n" if nums else ""
    past = [r["text"] for r in recent_posts if r.get("kind") == "diary"][-3:]
    past_block = ("\n[지난 매매 일기 — 첫 문장·표현·구성이 겹치면 안 됨]\n" + "\n---\n".join(past) + "\n") if past else ""
    prompt = f"""{PERSONA}
오늘 장 마감 뒤에 내가 직접 정리한 매매일지가 아래에 있어. 이걸 바탕으로 스레드에 오늘 하루를 일기처럼 털어놓는 짧은 글을 써줘.
블로그 요약이나 시황 정리가 아니라, 퇴근길에 오늘 계좌 얘기를 혼잣말처럼 적는 느낌이어야 해.

[오늘 매매일지 — 사실의 유일한 출처]
제목: {diary['title']}
내용: {diary['summary']}
{nums_block}{past_block}
[이번 길이: {name}]
{rule}

[작성 규칙]
- 오늘 실제로 한 것(어느 계좌를 사고 팔았는지, 아무것도 안 했는지) 하나와 그때 든 생각 하나만. 시장 얘기는 한 문장 이내
- 매매일지와 위 등락 숫자에 없는 매매·숫자·사건·감정은 한 글자도 지어내지 말 것. 감정·속마음은 매매일지에 적힌 것만 내 말로 옮길 것
- 첫 줄은 오늘 있었던 일 그 자체를 담백하게. 질문으로 시작하지 말 것
- 계좌는 '3번 계좌'처럼 번호로, 종목은 KODEX 레버리지·KODEX 코스닥150레버리지로
- 원화 금액은 실현손익(익절·손절로 확정된 돈)만 쓸 수 있음. 총자산·평가금액·평가손익·잔고·예수금·넣은 돈, '하루 사이 얼마 줄었다/늘었다'는 원화로 쓰지 말 것. 등락은 %로
- 규칙 설명이 꼭 필요하면 한 줄로만(n번 계좌를 살 때 n−1번에도 같은 금액을 넣는 것, 오르면 나눠 거두는 것 등 매매일지에 나온 규칙만)
- 전망·예측, 교훈·조언, 읽는 사람에게 하는 당부나 질문 금지. 그냥 내 하루 기록
{VOICE_RULES}
{ending_rule()}
- 이모지는 0~1개, 해시태그는 맨 끝에 딱 1개 (#매매일지 #주식 #레버리지 중)
- 특정 종목을 사라/팔라고 권하거나 수익을 장담하는 표현 금지

[절대 금지]
- URL, "링크", "프로필", "댓글", "블로그", "네이버" 같은 단어

본문만 출력해. 다른 말 없이."""
    text = remove_risky_sentences(remove_link_mentions(generate_fresh(client, prompt, recent_posts, check_topic=False)))
    return drop_trailing_question(text)[:490]


def publish_diary_slot(data: dict) -> bool:
    """오늘 올라온 네이버 매매일지 중 아직 스레드에 안 쓴 것 하나 → 일기형 글(이미지 없음)."""
    try:
        today = datetime.now(KST).date()
        done = set(data.get("diaries_done", []))
        diaries = _naver_diaries()
        todays = [d for d in diaries if d["pub_date"] == today and d["link"] not in done]
        if not todays and DRY_RUN and FORCE_KIND == "diary" and diaries:
            print("DRY RUN 시험: 오늘 일지가 없어 가장 최근 일지로 글만 만들어 봄")
            todays = diaries[:1]
        if not todays:
            print(f"오늘({today}) 새 매매일지 없음 (RSS 일지 {len(diaries)}개)")
            return False
        diary = todays[0]
        print(f"\n매매 일기 재료: {diary['title']} ({diary['link']})")
        recent = data.get("recent_posts", [])
        text = generate_diary_post(diary, recent)
        print(f"생성된 글:\n{text}\n")
        if not text or not post_to_threads(text):
            return False
        print("발행 완료: 매매 일기")
        if not DRY_RUN:
            data.setdefault("diaries_done", []).append(diary["link"])
        _record(data, {"kind": "diary", "format": "diary", "topic": "매매일지", "link": diary["link"],
                       "text": text, "linked": False, "image": False})
        return True
    except Exception as e:
        print(f"매매 일기 오류: {e}")
        return False


# ── 반응 터진 글 재활용 (2026-11-09 사용자 결정: 하루 8개 + 재활용) ─────────────
# 벤치마크(스레드 1만 명 사례): 반응 좋은 짧은 글을 다른 각도로 계속 다시 써서 같은 주제로 노출을 쌓음.
# threads_stats.json·daily_threads_stats.json 에서 조회가 최근 중앙값의 3배(최소 25, 12/21 40→25) 넘는 글을 골라
# 2일 뒤부터, 같은 원글은 7일 간격으로(12/3 4→7) 최대 3번까지 다른 각도로 새로 쓴다(같은 첫 문장·문장 금지).
RECYCLE_ANGLES = [
    "그 오해를 하게 되는 흔한 상황 하나를 먼저 보여 주고(지어낸 내 경험담 말고 '보통 이럴 때'), 왜 아닌지 원리 한 가지로",
    "원글의 핵심 원리 하나를 숫자 없이 아주 쉬운 비유 하나로 다시 설명",
    # 2026-11-23: '그럼 ~?' '그래서 ~' 처럼 앞 글이 있어야 읽히는 첫 줄이 나옴(조회 3·6·10) → 답을 첫 줄에
    "원글 주제에서 사람들이 흔히 이어서 궁금해하는 질문 하나를 골라, 그 답(핵심 주장)을 첫 줄에 바로 말하고 이유로 풀기",
]


def _stats_posts() -> list:
    out = {}
    for f in ("threads_stats.json", "daily_threads_stats.json"):
        try:
            snaps = json.loads(Path(f).read_text(encoding="utf-8"))
        except Exception:
            continue
        for snap in snaps:
            for p in snap.get("posts", []):
                if p.get("id") and p.get("views", 0) >= out.get(p["id"], {}).get("views", -1):
                    out[p["id"]] = p
    return list(out.values())


def pick_recycle(data: dict) -> dict | None:
    now = datetime.now(KST)
    posts = []
    for p in _stats_posts():
        try:
            at = datetime.fromisoformat(p["at"])
        except Exception:
            continue
        p["_at"] = at if at.tzinfo else at.replace(tzinfo=KST)
        posts.append(p)
    recent = [p["views"] for p in posts if p["_at"] > now - timedelta(days=14)]
    if not recent:
        return None
    med = sorted(recent)[len(recent) // 2]
    # 2026-12-21: 최소 40 → 25. 글당 중앙값이 9 안팎으로 내려와 12/14~12/20 최고 조회가 35 — 40을 넘는 글이 없어
    # 14시 재활용 슬롯이 한 주 7번 중 6번 블로그·일기로 대신 나감. '중앙값 3배'(지금 ~27)가 실제 기준이 되게 함
    bar = max(25, med * 3)
    done = data.get("recycled", [])
    best = None
    for p in posts:
        if p.get("kind", "").startswith("recycle"):
            continue
        # 2026-12-21: 기준을 25로 낮추며 사용자 수동 글(kind '?'·없음, 매매 영상 글 평균 30대)과 매매 일기는 제외 —
        # 실제 매매 사건을 날짜 없이 다시 쓰면 지어낸 매매 이야기가 될 수 있음
        if p.get("kind", "?") in ("", "?") or p.get("kind", "").startswith("diary"):
            continue
        if not (now - timedelta(days=30) <= p["_at"] <= now - timedelta(days=2)) or p["views"] < bar:
            continue
        mine = [r for r in done if r.get("id") == p["id"]]
        if len(mine) >= len(RECYCLE_ANGLES):
            continue
        # 2026-12-03: 같은 원글 재활용 간격 4 → 7일(달걀 바구니 소재가 4일 만에 다시 나와 반복 느낌)
        if mine and max(datetime.fromisoformat(r["at"]) for r in mine) > now - timedelta(days=7):
            continue
        if best is None or p["views"] > best["views"]:
            best = p
    if best:
        best["_n"] = sum(1 for r in done if r.get("id") == best["id"])
        print(f"재활용 원글: {best['first_line']} (조회 {best['views']}, 기준 {bar}, {best['_n'] + 1}번째)")
    return best


def generate_recycle_post(src: dict, src_text: str, recent_posts: list) -> str:
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    angle = RECYCLE_ANGLES[src.get("_n", 0) % len(RECYCLE_ANGLES)]
    shape_name, shape_rule = pick_shape()
    latest = "\n---\n".join(r["text"] for r in recent_posts[-6:])
    prompt = f"""{PERSONA}
예전에 스레드에 올린 아래 글이 반응이 좋았어. 같은 핵심 주제로, 각도를 바꾼 새 글을 써줘.

[반응 좋았던 원글]
{src_text}

[이번 각도]
{angle}

[이미 올린 글들 — 첫 문장·주장·표현이 겹치면 안 됨]
{latest}

[이번 길이: {shape_name}]
{shape_rule}

[작성 규칙]
- 원글의 첫 문장·문장을 그대로 쓰지 말 것. 원글을 안 본 사람도 이 글만으로 이해돼야 함
{VOICE_RULES}
- 원글이 반말이어도 이번 글은 해요체로 쓸 것
- 첫 줄은 30자 안팎의 후킹 문장, 그 뒤 줄바꿈. 피드에서 처음 보는 사람 기준으로 첫 줄만 읽어도 무슨 얘기인지 알게, 첫 줄에 핵심 주장을 넣을 것. '그럼', '그래서', '그런데'로 시작 금지
{first_line_rule(None, recent_posts)}
{ending_rule()}
- 이모지는 0~1개, 해시태그는 맨 끝에 딱 1개 (#재테크 #주식 #직장인투자 #ETF 중)
- 원글에 없는 구체적인 수익률·금액·날짜·매매 결과는 지어내지 말 것
{EXPERIENCE_RULE}
- 특정 종목을 사라/팔라고 권하거나 수익을 장담하는 표현 금지

[절대 금지]
- URL, "링크", "프로필", "댓글", "블로그", "예전에 올린 글", "지난번 글" 같은 말

본문만 출력해. 다른 말 없이."""
    text = remove_risky_sentences(remove_link_mentions(generate_fresh(client, prompt, recent_posts, check_topic=False)))
    return drop_trailing_question(text)[:490]


def publish_recycle_slot(data: dict) -> bool:
    try:
        src = pick_recycle(data)
        if not src:
            print("재활용할 만큼 반응 터진 글 없음")
            return False
        recent = data.get("recent_posts", [])
        first = src.get("first_line", "").strip()
        orig = next((r for r in reversed(recent) if r.get("text", "").strip().startswith(first[:20])), None)
        src_text = orig["text"] if orig else first
        text = generate_recycle_post(src, src_text, recent)
        print(f"재활용 글:\n{text}\n")
        if not text:
            return False
        label = (orig or {}).get("topic") or "재테크"
        image_url = make_standalone_image_url(text, label) if want_card_image(recent, decorative=True) else None
        if not post_to_threads(text, image_url=image_url):
            return False
        print("발행 완료: 재활용 글")
        if not DRY_RUN:
            data.setdefault("recycled", []).append({"id": src["id"], "at": datetime.now(KST).isoformat()})
        _record(data, {"kind": "recycle", "topic": label, "format": (orig or {}).get("format", ""),
                       "src_id": src["id"], "text": text, "linked": False, "image": bool(image_url),
                       "link": (orig or {}).get("link", "")})
        return True
    except Exception as e:
        print(f"재활용 오류: {e}")
        return False


def threads_token_ok() -> bool:
    """발행 전에 토큰부터 확인 — 만료·권한 오류면 글을 만들지 않고 바로 멈춤.
    (2026-12-10 토큰 만료 때 실행마다 발행도 못 할 글을 4~5개씩 만들며 크레딧만 씀)"""
    try:
        res = requests.get(f"https://graph.threads.net/v1.0/me",
                           params={"fields": "id", "access_token": THREADS_TOKEN}, timeout=20)
    except Exception as e:
        print(f"토큰 확인 요청 실패(그대로 진행): {e}")
        return True
    if res.status_code == 200:
        return True
    if res.status_code in (400, 401, 403) and "OAuthException" in res.text:
        print(f"스레드 토큰 오류 — 글 생성 없이 중단합니다. THREADS_ACCESS_TOKEN 을 새로 발급해 넣어야 함: {res.text[:300]}")
        return False
    print(f"토큰 확인 응답 이상(그대로 진행): {res.status_code} {res.text[:200]}")
    return True


def main():
    data = load_data()
    if not threads_token_ok():
        raise SystemExit(1)
    if late_schedule_guard(data):
        return
    now = datetime.now(KST)
    slot = current_slot(now)
    kind = FORCE_KIND or SLOT_KIND.get(slot, "blog")
    print(f"슬롯: {slot or '-'}시 → {kind}{' (DRY RUN)' if DRY_RUN else ''}")

    ok = False
    if kind == "carousel":
        ok = publish_carousel_slot(data)
    elif kind == "video":
        ok = publish_video_slot(data)
    elif kind == "standalone":
        ok = publish_standalone(data)
    elif kind == "recycle":
        ok = publish_recycle_slot(data)
    elif kind == "diary":
        ok = publish_diary_slot(data)
    if not ok:  # 재료가 없거나 실패하면 블로그 카드 글로 대신
        if kind != "blog":
            print(f"{kind} 대신 블로그 카드 글로 발행")
        ok = publish_blog_slot(data, now.date())
    if not ok and kind != "standalone":
        # 2026-12-14 주간 점검: 티스토리 접속 타임아웃(12/5·12/13)으로 블로그 재료가 없으면 슬롯이 통째로 비었음
        # → 블로그와 무관한 스레드 전용 글로 마지막 대신
        print("블로그 카드도 못 냄 — 스레드 전용 글로 대신")
        ok = publish_standalone(data)

    if DRY_RUN:
        print(f"\nDRY RUN 끝 — 기록 저장 안 함 (성공: {ok})")
        return
    save_data(data)
    print(f"\n완료! {'1개 발행' if ok else '발행 못 함'}")
    if not ok:
        raise SystemExit(1)  # 매일 점검이 실패로 잡을 수 있게


if __name__ == "__main__":
    main()

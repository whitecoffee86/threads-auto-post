"""숫자 한 방 캐러셀 렌더러 (2026-11-24, 사용자와 함께 만듦).

인스타 '음악 넣은 캐러셀'용 1080×1350 PNG 6장 안팎을 만든다. 음악은 API로 못 붙여서(릴스만 지원,
그것도 Facebook 로그인 토큰만) 이 장표는 사용자가 앱에서 직접 올리고 음악을 고른다.

사용: python3 tools/num_carousel.py spec.json out_dir
spec = {"slides": [ {type, theme(dark|light, 생략하면 번갈아), ...}, ... ]}

슬라이드 종류
  hook     : kicker, title(<em>강조</em>), big, quokka(assets/quokka_a 파일 이름), hint
  guess    : kicker, drop{from,to,pct}(선택), question, options[]
  answer   : label, big, sub, timeline{from,to,mid[{label,pos(0~1, 시간 비율)}]}(선택),
             bars[compare 와 같은 형식](선택, timeline 대신 정답 밑에 막대 비교)
  twist    : kicker, title, big, emoji, sub
  compare  : title, sub, bars[{label,value,tag,ratio(0~1),color(coral|green|gold)}], why
  steps    : kicker, title, title_size(선택), steps[{top(블록 위 글자), label, note, w(가로 비율, 예: 걸린 개월),
             color}], base(첫 계단 높이 0~1, 기본 .5), why — 계단 그래프(가로=걸린 시간, 높이=쌓인 양)
  pairs    : kicker, title, legend[a 이름, b 이름], rows[{label, tag, a{value,ratio}, b{value,ratio}}], why
             — 항목마다 막대 두 개(a=초록, b=코랄)를 나란히 놓는 묶음 막대(예: 나이별 중앙값 vs 평균).
             ratio 는 전체 최댓값 대비 0~1, 값 글자는 막대 오른쪽에 붙는다.
  flow     : kicker, title, steps[{q(질문 상자), exit{tag(예: 아니오), text, note, color}(선택, 오른쪽으로 빠지는 결론),
             go(다음 질문으로 내려가는 화살표 글자, 예: 예)}], ends[{tag, text, note, color} 2개(마지막 질문의 두 갈래)],
             why(선택) — 예/아니오 순서도(질문이 아래로 이어지고, 갈래마다 결론 상자)
  grid     : label(선택, 정답 칩), kicker(선택), big, big_size(선택, 기본 130), sub(선택),
             cells[{n(칸 수), color(coral|green|gold|mute), label, dim(true면 흐리게)}], why(선택)
             — 100칸 와플 그림(10×10, 한 칸 = 1개). 오른쪽에 칸 수·이름 범례가 붙는다.
             같은 cells 순서로 두 장을 이어 쓰면 '공개' 효과(앞 장 묶음은 dim)
  diverge  : kicker, title, title_size(선택), rows[{label, tag, value(글자), v(숫자, 음수 가능)}], why(선택)
             — 0을 가운데 세로선으로 두고 플러스는 오른쪽(초록)·마이너스는 왼쪽(코랄)으로 뻗는 막대(예: 해마다 갈린
             1년 수익률). 길이는 실제 값에 비례(음수 쪽 폭은 가장 큰 손실에 맞춤), 값 글자는 0선 오른쪽에 붙는다.
  stack    : kicker, title, title_size(선택), rows[{label, value(오른쪽 굵은 글자), segs[{v(숫자), color(mute|green|
             coral|gold), text, small(선택, 아랫줄 작은 글자)}], note(선택)}], scale(선택, 막대 꽉 찬 값), why(선택)
             — 가로 누적 막대(예: 문턱까지는 빗금 회색 mute, 넘는 부분만 초록). 길이는 v/scale 비례
             (scale 생략 시 가장 긴 행 합계). answer 에 stack: rows 를 주면 정답 밑에 같은 막대가 붙는다.
  cols     : kicker, title, title_size(선택), cols[{label(막대 아래 글자), tag(그 밑 작은 글자, 선택), value(막대 위 글자),
             v(숫자), color(coral|green|gold)}], max(선택, 꽉 찬 높이의 값, 기본 가장 큰 v), line{v, text}(선택, 점선 기준선),
             height(선택, 그림 높이 px, 기본 560), tag_size(선택, 막대 밑 작은 글자 크기 px, 기본 26), why(선택)
             — 세로 막대(예: 금리별 '진 비율'). 막대가 7개 안팎일 때 가로 막대보다 덜 길다. 기준선 글자는 선 위 왼쪽.
  dots     : kicker, title, title_size(선택), groups[{label, value, n(점 개수), color}], note(선택, 작은 근거 글자), why(선택)
             — 점 하나 = 1번. 묶음마다 같은 크기 점을 n개 그대로 찍어 횟수 차이를 눈으로 보게 한다(예: 1,158번 vs 3번).
  line     : kicker, title, title_size(선택), line{points[{x(0~1, 시간 비율), v(숫자), label(값 글자), tag(점 옆 작은 글자,
             선택), at(글자 자리: up|down|left|right, 기본 up), dx·dy(글자 미세 이동 px, 선택), color(coral|green|gold|blue, 선택)}], base{v, text}(선택, 점선
             기준선), lo·hi(선택, 세로 범위), h(선택, 그림 높이 px, 기본 480)}, note(선택), why(선택)
             — 꺾은선(예: 산 뒤 올랐다가 빠진 흐름). 기준선 위 구간은 초록, 아래 구간은 코랄로 칠한다.
             answer 에 line: {...} 를 주면 정답 밑에 같은 그림이 붙는다.
  table    : kicker, title, title_size(선택), head[열 이름], rows[{cells[글자…], hl(true면 강조 줄)}], big_col(선택, 크게 쓸 열
             번호, 0부터, 기본 1), why(선택) — 줄무늬 표(예: 연봉별 실수령액). 첫 열은 왼쪽, 나머지는 오른쪽 정렬. 8줄까지.
  rank     : kicker, title, title_size(선택), h(선택, 줄 높이 px, 기본 650), split(선택, 여기까지 초록, 기본 50), rows[{pos(1~100, 앞에서
             몇 번째), label(굵은 글자), note(선택, 옆 작은 글자), hl(true면 강조)}], note(선택), why(선택)
             — 세로로 세운 100명 줄(위=맨 앞). 위치는 pos 에 비례하고, 글자가 붙으면 아래로 밀어 선으로 잇는다(예: 연봉 순서).
  updown   : kicker, title, title_size(선택), h(선택, 그림 높이 px, 기본 520), unit(선택, 오른쪽 위 작은 글자, 예: 단위 만 원),
             cols[{label(0선 옆 글자), value(막대 끝 글자), v(숫자, 음수 가능), hl(true면 강조)}], xname(선택, 가로축 설명), why(선택)
             — 0선에서 위(초록)·아래(코랄)로 뻗는 세로 막대. 시간 순서로 이득이 손해로 바뀌는 때를 보여 준다(예: 예금 갈아타기
             달마다 손익). 12칸까지. 이름표는 막대 반대쪽(0선 건너편)에 붙어 막대와 겹치지 않는다.
  bins     : kicker, title, title_size(선택), bh(선택, 칸 높이 px, 기본 34), cols[{label(아래 글자), value(위 글자), items[칸 글자…],
             color(coral|green|gold|blue|mute), hl(true면 이름표 강조)}], xname(선택, 가로축 설명), why(선택),
             inset(선택, 오른쪽 끝 기둥만 높을 때 왼쪽 위 빈자리에 넣는 설명 상자)
             — 칸 쌓기 분포 그림. 칸 하나 = 한 해(또는 한 번)이고 칸 안에 연도를 적는다(예: 1년 수익률 구간별로 몇 해였나).
  takeaway : title, checks[], foot, blog, quokka(선택)
answer 에 years{from, to, hl[강조할 연도], note(선택)} 를 주면 정답 밑에 연도 칸(한 줄 8칸)이 붙고 강조 연도만 금색이 된다.
  years 에 from/to 대신 list[[연도, 색(green|coral|hl), 글자(선택)]…] 를 주면 띄엄띄엄 있는 해를 색칠해 늘어놓고, per(선택)로
  한 줄 칸 수를 정한다(예: 4년마다 돌아오는 해 19번 중 오른 해·내린 해).
table 은 big_col 에 목록([1,2])을 줄 수 있고, row_h(선택, 줄 높이 px, 기본 69)로 줄이 적을 때 표를 키운다.
answer 에 receipt{title, rows[{label, value, minus(true면 빨간 글자)}], total{label, value}} 를 주면 정답 밑에 흰 종이
명세서 그림이 붙는다(예: 오른 월급에서 세금·보험료를 빼고 통장에 남는 돈).
answer 에 cal{cells(글자열, u=오름·d=내림, 5칸씩 한 주), note(선택)} 를 주면 정답 밑에 월~금 달력 그림이 붙는다.
color 에는 blue(국내 주식 앱의 '내림' 파랑)도 쓸 수 있다.
guess 의 drop 은 from/to 없이 pct 만 줘도 된다(큰 숫자 하나만 보여 줄 때).
guess 에 note 를 주면 보기 밑에 작은 글자로 비교 조건을 한 줄 붙인다(조건을 빼면 오답이 정답처럼 보일 때).
guess 의 drop 에 mid 를 주면 두 칩 사이 화살표 대신 그 글자를 쓴다(예: vs).
compare 에 top(px)을 주면 제목을 그만큼 내린다(아래 여백이 많이 남을 때).
compare·answer 에 tight: true 를 주면 막대 사이 간격을 줄인다(막대가 3개 이상이고 why 가 길 때).
2장은 넘기지 않은 사람에게 다시 뜨는 자리라, 그 장만 봐도 궁금해지게 쓴다.
"""
import html
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
QA = ROOT / "assets" / "quokka_a"

CSS = """
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Noto Sans CJK KR','Noto Sans KR','Noto Color Emoji',sans-serif;background:#000}
section.s{width:1080px;height:1350px;position:relative;overflow:hidden;padding:120px 92px 140px;display:flex;flex-direction:column}
.dark{background:radial-gradient(1200px 900px at 85% -10%,#24345f 0%,#16213e 55%,#101a33 100%);color:#fff6e6}
.light{background:radial-gradient(1100px 800px at 10% -10%,#fffdf8 0%,#fff3e0 60%,#ffe9cc 100%);color:#16213e}
.dark em{color:#ffc93c;font-style:normal}
.light em{color:#ff5e5b;font-style:normal}
.top{position:absolute;top:52px;left:92px;right:92px;display:flex;justify-content:space-between;align-items:center;font-size:30px;font-weight:700;opacity:.85}
.brand{padding:10px 22px;border-radius:40px;font-size:28px}
.dark .brand{background:rgba(255,246,230,.12)}
.light .brand{background:rgba(22,33,62,.08)}
.pg{font-size:28px;letter-spacing:2px}
.kicker{font-size:42px;font-weight:700;opacity:.8;margin-bottom:26px}
.title{font-size:80px;font-weight:900;line-height:1.22;letter-spacing:-2px;word-break:keep-all}
.big{font-size:150px;font-weight:900;line-height:1.08;letter-spacing:-5px;white-space:nowrap}
.sub{font-size:44px;font-weight:500;line-height:1.45;opacity:.9;word-break:keep-all}
.hint{position:absolute;bottom:64px;right:92px;font-size:36px;font-weight:700;opacity:.75}
.foot{position:absolute;bottom:58px;left:92px;right:92px;font-size:26px;line-height:1.5;opacity:.6;word-break:keep-all}
.q{position:absolute;right:56px;bottom:128px;height:360px}
.qs{position:absolute;right:60px;bottom:150px;height:340px}
.drop{display:flex;align-items:center;gap:24px;margin:26px 0 48px}
.chip{padding:20px 30px;border-radius:28px;font-size:54px;font-weight:900;white-space:nowrap}
.light .chip.a{background:#16213e;color:#fff6e6}
.light .chip.b{background:#ff5e5b;color:#fff}
.arrow{font-size:64px;font-weight:900}
.pct{font-size:96px;font-weight:900;color:#ff5e5b;letter-spacing:-3px;margin-bottom:24px}
.question{font-size:62px;font-weight:900;line-height:1.25;margin-bottom:34px;word-break:keep-all}
.opts{display:flex;flex-direction:column;gap:20px}
.opt{font-size:52px;font-weight:800;padding:20px 40px;border-radius:28px;border:5px solid currentColor}
.light .opt{background:#fff}
.dark .opt{background:rgba(255,255,255,.06)}
.label{display:inline-block;font-size:46px;font-weight:900;padding:14px 32px;border-radius:40px;margin-bottom:34px;align-self:flex-start}
.dark .label{background:#ffc93c;color:#16213e}
.light .label{background:#ff5e5b;color:#fff}
.tl{margin-top:90px;position:relative;height:190px}
.tl .line{position:absolute;top:60px;left:0;right:0;height:14px;border-radius:7px;background:linear-gradient(90deg,#ff5e5b,#ffc93c 60%,#22b573)}
.tl .dot{position:absolute;top:44px;width:46px;height:46px;border-radius:50%;background:#fff6e6;border:8px solid #16213e}
.light .tl .dot{background:#16213e;border-color:#fff3e0}
.tl .t{position:absolute;top:118px;font-size:36px;font-weight:800;white-space:nowrap}
.tl .m{position:absolute;top:-6px;font-size:30px;font-weight:700;opacity:.85;white-space:nowrap}
.emoji{font-size:150px;margin-bottom:10px}
.bars{display:flex;flex-direction:column;gap:54px;margin:64px 0 50px}
.bar .bl{font-size:44px;font-weight:800;margin-bottom:16px;display:flex;justify-content:space-between;align-items:baseline}
.bar .bl b{font-size:52px}
.bar .track{height:96px;border-radius:24px;position:relative}
.dark .bar .track{background:rgba(255,255,255,.08)}
.light .bar .track{background:rgba(22,33,62,.07)}
.bar .fill{height:100%;border-radius:24px;display:flex;align-items:center;justify-content:flex-end;padding-right:28px;font-size:46px;font-weight:900;color:#fff;min-width:210px}
.blue{background:#4a86f7}.coral{background:#ff5e5b}.green{background:#22b573}.gold{background:#ffb703}
.why{font-size:46px;font-weight:700;line-height:1.45;padding:30px 38px;border-radius:26px;word-break:keep-all}
.dark .why{background:rgba(255,201,60,.14)}
.light .why{background:rgba(255,94,91,.10)}
.checks{display:flex;flex-direction:column;gap:30px;margin-top:56px}
.check{font-size:62px;font-weight:900;padding:34px 40px;border-radius:30px;display:flex;gap:24px;align-items:center;word-break:keep-all}
.light .check{background:#fff;box-shadow:0 10px 0 rgba(22,33,62,.08)}
.dark .check{background:rgba(255,255,255,.08)}
.stairs{display:flex;align-items:flex-end;gap:16px;height:500px;margin:46px 0 40px}
.stp{display:flex;flex-direction:column;min-width:0}
.stp-top{font-size:38px;font-weight:900;text-align:center;margin-bottom:12px;white-space:nowrap}
.stp-box{flex:1;border-radius:26px 26px 10px 10px;display:flex;flex-direction:column;align-items:center;padding-top:26px;color:#fff}
.stp-box b{font-size:66px;font-weight:900;letter-spacing:-2px;line-height:1.1}
.stp-box span{font-size:48px;font-weight:700;opacity:.9;margin-top:6px;white-space:nowrap}
.blog{margin-top:auto;font-size:38px;font-weight:800;opacity:.85}
.grow{flex:1}
.pairs{display:flex;flex-direction:column;gap:18px;margin:30px 0 30px}
.pr{display:grid;grid-template-columns:200px 1fr;align-items:center;gap:18px}
.pr .pl{font-size:46px;font-weight:900;line-height:1.1;white-space:nowrap}
.pr .pl small{display:block;font-size:32px;font-weight:800;margin-top:6px}
.dark .pr .pl small{color:#ffc93c}.light .pr .pl small{color:#ff5e5b}
.pr .pb{display:flex;flex-direction:column;gap:6px}
.pr .row{display:flex;align-items:center;gap:16px;height:40px}
.pr .pbar{height:40px;border-radius:12px;min-width:14px}
.pr .pv{font-size:34px;font-weight:800;white-space:nowrap}
.legend{display:flex;gap:34px;font-size:34px;font-weight:800;margin-top:24px}
.legend i{display:inline-block;width:30px;height:30px;border-radius:8px;margin-right:12px;vertical-align:-4px}
.tight .bars{gap:16px;margin:24px 0 22px}
.tight .bar .track{height:80px}
.pairs+.why{font-size:40px}
.flow{display:flex;flex-direction:column;margin:40px 0 30px}
.fr{display:grid;grid-template-columns:1fr 150px 330px;align-items:center}
.fq{font-size:52px;font-weight:900;line-height:1.28;padding:34px 36px;border-radius:30px;word-break:keep-all;border:5px solid currentColor}
.dark .fq{background:rgba(255,255,255,.07)}
.light .fq{background:#fff}
.fa{display:flex;flex-direction:column;align-items:center;font-size:32px;font-weight:900;line-height:1}
.fa i{font-style:normal;font-size:60px;line-height:1;margin-top:4px}
.fd{display:grid;grid-template-columns:1fr 480px;align-items:center;height:118px}
.fd span{justify-self:center;font-size:34px;font-weight:900;display:flex;align-items:center;gap:12px}
.fd span i{font-style:normal;font-size:60px}
.fl{border-radius:28px;padding:26px 26px;color:#fff;word-break:keep-all}
.fl b{display:block;font-size:44px;font-weight:900;line-height:1.22}
.fl span{display:block;font-size:32px;font-weight:700;opacity:.92;margin-top:10px;line-height:1.3}
.fends{display:grid;grid-template-columns:1fr 1fr;gap:28px}
.fend{display:flex;flex-direction:column}
.fend .ft{align-self:center;font-size:34px;font-weight:900;margin-bottom:12px;display:flex;align-items:center;gap:10px}
.fend .ft i{font-style:normal;font-size:56px}
.fend .fl b{font-size:50px}
.flow+.why{font-size:40px}
.gridrow{display:flex;gap:44px;align-items:center;margin:44px 0 34px}
.wf{display:grid;grid-template-columns:repeat(10,1fr);gap:9px;width:560px;flex:none}
.wf i{display:block;aspect-ratio:1;border-radius:11px}
.dark .wf i.mute,.dark .lg-n.mute{background:rgba(255,246,230,.2)}
.light .wf i.mute,.light .lg-n.mute{background:rgba(22,33,62,.16)}
.wf i.dim,.lg.dim{opacity:.3}
.lgs{display:flex;flex-direction:column;gap:34px;min-width:0}
.lg{display:flex;flex-direction:column;gap:8px}
.lg-n{align-self:flex-start;font-size:60px;font-weight:900;line-height:1;padding:12px 22px;border-radius:20px;color:#fff;letter-spacing:-1px}
.dark .lg-n.mute{color:#fff6e6}.light .lg-n.mute{color:#16213e}
.lg-t{font-size:36px;font-weight:800;line-height:1.25;word-break:keep-all}
.dv{display:flex;flex-direction:column;gap:10px;margin:22px 0 30px}
.dvr{display:grid;grid-template-columns:250px 1fr;align-items:center;min-height:82px}
.dvl{font-size:44px;font-weight:900;line-height:1.05;white-space:nowrap}
.dvl small{display:block;font-size:29px;font-weight:800;margin-top:8px}
.dark .dvl small{color:#ffc93c}.light .dvl small{color:#ff5e5b}
.dvt{position:relative;height:82px}
.dvz{position:absolute;top:-10px;bottom:-10px;width:5px;margin-left:-2px;border-radius:3px}
.dark .dvz{background:rgba(255,246,230,.55)}.light .dvz{background:rgba(22,33,62,.45)}
.dvb{position:absolute;top:13px;height:56px;border-radius:14px}
.dvv{position:absolute;top:0;height:82px;display:flex;align-items:center;font-size:44px;font-weight:900;white-space:nowrap}
.dark .dvv.neg{color:#ff8a87}.light .dvv.neg{color:#e5413e}
.dvh{display:grid;grid-template-columns:250px 1fr;font-size:30px;font-weight:800;opacity:.7}
.dvh div{position:relative;height:36px}
.dvh span{position:absolute;transform:translateX(-50%);white-space:nowrap}
.stk{display:flex;flex-direction:column;gap:46px;margin:52px 0 44px}
.sk .skl{display:flex;justify-content:space-between;align-items:baseline;font-size:44px;font-weight:800;margin-bottom:16px}
.sk .skl b{font-size:56px;font-weight:900}
.dark .sk .skl b{color:#ffc93c}.light .sk .skl b{color:#ff5e5b}
.sk .skt{display:flex;height:118px;border-radius:24px;overflow:hidden}
.dark .sk .skt{background:rgba(255,255,255,.06)}.light .sk .skt{background:rgba(22,33,62,.05)}
.sk .sg{display:flex;flex-direction:column;align-items:center;justify-content:center;font-size:38px;font-weight:900;color:#fff;white-space:nowrap;line-height:1.12;text-align:center;overflow:hidden;min-width:0}
.sk .sg small{font-size:29px;font-weight:800;opacity:.9;margin-top:4px}
.dark .sk .sg.mute{background:repeating-linear-gradient(135deg,rgba(255,246,230,.24) 0 16px,rgba(255,246,230,.12) 16px 32px);color:#fff6e6}
.light .sk .sg.mute{background:repeating-linear-gradient(135deg,rgba(22,33,62,.17) 0 16px,rgba(22,33,62,.08) 16px 32px);color:#16213e}
.sk .skn{font-size:32px;font-weight:700;opacity:.75;margin-top:12px;word-break:keep-all}
.cw{position:relative;margin:50px 0 0;flex:none}
.cols{position:absolute;left:0;right:0;bottom:0;display:flex;align-items:flex-end;gap:18px;height:100%}
.col{flex:1 1 0;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;min-width:0;height:100%}
.col .cv{font-size:38px;font-weight:900;margin-bottom:10px;white-space:nowrap;letter-spacing:-1px}
.col .cb{width:100%;border-radius:18px 18px 6px 6px}
.cline{position:absolute;left:-14px;right:-14px;height:0;border-top:5px dashed}
.dark .cline{border-color:rgba(255,246,230,.55)}.light .cline{border-color:rgba(22,33,62,.45)}
.cline span{position:absolute;left:14px;bottom:10px;font-size:34px;font-weight:900;white-space:nowrap}
.cxs{display:flex;gap:18px;margin:16px 0 30px;padding-top:14px}
.dark .cxs{border-top:4px solid rgba(255,246,230,.35)}.light .cxs{border-top:4px solid rgba(22,33,62,.3)}
.cx{flex:1 1 0;min-width:0;text-align:center;font-size:36px;font-weight:900;line-height:1.1;white-space:nowrap;letter-spacing:-1px}
.cx small{display:block;font-size:26px;font-weight:800;margin-top:8px;white-space:normal;word-break:keep-all;line-height:1.2}
.dark .cx small{color:#ffc93c}.light .cx small{color:#ff5e5b}
.cal{margin-top:34px}
.cal .cr{display:grid;grid-template-columns:repeat(5,1fr);gap:14px;margin-bottom:14px}
.cal .ch{font-size:34px;font-weight:800;text-align:center;opacity:.75}
.cal .cc{height:100px;border-radius:24px;display:flex;align-items:center;justify-content:center;font-size:58px}
.cal .cc.u{background:rgba(255,94,91,.30)}.cal .cc.d{background:#4a86f7}
.light .cal .cc.u{background:rgba(255,94,91,.18)}
.rc{margin-top:46px;background:#fffdf8;color:#16213e;border-radius:26px 26px 0 0;padding:34px 46px 46px;position:relative}
.rc:after{content:'';position:absolute;left:0;right:0;bottom:-23px;height:24px;background:linear-gradient(135deg,#fffdf8 12px,transparent 0) 0 0/24px 24px repeat-x,linear-gradient(-135deg,#fffdf8 12px,transparent 0) 0 0/24px 24px repeat-x}
.light .rc{box-shadow:0 -4px 0 rgba(22,33,62,.12),0 0 0 3px rgba(22,33,62,.08)}
.rc .rt{font-size:36px;font-weight:800;text-align:center;opacity:.7;padding-bottom:20px;margin-bottom:14px;border-bottom:4px dashed rgba(22,33,62,.28)}
.rc .rr{display:flex;justify-content:space-between;align-items:baseline;font-size:46px;font-weight:700;padding:11px 0;white-space:nowrap}
.rc .rr b{font-weight:900}
.rc .rr.minus b{color:#e5413e}
.rc .rr.tot{margin-top:14px;padding-top:24px;border-top:4px dashed rgba(22,33,62,.28);font-size:52px;font-weight:900}
.rc .rr.tot b{font-size:66px;color:#149a5d;letter-spacing:-2px}
.tb{width:100%;border-collapse:separate;border-spacing:0;margin:30px 0 32px}
.tb th{font-size:33px;font-weight:800;opacity:.7;padding:0 30px 14px;text-align:right;white-space:nowrap}
.tb td{font-size:43px;font-weight:700;padding:0 30px;height:69px;text-align:right;white-space:nowrap}
.tb th:first-child,.tb td:first-child{text-align:left}
.tb td.bc{font-size:52px;font-weight:900;letter-spacing:-1px}
.tb tr td:first-child{border-radius:20px 0 0 20px}.tb tr td:last-child{border-radius:0 20px 20px 0}
.light .tb tbody tr:nth-child(odd) td{background:rgba(22,33,62,.055)}
.dark .tb tbody tr:nth-child(odd) td{background:rgba(255,246,230,.07)}
.light .tb tbody tr.hl td{background:#ff5e5b;color:#fff}
.dark .tb tbody tr.hl td{background:#ffc93c;color:#16213e}
.tb+.why{font-size:42px}
.note{font-size:32px;font-weight:700;opacity:.75;line-height:1.4;word-break:keep-all;margin-top:14px}
.dg{margin-top:44px}
.dg .dl{display:flex;justify-content:space-between;align-items:baseline;font-size:48px;font-weight:800;margin-bottom:18px}
.dg .dl b{font-size:76px;font-weight:900;letter-spacing:-2px;line-height:1}
.dg .dw{display:grid;grid-template-columns:repeat(52,12px);justify-content:space-between;row-gap:5px}
.dg .dw i{display:block;width:12px;height:12px;border-radius:50%}
.dots+.note,.dots+.why{margin-top:40px}
.lnw{position:relative;margin:56px 0 10px}
.lnw svg{position:absolute;inset:0;overflow:visible}
.lnw .lb{position:absolute;white-space:nowrap;font-size:46px;font-weight:900;line-height:1.1;letter-spacing:-1px}
.lnw .lb small{display:block;font-size:31px;font-weight:800;opacity:.75;margin-top:4px;letter-spacing:0}
.lnw .bt{position:absolute;right:0;font-size:32px;font-weight:800;opacity:.75;white-space:nowrap}
.rk{position:relative;margin:44px 0 38px;flex:none}
.rk svg{position:absolute;inset:0;overflow:visible}
.rk .rp{position:absolute;left:0;width:190px;text-align:right;font-size:40px;font-weight:900;line-height:1;white-space:nowrap;transform:translateY(-50%)}
.rk .rv{position:absolute;left:372px;font-size:46px;font-weight:900;line-height:1;letter-spacing:-1px;white-space:nowrap;transform:translateY(-50%)}
.rk .rv small{font-size:32px;font-weight:800;opacity:.75;margin-left:14px;letter-spacing:0}
.rk .rv.hl{padding:12px 24px;border-radius:20px;margin-left:-24px;background:#ff5e5b;color:#fff}
.dark .rk .rv.hl{background:#ffc93c;color:#16213e}.rk .rv.hl small{opacity:.9}
.rk+.why{font-size:40px}
.ud{position:relative;margin:56px 0 0;flex:none}
.ud .uz{position:absolute;left:-8px;right:-8px;height:5px;margin-top:-2px;border-radius:3px}
.dark .ud .uz{background:rgba(255,246,230,.6)}.light .ud .uz{background:rgba(22,33,62,.5)}
.ud .ub{position:absolute}.ud .ub.green{border-radius:16px 16px 0 0}.ud .ub.coral{border-radius:0 0 16px 16px}
.ud .uv{position:absolute;transform:translateX(-50%);font-size:40px;font-weight:900;line-height:46px;white-space:nowrap;letter-spacing:-1px}
.dark .ud .uv.neg{color:#ff8a87}.light .ud .uv.neg{color:#e5413e}
.dark .ud .uv.pos{color:#4fdc9c}.light .ud .uv.pos{color:#149a5d}
.ud .ul{position:absolute;transform:translateX(-50%);font-size:36px;font-weight:800;line-height:48px;white-space:nowrap;padding:0 12px;border-radius:14px}
.dark .ud .ul.hl{background:#ffc93c;color:#16213e}.light .ud .ul.hl{background:#16213e;color:#fff6e6}
.udh{display:flex;justify-content:space-between;font-size:32px;font-weight:800;opacity:.75;margin-top:30px}
.ud+.why{margin-top:44px}
.yrs{display:grid;grid-template-columns:repeat(8,1fr);gap:14px;margin-top:52px}
.yrs i{font-style:normal;height:84px;border-radius:20px;display:flex;align-items:center;justify-content:center;font-size:36px;font-weight:800}
.dark .yrs i{background:rgba(255,246,230,.12);color:rgba(255,246,230,.62)}
.light .yrs i{background:rgba(22,33,62,.09);color:rgba(22,33,62,.6)}
.yrs i.green{background:#22b573;color:#fff}.yrs i.coral{background:#ff5e5b;color:#fff}
.yrs i.hl{background:#ffc93c!important;color:#16213e!important;font-weight:900;font-size:44px;box-shadow:0 0 0 7px rgba(255,201,60,.3)}
.bn{display:flex;align-items:flex-end;gap:18px;margin-top:40px;flex:none}
.bn .bc1{flex:1 1 0;min-width:0;display:flex;flex-direction:column;align-items:stretch}
.bn .bn-v{font-size:50px;font-weight:900;text-align:center;margin-bottom:12px;letter-spacing:-1px;line-height:1}
.bn i{font-style:normal;display:flex;align-items:center;justify-content:center;border-radius:9px;margin-bottom:5px;font-size:25px;font-weight:800;color:#fff;line-height:1}
.bn i.gold{color:#16213e}
.dark .bn i.mute{background:rgba(255,246,230,.24);color:#fff6e6}.light .bn i.mute{background:rgba(22,33,62,.42)}
.bnx{display:flex;gap:18px;margin:8px 0 0;padding-top:14px;flex:none}
.dark .bnx{border-top:4px solid rgba(255,246,230,.35)}.light .bnx{border-top:4px solid rgba(22,33,62,.3)}
.bnx div{flex:1 1 0;min-width:0;text-align:center;font-size:35px;font-weight:900;line-height:1.15;white-space:nowrap;letter-spacing:-1px;padding:8px 0;border-radius:16px}
.bnx div.hl{background:#ffb703;color:#16213e}
.bnx+.why,.bnx+.note+.why{margin-top:32px}
.bn{position:relative}
.bn .why{position:absolute;left:0;top:0;width:calc(80% - 14px);font-size:42px;padding:28px 34px}
"""

GROW = "<div class='grow'></div>"

FIT_JS = """
document.querySelectorAll('.fit').forEach(el=>{
  let s=parseFloat(getComputedStyle(el).fontSize);
  const ps=getComputedStyle(el.parentElement);
  const max=el.parentElement.clientWidth - parseFloat(ps.paddingLeft) - parseFloat(ps.paddingRight) - (el.dataset.pad?parseFloat(el.dataset.pad):0);
  while(el.scrollWidth>max && s>40){s-=4;el.style.fontSize=s+'px'}
});
document.querySelectorAll('.foot').forEach(f=>{  // 작은 글씨가 길어지면 블로그 줄·쿼카를 위로
  const up=f.offsetHeight+58+16-140;
  if(up>0){const b=f.parentElement.querySelector('.blog'),q=f.parentElement.querySelector('.qs');
    if(b)b.style.marginBottom=up+'px'; if(q)q.style.bottom=(150+up)+'px'}
});
"""


def e(s):  # 강조 태그(<em>, <br>)만 살리고 나머지는 이스케이프
    t = html.escape(str(s or ""))
    for a, b in (("&lt;em&gt;", "<em>"), ("&lt;/em&gt;", "</em>"), ("&lt;br&gt;", "<br>")):
        t = t.replace(a, b)
    return t


def bars_html(bars):
    return "".join(
        f"<div class='bar'><div class='bl'><span>{e(b.get('label'))}</span><b>{e(b.get('value'))}</b></div>"
        f"<div class='track'><div class='fill {b.get('color', 'green')}' style='width:{max(0.2, min(1, float(b.get('ratio', 1)))) * 100}%'>"
        f"{e(b.get('tag'))}</div></div></div>" for b in bars)


def stack_html(rows, scale=None):
    tot = float(scale or max((sum(float(g.get("v", 0)) for g in r.get("segs", [])) for r in rows), default=1) or 1)
    out = []
    for r in rows:
        segs = "".join(
            f"<div class='sg {g.get('color', 'green')}' style='width:{float(g.get('v', 0)) / tot * 100:.2f}%'>"
            f"<span>{e(g.get('text'))}</span>" + (f"<small>{e(g.get('small'))}</small>" if g.get("small") else "")
            + "</div>" for g in r.get("segs", []))
        note = f"<div class='skn'>{e(r['note'])}</div>" if r.get("note") else ""
        out.append(f"<div class='sk'><div class='skl'><span>{e(r.get('label'))}</span><b>{e(r.get('value'))}</b></div>"
                   f"<div class='skt'>{segs}</div>{note}</div>")
    return f"<div class='stk'>{''.join(out)}</div>"


LINE_COLORS = {"coral": "#ff5e5b", "green": "#22b573", "gold": "#ffb703", "blue": "#4a86f7"}


def line_html(ln):
    W, H = 896, int(ln.get("h", 480))
    pts = ln.get("points", [])
    vs = [float(p.get("v", 0)) for p in pts] or [0]
    base = ln.get("base") or {}
    allv = vs + ([float(base["v"])] if "v" in base else [])
    lo, hi = float(ln.get("lo", min(allv))), float(ln.get("hi", max(allv)))
    rng = (hi - lo) or 1

    def xy(p):
        return 30 + float(p.get("x", 0)) * (W - 60), H - (float(p.get("v", 0)) - lo) / rng * H
    xs = [xy(p) for p in pts]
    path = " ".join(f"{x:.1f},{y:.1f}" for x, y in xs)
    svg = ""
    if "v" in base and xs:
        by = H - (float(base["v"]) - lo) / rng * H
        area = f"{xs[0][0]:.1f},{by:.1f} {path} {xs[-1][0]:.1f},{by:.1f}"
        uid = f"c{abs(hash(path)) % 10 ** 8}"
        svg += (f"<clipPath id='{uid}u'><rect x='0' y='-20' width='{W}' height='{by + 20:.1f}'/></clipPath>"
                f"<clipPath id='{uid}d'><rect x='0' y='{by:.1f}' width='{W}' height='{H + 40 - by:.1f}'/></clipPath>"
                f"<polygon points='{area}' fill='#22b573' opacity='.30' clip-path='url(#{uid}u)'/>"
                f"<polygon points='{area}' fill='#ff5e5b' opacity='.38' clip-path='url(#{uid}d)'/>"
                f"<line x1='0' x2='{W}' y1='{by:.1f}' y2='{by:.1f}' stroke='currentColor' stroke-width='4' "
                f"stroke-dasharray='14 12' opacity='.55'/>")
    svg += (f"<polyline points='{path}' fill='none' stroke='currentColor' stroke-width='10' "
            f"stroke-linejoin='round' stroke-linecap='round'/>")
    labs = ""
    for p, (x, y) in zip(pts, xs):
        c = LINE_COLORS.get(p.get("color", ""), "currentColor")
        svg += f"<circle cx='{x:.1f}' cy='{y:.1f}' r='17' fill='{c}' stroke='currentColor' stroke-width='6'/>"
        tf = {"up": (x, y - 30, "-50%,-100%"), "down": (x, y + 30, "-50%,0"), "left": (x - 34, y, "-100%,-50%"),
              "right": (x + 34, y, "0,-50%")}[p.get("at", "up")]
        tag = f"<small>{e(p['tag'])}</small>" if p.get("tag") else ""
        labs += (f"<div class='lb' style='left:{tf[0] + float(p.get('dx', 0)):.0f}px;top:{tf[1] + float(p.get('dy', 0)):.0f}px;transform:translate({tf[2]})'>"
                 f"{e(p.get('label'))}{tag}</div>")
    if base.get("text"):
        labs += f"<div class='bt' style='top:{H - (float(base['v']) - lo) / rng * H - 50:.0f}px'>{e(base['text'])}</div>"
    return f"<div class='lnw' style='width:{W}px;height:{H}px'><svg viewBox='0 0 {W} {H}'>{svg}</svg>{labs}</div>"


def rank_html(s):
    W, H, X = 896, int(s.get("h", 650)), 246  # X = 줄(막대)의 가운데
    gap = 58
    rows = sorted(s.get("rows", []), key=lambda r: float(r.get("pos", 0)))
    ys = [(float(r.get("pos", 0)) - .5) / 100 * H for r in rows]
    need = [gap + (15 if i and (rows[i].get("hl") or rows[i - 1].get("hl")) else 0) for i in range(len(rows))]
    lab = []
    for y, g in zip(ys, need):  # 글자끼리 겹치지 않게 아래로 민다(강조 칩 위아래는 조금 더)
        lab.append(max(y, lab[-1] + g) if lab else max(y, 0))
    if lab and lab[-1] > H:  # 끝을 넘으면 뒤에서부터 다시 올린다
        lab[-1] = H
        for i in range(len(lab) - 2, -1, -1):
            lab[i] = min(lab[i], lab[i + 1] - need[i + 1])
    split = float(s.get("split", 50))
    svg = "".join(f"<rect x='{X - 22}' y='{(i + .16) / 100 * H:.1f}' width='44' height='{H / 100 * .68:.1f}' rx='2.4' "
                  f"fill='{'#22b573' if i < split else 'currentColor'}' opacity='{1 if i < split else .28}'/>"
                  for i in range(100))
    out = ""
    for r, y, ly in zip(rows, ys, lab):
        hl = " hl" if r.get("hl") else ""
        svg += (f"<polyline points='{X + 26},{y:.1f} {X + 58},{y:.1f} {X + 88},{ly:.1f} {X + 108},{ly:.1f}' fill='none' "
                f"stroke='currentColor' stroke-width='4' opacity='{.9 if hl else .45}'/>")
        note = f"<small>{e(r['note'])}</small>" if r.get("note") else ""
        svg += (f"<polyline points='{X - 26},{y:.1f} {X - 34},{y:.1f} {X - 44},{ly:.1f} {X - 50},{ly:.1f}' fill='none' "
                f"stroke='currentColor' stroke-width='4' opacity='{.9 if hl else .45}'/>")
        out += (f"<div class='rp' style='top:{ly:.0f}px'>{float(r.get('pos', 0)):g}번째</div>"
                f"<div class='rv{hl}' style='top:{ly:.0f}px'>{e(r.get('label'))}{note}</div>")
    return f"<div class='rk' style='width:{W}px;height:{H}px'><svg viewBox='0 0 {W} {H}'>{svg}</svg>{out}</div>"


def updown_html(s):
    W, H = 896, int(s.get("h", 520))
    cl = s.get("cols", [])
    vs = [float(c.get("v", 0)) for c in cl] or [0]
    up, dn = max(0.0, max(vs)), max(0.0, -min(vs))
    pad = 56  # 막대 끝 값 글자 자리
    top_pad = pad if up > 0 else 64  # 전부 마이너스면 0선 위는 이름표 자리
    unit = (H - top_pad - pad * (dn > 0)) / ((up + dn) or 1)
    z = top_pad + up * unit
    step = W / max(1, len(cl))
    bw = min(96, step - 14)
    out = ""
    for i, (c, v) in enumerate(zip(cl, vs)):
        cx, h = step * (i + .5), max(4, abs(v) * unit)
        hl = " hl" if c.get("hl") else ""
        if v >= 0:
            bar, vy, ly, k, sg = z - h, z - h - 52, z + 12, "green", "pos"
        else:
            bar, vy, ly, k, sg = z, z + h + 6, z - 60, "coral", "neg"
        out += (f"<div class='ub {k}' style='left:{cx - bw / 2:.1f}px;width:{bw:.1f}px;top:{bar:.1f}px;height:{h:.1f}px'></div>"
                f"<div class='uv {sg}' style='left:{cx:.1f}px;top:{vy:.1f}px'>{e(c.get('value'))}</div>"
                f"<div class='ul{hl}' style='left:{cx:.1f}px;top:{ly:.1f}px'>{e(c.get('label'))}</div>")
    head = (f"<div class='udh'><span>{e(s.get('xname'))}</span><span>{e(s.get('unit'))}</span></div>"
            if s.get("xname") or s.get("unit") else "")
    return f"{head}<div class='ud' style='width:{W}px;height:{H}px'>{out}<div class='uz' style='top:{z:.1f}px'></div></div>"


def top(n, total):
    return f"<div class='top'><span class='brand'>🌱 주식농사</span><span class='pg'>{n} / {total}</span></div>"


def slide(s, n, total):
    k = s["type"]
    hint = "" if n == total else f"<div class='hint'>{e(s.get('hint') or '넘기기 👉')}</div>"
    if k == "hook":
        q = ""
        if s.get("quokka") and (QA / f"{s['quokka']}.webp").exists():
            q = f"<img class='q' src='{(QA / (s['quokka'] + '.webp')).as_uri()}'>"
        body = (f"<div class='grow' style='flex:.22'></div><div class='kicker'>{e(s.get('kicker'))}</div>"
                f"<div class='title'>{e(s.get('title'))}</div>"
                f"<div class='big' style='margin-top:44px;font-size:112px;white-space:normal;word-break:keep-all;max-width:640px;line-height:1.15'>{e(s.get('big'))}</div>{q}")
    elif k == "guess":
        d = s.get("drop")
        drop = ""
        if d:
            drop = f"<div class='pct'>{e(d.get('pct'))}</div>"
            if d.get("from") and d.get("to"):
                drop += (f"<div class='drop'><span class='chip a'>{e(d['from'])}</span>"
                         f"<span class='arrow'>{e(d.get('mid') or '→')}</span><span class='chip b'>{e(d['to'])}</span></div>")
        opts = "".join(f"<div class='opt'>{e(o)}</div>" for o in s.get("options", []))
        nt = f"<div class='sub' style='margin-top:30px;font-size:34px'>{e(s['note'])}</div>" if s.get("note") else ""
        body = (f"<div class='grow' style='flex:.12'></div><div class='kicker'>{e(s.get('kicker'))}</div>{drop}"
                f"<div class='question'>{e(s.get('question'))}</div><div class='opts'>{opts}</div>{nt}{GROW}")
    elif k == "answer":
        tl = ""
        t = s.get("timeline")
        if t:
            mids = t.get("mid", [])
            marks = "".join(
                f"<div class='dot' style='left:calc({float(m.get('pos', (i + 1) / (len(mids) + 1))) * 100}% - 23px)'></div>"
                f"<div class='m' style='left:max(0px,calc({float(m.get('pos', (i + 1) / (len(mids) + 1))) * 100}% - 110px))'>{e(m.get('label'))}</div>"
                for i, m in enumerate(mids))
            tl = (f"<div class='tl'><div class='line'></div><div class='dot' style='left:-8px'></div>"
                  f"<div class='dot' style='right:-8px'></div>{marks}"
                  f"<div class='t' style='left:0'>{e(t.get('from'))}</div>"
                  f"<div class='t' style='right:0'>{e(t.get('to'))}</div></div><div class='grow'></div>")
        if not tl and s.get("stack"):
            tl = stack_html(s["stack"], s.get("scale")) + "<div class='grow'></div>"
        if not tl and s.get("line"):
            nt = f"<div class='note' style='margin-top:44px'>{e(s['line']['note'])}</div>" if s["line"].get("note") else ""
            tl = line_html(s["line"]) + nt + "<div class='grow'></div>"
        if not tl and s.get("cal"):
            c = s["cal"]
            head = "".join(f"<div class='ch'>{d}</div>" for d in "월화수목금")
            cells = "".join(f"<div class='cc {x}'>{'😨' if x == 'd' else '🙂'}</div>" for x in c.get("cells", "") if x in "ud")
            nt = f"<div class='note'>{e(c['note'])}</div>" if c.get("note") else ""
            tl = f"<div class='cal'><div class='cr'>{head}</div><div class='cr'>{cells}</div>{nt}</div><div class='grow'></div>"
        if not tl and s.get("receipt"):
            r = s["receipt"]
            rr = "".join(f"<div class='rr{' minus' if x.get('minus') else ''}'><span>{e(x.get('label'))}</span>"
                         f"<b>{e(x.get('value'))}</b></div>" for x in r.get("rows", []))
            t0 = r.get("total") or {}
            tl = (f"<div class='rc'><div class='rt'>{e(r.get('title'))}</div>{rr}"
                  f"<div class='rr tot'><span>{e(t0.get('label'))}</span><b>{e(t0.get('value'))}</b></div></div>"
                  f"<div class='grow'></div>")
        if not tl and s.get("years"):
            y = s["years"]
            hl = {int(v) for v in y.get("hl", [])}
            if y.get("list"):  # 띄엄띄엄 있는 해: [연도, 색, 글자(선택)] 목록
                cells = "".join(f"<i class='{c[1]}'>{e(c[2]) if len(c) > 2 else f'’{int(c[0]) % 100:02d}'}</i>"
                                for c in y["list"])
            else:
                cells = "".join(f"<i class='{'hl' if v in hl else ''}'>’{v % 100:02d}</i>"
                                for v in range(int(y["from"]), int(y["to"]) + 1))
            nt = f"<div class='note' style='margin-top:30px'>{e(y['note'])}</div>" if y.get("note") else ""
            per = f" style='grid-template-columns:repeat({int(y['per'])},1fr)'" if y.get("per") else ""
            tl = f"<div class='yrs'{per}>{cells}</div>{nt}<div class='grow'></div>"
        if not tl and s.get("bars"):
            tl = (f"<div class='{'tight' if s.get('tight') else ''}'><div class='bars'>{bars_html(s['bars'])}</div></div>"
                  f"<div class='grow'></div>")
        body = (f"<div class='grow' style='flex:.55'></div><span class='label'>{e(s.get('label'))}</span>"
                f"<div class='big fit'>{e(s.get('big'))}</div>"
                f"<div class='sub' style='margin-top:30px'>{e(s.get('sub'))}</div>{tl or GROW}")
    elif k == "twist":
        body = (f"<div class='grow' style='flex:.5'></div><div class='kicker'>{e(s.get('kicker'))}</div>"
                f"<div class='title'>{e(s.get('title'))}</div>"
                f"<div class='emoji' style='margin-top:60px'>{e(s.get('emoji'))}</div>"
                f"<div class='big fit'><em>{e(s.get('big'))}</em></div>"
                f"<div class='sub' style='margin-top:26px'>{e(s.get('sub'))}</div><div class='grow'></div>")
    elif k == "compare":
        bars = bars_html(s.get("bars", []))
        body = (f"<div class='{'tight' if s.get('tight') else ''}' style='margin-top:{int(s.get('top', 0))}px'><div class='title' style='font-size:68px'>{e(s.get('title'))}</div>"
                f"<div class='sub' style='margin-top:18px'>{e(s.get('sub'))}</div>"
                f"<div class='bars'>{bars}</div><div class='why'>{e(s.get('why'))}</div></div>")
    elif k == "steps":
        st = s.get("steps", [])
        n_st = max(1, len(st))
        tot = sum(float(x.get("w", 1)) for x in st) or 1
        lo = float(s.get("base", 0.5))
        cols = "".join(
            f"<div class='stp' style='flex:{float(x.get('w', 1)) / tot:.4f} 1 0;"
            f"height:{(lo + (1 - lo) * (i / (n_st - 1) if n_st > 1 else 1)) * 100:.1f}%'>"
            f"<div class='stp-top'>{e(x.get('top'))}</div>"
            f"<div class='stp-box {x.get('color', 'green')}'><b>{e(x.get('label'))}</b>"
            f"<span>{e(x.get('note'))}</span></div></div>"
            for i, x in enumerate(st))
        body = (f"<div class='grow' style='flex:.2'></div><div class='kicker'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 72))}px'>{e(s.get('title'))}</div>"
                f"<div class='stairs'>{cols}</div><div class='why'>{e(s.get('why'))}</div>{GROW}")
    elif k == "pairs":
        lg = s.get("legend") or ["", ""]
        legend = (f"<div class='legend'><span><i class='green'></i>{e(lg[0])}</span>"
                  f"<span><i class='coral'></i>{e(lg[1] if len(lg) > 1 else '')}</span></div>")

        def pbar(x, color):
            w = max(0.02, min(1, float(x.get("ratio", 1)))) * 100
            return (f"<div class='row'><div class='pbar {color}' style='width:calc((100% - 230px) * {w / 100:.4f})'></div>"
                    f"<span class='pv'>{e(x.get('value'))}</span></div>")
        rows = "".join(
            f"<div class='pr'><div class='pl'>{e(r.get('label'))}<small>{e(r.get('tag'))}</small></div>"
            f"<div class='pb'>{pbar(r.get('a', {}), 'green')}{pbar(r.get('b', {}), 'coral')}</div></div>"
            for r in s.get("rows", []))
        body = (f"<div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"{legend}<div class='pairs'>{rows}</div><div class='why'>{e(s.get('why'))}</div>")
    elif k == "flow":
        def leaf(x):
            return (f"<div class='fl {x.get('color', 'green')}'><b>{e(x.get('text'))}</b>"
                    + (f"<span>{e(x.get('note'))}</span>" if x.get("note") else "") + "</div>")
        parts = []
        st = s.get("steps", [])
        for i, x in enumerate(st):
            ex = x.get("exit")
            if ex:
                parts.append(f"<div class='fr'><div class='fq'>{e(x.get('q'))}</div>"
                             f"<div class='fa'>{e(ex.get('tag'))}<i>→</i></div>{leaf(ex)}</div>")
            else:
                parts.append(f"<div class='fq'>{e(x.get('q'))}</div>")
            if i < len(st) - 1 or s.get("ends"):
                parts.append(f"<div class='fd'><span><i>↓</i>{e(x.get('go', ''))}</span></div>")
        ends = s.get("ends") or []
        if ends:
            if parts and parts[-1].startswith("<div class='fd'>"):
                parts.pop()
            cells = "".join(f"<div class='fend'><div class='ft'><i>↓</i>{e(x.get('tag'))}</div>{leaf(x)}</div>"
                            for x in ends)
            parts.append(f"<div class='fends' style='margin-top:18px'>{cells}</div>")
        why = f"<div class='why'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.12'></div><div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"<div class='flow'>{''.join(parts)}</div>{why}{GROW}")
    elif k == "grid":
        cl = s.get("cells", [])
        cells = "".join(f"<i class='{c.get('color', 'mute')}{' dim' if c.get('dim') else ''}'></i>"
                        for c in cl for _ in range(int(c.get("n", 0))))
        lgs = "".join(f"<div class='lg{' dim' if c.get('dim') else ''}'><span class='lg-n {c.get('color', 'mute')}'>"
                      f"{int(c.get('n', 0))}</span><span class='lg-t'>{e(c.get('label'))}</span></div>" for c in cl)
        lab = f"<span class='label'>{e(s['label'])}</span>" if s.get("label") else ""
        kick = f"<div class='kicker' style='margin-bottom:18px'>{e(s['kicker'])}</div>" if s.get("kicker") else ""
        sub = f"<div class='sub' style='margin-top:22px'>{e(s['sub'])}</div>" if s.get("sub") else ""
        why = f"<div class='why'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.3'></div>{lab}{kick}"
                f"<div class='big fit' style='font-size:{int(s.get('big_size', 130))}px'>{e(s.get('big'))}</div>{sub}"
                f"<div class='gridrow'><div class='wf'>{cells}</div><div class='lgs'>{lgs}</div></div>{why}{GROW}")
    elif k == "diverge":
        rows = s.get("rows", [])
        vals = [float(r.get("v", 0)) for r in rows] or [0]
        neg = max(0.0, -min(vals))
        pos = max(0.0, max(vals))
        rng = (neg + pos) or 1
        room = int(s.get("room", 230))  # 값 글자 자리(px)
        z = neg / rng

        def at(f):
            return f"calc((100% - {room}px) * {f:.4f})"
        out = []
        for r in rows:
            v = float(r.get("v", 0))
            if v >= 0:
                bar = f"<div class='dvb green' style='left:{at(z)};width:{at(v / rng)}'></div>"
                txt = f"<div class='dvv' style='left:calc({at(z + v / rng)} + 16px)'>{e(r.get('value'))}</div>"
            else:
                bar = f"<div class='dvb coral' style='left:{at(z + v / rng)};width:{at(-v / rng)}'></div>"
                txt = f"<div class='dvv neg' style='left:calc({at(z)} + 18px)'>{e(r.get('value'))}</div>"
            out.append(f"<div class='dvr'><div class='dvl'>{e(r.get('label'))}<small>{e(r.get('tag'))}</small></div>"
                       f"<div class='dvt'><div class='dvz' style='left:{at(z)}'></div>{bar}{txt}</div></div>")
        head = (f"<div class='dvh'><i></i><div><span style='left:{at(z)}'>0</span></div></div>")
        why = f"<div class='why'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.12'></div><div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"<div class='dv'>{head}{''.join(out)}</div>{why}{GROW}")
    elif k == "stack":
        why = f"<div class='why'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.15'></div><div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"{stack_html(s.get('rows', []), s.get('scale'))}{why}{GROW}")
    elif k == "cols":
        cl = s.get("cols", [])
        H = int(s.get("height", 560))
        mx = float(s.get("max") or max((float(c.get("v", 0)) for c in cl), default=1) or 1)
        plot = H - 62  # 막대 위 값 글자 자리
        bars = "".join(
            f"<div class='col'><div class='cv'>{e(c.get('value'))}</div>"
            f"<div class='cb {c.get('color', 'green')}' style='height:{max(6, float(c.get('v', 0)) / mx * plot):.0f}px'></div></div>"
            for c in cl)
        ln = s.get("line")
        line = ""
        if ln:
            line = (f"<div class='cline' style='bottom:{float(ln.get('v', 0)) / mx * plot:.0f}px'>"
                    f"<span>{e(ln.get('text'))}</span></div>")
        tsz = f" style='font-size:{int(s['tag_size'])}px'" if s.get("tag_size") else ""
        xs = "".join(f"<div class='cx'>{e(c.get('label'))}" + (f"<small{tsz}>{e(c['tag'])}</small>" if c.get("tag") else "")
                     + "</div>" for c in cl)
        why = f"<div class='why'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.12'></div><div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"<div class='cw' style='height:{H}px'><div class='cols'>{bars}</div>{line}</div>"
                f"<div class='cxs'>{xs}</div>{why}{GROW}")
    elif k == "dots":
        gs = "".join(
            f"<div class='dg'><div class='dl'><span>{e(g.get('label'))}</span><b>{e(g.get('value'))}</b></div>"
            f"<div class='dw'>{('<i class=' + chr(39) + g.get('color', 'blue') + chr(39) + '></i>') * int(g.get('n', 0))}</div></div>"
            for g in s.get("groups", []))
        note = f"<div class='note'>{e(s['note'])}</div>" if s.get("note") else ""
        why = f"<div class='why'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.12'></div><div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"<div class='dots'>{gs}</div>{note}{why}{GROW}")
    elif k == "line":
        note = f"<div class='note' style='margin-top:44px'>{e(s['note'])}</div>" if s.get("note") else ""
        why = f"<div class='why' style='margin-top:40px'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.12'></div><div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"{line_html(s.get('line') or {})}{note}{why}{GROW}")
    elif k == "table":
        bc = s.get("big_col", 1)
        bc = {int(x) for x in (bc if isinstance(bc, list) else [bc])}
        rh = f" style='height:{int(s['row_h'])}px'" if s.get("row_h") else ""
        th = "".join(f"<th>{e(x)}</th>" for x in s.get("head", []))
        trs = "".join(
            f"<tr class='{'hl' if r.get('hl') else ''}'>"
            + "".join(f"<td class='{'bc' if i in bc else ''}'{rh}>{e(c)}</td>" for i, c in enumerate(r.get("cells", [])))
            + "</tr>" for r in s.get("rows", []))
        why = f"<div class='why'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.8'></div><div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"<table class='tb'><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>{why}{GROW}")
    elif k == "rank":
        note = f"<div class='note'>{e(s['note'])}</div>" if s.get("note") else ""
        why = f"<div class='why'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.12'></div><div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"{rank_html(s)}{note}{why}{GROW}")
    elif k == "updown":
        why = f"<div class='why'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.12'></div><div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"{updown_html(s)}{why}{GROW}")
    elif k == "bins":
        bh = int(s.get("bh", 34))
        cl = s.get("cols", [])
        cs = "".join(
            f"<div class='bc1'><div class='bn-v'>{e(c.get('value'))}</div>"
            + "".join(f"<i class='{c.get('color', 'mute')}' style='height:{bh}px'>{e(x)}</i>" for x in c.get("items", []))
            + "</div>" for c in cl)
        xs = "".join(f"<div class='{'hl' if c.get('hl') else ''}'>{e(c.get('label'))}</div>" for c in cl)
        ins = f"<div class='why'>{e(s['inset'])}</div>" if s.get("inset") else ""
        xn = f"<div class='note' style='margin-top:10px;font-size:29px'>{e(s['xname'])}</div>" if s.get("xname") else ""
        why = f"<div class='why'>{e(s['why'])}</div>" if s.get("why") else ""
        body = (f"<div class='grow' style='flex:.12'></div><div class='kicker' style='margin-bottom:14px'>{e(s.get('kicker'))}</div>"
                f"<div class='title' style='font-size:{int(s.get('title_size', 68))}px'>{e(s.get('title'))}</div>"
                f"<div class='bn'>{ins}{cs}</div><div class='bnx'>{xs}</div>{xn}{why}{GROW}")
    elif k == "takeaway":
        checks ="".join(f"<div class='check'>✅ <span>{e(c)}</span></div>" for c in s.get("checks", []))
        blog = f"<div class='blog'>📎 {e(s['blog'])}</div>" if s.get("blog") else ""
        if s.get("quokka") and (QA / f"{s['quokka']}.webp").exists():
            blog += f"<img class='qs' src='{(QA / (s['quokka'] + '.webp')).as_uri()}'>"
        body = (f"<div class='grow' style='flex:.15'></div><div class='title'>{e(s.get('title'))}</div>"
                f"<div class='checks'>{checks}</div>{blog}"
                f"<div class='foot'>{e(s.get('foot'))}</div>")
    else:
        raise ValueError(f"모르는 슬라이드 종류: {k}")
    return f"<section class='s {s['theme']}'>{top(n, total)}{body}{hint}</section>"


def render(spec, out_dir: Path):
    sl = spec["slides"]
    for i, s in enumerate(sl):
        s.setdefault("theme", "dark" if i % 2 == 0 else "light")
    doc = ("<!doctype html><html lang='ko'><head><meta charset='utf-8'><style>" + CSS + "</style></head><body>"
           + "".join(slide(s, i + 1, len(sl)) for i, s in enumerate(sl)) + "</body></html>")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "carousel.html").write_text(doc, encoding="utf-8")
    paths = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1080, "height": 1350})
        pg.goto((out_dir / "carousel.html").resolve().as_uri())
        pg.wait_for_timeout(900)
        pg.evaluate(FIT_JS)
        for i, el in enumerate(pg.locator("section.s").all(), 1):
            path = out_dir / f"{i:02d}.png"
            el.screenshot(path=str(path))
            paths.append(path)
        b.close()
    return paths


if __name__ == "__main__":
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    for p in render(spec, Path(sys.argv[2])):
        print(p)

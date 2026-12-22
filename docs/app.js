(() => {
'use strict';

/* ---------- 유틸 ---------- */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const LS = {
  get(k, d) { try { const v = localStorage.getItem('13f.' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('13f.' + k, JSON.stringify(v)); } catch { /* 저장 불가 환경은 무시 */ } },
};
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const norm = t => String(t || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
const usd = n => n >= 1e9 ? '$' + (n / 1e9).toFixed(1) + 'B' : n >= 1e6 ? '$' + Math.round(n / 1e6) + 'M' : '$' + Math.round(n / 1e3) + 'K';
const px = n => '$' + n.toFixed(2);
const sgn = (n, d = 0) => (n > 0 ? '+' : '') + n.toFixed(d) + '%';
const qty = n => n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : n >= 1e3 ? Math.round(n / 1e3) + 'K' : String(n);
/* 등락 표시: 한국식(상승 빨강, 하락 파랑). 색만으로 구분하지 않도록 삼각형과 부호도 함께 쓴다. */
const r1 = n => Math.round(n * 10) / 10;
const chgCls = n => (r1(n) > 0 ? 'up' : r1(n) < 0 ? 'dn' : 'flat');
const arrow = n => (r1(n) > 0 ? '▲' : r1(n) < 0 ? '▼' : '');
const chgTag = n => `<span class="${chgCls(n)}">${arrow(n)}${Math.abs(r1(n)).toFixed(1)}%</span>`;
const priceOf = t => (t && S.prices[t]) || null;
const dayChg = p => (p && p.prev ? (p.last / p.prev - 1) * 100 : null);
const mdDate = s => (s ? `${+s.slice(5, 7)}/${+s.slice(8, 10)}` : '');
const TAGS = { value: '가치', growth: '성장', activist: '행동주의', macro: '매크로', concentrated: '집중투자', contrarian: '역발상', quality: '우량주' };
const PAGE = 60;

/* ---------- 상태 ---------- */
const S = {
  invs: [], secs: {}, prices: {}, co: {}, sel: new Set(), tagsOn: new Set(), generated: '',
  mine: LS.get('mine', []),
  f: Object.assign({ nasdaq: false, mine: false, notMine: false, min: 2, sort: 'n', q: '' }, LS.get('f', {})),
  invQ: '', shown: PAGE, rowsByC: new Map(), tickerIdx: new Map(),
};

/* ---------- 변화 판정 ---------- */
const SPLITS = [2, 3, 4, 5, 6, 8, 10, 15, 20, 25, 30, 40, 50];
const SPLIT_ALL = [...SPLITS, ...SPLITS.map(x => 1 / x)];
function status(sh, prev, hasPrev, sr = 1) {
  if (!hasPrev) return { k: 'same' };
  if (prev == null) return { k: 'new' };
  const r = sh / (prev * sr);           // 분할이 있었다면 비율을 보정해서 비교
  const split = sr !== 1;
  if (r > 1.03) return { k: 'up', pct: (r - 1) * 100, split };   // 3% 이하는 리밸런싱 잡음으로 보고 유지 처리
  if (r < 0.97) return { k: 'down', pct: (r - 1) * 100, split };
  return { k: 'same', split };
}
/* 한 종목을 가진 투자자 대부분이 같은 분할 비율(2배, 10배 등)로 바뀌었으면 주식 분할로 본다. */
function detectSplits() {
  const rat = {}; S.split = {};
  for (const inv of S.invs) {
    if (inv.stale || !inv.prevPeriod) continue;
    for (const [c, [sh]] of Object.entries(inv.holdings)) {
      const p = inv.prev[c];
      if (p && p[0] > 0) (rat[c] ||= []).push(sh / p[0]);
    }
  }
  for (const [c, arr] of Object.entries(rat)) {
    if (arr.length < 3) continue;
    arr.sort((a, b) => a - b);
    const med = arr[Math.floor(arr.length / 2)];
    const hit = SPLIT_ALL.find(s => Math.abs(med / s - 1) < 0.02);
    if (!hit) continue;
    const near = arr.filter(r => Math.abs(r / hit - 1) < 0.02).length;
    if (near >= Math.max(3, Math.ceil(arr.length * 0.6))) S.split[c] = hit;
  }
}

/* ---------- 집계 ---------- */
function computeRows() {
  const sel = S.invs.filter(i => S.sel.has(i.id));
  const map = new Map();
  sel.forEach((inv, idx) => {
    const hasPrev = !!inv.prevPeriod;
    for (const [c, [sh, val]] of Object.entries(inv.holdings)) {
      const p = inv.prev[c];
      let r = map.get(c); if (!r) map.set(c, r = { c, holders: [], sold: [], total: 0 });
      r.holders.push({ idx, inv, sh, val, w: val / inv.total, prevSh: p ? p[0] : null, st: status(sh, p ? p[0] : null, hasPrev, S.split[c] || 1) });
      r.total += val;
    }
    if (hasPrev) for (const c of Object.keys(inv.prev)) {
      if (c in inv.holdings) continue;
      let r = map.get(c); if (!r) map.set(c, r = { c, holders: [], sold: [], total: 0 });
      r.sold.push({ idx, inv, prevSh: inv.prev[c][0] });
    }
  });
  for (const r of map.values()) {
    r.n = r.holders.length;
    r.buy = r.holders.filter(h => h.st.k === 'up' || h.st.k === 'new').length;
    r.cut = r.holders.filter(h => h.st.k === 'down').length + r.sold.length;
  }
  S.rowsByC = map;
  return { map, sel };
}
const mineSet = () => new Set(S.mine.map(norm));
const isMine = c => { const t = S.secs[c] && S.secs[c].t; return !!t && mineSet().has(norm(t)); };

/* ---------- 공통 종목 목록 ---------- */
function rowPx(s) {
  const p = priceOf(s.t); if (!p) return '';
  const d = dayChg(p);
  return `<span class="px"><b>${px(p.last)}</b>${d == null ? '' : ' ' + chgTag(d)}</span>`;
}
function renderOverlap() {
  const { map, sel } = computeRows();
  const ms = mineSet();
  const q = S.f.q.trim().toLowerCase();
  let rows = [...map.values()].filter(r => {
    const s = S.secs[r.c];
    if (r.n < S.f.min) return false;
    if (S.f.nasdaq && s.x !== 'NASDAQ') return false;
    const own = !!(s.t && ms.has(norm(s.t)));
    if (S.f.mine && !own) return false;
    if (S.f.notMine && own) return false;
    if (q && !((s.t || '').toLowerCase().includes(q) || (s.n || '').toLowerCase().includes(q))) return false;
    return true;
  });
  const key = { n: r => [r.n, r.total], buy: r => [r.buy, r.n], sell: r => [r.cut, r.n], val: r => [r.total, r.n] }[S.f.sort];
  rows.sort((a, b) => { const x = key(a), y = key(b); return (y[0] - x[0]) || (y[1] - x[1]); });

  $('#ov-count').textContent = `${rows.length}개 종목 / ${sel.length}명 기준`;
  const box = $('#rows');
  if (!sel.length) {
    box.innerHTML = `<li class="empty"><b>선택된 투자자가 없습니다.</b>투자자 탭에서 한 명 이상 골라 주세요.</li>`;
    $('#more').hidden = true; return;
  }
  if (!rows.length && S.f.mine && !S.mine.length) {
    box.innerHTML = `<li class="empty"><b>아직 등록한 종목이 없습니다.</b>내 종목 탭에서 보유 종목을 입력하면 여기서 모아 볼 수 있습니다.</li>`;
    $('#more').hidden = true; return;
  }
  if (!rows.length) {
    box.innerHTML = `<li class="empty"><b>조건에 맞는 종목이 없습니다.</b>최소 보유자 수를 낮추거나 필터를 해제해 보세요.</li>`;
    $('#more').hidden = true; return;
  }
  const cols = Math.ceil(sel.length / 2);
  box.innerHTML = rows.slice(0, S.shown).map((r, i) => {
    const s = S.secs[r.c];
    const dots = Array(sel.length).fill('none');
    r.holders.forEach(h => { dots[h.idx] = h.st.k === 'new' ? 'up' : h.st.k; });
    r.sold.forEach(h => { dots[h.idx] = 'sold'; });
    const dotHtml = dots.map(d => `<i class="d d-${d}"></i>`).join('');
    const parts = [];
    if (r.buy) parts.push(`<span>매수 <b>${r.buy}</b></span>`);
    if (r.cut) parts.push(`<span>매도 <b>${r.cut}</b></span>`);
    const label = `${s.t || s.n}, ${r.n}명 보유, 매수 ${r.buy}명, 매도 ${r.cut}명`;
    return `<li><button class="row" data-c="${esc(r.c)}" style="animation-delay:${Math.min(i, 12) * 18}ms" aria-label="${esc(label)}">
      <span class="rk">${String(i + 1).padStart(2, '0')}</span>
      <span class="id"><span class="tk">${esc(s.t || '티커 없음')}</span>${rowPx(s)}${isMine(r.c) ? '<span class="tag-mine">보유</span>' : ''}<span class="nm">${esc(s.n)}</span></span>
      <span class="ct">${r.n}<small>/${sel.length}</small></span>
      <span class="dots" style="--cols:${cols}" aria-hidden="true">${dotHtml}</span>
      <span class="chg">${parts.join('') || '<span>이번 분기 변동 없음</span>'}<span>${usd(r.total)}</span></span>
    </button></li>`;
  }).join('');
  $('#more').hidden = rows.length <= S.shown;
}

/* ---------- 투자자 목록 ---------- */
function renderPresets() {
  const tags = Object.keys(TAGS).filter(t => S.invs.some(i => !i.stale && i.tags.includes(t)));
  $('#presets').innerHTML =
    `<button class="chip" type="button" data-p="*">전체</button>` +
    tags.map(t => `<button class="chip" type="button" data-p="${t}">${TAGS[t]}</button>`).join('') +
    `<button class="chip" type="button" data-p="-">모두 해제</button>`;
}
function renderInvestors() {
  const q = S.invQ.trim().toLowerCase();
  const list = S.invs.filter(i => !q || (i.name + ' ' + i.org).toLowerCase().includes(q));
  const active = S.invs.filter(i => !i.stale);
  $('#inv-count').textContent = `${S.sel.size} / ${active.length}명 선택`;
  $('#invlist').innerHTML = list.map(i => {
    const n = Object.keys(i.holdings).length;
    const tags = i.tags.map(t => TAGS[t]).filter(Boolean).join(', ');
    return `<li><label class="inv" ${i.stale ? 'aria-disabled="true"' : ''}>
      <input type="checkbox" data-id="${esc(i.id)}" ${S.sel.has(i.id) ? 'checked' : ''} ${i.stale ? 'disabled' : ''}><span class="box"></span>
      <span class="who"><b>${esc(i.name)}</b><small>${esc(i.org)}${tags ? ' / ' + esc(tags) : ''}</small></span>
      <span class="meta">${i.stale ? `<span class="warn">공시 오래됨</span><br>${esc(i.period.slice(0, 7))}` : `${n}종목<br>${esc(i.period.slice(0, 7))}`}</span>
      <button type="button" class="info" data-info="${esc(i.id)}" aria-label="${esc(i.name)} 소개 보기">소개</button>
    </label></li>`;
  }).join('') || `<li class="empty">검색 결과가 없습니다.</li>`;
  const sig = [...S.sel].sort().join();
  $$('#presets .chip').forEach(b => {
    const p = b.dataset.p; let on = false;
    if (p === '*') on = !S.tagsOn.size && active.every(i => S.sel.has(i.id));
    else if (p !== '-') on = S.tagsOn.has(p);
    b.setAttribute('aria-pressed', String(on));
  });
  void sig;
}
function saveSel() { LS.set('sel', [...S.sel]); LS.set('tags', [...S.tagsOn]); }

/* ---------- 투자자 소개 ---------- */
function invStats(inv) {
  const entries = Object.entries(inv.holdings).sort((a, b) => b[1][1] - a[1][1]);
  const n = entries.length;
  const top5 = entries.slice(0, 5).reduce((a, [, v]) => a + v[1], 0) / inv.total;
  const hasPrev = !!inv.prevPeriod;
  const added = hasPrev ? entries.filter(([c]) => !(c in inv.prev)).length : null;
  const dropped = hasPrev ? Object.keys(inv.prev).filter(c => !(c in inv.holdings)).length : null;
  let fit = '보통', why = '종목 수와 집중도가 중간 수준입니다.';
  if (n <= 40 && top5 >= 0.5) { fit = '높음'; why = '소수 종목에 집중해 있어 어떤 종목을 왜 담았는지 읽기 쉽습니다.'; }
  else if (n > 150 || top5 < 0.2) { fit = '낮음'; why = '종목이 많이 흩어져 있어 한 종목의 의미를 해석하기 어렵습니다.'; }
  return { entries, n, top5, added, dropped, fit, why };
}
function openInvestor(id) {
  const inv = S.invs.find(i => i.id === id); if (!inv) return;
  const st = invStats(inv);
  const sr = c => S.split[c] || 1;
  const top = st.entries.slice(0, 8).map(([c, [sh, val]]) => {
    const s = S.secs[c], p = inv.prev[c];
    const stt = status(sh, p ? p[0] : null, !!inv.prevPeriod, sr(c));
    return `<li><span class="who"><b class="mono">${esc(s.t || '-')}</b><small>${esc(s.n)}</small></span><span class="wt">${(val / inv.total * 100).toFixed(1)}%</span><span class="ch">${chgText(stt)}</span></li>`;
  }).join('');
  const tags = inv.tags.map(t => TAGS[t]).filter(Boolean).join(', ');
  $('#sheet-body').innerHTML = `
    <p class="sub">${esc(inv.org)}${tags ? ' / ' + esc(tags) : ''}</p>
    <h3 id="sh-title" class="plain">${esc(inv.name)}</h3>
    ${inv.stale ? `<p class="alert">최신 공시가 ${esc(inv.period.slice(0, 7))} 기준으로 오래되어 종목 집계에서는 제외됩니다.</p>` : ''}
    ${inv.bio ? `<p class="bio">${esc(inv.bio)}</p>` : ''}
    <dl class="facts four">
      <div><dt>보유 종목</dt><dd>${st.n}개</dd></div>
      <div><dt>상위 5개 비중</dt><dd>${(st.top5 * 100).toFixed(0)}%</dd></div>
      <div><dt>총 평가액</dt><dd>${usd(inv.total)}</dd></div>
      <div><dt>이번 분기 신규 / 전량 매도</dt><dd>${st.added == null ? '-' : st.added + ' / ' + st.dropped}</dd></div>
    </dl>
    <h4>13F로 따라 하기: 적합도 <span class="fit fit-${st.fit === '높음' ? 'hi' : st.fit === '낮음' ? 'lo' : 'mid'}">${st.fit}</span></h4>
    <p class="bio">${esc(st.why)}${inv.tip ? ' ' + esc(inv.tip) : ''}</p>
    <h4>비중 상위 종목 (공시 기준 ${esc(inv.period)})</h4>
    <ul class="hl">${top}</ul>
    <p class="note">13F는 분기 말 보유 내역이 최대 45일 뒤에 공개되고, 미국 상장 주식의 매수 포지션만 포함합니다. 소개는 일반에 알려진 투자 스타일을 요약한 것이며, 성과를 보장하거나 투자를 권하는 내용이 아닙니다.</p>`;
  showSheet();
}

/* ---------- 내 종목 ---------- */
function renderMine() {
  $('#mine-count').textContent = `${S.mine.length}개`;
  $('#mine-in').value = S.mine.join(', ');
  const box = $('#minelist');
  if (!S.mine.length) { box.innerHTML = `<li class="empty"><b>아직 등록한 종목이 없습니다.</b>보유 종목을 입력하면 투자자들의 매수와 매도 흐름을 같이 보여줍니다.</li>`; return; }
  box.innerHTML = S.mine.map(t => {
    const c = S.tickerIdx.get(norm(t));
    const s = c && S.secs[c];
    const r = c && S.rowsByC.get(c);
    if (!s) return `<li class="mine-item"><span class="tk">${esc(t)}</span><span class="nm">추적 목록에 없는 종목</span><span class="st">-</span></li>`;
    const st = r && (r.n || r.sold.length)
      ? `보유 <b>${r.n}</b>명<br>매수 ${r.buy} / 매도 ${r.cut}${r.cut > r.buy ? ' <em>매도 우세</em>' : ''}`
      : '선택한 투자자 중<br>보유자 없음';
    return `<li class="mine-item" data-c="${esc(c)}" style="cursor:pointer"><span class="tk">${esc(s.t)}</span><span class="nm">${esc(s.n)}</span><span class="st">${st}</span></li>`;
  }).join('');
}
function parseMine(text) {
  const out = [], seen = new Set();
  (text.toUpperCase().match(/[A-Z][A-Z0-9.\-\/]{0,9}/g) || []).forEach(t => { const k = norm(t); if (k && !seen.has(k)) { seen.add(k); out.push(t.replace(/[\/-]/g, '.')); } });
  return out;
}

/* ---------- 상세 시트 ---------- */
function chgText(st) {
  if (st.k === 'new') return '<span class="up">신규 매수</span>';
  if (st.k === 'up') return `<span class="up">증가 ${sgn(st.pct)}</span>`;
  if (st.k === 'down') return `<b>감소 ${sgn(st.pct)}</b>`;
  return st.split ? '유지 (주식 분할 보정)' : '유지';
}
/* 상세 시트 가격 줄: 전일 대비와 분기 말 대비 등락 */
function pxLine(c, pr) {
  if (!pr) return '<p class="pxline">주가 데이터가 없습니다.</p>';
  const d = dayChg(pr);
  const hs = (S.rowsByC.get(c) || { holders: [] }).holders.find(h => h.inv.prevPeriod);
  const w = hs && pr.win && pr.win[hs.inv.prevPeriod + '_' + hs.inv.period];
  const q = w && w.end ? (pr.last / w.end - 1) * 100 : null;
  return `<p class="pxline">${mdDate(pr.lastDate)} 종가 기준${d != null ? ` / 전일 대비 ${chgTag(d)}` : ''}${q != null ? ` / 분기 말 대비 ${chgTag(q)}` : ''}</p>`;
}
/* 종목 설명: 직접 쓴 한 줄 설명이 있으면 그것을, 없으면 SEC 업종만 보여 준다 */
function companyHtml(t) {
  const c = t && S.co && S.co[t]; if (!c) return '';
  return `<div class="co">${c.d ? `<p class="cod">${esc(c.d)}</p>` : ''}${c.i ? `<p class="coi"><span>업종</span> ${esc(c.i)}</p>` : ''}</div>`;
}

/* ---------- 종목 차트 (SVG 직접 그림, 외부 라이브러리 없음) ---------- */
/* 차트 파일은 매일 통째로 바뀌어 저장소 기록이 불어나므로 별도 브랜치에 두고 거기서 읽는다. 내 PC에서 열 때는 로컬 파일을 쓴다. */
const CHART_BASE = /^(localhost|127\.0\.0\.1)$/.test(location.hostname)
  ? 'data/charts/'
  : 'https://raw.githubusercontent.com/yoobin5080/13f-overlap/chart-data/charts/';
const RANGES = [['1d', '1일'], ['1w', '1주일'], ['1m', '1개월'], ['3m', '3개월'], ['1y', '1년'], ['3y', '3년']];
const shardCache = {};
function loadShard(t) {
  const k = /^[A-Za-z]/.test(t) ? t[0].toUpperCase() : '_';
  return shardCache[k] || (shardCache[k] = fetch(CHART_BASE + k + '.json', { cache: 'no-cache' })
    .then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .catch(() => { delete shardCache[k]; return null; }));
}
function pickSeries(rec, per) {
  const src = per === '1d' ? rec.d1 : per === '1w' ? rec.w1 : per === '3y' ? rec.y3 : rec.y1;
  if (!src) return null;
  let T = [src.t0]; for (const d of src.dt) T.push(T[T.length - 1] + d);
  let C = src.c;
  const days = { '1m': 31, '3m': 92 }[per];
  if (days) {
    const cut = T[T.length - 1] - days * 86400, i = T.findIndex(x => x >= cut);
    T = T.slice(i); C = C.slice(i);
  }
  return T.length > 1 ? { T, C } : null;
}
const tFmt = {};
function fmtTime(ts, per) {
  const o = per === '1d' ? { hour: '2-digit', minute: '2-digit', hour12: false }
    : per === '1w' ? { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }
    : (per === '1y' || per === '3y') ? { year: '2-digit', month: 'numeric', day: 'numeric' }
    : { month: 'numeric', day: 'numeric' };
  return (tFmt[per] || (tFmt[per] = new Intl.DateTimeFormat('ko-KR', { timeZone: 'America/New_York', ...o }))).format(ts * 1000);
}
/* 접이식: 처음엔 한 줄만 보여 보유 현황이 바로 보이게 하고, 한 번 펼치면 다음 종목에서도 펼친 상태를 유지한다 */
function chartHtml() {
  const open = localStorage.getItem('13f.chart') === '1';
  return `<section class="chart" id="chart" aria-label="주가 차트">
    <button type="button" class="chtoggle" aria-expanded="${open}" aria-controls="cpanel"><span class="clabel">주가 차트</span><span class="csum"></span><span class="car" aria-hidden="true">▾</span></button>
    <div class="cpanel" id="cpanel"${open ? '' : ' hidden'}>
      <div class="range" role="group" aria-label="기간">${RANGES.map(([k, l]) => `<button type="button" data-per="${k}" aria-pressed="false">${l}</button>`).join('')}</div>
      <div class="chead"><b class="cpx"></b><span class="cchg"></span><span class="ctime"></span></div>
      <div class="cbody"><p class="cmsg">차트를 불러오는 중입니다.</p></div>
      <p class="cnote" hidden></p>
    </div>
  </section>`;
}
async function initChart(t, bands) {
  const box = $('#chart'); if (!box) return;
  box.dataset.t = t; box._bands = bands;
  const sh = await loadShard(t);
  if (!document.body.contains(box) || box.dataset.t !== t) return; /* 그 사이 다른 종목을 열었으면 버린다 */
  const rec = sh && sh[t];
  const tg = $('.chtoggle', box), panel = $('.cpanel', box);
  tg.addEventListener('click', () => {
    const open = tg.getAttribute('aria-expanded') !== 'true';
    tg.setAttribute('aria-expanded', String(open)); panel.hidden = !open;
    localStorage.setItem('13f.chart', open ? '1' : '0');
  });
  if (!rec) {
    $('.csum', box).textContent = '데이터 없음'; tg.disabled = true; panel.hidden = true; tg.setAttribute('aria-expanded', 'false');
    return;
  }
  box._rec = rec;
  $('.csum', box).textContent = '';
  const ok = RANGES.filter(([k]) => pickSeries(rec, k));
  $$('.range button', box).forEach(b => { b.disabled = !ok.some(([k]) => k === b.dataset.per); });
  $('.range', box).addEventListener('click', e => { const b = e.target.closest('button'); if (b && !b.disabled) paintChart(box, b.dataset.per); });
  paintChart(box, ok.some(([k]) => k === '1y') ? '1y' : (ok[0] || [])[0]);
}
function paintChart(box, per) {
  const se = per && pickSeries(box._rec, per); if (!se) return;
  box._per = per;
  $$('.range button', box).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.per === per)));
  const { T, C } = se, n = C.length;
  const W = 640, H = 240, pl = 6, pr = 58, pt = 12, pb = 24, pw = W - pl - pr, ph = H - pt - pb;
  let lo = Math.min(...C), hi = Math.max(...C);
  const pad = (hi - lo) * 0.08 || hi * 0.01; lo -= pad; hi += pad;
  const X = i => pl + pw * (i / (n - 1)), Y = v => pt + ph * (1 - (v - lo) / (hi - lo));
  const first = per === '1d' && box._prev ? box._prev : C[0], last = C[n - 1], cls = last >= first ? 'up' : 'dn'; /* 1일은 전일 종가 기준 */
  const idxAt = ts => { const i = T.findIndex(x => x >= ts); return i < 0 ? n - 1 : i; };
  /* 대가들이 늘린 분기의 가격 범위(띠)와 거래량 가중 평균가(점선). 일봉 이상 구간에서만 그린다 */
  let bandSvg = '', shown = false;
  if (per === '3m' || per === '1y' || per === '3y') {
    for (const key of box._bands || []) {
      const [a, b] = key.split('_'), w = box._bands_w && box._bands_w[key];
      if (!w) continue;
      const ta = Date.parse(a + 'T21:00:00Z') / 1000, tb = Date.parse(b + 'T21:00:00Z') / 1000;
      if (tb < T[0] || ta > T[n - 1]) continue;
      const i0 = ta <= T[0] ? 0 : idxAt(ta), i1 = tb >= T[n - 1] ? n - 1 : idxAt(tb);
      const y1 = Y(Math.min(hi, w.hi)), y2 = Y(Math.max(lo, w.lo));
      bandSvg += `<rect class="cband" x="${X(i0).toFixed(1)}" y="${y1.toFixed(1)}" width="${(X(i1) - X(i0)).toFixed(1)}" height="${Math.max(2, y2 - y1).toFixed(1)}"/>`
        + (w.vwap >= lo && w.vwap <= hi ? `<line class="cvw" x1="${X(i0).toFixed(1)}" x2="${X(i1).toFixed(1)}" y1="${Y(w.vwap).toFixed(1)}" y2="${Y(w.vwap).toFixed(1)}"/>` : '');
      shown = true;
    }
  }
  const grid = [0, 1, 2, 3].map(k => { const v = lo + (hi - lo) * (k / 3), y = Y(v).toFixed(1);
    return `<line class="cg" x1="${pl}" x2="${W - pr}" y1="${y}" y2="${y}"/><text class="ct" x="${W - pr + 6}" y="${+y + 4}">${v >= 100 ? v.toFixed(0) : v.toFixed(2)}</text>`; }).join('');
  const xl = [[0, 'start'], [Math.round((n - 1) / 2), 'middle'], [n - 1, 'end']].map(([i, a]) =>
    `<text class="ct" text-anchor="${a}" x="${X(i).toFixed(1)}" y="${H - 6}">${fmtTime(T[i], per)}</text>`).join('');
  const d = C.map((v, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`).join('');
  $('.cbody', box).innerHTML = `<div class="cwrap"><svg viewBox="0 0 ${W} ${H}" class="${cls}" role="img" aria-label="${per} 주가 차트">
    ${grid}${bandSvg}<line class="cref" x1="${pl}" x2="${W - pr}" y1="${Y(first).toFixed(1)}" y2="${Y(first).toFixed(1)}"/>
    <path class="cl" d="${d}"/>${xl}<line class="cx" y1="${pt}" y2="${H - pb}" hidden/><circle class="cdot" r="4" hidden/></svg></div>`;
  const note = $('.cnote', box);
  note.hidden = !shown;
  note.textContent = shown ? '주황 띠는 대가들이 지분을 늘린 분기의 가격 범위, 점선은 그 분기의 거래량 가중 평균가입니다. 시각은 미국 동부 기준입니다.' : '';
  const show = i => {
    $('.cpx', box).textContent = px(C[i]);
    $('.cchg', box).innerHTML = chgTag((C[i] / first - 1) * 100);
    $('.ctime', box).textContent = fmtTime(T[i], per) + (i === n - 1 ? ' 마지막' : '');
  };
  show(n - 1);
  const svg = $('svg', box), cx = $('.cx', svg), dot = $('.cdot', svg);
  const move = e => {
    const r = svg.getBoundingClientRect(), ux = (e.clientX - r.left) * W / r.width;
    const i = Math.max(0, Math.min(n - 1, Math.round((ux - pl) / pw * (n - 1))));
    cx.setAttribute('x1', X(i)); cx.setAttribute('x2', X(i)); cx.hidden = false;
    dot.setAttribute('cx', X(i)); dot.setAttribute('cy', Y(C[i])); dot.hidden = false;
    show(i);
  };
  svg.addEventListener('pointermove', move);
  svg.addEventListener('pointerdown', move);
  svg.addEventListener('pointerleave', () => { cx.hidden = true; dot.hidden = true; show(n - 1); });
}
function openSheet(c) {
  const s = S.secs[c], r = S.rowsByC.get(c); if (!s || !r) return;
  const pr = s.t ? S.prices[s.t] : null;
  const hs = [...r.holders].sort((a, b) => b.w - a.w);
  const holdersHtml = hs.map(h => {
    let est = '';
    if ((h.st.k === 'up' || h.st.k === 'new') && h.inv.prevPeriod) {
      const w = pr && pr.win && pr.win[h.inv.prevPeriod + '_' + h.inv.period];
      est = w
        ? `<span class="est">추정 매수 구간 <b>${px(w.vwap)}</b> (${px(w.lo)} ~ ${px(w.hi)})${pr.last ? ` / 현재가 대비 ${chgTag((pr.last / w.vwap - 1) * 100)}` : ''}</span>`
        : `<span class="est">추정 매수 구간: 주가 데이터를 구하지 못했습니다</span>`;
    }
    const added = h.prevSh != null && h.st.k === 'up' ? ` (+${qty(h.sh - h.prevSh * (S.split[c] || 1))}주)` : h.st.k === 'new' ? ` (+${qty(h.sh)}주)` : '';
    return `<li><span class="who"><b>${esc(h.inv.name)}</b><small>${esc(h.inv.org)}</small></span><span class="wt">${(h.w * 100).toFixed(1)}%</span>
      <span class="ch">${qty(h.sh)}주${esc(added)} / ${usd(h.val)} / ${chgText(h.st)}</span>${est}</li>`;
  }).join('');
  const soldHtml = r.sold.length ? `<h4>이번 분기에 전량 매도</h4><ul class="hl">${r.sold.map(h => `<li><span class="who"><b>${esc(h.inv.name)}</b><small>${esc(h.inv.org)}</small></span><span class="wt">0%</span><span class="ch">직전 분기 ${qty(h.prevSh)}주 보유</span></li>`).join('')}</ul>` : '';
  $('#sheet-body').innerHTML = `
    <p class="sub">${esc(s.x === 'NASDAQ' ? 'NASDAQ' : '미국 상장')}${isMine(c) ? ' / 내 보유 종목' : ''}</p>
    <h3 id="sh-title">${esc(s.t || '티커 없음')}</h3>
    <p class="sub">${esc(s.n)}</p>
    ${companyHtml(s.t)}
    <dl class="facts">
      <div><dt>보유 투자자</dt><dd>${r.n}명</dd></div>
      <div><dt>매수 / 매도</dt><dd>${r.buy} / ${r.cut}</dd></div>
      <div><dt>${pr ? '최근 종가' : '합산 금액'}</dt><dd>${pr ? `<span class="${chgCls(dayChg(pr) || 0)}">${px(pr.last)}</span>` : usd(r.total)}</dd></div>
    </dl>
    ${pxLine(c, pr)}
    ${s.t ? chartHtml() : ''}
    <h4>보유 현황 (포트폴리오 내 비중순)</h4>
    <p class="hint">추정 매수 구간은 <b>이번 분기에 수량을 늘린(또는 새로 산) 투자자에게만</b> 표시됩니다. 유지하거나 줄인 투자자는 이번 분기에 산 적이 없어 구간이 없습니다.</p>
    <ul class="hl">${holdersHtml || '<li class="empty">선택한 투자자 중 보유자가 없습니다.</li>'}</ul>
    ${soldHtml}
    <p class="note">추정 매수 구간은 직전 분기 말부터 이번 분기 말까지의 거래량 가중 평균가와 최저 최고가입니다. 공시에는 실제 매입가가 없어 참고용 추정치입니다.</p>`;
  showSheet();
  if (s.t) {
    const keys = [...new Set(hs.filter(h => (h.st.k === 'up' || h.st.k === 'new') && h.inv.prevPeriod).map(h => h.inv.prevPeriod + '_' + h.inv.period))];
    const box = $('#chart'); if (box) { box._bands_w = pr && pr.win; box._prev = pr && pr.prev; }
    initChart(s.t, keys);
  }
}
function showSheet() {
  const sh = $('#sheet'), sc = $('#scrim');
  sh.hidden = false; sc.hidden = false;
  requestAnimationFrame(() => { sh.classList.add('on'); sc.classList.add('on'); });
  sh.scrollTop = 0; $('#sheet-close').focus({ preventScroll: true });
}
function closeSheet() {
  const sh = $('#sheet'), sc = $('#scrim');
  sh.classList.remove('on'); sc.classList.remove('on');
  setTimeout(() => { sh.hidden = true; sc.hidden = true; }, 330);
}

/* ---------- 이벤트 ---------- */
function setView(v) {
  document.body.dataset.view = v;
  $$('.tabs button').forEach(b => b.setAttribute('aria-current', b.dataset.tab === v ? 'page' : 'false'));
  window.scrollTo({ top: 0 });
  if (v === 'mine') renderMine();
}
function syncControls() {
  $$('.seg').forEach(b => b.setAttribute('aria-pressed', String(!!S.f[b.dataset.f])));
  $('#minv').textContent = S.f.min; $('#sort').value = S.f.sort; $('#q').value = S.f.q;
}
function refresh() { S.shown = PAGE; renderInvestors(); renderOverlap(); renderMine(); }

function bind() {
  $$('.tabs button').forEach(b => b.addEventListener('click', () => setView(b.dataset.tab)));
  $('#rows').addEventListener('click', e => { const b = e.target.closest('.row'); if (b) openSheet(b.dataset.c); });
  $('#minelist').addEventListener('click', e => { const li = e.target.closest('[data-c]'); if (li) openSheet(li.dataset.c); });
  $('#more').addEventListener('click', () => { S.shown += PAGE; renderOverlap(); });
  $('#scrim').addEventListener('click', closeSheet);
  $('#sheet-close').addEventListener('click', closeSheet);
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#sheet').hidden) closeSheet(); });

  $('#invlist').addEventListener('click', e => {
    const b = e.target.closest('.info'); if (!b) return;
    e.preventDefault(); openInvestor(b.dataset.info);
  });
  $('#invlist').addEventListener('change', e => {
    const id = e.target.dataset.id; if (!id) return;
    e.target.checked ? S.sel.add(id) : S.sel.delete(id);
    S.tagsOn.clear(); /* 직접 고르면 스타일 선택과 달라지므로 칩 표시를 푼다 */
    saveSel(); refresh();
  });
  $('#inv-q').addEventListener('input', e => { S.invQ = e.target.value; renderInvestors(); });
  /* 스타일 칩은 여러 개를 켤 수 있다. 켠 스타일 중 하나라도 해당하는 투자자를 모두 선택한다. */
  $('#presets').addEventListener('click', e => {
    const b = e.target.closest('.chip'); if (!b) return;
    const p = b.dataset.p, active = S.invs.filter(i => !i.stale);
    if (p === '*' || p === '-') S.tagsOn.clear();
    else S.tagsOn.has(p) ? S.tagsOn.delete(p) : S.tagsOn.add(p);
    S.sel = new Set(p === '*' ? active.map(i => i.id)
      : active.filter(i => [...S.tagsOn].some(t => i.tags.includes(t))).map(i => i.id));
    saveSel(); refresh();
  });

  $$('.seg').forEach(b => b.addEventListener('click', () => {
    const k = b.dataset.f; S.f[k] = !S.f[k];
    /* 내 보유만과 내 미보유만은 동시에 켜면 항상 빈 목록이 되므로 서로 배타적으로 둔다 */
    if (S.f[k] && k === 'mine') S.f.notMine = false;
    if (S.f[k] && k === 'notMine') S.f.mine = false;
    LS.set('f', S.f); syncControls(); S.shown = PAGE; renderOverlap(); }));
  $('#min-dec').addEventListener('click', () => { S.f.min = Math.max(1, S.f.min - 1); LS.set('f', S.f); syncControls(); S.shown = PAGE; renderOverlap(); });
  $('#min-inc').addEventListener('click', () => { S.f.min = Math.min(Math.max(2, S.sel.size), S.f.min + 1); LS.set('f', S.f); syncControls(); S.shown = PAGE; renderOverlap(); });
  $('#sort').addEventListener('change', e => { S.f.sort = e.target.value; LS.set('f', S.f); S.shown = PAGE; renderOverlap(); });
  $('#q').addEventListener('input', e => { S.f.q = e.target.value; LS.set('f', S.f); S.shown = PAGE; renderOverlap(); });

  $('#mine-save').addEventListener('click', () => { S.mine = parseMine($('#mine-in').value); LS.set('mine', S.mine); renderMine(); renderOverlap(); });
  $('#mine-clear').addEventListener('click', () => { S.mine = []; LS.set('mine', S.mine); renderMine(); renderOverlap(); });

  const root = document.documentElement;
  const dark = () => root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  const label = () => { $('#theme').textContent = dark() ? '라이트' : '다크'; };
  const saved = LS.get('theme', null); if (saved) root.dataset.theme = saved;
  label();
  $('#theme').addEventListener('click', () => { const next = dark() ? 'light' : 'dark'; root.dataset.theme = next; LS.set('theme', next); label(); });
}

/* ---------- 시작 ---------- */
async function load() {
  $('#rows').innerHTML = '<li class="skel"></li>'.repeat(7);
  try {
    const [h, p, co, st] = await Promise.all([
      fetch('data/holdings.json', { cache: 'no-cache' }).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }),
      fetch('data/prices.json', { cache: 'no-cache' }).then(r => r.ok ? r.json() : { prices: {} }).catch(() => ({ prices: {} })),
      fetch('data/companies.json', { cache: 'no-cache' }).then(r => r.ok ? r.json() : {}).catch(() => ({})), /* 종목 설명은 없어도 앱은 동작한다 */
      fetch('data/status.json', { cache: 'no-cache' }).then(r => r.ok ? r.json() : {}).catch(() => ({})),
    ]);
    S.secs = h.securities; S.prices = p.prices || {}; S.generated = h.generated; S.co = co || {};
    S.invs = h.investors.map(i => ({ ...i, total: Object.values(i.holdings).reduce((a, v) => a + v[1], 0) || 1 }));
    detectSplits();
    for (const [c, s] of Object.entries(S.secs)) if (s.t && !S.tickerIdx.has(norm(s.t))) S.tickerIdx.set(norm(s.t), c);
    const active = S.invs.filter(i => !i.stale);
    const saved = LS.get('sel', null);
    S.sel = new Set((saved || active.map(i => i.id)).filter(id => active.some(i => i.id === id)));
    /* 저장된 스타일 선택은 실제 선택과 일치할 때만 되살린다 */
    const tg = new Set(LS.get('tags', []).filter(t => TAGS[t]));
    const want = new Set(active.filter(i => [...tg].some(t => i.tags.includes(t))).map(i => i.id));
    S.tagsOn = tg.size && want.size === S.sel.size && [...want].every(id => S.sel.has(id)) ? tg : new Set();
    const latest = active.map(i => i.period).sort().pop();
    /* "공시 기준" = 13F가 가리키는 분기 말일(위의 latest). "갱신" = 주가 갱신에 성공한 날짜.
       주가는 최근 마감일 종가가 실제로 반영돼야 성공으로 기록되고, 실패하면 옛 날짜가 그대로 남는다. 날짜는 현지 기준. */
    const day = iso => { const d = new Date(iso); return isNaN(d) ? '' : `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
    const cnt = {};
    for (const v of Object.values(S.prices)) if (v.lastDate) cnt[v.lastDate] = (cnt[v.lastDate] || 0) + 1;
    const pxLast = Object.entries(cnt).sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? 1 : -1))[0]?.[0] || '';
    /* 기록 파일이 아직 없던 시기의 대체값: 대부분 종목이 가진 최근 종가일 */
    const upd = day(st && st.prices) || pxLast || S.generated.slice(0, 10);
    $('#asof').textContent = `공시 기준 ${latest}   갱신 ${upd}`;
    renderPresets(); syncControls(); refresh();
  } catch (e) {
    $('#rows').innerHTML = `<li class="empty"><b>데이터를 불러오지 못했습니다.</b>잠시 후 다시 시도해 주세요. (${esc(e.message)})</li>`;
    $('#asof').textContent = '불러오기 실패';
  }
}
bind();
load();
})();

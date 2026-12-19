// 공통 화면 동작 (외부 라이브러리 없음)
(() => {
  // 1) 위험 동작 확인 창: <button data-confirm data-action=… data-title=… data-message=… data-reason="반려 사유" data-ok="반려">
  const dlg = document.getElementById('confirm-dialog');
  if (dlg) {
    const form = dlg.querySelector('form'), box = dlg.querySelector('#confirm-reason-box');
    const reason = dlg.querySelector('#confirm-reason');
    document.addEventListener('click', (ev) => {
      const b = ev.target.closest('[data-confirm]');
      if (!b) return;
      form.action = b.dataset.action;
      dlg.querySelector('#confirm-title').textContent = b.dataset.title || '계속할까요?';
      dlg.querySelector('#confirm-msg').textContent = b.dataset.message || '';
      dlg.querySelector('#confirm-ok').textContent = b.dataset.ok || '확인';
      const need = !!b.dataset.reason;
      box.hidden = !need; reason.disabled = !need; reason.required = need; reason.value = '';
      dlg.querySelector('#confirm-reason-label').textContent = (b.dataset.reason || '사유') + ' (필수)';
      dlg.showModal();
      (need ? reason : dlg.querySelector('#confirm-cancel')).focus();
    });
    dlg.querySelector('#confirm-cancel').addEventListener('click', () => dlg.close());
  }

  // 2) '한 페이지 개수'를 바꾸면 바로 적용 (1페이지로)
  document.querySelectorAll('select[data-autosubmit]').forEach((s) =>
    s.addEventListener('change', () => s.form.submit()));

  // 3) 예약 신청: 시작을 바꾸면 종료를 같은 길이만큼 옮기고, 사용 시간과 그날 일정 막대를 보여 준다.
  //    일정 막대·겹침 경고는 안내일 뿐이다. 제출하면 업무 함수와 DB 제약이 최종 판단한다.
  const f = document.getElementById('reserve-form');
  if (f) {
    const el = (n) => f.elements[n];
    const pad = (n) => String(n).padStart(2, '0');
    const at = (s) => (s ? new Date(s) : null);                     // 'YYYY-MM-DDTHH:MM' (서울 시각 기준 문자열)
    const read = (p) => { const d = el(p + '_date').value, t = el(p + '_time').value;
                          return d && t ? new Date(d + 'T' + t) : null; };
    const ymd = (dt) => `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`;
    const hm = (dt) => `${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
    const write = (p, dt) => {
      el(p + '_date').value = ymd(dt);
      const sel = el(p + '_time'), v = hm(dt);
      if (![...sel.options].some((o) => o.value === v)) sel.add(new Option(v, v));
      sel.value = v;
    };
    const out = document.getElementById('duration');
    let len = (read('end') - read('start')) || 2 * 3600e3;
    const show = () => {
      const s = read('start'), e = read('end');
      if (!s || !e) { out.textContent = ''; return; }
      const h = (e - s) / 3600e3;
      out.className = 'calc' + (h <= 0 || h > 12 ? ' bad' : '');
      out.textContent = h <= 0 ? '종료가 시작보다 빠릅니다. 종료 시각을 다시 골라 주세요.'
        : `사용 시간 ${h}시간` + (h > 12 ? ' — 최대 12시간까지 신청할 수 있습니다.' : '');
    };

    // ---- 일정 막대
    const box = document.getElementById('schedule'), bar = document.getElementById('sched-bar');
    const note = document.getElementById('sched-note'), title = document.getElementById('sched-title');
    const warn = document.getElementById('conflict');
    const OPEN = 8, SLOTS = 28, STEP = 30 * 60e3;                    // 08:00부터 30분 칸 28개 = 22:00
    let data = null, seq = 0;
    const cls = (it) => (it.kind === 'maintenance' ? 's-maint' : it.status === 'APPROVED' ? 's-approved' : 's-pending');
    const rank = { 's-maint': 3, 's-approved': 2, 's-pending': 1 };
    const span = (it) => {
      const a = at(it.start), b = at(it.end);
      if (!b) return `${hm(a)}~완료될 때까지`;
      return ymd(a) === ymd(b) ? `${hm(a)}~${hm(b)}` : `${a.getMonth() + 1}/${a.getDate()} ${hm(a)}~${b.getMonth() + 1}/${b.getDate()} ${hm(b)}`;
    };
    const tip = (it) => `${span(it)} ${it.label}` + (it.mine ? ' (내 예약)' : it.who ? ` · ${it.who}` : '');
    const hits = (it, a, b) => at(it.start) < b && (!it.end || at(it.end) > a);

    const check = () => {                                          // 고른 시간이 기존 일정과 겹치면 경고
      const s = read('start'), e = read('end');
      const clash = data && s && e && e > s ? data.items.filter((it) => hits(it, s, e)) : [];
      f.querySelectorAll('.pair').forEach((p) => p.classList.toggle('conflict', clash.length > 0));
      warn.hidden = !clash.length;
      warn.textContent = clash.length ? `이 시간은 이미 예약되어 있습니다 (${clash.map(span).join(', ')}). 막대의 흰 칸을 누르거나 다른 시간을 골라 주세요.` : '';
      bar.querySelectorAll('.slot').forEach((c) => {
        const a = new Date(+c.dataset.t);
        c.classList.toggle('pick', !!(s && e && a >= s && a < e));
      });
    };

    const draw = () => {
      bar.textContent = '';
      if (!data) return;
      const day = new Date(data.date + 'T00:00'), now = new Date();
      const d = day.getMonth() + 1 + '/' + day.getDate() + ' (' + '일월화수목금토'[day.getDay()] + ')';
      title.textContent = `${data.code} · ${d} 일정`;
      const today = data.items.filter((it) => hits(it, new Date(+day + OPEN * 3600e3), new Date(+day + (OPEN + 14) * 3600e3)));
      note.textContent = today.length ? `08~22시 일정 ${today.length}건 · 막대에 마우스를 올리면 시간이 보입니다` : '08~22시가 모두 비어 있습니다';
      for (let i = 0; i < SLOTS; i++) {
        const a = new Date(+day + OPEN * 3600e3 + i * STEP), b = new Date(+a + STEP);
        const on = data.items.filter((it) => hits(it, a, b));
        let c;
        if (on.length) {
          const top = on.reduce((x, y) => (rank[cls(y)] > rank[cls(x)] ? y : x));
          c = document.createElement('div');
          c.className = 'slot ' + cls(top);
          c.title = on.map(tip).join('\n');
          c.setAttribute('role', 'img');
          c.setAttribute('aria-label', `${hm(a)} ${on.map(tip).join(', ')}`);
        } else {
          c = document.createElement('button');
          c.type = 'button';
          c.className = 'slot s-free';
          const past = a < now;
          c.disabled = past;
          c.title = past ? `${hm(a)} 지난 시간` : `${hm(a)}~${hm(b)} 비어 있음 — 누르면 ${hm(a)}부터 신청`;
          c.setAttribute('aria-label', c.title);
        }
        c.dataset.t = +a;
        bar.appendChild(c);
      }
      check();
    };

    const load = async () => {                                     // 장비·날짜가 바뀌면 다시 읽는다
      const code = el('code').value, date = el('start_date').value, my = ++seq;
      box.hidden = false;
      if (!code || !date) {
        data = null; bar.textContent = ''; title.textContent = '일정';
        note.textContent = '장비와 날짜를 고르면 그날 일정이 보입니다.'; check(); return;
      }
      note.textContent = '일정을 불러오는 중…';
      try {
        const r = await fetch(`${box.dataset.url}?code=${encodeURIComponent(code)}&date=${encodeURIComponent(date)}`,
                              { credentials: 'same-origin', headers: { Accept: 'application/json' } });
        const j = await r.json();
        if (my !== seq) return;                                    // 그 사이 다른 선택을 했으면 버린다
        if (!r.ok) throw new Error(j.error || '일정을 불러오지 못했습니다.');
        data = j; draw();
      } catch (err) {
        if (my !== seq) return;
        data = null; bar.textContent = '';
        note.textContent = (err && err.message) || '일정을 불러오지 못했습니다. 신청은 그대로 할 수 있습니다.';
        check();
      }
    };

    bar.addEventListener('click', (ev) => {                        // 빈칸: 시작 = 그 칸, 종료 = +2시간(다음 일정 직전까지)
      const c = ev.target.closest('button.slot');
      if (!c || c.disabled || !data) return;
      const s = new Date(+c.dataset.t);
      let e = new Date(+s + 2 * 3600e3);
      data.items.forEach((it) => { const a = at(it.start); if (a > s && a < e) e = a; });
      write('start', s); write('end', e); len = e - s;
      show(); check();
      el('start_time').focus();
    });

    ['start_date', 'start_time'].forEach((n) => el(n).addEventListener('change', () => {
      const s = read('start'); if (s) write('end', new Date(s.getTime() + len)); show();
      if (n === 'start_date') load(); else check();
    }));
    ['end_date', 'end_time'].forEach((n) => el(n).addEventListener('change', () => {
      const s = read('start'), e = read('end'); if (s && e && e > s) len = e - s; show(); check();
    }));
    el('code').addEventListener('change', load);
    show();
    load();
  }

  // 4) 유지보수 등록: '지금 시작'이면 예정 시각 칸을 숨긴다
  const mf = document.getElementById('maint-form');
  if (mf) {
    const sync = () => {
      const now = mf.elements.mode.value === 'now';
      document.getElementById('plan-fields').hidden = now;
      mf.querySelector('#maint-submit').textContent = now ? '지금 시작' : '예정 등록';
    };
    mf.querySelectorAll('input[name=mode]').forEach((r) => r.addEventListener('change', sync));
    sync();

    // 등록 전에 "이 시간에 겹치는 예약 N건이 자동 취소됩니다"를 보여 준다 (읽기 전용 조회, 최종 판단은 등록 때)
    const pv = document.getElementById('maint-preview');
    let pseq = 0, timer = null;
    const md = (s) => s.slice(5).replace('-', '/');
    const list = (xs) => xs.slice(0, 5).map((x) => `#${x.id}(${md(x.start)}~${x.end.slice(11)})`).join(', ') + (xs.length > 5 ? ' …' : '');
    const preview = async () => {
      const e = mf.elements, my = ++pseq;
      const q = new URLSearchParams({ code: e.code.value, mode: e.mode.value, start_date: e.start_date.value,
                                      start_time: e.start_time.value, hours: e.hours.value });
      if (!e.code.value || !e.hours.value) { pv.hidden = true; return; }
      try {
        const r = await fetch(`${pv.dataset.url}?${q}`, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
        const j = await r.json();
        if (my !== pseq) return;
        pv.hidden = false;
        if (!r.ok) { pv.className = 'alert alert-info full'; pv.textContent = j.error || '미리 확인하지 못했습니다. 등록은 그대로 할 수 있습니다.'; return; }
        const span = `${md(j.start)}~${j.end.slice(5, 10) === j.start.slice(5, 10) ? j.end.slice(11) : md(j.end)}`;
        let msg = j.cancel.length ? `이 시간(${span})에 겹치는 예약 ${j.cancel.length}건이 자동 취소됩니다: ${list(j.cancel)}.`
                                  : `이 시간(${span})에 겹치는 예약이 없습니다.`;
        if (j.blocked.length) msg += ` 가동을 시작한 예약 ${j.blocked.length}건(${list(j.blocked)})과 겹쳐 지금은 등록되지 않습니다.`;
        pv.className = 'alert full ' + (j.blocked.length ? 'alert-danger' : j.cancel.length ? 'alert-warn' : 'alert-info');
        pv.textContent = msg;
      } catch (err) {
        if (my === pseq) { pv.hidden = false; pv.className = 'alert alert-info full'; pv.textContent = '미리 확인하지 못했습니다. 등록은 그대로 할 수 있습니다.'; }
      }
    };
    const later = () => { clearTimeout(timer); timer = setTimeout(preview, 250); };
    ['code', 'start_date', 'start_time'].forEach((n) => mf.elements[n].addEventListener('change', later));
    mf.elements.hours.addEventListener('input', later);
    mf.querySelectorAll('input[name=mode]').forEach((r) => r.addEventListener('change', later));
    preview();
  }
})();

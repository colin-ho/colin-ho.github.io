if ('IntersectionObserver' in window && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const once = new IntersectionObserver(entries => {
    for (const {target,isIntersecting} of entries) if (isIntersecting) {
      target.classList.add('play');
      once.unobserve(target);
    }
  },{threshold:0.28});
  document.querySelectorAll('figure').forEach(el=>once.observe(el));
}

if ('IntersectionObserver' in window) document.querySelectorAll('video').forEach(clip => {
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  let visible = false;
  function updatePlayback() {
    if (visible && !document.hidden && !motion.matches) {
      if (clip.paused) clip.play().catch(() => {}); // If the browser refuses, the poster stays until one of the events below tries again.
    } else {
      clip.pause();
    }
  }
  new IntersectionObserver(entries => {
    visible = entries.at(-1).isIntersecting; // A fast scroll can report several changes at once: the last one is current.
    updatePlayback();
  }).observe(clip);
  motion.addEventListener('change', updatePlayback);
  document.addEventListener('visibilitychange', updatePlayback);
  if (!clip.controls) for (const event of ['pageshow', 'scroll', 'touchend']) addEventListener(event, updatePlayback, {passive: true});
});

// The wall of live streams on the home page: each answer appears over its video, a token at a time, as the video plays.
document.querySelectorAll('[data-wall]').forEach(async wall => {
  const video = wall.querySelector('video'), count = wall.querySelector('.count'), tiles = wall.querySelector('.tiles');
  const {median, shown} = await (await fetch(wall.dataset.wall)).json(), HOLD = 3;
  for (let i = 0; i < 40; i++) tiles.append(Object.assign(document.createElement('div'), {innerHTML: '<span></span>'}));
  function draw() {
    const now = video.currentTime, on = {};
    let done = 0;
    for (const s of shown) {
      if (now >= s.t + s.words.at(-1)[0]) done++;
      if (now >= s.t && now < s.t + HOLD) on[s.tile] = s;
    }
    [...tiles.children].forEach((tile, i) => {
      const s = on[i], said = s ? s.words.filter(([at]) => now >= s.t + at) : [];
      tile.classList.toggle('on', !!s);
      tile.firstChild.textContent = said.length ? s.text.slice(0, said.at(-1)[1]) : '';
    });
    count.innerHTML = `<b>${done}</b> questions answered in ${Math.floor(now)} seconds. Median time to first token: <b>${median} ms</b>`;
    if (!video.paused) requestAnimationFrame(draw);
  }
  video.addEventListener('play', draw);
  video.addEventListener('seeked', () => video.paused && draw());
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) video.currentTime = 14;
  draw();
});

// How the recurrence kernel splits q @ S, drawn by figures/draw.py: goes through the threads one by one while in view.
document.querySelectorAll('[data-split]').forEach(root => {
  const all = n => [...root.querySelectorAll(`[data-${n}]`)], qs = all('q'), parts = all('s'), outs = all('out'), [who] = all('who'), [myQ] = all('my-q'), [myS] = all('my-s'), [myOut] = all('my-out');
  const color = (g, c) => g.firstChild.setAttribute('fill', c), glide = (p, a, b) => { const q = Math.max(0, Math.min(1, (p - a) / (b - a))); return q * q * (3 - 2 * q); };
  const sum = n => `rgb(${[227, 231, 239].map((a, i) => Math.round(a + ([35, 78, 207][i] - a) * n / 4))})`;  // darker with every thread added
  const place = (g, x, y, shown) => { g.setAttribute('transform', `translate(${x} ${y})`); g.setAttribute('visibility', shown ? 'visible' : 'hidden'); };
  const draw = (at, p) => {  // thread `at`, block after block, with p going from 0 to 1. 16 is the end
    const end = at === 16, block = end ? 3 : at >> 2, thread = end ? 3 : at & 3, come = glide(p, .08, .36), leave = glide(p, .6, .88);
    qs.forEach((g, r) => color(g, !end && r === thread ? '#1a2333' : '#b9c3d3'));
    parts.forEach((g, i) => color(g, !end && i === at ? '#234ecf' : '#b9c6ea'));
    outs.forEach((g, c) => color(g, sum(c < block || end ? 4 : c > block ? 0 : thread + (leave === 1))));
    who.firstChild.textContent = end ? '' : `Block ${block}, thread ${thread}`;
    place(myQ, (18 - 311) * (1 - come), (30 + 48 * thread - 114) * (1 - come), !end);
    place(myS, (48 + 48 * block - 345) * (1 - come), (30 + 48 * thread - 114) * (1 - come), !end);
    place(myOut, (48 + 48 * block - 413) * leave, (234 - 131) * leave, !end && p > .46 && leave < 1);
  };
  if (matchMedia('(prefers-reduced-motion:reduce)').matches) return;
  let at = 0, spent = 0, seen = false, then = 0;
  const tick = now => {
    if (!seen) { then = 0; return; }
    spent += then ? Math.min(100, now - then) : 0; then = now;
    const long = at < 4 ? 3000 : 1700;  // slower for the first block
    if (spent >= long) { spent = 0; at = (at + 1) % 17; }
    draw(at, spent / long); requestAnimationFrame(tick);
  };
  new IntersectionObserver(es => { seen = es.at(-1).isIntersecting; if (seen && !then) requestAnimationFrame(tick); }, {threshold: .3}).observe(root.closest('svg'));
});

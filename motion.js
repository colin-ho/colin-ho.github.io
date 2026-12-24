if ('IntersectionObserver' in window && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const once = new IntersectionObserver(entries => {
    for (const {target,isIntersecting} of entries) if (isIntersecting) {
      target.classList.add('play');
      once.unobserve(target);
    }
  },{threshold:0.28});
  document.querySelectorAll('figure').forEach(el=>once.observe(el));
}

const clip = document.querySelector('video');
if (clip && 'IntersectionObserver' in window) {
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  let visible = false;
  function updatePlayback() {
    if (visible && !document.hidden && !motion.matches) {
      clip.play().catch(() => {}); // The poster stays visible if autoplay is blocked.
    } else {
      clip.pause();
    }
  }
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    updatePlayback();
  }).observe(clip);
  motion.addEventListener('change', updatePlayback);
  document.addEventListener('visibilitychange', updatePlayback);
}

if ('IntersectionObserver' in window && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const once = new IntersectionObserver(entries => {
    for (const {target,isIntersecting} of entries) if (isIntersecting) {
      target.classList.add('play');
      once.unobserve(target);
    }
  },{threshold:0.28});
  document.querySelectorAll('figure').forEach(el=>once.observe(el));
}

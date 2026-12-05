document.addEventListener('click', (event) => {
  const button = event.target.closest('.video-play');
  if (!button) return;
  const container = button.closest('.video-placeholder');
  const player = document.createElement('iframe');
  const start = Number.parseInt(container.dataset.start || '0', 10) || 0;
  player.src = `https://www.youtube-nocookie.com/embed/${container.dataset.youtube}?autoplay=1&rel=0&start=${start}`;
  player.title = `Видео: ${container.dataset.title}`;
  player.allow = 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share';
  player.allowFullscreen = true;
  player.referrerPolicy = 'strict-origin-when-cross-origin';
  container.replaceChildren(player);
});

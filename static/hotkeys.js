function focusSearch() {
  const search = document.querySelector('#catalog-search');
  if (search) { search.focus(); search.scrollIntoView({block:'center', behavior:'smooth'}); }
  else window.location.assign('/?focus_search=1#courses');
}
document.addEventListener('keydown', (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); focusSearch(); return; }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'n') {
    const link=document.querySelector('[data-shortcut-trainer]');
    if (link) { event.preventDefault(); window.location.assign(link.href+'#title'); }
    return;
  }
  if (event.ctrlKey || event.metaKey || event.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) || event.target.isContentEditable) return;
  if (event.key === '/') { event.preventDefault(); focusSearch(); }
  else if (event.key === '?') { event.preventDefault(); document.querySelector('#shortcuts-help').showModal(); }
  else if (event.key.toLowerCase() === 's') { event.preventDefault(); window.location.assign('/subscription'); }
  else if (event.key.toLowerCase() === 'u') { const link=document.querySelector('[data-shortcut-import]'); if(link) { event.preventDefault(); window.location.assign(link.href); } }
});
if (new URLSearchParams(location.search).has('focus_search')) {
  document.querySelector('#catalog-search')?.focus();
}

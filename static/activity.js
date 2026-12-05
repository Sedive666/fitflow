// Only actual interaction in a visible tab updates presence.
let lastSent = 0, pending = false;
async function sendActivity() {
  if (!pending || document.visibilityState !== 'visible') return;
  pending = false; lastSent = Date.now();
  try { await fetch('/activity', {method:'POST', credentials:'same-origin', headers:{'X-CSRF-Token':document.querySelector('meta[name="activity-csrf"]').content}}); } catch (_) {}
}
function markInteraction() {
  if (document.visibilityState !== 'visible') return;
  pending = true;
  if (Date.now() - lastSent >= 10000) sendActivity();
}
for (const event of ['pointerdown','keydown','scroll','touchstart']) document.addEventListener(event, markInteraction, {passive:true});
setInterval(sendActivity, 10000);
markInteraction();

// Handles subscribe/unsubscribe for publishers and follow/unfollow for journalists.
(function(){
  function getCookie(name) {
    const m = document.cookie.match('(^|;)\s*' + name + '\s*=\s*([^;]+)');
    return m ? m.pop() : '';
  }
  async function post(url) {
    return fetch(url, { method: 'POST', headers: { 'X-CSRFToken': getCookie('csrftoken'), 'X-Requested-With': 'XMLHttpRequest' }});
  }
  function wireButton(btnId, countId, stateKey, onText, offText) {
    const btn = document.getElementById(btnId);
    if(!btn) return;
    const countEl = countId ? document.getElementById(countId) : null;
    const labelEl = btn.querySelector('.label-text');
    btn.addEventListener('click', async (e)=>{
      e.preventDefault();
      if (btn.disabled) return;
      const on = btn.dataset.state === 'on';
      const url = on ? btn.dataset.actionAltUrl : btn.dataset.actionUrl;
      btn.disabled = true;
      btn.setAttribute('aria-busy','true');
      const resp = await post(url);
      if(!resp.ok) { btn.disabled = false; btn.removeAttribute('aria-busy'); return; }
      const data = await resp.json();
      const isOn = !!data[stateKey];
      btn.dataset.state = isOn ? 'on' : 'off';
      btn.classList.toggle('btn-outline-success', !isOn);
      btn.classList.toggle('btn-outline-danger', isOn);
      if (labelEl) {
        labelEl.textContent = isOn ? onText : offText;
      } else {
        // Fallback: update button text without nuking children (rare)
        btn.childNodes.forEach(n => { if (n.nodeType === Node.TEXT_NODE) n.textContent = ''; });
        btn.insertBefore(document.createTextNode(isOn ? onText : offText + ' '), btn.firstChild);
      }
      if(countEl && typeof data.count === 'number') countEl.textContent = data.count;
      btn.disabled = false;
      btn.removeAttribute('aria-busy');
    });
  }
  document.addEventListener('DOMContentLoaded', function(){
    wireButton('publisher-sub-btn', 'publisher-sub-count', 'subscribed', 'Unsubscribe', 'Subscribe');
    wireButton('journalist-follow-btn', 'journalist-follow-count', 'following', 'Unfollow', 'Follow');
  });
})();

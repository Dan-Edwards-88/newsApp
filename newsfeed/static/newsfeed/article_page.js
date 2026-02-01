// Reading progress bar logic and local time enhancements
(function(){
  function onScroll(){
    const bar = document.querySelector('.reading-progress-bar');
    if(!bar) return;
    const doc = document.documentElement;
    const scrollTop = doc.scrollTop || document.body.scrollTop;
    const scrollHeight = doc.scrollHeight - doc.clientHeight;
    const ratio = scrollHeight > 0 ? (scrollTop / scrollHeight) : 0;
    bar.style.width = (ratio * 100).toFixed(2) + '%';
  }
  document.addEventListener('scroll', onScroll, { passive: true });
  document.addEventListener('DOMContentLoaded', onScroll);
})();
document.addEventListener('DOMContentLoaded', () => {
  const panel = document.getElementById('thumbs-panel');
  if (!panel) return;
  const articleId = panel.dataset.article;
  const csrftoken = (() => {
    const name = 'csrftoken=';
    return document.cookie.split(';').map(c => c.trim()).find(c => c.startsWith(name))?.substring(name.length) || '';
  })();
  function updateCounts(data){
    panel.querySelector('.thumb-up-count').textContent = data.up;
    panel.querySelector('.thumb-down-count').textContent = data.down;
    panel.querySelectorAll('.thumb-btn').forEach(btn => btn.classList.remove('active','vote-up','vote-down'));
    if (data.state){
      const activeBtn = panel.querySelector('.thumb-btn[data-dir="'+data.state+'"]');
      if (activeBtn) {
        activeBtn.classList.add('active');
        activeBtn.classList.add(data.state === 'up' ? 'vote-up' : 'vote-down');
      }
    }
  }
  // Initialize from data-user-vote (server rendered)
  const initial = panel.dataset.userVote;
  if (initial) {
    updateCounts({up: panel.querySelector('.thumb-up-count').textContent, down: panel.querySelector('.thumb-down-count').textContent, state: initial});
  }
  panel.querySelectorAll('.thumb-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const dir = btn.dataset.dir;
      fetch(`/articles/${articleId}/thumb/${dir}/`, {
        method: 'POST',
        headers: { 'X-CSRFToken': csrftoken, 'Accept': 'application/json' }
      })
        .then(r => r.json())
        .then(data => { if(!data.error){ updateCounts(data); } });
    });
  });
});
document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('comment-form');
  if (!form) return;
  const textarea = form.querySelector('textarea[name="content"]');
  const parentInput = form.querySelector('input[name="parent"]');
  const counter = form.querySelector('.composer-counter');
  const max = parseInt(textarea?.getAttribute('data-maxlength') || textarea?.getAttribute('maxlength') || '0', 10);
  const replyWrap = form.querySelector('.composer-reply-to');
  const replyUser = form.querySelector('.composer-reply-user');
  const replyCancel = form.querySelector('.composer-reply-cancel');

  // Single-line behavior: prevent newlines and submit on Enter
  if (textarea) {
    const isSingleLine = !!textarea.dataset.singleLine;
    const updateCounter = () => { if(counter && max){ counter.textContent = `${Math.min(textarea.value.length, max)}/${max}`; } };
    updateCounter();
    textarea.addEventListener('input', () => {
      if (isSingleLine) {
        // strip newlines if pasted
        if (textarea.value.includes('\n')) textarea.value = textarea.value.replace(/\n+/g, ' ');
      }
      updateCounter();
    });
    textarea.addEventListener('keydown', (e) => {
      if (isSingleLine && e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        form.requestSubmit?.();
        return;
      }
      if((e.ctrlKey || e.metaKey) && e.key === 'Enter'){
        e.preventDefault();
        form.requestSubmit?.();
      }
    });
  }

  // Ctrl+Enter to submit
  if(textarea){
    textarea.addEventListener('keydown', (e) => {
      if((e.ctrlKey || e.metaKey) && e.key === 'Enter'){
        e.preventDefault();
        form.requestSubmit?.();
      }
    });
  }
  document.querySelectorAll('.comment-reply-link').forEach(link => {
    link.addEventListener('click', e => {
      e.preventDefault();
      const parentId = link.dataset.parent;
      const username = link.dataset.username;
      if (parentInput) parentInput.value = parentId;
      if (replyWrap && replyUser){
        replyUser.textContent = username;
        replyWrap.classList.remove('d-none');
      }
      if (textarea) {
        const mention = '@[' + username + ']';
        if (!textarea.value.startsWith(mention)) {
          textarea.value = mention + ' ' + textarea.value;
        }
        textarea.focus({ preventScroll: true });
        // Smooth scroll to composer
        textarea.scrollIntoView({ behavior: 'smooth', block: 'center' });
        // Ensure caret at end
        const len = textarea.value.length; textarea.setSelectionRange(len, len);
        // Update counter for single-line
        if (counter && max) counter.textContent = `${Math.min(textarea.value.length, max)}/${max}`;
      }
    });
  });
  if (replyCancel){
    replyCancel.addEventListener('click', (e) => {
      e.preventDefault();
      if (parentInput) parentInput.value = '';
      if (replyWrap) replyWrap.classList.add('d-none');
      if (textarea){ textarea.focus(); }
    });
  }
});
(function(){
  function getCookie(name) {
    const m = document.cookie.match('(^|;)\s*' + name + '\s*=\s*([^;]+)');
    return m ? m.pop() : '';
  }
  async function post(url) {
    return fetch(url, { method: 'POST', headers: { 'X-CSRFToken': getCookie('csrftoken'), 'X-Requested-With': 'XMLHttpRequest' }});
  }
  function onClick(e){
    const btn = e.currentTarget;
    const dir = btn.dataset.dir;
    const cid = btn.dataset.comment;
    if(!dir || !cid) return;
    if(btn.disabled) return;
    btn.disabled = true;
    post(`/comments/${cid}/vote/${dir}/`).then(async resp => {
      if(!resp.ok) return;
      const data = await resp.json();
      const li = btn.closest('li[data-comment-id]');
      if(!li) return;
      const wrapper = li.closest('.comments-wrapper');
      const thr = wrapper ? parseInt(wrapper.getAttribute('data-grey-threshold') || '3', 10) : 3;
      const upBtn = li.querySelector('.comment-vote-btn[data-dir="up"]');
      const downBtn = li.querySelector('.comment-vote-btn[data-dir="down"]');
      const upSpan = li.querySelector('.cv-up');
      const downSpan = li.querySelector('.cv-down');
      if(typeof data.up === 'number' && upSpan) upSpan.textContent = data.up;
      if(typeof data.down === 'number' && downSpan) downSpan.textContent = data.down;
      if(upBtn && downBtn){
        upBtn.classList.remove('active','vote-up');
        downBtn.classList.remove('active','vote-down');
        if(data.state === 'up') upBtn.classList.add('active','vote-up');
        if(data.state === 'down') downBtn.classList.add('active','vote-down');
      }
      // grey-out threshold should match server logic (down >= threshold and down > up)
      if(li){
        if(typeof data.down === 'number' && typeof data.up === 'number' && data.down >= thr && data.down > data.up){
          li.classList.add('comment-greyed');
        } else {
          li.classList.remove('comment-greyed');
        }
      }
    }).finally(()=>{
      btn.disabled = false;
    });
  }
  document.addEventListener('DOMContentLoaded', function(){
    document.querySelectorAll('.comment-vote-btn').forEach(b => b.addEventListener('click', onClick));
    // Inline moderation (requires server endpoint; no-op gracefully if missing)
    document.querySelectorAll('.comment-mod .btn').forEach(btn => {
      btn.addEventListener('click', async () => {
        const li = btn.closest('li[data-comment-id]');
        if(!li) return;
        const id = li.getAttribute('data-comment-id');
        const action = btn.dataset.action; // 'hide' | 'unhide'
        try {
          const resp = await post(`/comments/${id}/${action || 'hide'}/`);
          if (resp.ok) {
            if(action === 'hide') li.classList.add('opacity-50');
            if(action === 'unhide') li.classList.remove('opacity-50');
          }
        } catch(e) { /* ignore */ }
      });
    });
    // Auto-init any Bootstrap toasts that are already .show
    try {
      const toasts = document.querySelectorAll('.toast.show');
      if (toasts.length) {
        // Bootstrap 5: construct to apply delay/auto-hide if present
        // global bootstrap may be available via bundle
        if (window.bootstrap && window.bootstrap.Toast) {
          toasts.forEach(t => new window.bootstrap.Toast(t));
        }
      }
    } catch(e) { /* ignore */ }
  });
})();
(function(){
  function ensureButton(){
    if(document.querySelector('.back-to-top')) return;
    const a = document.createElement('a');
    a.href = '#top';
    a.className = 'back-to-top';
    a.setAttribute('aria-label','Back to top');
    a.innerHTML = '<i class="bi bi-arrow-up"></i>';
    document.body.appendChild(a);
  }
  function onScroll(){
    const btn = document.querySelector('.back-to-top');
    if(!btn) return;
    const y = window.scrollY || document.documentElement.scrollTop;
    if(y > 400) btn.classList.add('show'); else btn.classList.remove('show');
  }
  function onClick(e){
    const btn = e.target.closest('.back-to-top');
    if(!btn) return;
    e.preventDefault();
    window.scrollTo({top:0, behavior: 'smooth'});
  }
  document.addEventListener('DOMContentLoaded', () => { ensureButton(); onScroll(); });
  document.addEventListener('scroll', onScroll, {passive:true});
  document.addEventListener('click', onClick);
})();

(function(){
  const key = 'theme-preference';
  const getStored = () => localStorage.getItem(key) || 'light';
  const setStored = (v) => localStorage.setItem(key, v);
  const apply = (v) => {
    document.documentElement.setAttribute('data-bs-theme', v);
    const btn = document.getElementById('themeToggle');
    if(btn){
      const icon = btn.querySelector('i');
      if(icon){
        icon.classList.remove('bi-moon-stars','bi-sun');
        icon.classList.add(v === 'light' ? 'bi-moon-stars' : 'bi-sun');
      }
    }
    // Logo swap
    const logo = document.querySelector('.logo-icon[data-dark-src]');
    if(logo){
      const lightSrc = logo.getAttribute('src');
      const darkSrc = logo.getAttribute('data-dark-src');
      if(v === 'dark' && darkSrc && !logo.dataset.modeSwapped){
        logo.dataset.lightSrc = lightSrc;
        logo.setAttribute('src', darkSrc);
        logo.dataset.modeSwapped = 'true';
      } else if(v === 'light' && logo.dataset.lightSrc){
        logo.setAttribute('src', logo.dataset.lightSrc);
        delete logo.dataset.modeSwapped;
      }
    }
  };
  const toggle = () => {
    const next = getStored() === 'light' ? 'dark' : 'light';
    setStored(next);
    apply(next);
  };

  document.addEventListener('DOMContentLoaded', () => {
    apply(getStored());
    const btn = document.getElementById('themeToggle');
    if (btn) btn.addEventListener('click', toggle);
    // Ensure modals render at body level to avoid clipping inside overflow/transform containers
    (function(){
      const modals = document.querySelectorAll('.modal [data-move-to-body], .modal[data-move-to-body]');
      modals.forEach(node => {
        const modal = node.closest('.modal');
        if (modal && modal.parentElement !== document.body) {
          document.body.appendChild(modal);
        }
      });
    })();

    // Delete Article modal wiring
    (function(){
      const triggerSelector = '.js-open-delete-modal';
      const modalEl = document.getElementById('deleteArticleModal');
      if (!modalEl) return;
  const titleEl = modalEl.querySelector('#deleteArticleTitle');
  const bodyEl = modalEl.querySelector('.modal-body');
      const formEl = modalEl.querySelector('#deleteArticleForm');
      document.querySelectorAll(triggerSelector).forEach(btn => {
        if (btn.dataset.bound === '1') return;
        btn.addEventListener('click', () => {
          const title = btn.getAttribute('data-article-title') || 'this article';
          const action = btn.getAttribute('data-action-url') || '#';
          if (titleEl) {
            titleEl.textContent = title;
          } else if (bodyEl) {
            bodyEl.innerHTML = `Are you sure you want to delete <strong>${title.replace(/</g,'&lt;').replace(/>/g,'&gt;')}</strong>? This action cannot be undone.`;
          }
          if (formEl) formEl.setAttribute('action', action);
          const modal = new bootstrap.Modal(modalEl);
          modal.show();
        });
        btn.dataset.bound = '1';
      });
    })();

    // Relinquish Editor Role modal wiring
    (function(){
      const triggerSelector = '.js-open-relinquish-editor-modal';
      const modalEl = document.getElementById('relinquishEditorModal');
      if (!modalEl) return;
      const bodyEl = modalEl.querySelector('.modal-body');
      const formEl = modalEl.querySelector('#relinquishEditorForm');
      document.querySelectorAll(triggerSelector).forEach(btn => {
        if (btn.dataset.bound === '1') return;
        btn.addEventListener('click', () => {
          const pub = btn.getAttribute('data-publisher-name') || 'this publisher';
          const action = btn.getAttribute('data-action-url') || '#';
          if (bodyEl) {
            const safePub = pub.replace(/</g,'&lt;').replace(/>/g,'&gt;');
            bodyEl.innerHTML = `Are you sure you want to relinquish your editor role at <strong>${safePub}</strong>? You may lose access to publisher tools.`;
          }
          if (formEl) formEl.setAttribute('action', action);
          const modal = new bootstrap.Modal(modalEl);
          modal.show();
        });
        btn.dataset.bound = '1';
      });
    })();

    // Relinquish Journalist Role modal wiring
    (function(){
      const triggerSelector = '.js-open-relinquish-journalist-modal';
      const modalEl = document.getElementById('relinquishJournalistModal');
      if (!modalEl) return;
      const bodyEl = modalEl.querySelector('.modal-body');
      const formEl = modalEl.querySelector('#relinquishJournalistForm');
      document.querySelectorAll(triggerSelector).forEach(btn => {
        if (btn.dataset.bound === '1') return;
        btn.addEventListener('click', () => {
          const pub = btn.getAttribute('data-publisher-name') || 'this publisher';
          const action = btn.getAttribute('data-action-url') || '#';
          if (bodyEl) {
            const safePub = pub.replace(/</g,'&lt;').replace(/>/g,'&gt;');
            bodyEl.innerHTML = `Are you sure you want to relinquish your journalist role at <strong>${safePub}</strong>?`;
          }
          if (formEl) formEl.setAttribute('action', action);
          const modal = new bootstrap.Modal(modalEl);
          modal.show();
        });
        btn.dataset.bound = '1';
      });
    })();
    // Password reset complete auto-redirect (optional UX enhancement)
    (function(){
      const completeHeader = document.querySelector('.card-header h2.h6.mb-0');
      if(completeHeader && /Password Updated/i.test(completeHeader.textContent || '')){
        const loginUrlEl = document.querySelector('a.btn.btn-primary[href*="login"]');
        if(loginUrlEl){
          let seconds = 8; // countdown duration
          const alertBox = document.querySelector('.alert.alert-success');
          if(alertBox){
            const note = document.createElement('p');
            note.className = 'small text-muted mb-0 mt-2';
            note.setAttribute('id','auto-redirect-msg');
            note.textContent = `Redirecting to login in ${seconds}s...`;
            alertBox.appendChild(note);
            const interval = setInterval(()=>{
              seconds -= 1;
              if(seconds <= 0){ clearInterval(interval); window.location.href = loginUrlEl.getAttribute('href'); return; }
              note.textContent = `Redirecting to login in ${seconds}s...`;
            },1000);
          }
        }
      }
    })();
    // Password toggle buttons (re-used across pages like signup and reset)
    (function() {
      function toggleInput(btn){
        const targetId = btn.getAttribute('data-target');
        const input = document.getElementById(targetId);
        if (!input) return;
        const showing = input.type === 'text';
        input.type = showing ? 'password' : 'text';
        btn.setAttribute('aria-pressed', String(!showing));
        btn.classList.toggle('bi-eye');
        btn.classList.toggle('bi-eye-slash');
        btn.setAttribute('aria-label', showing ? 'Show password' : 'Hide password');
      }
      const toggles = document.querySelectorAll('.password-toggle-icon');
      toggles.forEach(btn => {
        if (btn.dataset.bound === '1') return; // avoid duplicate bindings
        btn.addEventListener('click', () => toggleInput(btn));
        btn.addEventListener('keydown', (e) => { if(e.key===' '||e.key==='Enter'){ e.preventDefault(); toggleInput(btn);} });
        btn.dataset.bound = '1';
      });
    })();
    // Password reset confirm enhancements (strength meter)
    (function() {
      const pw1 = document.getElementById('id_new_password1');
      const bar = document.getElementById('pw-strength-bar');
      const label = document.getElementById('pw-strength-label');
      const lenLbl = document.getElementById('pw-length');
      if (!pw1) return; // only on confirm page
      function classify(score) {
        if (score <= 25) return {cls:'bg-danger', text:'Very weak'};
        if (score <= 50) return {cls:'bg-warning', text:'Weak'};
        if (score <= 75) return {cls:'bg-info', text:'Medium'};
        return {cls:'bg-success', text:'Strong'};
      }
      function computeScore(val){
        let score = 0; if(!val) return 0; const length = val.length;
        score += Math.min(40, length * 4);
        if (/[a-z]/.test(val)) score += 10;
        if (/[A-Z]/.test(val)) score += 10;
        if (/\d/.test(val)) score += 15;
        if (/[^A-Za-z0-9]/.test(val)) score += 15;
        const variety = [/[a-z]/,/[A-Z]/,/\d/,/[^A-Za-z0-9]/].reduce((a,r)=>a+(r.test(val)?1:0),0);
        score += (variety >= 3 ? 10 : 0);
        return Math.min(100, score);
      }
      function update(){
        const val = pw1.value; const score = computeScore(val); const info = classify(score);
        if(bar){ bar.className = 'progress-bar ' + info.cls; bar.style.width = score + '%'; }
        if(label){ label.textContent = 'Strength: ' + info.text; }
        if(lenLbl){ lenLbl.textContent = val ? val.length + ' chars' : ''; }
      }
      pw1.addEventListener('input', update); update();
    })();

    // Signup password strength meter
    (function() {
      const pw = document.getElementById('id_password1');
      const bar = document.getElementById('signup-pw-bar');
      const label = document.getElementById('signup-pw-label');
      const lenLbl = document.getElementById('signup-pw-length');
      if (!pw || !bar || !label) return;
      function classify(score) {
        if (score <= 25) return {cls:'bg-danger', text:'Very weak'};
        if (score <= 50) return {cls:'bg-warning', text:'Weak'};
        if (score <= 75) return {cls:'bg-info', text:'Medium'};
        return {cls:'bg-success', text:'Strong'};
      }
      function computeScore(val){
        let score = 0; if(!val) return 0; const length = val.length;
        score += Math.min(40, length * 4);
        if (/[a-z]/.test(val)) score += 10;
        if (/[A-Z]/.test(val)) score += 10;
        if (/\d/.test(val)) score += 15;
        if (/[^A-Za-z0-9]/.test(val)) score += 15;
        const variety = [/[a-z]/,/[A-Z]/,/\d/,/[^A-Za-z0-9]/].reduce((a,r)=>a+(r.test(val)?1:0),0);
        score += (variety >= 3 ? 10 : 0);
        return Math.min(100, score);
      }
      function update(){
        const val = pw.value; const score = computeScore(val); const info = classify(score);
        if(bar){ bar.className = 'progress-bar ' + info.cls; bar.style.width = score + '%'; }
        if(label){ label.textContent = 'Strength: ' + info.text; }
        if(lenLbl){ lenLbl.textContent = val ? val.length + ' chars' : ''; }
      }
      pw.addEventListener('input', update); update();
    })();

    // Display Picture: avatar cropper (bounded to image)
    (function(){
      function initAvatarCropper(){
        const drop = document.getElementById('avatar-dropzone');
        if (!drop) return; // only on Display Picture page
        const imgEl = document.getElementById('avatar-crop-source');
        const preview = document.getElementById('avatar-preview');
        // Try common selectors for Django form fields
        const fileInput = document.querySelector('input[type="file"][name$="photo"], #id_photo');
        const xF = document.querySelector('input[name$="avatar_crop_x"], #id_avatar_crop_x');
        const yF = document.querySelector('input[name$="avatar_crop_y"], #id_avatar_crop_y');
        const wF = document.querySelector('input[name$="avatar_crop_w"], #id_avatar_crop_w');
        const hF = document.querySelector('input[name$="avatar_crop_h"], #id_avatar_crop_h');
        if (!imgEl || !fileInput) return;
        let cropper = null;

        function openFilePicker(){
          if (drop.classList.contains('has-preview')) return; // block clicks while cropping
          fileInput.click();
        }
        function clamp(val){ return Math.max(0, val || 0); }
        function loadFile(file){
          if(!file || !file.type || !file.type.startsWith('image/')) return;
          const reader = new FileReader();
          reader.onload = () => {
            imgEl.src = reader.result;
            imgEl.classList.remove('d-none');
            if (preview) preview.classList.add('d-none');
            drop.classList.add('has-preview'); // disable clicks/padding/border while cropping
            if (cropper) { cropper.destroy(); cropper = null; }
            // Ensure Cropper is available
            if (typeof window.Cropper !== 'function') return;
            cropper = new Cropper(imgEl, {
              aspectRatio: 1,
              viewMode: 2, // fully constrain crop box to the image
              dragMode: 'move',
              autoCropArea: 1,
              background: false,
              modal: true,
              guides: true,
              highlight: false,
              center: true,
              responsive: true,
              toggleDragModeOnDblclick: false,
              crop: function(e){
                const d = e.detail || {};
                if (xF) xF.value = String(clamp(Math.floor(d.x || 0)));
                if (yF) yF.value = String(clamp(Math.floor(d.y || 0)));
                if (wF) wF.value = String(clamp(Math.floor(d.width || 0)));
                if (hF) hF.value = String(clamp(Math.floor(d.height || 0)));
              },
            });
          };
          reader.readAsDataURL(file);
        }

        // Event bindings
        drop.addEventListener('click', (e) => {
          if (drop.classList.contains('has-preview')) { e.preventDefault(); return; }
          openFilePicker();
        });
        drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('border-primary'); });
        drop.addEventListener('dragleave', e => { e.preventDefault(); drop.classList.remove('border-primary'); });
        drop.addEventListener('drop', e => {
          e.preventDefault(); drop.classList.remove('border-primary');
          const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
          if (fileInput && file){
            try {
              const dt = new DataTransfer(); dt.items.add(file); fileInput.files = dt.files;
            } catch(_) { /* Ignore readonly FileList environments */ }
          }
          loadFile(file);
        });
        fileInput.addEventListener('change', e => {
          const file = e.target && e.target.files && e.target.files[0];
          loadFile(file);
        });
      }

      // Wait for Cropper (from CDN) to be available
      const start = () => {
        if (typeof window.Cropper === 'function') {
          initAvatarCropper();
        } else {
          // Retry for a short period in case scripts load slightly later
          let tries = 0;
          const iv = setInterval(() => {
            if (typeof window.Cropper === 'function') { clearInterval(iv); initAvatarCropper(); }
            else if (++tries > 30) { clearInterval(iv); }
          }, 100);
        }
      };
      start();
    })();
  });
})();

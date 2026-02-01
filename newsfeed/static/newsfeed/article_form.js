(function(){
  let cropper = null;
  const input = document.getElementById('id_images');
  const dropZone = document.getElementById('drop-zone');
  const cropContainer = document.getElementById('crop-container');
  const preview = document.getElementById('main-image-preview');
  const fx = document.getElementById('id_main_image_crop_x');
  const fy = document.getElementById('id_main_image_crop_y');
  const fw = document.getElementById('id_main_image_crop_w');
  const fh = document.getElementById('id_main_image_crop_h');

  function setInputInterception(enabled){
    if (!dropZone) return;
    // When enabled=false (i.e., an image is present), prevent the input from intercepting clicks
    if (enabled === false) {
      dropZone.classList.add('has-preview');
    } else {
      dropZone.classList.remove('has-preview');
    }
  }

  function bindCropper(){
    if (!preview || !window.Cropper) return;
    if (cropper) { cropper.destroy(); cropper = null; }
    cropper = new Cropper(preview, {
      aspectRatio: 4/3,
      viewMode: 1, // restrict the crop box to not exceed the canvas
      autoCropArea: 1,
      background: false,
      movable: true,
      zoomable: true,
      scalable: true,
      dragMode: 'move',
      responsive: true,
      crop(ev){
        if(!fx||!fy||!fw||!fh) return;
        fx.value = Math.round(ev.detail.x);
        fy.value = Math.round(ev.detail.y);
        fw.value = Math.round(ev.detail.width);
        fh.value = Math.round(ev.detail.height);
      }
    });
  }

  function loadFile(file){
    if (!file || !file.type || !file.type.startsWith('image/')) return;
    const reader = new FileReader();
    reader.onload = (e)=>{
      if (!preview || !cropContainer) return;
      preview.src = e.target.result;
      cropContainer.classList.remove('d-none');
      // Ensure container maintains preview aspect and bounds
      bindCropper();
      setInputInterception(false);
      // Hide helper text when preview is visible
      const help = dropZone && dropZone.querySelector('.dz-help');
      if (help) help.classList.add('d-none');
    };
    reader.readAsDataURL(file);
  }

  if (input){
    input.addEventListener('change', (e)=>{
      const file = e.target.files && e.target.files[0];
      loadFile(file);
    });
  }

  if (dropZone){
    dropZone.addEventListener('click', ()=>{
      // clicking zone triggers input only when no preview is present
      if (!dropZone.classList.contains('has-preview')) {
        input && input.click();
      }
    });
    dropZone.addEventListener('dragover', (e)=>{ e.preventDefault(); dropZone.classList.add('border-primary'); });
    dropZone.addEventListener('dragleave', ()=> dropZone.classList.remove('border-primary'));
    dropZone.addEventListener('drop', (e)=>{
      e.preventDefault(); dropZone.classList.remove('border-primary');
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (input && file){
        const dt = new DataTransfer(); dt.items.add(file); input.files = dt.files; // sync to input for form post
      }
      loadFile(file);
    });
  }
})();
(function(){
  // Transform a plain text input (comma-separated tags) into a pill/tag editor
  const input = document.getElementById('id_tags');
  if (!input) return;

  // Build container
  const container = document.createElement('div');
  container.className = 'tags-editor form-control d-flex flex-wrap gap-2 align-items-center position-relative';
  container.setAttribute('role', 'list');

  // Hide original input but keep it in the form
  input.classList.add('d-none');
  input.parentNode.insertBefore(container, input.nextSibling);

  // Mini input for entering new tags
  const mini = document.createElement('input');
  mini.type = 'text';
  mini.className = 'tags-editor-input flex-grow-1';
  mini.setAttribute('aria-label', 'Add tag');
  mini.placeholder = input.getAttribute('placeholder') || 'Add tag';
  container.appendChild(mini);

  // Suggestions dropdown
  const SUGGESTIONS = [
    'News','Politics','Technology','Tech','Business','Sport','Sports','AFL','Music','Courts','Crime','Agriculture','War','Conflict'
  ];
  const suggBox = document.createElement('div');
  suggBox.className = 'tags-suggestions list-group d-none';
  container.appendChild(suggBox);
  let activeIndex = -1;

  const state = { tags: [] };

  function normalizeTag(t){
    if (!t) return '';
    // strip leading #, trim, collapse spaces
    t = (''+t).replace(/^#+/, '').trim().replace(/\s+/g, ' ');
    // length guard
    if (t.length > 32) t = t.slice(0,32);
    return t;
  }

  function setHiddenValue(){
    input.value = state.tags.join(', ');
  }

  function dedupePush(tag){
    const key = tag.toLowerCase();
    if (!tag) return;
    const exists = state.tags.some(x => x.toLowerCase() === key);
    if (!exists) state.tags.push(tag);
  }

  function slugifyTopic(t){
    return (t || '')
      .toLowerCase()
      .normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '') // strip accents
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '');
  }

  function render(){
    // remove existing pills (leave mini input)
    [...container.querySelectorAll('.tag-pill')].forEach(n => n.remove());
    state.tags.forEach((t, idx)=>{
  const pill = document.createElement('span');
  pill.className = 'tag-pill';
      const topic = slugifyTopic(t);
      if (topic) pill.classList.add(`topic-${topic}`);
      pill.setAttribute('role', 'listitem');
      pill.textContent = t;
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'btn-close';
  btn.setAttribute('aria-label', `Remove ${t}`);
      btn.addEventListener('click', ()=>{
        state.tags.splice(idx,1);
        setHiddenValue();
        render();
        mini.focus();
      });
      pill.appendChild(btn);
      container.insertBefore(pill, mini);
    });
  }

  function showSuggestions(prefix){
    const q = (prefix || '').trim().toLowerCase();
    const existing = new Set(state.tags.map(t=>t.toLowerCase()));
    let list = SUGGESTIONS.filter(s => s.toLowerCase().startsWith(q) && !existing.has(s.toLowerCase()));
    // If empty and no query yet, show a short popular list
    if (!q) {
      list = SUGGESTIONS.filter(s => !existing.has(s.toLowerCase())).slice(0, 8);
    }
    suggBox.innerHTML = '';
    activeIndex = -1;
    if (list.length === 0){
      suggBox.classList.add('d-none');
      return;
    }
    list.forEach((s, idx)=>{
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'list-group-item list-group-item-action';
      item.textContent = s;
      item.addEventListener('mousedown', (e)=>{ // mousedown to run before input blur
        e.preventDefault();
        addTag(s);
        mini.value = '';
        setHiddenValue();
        render();
        hideSuggestions();
      });
      suggBox.appendChild(item);
    });
    suggBox.classList.remove('d-none');
  }

  function hideSuggestions(){
    suggBox.classList.add('d-none');
    activeIndex = -1;
  }

  function moveActive(delta){
    const items = Array.from(suggBox.querySelectorAll('.list-group-item'));
    if (items.length === 0) return;
    activeIndex = (activeIndex + delta + items.length) % items.length;
    items.forEach((el, i)=> el.classList.toggle('active', i===activeIndex));
  }

  function pickActive(){
    const active = suggBox.querySelector('.list-group-item.active');
    if (!active) return false;
    addTag(active.textContent || '');
    mini.value = '';
    setHiddenValue();
    render();
    hideSuggestions();
    return true;
  }

  function addTag(raw){
    const tag = normalizeTag(raw);
    if (tag) dedupePush(tag);
  }

  function commitCurrent(){
    const raw = mini.value;
    const pieces = raw.split(/[,#\s]+/).filter(Boolean);
    pieces.forEach(addTag);
    mini.value = '';
    setHiddenValue();
    render();
  }

  // Seed from existing value
  if (input.value){
    input.value.split(',').map(s=>normalizeTag(s)).filter(Boolean).forEach(dedupePush);
    setHiddenValue();
    render();
  }

  // Handlers
  mini.addEventListener('keydown', (e)=>{
    if (e.key === 'Enter'){
      e.preventDefault();
      if (!pickActive()) commitCurrent();
    } else if (e.key === ','){
      e.preventDefault();
      commitCurrent();
    } else if (e.key === ' '){
      // Space acts as delimiter if not empty
      if (mini.value.trim()){
        e.preventDefault();
        commitCurrent();
      }
    } else if (e.key === 'ArrowDown'){
      e.preventDefault();
      showSuggestions(mini.value);
      moveActive(+1);
    } else if (e.key === 'ArrowUp'){
      e.preventDefault();
      showSuggestions(mini.value);
      moveActive(-1);
    } else if (e.key === 'Backspace' && !mini.value){
      // backspace with empty input removes last tag
      state.tags.pop();
      setHiddenValue();
      render();
    }
  });

  mini.addEventListener('input', ()=>{
    showSuggestions(mini.value);
  });

  mini.addEventListener('focus', ()=>{
    showSuggestions(mini.value);
  });

  mini.addEventListener('blur', (e)=>{
    // Delay hiding to allow mousedown on suggestions to register
    setTimeout(()=> hideSuggestions(), 120);
    if (mini.value.trim()) commitCurrent();
  });

  // Keep hidden field synced before submit (extra safety)
  const form = input.closest('form');
  if (form){
    form.addEventListener('submit', ()=>{
      if (mini.value.trim()) commitCurrent();
      setHiddenValue();
    });
  }
})();

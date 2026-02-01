// Generic local time & relative label updater for elements with class 'dt' and data-dt ISO strings
(function(){
  function relativeLabel(d){
    const now = new Date();
    const diffMs = now - d;
    if(diffMs >=0 && diffMs < 3600_000){
      const mins = Math.floor(diffMs / 60000);
      if(mins <= 0) return 'Just now';
      if(mins === 1) return '1 minute ago';
      return mins + ' minutes ago';
    }
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const targetDay = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    const dayDiff = Math.floor((today - targetDay)/86400000);
    const timePart = d.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
  if(dayDiff === 0) return 'Today at ' + timePart;
  if(dayDiff === 1) return 'Yesterday at ' + timePart;
    return d.toLocaleDateString(undefined, {weekday:'short', month:'short', day:'numeric', year:'numeric'}) + ' ' + timePart;
  }
  function parseDateElement(el){
    // Prefer epoch if present for precision
    const epoch = el.getAttribute('data-epoch');
    if(epoch){
      const ms = parseInt(epoch, 10);
      if(!isNaN(ms)) return new Date(ms);
    }
    const iso = el.getAttribute('data-dt');
    if(!iso) return null;
    // Ensure 'Z' or timezone info is handled (new Date handles ISO8601 natively)
    const d = new Date(iso);
    return isNaN(d) ? null : d;
  }
  function refreshDates(){
    document.querySelectorAll('.dt[data-dt], .dt[data-epoch]').forEach(el => {
      const d = parseDateElement(el);
      if(!d) return;
      const label = relativeLabel(d);
      if(el.dataset.prefix === 'posted' || el.textContent.startsWith('Posted ')){
        el.textContent = 'Posted ' + label;
      } else {
        el.textContent = label;
      }
    });
  }
  document.addEventListener('DOMContentLoaded', () => {
    refreshDates();
    setInterval(refreshDates, 60_000);
  });
})();

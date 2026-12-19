// shared behaviour for zh / en landing pages
(function(){
  const REPO='https://github.com/lifei68801/e2e-video-generation';
  const T=window.SITE_TEXT||{copied:'Copied',star:'Star'};

  // play videos only while visible
  const io=new IntersectionObserver(es=>es.forEach(e=>{
    const v=e.target;
    if(e.isIntersecting){if(v.preload!=='auto')v.preload='auto';v.play().catch(()=>{})}else v.pause();
  }),{rootMargin:'200px'});
  document.querySelectorAll('video[data-auto]').forEach(v=>{v.muted=true;io.observe(v)});

  // lightbox: video (with sound) or image
  const lb=document.getElementById('lb');
  function openLb(src,isImg){
    lb.querySelectorAll('video,img').forEach(n=>n.remove());
    const el=document.createElement(isImg?'img':'video');
    el.src=src;
    if(!isImg){el.controls=true;el.playsInline=true;el.autoplay=true}
    lb.appendChild(el);lb.classList.add('on');
  }
  function closeLb(){lb.querySelectorAll('video').forEach(v=>v.pause());lb.classList.remove('on')}
  document.addEventListener('click',e=>{
    const a=e.target.closest('[data-lb],[data-zoom]');
    if(!a)return;
    e.preventDefault();
    if(a.dataset.zoom)openLb(a.dataset.zoom,true);else openLb(a.getAttribute('href'),false);
  });
  lb.addEventListener('click',e=>{if(e.target.tagName!=='VIDEO')closeLb()});
  document.addEventListener('keydown',e=>{if(e.key==='Escape')closeLb()});

  // copy buttons
  const toast=document.getElementById('toast');
  function say(h){toast.innerHTML=h;toast.classList.add('on');clearTimeout(say.t);say.t=setTimeout(()=>toast.classList.remove('on'),3400)}
  document.querySelectorAll('[data-copy]').forEach(b=>b.addEventListener('click',()=>{
    const txt=document.getElementById('c-'+b.dataset.copy).textContent;
    navigator.clipboard.writeText(txt).then(()=>say(`${T.copied} <a href="${REPO}">${T.star}</a> ⭐`));
  }));

  // live star count
  fetch('https://api.github.com/repos/lifei68801/e2e-video-generation').then(r=>r.ok?r.json():null).then(j=>{
    if(!j||!j.stargazers_count)return;
    document.querySelectorAll('[data-count]').forEach(e=>{e.textContent=j.stargazers_count;e.classList.add('on')});
  }).catch(()=>{});

  addEventListener('scroll',()=>document.getElementById('nav').classList.toggle('scrolled',scrollY>8),{passive:true});
})();

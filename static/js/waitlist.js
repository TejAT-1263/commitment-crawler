// Registered first so buttons keep working even if later code throws
// (function declarations below are hoisted). See actions.js.
window.CC_ACTIONS = window.CC_ACTIONS || {};
Object.assign(window.CC_ACTIONS, {
  closeSuccess: function(){ closeSuccess(); },
  wl:           function(el){ wl(el.dataset.src); },
  fillTry:      function(el){ fillTry(el); },
  runDetect:    function(){ runDetect(); },
});

// ── SCROLL PROGRESS ─────────────────────────────────────────────────────────
const progressBar = document.getElementById('scroll-progress');
window.addEventListener('scroll', () => {
  const pct = scrollY / (document.body.scrollHeight - innerHeight) * 100;
  progressBar.style.width = Math.min(pct, 100) + '%';
}, {passive:true});

// ── CURSOR ──────────────────────────────────────────────────────────────────
const spotlight = document.getElementById('spotlight');
const dot = document.getElementById('cursor-dot');
let mx = innerWidth/2, my = innerHeight/2, sx = mx, sy = my;
document.addEventListener('mousemove', e => { mx=e.clientX; my=e.clientY; dot.style.left=mx+'px'; dot.style.top=my+'px'; });
(function animS(){ sx+=(mx-sx)*.08; sy+=(my-sy)*.08; spotlight.style.left=sx+'px'; spotlight.style.top=sy+'px'; requestAnimationFrame(animS); })();
function refreshHoverListeners(){
  document.querySelectorAll('a,button,.try-chip,.scenario-dot').forEach(el => {
    el.addEventListener('mouseenter', ()=>dot.classList.add('hovering'));
    el.addEventListener('mouseleave', ()=>dot.classList.remove('hovering'));
  });
}
refreshHoverListeners();

// ── BUTTON RIPPLE ────────────────────────────────────────────────────────────
document.addEventListener('click', e => {
  const btn = e.target.closest('.wl-btn, .nav-cta, .try-btn');
  if (!btn) return;
  const r = btn.getBoundingClientRect();
  const rip = document.createElement('span');
  rip.className = 'ripple';
  const size = Math.max(r.width, r.height);
  rip.style.cssText = `width:${size}px;height:${size}px;left:${e.clientX-r.left-size/2}px;top:${e.clientY-r.top-size/2}px`;
  btn.appendChild(rip);
  setTimeout(() => rip.remove(), 700);
});

// ── THREE.JS NEURAL NETWORK ─────────────────────────────────────────────────
(function(){
  const canvas = document.getElementById('bg-canvas');
  const renderer = new THREE.WebGLRenderer({canvas, alpha:true, antialias:true});
  renderer.setPixelRatio(Math.min(devicePixelRatio,2));
  renderer.setSize(innerWidth,innerHeight);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(75,innerWidth/innerHeight,.1,1000);
  camera.position.z = 50;
  const mobile = innerWidth < 768;
  const COUNT=mobile?50:100, RXY=mobile?55:85, RZ=mobile?18:38, DTHRESH=mobile?14:19;
  const pos=new Float32Array(COUNT*3), vel=[], col=new Float32Array(COUNT*3);
  const palette=[[.388,.4,.945],[.545,.361,.965],[.024,.714,.831]];
  for(let i=0;i<COUNT;i++){
    pos[i*3]=(Math.random()-.5)*RXY*2; pos[i*3+1]=(Math.random()-.5)*RXY; pos[i*3+2]=(Math.random()-.5)*RZ*2;
    vel.push({x:(Math.random()-.5)*.022,y:(Math.random()-.5)*.018,z:(Math.random()-.5)*.007});
    const c=palette[Math.floor(Math.random()*palette.length)];
    col[i*3]=c[0];col[i*3+1]=c[1];col[i*3+2]=c[2];
  }
  const geo=new THREE.BufferGeometry();
  geo.setAttribute('position',new THREE.BufferAttribute(pos,3));
  geo.setAttribute('color',new THREE.BufferAttribute(col,3));
  scene.add(new THREE.Points(geo,new THREE.PointsMaterial({size:.4,vertexColors:true,transparent:true,opacity:.7,sizeAttenuation:true})));
  const lineMat=new THREE.LineBasicMaterial({color:0x6366f1,transparent:true,opacity:.1});
  let lines=null;
  function updateLines(){
    const lp=[];
    for(let i=0;i<COUNT;i++) for(let j=i+1;j<COUNT;j++){
      const dx=pos[i*3]-pos[j*3],dy=pos[i*3+1]-pos[j*3+1],dz=pos[i*3+2]-pos[j*3+2];
      if(Math.sqrt(dx*dx+dy*dy+dz*dz)<DTHRESH&&lp.length<900)
        lp.push(pos[i*3],pos[i*3+1],pos[i*3+2],pos[j*3],pos[j*3+1],pos[j*3+2]);
    }
    if(lines) scene.remove(lines);
    if(lp.length){const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.BufferAttribute(new Float32Array(lp),3));lines=new THREE.LineSegments(g,lineMat);scene.add(lines);}
  }
  let cmx=0,cmy=0;
  document.addEventListener('mousemove',e=>{cmx=(e.clientX/innerWidth-.5)*2;cmy=-(e.clientY/innerHeight-.5)*2});
  function animate(){
    requestAnimationFrame(animate);
    const p=geo.attributes.position.array;
    for(let i=0;i<COUNT;i++){
      p[i*3]+=vel[i].x;p[i*3+1]+=vel[i].y;p[i*3+2]+=vel[i].z;
      if(Math.abs(p[i*3])>RXY)vel[i].x*=-1;
      if(Math.abs(p[i*3+1])>RXY*.6)vel[i].y*=-1;
      if(Math.abs(p[i*3+2])>RZ)vel[i].z*=-1;
    }
    geo.attributes.position.needsUpdate=true;
    if(!mobile)updateLines();
    camera.position.x+=(cmx*7-camera.position.x)*.022;
    camera.position.y+=(cmy*3.5-camera.position.y)*.022;
    camera.lookAt(scene.position);
    renderer.render(scene,camera);
  }
  animate();
  window.addEventListener('resize',()=>{camera.aspect=innerWidth/innerHeight;camera.updateProjectionMatrix();renderer.setSize(innerWidth,innerHeight);});
})();

// ── GSAP ANIMATIONS ─────────────────────────────────────────────────────────
gsap.registerPlugin(ScrollTrigger);
gsap.from('#hero-pill',   {opacity:0,y:16,duration:.65,ease:'power2.out',delay:.05});
gsap.from('#hero-h1',     {opacity:0,y:40,duration:.9, ease:'power3.out',delay:.18});
gsap.from('#hero-sub',    {opacity:0,y:28,duration:.75,ease:'power2.out',delay:.36});
gsap.from('#hero-form',   {opacity:0,y:22,duration:.7, ease:'power2.out',delay:.5});
gsap.from('#hero-trust',  {opacity:0,y:14,duration:.65,ease:'power2.out',delay:.62});
gsap.from('#mockup-wrap', {opacity:0,x:48,duration:1,  ease:'power3.out',delay:.28});
document.querySelectorAll('.reveal').forEach((el,i)=>{
  gsap.to(el,{opacity:1,y:0,duration:.7,ease:'power2.out',delay:(i%3)*.06,
    scrollTrigger:{trigger:el,start:'top 88%',toggleActions:'play none none none'}});
});

// ── LIVE SPOT COUNTER ────────────────────────────────────────────────────────
(async function(){
  try{
    const r = await fetch('/waitlist/count');
    if(!r.ok) return;
    const {count} = await r.json();
    const remaining = Math.max(0, 50 - (count||0));
    const el = document.getElementById('spots-left');
    if(el) el.textContent = remaining;
  }catch{}
})();

// ── ANIMATED HERO MOCKUP ─────────────────────────────────────────────────────
const SCENARIOS = [
  {
    initials:'AK', gradient:'linear-gradient(135deg,#6366f1,#8b5cf6)', name:'Aiden Kim',
    msg:'@sarah I\'ll send you the proposal draft + revised budget by Friday 5 PM',
    boldWords:['Friday','5 PM'],
    task:'Send proposal draft + budget to Sarah',
    deadline:'Friday at 5:00 PM', urgency:'High',
    quote:'I\'ll send you the proposal draft + revised budget by Friday 5 PM'
  },
  {
    initials:'RS', gradient:'linear-gradient(135deg,#0891b2,#06b6d4)', name:'Raj Singh',
    msg:'main kal tak client ka report bhej deta hun, tension mat lo',
    boldWords:['kal tak'],
    task:'Send client report',
    deadline:'Kal tak (by tomorrow)', urgency:'High',
    quote:'main kal tak client ka report bhej deta hun'
  },
  {
    initials:'MT', gradient:'linear-gradient(135deg,#7c3aed,#a855f7)', name:'Maya Tran',
    msg:'I\'ll finish the API endpoints and push to staging by EOD today',
    boldWords:['EOD today'],
    task:'Finish API endpoints and push to staging',
    deadline:'Today at 5:00 PM', urgency:'High',
    quote:'I\'ll finish the API endpoints and push to staging by EOD today'
  }
];

let scIdx = 0;
let mockupRunning = true;

// Build scenario dots
const dotsContainer = document.getElementById('scenario-dots');
SCENARIOS.forEach((_,i)=>{
  const d = document.createElement('div');
  d.className = 'scenario-dot' + (i===0?' active':'');
  d.addEventListener('click', ()=>{ scIdx = i; runScenario(i, true); });
  dotsContainer.appendChild(d);
});

function updateDots(idx){
  document.querySelectorAll('.scenario-dot').forEach((d,i)=>d.classList.toggle('active',i===idx));
}

function highlightMsg(raw, boldWords){
  let html = raw.replace(/&/g,'&amp;').replace(/</g,'&lt;');
  boldWords.forEach(w => {
    html = html.replace(new RegExp(w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'), 'g'), `<strong>${w}</strong>`);
  });
  return html;
}

async function runScenario(idx, immediate=false){
  const sc = SCENARIOS[idx];
  updateDots(idx);

  // Update avatar
  const aviEl = document.getElementById('m-avi-initials');
  aviEl.textContent = sc.initials;
  aviEl.style.background = sc.gradient;

  // Update sender name
  document.getElementById('m-sender-name').textContent = sc.name;

  // Hide the card
  const card = document.getElementById('m-card');
  card.classList.add('hidden');

  // Clear and type the message
  const msgEl = document.getElementById('m-msg-text');
  msgEl.innerHTML = '';

  if (immediate) {
    msgEl.innerHTML = highlightMsg(sc.msg, sc.boldWords);
  } else {
    // Typing animation
    const fullText = sc.msg;
    let i = 0;
    await new Promise(resolve => {
      const cursor = document.createElement('span');
      cursor.className = 'typing-cursor';
      msgEl.appendChild(cursor);
      const interval = setInterval(() => {
        if (!mockupRunning) { clearInterval(interval); resolve(); return; }
        if (i < fullText.length) {
          cursor.insertAdjacentText('beforebegin', fullText[i]);
          i++;
        } else {
          clearInterval(interval);
          cursor.remove();
          // Apply bold highlights after typing completes
          msgEl.innerHTML = highlightMsg(fullText, sc.boldWords);
          resolve();
        }
      }, 32);
    });
  }

  // Brief pause then show typing indicator from bot
  await sleep(immediate ? 200 : 600);
  if (!mockupRunning) return;

  // Show typing indicator
  const typingDiv = document.createElement('div');
  typingDiv.style.cssText = 'display:flex;gap:9px;align-items:flex-start;margin-top:4px';
  typingDiv.innerHTML = `<div style="width:32px;height:32px;border-radius:7px;background:linear-gradient(135deg,#059669,#10b981);display:flex;align-items:center;justify-content:center;flex-shrink:0"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg></div><div style="padding-top:8px"><div class="m-typing-ind"><span></span><span></span><span></span></div></div>`;
  document.getElementById('mockup-body').appendChild(typingDiv);

  await sleep(immediate ? 100 : 900);
  if (!mockupRunning) { typingDiv.remove(); return; }
  typingDiv.remove();

  // Update and show commitment card
  document.getElementById('m-card-task').textContent = sc.task;
  document.getElementById('m-card-deadline').textContent = sc.deadline;
  const urgEl = document.getElementById('m-card-urgency');
  urgEl.textContent = sc.urgency;
  urgEl.className = 'm-val' + (sc.urgency === 'High' ? ' high' : '');
  document.getElementById('m-card-quote').textContent = `"${sc.quote}"`;
  card.classList.remove('hidden');
}

function sleep(ms){ return new Promise(r=>setTimeout(r,ms)); }

async function mockupLoop(){
  // Start first scenario immediately with typing
  await runScenario(0, false);
  while(mockupRunning){
    await sleep(4500);
    if(!mockupRunning) break;
    scIdx = (scIdx + 1) % SCENARIOS.length;
    // Fade out card
    const card = document.getElementById('m-card');
    card.classList.add('hidden');
    await sleep(450);
    if(!mockupRunning) break;
    await runScenario(scIdx, false);
  }
}

// Start loop after hero animation completes
setTimeout(() => mockupLoop(), 1100);

// ── WAITLIST ─────────────────────────────────────────────────────────────────
const EMAIL_RE=/^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const BTN={hero:'Get early access',mid:'Reserve my spot',bottom:'Join the waitlist'};

async function wl(src){
  const input=document.getElementById('email-'+src);
  const msg  =document.getElementById('msg-'+src);
  const btn  =input.closest('.wl-form').querySelector('.wl-btn');
  const email=(input.value||'').trim().toLowerCase();
  if(!EMAIL_RE.test(email)){
    msg.style.color='#f87171'; msg.textContent='Please enter a valid email.';
    input.classList.add('error');
    input.addEventListener('animationend',()=>input.classList.remove('error'),{once:true});
    input.focus(); return;
  }
  btn.disabled=true; btn.textContent='Joining...'; msg.textContent='';
  try{
    const res=await fetch('/waitlist',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,source:src})});
    const data=await res.json();
    if(res.ok){input.value=''; showSuccess();}
    else{msg.style.color='#f87171';msg.textContent=data.error||'Something went wrong.';btn.disabled=false;btn.textContent=BTN[src];}
  }catch{msg.style.color='#f87171';msg.textContent='Network error.';btn.disabled=false;btn.textContent=BTN[src];}
}

function showSuccess(){document.getElementById('s-overlay').classList.add('on');document.body.style.overflow='hidden';}
function closeSuccess(){document.getElementById('s-overlay').classList.remove('on');document.body.style.overflow='';}

document.querySelectorAll('.wl-input').forEach(inp=>{
  inp.addEventListener('keydown',e=>{if(e.key==='Enter')wl(inp.id.replace('email-',''));});
});
document.getElementById('s-overlay').addEventListener('click',function(e){if(e.target===this)closeSuccess();});

// ── INTERACTIVE DETECTOR ─────────────────────────────────────────────────────
const STRONG_COMMIT = [
  /\bI'?l{1,2}\b|\bI will\b|\bI am going to\b|\bI'm going to\b/i,
  /\bI'?m (on it|handling|taking care|doing it|sending|finishing|pushing|completing|reviewing|writing|building|deploying|working on|setting up)\b/i,
  /\b(will send|will get|will push|will finish|will complete|will handle|will review|will call|will write|will build|will deploy|will update|will fix)\b/i,
  /\b(sending now|on my end|i've got it|leave it to me|i got it|handled|got it covered)\b/i,
  /\b(bhej deta|kar deta|le leta|dekh leta|kar lunga|bhej dunga|ho jayega|de deta|bata deta)\b/i,
  /\b(kal tak|aaj tak|kal subah|parso tak|is hafte tak)\b/i,
  /\bmain\s+(kar|bhej|le|de|bata|check|review)\b/i,
  /\bI'll (get|take|send|push|finish|complete|handle|do|review|check|write|call|build|deploy|update|fix|create|prepare|schedule|set|add|remove|make|share|upload|book|confirm)\b/i,
  /\blet me (handle|take care|get|check|do|send|push|review|look into|find out)\b/i,
  /\bI'll take care of\b/i,
  /\b(handling it|taking care of it|on it now|i'm on it)\b/i,
];

function detectFrontend(text){
  const t = text.trim();
  if(!t || t.length < 5) return null;

  // Pure questions → never a commitment
  if(t.endsWith('?')) return null;
  if(/^(can you|could you|would you|do you|is there|are you|have you|did you|what |when |where |how |why |who )/i.test(t)) return null;
  if(/^(lol|haha|hehe|nice|great|cool|awesome|congrats|thanks|wow)\b/i.test(t)) return null;
  if(/^(ok$|okay$|sure$|yes$|yeah$|nope$|no$|nah$)/i.test(t)) return null;

  let score = 0;
  for(const p of STRONG_COMMIT){ if(p.test(t)){ score++; } }
  if(score === 0) return null;

  const confidence = Math.min(0.97, 0.78 + score * 0.06);

  // Task extraction
  let task = t;
  const tMatch = t.match(/(?:I'?l+\s+|I will\s+|let me\s+|main\s+)(.{4,55})(?:\s+by\s|\s+before\s|\s+at\s|\s+on\s|,|$)/i);
  if(tMatch) task = tMatch[1].trim().replace(/\.$/, '');
  else if(t.length > 60) task = t.slice(0,57) + '…';
  task = task.charAt(0).toUpperCase() + task.slice(1);

  // Deadline extraction
  let deadline = 'No specific deadline';
  const dMatch = t.match(/\b(?:by |before |at |on |until )?(eod|end of day|today|tonight|tomorrow|friday|monday|tuesday|wednesday|thursday|saturday|sunday|kal tak|aaj tak|kal subah|parso|\d{1,2}(?::\d{2})?\s*(?:pm|am)|end of week|this week|next week|asap)\b/i);
  if(dMatch){ deadline = dMatch[0].trim(); deadline = deadline.charAt(0).toUpperCase()+deadline.slice(1); }

  const urgency = /\b(today|tonight|eod|asap|right now|immediately|aaj|abhi|kal)\b/i.test(t) ? 'High' : 'Medium';
  return { task, deadline, confidence, urgency };
}

function fillTry(chip){
  document.getElementById('try-input').value = chip.textContent;
  document.getElementById('try-input').focus();
  // Auto-detect after a short delay for delight
  setTimeout(runDetect, 180);
}

function runDetect(){
  const input = document.getElementById('try-input');
  const resultEl = document.getElementById('try-result');
  const captionEl = document.getElementById('try-caption');
  const text = input.value.trim();

  if(!text){ resultEl.classList.remove('show'); return; }

  const result = detectFrontend(text);
  resultEl.classList.remove('show');

  setTimeout(()=>{
    if(result){
      const confPct = Math.round(result.confidence * 100);
      resultEl.innerHTML = `<div class="try-yes">
        <div class="try-yes-top">
          <div class="try-detected"><span class="try-amber-dot"></span>Commitment detected</div>
          <span class="try-conf">${confPct}% confidence</span>
        </div>
        <div class="try-task-title">${result.task}</div>
        <div class="try-meta">
          <div class="try-meta-row"><span class="try-meta-key">Deadline</span><span class="try-meta-val">${result.deadline}</span></div>
          <div class="try-meta-row"><span class="try-meta-key">Urgency</span><span class="try-meta-val ${result.urgency==='High'?'high':''}">${result.urgency}</span></div>
        </div>
        <div class="try-source-quote">"${text.length > 80 ? text.slice(0,78)+'…' : text}"</div>
        <div class="try-actions">
          <button class="try-act-p">Block Calendar</button>
          <button class="try-act-s">Dismiss</button>
        </div>
        <div class="conf-bar"><div class="conf-fill" id="conf-fill"></div></div>
      </div>`;
      setTimeout(()=>{ const f=document.getElementById('conf-fill'); if(f)f.style.width=confPct+'%'; }, 80);
    } else {
      resultEl.innerHTML = `<div class="try-no">
        <div class="try-no-icon">🔍</div>
        <div class="try-no-t">No commitment detected</div>
        <div class="try-no-d">This looks like casual chat, a question, or a reaction - not something the bot would flag. Try an "I'll…" statement with a deadline.</div>
      </div>`;
    }
    resultEl.classList.add('show');
    captionEl.style.display='block';
    refreshHoverListeners();
  }, 120);
}

// Cmd/Ctrl+Enter in try textarea
document.getElementById('try-input').addEventListener('keydown', e=>{
  if(e.key==='Enter' && (e.metaKey||e.ctrlKey)){ e.preventDefault(); runDetect(); }
});


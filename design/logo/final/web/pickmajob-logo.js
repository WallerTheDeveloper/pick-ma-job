// Pick Ma Job animated wordmark (D-101, D-105). No dependencies. ES module.
// mountLogo(host, {tone}) draws the logo into host and plays it. It plays again when the
// pointer enters host or host gets focus. With prefers-reduced-motion it shows the still logo.
// tone: 'dark' (default: ink letters and lime dot, for dark backgrounds) or 'light' (one colour, D-94).

// Letters: Geist Bold 96, letter spacing -2%, outlined. Drawn 14.4404 units lower (OFF) than these paths.
const L=["M0 74.4598V6.2998H27.264C35.456 6.2998 41.856 8.28381 46.464 12.2518C51.136 16.2198 53.472 21.6598 53.472 28.5718C53.472 33.1158 52.416 37.0838 50.304 40.4758C48.256 43.8038 45.248 46.3958 41.28 48.2518C37.376 50.0438 32.704 50.9398 27.264 50.9398H14.592V74.4598H0ZM14.592 38.6518H26.4C30.24 38.6518 33.216 37.8198 35.328 36.1558C37.44 34.4278 38.496 31.8998 38.496 28.5718C38.496 25.3078 37.44 22.8438 35.328 21.1798C33.28 19.4518 30.304 18.5878 26.4 18.5878H14.592V38.6518Z",
"M59.937 74.4598V23.0038H74.337V74.4598H59.937Z",
"M107.408 75.6118C102.16 75.6118 97.5835 74.5238 93.6795 72.3478C89.7755 70.1078 86.7355 66.9718 84.5595 62.9398C82.3835 58.9078 81.2955 54.1718 81.2955 48.7318C81.2955 43.2918 82.3835 38.5878 84.5595 34.6198C86.7355 30.5878 89.7755 27.4518 93.6795 25.2118C97.5835 22.9718 102.16 21.8518 107.408 21.8518C111.951 21.8518 116.016 22.6518 119.6 24.2518C123.248 25.8518 126.192 28.1558 128.432 31.1638C130.672 34.1718 132.048 37.7878 132.56 42.0118L117.68 42.6838C117.232 39.4838 116.079 37.0838 114.224 35.4838C112.432 33.8198 110.16 32.9878 107.408 32.9878C103.824 32.9878 101.04 34.3638 99.0555 37.1158C97.0715 39.8678 96.0795 43.7398 96.0795 48.7318C96.0795 53.7238 97.0715 57.6278 99.0555 60.4438C101.04 63.1958 103.824 64.5718 107.408 64.5718C110.16 64.5718 112.464 63.7398 114.32 62.0758C116.176 60.3478 117.296 57.7558 117.68 54.2998L132.56 54.8758C132.112 59.0998 130.768 62.7798 128.528 65.9158C126.352 68.9878 123.44 71.3878 119.792 73.1158C116.208 74.7798 112.079 75.6118 107.408 75.6118Z",
"M138.597 74.4598V6.2998H152.997V44.1238L172.101 23.0038H189.381L169.413 44.2198L189.957 74.4598H174.213L160.101 52.3798L152.997 59.9638V74.4598H138.597Z",
"M219.525 74.4598V6.2998H239.013L256.389 55.9318L273.669 6.2998H293.157V74.4598H278.565V30.2998L262.533 74.2678H250.053L234.117 30.2998V74.4598H219.525Z",
"M319.007 75.6118C313.695 75.6118 309.343 74.3958 305.951 71.9638C302.623 69.4678 300.959 66.0118 300.959 61.5958C300.959 57.0518 302.367 53.5638 305.183 51.1318C308.063 48.6358 312.287 46.8118 317.855 45.6598L334.463 42.3958C334.463 39.0678 333.695 36.5718 332.159 34.9078C330.687 33.1798 328.543 32.3158 325.727 32.3158C322.975 32.3158 320.831 32.9558 319.295 34.2358C317.759 35.4518 316.767 37.2758 316.319 39.7078L301.823 39.0358C302.783 33.4038 305.311 29.1478 309.407 26.2678C313.567 23.3238 319.007 21.8518 325.727 21.8518C333.407 21.8518 339.167 23.6758 343.007 27.3238C346.911 30.9718 348.863 36.3158 348.863 43.3558V60.9238C348.863 62.3958 349.087 63.3878 349.535 63.8998C350.047 64.3478 350.783 64.5718 351.743 64.5718H353.183V74.4598C352.735 74.5878 351.999 74.7158 350.975 74.8438C350.015 74.9718 349.055 75.0358 348.095 75.0358C346.047 75.0358 344.127 74.6838 342.335 73.9798C340.607 73.2758 339.199 72.0918 338.111 70.4278C337.023 68.6998 336.479 66.2678 336.479 63.1318L337.727 64.0918C337.087 66.3958 335.935 68.4118 334.271 70.1398C332.671 71.8678 330.559 73.2118 327.935 74.1718C325.375 75.1318 322.399 75.6118 319.007 75.6118ZM322.463 65.7238C324.831 65.7238 326.911 65.2758 328.703 64.3798C330.495 63.4198 331.903 62.0438 332.927 60.2518C333.951 58.4598 334.463 56.3478 334.463 53.9158V51.4198L322.751 53.9158C320.447 54.3638 318.687 55.1318 317.471 56.2198C316.319 57.2438 315.743 58.5878 315.743 60.2518C315.743 61.9798 316.319 63.3238 317.471 64.2838C318.623 65.2438 320.287 65.7238 322.463 65.7238Z",
"M402.075 75.9958C396.763 75.9958 392.251 74.8758 388.539 72.6358C384.891 70.3958 382.075 67.3558 380.091 63.5158C378.171 59.6118 377.179 55.1638 377.115 50.1718L391.803 49.4998C391.867 54.3638 392.795 57.9478 394.587 60.2518C396.379 62.5558 398.875 63.7078 402.075 63.7078C405.339 63.7078 407.867 62.5878 409.659 60.3478C411.451 58.1078 412.347 54.6518 412.347 49.9798V6.2998H426.939V49.9798C426.939 55.2918 425.883 59.8998 423.771 63.8038C421.723 67.7078 418.843 70.7158 415.131 72.8278C411.419 74.9398 407.067 75.9958 402.075 75.9958Z",
"M460.342 75.6118C455.095 75.6118 450.518 74.5238 446.615 72.3478C442.711 70.1078 439.671 66.9718 437.495 62.9398C435.319 58.9078 434.23 54.1718 434.23 48.7318C434.23 43.2918 435.319 38.5878 437.495 34.6198C439.671 30.5878 442.711 27.4518 446.615 25.2118C450.518 22.9718 455.095 21.8518 460.342 21.8518C465.591 21.8518 470.167 22.9718 474.07 25.2118C477.974 27.4518 481.014 30.5878 483.19 34.6198C485.366 38.5878 486.454 43.2918 486.454 48.7318C486.454 54.1718 485.366 58.9078 483.19 62.9398C481.014 66.9718 477.974 70.1078 474.07 72.3478C470.167 74.5238 465.591 75.6118 460.342 75.6118ZM460.342 64.5718C463.927 64.5718 466.711 63.1958 468.695 60.4438C470.679 57.6278 471.671 53.7238 471.671 48.7318C471.671 43.7398 470.679 39.8678 468.695 37.1158C466.711 34.2998 463.927 32.8918 460.342 32.8918C456.758 32.8918 453.975 34.2998 451.991 37.1158C450.007 39.8678 449.014 43.7398 449.014 48.7318C449.014 53.7238 450.007 57.6278 451.991 60.4438C453.975 63.1958 456.758 64.5718 460.342 64.5718Z",
"M523.069 75.6118C519.485 75.6118 516.349 74.8438 513.661 73.3078C511.037 71.7718 508.989 69.6278 507.517 66.8758L507.229 74.4598H493.501V6.2998H507.901V30.2998C509.245 27.9318 511.229 25.9478 513.853 24.3478C516.477 22.6838 519.549 21.8518 523.069 21.8518C527.421 21.8518 531.197 22.9718 534.397 25.2118C537.597 27.3878 540.061 30.4918 541.789 34.5238C543.581 38.5558 544.477 43.2918 544.477 48.7318C544.477 54.1718 543.581 58.9078 541.789 62.9398C540.061 66.9718 537.597 70.1078 534.397 72.3478C531.197 74.5238 527.421 75.6118 523.069 75.6118ZM519.037 64.5718C522.237 64.5718 524.797 63.1958 526.717 60.4438C528.701 57.6278 529.693 53.7238 529.693 48.7318C529.693 43.7398 528.733 39.8678 526.813 37.1158C524.893 34.2998 522.333 32.8918 519.133 32.8918C516.765 32.8918 514.717 33.5318 512.989 34.8118C511.325 36.0278 510.045 37.8198 509.149 40.1878C508.317 42.5558 507.901 45.4038 507.901 48.7318C507.901 51.9958 508.317 54.8118 509.149 57.1798C510.045 59.5478 511.325 61.3718 512.989 62.6518C514.717 63.9318 516.733 64.5718 519.037 64.5718Z"];
// Strokes per letter, in draw order: [centre line, stroke width]. They are masks that draw the letters on.
const SK=[[["M7.3 80V-2",20],["M8 12.45H27C40.5 12.45 46 19 46 28.6C46 38.5 40.5 44.8 27 44.8H8",18]],[["M67.14 80V18",20]],[["M125.88 47.24 L125.64 45.04 L125.20 42.88 L124.56 40.79 L123.73 38.77 L122.71 36.87 L121.53 35.10 L120.18 33.47 L118.70 32.01 L117.08 30.73 L115.36 29.64 L113.54 28.76 L111.66 28.10 L109.72 27.66 L107.75 27.45 L105.77 27.47 L103.81 27.72 L101.88 28.20 L100.00 28.90 L98.20 29.81 L96.49 30.93 L94.90 32.24 L93.44 33.74 L92.12 35.39 L90.96 37.19 L89.98 39.11 L89.18 41.14 L88.57 43.25 L88.16 45.42 L87.96 47.62 L87.96 49.84 L88.16 52.04 L88.57 54.21 L89.18 56.32 L89.98 58.35 L90.96 60.27 L92.12 62.07 L93.44 63.72 L94.90 65.22 L96.49 66.53 L98.20 67.65 L100.00 68.56 L101.88 69.26 L103.81 69.74 L105.77 69.99 L107.75 70.01 L109.72 69.80 L111.66 69.36 L113.54 68.70 L115.36 67.82 L117.08 66.73 L118.70 65.45 L120.18 63.99 L121.53 62.36 L122.71 60.59 L123.73 58.69 L124.56 56.67 L125.20 54.58 L125.64 52.42 L125.88 50.22",24]],[["M145.8 80V-2",20],["M150 62L184 17",18],["M162 45L187 81",19]],[["M226.8 80V-2",20],["M228 -2L256.3 78",18],["M256.3 78L284.6 -2",18],["M285.9 -2V80",20]],[["M308.4 45L309 40C310.5 30 317 27.1 325.7 27.1C335.5 27.1 341.66 31 341.66 43V63C341.66 69 345 69.5 350 69.5H356",22],["M340 46L320 49.8C312 51.4 308.35 55.5 308.35 60.6C308.35 66.8 313 70.67 320.5 70.67C328 70.67 334 67.5 337 62",18]],[["M419.64 -2V50C419.64 62.5 412 69.85 402 69.85C391.5 69.85 384.4 62.5 384.4 49",20]],[["M460.34 27.33 L462.26 27.44 L464.17 27.78 L466.03 28.34 L467.83 29.12 L469.55 30.11 L471.18 31.29 L472.69 32.66 L474.07 34.20 L475.30 35.89 L476.37 37.72 L477.28 39.66 L478.00 41.71 L478.54 43.82 L478.89 45.99 L479.03 48.19 L478.98 50.39 L478.74 52.58 L478.29 54.72 L477.66 56.80 L476.84 58.80 L475.85 60.69 L474.69 62.45 L473.38 64.07 L471.94 65.52 L470.37 66.79 L468.69 67.88 L466.92 68.76 L465.09 69.43 L463.20 69.88 L461.29 70.10 L459.36 70.10 L457.45 69.87 L455.56 69.42 L453.73 68.75 L451.96 67.86 L450.29 66.78 L448.72 65.50 L447.27 64.04 L445.97 62.42 L444.81 60.66 L443.82 58.77 L443.01 56.77 L442.38 54.69 L441.94 52.54 L441.69 50.35 L441.65 48.15 L441.80 45.95 L442.15 43.79 L442.69 41.67 L443.41 39.63 L444.32 37.69 L445.40 35.86 L446.63 34.17 L448.02 32.63 L449.53 31.27 L451.15 30.09 L452.88 29.11 L454.68 28.33 L456.54 27.78 L458.45 27.44 L460.37 27.33 L462.29 27.45",20]],[["M500.7 -2V80",20],["M501.62 41.42 L502.36 39.39 L503.27 37.46 L504.35 35.64 L505.58 33.97 L506.96 32.46 L508.46 31.11 L510.07 29.96 L511.78 29.01 L513.56 28.27 L515.39 27.74 L517.27 27.45 L519.15 27.37 L521.04 27.53 L522.90 27.91 L524.72 28.52 L526.47 29.34 L528.14 30.37 L529.72 31.60 L531.17 33.01 L532.49 34.58 L533.67 36.31 L534.69 38.17 L535.54 40.14 L536.21 42.21 L536.69 44.34 L536.98 46.52 L537.08 48.73 L536.98 50.94 L536.69 53.12 L536.21 55.25 L535.54 57.32 L534.69 59.29 L533.67 61.15 L532.49 62.88 L531.17 64.45 L529.72 65.86 L528.14 67.09 L526.47 68.12 L524.72 68.94 L522.90 69.55 L521.04 69.93 L519.15 70.09 L517.27 70.01 L515.39 69.72 L513.56 69.19 L511.78 68.45 L510.07 67.50 L508.46 66.35 L506.96 65.00 L505.58 63.49 L504.35 61.82 L503.27 60.00 L502.36 58.07 L501.62 56.04",20]]];
// Job points: x, y (letter units), pop, move start, fade after (s). SURV becomes the dot.
const PTS=[[118,62,.27,.78,.32],[160,18,.31,.82,.36],[205,70,.36,.76,.4],[248,30,.4,.86,.36],[290,60,.44,.8,.44],[330,14,.48,.84,.4],[372,46,.52,.78,.46],[410,72,.56,.88,.42],[450,22,.6,.82,.48],[495,58,.64,.86,.46],[535,30,.69,.8,.5]];
const SURV=[470,44,.62,.8];
const OFF=14.4404, CX=67.14, CY=11.52, R=11.52, PR=5.4;   // dot centre and radius; job point radius

const CSS=`
.pmj-logo{display:block;width:100%;height:auto;overflow:visible;--pmj-ink:#EDEFF2;--pmj-pick:#C8F542;--pmj-pt:#737A86}
.pmj-logo[data-tone=light]{--pmj-ink:#0B0C0F;--pmj-pick:#0B0C0F;--pmj-pt:#9BA1AB}
.pmj-logo .l{fill:var(--pmj-ink)}
.pmj-logo .sk{fill:none;stroke:#fff;stroke-linecap:butt;stroke-linejoin:round;stroke-dasharray:calc(var(--len) * 1px) calc(var(--len) * 1px + 4px);stroke-dashoffset:0}
.pmj-logo .pt circle{fill:var(--pmj-pt)}
.pmj-logo .pick{fill:var(--pmj-pick)}
.pmj-logo .ring{fill:none;stroke:var(--pmj-pick);stroke-width:2.5;opacity:0}
.pmj-logo .pt circle,.pmj-logo .pop,.pmj-logo .pick,.pmj-logo .ring{transform-box:fill-box;transform-origin:center}
.pmj-logo:not(.play) .pt{display:none}
.pmj-logo.play .sk{animation:pmj-stroke var(--dur) cubic-bezier(.65,0,.35,1) var(--sd) both}
.pmj-logo.play .pt,.pmj-logo.play .sv{animation:pmj-stream .7s cubic-bezier(.5,0,.2,1) var(--d) both}
.pmj-logo.play .pt circle{animation:pmj-pop .3s cubic-bezier(.3,1.6,.5,1) var(--p) both,pmj-fade .2s ease-in calc(var(--d) + var(--v)) forwards}
.pmj-logo.play .pop{animation:pmj-pop .3s cubic-bezier(.3,1.6,.5,1) var(--p) both}
.pmj-logo.play .pick{animation:pmj-grow .5s ease-out 1.5s both}
.pmj-logo.play .ring{animation:pmj-ring .6s ease-out 1.56s}
@keyframes pmj-stroke{from{stroke-dashoffset:calc(var(--len) * 1px)}}
@keyframes pmj-stream{from{transform:translate(var(--dx),var(--dy))}to{transform:none}}
@keyframes pmj-pop{from{transform:scale(0)}to{transform:none}}
@keyframes pmj-fade{to{opacity:0}}
@keyframes pmj-grow{0%{transform:scale(var(--s0));fill:var(--pmj-pt)}55%{transform:scale(1.22);fill:var(--pmj-pick)}100%{transform:none;fill:var(--pmj-pick)}}
@keyframes pmj-ring{from{opacity:.85;transform:scale(1)}to{opacity:0;transform:scale(2.6)}}
@media (prefers-reduced-motion:reduce){.pmj-logo *{animation:none!important}.pmj-logo .pt{display:none}}
`;

const NS='http://www.w3.org/2000/svg';
let LEN=null, count=0;
const still=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;

function setup(){
  if(LEN) return;
  const st=document.createElement('style'); st.textContent=CSS; document.head.appendChild(st);
  const tmp=document.createElementNS(NS,'svg'); tmp.setAttribute('width','0'); tmp.setAttribute('height','0');
  tmp.style.position='absolute'; document.body.appendChild(tmp);
  LEN=SK.map(ps=>ps.map(([d])=>{const e=document.createElementNS(NS,'path'); e.setAttribute('d',d); tmp.appendChild(e); return Math.ceil(e.getTotalLength())+2;}));
  tmp.remove();
}

function markup(uid,tone){
  const masks=SK.map((ps,i)=>`<mask id="${uid}-m${i}" maskUnits="userSpaceOnUse" x="-20" y="-20" width="600" height="130">`+ps.map(([d,w],j)=>{
    const len=LEN[i][j], dur=Math.min(.6,Math.max(.38,.3+len*.0018)).toFixed(2), sd=(i*.1+j*.12).toFixed(2);
    return `<path class="sk" stroke-width="${w}" style="--len:${len};--dur:${dur}s;--sd:${sd}s" d="${d}"/>`;}).join('')+'</mask>').join('');
  const letters=L.map((d,i)=>`<path class="l" data-m="${uid}-m${i}" d="${d}"/>`).join('');
  const pts=PTS.map(([x,y,p,d,v])=>`<g class="pt" style="--dx:${(x-CX).toFixed(1)}px;--dy:${(y+OFF-CY).toFixed(1)}px;--d:${d}s;--p:${p}s;--v:${v}s"><circle cx="${CX}" cy="${CY}" r="${PR}"/></g>`).join('');
  const [sx,sy,sp,sd]=SURV;
  const dot=`<circle class="ring" cx="${CX}" cy="${CY}" r="${R}"/><g class="sv" style="--dx:${(sx-CX).toFixed(1)}px;--dy:${(sy+OFF-CY).toFixed(1)}px;--d:${sd}s"><g class="pop" style="--p:${sp}s"><circle class="pick" style="--s0:${(PR/R).toFixed(3)}" cx="${CX}" cy="${CY}" r="${R}"/></g></g>`;
  return `<svg class="pmj-logo" data-tone="${tone}" viewBox="0 0 544.48 90.44" role="img" aria-label="Pick Ma Job"><defs>${masks}</defs><g transform="translate(0 ${OFF})">${letters}</g>${pts}${dot}</svg>`;
}

export function mountLogo(host,{tone='dark'}={}){
  setup();
  const uid='pmj'+(++count);
  host.innerHTML=markup(uid,tone);
  const el=host.querySelector('svg');
  const nSk=el.querySelectorAll('.sk').length;
  let busy=false, ends=0;
  const masks=on=>el.querySelectorAll('.l').forEach(p=>on?p.setAttribute('mask',`url(#${p.dataset.m})`):p.removeAttribute('mask'));
  // Masks are on only while the letters draw. They come off when the last stroke has really ended,
  // and a new run may start when the ring has ended. Both follow the animations' own events, never a
  // clock, so a run that starts late (hidden tab or frame, slow load, frame-by-frame capture) still
  // draws every letter before the whole word shows.
  const drawn=()=>{
    if(!el.getAnimations) return ++ends>=nSk;
    const a=el.getAnimations({subtree:true}).filter(x=>x.animationName==='pmj-stroke');
    return a.length===nSk && a.every(x=>x.playState==='finished');
  };
  function onEnd(e){
    if(e.animationName==='pmj-stroke'){ if(drawn()) masks(false); }
    else if(e.animationName==='pmj-ring') busy=false;
  }
  function play(){
    if(still()){ masks(false); busy=false; return; }   // reduced motion: the still logo
    if(busy) return;                                  // a hover during a run is ignored
    el.classList.remove('play'); void el.getBoundingClientRect();
    masks(true); ends=0; busy=true;
    el.classList.add('play');
  }
  el.addEventListener('animationend',onEnd);
  host.addEventListener('mouseenter',play); host.addEventListener('focusin',play);
  play();
  return {el,play,destroy(){el.removeEventListener('animationend',onEnd);host.removeEventListener('mouseenter',play);host.removeEventListener('focusin',play);host.innerHTML='';}};
}

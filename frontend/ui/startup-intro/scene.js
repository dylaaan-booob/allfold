// Adapted from the Blog Theme opening. Fixed source and lettering notices are in SOURCES.md.
import markup from './scene.html';
import styles from './scene.css';
import {bootMotion} from '../kept/vendor/boot-motion';
import {logo,bootMarkContour,brandHeading} from '../kept/vendor/brand';
import {access,request,processing,processingGlitch,permission,welcome,database} from './vendor/boot-lettering-art.json';
import {bindLettering} from './lettering.js';

const product='ALLFOLD';
const svgNS='http://www.w3.org/2000/svg';
const opacity=(node,value)=>{node.style.opacity=String(Number(value));};
function arc(radius,start,sweep,x=960,y=540) {
  const point=angle=>`${x+Math.cos(angle)*radius},${y+Math.sin(angle)*radius}`;
  if(sweep>=Math.PI*1.999)
    return `M${point(start)}A${radius},${radius} 0 1 1 ${point(start+Math.PI)}A${radius},${radius} 0 1 1 ${point(start+2*Math.PI)}`;
  return `M${point(start)}A${radius},${radius} 0 ${sweep>Math.PI?1:0} 1 ${point(start+sweep)}`;
}

function bindScan(scan) {
  // Collect only the six geometry paths before binding the outlined lettering.
  const group=scan.querySelector('svg > g'),paths=group.querySelectorAll('path');
  const dots=group.querySelectorAll('.orbit-dot'),core=group.querySelector('.scan-core');
  const satellites=Array.from({length:6},()=>{
    const dot=document.createElementNS(svgNS,'circle');
    core.before(dot);
    return dot;
  });
  const outerCap=group.querySelector('.outer-cap'),innerCap=group.querySelector('.inner-cap');
  const label=scan.querySelector('.permission');
  bindLettering(label,[permission])(permission.text);
  function circle(node,x,y,r) {
    node.setAttribute('cx',x);node.setAttribute('cy',y);node.setAttribute('r',r);
  }
  return state=>{
    const {scan:s,scanOrbit}=state;
    group.setAttribute('transform',`translate(960 540) scale(${state.ringScale}) translate(-960 -540)`);
    opacity(group,state.ringOpacity);
    group.style.filter=`blur(${state.ringBlur}px)`;
    paths[0].setAttribute('d',arc(s.radius,s.outerStart,s.outerSweep));
    paths[1].setAttribute('d',arc(s.whiteRadius,s.whiteStart,s.whiteSweep));
    paths[2].setAttribute('d',arc(s.innerRadius,s.innerStart,s.innerSweep));
    paths[3].setAttribute('d',arc(s.innerRadius,s.innerStart+Math.PI,s.innerSweep));
    scanOrbit.sides.forEach((side,i)=>{
      paths[i+4].setAttribute('d',arc(side.radius,side.start,side.sweep,side.x,side.y));
      opacity(paths[i+4],scanOrbit.sideVisible);
    });
    scanOrbit.satellites.forEach((p,i)=>circle(satellites[i],p.x,p.y,p.radius));
    opacity(core,state.ornament);
    core.setAttribute('r',state.coreRadius);
    dots.forEach((dot,i)=>{
      const angle=s.orbit+i*Math.PI;
      circle(dot,960+Math.cos(angle)*s.orbitRadius,540+Math.sin(angle)*s.orbitRadius,s.dotRadius);
    });
    const end=s.outerStart+s.outerSweep;
    circle(outerCap,960+Math.cos(end)*s.radius,540+Math.sin(end)*s.radius,s.blackCap);
    circle(innerCap,960+Math.cos(s.whiteStart)*s.whiteRadius,540+Math.sin(s.whiteStart)*s.whiteRadius,s.whiteCap);
    opacity(label,state.permissionOpacity);
    scan.style.setProperty('--tracking',state.scanTracking+'px');
    scan.style.setProperty('--scan-font',state.scanFont+'px');
  };
}

function bindLogo(host,staticHost) {
  for(const slot of [host,staticHost]){
    slot.innerHTML=logo;
    slot.querySelector('svg').setAttribute('aria-label',product);
    const text=slot.querySelector('text');
    text.textContent=product;
    text.setAttribute('letter-spacing','29');
  }
  const [contour,symbols]=host.querySelectorAll('path');
  contour.setAttribute('d',bootMarkContour);contour.setAttribute('pathLength','1');
  const plus=symbols.cloneNode(false),minus=symbols.cloneNode(false);
  plus.setAttribute('d','M44 70h50M69 45v50');
  symbols.replaceWith(plus,minus);
  const text=host.querySelector('text');
  text.setAttribute('text-anchor','start');text.setAttribute('x','20');
  return ({logo,logoOpacity,f})=>{
    opacity(host,logoOpacity);
    host.style.transform=`translate(${logo.offsetX}px, 1px)`;
    contour.style.strokeDasharray=`${logo.length} ${1-logo.length}`;
    contour.style.strokeDashoffset=String(-logo.start);
    contour.setAttribute('stroke-width',logo.strokeWidth);
    // Use the measured first and last reveal frames for the shorter name.
    const count=f<232?0:1+Math.floor((f-232)*(product.length-1)/(255-232));
    const letters=product.slice(0,count);
    if(text.textContent!==letters)text.textContent=letters;
    opacity(plus,logo.symbolScale>0);opacity(minus,logo.symbolScale>0);
    plus.setAttribute('transform',`translate(${logo.plusX} 70) rotate(${logo.plusAngle}) scale(${logo.symbolScale}) translate(-69 -70)`);
    minus.setAttribute('d',`M${-logo.minusWidth/2} 0h${logo.minusWidth}`);
    minus.setAttribute('transform',`translate(${logo.minusX} 70) scale(${logo.symbolScale})`);
  };
}

// The startup host supplies the sole clock and owns this subtree's lifetime.
export function createIntroScene(container) {
  const scene=document.createElement('div');
  scene.setAttribute('aria-hidden','true');
  const root=scene.attachShadow({mode:'open'});
  root.innerHTML=markup;
  const style=document.createElement('style');
  style.textContent=styles;root.prepend(style);
  const find=selector=>root.querySelector(selector);
  const stage=find('.stage'),brand=find('.brand'),powered=find('.powered'),caption=find('.cinema-caption');
  brand.innerHTML=brandHeading;
  brand.querySelector('h1').textContent=product;
  const accessHost=find('.access-text'),authHost=find('.auth-status');
  const setAccess=bindLettering(accessHost,[access]);
  const setAuth=bindLettering(find('.auth-message'),[request,processing,processingGlitch]);
  const updateLogo=bindLogo(find('.boot-logo'),find('.welcome-logo'));
  const scan=find('.scan'),updateScan=bindScan(scan);
  const welcomeHost=find('.welcome'),heading=find('.welcome-heading'),db=find('.welcome-database');
  const company=find('.welcome-company'),highlight=find('.welcome-highlight'),ink=highlight.firstElementChild;
  const logoSlot=find('.welcome-logo'),panel=find('.welcome-panel');
  bindLettering(heading,[welcome])(welcome.text);
  bindLettering(db,[database])(database.text);
  const background=find('.boot-background'),white=find('.boot-white'),lines=background.querySelector('svg');
  container.append(scene);

  return appTime=>{
    const state=bootMotion(appTime,product);
    stage.dataset.bootFrame=String(state.f);
    setAccess(state.access);opacity(accessHost,state.accessOpacity);
    updateLogo(state);
    setAuth(state.auth);opacity(authHost,state.authOpacity);
    state.brand.forEach((line,i)=>{
      const node=brand.children[i];
      opacity(node,line.opacity);
      node.style.transform=`translateX(${line.x}px)`;
    });
    // The matte ends on bg, including corner credits which have no following 3D scene.
    opacity(brand,1-state.white);
    opacity(powered,state.poweredLetters>0?1-state.white:0);
    powered.style.clipPath=`inset(0 ${100*(1-state.poweredLetters/'POWERED BY RHINE LAB'.length)}% 0 0)`;
    opacity(scan,state.scanVisible);
    if(state.scanVisible)updateScan(state);

    opacity(welcomeHost,state.welcomeVisible?state.welcomeOpacity:0);
    welcomeHost.style.transform=`scale(${state.welcomeScale})`;
    // A full sepia/saturate/hue rotation turns saturated palette ink green.
    // Retain the source exit blur, scale and opacity on the active palette.
    welcomeHost.style.filter=`blur(${state.exitBlur}px)`;
    opacity(panel,state.welcomePanel);
    heading.style.color=`color-mix(in srgb, var(--bg), var(--fg) ${100*state.welcomeInk}%)`;
    opacity(company,state.companyVisible?(state.companyMask ? 0.65 : 1):0);
    opacity(ink,state.companyMask ? 0.06 : 1);
    highlight.style.clipPath=`inset(0 ${100*(1-state.highlight)}% 0 0)`;
    opacity(db,state.databaseOpacity);opacity(logoSlot,state.welcomeLogo);
    opacity(background,state.backgroundOpacity);opacity(white,state.white);
    lines.style.transform=`translate(${Math.sin(state.t*.16)*18}px, ${-(state.t-6)*5}px) scale(1.08)`;

    const label=state.step==='auth'?(appTime<9.52?'身份信息确认：ALLFOLD':appTime<11.84?'请求已接收':'开始处理'):
      state.step==='scan'?'权限验证通过':state.step==='welcome'?'欢迎访问 Allfold 研究档案馆':'';
    if(caption.textContent!==label)caption.textContent=label;
    opacity(caption,1-state.white);
  };
}

'use strict';
// Controlled visual samples from the built film, in the existing isolated UI fixture.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');

module.exports=async function verifyIntroFrames(win) {
  const js=source=>win.webContents.executeJavaScript(source);
  const captureDir=process.env.ALLFOLD_STARTUP_INTRO_SCREENSHOTS;
  async function capture(name) {
    if(!captureDir)return;
    fs.mkdirSync(captureDir,{recursive:true});
    await js('new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))');
    const frame=await win.webContents.capturePage();
    fs.writeFileSync(path.join(captureDir,name+'.png'),frame.toPNG());
  }
  await js(`(async()=>{
    const {createIntroScene}=await import('/static/ui/startup-intro-app.js');
    const container=document.createElement('div');
    Object.assign(container.style,{position:'fixed',inset:'0',zIndex:'99999'});
    document.body.append(container);
    const render=createIntroScene(container);
    const root=container.firstElementChild.shadowRoot;
    const find=selector=>root.querySelector(selector);
    const css=(selector,property)=>getComputedStyle(find(selector)).getPropertyValue(property);
    const box=selector=>find(selector).getBoundingClientRect();
    const prefs=window.allfoldAppearance;
    const palette=prefs.preference('palette'),mode=prefs.preference('mode'),custom=prefs.preference('custom').light;
    const channels=color=>{
      // Read the computed CSS Color 4 value in sRGB, including color-mix().
      const canvas=document.createElement('canvas');
      canvas.width=canvas.height=1;
      const ctx=canvas.getContext('2d');
      ctx.fillStyle=color;ctx.fillRect(0,0,1,1);
      return [...ctx.getImageData(0,0,1,1).data].slice(0,3);
    };
    window.introFrames={render,find,css,box,channels,prefs,
      async palette(palette,mode){
        if(palette==='custom'){
          prefs.setCustomColor('light','bg','#4b1142');
          prefs.setCustomColor('light','fg','#f6d5a5');
          prefs.setCustomColor('light','accent','#19f5a4');
        }
        prefs.setPreference('palette',palette);prefs.setPreference('mode',mode);
        await document.fonts.ready;
      },
      dispose(){
        Object.entries(custom).forEach(([key,value])=>prefs.setCustomColor('light',key,value));
        prefs.setPreference('palette',palette);prefs.setPreference('mode',mode);
        container.remove();delete window.introFrames;
      },
    };
  })()`);
  try {
    const sample=async(time,read)=>js(`(()=>{
      const {render,find,css,box,channels,prefs}=introFrames;
      render(${time});
      return ${read};
    })()`);
    await js("introFrames.palette('classic','light')");
    assert.equal(await sample(1.76,"find('.stage').dataset.bootFrame"),'169');
    assert.equal(await sample(2.9,"find('.access-text .phrase').querySelectorAll('.letter:not([hidden])').length"),26);
    await capture('01-access');
    assert.equal(await sample(5.16,"find('.boot-logo text').textContent"),'ALLFOL');
    assert.equal(await sample(5.2,"find('.boot-logo text').textContent"),'ALLFOLD');
    assert.ok(await sample(8.8,`find('.boot-logo text').getBBox().x>=0 &&
      find('.boot-logo text').getBBox().x+find('.boot-logo text').getBBox().width<=310`),'the full logo label fits its viewBox');
    assert.equal(await sample(8.8,"find('.auth-message').firstChild.data"),'ID CONFIRMED : ALLFOLD');
    await capture('02-logo-and-session');
    const earlyWidth=await sample(15,"box('.permission .phrase').width");
    const lateWidth=await sample(16.4,"box('.permission .phrase').width");
    assert.ok(earlyWidth>lateWidth && lateWidth>0,'permission letter cells converge with the scan');
    assert.equal(await sample(16.4,"find('.permission .phrase').querySelectorAll('.letter:not([hidden])').length"),21);
    assert.ok(await sample(16.4,`css('.scan','opacity')==='1' &&
      [...find('.scan g').querySelectorAll('path')].slice(0,4).every(path=>path.getTotalLength()>0)`),'four central rings draw');
    await capture('03-scan');
    assert.ok(await sample(17.55,`Number(find('.scan-core').getAttribute('r'))>0 && css('.permission','opacity')==='0' &&
      [...find('.scan g').querySelectorAll('path')].slice(4).every(path=>path.getTotalLength()>0 && getComputedStyle(path).opacity==='1')`),'core and two side arcs follow the lettering');
    await capture('04-satellites');

    for(const [palette,mode] of [['classic','light'],['classic','dark'],['flare','light'],['custom','light']]){
      await js(`introFrames.palette('${palette}','${mode}')`);
      const observed=await sample(17.84,`({
        bg:channels(prefs.current.colors.bg), fg:channels(prefs.current.colors.fg),
        accent:channels(prefs.current.colors.accent), line:channels(prefs.current.colors['line-dim']),
        stage:channels(css('.stage','background-color')), matte:channels(css('.boot-white','background-color')),
        heading:channels(css('.welcome-heading','color')), logo:channels(css('.welcome-logo text','fill')),
        cap:channels(css('.inner-cap','fill')), dot:channels(css('.orbit-dot','fill'))
      })`);
      assert.deepEqual(observed.stage,observed.bg);assert.deepEqual(observed.matte,observed.bg);
      assert.deepEqual(observed.logo,observed.fg);assert.deepEqual(observed.cap,observed.line);
      assert.deepEqual(observed.dot,observed.accent);
      // Frame 571 is the reference 20% welcome flash, between effective bg and fg.
      assert.deepEqual(observed.heading,observed.bg.map((v,i)=>Math.round(.8*v+.2*observed.fg[i])));
      assert.equal(await sample(20.4,"css('.welcome-database','opacity')"),'1');
      assert.equal(await sample(20.4,"find('.welcome-highlight').textContent"),'ALLFOLD');
      await capture('05-welcome-'+palette+'-'+mode);
    }
    const exit=await sample(21.75,`({
      filter:css('.welcome','filter'), width:box('.welcome').width,
      opacity:Number(css('.welcome','opacity')), matte:Number(css('.boot-white','opacity'))
    })`);
    assert.match(exit.filter,/^blur\([1-9]/);
    assert.ok(exit.width<await sample(20.4,"box('.welcome').width"));
    assert.ok(exit.opacity>0 && exit.opacity<1 && exit.matte>0 && exit.matte<1);
    await sample(21.75,"find('.stage').dataset.bootFrame");await capture('06-exit-custom');
    assert.equal(await sample(21.92,"find('.stage').dataset.bootFrame"),'673');
    assert.equal(await sample(21.92,"css('.welcome','opacity')"),'0');
    await capture('07-finish-custom');
    win.setContentSize(480,700);
    await js('new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))');
    assert.deepEqual(await sample(15,`[
      css('.access-text','font-size'),css('.auth-status','font-size'),css('.permission','font-size'),
      css('.permission .letter','margin-inline-end'),css('.powered','left'),
      box('.permission .phrase').left>=0 && box('.permission .phrase').right<=innerWidth
    ]`),['36px','36px','52px','1px','59px',true],'portrait keeps the complete outlined scan label on screen');
    await capture('08-portrait-scan');
  } finally {await js('introFrames.dispose()');}
};

const {spawn}=require('node:child_process');
const {readFile,writeFile}=require('node:fs/promises');
const path=require('node:path');
const [base,profile,output]=process.argv.slice(2);
if(new URL(base).hostname!=='127.0.0.1')throw Error('Local test server only');
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function wait(fn){const end=Date.now()+20000;while(Date.now()<end){if(await fn())return;await sleep(100);}throw Error('Browser check timed out');}
async function connect(url){const socket=new WebSocket(url),pending=new Map();let id=0;await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});socket.addEventListener('message',event=>{const data=JSON.parse(event.data),task=pending.get(data.id);if(!task)return;pending.delete(data.id);data.error?task.reject(Error(data.error.message)):task.resolve(data.result);});return{socket,call(method,params={}){return new Promise((resolve,reject)=>{const key=++id;pending.set(key,{resolve,reject});socket.send(JSON.stringify({id:key,method,params}));});}};}
(async()=>{
const child=spawn('C:/Program Files/Google/Chrome/Application/chrome.exe',['--headless=new','--no-sandbox','--disable-gpu','--no-first-run','--disable-background-networking','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:'ignore'});
let page,browser;
try{
let port;
await wait(async()=>{try{port=Number((await readFile(path.join(profile,'DevToolsActivePort'),'utf8')).split('\n')[0]);return Boolean(port);}catch{return false;}});
browser=await connect((await(await fetch(`http://127.0.0.1:${port}/json/version`)).json()).webSocketDebuggerUrl);
const target=await(await fetch(`http://127.0.0.1:${port}/json/new?about:blank`,{method:'PUT'})).json();
page=await connect(target.webSocketDebuggerUrl);await page.call('Page.enable');await page.call('Network.enable');
await page.call('Network.setExtraHTTPHeaders',{headers:{'Accept-Language':'vi-VN,vi;q=0.9'}});
const js=async expression=>{const result=await page.call('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});if(result.exceptionDetails)throw Error(result.exceptionDetails.exception?.description||result.exceptionDetails.text);return result.result?.value;};
const nav=async route=>{await page.call('Page.navigate',{url:base+route});await wait(()=>js(`document.readyState==='complete'&&location.pathname===${JSON.stringify(route)}`));};
const assert=async(expression,message)=>{if(!await js(expression))throw Error(message);};
const selectFloor=async index=>js(`(()=>{const floors=document.querySelector('[data-plan-floors]');floors.selectedIndex=${index};floors.dispatchEvent(new Event('change',{bubbles:true}));})()`);
const click=async selector=>{
await js("document.fonts.ready.then(()=>true)");
const point=await js(`(()=>{const button=document.querySelector(${JSON.stringify(selector)});if(!button||button.disabled)throw Error('Button missing or disabled');button.scrollIntoView({block:'center',behavior:'instant'});const rect=button.getBoundingClientRect(),x=rect.x+rect.width/2,y=rect.y+rect.height/2;if(document.elementFromPoint(x,y)?.closest('button')!==button)throw Error('Button is covered: '+${JSON.stringify(selector)});return{x,y};})()`);
await page.call('Input.dispatchMouseEvent',{type:'mousePressed',...point,button:'left',clickCount:1});
await page.call('Input.dispatchMouseEvent',{type:'mouseReleased',...point,button:'left',clickCount:1});
};
const config=await(await fetch(base+'/__reservation_test__/config')).json();
for(const mode of ['TABLE','READY']){
await nav('/reservations/online/');
await assert("!document.querySelector('[data-floor-plan-form]')&&!document.querySelector('[name=preferred_table]')",'Table selection must be on its own page');
await js(`(()=>{const form=document.querySelector('[name=full_name]').form;form.full_name.value='Khách thử sơ đồ';form.phone.value='0912345688';form.starts_at.value=${JSON.stringify(config.arrival)};form.party_size.value='4';form.requestSubmit(form.querySelector('[data-details-submit]'));})()`);
await wait(()=>js("location.pathname.endsWith('/chon-ban/')&&Boolean(document.querySelector('[data-floor-plan-form]'))"));
await wait(()=>js("document.querySelectorAll('[data-plan-floors] option').length===2&&!document.querySelector('[name=preferred_table]').disabled"));
await assert("document.querySelector('[data-table-submit]').disabled",'Guest must select a table or explicitly choose automatic assignment');
await click('[data-plan-auto]');
await assert("!document.querySelector('[data-table-submit]').disabled&&document.querySelector('[data-plan-auto]').getAttribute('aria-pressed')==='true'",'Explicit automatic assignment must remain available');
await assert("Boolean(document.querySelector('.or-scene-door'))&&Boolean(document.querySelector('.or-scene-window'))&&document.querySelectorAll('.or-table-chair').length>0",'Restaurant model must include door, windows and chairs');
await js("Promise.all([...document.querySelectorAll('.or-scene-art')].map(img=>img.decode()))");
await assert("document.querySelector('.or-scene-art')?.naturalWidth>0",'Illustrated wooden room must load');
if(mode==='TABLE'){
await page.call('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
await js("document.querySelector('.or-seat-heading').scrollIntoView({block:'start',behavior:'instant'})");
const shot=await page.call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
await writeFile(path.join(output,'test-restaurant-model-ground-desktop.png'),Buffer.from(shot.data,'base64'));
}
await selectFloor(1);
await assert(`Boolean(document.querySelector('[data-table-id="${config.tables[mode]}"]'))`,'Floor switch must show the correct tables');
if(mode==='READY')await assert(`document.querySelector('[data-table-id="${config.tables.TABLE}"]').disabled`,'Busy table must be disabled for the second guest');
await click(`[data-table-id="${config.tables[mode]}"]`);
await assert("document.querySelector('[data-plan-auto]').getAttribute('aria-pressed')==='false'",'Selecting a table must turn automatic assignment off');
await assert(`document.querySelector('[name=preferred_table]').value==='${config.tables[mode]}'&&document.querySelector('[data-table-id="${config.tables[mode]}"]').getAttribute('aria-pressed')==='true'`,'Map click must select the exact table');
const origin=await js('performance.timeOrigin');
await selectFloor(0);
await assert(`location.pathname.endsWith('/chon-ban/')&&performance.timeOrigin===${origin}&&document.querySelector('.or-plan-scene').dataset.sceneFloor==='0'&&document.querySelector('[name=preferred_table]').value==='${config.tables[mode]}'`,'Floor switching must stay on the same page and preserve selection');
await selectFloor(1);
await assert(`performance.timeOrigin===${origin}&&document.querySelector('[data-table-id="${config.tables[mode]}"]').getAttribute('aria-pressed')==='true'`,'Returning to a floor must restore its selected table without reloading');
await assert(`document.querySelector('[data-selection-code]').textContent.includes('${mode==='TABLE'?'OL01':'OL02'}')&&!document.querySelector('[data-table-submit]').disabled`,'Ticket summary must show the selected table');
await click('[data-plan-zoom="in"]');
await assert("document.querySelector('[data-zoom-label]').textContent==='125%'&&document.querySelector('.or-plan-scene').style.width==='125%'",'Zoom in must enlarge the model');
await click('[data-plan-zoom="fit"]');
for(const width of [1440,390]){
await page.call('Emulation.setDeviceMetricsOverride',{width,height:width===390?844:1050,deviceScaleFactor:1,mobile:false});
await js("document.querySelector('.or-seat-map-panel').scrollIntoView({block:'start',behavior:'instant'})");
await assert('document.documentElement.scrollWidth<=innerWidth+1','Page must fit the viewport');
const screenshot=await page.call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
await writeFile(path.join(output,`guest-floor-plan-${mode}-${width}.png`),Buffer.from(screenshot.data,'base64'));
}
await click('[data-table-submit]');
await wait(()=>js("document.readyState==='complete'&&location.pathname.endsWith('/dat-mon-truoc-khong/')&&Boolean(document.querySelector('[data-preorder-question]'))"));
if(mode==='TABLE'){
await click('button[value=no]');
}else{
await js("document.querySelector('[name=mode]').value='READY'");await click('button[value=yes]');
await wait(()=>js("document.readyState==='complete'&&document.querySelector('[data-preorder-cart]')?.dataset.cartReady==='true'"));
await click(`[data-dish-id="${config.dish}"] button[data-quantity-delta="1"]`);
await wait(()=>js(`document.querySelector('[name="qty_${config.dish}"]').value==='1'`));
await click('button[value=review]');
}
await wait(()=>js("location.pathname.endsWith('/xac-nhan/')&&document.readyState==='complete'"));
await assert(`document.body.textContent.includes('${mode==='TABLE'?'OL01':'OL02'}')`,'Review must preserve the selected table');
await js("document.querySelector('[name=agree]').checked=true;document.querySelector('[name=agree]').form.requestSubmit()");
await wait(()=>js("Boolean(document.querySelector('[data-reservation-watch]'))"));
await assert(`document.body.textContent.includes('${mode==='TABLE'?'OL01':'OL02'}')`,'Saved reservation must retain the selected table');
}
await writeFile(path.join(output,'floor-plan-checks.txt'),'PASSED: floor switch, pointer selection, exact table through review and submission, unavailable table disabled, desktop 1440px, mobile 390px.\n');
process.stdout.write('FLOOR PLAN BROWSER CHECKS PASSED\n');
}catch(error){
if(page){
const state=await page.call('Runtime.evaluate',{expression:'location.pathname+"\\n"+document.body.innerText',returnByValue:true});
process.stderr.write(String(state.result?.value)+'\n');
const screenshot=await page.call('Page.captureScreenshot',{format:'png'});
await writeFile(path.join(output,'floor-plan-failure.png'),Buffer.from(screenshot.data,'base64'));
}
throw error;
}finally{
if(page)page.socket.close();if(browser){try{await Promise.race([browser.call('Browser.close'),sleep(2000)]);}catch{}browser.socket.close();}if(child.exitCode===null)child.kill();
}
})().catch(error=>{console.error(error.stack);process.exitCode=1;});

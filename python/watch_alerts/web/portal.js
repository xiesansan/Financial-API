"use strict";
const $ = id => document.getElementById(id);
const paths = {
  chart:'M3 3v18h18 M6 15l5-6 4 3 6-8 M16 4h5v5',
  pie:'M10 3a9 9 0 1 0 11 11H10z M14 2v8h8a9 9 0 0 0-8-8',
  spark:'M10 3Q10 12 2 12Q10 12 10 21Q10 12 18 12Q10 12 10 3 M19 2v6m-3-3h6M19 16v5m-2.5-2.5h5',
  bell:'M5 11a7 7 0 1 1 14 0q0 4 2 6H3q2-2 2-6 M10 20q2 3 4 0',
  sliders:'M3 6h5m4 0h9M3 18h10m4 0h4M10 4a2 2 0 1 0 .01 4A2 2 0 0 0 10 4M15 16a2 2 0 1 0 .01 4A2 2 0 0 0 15 16',
  refresh:'M20 10a8 8 0 1 0-1 6M20 4v6h-6',
  grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  check:'M4 12l5 5L20 6',send:'M3 10L21 3l-7 18-3-8zM11 13L21 3',
  lock:'M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3',
  plus:'M12 5v14M5 12h14'
};
const icon = name => '<svg aria-hidden="true" class="icon" viewBox="0 0 24 24"><path d="'+paths[name]+'"/></svg>';
document.querySelectorAll('[data-icon]').forEach(el=>el.insertAdjacentHTML('afterbegin',icon(el.dataset.icon)));
document.querySelector('.waves').innerHTML=Array.from({length:22},(_,i)=>
  '<path d="M60 '+(15+i*3)+' Q 176 '+(-100+i*7)+' 227 '+(28+i*3)+' T 369 '+(31+i*6)+'"/>').join('');
const esc = v=>String(v??'').replace(/[<>&"']/g,c=>({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&#39;'}[c]));
const money = n=>n==null?'—':(n/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
const time = ts=>ts?new Date(ts*1000).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'}):'—';
const wait = ms=>new Promise(r=>setTimeout(r,ms));
const token=location.hash.slice(1)||sessionStorage.getItem('session');
const nasViewer=location.search==='?view=strategy';
const launchHelp='请重新打开 Open-Strategy-Portal.cmd，并使用新窗口。';
if(location.hash){
  sessionStorage.setItem('session',token);
  history.replaceState(null,'',location.pathname+location.search);
}
$('location').textContent=location.host;
let cfg, data, page='config', saving=false, toastTimer;
const form=$('settings'), inputs=form.elements;
const titles={
  models:['通用配置','分别保存两套密钥。模型仅用于资料解读，不代替策略评选或下单。'],
  overview:['投研总览',''],
  drivers:['市场驱动 · 主力与游资','按实际采集时间保存证据。单独对照账户与统一验证账户分别统计。'],
  pulse:['日内研判','盘前看计划，盘中跟踪强弱，盘后对照当日行情。'],
  trades:['模拟买卖点','综合模拟按实际观察日记录，历史回测使用前复权日线。'],
  gold:['黄金专题','华安黄金 ETF · 518880.SH · 独立模拟，每组 40 万元。'],
  shelf:['策略仓库',''],
  library:['外部研究','每周采集公开研究，交易日收盘后用自选股票模拟并复盘。时间均为北京时间。'],
  config:['服务配置','管理行情数据、AI 解读与飞书通知。'],
  advice:['每日决策','同花顺沪深自选股与富易持仓合并检查。建议仅供复核，不会下单。'],
  watch:['手工监控','手工提醒与手工账本。完整同花顺自选名单请看每日决策。'],
  book:['持仓管理','券商查询和手工账本分别展示。此页面不会下单。'],
  research:['持仓投研','按富易最近核验的证券名单跟踪公告、日内表现与收盘影响。时间均为北京时间。'],
  paper:['策略模拟','每个账户初始 15 万元，仅模拟自选股。模拟成交不会发送至券商。'],
  cycles:['策略演进','收盘后比较自选策略，每组独立模拟 15 万元。历史回测与上线检验分开记录。'],
  study:['走势分析','查看上海时间当天的行情、日内走势和个股资讯。'],
  alerts:['预警记录','最近 50 条消息，含本机预览与消息平台受理状态。']
};
function error(msg=''){
  const box=$('dialog').open ? $('dialogError') : $('error');
  box.hidden=!msg;box.textContent=msg;
}
function toast(msg){
  clearTimeout(toastTimer);
  $('toast').textContent=msg;$('toast').hidden=false;
  toastTimer=setTimeout(()=>$('toast').hidden=true,3200);
}
async function api(action,body={}){
  if(!token)throw Error(nasViewer?launchHelp:'请通过 start.py 打开的本机链接进入工作台。');
  let r;
  try{
    r=await fetch('/command',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},
        body:JSON.stringify({...body,action}),signal:AbortSignal.timeout(action.startsWith('strategy_')?9500:45000)});
  }catch{throw Error(nasViewer?'本机连接程序未响应。'+launchHelp:'无法连接本机服务，请检查 start.py 是否仍在运行。')}
  if(r.status===401)throw Error(nasViewer?'会话已失效。'+launchHelp:'会话已失效，请使用本次启动时打开的页面。');
  const value=await r.json();
  if(!r.ok)throw Error(value.error||'请求失败');
  return value;
}
async function run(fn){
  error();
  try{await fn()}catch(e){error(e.message)}
}
function toggles(){
  const fs=inputs.WATCH_FEISHU, receive=inputs.WATCH_FEISHU_STREAM;
  receive.disabled=!fs.checked||!cfg.feishu_stream_ready;
  if(receive.disabled)receive.checked=false;
  $('feishuSdk').hidden=cfg.feishu_stream_ready||!fs.checked;
  const id=inputs.FEISHU_APP_ID.value.trim().match(/^(?:https:\/\/open\.feishu\.cn\/app\/)?(cli_[a-zA-Z0-9]+)(?:\/event\/?)?$/);
  $('feishuApp').href='https://open.feishu.cn/app'+(id?'/'+id[1]+'/event':'');
  $('testFeishu').disabled=!fs.checked||!cfg.fields.WATCH_FEISHU||
      inputs.FEISHU_APP_ID.value!==cfg.fields.FEISHU_APP_ID||!!inputs.FEISHU_APP_SECRET.value||
      inputs.FEISHU_OPEN_ID.value!==cfg.fields.FEISHU_OPEN_ID;
  const brief=inputs.WATCH_AI_BRIEF;
  brief.disabled=!inputs.WATCH_AI.checked||!inputs.WATCH_LIVE.checked;
  if(brief.disabled)brief.checked=false;
  const stream=inputs.WATCH_STREAM;
  stream.disabled=!inputs.WATCH_DING.checked||!cfg.stream_ready;
  if(stream.disabled)stream.checked=false;
  $('corp').hidden=!stream.checked;
  $('sdk').hidden=cfg.stream_ready||!inputs.WATCH_DING.checked;
}
function showSettings(v){
  cfg=v;
  const old=!('WATCH_FEISHU' in v.fields);
  $('upgrade').hidden=!old;
  inputs.WATCH_FEISHU.disabled=$('feishuFields').disabled=old;
  $('legacy').open=v.fields.WATCH_DING;
  // A running pre-upgrade backend can still serve the new static files.
  inputs.WATCH_QPS.disabled=!v.fields.WATCH_QPS;
  if(!v.fields.WATCH_QPS)inputs.WATCH_QPS.value=5;
  for(const [k,val] of Object.entries(v.fields)){
    if(inputs[k].type==='checkbox')inputs[k].checked=val;
    else inputs[k].value=val;
  }
  for(const [k,has] of Object.entries(v.configured)){
    inputs[k].value='';
    if(has)inputs[k].placeholder='已配置 · 留空保持不变';
  }
  $('security').textContent=cfg.protected?'凭据由当前 Windows 用户加密保存，不会回显。':'凭据保存在用户目录的权限受限文件中，未加密。';
  toggles();$('save').disabled=false;
}
form.oninput=e=>{
  if(e.target===inputs.WATCH_FEISHU&&e.target.checked)inputs.WATCH_DING.checked=false;
  if(e.target===inputs.WATCH_DING&&e.target.checked)inputs.WATCH_FEISHU.checked=false;
  toggles();
};
$('testFeishu').onclick=()=>run(async()=>{
  if(!confirm('向已保存的飞书接收人发送一条连接测试消息？不含股票与持仓信息。'))return;
  $('testFeishu').disabled=true;
  try{
    await api('test_feishu',{version:cfg.version});
    toast('测试消息已排队，可在预警记录查看结果');
  }finally{toggles()}
});
form.onsubmit=async event=>{
  event.preventDefault();
  if(saving)return;
  const values={};
  for(const el of inputs){
    if(!el.name||(el.name==='WATCH_QPS'&&el.disabled))continue;
    if(!(el.name in cfg.fields)&&!(el.name in cfg.configured))continue;
    values[el.name]=el.type==='checkbox'?el.checked:el.value.trim();
  }
  saving=true;$('save').disabled=true;$('save').textContent='应用中…';
  const old=cfg.version;
  await run(async()=>{
    await api('save_settings',{version:old,values});
    for(const name of Object.keys(cfg.configured))inputs[name].value='';
    for(let i=0;i<32;i++){
      await wait(400);
      let next;
      try{next=await api('settings')}catch{continue}
      if(next.version!==old){
        showSettings(next);
        await refresh();toast('配置已保存，服务已重载');return;
      }
    }
    throw Error('配置已保存，未能确认重载结果。请查看启动窗口。');
  });
  saving=false;$('save').disabled=false;$('save').innerHTML=icon('check')+'保存并应用';
};
function paintStatus(){
  const s=data.status,f=cfg.fields;
  $('online').className='ok';$('online').textContent='本机服务运行中';
  $('calls').textContent=s.calls_today.toLocaleString();
  $('daily').textContent='/ '+Number(f.WATCH_DAILY_CALLS).toLocaleString()+' 次';
  $('cost').textContent='¥ '+s.model_estimate_yuan.toFixed(3);
  $('monthly').textContent='/ ¥ '+Number(f.WATCH_MONTHLY_YUAN).toFixed(2);
  $('p1').value=s.calls_today/Number(f.WATCH_DAILY_CALLS);
  const market=s.market_cache,model=s.model_cache;
  $('cacheStats').textContent=market&&model?'本次运行 · 数据缓存 '+market.hits+' 次，模型缓存 '+model.hits+
    ' 次，合并并发请求 '+(market.joined+model.joined)+' 次':'服务仍在运行旧版，请保存并应用以加载限流与缓存。';
  $('p2').value=Number(f.WATCH_MONTHLY_YUAN)?s.model_estimate_yuan/Number(f.WATCH_MONTHLY_YUAN):0;
  const rows=[['行情采集',s.live],['AI 解读',f.WATCH_AI],[s.channel==='ding'||f.WATCH_DING?'钉钉推送':'飞书推送',s.notify]];
  $('statuses').innerHTML=rows.map(([k,on])=>'<div class="line">'+k+'<span class="dot '+(on?'ok':'')+'">'+(on?'已启用':'未启用')+'</span></div>').join('');
  if(s.daily_blocked)$('statuses').insertAdjacentHTML('beforeend','<p class="problem">今日同花顺额度已用尽，暂停新请求。缓存仍可读取。</p>');
  const sources=Object.entries(s.sources);
  for(const [k,v] of sources.filter(([,v])=>!['ok','accepted'].includes(v.status)).slice(0,3)){
    const p=document.createElement('p'); p.textContent=k+' · '+v.status+' · '+v.at.slice(5,16).replace('T',' ');
    $('statuses').append(p);
  }
  const latest=s.sources['a-share'];
  $('updated').textContent='更新于 '+s.time.slice(11,19)+' · '+(latest?.status==='ok'?'最近取数 '+latest.at.slice(5,16).replace('T',' '):'暂无成功的行情采集记录');
}
const tabs=['overview','library','drivers','shelf','trades','gold','pulse'];
const strategyPage=()=>tabs.includes(page);
let polling=false,lastCheck='',lastError='';
function connection(){
  const s=data?.strategies;
  if(!s||!strategyPage())return;
  $('online').className=lastError||s.online===false?'':'ok';
  $('online').textContent=lastError?'连接中断':s.online===false?'工作台已停止':'后台已连接';
  $('lead').textContent=titles[page][1]+' '+(lastError?'上次成功 ':'后台响应 ')+
    s.time.slice(5,19).replace('T',' ')+' · 10 秒刷新 · '+(page==='gold'?'黄金截至 '+(s.gold?.day||'等待同步'):
      (page==='pulse'?'自选 ':('模拟截至 '+(s.day||'等待同步')+' · 自选 '))+s.count+' 只');
  error(lastError||(s.online===false?'NAS 账本可读，工作台服务已停止。':
    s.cycles&&s.cycles!=='ok'?'模拟任务异常 · '+s.cycles:''));
}
async function poll(manual=false){
  if(polling||!strategyPage()||document.hidden)return;
  polling=true;
  const button=$('connectNas');
  button.disabled=true;
  if(manual===true||!data.strategies)button.textContent='连接中…';
  try{
    const s=await api(manual===true?'strategy_connect':'strategy_status');
    if(!strategyPage())return;
    const stale=Date.parse(s.time)-Date.parse(s.library?.status?.time)>=35*60000;
    const sourceOld=Date.parse(s.time)-Date.parse(s.source)>=7*86400000;
    const key=JSON.stringify({...s,time:null,stale,sourceOld});
    data.strategies=s;
    lastError='';
    if(key!==lastCheck){render();lastCheck=key}
    if(manual===true)toast('已连接 NAS · '+s.time.slice(11,19));
  }catch(e){
    const legacy=nasViewer&&/启动窗口|此入口仅可查看/.test(e.message);
    lastError=(data.strategies?'连接中断，仅显示上次快照。':'尚未连接 NAS。')+
      (legacy?'旧版连接程序已断开。'+launchHelp:e.message);
    if(page==='pulse'){lastCheck='';$('content').innerHTML=empty('bell','暂停日内提示','等待 NAS 重新连接。')}
    if(page==='overview'&&data.strategies){lastCheck='';render()}
    if(!data.strategies){
      error(lastError);$('online').textContent='连接失败';
      $('content').innerHTML=empty('bell','等待连接',legacy?launchHelp:'可点击「连接 NAS」立即重试。');
    }
  }finally{
    polling=false;connection();
    button.textContent=lastError?'连接 NAS':'重新连接 NAS';
    button.disabled=false;
  }
}
$('connectNas').onclick=()=>poll(true);
window.addEventListener('online',()=>{if(nasViewer)poll()});
async function refresh(){
  try{data=await api('dashboard')}catch(e){
    $('online').className='';$('online').textContent='服务未连接';throw e;
  }
  paintStatus();
  document.querySelector('[data-page="research"]').hidden=!data.research;
  document.querySelector('[data-page="paper"]').hidden=!data.paper;
  document.querySelector('[data-page="cycles"]').hidden=!data.cycles;
  document.querySelector('[data-page="advice"]').hidden=!data.advice;
  for(const k of tabs)document.querySelector('[data-page="'+k+'"]').hidden=!data.strategies;
  lastError='';lastCheck='';
  if(page!=='study')render();
}
function go(to){
  if(!data)return;
  page=to;error();
  document.querySelectorAll('nav button').forEach(el=>el.classList.toggle('active',el.dataset.page===to));
  $('heading').textContent=$('crumb').textContent=titles[to][0];
  $('lead').textContent=titles[to][1];
  $('config').hidden=$('save').hidden=to!=='config';$('content').hidden=to==='config';
  $('connectNas').hidden=!nasViewer||to==='models';
  if(to==='models'){window.scrollTo(0,0);return run(loadModels)}
  if(strategyPage()&&!data.strategies){
    $('content').innerHTML=empty('chart','正在连接 NAS','每 10 秒重试，连接成功后自动加载。');
  }else render();
  window.scrollTo(0,0);
  if(strategyPage()){connection();poll()}
  else paintStatus();
}
document.querySelector('nav').onclick=e=>{
  const b=e.target.closest('button');if(b)go(b.dataset.page);
};
$('refresh').onclick=()=>page==='models'?run(loadModels):strategyPage()?poll():run(async()=>{await refresh();toast('运行状态已更新')});
const empty=(name,title,info)=>'<div class="empty">'+icon(name)+'<h3>'+esc(title)+'</h3><p>'+esc(info)+'</p></div>';
const table=(headers,rows)=>'<div class="scroll"><table><thead><tr>'+headers.map(k=>'<th>'+k+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
const button=(text,action,s='',cls='')=>'<button class="'+cls+'" type="button" data-do="'+action+'" data-s="'+esc(s)+'">'+text+'</button>';
const input=(label,name,v='',type='text',attrs='')=>'<label>'+label+'<input type="'+type+'" name="'+name+'" value="'+esc(v)+'" '+attrs+'></label>';
const number=(label,name,v='',required=true)=>input(label,name,v,'number','min="0" step="0.01" '+(required?'required':''));
function stockName(s){
  return data.strategies?.names?.[s]||data.names?.[s]||data.watch?.[s]?.name||
    data.portfolio?.positions?.[s]?.name||(s==='518880.SH'?'华安黄金 ETF':'');
}
function stockLabel(s){
  const n=stockName(s);
  return n&&n!==s?n+'（'+s+'）':s;
}
function stock(s,provided=''){
  const n=stockName(s)||provided;
  return n&&n!==s?'<b>'+esc(n)+'</b><br><small>'+esc(s)+'</small>':'<b>'+esc(s)+'</b>';
}
function namedText(text){
  return String(text??'').replace(/https?:\/\/[^\s，。]+|(?<![A-Za-z0-9_])\d{6}\.(?:SH|SZ)(?![A-Za-z0-9_])/g,(s,i,t)=>{
    const n=stockName(s);
    return !n||t.slice(0,i).replace(/[ （(]+$/,'').endsWith(n)||/[（(]$/.test(t.slice(0,i))?s:stockLabel(s);
  });
}
let brokerBusy=false, brokerTimer;
function brokerPanel(v){
  clearTimeout(brokerTimer);
  if(!v)return '';
  const head='<article><div class="line"><h2>国泰海通 · 普通账户</h2><button id="fyRead" class="primary" type="button" '+
    (brokerBusy?'disabled>核验中…':'>查询券商持仓')+'</button></div>';
  if(brokerBusy)return head+'<p>正在刷新并核对券商数据…</p></article>';
  if(!['ok','quantities'].includes(v.status))return head+'<p class="problem">'+esc(v.message)+'</p>'+
    (v.asof?'<p>上次成功查询 '+esc(v.asof)+'，已隐藏明细。</p>':'')+'</article>';
  const remaining=v.ts*1000+360000-Date.now();
  if(!(remaining>0 && remaining<=365000))return head+'<p>快照已过期或设备时间不一致，请重新查询。</p></article>';
  brokerTimer=setTimeout(()=>{if(page==='book')render()},remaining+1);
  if(v.status==='quantities')return head+'<p>富易已连接，股数已核对两次 · '+esc(v.confirmed_from)+' 至 '+esc(v.asof)+'（北京时间）</p>'+
    '<p class="problem">券商市值与明细未对齐，暂不显示总资产和仓位，暂停账户限额检查。</p>'+
    '<div class="statgrid">'+[['可用资金',v.confirmed_cash],['估算市值',v.indicative?.value],['估算浮盈亏',v.indicative?.pnl]]
      .map(([k,n])=>'<div><p>'+k+'（元）</p><strong>'+esc(n??'—')+'</strong></div>').join('')+'</div>'+
    table(['证券','持有 / 可用','盈亏成本','同花顺价格','行情时间','估算市值','估算浮盈亏'],
      v.positions.map(r=>[stock(r.code,r.name),esc(r.shares)+' / '+esc(r.available),esc(r.confirmed_cost??'—'),
        esc(r.quote?.price??'—'),esc(r.quote?.time??'—'),esc(r.quote_value??'—'),esc(r.quote_pnl??'—')]))+
    '<p>资金和成本仅显示两次一致的值。估算采用表中时刻的行情和核验股数，未另扣税费。缺少行情或成本时，对应合计留空。</p></article>';
  const signal=v.signals.map(t=>esc(namedText(t))).join(' · ');
  return head+'<p>富易查询 '+esc(v.asof)+'（北京时间） · 交易时段每 5 分钟同步</p>'+
    '<div class="statgrid">'+[['总资产',v.assets],['总市值',v.market],['可用资金',v.cash]].map(([k,n])=>'<div><p>'+k+'（元）</p><strong>'+esc(n)+'</strong></div>').join('')+'</div>'+
    '<p>持仓估算浮盈亏 '+esc(v.estimated)+' 元</p>'+
    (signal?'<p class="problem">'+signal+'</p>':'')+
    (v.change?'<p>最近股数变化 · '+esc(v.change[0])+' · '+v.change[1].map(t=>esc(namedText(t))).join('，')+'</p>':'')+
    table(['证券','持有 / 可用','盈亏成本','估算用价','涨跌幅','估算浮盈亏','券商市值','占总资产','价格来源'],
      v.positions.map(r=>[stock(r.code,r.name),esc(r.shares)+' / '+esc(r.available),esc(r.cost),
        esc(r.quote?.price??r.price),r.quote?.pct==null?'—':esc(r.quote.pct.toFixed(2))+'%',esc(r.pnl),esc(r.value),esc(r.weight??'—'),
        r.quote?'同花顺 '+esc(r.quote.time):'富易']))+
    '<p>浮盈亏按持有股数与盈亏成本估算。'+(v.coverage==null?'使用富易快照。':'同花顺金融数据 API 覆盖 '+v.coverage+'/'+v.positions.length+'，缺失时沿用本次富易报价。')+
    '仓位按券商市值计算。风险线和仓位限制沿用本机设置。</p></article>';
}
function historyPanel(){
  const rows=Object.values(data.brokerHistory||{}).reverse().slice(0,10);
  if(!rows.length)return '';
  return '<article><h2>历史快照 · 最近 10 个记录日</h2>'+
    table(['查询时间','持仓数','总资产','市值','可用资金','估算浮盈亏','信号数'],
      rows.map(r=>[r.asof,r.count,r.assets,r.market,r.cash,r.estimated,r.warnings].map(esc)))+
    '<p>仅列出收盘后成功核验的记录。出入金会影响总资产变化。</p></article>';
}
async function readBroker(){
  if(brokerBusy)return;
  brokerBusy=true;render();
  try{data.broker=await api('fuyi_positions')}
  catch(e){data.broker={status:'error',message:e.message}}
  finally{brokerBusy=false;if(page==='book')render()}
}
let reportKey='',eventKind='全部';
function renderResearch(el,state){
  if(!state){el.innerHTML=empty('grid','持仓投研未开启','请检查富易同步配置。');return}
  const list=state.reports, report=list.find(x=>x.time===reportKey)||list[0];
  const refreshBtn='<button id="runResearch" class="primary" '+(state.working?'disabled>更新中…':'>更新投研')+'</button>';
  const top='<article><div class="line"><h2>研究名单 · '+esc(state.count)+' 只</h2>'+refreshBtn+'</div>'+
    '<p>'+(state.basis?'名单核验于 '+esc(state.basis)+'。':'请在持仓管理中查询券商账户。')+
    (state.omitted?'另有 '+esc(state.omitted)+' 项未匹配沪深股票。':'')+
    ' 清算或断线时，历史名单仅用于跟踪公开信息。</p></article>';
  el.innerHTML=top;
  if(report){
    const rows=report.rows;
    const impacts=rows.filter(x=>x.impact!=null).sort((a,b)=>Math.abs(b.impact)-Math.abs(a.impact));
    const priced=rows.filter(x=>x.price!=null), events=rows.flatMap(r=>r.events.map(e=>({...e,symbol:r.symbol,name:r.name})));
    const signed=(v,u='')=>v==null?'—':(v>0?'+':'')+Number(v).toFixed(2)+u;
    const sel='<select id="reportSelect" aria-label="切换已保存的报告"><option value="">最新报告</option>'+
      list.map(x=>'<option value="'+esc(x.time)+'" '+(x.time===reportKey?'selected':'')+'>'+esc(x.time)+' · '+esc(x.stage)+'</option>').join('')+'</select>';
    const line=impacts.length?esc(impacts[0].name)+' 对估算市值变动影响最大，约 '+signed(impacts[0].impact,' 元')+'。':'缺少同一时段的已核验股数或前收价格，未计算市值影响。';
    const complete=impacts.length&&impacts.length===rows.length&&!report.omitted;
    el.insertAdjacentHTML('beforeend','<article><div class="line"><h2>'+esc(report.stage)+' · '+esc(report.time)+'</h2>'+sel+'</div>'+
      '<p>本期名单 '+esc(report.basis)+(report.basis===state.basis?'':' · 历史记录，名单可能已变动')+'</p>'+
      '<div class="statgrid"><div><p>行情覆盖</p><strong>'+priced.length+' / '+rows.length+'</strong></div>'+
      '<div><p>公告与新闻</p><strong>'+events.length+' 条</strong></div><div><p>持仓价格影响估算</p><strong>'+
      (complete?signed(impacts.reduce((s,x)=>s+x.impact,0),' 元'):'—')+'</strong></div></div>'+
      (report.gaps.length?'<p class="problem">本次缺少 '+report.gaps.map(v=>esc(namedText(v))).join('、')+'</p>':'')+
      (priced.length?'<p>'+line+'</p>'+table(['证券','快照时间','最新价','涨跌幅','较上证（百分点）','振幅','距日高回落','价格影响（元）'],rows.map(r=>[
        stock(r.symbol,r.name),esc(r.time||'—'),esc(r.price??'—'),signed(r.pct,'%'),signed(r.diff),
        r.amplitude==null?'—':esc(r.amplitude)+'%',r.drop==null?'—':esc(r.drop)+'%',signed(r.impact)]))+
        '<p>价格影响按快照股数 ×（最新价 − 前收）估算，未还原日内买卖、费用或分红。与上证指数只比较同一分钟的快照。</p>':
        '<p>本期未使用价格数据。</p>')+
      '<small>数据由同花顺金融数据 API 提供 · 快照时间为数据批次时间。盘中涨跌幅绝对值达到 3% 或距日高回落达到 2% 时提示核查，每只证券每天最多一次。</small></article>');
    el.insertAdjacentHTML('beforeend','<article><div class="line"><h2>公告与新闻</h2><select id="kindSelect" aria-label="筛选来源">'+
      ['全部','公告','新闻'].map(k=>'<option '+(k===eventKind?'selected':'')+'>'+k+'</option>').join('')+'</select></div>'+
      '<p>报告当日及此前三天，每只股票每类最多三条，首屏去重。关键词仅提示核查方向。</p>'+
      '<div class="researchFeed"></div></article>');
    const show=()=>{
      const subset=events.filter(x=>eventKind==='全部'||x.kind===eventKind).sort((a,b)=>b.date.localeCompare(a.date));
      el.querySelector('.researchFeed').innerHTML=subset.map(x=>'<section><small>'+esc(x.name)+' · '+esc(x.kind)+' · '+esc(x.date)+
        (x.source!==x.kind?' · '+esc(x.source):'')+'</small><div>'+(x.tag?'<b>'+esc(x.tag)+'</b> ':'')+esc(x.title)+
        (x.url&&/^https:\/\//i.test(x.url)?' <a rel="noopener noreferrer" target="_blank" href="'+esc(x.url)+'">查看原文 ↗</a>':'')+'</div></section>').join('')||
        '<p>可用来源中未找到匹配的近期内容。</p>';
    };
    show();
    $('kindSelect').onchange=e=>{eventKind=e.target.value;show()};
    $('reportSelect').onchange=e=>{reportKey=e.target.value;render()};
  }
  $('runResearch').onclick=()=>run(async()=>{
    $('runResearch').disabled=true;
    try{await api('research_refresh');toast('已排队，报告生成后自动更新');await refresh()}
    finally{if($('runResearch')&&!data.research.working)$('runResearch').disabled=false}
  });
}

let paperId='';
function renderPaper(el,p){
  if(!p||!p.pool.length){el.innerHTML=empty('grid','等待自选股','在自选监控中添加股票后开始。');return}
  const c=p.runs.find(r=>r.id===paperId)||p.runs[0];
  const pct=v=>v==null?'—':Number(v).toFixed(2)+'%';
  const win=s=>pct(s.win)+' · '+s.wins+'/'+s.trades;
  const label=s=>esc(s.config[0])+(s.config[1]?'<br><small>'+s.config[1]+' 日 · 单股 '+s.config[2]+'% · 止损 '+s.config[3]+'%</small>':'');
  const cash=v=>Number(v).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
  const names=p.pool.map(s=>stock(s)).join('　');
  el.innerHTML='<article><div class="line"><h2>自选股实验 · '+p.pool.length+' 只</h2><select id="cohort" aria-label="模拟起始批次">'+
    p.runs.map(v=>'<option '+(v===c?'selected':'')+'>'+esc(v.id)+'</option>').join('')+'</select></div><p>'+names+'</p>'+
    '<p>最近行情 '+esc(p.last||'等待开盘采样')+' · 来源为同花顺金融数据 API · 北京时间</p>'+
    (p.health&&p.health!=='ok'?'<p class="problem">'+esc(p.health)+'</p>':'')+'</article>';
  if(!c)return;
  el.querySelector('#cohort').onchange=e=>{paperId=e.target.value;renderPaper(el,p)};
  const pos=s=>Object.entries(s).map(([k,v])=>esc(stockLabel(k))+' '+esc(v)).join('<br>')||'—';
  const b=c.live[3];
  const windows=c.model.windows.map(([start,end],i)=>['训练','验证','留出检验'][i]+' '+esc(start)+' 至 '+esc(end)).join(' · ');
  const sorted=[...c.live].sort((a,b)=>b.ret-a.ret);
  el.insertAdjacentHTML('beforeend','<article><div class="line"><h2>实时模拟 · '+c.days+' 个有效日</h2><small>同期上证指数 '+pct(c.market)+'</small></div>'+
    table(['策略','权益（元）','净收益率','超额（百分点）','最大回撤','胜率 · 盈利/平仓','仓位','持有股数','待模拟成交'],
      sorted.map(s=>[label(s),cash(s.equity),pct(s.ret),(s.ret-b.ret).toFixed(2),pct(s.drawdown),win(s),pct(s.weight),pos(s.shares),pos(s.pending)]))+
    '<p>各账户独立核算，按扣费后收益排序。超额对比同期自选等权持有，胜率只统计已平仓交易。行情延迟或不完整时暂停撮合。</p></article>'+
    '<article><h2>历史筛选 · 27 组参数</h2><p>'+windows+'</p>'+
    table(['策略','训练收益','验证收益','留出收益','留出回撤','留出胜率 · 盈利/平仓','留出费用（元）'],
      c.model.rows.map(r=>[label(r.test),pct(r.train?.ret),pct(r.valid?.ret),pct(r.test.ret),pct(r.test.drawdown),win(r.test),cash(r.test.fees)]))+
    '<p>历史使用当前自选股的前复权日线，可能有选股偏差。每 20 个有效日重新筛选，新批次独立起算。模拟成绩不保证未来收益。</p></article>'+
    '<article><h2>通过验证的策略</h2>'+
    (p.archive.length?table(['入档日','批次','策略','有效日','净收益','等权收益','最大回撤','平仓胜率'],
      p.archive.map(r=>[esc(r.day),esc(r.start),label(r.live),r.days,pct(r.live.ret),pct(r.base),pct(r.live.drawdown),win(r.live)])):'<p>还没有达到全部门槛的策略。</p>')+
    '<p>至少 60 个有效日、12 笔平仓、胜率 ≥55%、最大回撤 ≤12%，已实现盈利，验证期为正，留出期和实时模拟均盈利且跑赢等权。入档保留当时成绩。</p></article>'+
    '<article><h2>最近模拟成交</h2>'+(c.recent.length?table(['时间','策略','自选股','原因','股数','价格','费用','已实现盈亏'],
      c.recent.map(([t,f,s,r,q,px,fee,pnl])=>[esc(t),esc(f),stock(s),esc(r),q,money(px),money(fee),money(pnl)])):'<p>暂无成交。满足条件后等待下一次有效行情。</p>')+'</article>');
}

let cycleStyle='';
let cyclePast=false;
function renderCycles(el,d){
  const original=d,root=el;
  if(d?.history){
    el.innerHTML='<article class="line"><h2>'+(cyclePast?'半年回测':'持续模拟')+'</h2><button id="flipCycles">'+(cyclePast?'返回持续模拟':'查看半年回测')+'</button></article><div id="cycleView"></div>';
    el.querySelector('#flipCycles').onclick=()=>{cyclePast=!cyclePast;renderCycles(root,original)};
    if(cyclePast)d=d.history;
    el=el.querySelector('#cycleView');
    el.style.display='grid';
    el.style.gap='16px';
    el.style.gridTemplateColumns='minmax(0,1fr)';
  }
  if(!d?.results){
    el.innerHTML=empty('chart','等待周期实验',d?.pool?.length?'等待收盘日线，下一轮于交易日 15:30 后开始。':'请先添加自选股。');
    if(d?.health&&d.health!=='ok')el.insertAdjacentHTML('beforeend','<p class="problem">'+esc(d.health)+'</p>');
    return;
  }
  const f=d.signals,styles=[...new Set(d.results.filter(s=>s.stage==='A').map(s=>s.config[0]))];
  if(!styles.includes(cycleStyle))cycleStyle=styles[0];
  const rows=d.results.filter(s=>s.config[0]===cycleStyle||['等权','I'].includes(s.stage));
  const names={A:'原始参数',B:'风险预算',C:'大周期',D:'小周期',E:'行业确认',F:'情绪过滤',G:'B ＋ 跟踪退出',H:'F ＋ 跟踪退出',I:'周期切换'};
  const pct=v=>v==null?'—':Number(v).toFixed(2)+'%';
  const num=v=>v==null?'—':Number(v).toLocaleString('zh-CN',{maximumFractionDigits:2});
  const label=s=>s.stage==='等权'?'自选等权':esc(s.stage)+' · '+names[s.stage];
  const delta=(after,before)=>{
    const a=rows.find(s=>s.stage===after),b=rows.find(s=>s.stage===before);
    return '<div><p>'+after+' 对 '+before+' · 收益差</p><strong>'+(a.ret-b.ret).toFixed(2)+' 个百分点</strong>'+
      '<small>回撤变化 '+(a.drawdown-b.drawdown).toFixed(2)+' 个百分点</small></div>';
  };
  const issues=[d.restart,d.health!=='ok'?d.health:'',d.missing.length?'估值沿用前值 · '+d.missing.map(stockLabel).join('、'):''].filter(Boolean);
  const sector=s=>f.sectors[d.mapping[s]];
  const adaptive=rows.find(s=>s.stage==='I');
  const phases=['偏强','过渡','偏弱','未知'].filter(k=>adaptive.phases[k]);
  const phaseRows=phases.map(k=>{
    const phase=adaptive.phases[k];
    return [k,phase.days,pct(phase.ret),pct(phase.dd),
      ...['B','H','等权'].map(id=>pct(rows.find(s=>s.stage===id).phases[k]?.ret))];
  });
  el.innerHTML='<article><div class="line"><h2>市场环境 · '+esc(d.day)+'</h2><small>'+esc(d.source||'同花顺金融数据 API')+'</small></div>'+
    '<div class="statgrid">'+[['大周期',f.long],['小周期',f.short],['市场情绪',f.mood]].map(([k,v])=>'<div><p>'+k+'</p><strong>'+esc(v)+'</strong></div>').join('')+'</div>'+
    '<p>情绪样本 '+esc(f.coverage)+' / 61 日。行业或情绪未知时，依赖该项的实验暂停新增仓位。</p>'+
    (issues.length?'<p class="problem">'+issues.map(esc).join(' · ')+'</p>':'')+
    table(['自选股','行业','排名','20 日相对表现（百分点）','60 日相对表现（百分点）','行业确认'],d.pool.map(s=>{
      const sec=sector(s);
      return [stock(s),esc(sec?.name??'未匹配'),sec?sec.rank+' / '+sec.total:'—',num(sec?.ex20),num(sec?.ex60),!sec?'未知':sec.strong?'通过':'未通过']
    }))+'</article>'+
    '<article><div class="line"><h2>周期切换 · '+(d.source?'期末信号':'下一交易日')+'</h2><small>模拟规则，实际能否建仓还取决于行业、信号和风险预算</small></div>'+
    '<div class="statgrid"><div><p>入场方式</p><strong>'+esc(adaptive.recipe)+'</strong></div><div><p>仓位上限</p><strong>'+pct(adaptive.limit)+'</strong></div><div><p>当前仓位</p><strong>'+pct(adaptive.weight)+'</strong></div></div>'+
    '<p>偏强上行用趋势或相对强势，过渡期用回调，偏弱时默认持币。仅在短周期改善且情绪修复或扩散时，偏弱组可用不超过 10% 的仓位试探。</p></article>'+
    '<article><div class="line"><h2>策略对照 · '+rows[0].days+' 日</h2><select id="cycleStyle" aria-label="选择入场策略">'+
    styles.map(s=>'<option '+(s===cycleStyle?'selected':'')+'>'+esc(s)+'</option>').join('')+'</select></div>'+
    '<p>比较小亏大赚的退出规则。G 与 B 只改变退出方式，H 与 F 在行业和情绪过滤后做相同对照。</p>'+
    '<div class="statgrid">'+delta('G','B')+delta('H','F')+'<div><p>现金基准收益</p><strong>0.00%</strong></div></div>'+
    table(['实验','净收益','双倍成本收益','最大回撤','平均仓位','滞后一日等仓收益','60 日盈利窗口','信号覆盖','账户状态'],rows.map(s=>[label(s),pct(s.ret),pct(s.stressRet),pct(s.drawdown),pct(s.exposure),pct(s.shadow),s.windows?s.positive+' / '+s.windows:'样本不足',pct(s.cover),esc(s.mode)]))+
    '<p>等仓对照按上日收盘仓位，在次日开盘等额配置自选股。窗口不重叠，持平不计为盈利。停牌和未成交可能使仓位偏离。</p></article>'+
    '<article><h2>分周期检验 · I 对比固定入场规则（'+esc(cycleStyle)+'）</h2>'+
    (phaseRows.length?table(['前日大周期','天数','I 切换收益','I 阶段回撤','B 固定收益','H 全过滤收益','自选等权收益'],phaseRows):'<p>等待首个完整交易日。</p>')+
    '<p>按前一交易日大周期归类，将同类交易日的净值涨跌复合计算。阶段回撤仅对应这些交易日，账户整体回撤见上表。</p></article>'+
    '<article><h2>平仓质量 · 金额单位为元</h2>'+
    table(['实验','盈利 / 平仓','胜率','平均赚','平均亏','盈亏比','每笔净期望','去掉最大盈利后','未成交'],rows.map(s=>[label(s),s.wins+' / '+s.trades,pct(s.win),num(s.avgWin),num(s.avgLoss),num(s.payoff),num(s.expectancy),s.trades?num(s.withoutBest):'—',s.missed]))+
    '<p>单笔统计已扣模拟费用，未平仓盈亏计入账户净值。去掉最大盈利后只计算其他已平仓交易之和。</p></article>'+
    '<article><h2>候选观察记录 · 常规及双倍成本均达标</h2>'+(d.archive.length?table(['日期','信号','实验','常规净收益','双倍成本收益','常规回撤','常规盈利窗口'],d.archive.map(x=>[esc(x.day),esc(x.score.config[0]),label(x.score),pct(x.score.ret),pct(x.stress.ret),pct(x.score.drawdown),x.score.positive+' / '+x.score.windows])):'<p>尚无达到观察门槛的方案。至少需要三个完整的 60 日窗口。</p>')+
    '<p>要求最近 180 日数据连续完整，至少 12 笔平仓，剔除最大盈利后仍有净利。模拟候选不会自动进入实盘。</p></article>';
  el.querySelector('#cycleStyle').onchange=e=>{cycleStyle=e.target.value;renderCycles(root,original)};
}

let showExperiments=false,guideChoice='';
const stylesCN={A:'原始规则',B:'限制仓位',C:'看大盘长期走势',D:'兼看短期走势',E:'只选强行业',F:'再看市场情绪',G:'盈利后跟踪止盈',H:'多条件筛选并跟踪止盈',I:'按行情换策略'};
function methodName(key,s){
  const x=s.library?.rows?.find(r=>r.key===key);
  const spec=s.library?.ideas?.[x?.tag]?.spec;
  if(spec)return spec.n+' 日'+spec.family+' · 大盘'+x.phase+' · '+(stylesCN[spec.stage]||spec.stage)+(spec.gate?' · 等待回暖':'');
  return key.replace('风险预算＋跟踪退出','盈利后跟踪止盈').replace('统一风险','限制仓位');
}
function comparisonRows(s){
  return (s.chart?.rows||[]).filter(x=>x.eligible&&!x.activity?.missed&&x.late?.ret!=null).sort((a,b)=>b.late.ret-a.late.ret);
}
function pilotText(p){
  return '试运行 · '+p.label+'。原规则历史后段 '+p.start+' 起，收益 '+percent(p.ret)+'，双倍成本 '+percent(p.stress)+
    '，最大回撤 '+percent(p.dd)+'，平仓 '+p.trades+' 笔，胜率 '+percent(p.win)+'。仅供观察，统一验证仍在进行。';
}
function unifiedView(s,ranking=false){
  const u=s.unified;
  if(!u)return '<article><h2>统一验证 · 等待同日快照</h2><p>周期、外部研究、主力和自选名单对齐后才能开始。旧实验仅供对照。</p></article>';
  const m=u.market,active=s.active?.[0],rows=Object.entries(u.reference||u.rows);
  const report=(title,list)=>'<article><div class="line"><h2>'+title+'</h2><small>'+esc(u.start)+' 起 · '+esc(u.days)+' 个模拟日</small></div>'+list+'</article>';
  if(ranking){
    const sorted=[...u.rank].sort((a,b)=>Number(b.key===active)-Number(a.key===active)||Number(a.why.length>0)-Number(b.why.length>0)||b.score-a.score);
    const stats=sorted.map(x=>[esc(x.source),esc(x.source==='外部'?methodName(x.label,s):x.label),
      esc(x.key===active?'已选用':x.why.join(' / ')||'达标待复核'),x.clean+' / '+x.days,x.trades,
      x.days?percent(x.ret):'—',x.days?percent(x.stress):'—',x.days?percent(x.dd):'—',percent(x.win)]);
    return report('统一验证 · '+u.qualified+' / '+u.trials+' 达标',
      (u.pilot?'<p>'+esc(pilotText(u.pilot))+'</p>':'')+
      '<p>按每组 15 万元独立计算。每 60 日从首日冻结证据开始重放，最近核对 '+esc(u.checked||'待核对')+'。满足条件后只选一条，失效即退出。</p>'+
      '<p>主力综合、周期和外部策略共用市场环境。下方原版实验和历史曲线保留作对照。</p>'+
      '<details id="jointRank"><summary>查看逐条进度与未达标原因</summary>'+
      table(['路径','规则','状态','连续有效 / 模拟日','平仓','净收益','双倍成本','最大回撤','胜率'],stats)+'</details>');
  }
  if(lastError||s.online===false)return report('逐股判断已暂停','<p>等待 NAS 重新连接，暂不展示上次结论。</p>');
  const order={'风险复核':0,'信号冲突，暂停':1,'待账户核验':2};
  rows.sort((a,b)=>(order[a[1].result]??3)-(order[b[1].result]??3));
  return report(u.pilot?'逐股判断 · 试运行观察':'逐股判断 · 只读研究',
    '<p><b>'+esc(m.cycle)+'</b> · '+esc(m.flows)+' · 模拟上限 '+percent(m.limit)+' · '+esc([...m.pressure,...m.reasons].join('，')||'按周期限制仓位')+'</p>'+
    '<p>'+esc(u.day)+' 收盘证据 · '+esc(s.pulse?.data?'分钟行情 '+s.pulse.data.time.slice(11,19):'没有有效分钟行情')+'。下表只看自选，实盘持仓、可用资金与最终行动请看 NAS 每日决策。</p>'+
    table(['股票','判断','行业 / 题材','风险与限制','支持证据'],rows.map(([k,r])=>[
      stock(k),'<b>'+esc(u.pilot&&r.result==='待账户核验'?'仅模拟跟踪':r.result)+'</b>',esc([r.sector,...r.themes].join(' / ')),
      esc([...r.risks,...r.blocks].join('、')||'等待账户复核'),esc(r.support.join('、')||'—')]))+
    '<p>风险优先。其他达标策略有相反信号时暂停新增，日内强势和游资标签都不会单独触发买入。</p>');
}
function renderOverview(el,s){
  const lib=s.library, trials=s.registry||[], rules=lib?.rows||[], chart=s.chart?.rows||[];
  const maxDays=rows=>rows.length?Math.max(...rows.map(x=>x.days||0))+' 日':'待同步';
  const day=s.day, same=!!day&&lib?.day===day, active=s.active?.[2]?.[0];
  const u=s.unified;
  const blocked=!!lastError||s.online===false||!Object.hasOwn(s,'active')||!u;
  const status=blocked?'当前发布状态待核对':!day?'等待自选与交易日对齐':active?
    '已选用 '+methodName(active,s):u.pilot?'试运行 · '+methodName(u.pilot.label,s):'暂无策略入选每日建议';
  const why=blocked?'等待后台统一验证结果，暂时无法确认生产策略。':!day?'暂时无法判断是否有策略获选。':active?
    '还要核对上一交易日、持仓、资金和报价，才可能出现买入候选。':
    u.pilot?pilotText(u.pilot):'没有策略买入候选。每日决策仍可按行情与已核验持仓检查风险。';
  const jump=(page,title)=>'<button class="map-link" data-jump="'+page+'">'+esc(title)+' <span aria-hidden="true">→</span></button>';
  const step=(title,stat,desc,button='')=>'<section><h3>'+esc(title)+'</h3><strong>'+esc(stat)+'</strong><p>'+esc(desc)+'</p>'+button+'</section>';
  const date=t=>t?String(t).slice(0,16).replace('T',' '):'未取得';
  const feedTime=lib?.status?.time;
  const sourceAge=Date.parse(s.time)-Date.parse(s.source);
  const issues=[];
  if(!(sourceAge>=0&&sourceAge<7*86400000))issues.push('自选缓存时间待核验');
  if(!lib?.status?.ok||!(Date.parse(s.time)-Date.parse(feedTime)<35*60000))issues.push('外部研究任务待核验');
  if(lib?.day&&!same)issues.push('外部研究与周期实验日期不同');
  if(s.pulse?.expected&&!s.pulse.data)issues.push('缺少有效分钟行情');
  const jobs={cn:'多因子',gold:'黄金宏观',players:'主力模拟',archive:'归档',unified:'统一验证'};
  for(const code of s.failures||[])issues.push((jobs[code]||code)+'任务异常');
  const notes=rules.filter(x=>x.accepted).length;
  const keys=new Set(rules.map(x=>x.key));
  const shared=chart.filter(r=>keys.has(r.key)).length;
  const p=s.players, live=!blocked&&s.pulse?.data;
  const info=p?.env, model=p?.accounts?.[0]?.[1];
  const card=(to,title,value,body)=>'<button class="map-card" data-jump="'+to+'"><span>'+title+' ↗</span><b>'+esc(value)+'</b><span>'+esc(body)+'</span></button>';
  const expanded=el.querySelector('#mapNotes')?.open;
  el.innerHTML='<article class="labbar map-status"><div><b>A 股 · 生产策略</b><h2>'+esc(status)+'</h2><p>'+esc(why)+'</p></div>'+
    (nasViewer?'<div><strong>只读研究视图</strong><p>券商核验和具体建议仅在 NAS 每日决策页显示。</p></div>':
      data.advice?jump('advice','打开每日决策'):'')+'</article>'+
    (issues.length?'<article class="problem">'+esc(issues.join(' · '))+'</article>':'')+
    '<article class="map-route"><div class="line"><h2>哪些策略可以进入每日建议？</h2>'+jump('shelf','查看策略仓库')+'</div>'+
    '<div class="map-flow"><div class="map-input">'+
      step('路径一 · 周期实验',day?trials.length+' 组模拟':'待同步','从自选股出发，比较不同周期和风控规则，每 60 日尝试调整参数。',jump('experiments','查看实验'))+
      step('路径二 · 外部研究',lib?.day?rules.length+' 个场景':'待同步','从公开资料提取规则，再按行情拆分。'+(lib?.day?'历史验证入库 '+notes+' 个。':''),jump('library','查来源和复盘'))+
      step('路径三 · 主力综合',u?'1 组综合策略':'待同步','结合行业、盈利、主题和资金，再检查价格时机。')+
    '</div><div class="map-next" aria-hidden="true">→</div>'+
    step('统一验证 · 共用市场环境',u?u.qualified+' / '+u.trials+' 达标':'等待对齐','连续有效观察至少 180 日，最长已观察 '+maxDays((u?.rank||[]).map(x=>({days:x.clean})))+'。检查成交、回撤、双倍成本及历史重放。',jump('trades','对照原模拟买卖点'))+
    '<div class="map-next" aria-hidden="true">→</div>'+
    step('生产 · 每日决策',blocked||!day?'待核对':active?'正式 1 条':u.pilot?'试运行 1 条':'已选 0 条','无正式策略时最多试运行一条，单独记录结果。账户、报价与风险检查保持有效，不自动下单。')+
    '</div><p class="map-count">'+(same&&s.chart?'历史图表的 '+chart.length+' 条结果中，'+shared+' 条也在外部研究里。'+comparisonRows(s).length+' 条可参与历史对比。':'等待同一天的历史回测。')+
    '试运行从活跃规则中筛选，需通过收益、双倍成本和回撤检查。正式采用仍需前向验证。</p></article>'+
    unifiedView(s)+'<article class="map-side"><h2>研究依据与独立专题</h2><p>主力和周期提供环境证据，日内研判补充风险检查，黄金单独模拟。</p><div class="map-cards">'+
    card('drivers','主力与周期',info?.cycle||'等待盘后证据',info?'综合模拟上限 '+percent(info.limit)+'，观察 '+(model?.days??0)+' 日。查看基金、宽基和游资线索。':'多因子和综合模拟各自记录，独立于真实账户。')+
    card('pulse','日内研判',blocked?'等待恢复连接':live?live.phase:s.pulse?.expected?'等待有效行情':'当前无盘中判断','按分钟观察自选强弱与风险。盘后游资标签仅供参考。')+
    card('gold','黄金专题',s.gold?.day?'截至 '+s.gold.day:'等待黄金行情','黄金 ETF 独立模拟，每组 40 万元，比较价格规则与宏观条件。')+
    '</div></article>'+
    '<article class="map-detail"><details id="mapNotes" '+(expanded?'open':'')+'><summary>数据来源、更新时间和评选规则</summary>'+
    '<p>同花顺沪深自选缓存 '+esc(date(s.source))+' · 外部研究任务检查 '+esc(date(feedTime))+' · 已归档 '+esc(s.archive?.count??'—')+' 天资料。档案包括补采历史，前向验证只算上线后实际观察的交易日。</p>'+
    '<p>每 15 分钟检查研究任务，每周更新外部资料。交易日收盘后再模拟，未到下一次开盘就没有次日成交。页面每 10 秒读取快照。</p>'+
    '<p>三条路径统一每 60 日复核。要求两档成本下均有至少 12 笔平仓、最大回撤不超过 12%、剔除最好一笔仍有净利，并通过活跃度及对照收益等检查。外部研究还要求两档胜率均至少 55%。</p>'+
    '<p>已获选策略失效即退出。比较各自在常规和双倍成本下较低的“净收益减最大回撤”。旧版模拟和黄金账户均不参与。模拟金额不可相加，也不代表真实资产。</p>'+
    '</details></article>';
  el.querySelectorAll('[data-jump]').forEach(b=>b.onclick=()=>{
    const to=b.dataset.jump;
    if(to==='shelf'||to==='experiments'){showExperiments=to==='experiments';shelfGroup=showExperiments?1:0}
    if(to==='trades')plotState.trades={rule:comparisonRows(s)[0]?.key||chart[0]?.key};
    go(to==='experiments'?'shelf':to);
  });
}
function shelfGuide(s,items){
  const chart=s.chart, all=chart?.rows||[],chosen=items.find(x=>x.status==='生产');
  const pool=comparisonRows(s);
  const profit=pool.filter(x=>x.late.ret>0).length;
  let html='<article class="guide-head"><div><h2>历史策略对照</h2><p>'+
    (chosen?'当前获选策略为 '+esc(methodName(chosen.name,s))+'。':'')+
    '历史排名仅供比较。以下结果未使用新采集的主力模拟数据。</p></div><button id="showTests">查看全部实验 →</button></article>';
  if(!pool.length)return html+'<article>'+empty('chart',all.length?'暂时没有适合对比的策略':'等待自选股历史回测','可以从「查看全部实验」了解每条策略的进度。')+'</article>';
  const row=pool.find(x=>x.key===guideChoice)||pool[0],y=row.late,w=chart.window;
  const amount=v=>Math.round(v).toLocaleString('zh-CN');
  const color=v=>v>0?'guide-gain':v<0?'guide-loss':'';
  const percent=v=>v==null?'待统计':(v>0?'+':'')+Number(v).toFixed(2)+'%';
  const largest=Math.max(1,...pool.map(x=>Math.abs(x.late.ret)));
  const list=pool.map((x,i)=>{
    const v=x.late.ret,len=Math.abs(v)/largest*50;
    const [name,...desc]=methodName(x.key,s).split(' · ');
    return '<button class="guide-pick" data-choice="'+i+'" aria-pressed="'+(row===x)+'"><div>'+esc(name)+'<span>'+esc(desc.join(' · '))+
      '</span></div><strong class="'+color(v)+'">'+percent(v)+'</strong><i aria-hidden="true"><svg width="100%" height="5" class="'+color(v)+'" viewBox="0 0 100 5" preserveAspectRatio="none"><rect x="'+(v<0?50-len:50)+'" width="'+len+'" height="5" fill="currentColor"/></svg></i></button>';
  }).join('');
  const item=items.find(x=>x.traceKey===row.key),live=item?.days>0;
  const idea=s.library?.rows?.find(x=>x.key===row.key);
  const spec=s.library?.ideas?.[idea?.tag]?.spec;
  const family=spec?.family||item?.name||row.key.split(' · ')[0];
  const n=spec?.n||item?.config?.[1],stop=spec?.stop||item?.config?.[3];
  const buys={'相对强势':'挑近期上涨、涨幅比上证指数高出 1 个百分点以上的股票','趋势跟随':'挑站上近期均价、涨幅超过 1% 的股票','回调买入':'等股价回落到近期均价下方，再看是否开始反弹','突破':'选收盘价突破近期最高收盘价的股票','均线':'等股价从均价下方升到上方','强势':'选涨幅超过 1%、同时跑赢上证指数 2 个百分点以上的股票','低波':'选近期上涨且波动较小的股票','反转':'等前期下跌的股票出现反弹'};
  const rule=buys[family];
  const follow=(spec?.stage||item?.code)==='G';
  const outcomes=row.fills.filter(f=>f[0]>=w.split&&f[5]!=null).map(f=>f[5]/100);
  const wins=outcomes.filter(v=>v>0),losses=outcomes.filter(v=>v<0);
  const average=vs=>amount(Math.abs(vs.reduce((x,y)=>x+y,0))/vs.length);
  const breakdown=wins.length&&losses.length?'赚钱的 '+wins.length+' 笔平均赚 '+average(wins)+' 元，亏钱的 '+losses.length+' 笔平均亏 '+average(losses)+' 元。':'';
  const issues=[];
  if(y.ret<=0)issues.push('扣除费用后没有盈利');
  if(y.win!=null&&y.win<55)issues.push('胜率低于当前 55% 的筛选线');
  if(y.withoutBest!=null&&y.withoutBest<=0)issues.push('去掉最赚钱的一笔后，已卖出的交易合计没有盈利');
  if(y.drawdown>12)issues.push('最大回撤超过 12%');
  if(row.stress<=0)issues.push('交易成本翻倍时没有盈利');
  if(y.ret<=y.shadow)issues.push('收益未超过同仓位等权组合');
  const status=item?.status==='生产'?'已用于每日建议':!row.passed?'历史检验未通过':'历史检验已通过，仍需跟踪';
  const win=y.trades?y.wins+' 笔赚钱，共 '+y.trades+' 笔':'还没有卖出记录';
  const result=y.ret===0?'约持平':(y.ret>0?'赚':'亏')+'约 '+amount(Math.abs(y.ret)*1500)+' 元';
  return html+'<article class="guide-wrap"><div><h2>哪些方法赚了钱？</h2><p>'+esc(w.split)+' 至 '+esc(w.end)+
    '<br>回测 '+all.length+' 条，'+all.filter(x=>x.activity?.missed).length+' 条曾连续半年没交易。'+pool.length+' 条进入对比，其中 '+profit+' 条盈利。</p><div class="guide-list">'+list+
    '</div><p>点选策略看它怎么买卖。红色为赚，绿色为亏。</p></div>'+
    '<div class="guide-focus" tabindex="-1"><small>历史模拟 · 每条策略独立投入 15 万元</small><h2>'+esc(methodName(row.key,s))+'</h2>'+
    '<p>'+(rule?esc((n?'看最近 '+n+' 个交易日，':'')+rule)+'。':'')+
    (stop?'起初按约 '+esc(stop)+'% 设置止损。':'')+(follow?'盈利达到条件后，随股价上涨提高卖出保护价。':'达到持有期限、走势转弱或触发风控时准备卖出。')+
    '收盘判断，下一交易日尝试成交。</p>'+
    '<div class="guide-metrics"><div>组合净收益<strong class="'+color(y.ret)+'">'+percent(y.ret)+'</strong>'+result+
    '</div><div>最大回撤<strong>'+Math.abs(y.drawdown).toFixed(2)+'%</strong>从高点到低点</div><div>卖出胜率<strong>'+(y.win==null?'—':Number(y.win).toFixed(1)+'%')+'</strong>'+win+'</div></div>'+
    '<h3>收益和胜率怎么看？</h3><p>'+breakdown+'胜率只看赚钱的次数，组合收益还要算每笔赚亏的金额和没卖出的股票。</p>'+
    '<div class="why"><b>'+status+'</b><br>'+(!row.passed?(issues.length?issues.join('，')+'。':'还需核对前段收益、样本量和风险限制。'):'')+
    '上线后模拟 · '+(live?item.days+' 个交易日，收益 '+percent(item.ret)+'，已卖出 '+item.trades+' 笔。':'等待首个完整交易日。')+'</div>'+
    '<button class="primary" data-plot="'+esc(row.key)+'">查看买卖点 →</button>'+
    '<details><summary>查看验证条件和计算口径</summary><p>用现在的自选股回看过去，结果可能偏乐观。上方展示后段独立验证的结果，已计手续费和滑点，金额按收益率估算。费用和滑点翻倍后的收益为 '+percent(row.stress)+
    '。前一段收益为 '+percent(row.early?.ret)+'。</p><p>每个滚动半年需有成交，极端下跌可豁免。还要在不同阶段和成本下检查胜率、回撤和盈利稳定性。上线后继续逐日模拟，达标后才可用于建议。</p></details></div></article>';
}
let shelfGroup=0,shelfOrder='default';
function renderShelf(el,s){
  const research=s.library?.rows||[],active=s.active?.[2]?.[0];
  const stages={A:'原始参数',B:'统一风险',C:'大周期',D:'小周期',E:'行业确认',F:'情绪过滤',G:'跟踪退出',H:'全条件跟踪',I:'周期切换'};
  const items=s.registry.map(x=>({...x,name:x.config[0],desc:x.tag+' · '+stages[x.code]+
    (x.code==='I'?'':' · '+x.config[1]+' 日 / 止损 '+x.config[3]+'%')}));
  for(const r of research)items.push({...r.live,name:r.key,accepted:r.accepted,external:true,
    desc:'研究 · '+s.library.ideas[r.tag].spec.family+' · '+r.phase,dd:r.live.drawdown,
    status:r.key===active?'生产':r.status,stress:r.stress,hist:r.results.late1});
  function plotKey(x){
    return x.external?x.name:x.tag==='基础'?x.name+' · '+(x.code==='G'?'风险预算＋跟踪退出':stages[x.code]):'';
  }
  for(const x of items){
    x.traceKey=plotKey(x);
    const trace=s.chart?.rows.find(r=>r.key===plotKey(x));
    if(trace)x.hist=trace.late;
    if(trace?.activity?.missed&&x.status!=='生产')x.status='半年无成交';
  }
  if(!showExperiments){
    const expanded=el.querySelector('#jointRank')?.open;
    el.innerHTML=unifiedView(s,true)+capitalView(s,false)+shelfGuide(s,items);
    if(expanded&&$('jointRank'))$('jointRank').open=true;
    el.querySelector('[data-evidence]')?.addEventListener('click',()=>go('drivers'));
    el.querySelector('[data-joint]')?.addEventListener('click',()=>{plotState.trades={rule:jointName};go('trades')});
    $('showTests').onclick=()=>{showExperiments=true;renderShelf(el,s)};
    const pool=comparisonRows(s);
    el.querySelectorAll('[data-choice]').forEach(b=>b.onclick=()=>{
      guideChoice=pool[Number(b.dataset.choice)].key;
      const scroll=b.parentElement.scrollLeft;
      renderShelf(el,s);
      el.querySelector('.guide-list').scrollLeft=scroll;
      el.querySelector('.guide-focus').focus({preventScroll:true});
    });
    const plot=el.querySelector('[data-plot]');
    if(plot)plot.onclick=()=>{plotState.trades={rule:plot.dataset.plot};go('trades')};
    return;
  }
  const live=items.filter(x=>x.status!=='半年无成交');
  const groups=[live,live.filter(x=>!x.external),live.filter(x=>x.external),
    live.filter(x=>x.accepted),live.filter(x=>x.status==='生产'),items.filter(x=>x.status==='半年无成交')];
  const selected=s.unified?.rank.find(x=>x.key===s.active?.[0]);
  if(selected)groups[4]=[{...selected,name:selected.label,status:'生产',desc:'统一验证 · '+selected.source}];
  const pct=x=>x==null?'—':Number(x).toFixed(2)+'%';
  const visible=[...groups[shelfGroup]];
  if(shelfOrder!=='default')visible.sort((a,b)=>shelfOrder==='dd'?a.dd-b.dd:(b[shelfOrder]??-Infinity)-(a[shelfOrder]??-Infinity));
  const metric=(label,value)=>'<div><p>'+label+'</p><strong>'+value+'</strong></div>';
  const winner=groups[4][0];
  function plotLink(x){
    const key=plotKey(x);
    return s.chart?.rows.some(r=>r.key===key)?'<br><button class="labkey" data-plot="'+esc(key)+'">查看买卖点 →</button>':'';
  }
  el.innerHTML='<article class="labbar guide-head"><div><h2>每日建议 · '+esc(winner?methodName(winner.name,s):'暂无达标策略')+'</h2><p>本页按上线后的模拟表现统计，历史回测另列。</p></div><button id="backGuide">← 返回策略对比</button></article><article>'+
    '<p>'+esc(winner?.desc||'通过历史检验后，仍需用新行情逐日检验。横线表示暂无可用结果。')+'</p><div class="statgrid">'+
    metric('基础与演进',s.registry.length)+metric('外部研究实验',research.length)+metric('通过历史验证',groups[3].length)+'</div></article>'+
    '<article><div class="line"><h2>策略明细</h2><select aria-label="排序" id="shelfSort">'+
    Object.entries({default:'默认顺序',ret:'模拟收益从高到低',win:'胜率从高到低',dd:'回撤从低到高',trades:'平仓数从多到少'}).map(([v,t])=>
      '<option value="'+v+'" '+(v===shelfOrder?'selected':'')+'>'+t+'</option>').join('')+'</select></div>'+
    '<div class="labnav">'+['跟踪中','内部实验','外部研究','通过历史检验','已采用','曾半年无成交'].map((g,i)=>
    '<button data-group="'+i+'" aria-pressed="'+(shelfGroup===i)+'">'+g+' '+groups[i].length+'</button>').join('')+'</div>'+
    (visible.length?table(['策略 / 规则','状态','已模拟天数','卖出笔数','卖出胜率','上线后收益','费用翻倍后','最大回撤','历史验证收益'],
      visible.map(x=>['<b>'+esc(x.external?methodName(x.name,s):x.name+' · '+(stylesCN[x.code]||x.code))+'</b><br><small>'+esc(x.desc)+'</small>'+plotLink(x),
      esc(x.status==='前向模拟'?(x.days?'上线模拟中':'等待首个交易日'):x.status==='半年无成交'?'曾半年无成交':x.status),x.days,x.days?x.trades:'—',
      ...[x.win,x.ret,x.stress,x.dd].map(v=>x.days?pct(v):'—'),pct(x.hist?.ret)])):
      empty('grid',shelfGroup===4?'暂无达标策略':'此分组暂无记录',s.day?'等待后续验证。':'等待自选名单与模拟记录同步。'))+
    '<p>双倍成本按两倍手续费和滑点重算。历史后段收益仅用于研究筛选，实际模拟从策略建立日开始。</p>'+
    '<p>自选缓存时间 '+esc(s.source?.replace('T',' ').slice(0,16)||'未知')+' · 研究复盘截至 '+esc(s.library?.day||'等待同步')+'</p></article>';
  el.querySelectorAll('[data-group]').forEach(b=>b.onclick=()=>{shelfGroup=Number(b.dataset.group);renderShelf(el,s)});
  $('backGuide').onclick=()=>{showExperiments=false;renderShelf(el,s)};
  $('shelfSort').onchange=e=>{shelfOrder=e.target.value;renderShelf(el,s)};
  el.querySelectorAll('[data-plot]').forEach(b=>b.onclick=()=>{plotState.trades={rule:b.dataset.plot};go('trades')});
}
let labPhase='',labTab=0,labChoice='';
function renderLibrary(el,d){
  if(!d){el.innerHTML=empty('chart','等待研究任务首次回报','策略仓库可查看已有模拟记录。');return}
  const ts=x=>esc((x||'—').replace('T',' ').slice(0,16));
  const pct=x=>x==null?'—':Number(x).toFixed(2)+'%';
  const rows=d.rows||[],feeds=Object.entries(d.feeds||{}),notes=d.recent||[];
  const fresh=Date.parse(data.strategies.time)-Date.parse(d.status.time)<35*60000;
  const done=feeds.filter(([,x])=>x.ok).length;
  const state=d.demo?'离线演示':!fresh?'检查超时':!d.status.ok?'任务异常':!d.day?'等待自选同步':done<feeds.length?'部分来源待重试':'运行正常';
  const chip=(v,k)=>'<div><p>'+k+'</p><strong>'+esc(v)+'</strong></div>';
  const link=(url,title)=>/^https:\/\//.test(url)?'<a href="'+esc(url)+'" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">'+esc(title)+' ↗</a>':esc(title);
  const next=new Date((Math.floor(Date.parse(d.status.time)/900000)+1)*900000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit'});
  const series=notes.slice().reverse(),scale=Math.max(1,...series.map(n=>Math.abs(n.pnl)));
  const bars=series.map(n=>{
    const h=Math.round(40*Math.abs(n.pnl)/scale);
    return '<svg viewBox="0 0 16 84" preserveAspectRatio="none"><title>'+esc(n.day)+' · '+esc(n.pnl)+' 元</title><rect width="16" height="'+Math.max(1,h)+'" y="'+(n.pnl>=0?41-h:42)+'" fill="'+(n.pnl>=0?'#e37b61':'#15977b')+'"/></svg>';
  }).join('');
  let html='<article class="labbar"><div class="line"><h2>'+state+'</h2><span>'+done+' / '+feeds.length+' 个来源可用</span></div>'+
    '<p>'+(d.demo?'合成行情 · 仅演示页面与模拟流程 · 不代表 NAS 实际状态或收益':'最近检查 '+ts(d.status.time)+' · 预计下次检查 '+esc(next)+' · 行情截至 '+esc(d.day||'等待中'))+'</p>'+
    (d.status.error?'<p class="problem">'+esc(d.status.error)+' · 等待重试</p>':'')+
    '<div class="statgrid">'+chip(d.domestic||0,'A 股研究条目')+chip(rows.length,'场景实验')+chip(rows.filter(r=>r.accepted).length,'历史验证入库')+'</div></article>'+
    '<article><div class="line"><h2>从公开研究中提取的策略</h2><small>本组候选 · '+esc(d.model?.id[2][0]||'暂无')+'</small></div>'+
    '<div class="labnav">'+['场景验证','每日复盘','研究来源'].map((t,i)=>'<button data-tab="'+i+'" aria-pressed="'+(labTab===i)+'">'+t+'</button>').join('')+'</div>';
  if(labTab===0){
    const filtered=rows.filter(x=>!labPhase||x.phase===labPhase).sort((a,b)=>Number(a.status==='半年无成交')-Number(b.status==='半年无成交'));
    html+='<div class="line"><select id="labPhase" aria-label="按行情筛选">'+['','偏强','过渡','偏弱'].map(x=>'<option value="'+x+'" '+(x===labPhase?'selected':'')+'>'+(x||'全部周期')+'</option>').join('')+'</select><small>最近回测 '+ts(d.backtest)+'</small></div>'+
      (filtered.length?table(['策略 · 查看详情','状态','卖出胜率','卖出笔数','验证期收益','费用翻倍后','最大回撤'],filtered.map(x=>{
        const y=x.results.late1;
        return ['<button class="labkey" data-rule="'+esc(x.key)+'">'+esc(methodName(x.key,data.strategies))+'</button>',esc(x.status),pct(y.win),y.trades,pct(y.ret),pct(x.results.late2.ret),pct(y.drawdown)];
      })):'<p>等待可验证的研究线索。</p>');
    const row=filtered.find(x=>x.key===labChoice)||filtered[0];
    if(row){
      const p=d.ideas[row.tag],spec=p.spec;
      html+='<div class="labdetail"><h3>'+esc(methodName(row.key,data.strategies))+'</h3><p>'+esc(spec.family)+' · '+spec.n+' 日 · 初始止损 '+spec.stop+'% · '+(spec.stage==='G'?'延长盈利持仓':'常规退出')+(spec.gate?' · 需短周期改善':'')+'</p>'+
        '<p>'+(p.domestic?'A 股研究':'早期研究')+' · '+link(p.url,p.title)+(p.parent?' · 源自 '+esc(p.parent):'')+'</p>'+
        '<p>验证段 '+esc(row.window.split)+' 至 '+esc(row.window.end)+' · 剔除最大盈利后 '+esc(row.results.late1.withoutBest)+' 元</p></div>';
    }
    html+='<p>前段与后段独立起算，每组 15 万元。仅按入场日归类，胜率取已平仓交易。资金曲线未平仓部分按收盘价估值。</p>';
  }else if(labTab===1){
    html+='<p>复盘只统计纳入观察后的模拟交易，未平仓浮动计入当日盈亏。</p>'+
      (notes.length?'<div class="labbars">'+bars+'</div><p>最近 '+notes.length+' 日已模拟组合的合计盈亏，红涨绿跌。各组独立记账，不代表单个账户收益。</p>'+table(['日期','实验数','操作记录','状态变更','各组合计盈亏（元）'],notes.map(n=>[esc(n.day),n.count,n.events,n.changes,n.pnl])):'<p>等待首个完整交易日。</p>')+
      notes.flatMap(n=>(n.revisions||[]).map(v=>'<p>'+esc(n.day)+' · '+v.map(esc).join(' → ')+'</p>')).slice(0,10).join('')+
      table(['策略','观察天数','本日盈亏（元）','胜率','平仓','累计收益','回撤'],rows.map(x=>[esc(methodName(x.key,data.strategies)),x.live.days,...(x.live.days?[x.delta,pct(x.live.win),x.live.trades,pct(x.live.ret),pct(x.live.drawdown)]:['—','—','—','—','—'])]));
  }else{
    html+=table(['公开来源','最近检查','条目','状态'],feeds.map(([k,v])=>[esc(k),ts(v.time),v.count,esc(v.ok?(v.count?'正常':'本期暂无条目'):v.error||'等待重试')]))+
      '<p>每周检索 A 股、沪深及中国股票市场研究，仅保留相关标题或摘要。参数由本地模板生成。历史资料共 '+(d.total||0)+' 条。</p>'+
      (d.papers||[]).map(v=>'<section class="labpaper"><small>'+esc(v.source)+' · '+esc(v.seen)+' · '+esc(v.tag||'尚未匹配规则')+'</small><div>'+link(v.url,v.title)+'</div></section>').join('');
  }
  el.innerHTML=html+'</article>';
  el.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{labTab=Number(b.dataset.tab);renderLibrary(el,d)});
  el.querySelectorAll('[data-rule]').forEach(b=>b.onclick=()=>{labChoice=b.dataset.rule;renderLibrary(el,d);el.querySelector('.labdetail')?.scrollIntoView({block:'nearest'})});
  const sel=el.querySelector('#labPhase');
  if(sel)sel.onchange=()=>{labPhase=sel.value;renderLibrary(el,d)};
}
const percent=v=>v==null?'—':Number(v).toFixed(2)+'%';
function macroView(m){
  if(!m)return '<article>等待宏观数据与黄金日线对齐。</article>';
  const labels={real:'10 年实际利率',short:'2 年美债',long:'10 年美债',fed:'联邦基金目标上限',usd:'广义美元',cny:'美元兑人民币',vix:'VIX'};
  return '<article class="labbar"><div class="line"><h2>黄金宏观环境 · '+esc(m.day)+'</h2><strong>'+esc(m.current.signal)+'</strong></div>'+
    '<p>实际利率和短债是核心条件。顺风允许开仓，逆风触发退出，数据不足暂停新开仓。2 年美债仅近似反映利率预期，不提供加息概率。</p>'+
    table(['指标','观测日','数值','近 20 次观测变化'],Object.entries(labels).map(([k,v])=>{
      const a=m.current.values[k],rate=['real','short','long','fed'].includes(k);
      return [v,esc(a?.date||'暂无'),a?(rate?percent(a.value):esc(a.value)):'—',a?esc(a.delta)+(rate?' 个百分点':k==='vix'?' 点':'%'):'—'];
    }))+'<p>美国财政部收益率至少滞后一天，美联储汇率与美元指数滞后十天，其余至少两天。10 年名义利率和 VIX 仅供观察。央行购金未接入。</p></article>'+
    '<article><h2>宏观条件有没有改善表现？</h2><p>后段从 '+esc(m.split)+' 开始，前后段核心数据覆盖 '+percent(m.earlyCoverage)+' / '+percent(m.coverage)+'。前向已观察 '+esc(m.days)+' 日。</p>'+
    table(['规则','原收益','新收益','原回撤','新回撤','新规则双倍成本','前向原 / 新','历史检验'],m.rows.map(x=>[
      esc(x.key),percent(x.old),percent(x.ret),percent(x.oldDD),percent(x.dd),percent(x.stress),m.days?percent(x.control)+' / '+percent(x.live):'待观察',x.passed?'达标':'未达标'
    ]))+'<p>在下方策略列表选择带「宏观」的版本查看成交。历史数据可能修订，前向独立冻结。</p></article>';
}

const jointName='综合模拟 · 周期、行业与资金';
function shortAlerts(p,live){
  if(!p)return '';
  const rows=Object.entries(p.data.alerts).filter(([,a])=>a.level).sort((a,b)=>b[1].level-a[1].level);
  const intraday=live?.day>p.day && (Date.parse(live.day)-Date.parse(p.day))<=4*86400000;
  const flows=book=>esc(Object.entries(book).map(([label,v])=>label+' '+(v>0?'+':'')+(v/10000).toFixed(1)).join(' / ')||'—');
  return '<article><h2>游资预警 · '+esc(p.day)+' 盘后</h2>'+
    (rows.length?table(['股票','风险提示','单日净额（万元）','三日净额（万元）','量比¹','前期单日记录'],rows.map(([s,a])=>{
      const current=intraday&&live.rows.find(r=>r.code===s);
      const risk=current&&(current.move<=-1.5||current.pct<=-3);
      return [stock(s),(risk?'<b>盘中急跌，注意短线反转风险</b><br>':'')+esc(a.text),
        flows(a.flow),flows(a.multi),esc(a.volume??'—'),esc(Object.entries(a.previous).map(([n,[t,v]])=>t+' '+n+(v>0?' 净买':' 净卖')).join(' / ')||'—')];
    })):'<p>'+(p.data.hotDays.includes(p.day)?'近期可用榜单中未匹配到方向明确的自选股记录。':'当日游资榜未取得，无法判断。')+'</p>')+
    '<p>近四个交易日取得 '+p.data.hotDays.length+' 日榜单。¹ 当日成交量相对前五日均量。同花顺游资标签仅为线索，单日与三日不相加。盘中只跟踪近期上榜股的价格异动，无法确认交易人。仅提示风险。</p></article>';
}
function capitalView(s,full){
  const p=s.players;
  if(!p)return '<article><h2>综合模拟 · 等待同步</h2><p>需取得同日、同一自选池的盘后证据。历史回测不包含本模型。</p></article>';
  const {env:e,data:d,rows}=p,[base,test]=p.accounts[0];
  const hot=Object.keys(rows).filter(k=>d.alerts[k].level).sort((a,b)=>d.alerts[b].level-d.alerts[a].level);
  const labels={short:'美国两年期国债收益率',usd:'美元指数',cny:'美元兑人民币'};
  const metrics=Object.entries(e.values).map(([k,v])=>labels[k]+' '+v.date+' 较20期前 '+(v.delta>0?'+':'')+v.delta+(k==='short'?' 个百分点':'%'));
  const planned=Object.entries(rows).filter(([,r])=>r.action!=='观察').map(([k,r])=>stockLabel(k)+' '+r.action);
  let html='<article class="labbar"><div class="line"><h2>综合模拟 · '+esc(p.day)+'</h2><strong>仓位上限 '+percent(e.limit)+'</strong></div>'+
    '<p>大周期 / 短周期 / 情绪　<b>'+esc(e.cycle)+'</b>　'+esc(e.flows)+' · '+esc(e.reasons.join('，')||'按周期控制仓位')+'</p>'+
    '<p>'+esc(planned.join(' / ')||'本次没有模拟持仓或待成交计划')+' · '+esc(p.start)+' 起单独模拟 15 万元，未用于生产。</p>'+
    '<p>游资预警 · '+esc(hot.map(k=>stockLabel(k)+' '+d.alerts[k].text).join(' / ')||(d.hotDays.includes(p.day)?'可用榜单暂无匹配':'本日榜单缺失'))+'</p>'+
    (full?'<p>'+esc(metrics.join(' / ')||'未取得同日宏观观察')+'</p><p>'+esc(e.hypothesis)+'。外部压力与宽基缩份同时出现时，暂停开仓并按模拟规则退出。</p>'+
      '<p>快照时间 '+esc(p.at.slice(0,16).replace('T',' '))+' · '+esc(Object.keys(d.errors).length?'缺失查询 '+Object.keys(d.errors).join(' / '):'公开数据按实际可见范围使用')+'</p>':
      '<button class="primary" data-evidence>逐股看资金与理由</button> <button data-joint>综合买卖点</button>')+'</article>';
  if(!full)return html;
  const list=Object.entries(rows);
  const fund=v=>v.code+' · '+percent(v.weight)+(v.shares!=null?' / '+Number(v.shares).toLocaleString('zh-CN')+' 股':'')+(v.delta!=null?' / '+(v.delta>0?'+':'')+v.delta+' 个百分点':' / 缺可比期');
  html+='<article><h2>为什么买、卖或等待</h2>'+
    table(['股票','模拟计划','行业 / 当天题材','资金假设','支持证据','开仓限制或退出依据','五日涨幅'],list.map(([k,r])=>[
      stock(k),esc(r.action),esc([r.sector,...r.themes].join(' / ')),esc(r.scenario),esc(r.support.join('、')||'—'),esc(r.why.join('、')||'—'),percent(r.move)]))+
    '<p>先检查市场、情绪和行业，再看盈利及资金。确认条件为机构单日净买、样本增权多于降权，或关联宽基扩份与题材共振。权重变动至少 0.2 个百分点才计入。最终要求五日涨幅在 0 至 15% 之间。止损、组合风控可独立触发卖出。</p></article>'+
    shortAlerts(p,null)+'<article><h2>自选股的筹码线索</h2><p>样本基金 '+esc(d.period||'报告期未知')+' 对比 '+esc(d.previous||'未知')+'。权重变化也受价格和基金规模影响。只列可见持仓，缺失不能当作清仓。</p>'+
    table(['股票','样本基金 · 权重 / 披露数量 / 变化','机构席位单日净额（万元）','宽基穿透 · 占该 ETF 净值'],list.map(([k,r])=>[
      stock(k),d.funds[k].map(v=>esc(fund(v))).join('<br>')||'—',r.org==null?'—':(r.org/10000).toFixed(1),
      [...d.etfs.filter(v=>v.latest?.[k]).map(v=>esc(v.name+' '+d.period+' · '+v.latest[k].weight+'%')),
       ...r.links.map(v=>esc(v.name+' '+v.period+' · '+v.weight+'% · '+v.owners.map(([n,w])=>n+' '+w+'%').join(' / ')))].join('<br>')||'—']))+
    '<p>仅最新样本期可见的成分参与宽基信号。持有人穿透值用同报告期的股票权重乘以持有人占比，只展示历史间接敞口，不能视为占个股流通盘的比例。</p></article>'+
    '<article><h2>宽基份额和持有人模拟</h2><p>'+esc(d.fromDay)+' 至 '+esc(d.until)+' · 截至前一交易日，四只中至少三只同向变化 0.2% 才标记一致。份额变化不能识别买家。</p>'+
    table(['跟踪指数','五日份额变化','持有人报告期','披露持有（万份）','不动 / 按比例变动¹（万份）'],d.etfs.map(v=>[
      esc(v.name+' '+v.code),percent(v.change),esc(v.period||'未取得'),v.groups.map(a=>esc(a.group+' '+a.units+' · '+a.rate+'%')).join('<br>')||'无匹配',
      v.groups.map(a=>esc(a.group+' 0 / '+(a.delta??'—'))).join('<br>')||'—']))+
    '<p>¹ 假设披露数量不变，或将这五日份额增速施加到披露数量上。两者均为情景假设。汇金、证金与险资可能长期配置或再平衡，不能据此确认当天护盘或撤资。</p></article>'+
    '<article><h2>模拟效果 · 次日开盘尝试成交</h2>'+table(['组合','交易日','净收益','双倍成本','最大回撤','平仓'],[base,test].map((a,i)=>[
      i?'综合模拟':'相对强势对照',a.days,percent(a.ret),percent(p.accounts[1][i].ret),percent(a.drawdown),a.trades]))+
    '<h3>资金方向能否提前判断涨跌</h3>'+(Object.keys(p.scores).length?table(['假设','方向符合 / 样本','平均涨跌'],Object.entries(p.scores).map(([k,v])=>[esc(k),v.correct+' / '+v.n,percent(v.total/v.n)])):'<p>等待首批五日观察完成。</p>')+
    '<p>从次日开盘到第五个交易日收盘，同股样本不重叠。减配假设看跌，其余有方向的假设看涨。只检验方向，不计费用，也不能验证真实动机。</p></article><h2>原多因子对照</h2>';
  return html;
}
function renderDrivers(el,s){
  const d=s.drivers,a=s.archive;
  let html=capitalView(s,true)+(s.failures?.length?'<article class="problem">任务异常 · '+esc(s.failures.join(' / '))+'</article>':'')+
    (a?'<article><h2>每日档案 · '+esc(a.count)+' 天</h2><p>'+esc(a.first)+' 至 '+esc(a.last)+' · NAS 的 ledger/research-days 按日期归档。补采日线和首次观察分开保存。</p></article>':'');
  if(!d){el.innerHTML=html+empty('chart','等待盘后观察','自选名单及日期必须和本次采集一致。');return}
  const x=d.context,t=x.style,[old,r]=d.accounts[0],h=d.historical;
  html+='<article class="labbar"><div class="line"><h2>'+esc([x.long,x.short,x.mood].join(' · '))+'</h2><strong>模拟上限 '+percent(x.limit)+'</strong></div>'+
    '<p>交易日 '+esc(d.day)+' · 采集于 '+esc(d.at.slice(0,16).replace('T',' '))+' · '+(t?esc(t.style)+'风格 · 沪深 300 近 20 日 '+percent(t.large)+' · 中证 1000 '+percent(t.small)+' · 成交额 5 日 / 20 日均值 '+esc(t.ratio):'宽基数据缺失')+'</p>'+
    '<p>异动主题 · '+esc(x.hot.map(([k,n])=>k+' '+n+' 家').join(' / ')||'暂无当日共振证据')+'</p>'+
    '<p>政策快讯 · '+esc(x.policy.join(' / ')||'本次未匹配')+'</p>'+
    (Object.keys(x.errors).length?'<p>部分查询失败 · '+esc(Object.keys(x.errors).join(' / '))+'</p>':'')+'</article>'+
    '<article><h2>自选股证据与模拟决策</h2><p>共同持有仅统计 '+esc(x.period||'可用报告期')+' 的 '+esc(x.sample)+' 只样本基金。龙虎榜只显示当日单日机构专用席位，缺失记为横线。险资、汇金等仅列明确提及的公告。</p>'+
    table(['股票','模拟计划','行业排名','条件 / 风险','异动题材','财报期','营收同比','利润同比','市盈率','共同持有','机构净买（万元）','相关公告'],Object.entries(x.rows).map(([k,v])=>[
      stock(k),esc(r.pending[k]||v.exit||(x.order.includes(k)?'候选':'观察')),esc(v.sector.name?v.sector.name+' '+v.sector.rank+'/'+v.sector.total:'—'),
      esc(v.reasons.join(' · ')||'条件不足'),esc(v.themes.join(' / ')||'—'),esc(v.report||'—'),percent(v.revenue),percent(v.profit),esc(v.pe??'—'),esc(v.hits??'—'),
      v.org==null?'—':(v.org/10000).toFixed(1),esc(v.actors.join(' / ')||'—')
    ]))+'<p>行业或题材、机构样本等提供筛选依据，盈利与营收同步增长才考虑新开仓。公告风险、行业转弱、盈利恶化、止损等可触发退出。政策快讯只作观察。</p></article>'+
    '<article><h2>前向对照 · '+esc(d.start)+' 起独立模拟</h2>'+
    table(['账户','天数','净收益','双倍成本收益','最大回撤','平仓','胜率','去掉最佳交易（元）','覆盖率'],[old,r].map((v,i)=>[
      i?'多因子':'相对强势',v.days,percent(v.ret),percent(d.accounts[1][i].ret),percent(v.drawdown),v.trades,percent(v.win),esc(v.withoutBest),percent(v.cover)
    ]))+'</article>';
  if(h)html+='<article><h2>历史对照 · 宽基与成交额</h2><p>后段自 '+esc(h.split)+' 起。两指数同时下跌或成交额均值比低于 0.8 时退出。未使用今天的财报、基金或主题回填历史。</p>'+
    table(['区间 / 成本','原收益','过滤后','原回撤','过滤后','平仓笔数','覆盖率','状态'],Object.entries(h.results).map(([k,[b,v]])=>[
      (k.startsWith('early')?'前段':'后段')+(k.endsWith('2')?'双倍':'常规'),percent(b.ret),percent(v.ret),percent(b.dd),percent(v.dd),v.trades,percent(v.cover),esc(v.mode)
    ]))+'</article>';
  el.innerHTML=html;
}

const plotState={gold:{},trades:{}};
function plotPage(el,s,isGold){
  let d=isGold?s.gold:s.chart;
  const opt=plotState[isGold?'gold':'trades'];
  const joint=isGold?null:s.players;
  if(joint){
    const y=joint.accounts[0][1];
    const row={key:jointName,late:y,activity:y.activity,fills:joint.fills};
    d={...d,rows:[row,...(d?.rows||[])],prices:d?.prices||joint.prices,window:d?.window||{}};
  }
  if(!d?.rows?.length){
    el.innerHTML=empty('chart',d?.error?'日线更新失败，等待重试':'等待真实日线同步','没有完整的行情时不计算收益。');return;
  }
  const pct=n=>n==null?'—':Number(n).toFixed(2)+'%';
  const fmt=n=>(n/(isGold?1000:100)).toFixed(isGold?3:2);
  if(isGold&&s.macro?.day===d.day){
    const extra=s.macro.rows.map(x=>({key:x.key+' · 宏观',activity:x.activity,late:x,early:x.early,stress:x.stress,passed:x.passed}));
    d={...d,rows:[...d.rows,...extra]};
  }
  const inactive=x=>!!(x.activity?.missed||x.activity?.liveMissed);
  const current=d.rows.filter(x=>!inactive(x)),archived=d.rows.filter(inactive);
  const buckets={'正常跟踪':current,'半年无成交':archived};
  const selected=d.rows.find(x=>x.key===opt.rule);
  const bucket=selected?(inactive(selected)?'半年无成交':'正常跟踪'):
    buckets[opt.bucket]?.length?opt.bucket:current.length?'正常跟踪':'半年无成交';
  const w=isGold?d:d.window,r=selected||buckets[bucket][0],a=r.activity;
  const forward=joint&&r.key===jointName;
  const later=forward||opt.segment!=='前段'||isGold;
  const all=forward?r.fills:isGold?r.late.fills.map(([day,why,px,n,net])=>[day,d.symbol,why,n,px,net==null?null:Math.round(net*100)]):
    r.fills.filter(x=>(x[0]>=w.split)===later);
  const codes=isGold?[d.symbol]:Object.keys(d.prices);
  const most=all.at(-1)?.[1]||codes[0];
  const sym=codes.includes(opt.symbol)?opt.symbol:most;
  let prices=forward?joint.prices[sym]:isGold?d.prices:d.prices[sym].filter(([day])=>day>=w.start&&(day>=w.split)===later);
  const days={'近 60 日':60,'近 120 日':120,'近 250 日':250}[opt.range];
  if(days)prices=prices.slice(-days);
  const fills=all.filter(x=>x[1]===sym&&x[0]>=prices[0]?.[0]);
  const select=(k,label,values,selected)=>'<label>'+label+'<select data-param="'+k+'">'+values.map(v=>
    '<option value="'+esc(v)+'" '+(v===selected?'selected':'')+'>'+esc(k==='symbol'?stockLabel(v):k==='rule'&&!isGold?methodName(v,s):v)+'</option>').join('')+'</select></label>';
  const stat=(a,b)=>'<div><p>'+a+'</p><strong>'+esc(b)+'</strong></div>';
  const y=later?r.late:r.early;
  let html=(d.error?'<article class="problem">数据更新失败，保留上次成功结果。</article>':'')+
    '<article class="labbar"><div class="line"><h2>'+esc(isGold?r.key:methodName(r.key,s))+'</h2><span>'+esc(inactive(r)?'半年无成交 · 已隔离':forward?'前向观察':r.status||(r.passed?'回测达标 · 待前向验证':'研究候选 · 未达标'))+'</span></div>'+
    (forward?'<p>'+esc(joint.day+' · '+joint.env.cycle+' · '+joint.env.flows+' · '+joint.rows[sym].sector+' · '+joint.rows[sym].action)+'</p><p>'+esc([...joint.rows[sym].support,...joint.rows[sym].why,...joint.env.reasons].join(' / '))+'</p>':isGold?'':'<p>这是历史对照，未使用新采集的主力持仓与游资数据。</p>')+
    (a?'<p>滚动半年 · 检查 '+a.windows+' 个窗口 · 下跌豁免 '+a.exempt+' 个 · 未达标 '+a.missed+' 个'+(a.gap?' · 最近空窗 '+esc(a.gap.join(' 至 ')):'')+(a.liveMissed?' · 前向未达标 '+a.liveMissed+' 个':'')+'</p>':'')+
    '<p>按组合计算，每个滚动六个月至少买入或卖出一次。'+(isGold?'黄金 ETF':'上证指数')+'同期跌幅至少 20% 且期间从低点反弹不超过 10% 时豁免。实际模拟成交才计数。</p>'+
    '<p>正常跟踪 '+current.length+' 条 · 曾半年无成交 '+archived.length+' 条'+(!isGold&&all.length?' · 本段最近成交 '+esc(stockLabel(all.at(-1)[1]))+' '+esc(all.at(-1)[0])+' '+esc(all.at(-1)[2]):'')+'</p>'+
    (r.status?'<p>后段最后成交 '+esc(r.last||'无')+' · 已连续 '+esc(r.idle)+' 个交易日无成交</p>':'')+
    '<p>'+(forward?'前向模拟 · 15 万元':isGold?'后段模拟 · 持有基准 '+pct(d.base.ret):'自选组合'+(later?'后段':'前段')+' · 每组 15 万元')+' · 平仓 '+y.trades+' 笔 · 胜率 '+pct(y.win)+'</p>'+
    '<div class="statgrid">'+stat('组合净收益',pct(y.ret))+stat('最大回撤',pct(isGold?y.dd:y.drawdown))+
    stat(isGold?(y.nav==null?'双倍成本收益':'后段期末资产（元）'):'本股区间成交',isGold?(y.nav==null?pct(r.stress):y.nav.toLocaleString('zh-CN')):fills.length+' 笔')+'</div></article>'+
    '<article><div class="plotform">'+(archived.length?select('bucket','活跃度',Object.keys(buckets).filter(k=>buckets[k].length),bucket):'')+
    select('rule','策略',buckets[bucket].map(x=>x.key),r.key)+
    (isGold?'':select('symbol','自选股',codes,sym)+(forward?'':select('segment','回测分段',['后段','前段'],later?'后段':'前段')))+
    select('range','图表区间',['全部','近 250 日','近 120 日','近 60 日'],opt.range||'全部')+'</div>'+
    '<div class="line"><h2>'+esc(stockLabel(sym))+(forward?' · 逐日记录收盘价':isGold?' · ETF 收盘价':' · 前复权收盘价')+'</h2><small>红色买入 / 绿色卖出 · 点击标记查看成交</small></div>';
  if(prices.length){
    const vs=prices.map(b=>b[1]).concat(fills.map(x=>x[4])),lo=Math.min(...vs),hi=Math.max(...vs);
    const X=i=>68+792*i/Math.max(1,prices.length-1),Y=v=>233-194*(v-lo)/Math.max(1,hi-lo);
    const idx=new Map(prices.map(([day],i)=>[day,i]));
    let svg='<svg class="priceplot" viewBox="0 0 900 307" aria-label="历史价格与模拟买卖点">';
    for(let j=0;j<(prices.length===1?1:5);j++){
      const v=lo+(hi-lo)*j/4,i=Math.round(j*(prices.length-1)/4);
      svg+='<path d="M68 '+Y(v)+'H860" stroke="#dfeae7"/><text x="4" y="'+(Y(v)+4)+'">'+fmt(v)+'</text>'+
        '<text text-anchor="middle" x="'+X(i)+'" y="292">'+esc(prices[i][0])+'</text>';
    }
    svg+='<polyline fill="none" stroke="'+(isGold?'#bc852a':'#246589')+'" stroke-width="2" points="'+prices.map((v,i)=>X(i).toFixed(1)+','+Y(v[1]).toFixed(1)).join(' ')+'"/>';
    if(prices.length===1)svg+='<circle cx="68" cy="'+Y(prices[0][1])+'" r="4" fill="#246589"/>';
    fills.forEach(([day,,why,n,px],i)=>{
      const buy=why==='买入',color=buy?'#cf493c':'#078267',offset=buy?20:-20;
      svg+='<g data-hit="'+i+'" tabindex="0" role="button" transform="translate('+X(idx.get(day))+' '+Y(px)+')"><title>'+esc(day+' '+why+' '+fmt(px)+' × '+n)+'</title>'+
        '<path stroke="'+color+'" d="M0 0V'+offset+'"/><circle r="4" fill="'+color+'"/><circle cy="'+offset+'" r="11" fill="'+color+'"/>'+
        '<text y="'+(offset+4)+'" text-anchor="middle" fill="white">'+(buy?'买':'卖')+'</text></g>';
    });
    html+='<div class="scroll">'+svg+'<path id="cursor" stroke="#687a81" stroke-dasharray="4 3" pointer-events="none"/></svg></div><div id="pointRead" class="labdetail"></div>';
  }else html+='<p>此分段无该标的行情。</p>';
  const desc=x=>x[2]==='买入'||isGold?x[2]:'卖出 · '+x[2];
  html+='<p>图表区间只筛选下方成交。上方指标按整段组合计算。收盘后生成信号，下一可成交日按开盘模拟，成交价可能偏离收盘线。</p>'+
    (fills.length?table(['成交日','操作','成交价','数量','平仓净盈亏（元）'],fills.map((x,i)=>[
      '<button class="labkey" data-hit="'+i+'">'+esc(x[0])+'</button>',esc(desc(x)),fmt(x[4]),x[3],money(x[5])]).reverse()):
      '<p>本区间没有模拟成交。可切换标的或策略。</p>')+'</article>';
  if(forward)html+='<article><h2>成交依据</h2><p>'+esc(joint.start)+' 开始按日冻结，最多显示最近 500 个收盘价和组合最近 300 笔成交。历史缺少当时的资金证据，不补画买卖点。点击成交查看发出计划时的依据。</p></article>';
  else if(isGold)html+='<article><h2>黄金策略对照 · 40 万元独立起算</h2><p>后段 '+esc(w.split)+' 至 '+esc(w.day)+' · 前向观察起点 '+esc(d.forward)+' · 同花顺 '+d.count+' 条日线</p>'+
    table(['策略 / 天数','前段','后段','双倍成本','后段回撤','前向天数','前向资产（元）','模拟持有份额'],s.gold.rows.map(a=>[
      esc(a.key),pct(a.early),pct(a.late.ret),pct(a.stress),pct(a.late.dd),a.live.days,a.live.nav,a.live.units]))+
    '<p>前后段分别起算，后段与同期买入持有对照。每次单边成本假设万分之五，100 份一手。策略收盘回撤达到 7% 触发退出。每 60 个观察日尝试为正收益规则增加相邻参数。只做模拟。</p></article>';
  else html+='<article><h2>历史验证口径</h2><p>同花顺 · '+codes.length+' 只自选股 · '+esc(w.start)+' 起，'+esc(w.split)+' 起独立验证，截止 '+esc(w.end)+'。本地同步 '+esc(d.time.slice(0,16).replace("T"," "))+'。</p>'+
    '<p>按当前自选股回看，存在选股偏差。只显示有历史数据支持的策略。优先列回测达标、后段至少平仓 6 笔的策略，再按正常与双倍成本中较低收益减回撤排序。历史排序不代表生产采用。</p></article>';
  el.innerHTML=(isGold?macroView(s.macro):'')+html;
  el.querySelectorAll('[data-param]').forEach(a=>a.onchange=()=>{
    const k=a.dataset.param;
    if(k==='bucket')delete opt.rule;
    if(['bucket','rule','segment'].includes(k))delete opt.symbol;
    opt[k]=a.value;
    plotPage(el,s,isGold);
  });
  const svg=el.querySelector('.priceplot');
  if(!svg)return;
  const show=i=>{
    const [day,v]=prices[i],x=fills.find(f=>f[0]===day);
    $('cursor').setAttribute('d','M'+(68+792*i/Math.max(1,prices.length-1))+' 12V265');
    $('pointRead').textContent=day+' · 收盘 '+fmt(v)+(x?' · '+desc(x)+' '+fmt(x[4])+' × '+x[3]+(x[5]==null?'':' · 净盈亏 '+money(x[5])+' 元'):'');
    if(forward&&x)$('pointRead').textContent+=' · 信号日依据 '+x[6];
  };
  svg.onpointermove=e=>{
    if(e.target.closest('[data-hit]'))return;
    const b=svg.getBoundingClientRect(),t=((e.clientX-b.left)/b.width*900-68)/792;
    show(Math.round(Math.max(0,Math.min(1,t))*(prices.length-1)));
  };
  el.querySelectorAll('[data-hit]').forEach(a=>{
    const point=()=>show(prices.findIndex(x=>x[0]===fills[Number(a.dataset.hit)][0]));
    a.onfocus=a.onpointerenter=point;
    a.onclick=()=>{point();if(a.tagName==='BUTTON')svg.scrollIntoView({block:'center'})};
    if(a.tagName==='g')a.onkeydown=e=>{if(e.key==='Enter')point()};
  });
  show(prices.length-1);
}
function preopenView(s){
  const p=s.pulse?.preopen,u=s.unified;
  if(!p||!u||s.online===false||lastError||p.day!==u.day)return '';
  const priority=['风险优先','信号冲突','候选待确认','市场防御','观察'];
  const rows=[...p.rows].sort((a,b)=>priority.indexOf(a.status)-priority.indexOf(b.status));
  const count=label=>rows.filter(r=>r.status===label).length;
  const target=p.target||'下一交易日 · 日期待日历确认';
  const heading=p.confirmed?'盘前建议':'盘前建议 · 预览';
  const m=u.market;
  const card=r=>{
    const x=u.rows[r.code],l=r.levels,alert=s.players?.day===p.day&&s.players.data.alerts[r.code];
    const mark=l?'前收 '+l.close.toFixed(2)+(l.high?' · 前高 '+l.high.toFixed(2)+' · 前低 '+l.low.toFixed(2):''):'当日价格区间缺失';
    const evidence=(r.evidence||[x.sector,...x.themes,...x.support]).filter(Boolean).join(' · ');
    return '<section class="map-card"><div class="line"><div>'+stock(r.code)+'</div><strong class="'+
      (r.status==='风险优先'?'problem':'')+'">'+esc(r.status)+'</strong></div>'+
      '<small>'+esc(evidence)+'</small><p>空仓　'+esc(r.buy)+'<br>已有仓位　'+esc(r.hold)+'</p>'+
      '<p>开盘看　'+esc(r.watch)+'</p><small>'+esc(mark)+'</small>'+
      (r.intent?'<p>策略信号　'+esc(r.intent)+'</p>':'')+
      (r.reasons.length?'<p>依据　'+esc(r.reasons.join('、'))+'</p>':'')+
      (alert?.level?'<p class="problem">游资线索　'+esc(alert.text)+'</p>':'')+'</section>';
  };
  return '<article id="preopen"><div class="line"><h2>'+heading+'</h2><b>'+esc(target)+'</b></div>'+
    '<p>'+esc(p.day)+' 收盘依据 · '+esc(p.cycle||m.cycle)+' · '+esc(p.flows||m.flows)+(p.at?' · '+esc(p.at.slice(11,16))+' 已留档':'')+'</p>'+
    '<p><b>'+esc(p.strategy?(p.mode==='试运行'?'试运行 · 仅供观察 · ':'获选策略 · ')+methodName(p.strategy,s):'暂无获选策略，仅看风险和观察条件')+'</b></p>'+
    '<p>自选 '+rows.length+' 只 · 风险优先 '+count('风险优先')+' 只 · 候选待确认 '+count('候选待确认')+' 只</p>'+
    '<p>价格为前复权日线参考。09:30 后切换到日内研判。普跌、个股转弱或相对前收偏离达到 3% 时暂停新增，先核对实时行情和账户。</p>'+
    '<div class="map-cards">'+rows.map(card).join('')+'</div></article>';
}
let reviewDate='';
function reviewView(history){
  const reports=history?.reports||[];
  const heading='<article id="postclose"><div class="line"><h2>盘后复盘</h2>';
  const warning=history?.ok===false?'<p class="problem">最近归档失败，等待重试。</p>':'';
  if(!reports.length)return heading+'</div>'+warning+'<p>等待收盘日线。08:45 起尝试留存计划，15:30 后对照行情。</p></article>';
  const r=reports.find(x=>x.day===reviewDate)||reports[0];
  const picker='<select id="reviewDate" aria-label="复盘日期">'+reports.map(x=>'<option '+(x===r?'selected':'')+'>'+esc(x.day)+'</option>').join('')+'</select>';
  const matched=r.rows.filter(x=>x.label);
  const tracked=matched.filter(x=>x.label==='候选'),risks=matched.filter(x=>x.label==='风险');
  const text=r.planAt?r.planAt.slice(11,16)+' 留档 · '+r.mode+' · '+(r.strategy||'无获选策略')+' · '+r.cycle:
    '当日无可配对的盘前记录。仅展示行情，不计入策略评估。';
  const groups=history.groups||[];
  return heading+picker+'</div>'+warning+'<p>'+esc(text)+'</p><p>分钟研判已留存 '+(r.minutes??0)+' 条 · 缺少 '+(r.gaps??'—')+' 分钟</p><p>上证指数 '+percent(r.index)+' · 候选收高于开 '+
    tracked.filter(x=>x.outcome==='收高于开').length+' / '+tracked.length+' · 风险股触及跌幅 3% '+
    risks.filter(x=>x.outcome==='触及跌幅 3%').length+' / '+risks.length+'</p>'+
    table(['股票','盘前判断','盘后对照','开盘涨跌','收盘涨跌','开盘至收盘','日内最低涨跌','相对指数（百分点）'],r.rows.map(x=>[
      stock(x.code,r.names?.[x.code]),esc(x.status),esc(x.outcome)+(x.confirmedAt?'<br>盘中 '+esc(x.confirmedAt):''),percent(x.gap),percent(x.move),percent(x.intraday),percent(x.low),x.excess?.toFixed(2)??'—']))+
    (r.planAt?'<details><summary>查看当时的操作和关注点</summary>'+table(['股票','空仓','已有仓位','开盘关注','原因'],r.rows.filter(x=>x.watch).map(x=>[
      stock(x.code,r.names?.[x.code]),esc(x.buy),esc(x.hold),esc(x.watch),esc(x.reasons.join('、'))]))+'</details>':'')+
    '<p>开盘、收盘和最低涨跌均相对前收。开盘至收盘仅衡量当日方向，不代表成交收益。</p>'+
    '<h3>策略演进样本 · 累计</h3>'+(groups.length?table(['模式','策略','市场环境','检验项目','交易日','符合 / 样本','均值'],groups.map(g=>[
      esc(g.mode),esc(g.strategy||'仅观察'),esc(g.cycle),g.kind==='候选'?'收高于开':'最低跌幅达 3%',g.days,g.hits+' / '+g.count,percent(g.mean)]))+
    '<p>候选统计开盘至收盘涨跌，风险组统计最低价相对前收涨跌。按股票和日期各记一次。</p>':
    '<p>等待有完整行情的候选或风险样本。普通观察、行情缺失不计入。</p>')+'</article>';
}
function renderPulse(el,d){
  if(lastError||data.strategies.online===false){el.innerHTML=empty('bell','暂停日内提示','等待 NAS 重新连接。');return}
  const v=lastError?null:d?.data,pct=n=>n==null?'—':n+'%';
  let html='';
  if(v){
    const lead=v.rows.find(r=>r.group==='强势');
    const rule=v.strategy?esc(v.mode+' · '+methodName(v.strategy,data.strategies)+' · '+v.signalDay+' 收盘信号'):'尚无有效生产策略，仅观察强弱和风险';
    html='<article class="labbar"><div class="line"><h2>'+esc(v.phase)+' · '+esc(v.band)+'</h2><small>行情 '+time(v.stamp/1000)+'</small></div>'+
      '<p>'+rule+' · 分钟确认 '+v.rows.filter(r=>r.confirmed).length+' 只</p>'+
      '<p>'+esc(v.phase==='普跌'?'防守优先，暂停新增仓位。':lead?'强势观察首位 '+stockLabel(lead.code)+' · '+lead.buy:'暂无有量价确认的强势股。')+'</p>'+
      '<div class="statgrid"><div><p>上涨 / 下跌</p><strong>'+v.up+' / '+v.down+'</strong></div><div><p>上证指数</p><strong>'+pct(v.indices["000001.SH"].toFixed(2))+'</strong></div>'+
      '<div><p>深证成指</p><strong>'+pct(v.indices["399001.SZ"].toFixed(2))+'</strong></div></div></article>'+
      '<article><h2>自选股 · 相对强度排序</h2><p>全市场有效报价 '+v.total+' 只。强势组优先，同组按相对指数表现、开盘后涨幅、短线变化和距日高排序。</p>'+
      table(['股票','现价','涨跌','前次变化','状态','策略信号','分钟复核','已有仓位'],v.rows.map(r=>[
        stock(r.code),r.px,pct(r.pct),r.active?pct(r.move):'—',esc(r.group),esc(r.intent||'无'),esc(r.buy),esc(r.hold)]))+
      (v.missing.length?'<p>无有效报价，暂无判断 · '+esc(v.missing.map(stockLabel).join('、'))+'</p>':'')+'</article>'+
      '<article><h2>相似交易日表现</h2>'+table(['股票','样本日','收涨 / 收跌','此后涨 / 跌','此后上涨下界','次开均值','次开最差'],
      v.rows.map(({code,stat:a})=>[stock(code),a.n,pct(a.red)+' / '+pct(a.green),pct(a.up)+' / '+pct(a.down),pct(a.lb),pct(a.edge),pct(a.worst)]))+
      '<p>收涨、收跌相对昨收，此后涨跌相对信号价。平盘单独保留在分母。次开按下一分钟观察价至次日开盘估算，已扣 '+d.cost+'% 往返成本，实际成交受涨跌停等限制。</p></article>';
  }else html='<article>'+empty('chart',lastError?'等待重连':d?.expected?'等待有效分钟行情':'非连续交易时段','不显示过期买卖建议。交易日 09:30 开始采样，午休暂停。')+'</article>';
  html=shortAlerts(data.strategies.players,v)+html+'<article><h2>盘中记录 · '+esc(d?.last?.slice(0,10)||'尚未开始')+'</h2>'+
    (d?.series.length?table(['时刻','市场','上涨','下跌','强势首位'],d.series.map(r=>r.map((x,i)=>i===4&&x?stock(x):esc(x??'—')))):'<p>首个交易日采样后显示关键时点。</p>')+
    '<p>已结算 '+(d?.review.count||0)+' 组历史观察。每只股票按市场状态、时段和强弱分组，同组每日只记首次。至少 '+(d?.minimum||30)+' 个已结算交易日才展示频率。样本不足时仅作观察。</p>'+
    '<p>涨或跌达到有效股票的 65% 视为普涨或普跌，其余为分化。买入候选要求领先且量价确认，95% Wilson 上涨频率下界高于 50%，次开净均值超过 0.2%，总盈利大于总亏损的 1.5 倍，并通过尾部风险检查。</p>'+
    '<p>持仓提示仅针对已有可卖份额。普通 A 股当天新买不能当天卖出。所有提示用于模拟研究，不会自动交易。</p></article>';
  const review=reviewView(d?.postclose),plan=preopenView(data.strategies);
  const after=data.strategies.time.slice(11,16)>='15:00'&&d?.postclose?.reports?.[0]?.day===data.strategies.time.slice(0,10);
  el.innerHTML=v?html+review:after?review+plan+html:plan+review+html;
  if($('reviewDate'))$('reviewDate').onchange=e=>{reviewDate=e.target.value;renderPulse(el,d)};
}
function renderAdvice(el,d){
  if(!d){el.innerHTML=empty('chart','等待自选来源','请等待下一轮检查');return}
  const r=d.report,s=d.signal,m=s.model;
  const score=m?esc(m.id[1]+' · '+m.id[2][0])+' · 净收益 '+esc(m.ret)+'% · 双倍成本 '+esc(m.stress)+'% · 回撤 '+esc(m.dd)+'%':s.pilot?esc(pilotText(s.pilot)):'暂无通过验证的策略';
  const grid=(name,value)=>'<div><p>'+name+'</p><strong>'+esc(value)+'</strong></div>';
  const rows=report=>table(['证券','范围','价格','日涨跌','风险原因','操作参考','统一判断依据'],report.rows.map(x=>[
    stock(x.symbol,x.name),
    [x.watched?'自选':'',x.held?(report.verified?'持仓':'持仓待核'):''].filter(Boolean).join(' · '),
    esc(x.price??'—'),x.change==null?'—':esc(x.change)+'%',esc(x.risks.join('、')||'—'),esc(x.action),
    esc(x.evidence?.join(' · ')||'—')]));
  el.innerHTML='<article><div class="line"><h2>监控范围</h2><small>仅交易时段更新报价</small></div><div class="statgrid">'+
    grid('同花顺自选股票',r.rows.filter(x=>x.watched).length)+grid(r.verified?'已核验持仓':'待核验持仓',r.rows.filter(x=>x.held).length)+grid('合并去重',r.rows.length)+'</div>'+
    '<p>客户端自选缓存 '+esc(r.source.time||'未读取')+' · 持仓记录 '+esc(r.asof||'暂无')+' · '+esc(d.health||'等待交易时段')+'</p></article>'+
    '<article><h2>策略版本 · '+esc(s.day||'等待首个交易日')+'</h2><p>'+score+'</p>'+
    '<p>第 '+esc(s.generation??0)+' 代 · '+esc(s.trials??0)+' 组模拟 · 已观察 '+esc(s.days??0)+' 日。每 60 日复核，至少需要 180 日有效观察。</p></article>'+
    '<article><h2>风险与操作参考</h2><p class="problem">'+esc(r.issues.join(' · '))+'</p>'+rows(r)+
    '<p>日跌幅达到 3%、跌破手工风险线或较核验成本下跌至少 7% 时提示复核。风险提示独立于策略筛选。</p></article>'+
    (d.history?'<article><h2>上次记录 · 仅复盘</h2><p>'+esc(d.history.time)+'</p>'+rows(d.history)+'</article>':'');
}

let modelLoad=0;
async function loadModels(){
  const id=++modelLoad,el=$('content');
  el.innerHTML=empty('lock','正在读取模型设置','只读取配置状态。');
  error();
  try{
    const info=await api('model_status');
    if(page==='models'&&id===modelLoad)showModels(info);
  }catch(e){
    if(page==='models'&&id===modelLoad)el.innerHTML='<article><h2>暂时无法读取配置</h2><p>'+esc(e.message)+'</p><p>如果刚更新了版本，请关闭原启动窗口，重新运行 Open-Strategy-Portal.cmd。</p><button id="modelRetry">重试</button></article>';
    if($('modelRetry'))$('modelRetry').onclick=()=>run(loadModels);
  }
}
function showModels(info){
  const f=info.fields,where=info.protected?'Windows 本机':'NAS 用户目录';
  const service=(key,name,code,id)=>'<article><div class="line"><h2>'+name+'</h2><b>'+ (info.configured[key]?'已配置':'未配置')+
    '</b></div><p>'+code+'</p><label>'+name+' API Key<input autocomplete="new-password" type="password" maxlength="1024" name="'+key+
    '" placeholder="'+(info.configured[key]?'留空保留，输入新密钥可替换':'在此输入密钥')+'"></label><p><button type="button" data-probe="'+id+
    '" '+(info.configured[key]?'':'disabled')+'>验证已保存的密钥</button></p></article>';
  $('content').innerHTML='<article class="labbar"><h2>保存位置 · '+where+'</h2><p>'+
    (info.protected?'使用当前 Windows 用户的系统加密，配置只在本机生效。':'密钥存放在 NAS 用户专属权限文件中，未加密。')+
    ' 页面不会回显。验证只向所选官方接口查询模型访问权限，不发送自选或持仓。</p></article>'+
    '<form id="modelForm" autocomplete="off"><div class="pair">'+service('DEEPSEEK_API_KEY','DeepSeek','deepseek-flash','deepseek')+
    service('OPENAI_API_KEY','OpenAI GPT','gpt-5-mini','openai')+'</div><article><h2>解读偏好</h2><div class="pair">'+
    '<label>默认服务<select name="WATCH_AI_PROVIDER"><option value="deepseek">DeepSeek</option><option value="openai">OpenAI GPT</option></select></label>'+
    '<label>每月共用预算（元）<input type="number" name="WATCH_MONTHLY_YUAN" min="0" max="999999" required step="0.01"></label></div>'+
    '<label class="check"><input type="checkbox" name="WATCH_AI">启用模型解读</label><p>自动简报目前'+(info.brief?'已开启，切换服务后也会改用新模型':'未开启')+
    '。调用会向所选服务发送公开行情和资讯，并可能产生费用。预算是估算值，以供应商账单为准。</p>'+
    '<div class="actions"><button class="primary" type="submit">保存配置</button><button type="button" id="modelReload">重新加载</button><small role="status" id="modelResult"></small></div></article></form>';
  const form=$('modelForm'),out=$('modelResult');
  for(const [k,v] of Object.entries(f)){const input=form.elements[k];if(input?.type==='checkbox')input.checked=v;else if(input)input.value=v}
  $('modelReload').onclick=()=>run(loadModels);
  const perform=async task=>{
    const btns=Array.from(form.querySelectorAll('button,input,select')).filter(b=>!b.disabled);
    btns.forEach(b=>b.disabled=true);
    out.textContent='处理中…';error();
    try{await task()}catch(e){out.textContent=e.message}finally{btns.forEach(b=>b.disabled=false)}
  };
  form.querySelectorAll('[data-probe]').forEach(b=>b.onclick=()=>perform(async()=>{
    const r=await api('model_test',{provider:b.dataset.probe});
    out.textContent=r.verified?'已保存的密钥可读取该模型。尚未验证生成额度。':'未验证';
  }));
  form.onsubmit=e=>{
    e.preventDefault();
    const values={};
    for(const t of form.elements)if(t.name){
      if(t.type==='password'&&!t.value.trim())continue;
      values[t.name]=t.type==='checkbox'?t.checked:t.value.trim();
    }
    perform(async()=>{
      const saved=await api('model_save',{revision:info.revision,values});
      for(const field of form.querySelectorAll('[type=password]'))field.value='';
      if(page==='models'&&form.isConnected){showModels(saved);$('modelResult').textContent='配置已保存，实际调用时生效。'}
      if(!nasViewer)showSettings(await api('settings'));
    });
  };
}
function render(){
  const el=$('content'),{status:s,portfolio:p,watch:w,quotes:q}=data;
  if(page==='overview')return renderOverview(el,data.strategies);
  if(page==='research')return renderResearch(el,data.research);
  if(page==='advice')return renderAdvice(el,data.advice);
  if(page==='library')return renderLibrary(el,data.strategies.library);
  if(page==='shelf')return renderShelf(el,data.strategies);
  if(page==='drivers')return renderDrivers(el,data.strategies);
  if(page==='pulse')return renderPulse(el,data.strategies.pulse);
  if(page==='trades'||page==='gold')return plotPage(el,data.strategies,page==='gold');
  if(page==='paper')return renderPaper(el,data.paper);
  if(page==='cycles')return renderCycles(el,data.cycles);
  if(page==='watch'){
    el.innerHTML='<article><div class="line"><h2>监控列表 · '+s.symbols.length+'</h2>'+button('＋ 添加股票','watch','','primary')+'</div>'+
      (s.symbols.length?table(['股票','最近价 / 涨跌幅','风险线','观察价','行情批次','操作'],s.symbols.map(k=>[
        stock(k),money(q[k]?.price)+' / '+(q[k]?.pct==null?'—':Number(q[k].pct).toFixed(2)+'%'),
        money(w[k]?.risk),money(w[k]?.target),time(q[k]?.batch),button('分析','study',k)+' '+button('设置','watch',k)
      ])):empty('chart','还没有监控股票','添加股票代码，或通过持仓管理导入现有持仓。'))+
      '<p>来源 · 同花顺金融数据 API。未采集时显示横线，最近价可能来自上一交易日。</p></article>';
  }
  if(page==='book'){
    el.innerHTML=brokerPanel(data.broker)+historyPanel()+'<article><div class="line"><h2>手工账本概览</h2>'+button('仓位限制','limits')+'</div>'+
      '<div class="statgrid">'+[['组合净值',p.nav],['可用现金',p.version?p.cash:null],['已实现盈亏',p.version?p.realized:null]].map(([k,v])=>'<div><p>'+k+'（元）</p><strong>'+money(v)+'</strong></div>').join('')+'</div>'+
      '<p>'+esc(namedText(p.advice))+'</p><p>最近对账 · '+esc(p.reconciled?.slice(0,16).replace('T',' ')||'未初始化')+'</p><div class="actions">'+
      button(p.version?'更新快照':'录入初始持仓','snapshot','','primary')+
      (p.version?button('记录成交','trade')+button('出入金','cash')+button('确认对账','reconcile'):'')+'</div></article>'+
      '<article><h2>手工账本明细</h2>'+(Object.keys(p.positions).length?table(['股票','股数','成本价','最近价','市值','浮动盈亏','仓位'],Object.entries(p.positions).map(([k,v])=>[
        stock(k),v.shares,esc(v.average_cost_yuan||'—'),money(v.quote?.price),money(v.value),money(v.profit),v.weight_pct==null?'—':v.weight_pct+'%'
      ])):empty('pie','暂无持仓','完整快照支持手动录入或导入 CSV。'))+'</article>';
  }
  if(page==='alerts'){
    const labels={local:'本机记录',pending:'等待发送',sending:'正在发送',unknown:'送达未知',failed:'发送失败',expired:'已过期',accepted:'已受理'};
    const channel=a=>a.channel==='feishu'?'飞书 · ':a.channel==='ding'?'钉钉 · ':'';
    el.innerHTML=data.alerts.map(a=>'<article><div class="line"><h2>'+esc(a.kind)+'</h2><small>'+time(a.ts)+' · '+channel(a)+esc(labels[a.status]||a.status)+'</small></div><div class="report">'+esc(namedText(a.body))+'</div></article>').join('')||'<article>'+empty('bell','暂无预警','行情触发、新闻更新或确认记账后会在此显示。')+'</article>';
  }
  if(page==='study'){
    el.innerHTML='<form id="query"><article><h2>指定股票</h2><div class="actions">'+input('股票代码','symbol',s.symbols[0]||'','text','required list="symbols" placeholder="600519.SH"')+
      '<datalist id="symbols">'+s.symbols.map(k=>'<option value="'+esc(k)+'">'+esc(stockName(k))+'</option>').join('')+'</datalist><label>分析重点<select name="focus"><option>综合</option><option>风险</option><option>趋势</option><option>海外</option></select></label><button class="primary">开始分析</button></div>'+
      '<label class="check"><input name="ai" type="checkbox" '+(cfg.fields.WATCH_AI?'':'disabled')+'>调用已选模型补充解读（可能产生费用）</label><p>开启取数后按需查询今日快照、新闻和公告，不会自动加入自选。</p></article></form><article id="answer" class="report" hidden></article>';
    $('query').onsubmit=e=>{
      e.preventDefault();
      const f=e.target.elements,answer=$('answer'),btn=e.target.querySelector('button');
      answer.hidden=false;answer.textContent='正在整理证据…';btn.disabled=true;
      run(async()=>{const v=await api('analyze',{symbol:f.symbol.value.trim(),focus:f.focus.value,ai:f.ai.checked});answer.textContent=namedText(v.text)})
        .finally(()=>{btn.disabled=false;if(!$('error').hidden)answer.hidden=true});
    };
  }
}

function modal(title,html,submit,fn){
  $('panel').innerHTML='<div class="line"><h2>'+title+'</h2><button class="plain" id="close" aria-label="关闭">✕</button></div><form id="edit">'+html+
    '<p class="problem" id="dialogError" role="alert" hidden></p><div class="actions"><button type="button" id="cancel">取消</button><button class="primary">'+submit+'</button></div></form>';
  $('close').onclick=$('cancel').onclick=()=>$('dialog').close();
  if(!$('dialog').open)$('dialog').showModal();
  $('edit').onsubmit=e=>{
    e.preventDefault();
    const btn=e.target.querySelector('button.primary');
    btn.disabled=true;
    run(()=>fn(Object.fromEntries(new FormData(e.target)))).finally(()=>btn.disabled=false);
  };
}
async function complete(action,req){
  await api(action,req);
  $('dialog').close();
  await refresh();toast('已更新');
}
async function preview(req){
  const v=await api('preview',{...req,ref:crypto.randomUUID()});
  const rows=Object.entries(v.after.positions).map(([k,p])=>[stock(k),p.shares,esc(p.average_cost_yuan||'—')]);
  modal('确认记账','<p>入账前现金 '+money(v.before.cash)+' 元，入账后现金 '+money(v.after.cash)+' 元。</p>'+
     table(['入账后持仓','股数','平均成本'],rows)+'<p>'+esc(v.after.advice)+'</p><p>5 分钟内确认有效，仅更新本地账本。</p>',
     '确认入账',()=>complete('confirm',{token:v.token}));
}
function edit(action,s){
  const w=data.watch[s]||{};
  const symbol=input(stockName(s)||'股票代码','symbol',s,'text','required placeholder="600519.SH" '+(s?'readonly':''));
  if(action==='study'){go('study');$('query').elements.symbol.value=s}
  if(action==='watch'){
    modal(s?'监控设置':'添加股票',symbol+'<div class="pair">'+input('名称','name',w.name)+input('行业','sector',w.sector)+
      number('风险价（元）','risk',w.risk?w.risk/100:'',false)+number('观察价（元）','target',w.target?w.target/100:'',false)+'</div>'+
      input('关联关键词（逗号分隔）','keywords',w.keywords?.join('，'))+
      '<p>风险线首次命中即提醒。观察价留空时尝试用 20 日高点上浮 0.5%。</p>'+
      (data.watch[s]?'<button type="button" class="plain" id="remove">取消自选</button>':''),'保存',v=>{
        for(const k of ['name','sector'])if(!v[k].trim())delete v[k];
        return complete('watch',{...v,symbol:v.symbol.trim(),risk:v.risk||null,target:v.target||null,
          keywords:v.keywords.split(/[,，]/).map(x=>x.trim()).filter(Boolean)});
      });
    if($('remove'))$('remove').onclick=()=>{
      if(confirm('取消自选并清除对应的自定义价位和关键词？仍持有时将继续采集行情。'))run(()=>complete('watch',{symbol:s,remove:true}));
    };
  }
  if(action==='limits'){
    const l=data.portfolio.limits;
    modal('仓位限制','<div class="pair">'+[['单股上限（%）','stock_pct'],['行业上限（%）','sector_pct'],
      ['最低现金比例（%）','cash_pct'],['单次新增上限（元）','max_add']].map(([k,n])=>
        number(k,n,l?l[n]/100:'')).join('')+'</div>','保存',v=>complete('limits',v));
  }
  if(action==='snapshot'){
    modal('录入完整账户快照',number('可用现金（元）','cash')+
      '<label>完整持仓（每行填写代码、股数、成本，用英文逗号分隔）<textarea name="rows" placeholder="600519.SH,100,1800.00"></textarea></label>'+
      '<label>或读取本机 CSV 文件<input type="file" id="csv" accept=".csv,text/csv"></label>'+
      '<p>CSV 表头为 symbol,shares,cost。成本可留空。快照会重置累计已实现盈亏。</p>'+
      '<label class="check"><input type="checkbox" required>已核对全部持仓与现金，空表代表无持仓</label>'+
      (data.portfolio.version?'<label class="check"><input type="checkbox" name="closed">确认快照中缺少的原有股票已清仓</label>':''),
      '预览变化',v=>preview({kind:'snapshot',complete:true,cash:v.cash,allow_closed:!!v.closed,
        ...(v.rows.trim()?{csv:'symbol,shares,cost\n'+v.rows.trim()}:{positions:[]})}));
    $('csv').onchange=()=>run(async()=>{
      const file=$('csv').files[0];
      if(!file)return;
      if(file.size>55000)throw Error('请选择小于 55 KB 的 CSV');
      const rows=(await file.text()).trim().split(/\r?\n/);
      if(rows.shift()!=='symbol,shares,cost'||!rows.length)throw Error('请核对 CSV 表头和内容');
      $('edit').elements.rows.value=rows.join('\n');
    });
  }
  if(action==='trade')modal('记录实际成交',symbol+
    '<div class="pair"><label>方向<select name="kind"><option value="buy">买入</option><option value="sell">卖出</option></select></label>'+
    input('股数','shares','','number','required min="1" step="1"')+number('成交价（元）','price')+number('费用（元）','fee',0)+'</div>'+
    input('唯一成交编号','ref','','text','required maxlength="100"'),'预览变化',v=>preview({...v,shares:Number(v.shares)}));
  if(action==='cash')modal('记录资金变动','<label>方向<select name="kind"><option value="deposit">入金</option><option value="withdraw">出金</option></select></label>'+number('金额（元）','amount'),'预览变化',preview);
  if(action==='reconcile')run(()=>preview({kind:'reconcile',verified:true}));
}
$('content').onclick=e=>{
  if(e.target.closest('#fyRead'))return readBroker();
  const b=e.target.closest('[data-do]');
  if(b)edit(b.dataset.do,b.dataset.s);
};
async function init(){
  setInterval(poll,10000);
  document.addEventListener('visibilitychange',poll);
  if(nasViewer){
    $('connectNas').hidden=false;
    data={};
    document.querySelectorAll('nav button').forEach(b=>b.hidden=b.dataset.page!=='models'&&!tabs.includes(b.dataset.page));
    document.querySelectorAll('nav small').forEach(b=>b.hidden=!b.hasAttribute('data-group-label'));
    $('location').textContent='NAS · 只读访问';
    document.title='投研总览 · NAS';
    return go('overview');
  }
  showSettings(await api('settings'));
  await refresh();
  if(data.strategies?.library||data.strategies?.registry.length)go('overview');
  else if(data.status.symbols.length&&cfg.fields.WATCH_LIVE)go('watch');
  setInterval(()=>{
    if(page!=='models'&&!strategyPage()&&!document.hidden&&!saving&&!$('dialog').open)refresh().catch(e=>error(e.message));
  },30000);
}
run(init);

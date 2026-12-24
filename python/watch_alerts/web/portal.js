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
if(location.hash){
  sessionStorage.setItem('session',token);
  history.replaceState(null,'',location.pathname);
}
$('location').textContent=location.host;
let cfg, data, page='config', saving=false, toastTimer;
const form=$('settings'), inputs=form.elements;
const titles={
  config:['服务配置','管理行情数据、AI 解读与飞书通知。'],
  watch:['自选监控','自选与持仓合并监控，行情仅在连续竞价期间更新。'],
  book:['持仓管理','记录实际成交与资金变化。仅本机记账，不会下单。'],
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
  if(!token)throw Error('请通过 start.py 打开的本机链接进入工作台。');
  let r;
  try{
    r=await fetch('/command',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},
        body:JSON.stringify({...body,action}),signal:AbortSignal.timeout(45000)});
  }catch{throw Error('无法连接本机服务，请检查 start.py 是否仍在运行。')}
  if(r.status===401)throw Error('会话已失效，请使用本次启动时打开的页面。');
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
async function refresh(){
  try{data=await api('dashboard')}catch(e){
    $('online').className='';$('online').textContent='服务未连接';throw e;
  }
  paintStatus();
  if(page!=='study')render();
}
function go(to){
  if(!data)return;
  page=to;error();
  document.querySelectorAll('nav button').forEach(el=>el.classList.toggle('active',el.dataset.page===to));
  $('heading').textContent=$('crumb').textContent=titles[to][0];
  $('lead').textContent=titles[to][1];
  $('config').hidden=$('save').hidden=to!=='config';$('content').hidden=to==='config';
  render();window.scrollTo(0,0);
}
document.querySelector('nav').onclick=e=>{
  const b=e.target.closest('button');if(b)go(b.dataset.page);
};
$('refresh').onclick=()=>run(async()=>{await refresh();toast('运行状态已更新')});
const empty=(name,title,info)=>'<div class="empty">'+icon(name)+'<h3>'+esc(title)+'</h3><p>'+esc(info)+'</p></div>';
const table=(headers,rows)=>'<div class="scroll"><table><thead><tr>'+headers.map(k=>'<th>'+k+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
const button=(text,action,s='',cls='')=>'<button class="'+cls+'" type="button" data-do="'+action+'" data-s="'+esc(s)+'">'+text+'</button>';
const input=(label,name,v='',type='text',attrs='')=>'<label>'+label+'<input type="'+type+'" name="'+name+'" value="'+esc(v)+'" '+attrs+'></label>';
const number=(label,name,v='',required=true)=>input(label,name,v,'number','min="0" step="0.01" '+(required?'required':''));
function stock(s){return '<b>'+esc(data.watch[s]?.name||s)+'</b>'+(data.watch[s]?.name?'<br><small>'+esc(s)+'</small>':'')}
function render(){
  const el=$('content'),{status:s,portfolio:p,watch:w,quotes:q}=data;
  if(page==='watch'){
    el.innerHTML='<article><div class="line"><h2>监控列表 · '+s.symbols.length+'</h2>'+button('＋ 添加股票','watch','','primary')+'</div>'+
      (s.symbols.length?table(['股票','最近价 / 涨跌幅','风险线','观察价','行情批次','操作'],s.symbols.map(k=>[
        stock(k),money(q[k]?.price)+' / '+(q[k]?.pct==null?'—':Number(q[k].pct).toFixed(2)+'%'),
        money(w[k]?.risk),money(w[k]?.target),time(q[k]?.batch),button('分析','study',k)+' '+button('设置','watch',k)
      ])):empty('chart','还没有监控股票','添加股票代码，或通过持仓管理导入现有持仓。'))+
      '<p>来源 · 同花顺金融数据 API。未采集时显示横线，最近价可能来自上一交易日。</p></article>';
  }
  if(page==='book'){
    el.innerHTML='<article><div class="line"><h2>账户概览</h2>'+button('仓位限制','limits')+'</div>'+
      '<div class="statgrid">'+[['组合净值',p.nav],['可用现金',p.version?p.cash:null],['已实现盈亏',p.version?p.realized:null]].map(([k,v])=>'<div><p>'+k+'（元）</p><strong>'+money(v)+'</strong></div>').join('')+'</div>'+
      '<p>'+esc(p.advice)+'</p><p>最近对账 · '+esc(p.reconciled?.slice(0,16).replace('T',' ')||'未初始化')+'</p><div class="actions">'+
      button(p.version?'更新快照':'录入初始持仓','snapshot','','primary')+
      (p.version?button('记录成交','trade')+button('出入金','cash')+button('确认对账','reconcile'):'')+'</div></article>'+
      '<article><h2>持仓明细</h2>'+(Object.keys(p.positions).length?table(['股票','股数','成本价','最近价','市值','浮动盈亏','仓位'],Object.entries(p.positions).map(([k,v])=>[
        stock(k),v.shares,esc(v.average_cost_yuan||'—'),money(v.quote?.price),money(v.value),money(v.profit),v.weight_pct==null?'—':v.weight_pct+'%'
      ])):empty('pie','暂无持仓','完整快照支持手动录入或导入 CSV。'))+'</article>';
  }
  if(page==='alerts'){
    const labels={local:'本机记录',pending:'等待发送',sending:'正在发送',unknown:'送达未知',failed:'发送失败',expired:'已过期',accepted:'已受理'};
    const channel=a=>a.channel==='feishu'?'飞书 · ':a.channel==='ding'?'钉钉 · ':'';
    el.innerHTML=data.alerts.map(a=>'<article><div class="line"><h2>'+esc(a.kind)+'</h2><small>'+time(a.ts)+' · '+channel(a)+esc(labels[a.status]||a.status)+'</small></div><div class="report">'+esc(a.body)+'</div></article>').join('')||'<article>'+empty('bell','暂无预警','行情触发、新闻更新或确认记账后会在此显示。')+'</article>';
  }
  if(page==='study'){
    el.innerHTML='<form id="query"><article><h2>指定股票</h2><div class="actions">'+input('股票代码','symbol',s.symbols[0]||'','text','required list="symbols" placeholder="600519.SH"')+
      '<datalist id="symbols">'+s.symbols.map(k=>'<option value="'+esc(k)+'">'+esc(w[k]?.name)+'</option>').join('')+'</datalist><label>分析重点<select name="focus"><option>综合</option><option>风险</option><option>趋势</option><option>海外</option></select></label><button class="primary">开始分析</button></div>'+
      '<label class="check"><input name="ai" type="checkbox" '+(cfg.fields.WATCH_AI?'':'disabled')+'>调用 DeepSeek 补充解读（可能产生费用）</label><p>开启取数后按需查询今日快照、新闻和公告，不会自动加入自选。</p></article></form><article id="answer" class="report" hidden></article>';
    $('query').onsubmit=e=>{
      e.preventDefault();
      const f=e.target.elements,answer=$('answer'),btn=e.target.querySelector('button');
      answer.hidden=false;answer.textContent='正在整理证据…';btn.disabled=true;
      run(async()=>{const v=await api('analyze',{symbol:f.symbol.value.trim(),focus:f.focus.value,ai:f.ai.checked});answer.textContent=v.text})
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
  const rows=Object.entries(v.after.positions).map(([k,p])=>[esc(k),p.shares,esc(p.average_cost_yuan||'—')]);
  modal('确认记账','<p>入账前现金 '+money(v.before.cash)+' 元，入账后现金 '+money(v.after.cash)+' 元。</p>'+
     table(['入账后持仓','股数','平均成本'],rows)+'<p>'+esc(v.after.advice)+'</p><p>5 分钟内确认有效，仅更新本地账本。</p>',
     '确认入账',()=>complete('confirm',{token:v.token}));
}
function edit(action,s){
  const w=data.watch[s]||{};
  const symbol=input('股票代码','symbol',s,'text','required placeholder="600519.SH" '+(s?'readonly':''));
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
  const b=e.target.closest('[data-do]');
  if(b)edit(b.dataset.do,b.dataset.s);
};
async function init(){
  showSettings(await api('settings'));
  await refresh();
  if(data.status.symbols.length&&cfg.fields.WATCH_LIVE)go('watch');
  setInterval(()=>{
    if(!document.hidden&&!saving&&!$('dialog').open)refresh().catch(e=>error(e.message));
  },30000);
}
run(init);

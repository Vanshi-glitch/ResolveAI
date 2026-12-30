'use strict';
const $=id=>document.getElementById(id);
const format=new Intl.NumberFormat('en-US');
const pct=n=>(100*n).toFixed(1)+'%';
const clock=new Intl.DateTimeFormat('en-US',{dateStyle:'medium',timeStyle:'short',timeZone:'America/New_York'});
let replay, visible=12, requestToken=0;
function node(tag,value='',style=''){
  const x=document.createElement(tag); x.textContent=value;
  if(style)x.className=style;
  return x;
}
async function api(url,config){
  const r=await fetch(url,config);
  const d=await r.json();
  if(!r.ok)throw Error(d.error||'Request failed');
  return d;
}
function showError(error){$('error').textContent=error.message;$('error').hidden=false;}
function subtitle(e){return e.n+' sampled requests, '+pct(e.late_rate)+' late';}
function renderQueue(){
  const state=$('filter').value;
  const rows=state==='all'?replay.queue:replay.queues_by_state[state];
  $('download').href='/api/queue.csv?week='+encodeURIComponent(replay.week)+'&state='+encodeURIComponent(state);
  $('rows').replaceChildren();
  rows.slice(0,visible).forEach(r=>{
    const tr=node('tr');
    const label=node('td'), b=node('button', r.request_type, 'reqBtn');
    b.type='button';b.addEventListener('click',async()=>{
      try { showDetails(r.request_type,await api('/api/explain?id='+r.id)); }
      catch(err){showError(err);}
    });
    label.append(b);tr.append(label,node('td',r.agency),node('td',r.borough));
    const status=node('td');status.append(node('span',r.queue_state,'badge '+r.queue_state));tr.append(status);
    tr.append(node('td',pct(r.risk)),node('td',r.elapsed_hours.toFixed(1)+' h'));
    $('rows').append(tr);
  });
  if(!rows.length){
    const tr=node('tr'), td=node('td','No matching requests in the loaded priority queue.');
    td.colSpan=6;tr.append(td);$('rows').append(tr);
  }
  $('rowcount').textContent='Showing '+Math.min(visible,rows.length)+' of '+rows.length+' loaded (up to 60)';
  $('more').hidden=rows.length<=visible;
}
function render(d){
  const cards=d.cards;
  $('total').textContent=format.format(cards.sampled);
  $('rate').textContent=pct(cards.actual_late_rate);
  $('open').textContent=format.format(cards.open_at_replay);
  $('over').textContent=format.format(cards.overdue_at_replay);
  $('watch').textContent=cards.watch_at_replay+' more flagged for review';
  $('asof').textContent='Replay: '+clock.format(new Date(d.as_of))+' ET';
  $('brief').textContent=d.summary;$('copied').textContent='';
  $('download').href='/api/queue.csv?week='+encodeURIComponent(d.week);
  if(!$('week').options.length)d.weeks.slice().reverse().forEach(w=>{const o=node('option','Week of '+w);o.value=w;$('week').append(o);});
  $('week').value=d.week;
  const i=d.trend.findIndex(x=>x.week===d.week), start=Math.max(0,Math.min(d.trend.length-8,i-4));
  const sample=d.trend.slice(start,start+8);
  $('trend').replaceChildren();
  $('trend').setAttribute('aria-label',sample.map(x=>x.week+': '+subtitle(x)).join('; '));
  sample.forEach(x=>{
    const col=node('div','','col'+(x.week===d.week?' selected':''));
    col.title=x.week+' · '+subtitle(x);
    const bar=node('span','','bar'), box=node('div','','barbox');
    bar.style.setProperty('--h',pct(x.late_rate));box.append(bar);
    col.append(node('b',Math.round(x.late_rate*100)+'%'),box,node('span',x.week.slice(5)));$('trend').append(col);
  });
  $('agencies').replaceChildren(...d.agency.slice(0,4).map(x=>node('span',x.agency+' '+format.format(x.n),'pill')));
  renderQueue();
}
async function refresh(selected=''){
  const token=++requestToken;
  try{
    const d=await api('/api/dashboard'+(selected?'?week='+encodeURIComponent(selected):''));
    if(token!==requestToken)return;
    replay=d;visible=12;$('error').hidden=true;render(d);
  }catch(e){if(token===requestToken)showError(e);}
}
function showDetails(title,data){
  $('detail-title').textContent=title;
  $('detail-score').textContent='Estimated late risk: '+pct(data.risk)+(data.priority?' · '+data.priority:'');
  $('factors').replaceChildren(...data.factors.map(f=>{
    const li=node('li');
    const p=f.log_odds_delta;
    li.append(node('span',f.feature+': '+f.value),node('strong',(p>=0?'+':'')+p.toFixed(2),p>0?'positive':p<0?'negative':''));
    return li;
  }));
  if(data.unknown_categories?.length)$('factors').append(node('li','Unseen input categories were ignored.'));
  if(!$('details').open)$('details').showModal();
}
async function startup(){
  await refresh();
  const [report,opts]=await Promise.all([api('/api/metrics'),api('/api/options')]);
  const a=report.test_metrics.logistic,b=report.test_metrics.prevalence_baseline;
  $('test-count').textContent='Test n = '+format.format(report.cohorts.test.n);
  for(const [key,label] of [['roc_auc','ROC-AUC'],['pr_auc_ap','Average precision'],['f1','F1 score'],['brier','Brier loss']]){
    const tr=node('tr');tr.append(node('td',label),node('td',a[key].toFixed(3)),node('td',b[key].toFixed(3)));$('metrics').append(tr);
  }
  $('data-notes').textContent='Chronological train / validation / test. Watch threshold '+pct(report.validation_f1_threshold)+', selected on validation only. Threshold does not imply a calibrated probability.';
  for(const [k,values] of Object.entries(opts))values.forEach(value=>{const o=node('option',value);o.value=value;$('predict').elements[k].append(o);});
}
$('week').addEventListener('change',()=>refresh($('week').value));
$('filter').addEventListener('change',()=>{visible=12;renderQueue();});
$('more').addEventListener('click',()=>{visible+=12;renderQueue();});
$('close-detail').addEventListener('click',()=>$('details').close());
$('copy').addEventListener('click',async()=>{
  if(!replay)return;
  try{await navigator.clipboard.writeText(replay.summary);$('copied').textContent='Brief copied.';}
  catch{$('copied').textContent='Copy unavailable here. Select and copy the brief.';}
});
$('predict').addEventListener('submit',async e=>{
  e.preventDefault();
  const btn=e.target.querySelector('button[type=submit]');
  btn.disabled=true;
  try{
    const data=Object.fromEntries(new FormData(e.target));
    showDetails('New request score',await api('/api/predict',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}));
  }catch(e){showError(e);}finally{btn.disabled=false;}
});
startup().catch(showError);

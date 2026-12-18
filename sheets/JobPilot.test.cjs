const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const src = fs.readFileSync(path.join(__dirname,'JobPilot.gs'),'utf8');
const api = vm.createContext({});
vm.runInContext(src,api);
const item = {id:'A1',title:'Remote Python intern',location:'India',
  company:'Example',link:'https://example.org/123',snippet:'Paid, part-time'};
const row = j=>api.listing_('jooble','in','query',j,'2026-12-18');

test('India, pay, hours, remote work, HTML and unsafe input',()=>{
  assert.equal(row(item)[4],'Check amount');
  assert.equal(row({...item,snippet:''})[4],'Review pay');
  for(const snippet of ['Unpaid','No stipend','full-time','hybrid','not remote','office only'])
    assert.equal(row({...item,snippet}),null);
  assert.equal(row({...item,location:'London'}),null);
  assert.equal(row({...item,link:'javascript:bad'}),null);
  assert.equal(row({...item,company:'=1+1'})[1],"'=1+1");
  assert.equal(row({...item,snippet:'<div>Review me</div>'})[9],'Review me');
});

test('supported feeds and repeated postings',()=>{
  const a=api.listing_('greenhouse','enterpret','Example',{...item,location:{name:'India'},absolute_url:item.link},'today');
  const b=api.listing_('lever','x','Example',{text:item.title,categories:{location:'India'},hostedUrl:item.link},'today');
  const c=api.listing_('ashby','x','Example',{...item,isListed:true,jobUrl:item.link},'today');
  assert.ok(a&&b&&c);
  assert.equal(api.uniqueRows_([], [a,b,c]).length,1);
  assert.equal(api.uniqueRows_([a.slice(6,9)], [a,b,c]).length,0);
});

test('install once, stop during a request, resume, replay and optional Jooble',()=>{
  const values={B2:false}, props={}, rows=[], triggers=[];
  let calls=0, interrupt=true;
  const panel={getRange:key=>({getValue:()=>values[key],setValue:v=>values[key]=v,
    setValues:vs=>vs.forEach(([v],i)=>values['B'+(i+3)]=v)})};
  const sheet={getLastRow:()=>1+rows.length,getMaxRows:()=>1000,getRange:()=>({
    getDisplayValues:()=>rows.map(r=>r.slice(6,9)),setNumberFormat:()=>({setValues:vs=>rows.push(...vs)})})};
  const trigger={timeBased:()=>trigger,atHour:()=>trigger,nearMinute:()=>trigger,everyDays:()=>trigger,
    inTimezone:()=>trigger,create:()=>triggers.push({getHandlerFunction:()=>'dailyJobPilot'})};
  Object.assign(api,{
    Utilities:{formatDate:()=> '2026-12-18',getUuid:()=>String(Math.random())},
    ScriptApp:{getProjectTriggers:()=>triggers,newTrigger:()=>trigger,deleteTrigger:t=>triggers.splice(triggers.indexOf(t),1)},
    SpreadsheetApp:{getActiveSpreadsheet:()=>({getSheetByName:n=>n==='Control'?panel:sheet}),flush:()=>{}},
    PropertiesService:{getScriptProperties:()=>({getProperty:k=>props[k],setProperty:(k,v)=>props[k]=v})},
    LockService:{getScriptLock:()=>({tryLock:()=>true,releaseLock:()=>{}})},
    UrlFetchApp:{fetch:url=>{
      calls++;
      if(interrupt){api.stopJobPilot();interrupt=false;}
      const payload=url.includes('lever.co')?[]:{jobs:[item]};
      return {getResponseCode:()=>200,getContentText:()=>JSON.stringify(payload)};
    }}
  });
  api.installJobPilot();
  assert.equal(calls,1); assert.equal(values.B2,false); assert.equal(rows.length,0);
  api.dailyJobPilot(); assert.equal(calls,1);
  api.resumeJobPilot(); props.JOOBLE_IN_API_KEY='synthetic-key';
  api.installJobPilot();
  assert.equal(triggers.length,1); assert.equal(calls,13); assert.equal(rows.length,1);
  api.dailyJobPilot(); assert.equal(calls,13);
  api.checkJobPilot(); assert.equal(calls,25); assert.equal(rows.length,1);
});

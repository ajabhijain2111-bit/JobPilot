const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),crypto=require('node:crypto');
const code=fs.readFileSync(require('node:path').join(__dirname,'Personal.gs'),'utf8');

function setup(){
  const props={'pdf:project':'pdf',selection:JSON.stringify({row:2,identity:['lever/test/1','Company','Python intern','https://example.org/job','https://drive.google.com/file']})};
  const cells={B16:true,B18:''};
  const fields=[...JSON.parse(props.selection).identity,'jobs@example.org','Internship application','Please see my resume.',
    'https://example.org/jobs/1','Send your resume to jobs@example.org','INR 5000','15 hours','01 Jan 2030 - 01 Apr 2030','2029-12-30'];
  const range=key=>({getValue:()=>cells[key],getDisplayValue:()=>cells[key],
    getFormulas:()=>[],getDisplayValues:()=>fields.map(f=>[f]),
    setValue:v=>cells[key]=v,clearContent:()=>cells[key]='',uncheck:()=>cells[key]=false});
  const file={getOwner:()=>({getEmail:()=> 'me@example.org'}),getSharingAccess:()=>1,
    getEditors:()=>[],getViewers:()=>[],getUrl:()=>fields[4],
    getBlob:()=>({setName:()=>({getBytes:()=>Buffer.from('PDF')})})};
  const state={messages:[],enabled:true};
  const book={getSheetByName:n=>n==='Inbox'?{getRange:()=>({getDisplayValues:()=>[[,,,,,,,fields[0],'Python']],setValue:()=>{}})}:
    {getRange:()=>({getValue:()=>state.enabled})}};
  const sheet={getRange:range,getParent:()=>book};
  const ctx=vm.createContext({
    PERSONAL:{variants:{project:'UERG'},owner:'me@example.org',curated:{},previous:[],projects:{project:{tags:['python']}}},
    PropertiesService:{getScriptProperties:()=>({getProperty:k=>props[k],setProperty:(k,v)=>props[k]=v,
      deleteProperty:k=>delete props[k],setProperties:obj=>Object.assign(props,obj)})},
    DriveApp:{getFileById:()=>file,Access:{PRIVATE:1}},
    SpreadsheetApp:{openById:()=>book,flush:()=>{}},
    Utilities:{getUuid:()=>crypto.randomUUID(),formatDate:()=> '2026-12-18',
      base64Encode:b=>b.toString('base64'),DigestAlgorithm:{},Charset:{},
      computeDigest:(_,s)=>[...crypto.createHash('sha256').update(s).digest()]},
    MailApp:{getRemainingDailyQuota:()=>10,sendEmail:m=>{state.messages.push(m);if(state.fail)throw Error('timeout');}}
  });
  vm.runInContext(code,ctx);
  return {ctx,cells,state,file,fields,props,prepare:()=>ctx.reviewPersonal_(sheet,null),
    send:()=>ctx.reviewPersonal_(sheet,cells.B18=cells.B17)};
}

test('selects matching verified projects and rejects generic or negative instructions',()=>{
  const {ctx}=setup();
  assert.equal(ctx.choose_('x','Python intern','')[0],'project');
  assert.equal(ctx.choose_('x','Sales','')[0],'');
  for(const text of ['Do not send your CV to jobs@example.org','Apply via email to support@example.org','Contact info@example.org','Send CV to a@example.org and b@example.org'])
    assert.equal(ctx.instruction_(text),'');
});
test('preview does not send, explicit matching code sends one immutable PDF',()=>{
  const t=setup();t.prepare();
  assert.equal(t.state.messages.length,0);
  t.send();
  assert.equal(t.state.messages[0].to,'jobs@example.org');
  assert.equal(t.state.messages[0].attachments[0].getBytes().toString(),'PDF');
  t.cells.B16=true;
  assert.throws(t.prepare,/attempted/);
  assert.equal(t.state.messages.length,1);
});
test('changes to approved content fail closed',()=>{
  for(const change of [
    t=>t.fields[7]+=' altered',
    t=>{t.fields[5]='new@example.org';t.fields[9]='Send resume to new@example.org';},
    t=>t.file.getBlob=()=>({setName:()=>({getBytes:()=>Buffer.from('other')})}),
    t=>t.cells.B17='SEND other',
    t=>t.state.enabled=false,
    t=>t.fields[11]='full-time 40 hours',
    t=>t.fields[13]='2020-01-01',
    t=>t.file.getViewers=()=>[{}],
    t=>t.props.approval=JSON.stringify({...JSON.parse(t.props.approval),expires:1})
  ]) {
    const t=setup();t.prepare();change(t);
    assert.throws(t.send);assert.equal(t.state.messages.length,0);
  }
});
test('uncertain attempts block retries and related roles',()=>{
  const t=setup(); t.prepare();t.state.fail=true;
  assert.throws(t.send,/timeout/);
  assert.throws(t.prepare,/attempted/);
  assert.equal(t.state.messages.length,1);
  assert.ok(t.ctx.overlaps_(['a','Example','AI Intern','url1'],['b','example','ai intern','url2']));
});

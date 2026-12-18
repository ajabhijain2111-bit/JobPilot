// Personal standalone Apps Script. Build locally with python -m jobpilot.personal.
// Never install in the college spreadsheet. PERSONAL is appended only on the PC.
function installPersonal() {
  owner_();
  const source = SpreadsheetApp.openById(PERSONAL.source);
  if (!source.getSheetByName('Listings') || !source.getSheetByName('Control'))
    throw Error('Search spreadsheet unavailable.');
  const props = PropertiesService.getScriptProperties();
  if (!props.getProperty('book')) {
    const book = SpreadsheetApp.create('JobPilot • Personal approvals');
    const folder = DriveApp.createFolder('JobPilot • Personal PDFs');
    privateFile_(DriveApp.getFileById(book.getId()));
    privateFile_(folder);
    const home = book.getSheets()[0].setName('Home');
    home.getRange('A1:B7').setValues([
      ['JobPilot','Personal approvals'],['Automation',true],['Last sync','Pending'],
      ['1 • Inbox','Tap Open for one role. Review its link and PDF.'],
      ['2 • Review','Confirm the employer accepts email. Complete the highlighted details.'],
      ['3 • Send','Check B16, then enter the one-time code in B18. This sends immediately.'],
      ['Safety','Apply through portals yourself. Never send twice. Keep this workbook private.']
    ]);
    home.getRange('B2').insertCheckboxes().check();
    const inbox=book.insertSheet('Inbox');
    inbox.getRange('A1:K1').setValues([['Open','Status','Role','Company','Listing','Resume PDF','Projects','ID','Listing summary','Subject','Message']]);
    inbox.setFrozenRows(1);
    inbox.setFrozenColumns(1);
    [63,175,245,190,210,220,225,195,330,270,370].forEach((w,i)=>inbox.setColumnWidth(i+1,w));
    const review=book.insertSheet('Review');
    review.getRange('A1:A20').setValues(['Application','Posting ID','Employer','Role','Listing','Exact resume PDF',
      'Recipient','Subject','Message','Official job URL','Email instructions','Pay / stipend','Weekly hours','Start and end dates',
      'Deadline (YYYY-MM-DD)','I verified all details','One-time code','Type code to send','Status','Confirm before sending'].map(v=>[v]));
    review.getRange('B2:B15').setNumberFormat('@');
    review.getRange('B16').insertCheckboxes();
    review.getRange('B18').setNumberFormat('@').setBackground('#c7ecd9');
    review.getRange('B10:B15').setBackground('#fff1cc');
    review.getRange('B20').setValue('I reviewed the exact email and PDF, verified the official address, paid part-time remote work from India, dates, hours, deadline, eligibility and required answers. I have not applied elsewhere.');
    review.getRange('B1').setValue('Open a listing in Inbox');
    review.setRowHeight(9,280).setRowHeight(20,135);
    for (const s of [home,review]) {
      s.setColumnWidth(1,172).setColumnWidth(2,365);
      s.getRange('A1:B20').setWrap(true).setVerticalAlignment('middle');
      s.getRange('A1:A20').setFontWeight('bold');
    }
    home.setRowHeights(1,7,66);
    for(const s of [inbox,home,review])
      s.getRange(1,1,1,s.getLastColumn()).setFontWeight('bold').setBackground('#d6eee9');
    book.setSpreadsheetTimeZone('Asia/Kolkata');
    props.setProperties({book:book.getId(),folder:folder.getId()});
  }
  const book = openPersonal_();
  const old = ScriptApp.getProjectTriggers().filter(t=>['syncPersonal','handlePersonalEdit'].includes(t.getHandlerFunction()));
  ScriptApp.newTrigger('syncPersonal').timeBased().everyHours(1).create();
  ScriptApp.newTrigger('handlePersonalEdit').forSpreadsheet(book).onEdit().create();
  old.forEach(t=>ScriptApp.deleteTrigger(t));
  console.log(book.getUrl());
  syncPersonal();
}

function owner_() {
  if (Session.getEffectiveUser().getEmail().toLowerCase() !== PERSONAL.owner)
    throw Error('Run only as your personal Gmail account.');
}
function privateFile_(file) {
  if (file.getOwner().getEmail().toLowerCase() !== PERSONAL.owner ||
      file.getSharingAccess() !== DriveApp.Access.PRIVATE || file.getEditors().some(x=>x.getEmail().toLowerCase()!==PERSONAL.owner) || file.getViewers().length)
    throw Error('Personal files must be owner-only.');
}
function openPersonal_() {
  owner_();
  const id=PropertiesService.getScriptProperties().getProperty('book');
  privateFile_(DriveApp.getFileById(id));
  return SpreadsheetApp.openById(id);
}
function textCell_(s) {
  const str=String(s || '').trim();
  return /^[=+@-]/.test(str) ? "'"+str : str;
}
function https_(url) { return /^https:\/\/[a-z0-9.-]+\//i.test(url) && !/\s/.test(url); }
function companyKey_(company,title) {
  return [company,title].map(t=>String(t).toLowerCase().replace(/[^a-z0-9]+/g,' ').trim()).join('|');
}
function overlaps_(a,b) {
  return a[0]===b[0] || companyKey_(a[1],a[2])===companyKey_(b[1],b[2]) ||
    Boolean(a[3] && a[3].split('#')[0]===b[3].split('#')[0]);
}
function choose_(id,title,summary) {
  if (PERSONAL.curated[id]) return [id,PERSONAL.curated[id]];
  const scores=[];
  for (const [key,p] of Object.entries(PERSONAL.projects)) {
    let score=0;
    for (const tag of p.tags) {
      const re=new RegExp('(^|[^a-z0-9_])'+tag.replace(/[.*+?^$\{\}()|[\]\\]/g,'\\$&')+'(?=$|[^a-z0-9_])','i');
      score+=re.test(title)?4:re.test(summary)?1:0;
    }
    if (score) scores.push([key,score]);
  }
  const keys=scores.sort((a,b)=>b[1]-a[1]).slice(0,3).map(x=>x[0]);
  while(keys.length && !PERSONAL.variants[keys.join('|')]) keys.pop();
  return [keys.join('|'),keys];
}
function pdfFor_(variant,folder,props) {
  const key='pdf:'+variant;
  let id=props.getProperty(key);
  if (!id) {
    const bytes=Utilities.base64Decode(PERSONAL.variants[variant]);
    id=folder.createFile(Utilities.newBlob(bytes,'application/pdf','Resume.pdf')).getId();
    props.setProperty(key,id);
  }
  const file=DriveApp.getFileById(id);
  privateFile_(file);
  return file.getUrl();
}
function syncPersonal() {
  const lock=LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;
  try {
    const book=openPersonal_(),home=book.getSheetByName('Home');
    if (home.getRange('B2').getValue()!==true) return;
    const source=SpreadsheetApp.openById(PERSONAL.source);
    if (source.getSheetByName('Control').getRange('B2').getValue()!==true) {
      home.getRange('B3').setValue('College search paused'); return;
    }
    const props=PropertiesService.getScriptProperties();
    const folder=DriveApp.getFolderById(props.getProperty('folder'));
    privateFile_(folder);
    const target=book.getSheetByName('Inbox');
    const seen=target.getDataRange().getDisplayValues().slice(1).map(r=>[r[7],r[3],r[2],r[4]]).concat(PERSONAL.previous);
    const sourceSheet=source.getSheetByName('Listings');
    const leads=sourceSheet.getDataRange().getDisplayValues().slice(1).reverse();
    const batch=[], cache={};
    for (const row of leads) {
      const [,company,title,,,,provider,url,posting,summary]=row;
      const id=provider+'/'+posting,identity=[id,company,title,url];
      if (!company || !title || !posting || !https_(url) || seen.some(r=>overlaps_(r,identity))) continue;
      const [variant,keys]=choose_(id,title,summary);
      if (!keys.length) continue;
      if (!cache[variant]) cache[variant]=pdfFor_(variant,folder,props);
      const project=PERSONAL.projects[keys[0]];
      const subject='Application for '+title;
      const body=['Dear '+company+' hiring team,',
        'I’m applying for the '+title+' position. I’m pursuing '+PERSONAL.degree+' at '+PERSONAL.school+'.',
        'One relevant project is '+project.title+'. '+project.bullet,
        'I’ve attached my resume for your review. My GitHub profile is '+PERSONAL.github+'.',
        'Thank you for your time,\n'+PERSONAL.name].join('\n\n');
      const hint=provider==='jooble/in'?'Find employer instructions':'Review employer listing';
      batch.push([false,...[hint,title,company,url,cache[variant],keys.map(k=>PERSONAL.projects[k].title).join(', '),
        id,summary,subject,body].map(textCell_)]);
      seen.push(identity);
      if (batch.length>=50) break;
    }
    if(batch.length && home.getRange('B2').getValue()===true) {
      const start=target.getLastRow()+1;
      if(start+batch.length-1>target.getMaxRows()) target.insertRowsAfter(target.getMaxRows(),batch.length);
      target.getRange(start,1,batch.length,1).insertCheckboxes();
      target.getRange(start,1,batch.length,11).setValues(batch).setWrapStrategy(SpreadsheetApp.WrapStrategy.CLIP);
    }
    home.getRange('B3').setValue(Utilities.formatDate(new Date(),'Asia/Kolkata','yyyy-MM-dd HH:mm')+' IST • '+batch.length+' new drafts');
  } finally {lock.releaseLock();}
}

function hash_(s) {
  return Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256,s,Utilities.Charset.UTF_8)
    .map(n=>('0'+(n&255).toString(16)).slice(-2)).join('');
}
function addresses_(text) {
  return text.match(/[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/gi)||[];
}
function instruction_(text) {
  const found=addresses_(text);
  if(found.length!==1 || /(?:no.?reply|support|fraud|privacy|abuse|help|report|legal|security|billing|complaint|do not|don't|not accept|scam|accommodation)/i.test(text) ||
    !/\b(?:apply (?:via|by|at)|(?:send|email|submit|share|forward)\b.{0,60}\b(?:cv|resume|résumé|application)|applications? (?:to|at))\b/i.test(text)) return '';
  return found[0];
}
function openDraft_(sheet,row) {
  const r=sheet.getRange(row,1,1,11).getDisplayValues()[0];
  sheet.getRange(row,1).uncheck();
  const book=sheet.getParent(), review=book.getSheetByName('Review');
  const direct=/^(greenhouse|lever|ashby)\//.test(r[7]);
  const quote=direct && instruction_(r[8]) ? r[8] : '';
  const fields=[r[7],r[3],r[2],r[4],r[5],instruction_(quote),r[9],r[10],direct?r[4]:'',quote,'','','',''];
  review.getRange('B2:B15').setValues(fields.map(v=>[textCell_(v)]));
  review.getRange('B16').uncheck();
  review.getRange('B17:B18').clearContent();
  review.getRange('B19').setValue('Review listing. Portal-only roles require manual submission.');
  const props=PropertiesService.getScriptProperties();
  props.deleteProperty('approval');
  props.setProperty('selection',JSON.stringify({row,identity:fields.slice(0,5)}));
  if(props.getProperty('sent:'+hash_(r[7]))) {
    review.getRange('B19').setValue('Previously attempted. Check Gmail Sent. No retry.');
  } else {
    sheet.getRange(row,2).setValue('Open Review tab');
  }
}

function validatePersonal_(fields,today) {
  const [id,company,title,link,pdf,to,subject,body,official,quote,pay,hours,dates,deadline]=fields;
  if (!https_(official) || /^https:\/\/([^/]+\.)?jooble\./i.test(official))
    throw Error('Enter the official employer posting in B10.');
  if (!to || instruction_(quote)!==to || to.toLowerCase()===PERSONAL.owner ||
      !/^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$/i.test(to))
    throw Error('Paste explicit employer email application instructions in B11. Use the portal if email is unavailable.');
  if (!subject || /[\r\n]/.test(subject) || !body || /\b(TBD|UNKNOWN|TODO)\b/i.test(subject+' '+body))
    throw Error('Complete the subject and message.');
  if (!/[1-9]/.test(pay) || /\bunpaid\b|\bno stipend\b/i.test(pay) || !/[1-9]/.test(hours) ||
      /full[ -]?time|unknown|tbd/i.test([pay,hours,dates].join(' ')) ||
      !/\d.*\d/.test(dates)) throw Error('Enter confirmed stipend, weekly hours, and dates.');
  if (!/^\d{4}-\d\d-\d\d$/.test(deadline) || !Number.isFinite(Date.parse(deadline)) ||
      new Date(deadline).toISOString().slice(0,10)!==deadline || deadline<today)
    throw Error('Confirm an open deadline in YYYY-MM-DD format.');
  if (PERSONAL.previous.some(r=>overlaps_(r,[id,company,title,link]))) throw Error('Previous application found.');
}

function reviewPersonal_(sheet,approve) {
  const book=sheet.getParent(),props=PropertiesService.getScriptProperties();
  const selected=JSON.parse(props.getProperty('selection')||'null');
  if(!selected || sheet.getRange('B16').getValue()!==true) throw Error('Open a draft and verify it first.');
  const area=sheet.getRange('B2:B15');
  if(area.getFormulas().flat().some(Boolean)) throw Error('Use plain text only.');
  const fields=area.getDisplayValues().flat().map(s=>s.trim());
  if(JSON.stringify(fields.slice(0,5))!==JSON.stringify(selected.identity)) throw Error('Reopen the original draft.');
  validatePersonal_(fields,Utilities.formatDate(new Date(),'Asia/Kolkata','yyyy-MM-dd'));
  const [id,company,title,link,pdf,to,subject,body,official]=fields;
  const inbox=book.getSheetByName('Inbox');
  const original=inbox.getRange(selected.row,1,1,11).getDisplayValues()[0];
  if(original[7]!==id) throw Error('Reopen after sorting the inbox.');
  const [variant]=choose_(id,title,original[8]);
  const file=DriveApp.getFileById(props.getProperty('pdf:'+variant));
  privateFile_(file);
  const blob=file.getBlob().setName('Resume.pdf');
  if(file.getUrl()!==pdf || Utilities.base64Encode(blob.getBytes())!==PERSONAL.variants[variant])
    throw Error('PDF changed. Do not send.');
  const keys=[id,companyKey_(company,title),link,official].map(k=>'sent:'+hash_(k));
  if(keys.some(k=>props.getProperty(k))) throw Error('Already attempted. Check Sent before proceeding.');
  const digest=hash_(JSON.stringify([fields,PERSONAL.owner,PERSONAL.variants[variant]]));
  if (book.getSheetByName('Home').getRange('B2').getValue()!==true ||
    SpreadsheetApp.openById(PERSONAL.source).getSheetByName('Control').getRange('B2').getValue()!==true)
    throw Error('Automation paused.');
  if(!approve) {
    const code='SEND '+Utilities.getUuid().slice(0,8).toUpperCase();
    props.setProperty('approval',JSON.stringify({digest,code,expires:Date.now()+15*60000}));
    sheet.getRange('B17').setValue(code);
    sheet.getRange('B18').clearContent();
    sheet.getRange('B19').setValue('Enter the code within 15 minutes to send this exact email.');
    return;
  }
  const saved=JSON.parse(props.getProperty('approval')||'null');
  if(!saved || saved.digest!==digest || saved.code!==approve || saved.expires<Date.now() ||
    sheet.getRange('B18').getDisplayValue()!==approve) throw Error('Code expired or draft changed. Verify again.');
  if(MailApp.getRemainingDailyQuota()<1) throw Error('No mail quota. Verify later.');
  props.deleteProperty('approval');
  const stamp=new Date().toISOString();
  props.setProperties(Object.fromEntries(keys.map(k=>[k,stamp])));
  const status=inbox.getRange(selected.row,2);
  status.setValue('Attempt reserved • check Sent');
  sheet.getRange('B17:B18').clearContent();
  sheet.getRange('B19').setValue('Check Sent. Never retry an uncertain submission.');
  SpreadsheetApp.flush();
  MailApp.sendEmail({to,subject,body,attachments:[blob]});
  status.setValue('Submitted to mail service');
  sheet.getRange('B19').setValue('Submitted to mail service. Employer delivery is unconfirmed.');
  sheet.getRange('B16').uncheck();
}

function handlePersonalEdit(e) {
  if(!e || !e.triggerUid || e.range.getNumRows()!==1 || e.range.getNumColumns()!==1) return;
  const book=openPersonal_();
  if(e.source.getId()!==book.getId() || (e.user && e.user.getEmail() && e.user.getEmail().toLowerCase()!==PERSONAL.owner)) return;
  const sheet=e.range.getSheet(),cell=e.range.getA1Notation(),lock=LockService.getScriptLock();
  if(!lock.tryLock(25000)) return;
  try {
    if(sheet.getName()==='Inbox' && e.range.getColumn()===1 && e.range.getRow()>1 && e.value==='TRUE')
      return openDraft_(sheet,e.range.getRow());
    if(sheet.getName()!=='Review' || e.range.getColumn()!==2) return;
    if(cell==='B18' && e.value && !e.range.getFormula()) return reviewPersonal_(sheet,e.value);
    if(cell==='B16' && e.value==='TRUE') return reviewPersonal_(sheet,null);
    if(e.range.getRow()<=16) {
      PropertiesService.getScriptProperties().deleteProperty('approval');
      sheet.getRange('B16').uncheck();
      sheet.getRange('B17:B18').clearContent();
      if(cell==='B11') sheet.getRange('B7').setValue(instruction_(e.range.getDisplayValue()));
      sheet.getRange('B19').setValue('Review changes before verifying.');
    }
  } catch(error) {
    PropertiesService.getScriptProperties().deleteProperty('approval');
    const review=book.getSheetByName('Review');
    review.getRange('B16').uncheck();
    review.getRange('B17:B18').clearContent();
    review.getRange('B19').setValue('Check Sent before retrying. '+String(error.message).slice(0,180));
  } finally { lock.releaseLock(); }
}

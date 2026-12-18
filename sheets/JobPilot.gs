/** @OnlyCurrentDoc */
const JP_ZONE = 'Asia/Kolkata';
const JP_BOARDS = [
  ['greenhouse','enterpret','Enterpret'], ['lever','hevodata','Hevo Data'],
  ['lever','Wayground','Wayground'], ['lever','merklescience','Merkle Science'],
  ['ashby','composio','Composio'], ['ashby','airbound','Airbound'], ['ashby','atlys','Atlys']
];
const JP_QUERIES = ['machine learning intern','python intern','data science intern',
  'software engineer intern','computer vision intern'];
const JP_INDIA = /\b(india|bengaluru|bangalore|hyderabad|chennai|delhi|ncr|noida|gurugram|gurgaon|mumbai|pune|nagpur|kolkata|ahmedabad|kochi|cochin|chandigarh|indore|jaipur|lucknow|mysuru|mysore|thiruvananthapuram|trivandrum|coimbatore|surat|bhubaneswar|vadodara|vizag|goa|karnataka|maharashtra|telangana|kerala|gujarat|tamil nadu|uttar pradesh)\b/i;

function installJobPilot() {
  const book = SpreadsheetApp.getActiveSpreadsheet();
  const panel = book.getSheetByName('Control');
  if (!panel || !book.getSheetByName('Listings')) throw Error('Use the JobPilot control spreadsheet.');
  const old = ScriptApp.getProjectTriggers().filter(t => t.getHandlerFunction() === 'dailyJobPilot');
  ScriptApp.newTrigger('dailyJobPilot').timeBased().atHour(9).nearMinute(0)
    .everyDays(1).inTimezone(JP_ZONE).create();
  old.forEach(t => ScriptApp.deleteTrigger(t));
  if (!old.length) panel.getRange('B2').setValue(true);
  panel.getRange('B3').setValue('Installed');
  SpreadsheetApp.flush();
  dailyJobPilot();
}

function onOpen() {
  SpreadsheetApp.getUi().createMenu('JobPilot')
    .addItem('Check now', 'checkJobPilot')
    .addItem('Stop searches', 'stopJobPilot')
    .addItem('Resume searches', 'resumeJobPilot').addToUi();
}

function stopJobPilot() { setJobPilot_(false); }
function resumeJobPilot() { setJobPilot_(true); }
function setJobPilot_(enabled) {
  const panel = SpreadsheetApp.getActiveSpreadsheet().getSheetByName('Control');
  panel.getRange('B2').setValue(enabled);
  markJobPilot_(panel,enabled);
}
function onEdit(e) {
  const panel = e.range.getSheet();
  if (panel.getName() === 'Control' && e.range.getA1Notation() === 'B2')
    markJobPilot_(panel,e.range.getValue() === true);
}
function markJobPilot_(panel, enabled) {
  PropertiesService.getScriptProperties().setProperty('generation', Utilities.getUuid());
  panel.getRange('B3').setValue(enabled ? 'Enabled • waiting for next check' : 'Stopped');
}

function dailyJobPilot() { runJobPilot_(false); }
function checkJobPilot() { runJobPilot_(true); }

function runJobPilot_(manual) {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;
  try {
    const book = SpreadsheetApp.getActiveSpreadsheet();
    const panel = book.getSheetByName('Control');
    const sheet = book.getSheetByName('Listings');
    const props = PropertiesService.getScriptProperties();
    const today = Utilities.formatDate(new Date(),JP_ZONE,'yyyy-MM-dd');
    const generation = props.getProperty('generation');
    const active = () => panel.getRange('B2').getValue() === true &&
      props.getProperty('generation') === generation;
    if (!active() || (!manual && props.getProperty('lastDay') === today)) return;
    panel.getRange('B3').setValue('Searching');
    SpreadsheetApp.flush();
    const key = (props.getProperty('JOOBLE_IN_API_KEY') || '').trim();
    const tasks = JP_BOARDS.slice();
    if (key) JP_QUERIES.forEach(q => tasks.push(['jooble','in',q]));
    const existing = sheet.getLastRow() > 1 ?
      sheet.getRange(2,7,sheet.getLastRow()-1,3).getDisplayValues() : [];
    const collected = [], failed = [];
    let skipJooble = false;
    for (const [platform,token,name] of tasks) {
      if (!active()) return;
      if (platform === 'jooble' && skipJooble) continue;
      try {
        const feed = fetchFeed_(platform,token,name,key);
        for (const item of feed) {
          const row = listing_(platform,token,name,item,today);
          if (row) collected.push(row);
        }
      } catch (_) {
        failed.push(platform === 'jooble' ? 'Jooble' : name);
        if (platform === 'jooble') skipJooble = true;
      }
    }
    const rows = uniqueRows_(existing,collected);
    if (!active()) return;
    if (rows.length) {
      const last = sheet.getLastRow();
      if (last + rows.length > sheet.getMaxRows())
        sheet.insertRowsAfter(sheet.getMaxRows(),last+rows.length-sheet.getMaxRows());
      sheet.getRange(last+1,1,rows.length,10).setNumberFormat('@').setValues(rows);
    }
    const ok = failed.length < JP_BOARDS.length + Number(Boolean(key));
    panel.getRange('B3:B7').setValues([
      [!ok ? 'All sources failed' : failed.length ? 'Partial results' : 'Complete'],
      [Utilities.formatDate(new Date(),JP_ZONE,'yyyy-MM-dd HH:mm') + ' IST'],
      [rows.length], [failed.join(', ') || 'None'], [key ? 'Configured' : 'Optional key missing • company boards only']
    ]);
    SpreadsheetApp.flush();
    if (ok) props.setProperty('lastDay',today);
  } finally {
    lock.releaseLock();
  }
}

function fetchFeed_(platform,token,name,key) {
  const urls = {
    greenhouse:'https://boards-api.greenhouse.io/v1/boards/'+token+'/jobs?content=true',
    lever:'https://api.lever.co/v0/postings/'+token+'?mode=json',
    ashby:'https://api.ashbyhq.com/posting-api/job-board/'+token
  };
  const options = {muteHttpExceptions:true,followRedirects:false};
  let url = urls[platform];
  if (platform === 'jooble') {
    url = 'https://in.jooble.org/api/'+encodeURIComponent(key);
    options.method = 'post';
    options.contentType = 'application/json';
    options.payload = JSON.stringify({keywords:'remote part time '+name,location:'India',page:1,ResultOnPage:30});
  }
  const response = UrlFetchApp.fetch(url,options);
  if (response.getResponseCode() !== 200) throw Error('Unavailable');
  const raw = response.getContentText();
  if (key && raw.includes(key)) throw Error('Unexpected response');
  const data = JSON.parse(raw);
  const rows = platform === 'lever' ? data : data.jobs;
  if (!Array.isArray(rows)) throw Error('Invalid response');
  return rows;
}

function text_(v) {
  return String(v || '').replace(/&lt;/gi,'<').replace(/&gt;/gi,'>').replace(/<[^>]*>/g,' ')
    .replace(/&amp;/gi,'&').replace(/&nbsp;/gi,' ').replace(/\s+/g,' ').trim();
}
function safe_(v) {
  const s=String(v || '').trim();
  return /^[=+@-]/.test(s) ? "'"+s : s;
}
function listing_(p,token,name,j,day) {
  if (!j || (p === 'ashby' && j.isListed !== true)) return null;
  const cat = j.categories || {};
  const title = text_(j.text || j.title);
  const company = text_(p === 'jooble' ? j.company : name);
  const kind = text_(cat.commitment || j.employmentType);
  const country = p === 'lever' ? j.country : '';
  if (country && !/^(in|india)$/i.test(country)) return null;
  let place = text_(cat.location || (j.location && j.location.name) || j.location);
  if (country && !JP_INDIA.test(place)) place += ' India';
  const url = String(j.hostedUrl || j.jobUrl || j.absolute_url || j.link || '').trim();
  if (!title || !company || !/^https:\/\/[a-z0-9.-]+\//i.test(url) || /\s/.test(url) ||
      !JP_INDIA.test(place) || !/\bintern(s|ships?)?\b/i.test(title+' '+kind)) return null;
  const description = text_(j.snippet || j.descriptionPlain || j.content);
  const content = [title,place,kind,j.workplaceType,description].join(' ');
  if (!/\b(remote(ly)?|work.from.home|wfh)\b/i.test(content) ||
      /\b(not remote|no remote|non.remote|hybrid|on.site|office only|remote sensing|un[ -]?paid|no stipend|without (pay|stipend)|unremunerated)\b/i.test(content)) return null;
  const part = /\bpart[ -]?time\b/i.test(content);
  if (!part && /\bfull[ -]?time\b/i.test(content)) return null;
  const id = String(j.id || url.split(/[?#]/)[0].replace(/\/$/,'').split('/').pop());
  if (!id) return null;
  return [day,company,title,place,/\bpaid\b|(?:₹|INR)\s*\d/i.test(content) ? 'Check amount' : 'Review pay',
    part ? 'Check hours and dates' : 'Review schedule',p+'/'+token,url,id,description.slice(0,4000)].map(safe_);
}

function uniqueRows_(existing,rows) {
  const ids=new Set(), urls=new Set();
  function add(source,url,id) {
    const key=source+'|'+id;
    const link=String(url).split('#')[0].replace(/([?&])utm_[^&]+/gi,'$1').replace(/[?&]+$/,'');
    const fresh=!ids.has(key) && !urls.has(link);
    ids.add(key); urls.add(link);
    return fresh;
  }
  existing.forEach(r=>add(...r));
  return rows.filter(r=>add(...r.slice(6,9)));
}

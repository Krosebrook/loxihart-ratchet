// Local coverage check for one trusted, flat node:test file. Does not sign or approve releases.
import {run} from 'node:test';
import {resolve} from 'node:path';
import {realpathSync, statSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
const toPath=p=>typeof p==='string' && p.startsWith('file://') ? fileURLToPath(p) : p;
const [file,manifest]=process.argv.slice(2);
let required=null;
try { required=JSON.parse(manifest); } catch { required=null; }
const st=file ? statSync(file,{throwIfNoEntry:false}) : undefined;
if(!file || !Array.isArray(required) || !required.length || required.some(x=>typeof x!=='string' || !x.trim()) ||
   new Set(required).size!==required.length || !st || !st.isFile()){
  console.error('Expected a trusted test file and unique required test names');
  process.exit(2);
}
const canonicalTarget=realpathSync(file);
const rows=[], reasons=new Set();
const hook = new URL('./assertion-hook.mjs', import.meta.url);
const tag = crypto.randomUUID();
hook.searchParams.set('tag', tag);
const receipts = new Map();
let done, summaries=0;
for await(const {type,data} of run({files:[resolve(file)],execArgv:['--import',hook.href],timeout:15000})){
  if(type==='test:diagnostic' && data.message?.startsWith(tag)){
    const {name,calls}=JSON.parse(data.message.slice(tag.length));
    if(receipts.has(name)) reasons.add('DUPLICATE_RECEIPT');
    receipts.set(name,calls);
  }
  if(type==='test:summary' && !data.file){done=data; summaries++;}
  if(type!=='test:pass' && type!=='test:fail') continue;
  let sameEntry=false;
  try {
    sameEntry=Boolean(data.entryFile) && realpathSync(toPath(data.entryFile))===canonicalTarget &&
              Boolean(data.file) && realpathSync(toPath(data.file))===canonicalTarget;
  } catch { sameEntry=false; }
  if(!sameEntry || data.nesting!==0 || data.details?.type!=='test') reasons.add('UNSUPPORTED_EVENT');
  const state=data.skip!==undefined && data.skip!==false?'SKIP':data.todo!==undefined && data.todo!==false?'TODO':type==='test:fail'?'FAIL':'PASS';
  rows.push({name:data.name,state});
  if(state!=='PASS')reasons.add(state);
}
if(summaries!==1 || !done?.success || done.counts?.passed!==required.length ||
   done.counts?.tests!==required.length || done.counts?.failed!==0 ||
   done.counts?.skipped!==0 || done.counts?.todo!==0 || done.counts?.cancelled!==0)
  reasons.add('SUMMARY_NOT_CLEAN');
for(const row of rows){
  row.assertions=receipts.get(row.name) ?? [];
  if(row.state!=='PASS') continue;
  if(!row.assertions.length) reasons.add('NO_ASSERTIONS');
  else if(row.assertions.every(call=>call.method==='ok')) reasons.add('TRUTHINESS_ONLY');
  if(row.assertions.some(call=>call.state!=='PASS')) reasons.add('ASSERTION_NOT_PASSED');
}
for(const id of required){
  const found=rows.filter(x=>x.name===id);
  if(!found.length)reasons.add('MISSING');
  if(found.length>1)reasons.add('DUPLICATE');
}
if(rows.some(x=>!required.includes(x.name)))reasons.add('UNEXPECTED');
if(!rows.length)reasons.add('NO_RESULTS');
console.log(JSON.stringify({file,required,rows,counts:done?.counts,
  reasons:[...reasons],coverage:reasons.size?'BLOCK':'MATCH',releaseAuthorized:false}));
process.exitCode=reasons.size?1:0;

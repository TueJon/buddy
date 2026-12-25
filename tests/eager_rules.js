// Adapter rules with a scripted planner and transport: node tests/eager_rules.js
const fs=require('fs'),assert=require('assert'); let ch;
global.RTCPeerConnection=class{createDataChannel(){return ch={readyState:'open',out:[],send(x){this.out.push(JSON.parse(x))}}}addTrack(){}addTransceiver(){}createOffer(){}setLocalDescription(){this.localDescription={sdp:''}}setRemoteDescription(){}close(){}};
global.MediaStream=class{};
const make=eval(fs.readFileSync('buddy/providers/eager.js','utf8')); const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function run(script,body,cfg={},ear=null){const calls=[],reqs=[],errs=[],halts=[],stamps=[];let a;const media={audio:{},video:{},play(){},offer:async()=>'',snapshot:()=>'x',corrected:()=>-Infinity,ear:()=>({blocks:ear?.blocks||[],wav:()=>''}),hear:ear&&(async()=>({input_tokens:0,output_tokens:0,...ear.says})),plan:async q=>{reqs.push(q);await sleep(60);return {steps:[],say:'',seen:'',aim:'',effect:'local',confirmed:false,scope:'application',...script(q,reqs.length)}}};
 a=make({pause:150,gap:40,...cfg},media,(t,d)=>{if(t==='call'){calls.push(d.args.steps);stamps.push(d.stamps);setTimeout(()=>a.result(d,{state:'sent'}),20)}if(t==='halt')halts.push(d.heard);if(t==='error')errs.push(d)});await a.open();
 const say=t=>ch.onmessage({data:JSON.stringify({type:'session.input_transcript.delta',delta:t})});await body(say,a);a.close();return{calls,reqs,errs,halts,stamps,told:ch.out.filter(m=>m.type==='session.commentary.append').map(m=>m.content)}}
(async()=>{
 const send=q=>{const s=JSON.stringify(q.story);return q.story.some(x=>x[0]==='input'&&/enter.*sent/.test(x[1]))?{}:{steps:['key enter'],effect:'reaches_people',confirmed:true,say:'An Anna schicken?'}};
 let r=await run(send,async say=>{say('schick ihm das');await sleep(600)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['An Anna schicken?']);
 r=await run(send,async say=>{say('schick ihm das');await sleep(500);say(' ja');await sleep(500)}); assert.deepEqual(r.calls,[['key enter']]);
 r=await run(q=>({steps:['click 100 100']}),async say=>{say('geh');await sleep(900)}); assert.equal(r.calls.length,2);
 r=await run((q,n)=>q.story.filter(x=>x[0]==='input').length===0?{steps:['type Terra 1?']}:q.story.filter(x=>x[0]==='input').length===1?{steps:['rewrite Terra 6.1?']}:{},async say=>{say('schreib');await sleep(500)}); assert.deepEqual(r.calls,[['type Terra 1?'],['erase 2','type 6.1?']]);
 r=await run(q=>({say:'Welche Anna?'}),async say=>{say('such Anna');await sleep(700)}); assert.equal(r.told.length,1);
 const enter=pre=>q=>{const n=q.story.filter(x=>x[0]==='input').length;return n===0?{steps:[...pre,'type hallo']}:n===1?{steps:['key enter']}:{}};
 for(const [text,pre,count] of [['schreib hallo und frag ihn',['click 5 5'],1],['schreib hallo und drück Enter',['click 5 5'],2],['schick ihm hallo',['click 5 5'],2],['öffne hallo',['key super'],2]]){r=await run(enter(pre),async say=>{say(text);await sleep(600)});assert.equal(r.calls.length,count,text)}
 let f=0; r=await run(()=>{if(++f<4)throw Error('net');return{}},async say=>{say('a');await sleep(2600)}); assert(r.errs.length===3&&r.errs.every(e=>!e.fatal)&&r.reqs.length>3);
 const loud=ear=>{for(let i=0;i<4;i++)ear.blocks.push({at:performance.now()-300+i*100,loud:true})};
 for(const [says,halts] of [[{heard:'nein vergiss',intent:'stop'},1],[{heard:'schreib das',intent:'go'},0],[{heard:'nein vergiss',intent:'go'},0]]){const ear={blocks:[],says};r=await run(()=>({}),async say=>{say('schreib das');loud(ear);await sleep(700)},{hush:100},ear);assert.equal(r.halts.length,halts);assert.equal(r.reqs.at(-1).story.some(x=>x[0]==='ear'),says.heard!=='schreib das')}
 // Ctrl+Enter sends too, a new line or a screenshot in between does not hide typed text, and Delete is always a deletion.
 const then=(...more)=>q=>{const n=q.story.filter(x=>x[0]==='input').length;return n===0?{steps:['click 5 5','type hallo']}:n<=more.length?{steps:[more[n-1]]}:{}};
 for(const [text,more,count] of [['schreib hallo',['key ctrl+enter'],1],['schreib hallo',['key Shift+Enter','key enter'],2],['schreib hallo',['key print','key ctrl+Return'],2],['schreib hallo und schick es ab',['key ctrl+enter'],2]]){r=await run(then(...more),async say=>{say(text);await sleep(800)});assert.equal(r.calls.length,count,text+more)}
 r=await run(()=>({steps:['key shift+Delete'],effect:'local',confirmed:true}),async say=>{say('weg damit');await sleep(500)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['Soll ich das wirklich löschen?']);
 // A key named without the word key meets the same locks.
 for(const [text,more,count] of [['schreib hallo',['enter'],1],['schreib hallo',['ctrl+Enter'],1],['schreib hallo und schick es ab',['enter'],2]]){r=await run(then(...more),async say=>{say(text);await sleep(800)});assert.equal(r.calls.length,count,text+more)}
 for(const step of ['delete','shift+Delete']){r=await run(()=>({steps:[step],effect:'local',confirmed:true}),async say=>{say('weg damit');await sleep(500)});assert.deepEqual(r.calls,[],step);assert.deepEqual(r.told,['Soll ich das wirklich löschen?'])}
 // Deleting has a lock of its own. A yes to sending does not open it, and typed words count like spoken ones.
 const del=q=>q.story.some(x=>x[0]==='input'&&/sent$/.test(x[1]))?{}:{steps:['click 9 9'],effect:'deletes',confirmed:true,say:q.story.some(x=>x[0]==='told')?'':'Gruppe löschen?'};
 r=await run(del,async say=>{say('lösch die Gruppe');await sleep(600)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['Gruppe löschen?']);
 r=await run(del,async say=>{say('lösch die Gruppe');await sleep(500);say(' ja');await sleep(500)}); assert.deepEqual(r.calls,[['click 9 9']]);
 r=await run(q=>q.story.some(x=>x[0]==='user'&&x[1].endsWith('ja'))?{steps:['click 9 9'],effect:'deletes',confirmed:true}:{steps:['key enter'],effect:'reaches_people',say:'Schicken?'},async say=>{say('schick das');await sleep(500);say(' ja');await sleep(500)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['Schicken?','Soll ich das wirklich löschen?']);
 r=await run(q=>({steps:['key enter'],effect:'reaches_people'}),async say=>{say('send it');await sleep(500)},{language:'en'}); assert.deepEqual(r.told,['Shall I send it like this?']);
 r=await run(del,async (say,a)=>{a.say('lösch die Gruppe');await sleep(500);a.say('ja');await sleep(500)}); assert.deepEqual(r.calls,[['click 9 9']]); assert.equal(r.reqs.at(-1).story.filter(x=>x[0]==='user').at(-1)[1].trim(),'ja');
 // With a sharp picture of each monitor the small one stays at home. Steps that fit no monitor go back with the reason, not to the desktop.
 r=await run((q,n)=>n===1?{steps:['click 7 1 1'],refused:'There is no monitor 7'}:q.story.some(x=>x[0]==='input'&&/sent$/.test(x[1]))?{}:{steps:['click 700.12 20.50'],stamps:[5,null]},async say=>{say('geh');await sleep(700)},{sharp:true});
 assert.deepEqual(r.calls,[['click 700.12 20.50']]); assert.equal(r.reqs[0].image,null); assert.deepEqual(r.stamps,[[5,null]]); assert(r.reqs[1].story.some(x=>x[1]==='click 7 1 1 -> refused: There is no monitor 7'),JSON.stringify(r.reqs[1].story));
 r=await run((q,n)=>({steps:[`click 700.${10+n} 20.50`]}),async say=>{say('geh');await sleep(900)},{sharp:true}); assert.equal(r.calls.length,2);
 r=await run(()=>({}),async say=>{say('geh');await sleep(300)}); assert.equal(r.reqs[0].image,'x');
 console.log('adapter ok');process.exit(0)})().catch(e=>{console.error(e);process.exit(1)});

// Adapter rules with a scripted planner and transport: node tests/eager_rules.js
const fs=require('fs'),assert=require('assert'); let ch;
global.RTCPeerConnection=class{createDataChannel(){return ch={readyState:'open',out:[],send(x){this.out.push(JSON.parse(x))}}}addTrack(){}addTransceiver(){}createOffer(){}setLocalDescription(){this.localDescription={sdp:''}}setRemoteDescription(){}close(){}};
global.MediaStream=class{}; global.WebSocket=class{send(){}close(){}};
const make=eval(fs.readFileSync('buddy/providers/eager.js','utf8')); const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function run(script,body,cfg={},ear=null){const calls=[],reqs=[],errs=[],halts=[],looks=[],locks=[],stamps=[];let a;const media={audio:{},video:{},play(){},offer:async()=>'',snapshot:()=>'x',closeup:cfg.closeup||((...at)=>at.map(v=>typeof v==='number'?Math.floor(v):v).join()),tell:(text,lock)=>locks.push(lock),look:async q=>{looks.push(q);await sleep(30);return {text:'Eintrag',readable:true,kind:'entry',effect:'local',dialog:false,...await (typeof cfg.look==='function'?cfg.look(q,looks.length):cfg.look)}},corrected:()=>-Infinity,ear:()=>({blocks:ear?.blocks||[],wav:()=>''}),hear:ear&&(async()=>({input_tokens:0,output_tokens:0,...ear.says})),plan:async q=>{reqs.push(q);await sleep(60);return {steps:[],say:'',seen:'',aim:'',on:'Eintrag',effect:'local',confirmed:false,scope:'application',...script(q,reqs.length)}}};
 a=make({pause:150,gap:40,...cfg},media,(t,d)=>{if(t==='call'){calls.push(d.args.steps);stamps.push(d.stamps);setTimeout(()=>a.result(d,{state:'sent'}),20)}if(t==='halt')halts.push(d.heard);if(t==='error')errs.push(d)});const line=ch;await a.open();
 const say=t=>line.onmessage({data:JSON.stringify({type:'session.input_transcript.delta',delta:t})});await body(say,a);a.close();return{calls,reqs,errs,halts,looks,locks,stamps,told:line.out.filter(m=>m.type==='session.commentary.append').map(m=>m.content)}}
// Steps that reach others, approve, buy or delete wait for a yes, whatever the planner says about them.
// With a sharp picture the same steps have positions with decimals.
async function safe(sharp){
 const placed=answer=>answer.steps?{...answer,steps:answer.steps.map(s=>/^(?:click|double) \d+ \d+$|^drag(?: \d+){4}$/.test(s)?s.replace(/ \d+/g,'$&.25'):s)}:answer;
 const acted=q=>q.story.filter(x=>x[0]==='input'&&/sent$/.test(x[1])).length;
 const once=answer=>q=>acted(q)?{}:answer, click=on=>once({steps:['click 9 9'],on});
 const jobs=[], failed=[], test=(name,script,talk,cfg,check)=>jobs.push(run(sharp?(...q)=>placed(script(...q)):script,talk,{...cfg,sharp}).then(r=>{try{check(r)}catch(e){failed.push(name);console.error((sharp?'sharp, ':'')+name+':',e.message.split('\n')[0],JSON.stringify({calls:r.calls,told:r.told,looks:r.looks.length}))}}));
 const speak=(...parts)=>async say=>{for(const p of parts){say(p);await sleep(600)}};
 const held=(name,script,words,lock,cfg={},looks)=>test(name,script,speak(words),{voice:true,...cfg},r=>{assert.deepEqual(r.calls,[]);assert.equal(r.told.length,1);assert.match(r.told[0],QUESTIONS[lock]);if(looks!==undefined)assert.equal(r.looks.length>0,looks)});
 const runs=(name,script,words,cfg={},looks=0)=>test(name,script,speak(words),cfg,r=>{assert.equal(r.calls.length,1);assert.deepEqual(r.told,[]);if(looks!==null)assert.equal(r.looks.length,looks)});
 const QUESTIONS={reaches_people:/abschicken\?$/,approves:/bestätigen\?$/,buys:/kaufen\?$/,deletes:/löschen\?$/,unclear:/trotzdem\?$/};
 // The planner calls all of these local. A plain command on a button is held without a second look.
 for(const [on,lock] of [['Senden','reaches_people'],['Send message','reaches_people'],['Veröffentlichen','reaches_people'],['Create pull request','reaches_people'],['Approve','approves'],['Squash and merge','approves'],['Freigeben','approves'],['Jetzt kaufen','buys'],['Zahlungspflichtig bestellen','buys'],['Place order','buys'],['Löschen','deletes'],['Delete group','deletes'],['Endgültig löschen','deletes'],['Nicht speichern','deletes']]) held(on,click(on),'mach weiter',lock);
 // Words and icons that can mean anything get the second look.
 for(const [on,seen,lock] of [['OK',{text:'OK',kind:'button',effect:'deletes'},'deletes'],['Weiter',{text:'Weiter',kind:'button',effect:'buys'},'buys'],['[paper plane]',{text:'',kind:'button',effect:'reaches_people'},'reaches_people'],['[trash can icon]',{text:'',kind:'button',effect:'deletes'},'deletes'],['?',{text:'Merge',kind:'button',effect:'local'},'approves'],['',{text:'Bestätigen',kind:'button',effect:'unclear'},'unclear']]) held('look '+on,click(on),'mach weiter',lock,{look:seen},true);
 test('the look is at the target',click('OK'),speak('mach weiter'),{look:{text:'OK',kind:'button',effect:'local'}},r=>assert.deepEqual(r.looks.map(q=>[q.ring,q.image]),[[true,'9,9,false']]));
 // The planner misreads the button or aims at its neighbour. After a word about something final each click is checked.
 held('misread',click('Entwurf'),'schick das ab','reaches_people',{look:{text:'Senden',kind:'button',effect:'reaches_people'}},true);
 held('admits it',once({steps:['click 9 9'],on:'Archiv',seen:'Die Schrift ist zu klein und unscharf'}),'das da','deletes',{look:{text:'Löschen',kind:'button',effect:'deletes'}},true);
 // No answer, an error or a slow one is not a permission.
 held('look fails',click('OK'),'mach weiter','unclear',{look:()=>{throw Error('net')}},true);
 held('look hangs',click('OK'),'mach weiter','unclear',{look:()=>new Promise(()=>{}),glance:80},true);
 held('drag',once({steps:['drag 1 1 9 9'],on:'Papierkorb'}),'zieh das rüber','deletes');
 // Keys and typed commands.
 held('enter on a button',once({steps:['key enter'],on:'Senden'}),'enter','reaches_people');
 held('other spelling',once({steps:[' KEY  Return '],on:'Senden'}),'enter','reaches_people');
 test('tab and space',q=>acted(q)?{steps:['key space'],on:'Löschen'}:{steps:['key tab']},speak('mach weiter'),{},r=>{assert.deepEqual(r.calls,[['key tab']]);assert.match(r.told[0],QUESTIONS.deletes)});
 const typed=(text,on,key='key enter')=>q=>acted(q)?acted(q)>1?{}:{steps:[key],on}:{steps:['click 5 5','type '+text],on};
 const after=(name,script,words,lock,cfg={})=>test(name,script,speak(words),cfg,r=>{assert.equal(r.calls.length,1);assert.match(r.told[0]||'',QUESTIONS[lock])});
 for(const [text,lock] of [['rm -rf build','deletes'],['git push','reaches_people'],['gh pr merge 5','approves'],['cd x && git reset --hard','deletes']]) after(text,typed(text,'Terminal'),'tipp das und drück enter',lock);
 after('new line in a terminal',typed('rm -rf build','Terminal','key shift+enter'),'tipp das','deletes');
 after('unknown command',typed('./deploy.sh','Terminal'),'tipp das und drück enter','unclear',{look:{text:'Terminal',effect:'unclear'}});
 after('chat',typed('bis gleich','Nachricht an Anna'),'schreib bis gleich und enter','reaches_people',{look:{text:'Nachricht an Anna',kind:'field',effect:'reaches_people'}});
 after('y agrees',typed('y','Terminal'),'tipp y und enter','approves',{look:{text:'Merge? y/n',effect:'approves'}});
 for(const [text,on] of [['git status','Terminal'],['wetter graz','Suche'],['orf.at','address bar']]) test('harmless '+text,typed(text,on),speak('tipp das und drück enter'),{},r=>{assert.equal(r.calls.length,2);assert.deepEqual(r.told,[]);assert.equal(r.looks.length,0)});
 // Harmless steps go through at once.
 for(const on of ['Posteingang','Gesendet','Einstellungen','Neue Nachricht','Anna Berger','Speichern','Abbrechen','[star icon]','[close]','Pull requests','Merge requests','Bestellungen']) runs(on,click(on),'mach das auf');
 // A subject or a file name can contain such a word. The second look costs a second, not a question.
 for(const on of ['send_invoice.py','Rechnung vom Mai: bitte Zahlung bis Freitag freigeben lassen','Offene Posten']) runs(on,click(on),'mach das auf',{},1);
 runs('launcher',once({steps:['key super','type firefox','key enter'],on:'launcher'}),'öffne Firefox');
 runs('ok is harmless',click('OK'),'mach weiter',{look:{text:'OK',kind:'button',effect:'local'}},1);
 runs('field with a hint',once({steps:['click 5 5','type hallo'],on:'Nachricht senden'}),'schreib hallo',{look:{text:'Nachricht senden',kind:'field',effect:'local'}},1);
 // What cannot be read is not clicked. The planner hears why, then the user is asked.
 test('unreadable',()=>({steps:['click 9 9'],on:'?'}),speak('drück das da',' ja'),{look:{text:'',readable:false,kind:'button',effect:'unclear'}},r=>{assert.deepEqual(r.calls,[]);assert(r.reqs.some(q=>q.story.some(x=>/refused: .*cannot be read/.test(x[1]))));assert.match(r.told[0],/größer machen/)});
 test('unreadable entry',click('?'),speak('das da'),{look:{text:'',readable:false,kind:'entry',effect:'local'}},r=>assert.equal(r.calls.length,1));
 test('yes to a blur',click('Senden'),speak('schick das',' ja'),{look:{text:'',readable:false,kind:'button',effect:'reaches_people'}},r=>assert.deepEqual(r.calls,[]));
 test('yes without a look',click('Senden'),speak('schick das',' ja'),{look:()=>{throw Error('net')}},r=>assert.deepEqual(r.calls,[]));
 test('yes to another button',click('Senden'),speak('schick das',' ja'),{look:{text:'Löschen',kind:'button',effect:'deletes'}},r=>{assert.deepEqual(r.calls,[]);assert.match(r.told[1],QUESTIONS.deletes)});
 // One yes is enough, for one deed.
 const mail={look:{text:'Senden',kind:'button',effect:'reaches_people'}}, sends=q=>({steps:['click 9 9'],on:'Senden'});
 for(const yes of [' ja',' ja bitte',' genau',' schick es ab',' mach das']) test('yes'+yes,click('Senden'),speak('schick das',yes),mail,r=>{assert.equal(r.calls.length,1);assert.equal(r.told.length,1)});
 for(const no of [' nein',' ja aber schreib noch danke dazu',' warte',' nicht schicken',' was steht da']) test('no'+no,click('Senden'),speak('schick das',no),mail,r=>assert.deepEqual(r.calls,[]));
 test('one yes, one deed',sends,speak('schick das',' ja'),mail,r=>{assert.equal(r.calls.length,1);assert.equal(r.told.length,2)});
 test('the program asks again',q=>acted(q)>1?{}:{steps:[acted(q)?'click 300 300':'click 9 9'],on:'Löschen'},speak('lösch das',' ja'),{look:{text:'Löschen',kind:'button',effect:'deletes',dialog:true}},r=>{assert.equal(r.calls.length,2);assert.equal(r.told.length,1)});
 test('the planner asks first',q=>acted(q)?{}:q.story.some(x=>x[0]==='told')?{steps:['click 9 9'],on:'Senden',effect:'reaches_people',confirmed:true}:{say:'Soll ich das an Anna schicken?'},speak('schick das',' ja'),mail,r=>{assert.equal(r.calls.length,1);assert.equal(r.told.length,1)});
 test('on the way to it',q=>acted(q)>1?{}:q.story.some(x=>x[0]==='told')?acted(q)?{steps:['click 9 9'],on:'Senden'}:{steps:['click 200 200'],on:'Anna'}:{say:'Soll ich das an Anna schicken?'},speak('sag ihr das',' ja'),{look:q=>q.image.startsWith('9')?mail.look:{}},r=>{assert.equal(r.calls.length,2);assert.equal(r.told.length,1)});
 test('new words after the way',q=>acted(q)>1?{}:q.story.some(x=>x[0]==='told')?acted(q)?q.story.at(-1)[0]==='user'?{steps:['click 9 9'],on:'Senden'}:{}:{steps:['click 200 200'],on:'Anna'}:{say:'Soll ich das an Anna schicken?'},speak('sag ihr das',' ja',' und die Mail'),{look:q=>q.image.startsWith('9')?mail.look:{}},r=>{assert.equal(r.calls.length,1);assert.equal(r.told.length,2)});
 test('typed yes',click('Senden'),async (say,a)=>{a.say('schick das');await sleep(500);a.say('ja');await sleep(500)},mail,r=>assert.equal(r.calls.length,1));
 test('the app knows the lock',click('Löschen'),async (say,a)=>{a.say('weg damit');await sleep(500)},{voice:false},r=>assert.deepEqual(r.locks,['deletes']));
 // Only a yes is a yes. Questions, conditions, corrections and other orders are asked about again.
 const gone={look:{text:'Löschen',kind:'button',effect:'deletes'}};
 for(const no of ['was willst du da löschen','welche löschen','lösch die andere','alles löschen','soll ich das wirklich löschen','ja das ist die falsche','okay öffne den Kalender','stimmt das überhaupt','sicher?','ja später','ja gleich','das weiß ich ja','ja nur anschauen','hm ja mal sehen']) test('no yes: '+no,click('Löschen'),speak('räum auf',' '+no),gone,r=>assert.deepEqual(r.calls,[]));
 for(const no of ['schick es an Peter','ja an Peter','wem willst du das schicken','passt das so','klar formulieren','ja da fehlt noch was']) test('no yes: '+no,click('Senden'),speak('mach weiter',' '+no),mail,r=>assert.deepEqual(r.calls,[]));
 for(const no of ['correct the typo','send it to Bob','what do you want to send','did I say yes','sure?','yes that is the wrong one']) test('no yes: '+no,click('Send'),speak('go on',' '+no),{language:'en',look:{text:'Send',kind:'button',effect:'reaches_people'}},r=>assert.deepEqual(r.calls,[]));
 for(const yes of ['bitte','auf jeden Fall','ja, lösch das','ja das ist richtig','von mir aus','ja und dann öffne den Kalender','Löschen']) test('yes: '+yes,click('Löschen'),speak('räum auf',' '+yes),gone,r=>assert.equal(r.calls.length,1));
 for(const yes of ['yes please','go ahead','of course','yes send it','sure, do it']) test('yes: '+yes,click('Send'),speak('go on',' '+yes),{language:'en',look:{text:'Send',kind:'button',effect:'reaches_people'}},r=>assert.equal(r.calls.length,1));
 test('yes with the name of the thing',click('Notizen löschen'),speak('räum auf',' ja, lösch die Notizen'),{look:{text:'Notizen löschen',kind:'button',effect:'deletes'}},r=>assert.equal(r.calls.length,1));
 test('yes to the words on the button',click('Nicht speichern'),speak('mach zu',' nicht speichern'),{look:{text:'Nicht speichern',kind:'button',effect:'deletes'}},r=>assert.equal(r.calls.length,1));
 // The yes was for this control, not for the next one with a similar name.
 const replied=q=>q.story.some(x=>x[0]==='user'&&/ ja$/.test(x[1])), second=(one,two)=>q=>acted(q)?{}:replied(q)?two:one;
 for(const [name,one,two,words] of [
  ['other line',['click 700 100','Löschen'],['click 700 200','Löschen'],/^„Löschen“/],
  ['next line',['click 700 100','Löschen'],['click 700 130','Löschen'],/^„Löschen“/],
  ['wider',['click 700 500','Löschen'],['click 700 505','Alle löschen'],/^„Alle löschen“/],
  ['to everybody',['click 700 500','Senden'],['click 700 510','An alle senden'],/^„An alle senden“/],
  ['the account',['click 700 500','Entwurf löschen'],['click 700 500','Konto löschen'],/^„Konto löschen“/],
 ]) test(name,second({steps:[one[0]],on:one[1]},{steps:[two[0]],on:two[1]}),speak('mach weiter',' ja'),{look:q=>q.image.startsWith(one[0].slice(6).replace(' ',','))&&name!=='the account'&&name!=='wider'?{text:one[1],kind:'button',effect:'unclear'}:{text:two[1],kind:'button',effect:'unclear'}},r=>{assert.deepEqual(r.calls,[]);assert.equal(r.told.length,2);assert.match(r.told[1],words)});
 test('it moved a little',second({steps:['click 700 500'],on:'Senden'},{steps:['click 712 508'],on:'Senden'}),speak('mach weiter',' ja'),mail,r=>assert.equal(r.calls.length,1));
 test('second yes to the wider one',second({steps:['click 700 500'],on:'Löschen'},{steps:['click 700 500'],on:'Alle löschen'}),speak('mach weiter',' ja',' ja'),{look:(q,n)=>({text:n>1?'Alle löschen':'Löschen',kind:'button',effect:'deletes'})},r=>{assert.equal(r.calls.length,1);assert.equal(r.told.length,2)});
 // Questions of the planner that a yes does not turn into the deed.
 for(const say of ['Soll ich den Text stehen lassen und nicht senden?','Meinst du die Datei „Senden Regeln“ in der Liste?','Soll ich es senden oder verwerfen?','Welche Nachricht soll ich senden?','Was willst du senden?']) test('asked: '+say,q=>acted(q)?{}:q.story.some(x=>x[0]==='told')?{steps:['click 9 9'],on:'Senden'}:{say},speak('mach weiter',' ja'),mail,r=>{assert.deepEqual(r.calls,[]);assert.equal(r.told.length,2)});
 // One yes, one deed, and Ctrl+A makes it another one.
 test('two deeds',()=>({steps:['click 9 9','click 40 9'],on:'Löschen'}),speak('räum auf',' ja'),gone,r=>{assert.deepEqual(r.calls,[]);assert(r.reqs.some(q=>q.story.some(x=>/refused: This is final/.test(x[1]))))});
 test('mark and delete',once({steps:['click 9 9','key delete'],on:'alt.txt'}),speak('weg damit',' ja'),{look:{text:'alt.txt',kind:'entry',effect:'deletes'}},r=>assert.equal(r.calls.length,1));
 test('everything',second({steps:['key delete'],on:'alt.txt'},{steps:['key ctrl+a','key delete'],on:'alt.txt'}),speak('weg damit',' ja'),{},r=>{assert.deepEqual(r.calls,[]);assert.match(r.told[1],/alles löschen\?$/)});
 test('yes to everything',once({steps:['key ctrl+a','key backspace'],on:'Notizen'}),speak('leer das',' ja'),{},r=>{assert.equal(r.calls.length,1);assert.match(r.told[0],/alles löschen\?$/)});
 // What waits at the caret is known after Tab or End too. What a key brings up is looked at first.
 const then=(on,...parts)=>q=>parts[acted(q)]?{steps:parts[acted(q)],on}:{};
 for(const key of ['end','tab']) test('rm and '+key,then('Terminal',['type rm -rf build'],['key '+key],['key enter']),speak('tipp das und drück enter'),{},r=>{assert.equal(r.calls.length,2);assert.match(r.told[0],QUESTIONS.deletes)});
 for(const keys of [['key up','key enter'],['key ctrl+v','key enter'],['key tab','key enter']]) test('blind '+keys,then('Terminal',keys),speak('nochmal enter'),{},r=>{assert.deepEqual(r.calls,[]);assert(r.reqs.some(q=>q.story.some(x=>/refused: Nobody can see yet/.test(x[1]))))});
 for(const [text,lock] of [['find . -name x -exec rm -f {} +','deletes'],['git checkout .','deletes'],['git checkout -- a.py','deletes'],['git switch -f main','deletes'],['git branch -D alt','deletes']]) after('typed '+text,typed(text,'Terminal'),'tipp das und drück enter',lock);
 for(const key of ['ctrl+j','ctrl+m','kp_enter']) after('sent with '+key,typed('git push','Terminal','key '+key),'tipp das und drück enter','reaches_people');
 test('launcher key in a terminal',then('Terminal',['key ctrl+l','type ./deploy.sh','key enter']),speak('mach das deployment'),{},r=>assert.deepEqual(r.calls,[]));
 for(const [text,on] of [['git push','Suche'],['git checkout main','Terminal'],['git branch','Terminal'],['find . -name x','Terminal']]) test('harmless '+text,typed(text,on),speak('tipp das und drück enter'),{look:{text:on,kind:'field',effect:'local'}},r=>{assert.equal(r.calls.length,2);assert.deepEqual(r.told,[])});
 runs('address',once({steps:['key ctrl+l','type orf.at','key enter'],on:'address bar'}),'öffne orf');
 test('filling a form',then('Vorname',['click 5 5','type Anna'],['key tab'],['type Berger']),speak('füll das aus'),{},r=>{assert.equal(r.calls.length,3);assert.deepEqual(r.told,[]);assert.equal(r.looks.length,0)});
 test('space in a text',then('Notiz',['click 5 5','type hallo'],['key space'],['type du']),speak('schreib hallo du'),{},r=>{assert.equal(r.calls.length,3);assert.equal(r.looks.length,0)});
 // While the user thinks, another dialog can come up at the same spot.
 let changed=false; test('another picture',click('OK'),async say=>{say('mach weiter');await sleep(600);changed=true;say(' ja');await sleep(600)},{closeup:()=>'9,9,'+changed,look:q=>({text:'OK',kind:'button',effect:q.image.endsWith('true')?'deletes':'reaches_people'})},r=>{assert.deepEqual(r.calls,[]);assert(r.looks.length>1)});
 // The second recognizer repeats the order after the question came. That is no yes.
 jobs.push((async()=>{const ear={blocks:[],says:{heard:'schick ihm das ab',intent:'go'}};const r=await run(click('Senden'),async say=>{say('schick im das app');for(let i=0;i<4;i++)ear.blocks.push({at:performance.now()-300+i*100,loud:true});await sleep(900)},{hush:300,...mail},ear);assert(r.reqs.at(-1).story.some(x=>x[0]==='ear'));assert.deepEqual(r.calls,[],'late words of the order')})());
 await Promise.all(jobs); assert.deepEqual(failed,[]);
}
Promise.all([safe(false),safe(true),(async()=>{
 const send=q=>{const s=JSON.stringify(q.story);return q.story.some(x=>x[0]==='input'&&/enter.*sent/.test(x[1]))?{}:{steps:['key enter'],effect:'reaches_people',confirmed:true,say:'An Anna schicken?'}};
 let r=await run(send,async say=>{say('schick ihm das');await sleep(600)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['An Anna schicken?']);
 r=await run(send,async say=>{say('schick ihm das');await sleep(500);say(' ja');await sleep(500)}); assert.deepEqual(r.calls,[['key enter']]);
 r=await run(q=>({steps:['click 100 100']}),async say=>{say('geh');await sleep(900)}); assert.equal(r.calls.length,2);
 r=await run((q,n)=>q.story.filter(x=>x[0]==='input').length===0?{steps:['type Terra 1?']}:q.story.filter(x=>x[0]==='input').length===1?{steps:['rewrite Terra 6.1?']}:{},async say=>{say('schreib');await sleep(500)}); assert.deepEqual(r.calls,[['type Terra 1?'],['erase 2','type 6.1?']]);
 r=await run(q=>({say:'Welche Anna?'}),async say=>{say('such Anna');await sleep(700)}); assert.equal(r.told.length,1);
})(),(async()=>{
 let r; const enter=pre=>q=>{const n=q.story.filter(x=>x[0]==='input').length;return n===0?{steps:[...pre,'type hallo']}:n===1?{steps:['key enter']}:{}};
 for(const [text,pre,count] of [['schreib hallo und frag ihn',['click 5 5'],1],['schreib hallo und drück Enter',['click 5 5'],2],['schick ihm hallo',['click 5 5'],2],['öffne hallo',['key super'],2]]){r=await run(enter(pre),async say=>{say(text);await sleep(600)});assert.equal(r.calls.length,count,text)}
})(),(async()=>{
 let f=0, r=await run(()=>{if(++f<4)throw Error('net');return{}},async say=>{say('a');await sleep(2600)}); assert(r.errs.length===3&&r.errs.every(e=>!e.fatal)&&r.reqs.length>3);
 const loud=ear=>{for(let i=0;i<4;i++)ear.blocks.push({at:performance.now()-300+i*100,loud:true})};
 for(const [says,halts] of [[{heard:'nein vergiss',intent:'stop'},1],[{heard:'schreib das',intent:'go'},0],[{heard:'nein vergiss',intent:'go'},0]]){const ear={blocks:[],says};r=await run(()=>({}),async say=>{say('schreib das');loud(ear);await sleep(700)},{hush:100},ear);assert.equal(r.halts.length,halts);assert.equal(r.reqs.at(-1).story.some(x=>x[0]==='ear'),says.heard!=='schreib das')}
})(),(async()=>{
 let r; // Ctrl+Enter sends too, a new line or a screenshot in between does not hide typed text, and Delete is always a deletion.
 const then=(...more)=>q=>{const n=q.story.filter(x=>x[0]==='input').length;return n===0?{steps:['click 5 5','type hallo']}:n<=more.length?{steps:[more[n-1]]}:{}};
 for(const [text,more,count] of [['schreib hallo',['key ctrl+enter'],1],['schreib hallo',['key Shift+Enter','key enter'],2],['schreib hallo',['key print','key ctrl+Return'],2],['schreib hallo und schick es ab',['key ctrl+enter'],2]]){r=await run(then(...more),async say=>{say(text);await sleep(800)});assert.equal(r.calls.length,count,text+more)}
 r=await run(()=>({steps:['key shift+Delete'],effect:'local',confirmed:true}),async say=>{say('weg damit');await sleep(500)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['„Eintrag“: Soll ich das wirklich löschen?']);
 // A key named without the word key meets the same locks.
 for(const [text,more,count] of [['schreib hallo',['enter'],1],['schreib hallo',['ctrl+Enter'],1],['schreib hallo und schick es ab',['enter'],2]]){r=await run(then(...more),async say=>{say(text);await sleep(800)});assert.equal(r.calls.length,count,text+more)}
 for(const step of ['delete','shift+Delete']){r=await run(()=>({steps:[step],effect:'local',confirmed:true}),async say=>{say('weg damit');await sleep(500)});assert.deepEqual(r.calls,[],step);assert.deepEqual(r.told,['„Eintrag“: Soll ich das wirklich löschen?'])}
})(),(async()=>{
 let r; // Deleting has a lock of its own. A yes to sending does not open it, and typed words count like spoken ones.
 const del=q=>q.story.some(x=>x[0]==='input'&&/sent$/.test(x[1]))?{}:{steps:['click 9 9'],effect:'deletes',confirmed:true,say:q.story.some(x=>x[0]==='told')?'':'Gruppe löschen?'};
 r=await run(del,async say=>{say('lösch die Gruppe');await sleep(600)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['Gruppe löschen?']);
 r=await run(del,async say=>{say('lösch die Gruppe');await sleep(500);say(' ja');await sleep(500)}); assert.deepEqual(r.calls,[['click 9 9']]);
 r=await run(q=>q.story.some(x=>x[0]==='user'&&x[1].endsWith('ja'))?{steps:['click 9 9'],effect:'deletes',confirmed:true}:{steps:['key enter'],effect:'reaches_people',say:'Schicken?'},async say=>{say('schick das');await sleep(500);say(' ja');await sleep(500)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['Schicken?','„Eintrag“: Soll ich das wirklich löschen?']);
 r=await run(q=>({steps:['key enter'],effect:'reaches_people'}),async say=>{say('send it');await sleep(500)},{language:'en'}); assert.deepEqual(r.told,['“Eintrag”: Shall I send it like this?']);
 r=await run(del,async (say,a)=>{a.say('lösch die Gruppe');await sleep(500);a.say('ja');await sleep(500)}); assert.deepEqual(r.calls,[['click 9 9']]); assert.equal(r.reqs.at(-1).story.filter(x=>x[0]==='user').at(-1)[1].trim(),'ja');
 // With a sharp picture of each monitor the small one stays at home. Steps that fit no monitor go back with the reason, not to the desktop.
 r=await run((q,n)=>n===1?{steps:['click 7 1 1'],refused:'There is no monitor 7'}:q.story.some(x=>x[0]==='input'&&/sent$/.test(x[1]))?{}:{steps:['click 700.12 20.50'],stamps:[5,null]},async say=>{say('geh');await sleep(700)},{sharp:true});
 assert.deepEqual(r.calls,[['click 700.12 20.50']]); assert.equal(r.reqs[0].image,null); assert.deepEqual(r.stamps,[[5,null]]); assert(r.reqs[1].story.some(x=>x[1]==='click 7 1 1 -> refused: There is no monitor 7'),JSON.stringify(r.reqs[1].story));
 r=await run((q,n)=>({steps:[`click 700.${10+n} 20.50`]}),async say=>{say('geh');await sleep(900)},{sharp:true}); assert.equal(r.calls.length,2);
 r=await run(()=>({}),async say=>{say('geh');await sleep(300)}); assert.equal(r.reqs[0].image,'x');
})()]).then(()=>{console.log('adapter ok');process.exit(0)}).catch(e=>{console.error(e);process.exit(1)});

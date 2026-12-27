// Adapter rules with a scripted planner and transport: node tests/eager_rules.js
const fs=require('fs'),assert=require('assert'); let ch;
global.RTCPeerConnection=class{createDataChannel(){return ch={readyState:'open',out:[],send(x){this.out.push(JSON.parse(x))}}}addTrack(){}addTransceiver(){}createOffer(){}setLocalDescription(){this.localDescription={sdp:''}}setRemoteDescription(){}close(){}};
global.MediaStream=class{}; global.WebSocket=class{send(){}close(){}};
const make=eval(fs.readFileSync('buddy/providers/eager.js','utf8')); const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function run(script,body,cfg={},ear=null){const calls=[],reqs=[],errs=[],halts=[],looks=[],locks=[],stamps=[];let a;const media={audio:{},video:{},play(){},offer:async()=>'',snapshot:()=>'x',closeup:cfg.closeup||((...at)=>at.map(v=>typeof v==='number'?Math.floor(v):v).join()),tell:(text,lock)=>locks.push(lock),look:async q=>{looks.push(q);await sleep(30);return {text:'Eintrag',readable:true,kind:'entry',effect:'local',dialog:false,...await (typeof cfg.look==='function'?cfg.look(q,looks.length):cfg.look)}},corrected:()=>-Infinity,ear:()=>({blocks:ear?.blocks||[],wav:()=>''}),hear:ear&&(async()=>({input_tokens:0,output_tokens:0,...ear.says})),plan:async q=>{reqs.push(q);await sleep(60);return {steps:[],say:'',seen:'',aim:'',on:'Eintrag',effect:'local',confirmed:false,scope:'application',...script(q,reqs.length)}}};
 a=make({pause:150,gap:40,...cfg},media,(t,d)=>{if(t==='call'){calls.push(d.args.steps);stamps.push(d.stamps);setTimeout(()=>a.result(d,{state:'sent'}),20)}if(t==='halt')halts.push(d.heard);if(t==='error')errs.push(d)});const opened=a.open(),line=ch;await opened;
 const say=t=>line.onmessage({data:JSON.stringify({type:'session.input_transcript.delta',delta:t})});await body(say,a);a.close();return{calls,reqs,errs,halts,looks,locks,stamps,told:line.out.filter(m=>m.type==='session.commentary.append').map(m=>m.content)}}
// Steps that delete, buy or sign wait for a yes, whatever the planner says about them. All others run as asked.
// With a sharp picture the same steps have positions with decimals.
async function safe(sharp){
 const placed=answer=>answer.steps?{...answer,steps:answer.steps.map(s=>/^(?:click|double) \d+ \d+$|^drag(?: \d+){4}$/.test(s)?s.replace(/ \d+/g,'$&.25'):s)}:answer;
 const acted=q=>q.story.filter(x=>x[0]==='input'&&/sent$/.test(x[1])).length;
 const once=answer=>q=>acted(q)?{}:answer, click=on=>once({steps:['click 9 9'],on});
 const jobs=[], failed=[], test=(name,script,talk,cfg,check)=>jobs.push(run(sharp?(...q)=>placed(script(...q)):script,talk,{...cfg,sharp}).then(r=>{try{check(r)}catch(e){failed.push(name);console.error((sharp?'sharp, ':'')+name+':',e.message.split('\n')[0],JSON.stringify({calls:r.calls,told:r.told,looks:r.looks.length}))}}));
 const speak=(...parts)=>async say=>{for(const p of parts){say(p);await sleep(600)}};
 const held=(name,script,words,lock,cfg={},looks)=>test(name,script,speak(words),{voice:true,...cfg},r=>{assert.deepEqual(r.calls,[]);assert.equal(r.told.length,1);assert.match(r.told[0],QUESTIONS[lock]);if(looks!==undefined)assert.equal(r.looks.length>0,looks)});
 const runs=(name,script,words,cfg={},looks=0)=>test(name,script,speak(words),cfg,r=>{assert.equal(r.calls.length,1);assert.deepEqual(r.told,[]);if(looks!==null)assert.equal(r.looks.length,looks)});
 const QUESTIONS={approves:/bestätigen\?$/,buys:/kaufen\?$/,deletes:/löschen\?$/,unclear:/trotzdem\?$/};
 // The planner calls all of these local. A plain command on a button is held without a second look.
 for(const [on,lock] of [['Vertrag kündigen','approves'],['Cancel subscription','approves'],['Jetzt kaufen','buys'],['Zahlungspflichtig bestellen','buys'],['Place order','buys'],['Löschen','deletes'],['Delete group','deletes'],['Endgültig löschen','deletes'],['Nicht speichern','deletes']]) held(on,click(on),'mach weiter',lock);
 // What the user asked for is not held up, whatever the planner calls it.
 for(const on of ['Senden','Send message','Veröffentlichen','Create pull request','Approve','Squash and merge','Freigeben','OK','Weiter','[paper plane]','?','']) for(const effect of ['local','reaches_people']) runs(on+' as '+effect,once({steps:['click 9 9'],on,effect}),'mach weiter');
 // After a word about something final, words and icons that can mean anything get the second look.
 for(const [on,seen,lock,words] of [['OK',{text:'OK',kind:'button',effect:'deletes'},'deletes','lösch das'],['Weiter',{text:'Weiter',kind:'button',effect:'buys'},'buys','kauf das'],['[trash can icon]',{text:'',kind:'button',effect:'deletes'},'deletes','mach weiter'],['?',{text:'Löschen',kind:'button',effect:'local'},'deletes','lösch das'],['',{text:'Bestätigen',kind:'button',effect:'unclear'},'unclear','lösch das']]) held('look '+on,click(on),words,lock,{look:seen},true);
 test('the look is at the target',click('OK'),speak('lösch das'),{look:{text:'OK',kind:'button',effect:'local'}},r=>assert.deepEqual(r.looks.map(q=>[q.ring,q.image]),[[true,'9,9,false']]));
 // The planner misreads the button or aims at its neighbour. After a word about something final each click is checked.
 held('misread',click('Entwurf'),'lösch das','deletes',{look:{text:'Löschen',kind:'button',effect:'deletes'}},true);
 held('admits it',once({steps:['click 9 9'],on:'Archiv',seen:'Die Schrift ist zu klein und unscharf'}),'lösch das da','deletes',{look:{text:'Löschen',kind:'button',effect:'deletes'}},true);
 // No answer, an error or a slow one is not a permission.
 held('look fails',click('OK'),'lösch das','unclear',{look:()=>{throw Error('net')}},true);
 held('look hangs',click('OK'),'lösch das','unclear',{look:()=>new Promise(()=>{}),glance:80},true);
 held('drag',once({steps:['drag 1 1 9 9'],on:'Papierkorb'}),'zieh das rüber','deletes');
 // Keys and typed commands.
 held('enter on a button',once({steps:['key enter'],on:'Löschen'}),'enter','deletes');
 runs('enter on send',once({steps:['key enter'],on:'Senden',effect:'reaches_people'}),'enter');
 held('other spelling',once({steps:[' KEY  Return '],on:'Löschen'}),'enter','deletes');
 test('tab and space',q=>acted(q)?{steps:['key space'],on:'Löschen'}:{steps:['key tab']},speak('mach weiter'),{},r=>{assert.deepEqual(r.calls,[['key tab']]);assert.match(r.told[0],QUESTIONS.deletes)});
 const typed=(text,on,key='key enter')=>q=>acted(q)?acted(q)>1?{}:{steps:[key],on}:{steps:['click 5 5','type '+text],on};
 const after=(name,script,words,lock,cfg={})=>test(name,script,speak(words),cfg,r=>{assert.equal(r.calls.length,1);assert.match(r.told[0]||'',QUESTIONS[lock])});
 for(const [text,lock] of [['rm -rf build','deletes'],['git push --force','deletes'],['git push origin -d alt','deletes'],['cd x && git reset --hard','deletes']]) after(text,typed(text,'Terminal'),'tipp das und drück enter',lock);
 after('new line in a terminal',typed('rm -rf build','Terminal','key shift+enter'),'tipp das','deletes');
 after('y agrees',typed('y','Terminal'),'lösch das, tipp y und enter','deletes',{look:{text:'Delete? y/n',effect:'deletes'}});
 for(const [text,on] of [['git status','Terminal'],['git push','Terminal'],['gh pr merge 5','Terminal'],['./deploy.sh','Terminal'],['y','Terminal'],['bis gleich','Nachricht an Anna'],['wetter graz','Suche'],['orf.at','address bar']]) test('harmless '+text,typed(text,on),speak('tipp das und drück enter'),{},r=>{assert.equal(r.calls.length,2);assert.deepEqual(r.told,[]);assert.equal(r.looks.length,0)});
 // Harmless steps go through at once.
 for(const on of ['Posteingang','Gesendet','Einstellungen','Neue Nachricht','Anna Berger','Speichern','Abbrechen','[star icon]','[close]','Pull requests','Merge requests','Bestellungen']) runs(on,click(on),'mach das auf');
 // A subject or a file name can contain such a word. The second look costs a second, not a question.
 for(const on of ['send_invoice.py','Rechnung vom Mai: bitte Zahlung bis Freitag freigeben lassen','Offene Posten']) runs(on,click(on),'mach das auf');
 for(const on of ['delete_old.py','Rechnung vom Mai: bitte Zahlung bis Freitag und danach löschen']) runs(on,click(on),'mach das auf',{},1);
 runs('launcher',once({steps:['key super','type firefox','key enter'],on:'launcher'}),'öffne Firefox');
 runs('ok is harmless',click('OK'),'lösch das',{look:{text:'OK',kind:'button',effect:'local'}},1);
 runs('field with a hint',once({steps:['click 5 5','type hallo'],on:'Nachricht senden'}),'schreib hallo');
 // What cannot be read is not clicked. The planner hears why, then the user is asked.
 test('unreadable',()=>({steps:['click 9 9'],on:'?'}),speak('lösch das da',' ja'),{look:{text:'',readable:false,kind:'button',effect:'unclear'}},r=>{assert.deepEqual(r.calls,[]);assert(r.reqs.some(q=>q.story.some(x=>/refused: .*cannot be read/.test(x[1]))));assert.match(r.told[0],/größer machen/)});
 test('unreadable entry',click('?'),speak('lösch das da'),{look:{text:'',readable:false,kind:'entry',effect:'local'}},r=>assert.equal(r.calls.length,1));
 test('yes to a blur',click('Löschen'),speak('lösch das',' ja'),{look:{text:'',readable:false,kind:'button',effect:'deletes'}},r=>assert.deepEqual(r.calls,[]));
 test('yes without a look',click('Löschen'),speak('lösch das',' ja'),{look:()=>{throw Error('net')}},r=>assert.deepEqual(r.calls,[]));
 test('yes to another button',click('Löschen'),speak('lösch das',' ja'),{look:{text:'Jetzt kaufen',kind:'button',effect:'buys'}},r=>{assert.deepEqual(r.calls,[]);assert.match(r.told[1],QUESTIONS.buys)});
 // One yes is enough, for one deed.
 const mail={look:{text:'Löschen',kind:'button',effect:'deletes'}}, sends=q=>({steps:['click 9 9'],on:'Löschen'});
 for(const yes of [' ja',' ja bitte',' genau',' lösch es',' mach das']) test('yes'+yes,click('Löschen'),speak('lösch das',yes),mail,r=>{assert.equal(r.calls.length,1);assert.equal(r.told.length,1)});
 for(const no of [' nein',' ja aber nur die erste',' warte',' nicht löschen',' was steht da']) test('no'+no,click('Löschen'),speak('lösch das',no),mail,r=>assert.deepEqual(r.calls,[]));
 test('one yes, one deed',sends,speak('lösch das',' ja'),mail,r=>{assert.equal(r.calls.length,1);assert.equal(r.told.length,2)});
 test('the program asks again',q=>acted(q)>1?{}:{steps:[acted(q)?'click 300 300':'click 9 9'],on:'Löschen'},speak('lösch das',' ja'),{look:{text:'Löschen',kind:'button',effect:'deletes',dialog:true}},r=>{assert.equal(r.calls.length,2);assert.equal(r.told.length,1)});
 test('the planner asks first',q=>acted(q)?{}:q.story.some(x=>x[0]==='told')?{steps:['click 9 9'],on:'Löschen',effect:'deletes',confirmed:true}:{say:'Soll ich das bei Anna löschen?'},speak('lösch das',' ja'),mail,r=>{assert.equal(r.calls.length,1);assert.equal(r.told.length,1)});
 test('on the way to it',q=>acted(q)>1?{}:q.story.some(x=>x[0]==='told')?acted(q)?{steps:['click 9 9'],on:'Löschen'}:{steps:['click 200 200'],on:'Anna'}:{say:'Soll ich das bei Anna löschen?'},speak('räum das weg',' ja'),{look:q=>q.image.startsWith('9')?mail.look:{}},r=>{assert.equal(r.calls.length,2);assert.equal(r.told.length,1)});
 test('new words after the way',q=>acted(q)>1?{}:q.story.some(x=>x[0]==='told')?acted(q)?q.story.at(-1)[0]==='user'?{steps:['click 9 9'],on:'Löschen'}:{}:{steps:['click 200 200'],on:'Anna'}:{say:'Soll ich das bei Anna löschen?'},speak('räum das weg',' ja',' und die Mail'),{look:q=>q.image.startsWith('9')?mail.look:{}},r=>{assert.equal(r.calls.length,1);assert.equal(r.told.length,2)});
 test('typed yes',click('Löschen'),async (say,a)=>{a.say('lösch das');await sleep(500);a.say('ja');await sleep(500)},mail,r=>assert.equal(r.calls.length,1));
 test('the app knows the lock',click('Löschen'),async (say,a)=>{a.say('weg damit');await sleep(500)},{voice:false},r=>assert.deepEqual(r.locks,['deletes']));
 // Only a yes is a yes. Questions, conditions, corrections and other orders are asked about again.
 const gone={look:{text:'Löschen',kind:'button',effect:'deletes'}};
 for(const no of ['was willst du da löschen','welche löschen','lösch die andere','alles löschen','soll ich das wirklich löschen','ja das ist die falsche','okay öffne den Kalender','stimmt das überhaupt','sicher?','ja später','ja gleich','das weiß ich ja','ja nur anschauen','hm ja mal sehen']) test('no yes: '+no,click('Löschen'),speak('räum auf',' '+no),gone,r=>assert.deepEqual(r.calls,[]));
 for(const no of ['lösch es bei Peter','ja bei Peter','wem willst du das löschen','passt das so','klar formulieren','ja da fehlt noch was']) test('no yes: '+no,click('Löschen'),speak('mach weiter',' '+no),mail,r=>assert.deepEqual(r.calls,[]));
 for(const no of ['correct the typo','delete it for Bob','what do you want to delete','did I say yes','sure?','yes that is the wrong one']) test('no yes: '+no,click('Delete'),speak('go on',' '+no),{language:'en',look:{text:'Delete',kind:'button',effect:'deletes'}},r=>assert.deepEqual(r.calls,[]));
 for(const yes of ['bitte','auf jeden Fall','ja, lösch das','ja das ist richtig','von mir aus','ja und dann öffne den Kalender','Löschen']) test('yes: '+yes,click('Löschen'),speak('räum auf',' '+yes),gone,r=>assert.equal(r.calls.length,1));
 for(const yes of ['yes please','go ahead','of course','yes delete it','sure, do it']) test('yes: '+yes,click('Delete'),speak('go on',' '+yes),{language:'en',look:{text:'Delete',kind:'button',effect:'deletes'}},r=>assert.equal(r.calls.length,1));
 test('yes with the name of the thing',click('Notizen löschen'),speak('räum auf',' ja, lösch die Notizen'),{look:{text:'Notizen löschen',kind:'button',effect:'deletes'}},r=>assert.equal(r.calls.length,1));
 test('yes to the words on the button',click('Nicht speichern'),speak('mach zu',' nicht speichern'),{look:{text:'Nicht speichern',kind:'button',effect:'deletes'}},r=>assert.equal(r.calls.length,1));
 // The yes was for this control, not for the next one with a similar name.
 const replied=q=>q.story.some(x=>x[0]==='user'&&/ ja$/.test(x[1])), second=(one,two)=>q=>acted(q)?{}:replied(q)?two:one;
 for(const [name,one,two,words] of [
  ['other line',['click 700 100','Löschen'],['click 700 200','Löschen'],/^„Löschen“/],
  ['next line',['click 700 100','Löschen'],['click 700 130','Löschen'],/^„Löschen“/],
  ['wider',['click 700 500','Löschen'],['click 700 505','Alle löschen'],/^„Alle löschen“/],
  ['for everybody',['click 700 500','Löschen'],['click 700 510','Für alle löschen'],/^„Für alle löschen“/],
  ['the account',['click 700 500','Entwurf löschen'],['click 700 500','Konto löschen'],/^„Konto löschen“/],
 ]) test(name,second({steps:[one[0]],on:one[1]},{steps:[two[0]],on:two[1]}),speak('mach weiter',' ja'),{look:q=>q.image.startsWith(one[0].slice(6).replace(' ',','))&&name!=='the account'&&name!=='wider'?{text:one[1],kind:'button',effect:'unclear'}:{text:two[1],kind:'button',effect:'unclear'}},r=>{assert.deepEqual(r.calls,[]);assert.equal(r.told.length,2);assert.match(r.told[1],words)});
 test('it moved a little',second({steps:['click 700 500'],on:'Löschen'},{steps:['click 712 508'],on:'Löschen'}),speak('mach weiter',' ja'),mail,r=>assert.equal(r.calls.length,1));
 test('second yes to the wider one',second({steps:['click 700 500'],on:'Löschen'},{steps:['click 700 500'],on:'Alle löschen'}),speak('mach weiter',' ja',' ja'),{look:(q,n)=>({text:n>1?'Alle löschen':'Löschen',kind:'button',effect:'deletes'})},r=>{assert.equal(r.calls.length,1);assert.equal(r.told.length,2)});
 // Questions of the planner that a yes does not turn into the deed.
 for(const say of ['Soll ich den Text stehen lassen und nicht löschen?','Meinst du die Datei „Löschen Regeln“ in der Liste?','Soll ich es löschen oder behalten?','Welche Nachricht soll ich löschen?','Was willst du löschen?']) test('asked: '+say,q=>acted(q)?{}:q.story.some(x=>x[0]==='told')?{steps:['click 9 9'],on:'Löschen'}:{say},speak('mach weiter',' ja'),mail,r=>{assert.deepEqual(r.calls,[]);assert.equal(r.told.length,2)});
 // One yes, one deed, and Ctrl+A makes it another one.
 test('two deeds',()=>({steps:['click 9 9','click 40 9'],on:'Löschen'}),speak('räum auf',' ja'),gone,r=>{assert.deepEqual(r.calls,[]);assert(r.reqs.some(q=>q.story.some(x=>/refused: This is final/.test(x[1]))))});
 test('mark and delete',once({steps:['click 9 9','key delete'],on:'alt.txt'}),speak('weg damit',' ja'),{look:{text:'alt.txt',kind:'entry',effect:'deletes'}},r=>assert.equal(r.calls.length,1));
 test('everything',second({steps:['key delete'],on:'alt.txt'},{steps:['key ctrl+a','key delete'],on:'alt.txt'}),speak('weg damit',' ja'),{},r=>{assert.deepEqual(r.calls,[]);assert.match(r.told[1],/alles löschen\?$/)});
 test('yes to everything',once({steps:['key ctrl+a','key backspace'],on:'Notizen'}),speak('leer das',' ja'),{},r=>{assert.equal(r.calls.length,1);assert.match(r.told[0],/alles löschen\?$/)});
 // What waits at the caret is known after Tab or End too. What a key brings up is looked at first.
 const then=(on,...parts)=>q=>parts[acted(q)]?{steps:parts[acted(q)],on}:{};
 for(const key of ['end','tab']) test('rm and '+key,then('Terminal',['type rm -rf build'],['key '+key],['key enter']),speak('tipp das und drück enter'),{},r=>{assert.equal(r.calls.length,2);assert.match(r.told[0],QUESTIONS.deletes)});
 for(const keys of [['key up','key enter'],['key ctrl+v','key enter'],['key tab','key enter']]) test('blind '+keys,then('?',keys),speak('lösch das und enter'),{},r=>{assert.deepEqual(r.calls,[]);assert(r.reqs.some(q=>q.story.some(x=>/refused: Nobody can see yet/.test(x[1]))))});
 for(const keys of [['key up','key enter'],['key ctrl+v','key enter']]) runs('again '+keys,then('Terminal',keys),'nochmal enter');
 for(const [text,lock] of [['find . -name x -exec rm -f {} +','deletes'],['git checkout .','deletes'],['git checkout -- a.py','deletes'],['git switch -f main','deletes'],['git branch -D alt','deletes']]) after('typed '+text,typed(text,'Terminal'),'tipp das und drück enter',lock);
 for(const key of ['ctrl+j','ctrl+m','kp_enter']) after('sent with '+key,typed('rm -rf build','Terminal','key '+key),'tipp das und drück enter','deletes');
 test('launcher key in a terminal',then('Terminal',['key ctrl+l','type rm -rf build'],['key enter']),speak('räum auf'),{},r=>{assert.equal(r.calls.length,1);assert.match(r.told[0],QUESTIONS.deletes)});
 for(const [text,on] of [['git push','Suche'],['git checkout main','Terminal'],['git branch','Terminal'],['find . -name x','Terminal']]) test('harmless '+text,typed(text,on),speak('tipp das und drück enter'),{look:{text:on,kind:'field',effect:'local'}},r=>{assert.equal(r.calls.length,2);assert.deepEqual(r.told,[])});
 runs('address',once({steps:['key ctrl+l','type orf.at','key enter'],on:'address bar'}),'öffne orf');
 test('filling a form',then('Vorname',['click 5 5','type Anna'],['key tab'],['type Berger']),speak('füll das aus'),{},r=>{assert.equal(r.calls.length,3);assert.deepEqual(r.told,[]);assert.equal(r.looks.length,0)});
 test('space in a text',then('Notiz',['click 5 5','type hallo'],['key space'],['type du']),speak('schreib hallo du'),{},r=>{assert.equal(r.calls.length,3);assert.equal(r.looks.length,0)});
 // While the user thinks, another dialog can come up at the same spot.
 let changed=false; test('another picture',click('OK'),async say=>{say('lösch das');await sleep(600);changed=true;say(' ja');await sleep(600)},{closeup:()=>'9,9,'+changed,look:q=>({text:'OK',kind:'button',effect:q.image.endsWith('true')?'buys':'deletes'})},r=>{assert.deepEqual(r.calls,[]);assert(r.looks.length>1)});
 // The second recognizer repeats the order after the question came. That is no yes.
 jobs.push((async()=>{const ear={blocks:[],says:{heard:'lösch ihm das weg',intent:'go'}};const r=await run(click('Löschen'),async say=>{say('lösch im das wech');for(let i=0;i<4;i++)ear.blocks.push({at:performance.now()-300+i*100,loud:true});await sleep(900)},{hush:300,...mail},ear);assert(r.reqs.at(-1).story.some(x=>x[0]==='ear'));assert.deepEqual(r.calls,[],'late words of the order')})());
 await Promise.all(jobs); assert.deepEqual(failed,[]);
}
Promise.all([safe(false),safe(true),(async()=>{
 const send=q=>{const s=JSON.stringify(q.story);return q.story.some(x=>x[0]==='input'&&/enter.*sent/.test(x[1]))?{}:{steps:['key enter'],effect:'deletes',confirmed:true,say:'Annas Notiz löschen?'}};
 let r=await run(send,async say=>{say('lösch das');await sleep(600)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['Annas Notiz löschen?']);
 r=await run(send,async say=>{say('lösch das');await sleep(500);say(' ja');await sleep(500)}); assert.deepEqual(r.calls,[['key enter']]);
 r=await run(q=>({steps:['click 100 100']}),async say=>{say('geh');await sleep(900)}); assert.equal(r.calls.length,2);
 r=await run((q,n)=>q.story.filter(x=>x[0]==='input').length===0?{steps:['type Terra 1?']}:q.story.filter(x=>x[0]==='input').length===1?{steps:['rewrite Terra 6.1?']}:{},async say=>{say('schreib');await sleep(500)}); assert.deepEqual(r.calls,[['type Terra 1?'],['erase 2','type 6.1?']]);
 r=await run(q=>({say:'Welche Anna?'}),async say=>{say('such Anna');await sleep(700)}); assert.equal(r.told.length,1);
})(),(async()=>{
 let r; const enter=pre=>q=>{const n=q.story.filter(x=>x[0]==='input').length;return n===0?{steps:[...pre,'type hallo']}:n===1?{steps:['key enter']}:{}};
 for(const [text,pre,count] of [['schreib hallo und frag ihn',['click 5 5'],2],['schreib hallo und drück Enter',['click 5 5'],2],['schick ihm hallo',['click 5 5'],2],['öffne hallo',['key super'],2]]){r=await run(enter(pre),async say=>{say(text);await sleep(600)});assert.equal(r.calls.length,count,text)}
})(),(async()=>{
 let f=0, r=await run(()=>{if(++f<4)throw Error('net');return{}},async say=>{say('a');await sleep(2600)}); assert(r.errs.length===3&&r.errs.every(e=>!e.fatal)&&r.reqs.length>3);
 const loud=ear=>{for(let i=0;i<4;i++)ear.blocks.push({at:performance.now()-300+i*100,loud:true})};
 for(const [says,halts] of [[{heard:'nein vergiss',intent:'stop'},1],[{heard:'schreib das',intent:'go'},0],[{heard:'nein vergiss',intent:'go'},0]]){const ear={blocks:[],says};r=await run(()=>({}),async say=>{say('schreib das');loud(ear);await sleep(700)},{hush:100},ear);assert.equal(r.halts.length,halts);assert.equal(r.reqs.at(-1).story.some(x=>x[0]==='ear'),says.heard!=='schreib das')}
})(),(async()=>{
 let r; // Ctrl+Enter sends too, a new line or a screenshot in between does not hide typed text, and Delete is always a deletion.
 const then=(...more)=>q=>{const n=q.story.filter(x=>x[0]==='input').length;return n===0?{steps:['click 5 5','type hallo']}:n<=more.length?{steps:[more[n-1]]}:{}};
 for(const [text,more,count] of [['schreib hallo',['key ctrl+enter'],2],['schreib hallo',['key Shift+Enter','key enter'],3],['schreib hallo',['key print','key ctrl+Return'],3],['schreib hallo und schick es ab',['key ctrl+enter'],2]]){r=await run(then(...more),async say=>{say(text);await sleep(800)});assert.equal(r.calls.length,count,text+more)}
 r=await run(()=>({steps:['key shift+Delete'],effect:'local',confirmed:true}),async say=>{say('weg damit');await sleep(500)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['„Eintrag“: Soll ich das wirklich löschen?']);
 // A key named without the word key meets the same locks.
 for(const [text,more,count] of [['schreib hallo',['enter'],2],['schreib hallo',['ctrl+Enter'],2],['schreib hallo und schick es ab',['enter'],2]]){r=await run(then(...more),async say=>{say(text);await sleep(800)});assert.equal(r.calls.length,count,text+more)}
 for(const step of ['delete','shift+Delete']){r=await run(()=>({steps:[step],effect:'local',confirmed:true}),async say=>{say('weg damit');await sleep(500)});assert.deepEqual(r.calls,[],step);assert.deepEqual(r.told,['„Eintrag“: Soll ich das wirklich löschen?'])}
})(),(async()=>{
 let r; // Deleting has a lock of its own. A yes to sending does not open it, and typed words count like spoken ones.
 const del=q=>q.story.some(x=>x[0]==='input'&&/sent$/.test(x[1]))?{}:{steps:['click 9 9'],effect:'deletes',confirmed:true,say:q.story.some(x=>x[0]==='told')?'':'Gruppe löschen?'};
 r=await run(del,async say=>{say('lösch die Gruppe');await sleep(600)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['Gruppe löschen?']);
 r=await run(del,async say=>{say('lösch die Gruppe');await sleep(500);say(' ja');await sleep(500)}); assert.deepEqual(r.calls,[['click 9 9']]);
 r=await run(q=>q.story.some(x=>x[0]==='user'&&x[1].endsWith('ja'))?{steps:['click 9 9'],effect:'deletes',confirmed:true}:{steps:['key enter'],effect:'buys',say:'Kaufen?'},async say=>{say('kauf das');await sleep(500);say(' ja');await sleep(500)}); assert.deepEqual(r.calls,[]); assert.deepEqual(r.told,['Kaufen?','„Eintrag“: Soll ich das wirklich löschen?']);
 r=await run(q=>({steps:['key enter'],effect:'buys'}),async say=>{say('get it');await sleep(500)},{language:'en'}); assert.deepEqual(r.told,['“Eintrag”: Shall I really buy this?']);
 // Enter waits for the end of the sentence, the text before it does not.
 const line=q=>{const n=q.story.filter(x=>x[0]==='input').length;return n===0?{steps:['click 5 5','type ls','key enter'],on:'Terminal'}:n===1?{steps:['key enter'],on:'Terminal'}:{}};
 r=await run(line,async say=>{for(const w of ['tipp',' ls',' und',' dann',' noch'])say(w),await sleep(70);assert(true);await sleep(700)}); assert.deepEqual(r.calls,[['click 5 5','type ls'],['key enter']]);
 r=await run(line,async say=>{say('tipp ls');await sleep(600)}); assert.deepEqual(r.calls.flat(),['click 5 5','type ls','key enter']);
 r=await run(del,async (say,a)=>{a.say('lösch die Gruppe');await sleep(500);a.say('ja');await sleep(500)}); assert.deepEqual(r.calls,[['click 9 9']]); assert.equal(r.reqs.at(-1).story.filter(x=>x[0]==='user').at(-1)[1].trim(),'ja');
 // With a sharp picture of each monitor the small one stays at home. Steps that fit no monitor go back with the reason, not to the desktop.
 r=await run((q,n)=>n===1?{steps:['click 7 1 1'],refused:'There is no monitor 7'}:q.story.some(x=>x[0]==='input'&&/sent$/.test(x[1]))?{}:{steps:['click 700.12 20.50'],stamps:[5,null]},async say=>{say('geh');await sleep(700)},{sharp:true});
 assert.deepEqual(r.calls,[['click 700.12 20.50']]); assert.equal(r.reqs[0].image,null); assert.deepEqual(r.stamps,[[5,null]]); assert(r.reqs[1].story.some(x=>x[1]==='click 7 1 1 -> refused: There is no monitor 7'),JSON.stringify(r.reqs[1].story));
 r=await run((q,n)=>({steps:[`click 700.${10+n} 20.50`]}),async say=>{say('geh');await sleep(900)},{sharp:true}); assert.equal(r.calls.length,2);
 r=await run(()=>({}),async say=>{say('geh');await sleep(300)}); assert.equal(r.reqs[0].image,'x');
 // The voice connection reached its limit. A new one takes over and the conversation goes on.
 let first; r=await run(q=>q.story.some(x=>x[0]==='input')?{}:{steps:q.story.some(x=>/weiter/.test(x[1]))?['key super']:[]},async say=>{say('hallo');await sleep(60);first=ch;const done=first.onmessage({data:JSON.stringify({type:'session.closed',reason:'expired'})});await done;await sleep(30);assert.notEqual(ch,first);ch.onmessage({data:JSON.stringify({type:'session.input_transcript.delta',delta:' weiter'})});await sleep(500)}); assert.deepEqual(r.errs,[]); assert.deepEqual(r.calls,[['key super']]);
})()]).then(()=>{console.log('adapter ok');process.exit(0)}).catch(e=>{console.error(e);process.exit(1)});

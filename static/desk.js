'use strict'
let state,selected,mode='reply',filter='',offset=0,searchTimer,sequence=0,opening=0
function authorize(token){
  credentials={Authorization:'Bearer '+token}
  sessionStorage.setItem('desk',token)
}
submit('login',async(fields,form)=>{
  form.reset()
  authorize((await api('login',fields)).token)
  await load()
})
$('logout').onclick=async()=>{
  try{await api('logout',{})}finally{sessionStorage.removeItem('desk');location.reload()}
}
function manage(on){
  $('manage').hidden=!on;$('workspace').hidden=on
  $('inbox').classList.toggle('active',!on);$('settings').classList.toggle('active',on)
}
$('settings').onclick=()=>manage(true)
$('inbox').onclick=()=>manage(false)
options('status',statuses);options('priority',priorities)
const late=t=>t.waiting_since&&Date.now()/1000-t.waiting_since>state.hours*3600
const staffName=id=>state.agents.find(a=>a.id===id)?.name||'Без исполнителя'
function drawList(){
  const filters=$('filters'),list=$('queue')
  filters.replaceChildren();list.replaceChildren()
  const total=Object.values(state.counts).reduce((a,b)=>a+b,0)
  for(const [key,name] of Object.entries({'':'Все',...statuses})){
    const b=button(name,()=>{filter=key;load(0)},key===filter?'active':'')
    b.append(el('b',key?(state.counts[key]||0):total));filters.append(b)
  }
  for(const t of state.items){
    const row=button('',()=>openTicket(t.id),'ticket'+(t.id===selected?.id?' selected':''))
    const top=el('div','','bar')
    top.append(el('small','#'+t.id+' · '+date(t.updated)),el('span',statuses[t.status],'pill '+t.status))
    row.append(top,el('strong',t.subject),el('small',t.name+' · '+staffName(t.agent)))
    if(t.priority!=='normal'||late(t))row.append(el('small',[late(t)?'Ответ просрочен':'',t.priority!=='normal'?priorities[t.priority]+' приоритет':''].filter(Boolean).join(' · '),'bz-warning'))
    list.append(row)
  }
  if(!state.items.length)list.append(el('p',total?'Нет совпадений':'Пока нет обращений','pad'))
  $('prev').hidden=!offset;$('next').hidden=!state.more
}
async function load(n=offset){
  const step=++sequence
  const params=new URLSearchParams({q:$('query').value,offset:n})
  if(filter)params.set('status',filter)
  if($('owner').value)params.set('agent',$('owner').value)
  const data=await api('v1/queue?'+params)
  if(step!==sequence)return
  state=data;offset=n
  $('version').textContent='v'+state.version;$('who').textContent=state.user.name
  $('login').hidden=true;$('app').hidden=false
  const owner=$('owner').value
  $('owner').replaceChildren(new Option('Все исполнители',''),new Option('Без исполнителя','0'),
    ...state.agents.map(a=>new Option(a.name,a.id)))
  $('owner').value=owner
  $('preset').replaceChildren(new Option('Вставить шаблон',''),...state.snippets.map(s=>new Option(s.title,s.id)))
  drawList();drawSettings()
}
$('owner').onchange=()=>load(0)
$('query').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>load(0),250)}
$('prev').onclick=()=>load(Math.max(0,offset-40))
$('next').onclick=()=>load(offset+40)
$('refresh').onclick=async()=>{await load();if(selected)await openTicket(selected.id,false)}
$('back').onclick=()=>$('rail').scrollIntoView()
function setMode(kind){
  mode=kind
  const note=kind==='note'
  $('reply').classList.toggle('private',note)
  $('note').classList.toggle('active',note);$('public').classList.toggle('active',!note)
  $('message').placeholder=note?'Видно только команде':'Ответ появится на странице клиента'
  $('send').textContent=note?'Добавить заметку':'Отправить ответ'
}
function changeMode(kind){
  if(mode===kind)return
  if(($('message').value||$('file').value)&&!confirm('Очистить черновик при смене режима?'))return
  $('reply').reset();setMode(kind)
}
$('public').onclick=()=>changeMode('reply')
$('note').onclick=()=>changeMode('note')
$('preset').onchange=()=>{
  const text=state.snippets.find(s=>s.id===Number($('preset').value))?.body
  if(text){
    const area=$('message');area.setRangeText(text,area.selectionStart,area.selectionEnd,'end');area.focus()
    $('preset').value=''
  }
}
function draw(t){
  selected=t;$('updates').hidden=true
  $('empty').hidden=true;$('detail').hidden=false
  const elapsed=t.first_reply?'Первый ответ за '+Math.ceil((t.first_reply-t.created)/60)+' мин':'Первого ответа пока нет'
  $('ticket').textContent='#'+t.id+' · '+date(t.created)+' · '+elapsed+(late(t)?' · Ответ просрочен':'')
  $('subject').textContent=t.subject
  $('client').textContent=[t.name,t.contact].filter(Boolean).join(' · ')
  $('agent').replaceChildren(new Option('Не назначен',''),...state.agents.filter(a=>a.active||a.id===t.agent).map(a=>new Option(a.name,a.id)))
  for(const key of ['agent','category','status','priority'])$(key).value=t[key]||''
  thread(t,true);drawList()
}
function changed(){
  return selected&&['agent','category','status','priority'].some(k=>$(k).value!==String(selected[k]||''))
}
async function openTicket(id,scroll=true){
  if($('reply').inert||$('properties').inert)return
  const step=++opening,t=await api('v1/tickets/'+id)
  if(step!==opening||$('reply').inert||$('properties').inert)return
  if(changed()&&!confirm('Сбросить несохранённые изменения свойств обращения?'))return
  if(selected?.id!==id){
    if(($('message').value||$('file').value)&&!confirm('Перейти к другой заявке и сбросить черновик?'))return
    $('reply').reset();setMode('reply')
  }
  draw(t)
  if(scroll&&innerWidth<900)$('card').scrollIntoView()
}
submit('properties',async()=>{
  const current=selected
  const data=await api('v1/tickets/'+current.id,{rev:current.rev,status:$('status').value,
    priority:$('priority').value,category:$('category').value,agent:Number($('agent').value)||null})
  draw(data);notice('Изменения сохранены');await load()
})
submit('reply',async(_,form)=>{
  if(changed())return notice('Сначала сохраните свойства обращения')
  const current=selected
  const data=await api('v1/tickets/'+current.id+'/messages',{rev:current.rev,kind:mode,...await message()})
  form.reset();setMode('reply');draw(data);await load()
})
function drawSettings(){
  const admin=state.user.id===1
  $('addAgent').hidden=$('addSnippet').hidden=!admin
  $('team').replaceChildren();$('snippets').replaceChildren()
  for(const a of state.agents){
    const row=el('div','','bar member')
    row.append(el('span',a.name+' · '+a.login))
    if(!a.active)row.append(el('small','Отключён'))
    else if(admin&&a.id!==1)row.append(button('Отключить',async()=>{
      if(!confirm('Отключить сотрудника и снять его с открытых обращений?'))return
      await api('v1/agents/'+a.id+'/disable',{});await load()
    }))
    $('team').append(row)
  }
  for(const s of state.snippets){
    const d=el('details','')
    d.append(el('summary',s.title+(s.public?' · В виджете':' · Команда')),el('p',s.body,'text'))
    if(admin)d.append(button('Удалить',async()=>{
      if(!confirm('Удалить ответ?'))return
      await api('v1/snippets/'+s.id+'/delete',{});await load()
    }))
    $('snippets').append(d)
  }
}
submit('addAgent',async(fields,form)=>{await api('v1/agents',fields);form.reset();await load()})
submit('addSnippet',async(fields,form)=>{await api('v1/snippets',{...fields,public:!!fields.public});form.reset();await load()})
manage(false)
const stored=sessionStorage.getItem('desk')
if(stored){authorize(stored);load()}else $('login').hidden=false
$('updates').onclick=()=>openTicket(selected.id,false)
async function poll(){
  if(!state||document.hidden||!$('manage').hidden)return
  await load()
  const current=selected,step=opening
  if(!current)return
  const ticket=await api('v1/tickets/'+current.id)
  if(selected!==current||ticket.rev<=current.rev||step!==opening)return
  if(changed()||$('reply').inert||$('properties').inert||$('message').value||$('file').value){
    $('updates').hidden=false
  }else draw(ticket)
}
setInterval(()=>poll().catch(()=>{}),20000)

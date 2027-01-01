'use strict'
let realtime,state,selected,mode='reply',filter='',offset=0,searchTimer,sequence=0,opening=0
function authorize(token){
  credentials={Authorization:'Bearer '+token}
  sessionStorage.setItem('desk',token)
}
submit('login',async(fields,form)=>{
  form.reset()
  authorize((await api('login',fields)).token)
  await startup()
})
$('logout').onclick=async()=>{
  try{await api('logout',{})}finally{sessionStorage.removeItem('desk');location.reload()}
}
function manage(on){
  $('report').hidden=true;$('reports').classList.remove('active')
  realtime?.watch(on?null:selected?.id||null)
  if(!on)realtime?.update()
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
    if(t.unread)row.append(el('small','Новых сообщений · '+t.unread,'unread'))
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
  $('reports').hidden=data.user.id!==1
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
  if(selected?.id!==t.id)$('audit').open=false
  realtime?.watch(t.id)
  connections(t)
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
if(stored){authorize(stored);startup()}else $('login').hidden=false
$('updates').onclick=()=>openTicket(selected.id,false)
async function poll(){
  if(!state)return
  await load()
  const current=selected,step=opening
  if(!current||$('workspace').hidden)return
  const ticket=await api('v1/tickets/'+current.id)
  if(selected!==current||ticket.rev<current.rev||step!==opening)return
  if($('reply').inert||$('properties').inert){
    setTimeout(()=>realtime?.update(),500)
    return
  }
  if(changed()){
    if(ticket.rev>current.rev)$('updates').hidden=false
    thread(ticket,true)
  }else if(ticket.rev!==current.rev||ticket.teamRead!==current.teamRead||ticket.customerRead!==current.customerRead||ticket.order!==current.order){
    draw(ticket)
  }
}
$('message').oninput=()=>{if(mode==='reply'&&$('message').value)realtime?.type()}
async function startup(){
  await load()
  realtime=liveChat({team:true,root:$('workspace'),hello:()=>({token:sessionStorage.getItem('desk')}),refresh:poll})
  const tid=location.hash.match(/^#ticket=(\d+)$/)?.[1]
  if(tid)await openTicket(Number(tid))
}
const actions={created:'Обращение создано',customer:'Сообщение клиента',reply:'Ответ клиенту',note:'Внутренняя заметка',closed:'Закрытие',update:'Изменение',agent:'Добавлен оператор',disable:'Отключён оператор',snippet:'Добавлен шаблон',delete:'Удалён шаблон',sync:'Импорт Forms',link:'Новая личная ссылка',unlinked:'Связь с CRM удалена',linked:'Привязка CRM',stage:'Этап CRM',export:'Запрос заказа CRM',retry:'Повторная отправка'}
const stages={new:'Новый',active:'В работе',done:'Выполнен',cancelled:'Отменён'}
function historyRows(target,events){
  target.replaceChildren()
  for(const event of events){
    let info=event.detail
    if(info&&['closed','update'].includes(event.action)){
      const fields=JSON.parse(info)
      info=Object.entries(fields).map(([k,v])=>k==='agent'?staffName(v):statuses[v]||priorities[v]||categories[v]||v).join(' · ')
    }
    const row=el('div','','event')
    if(event.ticket&&target.id==='journal')row.append(button('#'+event.ticket,async()=>{
      manage(false);await load();await openTicket(event.ticket)
    }))
    row.append(el('span',actions[event.action]||event.action),el('small',date(event.created)+' · '+event.actor))
    if(info)row.append(el('small',event.action==='stage'?stages[info]||info:info))
    target.append(row)
  }
  if(!events.length)target.append(el('p','Записей пока нет'))
}
function connections(t){
  const box=$('connections')
  box.replaceChildren()
  const src={flow:'Bazaltix Flow · сценарий',monitor:'Bazaltix Monitor · автоматическое обращение',telegram:'Telegram · текстовый чат',forms:'Bazaltix Forms',widget:'Виджет'}
  box.append(el('small',src[t.source]))
  historyRows($('history'),t.history)
  if(t.source==='forms'){
    box.append(button('Ссылка клиенту',async()=>{
      if(!confirm('Создать личную ссылку? Предыдущая ссылка перестанет работать. Передайте новую клиенту вручную.'))return
      const result=await api('v1/tickets/'+t.id+'/link',{})
      prompt('Скопируйте личную ссылку на обращение #'+t.id,location.origin+'/widget#'+result.token)
      if(selected===t)await openTicket(t.id,false)
    }))
  }
  if(t.pending){box.append(el('small','Ожидаем номер заказа от Forms'));return}
  if(t.order)box.append(el('small','CRM · '+t.order+(t.stage?' · '+(stages[t.stage]||t.stage):'')))
  if(state.user.id===1 && (t.manual || (t.crm&&!t.order&&!t.retry))){
    box.append(button(t.manual?'Отвязать заказ':'Привязать существующий заказ',async e=>{
      const id=t.manual?t.order:prompt('Вставьте ID из карточки заказа CRM')?.trim()
      if(!id)return
      if(!/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(id))return notice('Неверный ID заказа')
      if(!confirm(t.manual?'Удалить только связь? Заказ и обращение останутся.':
        'Проверьте клиента. Владелец CRM сможет читать переписку обращения #'+t.id+' по заказу '+id+'. Продолжить?'))return
      const btn=e.currentTarget
      btn.disabled=true
      try{
        await api('v1/tickets/'+t.id+(t.manual?'/unlink/':'/order/')+id,{})
        notice(t.manual?'Связь удалена':'Заказ привязан')
        if(selected===t)await openTicket(t.id,false)
      }finally{btn.disabled=false}
    }))
  }
  if(t.crm)box.append(button(t.order?'Обновить этап':t.retry?'Повторить запрос CRM':'Создать заказ CRM',async e=>{
    let phone=''
    if(!t.order&&!t.retry){
      phone=prompt('В CRM будут переданы тема, имя клиента и телефон. Проверьте номер перед созданием заказа.',t.contact.replace(/[ ()-]/g,''))
      if(!phone)return
      if(!/^\+?[0-9]{10,15}$/.test(phone))return notice('Номер должен содержать 10–15 цифр')
    }
    const target=e.currentTarget
    target.disabled=true
    try{
      const data=await api('v1/tickets/'+t.id+'/crm',{phone})
      notice('CRM · '+(stages[data.stage]||data.order))
    }finally{
      target.disabled=false
      if(selected===t)await openTicket(t.id,false)
    }
  }))
}
let page=0,reportSequence=0
async function report(offset=0){
  const step=++reportSequence
  const data=await api('v1/report?days='+$('days').value+'&offset='+offset)
  if(step!==reportSequence)return
  page=offset
  $('older').hidden=!data.more;$('newer').hidden=!page
  $('metrics').replaceChildren()
  const totals=data.totals
  for(const [text,value] of [['Создано',totals.created],['Получили ответ',totals.answered],['Закрыто из созданных',totals.closed],['Первый ответ в среднем',totals.minutes===null?'—':totals.minutes+' мин']]){
    const card=el('div','','bz-card')
    card.append(el('small',text),el('strong',value));$('metrics').append(card)
  }
  $('agents').replaceChildren()
  for(const a of data.people){
    const row=el('tr','')
    for(const v of [a.name+' · '+a.login,a.handled,a.replies,a.notes,a.closed])row.append(el('td',v))
    $('agents').append(row)
  }
  historyRows($('journal'),data.history)
  $('channels').replaceChildren()
  for(const [key,name] of Object.entries({forms:'Forms',crm:'CRM',telegram:'Telegram',email:'Почта'})){
    const row=el('div','','bar member'),status=data.channels[key]
    row.append(el('strong',name),el('small',({ok:'На связи',enabled:'Настроено',off:'Выключено',error:'Ошибка связи'})[status],status==='error'?'bz-error':''))
    const out=data.delivery.find(d=>d.channel===key)
    if(out)row.append(el('small','Осталось отправить · '+out.queued+' · Остановлено · '+out.failed))
    $('channels').append(row)
  }
  $('syncForms').hidden=data.channels.forms==='off'
  $('retry').hidden=!data.delivery.some(d=>d.failed)
}
$('reports').onclick=()=>{
  manage(false);realtime?.watch(null);$('inbox').classList.remove('active');$('reports').classList.add('active')
  $('workspace').hidden=true;$('report').hidden=false;report()
}
$('older').onclick=()=>report(page+50)
$('newer').onclick=()=>report(Math.max(page-50,0))
$('days').onchange=()=>report()
$('retry').onclick=async()=>{await api('v1/retry',{});await report()}
$('syncForms').onclick=async()=>{
  $('syncForms').disabled=true
  try{
    const result=await api('v1/forms/sync',{})
    notice('Новых обращений · '+result.count);await load()
  }finally{$('syncForms').disabled=false;await report()}
}

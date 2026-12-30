'use strict'
const $=id=>document.getElementById(id)
const categories={technical:'Технический вопрос',service:'Обслуживание',billing:'Оплата',other:'Другое'}
const statuses={new:'Новое',active:'В работе',waiting:'Ждём клиента',closed:'Закрыто'}
const priorities={normal:'Обычный',high:'Высокий',urgent:'Срочный'}
let credentials={},toastTimer
function el(tag,text,cls=''){
  const node=document.createElement(tag)
  node.textContent=text;node.className=cls;return node
}
function button(text,action,cls=''){
  const b=el('button',text,cls);b.type='button';b.onclick=action;return b
}
function options(id,map){
  $(id).replaceChildren(...Object.entries(map).map(([v,label])=>new Option(label,v)))
}
function notice(text){
  $('toast').textContent=text;$('toast').hidden=false
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,5000)
}
window.onunhandledrejection=e=>{notice(e.reason?.message||'Ошибка запроса');e.preventDefault()}
async function api(route,body,download=false){
  const res=await fetch('/api/'+route,{method:body?'POST':'GET',headers:{...credentials,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined})
  if(!res.ok){
    if(res.status===401&&credentials.Authorization){sessionStorage.removeItem('desk');location.reload()}
    const data=await res.json().catch(()=>({}))
    throw Error(({413:'Слишком большой файл',429:'Повторите через минуту'})[res.status]||data.detail||'Не удалось выполнить запрос')
  }
  return download?res.blob():res.json()
}
function submit(id,action){
  const form=$(id)
  form.onsubmit=async e=>{
    e.preventDefault()
    if(form.inert)return
    form.inert=true
    try{await action(Object.fromEntries(new FormData(form)),form)}
    finally{form.inert=false}
  }
}
function theme(light){
  document.documentElement.dataset.theme=light?'light':'dark'
  $('theme').textContent=light?'☾ Тёмная':'☀ Светлая'
  try{localStorage.setItem('desk.theme',document.documentElement.dataset.theme)}catch{}
}
try{theme(localStorage.getItem('desk.theme')==='light')}catch{theme(false)}
$('theme').onclick=()=>theme(document.documentElement.dataset.theme!=='light')
options('category',categories)
const date=ts=>new Date(ts*1000).toLocaleString('ru',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})
async function message(text='message',file='file'){
  const item=$(file).files[0],value={text:$(text).value}
  if(item){
    if(item.size>2097152)throw Error('Размер файла превышает 2 МиБ')
    value.filename=item.name
    value.file=await new Promise((ok,fail)=>{
      const r=new FileReader()
      r.onload=()=>ok(r.result.split(',')[1]);r.onerror=fail;r.readAsDataURL(item)
    })
  }
  return value
}
const observeRead=readObserver()
function thread(ticket,staff=false){
  const list=$('thread')
  const bottom=list.dataset.tid!==String(ticket.id)||list.scrollHeight-list.clientHeight-list.scrollTop<52
  const top=list.scrollTop
  list.dataset.tid=ticket.id
  list.replaceChildren()
  let incoming=null
  const read=staff?ticket.teamRead:ticket.customerRead,other=staff?ticket.customerRead:ticket.teamRead
  const received=staff?'client':'reply'
  const unread=ticket.messages.filter(m=>m.kind===received&&m.id>read).length
  if(!staff)$('unread').textContent=unread?'Новых ответов · '+unread:''
  for(const m of ticket.messages){
    const row=el('article','',m.kind)
    const role=m.kind==='note'?'Внутренняя заметка':m.kind==='reply'?'Поддержка':'Клиент'
    row.append(el('strong',m.author),el('small',role+' · '+date(m.created)),el('div',m.body,'text'))
    if(m.filename)row.append(button('↓ '+m.filename,async()=>{
      const blob=await api('v1/'+(staff?'':'customer/')+'files/'+m.id,null,true)
      const a=el('a','');a.href=URL.createObjectURL(blob);a.download=m.filename;a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    }))
    if(m.kind===received&&m.id>read)incoming={row,id:m.id}
    if(m.kind===(staff?'reply':'client')&&ticket.source!=='telegram'){
      row.append(el('small',m.id<=other?'✓✓ Прочитано':'✓ Отправлено','receipt'))
    }
    list.append(row)
  }
  list.scrollTop=bottom?list.scrollHeight:top
  observeRead(incoming?.row,ticket.id+'-'+incoming?.id,async()=>{
    await api(staff?'v1/tickets/'+ticket.id+'/read':'v1/customer/read',{last:incoming.id})
    realtime?.update()
  })
}

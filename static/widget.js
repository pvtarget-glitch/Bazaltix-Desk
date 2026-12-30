'use strict'
const key=location.hash.slice(1)
let latest=0
function show(data){
  const last=data.messages.at(-1).id
  if(last<latest)return
  $('new').hidden=true;$('conversation').hidden=false
  $('ticket').textContent='#'+data.id+' · '+(data.status==='waiting'?'Ожидаем ваш ответ':statuses[data.status])
  $('subject').textContent=data.subject
  $('send').textContent=data.status==='closed'?'Открыть снова и отправить':'Отправить'
  if(last!==latest){thread(data);latest=last}
}
async function refresh(){show(await api('v1/customer'))}
$('refresh').onclick=refresh
$('copy').onclick=async()=>{
  $('url').select()
  try{await navigator.clipboard.writeText($('url').value);notice('Ссылка скопирована')}
  catch{notice('Скопируйте выделенную ссылку вручную')}
}
submit('submit',async fields=>{
  const result=await api('v1/tickets',{...fields,...await message('question','attachment')})
  location.replace('/widget#'+result.key)
})
window.onhashchange=()=>location.reload()
submit('reply',async(_,form)=>{
  show(await api('v1/customer',await message()))
  form.reset()
})
if(key){
  credentials={'X-Ticket':key}
  $('url').value=location.href
  refresh().then(()=>setInterval(()=>{if(!document.hidden)refresh().catch(()=>{})},15000))
    .catch(e=>{$('new').hidden=false;notice(e.message)})
}else{
  $('new').hidden=false
  api('v1/articles').then(items=>{
    for(const a of items){
      const d=el('details','')
      d.append(el('summary',a.title),el('p',a.body,'text'));$('faq').append(d)
    }
  })
}

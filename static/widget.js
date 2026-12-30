'use strict'
const key=location.hash.slice(1)
let latest=0,realtime,sequence=0
function show(data){
  const last=data.messages.at(-1).id
  if(last<latest)return
  $('new').hidden=true;$('conversation').hidden=false
  $('ticket').textContent='#'+data.id+' · '+(data.status==='waiting'?'Ожидаем ваш ответ':statuses[data.status])
  $('subject').textContent=data.subject
  $('send').textContent=data.status==='closed'?'Открыть снова и отправить':'Отправить'
  thread(data);latest=last
  if(!realtime)realtime=liveChat({root:$('conversation'),team:false,room:data.id,
    hello:()=>({token:key,widget:true}),refresh})
}
async function refresh(){
  const step=++sequence,data=await api('v1/customer')
  if(step===sequence)show(data)
}
$('message').oninput=()=>{if($('message').value)realtime?.type()}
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
  const data=await api('v1/customer',await message());sequence++;show(data)
  form.reset()
})
if(key){
  credentials={'X-Ticket':key}
  $('url').value=location.href
  refresh()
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

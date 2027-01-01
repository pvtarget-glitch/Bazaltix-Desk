"""Optional connections. Source credentials stay on the server."""
import asyncio
import hashlib
import json
import os
import re
import secrets
import smtplib
import ssl
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

CRM = os.getenv("CRM_URL","").rstrip("/")
KEY = os.getenv("CRM_KEY","")
FORMS = os.getenv("FORMS_URL","").rstrip("/")
FORM = os.getenv("FORMS_ID","").replace("-","").lower()
PASSWORD = os.getenv("FORMS_PASSWORD","")
BOT = os.getenv("TELEGRAM_TOKEN","")
MAIL = os.getenv("SMTP_TO","")
HOST = os.getenv("SMTP_HOST","")
SENDER = os.getenv("SMTP_FROM","")
PUBLIC = os.getenv("PUBLIC_URL","").rstrip("/")
health = {}
sync_lock = asyncio.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, created INTEGER, ticket INTEGER, agent INTEGER, actor TEXT, action TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS trail ON events(ticket,id);
CREATE INDEX IF NOT EXISTS activity ON events(created);
CREATE TABLE IF NOT EXISTS sources(
 ticket INTEGER PRIMARY KEY REFERENCES tickets, source TEXT, external TEXT UNIQUE, chat TEXT, pending INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS conversations ON sources(chat,ticket);
CREATE TABLE IF NOT EXISTS orders(
 ticket INTEGER PRIMARY KEY REFERENCES tickets, event TEXT, oid TEXT, stage TEXT, destination TEXT);
CREATE INDEX IF NOT EXISTS linked_orders ON orders(oid,destination);
CREATE TABLE IF NOT EXISTS manual_links(ticket INTEGER PRIMARY KEY REFERENCES tickets);
CREATE TABLE IF NOT EXISTS cursor(key TEXT PRIMARY KEY,value TEXT);
CREATE TABLE IF NOT EXISTS outbox(
 id INTEGER PRIMARY KEY, channel TEXT, destination TEXT, peer TEXT, body TEXT, due INTEGER, attempts INTEGER DEFAULT 0);
"""


def log(db,user,action,tid=None,detail=""):
    kind = {"created":"client","customer":"client","reply":"reply"}.get(action,"change")
    db.notify(tid,kind,action not in ("created","customer","reply","closed","update","link"))
    db.execute("INSERT INTO events(created,ticket,agent,actor,action,detail) VALUES(?,?,?,?,?,?)",
               (int(time.time()),tid,user["id"] if user else None,user["name"] if user else "Система",action,detail))


def fingerprint(channel):
    identity = BOT.split(":")[0] if channel=="telegram" else HOST+"|"+MAIL
    return hashlib.sha256(identity.encode()).hexdigest()


def enqueue(db,channel,peer,text):
    db.execute("INSERT INTO outbox(channel,destination,peer,body,due) VALUES(?,?,?,?,?)",
               (channel,fingerprint(channel),peer,text,int(time.time())))


def received(db,tid,new=False):
    log(db,None,"created" if new else "customer",tid)
    if MAIL and HOST and SENDER:
        title = "Новое обращение" if new else "Новое сообщение клиента"
        enqueue(db,"email","",f"{title} #{tid}\n{PUBLIC}/#ticket={tid}" if PUBLIC else f"{title} #{tid}")


def telegram_chat(db,tid):
    row = db.execute("SELECT chat FROM sources WHERE ticket=?",(tid,)).fetchone()
    return row and row[0]


def answered(db,tid,text):
    chat = telegram_chat(db,tid)
    if chat:
        if not BOT or not chat.startswith(fingerprint("telegram")+":"):
            raise HTTPException(409,"Подключите исходного бота для ответа")
        for i in range(0,len(text),1900):
            enqueue(db,"telegram",chat.split(":")[1],f"#{tid} · "+text[i:i+1900])


def metadata(db,tid):
    src = db.execute("SELECT source,pending FROM sources WHERE ticket=?",(tid,)).fetchone()
    order = db.execute("SELECT oid,stage,event FROM orders WHERE ticket=?",(tid,)).fetchone()
    manual=bool(db.execute("SELECT 1 FROM manual_links WHERE ticket=?",(tid,)).fetchone())
    return dict(manual=manual,source=src["source"] if src else "widget",pending=bool(src and src["pending"]),
                order=order and order["oid"],stage=order and order["stage"],retry=bool(order and not order["oid"]),
                crm=bool(CRM and KEY),history=list(map(dict,db.execute(
                    "SELECT created,actor,action,detail FROM events WHERE ticket=? ORDER BY id DESC LIMIT 100",(tid,)))))


def external(db,source,external,name,contact,subject,text,chat=None,pending=False):
    now = int(time.time())
    tid = db.execute("""INSERT INTO tickets(digest,name,contact,subject,category,created,updated,waiting_since)
        VALUES(?,?,?,?,'other',?,?,?)""",(secrets.token_hex(32),name,contact,subject,now,now,now)).lastrowid
    db.execute("INSERT INTO sources VALUES(?,?,?,?,?)",(tid,source,external,chat,int(pending)))
    db.execute("""INSERT INTO messages(ticket,kind,author,body,created,filename)
                  VALUES(?,'client',?,?,?,'')""",(tid,name,text,now))
    received(db,tid,True)
    return tid


async def request(client,base,path,token=None,data=None):
    url = httpx.URL(base)
    if url.userinfo or url.query or url.fragment or not url.host or url.path!="/" or not (
            url.scheme=="https" or (url.scheme=="http" and url.host in ("forms","api","localhost","127.0.0.1"))):
        raise ValueError("Invalid origin")
    res = await client.request("POST" if data is not None else "GET",base+"/api/"+path,
                               headers={"Authorization":"Bearer "+token} if token else {},json=data)
    res.raise_for_status()
    return res.json() if res.content else None


def import_row(db,form,row):
    eid = str(UUID(row["id"]))
    prior = db.execute("SELECT ticket FROM sources WHERE external=?",(eid,)).fetchone()
    if prior:
        tid = prior[0]
    else:
        kinds = {f["id"]:f["kind"] for f in form["fields"]}
        fields = {kinds.get(k):v for k,_,v in row["answers"] if v}
        text = "\n".join(f"{label} · {value}" for _,label,value in row["answers"] if value)
        if row.get("file"):
            text += "\nВложение доступно в Forms"
        tid = external(db,"forms",eid,(fields.get("name") or "Клиент Forms")[:80],
                       (fields.get("phone") or fields.get("email") or "")[:150],form["title"][:140],
                       text or "Ответ без текста",pending=row["state"]!="local")
    if row["order"]:
        oid = str(UUID(row["order"]))
        if db.execute("INSERT OR IGNORE INTO orders(ticket,oid,destination) VALUES(?,?,?)",(tid,oid,CRM)).rowcount:
            db.execute("UPDATE sources SET pending=0 WHERE ticket=?",(tid,))
            db.execute("UPDATE tickets SET rev=rev+1 WHERE id=?",(tid,))
            log(db,None,"linked",tid,oid)
    return int(not prior)


async def sync_forms(database,client):
    async with sync_lock:
        fid = UUID(FORM).hex
        token = (await request(client,FORMS,"login",data={"password":PASSWORD}))["token"]
        try:
            forms = (await request(client,FORMS,"forms",token))["forms"]
            form = next(f["draft"] for f in forms if f["id"]==fid and not f["archived"])
            marker = FORMS+"/"+fid
            with database() as db:
                last = db.execute("SELECT value FROM cursor WHERE key=?",(marker,)).fetchone()
                pending = {r[0] for r in db.execute("SELECT external FROM sources WHERE pending=1")}
            rows = []
            offset = 0
            found = False
            while True:
                page = await request(client,FORMS,f"forms/{fid}/replies?offset={offset}",token)
                if offset==0:
                    newest = page["items"][0]["id"] if page["items"] else ""
                for row in page["items"]:
                    if last and row["id"]==last[0]:
                        found = True
                    if not found or row["id"] in pending:
                        rows.append(row)
                    pending.discard(row["id"])
                if not page["more"] or not last or (found and not pending):
                    break
                offset += 50
            with database(True) as db:
                count = sum(import_row(db,form,row) for row in reversed(rows))
                db.execute("INSERT OR REPLACE INTO cursor VALUES(?,?)",(marker,newest))
            return count
        finally:
            try:
                await request(client,FORMS,"logout",token,{})
            except Exception:
                pass


async def telegram(client,method,data):
    r = await client.post("https://api.telegram.org/bot"+BOT+"/"+method,json=data,timeout=35)
    r.raise_for_status()
    result = r.json()
    if not result.get("ok"):
        raise ValueError()
    return result["result"]


def ingest(db,update):
    key = fingerprint("telegram")
    uid = int(update["update_id"])
    prior = db.execute("SELECT value FROM cursor WHERE key=?",(key,)).fetchone()
    if prior and uid<int(prior[0]):
        return
    db.execute("INSERT OR REPLACE INTO cursor VALUES(?,?)",(key,str(uid+1)))
    msg = update.get("message",{})
    peer = msg.get("chat",{})
    if peer.get("type")!="private" or peer.get("id")!=msg.get("from",{}).get("id") or not peer.get("id"):
        return
    cid = str(peer["id"])
    chat = key+":"+cid
    text = (msg.get("text") or "").strip()
    current = db.execute("""SELECT t.id,t.status FROM tickets t JOIN sources s ON t.id=s.ticket
                           WHERE s.chat=? ORDER BY t.id DESC LIMIT 1""",(chat,)).fetchone()
    if text=="/status":
        labels = {"new":"новое","active":"в работе","waiting":"ждём ваш ответ","closed":"закрыто"}
        answer = f'#{current["id"]} · '+labels[current["status"]] if current else "Обращений пока нет"
    elif not text or text.startswith("/"):
        answer = "Напишите вопрос текстом. /status — состояние последнего обращения. После закрытия начнётся новое."
    else:
        name = (peer.get("first_name") or "Telegram")[:80]
        if current and current["status"]!="closed":
            tid = current["id"]
            now = int(time.time())
            db.execute("""INSERT INTO messages(ticket,kind,author,body,created,filename)
                          VALUES(?,'client',?,?,?,'')""",(tid,name,text,now))
            db.execute("""UPDATE tickets SET updated=?,waiting_since=coalesce(waiting_since,?),status='active',
                          rev=rev+1 WHERE id=?""",(now,now,tid))
            received(db,tid)
        else:
            tid = external(db,"telegram",key+":"+str(uid),name,"Telegram",text[:120],text,chat)
        answer = f"Сообщение принято · #{tid}"
    enqueue(db,"telegram",cid,answer)


async def poll_bot(database,client):
    while True:
        try:
            with database() as db:
                last = db.execute("SELECT value FROM cursor WHERE key=?",(fingerprint("telegram"),)).fetchone()
            updates = await telegram(client,"getUpdates",{"offset":int(last[0]) if last else 0,
                                    "timeout":20,"allowed_updates":["message"]})
            for update in updates:
                with database(True) as db:
                    ingest(db,update)
            health["telegram"]="ok"
            await asyncio.sleep(.2)
        except Exception:
            health["telegram"]="error"
            await asyncio.sleep(10)


def mail(text):
    msg = EmailMessage()
    msg["From"],msg["To"],msg["Subject"] = SENDER,MAIL,"Bazaltix Desk · "+text.splitlines()[0]
    msg.set_content(text)
    with smtplib.SMTP_SSL(HOST,int(os.getenv("SMTP_PORT","465")),timeout=12,context=ssl.create_default_context()) as server:
        if os.getenv("SMTP_USER"):
            server.login(os.environ["SMTP_USER"],os.getenv("SMTP_PASSWORD",""))
        server.send_message(msg)


async def deliver(database,client,channel):
    with database() as db:
        row = db.execute("""SELECT * FROM outbox AS job WHERE channel=? AND destination=? AND due<=?
                         AND NOT EXISTS (SELECT 1 FROM outbox AS older WHERE older.channel=job.channel
                            AND older.destination=job.destination AND older.peer=job.peer
                            AND older.id<job.id AND older.due IS NOT NULL)
                         ORDER BY id LIMIT 1""",(channel,fingerprint(channel),int(time.time()))).fetchone()
    if not row or row["due"]>time.time():
        return False
    try:
        if channel=="email":
            await asyncio.to_thread(mail,row["body"])
        else:
            await telegram(client,"sendMessage",{"chat_id":row["peer"],"text":row["body"]})
    except Exception:
        n = row["attempts"]+1
        with database(True) as db:
            db.execute("UPDATE outbox SET attempts=?,due=? WHERE id=?",
                       (n,int(time.time())+10*2**n if n<6 else None,row["id"]))
        if channel=="email":
            health["email"]="error"
        return False
    if channel=="email":
        health["email"]="ok"
    with database(True) as db:
        db.execute("DELETE FROM outbox WHERE id=?",(row["id"],))
    return True


async def worker(database,client,channel):
    while True:
        delay = 2
        try:
            if channel=="forms":
                delay = 90
                await sync_forms(database,client)
                health["forms"]="ok"
            elif await deliver(database,client,channel):
                delay = .5
        except Exception:
            health[channel]="error"
        await asyncio.sleep(delay)


def start(database,client):
    tasks = []
    if BOT:
        tasks.append(asyncio.create_task(poll_bot(database,client)))
    for channel,enabled in (("telegram",BOT),("email",MAIL and HOST and SENDER),("forms",FORM and FORMS and PASSWORD)):
        if enabled:
            tasks.append(asyncio.create_task(worker(database,client,channel)))
    return tasks


class Order(BaseModel):
    phone:str = Field(default="",pattern=r"^(?:\+?[0-9]{10,15})?$")


def install(app,database,staff,admin):
    install_reader(app,database,admin)
    @app.post("/api/v1/forms/sync")
    async def sync(user=Depends(admin)):
        if not (FORM and FORMS and PASSWORD):
            raise HTTPException(400,"Настройте подключение Forms")
        try:
            count = await sync_forms(database,app.state.client)
        except Exception:
            health["forms"]="error"
            raise HTTPException(502,"Проверьте адрес Forms, ID и пароль") from None
        health["forms"]="ok"
        with database(True) as db:
            log(db,user,"sync",detail=str(count))
        return {"count":count}

    @app.post("/api/v1/tickets/{tid}/link")
    def link(tid:int,user=Depends(staff)):
        token = secrets.token_urlsafe(32)
        with database(True) as db:
            if not db.execute("SELECT 1 FROM sources WHERE ticket=? AND source='forms'",(tid,)).fetchone():
                raise HTTPException(404)
            db.execute("UPDATE tickets SET digest=? WHERE id=?",(hashlib.sha256(token.encode()).hexdigest(),tid))
            log(db,user,"link",tid)
        return {"token":token}

    @app.post("/api/v1/tickets/{tid}/crm")
    async def crm(tid:int,body:Order,user=Depends(staff)):
        if not CRM or not KEY:
            raise HTTPException(400,"Настройте CRM")
        with database(True) as db:
            t = db.execute("SELECT * FROM tickets WHERE id=?",(tid,)).fetchone()
            if not t:
                raise HTTPException(404)
            if db.execute("SELECT 1 FROM sources WHERE ticket=? AND pending=1",(tid,)).fetchone():
                raise HTTPException(409,"Заказ передаёт Forms")
            row = db.execute("SELECT * FROM orders WHERE ticket=?",(tid,)).fetchone()
            if row and row["destination"] and row["destination"]!=CRM:
                raise HTTPException(409,"Изменился адрес CRM")
            if not row:
                if not body.phone:
                    raise HTTPException(422,"Укажите телефон из 10–15 цифр")
                event = dict(id=str(uuid4()),type="crm.order.create.v1",
                             occurredAt=datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),
                             data=dict(title=t["subject"],name=t["name"],phone=body.phone))
                db.execute("INSERT INTO orders(ticket,event,destination) VALUES(?,?,?)",(tid,json.dumps(event),CRM))
                log(db,user,"export",tid)
            elif not row["oid"]:
                event = json.loads(row["event"])
        try:
            if row and row["oid"]:
                oid = row["oid"]
                stage = (await request(app.state.client,CRM,"v1/orders/"+oid,KEY))["stage"]
                action = "stage"
            else:
                result = await request(app.state.client,CRM,"v1/events",KEY,event)
                oid,stage,action = str(UUID(result["orderId"])),None,"linked"
        except Exception:
            raise HTTPException(502,"Нет подтверждения CRM. Проверьте адрес, права ключа и повторите запрос.") from None
        with database(True) as db:
            if action=="stage":
                # A manual link may have changed while the CRM request was in flight.
                if not db.execute("UPDATE orders SET stage=?,destination=? WHERE ticket=? AND oid=?",
                                  (stage,CRM,tid,oid)).rowcount:
                    raise HTTPException(409,"Заказ изменился. Обновите обращение")
            else:
                db.execute("UPDATE orders SET oid=?,event=NULL,destination=? WHERE ticket=? AND oid IS NULL",
                           (oid,CRM,tid))
            log(db,user,action,tid,stage or oid)
        return {"order":oid,"stage":stage}

    @app.post("/api/v1/retry")
    def retry(user=Depends(admin)):
        with database(True) as db:
            db.execute("UPDATE outbox SET due=0,attempts=0 WHERE due IS NULL")
            log(db,user,"retry")
        return {"ok":True}

    @app.get("/api/v1/report")
    def report(days:int=Query(30,ge=1,le=365),offset:int=Query(0,ge=0),user=Depends(admin)):
        since = int(time.time())-days*86400
        with database() as db:
            people = db.execute("""SELECT a.name,a.login,
                sum(CASE WHEN e.action='reply' THEN 1 ELSE 0 END) replies,
                sum(CASE WHEN e.action='note' THEN 1 ELSE 0 END) notes,
                sum(CASE WHEN e.action='closed' THEN 1 ELSE 0 END) closed,
                count(DISTINCT CASE WHEN e.action='reply' THEN e.ticket END) handled
                FROM agents a LEFT JOIN events e ON e.agent=a.id AND e.created>=?
                GROUP BY a.id ORDER BY replies DESC""",(since,))
            totals = db.execute("""SELECT count(*) created,count(first_reply) answered,
                round(avg(first_reply-created)/60.0,1) minutes,count(CASE WHEN status='closed' THEN 1 END) closed
                FROM tickets WHERE created>=?""",(since,)).fetchone()
            events = db.execute("""SELECT created,ticket,actor,action,detail FROM events
                     WHERE created>=? ORDER BY id DESC LIMIT 51 OFFSET ?""",(since,offset)).fetchall()
            delivery = list(map(dict,db.execute("""SELECT channel,count(*) queued,count(*)-count(due) failed
                            FROM outbox GROUP BY channel""")))
            return dict(people=list(map(dict,people)),totals=dict(totals),delivery=delivery,
                        history=list(map(dict,events[:50])),more=len(events)>50,
                        channels={k:(health.get(k,"enabled") if enabled else "off") for k,enabled in (
                        ("telegram",BOT),("email",MAIL and HOST and SENDER),("forms",FORM and FORMS and PASSWORD),
                        ("crm",KEY and CRM))})


class Lookup(BaseModel):
    orders: list[UUID] = Field(min_length=1,max_length=100)
    offset: int = Field(default=0,ge=0,le=2147483647)


def reader(authorization:str=Header("")):
    key = os.getenv("CRM_DESK_KEY","")
    if not CRM or not re.fullmatch("[a-f0-9]{64}",key) or not secrets.compare_digest(
            authorization.encode(),("Bearer "+key).encode()):
        raise HTTPException(403)


def install_reader(app,database,admin):
    @app.post("/api/v1/tickets/{tid}/order/{oid}")
    async def attach(tid:int,oid:UUID,user=Depends(admin)):
        if not CRM or not KEY:
            raise HTTPException(400,"Настройте CRM")
        try:
            row = await request(app.state.client,CRM,"v1/orders/"+str(oid),KEY)
            if UUID(row["id"])!=oid or row["stage"] not in ("new","active","done","cancelled"):
                raise ValueError()
        except (httpx.HTTPError,ValueError,TypeError,KeyError):
            raise HTTPException(502,"Проверьте ID заказа и право orders:status") from None
        with database(True) as db:
            if not db.execute("SELECT 1 FROM tickets WHERE id=?",(tid,)).fetchone():
                raise HTTPException(404)
            if db.execute("SELECT 1 FROM sources WHERE ticket=? AND pending=1",(tid,)).fetchone():
                raise HTTPException(409,"Заказ передаёт Forms")
            if not db.execute("INSERT OR IGNORE INTO orders(ticket,oid,stage,destination) VALUES(?,?,?,?)",
                              (tid,str(oid),row["stage"],CRM)).rowcount:
                raise HTTPException(409,"Связь уже существует или заказ создаётся")
            db.execute("INSERT INTO manual_links(ticket) VALUES(?)",(tid,))
            log(db,user,"linked",tid,str(oid))
        return {"ok":True}

    @app.post("/api/v1/tickets/{tid}/unlink/{oid}")
    def detach(tid:int,oid:UUID,user=Depends(admin)):
        with database(True) as db:
            if not db.execute("""DELETE FROM orders WHERE ticket=? AND oid=? AND
                ticket IN (SELECT ticket FROM manual_links)""",(tid,str(oid))).rowcount:
                raise HTTPException(409,"Разрешено удалить только ручную привязку")
            db.execute("DELETE FROM manual_links WHERE ticket=?",(tid,))
            log(db,user,"unlinked",tid,str(oid))
        return {"ok":True}

    @app.post("/api/v1/crm/tickets")
    def lookup(body:Lookup,access=Depends(reader)):
        ids = [str(oid) for oid in body.orders]
        marks = ",".join("?" for _ in ids)
        with database() as db:
            rows = db.execute(f"""SELECT t.id,t.subject,t.status,t.updated,o.oid AS "orderId"
                FROM orders o JOIN tickets t ON o.ticket=t.id
                WHERE o.destination=? AND o.oid IN ({marks})
                ORDER BY t.updated DESC,t.id DESC LIMIT 41 OFFSET ?""",(CRM,*ids,body.offset)).fetchall()
        return {"items":list(map(dict,rows[:40])),"more":len(rows)>40}

    @app.get("/api/v1/crm/orders/{oid}/tickets/{tid}")
    def messages(oid:UUID,tid:int,before:int=Query(default=0,ge=0,le=9007199254740991),access=Depends(reader)):
        with database() as db:
            rows = db.execute("""SELECT m.id,m.kind,m.author,m.body,m.created,m.filename IS NOT NULL AS attachment
                FROM messages m JOIN orders o ON o.ticket=m.ticket
                WHERE m.ticket=? AND o.oid=? AND o.destination=? AND m.kind IN ('client','reply')
                AND (?=0 OR m.id<?) ORDER BY m.id DESC LIMIT 51""",(tid,str(oid),CRM,before,before)).fetchall()
            if not rows and not db.execute("SELECT 1 FROM orders WHERE ticket=? AND oid=? AND destination=?",
                                           (tid,str(oid),CRM)).fetchone():
                raise HTTPException(404)
        return {"items":list(map(dict,reversed(rows[:50]))),"more":len(rows)>50}


def notify_config():
    import re
    url=os.getenv("NOTIFY_URL","").rstrip("/")
    key=os.getenv("NOTIFY_KEY","")
    if (re.fullmatch("[0-9a-f]{64}",key) and
        re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?|http://(?:localhost|127\.0\.0\.1|notify):[0-9]{1,5}",url)):
        return url,key
    return None


async def notify_once(database,client):
    import time
    url,key=notify_config()
    with database() as db:
        row=db.execute("SELECT * FROM notify_jobs WHERE due<=? AND tries<5 ORDER BY due LIMIT 1",
                       (int(time.time()),)).fetchone()
    if not row:
        return False
    try:
        r=await client.post(url+"/api/v1/send",headers={"Authorization":"Bearer "+key,
            "Idempotency-Key":row["ref"]},json=dict(event="ticket.created",title="Новое обращение",
            message=f"Обращение №{row['ticket']}"))
        success=r.status_code==202 and bool(r.json().get("accepted"))
    except (httpx.HTTPError,ValueError,AttributeError):
        success=False
    with database(True) as db:
        if success:
            db.execute("DELETE FROM notify_jobs WHERE ref=?",(row["ref"],))
        else:
            db.execute("UPDATE notify_jobs SET tries=tries+1,due=? WHERE ref=?",
                       (int(time.time())+30*2**row["tries"],row["ref"]))
    return True


async def notify_worker(database,client):
    while True:
        try:
            busy=await notify_once(database,client)
        except Exception:
            busy=False
        await asyncio.sleep(.2 if busy else 2)

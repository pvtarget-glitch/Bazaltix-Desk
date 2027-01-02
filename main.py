import hub_login
"""Bazaltix Desk. One workspace, one process, one SQLite volume."""
import asyncio
import json
import channels
import httpx
import live
from fastapi import WebSocket
import base64
import hashlib
import os
import re
import secrets
import sqlite3
import time
from collections import deque
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr

ROOT = Path(__file__).parent
DB = ROOT / "data/desk.sqlite"
PASSWORD = os.getenv("ADMIN_PASSWORD","")
ORIGIN = os.getenv("WIDGET_ORIGIN","").rstrip("/")
HOURS = int(os.getenv("RESPONSE_HOURS","4"))
VERSION = "0.12.0"
sessions = {}
lock = Lock()
attempts = {}


@contextmanager
def database(write=False):
    conn = sqlite3.connect(DB,timeout=10,factory=live.Connection)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
        live.hub.committed(conn)
    finally:
        conn.close()


def initialize():
    if len(PASSWORD)<16 or not 1<=HOURS<=720:
        raise RuntimeError("Set ADMIN_PASSWORD (16+ characters) and RESPONSE_HOURS (1–720)")
    if ORIGIN and not re.fullmatch(r"https?://[a-zA-Z0-9.-]+(:[0-9]{1,5})?",ORIGIN):
        raise RuntimeError("WIDGET_ORIGIN must be one origin including scheme")
    DB.parent.mkdir(exist_ok=True)
    with database() as db:
        db.executescript(channels.SCHEMA + """
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS reads(room INTEGER,team INTEGER,last INTEGER,PRIMARY KEY(room,team));
        CREATE TABLE IF NOT EXISTS agents(
          id INTEGER PRIMARY KEY, login TEXT UNIQUE, name TEXT, salt BLOB, verifier BLOB,
          active INTEGER DEFAULT 1);
        INSERT OR IGNORE INTO agents(id,login,name) VALUES(1,'admin','Администратор');
        CREATE TABLE IF NOT EXISTS tickets(
          id INTEGER PRIMARY KEY, digest TEXT UNIQUE NOT NULL, name TEXT, contact TEXT,
          subject TEXT, category TEXT, priority TEXT DEFAULT 'normal', status TEXT DEFAULT 'new',
          agent INTEGER REFERENCES agents, created INTEGER, updated INTEGER, waiting_since INTEGER,
          first_reply INTEGER, rev INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS notify_jobs(ref TEXT PRIMARY KEY,ticket INTEGER,due INTEGER,tries INTEGER DEFAULT 0);
        DROP TRIGGER IF EXISTS enqueue_notify;
        DELETE FROM notify_jobs WHERE tries>=5 AND due<unixepoch()-2592000;
        CREATE TABLE IF NOT EXISTS monitor_recoveries(ticket INTEGER PRIMARY KEY REFERENCES tickets);
        CREATE TABLE IF NOT EXISTS messages(
          id INTEGER PRIMARY KEY, ticket INTEGER REFERENCES tickets, kind TEXT, author TEXT,
          body TEXT, created INTEGER, filename TEXT, data BLOB);
        CREATE INDEX IF NOT EXISTS thread ON messages(ticket,id);
        CREATE INDEX IF NOT EXISTS recent ON tickets(updated DESC,id DESC);
        CREATE TABLE IF NOT EXISTS snippets(id INTEGER PRIMARY KEY, title TEXT, body TEXT, public INTEGER);
        """)
        if channels.notify_config():
            db.execute("""CREATE TRIGGER enqueue_notify AFTER INSERT ON tickets BEGIN
                INSERT INTO notify_jobs(ref,ticket,due) VALUES(lower(hex(randomblob(16))),NEW.id,0); END""")


@asynccontextmanager
async def lifespan(app):
    initialize()
    live.hub.loop = asyncio.get_running_loop()
    async with httpx.AsyncClient(timeout=12,trust_env=False) as client:
        app.state.client = client
        tasks = channels.start(database,client)
        if channels.notify_config():
            tasks.append(asyncio.create_task(channels.notify_worker(database,client)))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    sessions.clear()
    live.hub.loop = None
    attempts.clear()


app = FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
app.mount("/static",StaticFiles(directory=ROOT/"static"),name="static")


@app.middleware("http")
async def protect(req:Request,call_next):
    path = req.url.path
    if req.method=="POST":
        size = req.headers.get("content-length","")
        if not size.isdecimal() or len(size)>7 or int(size)>3000000 or "transfer-encoding" in req.headers:
            return Response(status_code=413)
        route = path.rstrip("/")
        if route in ("/api/login","/api/v1/tickets","/api/v1/customer"):
            now = time.monotonic()
            key = (req.client.host,route)
            for k in list(attempts):
                if attempts[k][-1] <= now-60:
                    del attempts[k]
            hits = attempts.setdefault(key,deque())
            while hits and hits[0]<=now-60:
                hits.popleft()
            if len(hits)>= (30 if route.endswith("customer") else 12):
                return Response(status_code=429)
            hits.append(now)
    res = await call_next(req)
    frames = "'self' "+ORIGIN if path=="/widget" else "'none'"
    res.headers.update({"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
        "X-Content-Type-Options":"nosniff","Content-Security-Policy":
        f"default-src 'self'; frame-ancestors {frames}; object-src 'none'; base-uri 'none'; form-action 'self'"})
    return res


@app.exception_handler(RequestValidationError)
async def invalid(req,exc):
    return JSONResponse({"detail":"Проверьте значения и длину полей"},422)


@app.get("/")
def index():
    return FileResponse(ROOT/"static/index.html")


@app.get("/widget")
def widget():
    return FileResponse(ROOT/"static/widget.html")


@app.get("/logo.svg")
def logo():
    return FileResponse(ROOT/"assets/logo.svg")


@app.get("/.well-known/bazaltix.json")
def manifest():
    return dict(id="desk",name="Bazaltix Desk",spec="1.0",version=VERSION,
                api=["desk.tickets.v1","desk.crm.read.v1"],accepts=["monitor.incident.v1","desk.ticket.create.v1"],publishes=["desk.ticket.created.v1","notify.send.v1"])


@app.get("/api/health")
def health():
    with database() as db:
        db.execute("SELECT id FROM tickets LIMIT 1")
    return {"status":"ok","version":VERSION}


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)


@app.get("/api/v1/flow/tickets")
def flow_feed(after:int | None=None,x_flow_key:str=Header("")):
    key=os.getenv("FLOW_KEY","")
    if not re.fullmatch("[a-f0-9]{64}",key) or not secrets.compare_digest(key.encode(),x_flow_key.encode()):
        raise HTTPException(403,"Проверьте подключение Flow")
    with database() as db:
        if after is None:
            return dict(cursor=db.execute("SELECT COALESCE(MAX(id),0) FROM tickets").fetchone()[0],events=[])
        if not 0<=after<2**63:
            raise HTTPException(422,"Недопустимый номер")
        rows=db.execute("SELECT id,category,priority FROM tickets WHERE id>? ORDER BY id LIMIT 100",(after,)).fetchall()
        return dict(cursor=rows[-1]["id"] if rows else after,events=[dict(row) for row in rows])


def flow_writer(x_flow_write_key:str=Header("")):
    key=os.getenv("FLOW_WRITE_KEY","")
    if not re.fullmatch("[a-f0-9]{64}",key) or not secrets.compare_digest(key.encode(),x_flow_write_key.encode()):
        raise HTTPException(403,"Запись из Flow отключена")


class FlowTicket(Model):
    name:str=Field(min_length=1,max_length=80)
    contact:str=Field(min_length=1,max_length=160)
    subject:str=Field(min_length=1,max_length=150)
    text:str=Field(min_length=1,max_length=4000)


@app.get("/api/v1/flow/write-check",dependencies=[Depends(flow_writer)])
def flow_check():
    return {"service":"desk","scope":"tickets:create"}


@app.post("/api/v1/flow/tickets",dependencies=[Depends(flow_writer)])
def create_from_flow(body:FlowTicket,idempotency_key:str=Header("")):
    if not re.fullmatch("[a-f0-9]{32}",idempotency_key):
        raise HTTPException(422,"Некорректный ID")
    external="flow:"+idempotency_key
    with database(True) as db:
        old=db.execute("SELECT ticket FROM sources WHERE external=?",(external,)).fetchone()
        tid=old[0] if old else channels.external(db,"flow",external,body.name,body.contact,body.subject,body.text)
        return {"ticket":tid}


def monitor_auth(x_monitor_key:str=Header("")):
    token=os.getenv("MONITOR_KEY","")
    if not re.fullmatch("[a-f0-9]{64}",token) or not secrets.compare_digest(token.encode(),x_monitor_key.encode()):
        raise HTTPException(403,"Проверьте подключение Monitor")


@app.get("/api/v1/monitor/check")
def monitor_check(auth=Depends(monitor_auth)):
    return {"id":"desk","api":"monitor.incident.v1"}


class Incident(Model):
    incident:str=Field(pattern=r"^[a-f0-9]{32}$")
    service:str=Field(min_length=1,max_length=80,pattern=r"^[^\x00-\x1f]+$")
    started:int=Field(ge=0,le=32503680000)
    recovered:int|None=Field(default=None,ge=0,le=32503680000)


@app.post("/api/v1/monitor/incidents")
def receive_incident(body:Incident,auth=Depends(monitor_auth)):
    if body.recovered is not None and body.recovered<body.started:
        raise HTTPException(422,"Проверьте время инцидента")
    ref="monitor:"+body.incident
    with database(True) as db:
        row=db.execute("SELECT ticket,EXISTS(SELECT 1 FROM monitor_recoveries r WHERE r.ticket=sources.ticket) AS recovered FROM sources WHERE source='monitor' AND external=?",(ref,)).fetchone()
        if not row:
            start=time.strftime("%d.%m.%Y %H:%M UTC",time.gmtime(body.started))
            tid=channels.external(db,"monitor",ref,"Bazaltix Monitor","","Сбой · "+body.service,
                                  f"Сервис «{body.service}» недоступен с {start}.")
            login=os.getenv("MONITOR_AGENT") or "admin"
            owner=db.execute("SELECT id FROM agents WHERE login=? AND active=1",(login,)).fetchone()
            db.execute("UPDATE tickets SET priority='high',category='technical',agent=? WHERE id=?",
                       (owner[0] if owner else 1,tid))
        else:
            tid=row["ticket"]
        if body.recovered is not None and not (row and row["recovered"]):
            elapsed=body.recovered-body.started
            now=int(time.time())
            text=f"Доступ восстановлен. Простой {elapsed//60} мин {elapsed%60} с."
            db.execute("INSERT INTO messages(ticket,kind,author,body,created) VALUES(?,'note','Bazaltix Monitor',?,?)",
                       (tid,text,now))
            db.execute("UPDATE tickets SET status='closed',waiting_since=NULL,rev=rev+1,updated=? WHERE id=?",(now,tid))
            db.execute("INSERT INTO monitor_recoveries(ticket) VALUES(?)",(tid,))
            channels.log(db,None,"closed",tid,'{"status":"closed"}')
        return {"ticket":tid,"incident":body.incident}


class Login(Model):
    login: str = Field(pattern=r"^[a-z0-9_.-]{1,40}$")
    password: SecretStr = Field(max_length=256)


def derive(password,salt):
    return hashlib.scrypt(password,salt=salt,n=16384,r=8,p=1)


@app.post("/api/login")
def login(body:Login):
    password = body.password.get_secret_value().encode()
    with database() as db:
        row = db.execute("SELECT * FROM agents WHERE login=? AND active=1",(body.login,)).fetchone()
    if body.login=="admin":
        valid = secrets.compare_digest(password,PASSWORD.encode())
    else:
        candidate = derive(password,row["salt"] if row else bytes(16))
        valid = row and secrets.compare_digest(candidate,row["verifier"])
    if not valid or not row:
        raise HTTPException(401,"Неверный логин или пароль")
    return {"token":issue_session(row["id"],43200)}


def issue_session(uid,ttl):
    token = secrets.token_urlsafe(32)
    now = time.monotonic()
    with lock:
        for key in list(sessions):
            if sessions[key][1]<=now:
                del sessions[key]
        sessions[token] = (uid,now+ttl)
    return token


def staff(authorization:str=Header("")):
    token = authorization.removeprefix("Bearer ")
    with lock:
        uid,until = sessions.get(token,(None,0))
    if authorization.startswith("Bearer ") and until>time.monotonic():
        with database() as db:
            row = db.execute("SELECT id,name FROM agents WHERE id=? AND active=1",(uid,)).fetchone()
            if row:
                return dict(row)
    raise HTTPException(401,"Войдите в Desk")


@app.post("/api/logout")
def logout(authorization:str=Header("")):
    with lock:
        sessions.pop(authorization.removeprefix("Bearer "),None)
    if live.hub.loop:
        live.hub.loop.call_soon_threadsafe(live.hub.publish,{(None,"auth",True)})
    return {"ok":True}


def admin(user=Depends(staff)):
    if user["id"]!=1:
        raise HTTPException(403,"Нужен администратор")
    return user


class Agent(Login):
    name: str = Field(min_length=1,max_length=70)


@app.post("/api/v1/agents")
def add_agent(body:Agent,user=Depends(admin)):
    password = body.password.get_secret_value()
    if len(password)<12:
        raise HTTPException(422,"Минимум 12 символов в пароле")
    salt = secrets.token_bytes(16)
    verifier = derive(password.encode(),salt)
    with database(True) as db:
        if not db.execute("INSERT OR IGNORE INTO agents(login,name,salt,verifier) VALUES(?,?,?,?)",
                          (body.login,body.name,salt,verifier)).rowcount:
            raise HTTPException(409,"Этот логин уже занят")
        channels.log(db,user,"agent",detail=body.login)
    return {"ok":True}


@app.post("/api/v1/agents/{uid}/disable")
def disable(uid:int,user=Depends(admin)):
    if uid<=1:
        raise HTTPException(403)
    with database(True) as db:
        db.notify(None,"auth",True)
        channels.log(db,user,"disable",detail=str(uid))
        db.execute("UPDATE agents SET active=0 WHERE id=?",(uid,))
        db.execute("UPDATE tickets SET agent=NULL,rev=rev+1 WHERE agent=?",(uid,))
    return {"ok":True}


Category = Literal["service","billing","technical","other"]
Status = Literal["new","active","waiting","closed"]
Priority = Literal["normal","high","urgent"]


class Message(Model):
    text: str = Field(min_length=1,max_length=6000)
    filename: str = Field(default="",max_length=140)
    file: str = Field(default="",max_length=2796204)


class Ticket(Message):
    subject: str = Field(min_length=1,max_length=140)
    name: str = Field(min_length=1,max_length=80)
    contact: str = Field(default="",max_length=150)
    category: Category = "other"


def append(db,tid,kind,author,body,now):
    data = None
    if body.file or body.filename:
        try:
            data = base64.b64decode(body.file,validate=True)
            if not 0<len(data)<=2097152 or not re.fullmatch(r"[\w .()-]+\.(?:png|jpe?g|pdf|txt)",body.filename,re.I):
                raise ValueError()
        except ValueError:
            raise HTTPException(422,"Нужен PNG, JPG, PDF или TXT до 2 МиБ с простым именем")
    db.execute("INSERT INTO messages(ticket,kind,author,body,created,filename,data) VALUES(?,?,?,?,?,?,?)",
               (tid,kind,author,body.text,now,body.filename,data))


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


@app.post("/api/v1/tickets")
def create(body:Ticket):
    now = int(time.time())
    key = secrets.token_urlsafe(32)
    with database(True) as db:
        tid = db.execute("""INSERT INTO tickets(digest,name,contact,subject,category,created,updated,waiting_since)
          VALUES(?,?,?,?,?,?,?,?)""",(digest(key),body.name,body.contact,body.subject,body.category,now,now,now)).lastrowid
        append(db,tid,"client",body.name,body,now)
        channels.received(db,tid,True)
    return {"id":tid,"key":key}


def customer(x_ticket:str=Header("")):
    with database() as db:
        row = db.execute("SELECT id FROM tickets WHERE digest=?",(digest(x_ticket),)).fetchone()
    if not row:
        raise HTTPException(404,"Проверьте личную ссылку на обращение")
    return row["id"]


def thread(db,tid,internal=False):
    fields = "id,subject,category,status,created"
    if internal:
        fields += ",name,contact,agent,priority,waiting_since,first_reply,rev"
    row = db.execute(f"SELECT {fields} FROM tickets WHERE id=?",(tid,)).fetchone()
    if not row:
        raise HTTPException(404)
    clause = "" if internal else " AND kind IN ('client','reply')"
    messages = db.execute("""SELECT id,kind,author,body,created,filename FROM messages
                           WHERE ticket=?"""+clause+" ORDER BY id",(tid,))
    reads = dict(db.execute("SELECT team,last FROM reads WHERE room=?",(tid,)))
    return {"customerRead":reads.get(0,0),"teamRead":reads.get(1,0),**dict(row),**(channels.metadata(db,tid) if internal else {}),"messages":list(map(dict,messages))}


@app.get("/api/v1/customer")
def read_customer(tid=Depends(customer)):
    with database() as db:
        return thread(db,tid)


@app.post("/api/v1/customer")
def respond(body:Message,tid=Depends(customer)):
    now = int(time.time())
    with database(True) as db:
        row = db.execute("SELECT name FROM tickets WHERE id=?",(tid,)).fetchone()
        append(db,tid,"client",row["name"],body,now)
        channels.received(db,tid)
        db.execute("""UPDATE tickets SET status='active',updated=?,waiting_since=coalesce(waiting_since,?),
                      rev=rev+1 WHERE id=?""",(now,now,tid))
        return thread(db,tid)


def file_response(db,mid,tid=None):
    query = "SELECT data FROM messages WHERE id=? AND data IS NOT NULL"
    args = [mid]
    if tid is not None:
        query += " AND ticket=? AND kind IN ('client','reply')"
        args.append(tid)
    row = db.execute(query,args).fetchone()
    if not row:
        raise HTTPException(404)
    return Response(row["data"],media_type="application/octet-stream",headers={"Content-Disposition":"attachment"})


@app.get("/api/v1/customer/files/{mid}")
def public_file(mid:int,tid=Depends(customer)):
    with database() as db:
        return file_response(db,mid,tid)


@app.get("/api/v1/files/{mid}")
def staff_file(mid:int,user=Depends(staff)):
    with database() as db:
        return file_response(db,mid)


@app.get("/api/v1/queue")
def queue(q:str="",status:Status|None=None,agent:int|None=None,offset:int=0,user=Depends(staff)):
    clauses,args = [],[]
    if status:
        clauses.append("status=?")
        args.append(status)
    if agent is not None:
        clauses.append("coalesce(agent,0)=?")
        args.append(agent)
    if q.strip():
        clauses.append("instr(fold(subject||' '||name||' '||contact||' #'||id),?)")
        args.append(q.strip().casefold())
    where = (" WHERE "+" AND ".join(clauses)) if clauses else ""
    with database() as db:
        db.create_function("fold",1,str.casefold)
        rows = db.execute("""SELECT id,name,subject,status,priority,category,agent,updated,waiting_since,
            (SELECT count(*) FROM messages WHERE ticket=tickets.id AND kind='client'
              AND id>coalesce((SELECT last FROM reads WHERE room=tickets.id AND team=1),0)) unread
            FROM tickets"""+where+""" ORDER BY status='closed',priority='urgent' DESC,priority='high' DESC,
            updated DESC,id DESC LIMIT 41 OFFSET ?""",args+[max(0,offset)]).fetchall()
        counts = dict(db.execute("SELECT status,count(*) FROM tickets GROUP BY status"))
        agents = list(map(dict,db.execute("SELECT id,name,login,active FROM agents ORDER BY id")))
        snippets = list(map(dict,db.execute("SELECT * FROM snippets ORDER BY title")))
        return dict(items=[dict(r) for r in rows[:40]],more=len(rows)>40,counts=counts,agents=agents,
                    user=user,hours=HOURS,version=VERSION,snippets=snippets)


@app.get("/api/v1/tickets/{tid}")
def detail(tid:int,user=Depends(staff)):
    with database() as db:
        return thread(db,tid,True)


class Update(Model):
    rev: int
    status: Status
    agent: int|None
    priority: Priority
    category: Category


@app.post("/api/v1/tickets/{tid}")
def update(tid:int,body:Update,user=Depends(staff)):
    now = int(time.time())
    with database(True) as db:
        if body.agent and not db.execute("SELECT id FROM agents WHERE active=1 AND id=?",(body.agent,)).fetchone():
            raise HTTPException(422,"Выберите активного сотрудника")
        old = db.execute("SELECT status,priority,category,agent FROM tickets WHERE id=?",(tid,)).fetchone()
        changed = db.execute("""UPDATE tickets SET status=?,agent=?,priority=?,category=?,updated=?,rev=rev+1,
            waiting_since=CASE WHEN ? IN ('waiting','closed') THEN NULL ELSE coalesce(waiting_since,?) END
            WHERE id=? AND rev=?""",(body.status,body.agent or None,body.priority,body.category,now,
                                      body.status,now,tid,body.rev))
        if not changed.rowcount:
            raise HTTPException(409,"Обращение изменилось. Обновите карточку.")
        changes = {k:v for k,v in body.model_dump(exclude={"rev"}).items() if old[k]!=v}
        if changes:
            channels.log(db,user,"closed" if changes.get("status")=="closed" else "update",
                         tid,json.dumps(changes,ensure_ascii=False))
        return thread(db,tid,True)


class Reply(Message):
    rev:int
    kind:Literal["note","reply"]


@app.post("/api/v1/tickets/{tid}/messages")
def reply(tid:int,body:Reply,user=Depends(staff)):
    now = int(time.time())
    with database(True) as db:
        if not db.execute("UPDATE tickets SET rev=rev+1,updated=? WHERE id=? AND rev=?",
                          (now,tid,body.rev)).rowcount:
            raise HTTPException(409,"Есть изменения. Обновите карточку перед отправкой.")
        append(db,tid,body.kind,user["name"],body,now)
        channels.log(db,user,body.kind,tid)
        if body.kind=="reply":
            if body.file and channels.telegram_chat(db,tid):
                raise HTTPException(422,"В Telegram доступны только текстовые ответы")
            channels.answered(db,tid,body.text)
            db.execute("""UPDATE tickets SET first_reply=coalesce(first_reply,?),waiting_since=NULL,
                          status='waiting',agent=coalesce(agent,?) WHERE id=?""",(now,user["id"],tid))
        return thread(db,tid,True)


class Snippet(Model):
    title:str = Field(min_length=1,max_length=100)
    body:str = Field(min_length=1,max_length=4000)
    public:bool = False


@app.get("/api/v1/articles")
def articles():
    with database() as db:
        return list(map(dict,db.execute("SELECT title,body FROM snippets WHERE public=1 ORDER BY title")))


@app.post("/api/v1/snippets")
def save(body:Snippet,user=Depends(admin)):
    with database(True) as db:
        channels.log(db,user,"snippet",detail=body.title)
        db.execute("INSERT INTO snippets(title,body,public) VALUES(?,?,?)",(body.title,body.body,body.public))
    return {"ok":True}


@app.post("/api/v1/snippets/{sid}/delete")
def delete(sid:int,user=Depends(admin)):
    with database(True) as db:
        channels.log(db,user,"delete",detail=str(sid))
        db.execute("DELETE FROM snippets WHERE id=?",(sid,))
    return {"ok":True}


channels.install(app,database,staff,admin)


def socket_user(data):
    token = data.get("token")
    if not isinstance(token,str) or not token:
        raise HTTPException(401)
    if data.get("widget"):
        return False,customer(token)
    staff("Bearer "+token)
    return True,None


@app.websocket("/api/live")
async def socket(ws:WebSocket):
    await live.serve(ws,socket_user)


class Read(Model):
    last:int = Field(gt=0,lt=2**53)


def mark_read(tid,last,team):
    with database(True) as db:
        kind = "client" if team else "reply"
        if not db.execute("SELECT 1 FROM messages WHERE ticket=? AND id=? AND kind=?",(tid,last,kind)).fetchone():
            raise HTTPException(404)
        if db.execute("""INSERT INTO reads VALUES(?,?,?) ON CONFLICT(room,team)
                         DO UPDATE SET last=excluded.last WHERE excluded.last>reads.last""",(tid,team,last)).rowcount:
            db.notify(tid,"read")
    return {"ok":True}


@app.post("/api/v1/customer/read")
def customer_read(body:Read,tid=Depends(customer)):
    return mark_read(tid,body.last,False)


@app.post("/api/v1/tickets/{tid}/read")
def agent_read(tid:int,body:Read,user=Depends(staff)):
    return mark_read(tid,body.last,True)


def hub_session(account,ttl):
    with database() as db:
        row=db.execute("SELECT id FROM agents WHERE login=? AND active=1",(account,)).fetchone()
    if row:
        return issue_session(row["id"],ttl)


def inbox_events(account):
    with database() as db:
        agent=db.execute("SELECT id FROM agents WHERE login=? AND active=1",(account,)).fetchone()
        if not agent:
            return None
        args=(agent[0],agent[0])
        rows=db.execute("""SELECT m.id,m.created,CASE WHEN t.priority IN ('urgent','high') THEN 'urgent' ELSE 'ticket' END,m.ticket
            FROM messages m JOIN tickets t ON m.ticket=t.id
            WHERE m.kind='client' AND (?=1 OR t.agent=? OR t.agent IS NULL)
            ORDER BY m.id DESC LIMIT 30""",args)
        return [dict(id=i,at=at,kind=kind,obj=str(obj)) for i,at,kind,obj in rows if at]


def workspace_tasks(account):
    with database() as db:
        agent=db.execute("SELECT id FROM agents WHERE login=? AND active=1",(account,)).fetchone()
        if not agent:
            return None
        rows=db.execute("""SELECT id,status,priority,updated FROM tickets
            WHERE agent=? AND status!='closed'
            ORDER BY priority='urgent' DESC,priority='high' DESC,updated DESC,id DESC LIMIT 30""",
            (agent[0],))
        return [dict(kind="task",obj=str(i),status=status,priority=priority,at=at)
                for i,status,priority,at in rows]


hub_login.install_feed(app,"desk",lambda:DB,workspace_tasks,"workspace")
hub_login.install_feed(app,"desk",lambda:DB,inbox_events)
def search_hub(account,query):
    with database() as db:
        agent=db.execute("SELECT id FROM agents WHERE login=? AND active=1",(account,)).fetchone()
        if not agent:
            return None
        db.create_function("fold",1,str.casefold)
        rows=db.execute("""SELECT id,subject FROM tickets
            WHERE (?=1 OR agent=? OR agent IS NULL)
            AND instr(fold(subject||' '||name||' '||contact||' #'||id),?)
            ORDER BY id=? DESC,updated DESC,id DESC LIMIT 10""",
            (agent[0],agent[0],query.casefold(),query.lstrip('#')))
        return [dict(kind="ticket",obj=str(i),title=subject[:120]) for i,subject in rows]


def client_links(account,orders,org):
    marks=",".join("?" for _ in orders)
    with database() as db:
        agent=db.execute("SELECT id FROM agents WHERE login=? AND active=1",(account,)).fetchone()
        if not agent:
            return None
        rows=db.execute(f"""SELECT o.oid,t.id,t.subject FROM orders o JOIN tickets t ON o.ticket=t.id
            WHERE o.oid IN ({marks}) AND o.destination=? AND (?=1 OR t.agent=? OR t.agent IS NULL)
            ORDER BY t.updated DESC,t.id DESC LIMIT 21""",(*orders,channels.CRM,agent[0],agent[0]))
        return [dict(order=oid,kind="ticket",obj=str(i),title=subject[:120]) for oid,i,subject in rows]


hub_login.install_search(app,"desk",lambda:DB,search_hub,client_links)
hub_login.install(app,"desk","desk",lambda:DB,hub_session)

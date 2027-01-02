import asyncio
import channels
import httpx
import base64
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main


class Desk(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        password = secrets.token_hex(18)
        self.enterContext(patch.multiple(main, DB=Path(tmp)/"desk.sqlite", PASSWORD=password))
        self.enterContext(patch.multiple(channels, BOT="", FORM="", MAIL="", KEY=""))
        self.client = self.enterContext(TestClient(main.app))
        self.auth = self.login("admin",password)

    def test_inbox_scope(self):
        for _ in range(3):
            self.create()
        with main.database(True) as db:
            db.execute("INSERT INTO agents(id,login,name) VALUES(2,'operator','Example')")
            db.execute("UPDATE tickets SET agent=id WHERE id<=2")
        self.assertEqual(self.client.get("/api/hub/inbox").status_code,403)
        self.assertEqual([r['obj'] for r in main.workspace_tasks('operator')],['2'])
        self.assertEqual([r['obj'] for r in main.workspace_tasks('admin')],['1'])
        with main.database(True) as db:
            db.execute("UPDATE tickets SET status='closed' WHERE id=2")
        self.assertEqual(main.workspace_tasks('operator'),[])
        items=main.inbox_events('operator')
        self.assertEqual([r['obj'] for r in items],['3','2'])
        self.assertEqual(set(items[0]),{'at','kind','obj','id'})
        self.assertEqual(len(main.inbox_events('admin')),3)
        with main.database(True) as db:
            db.execute("UPDATE agents SET active=0 WHERE id=2")
        self.assertIsNone(main.inbox_events('operator'))
        self.assertIsNone(main.workspace_tasks('operator'))

    def test_flow_feed(self):
        path="/api/v1/flow/tickets"
        key=secrets.token_hex(32)
        headers={"X-Flow-Key":key}
        self.assertEqual(self.client.get(path,headers=headers).status_code,403)
        with patch.dict("os.environ",FLOW_KEY=key):
            with main.database(True) as db:
                channels.external(db,"monitor","test","Private","","Private","Hidden")
            self.assertEqual(self.client.get(path,headers=headers).json(),dict(cursor=1,events=[]))
            page=self.client.get(path+"?after=0",headers=headers).json()
            self.assertEqual(set(page["events"][0]),{"id","priority","category"})
            self.assertEqual(self.client.get(path+"?after=1",headers=headers).json()["events"],[])
            self.assertEqual(self.client.get("/api/v1/queue",headers=headers).status_code,401)

    def test_monitor_lifecycle(self):
        url="/api/v1/monitor/incidents"
        key=secrets.token_hex(32)
        auth={"X-Monitor-Key":key}
        body=dict(incident="a"*32,service="Сайт",started=1000)
        with patch.dict("os.environ",MONITOR_KEY=key,MONITOR_AGENT="unknown"):
            self.assertEqual(self.client.post(url,json=body,headers=self.auth).status_code,403)
            self.client.get("/api/v1/monitor/check",headers=auth).raise_for_status()
            for end in (None,None,1300,1300,None):
                result=self.client.post(url,json={**body,"recovered":end},headers=auth).raise_for_status().json()
                self.assertEqual(result["ticket"],1)
            ticket=self.client.get("/api/v1/tickets/1",headers=self.auth).json()
            self.assertEqual((ticket["agent"],ticket["source"],ticket["priority"],ticket["status"]),(1,"monitor","high","closed"))
            self.assertEqual(len(ticket["messages"]),2)
            self.assertIn("5 мин",ticket["messages"][1]["body"])
            self.assertEqual(self.client.get("/api/v1/queue",headers=auth).status_code,401)
            self.client.post(url,json={**body,"incident":"b"*32,"recovered":1300},headers=auth).raise_for_status()
            self.assertEqual(self.client.get("/api/v1/tickets/2",headers=self.auth).json()["status"],"closed")

    def login(self,username,password):
        data = self.client.post("/api/login",json=dict(login=username,password=password)).raise_for_status().json()
        return {"Authorization":"Bearer "+data["token"]}

    def create(self,name="Анна"):
        data = self.client.post("/api/v1/tickets",json=dict(name=name,subject="Оплата",text="Помогите",
                                contact="private@example.org")).raise_for_status().json()
        return "/api/v1/tickets/"+str(data["id"]),{"X-Ticket":data["key"]}


    def test_live_notes_receipts_and_reconnect(self):
        path,headers = self.create()
        def subscribe(ws):
            ws.send_json(dict(token=headers["X-Ticket"], widget=True))
            self.assertEqual(ws.receive_json(), {"type":"ready"})
            self.assertFalse(ws.receive_json()["online"])

        def message(kind,rev):
            data = self.client.post(path+"/messages", headers=self.auth,
                json=dict(kind=kind,text=kind,rev=rev)).raise_for_status().json()
            return data["messages"][-1]["id"]

        with self.client.websocket_connect("/api/live") as ws:
            subscribe(ws)
            note = message("note",1)
            ws.send_json({"type":"ping"})
            self.assertEqual(ws.receive_json(),{"type":"pong"})
            url = "/api/v1/customer/read"
            self.assertEqual(self.client.post(url,headers=headers,json=dict(last=note)).status_code,404)
            reply = message("reply",2)
            self.assertEqual(ws.receive_json(),dict(type="reply",room=1))
            self.client.post(url,headers=headers,json=dict(last=reply)).raise_for_status()
            self.assertEqual(ws.receive_json(),dict(type="read",room=1))
            self.assertEqual(self.client.get(path,headers=self.auth).json()["customerRead"],reply)
        missed = message("reply",3)
        with self.client.websocket_connect("/api/live") as ws:
            subscribe(ws)
            items = self.client.get("/api/v1/customer",headers=headers).json()["messages"]
            self.assertEqual([x["id"] for x in items if x["id"]>=reply],[reply,missed])

    def test_isolation(self):
        url,first = self.create()
        _,second = self.create("Олег")
        self.assertEqual(self.client.get(url,headers=first).status_code,401)
        self.assertEqual(self.client.get("/api/v1/customer").status_code,404)
        for i,kind in enumerate(("note","reply"),1):
            data = self.client.post(url+"/messages", headers=self.auth,json=dict(
                text=kind,kind=kind,rev=i,filename=kind+".txt",file=base64.b64encode(kind.encode()).decode()
            )).raise_for_status().json()
            mid = data["messages"][-1]["id"]
            path = "/api/v1/customer/files/"+str(mid)
            self.assertEqual(self.client.get(path,headers=second).status_code,404)
            self.assertEqual(self.client.get(path,headers=first).status_code,404 if kind=="note" else 200)
            self.assertEqual(self.client.get("/api/v1/files/"+str(mid),headers=self.auth).text,kind)
        visible = self.client.get("/api/v1/customer",headers=first)
        self.assertNotIn("note",visible.text)
        self.assertNotIn("private@",visible.text)
        self.assertEqual([m["kind"] for m in visible.json()["messages"]],["client","reply"])
        self.assertNotIn("Анна",self.client.get("/api/v1/customer",headers=second).text)

    def test_lifecycle(self):
        url,key = self.create()
        update = dict(status="active",agent=1,category="billing",priority="urgent",rev=1)
        self.client.post(url,headers=self.auth,json=update).raise_for_status()
        self.assertEqual(self.client.post(url,headers=self.auth,json=update).status_code,409)
        note = self.client.post(url+"/messages",headers=self.auth,json=dict(kind="note",text="test",rev=2)).json()
        self.assertIsNone(note["first_reply"])
        self.assertIsNotNone(note["waiting_since"])
        reply = self.client.post(url+"/messages",headers=self.auth,json=dict(kind="reply",text="OK",rev=3)).json()
        self.assertIsNotNone(reply["first_reply"])
        self.assertIsNone(reply["waiting_since"])
        self.assertEqual(reply["status"],"waiting")
        update.update(status="closed",rev=4)
        self.client.post(url,headers=self.auth,json=update).raise_for_status()
        main.initialize()
        self.assertEqual(self.client.get("/api/v1/customer",headers=key).json()["status"],"closed")
        self.client.post("/api/v1/customer",headers=key,json={"text":"Снова"}).raise_for_status()
        row = self.client.get("/api/v1/queue?q=анНА&status=active&agent=1",headers=self.auth).json()["items"][0]
        self.assertIsNotNone(row["waiting_since"])

    def test_roles(self):
        password = secrets.token_hex(16)
        body = dict(login="test",name="Оператор",password=password)
        self.client.post("/api/v1/agents",headers=self.auth,json=body).raise_for_status()
        user = self.login("test",password)
        self.assertEqual(self.client.post("/api/v1/agents",headers=user,json=body).status_code,403)
        self.client.post("/api/v1/agents/2/disable",headers=self.auth,json={}).raise_for_status()
        self.assertEqual(self.client.get("/api/v1/queue",headers=user).status_code,401)

    def test_articles(self):
        for public in (False,True):
            self.client.post("/api/v1/snippets",headers=self.auth,json=dict(
                title="FAQ",body=str(public),public=public)).raise_for_status()
        self.assertEqual(self.client.get("/api/v1/articles").json(),[{"title":"FAQ","body":"True"}])

    def test_widget(self):
        with patch.object(main,"ORIGIN","https://support.example.org"):
            for path in ("/","/widget"):
                policy = self.client.get(path).headers["content-security-policy"]
                self.assertEqual("https://support.example.org" in policy,path=="/widget")
        self.assertEqual(self.client.post("/api/v1/tickets",json=dict(
            name="Имя",subject="Тема",text="вопрос",filename="demo.html",file="YQ==")).status_code,422)
        self.assertEqual(self.client.get("/api/v1/queue",headers=self.auth).json()["items"],[])

    def test_activity(self):
        path,_ = self.create()
        for rev,kind in enumerate(("note","reply","reply"),1):
            self.client.post(path+"/messages",headers=self.auth,json=dict(
                kind=kind,text="not in journal",rev=rev)).raise_for_status()
        for rev in (4,5):
            self.client.post(path,headers=self.auth,json=dict(
                status="closed",priority="normal",category="other",agent=1,rev=rev)).raise_for_status()
        report = self.client.get("/api/v1/report",headers=self.auth).json()
        row = report["people"][0]
        self.assertEqual((row["notes"],row["handled"],row["replies"],row["closed"]),(1,1,2,1))
        self.assertEqual(report["totals"]["answered"],1)
        self.assertNotIn("not in journal",str(report["history"]))

    def test_bot(self):
        update = dict(update_id=42,message={"chat":{"type":"private","id":9,"first_name":"Анна"},
                                         "from":{"id":9},"text":"Вопрос"})
        with patch.object(channels,"BOT","123:test"):
            with main.database(True) as db:
                channels.ingest(db,update)
                channels.ingest(db,update)
                self.assertEqual(db.execute("SELECT count(*) FROM tickets").fetchone()[0],1)
            for rev,kind in enumerate(("note","reply"),1):
                self.client.post("/api/v1/tickets/1/messages",headers=self.auth,
                                 json=dict(kind=kind,text=kind,rev=rev)).raise_for_status()
            sent = []
            async def simulate():
                def send(req):
                    sent.append(req.content.decode())
                    return httpx.Response(200,json={"ok":True,"result":{}})
                async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
                    while await channels.deliver(main.database,client,"telegram"):
                        pass
            asyncio.run(simulate())
            self.assertEqual(len(sent),2)
            self.assertIn("reply",sent[-1])
            self.assertNotIn("note",str(sent))

    def test_email_retry(self):
        with patch.multiple(channels,HOST="smtp.example.org",SENDER="desk@example.org",MAIL="support@example.org"):
            self.create()
            with patch.object(channels,"mail",side_effect=OSError):
                self.assertFalse(asyncio.run(channels.deliver(main.database,None,"email")))
            with main.database(True) as db:
                row = db.execute("SELECT * FROM outbox").fetchone()
                self.assertEqual(row["attempts"],1)
                self.assertNotIn("Анна",row["body"])
                db.execute("UPDATE outbox SET due=0")
            with patch("smtplib.SMTP_SSL") as smtp:
                self.assertTrue(asyncio.run(channels.deliver(main.database,None,"email")))
                smtp.return_value.__enter__.return_value.send_message.assert_called_once()

    def test_forms_import(self):
        form = dict(title="Форма",fields=[dict(id="n",kind="name")])
        row = dict(id="ea3b90b2-3032-4c12-9511-6061f949eaa1",order=None,
                   answers=[["n","Имя","Ирина"]],state="pending")
        with main.database(True) as db:
            self.assertEqual(channels.import_row(db,form,row),1)
            self.assertTrue(channels.metadata(db,1)["pending"])
            row["order"] = "3727f508-2b89-4324-8bf5-b152f284b580"
            self.assertEqual(channels.import_row(db,form,row),0)
            self.assertEqual(channels.metadata(db,1)["order"],row["order"])
        path = "/api/v1/tickets/1/link"
        first,second = (self.client.post(path,headers=self.auth).json()["token"] for _ in range(2))
        self.assertEqual(self.client.get("/api/v1/customer",headers={"X-Ticket":first}).status_code,404)
        view = self.client.get("/api/v1/customer",headers={"X-Ticket":second}).raise_for_status().json()
        self.assertNotIn("history",view)
        self.assertNotIn("order",view)

    def test_flow_distinct_writer_and_retries(self):
        path="/api/v1/flow/tickets"
        data=dict(name="Customer",contact="123",subject="Test",text="Message")
        headers={"X-Flow-Write-Key":"b"*64,"Idempotency-Key":"c"*32}
        with patch.dict("os.environ",FLOW_KEY="a"*64,FLOW_WRITE_KEY="b"*64):
            self.assertEqual(self.client.post(path,json=data,headers={"X-Flow-Key":"a"*64}).status_code,403)
            self.assertEqual(self.client.get(path,headers=headers).status_code,403)
            for _ in range(2):
                self.assertEqual(self.client.post(path,json=data,headers=headers).raise_for_status().json(),{"ticket":1})
            with main.database() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0],1)

    def test_direct_notify(self):
        with patch.dict("os.environ",NOTIFY_KEY="d"*64,NOTIFY_URL="http://notify:8170"):
            main.initialize()
            with main.database(True) as db:
                db.execute("INSERT INTO tickets(digest,subject) VALUES('abc','private')")
            refs=[]
            def respond(request):
                refs.append(request.headers["Idempotency-Key"])
                self.assertNotIn(b"private",request.content)
                self.assertIn(b"ticket.created",request.content)
                return httpx.Response(503 if len(refs)==1 else 202,json={"accepted":1})
            async def check():
                async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
                    self.assertTrue(await channels.notify_once(main.database,client))
                    with main.database(True) as db:
                        db.execute("UPDATE notify_jobs SET due=0")
                    self.assertTrue(await channels.notify_once(main.database,client))
                    self.assertFalse(await channels.notify_once(main.database,client))
            asyncio.run(check())
            self.assertEqual(refs[0],refs[1])

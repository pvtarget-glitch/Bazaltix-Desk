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
        self.client = self.enterContext(TestClient(main.app))
        self.auth = self.login("admin",password)

    def login(self,username,password):
        data = self.client.post("/api/login",json=dict(login=username,password=password)).raise_for_status().json()
        return {"Authorization":"Bearer "+data["token"]}

    def create(self,name="Анна"):
        data = self.client.post("/api/v1/tickets",json=dict(name=name,subject="Оплата",text="Помогите",
                                contact="private@example.org")).raise_for_status().json()
        return "/api/v1/tickets/"+str(data["id"]),{"X-Ticket":data["key"]}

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

import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import main
import channels
import link_crm


class DeskCRM(unittest.TestCase):
    def test_scoped_conversation(self):
        tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        password=secrets.token_hex(18)
        key=secrets.token_hex(32)
        oid=str(uuid4())
        self.enterContext(patch.multiple(main,DB=tmp/"desk.sqlite",PASSWORD=password))
        self.enterContext(patch.multiple(channels,BOT="",FORM="",MAIL="",CRM="http://api:3000",KEY="out"))
        self.enterContext(patch.dict(os.environ,CRM_DESK_KEY=key))
        client=self.enterContext(TestClient(main.app))
        auth={"Authorization":"Bearer "+client.post("/api/login",json=dict(login="admin",password=password)).json()["token"]}
        read={"Authorization":"Bearer "+key}
        ticket=client.post("/api/v1/tickets",json=dict(subject="Repair",name="A",text="Help",contact="private")).json()
        path="/api/v1/tickets/"+str(ticket["id"])
        thread="/api/v1/crm/orders/"+oid+"/tickets/"+str(ticket["id"])
        def lookup(headers):
            return client.post("/api/v1/crm/tickets",json=dict(orders=[oid]),headers=headers)
        self.assertEqual(lookup(auth).status_code,403)
        self.assertEqual(client.get(path,headers=read).status_code,401)
        self.assertEqual(client.get(thread,headers=read).status_code,404)
        with patch.object(channels,"request",return_value=dict(id=oid,stage="active")):
            client.post(path+"/order/"+oid,headers=auth).raise_for_status()
            self.assertEqual(client.post(path+"/order/"+oid,headers=auth).status_code,409)
        with main.database(True) as db:
            db.execute("INSERT INTO messages(ticket,kind,body,filename,data) VALUES(1,'note','private','secret.txt',X'00')")
            db.executemany("INSERT INTO messages(ticket,kind,body) VALUES(1,'reply',?)",[(str(i),) for i in range(50)])
        self.assertNotIn("private",lookup(read).text)
        self.assertEqual(lookup(read).json()["items"][0]["orderId"],oid)
        data=client.get(thread,headers=read).json()
        self.assertTrue(data["more"])
        self.assertEqual(len(data["items"]),50)
        earlier=client.get(thread,headers=read,params=dict(before=data["items"][0]["id"])).json()
        self.assertEqual([m["body"] for m in earlier["items"]],["Help"])
        self.assertNotIn("private",str([data,earlier]))
        self.assertEqual(client.get(thread.replace(oid,str(uuid4())),headers=read).status_code,404)
        client.post(path+"/unlink/"+oid,headers=auth).raise_for_status()
        self.assertEqual(client.get(thread,headers=read).status_code,404)
        self.assertEqual(lookup(read).json()["items"],[])
        os.environ["CRM_DESK_KEY"]=""
        self.assertEqual(lookup(read).status_code,403)

    def test_pairing(self):
        home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        desk,crm=home/"Desk",home/"CRM"
        desk.mkdir()
        crm.mkdir()
        token="bzk_"+secrets.token_hex(32)
        (desk/".env").write_text("CRM_KEY="+token+"\n")
        (crm/"compose.yaml").write_text("CRM_DESK_KEY")
        self.enterContext(patch.multiple(link_crm,DESK=desk,CRM=crm))
        self.enterContext(patch("subprocess.run"))
        lookup=self.enterContext(patch("subprocess.check_output",return_value=""))
        with self.assertRaises(ValueError):
            link_crm.configure(True)
        lookup.return_value=str(uuid4())
        link_crm.configure(True)
        self.assertNotIn(token,str(lookup.call_args))
        key=link_crm.value((crm/".env").read_text(),"CRM_DESK_KEY")
        self.assertEqual(len(key),64)
        self.assertIn(key,(desk/".env").read_text())
        link_crm.configure(False)
        self.assertIn(token,(desk/".env").read_text())
        self.assertNotIn(key,(desk/".env").read_text())

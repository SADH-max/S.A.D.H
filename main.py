"""S.A.D.H WhatsApp gateway. Agents are executor-only; owner approval is authoritative."""
from __future__ import annotations
import os, json, hmac, hashlib, logging, secrets, re
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from typing import Any

import requests
import psycopg2
from psycopg2.extras import RealDictCursor, Json
from flask import Flask, request, jsonify
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("sadh")
app = Flask(__name__)

COMPANY = "Al-Dhiyab Holding Company"
OUT_OF_SCOPE = "سأعرض طلبك على مجلس الإدارة وأرد عليك"
GRAPH_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v27.0")
DATABASE_URL = os.getenv("DATABASE_URL", "")
VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "")
ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
OWNER_PHONE = re.sub(r"\D", "", os.getenv("OWNER_WHATSAPP_NUMBER", ""))
N8N_WEBHOOK_URL = os.getenv("N8N_WEBHOOK_URL", "")
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY", "")
AGENT_REGISTRY_PATH = os.getenv("AGENT_REGISTRY_PATH", "agents/agent_registry_101.json")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def db_connect():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is required. Configure a persistent PostgreSQL database.")
    return psycopg2.connect(DATABASE_URL, sslmode=os.getenv("DB_SSLMODE", "require"), cursor_factory=RealDictCursor)


@contextmanager
def db_session():
    conn = db_connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    sql = """
    CREATE TABLE IF NOT EXISTS inbound_messages (
      message_id TEXT PRIMARY KEY, sender TEXT NOT NULL, received_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    CREATE TABLE IF NOT EXISTS tasks (
      task_id TEXT PRIMARY KEY, sender TEXT NOT NULL, message TEXT NOT NULL,
      agent_id TEXT, status TEXT NOT NULL, result JSONB NOT NULL DEFAULT '{}'::jsonb,
      requires_owner_approval BOOLEAN NOT NULL DEFAULT FALSE,
      approval_action TEXT, approval_token_hash TEXT, approval_expires_at TIMESTAMPTZ,
      owner_approved_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
      updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    CREATE TABLE IF NOT EXISTS audit_logs (
      id BIGSERIAL PRIMARY KEY, task_id TEXT, event TEXT NOT NULL,
      details JSONB NOT NULL DEFAULT '{}'::jsonb, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """
    with db_session() as conn:
        with conn.cursor() as cur: cur.execute(sql)


def audit(task_id: str | None, event: str, details: dict | None = None):
    with db_session() as conn:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO audit_logs(task_id,event,details) VALUES(%s,%s,%s)", (task_id,event,Json(details or {})))


def load_agents() -> list[dict]:
    with open(AGENT_REGISTRY_PATH, "r", encoding="utf-8") as f:
        data=json.load(f)
    if not isinstance(data,list): raise RuntimeError("Agent registry must be a JSON list")
    return [a for a in data if a.get("enabled", True) is not False]


def detect_language(text: str) -> str:
    if re.search(r"[\u0600-\u06FF]", text):
        # Yemeni/Saudi are both Arabic; respond in accessible Arabic without pretending dialect certainty.
        return "ar"
    return "en"


def response_payload(agent_id: str | None, task_id: str, status: str, result: Any,
                     assumptions=None, sources=None, errors=None, requires_owner_approval=False):
    return {
      "agent_id": agent_id, "task_id": task_id, "status": status, "result": result,
      "assumptions": assumptions or [], "sources": sources or [], "errors": errors or [],
      "requires_owner_approval": bool(requires_owner_approval)
    }


def detect_sensitive_action(message: str) -> str | None:
    patterns = {
      "payment": r"دفع|ادفع|حوّل|تحويل|سداد|payment|pay|transfer|charge",
      "purchase": r"شراء|اشتر|اطلب المنتج|purchase|buy|order",
      "publish": r"انشر|نشر|اعلان|إعلان|publish|post|campaign",
      "contract": r"عقد|وقّع|توقيع|ارسل العقد|أرسل العقد|contract|sign"
    }
    for action, pattern in patterns.items():
        if re.search(pattern, message, re.IGNORECASE): return action
    return None


def route_agent(message: str, agents: list[dict]) -> dict | None:
    """Conservative keyword match against approved registry; never invents an agent."""
    words=[w for w in re.findall(r"[\w\u0600-\u06FF]+", message.lower()) if len(w)>2]
    best=None; best_score=0
    for agent in agents:
        searchable=" ".join(str(agent.get(k,"")) for k in ("name","department","role")).lower()
        score=sum(1 for w in words if w in searchable)
        # Require more than a generic single-token coincidence.
        if score>best_score:
            best, best_score=agent, score
    return best if best_score>=2 else None


def send_whatsapp(to: str, body: str):
    if not (ACCESS_TOKEN and PHONE_NUMBER_ID):
        raise RuntimeError("WhatsApp credentials are not configured")
    url=f"https://graph.facebook.com/{GRAPH_VERSION}/{PHONE_NUMBER_ID}/messages"
    resp=requests.post(url, headers={"Authorization":f"Bearer {ACCESS_TOKEN}","Content-Type":"application/json"},
      json={"messaging_product":"whatsapp","recipient_type":"individual","to":to,"type":"text","text":{"preview_url":False,"body":body[:4000]}}, timeout=20)
    resp.raise_for_status()
    return resp.json()


def send_json_reply(to: str, payload: dict):
    # JSON is the canonical response. It is sent as compact JSON text in WhatsApp.
    send_whatsapp(to, json.dumps(payload, ensure_ascii=False, separators=(",",":")))


def verify_meta_signature(raw: bytes, signature: str) -> bool:
    if not APP_SECRET: return False
    expected="sha256="+hmac.new(APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def create_task(sender: str, message: str, agent: dict | None, sensitive_action: str | None):
    task_id="SADH-"+secrets.token_hex(8).upper()
    token=secrets.token_urlsafe(24) if sensitive_action else None
    token_hash=hashlib.sha256(token.encode()).hexdigest() if token else None
    expires=datetime.now(timezone.utc)+timedelta(minutes=int(os.getenv("APPROVAL_TTL_MINUTES","30"))) if token else None
    agent_id=agent.get("id") if agent else None
    status="pending_owner_approval" if sensitive_action else ("queued" if agent else "board_review")
    result=response_payload(agent_id,task_id,status,None,requires_owner_approval=bool(sensitive_action))
    with db_session() as conn:
      with conn.cursor() as cur:
        cur.execute("""INSERT INTO tasks(task_id,sender,message,agent_id,status,result,requires_owner_approval,approval_action,approval_token_hash,approval_expires_at)
          VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
          (task_id,sender,message,agent_id,status,Json(result),bool(sensitive_action),sensitive_action,token_hash,expires))
    audit(task_id,"task_received",{"sender":sender,"agent_id":agent_id,"sensitive_action":sensitive_action})
    return task_id, token, expires


def handle_customer_message(sender: str, text: str):
    task_id=None
    try:
        lang=detect_language(text)
        # The owner can approve/reject only from the configured owner WhatsApp number.
        if OWNER_PHONE and sender == OWNER_PHONE and text.strip().lower().startswith("/approve "):
            return handle_owner_decision(sender,text.strip(),True)
        if OWNER_PHONE and sender == OWNER_PHONE and text.strip().lower().startswith("/reject "):
            return handle_owner_decision(sender,text.strip(),False)
        if text.strip().lower() in ("/start","/help","مساعدة","ابدأ"):
            payload=response_payload(None,"SADH-HELP","completed",
              "مرحبًا بك في Al-Dhiyab Holding Company. أرسل طلبك وسنوجهه للقسم المختص. لا تُنفذ أي عملية حساسة دون موافقة المالك." if lang=="ar" else
              "Welcome to Al-Dhiyab Holding Company. Send your request and it will be routed to the relevant team. Sensitive actions require owner approval.")
            send_json_reply(sender,payload); return
        agents=load_agents()
        agent=route_agent(text,agents)
        action=detect_sensitive_action(text)
        task_id, approval_token, expiry=create_task(sender,text,agent,action if agent else None)
        if not agent:
            payload=response_payload(None,task_id,"board_review",OUT_OF_SCOPE if lang=="ar" else "I will submit your request to the Board and get back to you.",
              assumptions=["لم يتم العثور على تطابق موثوق مع وكيل مفعل."],requires_owner_approval=False)
            send_json_reply(sender,payload)
            audit(task_id,"routed_to_board",{})
            return
        if action:
            # Draft/review only. No sensitive execution is sent to n8n before approval.
            if OWNER_PHONE:
                owner_notice=response_payload(agent["id"],task_id,"pending_owner_approval",
                  f"طلب موافقة مطلوب للإجراء {action}. الرمز: {approval_token}. للموافقة أرسل /approve {task_id} {approval_token}، وللرفض أرسل /reject {task_id} {approval_token}.",
                  requires_owner_approval=True)
                send_json_reply(OWNER_PHONE, owner_notice)
            payload=response_payload(agent["id"],task_id,"pending_owner_approval",
              "تم إيقاف الإجراء الحساس بانتظار موافقة المالك الموثقة." if lang=="ar" else "Sensitive action paused pending verified owner approval.",
              requires_owner_approval=True)
            send_json_reply(sender,payload)
            audit(task_id,"owner_approval_requested",{"action":action})
            return
        if not N8N_WEBHOOK_URL:
            payload=response_payload(agent["id"],task_id,"queued_not_dispatched",
              "تم تحديد الوكيل، لكن قناة تنفيذ n8n غير مهيأة بعد. لم يتم تنفيذ المهمة." if lang=="ar" else "The agent was identified, but the n8n dispatch endpoint is not configured. Nothing was executed.",
              errors=["N8N_WEBHOOK_URL is not configured"])
            send_json_reply(sender,payload); return
        dispatch={"company":COMPANY,"task_id":task_id,"agent_id":agent["id"],"agent":agent,
          "task_payload":{"message":text,"sender":sender,"language":lang},"authority":"executor_only",
          "decision_owner":"owner","execution_mode":"non_sensitive_task_only",
          "requires_owner_approval":False,"received_at":now_iso()}
        r=requests.post(N8N_WEBHOOK_URL,json=dispatch,headers={"X-SADH-Internal-Key":INTERNAL_API_KEY},timeout=25)
        r.raise_for_status()
        try: result=r.json()
        except ValueError: result={"result":r.text[:1000]}
        # Only accept a bounded JSON response; preserve required response contract.
        status=str(result.get("status","submitted"))
        payload=response_payload(agent["id"],task_id,status,result.get("result",result),
          result.get("assumptions",[]),result.get("sources",[]),result.get("errors",[]),
          bool(result.get("requires_owner_approval",False)))
        with db_session() as conn:
          with conn.cursor() as cur:
            cur.execute("UPDATE tasks SET status=%s,result=%s,updated_at=NOW() WHERE task_id=%s",(status,Json(payload),task_id))
        send_json_reply(sender,payload)
        audit(task_id,"n8n_dispatched",{"agent_id":agent["id"],"status":status})
    except Exception as exc:
        log.exception("Task processing failed task_id=%s",task_id)
        try:
            if task_id: audit(task_id,"task_failed",{"error":str(exc)[:500]})
            payload=response_payload(None,task_id or "SADH-ERROR","failed",None,errors=["تعذر تنفيذ المهمة؛ تم إيقافها وتسجيل الخطأ."],requires_owner_approval=False)
            send_json_reply(sender,payload)
        except Exception: log.exception("Could not send failure response")


def handle_owner_decision(sender: str, command: str, approve: bool):
    parts=command.split()
    if len(parts)!=3: return send_json_reply(sender,response_payload(None,"SADH-APPROVAL","rejected","صيغة الأمر غير صحيحة."))
    _,task_id,token=parts
    token_hash=hashlib.sha256(token.encode()).hexdigest()
    with db_session() as conn:
      with conn.cursor() as cur:
        cur.execute("SELECT * FROM tasks WHERE task_id=%s FOR UPDATE",(task_id,)); row=cur.fetchone()
        if not row or not row["requires_owner_approval"] or not row["approval_token_hash"] or not hmac.compare_digest(row["approval_token_hash"],token_hash):
            return send_json_reply(sender,response_payload(None,task_id,"rejected","رمز أو مهمة غير صالحين."))
        if row["owner_approved_at"] or row["status"] not in ("pending_owner_approval",):
            return send_json_reply(sender,response_payload(row["agent_id"],task_id,"rejected","تمت معالجة هذا الطلب مسبقًا."))
        if row["approval_expires_at"] < datetime.now(timezone.utc):
            cur.execute("UPDATE tasks SET status='approval_expired',updated_at=NOW() WHERE task_id=%s",(task_id,))
            return send_json_reply(sender,response_payload(row["agent_id"],task_id,"approval_expired","انتهت صلاحية الموافقة."))
        if approve:
            cur.execute("UPDATE tasks SET status='owner_approved',owner_approved_at=NOW(),approval_token_hash=NULL,updated_at=NOW() WHERE task_id=%s",(task_id,))
            result="تم تسجيل موافقة المالك. لا ينفذ الإجراء إلا بعد تحقق سير العمل من الموافقة عبر بوابة موثوقة."
            status="owner_approved"
        else:
            cur.execute("UPDATE tasks SET status='owner_rejected',approval_token_hash=NULL,updated_at=NOW() WHERE task_id=%s",(task_id,))
            result="تم رفض الطلب من المالك."; status="owner_rejected"
    audit(task_id,status,{"owner":sender,"action":row["approval_action"]})
    if approve:
        if not N8N_WEBHOOK_URL:
            result += " لم يتم إرسال المهمة إلى n8n لأن N8N_WEBHOOK_URL غير مضبوط."
        else:
            agents=load_agents()
            agent=next((a for a in agents if a.get("id")==row["agent_id"]),None)
            if not agent:
                result += " تعذر العثور على تعريف الوكيل؛ لم يتم تنفيذ أي إجراء."
            else:
                dispatch={"company":COMPANY,"task_id":task_id,"agent_id":row["agent_id"],"agent":agent,
                  "task_payload":{"message":row["message"],"sender":row["sender"],"language":detect_language(row["message"])},
                  "authority":"executor_only","decision_owner":"owner","authorized_action":row["approval_action"],
                  "execution_mode":"owner_approved_sensitive_action_requires_live_verification",
                  "requires_owner_approval":True,"received_at":now_iso()}
                try:
                    r=requests.post(N8N_WEBHOOK_URL,json=dispatch,headers={"X-SADH-Internal-Key":INTERNAL_API_KEY},timeout=25)
                    r.raise_for_status()
                    with db_session() as conn:
                        with conn.cursor() as cur:
                            cur.execute("UPDATE tasks SET status='approval_dispatched',updated_at=NOW() WHERE task_id=%s",(task_id,))
                    audit(task_id,"approved_task_dispatched_to_n8n",{"action":row["approval_action"]})
                    result += " تم إرسال المهمة إلى n8n؛ ويجب عليه التحقق من الموافقة مباشرة قبل أي إجراء خارجي."
                    status="approval_dispatched"
                except Exception as exc:
                    log.exception("Approved task dispatch failed task_id=%s",task_id)
                    audit(task_id,"approved_task_dispatch_failed",{"error":str(exc)[:500]})
                    result += " فشل إرسال المهمة إلى n8n؛ أوقف النظام التنفيذ وسجل الخطأ."
                    status="approved_not_dispatched"
    send_json_reply(sender,response_payload(row["agent_id"],task_id,status,result,requires_owner_approval=True))


@app.get("/health")
def health(): return jsonify({"service":"sadh-whatsapp-gateway","status":"ok"}),200

@app.get("/webhook/whatsapp")
def verify_webhook():
    mode=request.args.get("hub.mode"); token=request.args.get("hub.verify_token"); challenge=request.args.get("hub.challenge")
    if mode=="subscribe" and VERIFY_TOKEN and hmac.compare_digest(token or "",VERIFY_TOKEN): return challenge,200
    return "Forbidden",403

@app.post("/webhook/whatsapp")
def whatsapp_webhook():
    raw=request.get_data()
    if not verify_meta_signature(raw,request.headers.get("X-Hub-Signature-256","")):
        return jsonify({"error":"invalid_signature"}),401
    data=request.get_json(silent=True) or {}
    try:
      for entry in data.get("entry",[]):
       for change in entry.get("changes",[]):
        value=change.get("value",{})
        for msg in value.get("messages",[]):
         msg_id=msg.get("id"); sender=re.sub(r"\D","",msg.get("from","")); body=(msg.get("text") or {}).get("body","")
         if not msg_id or not sender or not body: continue
         with db_session() as conn:
          with conn.cursor() as cur:
           cur.execute("INSERT INTO inbound_messages(message_id,sender) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING message_id",(msg_id,sender))
           inserted=cur.fetchone()
         if inserted: handle_customer_message(sender,body)
      return jsonify({"status":"accepted"}),200
    except Exception:
      log.exception("Webhook processing error")
      return jsonify({"status":"error"}),500

@app.get("/internal/approvals/<task_id>")
def get_approval(task_id):
    # n8n must call this endpoint before any sensitive side effect.
    if not INTERNAL_API_KEY or not hmac.compare_digest(request.headers.get("X-SADH-Internal-Key",""),INTERNAL_API_KEY):
        return jsonify({"error":"unauthorized"}),401
    with db_session() as conn:
      with conn.cursor() as cur:
       cur.execute("SELECT task_id,status,approval_action,owner_approved_at,approval_expires_at,requires_owner_approval FROM tasks WHERE task_id=%s",(task_id,)); row=cur.fetchone()
    if not row: return jsonify({"approved":False,"reason":"task_not_found"}),404
    approved=(row["status"] in ("owner_approved","approval_dispatched","approved_not_dispatched") and row["owner_approved_at"] is not None and row["approval_expires_at"] is not None and row["approval_expires_at"] > datetime.now(timezone.utc))
    return jsonify({"approved":approved,"task":dict(row),"note":"Approval is bound to this task and action. Verify again immediately before the side effect."}),200

if DATABASE_URL:
    try:
        init_db()
    except Exception:
        log.exception("Database initialization failed")
        raise

if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.getenv("PORT","10000")))

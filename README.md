# بوابة واتساب لشركة Al-Dhiyab Holding Company (S.A.D.H)

بوت واتساب مركزي يستقبل رسائل العملاء، يطابق الطلب مع سجل الوكلاء، ثم يرسل المهام العادية إلى Webhook في n8n. الوكلاء `executor_only` ولا يملكون صلاحية القرار. الدفع والشراء والنشر والعقود تتوقف افتراضيًا حتى موافقة المالك من رقم واتساب المعتمد.

> **حالة المشروع:** هذه نسخة تشغيل أولية (MVP) لبوابة واتساب. تشغيلها الفعلي يحتاج إعداد حساب Meta WhatsApp Cloud API، قاعدة PostgreSQL، وربط Webhook في n8n. لا تدّعي هذه الملفات أن سير عمل الوكلاء الـ101 قد تم إنشاؤه أو اختباره تلقائيًا.

## محتويات المستودع

- `main.py`: تطبيق Flask ونقطة استقبال Webhook والتحقق من توقيع Meta.
- `agents/agent_registry_101.json`: سجل 99 وكيلًا من الحزمة الأصلية مع خانتين غير مفعّلتين للوكيلين 100 و101.
- `requirements.txt`: المكتبات.
- `Procfile` و`render.yaml`: إعداد النشر على Render.
- `.env.example`: أسماء المتغيرات فقط دون أسرار.

## ملاحظة مهمة حول عدد الوكلاء

الحزمة الأصلية تحتوي على 94 وكيلًا متخصصًا (`ADH-AG-001` إلى `ADH-AG-094`) و5 وكلاء تسويق بالعمولة (`ADH-AFF-001` إلى `ADH-AFF-005`)؛ أي 99 وكيلًا. أضيفت خانتا `ADH-AG-095` و`ADH-AG-096` كقوالب غير مفعّلة دون اختراع تخصصات. يجب أن يحدد المالك اسميهما وتخصصيهما وصلاحياتهما قبل تفعيلهما.

## 1) رفع المشروع إلى GitHub

1. فك ضغط المشروع على جهازك.
2. أنشئ مستودعًا جديدًا في GitHub باسم `sadh-whatsapp-gateway`.
3. ارفع محتويات مجلد المشروع إلى جذر المستودع، وليس مجلدًا متداخلًا.
4. تأكد من عدم رفع ملف `.env` أو أي Token. ارفع `.env.example` فقط.
5. لا ترفع مفاتيح Meta أو مفاتيح n8n أو كلمات المرور إلى GitHub.

باستخدام Git من مجلد المشروع:

```bash
git init
git add .
git commit -m "Initial S.A.D.H WhatsApp gateway"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/sadh-whatsapp-gateway.git
git push -u origin main
```

## 2) إعداد Meta WhatsApp Cloud API

1. أنشئ تطبيقًا في Meta for Developers وأضف منتج WhatsApp.
2. أكمل إعداد WhatsApp Business Platform ورقم الهاتف.
3. احصل على `Phone Number ID` وAccess Token وApp Secret.
4. بعد نشر الخدمة على Render، استخدم عنوان:
   `https://YOUR-SERVICE.onrender.com/webhook/whatsapp`
5. في إعدادات Webhooks لدى Meta، اختر WhatsApp Business Account واشترك في حقل `messages`.
6. استخدم قيمة `WHATSAPP_VERIFY_TOKEN` الموجودة في Render للتحقق من Webhook.
7. أضف `WHATSAPP_APP_SECRET` للتحقق من توقيع كل طلب POST.
8. اختبر استقبال رسالة من رقم مسموح وفق إعدادات حساب Meta.

## 3) النشر على Render

1. افتح Render واختر **New +** ثم **Blueprint**.
2. اربط حساب GitHub واختر مستودع `sadh-whatsapp-gateway`.
3. راجع الخدمات وقاعدة البيانات التي يعرّفها `render.yaml` ثم وافق على الإنشاء.
4. بعد الإنشاء افتح خدمة الويب ثم **Environment**.
5. أدخل القيم الحقيقية التالية كمتغيرات سرية في Render، ولا تضعها في GitHub:
   - `WHATSAPP_APP_SECRET`
   - `WHATSAPP_ACCESS_TOKEN`
   - `WHATSAPP_PHONE_NUMBER_ID`
   - `OWNER_WHATSAPP_NUMBER` بصيغة دولية أرقام فقط دون `+`
   - `N8N_WEBHOOK_URL`
6. احتفظ بالقيم التي أنشأها Render تلقائيًا لـ`DATABASE_URL` و`WHATSAPP_VERIFY_TOKEN` و`INTERNAL_API_KEY`.
7. انتظر نجاح Build وDeploy، ثم افتح `https://YOUR-SERVICE.onrender.com/health` ويجب أن تحصل على `{"status":"ok"...}`.
8. أعد إعداد عنوان Webhook في Meta بعد معرفة نطاق الخدمة النهائي.

**تنبيه تكلفة:** ملف Blueprint ينشئ Web Service بخطة `starter` وقاعدة PostgreSQL بخطة `basic-256mb`. تحقق من الأسعار والتوافر في حساب Render قبل الموافقة؛ قد تكون الخدمات مدفوعة وتتغير الخطط والأسعار.

## 4) متغيرات البيئة

انسخ `.env.example` إلى `.env` محليًا واملأ القيم محليًا فقط. على Render أدخلها من صفحة Environment. لا تشاركها في المحادثات أو المستودعات.

## 5) ربط n8n

أنشئ Webhook في n8n بطريقة POST، ثم ضع عنوانه في `N8N_WEBHOOK_URL`. يستقبل n8n JSON يتضمن:

- `task_id`, `agent_id`, `agent`
- `task_payload.message`, `task_payload.sender`, `task_payload.language`
- `authority: executor_only`, `decision_owner: owner`
- `execution_mode: non_sensitive_task_only`

على سير عمل n8n أن يتحقق من `X-SADH-Internal-Key`، ويعيد JSON يحتوي على `status`, `result`, `assumptions`, `sources`, `errors`, `requires_owner_approval`.

**مهم:** لا تعتبر بيانات الموافقة القادمة من نموذج لغوي أو من العميل دليلًا على الموافقة. قبل أي أثر خارجي حساس، بعد موافقة المالك يرسل البوت المهمة إلى n8n بوضع تنفيذ حساس مقيّد. يجب على n8n استدعاء:

`GET https://YOUR-SERVICE.onrender.com/internal/approvals/TASK_ID`

مع Header باسم `X-SADH-Internal-Key` وقيمة `INTERNAL_API_KEY`. لا تنفذ الإجراء إلا إذا أعاد الخادم `approved: true` وكانت الموافقة مرتبطة بالمهمة والإجراء نفسه (`task.approval_action`). أعد التحقق مباشرة قبل التنفيذ، واجعل كل عملية حساسة منفصلة عن إعداد المسودة.

## 6) أوامر موافقة المالك

عند اكتشاف طلب حساس، يوقفه البوت ويرسل للمالك رمزًا مؤقتًا إلى رقم `OWNER_WHATSAPP_NUMBER`. يرسل المالك من الرقم نفسه:

```text
/approve SADH-TASK_ID TOKEN
```

أو للرفض:

```text
/reject SADH-TASK_ID TOKEN
```

الرمز مرتبط بمهمة واحدة ويُستخدم مرة واحدة. لا تشارك الرمز مع العميل. تسجيل الموافقة لا يعني أن الدفع أو النشر أو الشراء أو إرسال العقد قد تم؛ يجب على n8n التحقق من سجل الموافقة وتنفيذ الإجراء فقط ضمن التكاملات المصرح بها.

## 7) الاختبار المحلي

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env       # Windows: copy .env.example .env
python main.py
```

تحتاج قاعدة PostgreSQL متاحة محليًا وتعبئة `DATABASE_URL`. اختبر `GET /health` ثم استخدم أداة Meta لاختبار Webhook. لا تختبر موافقات حقيقية أو مدفوعات في الإنتاج.

## حدود النسخة الحالية

- تصنيف الوكيل الحالي محافظ ويعتمد مطابقة كلمات من الاسم والقسم والدور؛ لا يضمن فهم كل صياغة. إذا لم يجد تطابقًا كافيًا يحيل الطلب إلى مجلس الإدارة.
- هذه البوابة لا تنشئ تلقائيًا 101 Workflow في n8n؛ يلزم إعداد وربط سير العمل الخاص بكل وكيل في n8n.
- الوكيلان 100 و101 غير مفعلين حتى يحدد المالك تخصصيهما.
- دعم اللهجات العربية والإنجليزية في هذه النسخة عبر نص عربي/إنجليزي عام؛ تحديد اللهجة اليمنية مقابل السعودية ليس مضمونًا.
- لا ترسل بيانات حساسة أو أسرار عملاء إلى نماذج أو Webhooks غير معتمدة.
- راجع سياسات Meta وWhatsApp Business Platform، خصوصًا قوالب الرسائل ونافذة خدمة العملاء.

## عقد JSON الموحد

كل استجابة مرسلة للعميل تتضمن الحقول التالية:

```json
{
  "agent_id": "ADH-AG-001",
  "task_id": "SADH-0123456789ABCDEF",
  "status": "queued",
  "result": null,
  "assumptions": [],
  "sources": [],
  "errors": [],
  "requires_owner_approval": false
}
```

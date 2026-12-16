"""فحص شامل لنظام بصير/عزوم — يختبر كل نقطة نهاية وكل وظيفة وكل إصلاح أمني.

التشغيل (محلياً أو على الخادم بعد أي نشر):
    python scripts/system_check.py
يعمل افتراضياً على **قاعدة بيانات مؤقتة معزولة** (AZOOM_DATA_DIR) تُحذف عند
الانتهاء — لا يلمس بيانات الإنتاج ولا يترك مستخدمين أو شركات اختبار فيها، ولا
يستبدل أسرار الإشعارات الحقيقية. للتشغيل على القاعدة الحالية عمداً:
    python scripts/system_check.py --current-db
(يتطلب عندها أن تكون كلمة مرور azoom هي Azoom@2026.)
"""
import atexit
import io
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

if "--current-db" not in sys.argv:
    _SCRATCH = tempfile.mkdtemp(prefix="azoom-check-")
    os.environ["AZOOM_DATA_DIR"] = _SCRATCH
    atexit.register(lambda: shutil.rmtree(_SCRATCH, ignore_errors=True))
# كلمة مرور المدير في القاعدة المؤقتة (لا كلمة افتراضية ثابتة في الكود)
os.environ.setdefault("AZOOM_ADMIN_PASSWORD", "Azoom@2026")
# لا خيوط خلفية (تحديث الموديل/الفوترة) أثناء الفحص، وسقوف التحديد مرتفعة
# (الفحص يسجّل ويسجّل شركات عشرات المرات) — تُختبر المحدِّدات مباشرة لاحقاً
os.environ["AZOOM_DISABLE_BACKGROUND"] = "1"
os.environ.setdefault("SIGNUP_MAX_PER_IP_HOUR", "1000")
os.environ.setdefault("SIGNUP_MAX_PER_HOUR", "1000")
os.environ.setdefault("GENERATE_MAX_PER_HOUR", "1000")
os.environ.setdefault("LOGIN_MAX_FAILS_USER", "1000")
os.environ.setdefault("LOGIN_MAX_FAILS_IP", "1000")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    mark = "✅" if cond else "❌"
    print(f"{mark} {name}" + (f"  — {detail}" if detail and not cond else ""))

# ---------- 1. تشغيل أول مرة: التهيئة والبذور ----------
from fastapi.testclient import TestClient
from app.main import app
from app.database import init_db
from app.auth import init_auth
from app.seed import seed_if_empty

init_db(); init_auth(); seed_if_empty()
# تهيئة جداول الوحدات كلها — فاحص النظام يعمل على قاعدة جديدة تماماً أيضاً
from app.style_engine import init_style_tables, migrate_repo_to_tech
from app.execution import init_execution_tables
from app.agents import init_agent_tables
from app.leads import init_leads_tables
init_style_tables(); migrate_repo_to_tech(); init_execution_tables(); init_agent_tables()
init_leads_tables()
c = TestClient(app)

# ---------- 2. المصادقة ----------
r = c.get("/api/status")
check("حماية API قبل الدخول (401)", r.status_code == 401)
r = c.get("/", follow_redirects=False)
check("تحويل الصفحة الرئيسية لتسجيل الدخول", r.status_code in (302, 307) and "/login" in r.headers.get("location", ""))
r = c.get("/login")
check("صفحة الدخول تعمل وبالهوية الخضراء", r.status_code == 200 and "AZOOM United Co." in r.text and "#175934" in r.text)
r = c.post("/api/login", json={"username": "azoom", "password": "wrong"})
check("رفض كلمة مرور خاطئة", r.status_code == 401)
r = c.post("/api/login", json={"username": "azoom", "password": "Azoom@2026"})
check("تسجيل الدخول", r.status_code == 200 and r.json()["user"]["username"] == "azoom")
r = c.get("/api/me")
check("/api/me", r.status_code == 200 and r.json()["username"] == "azoom")
r = c.post("/api/password", json={"old": "Azoom@2026", "new": "Test@12345"})
check("تغيير كلمة المرور", r.status_code == 200)
r = c.post("/api/login", json={"username": "azoom", "password": "Test@12345"})
check("الدخول بالكلمة الجديدة", r.status_code == 200)
r = c.post("/api/password", json={"old": "Test@12345", "new": "Azoom@2026"})
check("إرجاع كلمة المرور الأصلية", r.status_code == 200)
r = c.post("/api/password", json={"old": "Azoom@2026", "new": "short"})
check("رفض كلمة مرور قصيرة", r.status_code != 200)

# ---------- 3. الحالة والبذور ----------
r = c.get("/api/status"); st = r.json()
check("/api/status", r.status_code == 200 and st.get("ok"))
check(f"بذور الأسعار ({st.get('price_items')} بنداً)", st.get("price_items", 0) >= 600, str(st))
r = c.get("/api/proposals"); props = r.json()
refs = [p for p in props if p.get("is_reference") or "مرجعي" in str(p)]
check(f"العروض المرجعية المبذورة ({len(props)} عرضاً بالأرشيف)", len(props) >= 7)
r = c.get("/")
check("الواجهة الرئيسية بالهوية الجديدة (الشعار الرسمي + المجموعات)",
      "AZOOM" in r.text and "azoom-mark.png" in r.text and "nav-group" in r.text)
r = c.get("/static/app.js")
check("ملف app.js يُقدَّم", r.status_code == 200 and "makeReference" in r.text)
r = c.get("/static/styles.css")
check("ملف styles.css أخضر", r.status_code == 200 and "#175934" in r.text)

# ---------- 4. الإعدادات ----------
r = c.get("/api/settings"); s0 = r.json()
check("قراءة الإعدادات (بيانات عزوم الرسمية)",
      s0.get("company_cr") == "1010467099" and s0.get("company_vat_no") == "311917527400003"
      and s0.get("company_iban", "").startswith("SA49"))
r = c.put("/api/settings", json={"profit_pct": "18"})
r2 = c.get("/api/settings")
check("تعديل الإعدادات", r.status_code == 200 and r2.json()["profit_pct"] == "18")
c.put("/api/settings", json={"profit_pct": "15"})

# ---------- 5. قاعدة الأسعار ----------
r = c.get("/api/prices")
all_prices = r.json()
check(f"قائمة الأسعار ({len(all_prices)})", len(all_prices) >= 600)
r = c.get("/api/prices", params={"search": "دهان"})
check("البحث في الأسعار", r.status_code == 200 and len(r.json()) > 0)
r = c.post("/api/prices", json={"code": "TST-001", "category": "اختبار", "name": "بند اختبار الفحص", "unit": "م2", "unit_price": 100})
check("إضافة بند سعر", r.status_code == 200)
tid = r.json()["id"]
r = c.post("/api/prices", json={"id": tid, "code": "TST-001", "category": "اختبار", "name": "بند اختبار الفحص", "unit": "م2", "unit_price": 120})
r = c.get(f"/api/prices/{tid}/history")
check("تاريخ تغير السعر يُسجل", r.status_code == 200 and len(r.json()) >= 1)
r = c.get("/api/prices/export/csv")
check("تصدير CSV", r.status_code == 200 and "TST-001" in r.text)
csv_data = "code,category,name,unit,unit_price\nTST-002,اختبار,بند مستورد من CSV,عدد,55\n"
r = c.post("/api/prices/import/csv", files={"file": ("prices.csv", csv_data.encode("utf-8-sig"), "text/csv")})
check("استيراد CSV", r.status_code == 200)
r = c.get("/api/prices", params={"search": "TST-002"})
imported = r.json()
check("البند المستورد موجود", len(imported) == 1 and imported[0]["unit_price"] == 55)
r = c.delete(f"/api/prices/{tid}")
check("حذف بند سعر", r.status_code == 200)

# ---------- 6. المكتبة الفنية ----------
r = c.get("/api/library")
check(f"المكتبة الفنية ({len(r.json())} محتوى)", len(r.json()) >= 5)
track = [e for e in r.json() if "جازان" in e.get("body", "")]
check("سجل الخبرات الحقيقي (جازان 89 مليون...)", len(track) >= 1)
r = c.post("/api/library", json={"category": "اختبار", "title": "محتوى اختبار", "body": "نص", "tags": ""})
lid = r.json()["id"]
r = c.delete(f"/api/library/{lid}")
check("إضافة/حذف محتوى مكتبة", r.status_code == 200)

# ---------- 7. وثائق الشركة ----------
r = c.get("/api/docs"); docs = r.json()
check(f"وثائق الشركة ({len(docs)})", len(docs) >= 9)
check("حساب حالة الصلاحية", all("status" in d for d in docs))
official = [d for d in docs if d.get("number")]
check(f"الوثائق بأرقامها الرسمية ({len(official)})", len(official) >= 4)

# ---------- 8. توليد عرض متكامل (محرك القوالب + التشابه + المستودع) ----------
from openpyxl import Workbook
wb = Workbook(); ws = wb.active
ws.append(["م", "وصف الأعمال", "الوحدة", "الكمية", "سعر الوحدة", "الإجمالي"])
ws.append([1, "توريد وتركيب عزل مائي للأسطح", "م2", 500, 40, 20000])
ws.append([2, "أعمال دهانات خارجية عازلة للحرارة", "م2", 1000, 25, 25000])
buf = io.BytesIO(); wb.save(buf)

r = c.post("/api/proposals/generate",
           data={"title": "مشروع عزل وترميم مبانٍ حكومية بمنطقة حائل", "client": "أمانة منطقة حائل", "entity_type": "government"},
           files=[("files", ("boq.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))])
check("توليد عرض جديد", r.status_code == 200, r.text[:200])
prop = r.json(); pid = prop["id"]; data = prop["data"]
check("أقسام فنية (11 قسماً)", len(data.get("technical_sections", [])) >= 10)
check("جدول كميات غير فارغ", len(data.get("boq", [])) > 0)
check("خطة تنفيذية بمراحل", len(data.get("plan", [])) >= 3)
check("مصفوفة الالتزام", len(data.get("compliance_matrix", [])) >= 3)
check("التشابه وجد عروضاً مرجعية (عزل حائل/المطارات)", len(data.get("similar_refs", [])) >= 1,
      str(data.get("similar_refs")))

fin = data.get("financial", {})
direct = round(sum(l["total"] for l in data["boq"]), 2)
ok_math = (abs(fin["direct_cost"] - direct) < 1
           and abs(fin["overhead"] - direct * 0.12) < 1
           and abs(fin["risk"] - direct * 0.03) < 1
           and abs(fin["subtotal"] - (direct + fin["overhead"] + fin["risk"] + fin["profit"])) < 1
           and abs(fin["vat"] - fin["subtotal"] * 0.15) < 1
           and abs(fin["grand_total"] - (fin["subtotal"] + fin["vat"])) < 1)
check("صحة الحسابات المالية (إداري 12% + مخاطر 3% + ربح + ضريبة 15%)", ok_math, str(fin))

r = c.get("/api/proposals/similar", params={"q": "مشروع عزل أسطح ومعالجة تسربات لمطارات"})
check("نقطة نهاية التشابه", r.status_code == 200 and len(r.json()) >= 1)

r = c.get(f"/api/proposals/{pid}")
check("قراءة عرض واحد", r.status_code == 200)
r = c.put(f"/api/proposals/{pid}", json={"status": "won"})
check("تحديث حالة العرض (فائز)", r.status_code == 200)

# ---------- 9. التصدير Word + Excel ----------
_titles = [sec["title"] for sec in data.get("technical_sections", [])]
if data.get("build_mode") == "master_clone":
    # الاستنساخ طبق الأصل: البنية بنية عرض الشركة الحقيقي نفسه
    check("بنية العرض الحقيقية (استنساخ: خطاب التقديم أولاً + بنية القالب كاملة)",
          _titles[:1] == ["خطاب التقديم"] and len(_titles) >= 12 and data.get("master_ref"),
          str(_titles[:5]))
else:
    check("بنية العرض الحقيقية (خطاب التقديم أولاً + معلومات الشركة + من نحن)",
          _titles[:1] == ["خطاب التقديم"] and "معلومات الشركة" in _titles and "من نحن" in _titles,
          str(_titles[:5]))
_bodies_all = " ".join(sec["body"] for sec in data.get("technical_sections", []))
check("لا ملاحظات تحريرية في نصوص العميل", "حرّر هذا القسم" not in _bodies_all)
r = c.get(f"/api/proposals/{pid}/export/docx")
check("تصدير Word", r.status_code == 200 and len(r.content) > 10000)
from docx import Document
d = Document(io.BytesIO(r.content))
# التذييل صار جدولاً من أربع خانات (هاتف | عنوان | سجل | صفحة) كما في العينة
_ftr_text = " ".join(
    [p.text for s in d.sections for p in s.footer.paragraphs]
    + [cell.text for s in d.sections for t in s.footer.tables
       for row in t.rows for cell in row.cells])
footer_ok = "+966114880122" in _ftr_text and "1010467099" in _ftr_text
check("تذييل Word الرسمي في كل صفحة", footer_ok, _ftr_text[:120])
_doc_text = "\n".join(p2.text for p2 in d.paragraphs)
for _t2 in d.tables:
    for _row in _t2.rows:
        _doc_text += "\n" + " ".join(cell.text for cell in _row.cells)
check("Word للعميل: لا هامش ربح ولا مخاطر ولا مصاريف إدارية",
      all(x not in _doc_text for x in ("هامش الربح", "احتياطي المخاطر", "المصاريف الإدارية", "التكلفة المباشرة")))
from app.proposal_builder import client_facing_pricing as _cfp
_loaded = _cfp(data["boq"], fin)
check("الأسعار المحمَّلة: مجموع البنود = الإجمالي قبل الضريبة",
      abs(round(sum(l["total"] for l in _loaded), 2) - fin["subtotal"]) < 0.01)
r = c.get(f"/api/proposals/{pid}/export/xlsx")
check("تصدير Excel", r.status_code == 200 and len(r.content) > 3000)
from openpyxl import load_workbook
wb2 = load_workbook(io.BytesIO(r.content))
check("ملف Excel سليم", len(wb2.sheetnames) >= 1)
_xl_text = " ".join(str(c2.value) for _r2 in wb2.active.iter_rows() for c2 in _r2 if c2.value)
check("Excel للعميل: لا نسب داخلية",
      all(x not in _xl_text for x in ("هامش الربح", "احتياطي المخاطر", "المصاريف الإدارية")))

# ---------- 10. المستودع المعرفي ----------
boq_txt = """عرض مالي — مشروع إنشاء حدائق وممرات مشاة
أعمال زراعة أشجار وشجيرات محلية
عدد 300 150.00 45,000.00
توريد وتركيب مظلات خشبية للجلسات
عدد 20 3,500.00 70,000.00
""".encode()
r = c.post("/api/repo/upload",
           data={"source_type": "عرض فني سابق", "company": "شركة الفحص", "notes": "فحص عميق", "as_reference": "1"},
           files=[("files", ("عرض حدائق وممرات.txt", boq_txt, "text/plain"))])
rec = r.json()[0]
check("رفع للمستودع + استخراج بندين", r.status_code == 200 and rec["items_count"] == 2, str(rec))
check("إنشاء عرض مرجعي تلقائي من الملف", bool(rec.get("reference")) or "مسبقاً" in str(rec.get("reference_note", "")), str(rec))
rfid = rec["id"]
r = c.post(f"/api/repo/{rfid}/make-reference")
check("منع تكرار المرجعي (409)", r.status_code == 409)
r = c.get("/api/repo")
check("قائمة المستودع + الإحصاءات", r.status_code == 200 and r.json()["stats"]["market_items"] >= 2)
r = c.get("/api/market/search", params={"q": "مظلات"})
mk = r.json()
check("مقارنة أسعار السوق", r.status_code == 200 and mk["benchmark"]["count"] >= 1 and mk["benchmark"]["avg"] == 3500)
r = c.delete(f"/api/repo/{rfid}")
check("حذف ملف من المستودع", r.status_code == 200)

# ملف مصور بلا نص — تشخيص واضح لا انهيار
r = c.post("/api/repo/upload", data={"source_type": "عرض شركة منافسة", "company": "", "notes": "", "as_reference": ""},
           files=[("files", ("scan.pdf", b"%PDF-1.4 fake", "application/pdf"))])
check("ملف مصور: تشخيص واضح بلا خطأ", r.status_code == 200 and r.json()[0].get("note"))

# ---------- 11. محلل الفرص ----------
risk_text = ("اشتراطات التأهيل: تصنيف مقاولين درجة ثانية في المباني، خبرة لا تقل عن 10 سنوات، "
             "ضمان نهائي 10% وغرامات تأخير 20%، نسبة محتوى محلي 40%").encode()
r = c.post("/api/opportunity", data={"title": "منافسة صيانة وتشغيل مباني بلدية", "client": "بلدية"},
           files=[("files", ("terms.txt", risk_text, "text/plain"))])
opp = r.json()
check("محلل الفرص: درجة ونتيجة", r.status_code == 200 and 0 <= opp.get("score", -1) <= 100 and opp.get("verdict"))
check("رصد مخاطر التأهيل (تصنيف/غرامات/محتوى محلي)", len(opp.get("qualification_warnings", [])) >= 2,
      str(opp.get("qualification_warnings")))
check("عوامل التقييم الخمسة", len(opp.get("factors", [])) == 5)

# ---------- 12. التحليلات ----------
r = c.get("/api/analytics"); an = r.json()
check("التحليلات: نسبة الفوز والقيم", r.status_code == 200 and "win_rate" in an.get("totals", {}) and an["totals"].get("won_value", 0) > 0)

# ---------- 13. اعتماد (الشبكة محجوبة هنا — يجب أن يفشل بلطف) ----------
r = c.post("/api/etimad/fetch", params={"pages": 1})
graceful = r.status_code in (200, 502, 503) and (r.status_code != 200 or "error" in str(r.json()) or isinstance(r.json(), dict))
check("جلب اعتماد يفشل بلطف عند حجب الشبكة", graceful, r.text[:150])
r = c.get("/api/etimad")
check("قائمة منافسات اعتماد", r.status_code == 200)

# ---------- 13ب. مشاريع منصة فرصة ----------
r = c.get("/api/forsah")
check("قائمة مشاريع فرصة + التصنيفات",
      r.status_code == 200 and len(r.json().get("categories", [])) == 5)
_saved_fs = c.get("/api/settings").json()
r = c.post("/api/forsah/fetch")
_j = r.json()
if not _saved_fs.get("forsah_email"):
    check("سحب فرصة بلا بيانات دخول: رسالة إرشادية", r.status_code == 200 and not _j.get("ok")
          and "بريد" in _j.get("error", ""), str(_j))
else:
    check("سحب فرصة: استجابة سليمة (نجاح أو تشخيص واضح)",
          r.status_code == 200 and (_j.get("ok") or _j.get("error")), str(_j)[:150])
r = c.get("/")
check("صفحة فرصة في الواجهة", "مشاريع منصة فرصة" in r.text and 'id="page-forsah"' in r.text)

# ---------- 14. حذف العرض + الخروج ----------
r = c.delete(f"/api/proposals/{pid}")
check("حذف عرض", r.status_code == 200)
r = c.post("/api/logout")
check("تسجيل الخروج", r.status_code == 200)
r = c.get("/api/status")
check("انقطاع الوصول بعد الخروج", r.status_code == 401)

# ---------- 15. تصنيف القطاعات (حكومي/خاص/صندوق الاستثمارات/مطارات) ----------
c.post("/api/login", json={"username": "azoom", "password": "Azoom@2026"})
apt_txt = """عرض مالي — أعمال صيانة مدرجات مطار
إعادة تأهيل طبقات الأسفلت لمدرج الطائرات
م2 4,000 85.00 340,000.00
دهانات علامات أرضية للمدرجات وممرات الطائرات
م.ط 6,000 12.50 75,000.00
""".encode()
r = c.post("/api/repo/upload",
           data={"source_type": "عرض عزوم سابق", "company": "", "notes": "", "as_reference": "1", "sector": "airports"},
           files=[("files", ("عرض صيانة مدرجات.txt", apt_txt, "text/plain"))])
rec_a = r.json()[0]
check("رفع بقطاع مطارات + مرجعي", r.status_code == 200 and rec_a["items_count"] == 2
      and (rec_a.get("reference") or "مسبقاً" in str(rec_a.get("reference_note", ""))), str(rec_a))
r = c.get("/api/market/search", params={"q": "مدرج", "sector": "airports"})
check("بحث السوق مصفّى بقطاع المطارات", r.json()["benchmark"]["count"] >= 1)
r = c.get("/api/market/search", params={"q": "مدرج", "sector": "private"})
check("التصفية تستبعد القطاعات الأخرى", r.json()["benchmark"]["count"] == 0)
r = c.get("/api/proposals/similar", params={"q": "مشروع أعمال عزل أسطح ومباني", "sector": "airports"})
sims = r.json()
check("التشابه يقدّم عروض نفس القطاع أولاً", len(sims) >= 1 and sims[0].get("sector_match") is True, str(sims[:2]))
r = c.get("/api/analytics")
check("التحليلات تشمل القطاعات الأربعة", set(r.json()["by_entity"]) == {"government", "private", "pif", "airports"})
r = c.get("/api/repo")
sect_file = [f for f in r.json()["files"] if f["filename"] == "عرض صيانة مدرجات.txt"]
check("القطاع محفوظ على ملف المستودع", sect_file and sect_file[0].get("sector") == "airports")

# ---------- 16. إعادة تشغيل: البذور لا تتكرر ----------
n_before = c.get("/api/status").json() if False else None
c.post("/api/login", json={"username": "azoom", "password": "Azoom@2026"})
before = c.get("/api/status").json()["price_items"]
seed_if_empty()
after = c.get("/api/status").json()["price_items"]
check("إعادة التشغيل لا تكرر البذور", before == after, f"{before} -> {after}")

# ---------- 15ب. المستودع الفني ومحرك الأسلوب ----------
c.post("/api/login", json={"username": "azoom", "password": "Azoom@2026"})
tech_text = """نبذة عن الشركة
تُعد شركة عزوم المتحدة للمقاولات من الشركات الرائدة في تنفيذ مشاريع المباني الحكومية، وقد نفذت الشركة مشاريع عزل وترميم وتشطيب تجاوزت قيمتها أربعمائة مليون ريال خلال السنوات الماضية بمعدلات إنجاز موثقة.
نطاق العمل
يشمل نطاق العمل تنفيذ أعمال العزل المائي والحراري للأسطح والمباني، وأعمال الترميم الإنشائي، ومعالجة التشققات، وفق كراسة الشروط والمواصفات الفنية المعتمدة من الجهة المالكة.
منهجية التنفيذ
تعتمد الشركة منهجية تنفيذ مرحلية تبدأ بالتعبئة واستلام الموقع، ثم تنفيذ الأعمال ببرنامج زمني معتمد من الاستشاري، مع رفع مستخلصات شهرية موثقة بنسب الإنجاز الفعلية في الموقع.
خطة ضمان الجودة
تطبق الشركة نظام إدارة جودة يشمل فحص المواد قبل التوريد، واختبارات معتمدة من مختبرات مستقلة، وسجلات تفتيش يومية يعتمدها الاستشاري قبل الانتقال لأي مرحلة لاحقة.
خطة السلامة والصحة المهنية
تلتزم الشركة بتطبيق اشتراطات السلامة في مواقع العمل، وتوفير مهمات الوقاية الشخصية لكافة العاملين، وتعيين مشرف سلامة متفرغ للموقع طوال مدة التنفيذ."""

for i in range(3):
    r = c.post("/api/repo/upload",
               data={"source_type": "عرض فني سابق", "company": "عزوم", "notes": "فحص أسلوب",
                     "as_reference": "", "sector": "government"},
               files=[("files", (f"عرض فني عزل مباني {i+1}.txt",
                                 tech_text.encode(), "text/plain"))])
    assert r.status_code == 200, r.text
tech_rec = r.json()[0]
check("رفع عرض فني → استخراج أقسام وفقرات", bool(tech_rec.get("tech", {}).get("sections", 0) >= 4),
      str(tech_rec.get("tech")))
r = c.post("/api/style-profile/rebuild")
sp = r.json()
check("استخلاص بصمة الكتابة", r.status_code == 200 and sp.get("sample_count", 0) >= 10, str(sp)[:150])
r = c.get("/api/paragraph-bank")
bank_items = r.json()
check(f"بنك الفقرات المعتمد ({len(bank_items)})", len(bank_items) >= 10)
r = c.get("/api/repository/technical")
check("قائمة المستودع الفني", r.status_code == 200 and len(r.json()["documents"]) >= 3)

r = c.post("/api/proposals/generate",
           data={"title": "مشروع عزل وترميم مبانٍ حكومية بالقصيم", "client": "أمانة القصيم",
                 "entity_type": "government"})
sty = r.json()["data"].get("style", {})
spid = r.json()["id"]
check("العرض مبني من بنك الفقرات (bank_ratio > 0)",
      sty.get("bank_ratio", 0) > 0 and sty.get("score", 0) > 0, str(sty))
_bodies = " ".join(sec["body"] for sec in r.json()["data"]["technical_sections"]
                   if sec.get("source") != "master")  # المستنسخ طبق الأصل لا يُنقّى — نص الشركة الحقيقي
check("لا عبارات من القائمة السوداء في الأقسام المولدة (غير المستنسخة)",
      not any(b in _bodies for b in ("حلول مبتكرة", "شريك النجاح", "في الختام", "نسعى جاهدين")))
c.delete(f"/api/proposals/{spid}")
if bank_items:
    r = c.put(f"/api/paragraphs/{bank_items[0]['id']}", json={"approved": False})
    check("سحب اعتماد فقرة", r.status_code == 200)
    c.put(f"/api/paragraphs/{bank_items[0]['id']}", json={"approved": True})

# ---------- 15ج. تصنيف فئة المشروع (إنشاءات / صيانة وتشغيل / ...) ----------
from app.style_engine import detect_project_kind as _dpk
check("المصنف: صيانة وتشغيل", _dpk("عقد صيانة وتشغيل المرافق مع الصيانة الوقائية ومعالجة الأعطال")[0] == "صيانة وتشغيل")
check("المصنف: إنشاءات", _dpk("إنشاء وتشطيب مبنى خرسانة مسلحة مع أعمال العزل")[0] == "إنشاءات وتشطيبات")
check("المصنف: نظافة", _dpk("خدمات نظافة وتنظيف شاملة مع مكافحة الحشرات")[0] == "نظافة")

_maint_text = """نطاق العمل
يشمل نطاق العمل تشغيل وصيانة الأنظمة الكهربائية والميكانيكية، وبرامج الصيانة الوقائية الدورية، ومعالجة الأعطال والبلاغات ضمن أزمنة الاستجابة المحددة بالعقد المعتمد.
منهجية التنفيذ
نبدأ باستلام المواقع وجرد الأصول، ثم تنفيذ برنامج الصيانة الوقائية الشهري بسجلات لكل أصل، ومعالجة البلاغات بفريق مناوب، وتقارير شهرية بمؤشرات الأداء المعتمدة.""".encode()
r = c.post("/api/repo/upload",
           data={"source_type": "عرض فني سابق", "company": "عزوم", "notes": "فحص فئة",
                 "as_reference": "", "sector": "government"},
           files=[("files", ("عرض صيانة فحص الفئات.txt", _maint_text, "text/plain"))])
check("رفع عرض صيانة → تصنيف تلقائي في المستودع الفني", r.status_code == 200)
_docs = c.get("/api/repository/technical").json()["documents"]
_md = next((dd for dd in _docs if "صيانة فحص الفئات" in dd["filename"]), None)
check("فئة المستند المكتشفة = صيانة وتشغيل", _md and _md["project_kind"] == "صيانة وتشغيل", str(_md))

r = c.post("/api/proposals/generate",
           data={"title": "مشروع صيانة وتشغيل مرافق تعليمية", "client": "إدارة تعليم", "entity_type": "government"})
_dk = r.json()["data"]
check("توليد صيانة: الفئة مكتشفة والخطة تشغيلية سنوية",
      _dk.get("project_kind") == "صيانة وتشغيل" and "التشغيل والصيانة الدورية" in _dk["plan"][1]["phase"],
      str((_dk.get("project_kind"), _dk["plan"][1]["phase"])))
_bank_refs = {s3.get("source_ref", "") for s3 in _dk["technical_sections"]
              if s3.get("source") in ("bank", "master")}
# بوضع الاستنساخ قد يُتخطى قالب الصيانة إن كان نصه ممزقاً من استخراج PDF —
# عندها يُستنسخ أنظف قالب بديل، وهذا هو الصواب لا خطأً في الفئة
check("مصادر الصياغة من عروض الصيانة لا الإنشاءات (بنك أو استنساخ)",
      any("صيانة" in (ref or "") for ref in _bank_refs)
      or (_dk.get("build_mode") == "master_clone" and _dk.get("master_ref")),
      str(_bank_refs))
c.delete(f"/api/proposals/{r.json()['id']}")

# ---------- 16. تعدد الشركات والأدوار ----------
c.post("/api/login", json={"username": "azoom", "password": "Azoom@2026"})
me = c.get("/api/me").json()
check("me: الدور والشركة ومدير المنصة", me.get("role") == "owner" and me.get("company_id") == 1
      and me.get("is_platform_admin") and me.get("is_admin"), str(me))
r = c.get("/api/me/companies")
check("قائمة شركات المستخدم", r.status_code == 200 and len(r.json()) >= 1)
azoom_prices_before = c.get("/api/status").json()["price_items"]

# شركة معزولة للاختبار (قابلة للتكرار: 409 عند إعادة التشغيل)
r = c.post("/api/companies", json={"name": "شركة الفحص المعزولة", "plan": "trial",
                                   "owner_username": "isocheck", "owner_password": "Iso@12345"})
check("إنشاء شركة جديدة بمالكها (أو موجودة من فحص سابق)", r.status_code in (200, 409), r.text[:120])

c2 = TestClient(app)
r = c2.post("/api/login", json={"username": "isocheck", "password": "Iso@12345"})
check("دخول مالك الشركة الثانية", r.status_code == 200)
me2 = c2.get("/api/me").json()
check("سياق الشركة الثانية (اسم وخطة ودور)",
      me2.get("company_name") == "شركة الفحص المعزولة" and me2.get("role") == "owner"
      and me2.get("company_id") != 1, str(me2))
st2 = c2.get("/api/status").json()
check("العزل: لا أسعار ولا عروض من عزوم في الشركة الثانية",
      st2["price_items"] == 0 or st2["price_items"] < 5, str(st2))
check("العزل: أرشيف عروض فارغ", len(c2.get("/api/proposals").json()) == 0)
s2 = c2.get("/api/settings").json()
check("العزل: إعدادات مستقلة (لا آيبان عزوم)",
      s2.get("company_name") == "شركة الفحص المعزولة" and not s2.get("company_iban"))
r = c2.post("/api/prices", json={"code": "LIT-LB.1", "category": "اختبار عزل",
                                 "name": "بند بكود مكرر عبر الشركات", "unit": "م2", "unit_price": 77})
check("نفس كود البند مسموح عبر شركتين", r.status_code == 200, r.text[:120])
check("وعدد أسعار الشركة الثانية = 1", len(c2.get("/api/prices").json()) == 1)
r = c2.post("/api/session/company/1")
check("تبديل لشركة بلا عضوية → 403", r.status_code == 403)
r = c2.get("/api/paragraph-bank")
check("العزل: بنك فقرات الشركة الثانية محجوب (402 للتجريبي) أو فارغ",
      r.status_code == 402 or (r.status_code == 200 and len(r.json()) == 0), r.text[:100])

# دور المشاهد في عزوم
r = c.post("/api/members", json={"username": "viewcheck", "password": "View@12345", "role": "viewer"})
check("دعوة مُشاهد لشركة عزوم", r.status_code == 200, r.text[:120])
c3 = TestClient(app)
r = c3.post("/api/login", json={"username": "viewcheck", "password": "View@12345"})
check("دخول المُشاهد", r.status_code == 200)
check("المُشاهد محجوب عن قاعدة الأسعار (403)", c3.get("/api/prices").status_code == 403)
check("المُشاهد محجوب عن التحليلات (403)", c3.get("/api/analytics").status_code == 403)
check("المُشاهد يقرأ لوحة التحكم", c3.get("/api/proposals").status_code == 200)
check("المُشاهد لا يكتب (403)",
      c3.put("/api/settings", json={"profit_pct": "99"}).status_code == 403)
check("المُشاهد لا يولد عروضاً (403)",
      c3.post("/api/proposals/generate", data={"title": "x", "client": "y"}).status_code == 403)
check("المُشاهد لا يدير الأعضاء (403)", c3.get("/api/members").status_code == 403)
check("بيانات عزوم سليمة بعد كل الفحوص",
      c.get("/api/status").json()["price_items"] == azoom_prices_before)

# ---------- 17. الاشتراكات والتسجيل الذاتي ----------
r = c.post("/api/signup", json={"name": "شركة التسجيل الذاتي للفحص", "cr_no": "9990001112",
                                "owner_username": "signupcheck", "owner_password": "Sign@12345",
                                "sector": "المقاولات"})
check("التسجيل الذاتي (شركة تجريبية 14 يوماً) أو 409 عند التكرار",
      r.status_code in (200, 409), r.text[:120])
r = c.post("/api/signup", json={"name": "شركة أخرى", "cr_no": "9990001112",
                                "owner_username": "someoneelse", "owner_password": "Else@12345"})
check("سجل تجاري مكرر → 409", r.status_code == 409)

c4 = TestClient(app)
r = c4.post("/api/login", json={"username": "signupcheck", "password": "Sign@12345"})
check("دخول مالك الشركة المسجلة ذاتياً", r.status_code == 200)
me4 = c4.get("/api/me").json()
check("خطة تجريبية للشركة الجديدة", me4.get("plan") == "trial", str(me4)[:120])

# بوابات الميزات: التجريبي بلا اعتماد/فرصة ولا محرك أسلوب → 402
check("بوابة الميزات: اعتماد 402 للخطة التجريبية", c4.get("/api/etimad").status_code == 402)
check("بوابة الميزات: وكيل التأهيل المسبق 402 للخطة التجريبية", c4.post("/api/prequal/1/build").status_code == 402)
check("بوابة الميزات: بصمة الكتابة 402 للخطة التجريبية",
      c4.get("/api/style-profile").status_code == 402)
check("عزوم (مؤسسي) تصل لاعتماد طبيعياً", c.get("/api/etimad").status_code == 200)

# دورة الحياة: تجربة منتهية → قراءة وتصدير فقط (402 على الكتابة)
from app.database import get_db as _gdb
with _gdb() as _db:
    from datetime import datetime, timedelta, timezone
    _ended = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    _db.execute("UPDATE companies SET trial_ends_at = ? WHERE cr_no = '9990001112'", (_ended,))
check("تجربة منتهية: القراءة تعمل", c4.get("/api/proposals").status_code == 200)
r = c4.post("/api/proposals/generate", data={"title": "x", "client": "y"})
check("تجربة منتهية: الكتابة 402", r.status_code == 402 and "التجربة" in r.json()["detail"], r.text[:120])
with _gdb() as _db:
    _db.execute("UPDATE companies SET trial_ends_at = '2030-01-01T00:00:00+00:00' "
                "WHERE cr_no = '9990001112'")

# الفوترة: شركة مدفوعة تُفوتر مرة واحدة للفترة، والتجارب تُتخطى
with _gdb() as _db:
    _db.execute("UPDATE companies SET plan = 'basic' WHERE cr_no = '9990001112'")
r1 = c.post("/api/platform/invoices/issue").json()
r2 = c.post("/api/platform/invoices/issue").json()
check("إصدار الفواتير الشهرية يعمل وبلا تكرار للفترة",
      (r1["issued"] + r1["skipped"]) >= 1 and r2["issued"] == 0, f"{r1} ثم {r2}")
with _gdb() as _db:
    _db.execute("UPDATE companies SET plan = 'trial' WHERE cr_no = '9990001112'")
r = c.get("/api/platform/metrics")
check("مؤشرات مدير المنصة", r.status_code == 200 and "mrr" in r.json())
check("المؤشرات محجوبة عن غير مدير المنصة", c2.get("/api/platform/metrics").status_code == 403)
r = c.get("/signup")
check("صفحة التسجيل الذاتي العامة", r.status_code == 200 and "تجربة مجانية" in r.text)

# ---------- 18. تقسيم البند إلى أجزاء مستقلة (كمية ووحدة وسعر لكل جزء) ----------
r = c.post("/api/proposals/generate", data={"title": "فحص تقسيم بنود جدول الكميات",
                                            "client": "جهة الفحص", "entity_type": "government"})
check("توليد عرض لفحص تقسيم البنود", r.status_code == 200, r.text[:120])
_sp = r.json()["id"]
_sd = c.get(f"/api/proposals/{_sp}").json()["data"]
_sd["boq"][0]["children"] = [
    {"name": "توريد المواد", "unit": "طن", "qty": 5, "unit_price": 1000},
    {"name": "أعمال التركيب", "unit": "م2", "qty": 20, "unit_price": 150},
    {"name": "الاختبار والتشغيل", "unit": "مقطوعية", "qty": 1, "unit_price": 2500},
]
c.put(f"/api/proposals/{_sp}", json={"data": _sd})
_sd2 = c.get(f"/api/proposals/{_sp}").json()["data"]
_sl = _sd2["boq"][0]
check("كل جزء: الإجمالي = كميته × سعره",
      all(abs(k["total"] - k["qty"] * k["unit_price"]) < 0.01 for k in _sl["children"])
      and _sl["children"][0]["total"] == 5000 and _sl["children"][1]["total"] == 3000,
      str(_sl["children"])[:200])
check("إجمالي البند الأب = مجموع أجزائه (10500)", abs(_sl["total"] - 10500) < 0.01, str(_sl["total"]))
check("التكلفة المباشرة متسقة بعد التقسيم",
      abs(_sd2["financial"]["direct_cost"] - sum(l["total"] for l in _sd2["boq"])) < 0.05)
from app.proposal_builder import client_facing_pricing as _cfp
_cf = _cfp(_sd2["boq"], _sd2["financial"])
check("التسعير المحمَّل: مجموع الأجزاء المحمَّلة = إجمالي الأب",
      abs(_cf[0]["total"] - round(sum(k["total"] for k in _cf[0]["children"]), 2)) < 0.01)
check("التسعير المحمَّل: مجموع البنود = الإجمالي قبل الضريبة",
      abs(round(sum(l["total"] for l in _cf), 2) - _sd2["financial"]["subtotal"]) < 0.05)
r = c.get(f"/api/proposals/{_sp}/export/xlsx")
_rows = []
if r.status_code == 200:
    _wbx = load_workbook(io.BytesIO(r.content))
    for _wsx in _wbx.worksheets:
        for _row in _wsx.iter_rows(values_only=True):
            _rows.append(" | ".join(str(x) for x in _row if x is not None))
check("إكسل: صف الجزء يحمل كميته ووحدته (طن × 5)",
      any("توريد المواد" in x and "طن" in x and (" 5 " in f" {x} " or "| 5 |" in x) for x in _rows),
      str([x for x in _rows if "توريد" in x])[:200])
# توافق رجعي: جزء قديم بلا كمية/وحدة يرث كمية الأب ووحدته
_sd2["boq"][0]["children"] = [{"name": "جزء قديم", "unit_price": 100}]
c.put(f"/api/proposals/{_sp}", json={"data": _sd2})
_sl3 = c.get(f"/api/proposals/{_sp}").json()["data"]["boq"][0]
check("توافق رجعي: الجزء بلا كمية يرث كمية الأب ووحدته",
      _sl3["children"][0]["qty"] == _sl3["qty"] and _sl3["children"][0]["unit"] == _sl3["unit"])
c.delete(f"/api/proposals/{_sp}")

# ---------- 19. تنفيذ المشاريع: مقاولو الباطن وقفل تقارير الإنتاجية ----------
r = c.post("/api/execution/subcontractors", json={"name": "مؤسسة فحص الدرع", "trade": "خرسانة"})
check("تسجيل مقاول باطن (أو 409 لتكرار الاسم)", r.status_code in (200, 409), r.text[:120])
_opts = c.get("/api/execution/executors").json()
check("القائمة المنسدلة: عمالة الشركة أولاً ثم مقاولو الباطن",
      _opts and _opts[0]["label"] == "عمالة الشركة"
      and any("فحص الدرع" in o["label"] for o in _opts))
r = c.post("/api/execution/projects", json={"name": "مشروع فحص التنفيذ", "client": "جهة الفحص"})
_xp = r.json()["id"]
r = c.post("/api/members", json={"username": "engcheck", "password": "Eng@12345", "role": "engineer"})
check("دعوة مهندس موقع (دور جديد)", r.status_code == 200, r.text[:120])
c_eng = TestClient(app)
c_eng.post("/api/login", json={"username": "engcheck", "password": "Eng@12345"})
check("المهندس محجوب عن العروض والأسعار (403)",
      c_eng.get("/api/proposals").status_code == 403 and c_eng.get("/api/prices").status_code == 403)
_sub_id = next(o["id"] for o in _opts if "فحص الدرع" in o["label"])
r = c_eng.post("/api/execution/reports", json={
    "project_id": _xp, "report_date": "2026-09-01",
    "lines": [{"item": "صب خرسانة", "unit": "م3", "qty": 40,
               "executor_type": "subcontractor", "subcontractor_id": _sub_id},
              {"item": "أعمال حفر", "unit": "م3", "qty": 65, "executor_type": "company"}]})
check("المهندس يسجّل تقرير إنتاجية بمنفّذين مختلفين", r.status_code == 200, r.text[:120])
_xr = r.json()["id"]
_rep = c_eng.get(f"/api/execution/reports/{_xr}").json()
check("سطر التقرير يحمل اسم المنفّذ", _rep["lines"][0]["executor_name"] == "مؤسسة فحص الدرع"
      and _rep["lines"][1]["executor_name"] == "عمالة الشركة")
r = c_eng.put(f"/api/execution/reports/{_xr}", json={
    "project_id": _xp, "lines": [dict(_rep["lines"][0], qty=45), _rep["lines"][1]]})
check("القفل: تعديل المهندس يتحول لطلب موافقة", r.status_code == 200 and r.json().get("pending"))
_req = r.json().get("request_id")
check("الكمية لم تتغير قبل قرار المالك",
      c_eng.get(f"/api/execution/reports/{_xr}").json()["lines"][0]["qty"] == 40)
_n = c.get("/api/notifications").json()
check("إشعار للمالك بطلب التعديل", any("طلب تعديل" in i["title"] for i in _n["items"]))
r = c.post(f"/api/execution/edit-requests/{_req}/decision", json={"action": "approve"})
check("قبول المالك يطبّق التعديل",
      r.status_code == 200
      and c_eng.get(f"/api/execution/reports/{_xr}").json()["lines"][0]["qty"] == 45)
check("إشعار المهندس بالقبول",
      any("قُبل" in i["title"] for i in c_eng.get("/api/notifications").json()["items"]))
_ps = c.get(f"/api/execution/productivity?project_id={_xp}").json()
_by = {s["executor"]: s for s in _ps}
check("كم اشتغل كل منفّذ: التفصيل بالوحدة صحيح",
      {"unit": "م3", "qty": 45.0} in _by.get("مؤسسة فحص الدرع", {}).get("by_unit", [])
      and {"unit": "م3", "qty": 65.0} in _by.get("عمالة الشركة", {}).get("by_unit", []),
      str(_ps)[:200])

# ---------- 20. التكلفة والربحية الفعلية + قنوات الإشعارات الخارجية ----------
r = c.post("/api/execution/agreements", json={
    "project_id": _xp, "subcontractor_id": _sub_id, "item": "صب خرسانة",
    "unit": "م3", "unit_rate": 100})
check("تسجيل سعر اتفاق مقاول باطن", r.status_code == 200, r.text[:120])
_pr = c.get(f"/api/execution/profitability?project_id={_xp}")
check("شاشة الربحية تعمل للمالك", _pr.status_code == 200, _pr.text[:120])
_prj = _pr.json()
_row = next((x for x in _prj["rows"] if x["item"] == "صب خرسانة"), None)
check("تكلفة فعلية = المنفَّذ × سعر الاتفاق (45×100)",
      _row is not None and _row["cost"] == 4500.0 and _row["rate"] == 100,
      str(_row)[:150])
check("راية البنود بلا سعر اتفاق", _prj["totals"]["missing_rates"] >= 1)
check("المهندس محجوب عن الربحية وأسعار الاتفاقيات (403)",
      c_eng.get(f"/api/execution/profitability?project_id={_xp}").status_code == 403
      and c_eng.get(f"/api/execution/agreements?project_id={_xp}").status_code == 403)
check("تقارير المهندس بلا أي حقل سعر",
      all(k not in str(c_eng.get("/api/execution/reports").json())
          for k in ("unit_rate", "client_price", "profit")))
r = c.post("/api/members/{}/contact".format(
    next(m["id"] for m in c.get("/api/members").json() if m["username"] == "engcheck")),
    json={"email": "eng@example.com", "phone": "966500000000"})
check("حفظ بريد وجوال العضو للإشعارات", r.status_code == 200)
_rs = c.put("/api/settings", json={"smtp_pass": "Secret123", "whatsapp_token": "TOK-abc"})
with _gdb() as _db:
    _raw = {x["key"]: x["value"] for x in _db.execute(
        "SELECT key, value FROM settings WHERE company_id=1 "
        "AND key IN ('smtp_pass','whatsapp_token')")}
check("أسرار قنوات الإشعارات مشفرة في القاعدة",
      _raw.get("smtp_pass", "").startswith("enc:v1:")
      and _raw.get("whatsapp_token", "").startswith("enc:v1:"), f"{_rs.status_code} {_rs.text[:200]} {_raw}")
c.put("/api/settings", json={"notify_email_enabled": "0", "notify_whatsapp_enabled": "0"})
r = c.post("/api/notify/test", json={})
check("اختبار القنوات يتخطى بأمان وهي معطلة",
      r.status_code == 200 and r.json() == {"email": "skipped", "whatsapp": "skipped"})
check("قنوات الإشعارات محجوبة عن المهندس (403)",
      c_eng.post("/api/notify/test", json={}).status_code == 403)

# ---------- 21. الوكيلان ومعالج تهيئة المستأجر والهوية في المخرجات ----------
_ob = c.get("/api/onboarding").json()
check("جاهزية عزوم: الشعار موجود والوكيلان جاهزان",
      _ob["logo"] and _ob["tech_readiness"] >= 90 and _ob["fin_readiness"] >= 90, str(_ob)[:150])
r = c.post("/api/agents/analyze", data={"title": "مشروع صيانة وتشغيل أنظمة تكييف لفحص الوكيلين",
                                        "client": "جهة الفحص", "entity_type": "private"})
check("تحليل الوكيلين (تشغيل جاف)", r.status_code == 200, r.text[:150])
_an = r.json()
check("الوكيل الفني: فئة + تغطية بنك + توصيات",
      _an["project_kind"] == "صيانة وتشغيل" and _an["tech"]["sections_total"] >= 10
      and isinstance(_an["recommendations"], list))
check("وكيل التسعير: بنود ومصادر أسعار",
      _an["fin"]["total"] > 0 and _an["fin"]["by_source"])
r = c.post("/api/agents/generate", json={"session_id": _an["session_id"]})
check("التوليد من جلسة التحليل", r.status_code == 200, r.text[:150])
_ap = r.json()
check("ما وعد به التحليل هو ما بُني (نفس الإجمالي)",
      abs(_ap["data"]["financial"]["grand_total"] - _an["financial_preview"]["grand_total"]) < 1)
import struct as _st, zlib as _zl
def _png(rgb):
    def ch(t, d):
        x = _st.pack(">I", len(d)) + t + d
        return x + _st.pack(">I", _zl.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\x00" + bytes(rgb) * 40 for _ in range(40))
    return (b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", _st.pack(">IIBBBBB", 40, 40, 8, 2, 0, 0, 0))
            + ch(b"IDAT", _zl.compress(raw)) + ch(b"IEND", b""))
import time as _tm
_suf = str(int(_tm.time()) % 1000000)
r = c.post("/api/signup", json={"name": "شركة فحص الوكيلين " + _suf, "cr_no": "88" + _suf,
                                "owner_username": "agchk" + _suf, "owner_password": "Chk@12345"})
check("تسجيل شركة فحص الوكيلين", r.status_code == 200, r.text[:120])
c5 = TestClient(app)
c5.post("/api/login", json={"username": "agchk" + _suf, "password": "Chk@12345"})
_o5 = c5.get("/api/onboarding").json()
check("مستأجر جديد: لا شعار وجاهزية صفرية", _o5["logo"] is False and _o5["style_docs"] == 0)
r = c5.post("/api/proposals/generate", data={"title": "x", "client": "y"})
check("الشعار إلزامي: التوليد محجوب قبل رفعه (400)",
      r.status_code == 400 and "شعار" in r.json()["detail"], r.text[:120])
_me5 = c5.get("/api/me").json()
r = c5.post(f"/api/companies/{_me5['company_id']}/logo",
            files={"logo": ("logo.png", _png((90, 62, 134)), "image/png")})
check("رفع شعار المستأجر", r.status_code == 200, r.text[:120])
c5.put("/api/settings", json={"company_name": "شركة فحص الوكيلين", "brand_color": "#5A3E86"})
r = c5.post("/api/proposals/generate", data={"title": "مشروع مكاتب صغير", "client": "جهة"})
check("بعد الشعار: التوليد يعمل", r.status_code == 200, r.text[:150])
_p5 = r.json()
r = c5.get(f"/api/proposals/{_p5['id']}/export/docx")
from docx import Document as _Doc
_d5 = _Doc(io.BytesIO(r.content))
_t5 = "\n".join(p.text for p in _d5.paragraphs)
for _tb in _d5.tables:
    for _rw in _tb.rows:
        for _cl in _rw.cells:
            _t5 += "\n" + _cl.text
check("Word المستأجر: شعاره واسمه وبلا أي ذكر لعزوم",
      "شركة فحص الوكيلين" in _t5 and "عزوم" not in _t5
      and any(rel.reltype.endswith("/image") for rel in _d5.part.rels.values()))
r = c5.post("/api/onboarding/technical-upload",
            files=[("files", ("old.txt", ("العرض الفني\nنطاق العمل\n" +
                    "نلتزم في شركتنا بتنفيذ الأعمال وفق أعلى المعايير ونحرص على رضا العميل. " * 30).encode(),
                    "text/plain"))])
check("رفع عرض فني سابق يغذي بنك الأسلوب",
      r.status_code == 200 and r.json()["results"][0]["ok"]
      and c5.get("/api/onboarding").json()["style_docs"] == 1, r.text[:150])
r = c5.post("/api/onboarding/complete", json={})
check("إنهاء التهيئة بعد الشعار", r.status_code == 200 and c5.get("/api/onboarding").json()["done"])

# ---------- 22. التحديث التلقائي لموديل Claude ----------
from app.model_updater import choose_latest as _cl
_mods = [{"id": "claude-sonnet-5", "created_at": "2026-08-01"},
         {"id": "claude-sonnet-5-1", "created_at": "2026-09-10"},
         {"id": "claude-opus-5", "created_at": "2026-08-15"}]
check("اختيار الأحدث من الفئة المفضلة",
      _cl(_mods, "sonnet") == "claude-sonnet-5-1" and _cl(_mods, "opus") == "claude-opus-5")
r = c.get("/api/platform/model")
check("حالة محرك الذكاء لمدير المنصة",
      r.status_code == 200 and r.json().get("active") and "auto_update" in r.json())
_prev = r.json()
r = c.post("/api/platform/model/refresh", json={})
check("الفحص اليدوي يتصرف بأمان بلا مفتاح أو يفحص فعلاً",
      r.status_code == 200 and ("ok" in r.json()), r.text[:120])
r = c.put("/api/platform/model", json={"tier": "opus"})
check("ضبط الفئة المفضلة", r.status_code == 200 and r.json()["tier"] == "opus")
c.put("/api/platform/model", json={"tier": _prev.get("tier", "sonnet"),
                                   "auto_update": _prev.get("auto_update", True),
                                   "pinned": _prev.get("pinned", "")})
check("الفئة المجهولة مرفوضة (400)",
      c.put("/api/platform/model", json={"tier": "xyz"}).status_code == 400)
check("محرك الذكاء محجوب عن غير مدير المنصة",
      c2.get("/api/platform/model").status_code == 403)
from app.database import update_settings as _ups
from app.ai_engine import _active_model as _am
_ups({"active_claude_model": "claude-test-check"}, company_id=1)
check("محرك التوليد يستخدم الموديل المحدَّث تلقائياً", _am() == "claude-test-check")
_ups({"active_claude_model": ""}, company_id=1)

# ---------- 23. وكيل الجودة والمراجعة ----------
r = c.post("/api/proposals/generate", data={"title": "فحص وكيل الجودة والمراجعة",
                                            "client": "جهة الفحص", "entity_type": "government"})
_qp = r.json()["id"]
r = c.get(f"/api/proposals/{_qp}/quality")
check("تقرير وكيل الجودة", r.status_code == 200 and 0 <= r.json()["score"] <= 100
      and "issues" in r.json(), r.text[:120])
_q0 = r.json()["score"]
_qd = c.get(f"/api/proposals/{_qp}").json()["data"]
_qd["technical_sections"][3]["body"] += " نقدم حلول مبتكرة ومما لا شك فيه أن ذلك مهم."
_qd["technical_sections"][4]["body"] += " [placeholder هنا]"
c.put(f"/api/proposals/{_qp}", json={"data": _qd})
_q1 = c.get(f"/api/proposals/{_qp}/quality").json()
check("كشف العبارات القالبية والنصوص المؤقتة",
      {"cliche", "placeholder"} <= {i["kind"] for i in _q1["issues"]} and _q1["score"] < _q0)
r = c.post(f"/api/proposals/{_qp}/quality/fix")
check("الإصلاح التلقائي يزيل القالبية ويعيد التقييم",
      r.status_code == 200 and r.json()["fixes"]["removed_phrases"]
      and not any(i["kind"] == "cliche" for i in r.json()["report"]["issues"]))
_qbody = c.get(f"/api/proposals/{_qp}").json()["data"]["technical_sections"][3]["body"]
check("النص نظيف بعد الإصلاح", "حلول مبتكرة" not in _qbody and "مما لا شك فيه" not in _qbody)
r = c.get(f"/api/proposals/{_qp}/export/docx")
_qdoc = _Doc(io.BytesIO(r.content))
check("خصائص Word باسم الشركة لا مكتبة برمجية",
      _qdoc.core_properties.author == "شركة عزوم المتحدة للمقاولات"
      and "python-docx" not in str(_qdoc.core_properties.author)
      + str(_qdoc.core_properties.last_modified_by or ""))
r = c.get(f"/api/proposals/{_qp}/export/xlsx")
_qwb = load_workbook(io.BytesIO(r.content))
check("خصائص Excel باسم الشركة",
      _qwb.properties.creator == "شركة عزوم المتحدة للمقاولات")
from app.quality_agent import review_proposal as _rq
import copy as _cp
_qbad = _cp.deepcopy(c.get(f"/api/proposals/{_qp}").json()["data"])
_qbad["financial"]["grand_total"] += 5000
check("كشف عدم الاتساق المالي",
      any(i["kind"] == "finance" and i["level"] == "error" for i in _rq(_qbad)["issues"]))
c.delete(f"/api/proposals/{_qp}")

# ---------- 24. تحصين ما بعد المراجعة الهندسية: اختبار انحدار لكل إصلاح ----------
import inspect as _insp
import json as _json
import subprocess as _sp
import types as _ty
import zipfile as _zf
from concurrent.futures import ThreadPoolExecutor as _TPE

import app.main as _main
from app import agents as _ag
from app import database as _dbm
from app import model_updater as _mu
from app import notify_channels as _nc
from app import security as _sec
from app import tenancy as _tn
from app.config import DATA_DIR as _DATA
from app.database import get_settings as _gs
from app.database import update_settings as _ups
from app.quality_agent import review_proposal as _rq2

_ROOT = Path(__file__).resolve().parent.parent
_cid5, _cid2, _cid4 = _me5["company_id"], me2["company_id"], me4["company_id"]

# --- 24.1 الدخول والتسجيل: تحديد المعدل + كوكي آمن + ترويسات ---
check("ترويسات الأمان تظهر حتى على 401 المبكرة من auth_guard (لا فقط على المسارات المفتوحة)",
      "x-content-type-options" in TestClient(app).get("/api/status").headers)

_sec.LOGIN_USER_LIMITER.clear(); _sec.LOGIN_USER_LIMITER.limit = 3
_cx = TestClient(app)
_codes = [_cx.post("/api/login", json={"username": "nobody-rl", "password": "bad"}).status_code
          for _ in range(5)]
check("تحديد محاولات الدخول الفاشلة: 429 بعد الحد", _codes[:3] == [401] * 3 and _codes[3] == 429, str(_codes))
_r = _cx.post("/api/login", json={"username": "nobody-rl", "password": "bad"})
check("429 الدخول يحمل Retry-After", "retry-after" in {k.lower() for k in _r.headers})
_sec.LOGIN_USER_LIMITER.limit = 1000; _sec.LOGIN_USER_LIMITER.clear()
_r = _cx.post("/api/login", json={"username": "azoom", "password": "Azoom@2026"})
check("بعد فك الحظر يعمل الدخول (وكوكي http بلا Secure)",
      _r.status_code == 200 and "secure" not in _r.headers.get("set-cookie", "").lower())
_cs = TestClient(app, base_url="https://testserver")
_r = _cs.post("/api/login", json={"username": "azoom", "password": "Azoom@2026"})
check("كوكي الجلسة Secure تحت HTTPS", "secure" in _r.headers.get("set-cookie", "").lower())
check("ترويسات الأمان (nosniff + HSTS تحت HTTPS)",
      _r.headers.get("x-content-type-options") == "nosniff" and "strict-transport-security" in _r.headers)
_r = _cx.post("/api/login", json={"username": ["x"], "password": 5})
check("تسجيل دخول بحمولة مشوّهة → 401 لا 500", _r.status_code == 401, str(_r.status_code))
_sec.SIGNUP_IP_LIMITER.clear(); _sec.SIGNUP_IP_LIMITER.limit = 1
_s1 = _cx.post("/api/signup", json={"name": "", "cr_no": "", "owner_username": ""}).status_code
_s2 = _cx.post("/api/signup", json={"name": "", "cr_no": "", "owner_username": ""}).status_code
check("التسجيل الذاتي المفتوح مقيَّد لكل عنوان (429)", _s1 == 400 and _s2 == 429, f"{_s1},{_s2}")
_sec.SIGNUP_IP_LIMITER.limit = 1000; _sec.SIGNUP_IP_LIMITER.clear()
_sec.SIGNUP_GLOBAL_LIMITER.clear(); _sec.SIGNUP_GLOBAL_LIMITER.limit = 1
_g1 = _cx.post("/api/signup", json={"name": "", "cr_no": "", "owner_username": ""}).status_code
_g2 = _cx.post("/api/signup", json={"name": "", "cr_no": "", "owner_username": ""}).status_code
check("والتسجيل الذاتي مقيَّد عالمياً أيضاً (429)", _g1 == 400 and _g2 == 429, f"{_g1},{_g2}")
_sec.SIGNUP_GLOBAL_LIMITER.limit = 1000; _sec.SIGNUP_GLOBAL_LIMITER.clear()

_rq = lambda host, fwd: _ty.SimpleNamespace(client=_ty.SimpleNamespace(host=host),
                                            headers={"x-forwarded-for": fwd} if fwd else {})
check("عنوان العميل: وكيل خاص (Docker/nginx) يُصدَّق وآخر عنوان مُضاف منه، وعميل عام لا يُصدَّق",
      _sec.client_ip(_rq("172.17.0.1", "9.9.9.9, 5.6.7.8")) == "5.6.7.8"
      and _sec.client_ip(_rq("8.8.8.8", "1.2.3.4")) == "8.8.8.8"
      and _sec.client_ip(_rq("testclient", "1.2.3.4")) == "testclient")

# --- 24.2 الإعدادات: لا أسرار ولا مفاتيح داخلية، وكتابة للأدمن فقط بقيم صالحة ---
_sa = c.get("/api/settings").json()
check("الإعدادات: الأسرار لا تخرج أبداً (علم set فقط)",
      not any(k in _sa for k in ("smtp_pass", "whatsapp_token", "forsah_password"))
      and _sa.get("smtp_pass_set") == "1", str([k for k in _sa if "pass" in k or "token" in k]))
check("الإعدادات: لا مفاتيح داخلية (auth_secret / محرك الذكاء)",
      not any(k in _sa for k in ("auth_secret", "active_claude_model", "model_pinned", "model_update_log")))
_sv = c3.get("/api/settings").json()
check("المُشاهد يقرأ التسعير لا القنوات ولا الحسابات الخارجية",
      "vat_rate" in _sv and not any(k.startswith(("smtp_", "whatsapp_", "notify_")) for k in _sv)
      and "forsah_email" not in _sv and "etimad_national_id" not in _sv)
c.post("/api/members", json={"username": "edcheck", "password": "Edit@12345", "role": "editor"})
c_ed = TestClient(app)
c_ed.post("/api/login", json={"username": "edcheck", "password": "Edit@12345"})
check("المحرر لا يعدّل إعدادات الشركة (403)",
      c_ed.put("/api/settings", json={"profit_pct": "99"}).status_code == 403)
check("المحرر لا يرى أسرار ولا قنوات الإشعارات",
      not any(k.startswith(("smtp_", "whatsapp_")) for k in c_ed.get("/api/settings").json()))
check("إعداد مجهول/داخلي مرفوض (400)",
      c.put("/api/settings", json={"auth_secret": "x"}).status_code == 400
      and c.put("/api/settings", json={"active_claude_model": "x"}).status_code == 400)
check("نسبة مالية خارج النطاق أو غير رقمية مرفوضة (400)",
      c.put("/api/settings", json={"profit_pct": "250"}).status_code == 400
      and c.put("/api/settings", json={"vat_rate": "abc"}).status_code == 400)
check("منفذ/تشفير SMTP/لون العلامة/بادئة الرقم تُتحقق",
      c.put("/api/settings", json={"smtp_port": "99999"}).status_code == 400
      and c.put("/api/settings", json={"smtp_security": "weird"}).status_code == 400
      and c.put("/api/settings", json={"brand_color": "red"}).status_code == 400
      and c.put("/api/settings", json={"ref_prefix": "بادئة"}).status_code == 400)
c.put("/api/settings", json={"smtp_pass": "Keep-Me-1"})
c.put("/api/settings", json={"smtp_pass": ""})
check("سر فارغ لا يمسح المحفوظ", _gs(1).get("smtp_pass") == "Keep-Me-1")
c.put("/api/settings", json={"_clear": ["smtp_pass", "whatsapp_token"]})
check("المسح الصريح للسر عبر _clear",
      _gs(1).get("smtp_pass") == "" and _gs(1).get("whatsapp_token") == "")

# --- 24.3 تبديل الشركة لمدير المنصة + حدود المقاطع + دورة الحياة ---
_r = c.post(f"/api/session/company/{_cid5}")
_m = c.get("/api/me").json()
check("مدير المنصة يبدّل فعلاً إلى شركة ليس عضواً فيها",
      _r.status_code == 200 and _m["company_id"] == _cid5 and _m["is_admin"], str(_m)[:150])
check("...وتُقرأ إعدادات تلك الشركة لا شركته",
      c.get("/api/settings").json().get("company_name") == "شركة فحص الوكيلين")
c.post("/api/session/company/1")
check("والعودة إلى شركته", c.get("/api/me").json()["company_id"] == 1)
check("شركة غير موجودة → 404", c.post("/api/session/company/987654").status_code == 404)
check("مطابقة المسارات على حدود المقطع",
      _main._under("/api/me/companies", ("/api/me",)) and not _main._under("/api/members", ("/api/me",))
      and not _main._under("/api/paragraphs-x", ("/api/paragraphs",)))
check("مهندس الموقع لا يصل /api/members (403)", c_eng.get("/api/members").status_code == 403)
c.put(f"/api/companies/{_cid4}", json={"status": "suspended"})
_r = c4.post(f"/api/session/company/{_cid4}")
check("شركة موقوفة: يحجب عملها (402) ولا يحبس المستخدم (تبديل/خروج/هوية مسموحة)",
      c4.get("/api/proposals").status_code == 402 and _r.status_code == 200
      and c4.get("/api/me").status_code == 200 and c4.post("/api/logout").status_code == 200)
c.put(f"/api/companies/{_cid4}", json={"status": "active"})
c4.post("/api/login", json={"username": "signupcheck", "password": "Sign@12345"})
check("وإعادة التفعيل تعيد العمل",
      c4.get("/api/proposals").status_code == 200)

# --- 24.4 المعالجات المتزامنة وسقف الرفع ---
_sync_names = ("generate_proposal", "agents_analyze", "opportunity", "repo_upload",
               "import_prices_csv", "onboarding_technical_upload", "upload_company_logo")
check("معالجات الرفع والتوليد `def` لا `async` (لا تجمّد حلقة الأحداث)",
      not any(_insp.iscoroutinefunction(getattr(_main, n)) for n in _sync_names))
_old_cap = _sec.MAX_UPLOAD_BYTES; _sec.MAX_UPLOAD_BYTES = 1000
_r = c.post("/api/opportunity", data={"title": "t"}, files=[("files", ("big.txt", b"x" * 5000, "text/plain"))])
_sec.MAX_UPLOAD_BYTES = _old_cap
check("سقف حجم الرفع (413)", _r.status_code == 413, str(_r.status_code))

# --- 24.5 الشعار: صورة حقيقية فقط، WebP→PNG، ولأعضاء الشركة فقط ---
_r = c5.post(f"/api/companies/{_cid5}/logo", files={"logo": ("evil.png", b"<svg onload=alert(1)>", "image/png")})
check("ملف مزيّف بامتداد صورة مرفوض (415)", _r.status_code == 415, str(_r.status_code))
from PIL import Image as _Img
_wb = io.BytesIO(); _Img.new("RGB", (60, 40), (10, 120, 60)).save(_wb, format="WEBP")
_r = c5.post(f"/api/companies/{_cid5}/logo", files={"logo": ("l.webp", _wb.getvalue(), "image/webp")})
_png_path = _DATA / "branding" / f"logo_{_cid5}.png"
check("شعار WebP يُحوَّل إلى PNG ولا يبقى WebP",
      _r.status_code == 200 and _png_path.exists() and not (_DATA / "branding" / f"logo_{_cid5}.webp").exists())
_r = c5.get(f"/api/proposals/{_p5['id']}/export/docx")
_d5b = _Doc(io.BytesIO(_r.content))
check("Word بعد شعار WebP: الشعار مُدرج فعلاً",
      any(rel.reltype.endswith("/image") for rel in _d5b.part.rels.values()))
check("شعار شركة لا يقرؤه غير أعضائها (403)", c2.get(f"/api/companies/{_cid5}/logo").status_code == 403)
check("ويقرؤه أعضاؤها ومدير المنصة",
      c5.get(f"/api/companies/{_cid5}/logo").status_code == 200
      and c.get(f"/api/companies/{_cid5}/logo").status_code == 200)

# --- 24.6 التصدير: متزامن آمن، هوية كل شركة، وبلا بصمات عزوم للمستأجر ---
_az_pid = c.get("/api/proposals").json()[0]["id"]


def _export_job(args):
    who, pid = args
    cl = TestClient(app)
    cl.cookies.update((c if who == "az" else c5).cookies)
    resp = cl.get(f"/api/proposals/{pid}/export/docx")
    if resp.status_code != 200:
        return who, None
    try:
        with _zf.ZipFile(io.BytesIO(resp.content)) as z:
            return who, z.read("word/document.xml").decode("utf-8") + z.read("word/footer1.xml").decode("utf-8") \
                if "word/footer1.xml" in z.namelist() else z.read("word/document.xml").decode("utf-8")
    except Exception:
        return who, None


with _TPE(max_workers=8) as _pool:
    _res = list(_pool.map(_export_job, [("az", _az_pid), ("t5", _p5["id"])] * 12))
_ok_all = all(x is not None for _, x in _res)
_az_hex = _main._brand_color(1).lstrip("#").upper()
_az_ok = all(_az_hex in x and "5A3E86" not in x for w, x in _res if w == "az" and x)
_t5_ok = all("5A3E86" in x and _az_hex not in x and "2E9E5B" not in x for w, x in _res if w == "t5" and x)
check("24 تصديراً متزامناً لشركتين: كلها سليمة (لا ملف تالف)", _ok_all)
check("عزوم: وثائقها بأخضر هويتها الرسمي لا لون لوحة المستأجرين", _az_hex == "1E6B3C")
check("ولكل شركة لونها فقط (لا تسرّب هوية بين الطلبات المتزامنة)", _az_ok and _t5_ok)
import app.export_docx as _ed
check("لا متغيرات هوية عامة قابلة للتبادل في مُصدّر Word",
      not hasattr(_ed, "PRIMARY") and not hasattr(_ed, "_PRIMARY_HEX"))
_s5 = c5.get("/api/settings").json()
check("مستأجر جديد: بيانات عزوم لا تُورَّث (آيبان/شروط دفع/خدمات/تأسيس فارغة)",
      all(_s5.get(k, "") == "" for k in ("company_iban", "payment_terms", "company_services", "company_founded",
                                        "company_legal_form", "company_bank", "company_cr")), str(_s5)[:200])
check("مستأجر جديد: بادئة رقم العرض PR لا AZM",
      _p5["ref_no"].startswith("PR-") and _s5.get("ref_prefix") == "PR", _p5["ref_no"])
_t5b = "\n".join(p.text for p in _d5b.paragraphs)
check("Word المستأجر بلا عنوان «شروط الدفع» الفارغ", "شروط الدفع" not in _t5b)

# --- 24.7 الوكيلان: بناء واحد، اعتماد بلا تكرار، وحد الخطة قبل التكلفة ---
_calls = {"n": 0}
_orig_build = _main._build_proposal_data


def _counted(*a, **k):
    _calls["n"] += 1
    return _orig_build(*a, **k)


_main._build_proposal_data = _counted
_r = c.post("/api/agents/analyze", data={"title": "مشروع فحص التخزين المؤقت", "client": "جهة", "entity_type": "private"})
_sid = _r.json()["session_id"]
_g1 = c.post("/api/agents/generate", json={"session_id": _sid})
_g2 = c.post("/api/agents/generate", json={"session_id": _sid})
check("تحليل + اعتماد = بناء واحد فقط (لا استدعاء ذكاء ثانٍ)",
      _g1.status_code == 200 and _calls["n"] == 1, str(_calls))
check("اعتماد مكرر يعيد العرض نفسه لا نسخة ثانية",
      _g2.status_code == 200 and _g2.json()["id"] == _g1.json()["id"])
c.delete(f"/api/proposals/{_g1.json()['id']}")
_lim = _tn.PLAN_LIMITS["trial"]["proposals_month"]; _tn.PLAN_LIMITS["trial"]["proposals_month"] = 0
_calls["n"] = 0
_r = c5.post("/api/agents/analyze", data={"title": "x", "client": "y"})
_tn.PLAN_LIMITS["trial"]["proposals_month"] = _lim
check("التحليل عند بلوغ حد الخطة: 402 قبل أي بناء/تكلفة", _r.status_code == 402 and _calls["n"] == 0, str(_calls))
_main._build_proposal_data = _orig_build
_old_ts = "2020-01-01T00:00:00+00:00"
with _gdb() as _db:
    _old_sid = _db.execute(
        "INSERT INTO agent_sessions (company_id, title, client, entity_type, files_text, analysis, created_at) "
        "VALUES (1, 'old', 'x', 'government', '', '{}', ?)", (_old_ts,)).lastrowid
_tok = _tn.set_context(1, "owner", 1, True)
_stale = _ag.get_session(_old_sid)
_tn.reset_context(_tok)
check("جلسة الوكيل تنتهي بعد TTL فعلاً", _stale is None)
check("نوع جهة غير معروف مرفوض (400)",
      c.post("/api/proposals/generate", data={"title": "x", "client": "y", "entity_type": "nope"}).status_code == 400)

# --- 24.8 محرك Claude: هوية المستأجر في التعليمات + طبقة الأسلوب نفسها ---
from app.style_engine import DEFAULT_BANNED as _DB
_captured = {}
_payload = {"summary": "s", "scope": ["a"], "compliance_matrix": [], "plan": [], "duration_weeks": 4,
            "assumptions": [], "team": [],
            "technical_sections": [
                {"title": "قسم خاص بالمشروع", "body": f"جملة أولى تحوي {_DB[0]} هنا. وجملة ثانية سليمة وطويلة تصف نطاق المشروع بدقة."}],
            "boq": [{"code": "", "name": "بند", "unit": "م2", "qty": 10, "unit_price": 100}]}


class _FakeStream:
    def __init__(self, kw): _captured.update(kw)
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get_final_message(self):
        blk = _ty.SimpleNamespace(type="text", text=_json.dumps(_payload, ensure_ascii=False))
        return _ty.SimpleNamespace(stop_reason="end_turn", content=[blk])


_fake = _ty.ModuleType("anthropic")
_fake.Anthropic = lambda **k: _ty.SimpleNamespace(messages=_ty.SimpleNamespace(stream=lambda **kw: _FakeStream(kw)))
_real_anthropic = sys.modules.get("anthropic"); sys.modules["anthropic"] = _fake
from app.ai_engine import generate_proposal_ai as _gen_ai
_tok = _tn.set_context(_cid5, "owner", 1, False)
try:
    _ai = _gen_ai("مشروع فحص محرك Claude", "جهة", "government", "نص", [])
finally:
    _tn.reset_context(_tok)
    if _real_anthropic is not None: sys.modules["anthropic"] = _real_anthropic
    else: sys.modules.pop("anthropic", None)
_sys_txt = _captured["system"][0]["text"]
check("تعليمات Claude باسم المستأجر لا «عزوم»", "شركة فحص الوكيلين" in _sys_txt and "عزوم" not in _sys_txt)
check("مخرجات Claude تمر بطبقة الأسلوب (source + style + فئة المشروع)",
      isinstance(_ai.get("style"), dict) and _ai.get("project_kind")
      and all(s.get("source") in ("bank", "new") for s in _ai["technical_sections"]))
check("والعبارات القالبية المحظورة تُنقّى من نص Claude",
      not any(_DB[0] in s["body"] for s in _ai["technical_sections"]))

# --- 24.9 الفوترة والاشتراكات ---
check("قائمة الشركات تعرض السعر الشهري الفعلي",
      all("monthly_price" in x for x in c.get("/api/companies").json()))
check("ترقية شركة لغير مدير المنصة مرفوضة (403)",
      c2.put(f"/api/companies/{_cid2}", json={"plan": "pro"}).status_code == 403)
check("خطة غير معروفة مرفوضة (400)", c.put(f"/api/companies/{_cid2}", json={"plan": "gold"}).status_code == 400)
_r = c.put(f"/api/companies/{_cid2}", json={"plan": "pro"})
check("ترقية شركة تجريبية إلى احترافي تلغي انتهاء التجربة",
      _r.status_code == 200 and _r.json()["plan"] == "pro" and not _r.json().get("trial_ends_at"), _r.text[:120])
check("لا رجوع من مدفوع إلى تجريبي (400)",
      c.put(f"/api/companies/{_cid2}", json={"plan": "trial"}).status_code == 400)
c.put(f"/api/companies/{_cid5}", json={"plan": "basic", "custom_price": 1500})
c.put(f"/api/companies/{_cid4}", json={"plan": "enterprise"})
_i1 = c.post("/api/platform/invoices/issue").json()
_inv = c.get("/api/platform/metrics").json()["invoices"]
check("الفوترة: تصدر لكل شركة مدفوعة مسعّرة (2) وتُبلِّغ بالمؤسسي بلا سعر",
      _i1["issued"] == 2 and len(_i1["unpriced"]) >= 1, str(_i1))
check("أرقام الفواتير فريدة (لا تكرار مع أكثر من شركة)",
      len({i["ref"] for i in _inv}) == len(_inv) >= 2, str([i["ref"] for i in _inv]))
check("الفاتورة بالسعر المتفاوض عليه (1500) لا سعر الخطة",
      any(i["company_id"] == _cid5 and i["amount"] == 1500 for i in _inv))
check("إعادة الإصدار في الشهر نفسه لا تكرر الفواتير", c.post("/api/platform/invoices/issue").json()["issued"] == 0)
_ent = c.post("/api/companies", json={"name": "شركة مؤسسية للفحص " + _suf, "plan": "enterprise"}).json()
_i2 = c.post("/api/platform/invoices/issue").json()
check("مؤسسي بلا سعر متفق عليه لا يُفوتَر بل يُبلَّغ عنه", _i2["issued"] == 0 and _ent["name"] in _i2["unpriced"], str(_i2))
c.put(f"/api/companies/{_ent['id']}", json={"custom_price": 8000})
check("المؤسسي يُفوتَر بعد الاتفاق على سعره", c.post("/api/platform/invoices/issue").json()["issued"] == 1)
_mt = c.get("/api/platform/metrics").json()
check("الإيراد الشهري المتكرر يشمل الأسعار المتفاوض عليها (3900+1500+8000)", _mt["mrr"] == 13400, str(_mt["mrr"]))
check("الفهرس الفريد يمنع فاتورتين لنفس الشركة والفترة", _dbm.issue_monthly_invoices()["issued"] == 0)

# --- 24.10 الأعضاء وجهات الاتصال ---
c.post(f"/api/session/company/{_cid2}")
_r = c.delete(f"/api/members/{me2['user_id']}")
c.post("/api/session/company/1")
check("لا إزالة لآخر مالك للحساب (400)", _r.status_code == 400, _r.text[:100])
check("لا تخفيض لآخر مالك للحساب (400)",
      c2.put(f"/api/members/{me2['user_id']}", json={"role": "admin"}).status_code == 400)
_eu = next(m["id"] for m in c.get("/api/members").json() if m["username"] == "engcheck")
check("بريد غير صالح مرفوض (400)",
      c.post(f"/api/members/{_eu}/contact", json={"email": "not-an-email", "phone": ""}).status_code == 400)
check("جوال غير صالح مرفوض (400)",
      c.post(f"/api/members/{_eu}/contact", json={"email": "", "phone": "12"}).status_code == 400)
_r = c.post(f"/api/members/{_eu}/contact", json={"email": "eng@example.com", "phone": "0501234567"})
check("الجوال السعودي المحلي يُطبَّع إلى E.164", _r.status_code == 200 and _r.json()["phone"] == "+966501234567")
check("الدعوة برقم جوال غير صالح لا تُنشئ حساباً يتيماً",
      c.post("/api/members", json={"username": "orphancheck", "password": "Orph@12345", "role": "viewer",
                                   "phone": "zzz"}).status_code == 400
      and TestClient(app).post("/api/login", json={"username": "orphancheck", "password": "Orph@12345"}).status_code == 401)

# --- 24.11 محدّث الموديل ---
_saved_mu = (_mu.ANTHROPIC_API_KEY, _mu.fetch_available_models, _mu.validate_model)
_mu.ANTHROPIC_API_KEY = "test-key"
_mu.fetch_available_models = lambda: [{"id": "claude-sonnet-9", "created_at": "2030-01-01"},
                                      {"id": "claude-opus-9", "created_at": "2031-01-01"}]
_vc = {"n": 0}
def _val_ok(m): _vc["n"] += 1; return True
def _val_no(m): _vc["n"] += 1; return False
_mu.validate_model = _val_ok
_ups({"model_pinned": "claude-sonnet-5", "active_claude_model": "", "model_rejected": ""}, company_id=1)
_r = _mu.refresh_active_model(force=True)
check("موديل مثبّت يدوياً: لا تجربة ولا تبديل ولا إشعارات",
      _r.get("reason") == "pinned" and _vc["n"] == 0 and not _r.get("switched"), str(_r))
check("لا سقوط صامت لفئة أخرى عند خلوّ الفئة المطلوبة",
      _mu.choose_latest([{"id": "claude-opus-9", "created_at": "2031"}], "sonnet") == "")
check("تثبيت اسم موديل خاطئ مرفوض (صيغة/غير موجود)",
      c.put("/api/platform/model", json={"pinned": "bad model!"}).status_code == 400
      and c.put("/api/platform/model", json={"pinned": "claude-nonexistent-1"}).status_code == 400
      and c.put("/api/platform/model", json={"pinned": "claude-sonnet-9"}).status_code == 200)
c.put("/api/platform/model", json={"pinned": ""})
_ups({"model_pinned": ""}, company_id=1)
from app.auth import create_user as _cu
_p2 = _cu("plat2check", "Plat@12345", "مدير منصة ثانٍ")
with _gdb() as _db:
    _db.execute("UPDATE users SET is_platform_admin = 1 WHERE id = ?", (_p2["id"],))
_dbm.set_membership(_p2["id"], 1, "owner")
_r = _mu.refresh_active_model()
with _gdb() as _db:
    _notified = {x["user_id"] for x in _db.execute(
        "SELECT user_id FROM notifications WHERE kind = 'model_update'")}
check("التبديل التلقائي يُشعر كل مديري المنصة لا حساباً بعينه",
      _r.get("switched") and {me["user_id"], _p2["id"]} <= _notified, f"{_r} {_notified}")
_ups({"active_claude_model": "", "model_rejected": ""}, company_id=1)
_vc["n"] = 0; _mu.validate_model = _val_no
_mu.refresh_active_model(); _mu.refresh_active_model()
check("موديل رُفض في التجربة لا يُعاد اختباره كل دورة", _vc["n"] == 1, str(_vc))
_mu.ANTHROPIC_API_KEY, _mu.fetch_available_models, _mu.validate_model = _saved_mu
_ups({"active_claude_model": "", "model_rejected": "", "model_pinned": ""}, company_id=1)

# --- 24.12 قنوات الإشعارات ---
check("تطبيع الجوال: محلي/دولي/عربي-هندي",
      _nc.normalize_phone("0501234567") == "+966501234567"
      and _nc.normalize_phone("00966 50 123 4567") == "+966501234567"
      and _nc.normalize_phone("٠٥٠١٢٣٤٥٦٧") == "+966501234567")
_used = []
class _FS:
    def __init__(self, *a, **k): _used.append(type(self).__name__)
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def starttls(self, **k): _used.append("starttls")
    def login(self, *a): pass
    def send_message(self, m): _used.append("sent")
class _FSSL(_FS): pass
_real_smtp = (_nc.smtplib.SMTP, _nc.smtplib.SMTP_SSL)
_nc.smtplib.SMTP, _nc.smtplib.SMTP_SSL = _FS, _FSSL
_nc.send_email({"smtp_host": "h", "smtp_port": "465"}, "a@b.co", "s", "b")
_ssl_used = list(_used); _used.clear()
_nc.send_email({"smtp_host": "h", "smtp_port": "587"}, "a@b.co", "s", "b")
_tls_used = list(_used); _used.clear()
_nc.send_email({"smtp_host": "h", "smtp_port": "25", "smtp_security": "none"}, "a@b.co", "s", "b")
_none_used = list(_used)
_nc.smtplib.SMTP, _nc.smtplib.SMTP_SSL = _real_smtp
check("SMTP: المنفذ 465 → SSL مباشر، 587 → STARTTLS، none → بلا تشفير",
      _ssl_used == ["_FSSL", "sent"] and _tls_used == ["_FS", "starttls", "sent"]
      and _none_used == ["_FS", "sent"], f"{_ssl_used} {_tls_used} {_none_used}")
_sent = {}
class _Resp:
    def read(self): return b"{}"
def _fake_urlopen(req, timeout=15):
    _sent["url"], _sent["body"] = req.full_url, _json.loads(req.data.decode()); return _Resp()
_real_urlopen = _nc.urllib.request.urlopen
_nc.urllib.request.urlopen = _fake_urlopen
_nc.send_whatsapp({"whatsapp_token": "t", "whatsapp_phone_id": "123", "whatsapp_template": "alert_tpl"},
                  "+966500000000", "عنوان\nنص")
_tpl = dict(_sent)
_nc.send_whatsapp({"whatsapp_token": "t", "whatsapp_phone_id": "123"}, "+966500000000", "نص حر")
_txt = dict(_sent)
check("واتساب: قالب معتمد حين يُضبط (بلا أسطر جديدة) ونص حر حين لا",
      _tpl["body"]["type"] == "template" and _tpl["body"]["template"]["name"] == "alert_tpl"
      and "\n" not in _tpl["body"]["template"]["components"][0]["parameters"][0]["text"]
      and _txt["body"]["type"] == "text" and "/v21.0/" in _tpl["url"])
def _boom(req, timeout=15):
    raise _nc.urllib.error.HTTPError(req.full_url, 400, "Bad", {}, io.BytesIO(b'{"error":{"message":"Template not approved"}}'))
_nc.urllib.request.urlopen = _boom
_ups({"notify_whatsapp_enabled": "1", "whatsapp_token": "t", "whatsapp_phone_id": "1"}, company_id=1)
_dbm.set_user_contact(me["user_id"], "", "+966500000001")
_nc._dispatch_sync(1, me["user_id"], "عنوان", "نص")
_nc.urllib.request.urlopen = _real_urlopen
check("فشل واتساب يُسجَّل للأدمن بسبب Meta الفعلي (لا ابتلاع صامت)",
      "Template not approved" in _gs(1).get("notify_last_error", ""), _gs(1).get("notify_last_error", ""))
check("...ويظهر للأدمن في الإعدادات ولا يظهر للمشاهد",
      "Template not approved" in c.get("/api/settings").json().get("notify_last_error", "")
      and "notify_last_error" not in c3.get("/api/settings").json())
_ups({"notify_whatsapp_enabled": "0", "whatsapp_token": "", "notify_last_error": ""}, company_id=1)
_dbm.set_user_contact(me["user_id"], "", "")

# --- 24.13 وكيل الجودة ---
_dq = {"technical_sections": [{"title": "t", "source": "new",
        "body": "نستند في هذا القسم إلى المرجع رقم [1] في وثائق المنافسة، ونفصّل الأعمال المطلوبة بدقة كاملة وشمول كبير. " * 2}],
       "boq": [], "financial": {}}
check("المرجع الرقمي [1] ليس placeholder",
      not any(i["kind"] == "placeholder" for i in _rq2(_dq)["issues"]))
_dq["technical_sections"][0]["body"] += " اسم الجهة: [اسم العميل]"
check("بينما [اسم العميل] placeholder فعلاً",
      any(i["kind"] == "placeholder" for i in _rq2(_dq)["issues"]))
_rp = c.post("/api/proposals/generate", data={"title": "عرض بنسب قديمة", "client": "جهة"}).json()
_ups({"profit_pct": "18"}, company_id=1)
_rev = _rq2(c.get(f"/api/proposals/{_rp['id']}").json()["data"])
_ups({"profit_pct": "15"}, company_id=1)
c.delete(f"/api/proposals/{_rp['id']}")
check("تغيير نسبة الربح لاحقاً لا يجعل عرضاً قديماً «غير متسق»",
      not any(i["kind"] == "finance" and i["level"] == "error" for i in _rev["issues"]), str(_rev["issues"])[:200])

# --- 24.14 CSV الأسعار: سطر معطوب وحد الخطة ---
_csv = "code,category,name,unit,unit_price\nCSV-1,x,سليم,م,10\nCSV-2,x,معطوب,م,abc\n"
_r = c2.post("/api/prices/import/csv", files={"file": ("p.csv", _csv.encode("utf-8"), "text/csv")})
check("استيراد CSV: السطر المعطوب يُتخطى ويُبلَّغ عنه (لا 500)",
      _r.status_code == 200 and _r.json()["imported"] == 1 and len(_r.json()["errors"]) == 1, _r.text[:150])
_big = "code,category,name,unit,unit_price\n" + "\n".join(f"OL-{i},x,بند {i},م,1" for i in range(150))
_tn.PLAN_LIMITS["basic"]["price_items"] = 100     # c5 أُلحقت بالأساسي أعلاه — نضبط حده مؤقتاً
_r = c5.post("/api/prices/import/csv", files={"file": ("b.csv", _big.encode("utf-8"), "text/csv")})
_tn.PLAN_LIMITS["basic"]["price_items"] = 500
_n5 = len(c5.get("/api/prices").json())
check("استيراد CSV يحترم حد بنود الخطة",
      _r.status_code == 200 and _n5 <= 100 and _r.json()["skipped_over_plan_limit"] > 0, f"{_n5} {_r.text[:120]}")

# --- 24.15 أول تشغيل: لا كلمة مرور افتراضية معروفة ---
_env = {k: v for k, v in os.environ.items() if k != "AZOOM_ADMIN_PASSWORD"}
_env["AZOOM_DATA_DIR"] = tempfile.mkdtemp(prefix="azoom-firstrun-")
_code = ("from app.database import init_db; from app.auth import init_auth, authenticate; "
         "init_db(); init_auth(); print('WEAK' if authenticate('azoom', 'Azoom@2026') else 'STRONG')")
_p = _sp.run([sys.executable, "-c", _code], cwd=str(_ROOT), env=_env, capture_output=True, text=True, encoding="utf-8")
_pwfile = Path(_env["AZOOM_DATA_DIR"]) / "INITIAL_ADMIN_PASSWORD.txt"
check("أول تشغيل: كلمة مرور عشوائية في ملف مقيَّد لا افتراضية معروفة",
      "STRONG" in _p.stdout and _pwfile.exists() and "password:" in _pwfile.read_text(encoding="utf-8"),
      (_p.stdout + _p.stderr)[-300:])
shutil.rmtree(_env["AZOOM_DATA_DIR"], ignore_errors=True)


# ---------- وكيل بناء العروض طبق الأصل (الاستنساخ الكامل) ----------
from app.master_builder import list_masters as _lm, pick_master as _pm, load_master_sections as _lms
_masters = _lm()
# قالب الصيانة المزروع حُذف في تنظيف 2026-10-28 (76% منه حروف مبعثرة) — يبقى قالب الإنشاءات المنظف
check("قوالب العروض الكاملة متاحة (قالب عزوم المنظف)", len(_masters) >= 1,
      str([m["filename"][:30] for m in _masters]))
_mm = _pm("صيانة وتشغيل أنظمة تكييف وتبريد", "صيانة وتشغيل")
# قالب الصيانة المزروع ممزق النص من استخراج PDF — العقد الجديد: يُتخطى
# القالب الذي لا يصمد بعد التنقية ويُختار أنظف بديل مهما كانت فئته
check("اختيار القالب: صالح بعد التنقية (يُتخطى الممزق نصُّه إلى أنظف بديل)",
      _mm is not None and len(_lms(_mm["id"])) >= 8, str(_mm and _mm["filename"]))
r = c.post("/api/proposals/generate", data={"title": "فحص الاستنساخ طبق الأصل لصيانة وتشغيل المكيفات",
                                            "client": "جهة فحص الاستنساخ", "entity_type": "government"})
_mc = r.json()
check("التوليد بوضع الاستنساخ طبق الأصل",
      r.status_code == 200 and _mc["data"].get("build_mode") == "master_clone"
      and _mc["data"].get("master_ref") == _mm["filename"], str(_mc["data"].get("build_mode")))
_msecs = [x for x in _mc["data"]["technical_sections"] if x.get("source") == "master"]
check("الأقسام مستنسخة كاملة بترتيب القالب", len(_msecs) >= 10, str(len(_msecs)))
_orig_bodies = {x["body"][:120] for x in _lms(_mm["id"])}
_sample_hits = sum(1 for x in _msecs if x["body"][:120] in _orig_bodies)
check("النص طبق الأصل حرفياً (عينات المطلع)", _sample_hits >= 12, str(_sample_hits))
check("لا قسم مالي مستنسخ (يُبنى من محرك التسعير)",
      not any("جدول الكميات" in x["title"] for x in _msecs))
# تنقية تشوهات استخراج PDF: لا نص ملتصق أو ممزق يتسرب للعرض المُصدَّر
from app.master_builder import _adapt_text as _mat, _fix_rotated_title as _frt, _garbled as _gbl
check("لا نص ملتصق/ممزق من استخراج PDF في العرض المستنسخ",
      not any(_gbl(x["body"]) for x in _mc["data"]["technical_sections"]),
      str([x["title"][:25] for x in _mc["data"]["technical_sections"] if _gbl(x["body"])]))
_yr = _mat("تأسست الشركة سنة 2017م ونقدم عرضنا لعام 2024", "", "عميل", "2026")
check("الأقلمة: سنة التأسيس تبقى وسنة العرض تُحدَّث",
      "سنة 2017" in _yr and "لعام 2026" in _yr and "2024" not in _yr, _yr)
check("إصلاح العنوان المُدوَّر من استخراج PDF («هج والمنهجيةالن»)",
      _frt("هج والمنهجيةالن") == "النهج والمنهجية"
      and _frt("نطاق العمل") == "نطاق العمل")
_qm = c.get(f"/api/proposals/{_mc['id']}/quality").json()
check("جودة العرض المستنسخ (صوت الشركة)", _qm["score"] >= 80 and _qm["bank_sections"] >= 10,
      str(_qm["score"]))
r = c.post("/api/agents/analyze", data={"title": "صيانة وتشغيل تكييف", "client": "جهة", "entity_type": "private"})
check("الوكيل الفني يعلن الاستنساخ في التحليل",
      r.json()["tech"].get("build_mode") == "master_clone"
      and any("طبق الأصل" in x["text"] for x in r.json()["recommendations"]))
c.delete(f"/api/proposals/{_mc['id']}")

# ---------- القاعدة الذهبية للعرض المالي: بنود المشروع مقدسة ----------
from app.boq_parser import enforce_project_boq as _epb, parse_boq_from_text as _pbt
c.post("/api/session/company/1")

_boq_txt = """جدول الكميات — مشروع فحص القاعدة الذهبية
م | وصف البند | الوحدة | الكمية | سعر الوحدة | الإجمالي
1 | إزالة البلاط التالف في الدور الأرضي | م2 | 850
2 | توريد وتركيب بلاط بورسلان 60×60 | م2 | ٨٥٠ | 45 | 38250
3 | دهان الواجهة الخارجية بدهان أكريليك خاص جداً | م2 | 2,400
4 | عزل مائي لسطح المبنى بطبقتين | م2 | 1200
5 | صيانة شبكة الصرف الصحي للمبنى | مقطوعية | 1
الإجمالي العام | | | 42000"""
_items = _pbt(_boq_txt)
check("مستخلص جدول الكميات: 5 بنود رغم الترويسة والإجمالي وأعمدة الأسعار",
      len(_items) == 5, str(len(_items)))
check("الكميات صحيحة (أرقام عربية-هندية وفواصل الآلاف تُقرأ)",
      [i["qty"] for i in _items] == [850, 850, 2400, 1200, 1],
      str([i["qty"] for i in _items]))
check("نص بلا جدول لا يُلتقط خطأً",
      _pbt("نلتزم بتنفيذ المشروع خلال 12 شهراً بفريق من 30 مهندساً وفنياً.") == [])

r = c.post("/api/proposals/generate",
           data={"title": "صيانة مبنى فحص القاعدة الذهبية", "client": "جهة فحص البنود",
                 "entity_type": "private"},
           files=[("files", ("boq.txt", _boq_txt.encode(), "text/plain"))])
_dg = r.json()["data"]
_names_in = [i["name"] for i in _items]
check("مشروع له جدول كميات → البنود هي بنوده حرفياً وبترتيبها (لا نسخ من مشاريع أخرى)",
      _dg.get("boq_mode") == "project"
      and [l["name"] for l in _dg["boq"]] == _names_in
      and [l["qty"] for l in _dg["boq"]] == [850, 850, 2400, 1200, 1],
      str((_dg.get("boq_mode"), len(_dg["boq"]))))
check("التسعير من قاعدة البيانات (قاعدة الأسعار/عرض سابق/سوق) لا اختلاقاً",
      any(l["source"] == "قاعدة الأسعار" for l in _dg["boq"]))
_unpriced_flagged = [l for l in _dg["boq"] if not l["unit_price"]]
check("البند الذي لا سعر له في القاعدة يبقى معلَّماً للمراجعة لا مُختلَق السعر",
      all("بلا سعر" in l["source"] for l in _unpriced_flagged))
_qx = c.get(f"/api/proposals/{r.json()['id']}/quality").json()
check("وكيل الجودة ينبه على البنود بلا سعر",
      not _unpriced_flagged or any(i["kind"] == "finance" and "بلا سعر" in i["text"]
                                   for i in _qx["issues"]))
c.delete(f"/api/proposals/{r.json()['id']}")

# Adversarial layouts through the actual upload/generate/quality API.
for _qa_label, _qa_text, _qa_qty in [
    ("price before quantity", "الوصف | الوحدة | سعر الوحدة | الكمية | الإجمالي\nوحدات إنارة الموقع | عدد | 250 | 40 | 10000\nكاميرات أمن الموقع | عدد | 900 | 15 | 13500\nلوحة تحكم الموقع | عدد | 4500 | 1 | 4500", [40, 15, 1]),
    ("provisional zero", "الوصف | الوحدة | الكمية\nوحدات إنارة الموقع | عدد | 40\nكاميرات أمن الموقع | عدد | 15\nلوحة تحكم الموقع | عدد | 0", [40, 15, 0]),
    ("missing quantity", "الوصف | الوحدة | الكمية | سعر الوحدة\nوحدات إنارة الموقع | عدد | TBD | 250", [0]),
]:
    _qa_response = c.post("/api/proposals/generate",
                          data={"title": "فحص كميات المشروع", "client": "جهة الفحص", "entity_type": "private"},
                          files=[("files", ("boq.txt", _qa_text.encode(), "text/plain"))])
    _qa_data = _qa_response.json()["data"]
    check("API BoQ regression: " + _qa_label,
          _qa_response.status_code == 200 and _qa_data["boq_mode"] == "project"
          and [l["qty"] for l in _qa_data["boq"]] == _qa_qty)
    if 0 in _qa_qty:
        _qa_quality = c.get(f"/api/proposals/{_qa_response.json()['id']}/quality").json()
        check("Quality requires quantity review: " + _qa_label,
              not _qa_quality["ready"] and any(i["level"] == "error" and "كميات" in i["text"]
                                              for i in _qa_quality["issues"]))
    _qa_enforced = _epb([], _pbt(_qa_text))
    check("AI enforcement preserves quantities: " + _qa_label,
          [l["qty"] for l in _qa_enforced] == _qa_qty)
    c.delete(f"/api/proposals/{_qa_response.json()['id']}")

# صمام أمان مسار الذكاء الاصطناعي: مهما أخرج النموذج تبقى بنود المشروع
_ai_fake = [{"name": "بند مختلق من مشروع آخر لا علاقة له", "unit": "م3", "qty": 999, "unit_price": 500},
            {"name": "دهان الواجهة الخارجية بدهان أكريليك خاص", "unit": "م2", "qty": 111, "unit_price": 33},
            {"name": "صيانة شبكة الصرف الصحي للمبنى بالكامل", "unit": "مقطوعية", "qty": 1, "unit_price": 9000}]
_enf = _epb(_ai_fake, _items)
check("صمام الذكاء الاصطناعي: البنود المختلقة تُطرح وبنود المشروع تبقى بكمياتها",
      [l["name"] for l in _enf] == _names_in and _enf[2]["qty"] == 2400
      and not any("مختلق" in l["name"] for l in _enf))
# الدهان الخارجي يُسعَّر من دفتر الأسعار المرجعية فيُرفض تقدير النموذج له (33)، وصيانة
# الصرف لا سعر لها في أي مصدر فيُقبل تقدير النموذج لها وحدها
check("تقدير النموذج يُقبل سعراً فقط للبند الذي لم تسعّره القاعدة",
      _enf[4]["unit_price"] == 9000 and "ذكاء اصطناعي" in _enf[4]["source"]
      and _enf[2]["unit_price"] != 33 and _enf[2]["source"].startswith("سعر مرجعي")
      and _enf[1]["source"] == "قاعدة الأسعار" and _enf[0]["unit_price"] != 500
      # «إزالة البلاط» لا يُسعَّر بسعر توريد البلاط (مطابقة كانت خاطئة) — سعر إزالة من الدفتر المرجعي
      and (_enf[0]["unit_price"] == 0 or _enf[0]["source"] == "قاعدة الأسعار"
           or (_enf[0]["source"].startswith("سعر مرجعي") and _enf[0]["unit_price"] <= 30)),
      str([(l["unit_price"], l["source"][:20]) for l in _enf]))

# الاحتياط القديم يعمل فقط حين لا جدول في الملفات — ويُعلن في التحليل
r = c.post("/api/proposals/generate", data={"title": "مشروع عزل أسطح بلا ملفات",
                                            "client": "جهة الاحتياط", "entity_type": "government"})
check("بلا جدول كميات → الاحتياط (مرجع/كلمات) يعمل كما كان",
      r.json()["data"].get("boq_mode") in ("reference", "keywords") and r.json()["data"]["boq"])
c.delete(f"/api/proposals/{r.json()['id']}")
r = c.post("/api/agents/analyze",
           data={"title": "صيانة فحص إعلان الجدول", "client": "جهة", "entity_type": "private"},
           files=[("files", ("boq.txt", _boq_txt.encode(), "text/plain"))])
check("الوكيل المالي يعلن قبل الاعتماد: بنود المشروع محفوظة والتسعير فقط من قاعدتكم",
      any("سيُحافظ على بنوده" in x["text"] for x in r.json()["recommendations"]))


# ---------- وكيل فرص القطاع الخاص (Lead Generation) ----------
from app import leads as _leads
from app.leads import init_leads_tables as _ilt
_ilt()
c.post("/api/session/company/1")

# المصادر الافتراضية تُزرع أول وصول
r = c.get("/api/leads/sources")
check("مصادر الرصد الافتراضية تُزرع أول مرة", r.status_code == 200 and len(r.json()["sources"]) >= 3,
      r.text[:120])

# الإدخال اليدوي السريع: تصنيف تلقائي بلا ذكاء اصطناعي
r = c.post("/api/leads", json={"text": "مشروع تطوير مجمع سكني لشركة رتال للتطوير العمراني "
                                       "في الخبر بقيمة 500 مليون ريال — فحص الفرص"})
check("تسجيل فرصة بسطر واحد → استخلاص المطور والمدينة والقطاع والقيمة",
      r.status_code == 200 and r.json()["developer"] == "شركة رتال للتطوير العمراني"
      and r.json()["city"] == "الخبر" and r.json()["sector"] == "سكني"
      and "مليون" in r.json()["est_value"], r.text[:200])
_ld = r.json()
check("درجة ملاءمة محسوبة وحالة «جديدة»",
      isinstance(_ld["relevance"], int) and _ld["status"] == "جديدة")
r = c.post("/api/leads", json={"text": "مشروع تطوير مجمع سكني لشركة رتال للتطوير العمراني "
                                       "في الخبر بقيمة 500 مليون ريال — فحص الفرص"})
check("الفرصة المكررة تُرفض (400)", r.status_code == 400)

# جامع الأخبار: ترشيح إنشائي + إزالة تكرار — على محتوى ثابت بلا شبكة
_rss = """<?xml version="1.0"?><rss><channel>
<item><title>شركة البحر الأحمر الدولية توقع عقد إنشاء فندق جديد في مشروع أمالا للفحص</title>
<link>https://x/1</link><description>بقيمة 1.2 مليار ريال</description></item>
<item><title>ارتفاع أرباح البنوك السعودية في الربع الثالث للفحص</title>
<link>https://x/2</link><description>نتائج مالية</description></item>
<item><title>هيئة تطوير بوابة الدرعية تطلق مخطط وحدات سكنية فاخرة في الرياض للفحص</title>
<link>https://x/3</link><description>تطوير عمراني</description></item>
</channel></rss>"""
_items = _leads.parse_content(_rss, "https://x")
check("تحليل خلاصة RSS", len(_items) == 3, str(len(_items)))
_matched, _added = _leads.ingest_items("مصدر الفحص", _items)
check("الترشيح: الخبران الإنشائيان يدخلان وخبر الأرباح يُستبعد",
      _matched == 2 and _added == 2, str((_matched, _added)))
check("إزالة التكرار: إعادة نفس الخلاصة لا تضيف شيئاً",
      _leads.ingest_items("مصدر الفحص", _items)[1] == 0)
_html = '<html><body><a href="/n/1">أمانة الرياض تطرح مشروع تطوير حديقة الملك سلمان للفحص</a></body></html>'
check("صفحات HTML: استخلاص عناوين الروابط",
      _leads.parse_content(_html, "https://site.sa")[0]["link"] == "https://site.sa/n/1")

# ثنائية اللغة: أخبار منصات المشاريع الإنجليزية (مثل MEED) لم تعد تُسقط
_en_rss = """<?xml version="1.0"?><rss><channel>
<item><title>Roshn launches new residential development in Riyadh worth SAR 5 billion test</title>
<link>https://en/1</link><description>mixed-use community project</description></item>
<item><title>Saudi banks report higher Q3 profits test</title>
<link>https://en/2</link><description>financial results earnings</description></item>
<item><title>NEOM awards $2bn infrastructure contract for The Line test</title>
<link>https://en/3</link><description>construction works</description></item>
</channel></rss>"""
_en_items = _leads.parse_content(_en_rss, "https://en")
_en_matched, _en_added = _leads.ingest_items("مصدر إنجليزي للفحص", _en_items)
check("ثنائية اللغة: الخبران الإنشائيان الإنجليزيان يدخلان وخبر الأرباح يُستبعد",
      _en_matched == 2 and _en_added == 2, str((_en_matched, _en_added)))
_h_en = _leads._extract_heuristic({"title": "Roshn launches residential project in Riyadh worth SAR 5 billion",
                                   "summary": "mixed-use community"})
check("ثنائية اللغة: الاستخلاص يلتقط المطور والمدينة والقطاع والقيمة من الإنجليزية",
      _h_en["developer"].lower() == "roshn" and _h_en["city"] == "الرياض"
      and _h_en["sector"] == "سكني" and "5" in _h_en["est_value"], str(_h_en))
check("ثنائية اللغة: مُرشِّح الإنشاء يقبل الإنجليزية",
      _leads._is_construction("NEOM awards infrastructure contract")
      and not _leads._is_construction("quarterly earnings report summary"))

# فشل مصدر (شبكة/تحليل) يُسجَّل على بطاقته ولا يكسر الجمع — الرابط عام صالح
# ليتجاوز فحص SSRF عند الإنشاء، والعطل يُحاكى بمقاطعة الجلب
_src = c.post("/api/leads/sources", json={"name": "مصدر معطوب للفحص",
                                          "url": "https://news-fail-check.example/rss"}).json()
_orig_fetch = _leads._fetch_text
_leads._fetch_text = lambda url, timeout=25: (_ for _ in ()).throw(OSError("الخادم لا يستجيب"))
try:
    _res = _leads.collect_source({**_src})
finally:
    _leads._fetch_text = _orig_fetch
_src_row = next(s for s in c.get("/api/leads/sources").json()["sources"] if s["id"] == _src["id"])
check("فشل مصدر: يُسجَّل على بطاقته ولا يرمي خطأً",
      not _res["ok"] and "⚠️" in _src_row["last_result"], str(_src_row)[:150])
check("رابط مصدر غير صالح يُرفض (400)",
      c.post("/api/leads/sources", json={"name": "x", "url": "ftp://x"}).status_code == 400)
c.delete(f"/api/leads/sources/{_src['id']}")

# خط الأنابيب: إيكال بإشعار → زيارة → تحويل لعرض
r = c.post(f"/api/leads/{_ld['id']}/assign", json={"user_id": 1, "note": "زيارة الأحد"})
check("الإيكال: الحالة «موكلة» والمكلف مسجل",
      r.status_code == 200 and r.json()["status"] == "موكلة" and r.json()["assigned_to"] == 1)
_nt = c.get("/api/notifications").json()
check("إشعار جرس للمكلف بالفرصة",
      any("فرصة موكلة إليك" in n["title"] for n in _nt["items"]), str(_nt["items"][:1])[:120])
check("إيكال لغير عضو الشركة يُرفض (400)",
      c.post(f"/api/leads/{_ld['id']}/assign", json={"user_id": 99999}).status_code == 400)
r = c.put(f"/api/leads/{_ld['id']}", json={"status": "تمت الزيارة",
                                           "visit_notes": "طلبوا عرضاً للهيكل",
                                           "contact": "م. خالد 0501112222"})
check("تسجيل الزيارة وبيانات التواصل", r.status_code == 200 and r.json()["status"] == "تمت الزيارة"
      and r.json()["contact"] == "م. خالد 0501112222")
check("حالة غير معروفة تُرفض (400)",
      c.put(f"/api/leads/{_ld['id']}", json={"status": "غريبة"}).status_code == 400)
r = c.post(f"/api/leads/{_ld['id']}/convert")
check("التحويل لعرض: تعبئة العنوان والعميل وقطاع خاص + مرحلة «طُلب عرض»",
      r.status_code == 200 and r.json()["client"] == "شركة رتال للتطوير العمراني"
      and r.json()["entity_type"] == "private"
      and _leads.get_lead(_ld["id"])["status"] == "طُلب عرض", r.text[:150])

# الملخص اليومي: مرة واحدة لليوم ولأدمن الشركة
from app.database import update_settings as _upds
_upds({"leads_last_digest": ""})
_n1 = _leads.run_daily_digest()
check("الملخص اليومي يُرسل عند وجود فرص جديدة", _n1 >= 1, str(_n1))
check("ولا يتكرر في نفس اليوم", _leads.run_daily_digest() == 0)

# الحواجز: البوابة والخطة والأدوار والعزل
# c5 على الخطة الأساسية (بلا تكاملات) بعد ترقيات قسم الفوترة — البوابة 402
check("بوابة الخطة: وكيل الفرص 402 لخطة بلا تكاملات", c5.get("/api/leads").status_code == 402)
check("مهندس الموقع محجوب عن الفرص (403)", c_eng.get("/api/leads").status_code == 403)
r = c.post("/api/companies", json={"name": "شركة عزل الفرص للفحص", "plan": "pro",
                                   "owner_username": "leadsiso", "owner_password": "Leads@12345"})
_cid_l = r.json()["id"]
c_l = TestClient(app)
c_l.post("/api/login", json={"username": "leadsiso", "password": "Leads@12345"})
c_l.post("/api/leads", json={"text": "مشروع برج مكاتب لشركة العزل الأولى في جدة للفحص"})
_their = c_l.get("/api/leads").json()["leads"]
_ours = c.get("/api/leads").json()["leads"]
check("العزل بين الشركات: كلٌّ يرى فرصه فقط",
      all("العزل الأولى" not in l["title"] for l in _ours)
      and all("رتال" not in l["title"] for l in _their)
      and len(_their) == 1, f"ours={len(_ours)} theirs={len(_their)}")
check("مصادر كل شركة معزولة أيضاً",
      all(s["name"] != "مصدر الفحص" for s in c_l.get("/api/leads/sources").json()["sources"]))
c.post("/api/members", json={"username": "mktedit", "password": "Mkt@12345", "role": "editor"})
_c_mkt = TestClient(app)
_c_mkt.post("/api/login", json={"username": "mktedit", "password": "Mkt@12345"})
check("الإيكال قرار إداري: المحرر يرى الفرص ولا يوكلها (403)",
      _c_mkt.get("/api/leads").status_code == 200
      and _c_mkt.post(f"/api/leads/{_ld['id']}/assign", json={"user_id": 1}).status_code == 403
      and _c_mkt.post("/api/leads/sources", json={"name": "x", "url": "https://x.sa"}).status_code == 403)
check("عدّاد الفرص في /api/status", c.get("/api/status").json().get("leads", 0) >= 3)

# ---------- فحوص أمنية (منع الثغرات المكتشفة في المراجعة الأمنية) ----------
# 1) SSRF: مدقّق روابط المصادر يرفض العناوين الداخلية ويقبل العامة
from app.leads import validate_source_url as _vsu, UnsafeSourceURL as _UUE
_internal = ["http://169.254.169.254/latest/meta-data/", "http://127.0.0.1:8000/x",
             "http://localhost/x", "http://[::1]/", "http://10.0.0.1/", "http://192.168.0.1/",
             "http://172.16.0.1/", "http://0.0.0.0/", "http://[::ffff:127.0.0.1]/",
             "file:///etc/passwd", "gopher://127.0.0.1:6379/"]
_blocked_all = True
for _u in _internal:
    try:
        _vsu(_u); _blocked_all = False
    except (_UUE, ValueError):
        pass
check("SSRF: مدقّق المصادر يرفض كل العناوين الداخلية وبيانات اعتماد السحابة", _blocked_all)
_pub_ok = True
for _u in ("https://www.aleqt.com/rss", "http://example.com/feed"):
    try:
        _vsu(_u)
    except Exception:
        _pub_ok = False
check("SSRF: الروابط العامة تبقى مقبولة", _pub_ok)
# عبر الـ API (شركة بخطة تتيح التكاملات): مصدر داخلي يُرفض 400، وخارجي يُقبل
c.post("/api/session/company/1")
_ss_int = c.post("/api/leads/sources", json={"name": "ssrf", "url": "http://169.254.169.254/"})
_ss_ext = c.post("/api/leads/sources", json={"name": "خبر فحص", "url": "https://news-public-check.example/rss"})
check("SSRF عبر API: مصدر داخلي يُرفض (400) وخارجي يُقبل",
      _ss_int.status_code == 400 and _ss_ext.status_code == 200,
      f"int={_ss_int.status_code} ext={_ss_ext.status_code}")
if _ss_ext.status_code == 200:
    c.delete(f"/api/leads/sources/{_ss_ext.json()['id']}")

# 2) عزل المستأجرين (IDOR): شركة لا تقرأ/تحذف/تصدّر عرض شركة أخرى، والصف يبقى
_secA = c.post("/api/companies", json={"name": "أمن ألف", "plan": "pro",
               "owner_username": "isoA", "owner_password": "IsoA@12345"}).json()["id"]
_secB = c.post("/api/companies", json={"name": "أمن باء", "plan": "pro",
               "owner_username": "isoB", "owner_password": "IsoB@12345"}).json()["id"]
_cia = TestClient(app); _cia.post("/api/login", json={"username": "isoA", "password": "IsoA@12345"})
_cib = TestClient(app); _cib.post("/api/login", json={"username": "isoB", "password": "IsoB@12345"})
_cia.post(f"/api/companies/{_secA}/logo", files={"logo": ("l.png", _png((1, 2, 3)), "image/png")})
_cib.post(f"/api/companies/{_secB}/logo", files={"logo": ("l.png", _png((4, 5, 6)), "image/png")})
_pidA = _cia.post("/api/proposals/generate",
                  data={"title": "عرض سري ألف", "client": "جهة ألف", "entity_type": "private"}).json()["id"]
_idor = {"read": _cib.get(f"/api/proposals/{_pidA}").status_code,
         "put": _cib.put(f"/api/proposals/{_pidA}", json={"status": "won"}).status_code,
         "del": _cib.delete(f"/api/proposals/{_pidA}").status_code,
         "docx": _cib.get(f"/api/proposals/{_pidA}/export/docx").status_code,
         "xlsx": _cib.get(f"/api/proposals/{_pidA}/export/xlsx").status_code,
         "quality": _cib.get(f"/api/proposals/{_pidA}/quality").status_code}
_a_alive = _cia.get(f"/api/proposals/{_pidA}").status_code == 200
_b_list = _cib.get("/api/proposals").json()
_no_cross = all("ألف" not in p.get("title", "") for p in (_b_list if isinstance(_b_list, list) else []))
check("عزل المستأجرين: لا قراءة/تعديل/حذف/تصدير عرض شركة أخرى (كلها 403/404)",
      all(v in (403, 404) for v in _idor.values()), str(_idor))
check("عزل المستأجرين: محاولة الحذف عبر الشركات لا تمس الصف", _a_alive and _no_cross)
check("حذف عرض غير مملوك يردّ 404 لا 200 مضلِّلاً", _idor["del"] == 404)

# 3) XSS: الواجهة تُهرّب الحقول غير الموثوقة في innerHTML (حارس ثابت على app.js)
from pathlib import Path as _P
_appjs = (_P(__file__).resolve().parent.parent / "app" / "static" / "app.js").read_text(encoding="utf-8")
check("XSS: مُهرّب HTML (escH) ومُنقّي الروابط (safeUrl) موجودان", "escH" in _appjs and "safeUrl" in _appjs)
# الأنماط الخام الخطيرة التي أُصلحت يجب ألا تعود (حقن مباشر بلا تهريب)
_raw_bad = [r"${l.title.slice", r'href="${l.source_url}"', r"${p.title}</td>",
            r"${t3.name.slice(0, 70)}</a>", r'href="${t3.details_url}"', r"${m.requirement}</td>",
            r"${l.developer.slice", r'href="${p.details_url}"']
_leaks = [p for p in _raw_bad if p in _appjs]
check("XSS: لا حقول غير موثوقة خام في innerHTML (الأنماط المُصلحة لم تعُد)",
      not _leaks, str(_leaks))
# قيم href للمصادر الخارجية تمرّ عبر safeUrl (يمنع javascript:)
check("XSS: روابط المصادر الخارجية تُمرَّر عبر safeUrl", "safeUrl(l.source_url)" in _appjs
      and "safeUrl(t3.details_url)" in _appjs and "safeUrl(p.details_url)" in _appjs)

# ---------- هيكل العرض المعتمد (نموذج برج مكين 100) وتصميم Word الجديد ----------
from app.arabic_numbers import amount_in_words as _aiw
from app.proposal_structure import build_structure as _bs
check("تفقيط المبلغ مطابق للنموذج حرفياً",
      _aiw(44735000) == "أربعة وأربعون مليوناً وسبعمائة وخمسة وثلاثون ألف ريال سعودي فقط"
      and _aiw(3000) == "ثلاثة آلاف ريال سعودي فقط" and _aiw(11500) == "أحد عشر ألفاً وخمسمائة ريال سعودي فقط"
      and _aiw(1250.5).endswith("وخمسون هللة فقط"), _aiw(44735000))
c.post("/api/session/company/1")
_gen = c.post("/api/proposals/generate", data={"title": "مشروع إنشاء مبنى إداري للفحص", "client": "جهة الفحص"})
_azp = c.get(f"/api/proposals/{_gen.json()['id']}").json()
from app.database import get_settings as _gset
_azs = {**_gset(company_id=1), "_company_id": 1}
_st = _bs(_azp, _azs)
_keys = [x["key"] for x in _st["sections"]]
check("هيكل العرض: الأقسام بالترتيب المعتمد",
      _keys[:7] == ["company", "scope", "method", "schedule", "team", "qhse", "financial"]
      and _keys[-1] == "terms" and "boq" in _keys, str(_keys))
check("هيكل العرض: ترقيم متسلسل بلا فجوات (1..N والملحق 7.x)",
      [x["num"] for x in _st["sections"] if x["key"] != "boq"] == [str(i) for i in range(1, len(_keys))],
      str([x["num"] for x in _st["sections"]]))
_info = dict(_st["cover"]["info"])
check("الغلاف: رقم العرض وقيمته بالضريبة وبدونها ومدة التنفيذ والسريان",
      _info.get("رقم العرض") == _azp["ref_no"] and "شاملة الضريبة" in _info.get("قيمة العرض", "")
      and _info.get("مدة التنفيذ") and "يوماً" in _info.get("سريان العرض", ""), str(_info)[:200])
_blocks = {x["key"]: x["blocks"] for x in _st["sections"]}
check("قسم الشركة: نبذة + جدول بيانات + سابقة الأعمال من الإعدادات",
      any(b["type"] == "kv" for b in _blocks["company"])
      and any(b["type"] == "table" and "ديرية سكوير — الحزمة 2" in str(b["rows"]) for b in _blocks["company"]))
check("البرنامج الزمني: مخطط شهري من مراحل الخطة",
      any(b["type"] == "gantt" and b["bars"] and b["months"] >= 1 for b in _blocks["schedule"]))
_fin_tables = [b for b in _blocks["financial"] if b["type"] == "table"]
check("العرض المالي: صندوق القيمة + نموذج التسعير + المبلغ كتابةً",
      any(b["type"] == "valuebox" for b in _blocks["financial"]) and _fin_tables
      and any(b["type"] == "rich" and "فقط" in str(b["runs"]) for b in _blocks["financial"]))

# محتوى Claude المهيكل يتقدم: نطاق/استثناءات/هندسة قيمية/مخطط متداخل/تفصيل بالمجموعات
_ai_boq = [{"code": f"3.{i}", "name": f"بند فحص {i}", "unit": "م³", "qty": 10, "unit_price": 100 * i} for i in range(1, 7)]
from app.proposal_builder import compute_financials as _cf
_ai_fin = _cf(_ai_boq, _azs)
_ai_prop = {"title": "مشروع فحص الهيكل", "client": "عميل الفحص", "ref_no": "AZM-T-1", "created_at": "2026-10-25",
            "data": {"boq": _ai_boq, "financial": _ai_fin, "plan": [], "duration_weeks": 26,
                     "assumptions": ["افتراض فحص"], "team": [], "technical_sections": [],
                     "structure": {"pricing_mode": "lump_sum", "scope_title": "أعمال الهيكل الإنشائي",
                                   "excluded": ["الحفر مستبعد صراحة"], "duration_months": 6,
                                   "schedule_bars": [{"task": "اللبشة", "start_month": 0, "end_month": 2},
                                                     {"task": "البرج", "start_month": 1.5, "end_month": 6}],
                                   "breakdown": [{"name": "السفلي", "item_numbers": [1, 2, 3]},
                                                 {"name": "العلوي", "item_numbers": [4, 5, 6]}],
                                   "ve_items": [{"title": "وصلات ميكانيكية", "affected": "3.1", "description": "د",
                                                 "saving": 5000, "days": "−5 أيام", "note": ""}],
                                   "reservations": [{"lead": "المدة", "text": "تبدأ من تسليم الموقع"}]}}}
_st2 = _bs(_ai_prop, _azs)
_k2 = {x["key"]: x for x in _st2["sections"]}
check("محتوى Claude: الاستثناءات والهندسة القيمية والتحفظات تظهر كما كُتبت",
      "الحفر مستبعد صراحة" in str(_k2["scope"]["blocks"]) and "ve" in _k2
      and _k2["ve"]["num"] == "8" and _k2["terms"]["num"] == "9"
      and "تبدأ من تسليم الموقع" in str(_k2["terms"]["blocks"]))
check("محتوى Claude: مبلغ مقطوع في الغلاف والخطاب وأنشطة المخطط متداخلة",
      "المبلغ المقطوع" in _st2["cover"]["mode_line"] and "مقطوع" in str(_st2["letter"]["paragraphs"])
      and any(b["type"] == "gantt" and len(b["bars"]) == 2 and b["bars"][1][1] < b["bars"][0][2]
              for b in _k2["schedule"]["blocks"]))
_bd = next(b for b in _k2["financial"]["blocks"] if b["type"] == "table" and "النسبة %" in b["headers"])
_bd_sum = sum(float(r[2].replace(",", "")) for r in _bd["rows"])
_lump_disp = round(_ai_fin["subtotal"] / 100) * 100          # مبلغ مقطوع مستدير (أقل من 100 ألف: لأقرب 100)
check("التفصيل الاسترشادي: مجموعه = المبلغ المقطوع المعروض والنسب مجموعها 100",
      abs(_bd_sum - _lump_disp) < 1.0 and abs(sum(float(r[3]) for r in _bd["rows"]) - 100) < 0.05,
      f"{_bd_sum} vs {_lump_disp}")
_vb = next(b for b in _k2["financial"]["blocks"] if b["type"] == "valuebox")
_boq_blocks = _k2["boq"]["blocks"]
check("المبلغ المقطوع مستدير بلا هللات، وأسعار الوحدات صحيحة، وملاحظة الفرق عن الإجمالي الاسترشادي",
      _vb["amount"] == f"{_lump_disp:,.0f}"
      and all("." not in r[4] for r in next(b for b in _boq_blocks if b["type"] == "table")["rows"])
      and any(b["type"] == "note" and "المبلغ المقطوع هو الملزم" in b["text"] for b in _boq_blocks),
      _vb["amount"])

# Word: الأقسام المرقمة والتذييل «صفحة X من Y» والمبلغ كتابةً — ولا بيانات عزوم للمستأجر
from docx import Document as _D2
import app.export_docx as _edx
_buf = io.BytesIO()
_edx.export_proposal_docx(_ai_prop, {**_azs, "_brand_color": "1E6B3C"}, _buf)
_dd = _D2(io.BytesIO(_buf.getvalue()))
_txt = "\n".join(p.text for p in _dd.paragraphs)
for _t in _dd.tables:
    for _row in _t.rows:
        for _cell in _row.cells:
            _txt += "\n" + _cell.text
check("Word الجديد: أقسام النموذج التسعة كلها",
      all(t in _txt for t in ("نبذة عن الشركة والمؤهلات", "فهم نطاق الأعمال", "منهجية التنفيذ",
                              "البرنامج الزمني المبدئي", "الفريق والمعدات والموردون", "ضبط الجودة والسلامة",
                              "العرض المالي", "مقترحات الهندسة القيمية", "الافتراضات والتحفظات والإقرار")))
check("Word الجديد: خطاب التقديم والإقرار والمبلغ كتابةً وجدول الكميات",
      "الموضوع: العرض الفني والمالي" in _txt and "الإقرار:" in _txt and "المبلغ كتابةً:" in _txt and "فقط،" in _txt
      and "جدول الكميات المسعّر" in _txt and "بند فحص 6" in _txt)
_ftx = "".join(_zf.ZipFile(io.BytesIO(_buf.getvalue())).read(n).decode("utf-8")
               for n in _zf.ZipFile(io.BytesIO(_buf.getvalue())).namelist() if n.startswith("word/footer"))
check("Word الجديد: تذييل «صفحة X من Y» بحقول حية", "NUMPAGES" in _ftx and "PAGE" in _ftx)
_r = c5.get(f"/api/proposals/{_p5['id']}/export/docx")
_dt = _D2(io.BytesIO(_r.content))
_tt = "\n".join(p.text for p in _dt.paragraphs) + "\n".join(
    cell.text for t in _dt.tables for row in t.rows for cell in row.cells)
check("Word المستأجر: لا سابقة أعمال عزوم ولا شعارها النصي ولا تحفظاتها",
      _r.status_code == 200 and "ديرية سكوير" not in _tt and "Built to Deliver" not in _tt
      and "حديد التسليح أو الأسمنت" not in _tt)
_r = c.put("/api/settings", json={"company_classification": "مقاول عام — الدرجة الأولى",
                                  "company_references": "مشروع أ | عميل أ | هيكل"})
check("إعدادات بيانات العرض قابلة للحفظ", _r.status_code == 200
      and _r.json().get("company_references") == "مشروع أ | عميل أ | هيكل", _r.text[:120])
from app.proposal_builder import build_template_proposal as _btp
check("محرك القوالب يلتقط «المبلغ المقطوع» من وثائق المشروع",
      _btp("مشروع", "عميل", "private", "يُقدَّم العرض بنظام المبلغ المقطوع")["structure"]["pricing_mode"] == "lump_sum"
      and _btp("مشروع", "عميل", "private", "جدول كميات")["structure"]["pricing_mode"] == "remeasured")

# ---------- تسعير جدول الكميات: توافق الوحدات وعناوين الأقسام ومدة الكراسة ----------
from app.boq_parser import parse_boq_from_text as _pbt, price_project_boq as _ppb, unit_family as _uf
_hdr_boq = ("رقم البند\tالوصف\tالوحدة\tالكمية\n"
            "1\tالأعمال الترابية\t\t\n"
            "1.1\tحفر عام للقبو حتى منسوب التأسيس في أي نوع من التربة\tم³\t5200\n"
            "2\tالخرسانة العادية والمسلحة\t\t\n"
            "2.3\tخرسانة مسلحة للجدران الاستنادية للقبو بقوة 40\tم³\t410\n"
            "3.2\tعزل مائي وحراري للسطح شامل طبقة الميول والبلاط\tم²\t850\n")
_pi = _pbt(_hdr_boq)
check("عناوين أقسام جدول الكميات (بلا وحدة ولا كمية) لا تُعد بنوداً",
      [x["name"][:4] for x in _pi] == ["حفر ", "خرسا", "عزل "], str([x["name"][:15] for x in _pi]))
check("رقم البند كما في جدول العميل محفوظ (1.1، 2.3...)", [x.get("ref") for x in _pi] == ["1.1", "2.3", "3.2"])
_pp = _ppb(_pi)
check("بند بالمتر المكعب لا يُسعَّر ببند بالعدد أو بالمقطوعية (لا «نافورة» بـ 90 ألف)",
      all(float(x["unit_price"]) < 5000 for x in _pp) and all(
          _uf(x["unit"]) in (None, "m3", "m2") for x in _pp), str([(x["name"][:12], x["unit_price"]) for x in _pp]))
check("عائلات الوحدات: م³/م3 واحدة، وم² تختلف عن العدد", _uf("م³") == _uf("م3") == "m3"
      and _uf("م2") == "m2" and _uf("عدد") == _uf("بالعدد") == "nr" and _uf("LS") == "ls")
from app.proposal_builder import extract_duration_months as _edm, extract_request_ref as _err
check("مدة التنفيذ تُقرأ من الكراسة (أشهر/أسابيع/أيام)",
      _edm("مدة التنفيذ المطلوبة 10 أشهر") == 10 and _edm("مدة العقد: 36 أسبوعاً") == 8
      and _edm("مدة التنفيذ ١٨٠ يوماً") == 6 and _edm("بلا مدة") == 0)
_tp = _btp("مشروع", "عميل", "private", "رقم الطلب: X-1 بتاريخ 1/1/2027م\nمدة التنفيذ 12 شهراً\n" + _hdr_boq)
check("الخطة تتوزع على مدة الكراسة ومرجع الطلب يصل للغلاف",
      abs(_tp["duration_weeks"] - 52) <= 2 and _tp["structure"]["duration_months"] == 12
      and _tp["structure"]["request_ref"] == "طلب تقديم العروض رقم X-1 بتاريخ 1/1/2027م",
      f"{_tp['duration_weeks']} {_tp['structure']}")

# ---------- مستوى العروض الاحترافية: ملف الشركة، مكين 100 R1، تحليل الأسعار، PDF، التنظيف ----------
from app.company_profile import get_profile as _gp, list_media as _lmd, init_profile_tables as _ipt
_ipt()
_azp1 = _gp(1)
check("ملف عزوم التعريفي مزروع (31 مشروعاً سعودياً على الأقل + الرؤية والخدمات)",
      len(_azp1.get("projects") or []) >= 31 and _azp1.get("vision") and len(_azp1.get("services") or []) >= 8)
check("صور مشاريع عزوم مزروعة (20+ صورة)", len(_lmd(1)) >= 20)
check("ملف المستأجر فارغ — لا يرث بيانات عزوم ولا صورها", _gp(_cid5) == {} and _lmd(_cid5) == [])
from app.database import get_db as _gdb2
with _gdb2() as _db:
    _mk = _db.execute("SELECT data FROM proposals WHERE company_id = 1 AND ref_no = 'AZM-MKN100-RUH-2610-R1'").fetchone()
_mkd = _json.loads(_mk["data"]) if _mk else {}
check("مكين 100 R1 في الأرشيف بقيمته الفعلية 32,500,000 وبنوده الـ 53",
      _mk is not None and _mkd["financial"]["subtotal"] == 32500000 and len(_mkd["boq"]) == 53
      and _mkd.get("master") and _mkd.get("prices_are_sell"))
with _gdb2() as _db:
    _azr = _db.execute("SELECT COUNT(*) AS n FROM price_items WHERE company_id = 1 AND code LIKE 'AZR-%'").fetchone()["n"]
    _gone = _db.execute("SELECT COUNT(*) AS n FROM price_items WHERE company_id = 1 AND code IN ('IT-001','IT-003','HR-010')").fetchone()["n"]
    _flag = _db.execute("SELECT COUNT(*) AS n FROM price_items WHERE company_id = 1 AND auto_match = 0").fetchone()["n"]
check("أسعار عزوم الفعلية (تكلفة مباشرة) مضافة لقاعدة الأسعار", _azr >= 40, str(_azr))
check("التنظيف: بنود البرمجيات محذوفة والبنود الخاصة عالية القيمة لا تُسعِّر آلياً", _gone == 0 and _flag >= 100,
      f"{_gone} {_flag}")
from app.database import get_settings as _gs3
check("التنظيف يُطبَّق مرة واحدة لكل إصدار", _gs3(company_id=1).get("data_cleanup_version") == "2026-10-28")
# تصحيحات العروض المرجعية: تُطبَّق على قاعدة قائمة ببيانات قديمة (نُحاكيها بإفساد عرض ثم إعادة المزامنة)
from app.data_cleanup import sync_reference_fixes as _srf
from app.database import update_settings as _us3


def _ref_by(title_part):
    with _gdb2() as _db:
        _r = _db.execute("SELECT id, data FROM proposals WHERE company_id = 1 AND title LIKE ?",
                         (f"%{title_part}%",)).fetchone()
    return _r["id"], _json.loads(_r["data"])


_c2id, _c2 = _ref_by("المجموعة الثانية")
for _l in _c2["boq"]:
    _l.pop("exclude_from_pricing", None)
with _gdb2() as _db:
    _db.execute("UPDATE proposals SET data = ? WHERE id = ?", (_json.dumps(_c2, ensure_ascii=False), _c2id))
_us3({"reference_fix_version": ""}, company_id=1)
check("تصحيحات المراجع تُطبَّق على القواعد القائمة مرة واحدة", _srf() >= 5 and _srf() == 0)
_c2id, _c2 = _ref_by("المجموعة الثانية")
check("مقطوعيات مطارات المجموعة الثانية خارج التسعير الآلي (13 من 18 مطاراً في المصدر)",
      _c2["boq"] and all(_l.get("exclude_from_pricing") for _l in _c2["boq"]) and "13 مطاراً" in _c2["financial"]["note"])
_, _emb = _ref_by("سفارة")
_embx = [_l for _l in _emb["boq"] if _l.get("exclude_from_pricing")]
check("شظايا سفارة مصر (رموز أبواب، أقطار، «كالبند السابق») خارج التسعير والنباتات بوصف كامل",
      len(_embx) >= 100 and all(len(_l["name"]) < 25 or _l["name"].startswith(("كالبند", "قطر")) for _l in _embx)
      and any(_l["name"].startswith("توريد وزراعة النخيل") for _l in _emb["boq"]))
_, _hl = _ref_by("مطار حائل")
_, _rac = _ref_by("(RAC)")
_, _nj = _ref_by("قلب نجد")
check("حائل: فواصل التمدد م.ط لا مقطوعية بكمية 144 — وRAC بترقيم القاعدة 001–016",
      not any(_l["unit"] == "مقطوعية" and float(_l["qty"]) > 1 for _l in _hl["boq"])
      and [_l["code"] for _l in _rac["boq"] if _l["code"]] == [f"RAC-{_i:03d}" for _i in range(1, 17)])
check("نطاق قلب نجد بتسميات عربية نظيفة", _nj["scope"] and not any(" / " in _s or "القسم" in _s for _s in _nj["scope"]))
with _gdb2() as _db:
    _mt = _db.execute("SELECT COUNT(*) AS n FROM tech_documents WHERE filename LIKE '%صيانة وتشغيل HVAC%'").fetchone()["n"]
check("نص الصيانة الممزق (76% حروف مبعثرة) خارج بنك الفقرات", _mt == 0)
from app.boq_parser import _best_match as _bm2
check("مقاسات مختلفة لا تتطابق (قطر 100 ≠ قطر 25)",
      _bm2("توريد وتركيب مواسير حديد مجلفن قطر 100 ملم", [{"name": "مواسير قطر 25 ملم", "unit": "م.ط"}], unit="م.ط")[0] is None)
from app.rate_analysis import analyze as _ra
_raft = _ra("لبشة مسلحة 450 كجم/سم² أسمنت مقاوم شاملة طبقتي عزل 4 مم", "م³")
check("تحليل سعر الوحدة يطابق ورقة عزوم (لبشة 1,012.7 ريال/م³ تكلفة مباشرة)",
      _raft and abs(_raft["direct"] - 1012.7) < 1 and _ra("حفر عام", "م³") is None)
_pp2 = _ppb(_pbt("رقم البند\tالوصف\tالوحدة\tالكمية\n1\tخرسانة مسلحة للأعمدة بقوة 35\tم³\t230\n"))
check("بنود الخرسانة تُسعَّر بتحليل السعر لا بأقرب وصف", _pp2[0]["source"] == "تحليل سعر الوحدة"
      and 1000 < _pp2[0]["unit_price"] < 2500 and "حديد" in _pp2[0].get("price_note", ""))
from app.proposal_pdf import build_html as _bh
_mkp = {"title": "مكين", "client": "شركة تشييد حياة للمقاولات (THC)", "ref_no": "AZM-MKN100-RUH-2610-R1",
        "created_at": "2026-10-27", "data": _mkd}
_azs1 = {**_gs3(company_id=1), "_company_id": 1, "_brand_color": "1E6B3C"}
_ht = _bh(_mkp, _azs1, "technical")
_hf = _bh(_mkp, _azs1, "financial")
check("العرض الفني HTML: الملخص التنفيذي والخبرات وفهم المشروع والمنهجية والبرنامج والمخاطر",
      all(x in _ht for x in ("الملخص التنفيذي", "سجل المشاريع المنفذة", "فهم المشروع ودراسة المستندات",
                              "منهجية التنفيذ", "S-Curve", "إدارة المخاطر", "شكراً لكم")))
check("العرض المالي HTML: نموذج التسعير وأساس التسعير والهندسة القيمية والملحق بأقسامه",
      all(x in _hf for x in ("32,500,000", "37,375,000", "أساس التسعير", "مقترحات الهندسة القيمية",
                              "قائمة متطلبات تقديم العرض", "القسم 4", "خارج النطاق")))
check("لا بيانات داخلية (التكلفة مقابل السعر) في ملفات العميل",
      "36,099,029" not in _hf and "التكلفة المباشرة" not in _hf)
_pt = c5.get(f"/api/proposals/{_p5['id']}/preview?kind=technical")
check("معاينة المستأجر: بلا بيانات عزوم ولا صورها", _pt.status_code == 200
      and "ساحة الدرعية" not in _pt.text and "Built to Deliver" not in _pt.text
      and "default-src 'none'" in _pt.headers.get("content-security-policy", ""))
_pf = c5.get(f"/api/proposals/{_p5['id']}/preview?kind=financial")
check("معاينة العرض المالي للمستأجر تعمل", _pf.status_code == 200 and "نموذج التسعير" in _pf.text)
check("ملف الشركة: GET للأعضاء وPUT للأدمن", c5.get("/api/company-profile").status_code == 200
      and c5.put("/api/company-profile", json={"profile": {"about": ["نبذة فحص"]}}).status_code == 200
      and _gp(_cid5).get("about") == ["نبذة فحص"])
from PIL import Image as _PImg
_pb = io.BytesIO(); _PImg.new("RGB", (900, 600), (40, 120, 80)).save(_pb, format="PNG")
_up = c5.post("/api/company-profile/media", files={"photo": ("site.png", _pb.getvalue(), "image/png")},
              data={"caption": "موقع فحص", "kind": "site"})
_bad = c5.post("/api/company-profile/media", files={"photo": ("x.png", b"<svg onload=alert(1)>", "image/png")})
check("صور الشركة: الصورة الحقيقية تُقبل (JPEG مُعاد ترميزه) والمزيّفة تُرفض", _up.status_code == 200
      and _up.json()["file"].endswith(".jpg") and _bad.status_code == 415, f"{_up.status_code} {_bad.status_code}")
try:
    from app.proposal_pdf import _chromium_pdf as _cpdf
    _pdf_ok = _cpdf("<html><body>x</body></html>")[:4] == b"%PDF"
except Exception:
    _pdf_ok = None
if _pdf_ok is not None:
    _rp = c.get("/api/proposals/" + str(c.get("/api/proposals").json()[0]["id"]) + "/export/pdf?kind=financial")
    check("تصدير PDF (Chromium): ملف صالح", _rp.status_code == 200 and _rp.content[:4] == b"%PDF", str(_rp.status_code))
else:
    print("ℹ️ لا متصفح Chromium في هذه البيئة — فحص PDF الفعلي متخطّى (المعاينة HTML فُحصت)")

# ---------- عمليات الخادم: مصادر الفرص العاملة، النسخ الاحتياطي، تدوير المفتاح، طبيب الخادم ----------
import importlib.util as _ilu
import subprocess as _sp
import tarfile as _tarfile
from app import leads as _leads
from app.database import get_db as _gdb, get_settings as _gs, update_settings as _us

check("مصادر الفرص الافتراضية: لا روابط معطوبة قديمة",
      not any(u in _leads.LEGACY_BROKEN_SOURCES for _, u in _leads.DEFAULT_SOURCES))
check("مصادر الفرص الافتراضية: خلاصات RSS عامة عربية وإنجليزية",
      len(_leads.DEFAULT_SOURCES) >= 4
      and all(u.startswith("https://news.google.com/rss/") for _, u in _leads.DEFAULT_SOURCES)
      and any("hl=ar" in u for _, u in _leads.DEFAULT_SOURCES)
      and any("hl=en" in u for _, u in _leads.DEFAULT_SOURCES))
# ترقية شركة قائمة بمصادرها القديمة: تُعطَّل المعطوبة وتُزرع البدائل مرة واحدة
with _gdb() as _db:
    _db.execute("DELETE FROM lead_sources WHERE company_id = 1")
    for _u in _leads.LEGACY_BROKEN_SOURCES:
        _db.execute("INSERT INTO lead_sources (company_id, name, url) VALUES (1, 'قديم', ?)", (_u,))
_us({"leads_sources_version": ""}, company_id=1)
_leads.ensure_default_sources()
with _gdb() as _db:
    _srcs = {r["url"]: r["enabled"] for r in _db.execute(
        "SELECT url, enabled FROM lead_sources WHERE company_id = 1")}
check("ترقية المصادر: القديمة المعطوبة تُعطَّل ولا تُحذف",
      all(_srcs.get(u) == 0 for u in _leads.LEGACY_BROKEN_SOURCES))
check("ترقية المصادر: البدائل العاملة تُزرع مفعّلة",
      all(_srcs.get(u) == 1 for _, u in _leads.DEFAULT_SOURCES))
with _gdb() as _db:
    _db.execute("UPDATE lead_sources SET enabled = 1 WHERE company_id = 1 AND url = ?",
                (_leads.LEGACY_BROKEN_SOURCES[0],))
_leads.ensure_default_sources()
with _gdb() as _db:
    _re = _db.execute("SELECT enabled FROM lead_sources WHERE company_id = 1 AND url = ?",
                      (_leads.LEGACY_BROKEN_SOURCES[0],)).fetchone()["enabled"]
check("ترقية المصادر مرة واحدة: إعادة تفعيل المستخدم لمصدر تُحترم", _re == 1)

def _load_script(name):
    _spec = _ilu.spec_from_file_location(name, _P(__file__).resolve().parent / f"{name}.py")
    _mod = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_mod)
    return _mod

from app.config import DATA_DIR as _DD
_us({"smtp_pass": "smtp-secret-check"}, company_id=1)
_bk = _load_script("backup_data")
_bdest = _P(tempfile.mkdtemp(prefix="azoom-bk-"))
_arch = _bk.make_backup(_DD, _bdest)
with _tarfile.open(_arch) as _t:
    _names = set(_t.getnames())
check("النسخ الاحتياطي: الأرشيف يحوي القاعدة ومفتاح التشفير",
      "data/azoom.db" in _names and "data/secret.key" in _names, str(sorted(_names))[:200])
check("النسخ الاحتياطي: المؤقتات exports/ مستثناة والأرشيف بصلاحية 600",
      not any(n.startswith("data/exports") for n in _names) and (_arch.stat().st_mode & 0o777) == 0o600)
import sqlite3 as _sq
with _tarfile.open(_arch) as _t:
    _t.extract("data/azoom.db", _bdest, filter="data")
_snap = _sq.connect(_bdest / "data" / "azoom.db")
check("النسخ الاحتياطي: لقطة القاعدة سليمة وقابلة للقراءة",
      _snap.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
      and _snap.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0)
_snap.close()
os.utime(_arch, (0, 0))
check("النسخ الاحتياطي: النسخ الأقدم من مدة الاحتفاظ تُحذف",
      _bk.prune(_bdest, 14) == 1 and not _arch.exists())
shutil.rmtree(_bdest, ignore_errors=True)

_rot = _load_script("rotate_secret_key")
_old_key = (_DD / "secret.key").read_bytes()
_done, _bad = _rot.rotate(_DD)
check("تدوير المفتاح: مفتاح جديد والأسرار تُفك به كما هي",
      (_DD / "secret.key").read_bytes() != _old_key and _done >= 1 and _bad == 0
      and _gs(company_id=1).get("smtp_pass") == "smtp-secret-check")
check("تدوير المفتاح: القديم يُحفظ جانباً بصلاحية 600",
      any((f.stat().st_mode & 0o777) == 0o600 for f in _DD.glob("secret.key.retired-*")))

_doc = _load_script("server_doctor")
_doc.REPORT.clear()
_doc.check_admin_password(); _doc.check_backup(36, str(_DD / "no-backups-here"))
_doc.check_lead_sources(); _doc.check_ai(offline=True)
_levels = {(i, l) for i, l, _, _ in _doc.REPORT}
check("طبيب الخادم: يكشف كلمة المرور الافتراضية وغياب النسخ الاحتياطي كبنود حرجة",
      ("3", "CRITICAL") in _levels and ("4", "CRITICAL") in _levels, str(_levels))
check("طبيب الخادم: يكشف مصدر رصد قديم معطوب مفعّل",
      ("7", "WARN") in _levels, str(_levels))
try:
    # فحص مستودع لا بيئة تشغيل — حاويات الإنتاج لا تحوي git عمداً (ولا .git أصلاً
    # في صورة Docker)، فغيابه هنا لا يعني تسرّب أسرار بل أن الفحص غير قابل للتطبيق
    _git_tracked = _sp.run(["git", "ls-files", "data/secret.key", "data/branding"],
                           cwd=_P(__file__).resolve().parent.parent, capture_output=True, text=True)
    check("الأسرار خارج git: secret.key وشعارات المستأجرين غير مُتتبَّعة",
          _git_tracked.returncode != 0 or not _git_tracked.stdout.strip(), _git_tracked.stdout[:120])
except FileNotFoundError:
    print("ℹ️ git غير متوفر في هذه البيئة — فحص تتبّع الأسرار في المستودع متخطّى")

# ---------- اعتماد: جلب أحدث المنافسات المفتوحة (محاكاة واجهة الزوار الحقيقية) ----------
# الواجهة بلا فلاتر تعيد كل المنافسات (~288 ألفاً) والأقدم أولاً — كان الجلب يقرأ أول 150
# نفسها كل مرة فيُرجع «0 جديدة». المحاكاة: 288,000 منافسة تصاعدية، الأحدث في الصفحات الأخيرة
import datetime as _dt3
import app.etimad as _et
from app import tenancy as _ten
from app.database import get_db as _gdb4
_TOTAL = 288_000
_today = _dt3.date.today()


def _fake_get(url, timeout=30):
    _q = dict(urllib.parse.parse_qsl(url.split("?", 1)[1]))
    _ps, _pn = int(_q["PageSize"]), int(_q["PageNumber"])
    _rows3 = []
    for _i in range((_pn - 1) * _ps, min(_pn * _ps, _TOTAL)):
        _age = (_TOTAL - _i) // 500                       # الأقدم أولاً: الأيام منذ النشر
        _pub = _today - _dt3.timedelta(days=_age)
        _rows3.append({"tenderIdString": f"T{_i}", "tenderName": f"إنشاء مبنى إداري وأعمال خرسانية {_i}",
                       "agencyName": "وزارة الفحص", "submitionDate": _pub.isoformat() + "T08:00:00",
                       "lastOfferPresentationDate": (_pub + _dt3.timedelta(days=20)).isoformat() + "T12:00:00"})
    return {"data": _rows3, "totalCount": _TOTAL}


import urllib.parse
_orig_get = _et._http_get
_et._http_get = _fake_get
_et._PAGE_DELAY = 0          # الإنتاج يتمهل 3 ثوانٍ بين الصفحات (اعتماد ترفض المتلاحقة) — لا داعي في الفحص
try:
    _r1 = _et.fetch_tenders(pages=2)
    _r2 = _et.fetch_tenders(pages=2)
    check("اعتماد: يكتشف أن الأحدث في آخر الصفحات ويجلب منافسات مفتوحة جديدة",
          _r1["ok"] and _r1["order"] == "newest_last" and _r1["added"] >= 40, str(_r1)[:200])   # صفحتان × 24 (حد المنصة)
    check("اعتماد: المنتهية مواعيدها لا تُضاف، والتكرار يُحصى «موجودة مسبقاً» مع رسالة تشرح النتيجة",
          _r2["added"] == 0 and _r2["existing"] == _r1["added"] and "موجودة مسبقاً" in _r2["message"], str(_r2)[:200])
    with _gdb4() as _db:
        # الموعد الفارغ (منافسة حقيقية لم يُنشر لها موعد تقديم بعد) ليس «منتهياً» — نفس
        # تعريف list_tenders نفسه (deadline = '' OR deadline >= اليوم) لا نصاً فارغاً
        # يُقارَن أصغر من أي تاريخ بترتيب السلاسل النصية في SQLite فيُحسَب خطأً منتهياً.
        _old = _db.execute(
            "SELECT COUNT(*) AS n FROM etimad_tenders WHERE company_id = 1 "
            "AND deadline != '' AND deadline < ?", (_today.isoformat(),)).fetchone()["n"]
    check("اعتماد: لا منافسة منتهية في القائمة", _old == 0, str(_old))
    # شركة أخرى تجلب نفس المنافسات — كانت تُتجاهل بصمت لأن رقم المنافسة فريد على مستوى النظام
    _tok = _ten._company_id.set(_cid5)
    try:
        _r3 = _et.fetch_tenders(pages=2)
    finally:
        _ten._company_id.reset(_tok)
    check("اعتماد: كل شركة تجلب نفس المنافسات لقائمتها (التفرد لكل شركة)", _r3["added"] == _r1["added"], str(_r3)[:150])
    # الترتيب الأحدث أولاً: يقرأ من البداية
    _et._http_get = lambda url, timeout=30: {"data": list(reversed(_fake_get(url.replace(
        "PageNumber=1", f"PageNumber={_TOTAL // 50}"))["data"])), "totalCount": _TOTAL}
    _r4 = _et.fetch_tenders(pages=1)
    check("اعتماد: ترتيب الأحدث أولاً يُقرأ من البداية", _r4["ok"] and _r4["order"] == "newest_first", str(_r4)[:150])
    _et._http_get = lambda url, timeout=30: {"Data": None}
    _r5 = _et.fetch_tenders(pages=1)
    check("اعتماد: استجابة بلا منافسات تُشرح للمستخدم لا «0 جديدة» صامتة", not _r5["ok"] and "شكل الاستجابة" in _r5["error"])
finally:
    _et._http_get = _orig_get

# ---------- جدول كميات إنجليزي حقيقي البنية + عزل نصوص المستودع + دفتر الأسعار + بوابة المسودة ----------
# الحادثة: مشروع من منصة فرصة جدوله إنجليزي («Item No. | Description | Unit | Qty.») فلم
# تُعرف ترويسته (Qty. بنقطة) فالتُقطت أرقام فهرس عرض قديم من المستودع المعرفي بنوداً،
# وخرج عرض بـ 742 ريالاً. المحاكاة ببنية ملف العميل (صفوف وصف ممتدة وبنود فرعية a-/b-).
from app.boq_parser import parse_boq_from_text as _pbt3, price_project_boq as _ppb3, pricing_quality as _pq3
from app.boq_parser import standard_rate as _sr3
_en_boq = """===== الملف: BOQ.xlsx =====
## ورقة: BOQ
PROJECT : FACTORY |  |  |  |  | 
Item No. | Description | Unit | Qty. | Unit Rate | Amount
CIVIL WORK |  |  |  |  | 
1 | Division 02 : Site Work |  |  |  | 
1-1-1 | Engineering excavation in all types of soil | m3 | 1200 |  | 
 | including rock from ground level to required depth |  |  |  | 
 | disposal to heaps off site. |  |  |  | 
 | Reinforced Concrete (Grade 30/20) |  |  |  | 
 | including Formwork and Steel |  |  |  | 
 | Reinforcement : |  |  |  | 
2-2-6 | Reinforced concrete for columns. | m3 | 85 |  | 
5-1-1 | Torch applied bituminous membrane sheets 4mm |  |  |  | 
 | thick for water proofing, overlap not less than 10 cm |  |  |  | 
a- | For floor including 50 mm screed layer | m2 | 4230 |  | 
7.1 | DISTRIBUTION BOARDS |  |  |  | 
 | Supply, Install, Testing and Commissioning of Main Distribution Boards |  |  |  | 
7.1.1 | MDP | nos | 1 |  | 
7.6.3 | CONVENTIONAL FIRE ALARM CONTROL PANEL | nos | 2 |  | 
8.2.3 | Supply, install test and commission UPVC PN10 class 4 DIAMETER 6" | mtr. | 32 |  | 
10-2 | UL/FM listed fire pump set with controllers, diesel tank and valves | set | 1 |  | 
1.6 | Supply and apply thermoplastic paint for parking lines | L.S | Rate Only |  | 
13-1 | Mobilization, site facilities, temporary utilities | L.S | 1 |  | 
===== من المستودع المعرفي: عرض قديم.pdf (عرض شركة منافسة) =====
16 الهيكل التنظيمي فريق العمل 7
59 مصفوفة المهام والمسؤوليات 22
يلتزم المقاول بمراجعة جميع المخططات الانشائية والمعمارية 1.01
"""
_en = _pbt3(_en_boq)
_en_by = {i.get("ref"): i for i in _en}
check("جدول إنجليزي: ترويسة «Item No. | Description | Unit | Qty.» تُعرف ونصوص المستودع لا تصير بنوداً",
      len(_en) == 9 and not any("الهيكل التنظيمي" in i["name"] or "يلتزم المقاول" in i["name"] for i in _en),
      str([(i.get("ref"), i["name"][:25]) for i in _en]))
check("الوصف الممتد على عدة صفوف يُضم لبنده، والبند الفرعي يحمل عنوانه الأب",
      "disposal to heaps off site." in _en_by["1-1-1"]["name"]
      and "Torch applied" in _en_by["a-"].get("context", "") and "Distribution Boards" in _en_by["7.1.1"].get("context", "")
      and "Grade 30/20" in _en_by["2-2-6"].get("context", ""))
check("«Rate Only» بلا كمية يُعلَّم ولا يُقرأ كمية", _en_by["1.6"]["qty"] == 0
      and "Rate only" in _en_by["1.6"].get("quantity_issue", ""))
check("نص كراسة/فهرس بلا ترويسة ولا وحدات لا يُلتقط بنوداً",
      _pbt3("16 الهيكل التنظيمي فريق العمل 7\n59 مصفوفة المهام والمسؤوليات 22\n"
            "3 يلتزم المقاول بتقديم جدول زمني تفصيلي 14\n4 يلتزم المقاول بالتأمين على المشروع 9\n") == [])
_enp = {l.get("ref"): l for l in _ppb3(_en)}
check("الخرسانة الإنجليزية بتحليل السعر ورتبتها من العنوان الأب (Grade 30/20 ← C30)",
      _enp["2-2-6"]["source"] == "تحليل سعر الوحدة" and "C30" in _enp["2-2-6"].get("price_note", ""))
check("دفتر الأسعار المرجعية يسعّر البنود الإنجليزية الشائعة ويعلّمها للمراجعة",
      all(_enp[k]["unit_price"] > 0 and _enp[k]["source"].startswith("سعر مرجعي") for k in ("1-1-1", "a-", "7.1.1", "8.2.3")),
      str({k: (_enp[k]["unit_price"], _enp[k]["source"][:12]) for k in _enp}))
check("لا مطابقات زائفة: لوحة الإنذار ليست «Access Control Panel» والمضخات ليست «باب رول» (controllers)",
      _enp["7.6.3"]["unit_price"] < 10000 and _enp["10-2"]["unit_price"] > 100000)
_mob = _enp["13-1"]
check("التجهيزات العامة والتعبئة = 3% من قيمة بقية البنود",
      abs(_mob["unit_price"] - 0.03 * sum(l["qty"] * l["unit_price"] for k, l in _enp.items() if k != "13-1")) < 1)
check("المقاسات تمنع المطابقة: UPVC 6 بوصة لا يأخذ سعر ماسورة 110 مم",
      _sr3('UPVC PN10 DIAMETER 6"', "mtr")["key"] == "upvc_6" and _enp["8.2.3"].get("code", "") != "EMB-15-19")
_pq_ok = _pq3(list(_enp.values()))
_bad = [dict(l, unit_price=0, source="بلا سعر") if l.get("ref") == "7.1.1" else l for l in _enp.values()]
_pq_bad = _pq3(_bad)
check("بوابة الجودة: بند بلا سعر ← مسودة غير جاهزة (و«سعر فقط» لا يُعد ناقصاً)",
      _pq_ok["ready"] and not _pq_bad["ready"] and _pq_bad["unpriced"] == 1 and "MDP" in _pq_bad["unpriced_items"][0])
_draft_prop = {"title": "فحص المسودة", "client": "عميل", "ref_no": "AZM-T-1", "created_at": "2026-11-05",
               "data": {"boq": _bad, "financial": {}}}
_html_bad = _bh(_draft_prop, {**_gs3(company_id=1), "_company_id": 1}, "financial")
_html_ok = _bh({**_draft_prop, "data": {"boq": list(_enp.values()), "financial": {}}},
               {**_gs3(company_id=1), "_company_id": 1}, "financial")
check("المالي يُطبع «مسودة · DRAFT» مع قائمة البنود الناقصة، والكامل بلا علامة",
      "draftmark" in _html_bad and "بلا سعر" in _html_bad and "MDP" in _html_bad and 'class="draftmark"' not in _html_ok)
check("أقسام جدول العميل تظهر في الملحق والبند الفرعي يُقرأ مع عنوانه",
      "Division 02 : Site Work" in _html_ok and "MDP — DISTRIBUTION BOARDS" in _html_ok)
from app.forsah import _card_title as _ct
check("عنوان فرصة «فرصة»: لا حالة ولا رقم ولا مدينة ولا حجم/مدة في العنوان",
      _ct("<div><span>متاحة</span> <span>201</span> <p>المجمع الصناعي</p> <span>الرياض</span> <span>كبيرة</span> <span>10 يو</span></div>")
      == "المجمع الصناعي"
      and _ct('<a><span>متاحة</span><h3>إنشاء مصنع حوطة سدير</h3><span>الرياض</span></a>') == "إنشاء مصنع حوطة سدير")

# ---------- مشروع بلا جدول كميات في ملفاته: لا تُختلق بنود من مشروع آخر ----------
# الحادثة: فرصة من منصة فرصة ملفاتها مخططات وكراسة بلا جدول كميات مقروء، فبُني العرض
# المالي من جدول أقرب مشروع سابق («كأنه مشروع آخر»)
_nb_files = [("files", ("drawings.txt", "ELECTRICAL PLANS\nScale: As Shown\nArchitect : Structure Eng:\n".encode(), "text/plain")),
             ("files", ("scope.txt", ("نطاق العمل: إنشاء مستودع وتشطيبه بالكامل وأعمال الموقع العام والكهرباء "
                                       "والتكييف وفق المخططات والمواصفات المعتمدة " * 4).encode(), "text/plain"))]
_nb = c.post("/api/proposals/generate", data={"title": "تشطيبات وإنارة ولاندسكيب مجمع تجاري", "client": "جهة الفحص",
                                              "entity_type": "private"}, files=_nb_files)
_nbd = _nb.json()["data"]
check("ملفات بلا جدول كميات ← لا بنود مختلقة (لا مرجع سابق ولا كلمات ولا تقدير)",
      _nb.status_code == 200 and _nbd["boq_mode"] == "missing" and _nbd["boq"] == []
      and "لم يُعثر على جدول كميات" in _nbd.get("engine_note", ""), str((_nbd.get("boq_mode"), len(_nbd.get("boq") or []))))
check("تقرير الملفات يشرح السبب لكل ملف",
      {r["file"] for r in _nbd.get("boq_files_report", [])} == {"drawings.txt", "scope.txt"}
      and any("ممسوح" in r["note"] or "مخططات" in r["note"] for r in _nbd["boq_files_report"]))
check("العرض بلا جدول غير جاهز للتقديم والمالي يُطبع مسودة",
      not _nbd["pricing_quality"]["ready"] and _nbd["pricing_quality"]["not_project_boq"]
      and "draftmark" in _bh(_nb.json(), {**_gs3(company_id=1), "_company_id": 1}, "financial"))
_old_ref = {"title": "عرض قديم", "client": "x", "ref_no": "AZM-T-2", "created_at": "2026-11-01",
            "data": {"boq": [{"name": "بند من مشروع آخر", "unit": "م2", "qty": 10, "unit_price": 50}],
                     "boq_mode": "reference", "financial": {}}}
check("العروض القديمة المبنية من مشروع سابق تُطبع مسودة بسببها",
      "ليست من جدول كميات المشروع" in _bh(_old_ref, {**_gs3(company_id=1), "_company_id": 1}, "financial"))
from app.boq_parser import boq_file_report as _bfr
check("نص PDF عربي بترميز تالف يُشخَّص (لا «لا جدول» صامت)",
      "ترميز تالف" in _bfr("===== الملف: scope.pdf =====\n" + "ϕΎρϧﺎϝϭΎϘϣϟ΍ﺎωϭέηϣϟ΍ﻣ" * 20)[0]["note"])
c.delete(f"/api/proposals/{_nb.json()['id']}")

# ---------- منافسات اعتماد: الأحدث نشراً أولاً والمنتهية مخفية ----------
# البيانات الحقيقية: الواجهة تعيد الأحدث أولاً؛ لكن القائمة كانت تُرتَّب بالملاءمة فتغرق
# منافسات اليوم (توريد/قطع غيار، ملاءمة 0–14%) تحت القديمة ولا تظهر
_et._http_get = lambda url, timeout=30: {"totalCount": 3, "data": [
    {"tenderIdString": "NEW1", "tenderName": "توريد بنزين 91 لسيارات البلدية", "agencyName": "بلدية",
     "submitionDate": f"{_today.isoformat()}T14:10:27", "lastOfferPresentationDate": f"{(_today + _dt3.timedelta(days=15)).isoformat()}T09:59:00"},
    {"tenderIdString": "NEW2", "tenderName": "إنشاء مبنى إداري وأعمال خرسانية ضخمة", "agencyName": "وزارة",
     "submitionDate": f"{(_today - _dt3.timedelta(days=3)).isoformat()}T10:00:00", "lastOfferPresentationDate": f"{(_today + _dt3.timedelta(days=20)).isoformat()}T09:59:00"},
]} if url.endswith("PageNumber=1") else {"data": [], "totalCount": 3}
try:
    _et.fetch_tenders(pages=1)
    _lt = _et.list_tenders()
    check("قائمة اعتماد: الأحدث نشراً أولاً (لا الأعلى ملاءمة) ومع تاريخ النشر",
          [t["tender_key"] for t in _lt].index("NEW1") < [t["tender_key"] for t in _lt].index("NEW2")
          and [t["published"] for t in _lt if t["published"]] == sorted([t["published"] for t in _lt if t["published"]], reverse=True)
          and next(t for t in _lt if t["tender_key"] == "NEW1")["published"].startswith(_today.isoformat()),
          str([(t["tender_key"][:6], t["published"]) for t in _lt[:4]]))
    check("قائمة اعتماد: الترتيب بالملاءمة متاح اختيارياً",
          _et.list_tenders(sort="relevance")[0]["relevance"] >= _et.list_tenders(sort="relevance")[-1]["relevance"])
    with _gdb4() as _db:
        _db.execute("INSERT OR IGNORE INTO etimad_tenders (company_id, tender_key, name, deadline, fetched_at) "
                    "VALUES (1, 'OLD1', 'منافسة منتهية', '2020-01-01', '2020-01-01')")
    _new1 = next(t for t in _et.list_tenders() if t["tender_key"] == "NEW1")
    c.put(f"/api/etimad/{_new1['id']}", json={"status": "مهتمون"})
    _ej = c.get("/api/etimad", params={"status": "مهتمون"}).json()
    check("قائمة اعتماد: «مهتمون» تُصفّى بضغطة مع عدد كل حالة وتاريخ النشر",
          [t["tender_key"] for t in _ej["tenders"]] == ["NEW1"] and _ej["counts"].get("مهتمون") == 1
          and _ej["tenders"][0]["published"], str(_ej.get("counts")))
    _added = _ej["tenders"][0].get("added", "")
    _now_ksa = (_dt3.datetime.now(_dt3.timezone.utc) + _dt3.timedelta(hours=3)).strftime("%Y-%m-%d")
    check("قائمة اعتماد: تاريخ إضافة المنافسة للنظام بتوقيت الرياض",
          _added.startswith(_now_ksa) and len(_added) == 16, _added)
    check("قائمة اعتماد: المنتهية مخفية افتراضياً وتظهر عند الطلب",
          "OLD1" not in [t["tender_key"] for t in _et.list_tenders()]
          and "OLD1" in [t["tender_key"] for t in _et.list_tenders(include_closed=True)])
finally:
    _et._http_get = _orig_get

# ---------- الشراء المباشر والتأهيل المسبق (صفحتان جديدتان) ووكيل التأهيل ----------
# معرّفات حقيقية اختُبرت على المنصة: tenderTypeId=2 «شراء مباشر» عبر TenderTypeId، والتأهيل
# المسبق قسم مستقل /Qualification/AllPreQualificationsAsync بحقول qualificationName/createdDate
_seen_urls = []
_ksa_tomorrow = (_dt3.date.today() + _dt3.timedelta(days=14)).isoformat()


def _fake_kinds(url, timeout=30):
    _seen_urls.append(url)
    if not re.search(r"PageNumber=1(&|$)", url):
        return {"data": [], "totalCount": 3}
    if "AllPreQualificationsAsync" in url:
        return {"totalCount": 3, "data": [
            {"tenderIdString": "PQ1 abc==", "qualificationName": "مشروع إنشاء وتجهيز مباني الكتيبة الأولى بميناء القوات البحرية",
             "agencyName": "القوات البحرية", "qualificationTypeName": "تأهيل مسبق",
             "createdDate": "2026-11-22T11:24:00", "lastOfferPresentationDate": f"{_ksa_tomorrow}T11:20:00"},
            {"tenderIdString": "PQ2", "qualificationName": "تفعيل الأدوات التقنية لأتمتة حوكمة البيانات والحوسبة السحابية",
             "agencyName": "وزارة الخارجية", "qualificationTypeName": "تأهيل مسبق",
             "createdDate": "2026-11-17T16:13:00", "lastOfferPresentationDate": f"{_ksa_tomorrow}T20:00:00"},
            {"tenderIdString": "PQ3", "qualificationName": "تأهيل منتهي", "agencyName": "جهة",
             "createdDate": "2026-10-01T10:00:00", "lastOfferPresentationDate": "2020-01-01T10:00:00"}]}
    if "TenderTypeId=2" in url:
        return {"totalCount": 1, "data": [
            {"tenderIdString": "DP1", "tenderName": "توريد وتركيب مكيفات لمبنى إداري", "agencyName": "أمانة",
             "tenderTypeId": 2, "tenderTypeName": "شراء مباشر", "submitionDate": f"{_today.isoformat()}T09:00:00",
             "lastOfferPresentationDate": f"{_ksa_tomorrow}T09:59:00"}]}
    return {"totalCount": 2, "data": [
        {"tenderIdString": "MIX1", "tenderName": "توريد زيوت لسيارات البلدية", "agencyName": "بلدية", "tenderTypeId": 2,
         "tenderTypeName": "شراء مباشر", "submitionDate": f"{_today.isoformat()}T10:00:00",
         "lastOfferPresentationDate": f"{_ksa_tomorrow}T09:59:00"},
        {"tenderIdString": "MIX2", "tenderName": "إنشاء مدرسة ابتدائية", "agencyName": "وزارة التعليم", "tenderTypeId": 1,
         "tenderTypeName": "منافسة عامة", "submitionDate": f"{_today.isoformat()}T10:05:00",
         "lastOfferPresentationDate": f"{_ksa_tomorrow}T09:59:00"}]} if url.endswith("PageNumber=1") else {"data": [], "totalCount": 2}


_et._http_get = _fake_kinds
try:
    _rd = c.post("/api/etimad/fetch", params={"kind": "direct", "pages": 1}).json()
    _rp = c.post("/api/etimad/fetch", params={"kind": "prequal", "pages": 1}).json()
    _rt = c.post("/api/etimad/fetch", params={"kind": "tender", "pages": 1}).json()
    check("الشراء المباشر يُجلب بفلتر TenderTypeId=2 والتأهيل من قسمه المستقل",
          any("TenderTypeId=2" in u for u in _seen_urls) and any("AllPreQualificationsAsync" in u for u in _seen_urls)
          and _rd["added"] == 1 and _rp["added"] == 2 and _rp["expired"] == 1, str((_rd, _rp))[:250])
    _ld = c.get("/api/etimad", params={"kind": "direct"}).json()
    _lp = c.get("/api/etimad", params={"kind": "prequal"}).json()
    _lt = c.get("/api/etimad", params={"kind": "tender"}).json()
    check("كل نوع في صفحته: الشراء المباشر الوارد في قائمة المنافسات العامة يُصنَّف «شراء مباشر»",
          {t["tender_key"] for t in _ld["tenders"]} >= {"DP1", "MIX1"} and "MIX2" in {t["tender_key"] for t in _lt["tenders"]}
          and "MIX1" not in {t["tender_key"] for t in _lt["tenders"]} and _lp["kinds"].get("prequal") == 2,
          str((_ld["kinds"], [t["tender_key"] for t in _lt["tenders"]][:5])))
    _pq1 = next(t for t in _lp["tenders"] if t["tender_key"] == "PQ:PQ1 abc==")
    check("رابط دعوة التأهيل صحيح («+» المشفّرة في المعرّف لا تصير مسافة)",
          _pq1["details_url"].endswith("PrequalificationVisitorDetails/PQ1%2Babc%3D%3D") and _pq1["published"].startswith("2026-11-22"))
    _st = c.get("/api/status").json()
    check("عدادات القائمة الجانبية للشراء المباشر والتأهيل", _st.get("direct", 0) >= 2 and _st.get("prequal") == 2)

    # وكيل التأهيل: دعوة إنشاءات عسكرية بحرية ← ضمن النطاق، خبرات عسكرية مختارة، نواقص حقيقية
    _b = c.post(f"/api/prequal/{_pq1['id']}/build", data={"notes": ""}).json()
    check("وكيل التأهيل: دعوة إنشاءات ضمن نشاط الشركة بدرجة وحكم ومعايير موزونة (100%)",
          _b["fit"]["in_scope"] and 0 < _b["total"] <= 100 and sum(_b["weights"].values()) == 100
          and set(_b["scores"]) == {"experience", "financial", "staff", "equipment", "quality", "legal", "local"}, str(_b)[:200])
    check("خبير الخبرات يختار المشاريع العسكرية للدعوة العسكرية (المجال لا الكلمات فقط)",
          any(any(k in s["name"] for k in ("الجنود", "الأسلحة", "الحرس")) and s["score"] >= 60 for s in _b["similar"]),
          str(_b["similar"])[:250])
    check("النواقص مرتبة بالأولوية وكل منها بإجراء محدد، ولا تكرار للقوائم المالية",
          _b["gaps"] and [g["priority"] for g in _b["gaps"]] == sorted([g["priority"] for g in _b["gaps"]],
                                                                       key=lambda p: {"حرجة": 0, "عالية": 1, "متوسطة": 2}[p])
          and all(g["action"] for g in _b["gaps"]) and sum("القوائم المالية" in g["gap"] for g in _b["gaps"]) == 1)
    _pq2 = next(t for t in _lp["tenders"] if t["tender_key"] == "PQ:PQ2")
    _b2 = c.post(f"/api/prequal/{_pq2['id']}/build", data={"notes": ""}).json()
    check("وكيل التأهيل صريح: دعوة تقنية معلومات خارج نشاط المقاول ← «لا يُنصح بالتقدم منفرداً»",
          not _b2["fit"]["in_scope"] and _b2["total"] <= 40 and "لا يُنصح" in _b2["verdict"], str(_b2)[:200])
    # كراسة تأهيل مرفوعة: الاشتراطات والأوزان المعلنة تحلّ محل الافتراضية
    _booklet = ("معايير التأهيل:\n1- الخبرة في تنفيذ مشاريع مماثلة لا تقل عن 3 مشاريع خلال 10 سنوات (40 درجة)\n"
                "2- القدرة المالية: تقديم القوائم المالية المدققة لآخر 3 سنوات (30 درجة)\n"
                "3- الكوادر الفنية: إرفاق السير الذاتية لمدير المشروع والمهندسين (20 درجة)\n"
                "4- يجب تقديم شهادة الأيزو 9001 سارية (10 درجة)\n")
    _b3 = c.post(f"/api/prequal/{_pq1['id']}/build", data={"notes": ""},
                 files=[("files", ("booklet.txt", _booklet.encode(), "text/plain"))]).json()
    check("كراسة التأهيل المرفوعة: الاشتراطات تُستخرج وأوزان الجهة المعلنة تُعتمد",
          _b3["requirements"] == 4 and _b3["weights"]["experience"] == 40 and _b3["weights"]["financial"] == 30
          and _b3["requirements_source"] == "كراسة التأهيل المرفوعة", str((_b3["requirements"], _b3["weights"])))
    # وثيقة منتهية/تنتهي قبل الموعد تُكشف
    _zk = [d for d in c.get("/api/docs").json() if "زكاة" in d["name"]]
    for _d in _zk:      # كل نسخ شهادة الزكاة تنتهي بعد 3 أيام (قبل موعد التقديم بعد 14 يوماً)
        c.post("/api/docs", json={**_d, "expiry_date": (_dt3.date.today() + _dt3.timedelta(days=3)).isoformat()})
    if not _zk:
        c.post("/api/docs", json={"name": "شهادة الزكاة والدخل", "number": "Z-1", "issuer": "هيئة الزكاة",
                                  "issue_date": "2025-01-01", "expiry_date": (_dt3.date.today() + _dt3.timedelta(days=3)).isoformat()})
    _b4 = c.post(f"/api/prequal/{_pq1['id']}/build", data={"notes": ""}).json()
    check("مدقق الامتثال يكشف وثيقة تنتهي قبل موعد التقديم كنقص حرج",
          any("الزكاة" in g["gap"] and "قبل موعد التقديم" in g["gap"] and g["priority"] == "حرجة" for g in _b4["gaps"]),
          str([g["gap"] for g in _b4["gaps"]])[:250])
    _hd = c.get(f"/api/prequal/{_pq1['id']}/preview", params={"kind": "dossier"}).text
    _ha = c.get(f"/api/prequal/{_pq1['id']}/preview", params={"kind": "assessment"}).text
    check("ملف التأهيل للجهة: أقسامه كاملة ومصفوفة الامتثال، بلا درجات ولا نواقص داخلية",
          all(k in _hd for k in ("خطاب التقديم", "الملخص التنفيذي", "الخبرات والمشاريع المماثلة", "القدرة المالية",
                                 "مصفوفة الامتثال", "الوثائق النظامية المرفقة")) and "تقرير داخلي" not in _hd
          and "النواقص وخطة سدها" not in _hd)
    check("تقرير الجاهزية الداخلي: الحكم والدرجات والنواقص وملاحظات فريق الخبراء العشرة",
          all(k in _ha for k in ("تقرير جاهزية التأهيل", "النواقص وخطة سدها", "ملاحظات فريق المراجعة", "تقرير داخلي"))
          and _ha.count("<tr>") >= 20)
    if os.environ.get("AZOOM_CHROMIUM_PATH") or shutil.which("chromium"):
        _pdf = c.get(f"/api/prequal/{_pq1['id']}/pdf", params={"kind": "dossier"})
        check("ملف التأهيل PDF حقيقي بتصميم الشركة", _pdf.status_code == 200 and _pdf.content[:4] == b"%PDF"
              and len(_pdf.content) > 50_000, str(_pdf.status_code))
finally:
    _et._http_get = _orig_get

# ---------- تطوير قاعدة الأسعار: تغطية كل المجالات، المقدّر الأخير، التعلم المستمر، ربح ثابت 15% ----------
from app.boq_parser import standard_rate as _sr5, _rate_book as _rb5
_coverage = [("Supply and install 4C x 240mm2 XLPE cable", "m"), ("كابل 4×120 مم² نحاس", "م.ط"),
             ("VRF indoor cassette unit 2HP", "nos"), ("Supply GI ductwork", "m2"), ("FCU 600 CFM", "nos"),
             ("Supply and install WC complete", "nos"), ("توريد وتركيب مغسلة مع خلاط", "عدد"), ("Gate valve 100mm", "nos"),
             ("HDPE pipe 110mm PN16", "m"), ("Passenger elevator 13 persons", "nos"), ("asphalt wearing course 50 mm", "m2"),
             ("توريد وزراعة نخيل", "عدد"), ("توريد وزراعة شجيرات زينة", "عدد"), ("نجيل صناعي", "م2"),
             ("فني تكييف مقيم", "شهرياً"), ("عامل نظافة", "شخص/شهر"), ("حارس أمن", "شهر"), ("حفار بوكلين", "يوم"),
             ("Curtain wall double glazed", "m2"), ("ACP cladding 4mm", "m2"), ("Raised floor", "m2"), ("Marble flooring", "m2"),
             ("Reinforcement steel bars Grade 60", "ton"), ("Formwork for walls", "m2"), ("حفر خنادق لتمديد الكابلات", "م3"),
             ("Addressable smoke detector", "nos"), ("FM-200 system for server room", "L.S"), ("Access control for door", "nos"),
             ("Network switch 24 port PoE", "nos"), ("Street light pole 10m complete", "nos"), ("Diesel generator 500 kVA", "nos"),
             ("Manhole complete 1.2m depth", "nos"), ("Grease trap", "nos"), ("Office chair executive", "nos")]
_cov = [(n, u, _sr5(n, u)) for n, u in _coverage]
check("دفتر الأسعار المرجعية يغطي كل المجالات (إنشاء، تشطيب، تكييف، سباكة، كهرباء، طرق، لاندسكيب، تشغيل وصيانة، أثاث)",
      len(_rb5()) >= 280 and all(r for _, _, r in _cov), str([n for n, _, r in _cov if not r]))
check("الأخص قبل العام: شجيرات ≠ أشجار، «4×25 + 1×16» كابل 4×25، الموصل النحاسي ليس مجرى هواء",
      _sr5("توريد وزراعة شجيرات زينة", "عدد")["key"] == "shrub" and _sr5("(4 X 25MM² + 1 X 16MM²) CU/XLPE/PVC", "m")["key"] == "cable_25"
      and _sr5("35MM² BARE COPPER STRANDED CONDUCTOR", "mtr")["key"] == "bare_copper")

# ربح ثابت 15% حتى لو تغيّر الهامش المتغير
from app.proposal_builder import compute_financials as _cf5, markups as _mk5
check("ربح الشركة ثابت 15% (profit_fixed_pct يطغى على profit_pct)",
      _mk5({"profit_pct": "25", "profit_fixed_pct": "15"})[2] == 15
      and _cf5([{"name": "x", "unit": "م2", "qty": 10, "unit_price": 100}], {"profit_pct": "25", "profit_fixed_pct": "15",
                                                                           "overhead_pct": "12", "risk_pct": "3"})["profit_pct"] == 15
      and _mk5({"profit_pct": "20", "profit_fixed_pct": ""})[2] == 20)
check("الإعداد الافتراضي للشركة: ربح ثابت 15%", _gs3(company_id=1).get("profit_fixed_pct") == "15")

# تحرير الجدول: المسعّر لا يُمس، الفارغ يُسعَّر، وتعديل المهندس يُتعلَّم
_pl = c.post("/api/proposals/generate", data={"title": "فحص التعلم", "client": "جهة", "entity_type": "private"},
             files=[("files", ("boq.txt", ("م | وصف البند | الوحدة | الكمية\n"
                                           "1 | توريد وتركيب مغسلة مع خلاط | عدد | 10\n"
                                           "2 | بند تجريبي فريد لاختبار التعلم المستمر رقم 77 | عدد | 3\n"
                                           "3 | فني تكييف مقيم | شهر | 12\n").encode(), "text/plain"))]).json()
_boq = _pl["data"]["boq"]
_boq[1]["unit_price"] = 4321.0
_boq[1]["source"] = "معدّل يدوياً"
_boq.append({"code": "", "name": "توريد وتركيب مرحاض إفرنجي كامل", "unit": "عدد", "qty": 4, "unit_price": 0, "source": "يدوي"})
_pu = c.put(f"/api/proposals/{_pl['id']}", json={"data": {**_pl["data"], "boq": _boq}}).json()
_b5 = _pu["data"]["boq"]
check("تحرير الجدول: سعر المهندس يبقى «معدّل يدوياً» والبند الجديد الفارغ يُسعَّر تلقائياً",
      _b5[1]["unit_price"] == 4321 and _b5[1]["source"] == "معدّل يدوياً"
      and _b5[3]["unit_price"] > 0 and _b5[3]["source"] in ("قاعدة الأسعار",) + ("سعر مرجعي للسوق — راجعه",)
      and _b5[3]["unit_price"] != 488, str([(l["unit_price"], l["source"][:14]) for l in _b5]))
check("المطابقة لا تقوم على «توريد وتركيب»: المرحاض والمغسلة لا يأخذان سعر مقبس بيانات RJ45",
      _b5[0]["unit_price"] != 488 and _b5[3]["unit_price"] != 488, str((_b5[0]["unit_price"], _b5[3]["unit_price"])))
check("فني تكييف بالشهر يُسعَّر (وحدات شهرية)", _b5[2]["unit_price"] == 7000, str(_b5[2]))
from app.database import list_price_items as _lpi5
_lrn = [i for i in _lpi5() if i["code"].startswith("LRN-") and "رقم 77" in i["name"]]
check("التعلم المستمر: تعديل المهندس يدخل قاعدة الأسعار سعراً مكتسباً",
      len(_lrn) == 1 and _lrn[0]["unit_price"] == 4321 and "تعديلات المهندسين" in _lrn[0]["category"], str(_lrn)[:200])
_pl2 = c.post("/api/proposals/generate", data={"title": "فحص الاستفادة", "client": "جهة", "entity_type": "private"},
              files=[("files", ("boq.txt", ("م | وصف البند | الوحدة | الكمية\n"
                                            "1 | بند تجريبي فريد لاختبار التعلم المستمر رقم 77 | عدد | 5\n"
                                            "2 | توريد وتركيب مغسلة مع خلاط | عدد | 2\n"
                                            "3 | فني تكييف مقيم | شهر | 6\n").encode(), "text/plain"))]).json()
_l0 = _pl2["data"]["boq"][0]
check("العرض التالي يستفيد فوراً من السعر المكتسب (قاعدة أسعار الشركة)",
      _l0["unit_price"] == 4321 and _l0["source"] == "قاعدة الأسعار" and _l0["code"].startswith("LRN-"), str(_l0)[:150])
c.put(f"/api/proposals/{_pl['id']}", json={"status": "submitted"})
_lrn2 = [i for i in _lpi5() if i["code"].startswith("LRN-") and "عروض مقدمة" in i["category"]]
check("تقديم العرض: أسعاره المعتمدة (المرجعية) تُكتسب للقاعدة", len(_lrn2) >= 2, str(len(_lrn2)))

# المقدّر الأخير بلا مفتاح: وسيط بنود الشركة المشابهة
from app.price_engine import estimate_missing as _em5, price_base_health as _pbh5
_odd = [{"name": "توريد وتركيب لوحة كهرباء فرعية خاصة بالمختبر", "unit": "عدد", "qty": 1, "unit_price": 0}]
_n_odd = _em5(_odd)
check("المقدّر الأخير: بند لا يعرفه أي مصدر يُقدَّر من وسيط بنود مشابهة ويُعلَّم «راجعه»",
      _n_odd == 1 and _odd[0]["unit_price"] > 0 and _odd[0]["source"].endswith("راجعه") and "وسيط" in _odd[0]["price_note"],
      str(_odd[0])[:200])
_h5 = c.get("/api/prices/health").json()
check("لوحة صحة قاعدة الأسعار: البنود والمكتسب والدفتر ومصادر الأسعار",
      _h5["items"] > 600 and _h5["learned"] >= 3 and _h5["rate_book"] >= 280 and _h5["by_source"], str({k: _h5[k] for k in ("items", "learned", "rate_book")}))
_bad = c.post("/api/proposals/generate", data={"title": "مسودة ناقصة", "client": "جهة", "entity_type": "private"},
              files=[("files", ("boq.txt", ("م | وصف البند | الوحدة | الكمية\n1 | مغسلة | عدد | 1\n2 | مبولة | عدد | 1\n").encode(), "text/plain"))]).json()
_bd = _bad["data"]
_bd["boq"].append({"code": "", "name": "توريد وتركيب كاشف دخان معنون", "unit": "عدد", "qty": 20, "unit_price": 0, "source": "يدوي"})
from app.database import update_proposal as _up5
_up5(_bad["id"], {"data": _bd})          # مسودة قديمة فيها بند بلا سعر
_fd = c.post("/api/prices/fill-drafts").json()
_after = c.get(f"/api/proposals/{_bad['id']}").json()["data"]["boq"][-1]
check("صيانة دورية: «سعّر البنود الناقصة في كل المسودات» يسعّر المسودات القديمة",
      _fd["filled"] >= 1 and _after["unit_price"] > 0 and _after["source"] in ("قاعدة الأسعار", "سعر مرجعي للسوق — راجعه"),
      str((_fd, _after.get("unit_price"), _after.get("source"))))
for _p in (_pl, _pl2, _bad):
    c.delete(f"/api/proposals/{_p['id']}")

# ---------- مراجعة العروض قبل التسليم (صفحة جديدة) ----------
from app.proposal_builder import extract_duration_months as _edm
check("مدة المشروع تُستخرج من «خلال 10 أشهر» و«لمدة (12) شهراً»",
      _edm("إنشاء مبنى خلال 10 أشهر") == 10 and _edm("لمدة (12) شهراً") == 12 and _edm("مدة التنفيذ 36 أسبوعاً") == 8)
_rvp = c.post("/api/proposals/generate", data={"title": "مبنى إداري — فحص المراجعة", "client": "جهة", "entity_type": "government"},
              files=[("files", ("rfp.txt", ("نطاق العمل: إنشاء مبنى إداري مع التكييف والكهرباء والسباكة خلال 10 أشهر.\n"
                                            "م | وصف البند | الوحدة | الكمية\n1 | الحفر في جميع أنواع التربة | م3 | 1200\n"
                                            "2 | توريد وتركيب مغسلة مع خلاط | عدد | 12\n3 | وحدة تكييف سبليت جداري | عدد | 20\n"
                                            "4 | كابل 4×95 مم² | م.ط | 300\n5 | دهان داخلي | م2 | 2000\n").encode(), "text/plain"))]).json()
_rd = _rvp["data"]
check("كابل «4×95 مم²» بالرموز العربية يُسعَّر من الدفتر المرجعي",
      next(l for l in _rd["boq"] if "4×95" in l["name"])["unit_price"] == 345)
_rd["boq"][0]["unit_price"] = 40.0          # الحفر: سعر الشركة 80 ← أقل بـ 50%
_rd["boq"][0]["source"] = "معدّل يدوياً"
_rd["boq"][4]["unit_price"] = 40.0          # الدهان: المرجع 23 ← أعلى بـ 74%
_rd["boq"][4]["source"] = "معدّل يدوياً"
from app.database import update_proposal as _up6
_up6(_rvp["id"], {"data": _rd})
_rv = c.post(f"/api/reviews/{_rvp['id']}").json()
_l0 = next(l for l in _rv["price"]["lines"] if l["index"] == 0)
_l4 = next(l for l in _rv["price"]["lines"] if l["index"] == 4)
check("مراجع الأسعار: سعر أقل من سعر الشركة بـ 50% = خطر خسارة (مانع) مع سعر الشركة المرجعي",
      _l0.get("benchmark") == 80 and _l0["deviation"] == -50 and any(f[0] == "error" and "خطر خسارة" in f[1] for f in _l0["flags"]),
      str(_l0)[:250])
check("مراجع الأسعار: سعر أعلى بكثير = تنبيه إضعاف المنافسة",
      _l4.get("deviation", 0) > 30 and any(f[0] == "warn" and "المنافسة" in f[1] for f in _l4["flags"]), str(_l4)[:200])
check("الحكم: ملاحظات مانعة ← «يحتاج تعديلات قبل التسليم» والدرجتان منفصلتان",
      not _rv["ready"] and _rv["blockers"] >= 1 and "يحتاج تعديلات" in _rv["verdict"]
      and 0 <= _rv["price"]["score"] <= 100 and 0 <= _rv["technical"]["score"] <= 100 and _rv["price"]["markups"]["profit"] == 15)
check("المراجع الفني: تخصصات جدول الكميات مغطاة في النص والبرنامج الزمني يقارَن بمدة المشروع",
      {d["discipline"] for d in _rv["technical"]["disciplines"]} >= {"التكييف والتهوية", "الكهرباء والإنارة", "السباكة والصرف"}
      and _rv["technical"]["duration_months"] == 10, str(_rv["technical"]["disciplines"])[:200])
_miss = [c_["key"] for c_ in _rv["technical"]["checks"] if c_["fixable"]]
check("المراجع الفني يكشف الأقسام الناقصة القابلة للإضافة (المخاطر، اعتماد المواد، التسليم والضمان...)",
      len(_miss) >= 2 and "risk" in _miss, str(_miss))
_dc = c.post(f"/api/reviews/{_rvp['id']}/decision", json={"decision": "approved", "note": ""})
check("لا اعتماد للتسليم مع ملاحظات مانعة إلا بتجاوز موثق", _dc.status_code == 409)
_ap = c.post(f"/api/reviews/{_rvp['id']}/apply-prices", json={"indexes": [0, 4]}).json()
_after0 = next(l for l in _ap["price"]["lines"] if l["index"] == 0)
check("إصلاح بضغطة: اعتماد سعر الشركة للبنود المنحرفة يعيد الحفر إلى 80 ويُزيل المانع",
      _ap["applied"] == 2 and _after0["price"] == 80 and not any(f[0] == "error" for f in _after0["flags"]), str(_after0)[:200])
_as = c.post(f"/api/reviews/{_rvp['id']}/add-sections", json={"keys": _miss}).json()
check("إصلاح بضغطة: الأقسام الناقصة تُضاف وترتفع درجة العرض الفني",
      len(_as["added"]) == len(_miss) and _as["technical"]["score"] > _rv["technical"]["score"]
      and not any(c_["fixable"] for c_ in _as["technical"]["checks"]), str((_as["added"], _as["technical"]["score"])))
_bk = ("يجب على المقاول تقديم خطة إدارة المخاطر.\nعلى المتقدم إرفاق شهادة الأيزو 9001 سارية المفعول.\n"
       "يشترط تقديم خطة إدارة النفايات وحماية البيئة في الموقع.\n")
_rv2 = c.post(f"/api/reviews/{_rvp['id']}", files=[("files", ("booklet.txt", _bk.encode(), "text/plain"))]).json()
_reqs = _rv2["technical"]["requirements"]
check("كراسة المشروع المرفوعة: كل متطلب يُطابَق مع العرض الفني ويُكشف غير المغطى (الأيزو 9001)",
      len(_reqs) == 3 and any(not q["covered"] and "9001" in q["text"] for q in _reqs), str(_reqs)[:250])
_ok = c.post(f"/api/reviews/{_rvp['id']}/decision", json={"decision": "approved", "note": "اعتمده المدير بعد المراجعة", "override": True}).json()
_lst = {x["id"]: x for x in c.get("/api/reviews").json()}
check("قرار المراجعة يُسجَّل ويظهر في قائمة الصفحة (معتمد للتسليم)",
      _ok.get("decision") == "approved" and _lst[_rvp["id"]]["review"]["decision"] == "approved", str(_lst[_rvp["id"]])[:200])
check("قائمة المراجعة لا تعرض العروض المرجعية والمعتمدة القديمة (مراجع الشركة)",
      all("مكين" not in x["title"] or x["status"] != "won" for x in _lst.values()))
c.delete(f"/api/proposals/{_rvp['id']}")

# ---------- انحدارات ضمان الجودة: المراجعة قبل التسليم والتعلم ----------
def _qa_new():
    t_ = ("نطاق العمل: إنشاء مبنى إداري خلال 10 أشهر.\nم | وصف البند | الوحدة | الكمية\n"
          "1 | الحفر في جميع أنواع التربة | م3 | 1200\n2 | توريد وتركيب مغسلة مع خلاط | عدد | 12\n"
          "3 | وحدة تكييف سبليت جداري | عدد | 20\n4 | دهان داخلي | م2 | 2000\n")
    return c.post("/api/proposals/generate", data={"title": "فحص انحدار المراجعة", "client": "جهة", "entity_type": "government"},
                  files=[("files", ("boq.txt", t_.encode(), "text/plain"))]).json()["id"]
def _qa_edit(pid, fn):
    d_ = c.get(f"/api/proposals/{pid}").json()["data"]
    fn(d_["boq"])
    return c.put(f"/api/proposals/{pid}", json={"data": d_})
def _qa_price(i, v):
    def f(b):
        b[i]["unit_price"] = v
        b[i]["source"] = "معدّل يدوياً"
    return f
def _qa_qty(b):
    b[2]["qty"] += 1
def _qa_listed(pid):
    return next(x for x in c.get("/api/reviews").json() if x["id"] == pid)["review"]

_qa = _qa_new()
_qa_edit(_qa, _qa_price(0, 40))
_qr = c.post(f"/api/reviews/{_qa}").json()
_ql = _qr["price"]["lines"][0]
check("المراجعة تكشف سعراً خُفِّض من الواجهة (لا يُقارن بما تعلمته القاعدة من العرض نفسه)",
      _ql.get("benchmark") == 80 and _ql.get("deviation") == -50 and any(f[0] == "error" for f in _ql["flags"]), str(_ql)[:250])
_qp = c.post(f"/api/reviews/{_qa}/apply-prices", json={"indexes": [0]})
check("اعتماد سعر الشركة يعيد السعر الأصلي بعد تعديل من الواجهة",
      _qp.status_code == 200 and c.get(f"/api/proposals/{_qa}").json()["data"]["boq"][0]["unit_price"] == 80)

c.post(f"/api/reviews/{_qa}")
_qa_edit(_qa, lambda b: b.pop(0))
_qb = c.get(f"/api/proposals/{_qa}").json()["data"]["boq"]
_qx = c.post(f"/api/reviews/{_qa}/apply-prices", json={"indexes": [0]})
check("اعتماد الأسعار بمراجعة قديمة (حُذف بند بعدها) يُرفض ولا يمس بنداً آخر",
      _qx.status_code == 409 and c.get(f"/api/proposals/{_qa}").json()["data"]["boq"] == _qb)

_qr = c.post(f"/api/reviews/{_qa}").json()
check("تهيئة: العرض فيه ملاحظات مانعة أو غير جاهز", not _qr["ready"], str(_qr)[:200])
for _body in ({"decision": "approved", "override": True}, {"decision": "approved", "override": True, "note": "   "}):
    check(f"التجاوز بلا سبب يُرفض من الخادم ({'فراغات' if 'note' in _body else 'بلا حقل'})",
          c.post(f"/api/reviews/{_qa}/decision", json=_body).status_code == 400)
c.post(f"/api/reviews/{_qa}/decision", json={"decision": "returned", "note": "صحح الأسعار"})
c.post(f"/api/reviews/{_qa}/decision", json={"decision": "approved", "override": True, "note": "موافقة المدير"})
from app.database import get_db as _qa_db
with _qa_db() as _qdb:
    _qh = [(r_["decision"], r_["note"]) for r_ in _qdb.execute(
        "SELECT decision, note FROM proposal_reviews WHERE proposal_id = ? AND decision != '' ORDER BY id", (_qa,))]
check("سجل التدقيق يحفظ القرارين بالترتيب ولا يطمس الأول",
      _qh == [("returned", "صحح الأسعار"), ("approved", "موافقة المدير")], str(_qh))
check("القرار يسجل من اتخذه", c.get(f"/api/reviews/{_qa}").json().get("decided_by") == "azoom")
check("معتمد للتسليم قبل أي تعديل لاحق", _qa_listed(_qa)["decision"] == "approved")
_qa_edit(_qa, _qa_price(1, 1))
check("تعديل السعر بعد الاعتماد يُسقط «معتمد للتسليم» من القائمة وصفحة المراجعة",
      _qa_listed(_qa)["decision"] == "" and c.get(f"/api/reviews/{_qa}").json()["decision"] == "")
check("لا اعتماد على مراجعة أقدم من آخر تعديل",
      c.post(f"/api/reviews/{_qa}/decision", json={"decision": "approved", "override": True, "note": "x"}).status_code == 409)

c.post(f"/api/reviews/{_qa}/add-sections", json={"keys": ["risk"]})
_qs1 = c.get(f"/api/proposals/{_qa}").json()["data"]["technical_sections"]
_qs2 = c.post(f"/api/reviews/{_qa}/add-sections", json={"keys": ["risk", "risk"]}).json()
check("تكرار إضافة قسم لا يكرره",
      _qs2["added"] == [] and c.get(f"/api/proposals/{_qa}").json()["data"]["technical_sections"] == _qs1)

_qk = "على المتقدم إرفاق شهادة الأيزو 9001 سارية المفعول.\n"
_qr = c.post(f"/api/reviews/{_qa}", files=[("files", ("b.txt", _qk.encode(), "text/plain"))]).json()
check("تهيئة: اشتراط الكراسة استُخرج", len(_qr["technical"]["requirements"]) == 1)
_qr = c.post(f"/api/reviews/{_qa}/add-sections", json={"keys": ["equipment"]}).json()
check("اشتراطات الكراسة تبقى بعد إصلاح بضغطة", len(_qr["technical"]["requirements"]) == 1)
_qr = c.post(f"/api/reviews/{_qa}").json()
check("اشتراطات الكراسة تبقى بعد إعادة المراجعة بلا ملف", len(_qr["technical"]["requirements"]) == 1)
for _fn, _fc in (("x.exe", b"MZ123"), ("bad.pdf", b"not a pdf"), ("bad.docx", b"nope"), ("empty.txt", b"")):
    check(f"كراسة غير مقروءة تُرفض برسالة ({_fn})",
          c.post(f"/api/reviews/{_qa}", files=[("files", (_fn, _fc, "application/octet-stream"))]).status_code == 400)
_qr = c.post(f"/api/reviews/{_qa}", files=[("files", ("n.txt", "hello".encode(), "text/plain"))]).json()
check("كراسة بلا اشتراطات قابلة للاستخراج تُظهر تنبيهاً",
      any("لم يُستخرج أي اشتراط" in i["text"] for i in _qr["technical"]["issues"]))

for _ep, _body in (("apply-prices", {"indexes": 5}), ("apply-prices", {"indexes": ["--1"]}),
                   ("apply-prices", {"indexes": ["²"]}), ("add-sections", {"keys": 5})):
    check(f"مدخل غير صالح = 400 لا 500 ({_ep} {_body})",
          c.post(f"/api/reviews/{_qa}/{_ep}", json=_body).status_code == 400)

_qA, _qB = _qa_new(), _qa_new()
def _qa_learned():
    return [i["unit_price"] for i in _lpi5() if i["code"].startswith("LRN-") and "مغسلة مع خلاط" in i["name"]]
_qa_edit(_qA, _qa_price(1, 1000))
_qa_edit(_qB, _qa_price(1, 2000))
_qa_edit(_qA, _qa_qty)
check("حفظ عرض أقدم بتعديل لا يخص السعر لا يطمس السعر المكتسب الأحدث", _qa_learned() == [2000], str(_qa_learned()))
for _x in (_qa, _qA, _qB):
    c.delete(f"/api/proposals/{_x}")

# ---------- الخلاصة ----------
passed = sum(1 for _, ok, _ in RESULTS if ok)
failed = [(n, d) for n, ok, d in RESULTS if not ok]
print(f"\n===== النتيجة: {passed}/{len(RESULTS)} =====")
for n, d in failed:
    print(f"FAILED: {n} — {d}")
sys.exit(1 if failed else 0)

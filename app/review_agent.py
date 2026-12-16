"""مراجعة العروض الفنية والمالية قبل التسليم للعميل — البوابة الأخيرة.

مراجعان مستقلان، ثم قرار:

1. مهندس التسعير المراجع — لكل بند «سعر الشركة المرجعي» بأولوية:
   قاعدة أسعار الشركة (ومنها المكتسب من تعديلات المهندسين) ← وسيط البنود المشابهة في عروض
   الشركة المقدَّمة والمرساة ← دفتر الأسعار المرجعية. الانحراف الكبير نزولاً = خطر خسارة،
   وصعوداً = خطر خسارة المنافسة. وتُفحص البنود بلا سعر، والتقديرات الآلية غير المعتمدة،
   والكميات غير المؤكدة، وهوامش الشركة (ربح ثابت 15%)، وتركّز القيمة.

2. المراجع الفني — اكتمال أقسام العرض الفني القوي، وتغطية كل تخصص في جدول الكميات داخل
   النص الفني، واتساق البرنامج الزمني مع مدة المشروع، وكفاية الفريق، وتغطية اشتراطات
   كراسة المشروع إن رُفعت، ونظافة النص (وكيل الجودة). وإن توفر مفتاح Claude: مراجعة
   بعين لجنة التقييم الفني لدى الجهة.

القرار: درجتان (السعر والفني) وحكم «جاهز للتسليم» أو «يحتاج تعديلات»، مع إصلاحات بضغطة:
اعتماد سعر الشركة للبنود المنحرفة، وإضافة الأقسام الناقصة من مكتبة الشركة أو قالب احترافي.
"""
import hashlib
import json
import math
import re
import statistics

from .boq_parser import (_AR_GENERIC, _contradicts, _numbers, _sizes, _tokens, standard_rate, unit_family)
from .database import get_db, get_settings, list_library, list_price_items, list_proposals_full, now_iso
from .tenancy import cid

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposal_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL,
    proposal_id INTEGER NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    decision TEXT DEFAULT '',
    note TEXT DEFAULT '',
    decided_at TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
"""

LOW_ERR, LOW_WARN, HIGH_WARN = -35.0, -20.0, 30.0       # حدود الانحراف عن سعر الشركة %


def fingerprint(data: dict) -> str:
    """بصمة ما رُوجع فعلاً (البنود وأسعارها + الأقسام الفنية) — أي تعديل عليه يُبطل المراجعة وقرارها."""
    def num(v):
        try:
            return round(float(v or 0), 4)
        except (TypeError, ValueError):
            return str(v)
    boq = [[l.get("name") or "", l.get("unit") or "", num(l.get("qty")), num(l.get("unit_price")),
            bool(l.get("excluded"))] for l in data.get("boq") or []]
    secs = [[s.get("title") or "", s.get("body") or ""] for s in data.get("technical_sections") or []]
    return hashlib.sha256(json.dumps([boq, secs], ensure_ascii=False).encode("utf-8")).hexdigest()


def _company_catalog(proposal: dict) -> list[dict]:
    """قاعدة أسعار الشركة دون ما تعلمته من هذا العرض نفسه — وإلا قورن السعر المعدّل بنفسه
    فلا يُكشف أي بند مسعّر بأقل من سعر الشركة."""
    items = list_price_items()
    ref = proposal.get("ref_no") or ""
    if not ref:
        return items
    return [i for i in items if not (str(i.get("code") or "").startswith("LRN-")
                                     and f" — {ref} — " in (i.get("notes") or ""))]


def init_review_tables():
    with get_db() as db:
        db.executescript(SCHEMA)


# ================================================================ مهندس التسعير المراجع
def _sim(name: str, unit: str, cand_name: str, cand_unit: str) -> float:
    fam = unit_family(unit)
    cfam = unit_family(cand_unit)
    if fam and cfam and fam != cfam:
        return 0.0
    a, b = _tokens(name), _tokens(cand_name)
    if _contradicts(a, b):
        return 0.0
    tn, cn = _numbers(a) | _sizes(name), _numbers(b) | _sizes(cand_name)
    if tn and cn and not (tn & cn):
        return 0.0
    ma, mb = a - _AR_GENERIC, b - _AR_GENERIC
    ov = len(ma & mb)
    if ov < 2 and not (ov == 1 and len(ma) == 1):
        return 0.0
    return ov / math.sqrt(max(1, len(ma)) * max(1, len(mb)))


def _past_pool(exclude_id: int) -> list[dict]:
    """بنود عروض الشركة المقدَّمة والمرساة والمرجعية — بتكلفتها المباشرة."""
    from .proposal_builder import markups
    oh, rk, pf = markups(get_settings())
    sell = (1 + (oh + rk) / 100) * (1 + pf / 100)
    pool = []
    for p in list_proposals_full():
        d = p["data"]
        if p["id"] == exclude_id or not (p.get("status") in ("submitted", "won") or d.get("reference") or d.get("master")):
            continue
        for l in d.get("boq") or []:
            price = float(l.get("unit_price") or 0)
            if price <= 0 or price >= 250_000 or l.get("excluded") or l.get("exclude_from_pricing"):
                continue
            if d.get("prices_are_sell"):
                price = price / sell
            pool.append({"name": l.get("name", ""), "unit": l.get("unit", ""), "price": price,
                         "ref": p.get("ref_no", "")})
    return pool


def _benchmark(line: dict, catalog: list[dict], pool: list[dict]) -> dict | None:
    name, unit = line.get("name", ""), line.get("unit", "")
    ctx = line.get("context", "")
    best, best_s = None, 0.0
    for c in catalog:
        if c.get("auto_match", 1) == 0:
            continue
        s = _sim(name, unit, c.get("name", ""), c.get("unit", ""))
        if s > best_s:
            best, best_s = c, s
    if best and best_s >= 0.45:
        return {"price": float(best["unit_price"]), "basis": "قاعدة أسعار الشركة",
                "detail": f"{best['code']} — {best['name'][:70]}", "score": round(best_s, 2)}
    sims = [x["price"] for x in pool if _sim(name, unit, x["name"], x["unit"]) >= 0.5]
    if len(sims) >= 2:
        return {"price": round(statistics.median(sims), 2), "basis": "عروض الشركة السابقة",
                "detail": f"وسيط {len(sims)} بنداً مشابهاً في عروض مقدَّمة/مرساة", "score": None}
    sr = standard_rate(name, unit, ctx)
    if sr and not sr.get("pct"):
        return {"price": float(sr["rate"]), "basis": "دفتر الأسعار المرجعية", "detail": sr["ar"], "score": None}
    return None


def review_prices(proposal: dict) -> dict:
    from .proposal_builder import markups
    data = proposal.get("data") or {}
    boq = data.get("boq") or []
    fin = data.get("financial") or {}
    catalog = _company_catalog(proposal)
    pool = _past_pool(proposal.get("id"))
    lines, issues = [], []
    total = sum(float(l.get("qty") or 0) * float(l.get("unit_price") or 0) for l in boq if not l.get("excluded")) or 0.0
    for i, l in enumerate(boq):
        if l.get("excluded"):
            continue
        price = float(l.get("unit_price") or 0)
        qty = float(l.get("qty") or 0)
        src = str(l.get("source") or "")
        row = {"index": i, "ref": l.get("ref") or str(i + 1), "name": l.get("name", ""), "unit": l.get("unit", ""),
               "qty": qty, "price": price, "total": round(qty * price, 2), "source": src, "flags": []}
        if price <= 0:
            row["flags"].append(("error", "بلا سعر"))
        if qty <= 0 or l.get("quantity_issue"):
            row["flags"].append(("error", l.get("quantity_issue") or "كمية صفرية"))
        if src.startswith(("تقدير", "تقدير سوقي")):
            row["flags"].append(("warn", "تقدير آلي لم يعتمده مهندس"))
        bm = _benchmark(l, catalog, pool) if price > 0 else None
        if bm and bm["price"] > 0:
            dev = (price - bm["price"]) / bm["price"] * 100
            row.update(benchmark=bm["price"], benchmark_basis=bm["basis"], benchmark_detail=bm["detail"],
                       deviation=round(dev, 1))
            if src == "قاعدة الأسعار" and abs(dev) < 0.5:
                pass
            elif dev <= LOW_ERR:
                row["flags"].append(("error", f"أقل من سعر الشركة بـ {abs(dev):.0f}% — خطر خسارة"))
            elif dev <= LOW_WARN:
                row["flags"].append(("warn", f"أقل من سعر الشركة بـ {abs(dev):.0f}%"))
            elif dev >= HIGH_WARN:
                row["flags"].append(("warn", f"أعلى من سعر الشركة بـ {dev:.0f}% — قد يضعف المنافسة"))
        elif price > 0 and not src.startswith(("قاعدة الأسعار", "تحليل سعر الوحدة", "معدّل يدوياً", "يدوي")):
            row["flags"].append(("info", "لا يوجد سعر شركة مرجعي لهذا البند"))
        row["share"] = round(row["total"] * 100 / total, 1) if total else 0
        lines.append(row)

    # الهوامش: ربح الشركة الثابت
    oh, rk, pf = markups(get_settings())
    if fin:
        if abs(float(fin.get("profit_pct") or 0) - pf) > 0.01:
            issues.append(("error", f"هامش الربح في العرض {fin.get('profit_pct')}% بينما ربح الشركة المعتمد {pf:g}% — أعد الحساب"))
        if not float(fin.get("overhead_pct") or 0):
            issues.append(("warn", "المصاريف العمومية 0% — تأكد أنها محمّلة"))
    top = sorted(lines, key=lambda r: -r["total"])[:10]
    top_share = round(sum(r["total"] for r in top) * 100 / total, 1) if total else 0
    counts = {lvl: sum(1 for r in lines for f in r["flags"] if f[0] == lvl) for lvl in ("error", "warn", "info")}
    with_bm = [r for r in lines if r.get("benchmark")]
    covered = round(sum(r["total"] for r in with_bm) * 100 / total, 1) if total else 0
    weighted_dev = (round(sum(r["deviation"] * r["total"] for r in with_bm) / max(1, sum(r["total"] for r in with_bm)), 1)
                    if with_bm else None)
    score = 100 - counts["error"] * 8 - counts["warn"] * 3 - sum(15 if lv == "error" else 5 for lv, _ in issues)
    if covered < 50:
        score -= 10
    score = max(0, min(100, round(score)))
    return {"score": score, "lines": lines, "issues": [{"level": a, "text": b} for a, b in issues],
            "counts": counts, "total_direct": round(total, 2), "top10_share": top_share,
            "benchmark_coverage": covered, "weighted_deviation": weighted_dev,
            "markups": {"overhead": oh, "risk": rk, "profit": pf},
            "subtotal": fin.get("subtotal"), "grand_total": fin.get("grand_total")}


# ================================================================ المراجع الفني
_SECTIONS = [
    ("letter", "خطاب التقديم", ("خطاب",), True),
    ("company", "التعريف بالشركة", ("من نحن", "نبذة", "عن الشركة", "معلومات الشركة", "تعريف بالشركة"), True),
    ("scope", "فهم المشروع ونطاق العمل", ("نطاق العمل", "فهم المشروع", "نطاق الأعمال", "وصف المشروع"), True),
    ("method", "منهجية التنفيذ", ("منهجية", "النهج", "طريقة التنفيذ", "خطة التنفيذ", "أسلوب التنفيذ"), True),
    ("schedule", "البرنامج الزمني", ("البرنامج الزمني", "الجدول الزمني", "الخطة الزمنية", "مراحل التنفيذ"), True),
    ("team", "فريق العمل والهيكل التنظيمي", ("فريق العمل", "الهيكل التنظيمي", "الكوادر", "الجهاز الفني"), True),
    ("quality", "إدارة الجودة", ("الجودة",), True),
    ("hse", "السلامة والصحة المهنية والبيئة", ("السلامة", "الصحة المهنية", "hse", "البيئة"), True),
    ("risk", "إدارة المخاطر", ("المخاطر", "مخاطر"), False),
    ("experience", "الخبرات والمشاريع المماثلة", ("الخبرات", "مشاريع سابقة", "المشاريع المماثلة", "سابقة الأعمال"), False),
    ("materials", "اعتماد المواد والمخططات التنفيذية", ("اعتماد المواد", "المواد", "المخططات التنفيذية", "عينات"), False),
    ("equipment", "المعدات والموارد", ("المعدات", "الآليات", "الموارد"), False),
    ("handover", "الاختبار والتسليم والضمان", ("التسليم", "الضمان", "الاختبار والتشغيل", "الاستلام"), False),
    ("compliance", "مصفوفة الامتثال لمتطلبات الجهة", ("مصفوفة الامتثال", "الامتثال"), False),
]

_DISCIPLINES = {
    "الأعمال الترابية والإنشائية": (("حفر", "ردم", "خرسان", "excavat", "concrete", "تسليح", "قواعد", "أعمدة"),
                                     ("حفر", "خرسان", "إنشائي", "الهيكل", "الأساسات", "صب")),
    "المباني والتشطيبات": (("بلوك", "لياسة", "دهان", "بلاط", "سيراميك", "block", "plaster", "paint", "tile", "جبس", "أسقف"),
                           ("تشطيب", "دهان", "لياسة", "بلاط", "المباني", "التشطيبات")),
    "التكييف والتهوية": (("تكييف", "سبليت", "split", "hvac", "دكت", "duct", "fcu", "ahu", "vrf", "مروحة"),
                         ("تكييف", "تهوية", "hvac", "التبريد")),
    "السباكة والصرف": (("مغسلة", "مرحاض", "سباكة", "صرف", "مواسير", "ppr", "upvc", "drain", "plumb", "سخان"),
                       ("سباكة", "الصرف", "التغذية", "المياه", "صحية")),
    "الكهرباء والإنارة": (("كابل", "cable", "لوحة توزيع", "إنارة", "انارة", "مقبس", "مفتاح", "socket", "lighting", "mdb"),
                          ("كهرب", "إنارة", "انارة", "الطاقة")),
    "مكافحة وإنذار الحريق": (("حريق", "رشاش", "sprinkler", "fire", "كاشف", "إنذار"),
                             ("حريق", "الدفاع المدني", "إنذار", "الإطفاء")),
    "التيار الخفيف والأنظمة": (("كاميرا", "cctv", "شبكة", "data", "بيانات", "access", "انتركم"),
                               ("تيار خفيف", "كاميرات", "مراقبة", "شبكات", "الأنظمة الأمنية")),
    "الموقع العام والطرق واللاندسكيب": (("أسفلت", "اسفلت", "asphalt", "بردورات", "انترلوك", "زراعة", "شبكة ري", "الري", "landscape", "أرصفة"),
                                       ("الموقع العام", "لاندسكيب", "الطرق", "تنسيق", "الزراعة", "الأرصفة")),
}

_TEMPLATES = {
    "risk": ("إدارة المخاطر",
             "نعتمد سجلاً للمخاطر يُحدَّث أسبوعياً منذ التعبئة حتى التسليم، يصنّف كل خطر باحتماله وأثره ومالكه "
             "وإجراء تخفيفه. أبرز مخاطر المشروع ومعالجتها: تأخر اعتماد المواد (تقديم العينات مبكراً وبدائل معتمدة مسبقاً)، "
             "تقلب أسعار المواد الرئيسية (عقود توريد مثبتة السعر مع موردين معتمدين)، تداخل الأعمال (برنامج تفصيلي ثلاثي "
             "الأسابيع واجتماعات تنسيق يومية)، اشتراطات السلامة (خطة HSE معتمدة وتصاريح عمل)، ونقص العمالة الماهرة في "
             "الذروة (احتياطي عمالة من مقاولين معتمدين). ويُرفع تقرير المخاطر للمالك ضمن التقرير الشهري."),
    "materials": ("اعتماد المواد والمخططات التنفيذية",
                  "نقدّم سجل اعتمادات (Submittal Register) خلال الأسبوعين الأولين يشمل كل مادة ونظام، مع العينات "
                  "وشهادات المطابقة وكتالوجات المصنّعين، ونعدّ المخططات التنفيذية (Shop Drawings) والمخططات المنسّقة "
                  "للأعمال الكهروميكانيكية وفق المواصفات وكود البناء السعودي، فلا تُورَّد مادة ولا يُنفَّذ عمل قبل اعتماده من "
                  "الاستشاري، مع إعطاء الأولوية للمنتج المحلي المعتمد."),
    "equipment": ("المعدات والموارد",
                  "توفّر الشركة المعدات اللازمة للتنفيذ من أسطولها المملوك (معدات الحفر والرفع والدك والخلط والنقل) "
                  "وتُستكمل عند الحاجة بالاستئجار من موردين معتمدين، مع خطة صيانة وقائية وشهادات فحص سارية للمعدات "
                  "الثقيلة والرافعات، وجدول تعبئة للمعدات مرتبط بالبرنامج الزمني."),
    "handover": ("الاختبار والتشغيل والتسليم والضمان",
                 "تُختبر كل الأنظمة وفق إجراءات اختبار معتمدة (Test & Commissioning) بحضور الاستشاري، ثم يُسلَّم "
                 "المشروع بملف تسليم متكامل: مخططات التنفيذ الفعلي (As-Built)، وأدلة التشغيل والصيانة، وشهادات "
                 "الضمان، وتدريب فريق التشغيل لدى المالك. وتلتزم الشركة بفترة الصيانة والضمان المنصوص عليها في العقد "
                 "بفريق استجابة للبلاغات."),
    "experience": ("الخبرات والمشاريع المماثلة",
                   "نفذت الشركة مشاريع مماثلة في نطاقها وحجمها لجهات حكومية وخاصة، وتُرفق قائمة بها مع جهات التواصل "
                   "وشهادات الإنجاز."),
    "compliance": ("الالتزام بمتطلبات الجهة",
                   "نؤكد اطلاعنا على كراسة الشروط والمواصفات والمخططات، والتزامنا بكل متطلباتها الفنية والتعاقدية، "
                   "ونرفق مصفوفة امتثال تربط كل متطلب بالقسم الذي يستوفيه في هذا العرض."),
}


def _tech_text(data: dict) -> str:
    parts = [f"{s.get('title', '')}\n{s.get('body', '')}" for s in data.get("technical_sections") or []]
    parts += [json.dumps(data.get("structure") or {}, ensure_ascii=False)[:20000]]
    parts += [" ".join(f"{p.get('phase', '')} {p.get('description', '')}" for p in data.get("plan") or [])]
    parts += [data.get("summary") or "", " ".join(data.get("scope") or [])]
    return "\n".join(parts)


def _has_section(data: dict, kws: tuple) -> bool:
    titles = " ".join(s.get("title", "") for s in data.get("technical_sections") or [])
    st = data.get("structure") or {}
    hay = titles + " " + " ".join(str(k) for k in st.keys())
    return any(k.lower() in hay.lower() for k in kws)


def review_technical(proposal: dict, requirements_text: str = "") -> dict:
    from .quality_agent import review_proposal
    data = proposal.get("data") or {}
    text = _tech_text(data)
    low = text.lower()
    checks = []
    for key, label, kws, critical in _SECTIONS:
        ok = _has_section(data, kws)
        if key == "schedule":
            ok = ok or len(data.get("plan") or []) >= 3
        if key == "team":
            ok = ok or bool(data.get("team"))
        if key == "compliance":
            ok = ok or bool(data.get("compliance_matrix")) or bool((data.get("structure") or {}).get("compliance"))
        checks.append({"key": key, "label": label, "ok": ok, "critical": critical,
                       "fixable": (not ok) and key in _TEMPLATES})

    boq_text = " ".join(f"{l.get('name', '')} {l.get('context', '')} {l.get('section', '')}"
                        for l in data.get("boq") or []).lower()
    disciplines = []
    for name, (boq_kws, tech_kws) in _DISCIPLINES.items():
        n_lines = sum(1 for l in data.get("boq") or []
                      if any(k in f"{l.get('name', '')} {l.get('context', '')}".lower() for k in boq_kws))
        if not n_lines:
            continue
        covered = any(k.lower() in low for k in tech_kws)
        disciplines.append({"discipline": name, "boq_lines": n_lines, "covered": covered})

    # البرنامج الزمني ومدة المشروع
    issues = []
    months = (data.get("structure") or {}).get("duration_months")
    weeks = sum(float(p.get("duration_weeks") or 0) for p in data.get("plan") or [])
    if months and weeks:
        plan_months = weeks / 4.33
        if abs(plan_months - float(months)) / float(months) > 0.15:
            issues.append({"level": "warn", "text": f"البرنامج الزمني {plan_months:.1f} شهر بينما مدة المشروع المطلوبة {months} شهر"})
    team_n = sum(int(float(t.get("count") or 0)) for t in data.get("team") or [])
    sub = float((data.get("financial") or {}).get("subtotal") or 0)
    if sub > 10_000_000 and team_n < 6:
        issues.append({"level": "warn", "text": f"فريق من {team_n} أفراد لمشروع بقيمة {sub / 1e6:.1f} مليون — عزّز الهيكل التنظيمي"})
    elif sub > 1_000_000 and team_n < 3:
        issues.append({"level": "warn", "text": f"فريق من {team_n} أفراد فقط — أضف مهندسي التخصصات والجودة والسلامة"})

    # اشتراطات كراسة المشروع المرفوعة
    reqs = []
    if requirements_text.strip():
        from .prequal import extract_requirements
        tt = _tokens(text) - _AR_GENERIC
        for r in extract_requirements(requirements_text, limit=60):
            rt = _tokens(r["text"]) - _AR_GENERIC
            cov = len(rt & tt) / max(1, len(rt))
            reqs.append({"text": r["text"], "coverage": round(cov * 100), "covered": cov >= 0.5})

    q = review_proposal(data)
    for i in q["issues"]:
        if i["kind"] != "finance":          # المالي يراجعه مهندس التسعير
            issues.append({"level": i["level"], "text": f"{i.get('section') or ''}: {i['text']}".strip(": ")})

    missing_crit = sum(1 for c in checks if not c["ok"] and c["critical"])
    missing_other = sum(1 for c in checks if not c["ok"] and not c["critical"])
    unc_disc = sum(1 for d in disciplines if not d["covered"])
    unc_req = sum(1 for r in reqs if not r["covered"])
    score = (100 - missing_crit * 12 - missing_other * 4 - unc_disc * 6 - min(30, unc_req * 3)
             - sum(8 if i["level"] == "error" else 3 for i in issues))
    return {"score": max(0, min(100, round(score))), "checks": checks, "disciplines": disciplines,
            "requirements": reqs, "issues": issues, "plan_weeks": weeks, "duration_months": months,
            "team_size": team_n, "sections": len(data.get("technical_sections") or [])}


# ================================================================ مراجعة لجنة التقييم (Claude)
_AI_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["score", "strengths", "gaps"],
    "properties": {
        "score": {"type": "integer"},
        "strengths": {"type": "array", "items": {"type": "string"}},
        "gaps": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                             "required": ["gap", "fix"],
                                             "properties": {"gap": {"type": "string"}, "fix": {"type": "string"}}}},
    },
}


def _ai_review(proposal: dict, requirements_text: str) -> dict | None:
    from .ai_engine import _active_model, ai_available
    from .config import ANTHROPIC_API_KEY
    if not ai_available():
        return None
    import anthropic
    data = proposal.get("data") or {}
    boq = "\n".join(f"- {l.get('name', '')[:120]} | {l.get('unit', '')} | {l.get('qty', '')}" for l in (data.get("boq") or [])[:150])
    user = (f"## المشروع: {proposal.get('title', '')} — العميل: {proposal.get('client', '')}\n\n"
            f"## اشتراطات الجهة (من الكراسة إن وُجدت)\n{(requirements_text or '(لم تُرفق)')[:30000]}\n\n"
            f"## جدول الكميات\n{boq}\n\n## العرض الفني\n{_tech_text(data)[:60000]}")
    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        with client.messages.stream(
            model=_active_model(), max_tokens=16000, thinking={"type": "adaptive"},
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": _AI_SCHEMA}},
            system=("أنتم لجنة التقييم الفني لدى الجهة المالكة، بخبرة عشرين عاماً في تقييم العروض الحكومية السعودية. "
                    "قيّموا العرض الفني كما ستقيّمونه فعلاً: درجة من 100، ونقاط القوة، والثغرات التي ستُخفض الدرجة أو "
                    "تُسبب الاستبعاد مع الإصلاح المحدد لكل ثغرة (نص يُضاف أو يُعدَّل). لا تجاملوا، وكونوا محددين."),
            messages=[{"role": "user", "content": user}],
        ) as stream:
            msg = stream.get_final_message()
    except anthropic.APIError:
        return None
    if msg.stop_reason in ("refusal", "max_tokens"):
        return None
    try:
        return json.loads(next(b.text for b in msg.content if b.type == "text"))
    except (StopIteration, ValueError):
        return None


# ================================================================ القرار والتخزين
def run_review(proposal: dict, requirements_text: str = "") -> dict:
    price = review_prices(proposal)
    tech = review_technical(proposal, requirements_text)
    ai = _ai_review(proposal, requirements_text)
    if ai and isinstance(ai.get("score"), int):
        tech["committee"] = ai
        tech["score"] = round((tech["score"] + max(0, min(100, ai["score"]))) / 2)
    blockers = (price["counts"]["error"] + sum(1 for i in price["issues"] if i["level"] == "error")
                + sum(1 for c in tech["checks"] if not c["ok"] and c["critical"]))
    total = round(price["score"] * 0.5 + tech["score"] * 0.5)
    ready = blockers == 0 and price["score"] >= 75 and tech["score"] >= 75
    return {"built_at": now_iso(), "fingerprint": fingerprint(proposal.get("data") or {}), "score": total, "ready": ready, "blockers": blockers,
            "verdict": "جاهز للتسليم للعميل" if ready else "يحتاج تعديلات قبل التسليم",
            "price": price, "technical": tech, "requirements_uploaded": bool(requirements_text.strip())}


def save_review(pid: int, review: dict) -> int:
    init_review_tables()
    with get_db() as db:
        cur = db.execute("INSERT INTO proposal_reviews (company_id, proposal_id, data, created_at) VALUES (?, ?, ?, ?)",
                         (cid(), int(pid), json.dumps(review, ensure_ascii=False), now_iso()))
        return cur.lastrowid


def latest_review(pid: int) -> dict | None:
    init_review_tables()
    with get_db() as db:
        r = db.execute("SELECT * FROM proposal_reviews WHERE company_id = ? AND proposal_id = ? ORDER BY id DESC LIMIT 1",
                       (cid(), int(pid))).fetchone()
    if not r:
        return None
    d = json.loads(r["data"])
    d.update(review_id=r["id"], decision=r["decision"], note=r["note"], decided_at=r["decided_at"])
    return d


def decide(pid: int, decision: str, note: str = "", by: str = "") -> bool:
    init_review_tables()
    with get_db() as db:
        r = db.execute("SELECT * FROM proposal_reviews WHERE company_id = ? AND proposal_id = ? ORDER BY id DESC LIMIT 1",
                       (cid(), int(pid))).fetchone()
        if not r:
            return False
        data = json.dumps({**json.loads(r["data"]), "decided_by": by}, ensure_ascii=False)
        ts = now_iso()
        if r["decision"]:       # سجل تدقيق: القرار السابق يبقى كما هو، والجديد صف جديد
            db.execute("INSERT INTO proposal_reviews (company_id, proposal_id, data, decision, note, decided_at, created_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)", (cid(), int(pid), data, decision, note[:1000], ts, ts))
        else:
            db.execute("UPDATE proposal_reviews SET data = ?, decision = ?, note = ?, decided_at = ? WHERE id = ?",
                       (data, decision, note[:1000], ts, r["id"]))
    return True


def review_summaries() -> dict:
    init_review_tables()
    with get_db() as db:
        rows = db.execute("SELECT proposal_id, data, decision, created_at FROM proposal_reviews WHERE company_id = ? "
                          "AND id IN (SELECT MAX(id) FROM proposal_reviews WHERE company_id = ? GROUP BY proposal_id)",
                          (cid(), cid())).fetchall()
    out = {}
    for r in rows:
        d = json.loads(r["data"])
        out[r["proposal_id"]] = {"score": d.get("score"), "ready": d.get("ready"), "verdict": d.get("verdict"),
                                 "fingerprint": d.get("fingerprint"),
                                 "decision": r["decision"], "at": r["created_at"]}
    return out


# ================================================================ الإصلاحات بضغطة
def apply_benchmarks(proposal: dict, indexes: list[int]) -> int:
    """يعتمد سعر الشركة المرجعي للبنود المختارة (المنحرفة)."""
    data = proposal["data"]
    boq = data.get("boq") or []
    catalog, pool = _company_catalog(proposal), _past_pool(proposal.get("id"))
    n = 0
    for i in indexes:
        if not (0 <= i < len(boq)):
            continue
        bm = _benchmark(boq[i], catalog, pool)
        if bm and bm["price"] > 0:
            boq[i]["unit_price"] = bm["price"]
            boq[i]["source"] = "قاعدة الأسعار" if bm["basis"] == "قاعدة أسعار الشركة" else "معدّل بالمراجعة"
            boq[i]["price_note"] = f"اعتُمد في مراجعة ما قبل التسليم: {bm['basis']} — {bm['detail']}"
            n += 1
    return n


def add_missing_sections(proposal: dict, keys: list[str]) -> list[str]:
    """يضيف الأقسام الناقصة من مكتبة الشركة إن وُجد نص مطابق، وإلا من قالب احترافي."""
    data = proposal["data"]
    sections = data.setdefault("technical_sections", [])
    library = list_library()
    added = []
    for key in keys:
        if key not in _TEMPLATES:
            continue
        title, body = _TEMPLATES[key]
        kws = next((k for kk, _, k, _ in _SECTIONS if kk == key), ())
        if _has_section(data, kws):         # موجود أصلاً (ضغطة مكررة) — لا يُضاف مرتين
            continue
        lib = next((e for e in library if any(k in (e.get("title") or "") for k in kws) and len(e.get("body") or "") > 120), None)
        sections.append({"title": lib["title"] if lib else title, "body": lib["body"] if lib else body,
                         "source": "bank" if lib else "template"})
        added.append(title)
    return added

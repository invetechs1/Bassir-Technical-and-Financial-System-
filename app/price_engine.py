"""محرك التسعير الشامل — لا يبقى بند بلا سعر، وقاعدة الأسعار تتعلم باستمرار.

سلسلة التسعير لكل بند (من الأوثق إلى الأقل ثقة):
1. تحليل سعر الوحدة للخرسانة (rate_analysis).
2. قاعدة أسعار الشركة — ومنها الأسعار «المكتسبة» من تعديلات مهندسيكم وعروضكم المقدمة.
3. بنود مطابقة من عروضكم السابقة المشابهة.
4. دفتر الأسعار المرجعية للسوق السعودي (seed_data/standard_rates.json).
5. أسعار السوق في المستودع المعرفي.
6. **المقدّر الأخير** (هذا الملف): ما بقي بلا سعر يُقدَّر —
   - بـ Claude كمهندس تسعير (تكلفة مباشرة، مع أساس التقدير ودرجة الثقة) إن توفر المفتاح،
   - وإلا بوسيط بنود الشركة المشابهة في الوحدة والمعنى.
   كل تقدير يُعلَّم «راجعه» ويظهر في نسبة الأسعار غير الموثقة.

التعلم: كل سعر يعدّله مهندس، وكل عرض يُقدَّم أو يُرسى، يُضاف لقاعدة الأسعار سعراً مكتسباً
(LRN-*) يتقدّم على المراجع في المرة القادمة — القاعدة تكبر وتدق مع كل عرض.
"""
import hashlib
import json
import re
import statistics

from .boq_parser import _best_match, _norm, _tokens, unit_family

LEARN_PREFIX = "LRN-"
_ESTIMATED = ("تقدير هندسي", "تقدير من بنود مشابهة")
# مصادر لا تُتعلَّم: سعر من القاعدة نفسها، أو تقدير آلي لم يراجعه إنسان بعد
_NOT_LEARNABLE = ("قاعدة الأسعار", "تحليل سعر الوحدة")


# ================================================================ المقدّر الأخير
def _unpriced(boq: list[dict]) -> list[int]:
    return [i for i, l in enumerate(boq) if not l.get("excluded") and not l.get("children")
            and not float(l.get("unit_price") or 0)]


def _median_estimate(line: dict, catalog: list[dict]) -> dict | None:
    """وسيط أسعار بنود الشركة المشابهة (نفس عائلة الوحدة + مفردتان مشتركتان فأكثر)."""
    fam = unit_family(line.get("unit", ""))
    if not fam:
        return None
    target = _tokens(f"{line.get('name', '')} {line.get('context', '')}")
    prices = []
    for c in catalog:
        if unit_family(c.get("unit", "")) != fam or c.get("auto_match", 1) == 0:
            continue
        if len(target & _tokens(c.get("name", ""))) >= 2 and float(c.get("unit_price") or 0) > 0:
            prices.append(float(c["unit_price"]))
    if len(prices) < 3:
        return None
    med = statistics.median(prices)
    return {"unit_price": round(med, 2), "basis": f"وسيط {len(prices)} بنداً مشابهاً في قاعدة أسعاركم",
            "confidence": "low"}


_AI_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["items"],
    "properties": {"items": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["index", "unit_price", "basis", "confidence"],
        "properties": {"index": {"type": "integer"}, "unit_price": {"type": "number"},
                       "basis": {"type": "string"}, "confidence": {"type": "string", "enum": ["high", "medium", "low"]}}}}},
}

_AI_SYSTEM = """أنتم فريق من كبار مهندسي التسعير (Quantity Surveyors) في السوق السعودي، بخبرة تتجاوز عشرين عاماً
في كل المجالات: الإنشاءات، والتشطيبات، والأعمال الكهروميكانيكية، والبنية التحتية، والطرق، والتشغيل والصيانة
والنظافة، واللاندسكيب، والأنظمة الأمنية والتقنية، والتوريدات.

لكل بند: قدّروا **التكلفة المباشرة** لوحدة واحدة بالريال السعودي بأسعار السوق الحالية (مواد + عمالة + معدات +
هالك)، **دون** المصاريف العمومية والمخاطر والربح (تُضاف لاحقاً). التزموا بالوحدة المكتوبة بالضبط (م³، م²، م.ط،
عدد، مقطوعية، شهر...). أساس التقدير جملة واحدة محددة (مكونات السعر أو معدل الإنتاجية). الثقة: high لبند قياسي
واضح، medium لبند يحتاج افتراضاً، low لبند غامض أو مقطوعية تعتمد على المخططات. لا تتركوا بنداً بلا سعر."""


def _ai_estimate(lines: list[dict], idx: list[int]) -> dict:
    from .ai_engine import _active_model, ai_available
    from .config import ANTHROPIC_API_KEY
    if not ai_available() or not idx:
        return {}
    import anthropic
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    out = {}
    for start in range(0, len(idx), 120):              # دفعات — جداول المئات من البنود
        chunk = idx[start:start + 120]
        listing = "\n".join(
            f"{i}. {lines[i].get('name', '')[:300]} | الوحدة: {lines[i].get('unit', '')} | الكمية: {lines[i].get('qty', '')}"
            + (f" | البند الأب: {lines[i]['context'][:160]}" if lines[i].get("context") else "")
            for i in chunk)
        try:
            with client.messages.stream(
                model=_active_model(), max_tokens=32000, thinking={"type": "adaptive"},
                output_config={"effort": "high", "format": {"type": "json_schema", "schema": _AI_SCHEMA}},
                system=[{"type": "text", "text": _AI_SYSTEM, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": "سعّروا البنود التالية (الرقم في index كما هو):\n" + listing}],
            ) as stream:
                msg = stream.get_final_message()
        except anthropic.APIError:
            continue
        if msg.stop_reason in ("refusal", "max_tokens"):
            continue
        try:
            data = json.loads(next(b.text for b in msg.content if b.type == "text"))
        except (StopIteration, ValueError):
            continue
        for it in data.get("items", []):
            if it.get("index") in chunk and float(it.get("unit_price") or 0) > 0:
                out[it["index"]] = it
    return out


def estimate_missing(boq: list[dict]) -> int:
    """المقدّر الأخير: يسعّر ما بقي بلا سعر — Claude ثم وسيط البنود المشابهة. يعيد عدد المسعّر."""
    idx = _unpriced(boq)
    if not idx:
        return 0
    from .database import list_price_items
    catalog = list_price_items()
    ai = _ai_estimate(boq, idx)
    n = 0
    for i in idx:
        line = boq[i]
        est = ai.get(i)
        if est:
            src = "تقدير هندسي (Claude) — راجعه"
        else:
            est = _median_estimate(line, catalog)
            src = "تقدير من بنود مشابهة — راجعه"
        if not est:
            continue
        conf = {"high": "عالية", "medium": "متوسطة", "low": "منخفضة"}.get(est.get("confidence"), "منخفضة")
        line.update(unit_price=round(float(est["unit_price"]), 2), source=src,
                    price_note=f"{est.get('basis', '')} — الثقة: {conf}")
        n += 1
    return n


def fill_missing_prices(boq: list[dict], similar_refs: list[dict] | None = None) -> int:
    """يسعّر البنود التي بلا سعر فقط بسلسلة التسعير كاملة — البنود المسعّرة لا تُمس (سعر
    عدّله مهندس يبقى بمصدره «معدّل يدوياً»). يعيد عدد البنود التي سُعّرت."""
    from .boq_parser import price_project_boq
    idx = _unpriced(boq)
    if not idx:
        return 0
    items = [{"name": boq[i].get("name", ""), "unit": boq[i].get("unit", ""), "qty": boq[i].get("qty") or 0,
              **{k: boq[i][k] for k in ("context", "section", "ref") if boq[i].get(k)}} for i in idx]
    priced = price_project_boq(items, similar_refs)
    n = 0
    for i, p in zip(idx, priced):
        if float(p.get("unit_price") or 0) > 0:
            boq[i].update({k: p[k] for k in ("unit_price", "source", "code", "price_note") if p.get(k)})
            n += 1
    return n + estimate_missing(boq)


# ================================================================ التعلم المستمر
def _learn_code(name: str, unit: str) -> str:
    key = f"{_norm(name).lower()}|{unit_family(unit) or _norm(unit)}"
    return LEARN_PREFIX + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10].upper()


def learn_from_lines(lines: list[dict], reason: str, ref: str = "", only_manual: bool = False) -> int:
    """يضيف أسعار البنود لقاعدة الأسعار كأسعار مكتسبة (تكلفة مباشرة).

    only_manual: تعديلات المهندسين فقط (أثناء التحرير). وإلا كل بند مسعّر لم يأتِ من القاعدة
    نفسها (عند تقديم العرض أو ترسيته — أسعار اعتمدها الفريق فعلاً)."""
    from .database import get_db, now_iso, upsert_price_item
    from .tenancy import cid
    n = 0
    for l in lines or []:
        price = float(l.get("unit_price") or 0)
        name = (l.get("name") or "").strip()
        src = str(l.get("source") or "")
        if price <= 0 or len(name) < 4 or l.get("excluded") or l.get("children"):
            continue
        manual = src in ("معدّل يدوياً", "يدوي")
        if only_manual and not manual:
            continue
        if not manual and (src in _NOT_LEARNABLE or not src):
            continue
        code = _learn_code(name, l.get("unit", ""))
        note = f"{reason}{' — ' + ref if ref else ''} — المصدر قبل الاعتماد: {src or '—'} — {now_iso()[:10]}"
        item = upsert_price_item({"code": code, "category": f"أسعار مكتسبة — {reason}", "name": name[:400],
                                  "unit": l.get("unit") or "وحدة", "unit_price": round(price, 2), "notes": note})
        with get_db() as db:     # السعر المكتسب يدخل المطابقة الآلية دائماً
            db.execute("UPDATE price_items SET auto_match = 1 WHERE company_id = ? AND code = ?", (cid(), item["code"]))
        n += 1
    return n


# ================================================================ صحة قاعدة الأسعار
def price_base_health() -> dict:
    from datetime import datetime, timedelta
    from .boq_parser import _rate_book
    from .database import list_price_items, list_proposals_full
    items = list_price_items()
    learned = [i for i in items if str(i.get("code", "")).startswith(LEARN_PREFIX)]
    cutoff = (datetime.utcnow() - timedelta(days=365)).isoformat()
    stale = [i for i in items if (i.get("updated_at") or "") < cutoff]
    # تكرارات: نفس الاسم والوحدة بسعرين مختلفين بفارق كبير
    seen, dups = {}, []
    for i in items:
        k = (_norm(i.get("name", "")).lower(), unit_family(i.get("unit", "")))
        if k in seen and abs(float(seen[k]["unit_price"]) - float(i["unit_price"])) > 0.25 * max(1, float(seen[k]["unit_price"])):
            dups.append({"name": i["name"][:80], "a": seen[k]["unit_price"], "b": i["unit_price"],
                         "codes": [seen[k]["code"], i["code"]]})
        seen.setdefault(k, i)
    by_source, unpriced_lines, drafts_with_gaps = {}, 0, 0
    for p in list_proposals_full():
        if p["data"].get("reference") or p["data"].get("master"):
            continue
        gaps = 0
        for l in p["data"].get("boq") or []:
            if l.get("excluded"):
                continue
            src = str(l.get("source") or "—")
            key = ("تقديرات آلية — راجعها" if src.startswith(_ESTIMATED) else
                   "دفتر الأسعار المرجعية" if src.startswith("سعر مرجعي") else
                   "قاعدة أسعار الشركة" if src == "قاعدة الأسعار" else
                   "تعديلات المهندسين" if src in ("معدّل يدوياً", "يدوي") else
                   "بلا سعر" if not float(l.get("unit_price") or 0) else src[:30])
            by_source[key] = by_source.get(key, 0) + 1
            if not float(l.get("unit_price") or 0):
                gaps += 1
        unpriced_lines += gaps
        if gaps and p.get("status") == "draft":
            drafts_with_gaps += 1
    total_lines = sum(by_source.values()) or 1
    return {
        "items": len(items), "learned": len(learned), "rate_book": len(_rate_book()),
        "stale": len(stale), "duplicates": dups[:20], "duplicates_count": len(dups),
        "by_source": sorted(({"source": k, "count": v, "pct": round(v * 100 / total_lines, 1)}
                             for k, v in by_source.items()), key=lambda x: -x["count"]),
        "unpriced_lines": unpriced_lines, "drafts_with_gaps": drafts_with_gaps,
        "recent_learned": [{"name": i["name"][:90], "unit": i["unit"], "unit_price": i["unit_price"],
                            "category": i["category"]} for i in sorted(learned, key=lambda x: x.get("updated_at") or "",
                                                                        reverse=True)[:12]],
    }

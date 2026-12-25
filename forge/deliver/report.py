"""One content list, rendered to Word and PDF, so the two can never disagree. Plus the calculation workbook."""
from __future__ import annotations
from pathlib import Path
from forge.core.units import fmt, from_si

W = {"PASS": "Pass", "FAIL": "Fail", "COULD NOT VERIFY": "Could not verify"}


def _val(model, name, v):
    for group in (model.params, model.vars, model.outs):
        for i in group:
            if i.name == name:
                if isinstance(v, str): return v
                if getattr(i, "choices", None): return str(i.choices[int(v)])
                return fmt(v, i.unit)
    return v if isinstance(v, str) else f"{v:.4g}"


def content(project: dict) -> list[tuple]:
    b = [("title", project["title"]), ("p", f"Overall result: {project['status']}")]
    b += [("p", project["headline"])] if project.get("headline") else []
    b.append(("table", ["Item", "Design", "Result"], [[f"{k['id']} {k['title']}", k["design_text"], k["status"]] for k in project["packages"]], [.34, .44, .22]))
    b.append(("p", "A qualified engineer must review this before anything is built. FORGE marks what it could not verify instead of assuming it is fine."))
    for w in project["warnings"]: b.append(("li", w))
    for k in project["packages"]:
        b.append(("h1", f"{k['id']} {k['title']}"))
        if k["kind"] == "design": _design(b, k)
        elif k["kind"] == "chain": _chain(b, k)
        elif k["kind"] == "table": _tab(b, k)
        else:
            b.append(("p", k["reason"]))
            for r in k.get("needs", []): b.append(("li", r))
    return b


def _design(b, k):
    m = k["_model"]
    b.append(("p", f"Result: {k['status']}. {k['design_text']}."))
    if k.get("reason"): b.append(("p", k["reason"]))
    if k.get("image"): b.append(("img", k["image"]))
    b += [("h2", "Requirement checks"), ("table", ["Requirement", "Calculated", "Second method", "Result"], [[f"{c['id']}  {c['requirement']}", c["shown"], c["shown_second"] or "not needed", W[c["status"]]] for c in k["checks"]], [.42, .19, .2, .19])]
    b.append(("p", f"First method: {k['methods'][0]}. Second method: {k['methods'][1]}."))
    for c in k["checks"]: b.append(("li", f"{c['id']}: {c['source']}"))
    if k["unverified"]:
        b.append(("h2", "Statements that were not verified or not used"))
        for r in k["unverified"]: b.append(("li", r))
    b += [("h2", "Inputs"), ("table", ["Input", "Value", "Where it came from"], [[(m.param(n).desc or n), _val(m, n, v), k["sources"].get(n, "assumed" if any(a["slot"] == n for a in k["assumptions"]) else "not present" if m.param(n).optional else "carried from another item" if n in k.get("linked", {}) else "default")] for n, v in k["params"].items() if not (m.param(n).optional and n not in k["sources"] and v in (0.0, -1.0) and n not in k.get("linked", {}))], [.32, .2, .48])]
    if k["assumptions"]:
        b.append(("h2", "Assumptions to confirm"))
        for a in k["assumptions"]: b.append(("li", a["text"]))
    if k["conflicts"]:
        b.append(("h2", "Conflicts found in the documents"))
        for c in k["conflicts"]:
            u = c["used"] if isinstance(c["used"], str) else _val(m, c["slot"], c["used"])
            b.append(("li", f"{c['slot']}: {'; '.join(map(str, c['values']))}. Used {u}. {c['rule'][0].upper() + c['rule'][1:]}."))
    b += [("h2", "Alternatives considered"), ("table", ["Design", "Sizes", m.objective.replace("_", " ").capitalize(), "Smallest margin", "Outcome"], [[c["tag"], c["text"], c["objective_text"], f"{c['margin']:.1%}", c["outcome"]] for c in k["alternatives"]], [.14, .3, .18, .16, .22])]
    b.append(("p", f"{k['search']['evaluated']} designs were evaluated out of {k['search']['space']} possible ({', '.join(k['search']['methods'])})."))
    if k["court"]:
        b.append(("h2", "Challenges and repairs"))
        for c in k["court"]: b.append(("li", f"Round {c['round']}, {c['by']}: {c['claim']}. {c['action']}"))
    b.append(("h2", "Stress test and uncertainty"))
    if k["overload"].get("factor"): b.append(("p", f"With all loads scaled together, every check still passes up to {k['overload']['factor']:g} times the stated load. The first to fail is {k['overload']['mode']}."))
    u = k["uncertainty"]
    if u:
        top = ", ".join(list(u["sensitivity"])[:3])
        b.append(("p", f"With random scatter in the inputs, {u['pass_rate']:.0%} of {u['samples']} trials met every requirement" + (f"; the result depends most on {top}. " if top else ". ") + u["note"]))
    b.append(("p", f"Rounding check: at least {k['digits']:.0f} significant digits survive small changes in the inputs."))
    if k.get("twin"):
        t = k["twin"]
        b += [("h2", "3-D simulation"), ("p", t["text"])]
    if k["formulas"]:
        b.append(("h2", "Main equations"))
        for f in k["formulas"]: b.append(("li", f))
    b.append(("h2", "What was not checked"))
    for l in k["limitations"]: b.append(("li", l))
    if k["references"]: b += [("h2", "References"), ("p", "; ".join(k["references"]))]


def _chain(b, k):
    for r in k["results"]:
        b += [("p", f"{r['label']}: {r['shown']}"), ("table", ["Step", "Equation", "Value"], [[s["name"], s["equation"], s["shown"]] for s in r["steps"]], [.3, .45, .25])]
        b.append(("p", ("Cross-checked with: " + "; ".join(c["name"] for c in r["checks"]) + ".") if r["checks"] else "Checked by repeating the arithmetic to 50 digits. No second equation was available, so confirm that these equations fit your case."))
    if k["given"]: b += [("h2", "Given values"), ("table", ["Quantity", "Value", "Source"], k["given"], [.3, .2, .5])]


def _tab(b, k):
    for h, cols, rows in k["tables"]: b += [("h2", h), ("table", cols, rows, [1 / len(cols)] * len(cols))]
    b.append(("h2", "Checks"))
    for n, ok in k["checks_done"]: b.append(("li", f"{n}: {'yes' if ok else 'NO'}"))


def to_docx(blocks, path):
    import docx
    from docx.shared import Cm, Pt, RGBColor
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    d = docx.Document()
    s = d.sections[0]
    s.page_width, s.page_height, s.left_margin, s.right_margin, s.top_margin, s.bottom_margin = Cm(21), Cm(29.7), Cm(2), Cm(2), Cm(2), Cm(2)
    d.styles["Normal"].font.name, d.styles["Normal"].font.size = "Calibri", Pt(11)
    for n in ("Title", "Heading 1", "Heading 2"): d.styles[n].font.color.rgb = RGBColor(0x1F, 0x3A, 0x4D)
    for x in blocks:
        if x[0] == "title": d.add_heading(x[1], 0)
        elif x[0] in ("h1", "h2"): d.add_heading(x[1], int(x[0][1]))
        elif x[0] == "p": d.add_paragraph(x[1])
        elif x[0] == "li": d.add_paragraph(x[1], style="List Bullet")
        elif x[0] == "img": d.add_picture(str(x[1]), width=Cm(13))
        else:
            t = d.add_table(1, len(x[1]), style="Light Grid Accent 1")
            t.autofit = False
            for col, w in zip(t.columns, x[3]): col.width = Cm(17 * w)
            for r in [x[1]] + x[2]:
                cells = t.rows[0].cells if r is x[1] else t.add_row().cells
                for c, v, w in zip(cells, r, x[3]):
                    c.text, c.width = str(v), Cm(17 * w)
                    for q in c.paragraphs:
                        for run in q.runs: run.font.size, run.bold = Pt(9.5), r is x[1]
            h = OxmlElement("w:tblHeader"); h.set(qn("w:val"), "true"); t.rows[0]._tr.get_or_add_trPr().append(h)
            d.add_paragraph()
    d.save(path)


def _font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    import matplotlib
    f = Path(matplotlib.get_data_path()) / "fonts/ttf"
    if "Body" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("Body", str(f / "DejaVuSans.ttf"))); pdfmetrics.registerFont(TTFont("BodyB", str(f / "DejaVuSans-Bold.ttf")))


def to_pdf(blocks, path):
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    _font()
    ink = colors.HexColor("#1F3A4D")
    P = lambda n, **k: ParagraphStyle(n, fontName=k.pop("fontName", "Body"), **k)
    st = dict(title=P("t", fontName="BodyB", fontSize=19, leading=24, textColor=ink, spaceAfter=8), h1=P("h1", fontName="BodyB", fontSize=14, leading=18, textColor=ink, spaceBefore=14, spaceAfter=5, keepWithNext=1), h2=P("h2", fontName="BodyB", fontSize=11, leading=14, textColor=ink, spaceBefore=9, spaceAfter=3, keepWithNext=1),
              p=P("p", fontSize=9.5, leading=13, spaceAfter=5), li=P("li", fontSize=9.5, leading=13, leftIndent=12, bulletIndent=2, spaceAfter=2), c=P("c", fontSize=8.2, leading=10.5), ch=P("ch", fontName="BodyB", fontSize=8.2, leading=10.5))
    fl = []
    first = True
    for x in blocks:
        if x[0] == "h1":
            if not first: fl.append(PageBreak())
            first = False
        if x[0] == "li": fl.append(Paragraph(escape(x[1]), st["li"], bulletText="•"))
        elif x[0] == "img":
            im = Image(str(x[1])); k = 12.5 * cm / im.imageWidth
            im.drawWidth, im.drawHeight = 12.5 * cm, im.imageHeight * k; fl.append(im)
        elif x[0] == "table":
            t = Table([[Paragraph(escape(str(v)), st["ch"]) for v in x[1]]] + [[Paragraph(escape(str(v)), st["c"]) for v in r] for r in x[2]], colWidths=[17 * cm * w for w in x[3]], repeatRows=1)
            t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), .8, ink), ("LINEBELOW", (0, 1), (-1, -1), .25, colors.HexColor("#C9D3DA")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
            fl += [t, Spacer(1, 6)]
        else: fl.append(Paragraph(escape(x[1]), st[x[0]]))
    def foot(c, d):
        c.setFont("Body", 7.5); c.setFillColor(colors.HexColor("#5B6B76")); c.drawRightString(19 * cm, 1.1 * cm, f"Page {d.page}")
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm, title=blocks[0][1], author="FORGE", invariant=1).build(fl, onFirstPage=foot, onLaterPages=foot)


def to_xlsx(project, path):
    """Checks stay live: change a calculated value or limit and the margin and result update."""
    import xlsxwriter
    wb = xlsxwriter.Workbook(str(path))
    H, N, T = wb.add_format(dict(bold=1, bg_color="#1F3A4D", font_color="white", text_wrap=1, valign="top")), wb.add_format(dict(num_format="0.0000")), wb.add_format(dict(text_wrap=1, valign="top"))
    pc, good, bad, inp = wb.add_format(dict(num_format="0.0%")), wb.add_format(dict(font_color="#1B6E3C")), wb.add_format(dict(font_color="#B3261E", bold=1)), wb.add_format(dict(font_color="#1144AA"))
    s = wb.add_worksheet("Summary")
    s.set_column(0, 0, 34); s.set_column(1, 2, 44)
    s.write_row(0, 0, ["Item", "Design", "Result"], H)
    for i, k in enumerate(project["packages"]): s.write_row(i + 1, 0, [f"{k['id']} {k['title']}", k["design_text"], k["status"]], T)
    for k in project["packages"]:
        ws = wb.add_worksheet(k["id"])
        ws.set_column(0, 0, 40); ws.set_column(1, 6, 16); ws.set_column(7, 7, 70)
        r = 0
        if k["kind"] == "design":
            m = k["_model"]
            ws.write_row(r, 0, ["Check", "Unit", "Calculated", "Second method", "Rule", "Limit", "Margin", "Source"], H)
            ws.write(r, 8, "Result", H)
            for c in k["checks"]:
                r += 1
                u = c["unit"]
                v, lim = from_si(c["value"], u), from_si(c["limit"], u)
                ws.write(r, 0, f"{c['id']} {c['label']}"); ws.write(r, 1, u); ws.write_number(r, 2, v)
                if c["second_value"] is not None: ws.write_number(r, 3, from_si(c["second_value"], u))
                ws.write(r, 4, c["op"]); ws.write_number(r, 5, lim, inp)
                e = r + 1
                mg = ((lim - v) if c["op"] == "<=" else (v - lim)) / abs(lim) if lim else 0
                ws.write_formula(r, 6, f'=IF(F{e}=0,0,IF(E{e}="<=",F{e}-C{e},C{e}-F{e})/ABS(F{e}))', pc, mg)
                ws.write(r, 7, c["source"], T)
                ws.write_formula(r, 8, f'=IF(G{e}>=-0.000000001,"Pass","Fail")', None, "Pass" if mg >= -1e-9 else "Fail")
            ws.conditional_format(1, 8, r, 8, dict(type="cell", criteria="==", value='"Pass"', format=good)); ws.conditional_format(1, 8, r, 8, dict(type="cell", criteria="==", value='"Fail"', format=bad))
            r += 2
            ws.write_row(r, 0, ["Input", "Unit", "Value"], H)
            for n, v in k["params"].items():
                r += 1
                q = m.param(n)
                ws.write(r, 0, q.desc or n); ws.write(r, 1, q.unit); ws.write(r, 2, v if isinstance(v, str) else from_si(v, q.unit), inp)
            r += 2
            ws.write_row(r, 0, ["All results", "Unit", "Value"], H)
            for n, v in k["results_all"].items():
                o = next((o for o in m.outs if o.name == n), None)
                if v == v and abs(v) < 1e300:
                    r += 1
                    ws.write(r, 0, n.replace("_", " ")); ws.write(r, 1, o.unit if o else "SI"); ws.write_number(r, 2, from_si(v, o.unit) if o else v)
        elif k["kind"] == "chain":
            ws.write_row(r, 0, ["Quantity (SI)", "Unit", "Value", "Equation"], H)
            where = {}
            for n, u, v in k["given_si"]:
                r += 1; ws.write(r, 0, n); ws.write(r, 1, "SI"); ws.write_number(r, 2, v, inp); where[n] = f"$C${r+1}"
            import re
            for res in k["results"]:
                for st in res["steps"]:
                    if st["quantity"] in where: continue
                    r += 1
                    f = re.sub(r"[A-Za-z_]\w*", lambda q: where.get(q.group(), {"pi": "PI()", "sqrt": "SQRT", "exp": "EXP", "log": "LN"}.get(q.group(), q.group())), st["expr"]).replace("**", "^")
                    ws.write(r, 0, st["quantity"]); ws.write(r, 1, "SI"); ws.write_formula(r, 2, "=" + f, None, st["value"]); ws.write(r, 3, st["equation"]); where[st["quantity"]] = f"$C${r+1}"
        elif k["kind"] == "table":
            for h, cols, rows in k["tables"]:
                ws.write(r, 0, h, H); r += 1; ws.write_row(r, 0, cols, H)
                for row in rows: r += 1; ws.write_row(r, 0, row)
                r += 2
        else: ws.write(0, 0, k["reason"], T)
    wb.close()

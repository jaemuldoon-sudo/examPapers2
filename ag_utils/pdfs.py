"""Builds printable PDFs (student sheet + answer key) with fpdf2."""
import random
import re
from datetime import date

from fpdf import FPDF

GREEN = (29, 92, 54)
GREY = (90, 99, 94)

# The built-in PDF fonts only cover basic Latin characters, so swap the rest.
_REPLACE = {
    "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
    "…": "...", "→": "->", "←": "<-", "≤": "<=", "≥": ">=",
    "≈": "~", "•": "-", "€": "EUR ", "−": "-", " ": " ",
    "⁺": "+", "⁻": "-", "⁰": "0",
}
_REPLACE.update({chr(0x2080 + i): str(i) for i in range(10)})       # subscripts ₀-₉
_REPLACE.update({c: str(i) for i, c in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")})


def clean(text):
    text = str(text)
    for k, v in _REPLACE.items():
        text = text.replace(k, v)
    return text.encode("latin-1", "replace").decode("latin-1")


class _Sheet(FPDF):
    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(*GREY)
        self.cell(0, 6, f"LC Agricultural Science  |  Page {self.page_no()}", align="C")


def _new_sheet(title, topic, instructions):
    pdf = _Sheet(format="A4")
    pdf.set_margins(18, 16, 18)
    pdf.set_auto_page_break(True, 18)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.set_text_color(*GREEN)
    pdf.multi_cell(0, 9, clean(title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(*GREY)
    pdf.cell(0, 6, clean(f"Leaving Certificate Higher Level  |  {topic}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 8, "Name: ______________________________   Class: __________   Date: ____________",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_draw_color(*GREEN)
    pdf.set_line_width(0.6)
    pdf.line(18, pdf.get_y(), 192, pdf.get_y())
    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 10.5)
    pdf.multi_cell(0, 6, clean(instructions), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    return pdf


def _answer_key_heading(pdf, title):
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(*GREEN)
    pdf.cell(0, 9, "Answer key", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(*GREY)
    pdf.cell(0, 6, clean(f"{title}  |  for teacher use"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_text_color(0, 0, 0)


def _topic_label(topic):
    return "Mixed topics" if "Lucky dip" in topic else topic


# ------------------------------------------------------------------ TRUE/FALSE
def true_false_pdf(data, topic):
    pdf = _new_sheet(data["title"], _topic_label(topic),
                     "Read each statement carefully. Tick True or False. "
                     "For each false statement, write the correct version on the line provided.")
    for i, s in enumerate(data["statements"], 1):
        if pdf.get_y() > 245:
            pdf.add_page()
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(9, 6.5, f"{i}.")
        pdf.set_font("Helvetica", "", 11)
        pdf.multi_cell(0, 6.5, clean(s["statement"]), new_x="LMARGIN", new_y="NEXT")
        y = pdf.get_y() + 1.5
        pdf.set_draw_color(0, 0, 0)
        pdf.set_line_width(0.3)
        pdf.set_xy(27, y)
        pdf.cell(11, 6, "True")
        pdf.rect(39, y + 0.8, 4.5, 4.5)
        pdf.set_xy(50, y)
        pdf.cell(12, 6, "False")
        pdf.rect(63, y + 0.8, 4.5, 4.5)
        pdf.set_draw_color(170, 170, 170)
        pdf.line(74, y + 5.5, 192, y + 5.5)
        pdf.set_y(y + 11)

    _answer_key_heading(pdf, data["title"])
    for i, s in enumerate(data["statements"], 1):
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_text_color(*(GREEN if s["answer"] else (170, 40, 40)))
        pdf.cell(25, 6.5, f"{i}. {'TRUE' if s['answer'] else 'FALSE'}")
        pdf.set_text_color(0, 0, 0)
        pdf.set_font("Helvetica", "", 10.5)
        pdf.multi_cell(0, 6.5, clean(s["explanation"] or "-"), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1.5)
    return bytes(pdf.output())


# ------------------------------------------------------------- FILL IN BLANKS
def fill_blanks_pdf(data, topic, word_bank=True):
    instructions = "Fill in each numbered blank with the correct term."
    if word_bank:
        instructions += " Choose from the word bank below. Each word is used once."
    pdf = _new_sheet(data["title"], _topic_label(topic), instructions)

    if word_bank:
        words = [a["answer"] for a in data["answers"]]
        random.shuffle(words)
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_fill_color(245, 249, 244)
        pdf.set_draw_color(*GREEN)
        pdf.multi_cell(0, 8, clean("Word bank:   " + "     |     ".join(words)),
                       border=1, fill=True, align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(5)

    passage = re.sub(r"\[(\d+)\]", lambda m: f"({m.group(1)})________________", data["passage"])
    pdf.set_font("Helvetica", "", 12)
    pdf.multi_cell(0, 10, clean(passage), align="L", new_x="LMARGIN", new_y="NEXT")

    _answer_key_heading(pdf, data["title"])
    pdf.set_font("Helvetica", "", 11.5)
    for a in data["answers"]:
        extra = f"   (also accept: {', '.join(a['accept'])})" if a["accept"] else ""
        pdf.multi_cell(0, 7.5, clean(f"({a['n']})  {a['answer']}{extra}"), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def pdf_filename(kind, topic):
    slug = re.sub(r"[^a-z0-9]+", "_", _topic_label(topic).lower()).strip("_")[:40]
    return f"ag_{kind}_{slug}_{date.today():%Y%m%d}.pdf"

"""Convert strategy.md to PDF and DOCX with professional styling."""
import re
from fpdf import FPDF
from docx import Document
from docx.shared import Inches, Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import nsdecls
from docx.oxml import parse_xml

MD_PATH = "docs/strategy.md"
PDF_PATH = "docs/Ranger_Vault_Bot_Strategy.pdf"
DOCX_PATH = "docs/Ranger_Vault_Bot_Strategy.docx"


def clean_md(text):
    """Remove markdown formatting for plain text."""
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"\*(.*?)\*", r"\1", text)
    text = re.sub(r"`(.*?)`", r"\1", text)
    text = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", text)
    return text.strip()


def sanitize_latin(text):
    """Replace unicode chars that fpdf can't handle with latin-1 equivalents."""
    replacements = {
        "\u2014": "-",   # em dash
        "\u2013": "-",   # en dash
        "\u2018": "'",   # left single quote
        "\u2019": "'",   # right single quote
        "\u201c": '"',   # left double quote
        "\u201d": '"',   # right double quote
        "\u2022": "-",   # bullet
        "\u2026": "...", # ellipsis
        "\u2192": "->",  # right arrow
        "\u2190": "<-",  # left arrow
        "\u2265": ">=",  # >=
        "\u2264": "<=",  # <=
        "\u00d7": "x",   # multiplication sign
        "\u2248": "~",   # approximately
        "\u2260": "!=",  # not equal
        "\u03c3": "std dev", # sigma
        "\u2193": "v",   # down arrow
        "\u2191": "^",   # up arrow
        "\u21d2": "=>",  # double right arrow
        "\u2016": "||",  # double vertical line
        "|": "|",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    # Fallback: replace any remaining non-latin1 chars
    text = text.encode("latin-1", errors="replace").decode("latin-1")
    return text


def parse_md(path):
    """Parse markdown into structured blocks."""
    with open(path, "r") as f:
        lines = f.readlines()

    blocks = []
    in_code = False
    code_lines = []
    in_table = False
    table_rows = []

    def flush_table():
        nonlocal table_rows, in_table
        if table_rows:
            headers = [c.strip() for c in table_rows[0].strip("|").split("|")]
            data = []
            for row in table_rows[2:]:
                cells = [c.strip() for c in row.strip("|").split("|")]
                data.append(cells)
            blocks.append({"type": "table", "headers": headers, "rows": data})
        table_rows = []
        in_table = False

    def flush_code():
        nonlocal code_lines
        if code_lines:
            blocks.append({"type": "code", "text": "\n".join(code_lines)})
        code_lines = []

    for line in lines:
        raw = line.rstrip("\n")

        if raw.startswith("```"):
            if in_code:
                flush_code()
                in_code = False
            else:
                if in_table:
                    flush_table()
                in_code = True
            continue

        if in_code:
            code_lines.append(raw)
            continue

        if "|" in raw and raw.strip().startswith("|"):
            if not in_table:
                in_table = True
                table_rows = []
            table_rows.append(raw)
            continue
        elif in_table:
            flush_table()

        if raw.startswith("# "):
            blocks.append({"type": "h1", "text": raw[2:].strip()})
        elif raw.startswith("## "):
            blocks.append({"type": "h2", "text": raw[3:].strip()})
        elif raw.startswith("### "):
            blocks.append({"type": "h3", "text": raw[4:].strip()})
        elif raw.strip() == "---":
            blocks.append({"type": "hr"})
        elif raw.strip().startswith("- ") or raw.strip().startswith("* "):
            blocks.append({"type": "bullet", "text": raw.strip()[2:]})
        elif re.match(r"^\d+\.\s", raw.strip()):
            text = re.sub(r"^\d+\.\s", "", raw.strip())
            blocks.append({"type": "numbered", "text": text})
        elif raw.strip():
            blocks.append({"type": "paragraph", "text": raw.strip()})

    if in_table:
        flush_table()
    if in_code:
        flush_code()

    return blocks


# ═══════════════════════════════════════════════════════════
# PDF Generation
# ═══════════════════════════════════════════════════════════

class StrategyPDF(FPDF):
    def __init__(self):
        super().__init__()
        self.set_auto_page_break(auto=True, margin=20)

    def header(self):
        if self.page_no() > 1:
            self.set_font("Helvetica", "I", 8)
            self.set_text_color(120, 120, 120)
            self.cell(0, 10, "Ranger Vault Bot - Strategy Documentation", align="C")
            self.ln(5)

    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 10, f"Page {self.page_no()}/{{nb}}", align="C")

    def add_heading1(self, text):
        if self.page_no() > 1:
            self.add_page()
        self.set_font("Helvetica", "B", 24)
        self.set_text_color(15, 23, 42)
        self.cell(0, 14, sanitize_latin(clean_md(text)))
        self.ln(16)
        # Green underline
        self.set_draw_color(0, 212, 170)
        self.set_line_width(0.8)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(8)

    def add_heading2(self, text):
        self.ln(5)
        if self.get_y() > 240:
            self.add_page()
        self.set_font("Helvetica", "B", 16)
        self.set_text_color(30, 41, 59)
        self.cell(0, 10, sanitize_latin(clean_md(text)))
        self.ln(12)
        self.set_draw_color(229, 231, 235)
        self.set_line_width(0.4)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(4)

    def add_heading3(self, text):
        self.ln(3)
        self.set_font("Helvetica", "B", 13)
        self.set_text_color(55, 65, 81)
        self.cell(0, 8, sanitize_latin(clean_md(text)))
        self.ln(10)

    def add_paragraph(self, text):
        self.set_font("Helvetica", "", 10)
        self.set_text_color(31, 41, 55)
        cleaned = sanitize_latin(clean_md(text))
        self.multi_cell(0, 5.5, cleaned)
        self.ln(3)

    def add_bold_paragraph(self, text):
        """Handle paragraphs with bold segments."""
        self.set_font("Helvetica", "", 10)
        self.set_text_color(31, 41, 55)
        parts = re.split(r"(\*\*.*?\*\*)", text)
        for part in parts:
            if part.startswith("**") and part.endswith("**"):
                self.set_font("Helvetica", "B", 10)
                self.write(5.5, sanitize_latin(clean_md(part)))
                self.set_font("Helvetica", "", 10)
            else:
                self.write(5.5, sanitize_latin(clean_md(part)))
        self.ln(8)

    def add_bullet(self, text):
        self.set_font("Helvetica", "", 10)
        self.set_text_color(31, 41, 55)
        self.cell(8, 5.5, "-")
        self.multi_cell(0, 5.5, sanitize_latin(clean_md(text)))
        self.ln(1)

    def add_numbered(self, text, num=1):
        self.set_font("Helvetica", "", 10)
        self.set_text_color(31, 41, 55)
        self.cell(8, 5.5, f"{num}.")
        self.multi_cell(0, 5.5, sanitize_latin(clean_md(text)))
        self.ln(1)

    def add_code_block(self, text):
        self.ln(2)
        self.set_fill_color(30, 41, 59)
        self.set_text_color(226, 232, 240)
        self.set_font("Courier", "", 8.5)

        lines = text.split("\n")
        block_height = len(lines) * 4.5 + 8

        if self.get_y() + block_height > 270:
            self.add_page()

        y_start = self.get_y()
        self.rect(10, y_start, 190, block_height, "F")

        self.set_y(y_start + 4)
        for line in lines:
            self.set_x(14)
            self.cell(0, 4.5, sanitize_latin(line))
            self.ln(4.5)
        self.ln(5)
        self.set_text_color(31, 41, 55)

    def add_table(self, headers, rows):
        self.ln(3)
        num_cols = len(headers)
        col_width = 185 / num_cols

        # Estimate table height
        est_height = (len(rows) + 1) * 7
        if self.get_y() + est_height > 265:
            self.add_page()

        # Header
        self.set_fill_color(15, 23, 42)
        self.set_text_color(255, 255, 255)
        self.set_font("Helvetica", "B", 9)
        self.set_x(12.5)
        for h in headers:
            self.cell(col_width, 7, sanitize_latin(clean_md(h))[:40], border=1, fill=True)
        self.ln()

        # Rows
        self.set_font("Helvetica", "", 9)
        for i, row in enumerate(rows):
            if self.get_y() > 270:
                self.add_page()
                # Reprint header
                self.set_fill_color(15, 23, 42)
                self.set_text_color(255, 255, 255)
                self.set_font("Helvetica", "B", 9)
                self.set_x(12.5)
                for h in headers:
                    self.cell(col_width, 7, sanitize_latin(clean_md(h))[:40], border=1, fill=True)
                self.ln()
                self.set_font("Helvetica", "", 9)

            if i % 2 == 0:
                self.set_fill_color(249, 250, 251)
            else:
                self.set_fill_color(255, 255, 255)
            self.set_text_color(31, 41, 55)
            self.set_x(12.5)
            for j in range(min(len(row), num_cols)):
                self.cell(col_width, 7, sanitize_latin(clean_md(row[j]))[:45], border=1, fill=True)
            # Fill missing cells
            for j in range(len(row), num_cols):
                self.cell(col_width, 7, "", border=1, fill=True)
            self.ln()

        self.ln(5)


def generate_pdf():
    blocks = parse_md(MD_PATH)
    pdf = StrategyPDF()
    pdf.alias_nb_pages()
    pdf.add_page()

    # Title page
    pdf.ln(50)
    pdf.set_font("Helvetica", "B", 36)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 20, "Ranger Vault Bot", align="C")
    pdf.ln(22)
    pdf.set_font("Helvetica", "", 20)
    pdf.set_text_color(0, 212, 170)
    pdf.cell(0, 12, "Strategy Documentation", align="C")
    pdf.ln(20)
    pdf.set_font("Helvetica", "", 12)
    pdf.set_text_color(120, 120, 120)
    pdf.cell(0, 8, "AI-Powered SOL Trading Engine on Solana", align="C")
    pdf.ln(10)
    pdf.cell(0, 8, "Ranger Hackathon Submission | April 2026", align="C")
    pdf.ln(10)
    pdf.cell(0, 8, "github.com/Captain272/trade-bot", align="C")

    pdf.add_page()

    num_counter = 0
    for block in blocks:
        t = block["type"]
        if t == "h1":
            pdf.add_heading1(block["text"])
            num_counter = 0
        elif t == "h2":
            pdf.add_heading2(block["text"])
            num_counter = 0
        elif t == "h3":
            pdf.add_heading3(block["text"])
            num_counter = 0
        elif t == "paragraph":
            if "**" in block["text"]:
                pdf.add_bold_paragraph(block["text"])
            else:
                pdf.add_paragraph(block["text"])
            num_counter = 0
        elif t == "bullet":
            pdf.add_bullet(block["text"])
        elif t == "numbered":
            num_counter += 1
            pdf.add_numbered(block["text"], num_counter)
        elif t == "code":
            pdf.add_code_block(block["text"])
            num_counter = 0
        elif t == "table":
            pdf.add_table(block["headers"], block["rows"])
            num_counter = 0
        elif t == "hr":
            num_counter = 0

    pdf.output(PDF_PATH)
    print(f"PDF saved: {PDF_PATH}")


# ═══════════════════════════════════════════════════════════
# DOCX Generation
# ═══════════════════════════════════════════════════════════

def set_cell_shading(cell, color_hex):
    """Set cell background color."""
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{color_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def generate_docx():
    blocks = parse_md(MD_PATH)
    doc = Document()

    # Page setup
    section = doc.sections[0]
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.5)

    # Styles
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    style.font.color.rgb = RGBColor(0x1F, 0x29, 0x37)
    style.paragraph_format.space_after = Pt(6)
    style.paragraph_format.line_spacing = 1.15

    for level in range(1, 4):
        hs = doc.styles[f"Heading {level}"]
        hs.font.name = "Calibri"
        hs.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    doc.styles["Heading 1"].font.size = Pt(24)
    doc.styles["Heading 2"].font.size = Pt(18)
    doc.styles["Heading 3"].font.size = Pt(14)

    # Title page
    for _ in range(6):
        doc.add_paragraph()

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("Ranger Vault Bot")
    run.font.size = Pt(36)
    run.bold = True
    run.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("Strategy Documentation")
    run.font.size = Pt(20)
    run.font.color.rgb = RGBColor(0x00, 0xD4, 0xAA)

    doc.add_paragraph()

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("AI-Powered SOL Trading Engine on Solana")
    run.font.size = Pt(12)
    run.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("Ranger Hackathon Submission | April 2026")
    run.font.size = Pt(12)
    run.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("github.com/Captain272/trade-bot")
    run.font.size = Pt(12)
    run.font.color.rgb = RGBColor(0x00, 0xD4, 0xAA)

    doc.add_page_break()

    # Content
    for block in blocks:
        t = block["type"]

        if t == "h1":
            doc.add_heading(block["text"], level=1)
        elif t == "h2":
            doc.add_heading(block["text"], level=2)
        elif t == "h3":
            doc.add_heading(block["text"], level=3)
        elif t == "paragraph":
            text = block["text"]
            p = doc.add_paragraph()
            parts = re.split(r"(\*\*.*?\*\*)", text)
            for part in parts:
                if part.startswith("**") and part.endswith("**"):
                    run = p.add_run(clean_md(part))
                    run.bold = True
                else:
                    p.add_run(clean_md(part))
        elif t == "bullet":
            p = doc.add_paragraph(clean_md(block["text"]), style="List Bullet")
            p.paragraph_format.space_after = Pt(2)
        elif t == "numbered":
            p = doc.add_paragraph(clean_md(block["text"]), style="List Number")
            p.paragraph_format.space_after = Pt(2)
        elif t == "code":
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(8)
            run = p.add_run(block["text"])
            run.font.name = "Consolas"
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
        elif t == "table":
            headers = block["headers"]
            rows = block["rows"]
            num_cols = len(headers)

            table = doc.add_table(rows=1 + len(rows), cols=num_cols)
            table.style = "Table Grid"
            table.alignment = WD_TABLE_ALIGNMENT.CENTER

            # Header row
            for i, h in enumerate(headers):
                cell = table.rows[0].cells[i]
                cell.text = clean_md(h)
                set_cell_shading(cell, "0F172A")
                for p in cell.paragraphs:
                    for run in p.runs:
                        run.bold = True
                        run.font.size = Pt(10)
                        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                        run.font.name = "Calibri"

            # Data rows
            for r_idx, row_data in enumerate(rows):
                for c_idx in range(min(len(row_data), num_cols)):
                    cell = table.rows[r_idx + 1].cells[c_idx]
                    cell.text = clean_md(row_data[c_idx])
                    if r_idx % 2 == 0:
                        set_cell_shading(cell, "F9FAFB")
                    for p in cell.paragraphs:
                        for run in p.runs:
                            run.font.size = Pt(10)
                            run.font.name = "Calibri"

            doc.add_paragraph()  # spacing
        elif t == "hr":
            pass

    doc.save(DOCX_PATH)
    print(f"DOCX saved: {DOCX_PATH}")


if __name__ == "__main__":
    generate_pdf()
    generate_docx()

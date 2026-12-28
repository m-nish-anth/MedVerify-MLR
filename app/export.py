"""New training editions from immutable bodies. No arbitrary Word or HTML input."""

from html import escape
from io import BytesIO


def render(asset, fmt):
    title = f"{asset['product']} | Revision {asset['revision']} | {asset['id']}"
    warning = "SYNTHETIC TRAINING DRAFT  /  NOT FOR DISTRIBUTION"
    out = BytesIO()
    if fmt == "docx":
        from docx import Document

        doc = Document()
        doc.sections[0].header.paragraphs[0].text = warning
        doc.add_heading(title, 0)
        for b in asset["blocks"]:
            doc.add_paragraph(b["text"], style="Heading 2" if b["style"] == "heading" else "Normal")
        doc.save(out)
        return out.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if fmt != "pdf":
        raise ValueError("Unsupported file type")
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    from review.service import Fault

    try:
        for b in asset["blocks"]:
            b["text"].encode("cp1252")
    except UnicodeEncodeError as exc:
        raise Fault(422, "Use DOCX to preserve the full Unicode text of this asset") from exc

    def furniture(canvas, doc):
        canvas.setFillColorRGB(0.30, 0.25, 0.68)
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawString(52, doc.pagesize[1] - 36, warning)
        canvas.drawRightString(doc.pagesize[0] - 52, 32, f"MedVerify MLR   /   {doc.page}")

    styles = getSampleStyleSheet()
    story = [Paragraph(escape(title), styles["Title"]), Spacer(1, 8)]
    for b in asset["blocks"]:
        body = escape(b["text"]).replace("\n", "<br/>")
        story.extend(
            [
                Paragraph(body, styles["Heading2" if b["style"] == "heading" else "BodyText"]),
                Spacer(1, 5),
            ]
        )
    SimpleDocTemplate(out, topMargin=60, bottomMargin=56, leftMargin=52, rightMargin=52).build(
        story, onFirstPage=furniture, onLaterPages=furniture
    )
    return out.getvalue(), "application/pdf"

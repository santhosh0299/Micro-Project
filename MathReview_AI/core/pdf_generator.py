from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import mm
from xml.sax.saxutils import escape

def create_solution_pdf(solution, output_path):
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="MRTitle", parent=styles["Title"], textColor=colors.HexColor("#183153"), spaceAfter=10))
    styles.add(ParagraphStyle(name="MRStep", parent=styles["Heading3"], textColor=colors.HexColor("#245b9e"), spaceBefore=10))
    doc = SimpleDocTemplate(str(output_path), pagesize=A4, rightMargin=18*mm, leftMargin=18*mm, topMargin=18*mm, bottomMargin=18*mm)
    story = [Paragraph("MathReview AI", styles["MRTitle"]),
             Paragraph("Step-by-Step Mathematical Solution", styles["Heading2"]),
             Spacer(1, 8),
             Paragraph("<b>Question:</b> " + escape(solution.get("question","")), styles["BodyText"]),
             Spacer(1, 8)]
    if solution.get("given"):
        story.append(Paragraph("<b>Given:</b>", styles["Heading3"]))
        for item in solution["given"]:
            story.append(Paragraph(escape(item), styles["BodyText"]))
    for i, step in enumerate(solution.get("steps",[]),1):
        story.append(Paragraph(f"Step {i}: {escape(step.get('title','Calculation'))}", styles["MRStep"]))
        story.append(Paragraph("<b>Formula:</b> " + escape(step.get("formula","")), styles["BodyText"]))
        story.append(Paragraph("<b>Calculation:</b> " + escape(step.get("calculation","")), styles["BodyText"]))
    story += [Spacer(1,12), Paragraph("<b>Final Answer:</b> " + escape(str(solution.get("final_answer",""))), styles["Heading2"]),
              Spacer(1,8), Paragraph(escape(solution.get("verification_label","")), styles["Italic"])]
    doc.build(story)
    return output_path

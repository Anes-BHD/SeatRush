"""Draws one ticket as a one-page PDF."""
import io
from pathlib import Path

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor, white
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

WIDTH, HEIGHT = 200 * mm, 80 * mm
STUB_AT = 145 * mm
INK, STOCK, HALL = HexColor("#111640"), HexColor("#F7CF46"), HexColor("#232E86")

_DEJAVU = Path("/usr/share/fonts/truetype/dejavu")
if (_DEJAVU / "DejaVuSans.ttf").exists():
    pdfmetrics.registerFont(TTFont("Body", _DEJAVU / "DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont("Bold", _DEJAVU / "DejaVuSans-Bold.ttf"))
    BODY, BOLD = "Body", "Bold"
else:
    BODY, BOLD = "Helvetica", "Helvetica-Bold"


def _fit(pdf, text: str, font: str, size: float, width: float, x: float, y: float) -> None:
    """Draw text, shrinking and then cutting it so it stays inside width."""
    while size > 9 and pdf.stringWidth(text, font, size) > width:
        size -= 1
    if pdf.stringWidth(text, font, size) > width:
        while text and pdf.stringWidth(text + "…", font, size) > width:
            text = text[:-1]
        text += "…"
    pdf.setFont(font, size)
    pdf.drawString(x, y, text)


def render(event_name: str, venue: str, seat: str, buyer: str, order_id: str) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(WIDTH, HEIGHT))
    pdf.setTitle(f"SeatRush ticket, seat {seat}")

    pdf.setFillColor(STOCK)
    pdf.rect(0, 0, WIDTH, HEIGHT, stroke=0, fill=1)
    pdf.setFillColor(HALL)
    pdf.rect(0, HEIGHT - 16 * mm, STUB_AT, 16 * mm, stroke=0, fill=1)
    pdf.setFillColor(white)
    pdf.setFont(BOLD, 14)
    pdf.drawString(10 * mm, HEIGHT - 10.5 * mm, "SeatRush")

    pdf.setFillColor(INK)
    _fit(pdf, event_name, BOLD, 26, STUB_AT - 20 * mm, 10 * mm, 47 * mm)
    _fit(pdf, venue, BODY, 13, STUB_AT - 20 * mm, 10 * mm, 39 * mm)
    pdf.setFont(BODY, 9)
    pdf.drawString(10 * mm, 24 * mm, "Ticket holder")
    pdf.drawString(10 * mm, 9 * mm, f"Order {order_id}")
    _fit(pdf, buyer, BOLD, 17, STUB_AT - 20 * mm, 10 * mm, 17 * mm)

    pdf.setStrokeColor(INK)
    pdf.setDash(2, 3)
    pdf.line(STUB_AT, 0, STUB_AT, HEIGHT)
    pdf.setFont(BODY, 9)
    pdf.drawString(STUB_AT + 8 * mm, HEIGHT - 12 * mm, "Seat")
    _fit(pdf, seat, BOLD, 40, 40 * mm, STUB_AT + 8 * mm, HEIGHT - 28 * mm)

    qr = QrCodeWidget(order_id)
    left, bottom, right, top = qr.getBounds()
    size = 34 * mm
    drawing = Drawing(size, size, transform=[size / (right - left), 0, 0, size / (top - bottom), 0, 0])
    drawing.add(qr)
    renderPDF.draw(drawing, pdf, STUB_AT + 10 * mm, 8 * mm)

    pdf.showPage()
    pdf.save()
    return buffer.getvalue()

"""PDF capital-gains statement generator for SI-Trader.

Dependency-free PDF writer (stdlib only) that produces a printable
Financial-Year capital-gains statement from a ``FYStatement`` object.

PDF format: minimal PDF 1.4 with Helvetica fonts, table layout for gain
lots, and summary totals. Suitable for tax filing and record keeping.
"""

from __future__ import annotations

from typing import List


class _PDF:
    """Tiny PDF document builder (stdlib only)."""

    def build(self, pages: List[str]) -> bytes:
        """Build PDF from a list of page content streams."""
        objects: List[str] = []
        def emit(content: str) -> int:
            objects.append(content)
            return len(objects)
        normal = emit("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        bold = emit("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
        pages_ref = emit("")
        page_refs = []
        for page in pages:
            content = emit(
                f"<< /Length {len(page.encode('latin-1'))} >>\nstream\n{page}\nendstream"
            )
            page_refs.append(emit(f"<< /Type /Page /Parent {pages_ref} 0 R /MediaBox [0 0 612 842] "
                f"/Resources << /Font << /Helvetica {normal} 0 R /Helvetica-Bold {bold} 0 R >> >> /Contents {content} 0 R >>"))
        kids = " ".join(f"{ref} 0 R" for ref in page_refs)
        objects[pages_ref-1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>"
        catalog_ref = emit(f"<< /Type /Catalog /Pages {pages_ref} 0 R >>")
        info_ref = emit("<< /Title (SI-Trader Capital Gains Statement) /Author (SI-Trader Platform) >>")
        buf = bytearray(b"%PDF-1.4\n")
        offsets = []
        for index, obj in enumerate(objects, 1):
            offsets.append(len(buf))
            buf.extend(f"{index} 0 obj\n{obj}\nendobj\n".encode("latin-1"))
        xref_offset = len(buf)
        buf.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode("ascii"))
        for offset in offsets:
            buf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
        buf.extend(f"trailer\n<< /Size {len(objects)+1} /Root {catalog_ref} 0 R /Info {info_ref} 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii"))
        return bytes(buf)


# ---------------------------------------------------------------------------
# PDF content generation (Helvetica text)
# ---------------------------------------------------------------------------

def _escape_pdf_string(s: str) -> str:
    """Escape a string for use in a PDF string literal."""
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _money(v: float) -> str:
    return f"Rs.{v:,.2f}"


def _date(d) -> str:
    return d.isoformat() if hasattr(d, "isoformat") else str(d)


def build_statement_pdf(statement) -> bytes:
    """Build a capital-gains statement PDF from an FYStatement object.

    Returns PDF bytes.
    """
    lines: List[str] = []
    pages: List[str] = []

    def text(x: float, y: float, s: str, size: float = 10, bold: bool = False):
        font = "Helvetica-Bold" if bold else "Helvetica"
        lines.append(f"BT /{font} {size} Tf {x:.2f} {y:.2f} Td ({_escape_pdf_string(s)}) Tj ET")

    def line(x1: float, y1: float, x2: float, y2: float, w: float = 0.5):
        lines.append(f"{w:.2f} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S")

    from datetime import datetime

    # Header
    text(50, 780, "SI-Trader Capital Gains Statement", 16, True)
    text(50, 760, "Nifty 100 WeeklyAlpha Platform · Indian Equity Tax Statement", 10)
    text(50, 748, f"Financial Year: {statement.financial_year}", 10, True)
    text(50, 736, f"Period: {_date(statement.fy_start)} to {_date(statement.fy_end)}", 10)
    text(50, 724, f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", 8)
    line(50, 718, 550, 718, 1)

    # Summary table
    y = 690
    text(50, y, "Summary", 12, True)
    y -= 18
    summary_rows = [
        ("Short-Term Capital Gains (STCG)", _money(statement.stcg_total), f"Base tax @{statement.stcg_rate*100:g}%"),
        ("Long-Term Capital Gains (LTCG)", _money(statement.ltcg_total), f"Base tax @{statement.ltcg_rate*100:g}%"),
        ("LTCG Exemption Used", _money(statement.ltcg_exemption_used), f"Limit {_money(statement.ltcg_exemption)}"),
        ("Total Capital Gains", _money(statement.total_gain), ""),
        ("Estimated Base Tax", _money(statement.total_tax), ""),
        ("Net Gain After Tax", _money(statement.net_gain_after_tax), ""),
    ]
    for label, val, note in summary_rows:
        text(50, y, label, 10)
        text(400, y, val, 10)
        text(480, y, note, 8)
        y -= 16

    line(50, y, 550, y, 1)
    y -= 20

    # Lot details table
    text(50, y, "Gain/Lot Details", 12, True)
    y -= 18
    headers = ["Symbol", "Buy Date", "Sell Date", "Qty", "Buy Price", "Sell Price", "Gain", "Tax", "Term"]
    col_x = [50, 110, 170, 220, 260, 320, 380, 440, 490]
    for h, x in zip(headers, col_x):
        text(x, y, h, 8, True)
    y -= 14
    line(50, y, 550, y, 0.5)
    y -= 10

    for g in statement.gains:
        row = [
            g.symbol,
            _date(g.buy_date),
            _date(g.sell_date),
            str(g.quantity),
            f"{g.buy_price:.2f}",
            f"{g.sell_price:.2f}",
            _money(g.net_gain),
            _money(g.tax),
            g.term,
        ]
        for val, x in zip(row, col_x):
            text(x, y, val, 7.5)
        y -= 13
        if y < 80:
            pages.append("\n".join(lines))
            lines = []
            text(50, 790, "Capital Gains Statement - continued", 12, True)
            y = 770
            for heading, x in zip(headers, col_x):
                text(x, y, heading, 8, True)
            y -= 18

    line(50, y, 550, y, 0.5)
    y -= 16
    text(50, y, f"Total Lots: {len(statement.gains)}  |  Total Gain: {_money(statement.total_gain)}  |  Total Tax: {_money(statement.total_tax)}", 9, True)
    y -= 14
    text(50, y, "Listed STT-paid equity base estimate. Excludes cess, surcharge, personal exemptions and carryforwards.", 7.5)
    text(50, y - 10, "This is a computer-generated statement. Consult a CA for tax filing.", 7.5)

    pages.append("\n".join(lines))
    pdf = _PDF()
    return pdf.build(pages)


__all__ = ["build_statement_pdf"]

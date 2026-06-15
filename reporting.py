from io import BytesIO

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def excel_bytes(data: pd.DataFrame) -> bytes:
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        data.to_excel(writer, index=False, sheet_name="Requisiciones")
        if not data.empty:
            by_station = data.groupby("ESTACION", as_index=False).agg(
                REQUISICIONES=("ID_REQUISICION", "nunique"),
                SOLICITADO=("SOLICITADO", "sum"),
                DESPACHADO=("DESPACHADO", "sum"),
            )
            by_product = data.groupby(["PRODUCTO", "UNIDAD"], as_index=False).agg(
                VECES=("ID_REQUISICION", "nunique"),
                SOLICITADO=("SOLICITADO", "sum"),
                DESPACHADO=("DESPACHADO", "sum"),
            ).sort_values("SOLICITADO", ascending=False)
            by_station.to_excel(writer, index=False, sheet_name="Por estacion")
            by_product.to_excel(writer, index=False, sheet_name="Por producto")
    return output.getvalue()


def pdf_bytes(data: pd.DataFrame, title: str = "Reporte de requisiciones") -> bytes:
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(letter),
        rightMargin=0.35 * inch,
        leftMargin=0.35 * inch,
        topMargin=0.4 * inch,
        bottomMargin=0.4 * inch,
    )
    styles = getSampleStyleSheet()
    story = [Paragraph(title, styles["Title"]), Spacer(1, 12)]
    columns = ["FECHA", "ID_REQUISICION", "ESTACION", "PRODUCTO", "UNIDAD", "SOLICITADO", "DESPACHADO", "ESTADO"]
    available = [column for column in columns if column in data.columns]
    rows = [available]
    for _, row in data.head(300).iterrows():
        rows.append([str(row[column])[:34] for column in available])
    if len(rows) == 1:
        story.append(Paragraph("No hay datos para los filtros seleccionados.", styles["BodyText"]))
    else:
        table = Table(rows, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#111827")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(table)
    document.build(story)
    return output.getvalue()

"""Relatórios PDF para resultados HH já calculados e aprovados."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from km.domain.roles import normalize_role_label

REQUIRED_HEADERS = ("empresa", "plataforma", "cargo", "hh")
UNKNOWN_ROLE = "Não informado"


@dataclass(frozen=True, slots=True)
class ReportLine:
    company: str
    platform: str
    source_role: str
    hours: Decimal


def parse_normalized_csv(payload: bytes) -> list[ReportLine]:
    """Read UTF-8 CSV with company/platform/role and pre-calculated HH."""
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("O CSV deve estar em UTF-8.") from exc
    reader = csv.DictReader(io.StringIO(text), delimiter=",")
    headers = {str(header).strip().casefold(): header for header in (reader.fieldnames or [])}
    missing = [name for name in REQUIRED_HEADERS if name not in headers]
    if missing:
        raise ValueError("Cabeçalhos obrigatórios ausentes: " + ", ".join(missing))
    rows: list[ReportLine] = []
    for row_number, row in enumerate(reader, start=2):
        company = (row.get(headers["empresa"]) or "").strip()
        platform = (row.get(headers["plataforma"]) or "").strip()
        role = (row.get(headers["cargo"]) or "").strip()
        raw_hours = (row.get(headers["hh"]) or "").strip()
        if not company or not platform:
            raise ValueError(f"Linha {row_number}: empresa e plataforma são obrigatórias.")
        try:
            hours = Decimal(raw_hours)
        except InvalidOperation as exc:
            raise ValueError(
                f"Linha {row_number}: HH deve usar ponto decimal, por exemplo 1.25."
            ) from exc
        if not hours.is_finite():
            raise ValueError(f"Linha {row_number}: HH deve ser um número finito.")
        rows.append(ReportLine(company, platform, role, hours))
    if not rows:
        raise ValueError("O CSV não contém linhas de dados.")
    return rows


def _resolve_role(
    label: str,
    canonical_roles: Mapping[str, str],
    aliases: Mapping[str, str],
) -> str | None:
    normalized = normalize_role_label(label)
    if not normalized:
        return None
    if normalized in canonical_roles:
        return canonical_roles[normalized]
    return aliases.get(normalized)


def _format_hours(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text


def _safe_filename(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", value).strip("_")
    return slug[:48] or "grupo"


def build_pdf(
    company: str,
    platform: str,
    lines: list[ReportLine],
    canonical_roles: Mapping[str, str],
    aliases: Mapping[str, str],
) -> tuple[bytes, int]:
    grouped: dict[str, Decimal] = defaultdict(Decimal)
    unknown_count = 0
    for line in lines:
        role = _resolve_role(line.source_role, canonical_roles, aliases)
        if role is None:
            role = UNKNOWN_ROLE
            unknown_count += 1
        grouped[role] += line.hours

    styles = getSampleStyleSheet()
    title = ParagraphStyle("KMTitle", parent=styles["Title"], alignment=TA_CENTER, fontSize=16)
    heading = ParagraphStyle("KMHeading", parent=styles["Heading2"], fontSize=11, spaceBefore=8)
    story = [
        Paragraph("Relatório de Medição — KM", title),
        Spacer(1, 5 * mm),
        Paragraph(f"<b>Empresa:</b> {escape(company)}", styles["Normal"]),
        Paragraph(f"<b>Plataforma:</b> {escape(platform)}", styles["Normal"]),
        Spacer(1, 4 * mm),
    ]
    if unknown_count:
        story.extend([
            Paragraph(
                f"Aviso: {unknown_count} registro(s) com cargo ausente ou sem mapeamento "
                f"aprovado foram agrupados em ‘{UNKNOWN_ROLE}’.",
                styles["BodyText"],
            ),
            Spacer(1, 3 * mm),
        ])

    summary: list[list[str]] = [["Cargo", "Total HH"]]
    for role in sorted(grouped, key=lambda item: item.casefold()):
        total = grouped[role]
        story.append(Paragraph(escape(role), heading))
        section_table = Table(
            [["Total HH da seção", _format_hours(total)]],
            colWidths=[120 * mm, 45 * mm],
        )
        section_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.whitesmoke),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("PADDING", (0, 0), (-1, -1), 6),
        ]))
        story.extend([section_table, Spacer(1, 2 * mm)])
        summary.append([role, _format_hours(total)])

    story.append(Paragraph("Resumo de HH por cargo", styles["Heading2"]))
    summary_table = Table(summary, repeatRows=1, colWidths=[120 * mm, 45 * mm])
    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#16324f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
        ("ALIGN", (1, 1), (1, -1), "RIGHT"),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.extend([summary_table, Spacer(1, 3 * mm)])
    total_all = sum(grouped.values(), Decimal(0))
    story.append(Paragraph(f"<b>Total geral HH:</b> {_format_hours(total_all)}", styles["Normal"]))

    output = io.BytesIO()
    SimpleDocTemplate(output, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm).build(story)
    return output.getvalue(), unknown_count


def generate_pdf_archive(
    rows: list[ReportLine],
    canonical_roles: Mapping[str, str],
    aliases: Mapping[str, str],
) -> tuple[bytes, int, int]:
    groups: dict[tuple[str, str], list[ReportLine]] = defaultdict(list)
    for row in rows:
        groups[(row.company, row.platform)].append(row)
    archive = io.BytesIO()
    unknown_total = 0
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for index, ((company, platform), group_rows) in enumerate(sorted(groups.items()), start=1):
            pdf, unknown_count = build_pdf(company, platform, group_rows, canonical_roles, aliases)
            unknown_total += unknown_count
            name = f"{index:03d}_{_safe_filename(company)}_{_safe_filename(platform)}.pdf"
            bundle.writestr(name, pdf)
    return archive.getvalue(), len(groups), unknown_total

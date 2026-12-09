import io
import zipfile
from decimal import Decimal

import pytest

from km.reports.pdf import ReportLine, generate_pdf_archive, parse_normalized_csv


def test_parse_normalized_report_csv():
    rows = parse_normalized_csv(
        b"empresa,plataforma,cargo,hh\nAcme,P1,Operador,1.25\n"
    )
    assert rows == [ReportLine("Acme", "P1", "Operador", Decimal("1.25"))]


def test_parse_rejects_missing_required_columns():
    with pytest.raises(ValueError, match="ausentes"):
        parse_normalized_csv(b"empresa,hh\nAcme,1")


def test_pdf_archive_has_one_pdf_per_company_platform_and_unknown_warning():
    rows = [
        ReportLine("Acme", "P1", "Operador", Decimal("2.5")),
        ReportLine("Acme", "P1", "", Decimal(1)),
        ReportLine("Acme", "P2", "Cargo desconhecido", Decimal(3)),
    ]
    pdf_zip, document_count, unknown_count = generate_pdf_archive(
        rows,
        {"operador": "Operador"},
        {},
    )
    with zipfile.ZipFile(io.BytesIO(pdf_zip)) as archive:
        pdfs = [archive.read(name) for name in archive.namelist()]
    assert document_count == 2
    assert unknown_count == 2
    assert len(pdfs) == 2
    assert all(pdf.startswith(b"%PDF-") for pdf in pdfs)

"""Generate PDF reports from already calculated HH."""
from collections.abc import Mapping

from km.reports.pdf import ReportLine, generate_pdf_archive


def generate_reports(
    rows: list[ReportLine],
    canonical_roles: Mapping[str, str],
    aliases: Mapping[str, str],
) -> tuple[bytes, int, int]:
    return generate_pdf_archive(rows, canonical_roles, aliases)

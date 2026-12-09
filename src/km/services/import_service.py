"""Validate normalized report files."""
from km.reports.pdf import ReportLine, parse_normalized_csv


def parse_report_csv(payload: bytes) -> list[ReportLine]:
    return parse_normalized_csv(payload)

"""Pure parser for Screener's supplemental peer-table response."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ...core.nums import clean_text, missing_kind
from .company import SourceCell, _first_link, _node_text


METRICS_BY_TOOLTIP = {
    "Current Price": ("current_price", "INR", "1"),
    "Price to Earning": ("price_to_earnings", "RATIO", "1"),
    "Market Capitalization": ("market_cap", "INR_CRORE", "10000000"),
    "Dividend yield": ("dividend_yield", "PERCENT_POINT", "1"),
    "Net Profit latest quarter": ("net_profit_latest_quarter", "INR_CRORE", "10000000"),
    "YOY Quarterly profit growth": ("quarterly_profit_growth_yoy", "PERCENT_POINT", "1"),
    "Sales latest quarter": ("sales_latest_quarter", "INR_CRORE", "10000000"),
    "YOY Quarterly sales growth": ("quarterly_sales_growth_yoy", "PERCENT_POINT", "1"),
    "Return on capital employed": ("roce", "PERCENT_POINT", "1"),
}

_PEER_NUMBER = (
    r"[+\-−]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+|"
    r"[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3})(?:\.[0-9]+)?"
)


def _peer_decimal(display: str, unit: str | None) -> str | None:
    if unit is None:
        return None
    suffix = r"(?: ?%)?" if unit == "PERCENT_POINT" else ""
    match = re.fullmatch(f"({_PEER_NUMBER}){suffix}", display)
    return match[1].replace(",", "").replace("−", "-") if match else None


def _header_tooltip(header: Tag) -> str:
    attribute = clean_text(header.get("data-tooltip"))
    nested = header.select(".has-tooltip > .tooltip")
    if len(nested) > 1:
        raise ValueError("Peer header has multiple tooltips")
    text = clean_text(nested[0].get_text(" ", strip=True)) if nested else ""
    if attribute and text and attribute != text:
        raise ValueError("Peer header tooltips conflict")
    return attribute or text


@dataclass(frozen=True)
class PeerObservation:
    row_kind: str
    peer_source_company_id: str | None
    peer_name_raw: str
    peer_source_url: str | None
    is_subject_company: bool
    row: int
    column: int
    metric_code: str | None
    metric_label_raw: str
    display_value: str
    value_decimal: str | None
    unit_code: str | None
    scale_multiplier: str | None
    missing_kind: str | None


@dataclass
class ParsedPeerTable:
    heading: str = "Peer comparison"
    cells: list[SourceCell] = field(default_factory=list)
    observations: list[PeerObservation] = field(default_factory=list)


def _headers(table: Tag) -> list[Tag]:
    first_row = table.select_one("tbody > tr")
    if not isinstance(first_row, Tag):
        raise ValueError("Peer table has no header row")
    headers = first_row.find_all("th", recursive=False)
    if len(headers) < 3:
        raise ValueError("Peer table headers are missing")
    if any(int(h.get("rowspan", 1)) != 1 or int(h.get("colspan", 1)) != 1 for h in headers):
        raise ValueError("Peer header spans are unsupported")
    return headers


def has_inline_peer_table(content: bytes) -> bool:
    """A real table in the captured peer section; placeholders retain XHR fallback."""
    section = BeautifulSoup(content, "html.parser").select_one("#peers")
    return isinstance(section, Tag) and section.find("table") is not None


def _logical_cells(
    nodes: list[Tag], headers: list[Tag],
    metrics: list[tuple[str | None, str | None, str | None]], metadata: list[bool],
    identity_columns: int, row: int, final_row: int, covered_through: dict[int, int],
) -> list[tuple[int, Tag, bool]]:
    column = 0
    result = []
    for node in nodes:
        while covered_through.get(column, 0) >= row:
            column += 1
        span = int(node.get("colspan", 1))
        height = int(node.get("rowspan", 1))
        columns = range(column, column + span)
        if (span < 1 or height < 1 or column + span > len(headers)
                or row + height - 1 > final_row
                or any(covered_through.get(c, 0) >= row for c in columns)):
            raise ValueError("Peer row has unsupported spans or width")
        grouped = span > 1 or height > 1
        if grouped and (column < identity_columns or "row-group-label" not in node.get("class", ()) or any(
                metrics[c][0] is not None or metadata[c] for c in columns)):
            raise ValueError("Peer grouped label spans recognized metrics or is unmarked")
        if height > 1:
            if (node.get("data-column-group") != "key-insights"
                    or any(headers[c].get("data-column-group") != "key-insights" for c in columns)):
                raise ValueError("Peer rowspan requires a declared custom column group")
            covered_through.update((c, row + height - 1) for c in columns)
        result.append((column, node, grouped))
        column += span
    while covered_through.get(column, 0) >= row:
        column += 1
    if column != len(headers):
        raise ValueError("Peer row has an unexpected column count")
    return result


def _inline_subject_url(soup: BeautifulSoup, expected_source_company_id: str | None) -> str:
    infos = soup.select("#company-info")
    canonicals = soup.select('link[rel="canonical"]')
    if len(infos) != 1 or len(canonicals) != 1:
        raise ValueError("Inline peer subject requires unique primary identity and canonical")
    info = infos[0]
    url = str(canonicals[0].get("href", ""))
    parsed = urlsplit(url)
    if (str(info.get("data-company-id", "")) != str(expected_source_company_id or "") or
            info.get("data-consolidated") == "true" or parsed.scheme != "https" or
            parsed.netloc != "www.screener.in" or parsed.query or parsed.fragment or
            len(parsed.path.strip("/").split("/")) != 2 or
            not parsed.path.startswith("/company/") or not parsed.path.endswith("/")):
        raise ValueError("Inline peer subject primary identity or canonical differs")
    return url


def parse_peer_table(
    content: bytes, expected_source_company_id: str | None = None
) -> ParsedPeerTable:
    """Parse saved inline or XHR peer bytes; placeholders never become data."""
    soup = BeautifulSoup(content, "html.parser")
    section = soup.select_one("#peers")
    holder = (section.select_one("[data-page-results]") if isinstance(section, Tag)
              else soup.select_one("[data-page-results]"))
    table = holder.find("table") if isinstance(holder, Tag) else None
    if not isinstance(table, Tag):
        raise ValueError("Supplemental peer response has no results table")

    headers = _headers(table)
    labels = [clean_text(header.get_text(" ", strip=True)) for header in headers]
    metrics: list[tuple[str | None, str | None, str | None]] = []
    metadata: list[bool] = []
    for header, label in zip(headers, labels):
        tooltip = _header_tooltip(header)
        custom = header.get("data-column-group") == "key-insights"
        metrics.append(METRICS_BY_TOOLTIP.get(tooltip, (None, None, None))
                       if not custom else (None, None, None))
        metadata.append(not custom and tooltip == "Last result date" and "YYYYMM" in label.split())

    # Some inline layouts omit the ordinal/control column. A visible text
    # heading followed immediately by a declared metric marks the name at 0.
    name_column = 1
    if (isinstance(section, Tag) and labels[0] and "text" in headers[0].get("class", ())
            and (headers[1].get("data-column-group") == "key-insights" or metrics[1][0] is not None)):
        name_column = 0
    identity_columns = name_column + 1
    if any(metrics[column][0] is not None or metadata[column]
           or headers[column].get("data-column-group") == "key-insights"
           for column in range(identity_columns)):
        raise ValueError("Peer identity columns overlap source metric or date columns")

    cells: list[SourceCell] = []
    for column, header in enumerate(headers):
        raw, display = _node_text(header)
        cells.append(
            SourceCell(
                0, column, None, display or None, raw, display,
                "column_header", _first_link(header),
                int(header.get("rowspan", 1)), int(header.get("colspan", 1)),
            )
        )

    observations: list[PeerObservation] = []
    company_rows = table.select("tbody > tr[data-row-company-id]")
    covered_through: dict[int, int] = {}
    for row_position, row in enumerate(company_rows, start=1):
        nodes = row.find_all(["td", "th"], recursive=False)
        logical = _logical_cells(
            nodes, headers, metrics, metadata, identity_columns,
            row_position, len(company_rows), covered_through,
        )
        source_company_id = str(row.get("data-row-company-id"))
        name = clean_text(nodes[name_column].get_text(" ", strip=True))
        source_url = _first_link(nodes[name_column])
        is_subject = bool(
            expected_source_company_id
            and source_company_id == expected_source_company_id
        )
        if is_subject and isinstance(section, Tag):
            canonical = _inline_subject_url(soup, expected_source_company_id)
            if source_url is not None and urljoin(canonical, source_url) != canonical:
                raise ValueError("Inline peer subject link conflicts with primary canonical")
            if source_url is None:
                source_url = canonical
        for column, node, grouped in logical:
            raw, display = _node_text(node)
            cells.append(
                SourceCell(
                    row_position, column, name, labels[column], raw, display,
                    "row_header" if column < identity_columns else "row_group_label" if grouped else
                    "source_metadata" if metadata[column] else "data", _first_link(node),
                    int(node.get("rowspan", 1)), int(node.get("colspan", 1)),
                )
            )
            if column < identity_columns or grouped or metadata[column]:
                continue
            metric_code, unit_code, scale = metrics[column]
            observations.append(
                PeerObservation(
                    row_kind="company",
                    peer_source_company_id=source_company_id,
                    peer_name_raw=name,
                    peer_source_url=source_url,
                    is_subject_company=is_subject,
                    row=row_position,
                    column=column,
                    metric_code=metric_code,
                    metric_label_raw=labels[column],
                    display_value=display,
                    value_decimal=_peer_decimal(display, unit_code),
                    unit_code=unit_code,
                    scale_multiplier=scale,
                    missing_kind=missing_kind(display),
                )
            )

    footer = table.select_one("tfoot > tr")
    if isinstance(footer, Tag):
        row_position = len(company_rows) + 1
        nodes = footer.find_all(["td", "th"], recursive=False)
        logical = _logical_cells(
            nodes, headers, metrics, metadata, identity_columns, row_position, row_position, {}
        )
        name = clean_text(nodes[name_column].get_text(" ", strip=True))
        for column, node, grouped in logical:
            raw, display = _node_text(node)
            cells.append(
                SourceCell(
                    row_position, column, name, labels[column], raw, display,
                    "summary_label" if column < identity_columns else "row_group_label" if grouped else
                    "source_metadata" if metadata[column] else "summary_data",
                    _first_link(node), int(node.get("rowspan", 1)),
                    int(node.get("colspan", 1)),
                )
            )
            if column < identity_columns or grouped or metadata[column]:
                continue
            metric_code, unit_code, scale = metrics[column]
            observations.append(
                PeerObservation(
                    row_kind="median",
                    peer_source_company_id=None,
                    peer_name_raw=name,
                    peer_source_url=None,
                    is_subject_company=False,
                    row=row_position,
                    column=column,
                    metric_code=metric_code,
                    metric_label_raw=labels[column],
                    display_value=display,
                    value_decimal=_peer_decimal(display, unit_code),
                    unit_code=unit_code,
                    scale_multiplier=scale,
                    missing_kind=missing_kind(display),
                )
            )

    if not company_rows or not observations:
        raise ValueError("Peer response has no peer observations")
    return ParsedPeerTable(cells=cells, observations=observations)

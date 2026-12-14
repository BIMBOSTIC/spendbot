import calendar
import io
import logging
from datetime import date
from telegram import Update
from telegram.ext import ContextTypes
from db.queries import get_user, get_entries_for_export
from handlers.summary import _resolve_period
from utils import fmt

logger = logging.getLogger(__name__)


# ── Palette ──────────────────────────────────────────────────────────────────

_NAV  = "1F4E79"   # dark navy  — title / total rows
_MED  = "2E75B6"   # medium blue — subtitle / header rows
_ALT  = "DEEAF1"   # pale blue  — alternate data rows
_WH   = "FFFFFF"   # white


def _fill(hex_color: str):
    from openpyxl.styles import PatternFill
    return PatternFill("solid", fgColor=hex_color)


def _font(bold=False, color=_WH, size=11):
    from openpyxl.styles import Font
    return Font(bold=bold, color=color, size=size)


def _border(top=False, bottom=False, thick_bottom=False):
    from openpyxl.styles import Border, Side
    thin  = Side(style="thin",   color="AAAAAA")
    thick = Side(style="medium", color="1F4E79")
    return Border(
        left=thin, right=thin,
        top=thick   if top          else (thin if False else None),
        bottom=thick if thick_bottom else (thin if bottom else None),
    )


def _align(horizontal="left", vertical="center", wrap=False):
    from openpyxl.styles import Alignment
    return Alignment(horizontal=horizontal, vertical=vertical, wrap_text=wrap)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _style_row(ws, row: int, cols: int, fill, font, border=None, align=None):
    for c in range(1, cols + 1):
        cell = ws.cell(row=row, column=c)
        cell.fill = fill
        cell.font = font
        if border:
            cell.border = border
        if align:
            cell.alignment = align


def _merged_title(ws, row: int, cols: int, text: str, fill, font, align=None):
    from openpyxl.utils import get_column_letter
    ws.merge_cells(f"A{row}:{get_column_letter(cols)}{row}")
    cell = ws.cell(row=row, column=1, value=text)
    cell.fill = fill
    cell.font = font
    cell.alignment = align or _align("center")
    ws.row_dimensions[row].height = 18


# ── Build Ledger sheet ────────────────────────────────────────────────────────

def _build_ledger_sheet(ws2, cat_totals: dict, currency: str, label: str):
    from openpyxl.styles import Border, Side
    from openpyxl.utils import get_column_letter

    grand_total = sum(cat_totals.values())
    num_cats    = len(cat_totals)

    NAV_F   = _fill(_NAV)
    MED_F   = _fill(_MED)
    ALT_F   = _fill(_ALT)
    WH_F    = _fill(_WH)
    WH_BOLD = _font(bold=True, color=_WH, size=12)
    WH_REG  = _font(bold=False, color=_WH, size=11)
    NAV_B   = _font(bold=True,  color=_NAV, size=11)
    BLK_REG = _font(bold=False, color="222222", size=11)
    BLK_B   = _font(bold=True,  color="222222", size=11)

    thin   = Side(style="thin",   color="AAAAAA")
    medium = Side(style="medium", color=_NAV)
    no_s   = Side(style=None)

    def thin_border():
        return Border(left=thin, right=thin, top=thin, bottom=thin)

    def header_border():
        return Border(left=medium, right=medium, top=medium, bottom=medium)

    def total_border():
        return Border(left=medium, right=medium, top=medium, bottom=medium)

    # ── Row 1: Report title ──────────────────────────────────────────────────
    _merged_title(ws2, 1, 3, "SPENDING REPORT", NAV_F, _font(bold=True, color=_WH, size=14),
                  _align("center"))
    ws2.row_dimensions[1].height = 28

    # ── Row 2: Period label ──────────────────────────────────────────────────
    _merged_title(ws2, 2, 3, label.upper(), MED_F, _font(bold=True, color=_WH, size=11),
                  _align("center"))
    ws2.row_dimensions[2].height = 20

    # ── Row 3: Generated date ────────────────────────────────────────────────
    _merged_title(ws2, 3, 3, f"Generated: {date.today().isoformat()}", WH_F,
                  _font(bold=False, color="555555", size=9), _align("center"))
    ws2.row_dimensions[3].height = 16

    # ── Row 4: blank spacer ──────────────────────────────────────────────────
    ws2.row_dimensions[4].height = 8

    # ── Row 5: column headers ────────────────────────────────────────────────
    headers = ["CATEGORY", f"AMOUNT  ({currency})", "% OF TOTAL"]
    for c, h in enumerate(headers, 1):
        cell = ws2.cell(row=5, column=c, value=h)
        cell.fill = NAV_F
        cell.font = WH_BOLD
        cell.border = header_border()
        cell.alignment = _align("center")
    ws2.row_dimensions[5].height = 20

    # ── Rows 6 … : data rows ─────────────────────────────────────────────────
    sorted_cats = sorted(cat_totals.items(), key=lambda x: x[1], reverse=True)
    for i, (cat, total) in enumerate(sorted_cats):
        r       = 6 + i
        pct     = (total / grand_total * 100) if grand_total else 0.0
        row_fill = ALT_F if i % 2 == 1 else WH_F

        ws2.cell(row=r, column=1, value=cat.title()).fill = row_fill
        ws2.cell(row=r, column=2, value=round(total, 2)).fill = row_fill
        ws2.cell(row=r, column=3, value=round(pct, 1)).fill  = row_fill

        ws2.cell(row=r, column=1).font      = BLK_REG
        ws2.cell(row=r, column=2).font      = BLK_REG
        ws2.cell(row=r, column=3).font      = BLK_REG

        ws2.cell(row=r, column=1).alignment = _align("left")
        ws2.cell(row=r, column=2).alignment = _align("right")
        ws2.cell(row=r, column=3).alignment = _align("center")

        ws2.cell(row=r, column=2).number_format = "#,##0.00"
        ws2.cell(row=r, column=3).number_format = '0.0"%"'

        for c in range(1, 4):
            ws2.cell(row=r, column=c).border = thin_border()

        ws2.row_dimensions[r].height = 18

    # ── Spacer row before total ───────────────────────────────────────────────
    sep_r = 6 + num_cats
    ws2.row_dimensions[sep_r].height = 6

    # ── TOTAL row ─────────────────────────────────────────────────────────────
    tot_r = sep_r + 1

    ws2.cell(row=tot_r, column=1, value="TOTAL")
    ws2.cell(row=tot_r, column=2, value=round(grand_total, 2))
    ws2.cell(row=tot_r, column=3, value=100.0)

    for c in range(1, 4):
        cell = ws2.cell(row=tot_r, column=c)
        cell.fill      = NAV_F
        cell.font      = WH_BOLD
        cell.border    = total_border()

    ws2.cell(row=tot_r, column=1).alignment = _align("left")
    ws2.cell(row=tot_r, column=2).alignment = _align("right")
    ws2.cell(row=tot_r, column=3).alignment = _align("center")
    ws2.cell(row=tot_r, column=2).number_format = "#,##0.00"
    ws2.cell(row=tot_r, column=3).number_format = '0.0"%"'
    ws2.row_dimensions[tot_r].height = 22

    # ── Column widths ─────────────────────────────────────────────────────────
    ws2.column_dimensions["A"].width = 22
    ws2.column_dimensions["B"].width = 18
    ws2.column_dimensions["C"].width = 14


# ── Build Monthly Summary sheet ───────────────────────────────────────────────

def _build_monthly_sheet(ws3, entries: list[dict], currency: str, label: str):
    from openpyxl.styles import Border, Side

    # Group entries by (year, month) → category → total
    monthly: dict[tuple, dict[str, float]] = {}
    for entry in entries:
        d  = entry["date"]  # "YYYY-MM-DD"
        ym = (int(d[:4]), int(d[5:7]))
        monthly.setdefault(ym, {})
        cat = entry["category"]
        monthly[ym][cat] = monthly[ym].get(cat, 0.0) + entry["total_amount"]

    # Year-level totals by category
    year_totals: dict[str, float] = {}
    for cats in monthly.values():
        for cat, amt in cats.items():
            year_totals[cat] = year_totals.get(cat, 0.0) + amt
    grand_total = sum(year_totals.values())

    NAV_F   = _fill(_NAV)
    MED_F   = _fill(_MED)
    ALT_F   = _fill(_ALT)
    WH_F    = _fill(_WH)
    WH_BOLD = _font(bold=True, color=_WH, size=12)
    BLK_REG = _font(bold=False, color="222222", size=11)

    thin   = Side(style="thin",   color="AAAAAA")
    medium = Side(style="medium", color=_NAV)

    def thin_b():
        return Border(left=thin, right=thin, top=thin, bottom=thin)

    def med_b():
        return Border(left=medium, right=medium, top=medium, bottom=medium)

    COLS = 3

    # ── Sheet header ─────────────────────────────────────────────────────────
    _merged_title(ws3, 1, COLS, "MONTHLY SPENDING BREAKDOWN", NAV_F,
                  _font(bold=True, color=_WH, size=14), _align("center"))
    ws3.row_dimensions[1].height = 28

    _merged_title(ws3, 2, COLS, label.upper(), MED_F,
                  _font(bold=True, color=_WH, size=11), _align("center"))
    ws3.row_dimensions[2].height = 20

    _merged_title(ws3, 3, COLS, f"Generated: {date.today().isoformat()}", WH_F,
                  _font(bold=False, color="555555", size=9), _align("center"))
    ws3.row_dimensions[3].height = 16
    ws3.row_dimensions[4].height = 8

    row = 5

    for ym in sorted(monthly.keys()):
        yr, mo       = ym
        month_name   = calendar.month_name[mo]
        month_label  = f"{month_name} {yr}"
        month_cats   = monthly[ym]
        month_total  = sum(month_cats.values())

        # Month title
        _merged_title(ws3, row, COLS, month_label.upper(), MED_F,
                      _font(bold=True, color=_WH, size=11), _align("left"))
        ws3.row_dimensions[row].height = 20
        row += 1

        # Column headers
        for c, h in enumerate(["CATEGORY", f"AMOUNT  ({currency})", "% OF MONTH"], 1):
            cell = ws3.cell(row=row, column=c, value=h)
            cell.fill      = NAV_F
            cell.font      = _font(bold=True, color=_WH, size=11)
            cell.border    = med_b()
            cell.alignment = _align("center")
        ws3.row_dimensions[row].height = 18
        row += 1

        # Category rows
        for i, (cat, amt) in enumerate(sorted(month_cats.items(), key=lambda x: x[1], reverse=True)):
            pct      = (amt / month_total * 100) if month_total else 0.0
            row_fill = ALT_F if i % 2 == 1 else WH_F

            ws3.cell(row=row, column=1, value=cat.title()).fill = row_fill
            ws3.cell(row=row, column=2, value=round(amt, 2)).fill = row_fill
            ws3.cell(row=row, column=3, value=round(pct, 1)).fill = row_fill

            ws3.cell(row=row, column=1).font      = BLK_REG
            ws3.cell(row=row, column=2).font      = BLK_REG
            ws3.cell(row=row, column=3).font      = BLK_REG
            ws3.cell(row=row, column=1).alignment = _align("left")
            ws3.cell(row=row, column=2).alignment = _align("right")
            ws3.cell(row=row, column=3).alignment = _align("center")
            ws3.cell(row=row, column=2).number_format = "#,##0.00"
            ws3.cell(row=row, column=3).number_format = '0.0"%"'
            for c in range(1, COLS + 1):
                ws3.cell(row=row, column=c).border = thin_b()
            ws3.row_dimensions[row].height = 18
            row += 1

        # Month total
        ws3.cell(row=row, column=1, value=f"{month_name.upper()} TOTAL")
        ws3.cell(row=row, column=2, value=round(month_total, 2))
        ws3.cell(row=row, column=3, value=100.0)
        for c in range(1, COLS + 1):
            cell = ws3.cell(row=row, column=c)
            cell.fill   = NAV_F
            cell.font   = WH_BOLD
            cell.border = med_b()
        ws3.cell(row=row, column=1).alignment = _align("left")
        ws3.cell(row=row, column=2).alignment = _align("right")
        ws3.cell(row=row, column=3).alignment = _align("center")
        ws3.cell(row=row, column=2).number_format = "#,##0.00"
        ws3.cell(row=row, column=3).number_format = '0.0"%"'
        ws3.row_dimensions[row].height = 20
        row += 1

        # Spacer between months
        ws3.row_dimensions[row].height = 10
        row += 1

    # ── Year Total section ────────────────────────────────────────────────────
    _merged_title(ws3, row, COLS, "YEAR TOTAL SUMMARY", NAV_F,
                  _font(bold=True, color=_WH, size=12), _align("center"))
    ws3.row_dimensions[row].height = 22
    row += 1

    for c, h in enumerate(["CATEGORY", f"AMOUNT  ({currency})", "% OF TOTAL"], 1):
        cell = ws3.cell(row=row, column=c, value=h)
        cell.fill      = NAV_F
        cell.font      = _font(bold=True, color=_WH, size=11)
        cell.border    = med_b()
        cell.alignment = _align("center")
    ws3.row_dimensions[row].height = 18
    row += 1

    for i, (cat, amt) in enumerate(sorted(year_totals.items(), key=lambda x: x[1], reverse=True)):
        pct      = (amt / grand_total * 100) if grand_total else 0.0
        row_fill = ALT_F if i % 2 == 1 else WH_F

        ws3.cell(row=row, column=1, value=cat.title()).fill = row_fill
        ws3.cell(row=row, column=2, value=round(amt, 2)).fill = row_fill
        ws3.cell(row=row, column=3, value=round(pct, 1)).fill = row_fill

        ws3.cell(row=row, column=1).font      = BLK_REG
        ws3.cell(row=row, column=2).font      = BLK_REG
        ws3.cell(row=row, column=3).font      = BLK_REG
        ws3.cell(row=row, column=1).alignment = _align("left")
        ws3.cell(row=row, column=2).alignment = _align("right")
        ws3.cell(row=row, column=3).alignment = _align("center")
        ws3.cell(row=row, column=2).number_format = "#,##0.00"
        ws3.cell(row=row, column=3).number_format = '0.0"%"'
        for c in range(1, COLS + 1):
            ws3.cell(row=row, column=c).border = thin_b()
        ws3.row_dimensions[row].height = 18
        row += 1

    # Grand total
    ws3.cell(row=row, column=1, value="GRAND TOTAL")
    ws3.cell(row=row, column=2, value=round(grand_total, 2))
    ws3.cell(row=row, column=3, value=100.0)
    for c in range(1, COLS + 1):
        cell = ws3.cell(row=row, column=c)
        cell.fill   = NAV_F
        cell.font   = WH_BOLD
        cell.border = med_b()
    ws3.cell(row=row, column=1).alignment = _align("left")
    ws3.cell(row=row, column=2).alignment = _align("right")
    ws3.cell(row=row, column=3).alignment = _align("center")
    ws3.cell(row=row, column=2).number_format = "#,##0.00"
    ws3.cell(row=row, column=3).number_format = '0.0"%"'
    ws3.row_dimensions[row].height = 22

    ws3.column_dimensions["A"].width = 22
    ws3.column_dimensions["B"].width = 18
    ws3.column_dimensions["C"].width = 14


# ── Main builder ──────────────────────────────────────────────────────────────

async def send_report(reply_fn, reply_document_fn, user_row: dict, period_arg: str) -> None:
    try:
        start, end, label = _resolve_period(period_arg)
    except ValueError:
        await reply_fn(
            "Couldn't understand that period.\n"
            "Try: report week · report month · report last month · report 2 months · report year"
        )
        return

    cleared_at = user_row.get("history_cleared_at")
    if cleared_at:
        cleared_norm = str(cleared_at).replace(" ", "T")[:19]
        if start < cleared_norm:
            start = cleared_norm

    await reply_fn(f"Generating {label} report...")

    entries = get_entries_for_export(user_row["id"], start, end)
    if not entries:
        await reply_fn(f"No expenses found for {label}.")
        return

    try:
        import openpyxl
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter
    except ImportError:
        await reply_fn("openpyxl is not installed — cannot generate Excel file.")
        return

    currency = user_row["currency"]

    wb = openpyxl.Workbook()

    # ── Sheet 1: Expenses (transaction log) ──────────────────────────────────
    ws = wb.active
    ws.title = "Expenses"

    headers = ["Date", "Category", "Item", "Amount", "Note"]
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = Font(bold=True)

    row_num = 2
    for entry in entries:
        if entry["items"]:
            for item in entry["items"]:
                ws.cell(row=row_num, column=1, value=entry["date"])
                ws.cell(row=row_num, column=2, value=entry["category"])
                ws.cell(row=row_num, column=3, value=item["name"])
                ws.cell(row=row_num, column=4, value=item["amount"])
                ws.cell(row=row_num, column=5, value=entry["raw_message"])
                row_num += 1
        else:
            ws.cell(row=row_num, column=1, value=entry["date"])
            ws.cell(row=row_num, column=2, value=entry["category"])
            ws.cell(row=row_num, column=3, value="")
            ws.cell(row=row_num, column=4, value=entry["total_amount"])
            ws.cell(row=row_num, column=5, value=entry["raw_message"])
            row_num += 1

    col_widths = [12, 14, 22, 14, 35]
    for col in range(1, len(headers) + 1):
        ws.column_dimensions[get_column_letter(col)].width = col_widths[col - 1]

    # ── Sheet 2: Ledger (balance-sheet style) ────────────────────────────────
    ws2 = wb.create_sheet("Ledger")

    cat_totals: dict[str, float] = {}
    for entry in entries:
        cat_totals[entry["category"]] = cat_totals.get(entry["category"], 0.0) + entry["total_amount"]

    _build_ledger_sheet(ws2, cat_totals, currency, label)

    # ── Sheet 3: Monthly Summary (when entries span 2+ months) ───────────────
    distinct_months = {e["date"][:7] for e in entries}
    if len(distinct_months) >= 2:
        ws3 = wb.create_sheet("Monthly Summary")
        _build_monthly_sheet(ws3, entries, currency, label)

    # ── Send ──────────────────────────────────────────────────────────────────
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    grand_total = sum(cat_totals.values())
    safe_label  = label.lower().replace(" ", "_").replace("–", "-")
    filename    = f"spending_{safe_label}.xlsx"

    await reply_document_fn(
        document=buf,
        filename=filename,
        caption=f"*{label}* — {fmt(grand_total, currency)} total across {len(entries)} entries",
        parse_mode="Markdown",
    )


async def report_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_row = get_user(update.effective_user.id)
    if not user_row:
        await update.message.reply_text("Please run /start first.")
        return

    period_arg = " ".join(context.args) if context.args else "month"
    await send_report(
        update.message.reply_text,
        update.message.reply_document,
        user_row,
        period_arg,
    )

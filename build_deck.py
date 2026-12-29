"""Build the six-slide monthly review deck. Every number comes from metrics.py.

Usage: python build_deck.py [--month 2026-11]
"""

import argparse
from datetime import datetime
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

import metrics

DECKS_DIR = Path(__file__).parent / "output"

INK, GREY = RGBColor(0x1D, 0x2B, 0x2A), RGBColor(0x5B, 0x6B, 0x69)
TEAL, PALE = RGBColor(0x0F, 0x6B, 0x62), RGBColor(0xE8, 0xF1, 0xEF)
SILVER, CORAL = RGBColor(0xA9, 0xB8, 0xB5), RGBColor(0xC8, 0x47, 0x2B)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

LEFT, WIDTH = 0.6, 12.13          # Margins, in inches, on a 13.33 x 7.5 slide
OVERSPEND_ALERT_PCT = 5           # A budget line this far over goes on the review list
LATE_ALERT_PCT = 25               # So does a vendor late this often
MAX_ROWS = 7                      # Longest table that fits on a slide

REQUESTS = {
    "missing_value": "Send the missing {column} value",
    "duplicate_row": "Confirm it is one entry, not two",
    "unknown_category": "Say which category '{value}' belongs to",
    "invalid_date": "Send the correct {column} date",
    "closed_before_opened": "Check the opened and closed dates",
    "invalid_number": "Send the correct {column}",
    "missing_column": "Send the file with the column {column}",
}


# ---------- 1. Wording ----------

def money(amount: float) -> str:
    """Write rupees in millions, such as INR 4.17M."""
    return f"INR {amount / 1_000_000:.2f}M"


def signed(value: float) -> str:
    """Write a percentage with its sign."""
    return f"{value:+.1f}%"


def against_budget(percentage: float) -> str:
    """Describe a variance in words."""
    if percentage == 0:
        return "on budget"
    return f"{abs(percentage):.1f}% {'over' if percentage > 0 else 'under'} budget"


def plural(count: int, word: str) -> str:
    """Write a count with its word, such as 1 issue or 2 issues."""
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def readable(name: str) -> str:
    """Turn missing_value into Missing value."""
    return name.replace("_", " ").capitalize()


def line_name(line: dict) -> str:
    """Name one budget line, such as Gurugram A cooling."""
    return f"{line['city']} {line['building']} {line['category']}"


# ---------- 2. Slide parts ----------

def add_text(slide, text: str, x: float, y: float, w: float, h: float, size: int = 16,
             color=INK, bold: bool = False, align=PP_ALIGN.LEFT) -> None:
    """Add a text box. Each line of text becomes its own paragraph."""
    frame = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
    frame.word_wrap = True
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    for number, line in enumerate(text.split("\n")):
        paragraph = frame.paragraphs[0] if number == 0 else frame.add_paragraph()
        paragraph.alignment, paragraph.space_after = align, Pt(8)
        run = paragraph.add_run()
        run.text, run.font.size, run.font.bold, run.font.color.rgb = line, Pt(size), bold, color


def add_slide(deck, title: str, month_name: str, is_draft: bool):
    """Add a slide with its title, footer and, if needed, a DRAFT mark."""
    slide = deck.slides.add_slide(deck.slide_layouts.get_by_name("Title Only"))
    slide.shapes.title.text = title
    add_text(slide, f"Facilities review, {month_name}  |  Sample data, not real figures  |  "
             f"{len(deck.slides)}", LEFT, 7.0, 9, 0.3, size=11, color=GREY)
    if is_draft:
        badge = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,
                                       Inches(11.63), Inches(0.5), Inches(1.1), Inches(0.42))
        badge.name = "Draft mark"
        badge.fill.solid()
        badge.fill.fore_color.rgb = CORAL
        badge.line.fill.background()
        run = badge.text_frame.paragraphs[0].add_run()
        badge.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
        run.text, run.font.size, run.font.bold, run.font.color.rgb = "DRAFT", Pt(14), True, WHITE
    return slide


def add_stat(slide, value: str, label: str, x: float, color=TEAL) -> None:
    """Add one big number with a label under it, on a pale card."""
    card = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(1.95), Inches(2.85), Inches(1.75))
    card.fill.solid()
    card.fill.fore_color.rgb = PALE
    card.line.fill.background()
    add_text(slide, value, x + 0.2, 2.15, 2.5, 0.7, size=32, color=color, bold=True)
    add_text(slide, label, x + 0.2, 2.95, 2.5, 0.6, size=14, color=GREY)


def add_bar_chart(slide, names: list[str], series: dict, x: float, y: float, w: float, h: float,
                  number_format: str, colors: list, highlight: list[bool] | None = None) -> None:
    """Add a native column chart that can be edited in PowerPoint."""
    data = CategoryChartData()
    data.categories = names
    for name, values in series.items():
        data.add_series(name, values)
    chart = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(x), Inches(y),
                                   Inches(w), Inches(h), data).chart
    chart.font.size, chart.font.color.rgb = Pt(14), INK
    chart.has_title = False
    chart.has_legend = len(series) > 1
    if chart.has_legend:
        chart.legend.position, chart.legend.include_in_layout = XL_LEGEND_POSITION.TOP, False
    chart.value_axis.visible = chart.value_axis.has_major_gridlines = False
    chart.value_axis.minimum_scale = 0
    chart.category_axis.format.line.color.rgb = SILVER
    plot = chart.plots[0]
    plot.gap_width, plot.overlap, plot.has_data_labels = 60, -5, True
    plot.data_labels.number_format, plot.data_labels.number_format_is_linked = number_format, False
    plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
    for bars, color in zip(plot.series, colors):
        bars.format.fill.solid()
        bars.format.fill.fore_color.rgb = color
    for index, is_high in enumerate(highlight or []):
        if is_high:
            fill = plot.series[-1].points[index].format.fill
            fill.solid()
            fill.fore_color.rgb = CORAL


def add_table(slide, headers: list[str], rows: list[list], x: float, y: float, widths: list[float],
              size: int = 14, right_from: int | None = None) -> None:
    """Add a plain table. Columns from right_from onwards hold numbers and align right."""
    shape = slide.shapes.add_table(len(rows) + 1, len(headers), Inches(x), Inches(y),
                                   Inches(sum(widths)), Inches(0.42 * (len(rows) + 1)))
    table = shape.table
    table.horz_banding = False
    for column, width in enumerate(widths):
        table.columns[column].width = Inches(width)
    for row_number, values in enumerate([headers] + rows):
        for column, value in enumerate(values):
            cell = table.cell(row_number, column)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            cell.fill.fore_color.rgb = TEAL if row_number == 0 else (PALE if row_number % 2 else WHITE)
            paragraph = cell.text_frame.paragraphs[0]
            if right_from is not None and column >= right_from:
                paragraph.alignment = PP_ALIGN.RIGHT
            run = paragraph.add_run()
            run.text, run.font.size, run.font.bold = str(value), Pt(size), row_number == 0
            run.font.color.rgb = WHITE if row_number == 0 else INK


# ---------- 3. The six slides ----------

def summary_slide(deck, facts: dict, frame: dict) -> None:
    """Slide 1: the four main numbers and what to know."""
    total, vendors, issues = facts["spend"]["total"], facts["vendors"], facts["issues"]
    worst_line, worst_vendor = facts["lines"][0], vendors["groups"][0]
    change = facts["change"]
    slide = add_slide(deck, f"{frame['month_name']}: spend was {against_budget(total['variance_pct'])}",
                      **frame)
    add_stat(slide, money(total["actual_inr"]), f"actual spend, budget {money(total['budget_inr'])}", LEFT)
    if "error" not in change:
        add_stat(slide, signed(change["change_pct"]), "spend compared with the month before", LEFT + 3.09)
    else:
        add_stat(slide, "n/a", "no earlier month to compare with", LEFT + 3.09)
    add_stat(slide, f"{vendors['total']['late_rate_pct']:.0f}%",
             f"late: {vendors['total']['late']} of {plural(vendors['total']['work_orders'], 'work order')}",
             LEFT + 6.19)
    add_stat(slide, str(issues["unreviewed"]), f"of {plural(issues['count'], 'data issue')} not reviewed yet",
             LEFT + 9.28, color=CORAL if issues["unreviewed"] else TEAL)

    points = [f"Highest against budget: {line_name(worst_line)} was {against_budget(worst_line['variance_pct'])} "
              f"({money(worst_line['actual_inr'])} against {money(worst_line['budget_inr'])}).",
              f"Most often late: {worst_vendor['vendor']} finished {worst_vendor['late']} of "
              f"{plural(worst_vendor['work_orders'], 'job')} late.",
              f"Data quality: {plural(issues['count'], 'bad row')} left out of these figures, "
              "so totals may change once the city teams reply."]
    gaps = sum(month["count"] for month in change.get("rows_left_out", {}).values())
    if gaps:
        points.append(f"Compare months with care: {plural(gaps, 'cost row')} left out across this month and "
                      "the last, which affects the change shown above.")
    add_text(slide, "What to know", LEFT, 4.2, WIDTH, 0.4, size=20, bold=True, color=TEAL)
    add_text(slide, "\n".join(points), LEFT, 4.75, WIDTH, 2, size=16)


def budget_slide(deck, facts: dict, frame: dict) -> None:
    """Slide 2: budget against actual by category, and the lines furthest over budget."""
    over = [line for line in facts["lines"] if line["variance_inr"] > 0]
    title = "Every budget line stayed within budget"
    if over:
        title = f"{line_name(over[0])} ran {against_budget(over[0]['variance_pct'])}"
    if len(over) > 1:
        title = f"{len(over)} budget lines went over, led by {line_name(over[0])}"
    slide = add_slide(deck, title, **frame)
    groups = sorted(facts["categories"], key=lambda group: group["category"])
    add_text(slide, "INR million, by category", LEFT, 1.75, 6, 0.3, size=14, color=GREY)
    add_bar_chart(slide, [group["category"].capitalize() for group in groups],
                  {"Budget": [group["budget_inr"] / 1e6 for group in groups],
                   "Actual": [group["actual_inr"] / 1e6 for group in groups]},
                  LEFT, 2.05, 6.2, 4.6, "0.00", [SILVER, TEAL])
    add_text(slide, "Lines closest to or over budget", 7.2, 1.75, 5.5, 0.3, size=14, color=GREY)
    add_table(slide, ["Budget line", "Actual (INR)", "Variance"],
              [[line_name(line), f"{line['actual_inr']:,.0f}", signed(line["variance_pct"])]
               for line in facts["lines"][:MAX_ROWS]], 7.2, 2.2, [2.9, 1.5, 1.13], right_from=1)


def city_slide(deck, facts: dict, frame: dict) -> None:
    """Slide 3: the cities side by side."""
    cities = facts["cities"]
    highest = max(cities, key=lambda city: city["variance_pct"])
    slide = add_slide(deck, f"{highest['city']} was closest to its limit, at "
                      f"{against_budget(highest['variance_pct'])}"
                      if highest["variance_pct"] <= 0 else
                      f"{highest['city']} ran furthest over, at {against_budget(highest['variance_pct'])}",
                      **frame)
    add_text(slide, "INR million, by city", LEFT, 1.75, 6, 0.3, size=14, color=GREY)
    add_bar_chart(slide, [city["city"] for city in cities],
                  {"Budget": [city["budget_inr"] / 1e6 for city in cities],
                   "Actual": [city["actual_inr"] / 1e6 for city in cities]},
                  LEFT, 2.05, 5.6, 4.6, "0.00", [SILVER, TEAL])
    add_text(slide, "Spend and work orders", 6.6, 1.75, 6, 0.3, size=14, color=GREY)
    add_table(slide, ["City", "Variance", "Work orders", "Late", "Late rate"],
              [[city["city"], signed(city["variance_pct"]), city["work_orders"], city["late"],
                f"{city['late_rate_pct']:.0f}%" if city["late_rate_pct"] is not None else "n/a"]
               for city in cities], 6.6, 2.2, [1.7, 1.15, 1.33, 0.8, 1.15], right_from=1)
    add_text(slide, "Amounts are converted to INR at fixed sample rates.",
             6.6, 2.5 + 0.42 * (len(cities) + 1), 6.1, 0.6, size=14, color=GREY)


def vendor_slide(deck, facts: dict, frame: dict) -> None:
    """Slide 4: how often each vendor was late."""
    vendors, history = facts["vendors"]["groups"], facts["vendor_history"]
    worst = vendors[0]
    slide = add_slide(deck, f"{worst['vendor']} was late on {worst['late']} of "
                      f"{plural(worst['work_orders'], 'job')}", **frame)
    add_text(slide, "Late work orders, % of jobs opened this month", LEFT, 1.75, 6, 0.3, size=14, color=GREY)
    add_bar_chart(slide, [vendor["vendor"] for vendor in vendors],
                  {"Late rate": [vendor["late_rate_pct"] for vendor in vendors]},
                  LEFT, 2.05, 5.6, 4.6, '0"%"', [TEAL],
                  highlight=[vendor["late_rate_pct"] >= LATE_ALERT_PCT for vendor in vendors])
    add_text(slide, "This month against all months in the data", 6.6, 1.75, 6, 0.3, size=14, color=GREY)
    usual = {vendor["vendor"]: vendor["late_rate_pct"] for vendor in history}
    add_table(slide, ["Vendor", "Jobs", "Late", "This month", "All months"],
              [[vendor["vendor"], vendor["work_orders"], vendor["late"],
                f"{vendor['late_rate_pct']:.0f}%", f"{usual[vendor['vendor']]:.0f}%"]
               for vendor in vendors], 6.6, 2.2, [1.6, 0.9, 0.9, 1.35, 1.38], right_from=1)
    add_text(slide, "A job is late when it takes more days than its due days.",
             6.6, 2.5 + 0.42 * (len(vendors) + 1), 6.1, 0.6, size=14, color=GREY)


def issues_slide(deck, facts: dict, frame: dict) -> None:
    """Slide 5: how many bad rows were found, and of what kind."""
    issues = facts["issues"]
    if not issues["count"]:
        slide = add_slide(deck, "No data issues were found this month", **frame)
        add_text(slide, "Every row in the city files passed the checks.", LEFT, 2.0, WIDTH, 1)
        return
    slide = add_slide(deck, f"{plural(issues['count'], 'bad row')} found and left out of the figures", **frame)
    add_text(slide, "Number of rows, by type", LEFT, 1.75, 6, 0.3, size=14, color=GREY)
    add_bar_chart(slide, [readable(name) for name in issues["by_type"]],
                  {"Rows": list(issues["by_type"].values())}, LEFT, 2.05, 6.6, 4.6, "0", [TEAL])
    cities = [issue["city"] for issue in issues["issues"]]
    add_text(slide, "By city", 7.7, 1.75, 5, 0.3, size=14, color=GREY)
    add_table(slide, ["City", "Bad rows", "Not reviewed"],
              [[city, cities.count(city), sum(issue["city"] == city and issue["review_status"] == "unreviewed"
                                              for issue in issues["issues"])]
               for city in sorted(set(cities))], 7.7, 2.2, [2.1, 1.35, 1.55], right_from=1)
    add_text(slide, "Nothing was guessed or filled in. Each row stays out until the city corrects it. "
             "For copies, the first row was kept.",
             7.7, 2.5 + 0.42 * (len(set(cities)) + 1), 5, 1.5, size=14, color=GREY)


def review_items(facts: dict) -> list[list]:
    """List what a person needs to look at: bad rows first, then overspends and late vendors."""
    items = [[f"{issue['city']} {issue['table'].replace('_', ' ')}, row {issue['source_row']}",
              issue["reason"],
              REQUESTS[issue["error"]].format(column=issue["column"].replace("_", " "), value=issue["value"])]
             for issue in facts["issues"]["issues"] if issue["review_status"] == "unreviewed"]
    items += [[line_name(line), f"{against_budget(line['variance_pct']).capitalize()}",
               "Ask the city team for the reason"]
              for line in facts["lines"] if line["variance_pct"] >= OVERSPEND_ALERT_PCT]
    items += [[vendor["vendor"], f"Late on {vendor['late_rate_pct']:.0f}% of jobs",
               "Raise it with the vendor"]
              for vendor in facts["vendors"]["groups"] if vendor["late_rate_pct"] >= LATE_ALERT_PCT]
    return items


def review_slide(deck, facts: dict, frame: dict) -> None:
    """Slide 6: everything that needs a person's decision."""
    items = review_items(facts)
    title = f"{plural(len(items), 'item')} need a person's review" if len(items) != 1 else \
        "1 item needs a person's review"
    slide = add_slide(deck, title if items else "Nothing needs a person's review", **frame)
    if items:
        add_table(slide, ["Where", "What was found", "What to do"], items[:MAX_ROWS + 2],
                  LEFT, 1.85, [3.5, 4.6, 4.03])
    if len(items) > MAX_ROWS + 2:
        add_text(slide, f"And {len(items) - MAX_ROWS - 2} more. See the Data Issues tab.",
                 LEFT, 6.4, WIDTH, 0.4, size=14, color=GREY)


# ---------- 4. Put it together ----------

def collect_facts(month: str) -> dict:
    """Get every number for the deck from metrics.py."""
    spend = metrics.budget_vs_actual(month=month, group_by="city,building,category")
    if "error" in spend:
        raise ValueError(spend["error"])
    return {"spend": spend, "lines": spend["groups"],
            "categories": metrics.budget_vs_actual(month=month, group_by="category")["groups"],
            "change": metrics.month_over_month_change(month),
            "cities": metrics.city_comparison(month)["cities"],
            "vendors": metrics.vendor_late_rate(month=month),
            "vendor_history": metrics.vendor_late_rate()["groups"],
            "issues": metrics.data_issues(month=month)}


def new_deck():
    """Start a widescreen deck and set the title style once, on the layout."""
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    title = deck.slide_layouts.get_by_name("Title Only").placeholders[0]
    title.left, title.top, title.width, title.height = Inches(LEFT), Inches(0.45), Inches(10.7), Inches(1.0)
    title.text_frame.vertical_anchor = MSO_ANCHOR.TOP
    title.text_frame.margin_left = title.text_frame.margin_top = 0
    style = title.text_frame.paragraphs[0]
    style.alignment = PP_ALIGN.LEFT
    return deck


def style_titles(deck) -> None:
    """Give every slide title the same font."""
    for slide in deck.slides:
        paragraph = slide.shapes.title.text_frame.paragraphs[0]
        paragraph.alignment = PP_ALIGN.LEFT
        font = paragraph.runs[0].font
        font.size, font.bold, font.color.rgb = Pt(30), True, INK


def build_deck(month: str, folder: Path = DECKS_DIR) -> Path:
    """Build the deck for one month and return where it was saved."""
    facts = collect_facts(month)
    is_draft = facts["issues"]["unreviewed"] > 0
    frame = {"month_name": datetime.strptime(month, "%Y-%m").strftime("%B %Y"), "is_draft": is_draft}
    deck = new_deck()
    for make_slide in (summary_slide, budget_slide, city_slide, vendor_slide, issues_slide, review_slide):
        make_slide(deck, facts, frame)
    style_titles(deck)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"facilities_review_{month}{'_DRAFT' if is_draft else ''}.pptx"
    deck.save(path)
    return path


def main() -> None:
    """Build the deck for the chosen month, or the latest one."""
    parser = argparse.ArgumentParser(description="Build the monthly review deck.")
    parser.add_argument("--month", default=None, help="YYYY-MM, default is the latest month")
    options = parser.parse_args()
    filters = metrics.available_filters()
    if "error" in filters:
        raise SystemExit(filters["error"])
    try:
        print(f"Saved {build_deck(options.month or filters['months'][-1])}")
    except ValueError as problem:
        raise SystemExit(str(problem))


if __name__ == "__main__":
    main()

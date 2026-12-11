"""Synthetic EC table rows in the same shape pdfplumber returns for the portal's PDFs."""
from __future__ import annotations

HEADER = [
    ["S.R.O /சா.ப.அ: Thiruporur", "Date / நாள்: 03-Dec-2026"],
    ["Village /கிராமம்:Thayur-B", "Survey Details /சர்ேவ விவரம்: 996,1007"],
    ["Sr. \nNo./வ. \nஎண்", "Document No.& Year/", "Date of Execution", "Nature/தன்ைம", "Name of Executant(s)/", "Name of Claimant(s)/", "Vol.No & Page. No/"],
    ["Zone: Chennai", "", "", "District: Chengalpattu", "", "S.R.O: Thiruporur", ""],
]


def sale(serial: int, doc: str, day: str, sellers: list[str], buyers: list[str], price: int | None, area: str,
         plot: str | None, ptype: str = "Plot", nature: str = "Sale deed") -> list[list]:
    num = lambda xs: "\n".join(f"{i}. {n}" for i, n in enumerate(xs, 1))  # noqa: E731
    money = f"ரூ. {price:,}/-" if price else "-"
    rows = [
        [str(serial), doc, f"{day}\n{day}\n{day}", nature, num(sellers), num(buyers), "-"],
        ["", f"Consideration Value/ைகமாற்றுத் ெதாைக:\n{money}", "", f"Market Value/சந்ைத மதிப்பு:\n{money}", "", "PR Number/முந்ைதய ஆவண எண்:\n100/2022", ""],
        ["", f"Schedule 1 Details:\nProperty Type/ெசாத்தின் வைகப்பாடு: {ptype}", "", "", f"Survey No-Extent/புல எண்-விஸ்தர்ீ ணம்: 996/1C1 - {area}", "", ""],
        ["", "Village & Street/கிராமம் மற்றும் ெதரு: Thayur-B", "", "", "", "", ""],
    ]
    if plot:
        rows.append(["", "", "", "", f"Plot No./மைன எண் : {plot}", "", ""])
    return rows


def sample_rows() -> list[list]:
    dev = ["Mohamed Thahir", "Durai Raj"]
    rows = list(HEADER)
    rows += sale(1, "100/2023", "07-Jun-2023", ["Old Owner"], dev, 53060000, "2.5 ACRES", None, ptype="Agricultural Land")
    rows += sale(2, "200/2024", "02-Mar-2024", dev, ["Buyer One"], 220500, "441.0 SQUARE FEET", "37")
    rows += sale(3, "300/2024", "26-Apr-2024", dev, ["Buyer Two"], 1040000, "1300.0 SQUARE FEET", "56")
    rows += sale(4, "400/2024", "13-May-2024", dev, ["Buyer Three"], 634800, "1058.0 SQUARE FEET", "25")
    rows += sale(5, "500/2024", "10-Jul-2024", dev, ["Buyer Four"], 1095000, "1825.0 SQUARE FEET", "55")
    rows += sale(6, "600/2024", "29-Jul-2024", ["Buyer Two"], ["Resale Buyer"], 1300000, "1300.0 SQUARE FEET", "56")  # resale
    rows += sale(7, "700/2024", "29-Jul-2024", ["Buyer Two"], ["A Bank"], None, "1300.0 SQUARE FEET", "56", nature="Deposit Of Title Deeds")
    return rows

"""
Build the PLACEHOLDER study notes used by the neurodocs evaluation.

    python -m tests.eval.build_fixtures        (from backend/, needs fpdf2 + python-docx)

Writes tests/eval/fixtures/Biology_Notes.pdf (4 pages) and
tests/eval/fixtures/Chapter3.docx (Title + Heading 1/2 sections + a table).

To use your own notes instead: drop your PDF and .docx into tests/eval/fixtures/
and edit tests/eval/questions.json (file names, questions, expected page/section).
Nothing else needs to change.
"""
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"

PDF_TITLE = "Biology Notes - Unit 2: Cells and Genetics"
PDF_PAGES = [
    (
        "Cell Structure",
        [
            "The cell membrane is a phospholipid bilayer that controls which substances enter and leave the cell.",
            "The nucleus contains the cell's genetic material (DNA) and controls the activities of the cell.",
            "Mitochondria are the site of aerobic respiration. They release energy from glucose in the form of ATP, "
            "which is why very active cells such as muscle cells contain many mitochondria.",
            "Ribosomes are where proteins are made. They are found free in the cytoplasm and on the rough "
            "endoplasmic reticulum.",
            "Plant cells also have a cellulose cell wall for support, chloroplasts for photosynthesis and a "
            "permanent vacuole filled with cell sap.",
        ],
    ),
    (
        "Cell Division: Mitosis",
        [
            "Mitosis produces two genetically identical daughter cells. It is used for growth, repair and "
            "asexual reproduction.",
            "Prophase: the chromosomes condense and become visible, and the nuclear membrane breaks down.",
            "Metaphase: the chromosomes line up along the equator of the cell, attached to spindle fibres.",
            "Anaphase: the spindle fibres pull the sister chromatids apart to opposite poles of the cell.",
            "Telophase: a new nuclear membrane forms around each set of chromosomes. Cytokinesis then divides "
            "the cytoplasm to form two cells.",
            "Meiosis is different: it produces four genetically different haploid gametes.",
        ],
    ),
    (
        "DNA and Genetics",
        [
            "DNA is a double helix made of two strands of nucleotides. Each nucleotide contains a phosphate group, "
            "a deoxyribose sugar and one of four bases.",
            "Complementary base pairing: adenine (A) always pairs with thymine (T), and cytosine (C) always pairs "
            "with guanine (G). The pairs are held together by hydrogen bonds.",
            "A gene is a section of DNA that codes for a specific protein. The order of bases determines the order "
            "of amino acids in the protein.",
            "A mutation is a change in the base sequence of DNA. Most mutations have no effect, but some change the "
            "shape of the protein that is made.",
        ],
    ),
    (
        "Enzymes",
        [
            "Enzymes are biological catalysts: they speed up chemical reactions without being used up.",
            "Each enzyme has an active site with a specific shape that fits only its substrate. This is called the "
            "lock and key model.",
            "Most human enzymes work best at about 37 degrees Celsius, their optimum temperature. Above the optimum, "
            "the bonds holding the enzyme together break, the active site changes shape and the enzyme is "
            "denatured, so the reaction stops.",
            "Each enzyme also has an optimum pH. For example, pepsin in the stomach works best at pH 2, while "
            "amylase in the mouth works best at about pH 7.",
        ],
    ),
]

DOCX_TITLE = "Chapter 3: Plant Biology"
# (heading level, heading text, paragraphs). Level 1 = Heading 1, 2 = Heading 2.
DOCX_SECTIONS = [
    (
        1,
        "Photosynthesis",
        [
            "Photosynthesis is the process plants use to make their own food. It takes place in the chloroplasts, "
            "which contain the green pigment chlorophyll that absorbs light energy.",
            "The word equation for photosynthesis is: carbon dioxide + water -> glucose + oxygen, using light energy.",
            "The light-dependent reactions happen in the thylakoid membranes, and the Calvin cycle happens in the "
            "stroma of the chloroplast.",
        ],
    ),
    (
        2,
        "Limiting Factors",
        [
            "The rate of photosynthesis is limited by three main factors: light intensity, carbon dioxide "
            "concentration and temperature.",
            "Whichever factor is in shortest supply is the limiting factor. Farmers raise the rate in greenhouses "
            "by adding extra light, heat and carbon dioxide.",
        ],
    ),
    (
        1,
        "Transpiration",
        [
            "Transpiration is the loss of water vapour from the leaves, mainly through small pores called stomata. "
            "Each stoma is opened and closed by two guard cells.",
            "Water moves up from the roots to the leaves through xylem vessels in a continuous transpiration stream.",
        ],
    ),
    (
        1,
        "Plant Hormones",
        [
            "Auxins control phototropism. When light comes from one side, auxin collects on the shaded side of the "
            "shoot and makes those cells elongate faster, so the shoot bends and grows towards the light.",
            "Gibberellins trigger seed germination and stem growth. Ethylene makes fruit ripen.",
        ],
    ),
]
DOCX_TABLE = [
    ("Factor", "Effect on transpiration rate"),
    ("Higher temperature", "Increases the rate"),
    ("Higher humidity", "Decreases the rate"),
    ("More wind", "Increases the rate"),
]


def build_pdf(path: Path) -> None:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.set_margins(20, 20, 20)
    for number, (heading, paragraphs) in enumerate(PDF_PAGES, start=1):
        pdf.add_page()
        pdf.set_font("Helvetica", "I", 9)
        pdf.cell(0, 6, PDF_TITLE, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)
        pdf.set_font("Helvetica", "B", 16)
        pdf.cell(0, 10, heading, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
        pdf.set_font("Helvetica", "", 11)
        for paragraph in paragraphs:
            pdf.multi_cell(0, 6, paragraph, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(3)
        pdf.set_y(-20)
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(0, 6, f"Page {number}", align="C")
    pdf.output(str(path))


def build_docx(path: Path) -> None:
    import docx

    document = docx.Document()
    document.add_heading(DOCX_TITLE, level=0)
    for level, heading, paragraphs in DOCX_SECTIONS:
        document.add_heading(heading, level=level)
        for paragraph in paragraphs:
            document.add_paragraph(paragraph)
        if heading == "Transpiration":
            table = document.add_table(rows=len(DOCX_TABLE), cols=2)
            for row, (left, right) in zip(table.rows, DOCX_TABLE):
                row.cells[0].text, row.cells[1].text = left, right
    document.save(str(path))


if __name__ == "__main__":
    FIXTURES.mkdir(exist_ok=True)
    build_pdf(FIXTURES / "Biology_Notes.pdf")
    build_docx(FIXTURES / "Chapter3.docx")
    print("Wrote", FIXTURES / "Biology_Notes.pdf", "and", FIXTURES / "Chapter3.docx")

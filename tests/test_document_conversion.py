"""PDF conversion through the installed Layout wheel and the worker entry point."""

import io
import json
import os
import subprocess
import sys

import pymupdf
from PIL import Image, ImageDraw

from allfold.document_conversion import main


def test_worker_converts_native_pdf_from_pinned_files_and_keeps_blank_page(tmp_path):
    source = tmp_path / "original.bin"
    original = (
        "The experiment ran across several independent study sites. Results "
        "showed that each measurement remained stable throughout the trial. "
        "Repeated observations were collected in the following six-week period."
    )
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(72, 180, 480, 440), original, fontsize=13)
        doc.new_page()
        doc.save(source)
    original_bytes = source.read_bytes()
    destination = tmp_path / "output"
    destination.mkdir()

    output_fd = os.open(destination, os.O_RDONLY | os.O_DIRECTORY)
    control_read, control_write = os.pipe()
    try:
        with source.open("rb") as pdf:
            os.write(control_write, b"1")
            worker = subprocess.run(
                [sys.executable, "-I", "-m", "allfold.document_conversion",
                 f"/dev/fd/{pdf.fileno()}", ".", "--output-fd", str(output_fd),
                 "--control-fd", str(control_read)],
                pass_fds=(pdf.fileno(), output_fd, control_read), capture_output=True, text=True, timeout=60,
            )
    finally:
        os.close(output_fd)
        os.close(control_read)
        os.close(control_write)
    assert worker.returncode == 0, worker.stderr
    assert source.read_bytes() == original_bytes
    lines = (destination / "document.md").read_text().splitlines()
    pages = json.loads((destination / "pages.json").read_text())
    assert [page["page"] for page in pages] == [1, 2]
    assert pages[0]["start_line"] == 1
    assert "independent study sites" in " ".join(lines[:pages[0]["end_line"]])
    assert pages[1]["start_line"] == pages[1]["end_line"] == len(lines) == pages[0]["end_line"] + 1
    assert lines[-1] == ""
    assert (destination / "assets").is_dir()
    receipt = json.loads((destination / "receipt.json").read_text())
    assert receipt['warnings'] == receipt['images'] == [] and receipt['error'] is None
    assert set(receipt['ownership']['files']) == {'document.md', 'pages.json'}


def test_rotated_picture_uses_layout_page_coordinates(tmp_path):
    source = tmp_path / "rotated.pdf"
    picture = Image.new("RGB", (420, 240), "#203d9b")
    drawing = ImageDraw.Draw(picture)
    drawing.rectangle((21, 22, 210, 216), fill="#e26809")
    drawing.line((10, 80, 410, 125), fill="white", width=6)
    stream = io.BytesIO()
    picture.save(stream, format="PNG")

    with pymupdf.open() as doc:
        page = doc.new_page(width=792, height=612)
        page.set_rotation(90)
        transform = page.derotation_matrix
        page.insert_image(pymupdf.Rect(75, 190, 535, 420) * transform, stream=stream.getvalue(), rotate=90)
        page.insert_text(pymupdf.Point(75, 447) * transform,
                         "Figure 1. Illustrative result from the experimental data.", rotate=90, fontsize=14)
        page.insert_textbox(pymupdf.Rect(75, 475, 535, 630) * transform,
                            "Independent measurements have fluctuated around the expected value. Across the "
                            "experimental study this variability remained bounded by the repeated observations.",
                            rotate=90, fontsize=14)
        doc.save(source)
    original_bytes = source.read_bytes()
    destination = tmp_path / "output"
    destination.mkdir()
    worker = subprocess.run(
        [sys.executable, "-I", "-m", "allfold.document_conversion", str(source), str(destination)],
        capture_output=True, text=True, timeout=60,
    )

    assert worker.returncode == 0, worker.stderr
    assert source.read_bytes() == original_bytes
    name = "p001-picture-01.png"
    markdown = (destination / "document.md").read_text()
    assert markdown.index(f"![](assets/{name})") < markdown.index("Figure 1.") < markdown.index("Independent")
    with Image.open(destination / "assets" / name) as crop:
        assert crop.format == "PNG"
        assert crop.mode == "RGB"
        assert all(abs(dpi - 200) < 0.01 for dpi in crop.info["dpi"])
        assert crop.getpixel((100, 100)) == (226, 104, 9)
        assert crop.width > crop.height


def test_native_region_ranges_keep_text_and_insert_empty_regions_in_index_order(tmp_path, monkeypatch):
    source = tmp_path / "regions.pdf"
    title = "# Native title\n\n"
    table = "| Native table |\n\n"
    caption = "An unchanged caption with *native emphasis*.\n"
    with pymupdf.open() as doc:
        page = doc.new_page()
        for number, color in enumerate(((1, 0, 0), (0, 0, 1), (0, 1, 0)), start=1):
            page.draw_rect(pymupdf.Rect(50, 40 + number * 100, 150, 90 + number * 100), fill=color)
        doc.save(source)

    # Simulate the native contract for all three region types, including empty
    # formula/picture spans. A recognition model need not detect every fixture.
    def native_regions(document, **options):
        assert options == {
            "page_chunks": True, "use_ocr": False, "force_ocr": False, "write_images": False,
            "embed_images": False, "force_text": False, "header": False, "footer": False,
            "page_separators": False, "table_output": None,
        }
        title_end = len(title)
        table_end = title_end + len(table)
        return [{
            "metadata": {"page_number": 1},
            "text": title + table + caption,
            "page_boxes": [
                {"index": 4, "class": "picture", "bbox": (50, 340, 150, 390), "pos": (table_end, table_end)},
                {"index": 3, "class": "table", "bbox": (50, 240, 150, 290), "pos": (title_end, table_end)},
                {"index": 0, "class": "title", "pos": (0, title_end)},
                {"index": 5, "class": "caption", "pos": (table_end, table_end + len(caption))},
                {"index": 1, "class": "page-header", "pos": (title_end, title_end)},
                {"index": 2, "class": "formula", "bbox": (50, 140, 150, 190), "pos": (title_end, title_end)},
            ],
        }]

    monkeypatch.setattr(pymupdf.Document, "to_markdown", native_regions)
    destination = tmp_path / "output"
    destination.mkdir()

    assert main([str(source), str(destination)]) == 0
    names = ["p001-formula-01.png", "p001-table-02.png", "p001-picture-03.png"]
    markdown = (destination / "document.md").read_text()
    assert markdown.startswith(title) and markdown.endswith(caption)
    assert markdown.index(names[0]) < markdown.index(names[1]) < markdown.index(names[2])
    assert "Native table" not in markdown
    for name, color in zip(names, ((255, 0, 0), (0, 0, 255), (0, 255, 0)), strict=True):
        with Image.open(destination / "assets" / name) as crop:
            assert crop.getpixel((30, 30)) == color
    assert json.loads((destination / "pages.json").read_text()) == [
        {"page": 1, "start_line": 1, "end_line": len(markdown.splitlines())},
    ]


def test_worker_warns_once_for_pages_with_replacement_characters_in_markdown(tmp_path, monkeypatch):
    source = tmp_path / "replacement-characters.pdf"
    with pymupdf.open() as document:
        for _ in range(3):
            document.new_page()
        document.save(source)

    published_pages = ["First \uFFFD and second \uFFFD.\n", "Clean text.\n", "Another \uFFFD.\n"]

    def native_regions(document, **options):
        ignored_header = "Header \uFFFD\n"
        return [
            {
                "metadata": {"page_number": page_number},
                "text": ignored_header + page_text,
                "page_boxes": [
                    {"index": 0, "class": "page-header", "pos": (0, len(ignored_header))},
                    {"index": 1, "class": "text", "pos": (len(ignored_header), len(ignored_header + page_text))},
                ],
            }
            for page_number, page_text in enumerate(published_pages, start=1)
        ]

    monkeypatch.setattr(pymupdf.Document, "to_markdown", native_regions)
    destination = tmp_path / "output"
    destination.mkdir()

    assert main([str(source), str(destination)]) == 0
    assert (destination / "document.md").read_text(encoding="utf-8") == "".join(published_pages)
    receipt = json.loads((destination / "receipt.json").read_text())
    assert receipt["error"] is None
    replacement_warnings = [warning for warning in receipt["warnings"] if "U+FFFD" in warning]
    assert replacement_warnings == ["Markdown contains U+FFFD on PDF pages 1, 3. Verify the original PDF."]


def test_worker_reports_password_instead_of_publishing_empty_markdown(tmp_path):
    source = tmp_path / "protected.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(source, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="fixture")
    destination = tmp_path / "output"
    destination.mkdir()

    assert main([str(source), str(destination)]) == 1
    assert json.loads((destination / "receipt.json").read_text())["error"] == "The original PDF requires a password."
    assert not (destination / "document.md").exists()


def test_worker_publishes_an_image_even_if_layout_produces_no_text(tmp_path, monkeypatch):
    source = tmp_path / "picture.pdf"
    with pymupdf.open() as doc:
        doc.new_page().draw_rect(pymupdf.Rect(50, 50, 150, 150), fill=(1, 0, 0))
        doc.save(source)

    def picture_only(document, **options):
        return [{
            "metadata": {"page_number": 1},
            "text": "",
            "page_boxes": [{"index": 0, "class": "picture", "bbox": (50, 50, 150, 150), "pos": (0, 0)}],
        }]

    monkeypatch.setattr(pymupdf.Document, "to_markdown", picture_only)
    destination = tmp_path / "output"
    destination.mkdir()

    assert main([str(source), str(destination)]) == 0
    receipt = json.loads((destination / "receipt.json").read_text())
    assert receipt['warnings'] == ['Conversion produced no readable text.']
    assert receipt['images'] == ['p001-picture-01.png'] and receipt['error'] is None
    assert (destination / "assets" / "p001-picture-01.png").is_file()


def test_worker_does_not_write_outputs_without_start_permission(tmp_path):
    control_read, control_write = os.pipe()
    os.close(control_write)
    try:
        worker = subprocess.run(
            [sys.executable, "-I", "-m", "allfold.document_conversion", str(tmp_path / "original.pdf"),
             str(tmp_path), "--control-fd", str(control_read)],
            pass_fds=(control_read,), capture_output=True, text=True, timeout=10,
        )
    finally:
        os.close(control_read)

    assert worker.returncode == 1, worker.stderr
    assert list(tmp_path.iterdir()) == []

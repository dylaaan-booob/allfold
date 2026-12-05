"""Single-PDF worker. The Repository owner verifies and publishes its output."""

from argparse import ArgumentParser
from contextlib import redirect_stdout
import io
import json
from operator import itemgetter
import os
from pathlib import Path
import sys
from threading import Thread
import warnings

IMAGE_REGIONS = {"formula", "table", "picture"}
MESSAGE_LIMIT = 240


class ConversionError(RuntimeError):
    """The installed engine could not produce the required output."""


def _identity(descriptor):
    info = os.fstat(descriptor)
    return [info.st_dev, info.st_ino]


def _save_crop(pymupdf, page, bbox, assets, name, owned):
    pix = page.get_pixmap(
        clip=pymupdf.Rect(bbox),
        dpi=200,
        colorspace=pymupdf.csRGB,
        alpha=False,
    )
    descriptor = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=assets)
    with os.fdopen(descriptor, "wb") as output:
        owned[name] = _identity(descriptor)
        output.write(pix.tobytes("png"))


def _write_document(pymupdf, document, chunks, destination, assets, images, owned):
    if len(chunks) != len(document):
        raise ConversionError("Layout did not return a chunk for every PDF page.")

    pages = []
    replacement_pages = []
    has_text = False
    next_line = 1
    with (destination / "document.md").open("x", encoding="utf-8", newline="\n") as markdown:
        owned['document.md'] = _identity(markdown.fileno())
        for page_number, chunk in enumerate(chunks, start=1):
            if (chunk["metadata"].get("page_number") != page_number
                    or not isinstance(chunk.get("page_boxes"), list)):
                raise ConversionError("The converter did not return Layout page regions.")

            # Layout may remove rotation in memory. Load the page from the very
            # Document that produced these boxes so the coordinate spaces agree.
            page = document[page_number - 1]
            text = chunk["text"]
            parts = []
            position = image_number = 0
            for index, box in enumerate(sorted(chunk["page_boxes"], key=itemgetter("index"))):
                start, end = box["pos"]
                if box["index"] != index or start != position or not start <= end <= len(text):
                    raise ConversionError("Layout returned inconsistent region positions.")
                position = end
                kind = box["class"]
                if kind in IMAGE_REGIONS:
                    image_number += 1
                    name = f"p{page_number:03}-{kind}-{image_number:02}.png"
                    _save_crop(pymupdf, page, box["bbox"], assets, name, owned)
                    images.append(name)
                    parts.append(f"\n\n![](assets/{name})\n\n")
                elif kind not in {"page-header", "page-footer"}:
                    native = text[start:end]
                    parts.append(native)
                    has_text = has_text or bool(native.strip())

            if position != len(text):
                raise ConversionError("Layout left Markdown outside its page regions.")
            rendered = "".join(parts)
            if not rendered.endswith("\n"):
                rendered += "\n"
            markdown.write(rendered)
            if "\uFFFD" in rendered:
                replacement_pages.append(page_number)
            line_count = rendered.count("\n")
            pages.append({"page": page_number, "start_line": next_line, "end_line": next_line + line_count - 1})
            next_line += line_count
    _write_json(destination / "pages.json", pages, owned)
    return has_text, replacement_pages


def _write_json(path, data, owned):
    with path.open("x", encoding="utf-8", newline="\n") as output:
        owned[path.name] = _identity(output.fileno())
        json.dump(data, output, ensure_ascii=False)
        output.write("\n")


def _convert(original, destination, images, ownership):
    import pymupdf
    import pymupdf.layout  # Load the native Layout implementation and its ONNX model.

    pymupdf.use_layout(True)
    with pymupdf.open(original, filetype="pdf") as document:
        if document.needs_pass:
            raise ConversionError("The original PDF requires a password.")
        chunks = document.to_markdown(
            page_chunks=True,
            use_ocr=False,
            force_ocr=False,
            write_images=False,
            embed_images=False,
            force_text=False,
            header=False,
            footer=False,
            page_separators=False,
            table_output=None,
        )
        assets_path = destination / "assets"
        assets_path.mkdir(mode=0o700)
        assets = os.open(assets_path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            ownership['assets'] = _identity(assets)
            return _write_document(pymupdf, document, chunks, destination, assets, images, ownership['files'])
        finally:
            os.close(assets)


def _bounded(message):
    return " ".join(str(message).split())[:MESSAGE_LIMIT]


def _replacement_character_warning(pages):
    label = "page" if len(pages) == 1 else "pages"
    prefix = f"Markdown contains U+FFFD on PDF {label} "
    suffix = ". Verify the original PDF."
    page_numbers = ", ".join(map(str, pages))
    if len(prefix) + len(page_numbers) + len(suffix) > MESSAGE_LIMIT:
        prefix = f"Markdown contains U+FFFD on {len(pages)} PDF pages, including "
        available = MESSAGE_LIMIT - len(prefix) - len(suffix)
        page_numbers = page_numbers[:available].rpartition(",")[0]
    return prefix + page_numbers + suffix


def _wait_for_owner(control):
    # The write end belongs to the task host. EOF also releases the worker when
    # the host exits abruptly. This thread never enters the converter.
    try:
        os.read(control, 1)
    finally:
        os._exit(1)


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--output-fd", type=int)
    parser.add_argument("--control-fd", type=int)
    parser.add_argument("--receipt-fd", type=int)
    args = parser.parse_args(argv)

    if args.control_fd is not None:
        if os.read(args.control_fd, 1) != b"1":
            return 1
        Thread(target=_wait_for_owner, args=(args.control_fd,), daemon=True).start()

    original = args.original.absolute()
    destination = args.destination
    if args.output_fd is not None:
        os.fchdir(args.output_fd)
        destination = Path(".")

    messages = io.StringIO()
    facts = []
    images = []
    ownership = {'assets': None, 'files': {}}
    failure = None
    with warnings.catch_warnings(record=True) as emitted, redirect_stdout(messages):
        try:
            import pymupdf

            # This process converts exactly one document.
            pymupdf.set_messages(stream=messages)
            pymupdf.TOOLS.reset_mupdf_warnings()
            try:
                has_text, replacement_pages = _convert(original, destination, images, ownership)
                if not has_text:
                    facts.append("Conversion produced no readable text.")
                if replacement_pages:
                    facts.append(_replacement_character_warning(replacement_pages))
            finally:
                facts.extend(pymupdf.TOOLS.mupdf_warnings().splitlines())
        except Exception as error:
            failure = _bounded(error) or type(error).__name__

    facts.extend(item.message for item in emitted)
    facts.extend(line for line in messages.getvalue().splitlines() if line.startswith("Warning:"))
    observed = list(dict.fromkeys(filter(None, map(_bounded, facts))))[:8]
    try:
        receipt = {"warnings": observed, "images": images, "error": failure, "ownership": ownership}
        stream = ((destination / 'receipt.json').open('x', encoding='utf-8') if args.receipt_fd is None
                  else os.fdopen(args.receipt_fd, 'w', encoding='utf-8'))
        with stream:
            json.dump(receipt, stream, ensure_ascii=False)
    except OSError:
        print("Could not save the conversion receipt.", file=sys.stderr)
        return 1
    return int(failure is not None)


if __name__ == "__main__":
    raise SystemExit(main())

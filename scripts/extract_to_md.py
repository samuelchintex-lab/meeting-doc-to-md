"""Local document pre-extractor for PDF, PPTX, and image files.

Extracts native text, tables, chart XML data, OLE/EMF text, and meaningful
images locally without calling any external LLM APIs, producing a structured
Markdown draft for Antigravity to review and finalize.
"""

import argparse
import io
import os
import struct
import sys

import pptx
import pymupdf
from PIL import Image
from pptx.enum.shapes import MSO_SHAPE_TYPE

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"}


def pdf_page_to_image(page: pymupdf.Page, dpi: int = 300) -> Image.Image:
    """Render a PDF page at high DPI to avoid stroke blurring on CJK text."""
    pix = page.get_pixmap(dpi=dpi)
    return Image.open(io.BytesIO(pix.tobytes("png")))


def _extract_emf_text_rows(data: bytes) -> list[str]:
    """Parse UTF-16LE text rows from EMF vector cache inside linked/embedded OLE objects."""
    pos, n, items = 0, len(data), []
    while pos + 8 <= n:
        rec_type, rec_size = struct.unpack_from("<II", data, pos)
        if rec_size < 8 or pos + rec_size > n:
            break
        if rec_type == 84 and rec_size >= 76:  # EMR_EXTTEXTOUTW
            x, y, nchars, off_str = struct.unpack_from("<iiII", data, pos + 36)
            if 0 < nchars < 1000 and off_str >= 76 and off_str + nchars * 2 <= rec_size:
                txt = (
                    data[pos + off_str : pos + off_str + nchars * 2]
                    .decode("utf-16le", errors="ignore")
                    .strip()
                )
                if txt:
                    items.append((y, x, txt))
        pos += rec_size

    items.sort(key=lambda t: (t[0], t[1]))
    rows: list[tuple[int, list[tuple[int, str]]]] = []
    for y, x, txt in items:
        if rows and abs(y - rows[-1][0]) <= 12:
            rows[-1][1].append((x, txt))
        else:
            rows.append((y, [(x, txt)]))
    return [" | ".join(c[1] for c in sorted(cols, key=lambda c: c[0])) for _, cols in rows]


def _walk_pptx_shapes(shapes):
    """Recursively yield all shapes including grouped shapes."""
    for s in shapes:
        yield s
        if s.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _walk_pptx_shapes(s.shapes)


def _is_meaningful_image(img: Image.Image) -> bool:
    """Filter out tiny icons and wide header/footer logos."""
    w, h = img.size
    if w < 180 or h < 120:
        return False
    if w / max(h, 1) > 6.0 and h < 160:
        return False
    return True


def _extract_chart_md(chart) -> str | None:
    """Extract exact values from native PPTX chart XML and format as Markdown table."""
    title = ""
    try:
        if chart.has_title and chart.chart_title.has_text_frame:
            title = chart.chart_title.text_frame.text.strip().replace("\n", " ")
    except Exception:
        pass

    cats: list[str] = []
    series_list: list[tuple[str, list]] = []
    try:
        for plot in chart.plots:
            try:
                c = [str(cat).strip() if cat is not None else "" for cat in plot.categories]
                if len(c) > len(cats):
                    cats = c
            except Exception:
                pass
            for s in plot.series:
                name = s.name.strip() if s.name else "数值"
                vals = list(s.values) if s.values else []
                if vals:
                    series_list.append((name, vals))
    except Exception:
        ns = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
        for ser in chart._element.findall(".//c:ser", ns):
            tx_v = ser.find(".//c:tx//c:v", ns)
            s_name = tx_v.text.strip() if (tx_v is not None and tx_v.text) else "数值"
            ser_cats = [
                pt.find("c:v", ns).text.strip()
                if (pt.find("c:v", ns) is not None and pt.find("c:v", ns).text)
                else ""
                for pt in ser.findall(".//c:cat//c:pt", ns)
            ]
            if len(ser_cats) > len(cats):
                cats = ser_cats
            ser_vals = []
            for pt in ser.findall(".//c:val//c:pt", ns):
                v_el = pt.find("c:v", ns)
                if v_el is not None and v_el.text:
                    try:
                        ser_vals.append(float(v_el.text))
                    except ValueError:
                        ser_vals.append(v_el.text)
                else:
                    ser_vals.append(None)
            if ser_vals:
                series_list.append((s_name, ser_vals))

    if not series_list:
        return None
    max_len = max([len(cats)] + [len(v) for _, v in series_list])
    if max_len == 0:
        return None
    if not cats:
        cats = [f"项目{i + 1}" for i in range(max_len)]

    header = ["项目 / 区间"] + [name.replace("|", "/") for name, _ in series_list]
    md = [f"**[图表资料还原] {title}**" if title else "**[图表资料还原]**"]
    md.append("| " + " | ".join(header) + " |")
    md.append("| " + " | ".join([":---"] * len(header)) + " |")
    for i in range(max_len):
        cat_label = (cats[i] if i < len(cats) else f"#{i + 1}").replace("\n", " ").replace("|", "/")
        row_vals = []
        for s_name, vals in series_list:
            v = vals[i] if i < len(vals) else None
            if v is None:
                row_vals.append("-")
            elif isinstance(v, (int, float)) and any(k in s_name for k in ["率", "%", "占比", "比例"]) and -2.0 <= v <= 2.0:
                row_vals.append(f"{v * 100:.2f}%")
            elif isinstance(v, float):
                row_vals.append(
                    f"{v:,.2f}".rstrip("0").rstrip(".")
                    if abs(v) >= 10
                    else f"{v:.4f}".rstrip("0").rstrip(".")
                )
            else:
                row_vals.append(str(v).replace("|", "/"))
        md.append("| " + " | ".join([cat_label] + row_vals) + " |")
    return "\n".join(md)


def extract_pptx_slide_content(slide) -> tuple[str, list[str], list[Image.Image]]:
    """Extract native text, tables, charts, OLE/EMF data, and meaningful images from a slide."""
    text_blocks: list[str] = []
    table_blocks: list[str] = []
    images: list[Image.Image] = []

    for shape in _walk_pptx_shapes(slide.shapes):
        if shape.has_text_frame:
            for paragraph in shape.text_frame.paragraphs:
                p_text = "".join(run.text for run in paragraph.runs).strip()
                if p_text:
                    text_blocks.append(p_text)

        if shape.has_table:
            table = shape.table
            md_table_rows = []
            for r_idx, row in enumerate(table.rows):
                row_cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                md_table_rows.append("| " + " | ".join(row_cells) + " |")
                if r_idx == 0:
                    md_table_rows.append("| " + " | ".join([":---"] * len(row_cells)) + " |")
            if md_table_rows:
                table_blocks.append("\n".join(md_table_rows))

        if shape.shape_type in (MSO_SHAPE_TYPE.LINKED_OLE_OBJECT, MSO_SHAPE_TYPE.EMBEDDED_OLE_OBJECT):
            for rel in slide.part.rels.values():
                if "image" in rel.reltype and getattr(rel.target_part, "ext", "").lower() == "emf":
                    emf_rows = _extract_emf_text_rows(rel.target_part.blob)
                    if emf_rows:
                        text_blocks.append("[OLE链接表格原始数据]\n" + "\n".join(emf_rows))
                    break

        if shape.has_chart:
            chart_md = _extract_chart_md(shape.chart)
            if chart_md:
                table_blocks.append(chart_md)

        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
            try:
                img_obj = Image.open(io.BytesIO(shape.image.blob))
                if _is_meaningful_image(img_obj):
                    images.append(img_obj)
            except Exception:
                pass

    return "\n".join(text_blocks), table_blocks, images


def _save_image(img: Image.Image, img_dir: str, filename: str) -> str:
    os.makedirs(img_dir, exist_ok=True)
    out_path = os.path.join(img_dir, filename)
    img.convert("RGB").save(out_path, format="PNG")
    return out_path


def extract_document(
    input_path: str,
    output_md_path: str,
    max_pages: int | None = None,
    render_all_pdf_pages: bool = False,
) -> None:
    """Extract PDF, PPTX, or image into a structured Markdown draft with local image assets."""
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"找不到输入档案：{input_path}")

    ext = os.path.splitext(input_path)[1].lower()
    stem = os.path.splitext(os.path.basename(input_path))[0]
    out_dir = os.path.dirname(os.path.abspath(output_md_path))
    os.makedirs(out_dir, exist_ok=True)
    img_dir = os.path.join(out_dir, "_extracted_images", stem)

    sections: list[str] = []

    if ext == ".pdf":
        doc = pymupdf.open(input_path)
        total_pages = len(doc)
        target_pages = min(max_pages, total_pages) if max_pages else total_pages
        sections.append(
            f"---\nsource_file: {os.path.basename(input_path)}\nfile_type: pdf\n"
            f"parsed_pages: {target_pages}\ntotal_document_pages: {total_pages}\n---\n\n# {stem}\n"
        )
        for i in range(target_pages):
            page_num = i + 1
            page = doc[i]
            native_text = page.get_text().strip()
            has_visuals = bool(page.get_images(full=True) or page.get_drawings())
            needs_render = render_all_pdf_pages or len(native_text) < 60 or has_visuals

            page_parts = [f"## [Page {page_num}]"]
            if native_text:
                page_parts.append(f"### 原生向量文字\n\n{native_text}")
            if needs_render:
                img = pdf_page_to_image(page, dpi=300)
                img_path = _save_image(img, img_dir, f"page_{page_num:03d}.png")
                page_parts.append(f"> [页面渲染图（供视觉核对图表/版面）] `{img_path}`")
            sections.append("\n\n".join(page_parts))
        doc.close()
        print(f"PDF 提取完成：共 {target_pages}/{total_pages} 页 -> {output_md_path}")

    elif ext in {".pptx", ".ppt"}:
        prs = pptx.Presentation(input_path)
        total_pages = len(prs.slides)
        target_pages = min(max_pages, total_pages) if max_pages else total_pages
        sections.append(
            f"---\nsource_file: {os.path.basename(input_path)}\nfile_type: pptx\n"
            f"parsed_pages: {target_pages}\ntotal_document_pages: {total_pages}\n---\n\n# {stem}\n"
        )
        for i in range(target_pages):
            page_num = i + 1
            slide = prs.slides[i]
            native_text, native_tables, images = extract_pptx_slide_content(slide)
            page_parts = [f"## [Page {page_num}]"]
            if native_text.strip():
                page_parts.append(f"### 原生文本\n\n{native_text.strip()}")
            if native_tables:
                page_parts.append("### 原生表格与图表数据\n\n" + "\n\n".join(native_tables))
            for idx, img in enumerate(images, start=1):
                img_path = _save_image(img, img_dir, f"page_{page_num:03d}_img_{idx:02d}.png")
                page_parts.append(f"> [内嵌图片 {idx}] `{img_path}`")
            sections.append("\n\n".join(page_parts))
        print(f"PPTX 提取完成：共 {target_pages}/{total_pages} 页 -> {output_md_path}")

    elif ext in IMAGE_EXTENSIONS:
        with Image.open(input_path) as img:
            w, h = img.size
            fmt = img.format or ext.lstrip(".").upper()
        abs_img = os.path.abspath(input_path)
        sections.append(
            f"---\nsource_file: {os.path.basename(input_path)}\nfile_type: image\n"
            f"image_size: {w}x{h}\nimage_format: {fmt}\n---\n\n# {stem}\n\n"
            f"> [待识别图片] `{abs_img}`（请使用 read_file 直接读取图片内容并整理为结构化 Markdown）\n"
        )
        print(f"图片索引生成完成：{w}x{h} ({fmt}) -> {output_md_path}")

    else:
        raise ValueError(
            f"不支持的档案格式：{ext}。本脚本支持 .pdf、.pptx 及常见图片格式（{', '.join(sorted(IMAGE_EXTENSIONS))}）。"
        )

    with open(output_md_path, "w", encoding="utf-8") as f:
        f.write("\n\n---\n\n".join(sections) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="本地文档结构化提取工具（无外部 API 调用）")
    parser.add_argument("input_path", help="输入文件路径（.pdf / .pptx / 图片）")
    parser.add_argument("output_path", help="输出 Markdown 草稿路径")
    parser.add_argument("--max-pages", type=int, default=None, help="最多解析前 N 页（可选）")
    parser.add_argument(
        "--render-all-pdf",
        action="store_true",
        help="强制为 PDF 每一页渲染 300 DPI 图片供视觉复核",
    )
    args = parser.parse_args()
    extract_document(args.input_path, args.output_path, args.max_pages, args.render_all_pdf)


if __name__ == "__main__":
    main()

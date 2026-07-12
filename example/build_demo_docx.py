"""Builds demo_reviewed.docx: a stand-in for what sample.qmd would look
like after `quarto render` to docx, followed by a round of Word edits
(tracked insertions/deletions, two comments, an updated list item, table
cell edits, a brand new paragraph, and a newly inserted figure).

This exists purely so you can try the tool without needing Quarto or Word
installed. Requires `python-docx` (pip install python-docx).

Run:
    python3 build_demo_docx.py
    python3 -m qmd_docx_sync sample.qmd demo_reviewed.docx -o sample.synced.qmd
"""
from pathlib import Path
import zipfile
import shutil

from docx import Document
from PIL import Image

HERE = Path(__file__).parent


def build_base_docx(path: Path) -> None:
    d = Document()
    d.add_heading("Introduction", level=2)
    d.add_paragraph("The quick brown fox jumps over the lazy dog.")
    d.add_paragraph("This is computed inline: 3.5 and normal text.")
    d.add_paragraph("Note block content here.")
    d.add_paragraph("First item", style="List Bullet")
    d.add_paragraph("Second item", style="List Bullet")
    d.add_paragraph("Third item", style="List Bullet")
    t = d.add_table(rows=3, cols=2)
    t.cell(0, 0).text = "Name"
    t.cell(0, 1).text = "Score"
    t.cell(1, 0).text = "A"
    t.cell(1, 1).text = "1"
    t.cell(2, 0).text = "B"
    t.cell(2, 1).text = "2"
    d.add_paragraph("See Figure 1 for details.")
    d.save(path)


def inject_tracked_changes(docx_path: Path, out_path: Path) -> None:
    work = docx_path.parent / "_demo_unzip"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir()
    with zipfile.ZipFile(docx_path) as z:
        z.extractall(work)

    img_path = work / "word" / "media" / "image1.png"
    img_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 20), (200, 30, 30)).save(img_path)

    doc_xml = (work / "word" / "document.xml").read_text()

    doc_xml = doc_xml.replace(
        '<w:p><w:r><w:t>The quick brown fox jumps over the lazy dog.</w:t></w:r></w:p>',
        '<w:p><w:r><w:t xml:space="preserve">The </w:t></w:r>'
        '<w:ins w:id="101" w:author="Reviewer" w:date="2026-01-01T00:00:00Z"><w:r><w:t xml:space="preserve">very </w:t></w:r></w:ins>'
        '<w:commentRangeStart w:id="0"/><w:r><w:t>quick brown fox</w:t></w:r><w:commentRangeEnd w:id="0"/><w:r><w:commentReference w:id="0"/></w:r>'
        '<w:r><w:t xml:space="preserve"> jumps over the </w:t></w:r>'
        '<w:del w:id="102" w:author="Reviewer" w:date="2026-01-01T00:00:00Z"><w:r><w:delText xml:space="preserve">lazy </w:delText></w:r></w:del>'
        '<w:r><w:t>dog.</w:t></w:r></w:p>',
        1,
    )

    doc_xml = doc_xml.replace(
        '<w:p><w:r><w:t>This is computed inline: 3.5 and normal text.</w:t></w:r></w:p>',
        '<w:p><w:r><w:t xml:space="preserve">This is computed inline: </w:t></w:r>'
        '<w:ins w:id="103" w:author="Reviewer" w:date="2026-01-01T00:00:00Z"><w:r><w:t xml:space="preserve">exactly </w:t></w:r></w:ins>'
        '<w:r><w:t>3.5 and normal text.</w:t></w:r></w:p>',
        1,
    )

    drawing = (
        '<w:drawing><wp:inline xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<wp:extent cx="508000" cy="254000"/><wp:docPr id="1" name="Picture 1"/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
        '<pic:nvPicPr><pic:cNvPr id="0" name="figure.png"/><pic:cNvPicPr/></pic:nvPicPr>'
        '<pic:blipFill><a:blip r:embed="rIdImg1"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="508000" cy="254000"/></a:xfrm><a:prstGeom prst="rect"/></pic:spPr>'
        '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing>'
    )
    img_para = f'<w:p><w:ins w:id="110" w:author="Reviewer" w:date="2026-01-01T00:00:00Z"><w:r>{drawing}</w:r></w:ins></w:p>'
    new_text_para = (
        '<w:p><w:ins w:id="104" w:author="Reviewer" w:date="2026-01-01T00:00:00Z">'
        '<w:r><w:t>This paragraph is entirely new, added directly in Word.</w:t></w:r></w:ins></w:p>'
    )
    anchor = '<w:p><w:r><w:t>Note block content here.</w:t></w:r></w:p>'
    doc_xml = doc_xml.replace(anchor, anchor + new_text_para + img_para, 1)

    doc_xml = doc_xml.replace(
        '<w:p><w:pPr><w:pStyle w:val="ListBullet"/></w:pPr><w:r><w:t>First item</w:t></w:r></w:p>',
        '<w:p><w:pPr><w:pStyle w:val="ListBullet"/></w:pPr>'
        '<w:commentRangeStart w:id="1"/><w:r><w:t>First item</w:t></w:r><w:commentRangeEnd w:id="1"/><w:r><w:commentReference w:id="1"/></w:r></w:p>',
        1,
    )
    doc_xml = doc_xml.replace(
        '<w:p><w:pPr><w:pStyle w:val="ListBullet"/></w:pPr><w:r><w:t>Second item</w:t></w:r></w:p>',
        '<w:p><w:pPr><w:pStyle w:val="ListBullet"/></w:pPr><w:r><w:t>Second item</w:t></w:r>'
        '<w:ins w:id="105" w:author="Reviewer" w:date="2026-01-01T00:00:00Z"><w:r><w:t xml:space="preserve"> (updated)</w:t></w:r></w:ins></w:p>',
        1,
    )

    doc_xml = doc_xml.replace(
        '<w:tc><w:tcPr><w:tcW w:type="dxa" w:w="4320"/></w:tcPr><w:p><w:r><w:t>Score</w:t></w:r></w:p></w:tc>',
        '<w:tc><w:tcPr><w:tcW w:type="dxa" w:w="4320"/></w:tcPr><w:p>'
        '<w:del w:id="106" w:author="Reviewer" w:date="2026-01-01T00:00:00Z"><w:r><w:delText>Score</w:delText></w:r></w:del>'
        '<w:ins w:id="107" w:author="Reviewer" w:date="2026-01-01T00:00:00Z"><w:r><w:t>Points</w:t></w:r></w:ins></w:p></w:tc>',
        1,
    )
    doc_xml = doc_xml.replace(
        '<w:tc><w:tcPr><w:tcW w:type="dxa" w:w="4320"/></w:tcPr><w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc>',
        '<w:tc><w:tcPr><w:tcW w:type="dxa" w:w="4320"/></w:tcPr><w:p>'
        '<w:del w:id="108" w:author="Reviewer" w:date="2026-01-01T00:00:00Z"><w:r><w:delText>A</w:delText></w:r></w:del>'
        '<w:ins w:id="109" w:author="Reviewer" w:date="2026-01-01T00:00:00Z"><w:r><w:t>Apple</w:t></w:r></w:ins></w:p></w:tc>',
        1,
    )

    (work / "word" / "document.xml").write_text(doc_xml)

    (work / "word" / "comments.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:comment w:id="0" w:author="Reviewer" w:date="2026-01-01T00:00:00Z" w:initials="R">'
        '<w:p><w:r><w:t>Is this the right animal?</w:t></w:r></w:p></w:comment>'
        '<w:comment w:id="1" w:author="Reviewer" w:date="2026-01-01T00:00:00Z" w:initials="R">'
        '<w:p><w:r><w:t>Should this be first or last?</w:t></w:r></w:p></w:comment>'
        '</w:comments>'
    )

    ct_path = work / "[Content_Types].xml"
    ct = ct_path.read_text()
    ct = ct.replace(
        "</Types>",
        '<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
        '<Default Extension="png" ContentType="image/png"/></Types>',
    )
    ct_path.write_text(ct)

    rel_path = work / "word" / "_rels" / "document.xml.rels"
    rel = rel_path.read_text()
    rel = rel.replace(
        "</Relationships>",
        '<Relationship Id="rIdComments1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/>'
        '<Relationship Id="rIdImg1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/></Relationships>',
    )
    rel_path.write_text(rel)

    if out_path.exists():
        out_path.unlink()
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in work.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(work))
    shutil.rmtree(work)


if __name__ == "__main__":
    base = HERE / "_demo_base.docx"
    out = HERE / "demo_reviewed.docx"
    build_base_docx(base)
    inject_tracked_changes(base, out)
    base.unlink()
    print(f"Wrote {out}")
    print("Try it:")
    sync_py = HERE.parent / "_extensions" / "qmd-docx-sync" / "sync.py"
    print(f"  python3 {sync_py} {HERE / 'sample.qmd'} {out} -o {HERE / 'sample.synced.qmd'}")

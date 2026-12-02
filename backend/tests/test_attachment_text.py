"""附件解析：能读的读对，读不了的要说清为什么（不能静默乱读）。"""
import io
import zipfile

import pytest

from app.services.attachment_text import decode_attachment, read_attachment_text

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def _zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()


def _docx(paragraphs: list[str]) -> bytes:
    body = "".join(
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs
    )
    xml = (
        f'<?xml version="1.0"?><w:document xmlns:w="{_W}">'
        f"<w:body>{body}</w:body></w:document>"
    )
    return _zip({"word/document.xml": xml})


def _xlsx(rows: list[list[str]]) -> bytes:
    shared = "".join(f"<si><t>{cell}</t></si>" for row in rows for cell in row)
    shared_xml = f'<?xml version="1.0"?><sst xmlns="{_S}">{shared}</sst>'
    sheet_rows = []
    index = 0
    for row in rows:
        cells = []
        for _ in row:
            cells.append(f'<c t="s"><v>{index}</v></c>')
            index += 1
        sheet_rows.append(f"<row>{''.join(cells)}</row>")
    sheet_xml = (
        f'<?xml version="1.0"?><worksheet xmlns="{_S}"><sheetData>'
        f"{''.join(sheet_rows)}</sheetData></worksheet>"
    )
    return _zip(
        {
            "xl/sharedStrings.xml": shared_xml,
            "xl/worksheets/sheet1.xml": sheet_xml,
        }
    )


def test_docx_按段落提取文字():
    result = decode_attachment(_docx(["报名截止时间：2026年12月20日", "请各学院组织学生报名"]), "通知.docx")
    assert result["unsupported"] == ""
    assert "2026年12月20日" in result["content"]
    assert "各学院" in result["content"]


def test_xlsx_按行提取单元格():
    result = decode_attachment(_xlsx([["姓名", "学号"], ["张三", "2024001"]]), "名单.xlsx")
    assert result["unsupported"] == ""
    assert "张三" in result["content"]
    assert "2024001" in result["content"]


def test_纯文本兼容_gb18030():
    result = decode_attachment("报名截止：12月20日".encode("gb18030"), "说明.txt")
    assert result["unsupported"] == ""
    assert "12月20日" in result["content"]


@pytest.mark.parametrize(
    "name, hint",
    [
        ("报名表.doc", "旧版 Word"),
        ("成绩.xls", "旧版 Excel"),
        ("答辩.ppt", "PowerPoint"),
        ("评审表.wps", "WPS"),
    ],
)
def test_旧版_office_明确说不支持(name, hint):
    """二进制老格式不能当纯文本硬解，否则前端展示一堆乱码。"""
    result = decode_attachment(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32, name)
    assert result["content"] == ""
    assert hint in result["unsupported"]
    assert "请打开原文件" in result["unsupported"]


def test_损坏的_docx_给出无法解析():
    result = decode_attachment(b"not a zip at all", "坏文件.docx")
    assert result["content"] == ""
    assert "无法解析" in result["unsupported"]


def test_空内容不当作成功():
    result = decode_attachment(b"   \n  ", "空白.txt")
    assert result["content"] == ""
    assert "没有提取到" in result["unsupported"]


def test_pdf_缺组件时说明原因(monkeypatch):
    """没装 pypdf 的环境要明确提示，而不是当作空文件。"""
    monkeypatch.setattr("app.services.attachment_text._pdf_text", lambda data: None)
    result = decode_attachment(b"%PDF-1.4 fake", "附件.pdf")
    assert result["content"] == ""
    assert "PDF 需要额外的解析组件" in result["unsupported"]


def test_非网页地址不发请求():
    result = read_attachment_text("file:///C:/secret.docx", "secret.docx")
    assert result["content"] == ""
    assert "不是网页链接" in result["unsupported"]
    assert result["name"] == "secret.docx"

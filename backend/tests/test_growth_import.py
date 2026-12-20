"""导入回归测试。"""
import io
import unittest

from byq.services.growth_import import parse_file


class ImportTests(unittest.TestCase):
    def test_merged(self):
        from openpyxl import Workbook
        book = Workbook()
        sheet = book.active
        sheet.append(["竞赛名称", "赛道"])
        sheet.append(["设计赛", "产品"])
        sheet.append([None, "视觉"])
        sheet.merge_cells("A2:A3")
        book.create_sheet("附件").append([0])
        raw = io.BytesIO()
        book.save(raw)
        result = parse_file("清单.xlsx", raw.getvalue())
        self.assertEqual(result[0]["rows"][2], ["设计赛", "视觉"])
        self.assertEqual(result[1]["rows"], [["0"]])

    def test_legacy_csv(self):
        csv = '名称,备注\n数学,"1,2"\n'.encode("gb18030")
        self.assertEqual(parse_file("课程.csv", csv)[0]["rows"][1], ["数学", "1,2"])

    def test_policy(self):
        import pymupdf
        with pymupdf.open() as doc:
            for i in (1, 2):
                doc.new_page().insert_text((50, 50), f"Rule {i}")
            sheets = parse_file("policy.pdf", doc.tobytes(), True)
            self.assertEqual(sheets[1]["rows"], [["Rule 2"]])

    def test_empty(self):
        with self.assertRaises(ValueError):
            parse_file("test.csv", b"")

    def test_oversized_merge(self):
        from zipfile import ZipFile
        raw = io.BytesIO()
        with ZipFile(raw, "w") as book:
            book.writestr("xl/worksheets/sheet1.xml", '<mergeCell ref="A1:Z90000"/>')
        with self.assertRaisesRegex(ValueError, "合并范围"):
            parse_file("超大空表.xlsx", raw.getvalue())

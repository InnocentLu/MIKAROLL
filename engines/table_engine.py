import csv
from itertools import zip_longest
import json
from pathlib import Path
import re

from utils.helpers import check_cancelled


def _headers(names):
    if not names or any(not name for name in names) or len(set(names)) != len(names):
        raise ValueError("表头必须非空且每列名称唯一。")
    return names


def _write_xlsx(reader, output, stop_event):
    from openpyxl import Workbook

    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("数据")
    from openpyxl.cell import WriteOnlyCell

    try:
        for row in reader:
            check_cancelled(stop_event)
            cells = []
            for value in row:
                if len(value) > 32767:
                    raise ValueError(f"第 {reader.line_num} 行有单元格超过 Excel 的 32,767 字符上限。")
                cell = WriteOnlyCell(sheet, value=value)
                cell.data_type = "s"
                cells.append(cell)
            sheet.append(cells)
        workbook.save(output)
    finally:
        if sheet._writer is not None:
            if not sheet.closed:
                sheet.close()
            if Path(sheet._writer.out).exists():
                sheet._writer.cleanup()
        workbook.close()


def convert_table(source, output, stop_event=None, *, encoding="utf-8-sig", delimiter=","):
    try:
        source, output = Path(source), Path(output)
        if source.suffix.lower() == ".csv":
            with source.open(encoding=encoding, newline="") as stream:
                reader = csv.reader(stream, strict=True, delimiter=delimiter)
                if output.suffix.lower() == ".xlsx":
                    _write_xlsx(reader, output, stop_event)
                else:
                    names = _headers(next(reader, []))
                    with output.open("w", encoding="utf-8") as result:
                        result.write("[")
                        separator = "\n"
                        for row in reader:
                            check_cancelled(stop_event)
                            if len(row) != len(names):
                                raise ValueError(f"CSV 第 {reader.line_num} 行的列数与表头不一致。")
                            result.write(separator + "  " + json.dumps(dict(zip(names, row)), ensure_ascii=False))
                            separator = ",\n"
                        result.write("\n]\n")
        else:
            with source.open(encoding="utf-8-sig") as stream:
                rows = json.load(stream)
            if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
                raise ValueError("JSON 必须是包含至少一行的对象数组。")
            names = _headers(list(rows[0]))
            with output.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=names, delimiter=delimiter)
                writer.writeheader()
                for row in rows:
                    check_cancelled(stop_event)
                    if row.keys() != rows[0].keys() or any(isinstance(value, (list, dict)) for value in row.values()):
                        raise ValueError("每个 JSON 对象必须含有相同字段，字段值须为标量。")
                    writer.writerow(row)
        return True, None
    except UnicodeError:
        return False, "文件编码不匹配，请检查原文件或在 CSV 选项中更改读取编码。"
    except Exception as error:
        return False, str(error)


def convert_xlsx_to_csv(source, output, stop_event=None, *, delimiter=","):
    from openpyxl import load_workbook

    values = load_workbook(source, read_only=True, data_only=True)
    try:
        formulas = load_workbook(source, read_only=True)
        try:
            sheets = values.worksheets
            if not sheets:
                raise ValueError("此工作簿没有可导出为 CSV 的工作表。")
            multiple = len(sheets) > 1
            if multiple:
                output.mkdir()
            for number, sheet in enumerate(sheets, 1):
                check_cancelled(stop_event)
                name = sheet.title
                clean = re.sub(r'[:*?"<>|/\\]', "_", name).strip() or "表格"
                target = output / f"{number:02d}_{clean}.csv" if multiple else output
                with target.open("w", encoding="utf-8-sig", newline="") as stream:
                    stream.write("")  # Write the UTF-8 BOM for empty worksheets as well.
                    writer = csv.writer(stream, delimiter=delimiter)
                    for value_row, formula_row in zip_longest(
                        sheet.iter_rows(values_only=True), formulas[name].iter_rows(), fillvalue=(),
                    ):
                        check_cancelled(stop_event)
                        row = []
                        for cached, cell in zip_longest(value_row, formula_row):
                            if cached is not None:
                                row.append(cached)
                            elif cell is None or cell.data_type != "f":
                                row.append(cell.value if cell is not None else None)
                            else:
                                formula = cell.value if isinstance(cell.value, str) else getattr(cell.value, "text", None)
                                if not formula:
                                    raise ValueError(f"工作表「{name}」的 {cell.coordinate} 公式没有缓存结果。"
                                                     "请在 Excel 或 LibreOffice 中重新计算并保存后再导出。")
                                # Preserve the unevaluated formula as literal
                                # text; opening the CSV must not execute it.
                                row.append("'" + formula)
                        writer.writerow(row)
        finally:
            formulas.close()
    finally:
        values.close()

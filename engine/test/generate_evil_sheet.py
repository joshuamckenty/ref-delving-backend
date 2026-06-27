import openpyxl
import uuid


def generate_evil_sheet(sheet_path, col_count=100, row_count=1000):
    wb = openpyxl.Workbook()
    sheet = wb.create_sheet("Sheet1")
    for row in range(0, row_count):
        for col in range(0, col_count):
            cell = sheet.cell(row+1, col+1)
            cell.value = str(uuid.uuid1())
    wb.save(sheet_path)


if __name__ == '__main__':
    generate_evil_sheet("evil_sheet_alpha.xlsx")
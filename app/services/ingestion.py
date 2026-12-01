import csv
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"

def read_csv_file(filename):
    filePath = DATA_DIR/filename
    if not filePath.exists():
        raise FileNotFoundError(f"File not found: {filePath}")
    
    rows = []
    with open(filePath,mode="r",newline="",encoding="utf-8-sig") as file:
        reader = csv.reader(file)
        for row in reader:
            if row:
                rows.append(row)
    return rows

if __name__ == "__main__":
    data = read_csv_file("sales_register_tally_export.csv")
    for row in data:
        print(row)
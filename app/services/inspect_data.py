
import csv
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"


def inspect_csv(file_path):
    print(f"\n{'=' * 65}")
    print(f"FILE: {file_path.relative_to(BASE_DIR)}")
    print("=" * 65)

    try:
        with open(
            file_path,
            mode="r",
            newline="",
            encoding="utf-8-sig"
        ) as file:

            sample = file.read(4096)
            file.seek(0)

            try:
                dialect = csv.Sniffer().sniff(sample)
            except csv.Error:
                dialect = csv.excel

            reader = csv.reader(file, dialect)

            headers = next(reader, None)

            print("HEADERS:")
            print(headers)

            print("\nFIRST 3 DATA ROWS:")

            for index, row in enumerate(reader):
                if index == 3:
                    break
                print(row)

    except Exception as error:
        print(f"Could not inspect file: {error}")


def inspect_directory():
    if not DATA_DIR.exists():
        print("Data directory does not exist!")
        return

    files = sorted(path for path in DATA_DIR.rglob("*") if path.is_file())

    print(f"Found {len(files)} files in {DATA_DIR}\n")

    for file_path in files:
        extension = file_path.suffix.lower()

        print(f"\n{file_path.relative_to(BASE_DIR)}")

        if extension == ".csv":
            inspect_csv(file_path)
        elif extension in [".xlsx", ".xls"]:
            print("Excel file — requires Excel reader")
        elif extension == ".pdf":
            print("PDF file — requires PDF reader")
        else:
            print(f"Unsupported file format: {extension}")


if __name__ == "__main__":
    inspect_directory()

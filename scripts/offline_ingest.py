from akita.backend import ingest 
from pathlib import Path

DATA_ROOT = Path("data")

def main():
    doc_list = []
    for doc in DATA_ROOT.iterdir():
        doc_list.append(ingest.load_doc(doc))
    print(doc_list)

if __name__ == "__main__":
    main()
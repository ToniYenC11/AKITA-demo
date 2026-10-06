from akita.backend import ingest 
from pathlib import Path

DATA_ROOT = Path("data")

def main():
    docs = ingest.load_doc("data/2203.01073v2.pdf")
    print(docs)

if __name__ == "__main__":
    main()
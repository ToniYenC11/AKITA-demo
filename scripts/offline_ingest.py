from pathlib import Path

from akita import ingest

DATA_ROOT = Path("data")

def main():
    doc_list = []
    seen_hashes = set()

    for doc in sorted(DATA_ROOT.iterdir()):
        if not doc.is_file() or doc.suffix.lower() != ".pdf":
            continue
        
        file_hash = ingest.pdf_id(doc.read_bytes())

        if file_hash in seen_hashes:
            print(f"Skipping duplicate: {doc.name}")
            continue

        seen_hashes.add(file_hash)

        documents = ingest.load_doc(doc)
        doc_list.extend(documents)
    print(doc_list[0]) # title 
    print(doc_list[-1]) # last page

if __name__ == "__main__":
    main()
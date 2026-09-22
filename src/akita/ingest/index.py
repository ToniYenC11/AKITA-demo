import re
from pathlib import Path

import psycopg
from fastembed import TextEmbedding
from pydantic.dataclasses import dataclass

SUPPORTED_EXTENSIONS = {".txt", ".md"}

#def parse_file(file: )

def load_data(data_path:str | Path) -> list[dict[str, str]]:
    path = Path(data_path)

    if not path.exists():
        raise FileNotFoundError("Data directory does not exist")
    if not path.is_dir():
        raise NotADirectoryError("Not a directory. Please pass the directory inside the function.")

    documents = []

    for item in path.iterdir():
        if not item.is_file(): 
            continue
        if item.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        
        try:
            text = item.read_text(encoding='utf-8')

            if not text.strip():
                continue

            documents.append({
                "source": str(item),
                "text": text,
            })

        except UnicodeDecodeError:
            print(f"Skipping {item}: invalid UTF-8")
        except OSError as e:
            print(f"Skipping {item}: {e}")
    return documents

@dataclass
class Chunk:
    # Apply the chunking
    content: str
    hierarchy: list[str]

def chunk_md(md: str) -> list[Chunk]:
    lines = md.splitlines()
    
    chunks: list[Chunk] = []
    hierarchy: list[str] = []
    content: list[str] = []

    def flush_content():
        if content:
            text = "\n".join(content).strip()
            
            if text:
                chunks.append(
                    Chunk(
                        content = text, 
                        hierarchy = hierarchy.copy()
                        )
                )
            content.clear()
    
    for line in lines:
        match = re.match(r"^(#{1,3})\s+(.+?)\s*$", line)
        if match:
            flush_content()

            level = len(match.group(1))
            title = match.group(2)

            # Remove deeper/equal heading levels.
            hierarchy[:] = hierarchy[:level - 1]

            # Add this heading.
            hierarchy.append(title)
        else:
            content.append(line)

    flush_content()

    return chunks

def embed_chunk(chunks: list[Chunk], 
                model: TextEmbedding) -> list[list[float]]:
    texts = [chunk.content for chunk in chunks]

    if not texts:
        return []

    embeddings = model.embed(texts)

    return [embedding.tolist() for embedding in embeddings]

def init_db(conn: psycopg.Connection) -> None:
    sql_path = Path(__file__).with_name("init_db.sql")

    with sql_path.open() as f:
        conn.execute(f.read())

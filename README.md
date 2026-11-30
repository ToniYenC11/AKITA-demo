# AKITA

AI Framework Leveraging High Performance Computing (HPC) Cluster for Academic Recommendation System.

Author: Toni Yenisei Czar S. Castañares

AKITA answers questions about a library of research papers.
You ask a question in a chat window.
The system finds the closest passages in the papers, and a local language model writes an answer from them.
Each answer cites the passages it uses as `[1]`, `[2]`, and so on.

The working app is the demo in `demo/`.
It has a FastAPI backend, an in-memory vector store, a local Ollama model, and the RAIJIN React frontend.
The planned AKITA v2 (hybrid search on PostgreSQL and pgvector) lives in `src/akita/` and is not complete.

## What you need

- Python 3.12 or later.
- [uv](https://docs.astral.sh/uv/), the Python package and project manager.
- [Ollama](https://ollama.com/), which runs the language model on your machine.
- [Bun](https://bun.sh/), which builds the frontend.
- An internet connection for the first setup, to download packages, models, and paper titles.

A GPU is optional.
On a machine with an NVIDIA GPU, the demo uses larger Qwen3 models.
On a machine without one, it uses smaller CPU models.

## Run the demo step by step

Run all commands from the root of the repository.

### 1. Install the dependencies

```bash
uv sync
bun install --cwd demo/frontend
```

### 2. Start Ollama

```bash
ollama serve
```

Keep this terminal open.
If Ollama already runs as a system service, skip this step.

### 3. Find your device profile

The demo picks one of two profiles when it starts.
If `nvidia-smi` lists a GPU, it uses `gpu`.
If not, it uses `cpu`.
Run this command to see which profile your machine gets:

```bash
uv run python -c "from demo.backend.device import PROFILE; print(PROFILE['name'])"
```

| Profile | Language model | Embedder | Library folder |
|---|---|---|---|
| `cpu` | `llama3.2:3b` | `BAAI/bge-small-en-v1.5` (fastembed, 384 dimensions) | `demo/store/cpu/` |
| `gpu` | `qwen3:4b-instruct-2507-q4_K_M` | `qwen3-embedding:0.6b` (Ollama, 1,024 dimensions) | `demo/store/gpu/` |

The `gpu` profile needs about 6 GB of VRAM.
To choose the profile yourself, set `AKITA_DEVICE` before each command in steps 5 and 7:

```bash
export AKITA_DEVICE=cpu   # or gpu
```

### 4. Download the models

For the `cpu` profile:

```bash
ollama pull llama3.2:3b
```

The CPU embedder downloads by itself the first time the demo uses it.

For the `gpu` profile:

```bash
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama pull qwen3-embedding:0.6b
```

### 5. Load the papers into the library

Make sure that the papers folder exists, then put the PDFs to load in it:

```bash
mkdir -p data/pdf
```

Git ignores `data/`, so the studies that you put there stay on this machine and never go to the repository.
Do not commit proprietary studies.
The repository still holds the 49 arXiv PDFs that it tracked before `data/` was ignored.
Uploaded PDFs are kept in `demo/store/<profile>/pdfs/`, which git also ignores.

Then load them:

```bash
uv run python -m demo.backend.seed
```

This command reads every PDF in `data/pdf/` (`.pdf` or `.PDF`, but not in subfolders).
For files named by arXiv ID, such as `2305.07875v3.pdf`, it gets the titles from the arXiv API in one request.
For other files, and when that request fails, it reads the title from the PDF.
It prints each paper that it adds.
At the end, it prints how many files it added, how many were already in the library, and each file that it skipped, with the reason.

Each profile has its own library, because the two embedders make vectors that do not match.
Load the library once for each profile that you use.
If the command stops before the end, run it again.
It skips the papers that it already loaded.
A file with the same bytes as a paper in the library counts as "already in the library".

### 6. Build the frontend

```bash
bun run --cwd demo/frontend build
```

This command writes the app to `demo/frontend/dist/`.
Build again after each change to the frontend.

### 7. Start the server

```bash
uv run uvicorn demo.backend.app:app --port 5002
```

The server keeps the library in memory.
It reloads the library when a seed or another process changes it, so you can run step 5 while the server runs.

### 8. Check the server

```bash
curl -s http://127.0.0.1:5002/api/health
```

The reply must show `"llm_ready": true` and a `chunks` value above zero.
The `device` field shows the active profile.
If `llm_ready` is `false`, Ollama is not running or a model from step 4 is missing.

### 9. Ask a question

1. Open http://127.0.0.1:5002/ in a browser.
2. Log in as a student with ID `1234` and password `PARKER`.
   The admin login is `admin_group2` with code `7654`.
3. Click Chat in the side navbar.
4. Type a question about the papers and press Enter.
   Shift+Enter adds a new line.

The answer appears word by word.
When the answer is complete, the cited sources show under it.
Click a `[n]` marker to show its source.
Click the title of a source to open the original PDF in a new tab, at the cited page.

The login, profile, bookmarks, and printer screens use mock data in the browser.
The mock data resets when you reload the page.
The library, the admin upload, and Chat use the real backend.

## Run the same steps with make

The `Makefile` runs the steps above for the active profile.
Start Ollama first (step 2).

```bash
make setup     # steps 1, 4, 5, and 6 (make seed creates data/pdf/ if it is missing)
make run       # step 7
make health    # step 8
make help      # all targets
```

To use another port, add `PORT=<port>` to `make run`, `make dev`, and `make health`.
To force a profile, add `AKITA_DEVICE=cpu` or `AKITA_DEVICE=gpu` before `make`.

## Work on the frontend

Start the backend as in step 7.
Then start the Vite dev server in a second terminal:

```bash
bun run --cwd demo/frontend dev
```

Open http://127.0.0.1:5173/.
The dev server sends `/api` requests to port 5002 and reloads the page when you change the code.

## Run the tests

```bash
uv run --with pytest pytest demo/backend -q      # backend; Ollama not needed
bun run --cwd demo/frontend test                 # frontend
bun run --cwd demo/frontend lint                 # frontend type check
```

The backend tests always use the `cpu` profile.

## Problems and fixes

| What you see | What to do |
|---|---|
| Chat says the language model is offline. | Start Ollama (step 2) and pull the models (step 4). Then click Retry. |
| The first answer after a start is very slow. | Ollama loads the model into memory on the first question. Later answers are faster. |
| The server stops with `Seed this store again`. | The library folder holds vectors from the other embedder. Run step 5 with the correct profile. |
| The page at port 5002 is empty or shows "Not Found". | Build the frontend (step 6) and restart the server. |
| Chat says the library is empty. | Run step 5. |
| An upload says "The file is not a PDF, or it is damaged." | The file is broken, for example a copy that stopped before the end. Export the PDF again from its source and upload the new file. |
| An upload says "The file is larger than 100 MB." | Compress the PDF (for example, lower the image quality) and upload it again. |
| An upload says the PDF is already in the library. | A file with the same bytes is already in the library. The message names its title. |

## Collect more papers from arXiv

`api_main.py` is a small API that downloads papers from [arXiv](https://arxiv.org/).
The free arXiv API allows one request every three seconds, so the script has rate limits and backoff.

Start the API in one terminal:

```bash
uv run uvicorn api_main:app --port 3021 --reload
```

Then run the search script from the repository root in a second terminal:

```bash
. run_search.sh
```

The script asks for two values:

- `search query`: the search term for arXiv. The script does not support the arXiv advanced query syntax.
- `max_results`: the number of papers. The default is 10. More results take longer.

You can also start the script in these ways:

```bash
./run_search.sh "diffusion models"                     # skips the query prompt, still asks max_results
API_PORT=<port_number> ./run_search.sh                 # if your API runs on another port
```

> Warning: Do not start the script again before the first run finishes.
> Two runs at the same time send more than one request every three seconds and break the arXiv rule.

After a download, run step 5 again to add the new PDFs to the library.

## AKITA v2 (planned)

AKITA v2 replaces the demo store with hybrid dense and keyword search.
It uses these frameworks:

- Pydantic for strict data models and types.
- LangChain to orchestrate the pipeline.
- LlamaIndex to connect custom data sources to language models.
- pgvector, a PostgreSQL extension that stores and searches vector embeddings.

To set up its database:

1. Install pgvector from [its repository](https://github.com/pgvector/pgvector).
2. Run `uv sync`.
3. Run `./scripts/setup.sh` to install the database.

The plans and specs are in `docs/plan/` and `docs/specs/`.

## Learning notes

### Document extraction with Docling

See the [Docling concepts](https://docling-project.github.io/docling/concepts).

For each document, a document converter picks the backend that parses the format and the pipeline that runs the steps.
Docling can use different backends (PyPDF, PyMuPDF, OCR engines, and others) with different pipeline options.
The output Docling document can be saved as a file (Markdown, JSON, dict, and others), serialized, or chunked.

### The Docling document

The Docling document is a Pydantic type in `docling_core.types.doc`.
It can hold:

1. Text, tables, and pictures.
2. The document hierarchy, with sections and groups.
3. The difference between the main body and the headers and footers.
4. Layout information for all items, when the source has it.
5. Metadata.

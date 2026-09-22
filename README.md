# AKITA
AI Framework Leveraging High Performance Computing (HPC) Cluster for Academic Recommendation System
=======
# AKITA v2

Author: Toni Yenisei Czar S. Castañares

# Frameworks

- **Pydantic** - Strict data modelling and types
- **LangChain** - Agent Orchestration
- **LlamaIndex** - Data framework that connects custom data sources to large language models. It simplifies the process of indexing and querying data,
- **PGvector** - PostgreSQL extension allowing the storage and query of vector embeddings inside a relational database.

# How To Use

## Setting Up

1. Install PGvector from [this link](https://github.com/pgvector/pgvector).
2. Install the **[uv](https://docs.astral.sh/uv/)** package and project manager.
3. Clone this repository and go to root
4. Run the following from the terminal:

```bash
uv sync  # Syncs the packages to the environment
./scripts/setup.sh # Starts the setup script to install the database
```

## Data Collection

For simplicity, the data is collected from *[arXiv](https://arxiv.org/)*. Their free API allows users to query one paper every three seconds. Hence, the `api_main.py` script includes a built-in rate limiting and backoff logic.

Open a terminal window and type the following command:
```bash
uv run uvicorn api_main:app --reload  #Using default port: 8080
uv run uvicorn api_main:app --port <port_number> --reload  # If yoou want to set your own port number
```

Then, open a second terminal window and type the following command in the root of the project:
```bash
. run_search.sh

```
By default, it runs the API at port `8080`, which then asks you for two parameters:
- `search query`  - What specific search term you are requesting of arxiv. It does not support its advanced search query where you can pass regex to filter.
- `max_results` - Defaults to 10 but can be increased. Higher results will result in slower time to retrive.

The script allows you to invoke it in two additional ways:
```bash
./run_search.sh "diffusion models" # skips the query prompt, still asks max_results
API_BASE=http://127.0.0.1:<port_number> ./run_search.sh   # if your server isn't on the default port (you ran the second command from terminal 1)
```

> **🚨 Warning:** Running this script more than once without waiting to finish the execution of the earlier script will result in multiple request to the API server. This will break the "1 paper every 3 seconds" rule. Do not run the script unless the first invoke is finished.

## Ingestion

# Learning Notes

## Document Extraction: **Docling**
See docs [here](https://docling-project.github.io/docling/concepts).

### Architecture
- For each document, a *document converter* knows which format-specific backend to employ for parsing the document, and which pipeline to use for orchestration. 
- Different backends (PyPDF, PymuPDF, OCRs, etc.) can be used with different pipeline options.
- The output *Docling document* can be further outputted as file (md, JSON, dict, etc.) or **serialized** or **chunked**.

### Docling Document
- This is a *Pydantic* datatype implemented in source as `docling_core.types.doc`, which can express several features:
    1. Text, Table, Pictures
    2. Document Hierarchy with Sections and Groups
    3. Disambiguation between main body and header, footers
    4. Layout information for all items (if available)
    5. Metadata


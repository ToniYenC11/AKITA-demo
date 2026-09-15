# GPU-Accelerated RAG Deployment Guide
**Architecture & Implementation for RTX 3060 (12GB) & Ryzen 5 5600**

This document outlines the architecture and deployment strategy for a localized Retrieval-Augmented Generation (RAG) pipeline utilizing consumer-grade, GPU-accelerated hardware. By leveraging the NVIDIA RTX 3060 (12GB) and a PCIe Gen 4 infrastructure, this system bypasses cloud dependency while delivering production-level inference speeds.

> **Implementation Context:** This blueprint provides the foundation for setting up the baseline infrastructure (Linux environments, NVIDIA drivers, CUDA toolkits, and API endpoints). You can establish these core backend systems before handing the application layer over to the students.

## 1. The Hardware Synergy & OS Strategy
This build pivots from CPU-bound constraints to a high-throughput GPU architecture, requiring a shift in how the operating system and drivers are handled.

* **Host OS & Environment:** Install a headless Linux distribution (e.g., Ubuntu Server 24.04 LTS). Use standard Linux shell scripting to automate the setup of Python virtual environments and manage system dependencies.
* **PCIe Gen 4 Utilization:** Both the Ryzen 5 5600 and RTX 3060 support PCIe 4.0 x16. This provides 32 GB/s of bandwidth between the CPU (which handles the vector search) and the GPU (which generates text), preventing data transfer bottlenecks.
* **Driver Requirements:** The proprietary NVIDIA drivers and the CUDA Toolkit (compatible with your chosen PyTorch version) are strictly mandatory. Open-source drivers (Nouveau) will not support Tensor Core matrix multiplications.

## 2. vRAM Allocation & Stack Selection
The system is strictly bound by the GPU's 12GB vRAM limit. All models must be quantized to fit within this envelope alongside the context cache.

| System Component | Recommended Technology | Estimated vRAM Footprint |
| :--- | :--- | :--- |
| **Operating System Overhead** | Ubuntu Server (Headless, no X11/GUI) | ~0.5 GB |
| **Embedding Model** | `all-MiniLM-L6-v2` (Loaded to GPU via PyTorch) | ~0.3 GB |
| **Language Model** | Llama-3 8B (4-bit AWQ or EXL2 format) | ~5.5 GB - 6.0 GB |
| **Context Window / KV Cache** | vLLM PagedAttention | ~3.0 GB - 4.0 GB |
| **Vector Database** | FAISS or ChromaDB | *0 GB (Runs on System RAM/CPU)* |
| **Total Allocated** | | **~9.8 GB / 12.0 GB** |

> ⚠️ **Crucial - Model Formats:** Move away from standard CPU-based GGUF files. To maximize GPU throughput and Tensor Core utilization, download models compiled in **AWQ** (Activation-aware Weight Quantization) or **EXL2** formats. (Note: GGUF can still be used if explicitly offloaded to the GPU using `llama.cpp` with cuBLAS enabled).

## 3. Performance Optimization Playbook
With an RTX 3060, text generation will be fast (30-50 tokens per second). The engineering goal shifts from masking latency to maximizing throughput and context stability.

### A. Use vLLM for Inference
Do not rely on basic Transformers pipelines. Deploy **vLLM** as your inference engine. It utilizes PagedAttention, which dynamically manages the GPU's memory (KV cache) like an operating system manages virtual memory. This prevents the context window from unpredictably fragmenting and causing Out-Of-Memory (OOM) crashes in your 12GB limit.

```bash
# Example vLLM server initialization script
python -m vllm.entrypoints.openai.api_server \
    --model TheBloke/Llama-3-8B-Instruct-AWQ \
    --quantization awq \
    --max-model-len 4096 \
    --gpu-memory-utilization 0.85
```

### B. Maintain Server-Sent Events (Token Streaming)
Even with high token-per-second rates, streaming remains essential for UX. Continue using FastAPI and async generators to pipe the output from the local vLLM OpenAI-compatible endpoint directly to the frontend.

### C. Semantic Caching
Continue utilizing semantic caching via `all-MiniLM-L6-v2`. Bypassing the LLM for exact match or highly similar queries saves GPU cycles and electricity, ensuring the system remains responsive if multiple users query the system simultaneously.

## 4. Turnover Workflow (For the Students)
Once you have configured the Linux environment, installed the CUDA drivers, and validated the vLLM endpoint, advise the students to handle the following:

1. **Pipeline Development:** Build the RAG orchestration using LangChain or LlamaIndex to query the local API endpoint.
2. **Systemd Services:** Write a Linux systemd service for both the FastAPI backend and the vLLM engine, ensuring the services start sequentially on system boot.
3. **Ingestion Scripts:** Create automated Python scripts that process their source documents, generate embeddings, and persist them into the local FAISS or ChromaDB instance running in standard system memory.

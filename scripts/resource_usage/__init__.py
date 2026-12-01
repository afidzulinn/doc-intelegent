"""Measuring what each local model costs to run: processor, memory, graphics memory, and speed.

- `sampler` watches a process (and the graphics card) while a workload runs.
- `llama` starts a private `llama-server` for one model, on the graphics card or on the processor.
- `workloads` holds one function per model: the OCR and the vision reader.
- `vision` talks to the vision reader (PaddleOCR-VL) behind llama-server.

`python -m scripts.measure_resources` ties them together. Results hold counts and timings only;
no text read from a document is printed or stored.
"""

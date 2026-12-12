# 0002. What is kept, replaced and dropped

**Kept, nearly as is:** RRF fusion, the BM25 index and its regex tokenizer, the chunker, the invoice schema, chat memory, the retrieval metrics, the untrusted-text wrapper, and the shape of the chat core.

**Replaced:**
- ChromaDB and Gemini embeddings become an in-memory numpy index behind an `Embedder` protocol. The offline embedder hashes character n-grams (3 to 5) into 1,024 dimensions with `zlib.crc32`, so vectors are identical on every OS and CPU.
- Import-time start-up becomes an app factory with a lifespan hook: importing the module needs nothing.
- Live PDF extraction becomes a committed structured corpus (`data/invoices.json`). In a real system extraction is a batch job; the serving path reads an index.

**Dropped:** the MCP server, Slack bot, Gmail, RAGAS and the LLM judge. They stay in the invoice repo.

**Why not local neural embeddings** (fastembed, sentence-transformers): an 80 MB-plus model in the image or a download at pod start, and a much larger CVE surface. **Cost:** the offline mode cannot answer true paraphrase queries. The eval reports that category separately and does not gate on it.

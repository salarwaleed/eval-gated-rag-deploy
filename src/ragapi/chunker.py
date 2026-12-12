"""Invoice to chunks.

Vendored from invoice-hybrid-rag-mcp (commit 14cdbff, retrieval/chunker.py, MIT).
Changed: the chunk id prefix is the invoice's own `id` instead of a source file name.
"""

from .schema import Invoice


def invoice_to_chunks(invoice: Invoice) -> list[dict]:
    """Chunks per natural section: one header chunk, one chunk per line item.
    Built from the already-structured Invoice, not raw text, so chunk
    boundaries are clean."""
    chunks = [
        {
            "id": f"{invoice.id}_header",
            "text": (
                f"Invoice {invoice.invoice_number}, dated {invoice.date}, billed to {invoice.bill_to}. "
                f"Subtotal ${invoice.subtotal}, tax ${invoice.tax}, total due ${invoice.total_due}."
            ),
        }
    ]
    for i, item in enumerate(invoice.line_items):
        chunks.append(
            {
                "id": f"{invoice.id}_item{i}",
                "text": (
                    f"Line item on invoice {invoice.invoice_number}: {item.description}, "
                    f"quantity {item.quantity}, unit price ${item.unit_price}, total ${item.total}."
                ),
            }
        )
    return chunks

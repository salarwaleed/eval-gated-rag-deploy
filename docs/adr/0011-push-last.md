# 0011. Push to the registry comes last

An image is published only after it has been scanned and has actually run in a cluster. The same tar is used by scan, kind and push, and its sha256 is checked at each hand-over.

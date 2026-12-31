# Complete knowledge store reads (T17, decision 1201, R-206 and R-258)

SQLite readers in WAL mode hold a fixed end mark for their transaction. The store starts the transaction and establishes that view before paging. The complete scan seeks by the heads primary key. The filtered conflict scan uses the index on immutable record kind and record ID. Each query measures encoded row bytes before fetching the admitted key range. Authorization verifies the head and version IDs and retains the sorted version-to-row-digest encoding. [SQLite WAL §2.2](https://www.sqlite.org/wal.html#concurrency) · [Read transactions](https://www.sqlite.org/lang_transaction.html#read_transactions_versus_write_transactions)

On CPython 3.12.10 for Windows, a concurrent cache mkdir changed the missing-file lookup from WinError 3 to 2 during one nonstrict realpath call. `ntpath.realpath` retained the extended-length path marker, which failed the project containment comparison. The cache now checks and creates one directory component at a time, then validates the file path under the existing directory. Symlink and junction refusal still use the shared artifact checks.

Use the [required settings and limits](../knowledge-platform.md) when updating profiles. The CPU checks use synthetic data and labelled vectors.

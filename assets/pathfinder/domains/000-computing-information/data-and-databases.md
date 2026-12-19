# Data and databases
Domain: Computing and information
Use for: storing, structuring, querying, cleaning and backing up data, including spreadsheets.
Related: 500-science/statistics-and-probability, 000-computing-information/software-engineering, 000-computing-information/ai-and-machine-learning

## Key ideas
- **Relational model**: data in tables of rows, linked to each other by keys.
- **Primary and foreign keys**: the unique identifier of a row, and a reference to a row elsewhere.
- **Normalization**: store each fact once; denormalize on purpose when reads must be fast.
- **Index**: a sorted lookup structure that speeds reads and slows writes.
- **Transaction and ACID**: atomic, consistent, isolated and durable changes that fully happen or do not happen.
- **Schema**: the declared shape of the data; changing it later is a migration.
- **CAP theorem**: when the network splits, a distributed store must give up consistency or availability.
- **Data quality**: missing values, duplicates and mixed units decide how far any result can be trusted.

## Distinctions experts make
- **SQL vs NoSQL**: relational tables, or document, key-value, graph and column stores.
- **OLTP vs OLAP**: many small transactions, or large analytical scans.
- **Inner vs outer join**: keep only matching rows, or keep unmatched rows too.
- **Strong vs eventual consistency**: every read sees the latest write, or replicas catch up later.
- **Backup vs replication**: a copy from the past, and a live copy that repeats your mistakes instantly.
- **Wide vs long format**: one column per measurement, or one row per observation.

## Named methods
- **Entity-relationship modelling**: draw the things and their relationships before creating tables.
- **Query plan (EXPLAIN)**: ask the database how it will run a slow query.
- **Normal forms (1NF to 3NF)**: step-by-step rules for removing duplicated facts.
- **Tidy data**: each variable a column, each observation a row.
- **ETL pipeline**: extract, transform, load, with validation at each step.
- **3-2-1 backup rule**: three copies, on two kinds of media, one of them off site.

## Classic traps
- The N+1 query: one query for a list, then one more for every item in it.
- Joins that silently duplicate rows and inflate totals.
- NULL is not equal to NULL, and counting a column skips nulls.
- Storing money as floating-point numbers, or times without a time zone.
- A backup that has never been restored in a test.
- Spreadsheets that auto-convert identifiers and dates.

# Software engineering
Domain: Computing and information
Use for: writing, debugging, designing, testing and maintaining code.
Related: 000-computing-information/data-and-databases, 000-computing-information/cybersecurity, 700-arts-recreation/game-design

## Key ideas
- **Coupling and cohesion**: a module should do one thing and know little about the others.
- **Invariant**: a condition that must always hold; good designs and tests protect invariants.
- **Idempotency**: doing an operation twice has the same effect as once; essential for safe retries.
- **Interface contract**: what a component promises, kept separate from how it is built.
- **Technical debt**: shortcuts that charge interest on every later change.
- **Race condition**: a result that depends on timing between concurrent steps.
- **Version control**: history as a graph of commits that can be branched, merged and searched.
- **Regression**: a fixed bug or working feature that breaks again after a change.

## Distinctions experts make
- **Compile-time vs runtime**: errors caught before the program runs, and errors that appear while it runs.
- **Unit vs integration vs end-to-end test**: one piece alone, pieces together, the whole path a user takes.
- **Refactoring vs rewriting**: changing structure while keeping behaviour, and starting over.
- **Mutable vs immutable**: data that can change in place, and data that cannot.
- **Synchronous vs asynchronous**: waiting for a result, or continuing and being notified.
- **Concurrency vs parallelism**: dealing with many things at once, and doing many things at once.
- **Library vs framework**: you call a library; a framework calls you.

## Named methods
- **Minimal reproducible example**: the smallest program that still shows the bug.
- **git bisect**: binary search through history for the commit that broke something.
- **Test-driven development**: write a failing test, make it pass, then refactor.
- **Code review and continuous integration**: a second reader and automatic tests on every change.
- **Profiling**: measure before optimizing.
- **YAGNI and DRY**: do not build what is not needed yet; do not repeat knowledge in two places.

## Classic traps
- Premature optimization.
- Off-by-one errors, unhandled null values, and comparing floating-point numbers for equality.
- Patching the line that crashed instead of the cause upstream.
- The wrong abstraction, which costs more than a little duplication.
- Swallowing exceptions so failures pass silently.
- The big-bang rewrite that throws away years of fixes.

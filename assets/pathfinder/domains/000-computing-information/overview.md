# Computing and information: overview
Domain: Computing and information
Use for: computing or information questions that fit no subdomain file, and for general "how do I find out" questions.
Related: 500-science/mathematics, 100-philosophy-psychology/knowledge-and-evidence

## Key ideas
- **Abstraction**: each layer hides the one below; many bugs and confusions come from a layer that leaks.
- **Representation**: everything is bits plus an agreed encoding; a mismatched encoding corrupts meaning.
- **Algorithmic complexity**: how cost grows with input size (Big-O) matters more than raw speed.
- **State**: what a system remembers between steps; shared, changeable state is where the hard bugs live.
- **Trade-off**: speed against memory, consistency against availability, security against convenience. No choice is free.
- **Provenance**: who made a piece of information, when, and from what. It is the root of trusting it.

## Distinctions experts make
- **Data vs information vs knowledge**: raw values, values in context, and understanding you can act on.
- **Syntax vs semantics**: whether something is well formed, and what it means.
- **Symptom vs root cause**: where a fault shows up is rarely where it starts.
- **Primary vs secondary source**: the original record, and someone's account of it.
- **Specification vs implementation**: what a thing promises, and how it happens to do it.

## Named methods
- **Divide and conquer**: split a problem into smaller ones that can be solved alone.
- **Bisection**: halve the search space each step to find where something breaks.
- **Minimal reproducible example**: shrink a problem to the smallest case that still shows it.
- **Rubber-duck debugging**: explain the problem aloud, line by line, to expose the wrong assumption.
- **Triangulation**: confirm a claim with independent sources.

## Classic traps
- Optimizing before measuring where the time actually goes.
- "It works on my machine": ignoring differences in environment.
- Treating search ranking or a confident tone as evidence of truth.
- Changing several things at once, then not knowing which one mattered.
- Mistaking output that looks right for output that was checked.

# AI and machine learning
Domain: Computing and information
Use for: how models learn and fail, evaluating AI claims, building with models and agents, prompting.
Related: 500-science/statistics-and-probability, 000-computing-information/data-and-databases, 000-computing-information/software-engineering

## Key ideas
- **Generalization**: a model learns from training data; what counts is performance on data it has not seen.
- **Overfitting**: memorizing the training data, noise included, instead of learning the pattern.
- **Loss and gradient descent**: training nudges parameters step by step to shrink a measured error.
- **Embedding**: a vector for a piece of content, placed so that distance tracks meaning.
- **Transformer and attention**: the architecture behind modern language models; each token weighs the others.
- **Token and context window**: the unit a language model reads, and how much it can hold at once.
- **Hallucination**: fluent output with no support behind it; grounding in retrieved sources reduces it.
- **Distribution shift**: the world drifting away from the data the model was trained on.

## Distinctions experts make
- **Supervised vs unsupervised vs reinforcement learning**: learn from labels, from structure, or from reward.
- **Training vs inference**: building the model, and using it.
- **Pretraining vs fine-tuning vs prompting**: three ways to shape behaviour, from costly to cheap.
- **Precision vs recall**: how many flagged items were right, and how many right items were flagged.
- **Parameter vs hyperparameter**: learned by training, and chosen by the builder.
- **Model vs agent**: a model answers; an agent is a model with tools, memory and a loop.

## Named methods
- **Train, validation and test split**: tune on one set, report on a set never touched.
- **Cross-validation**: rotate the held-out part to get a steadier estimate.
- **Confusion matrix, F1 and ROC-AUC**: ways to see errors beyond plain accuracy.
- **Ablation study**: remove one component to learn what it contributes.
- **Retrieval-augmented generation (RAG)**: fetch relevant documents and answer from them.
- **Evals and error analysis**: a fixed test suite, plus reading the failures one by one.

## Classic traps
- Data leakage: test information slipping into training and producing results too good to be true.
- Reporting accuracy on imbalanced classes, where always guessing the majority scores well.
- Tuning to the benchmark until it stops measuring anything (Goodhart's law).
- Trusting a language model's facts or citations without checking them.
- Assuming more data fixes biased data.
- Describing a model in human terms and then reasoning from the metaphor.

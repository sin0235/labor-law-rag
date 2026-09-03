# LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain
---
source_pdf: "21_LegalBench_RAG.pdf"
pages: 12
language: "English / source text"
conversion: "Automated text extraction from PDF; figures remain as captions or extracted text where available."
---

<!-- page 1 -->
## Page 1

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the
Legal Domain

Nicholas Pipitone * 1 Ghita Houir Alami * 1

arXiv:2408.10343v1 [cs.AI] 19 Aug 2024

Abstract
Retrieval-Augmented Generation (RAG) systems
are showing promising potential, and are becoming increasingly relevant in AI-powered legal applications. Existing benchmarks, such as LegalBench, assess the generative capabilities of Large
Language Models (LLMs) in the legal domain,
but there is a critical gap in evaluating the retrieval
component of RAG systems. To address this, we
introduce LegalBench-RAG, the first benchmark
specifically designed to evaluate the retrieval
step of RAG pipelines within the legal space.
LegalBench-RAG emphasizes precise retrieval
by focusing on extracting minimal, highly relevant text segments from legal documents. These
highly relevant snippets are preferred over retrieving document IDs, or large sequences of imprecise
chunks, both of which can exceed context window
limitations. Long context windows cost more to
process, induce higher latency, and lead LLMs to
forget or hallucinate information. Additionally,
precise results allow LLMs to generate citations
for the end user. The LegalBench-RAG benchmark is constructed by retracing the context used
in LegalBench queries back to their original locations within the legal corpus, resulting in a dataset
of 6,858 query-answer pairs over a corpus of over
79M characters, entirely human-annotated by legal experts. We also introduce LegalBench-RAGmini, a lightweight version for rapid iteration and
experimentation. By providing a dedicated benchmark for legal retrieval, LegalBench-RAG serves
as a critical tool for companies and researchers
focused on enhancing the accuracy and performance of RAG systems in the legal domain. The
LegalBench-RAG dataset is publicly available at
https://github.com/zeroentropy-cc/legalbenchrag

Figure 1. Benchmarking The Retrieval Step Of RAG Systems

1. Introduction
In the rapidly evolving landscape of AI in the legal sector, Retrieval-Augmented Generation (RAG) (Lewis et al.,
2020) systems have emerged as a crucial technology. These
systems, which combine retrieval mechanisms with generative large language models (LLMs), show promising
potential for contextualized generation. However, as companies race to develop RAG-based solutions, a critical gap
in the ecosystem remains unaddressed: the lack of a dedicated benchmark for evaluating the retrieval component
in legal-specific RAG systems. Existing benchmarks such
as LegalBench (Guha et al., 2023) assess the reasoning capabilities of LLMs on complex legal questions, and how
effectively LLMs recall legal knowledge in their training
set. However, these existing benchmarks do not evaluate
the retrieval quality over a large corpus, which is crucial
for RAG-based systems. Similarly, a legal-specific RAG
benchmark is essential because legal documents have unique
structures, terminologies, and requirements that more general RAG benchmarks cannot adequately assess. General
benchmarks often lack the domain-specific nuances and
complex legal relationships found in real-world use cases.
These benchmarks (Yu et al., 2024) also generally focus on
recall without distinguishing between the retrieval of large,
contextually broad chunks and the precise retrieval of small,
highly relevant text snippets. The risk of hallucination at
generation increases as irrelevant information is included in

*

Equal contribution 1 ZeroEntropy, San Francisco, CA. Correspondence to: Nicholas Pipitone <npip99@gmail.com>, Ghita
Houir Alami <ghita.houir-alami@polytechnique.edu>.
Copyright 2024 by the authors.

1

<!-- page 2 -->
## Page 2

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

the context window of an LLM, which poses a significant
risk in the legal industry. Benchmarks such as RAGTruth
(Niu et al., 2024) study the extent of hallucinated content
at the generation step of RAG systems. Additionally, succinct annotations into highly relevant text snippets allow
a human-in-the-loop to quickly verify the veracity of an
LLM’s claims. To address all of these issues, a benchmark
is necessary to compare the quality of competing retrieval
algorithms. For this, we introduce LegalBench-RAG, the
first benchmark designed specifically for evaluating retrieval
systems in the legal domain. LegalBench-RAG provides
a rigorous framework to assess how well retrieval mechanisms can pinpoint exact legal references, offering a more
granular and relevant measure of performance than existing
benchmarks.

question and the context as inputs. It then generates an
answer yj,q with the likelihood PG (yj,q | q, rj,q ).
2.2. Retrieval Augmented Generation (RAG)
Benchmarks
Question-Answer Benchmarks have been introduced prior
to the adoption of RAG systems, and datasets such as HotPotQA (Yang et al., 2018) are still in use today. Multiple
RAG-specific benchmarks have also been created to assess
the quality of RAG systems. Retrieval Augmented Generation Benchmark (RGB) (Chen et al., 2023) and RECALL
(Liu et al., 2023) are two major contributions that asses the
performance of RAG models. However, these benchmarks
evaluate a simple case where the answer of a query can be
retrieved and solved in a general context. More complex
datasets such as MultiHop-RAG (Tang and Yang, 2024)
were also introduced to assess the retrieval and reasoning
capability of LLMs for complex multi-hop queries.

2. Related Work
2.1. Retrieval Augmented Generation (RAG)
A Retrieval-Augmented Generation (RAG) (Lewis et al.,
2020) system is an intelligent generative system that utilizes
a knowledge base, denoted as D, which contains a set of
documents. In this case, each document, represented as di ∈
D, is a string of legal text. A traditional implementation
will segment each document di into a set of chunks cj ∈ Ci .
These chunks are then transformed into vector embeddings
using a specialized embedding model. After the ingestion
of the documents, a user can submit a query q, which will
be vectorized using the same embedding model. The system
then retrieves the top-k chunks Rq = {r1 , r2 , . . . , rK } most
relevant to the query, using similarity metrics such as cosine
similarity. The retrieved chunks, together with the query
and a system prompt P , are processed by a large language
model (LLM) to generate the final response. This overall
process is formalized as:

2.3. LegalBench
LegalBench (Guha et al., 2023) was introduced to enable
greater study of legal reasoning capabilities of LLMs. It is a
collaboratively constructed legal reasoning benchmark consisting of 162 tasks covering six different types of legal reasoning. LegalBench was built through an interdisciplinary
process, in which tasks designed and hand-crafted by legal
professionals were collected. Because these subject matter
experts took a leading role in construction, tasks either measure legal reasoning capabilities that are practically useful,
or measure reasoning skills that lawyers find interesting.
2.4. Other legal focused benchmarks
In recent years, there has been considerable research aimed
at evaluating AI models’ abilities to undertake tasks traditionally handled by legal professionals (Maroudas et al.,
2022) (Katz et al., 2023).

Contextual Retriever(q, D) → Rq

Initial studies focused on complex legal tasks, such as document review (Wang et al., 2023) and case summarization
(Shen et al., 2022) (Shukla et al., 2022).

LLMP (q, Rq ) → answer
Contextual Retriever: The contextual retriever module
locates relevant information from an external knowledge
repository, returning a corresponding context set Rq . Typically, RAG architectures incorporate a bi-encoder retriever
such as DPR (Karpukhin et al., 2020), known for its efficiency and accuracy in information retrieval. The Contextual Retriever module often includes a reranking step. First,
the top-k ′ items are retrieved using a bi-encoder retriever.
Then, all k ′ items will be reranked using a cross-encoder
model that outputs a similarity score between q and each
item. The top k < k ′ results are returned.
Answer Generator: The generator component, which often
leverages a sequence-to-sequence model, receives both the

Subsequent research efforts have been directed towards the
challenges posed by legal texts, such as extensive document
lengths and specialized jargon (Li et al., 2023), (Chalkidis
et al., 2022).
Another critical area of investigation has been the creation
of tasks that assess various forms of inferential reasoning
commonly required in legal contexts (Chalkidis et al., 2022)
(Guha et al., 2023).

2

<!-- page 3 -->
## Page 3

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

Q&A Count
946
4042
1676
194
6858

Dataset Name
ContractNLI
Contract Understanding Atticus Dataset (CUAD)
M&A Understanding Dataset
Privacy QA
4 datasets

Dataset Description
NDA related documents
Private Contracts
M&A documents of public companies
Privacy policies of consumer apps
Variety of legal documents

Table 1. Summary of Datasets

3. A Benchmarking Dataset: LegalBench-RAG

ing annotations into queries. By creating these pairings
between queries and lists of relevant spans, we ensured that
the benchmark accurately reflects the retrieval capabilities
needed to locate exactly the relevant information within a
large legal corpus. This detailed index mapping is critical for evaluating retrieval-based models within the legal
domain.

3.1. LegalBench-RAG Constuction
In this section, we provide detailed information on the construction of the LegalBench-RAG dataset. Notably, we
describe the process of creating a set of Queries along with
the corresponding ground truth snippets sets derived from
the well-known LegalBench (Guha et al., 2023) dataset.

3.1.3. C ONSTRUCTION P ROCESS
3.1.1. S TARTING P OINT: L EGAL B ENCH

Each of the four source datasets is converted into
LegalBench-RAG queries through a slightly different process, but all four follow a similar formula.

Our benchmark development is based on LegalBench, a
collaboratively constructed legal reasoning benchmark consisting of 162 tasks covering six different types of legal
reasoning. LegalBench is a widely recognized dataset that
tests LLMs’ understanding of legal concepts and their legal
reasoning by providing them with the exact context needed
to answer legal questions. LegalBench focuses solely on
evaluating the generation phase of the RAG pipeline, assessing how well the LLM can generate accurate responses
given a certain context, task, and prompt. However, LegalBench does not benchmark the ability to extract the correct
context from within a larger corpus. This limitation is what
inspired the LegalBench-RAG benchmark.

First, as a pre-processing step, we must create unique descriptions of every document in the corpus, and we must
create a mapping between annotation categories and interrogatives.
From there, we can now generate our queries. A full
LegalBench-RAG query is constructed using the format:
"Consider (document description);
(interrogative)"
Therefore, every query is a combination of the document
description, and an interrogative. Each individual query in
LegalBench-RAG originates from an individual annotation
in the source dataset. The annotation itself provides the
document ID and annotation category, which we convert
into a description and interrogative using our pre-processed
mappings.

We selected four datasets to construct our retrieval benchmark: Privacy Question Answering (PrivacyQA) (Ravichander et al., 2019), Contract Understanding Atticus Dataset
(CUAD) (Hendrycks et al., 2021), Mergers and Acquisitions Understanding Dataset (MAUD) (Wang et al., 2023)
and Contract Natural Language Inference (ContractNLI)
(Koreeda and Manning, 2021).

3.1.4. E XAMPLE A NNOTATIONS

3.1.2. T RACING BACK TO O RIGINAL S OURCES

For instance, consider the Contract Understanding Atticus
Dataset (CUAD) ”Affiliate License-Licensee” task from
LegalBench.

To transform LegalBench into a retrieval benchmark, we undertook a comprehensive process to trace each text segment
used in LegalBench, back to its original location within
the source corpus. Each of the four source datasets used is
unique, but in general, the datasets have categorical annotations and associated context clauses for each annotation.
Our desired output is a pairing between queries and relevant spans, where each span is a range of characters in the
original corpus. Creating this dataset involved searching
in the original corpus for the context clauses, in order to
deduce the index span implied. And, it involved transform-

The goal of this task is to classify if a clause describes
a license grant to a licensee (incl. sublicensor) and the
affiliates of such licensee/sublicensor.
In LegalBench, a query appears as follows:

Query: Does the clause describe a license grant
3

<!-- page 4 -->
## Page 4

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

Query: Consider the Cologuard Promotion
Agreement between Exact Sciences Corporation
and Pfizer Inc.; Does this contract include any
right of first refusal, right of first offer, or right of
first negotiation?
Label (File): ExactSciencesCorp 20180822 8
-K EX-10.1 11331629 EX-10.1 Promotion
Agreement.txt
Label (Span): [51520, 52804]

to a licensee (incl. sublicensor) and the affiliates
of such licensee/sublicensor?
Clause: Supplier hereby grants Bank of America
a nonexclusive, (...) restrictions of this Section.
Label: Yes
Query: Does the clause describe a license grant
to a licensee (incl. sublicensor) and the affiliates
of such licensee/sublicensor?
Clause: Promptly upon receipt of notice from
Pfizer, Exact and Pfizer shall engage in exclusive good faith negotiations to enter into a definitive written agreement for the Ex-US Commercial
Rights.
Label: No

Notice the distinguishing characteristics between LegalBench and LegalBench-RAG. LegalBench will take a given
query, and convert the annotation label from the CUAD
dataset, into a Yes/No label based on whether or not the
label matches the query. LegalBench-RAG on the other
hand, will ask the same query, and the label will be the
filename and span of the relevant text necessary to answer
to the query.

In the original CUAD dataset, annotations appear as follows:

A detail omitted for brevity, is that LegalBench-RAG labels
will be not be a single filename and index range, but rather
an array of (filename, index range) tuples, as the source
dataset has annotations that are sets of non-adjacent spans.

Clause: Supplier hereby grants Bank of America
a nonexclusive, (...) restrictions of this Section.
File: CardlyticsInc 20180112 S-1 EX10.16 11002987 EX-10.16 Maintenance
Agreement1.pdf
Label: Irrevocable Or Perpetual License

3.2. Quality Control
Quality control is of crucial importance for any RAG benchmark, to ensure trust in recall and precision scores. All of
the annotations themselves were created by domain-experts
via the methods described by our four source datasets. On
top of this, our team conducted a thorough manual inspection of every data point in the dataset, employing the process
described below. Quality control was rigorously applied at
three critical decision points:

Clause: Promptly upon receipt of notice from
Pfizer, Exact and Pfizer shall engage in exclusive
good faith negotiations to enter into a definitive
written agreement for the Ex-US Commercial
Rights.
File: ExactSciencesCorp 20180822 8-K
EX-10.1 11331629 EX-10.1 Promotion
Agreement.pdf
Label: Rofr/Rofo/Rofn

In our LegalBench-RAG dataset, queries appear as follows:

Query: Consider the Software License, Customization, and Maintenance Agreement between
Cardlytics, Inc. and Bank of America; Are
the licenses granted under this contract nontransferable?
Label (File): CardlyticsInc 20180112 S-1
EX-10.16 11002987 EX-10.16 Maintenance
Agreement1.txt
Label (Span): [44579, 45211]

4

Mapping Annotation Categories to Interrogatives
The first step involved creating a mapping from annotation
categories to interrogatives. Unlike the original LegalBench,
where questions could be directly utilized, LegalBenchRAG necessitates that all text relevant to the query is included in the annotation, while irrelevant text is excluded.
To meet these stringent criteria, we manually constructed a
mapping where the relevant text would align precisely with
the domain experts’ annotations. Categories with inconsistent annotation precision were excluded entirely from our
dataset.
Mapping Document IDs to Descriptions
Second, we created the mapping from document IDs to document descriptions. For this, we utilized GPT-4o-mini to
automatically create a short description for each document,
utilizing the file name and approximate first and last paragraphs of the document. For consistency, the model was
given explicit instructions on how to format its description,

<!-- page 5 -->
## Page 5

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

3.3.2. L EGAL B ENCH -RAG AND
L EGAL B ENCH -RAG- MINI

and regular expressions (regex) was used to validate the output format. Each description was then manually inspected.
We also used embedding similarity on every pair of document descriptions to find pairs of most similar descriptions,
manually excluding any pairs that could not be distinctly
differentiated.

Given the consequent size of LegalBench-RAG, this paper
also introduces LegalBench-RAG-mini, a more lightweight
version of the benchmark we proposed. LegalBench-RAGmini was created by selecting exactly 194 queries from each
of the four datasets PrivacyQA, CUAD, MAUD and ContractNLI. We select the portions of the corpus corresponding
to these queries accordingly. This results in a dataset of 776
queries as described in Table 3.

Selection of Annotation Categories
The final decision point was determining which annotation
categories to include. This decision was informed by our
manual evaluations of the precision levels across categories,
with inconsistent categories being excluded to preserve the
integrity of the benchmark.

3.4. Significance of this work

Through these quality control measures, we have verified the
robustness and reliability of the LegalBench-RAG dataset,
ensuring that each critical decision point aligns with the
intended benchmark standards.

Creating datasets in the legal space is a difficult, timeconsuming and costly task. For instance, The CUAD dataset
alone, was a year-long effort that required the expertise of
over 40 lawyers to generate 13,000 annotations. Given that
9,283 pages were reviewed at least 4 times, that each page
required 5-10 minutes of review, and assuming a rate of
$500 per hour for legal expertise, then we can estimate
that the creation of the CUAD dataset would cost around
$2,000,000 to replicate.

3.3. Dataset Structure
The LegalBench-RAG benchmark is structured around two
primary components: the original corpus and the QA pairs.
The corpus includes the documents from our four source
datasets. It excludes documents that were not asked by at
least one query in LegalBench-RAG. Additionally, every
document is in .txt format, utilizing the txt files provided by
the source datasets. We opt to utilize the original uncleaned,
often messy, file names representative of file names found
in the industry.

LegalBench-RAG is the first publicly available retrievalfocused legal benchmark, and can be used for both commercial and academic purposes to assess the quality of the
retrieval step of RAG pipelines on legal tasks. We hope
that the introduction of this dataset allows the industry to
more easily compare and iterate upon the plethora of RAG
techniques available today, by providing a standardized evaluation framework for these techniques.

The QA pairs are directly linked to the documents within
the corpus. Appendix A provides a detailed structure of
these QA pairs. Each query is associated with a list of relevant snippets extracted from the different documents in
the corpus that directly answer the query. For each snippet,
the file path, the exact quote, and the precise character indices within the document are provided, ensuring a clear
reference to the original source. This detailed mapping is
crucial for accurately assessing retrieval capabilities within
the LegalBench-RAG benchmark.

3.5. Limitations
We make note of the several limitations of this dataset.
Our four source datasets include NDAs, M&A agreements,
various commercial contracts, and the privacy policies of
consumer-facing online companies. While this is broad, this
dataset is not made of an exhaustive list of all existing documents in the legal industry. For example, this benchmark
does not assess structured numerical data parsing, which is
relevant for cases involving financial fraud. It also does not
assess the parsing and analyzing of medical records, which
is relevant in personal injury suits.

3.3.1. D ESCRIPTIVE S TATISTICS
LegalBench-RAG is composed of 4 datasets and totals almost 80 million characters in its corpus across 714 documents. Each pair is annotated by legal experts, ensuring
the highest accuracy and relevance for this benchmark. We
extract 6,889 question-answer pairs which constitutes our
retrieval benchmark. The outcome is a robust dataset that we
call LegalBench-RAG. The statistics regarding this corpus
are presented in Table 2.

Notably, the queries in this benchmark are always answered
by exactly one document, so this benchmark does not assess
the ability of a retrieval system to reason across information
found in multiple documents. It only assesses the ability of
a retrieval system to select the correct document, and then
the correct snippets within that document.
Through manual inspection, we were able to find several
queries that do require multi-hop reasoning, which is a
difficult task to achieve. However, there is room to create

5

<!-- page 6 -->
## Page 6

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

Number of Documents
Number of Corpus Characters
Average Document Length
Number of Queries
Link

ContractNLI

MAUD

CUAD

PrivacyQA

Total

95
1,013,969
10,673
977
ContractNLI

150
52,721,337
351,476
1,676
MAUD

462
25,792,044
55,827
4,042
CUAD

7
176,864
25,266
194
PrivacyQA

714
79,704,214
443,242
6,889

CUAD
29
1,211,773
194

PrivacyQA
7
176,864
194

Total
72
8,682,104
776

Table 2. Dataset Statistics

Number of Documents
Number of Corpus Characters
Number of Queries

ContractNLI
18
184,267
194

MAUD
18
7,109,200
194

Table 3. Summary of datasets in LegalBench-RAG-mini, including the number of documents, corpus characters, and queries.

even more complexr queries that require a very high number
of hops to generate the correct snippets.

4.1.2. P OST-P ROCESSING S TRATEGIES
Following retrieval, several critical design decisions must
be made in the post-processing phase. One key parameter is
the number of retrieved chunks (i.e., the choice of k in top-k
retrieval) that are subsequently input to the large language
model (LLM). This selection is pivotal due to the inherent
trade-off between maximizing the relevant context provided
to the LLM and minimizing the introduction of noise, which
could increase the risk of hallucination. Furthermore, the
decision to employ a reranker model on the retrieved chunks
represents another crucial consideration, as it can substantially alter the final set of chunks presented to the LLM,
potentially impacting the model’s overall performance.

4. Benchmarking RAG systems using
LegalBench-RAG
A typical RAG system operates in two phases: the retrieval
phase and the generation phase. LegalBench-RAG is designed to assess the effectiveness of the retrieval phase,
while the original LegalBench can be utilized to evaluate
the performance of the generation phase. In this section,
we demonstrate how LegalBench-RAG can be employed
to measure the quality of retrieval. The code to run the
benchmark is publicly available here.
All the experiments conducted in this work are run on
LegalBench-RAG-mini.

4.1.3. OTHER DESIGN DECISIONS
Among other critical decisions, the choice of the embedding
model to use is a common one. Embedding models can
vary significantly in how well they represent textual content. A well-chosen embedding model can enhance retrieval
accuracy by producing more meaningful and contextually
relevant embeddings, which improves the quality of the
retrieval.

4.1. Hyperparameters in RAG Pipelines
Implementing a RAG pipeline involves selecting various hyperparameters and making critical design decisions, which
can be adjusted to optimize performance. In this section, we
discuss a few design decisions that will be evaluated using
LegalBench-RAG.

4.2. Experimental Setup

4.1.1. P RE -P ROCESSING S TRATEGIES

In this evaluation experiment, we implement multiple RAG
pipelines that we benchmark using LegalBench-RAG. We
conduct several experiments to study the impact of the
chunking strategy and the effect of reranking the retrieved
chunks using a specialized model.

As discussed in Section 2.1, standard RAG pipelines typically generate embeddings from document chunks using
an embedding model. The method by which documents
are divided into these chunks is a crucial design consideration (Pinecone, 2024). Different strategies can be employed, ranging from simple fixed-size chunks with potentially overlapping segments, to recursive and contextual approaches, to more sophisticated semantic chunking methods
(FullStackRetrieval-com, 2024). The choice of chunking
strategy can significantly impact the effectiveness of the
retrieval system.

We used OpenAI’s ”text-embedding-3-large” embeddings
for the embedding model (OpenAI, 2024). We chose SQLite
Vec as a vector database and Cohere’s ”rerank-english-v3.0”
as our reranker model (Cohere, 2024). The two chunking strategies we benchmarked here are (1) a naive fixedsize chunking method with a chunk size of 500 characters
6

<!-- page 7 -->
## Page 7

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

Precision @ k
PrivacyQA
ContractNLI
MAUD
CUAD
ALL

Recall @ k

1

2

4

8

16

32

64

1

2

4

8

16

32

64

7.86
16.45
3.36
9.27
2.40

7.31
14.80
2.65
8.05
3.76

6.41
12.53
2.18
5.98
4.97

5.06
9.73
1.89
4.33
4.33

3.58
6.70
1.48
2.77
3.39

2.41
4.65
1.06
1.77
2.17

1.54
3.04
0.75
1.09
1.29

7.45
11.32
2.54
12.60
3.37

12.53
19.10
3.12
19.47
8.44

20.88
29.79
4.53
27.92
21.30

32.38
45.59
8.75
40.70
34.51

42.45
56.75
13.16
51.02
48.88

54.27
69.88
18.36
64.38
64.47

66.07
86.57
25.62
75.71
76.39

Table 4. Performance comparison on different datasets for Precision and Recall at various k values for the Naive Method.

Precision @ k
Privacy QA
ContractNLI
MAUD
CUAD
ALL

Recall @ k

1

2

4

8

16

32

64

1

2

4

8

16

32

64

14.38
6.63
2.65
1.97
6.41

13.55
5.29
1.77
4.03
6.16

12.34
3.89
1.96
4.83
5.76

9.03
2.81
1.40
4.20
4.36

6.06
1.98
1.39
2.94
3.09

4.17
1.29
1.15
1.99
2.15

2.81
0.90
0.82
1.25
1.45

8.85
7.63
1.65
1.62
4.94

15.21
11.33
2.09
8.11
9.19

27.92
17.34
4.59
17.72
16.90

42.37
24.99
6.18
31.68
26.30

55.12
35.80
12.93
44.38
37.06

71.19
46.57
21.04
60.04
49.71

84.19
61.72
28.28
74.70
62.22

Table 5. Performance comparison on different datasets for Precision and Recall at various k values for the Recursive Character Text
Splitter Method.

5. Results and Discussion

with no overlap, and (2) a Recursive Character Text Splitter
(RCTS) (LangChain, 2024), which divides text into smaller
chunks by sequentially attempting to split on a predefined
list of characters which maintains paragraphs, sentences,
and words together. The two post-processing we evaluated
here are (1) no reranker after the retrieval, and (2) Cohere
Reranker after the retrieval.

5.1. Results of the experimentation
The overall evaluation results are computed for varying
values of k between 1 and 64 and for each of the four dataset
and are also aggregated across all datasets using an equal
weight for each dataset. Figures 2 and 3 display Recall@k
and Precision@k, respectively, for all method combinations.

To evaluate the results on LegalBench-RAG, we weight the
metrics equally on each dataset, independently from the
number of documents or queries they contain.

This experiment demonstrates that the most effective strategy was the Recursive Text Character Splitter (RTCS) without a reranker. Surprisingly, the performance of the Cohere
Reranker was inferior compared to not using a reranker. This
result may be attributed to the difficulty of this benchmark
and its focus on legal text, which may not align well with a
general-purpose model like Cohere’s reranker. Both precision and recall were highest with the RTCS + No reranker
configuration. As anticipated, recall improved with increasing values of k, while precision decreased. The observed
low precision values could be due to the highly targeted and
concise nature of the ground truth.

4.3. Variation of preprocessing splitting strategies
In our initial experiment, we fixed all hyperparameters and
compared the impact of transitioning from a naive chunking
strategy to a Recursive Text Character Splitter (RTCS). The
performance results for each dataset, as well as varying
values of k, are presented in Tables 4 and 5.
4.4. Variation of postprocessing method
We conduct a second experiment where we freeze all other
hyperparameters and change the post-processing method
used only. We compare using no reranking stategy of the
retrieved chunks and using Cohere’s Reranker model. The
results of this comparison are shown in Tables 4 and 6
respectively. We also run our benchmark on the RCTS
method with Cohere’s Reranker in Table 7.

5.2. Comparison of the four datasets
Additionally to the standard evaluation conducted, we also
aggregated Recall@k and Precision@k across all four of
the different methods experimented with for each of the four
datasets. The goal was to assess the relative difficulty of
achieving high scores on each dataset, as shown in Figures
4 and 5.

7

<!-- page 8 -->
## Page 8

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

Precision @ k
PrivacyQA
ContractNLI
MAUD
CUAD
ALL†

Recall @ k

1

2

4

8

16

32

64

1

2

4

8

16

32

64

14.38
6.63
2.64
1.97
6.41

13.55
5.28
1.77
4.03
6.16

12.34
3.89
1.96
4.83
5.76

9.02
2.81
1.40
4.20
4.36

6.06
1.98
1.38
2.94
3.09

4.17
1.29
1.15
1.99
2.15

2.81
0.90
0.82
1.25
1.45

8.85
7.63
1.65
1.62
4.94

15.21
11.34
2.09
8.11
9.19

27.92
17.34
5.59
17.72
16.90

42.37
24.99
6.18
31.68
26.30

55.12
35.80
12.93
44.38
37.05

71.19
46.57
21.04
60.04
49.71

84.19
61.72
28.28
74.70
62.22

Table 6. Performance comparison on different datasets for Precision and Recall at various k values for the Naive Method with the Cohere
Reranker.

Precision @ k
PrivacyQA
ContractNLI
MAUD
CUAD
ALL†

Recall @ k

1

2

4

8

16

32

64

1

2

4

8

16

32

64

13.94
5.08
1.94
3.53
6.13

15.91
5.59
2.63
4.18
7.08

13.32
5.04
2.05
6.18
6.65

9.57
3.67
1.77
5.06
5.02

6.88
2.52
1.79
3.93
3.78

4.68
1.75
1.55
2.74
2.68

3.28
1.17
1.12
1.66
1.81

7.32
4.91
0.52
3.17
3.98

16.12
9.33
2.48
7.33
8.82

25.65
16.09
4.39
18.26
16.10

35.60
25.83
7.24
28.67
24.34

51.87
35.04
14.03
42.50
35.86

64.98
46.90
22.60
55.66
47.54

79.61
62.97
31.46
70.19
61.06

Table 7. Performance comparison on different datasets for Precision and Recall at various k values for the RCTS Method with the Cohere
Reranker.

We analyzed the performance of all methods across the four
datasets and found that, as expected, the PrivacyQA dataset
is the easiest benchmark. It consistently yielded the highest
scores across all methods, indicating that this dataset was
easier for the models to interpret. Specifically, on the RCTS
with No reranker evaluation, the highest Precision@1 was
achieved with 14.38%, and Recall@64 reached 84.19%.
This high performance can be attributed to the nature of the
PrivacyQA dataset, which features questions about private
company policies from non-lawyers, making the text more
straightforward and less complex.
In contrast, the MAUD dataset proved to be the most challenging. Precision@1 was only 2.65%, and Recall@64
reached just 28.28%. The complexity and specialization of
the MAUD dataset, which includes highly technical legal
jargon, make it particularly difficult for models to retrieve
relevant information accurately. The poor performance of
the Cohere Reranker on this dataset, and across the board,
highlights the limitations of using general-purpose models
on specialized legal text.

Figure 2. Recall @ k across all datasets

The ContractNLI and CUAD datasets also presented unique
challenges, though they were not as difficult as MAUD.
These results suggest that while these datasets are challenging, they are not as inaccessible to retrieval models
as MAUD, likely due to their somewhat less specialized
language.

Figure 3. Precision @ k across all datasets

8

<!-- page 9 -->
## Page 9

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

tiveness of different chunking strategies and post-processing
methods, revealing that advanced chunking techniques like
the Recursive Text Character Splitter (RTCS) significantly
enhance retrieval performance. Interestingly, the use of
general-purpose rerankers, such as Cohere’s model, showed
limitations, highlighting the need for domain-specific tools
in legal AI applications.
The results underscore the importance of specialized benchmarks that can accurately capture the nuances of legal text
retrieval. LegalBench-RAG not only facilitates a more granular evaluation of retrieval mechanisms but also provides
a foundation for further advancements in the development
of RAG systems tailored to the legal field. As legal AI
continues to evolve, the availability of such targeted benchmarks will be crucial for driving innovation and ensuring
the reliability of AI-driven legal tools.

Figure 4. Recall @ k across all datasets

References
Ilias Chalkidis, Abhik Jana, Dirk Hartung, Michael Bommarito, Ion Androutsopoulos, Daniel Katz, and Nikolaos Aletras. LexGLUE: A benchmark dataset for legal
language understanding in English. In Smaranda Muresan, Preslav Nakov, and Aline Villavicencio, editors, Proceedings of the 60th Annual Meeting of the Association
for Computational Linguistics (Volume 1: Long Papers),
pages 4310–4330, Dublin, Ireland, May 2022. Association for Computational Linguistics. doi: 10.18653/v1/
2022.acl-long.297. URL https://aclanthology.
org/2022.acl-long.297.

Figure 5. Precision @ k across all datasets

5.3. Future Work
These results highlight the need for more specialized and
challenging legal benchmarks to effectively assess the quality of retrieval systems. Moreover, the consistently poor
performance of the Cohere Reranker, particularly on the
more challenging datasets like MAUD, indicates that there
is significant room for improvement in reranking models.
Future research could explore fine-tuning or developing new
rerankers specifically designed for legal text, potentially incorporating more legal-specific features or training on larger,
more diverse legal corpora.

Jiawei Chen, Hongyu Lin, Xianpei Han, and Le Sun. Benchmarking large language models in retrieval-augmented
generation, 2023. URL https://arxiv.org/abs/
2309.01431.
Cohere. Rerank, 2024. URL https://docs.cohere.
com/reference/rerank. Accessed: 2024-08-15.
FullStackRetrieval-com. Levels of text splitting. https:
//github.com/FullStackRetrieval-com/
RetrievalTutorials, 2024.
URL https:
//github.com/FullStackRetrieval-com/
RetrievalTutorials/blob/main/
tutorials/LevelsOfTextSplitting/5_
Levels_Of_Text_Splitting.ipynb. Accessed:
2024-08-15.

6. Conclusion
In conclusion, this paper introduces LegalBench-RAG,
the first benchmark specifically designed to evaluate the
retrieval component of Retrieval-Augmented Generation
(RAG) systems in the legal domain. By leveraging existing expert-annotated legal datasets and meticulously
mapping question-answer pairs back to their original contexts, LegalBench-RAG provides a robust framework for
assessing retrieval precision and recall. The creation of
both LegalBench-RAG and its lightweight counterpart,
LegalBench-RAG-mini, addresses a critical gap in the evaluation of RAG systems, particularly in contexts where legal
accuracy is paramount.

Neel Guha, Julian Nyarko, Daniel E. Ho, Christopher Ré,
Adam Chilton, Aditya Narayana, Alex Chohlas-Wood,
Austin Peters, Brandon Waldon, Daniel N. Rockmore,
Diego Zambrano, Dmitry Talisman, Enam Hoque, Faiz
Surani, Frank Fagan, Galit Sarfaty, Gregory M. Dickinson, Haggai Porat, Jason Hegland, Jessica Wu, Joe
Nudell, Joel Niklaus, John Nay, Jonathan H. Choi, Kevin

Through a series of experiments, we demonstrated the effec9

<!-- page 10 -->
## Page 10

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

Tobia, Margaret Hagan, Megan Ma, Michael Livermore,
Nikon Rasumov-Rahe, Nils Holzenberger, Noam Kolt,
Peter Henderson, Sean Rehaag, Sharad Goel, Shang Gao,
Spencer Williams, Sunny Gandhi, Tom Zur, Varun Iyer,
and Zehua Li. Legalbench: A collaboratively built benchmark for measuring legal reasoning in large language
models, 2023. URL https://arxiv.org/abs/
2308.11462.

A benchmark for llms robustness against external counterfactual knowledge, 2023. URL https://arxiv.
org/abs/2311.08147.
Stelios Maroudas, Sotiris Legkas, Prodromos Malakasiotis, and Ilias Chalkidis. Legal-tech open diaries: Lesson
learned on how to develop and deploy light-weight models in the era of humongous language models, 2022. URL
https://arxiv.org/abs/2210.13086.

Dan Hendrycks, Collin Burns, Anya Chen, and Spencer
Ball. Cuad: An expert-annotated nlp dataset for legal
contract review, 2021. URL https://arxiv.org/
abs/2103.06268.

Cheng Niu, Yuanhao Wu, Juno Zhu, Siliang Xu, Kashun
Shum, Randy Zhong, Juntong Song, and Tong Zhang.
Ragtruth: A hallucination corpus for developing trustworthy retrieval-augmented language models, 2024. URL
https://arxiv.org/abs/2401.00396.

Vladimir Karpukhin, Barlas Oğuz, Sewon Min, Patrick
Lewis, Ledell Wu, Sergey Edunov, Danqi Chen, and Wen
tau Yih. Dense passage retrieval for open-domain question answering, 2020. URL https://arxiv.org/
abs/2004.04906.

OpenAI.
Embedding models, 2024.
URL
https://platform.openai.com/docs/
guides/embeddings/embedding-models.
Accessed: 2024-08-15.

Daniel Martin Katz, Dirk Hartung, Lauritz Gerlach, Abhik
Jana, and Michael J. Bommarito II au2. Natural language
processing in the legal domain, 2023. URL https:
//arxiv.org/abs/2302.12039.

Pinecone.
Chunking strategies, 2024.
URL
https://www.pinecone.io/learn/
chunking-strategies/. Accessed: 2024-08-15.

Yuta Koreeda and Christopher D. Manning. Contractnli: A
dataset for document-level natural language inference for
contracts, 2021. URL https://arxiv.org/abs/
2110.01799.

Abhilasha Ravichander, Alan W Black, Shomir Wilson,
Thomas Norton, and Norman Sadeh. Question answering
for privacy policies: Combining computational and legal perspectives, 2019. URL https://arxiv.org/
abs/1911.00841.

LangChain. Recursive text splitter, 2024. URL https:
//python.langchain.com/v0.1/docs/
modules/data_connection/document_
transformers/recursive_text_splitter/.
Accessed: 2024-08-15.

Zejiang Shen, Kyle Lo, Lauren Yu, Nathan Dahlberg, Margo
Schlanger, and Doug Downey. Multi-lexsum: Real-world
summaries of civil rights lawsuits at multiple granularities, 2022. URL https://arxiv.org/abs/2206.
10883.

Patrick S. H. Lewis, Ethan Perez, Aleksandra Piktus, Fabio
Petroni, Vladimir Karpukhin, Naman Goyal, Heinrich
Küttler, Mike Lewis, Wen-tau Yih, Tim Rocktäschel, Sebastian Riedel, and Douwe Kiela. Retrieval-augmented
generation for knowledge-intensive NLP tasks. CoRR,
abs/2005.11401, 2020. URL https://arxiv.org/
abs/2005.11401.

Abhay Shukla, Paheli Bhattacharya, Soham Poddar, Rajdeep Mukherjee, Kripabandhu Ghosh, Pawan Goyal,
and Saptarshi Ghosh. Legal case document summarization: Extractive and abstractive methods and their evaluation, 2022. URL https://arxiv.org/abs/2210.
07544.

Zehua Li, Neel Guha, and Julian Nyarko. Don’t use a
cannon to kill a fly: An efficient cascading pipeline
for long documents. In Proceedings of the Nineteenth International Conference on Artificial Intelligence and Law, ICAIL ’23, page 141–147, New
York, NY, USA, 2023. Association for Computing
Machinery. ISBN 9798400701979. doi: 10.1145/
3594536.3595142. URL https://doi.org/10.
1145/3594536.3595142.
Yi Liu, Lianzhe Huang, Shicheng Li, Sishuo Chen, Hao
Zhou, Fandong Meng, Jie Zhou, and Xu Sun. Recall:
10

Yixuan Tang and Yi Yang.
Multihop-rag: Benchmarking retrieval-augmented generation for multi-hop
queries, 2024. URL https://arxiv.org/abs/
2401.15391.
Steven H. Wang, Antoine Scardigli, Leonard Tang, Wei
Chen, Dimitry Levkin, Anya Chen, Spencer Ball, Thomas
Woodside, Oliver Zhang, and Dan Hendrycks. Maud: An
expert-annotated legal nlp dataset for merger agreement
understanding, 2023. URL https://arxiv.org/
abs/2301.00876.

<!-- page 11 -->
## Page 11

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

Zhilin Yang, Peng Qi, Saizheng Zhang, Yoshua Bengio,
William W. Cohen, Ruslan Salakhutdinov, and Christopher D. Manning. Hotpotqa: A dataset for diverse, explainable multi-hop question answering, 2018. URL
https://arxiv.org/abs/1809.09600.
Hao Yu, Aoran Gan, Kai Zhang, Shiwei Tong, Qi Liu, and
Zhaofeng Liu. Evaluation of retrieval-augmented generation: A survey, 2024. URL https://arxiv.org/
abs/2405.07437.

11

<!-- page 12 -->
## Page 12

LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain

A. Appendix A
Note: Ellipses (...) were added to replace large regions of text, for readability purposes.
1

{
"tests": [
{
"query": "Consider the Non-Disclosure Agreement (...) to the Confidential
Information?",
"snippets": [
{
"file_path": "contractnli/CopAcc_NDA-and-ToP-Mentors_2.0_2017.txt",
"span": [
11461,
11963
],
"answer": "Any and all proprietary rights, including but not limited
to rights to and in inventions(...) with the Copernicus
Accelerator 2017."
}
]
},
...
{
"query": "Consider the Non-Disclosure Agreement (...) include technical
information?",
"snippets": [
{
"file_path": "contractnli/CopAcc_NDA-and-ToP-Mentors_2.0_2017.txt",
"span": [
7752,
8016
],
"answer": "Confidential Information means any Idea disclosed to Mentor
, (...) and/or its description and any conclusions. "
}
]

2
3
4
5
6
7
8
9
10
11
12

13
14
15
16
17
18
19
20
21
22
23
24
25
26
27
28
29

}

Appendix A: Extract of the QA pairs in LegalBench-RAG

12


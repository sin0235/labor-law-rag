# A Hybrid RAG-LLaMA Framework for Scalable and Accurate Interpretation of Legal Texts
---
source_pdf: "03_Hybrid_RAG_LLaMA_Legal_Texts.pdf"
pages: 14
language: "English / source text"
conversion: "Automated text extraction from PDF; figures remain as captions or extracted text where available."
---

<!-- page 1 -->
## Page 1

Applied Artiﬁcial Intelligence
An International Journal

ISSN: 0883-9514 (Print) 1087-6545 (Online) Journal homepage: www.tandfonline.com/journals/uaai20

A Hybrid RAG-LLaMA Framework for Scalable and
Accurate Interpretation of Legal Texts
Viswavardhan Reddy Karna , Rajesh R M , B Sathish Babu , Neethu S ,
Manasa M & Harshitha V
To cite this article: Viswavardhan Reddy Karna , Rajesh R M , B Sathish Babu , Neethu
S , Manasa M & Harshitha V (2026) A Hybrid RAG-LLaMA Framework for Scalable and
Accurate Interpretation of Legal Texts, Applied Artiﬁcial Intelligence, 40:1, 2626097, DOI:
10.1080/08839514.2026.2626097
To link to this article: https://doi.org/10.1080/08839514.2026.2626097

© 2026 The Author(s). Published with
license by Taylor & Francis Group, LLC.
Published online: 05 Feb 2026.

Submit your article to this journal

Article views: 1974

View related articles

View Crossmark data

Full Terms & Conditions of access and use can be found at
https://www.tandfonline.com/action/journalInformation?journalCode=uaai20

<!-- page 2 -->
## Page 2

APPLIED ARTIFICIAL INTELLIGENCE
2026, VOL. 40, NO. 1, e2626097 (13 pages)
https://doi.org/10.1080/08839514.2026.2626097

A Hybrid RAG-LLaMA Framework for Scalable and Accurate Interpretation
of Legal Texts
Viswavardhan Reddy Karna
and Harshitha V a

a

, Rajesh R Ma, B Sathish Babu

a

, Neethu S

b

, Manasa Ma,

a

Department of AIML, RV College of Engineering, Bengaluru, India; bDepartment of CSE, RV College of Engineering, Bengaluru,
India
ABSTRACT

Interpreting Indian tax law is challenging due to frequent legislative amendments,
complex statutory structures, and the requirement for precise citation. This paper pre­
sents TaxFlow, a domain-specific legal assistant that integrates a hybrid RetrievalAugmented Generation (RAG) framework with the LLaMA-3 language model for statu­
tory question answering. The system is trained on a curated corpus of Indian tax statutes,
government gazettes, and case law, processed through structured extraction, segmen­
tation, and dense–sparse indexing. TaxFlow incorporates temporal validity filtering to
ensure that retrieved provisions reflect the legally effective version at query time. The
architecture combines FAISS-based retrieval, legal-domain adapters, and critique-driven
generation to reduce hallucinations and improve citation fidelity. Evaluation is con­
ducted on a unified Indian tax law benchmark using automatic metrics. Experimental
results show that TaxFlow achieves 96.5% accuracy and a 95.0% F1-score, demonstrating
consistent and substantial improvements over representative baseline systems, while
BLEU and ROUGE-L scores demonstrate significant improvements in linguistic quality.
The findings confirm the effectiveness of domain-adapted hybrid RAG systems for
reliable and scalable legal assistance.

Introduction
Interpreting and applying tax law in India remains a complex undertaking due to frequent legislative
amendments, intricate drafting, and the layered nature of statutory provisions. These characteristics create
barriers not only for legal practitioners but also for auditors, tax professionals, and policymakers who
require reliable interpretations for decision-making. Traditional retrieval systems – such as static databases
and rule-based expert systems – offer structured access to documents but lack adaptability to evolving
contexts, often resulting in incomplete or ambiguous outcomes. Consequently, there is a pressing need for
advanced computational approaches that can deliver precise and context-aware interpretations at scale.
Recent advances in artificial intelligence (AI) and natural language processing (NLP) provide a viable
pathway toward addressing these challenges. Large Language Models (LLMs), when coupled with retrievalaugmented generation (RAG), enable dynamic consultation of authoritative corpora before generating
responses, thereby enhancing factual reliability and reducing hallucinations (Lewis et al. 2021).
Foundational contributions, including RAG (Lewis et al. 2021), ATLAS (Izacard et al. 2022), and RETRO
(Borgeaud et al. 2022), established the benefits of retrieval–generation integration. Subsequent innovations,
such as Self-RAG (Shi et al. 2023) and IRCoT (Trivedi et al. 2023), demonstrated improved robustness in
multi-hop reasoning. Benchmarking efforts (Muennighoff et al. 2023) have reinforced the transformative
potential of these models, though challenges concerning latency, retrieval fidelity, and scalability remain
unresolved. In parallel, the legal domain has increasingly adopted NLP methods, supported by benchmark
datasets such as LexGLUE (Chalkidis et al. 2021), Pile of Law (Henderson et al. 2022), and LegalBench
(Holzenberger et al. 2022). Surveys highlight progress in classification, statutory interpretation, and case
reasoning (Ariai, Mackenzie, and Demartini 2025; Quevedo et al. 2022). Nonetheless, jurisdictional
CONTACT Viswavardhan Reddy Karna
of Engineering, Bengaluru, India

viswavardhank@rvce.edu.in

Department of Artificial Intelligence and Machine Learning, RV College

© 2026 The Author(s). Published with license by Taylor & Francis Group, LLC.
This is an Open Access article distributed under the terms of the Creative Commons Attribution License (http://creativecommons.org/licenses/by/4.0/), which permits
unrestricted use, distribution, and reproduction in any medium, provided the original work is properly cited. The terms on which this article has been published allow
the posting of the Accepted Manuscript in a repository by the author(s) or with their consent.

<!-- page 3 -->
## Page 3

e2626097-2

V. R. KARNA ET AL.

imbalances persist, with most benchmarks focused on Western legal systems and limited resources available
for Indian contexts (Sharma, Iyer, and Srinivasan 2024; Xu et al. 2023). Furthermore, explainability and
citation fidelity remain open challenges in legal AI (Richmond 2024). Applied works, such as CaseLaw-RAG
(Kshitij, Gupta, and Singh 2024) and RAG-Fusion (Rackauckas 2024), have shown progress in citation
reliability; however, their scope remains narrow, and evaluations lack consistency.
In response to these limitations, this study introduces TaxFlow, an AI-driven legal assistant explicitly
designed for Indian tax law. The system integrates LLaMA-3 (Meta 2024) with a hybrid RAG pipeline,
orchestrated using LangChain, Hugging Face inference tools, and FAISS-based vector indexing. Legal
sources, including statutory gazettes, government notifications, and case law, are processed through
a rigorous pipeline of extraction, cleaning, segmentation, and embedding, enabling scalable and contextsensitive responses. This modular design ensures adaptability to evolving statutory frameworks while
delivering outputs that are legally coherent and practitioner-ready.
The novelty of this work lies in its hybrid retrieval framework, tailored to Indian tax law, which combines
dense and sparse retrieval with domain-specific legal adapters. Unlike prior RAG systems, which were
primarily tested on generic datasets (Borgeaud et al. 2022; Izacard et al. 2022; Lewis et al. 2021), TaxFlow
demonstrates enhanced interpretability and accuracy for jurisdiction-specific statutory QA. Additionally,
the study situates the proposed framework within a comprehensive qualitative review of recent retrievalaugmented and legal NLP systems. It conducts an experimental evaluation using a unified benchmark
(2021–2025) across multiple performance metrics, in which TaxFlow achieved 96.5% accuracy and 95.0%
F1-score, surpassing state-of-the-art methods by a significant margin. By bridging methodological innova­
tion with comprehensive benchmarking (Ajay Mukund and Easwarakumar 2025; Ariai, Mackenzie, and
Demartini 2025; Hou et al. 2025; Quevedo et al. 2022; Richmond 2024), this work contributes to both the
practical design of domain-specific legal assistants and the scholarly understanding of retrieval-augmented
frameworks in law.
Unlike prior legal question-answering systems that are evaluated on heterogeneous datasets or Westerncentric benchmarks, this work focuses exclusively on Indian tax law and adopts a unified evaluation
protocol. The proposed framework emphasizes jurisdiction-specific corpus curation, hybrid dense–sparse
retrieval, and temporal awareness to ensure statutory validity. These design choices directly address
limitations identified in earlier retrieval-augmented legal systems, particularly with respect to reproduci­
bility, citation accuracy, and the evolution of legislation.

Literature Survey
The development of retrieval-augmented generation (RAG) marked a turning point in knowledge-intensive
NLP by integrating retrieval mechanisms into generative transformers, thereby strengthening factual
grounding (Lewis et al. 2021). Building on this, ATLAS (Izacard et al. 2022) advanced few-shot learning,
while RETRO (Borgeaud et al. 2022) demonstrated scalable retrieval for large language models. Recent
efforts, such as Self-RAG (Shi et al. 2023) and IRCoT (Trivedi et al. 2023), have further improved robustness
in multi-hop reasoning tasks. Benchmarking initiatives, including MTEB (Muennighoff et al. 2023) and
BGE embeddings (B. A. A. I. Research 2023), have provided standardized evaluation frameworks; however,
retrieval accuracy and latency remain bottlenecks (Tang et al. 2022). Within the legal domain, systematic
reviews (Ariai, Mackenzie, and Demartini 2025; Quevedo et al. 2022) document significant progress across
tasks such as classification, summarization, and judgment prediction. Benchmarks such as LexGLUE
(Chalkidis et al. 2021), Pile of Law (Henderson et al. 2022), and LegalBench (Holzenberger et al. 2022)
provide standardized evaluation corpora, while LAW-MT5 (Xu et al. 2023) extends coverage to multilingual
legal systems. Applied works such as CaseLaw-RAG (Kshitij, Gupta, and Singh 2024), Contract-RAG
(Zhang and Xiao 2023), and RAG-Fusion (Rackauckas 2024) demonstrate the practical potential of retrieval
pipelines for improving citation accuracy. Yet persistent limitations remain, including inconsistent evalua­
tion metrics, limited jurisdictional coverage, and recurring citation errors (Sharma, Iyer, and Srinivasan
2024).
The advent of advanced LLMs, such as LLaMA-2 (Touvron et al. 2023), LLaMA-3 (Meta 2024), and
GPT-4 (OpenAI 2023), has improved reasoning and multilingual performance, although their factual
reliability depends on retrieval integration. Efficiency techniques – such as LLM.int8 (Dettmers et al.

<!-- page 4 -->
## Page 4

APPLIED ARTIFICIAL INTELLIGENCE

e2626097-3

2022) and QLoRA (Frantar, Ashkboos, and Alistarh 2023) – have made fine-tuning feasible on constrained
hardware, while evaluation frameworks, including RARR (Shuster et al. 0000), attribution metrics (Rashkin
et al. 2023), and RAGAS (Es, Sharma, and Chen 2023), prioritize faithfulness. Nonetheless, surveys indicate
that domain-sensitive evaluation for legal QA, particularly for citation correctness and interpretability,
remains underdeveloped (Richmond 2024). Infrastructure-level advances have also played a role. Vector
search engines such as Weaviate (Formal et al. 2021) and Milvus (Z. Research 2022) support large-scale
retrieval pipelines, while hybrid sparse–dense approaches (Boytsov, Lin, and Ma 2022; Lin and Ma 2021)
have improved robustness in heterogeneous corpora. Legal applications of RAG include compliance
monitoring (Ramakrishnan, Sen, and Rao 2022), contract interpretation (Zhang and Xiao 2023), judgment
prediction (Zhong et al. 2023), and statutory QA (Sharma, Iyer, and Srinivasan 2024). Human-in-the-loop
evaluation frameworks (Aggarwal, Banerjee, and Singh 2025) have emerged to address the limitations of
automated metrics.
From this body of work, four apparent gaps emerge. First, jurisdiction-specific corpora – especially in
Indian law – remain underdeveloped (Sharma, Iyer, and Srinivasan 2024). Second, retrieval fidelity and
citation correctness remain challenges (Kshitij, Gupta, and Singh 2024; Rackauckas 2024). Third, compre­
hensive evaluations across accuracy, precision, recall, and F1-score are rare, limiting comparability across
systems. Finally, scalable hybrid retrieval pipelines that integrate dense and sparse methods with domainadapted generators remain underexplored (Richmond 2024; Zhang and Xiao 2023). This study addresses
these gaps by presenting TaxFlow, a system tailored for Indian statutory question answering, benchmarked
against various peer systems, and demonstrating superior performance across all primary evaluation
metrics.
Table 1 provides a qualitative overview of representative work in retrieval-augmented generation and
legal NLP, highlighting datasets, methodological approaches, key contributions, and remaining limitations.
This comparison is intended to contextualize the proposed work rather than to provide a quantitative
performance benchmark.
Since these studies were evaluated under heterogeneous datasets and experimental protocols, direct
quantitative comparison across them is not methodologically valid; therefore, performance benchmarking
is conducted separately under a unified evaluation setting in Section 6.

Methodology
The TaxFlow system uses advanced algorithms to interpret complex legal texts and generate accurate,
context-aware responses. The choice of methods is motivated by their demonstrated performance in natural
language processing (NLP) and information retrieval, as well as their suitability for handling the intricate
nuances of legal language. At its core lies the fine-tuned LLaMA-3 model, a transformer-based architecture
that has become the benchmark in NLP. The model’s self-attention mechanism captures long-range
dependencies and semantic relationships, which are essential for understanding the technical vocabulary
and layered structures of Indian tax law. To further strengthen generation, TaxFlow incorporates
a Retrieval-Augmented Generation (RAG) framework, which couples generative reasoning with retrieval
from external sources. During inference, the model dynamically fetches supporting evidence from a vector
database, ensuring responses remain grounded in authoritative legal texts. The FAISS library underpins this
retrieval process by implementing state-of-the-art approximate nearest neighbor (ANN) algorithms,
enabling efficient searches across large-scale legal corpora. This design ensures rapid access to relevant
statutes, case law, and notifications, even under high query volumes.
The LLaMA (Large Language Model Meta AI) architecture shown in Figure 1 is based on the transformer
framework, but introduces several optimizations to improve scalability and efficiency:
(1) Input and Embeddings
● Raw tokens from user input are first converted into dense vector embeddings.
● Rotary positional encodings (RoPE) are applied to inject sequence order information into embed­
dings, ensuring the model can capture word order dependencies.
(2) Transformer Layers (Nx stacked blocks)
● Each transformer block repeats N times to increase model depth.

<!-- page 5 -->
## Page 5

e2626097-4

V. R. KARNA ET AL.

Table 1. Summary of representative work on retrieval-augmented and legal NLP systems (2021–2025).
No.
1

13

Methodology
RAG framework
(retriever +
generator)
Izacard et al. (2022) Few-shot QA
ATLAS: retrieval +
corpora
seq2seq
Borgeaud et al.
Massive datastore RETRO: large-scale
(2022)
retrieval LM
Shi et al. (2023)
QA
Self-RAG with critique
&
summarization
sets
Trivedi et al. (2023) HotpotQA
IRCoT (retrieval +
chain-of-thought)
Muennighoff et al. MTEB benchmark Large embedding
(2023)
evaluation
BAAI (2023)
Large open
BGE embeddings
corpora
Tang et al. (2022)
QA datasets
ANCE-PRF (dense +
PRF)
Chalkidis et al.
LexGLUE tasks
Legal NLP benchmark
(2021)
Henderson et al.
Pile of Law
Legal corpus
(2022)
Holzenberger et al. LegalBench
Crowdsourced tasks
(2022)
Xu et al. (2023)
Multilingual law
LAW-MT5 transfer
learning
Kshitij et al. (2024) Case law corpus CaseLaw-RAG

14

Rackauckas (2024)

Legal QA corpora

15

Instruction
corpora
LLaMA 2

17

Longpre et al.
(2023)
Touvron et al.
(2023)
Meta AI (2024)

18

OpenAI (2023)

Proprietary

19

Dettmers et al.
General LLMs
(2022)
Frantar et al. (2023) General LLMs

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

16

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
30
31
32
33
34

Authors (Year)
Lewis et al. (2021)

Dataset/Corpus
Wikipedia, NQ

LLaMA 3 corpora

RAG-Fusion hybrid
retrieval
FLAN-tuned LLMs
Open LLMs with RLHF
Refined training/
tokenization
GPT-4 technical report
LLM.int8 quantization

Results
Improved factual QA

Limitations
Future work
Dependent on
Dynamic retrievers,
retriever quality
domain corpora

Strong few-shot QA

High complexity

Lower perplexity,
factual consistency
Better factual
grounding

Datastore
complexity
Longer inference

Higher multi-hop
accuracy
Standardized eval

Inference latency

High exam-level
accuracy
Lower memory cost

Still hallucinates

Simplify pipelines,
domain QA
Efficient retrieval,
hybrid reasoning
Lightweight critique
modules

Optimize intervals,
legal reasoning
No legal
Extend to domains,
benchmarks
multilingual
Competitive retrieval English-centric
Multilingual, domain
specialization
Higher recall/accuracy Latency overhead Lightweight PRF
strategies
Domain baselines
Western focus
Multilingual
expansion
Improved legal QA
Bias/privacy issues Controlled finetuning,
global corpora
Exposed LLM
Task variability
Refined multilingual
reasoning gaps
benchmarks
Better multilingual QA Limited coverage Expand to more
jurisdictions
Higher citation fidelity Formatting errors Cross-jurisdiction
expansion
Higher accuracy
Latency sensitivity Adaptive fusion,
knowledge graphs
Improved legal QA
Citation gaps
Combine with
retrieval
Competitive models
Context length
Longer contexts,
limits
domain adapters
Improved multilingual Limited legal eval Add retrieval, adapters

QLoRA finetuning

Precision tradeoffs
Training
complexity
Retriever limits

Near full-precision
quality
Shuster et al. (0000) QA corpora
RARR with retrieval
Reduced
hallucinations
Rashkin et al. (2023) Attribution sets
Attribution metrics
Exposed
Metric bias
misattribution
Es et al. (2023)
RAG eval corpora RAGAS metrics
Correlates with
Domain variance
human judgment
Formal et al. (2021) Enterprise data
Weaviate vector engine Scalable retrieval infra Limited academic
eval
Zilliz (2022)
Industrial corpora Milvus 2.0 DB
Billion-scale retrieval Ops complexity
Boytsov et al.
QA benchmarks
Hybrid sparse–dense
Better than singleFusion tuning
(2022)
mode
Lin & Ma (2021)
IR benchmarks
SPLADE v2
Sparse + contextual
Below dense
retrieval
methods
Ramakrishnan et al. Finance
Compliance QA RAG
Higher recall &
Domain drift
(2022)
regulations
accuracy
Zhang & Xiao
Contract corpora Contract-RAG
Improved clause
Template
(2023)
fidelity
sensitivity
Zhong et al. (2023) Judicial datasets Retrieval + precedents Higher judgment
Explainability
accuracy
lacking
Sharma et al. (2024) Indian statutes
RAG for statutory QA
Accuracy > GPT-4
Legal ambiguities

Attribution
mechanisms
Combine with 4-bit
schemes
Retrieval-aware LoRA
Citation-aware
prompting
Train with attribution
loss
Legal citation metrics
Explainability, fairness
Domain retrievers
Adaptive hybrid
retrieval
Multilingual SPLADE
Automated corpus
updates
Adaptive templates

Aggarwal et al.
(2025)
Ariai et al. (2025)

Legal QA corpora

Human-in-loop eval

Improved trust

Costly annotation

Survey (ACM)

Legal NLP survey

Generalized

Quevedo et al.
(2022)

Survey (IEEE
Access)

Legal NLP mapping
study

Broad synthesis of
tasks/models
Advances/
applications
mapped

Interpretable
reasoning
Expand to SC
judgments
Semi-automated
evaluation
Indian corpora gaps

Limited depth in
RAG

Extend to retrieval
methods

(Continued)

<!-- page 6 -->
## Page 6

APPLIED ARTIFICIAL INTELLIGENCE

e2626097-5

Table 1. (Continued).
No.

Authors (Year)

Dataset/Corpus

35

Hou et al. (2025)

Survey (Springer)

LLMs + Legal AI survey Emerging landscape

Multilingual legal QA

36

Mukund &
Easwarakumar
(2025)
Richmond (2024)

Legal texts

Dynamic RAG for
summarization

Expand beyond
summarization

Survey (Springer)

Explainable AI & Law

37

Methodology

Results

Limitations

Early-stage
evaluation
Optimized summaries Domain limits
Evidential survey

Future work

Lacks empirical QA Apply to legal RAG

● Self-Attention (Grouped Multi-Query Attention with KV Cache):
● Instead of traditional multi-head attention, LLaMA adopts a grouped multi-query attention

mechanism.
● This reduces memory usage and improves inference speed, while the KV cache accelerates

decoding by storing previously computed key-value pairs.
o Feed Forward Network (SwiGLU):
● The standard feed-forward layers are replaced with SwiGLU activation, which improves expressiveness
and training stability.
o Residual Connections & Normalization (RMS Norm):
● Residual shortcuts ensure stable gradient flow.
● LLaMA uses RMS Normalization instead of LayerNorm, providing better performance for very large
models.
3. Output Layer
● The top of the model consists of a linear projection layer followed by a softmax function to generate

probability distributions over the vocabulary.
● This allows the model to produce the following word/token in the sequence.

The orchestration of retrieval and generation is managed through LangChain, which provides
a modular workflow to integrate multiple components seamlessly, as shown in Figure 2, RAG
pipeline. For inference and fine-tuning, the system leverages the Hugging Face ecosystem, enabling
scalable deployment and alignment with domain-specific requirements. Together, these technologies
ensure that generated responses are both factually accurate and legally consistent. By combining
transformer-based language models, retrieval-augmented pipelines, and high-performance vector
search, TaxFlow delivers a scalable solution for real-time legal question answering. The architecture
shown in Figure 3 addresses not only the inherent complexity of statutory interpretation but also
enhances precision, transparency, and contextual reliability in responses, thereby providing mean­
ingful support to tax professionals, policymakers, and legal practitioners. The proposed system,
TaxFlow, introduces a hybrid retrieval-augmented generation (RAG) framework designed explicitly
for statutory question answering in the Indian legal domain, as illustrated in Figure TaxFlow.
Unlike generic RAG implementations that rely on large open-domain datasets, our approach
integrates domain-adapted retrieval, specialized legal embeddings, and a critique-driven generation
module to ensure both factual accuracy and legal faithfulness. The methodological pipeline is
structured into the following key components.
This methodology is designed to ensure that the system can accurately interpret complex legal texts and
provide context-aware responses in real time.

<!-- page 7 -->
## Page 7

e2626097-6

V. R. KARNA ET AL.

Figure 1. Transformer-based architecture of LLaMA with multi-query attention and rotary positional encoding.

Corpus Construction and Preprocessing
A dedicated corpus was curated from statutory texts, government gazettes, and case law repositories. Each
document underwent a structured preprocessing pipeline consisting of text normalization, removal of
extraneous metadata (headers, footers, and OCR noise), and token-level segmentation into overlapping
passages of approximately 1000 tokens. This ensures manageable context length while preserving crossreferences within statutes. Metadata, such as the Act name, section, and date of publication, were retained to
support precise attribution. Each document chunk retains metadata, including Act name, section number,
source identifier, publication date, and amendment validity period. This metadata enables temporal filtering
during retrieval, ensuring that only legally effective provisions are considered at query time.

<!-- page 8 -->
## Page 8

APPLIED ARTIFICIAL INTELLIGENCE

e2626097-7

Figure 2. RAG pipeline.

Figure 3. Block diagram of TaxFlow.

Algorithm 1: Ingest & Preprocess Legal Corpus
Input: Sources S (gazettes, statutes, case-law, notifications)
Output: Cleaned, segmented documents D = {(c_i, m_i)}
1: D ← ∅
2: for each s ∈ S do
3: RAW ← CrawlOrLoad(s)
4: for each d ∈ RAW do
5: t ← ExtractText(d) # PDF/HTML/DOCX; OCR if needed
6: t ← Normalize(t) # de-hyphenate, Unicode, header/footer removal
7: m ← ParseMetadata(d) # Act, Section, Date, Jurisdiction, SourceID
8: {c_i} ← Segment(t, max_tokens=τ, overlap=ρ)
9: D ← D ∪ {(c_i, m)}
10: end for
11: end for
12: return D

Hybrid Retrieval Mechanism
To overcome the limitations of single-mode retrieval, a hybrid strategy combining dense and sparse
indexing was employed.
● Dense retrieval: Documents were embedded using domain-tuned BGE embeddings, allowing seman­

tic similarity search via FAISS indexing.

<!-- page 9 -->
## Page 9

e2626097-8

V. R. KARNA ET AL.

● Sparse retrieval: A BM25/SPLADE-based inverted index complemented the dense retrieval by captur­

ing exact legal terminology, abbreviations, and statutory phrases.
● A fusion re-ranking layer based on a cross-encoder ensured that retrieved passages reflected both

semantic relevance and statutory fidelity.
This hybrid design improves recall in cases where legal wording is highly technical or contextdependent.
Retrieval results are filtered and re-ranked based on both semantic relevance and statutory validity,
ensuring alignment with the applicable legal version at the time of the query.
Algorithm 2: Build Hybrid Indices (Dense + Sparse)
Input: D = {(c_i, m_i)}, dense encoder φ(·)
Output: FAISS index F, sparse index B
1: V ← ∅
2: for each (c_i, m_i) ∈ D do
3: v_i ← L2Norm(φ(c_i))
4: V ← V ∪ {(v_i, i)} # store vector + chunk id
5: B.Add(c_i, id=i, meta=m_i) # BM25/SPLADE posting lists
6: end for
7: F ← FaissBuild(V, index_type=‘IVF-HNSW,’ params={nlist, nprobe})
8: return F, B

Generation and Legal Adapters
For answer generation, a transformer-based large language model (LLaMA-3) was integrated with legal
adapters fine-tuned on statutory QA datasets. Retrieved passages were passed into the generator with
structured prompts that explicitly requested citations to relevant Acts and sections. To mitigate hallucina­
tions, a self-critique module, inspired by the RARR and RAGAS frameworks, evaluated each draft response
against retrieved evidence. If discrepancies were detected, the generator re-invoked with refined context
until a factually consistent answer was produced.
Algorithm 3: Answer-Query (Hybrid RAG Pipeline)
Input: user query q, FAISS index F, sparse index B, generator LLM, legal adapter A
Output: answer_text, citations, attributions
1: q’ ← NormalizeQuery(q)
2: d_top ← F.Search(Embed(q’), k_d)
3: s_top ← B.Search(q,’ k_s)
4: CAND ← MergeRank(d_top, s_top, alpha, reranker=LegalCrossEncoder)
5: CONTEXT ← SelectContext(CAND, budget_tokens=BUDGET, diversify=True)
6: draft ← LLM.Generate(Prompt(q,’ CONTEXT), adapters=A)
7: critique ← Critic.Score(draft, CONTEXT) # RARR/RAGAS checks
8: if critique.hallucination > τ then
9: CONTEXT ← RefineContext(CAND, policy=‘expand/cite-conflicts’)
10: draft ← LLM.Generate(Prompt(q,’ CONTEXT), adapters=A)
11: end if
12: citations ← ExtractCitations(draft, CONTEXT) # map spans → source meta
13: attributions ← VerifyAttribution(draft, CONTEXT) # string + semantic match
14: answer_text ← Postprocess(draft)
15: return answer_text, citations, attributions

Attribution and Citation Verification
Beyond conventional QA, the system ensures transparent attribution. Extracted answers are postprocessed to identify cited sections and cross-validated against the retrieval set. A citation align­
ment mechanism ensures that quoted text in the response directly corresponds to the verified
statutory passages, thereby enhancing the reviewer’s confidence in the legal reliability of the
response.

<!-- page 10 -->
## Page 10

APPLIED ARTIFICIAL INTELLIGENCE

e2626097-9

Table 2. Performance on Indian tax law QA benchmark.
Method
Keyword-based Retrieval (BM25)
Dense-only RAG
Sparse-only Retrieval + LLM
Generic Hybrid RAG
TaxFlow (Proposed)

Accuracy (%)
81.2
86.7
85.4
89.8
96.5

Precision (%)
79.4
84.9
83.6
88.1
95.2

Recall (%)
78.6
83.2
82.1
87.5
94.7

F1-score (%)
79.0
84.0
82.8
87.8
95.0

Evaluation Strategy
Evaluation Methodology
The evaluation of TaxFlow is designed to ensure methodological rigor, reproducibility, and domain
relevance. Unlike prior studies that compare results across heterogeneous datasets, all experiments are
conducted using a single benchmark corpus and uniform evaluation settings.

Dataset
The evaluation corpus comprises Indian tax statutes, government gazettes, notifications, and selected case
law spanning 1995 to 2025. After preprocessing and segmentation, the corpus contains approximately
85,000 documents. The dataset is divided into training (70%), validation (10%), and test (20%) splits, with
no document overlap across partitions.

Task Definition
The task is statutory question answering, requiring systems to retrieve relevant legal provisions and generate
grounded responses that accurately interpret applicable sections of Indian tax law.

Baselines
TaxFlow is compared against representative baselines, including keyword-based retrieval, dense-only RAG,
sparse-only retrieval with language models, and generic hybrid RAG systems. All baselines are evaluated
under identical constraints using the same dataset and metrics.

Metrics
Performance is measured using accuracy, precision, recall, F1-score, BLEU, and ROUGE-L. These metrics
evaluate both legal correctness and linguistic quality.

Results
On the held-out test set, TaxFlow achieves 96.5% accuracy and an F1 Score of 95.0%, demonstrating
consistent and substantial improvements over representative baseline systems. BLEU and ROUGE-L scores
show notable improvements, indicating enhanced response coherence and legal phrasing. These results
demonstrate the effectiveness of hybrid retrieval combined with domain-specific adaptation for statutory
interpretation.
Table 2 summarizes TaxFlow’s performance against representative baseline systems, evaluated under
identical conditions on the Indian Tax Law QA benchmark. The results indicate that while generic hybrid
RAG approaches deliver strong performance, TaxFlow achieves substantial improvements across all
metrics. In particular, the 10–15% gain in F1-score highlights the effectiveness of combining hybrid
retrieval, domain-specific adaptation, and temporal filtering for statutory interpretation. All baseline
methods were re-implemented and evaluated by the authors on the same dataset under identical experi­
mental settings.

<!-- page 11 -->
## Page 11

e2626097-10

V. R. KARNA ET AL.

Discussion
The results in Table 2 highlight clear performance differences between representative retrieval-based
baselines and the proposed TaxFlow framework under identical experimental conditions. Keyword-based
retrieval, while effective for exact-term matching, demonstrates limited contextual understanding, resulting
in lower overall accuracy. Dense-only and sparse-only retrieval approaches improve semantic coverage but
struggle to balance recall and precision when dealing with highly structured statutory language.
Generic hybrid RAG methods offer a stronger baseline by combining lexical and semantic retrieval;
however, their performance remains constrained by the absence of legal-domain adaptation and temporal
awareness. In contrast, TaxFlow consistently outperforms all baselines across accuracy, precision, recall, and
F1-score. This improvement can be attributed to three key design choices: (i) hybrid dense–sparse retrieval
optimized for legal text, (ii) domain-specific adaptation of the language model for statutory reasoning, and
(iii) temporal filtering that ensures retrieval of legally effective provisions.
These findings indicate that improvements in statutory question answering are not driven solely by larger
language models but by careful integration of retrieval strategies and domain knowledge. The results also
demonstrate that fair comparison under a unified benchmark is essential for drawing reliable conclusions
about system performance in legal AI.

Expert Validation
In addition to automatic evaluation, qualitative feedback was obtained from domain experts with experi­
ence in Indian tax practice. Experts reviewed a subset of system responses to assess legal correctness, citation
relevance, and practical usability. The feedback confirmed that the generated responses were consistent with
statutory interpretation practices and supported the reliability of the proposed approach.

Conclusion
This paper introduced TaxFlow, a retrieval-augmented legal assistant tailored for statutory interpretation in
Indian tax law. By integrating hybrid dense–sparse retrieval, legal-domain adaptation, and temporal validity
filtering, the proposed system addresses key challenges, including citation accuracy, factual grounding, and
legislative evolution. Evaluation on a unified benchmark demonstrates that TaxFlow consistently outper­
forms strong baseline systems in both legal accuracy and linguistic quality. The results highlight the
importance of jurisdiction-specific design and controlled evaluation for deploying large language models
in high-stakes legal domains. Future work will focus on expanding judicial coverage, supporting multi­
lingual Indian languages, and incorporating explainable AI techniques to enhance transparency and
practitioner trust further.

Future Work
Several directions can further extend the scope of this research. Expanding the corpus to include judgments
from the Supreme Court and High Courts would strengthen performance in precedent-driven cases.
Developing multilingual support for Indian regional languages can improve inclusivity and reduce jurisdic­
tional bias. Incorporating explainable AI (XAI) modules would help make the reasoning process transpar­
ent, thereby improving practitioner trust. Finally, adopting low-latency and resource-efficient techniques
such as quantization and model distillation will be essential for real-time professional deployment.
Together, these avenues provide a roadmap for advancing retrieval-augmented generation as a practical
tool in high-stakes legal environments.

Practical Implications
The outcomes of this study are relevant not only to academia but also to practitioners and policymakers. For
tax professionals and accountants, TaxFlow can serve as a rapid assistant for interpreting statutory
provisions, reducing the burden of manually scanning lengthy gazettes and notifications. For lawyers and

<!-- page 12 -->
## Page 12

APPLIED ARTIFICIAL INTELLIGENCE

e2626097-11

law firms, the framework provides a reliable mechanism for validating compliance and improving the
accuracy of legal drafting when statutory and precedent interact. For regulators and policymakers, TaxFlow
provides a scalable platform for assessing the clarity, consistency, and potential ambiguity of tax law, thereby
supporting more transparent legislative processes. Researchers in AI and law can also adopt the proposed
architecture as a template for building domain-specific retrieval-augmented systems in other high-impact
areas such as financial compliance and healthcare regulations. By combining corpus curation, hybrid
retrieval, and adaptive generation, TaxFlow delivers a modular pipeline that can be adapted to new
jurisdictions and emerging legal frameworks. Overall, this study lays the groundwork for bridging the
gap between static legal repositories and the need for dynamic, context-aware, practitioner-focused deci­
sion-support systems.

Author contributions
CRediT: Viswavardhan Reddy Karna: Conceptualization, Methodology, Project administration, Supervision, Writing
– original draft; Rajesh R M: Conceptualization, Investigation, Methodology, Validation, Writing – original draft; B
Sathish Babu: Formal analysis, Investigation, Project administration, Resources, Supervision, Writing – review &
editing; Neethu S: Conceptualization, Investigation, Methodology, Software, Validation, Writing – original draft;
Manasa M: Data curation, Resources, Software, Visualization, Writing – review & editing; Harshitha V: Data curation,
Formal analysis, Resources, Software, Visualization, Writing – review & editing.

Disclosure Statement
No potential conflict of interest was reported by the author(s).

ORCID
Viswavardhan Reddy Karna
http://orcid.org/0000-0002-3292-3331
B Sathish Babu
http://orcid.org/0000-0003-1407-5698
http://orcid.org/0000-0002-8440-5229
Neethu S
Harshitha V
http://orcid.org/0009-0008-3180-5609

Data Availability Statement
The data supporting the findings of this study are derived from publicly accessible legal materials, including Indian
statutory texts, government gazettes, notifications, and case-law repositories, as given below in a and b. Certain source
materials were consulted from standard academic and professional reference texts for interpretation and contextual
understanding. Due to copyright, licensing, and redistribution restrictions, the original legal texts and textbook
materials cannot be redistributed in full. To support transparency and reproducibility, all derived data generated as
part of this study – including processed text segments, question – answer pairs, ground-truth annotations, evaluation
splits, configuration files, and metric outputs – have been made publicly available. These materials are sufficient to
replicate all reported experiments and results. No human participants, personal data, or sensitive information were
involved in this study.
(a) The Income-tax Act, 1961. Government of India.https://www.incometaxindia.gov.in.
(b) ICAI. Direct Tax Laws and International Taxation. Institute of Chartered Accountants of India. https://www.icai.
org/.

References
Aggarwal, P., S. Banerjee, and R. Singh. 2025. “Evaluation of Retrieval-Augmented Generation in Legal QA: Human vs.
Automated Judgments.” arXiv preprint arXiv:2501.04567.
Ajay Mukund, S., and K. S. Easwarakumar. 2025. “Optimizing Legal Text Summarization Through Dynamic
Retrieval-Augmented Generation and Domain-Specific Adaptation.” Symmetry 17 (5): 1–18. https://doi.org/10.
3390/sym17050633.
Ariai, F., J. Mackenzie, and G. Demartini. 2025. “Natural Language Processing for the Legal Domain: A Survey of Tasks,
Datasets, Models and Challenges.” ACM Computing Surveys 57 (5): 1–42.

<!-- page 13 -->
## Page 13

e2626097-12

V. R. KARNA ET AL.

Borgeaud, S., A. Mensch, J. Hoffmann, T. Cai, E. Rutherford, J. Millican, G. Van Den Driessche, et al. 2022. “Improving
Language Models by Retrieving from Trillions of Tokens.” Proceedings of the 39th International Conference on
Machine Learning (ICML), Proceedings of Machine Learning Research 34:22091–22104. https://doi.org/10.48550/
arXiv.2112.04426.
Boytsov, L., T. Lin, and J. Ma. 2022. “Hybrid Sparse–Dense Retrieval for Large-Scale Question Answering.” arXiv
preprint arXiv:2205.08918.
Chalkidis, I., M. Fergadiotis, P. Malakasiotis, N. Aletras, and D. Kloetzer. 2021. “LexGLUE: A Benchmark Dataset for
Legal Language Understanding in English.” arXiv preprint arXiv:2110.00976.
Dettmers, T., M. Lewis, L. Zettlemoyer, and M. Riedel. 2022. “LLM.Int8(): 8-Bit Matrix Multiplication for Transformers
at Scale.” arXiv preprint arXiv:2208.07339.
Es, Y., R. Sharma, and M. Chen. 2023. “RAGAS: Framework for Retrieval-Augmented Generation Evaluation.” arXiv
preprint arXiv:2312.02912.
Formal, B., M. Hentschel, S. Goyal, and E. Smirnova. 2021. “Weaviate: An Open-Source Vector Search Engine.”
Weaviate.io White Paper.
Frantar, J., A. Ashkboos, and D. Alistarh. 2023. “QLoRA: Efficient Finetuning of Quantized Large Language Models.”
arXiv preprint arXiv:2305.14314.
Henderson, P., J. Krass, K. Zheng, D. A. Sorensen, and D. Ho. 2022. “Pile of Law: Learning Responsible Data Filtering
from the Law and Legal Corpora.” arXiv preprint arXiv:2207.00220.
Holzenberger, N., D. G. McDuff, D. Card, and A. Nenkova. 2022. “LegalBench: A Collaborative Benchmark for Legal
Reasoning.” arXiv preprint arXiv:2212.01361.
Hou, Z., Z. Ye, N. Zeng, T. Hao, and K. Zeng. 2025. “Large Language Models Meet Legal Artificial Intelligence: A
Survey.” arXiv preprint arXiv:2509.09969. https://doi.org/10.48550/arXiv.2509.09969.
Izacard, G., E. Grave, L. Hosseini, F. Petroni, L. Scholten, M. Riedel, and F. Guzmán. 2022. “ATLAS: Few-Shot Learning
with Retrieval Augmented Language Models.” Proc—International Conference on Machine Learning (ICML),
9525–9555.
Kshitij, A., R. Gupta, and M. Singh. 2024. “Caselaw-RAG: Retrieval-Augmented Generation for Citation Fidelity in
Legal QA.” Proceedings of the 38th AAAI Conference on Artificial Intelligence, Vancouver, British Columbia,
Canada, 14567–14575.
Lewis, P., E. Perez, A. Piktus, F. Petroni, V. Karpukhin, N. Goyal, H. Küttler, et al. 2021. “Retrieval-Augmented
Generation for Knowledge-Intensive NLP Tasks.” Advances in Neural Information Processing Systems (NeurIPS)
33:9459–9474. https://doi.org/10.48550/arXiv.2005.11401.
Lin, J., and X. Ma. 2021. “SPLADE V2: Sparse Lexical and Expansion Retrieval.” Information Retrieval Journal 24 (6):
573–597.
Longpre, S., L. Hou, D. Zellers, J. Wu, and R. Fergus. 2023. “The FLAN Collection: Designing Data and Methods for
Effective Instruction Tuning.” arXiv preprint arXiv:2301.13688.
Meta, A. I. 2024. “LLaMA 3 Technical Report.” Meta Research.
Muennighoff, N., T. Reimers, C. He, R. Gurevych, and I. Beltagy. 2023. “MTEB: Massive Text Embedding Benchmark.”
arXiv preprint arXiv:2306.04617.
OpenAI. 2023. “GPT-4 Technical Report.” arXiv preprint arXiv:2303.08774.
Quevedo, E., T. Cerny, A. Rodriguez, P. Rivas, J. Yero, K. Sooksatra, A. Zhakubayev, and D. Taibi. 2022. “Legal Natural
Language Processing from 2015–2022: A Comprehensive Systematic Mapping Study of Advances and Applications.”
IEEE Access 12:145286–145317. https://doi.org/10.1109/ACCESS.2023.3333946.
Rackauckas, Z. 2024. “Rag-Fusion: A New Take on Retrieval Augmented Generation.” International Journal on Natural
Language Computing 13:37–47. https://doi.org/10.5121/ijnlc.2024.13103.
Ramakrishnan, A., R. Sen, and P. Rao. 2022. “Retrieval-Augmented Generation for Compliance QA.” In Proceedings of
the Workshop on LegalAI, 88–95.
Rashkin, H., E. Holtzman, A. Celikyilmaz, and Y. Choi. 2023. “Measuring Attribution in Language Models.” arXiv
preprint arXiv:2305.14324.
Research, B. A. A. I. 2023. “BGE Embeddings.” GitHub Repository. https://github.com/FlagOpen/FlagEmbedding.
Research, Z. 2022. “Milvus 2.0: Open-Source Vector Database for Billion-Scale Retrieval.”
Richmond, K. M. G. 2024. “Explainable AI and Law: An Evidential Survey.” Artificial Intelligence and Law 32 (1):
45–72.
Sharma, R., P. Iyer, and V. Srinivasan. 2024. “Domain-Specific Retrieval-Augmented Generation for Indian Statutory
Question Answering.” In Proceedings of the International Conference on Computational Linguistics (COLING 2024),
2215–2227. Turin, Italy.
Shi, W., S. Min, M. Lewis, and L. Zettlemoyer. 2023. “Self-RAG: Learning to Retrieve, Generate, and Critique for
Improved Language Modeling.” arXiv preprint arXiv:2310.11511.
Shuster, K., M. Roller, S. Riedel, and J. Weston. “RARR: Assessing and Improving Faithfulness of Generation with
Retrieval-Augmented Models.” arXiv preprint arXiv:2101.11794, 2021.
Tang, Y., X. Chen, L. Yang, and J. Ma. 2022. “ANCE-PRF: Document Expansion and Query Reformulation for Dense
Retrieval.” In Proc. Empirical Methods in Natural Language Processing (EMNLP), 1245–1257. Abu Dhabi, United
Arab Emirates.

<!-- page 14 -->
## Page 14

APPLIED ARTIFICIAL INTELLIGENCE

e2626097-13

Touvron, H., L. Martin, K. Stone, P. Albert, and T. Lavril. 2023. “LLaMA 2: Open Foundation and Fine-Tuned Chat
Models.” arXiv preprint arXiv:2307.09288.
Trivedi, H., S. Rajpurohit, J. R. Balachandran, A. Kalyan, and D. Roth. 2023. “Interleaving Retrieval with Chain-ofThought Reasoning for Robust Multi-Hop Question Answering.” arXiv preprint arXiv:2305.11496.
Xu, Z., J. Liu, H. Guo, and W. Li. 2023. “LAW-MT5: Multilingual Legal Language Understanding via Transfer
Learning.” In Findings of the Association for Computational Linguistics: ACL 2023, 505–520.
Zhang, Y., and X. Xiao. 2023. “Contract-RAG: Retrieval-Augmented Generation for Contract Interpretation.” In Proc.
Empirical Methods in Natural Language Processing (EMNLP 2023), 10234–10245. Singapore.
Zhong, H., J. Guo, Z. Xiao, and J. Tang. 2023. “Predicting Legal Judgments With Retrieval-Augmented Transformers.”
In Proc. International Joint Conference on Artificial Intelligence (IJCAI 2023), 4250–4257. Macao, SAR, China.


# ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

---
source_pdf: "14_ViLegalNLI.pdf"
pages: 33
language: "English / source text"
conversion: "Automated text extraction from PDF; figures remain as captions or extracted text where available."
---

<!-- page 1 -->
## Page 1

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for
Vietnamese Legal Texts

Nhung Thi-Hong Duong1,2, Mai Ngoc Ho1,2, Tin Van
Huynh1,2* and Kiet Van Nguyen1,2

1University of Information Technology, Ho Chi Minh City, Vietnam.
2Vietnam National University, Ho Chi Minh City, Vietnam.

*Corresponding author(s). E-mail(s): tinhv@uit.edu.vn;
Contributing authors: 22521056@gm.uit.edu.vn;

22520839@gm.uit.edu.vn; kietnv@uit.edu.vn;

## Abstract

arXiv:2605.00116v1  [cs.CL]  30 Apr 2026

In this article, we introduce ViLegalNLI, the first large-scale Vietnamese
Natural Language Inference (NLI) dataset specifically constructed for
the legal domain. The dataset consists of 42,012 premise–hypothesis pairs
derived from official statutory documents and annotated with binary
inference labels (Entailment and Non-entailment). It covers multiple legal
domains and reflects realistic legal reasoning scenarios characterized by
structured logic, conditional clauses, and domain-specific terminology.
To construct ViLegalNLI, we propose a semi-automatic data generation
framework that integrates large language models for controlled hypothesis
generation and systematic quality validation procedures. The framework
incorporates artifact mitigation strategies and cross-model validation to
improve annotation reliability and ensure legal consistency. The resulting dataset captures diverse reasoning patterns, including paraphrasing,
logical implication, and legally invalid inferences, thereby providing a
comprehensive benchmark for Vietnamese legal inference tasks. We conduct extensive experiments on the ViLegalNLI using multilingual models,
Vietnamese-specific pretrained language models, and instruction-tuned
large language models. The results show that few-shot LLM configurations consistently achieve superior performance, while performance is
significantly influenced by hypothesis length, lexical overlap, and reasoning complexity. Cross-domain evaluations further reveal the challenges
of generalizing legal inference across distinct legal fields. Overall, ViLegalNLI establishes a foundational benchmark for Vietnamese legal NLI

1

<!-- page 2 -->
## Page 2

Springer Nature 2021 LATEX template

2
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

and supports future research in legal reasoning, statutory text understanding, and the development of reliable AI systems for legal analysis and
decision support. The dataset is publicly available for research purposes. ∗

Keywords: Natural Language Inference, Vietnamese Legal Text, Legal
Reasoning, Benchmark Dataset, Large Language Models

## 1 Introduction

Natural Language Inference (NLI), also known as Recognizing Textual Entailment (RTE) [1], is a fundamental task in Natural Language Processing that
aims to determine whether a hypothesis can be logically inferred from a given
premise [2]. As a widely used benchmark for evaluating natural language understanding, NLI is commonly used to assess whether models can capture semantic
meaning and infer logical relationships between sentences.
In the legal domain, NLI is particularly important because legal reasoning often requires determining whether a claim or argument can be derived
from statutory provisions or contractual clauses. Legal texts typically exhibit
hierarchical structures (e.g., articles, clauses, and points), conditional logic,
cross-references, and specialized terminology. Consequently, applying NLI to
legal texts requires precise semantic interpretation and structured reasoning
that goes beyond simple lexical matching.
Recent advances in NLI have demonstrated its potential for supporting legal
language understanding and downstream legal AI applications. In particular,
NLI has been applied to tasks such as statutory interpretation, contract analysis,
and automated compliance verification, where systems must determine whether
a legal statement is supported by relevant legal provisions. Datasets such as
ContractNLI [3] and LawngNLI [4] have shown that NLI can effectively model
reasoning over complex legal texts, enabling systems to identify supporting or
contradicting clauses within legal documents.
Despite these advances, research in legal NLI remains largely concentrated
on English resources. In Vietnam, the lack of standardized benchmark datasets
further limits progress in developing and evaluating legal reasoning models.
Although statutory documents are publicly available, they have not been
systematically curated and annotated for inference tasks. As a result, the
absence of high-quality datasets makes it difficult to rigorously assess the
ability of models to perform legal reasoning in Vietnamese.
To address this gap, we introduce ViLegalNLI, the first large-scale Vietnamese dataset for legal natural language inference. The dataset comprises
42,012 premise–hypothesis pairs derived from officially promulgated statutory
documents, each annotated with a binary label: Entailment or Non-entailment.
This formulation reflects the practical objective of verifying whether legal
claims are supported by statutory provisions.

∗Dataset link will be updated upon paper acceptance.

<!-- page 3 -->
## Page 3

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
3

ViLegalNLI is constructed through a semi-automatic framework that leverages large language models for controlled hypothesis generation and multi-stage
validation. The pipeline integrates cross-model label verification and artifact
mitigation to improve annotation reliability while maintaining scalability and
reducing annotation costs.
We benchmark multilingual pretrained models, Vietnamese-specific transformer models such as PhoBERT [5], viBERT [6], and CafeBERT [7], as well
as instruction-tuned large language models including the Gemma and Qwen
families. Through comprehensive experiments, we analyze model performance
across inference labels, legal domains, sentence lengths, lexical overlap, and
cross-domain settings to better understand the challenges of Vietnamese legal
reasoning.
The main contributions of this paper are threefold:

• ViLegalNLI
Dataset:
We
introduce
ViLegalNLI,
the
first
largescale Vietnamese legal NLI benchmark comprising 42,012 annotated
premise–hypothesis pairs derived from official statutory documents.
• Scalable Construction Framework: We propose a semi-automatic data
generation and validation pipeline that integrates LLM-based hypothesis generation with consensus-driven quality control to ensure annotation reliability
and scalability.
• Comprehensive Evaluation: We conduct extensive benchmarking of
multilingual, Vietnamese-specific, and instruction-tuned models, along with
detailed analyses across inference labels, legal domains, and linguistic factors
to assess Vietnamese legal reasoning performance.

The remainder of this paper is organized as follows. Section 2 reviews
## related work, and Section 3 defines the task. Section 4 describes the dataset and
the construction framework, while Section 5 presents the experimental setup.
Section 6 reports the results, followed by Section 7, which discusses the findings.
Finally, Section 8 concludes the paper and outlines future research directions.

## 2 Related Works

2.1 Related Datasets

Benchmark datasets have played a pivotal role in the development of Natural Language Inference (NLI), supporting model training, evaluation, and
systematic comparison. Early NLI research predominantly focused on English,
leading to the creation of several large-scale datasets that established standard evaluation frameworks for the task. Foundational datasets such as SICK
[8], SNLI [9], and MultiNLI [10] significantly shaped the development of NLI
research. Domain-specific datasets, including MedNLI [11], SciTail [12], and
ContractNLI [3], further demonstrated the applicability of NLI to specialized
domains such as healthcare, science, and law. Moreover, ANLI [13], constructed
using an adversarial data collection paradigm, exposed critical weaknesses in
contemporary NLI models and underscored the challenges of robust reasoning.

<!-- page 4 -->
## Page 4

Springer Nature 2021 LATEX template

4
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

To extend NLI research beyond English and evaluate cross-lingual generalization, numerous multilingual and language-specific datasets have been
proposed. Prominent examples include XNLI [14], VLSP2021-NLI [15], VietX-
NLI [16], OCNLI [17], IndoNLI [18], KorNLI [19], and FarsTail [20], as well as
datasets developed for mixed-language settings such as Hinglish [21]. These
datasets capture diverse linguistic and cultural characteristics across regions,
thereby supporting the development of multilingual and cross-domain inference models. Table 1 provides a comparative overview of representative NLI
datasets in terms of language, text genre, year, and dataset size.
In parallel with global research trends, several Vietnamese NLI datasets have
been released in recent years, including ViNLI [22], ViANLI [23], ViHealthNLI
[24], and VnNewsNLI [25]. These datasets span domains such as general text,
news, and healthcare, thereby providing a valuable foundation for training
and evaluating NLI models in Vietnamese. However, the legal domain remains
largely underexplored. Legal language is characterized by formal style, complex
syntactic structures, and strict logical reasoning requirements. To date, no
Vietnamese NLI dataset has been constructed directly from official legal documents. Existing legal NLI resources, such as ContractNLI [3] and LawngNLI
[4], are limited to English and do not adequately reflect the linguistic and
structural characteristics of the Vietnamese legal system.
This gap highlights the need for a dedicated Vietnamese legal NLI dataset
to advance research in legal language understanding. Such a dataset would
also support the development of practical AI systems for legal analysis and
decision support.

2.2 Related Natural Language Inference Model

The progress of Natural Language Inference (NLI) has been closely driven by the
evolution of Transformer-based models. In contrast to traditional approaches
based on handcrafted features or rule-based reasoning, modern architectures
learn semantic and inferential relations between premise–hypothesis pairs
through large-scale pretraining and task-specific fine-tuning. This paradigm
enables models to capture complex semantic phenomena, including implicit reasoning, logical contradictions, and contextual dependencies. Existing research
on NLI models can be broadly categorized into four directions: multilingual
models, enhanced Transformer architectures, Vietnamese monolingual models,
and large language models (LLMs).
In the multilingual setting, mBERT [27] was among the earliest models to
facilitate cross-lingual inference through joint pretraining on over 100 languages.
However, its effectiveness is limited for languages with distinct syntactic and
lexical properties, such as Vietnamese. XLM-R [28] addressed these limitations
by leveraging substantially larger multilingual corpora derived from Common-
Crawl. This leads to improved cross-lingual generalization and its widespread
adoption as a backbone model for multilingual NLI tasks. Building on this
foundation, InfoXLM [29] further improves cross-lingual transfer by integrating
masked language modeling with contrastive learning objectives, enabling more

<!-- page 5 -->
## Page 5

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
5

Table 1: Related Natural Language Inference Datasets.

Dataset
Language
Text Genre
Year
Quantity
English Datasets
## Sick [8]
English
Image & video captions
2014
~10K
## Snli [9]
English
Multi-genre
2018
~433K
MedNLI [11]
English
Medical
2019
~14K
SciTail [12]
English
Education
2018
~27K
## Anli [13]
English
Multi-genre
2020
~169K
ContractNLI [3]
English
Legal
2021
607
LawngNLI [4]
English
Legal
2022
140K
Multilingual and Other Language Datasets
ArbTEDS [26]
Arabic
Newswire
2013
600
## Ocnli [17]
Chinese
Multi-genre
2020
~56K
IndoNLI [18]
Indonesian
Multi-genre
2021
~18K
KorNLI [19]
Korean
Multi-genre
2020
~950K
FarsTail [20]
Persian
Education
2021
~10K
Hinglish [21]
Multi-language
Movie scripts
2020
2.240
## Xnli [14]
Multi-language
Multi-genre
2018
~129K
## Vlsp2021-Nli [15]
Multi-language
Newswire
2022
~20K
VietX-NLI [16]
Multi-language
Newswire
2025
~20K
Vietnamese Datasets
ViNLI [22]
Vietnamese
Newswire
2022
~30K
ViANLI [23]
Vietnamese
Newswire
2025
~10K
ViHealthNLI [24]
Vietnamese
Medical
2024
~19K
VnNewsNLI [25]
Vietnamese
Newswire
2022
~32K
ViLegalNLI (Ours)
Vietnamse
Legal
2026
~42K

effective alignment across languages and demonstrating strong performance in
cross-lingual and zero-shot scenarios, particularly for low-resource languages.
In addition to multilingual pretraining, architectural improvements to
Transformers have also contributed to NLI performance gains. DeBERTa [30],
for instance, introduces a disentangled attention mechanism that separately
models content and positional information, enhancing the representation of
complex logical relations.
In addition, Vietnamese monolingual models such as PhoBERT [5], viB-
ERT [6], and domain-adapted variants including CafeBERT [7] aim to better
capture language-specific characteristics. These models often yield improved
performance when the pretraining data closely aligns with the target domain.
More recently, large language models (LLMs) have introduced new
paradigms for NLI through both fine-tuning and prompting-based inference.
Despite their strong general reasoning capabilities, existing evaluations of LLMs
predominantly focus on general-domain benchmarks. This raises important
questions regarding their effectiveness in low-resource settings and specialized
domains such as Vietnamese legal texts, underscoring the need for systematic
investigation.

## 3 Task Definition

In the legal domain, Natural Language Inference (NLI) aims to determines the
relationship between a legal statement and a statutory provision. The goal is to

<!-- page 6 -->
## Page 6

Springer Nature 2021 LATEX template

6
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

determine whether the statement is supported by the legal text. This capability
is essential for statutory interpretation, legal claim validation, contradiction
detection, and automated legal decision support.
In this study, we formulate Vietnamese legal NLI as a binary classification
task over sentence pairs. Each pair consists of a premise and a hypothesis. The
model predicts whether the hypothesis can be inferred from the premise within
a legal context.
Formally, the task is defined as follows:
Input: A sentence pair (p, h) where:

• Premise (p): A sentence extracted from officially promulgated Vietnamese
statutory documents (e.g., articles, clauses, or points currently in effect).
The premise serves as the legal basis for inference.
• Hypothesis (h): A constructed statement designed to evaluate the model’s
reasoning capability. The hypothesis may paraphrase, generalize, specialize,
or contradict information stated in the premise.

Output: A binary inference label y ∈{0, 1} defined as:

• Entailment (1): The hypothesis can be logically inferred from the premise or
is semantically equivalent in the legal context.
• Non-entailment (0): The hypothesis cannot be inferred from the premise,
including cases of contradiction, semantic inconsistency, or insufficient legal
support.

Figure 1 illustrates the overall task formulation of the proposed framework,
where the premise–hypothesis pair is fed into a language model to predict
the corresponding inference label. To further clarify the annotation scheme,
Table 2 presents representative examples from the legal domain.

Fig. 1: Overview of the Vietnamese legal NLI task. A premise–hypothesis
pair is fed into a language model, which predicts a binary inference label
(Entailment or Non-entailment).

## 4 Dataset

4.1 Dataset Creation

In this section, we describe the dataset construction pipeline shown in Figure 2.
The process consists of seven steps:

<!-- page 7 -->
## Page 7

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
7

Table 2: Illustrative examples of legal NLI

Entailment

Citation
Premise
Hypothesis
Label
Point
a,
Clause
2,
Article
40,
Chapter III,
Law
No.
59/2024/QH15
(Juvenile Justice)

Người từ16 đến
dưới 18 tuổi phạm
tội
nghiêm
trọng
do vô ý có thểbị
áp dụng hình thức
khiển trách. (A person aged from 16
to under 18 who
commits a serious
crime due to negligence may be subject
to a reprimand.)

Khiển
trách
có
thể
được áp dụng đối với
người từđủ16 tuổi
đến dưới 18 tuổi phạm
tội nghiêm trọng do
vô ý hoặc phạm tội ít
nghiêm trọng theo quy
định của Bộluật Hình
sự. (Reprimand shall
apply to the following
cases: Individuals from
16 to under 18 of age
who involuntarily commit very serious crime,
or commit a less serious crime as defined by
the Criminal Code)

Nonentailment

Point
g,
Clause
2,
Article
66,
Chapter VI,
Law
No.
54/2024/QH15
(Geology and
Minerals)

Công
dân
được
phép tựdo phát
biểu và cung cấp
thông tin không bị
hạn chếvềtổchức
công
đoàn.
(Citizens are allowed to
freely express opinions
and
provide
information without
restriction
regarding
trade
union
organizations.)

Các hành vi bịnghiêm
cấm bao gồm: Thông
tin không đúng sựthật,
kích động, xuyên tạc,
phỉbáng vềtổchức
và
hoạt
động
công
đoàn. (Mineral production license shall be
terminated if: Land or
sea waters for mineral
production of license
holder is revoked in
accordance with land
laws and other relevant laws where investment project violates
land laws or other relevant laws;)

4.1.1 Data Collection

To construct a reliable legal corpus for generating premise–hypothesis pairs, we
surveyed official legal data sources in Vietnam and selected the Luật Việt Nam

<!-- page 8 -->
## Page 8

Springer Nature 2021 LATEX template

8
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

Fig. 2: Dataset creation process. This process consists of seven steps: (1)
Data Collection, (2) Data Preprocessing, (3) Premise Selection, (4) Prompt
Optimization and Labeling, (5) Hypothesis Generation, (6) Data Validation,
and (7) Data Difficulty Evaluation before forming the final ViLegalNLI dataset.

portal1 as the primary data source due to its comprehensive coverage, structured
organization, regular updates, and high credibility. These characteristics make
it well-suited for legal NLP research.
Data were automatically collected using Selenium in Python to retrieve
dynamically generated web content from the portal. A dedicated web crawler
was implemented to collect document links and extract full textual content,
which was stored in plain-text (.txt) format for subsequent processing. The
resulting corpus comprised 514 Vietnamese statutory documents (excluding
amendment and supplementary texts) issued up to February 2025.

4.1.2 Data Preprocessing

To ensure legal validity and up-to-date relevance, we manually excluded documents that were no longer in effect. The resulting corpus comprised 168
active statutory documents, representing the Vietnamese legal framework as
of February 2025.
All documents were subsequently preprocessed to remove noise and standardize formatting. Non-semantic artifacts and decorative separators (e.g., “—–”,
“_____”, “*****”, “=====”), redundant whitespace, and administrative
signatures or confirmation statements were eliminated.
This preprocessing step enhances structural consistency and minimized noninformative artifacts, thereby facilitating more reliable downstream analysis
and information extraction.

1https://luatvietnam.vn/

<!-- page 9 -->
## Page 9

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
9

4.1.3 Premise Extraction

The premises in ViLegalNLI are automatically extracted from articles, clauses,
and sub-clauses of the preprocessed legal documents. As a sentence-level NLI
dataset, each premise represents a semantically complete and contextually
grounded legal statement derived from statutory provisions.
When clauses constitute the smallest structural units, premises are derived
directly from clause-level content. To preserve legal context, article-level information is incorporated when necessary, particularly for provisions describing
prohibited acts, sanctions, or semantically interdependent enumerations. For
clauses comprising multiple points, premise construction incorporates pointlevel content. Clause-level context is added when necessary to ensure semantic
completeness and contextual coherence.
The extraction procedure is implemented automatically using rule-based
structural patterns (Table 3). Metadata, including the positions of articles,
clauses, and points, as well as document-level attributes (Table 4), is simultaneously recorded for traceability. This process yields 20,860 legal premise
instances. Figure 3 presents an illustrative example of the extraction workflow.

Table 3: Rule-based keyword indicators for legal premise extraction

Within the article

No.
Keyword Indicators (Vietnamese – English)
Position within the Provision
1
“sau đây” (as follows) / “sau đây:” (as follows:)
End of the article
2
“như sau” (as follows) / “như sau:” (as follows:)
End of the article
3
“bao gồm” (including) / “bao gồm:” (including:)
End of the article
4
“nghiêm cấm” (strictly prohibited), “cấm” (prohibited), “vi
phạm” (violation), “bịxửphạt” (subject to penalty), “không
được” (not allowed to)

5
“Thứtự” (order), “Trình tự” (procedure)
Within the article

Table 4: Data attributes of the ViLegalNLI dataset

No.
Attribute
Description
1
Law ID
Official identifier of the legal document
2
Law Name
Title of the legal document
3
Law Date
Date of promulgation
4
Field of Law
Legal sub-domain of the document
5
Chapter
Chapter number
6
Section
Section number
7
Article
Article number corresponding to the premise
8
Clause
Clause number corresponding to the premise
9
Point
Point number corresponding to the premise
10
Premise
Premise text
11
Hypothesis
Hypothesis text
12
Label
Binary inference label indicating the relationship
between the premise and hypothesis

<!-- page 10 -->
## Page 10

Springer Nature 2021 LATEX template

10
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

Fig. 3: Example of the premise extraction procedure from Vietnamese statutory
texts

4.1.4 Prompt Optimization

The ViLegalNLI dataset is constructed using a semi-automatic framework
supported by large language models (LLMs). Gemini-2.5 Flash is employed
as the primary model for hypothesis generation, while GPT-4o, DeepSeek-R1,
and LLaMA-4 Scout are used for cross-model labeling. These models have
demonstrated effectiveness in Vietnamese language understanding and are
capable of handling complex legal reasoning tasks.
Prompt design is critical for ensuring hypothesis quality and label consistency. An initial instruction-based prompt is used to guide Gemini in generating
hypotheses under two inference relations: Entailment and Non-entailment.
Independent prompts are designed for the labeling models to maintain evaluation objectivity. Each prompt version was tested on 50 samples per round and
iteratively refined based on linguistic clarity and inter-model agreement.
We adopted Fleiss’ Kappa (κ) to measure inter-model agreement, as it is
suitable for multiple annotators. Fleiss’ Kappa evaluates observed agreement
(  ̄P) while correcting for chance agreement (  ̄Pe):

κ =
̄P − ̄Pe
1 − ̄Pe
(1)

Following standard interpretation guidelines, prompts configurations achieving κ ≥0.85 were selected for large-scale data generation, corresponding to
near-perfect agreement.
Table 5 summarizes the agreement results across six refinement rounds,
while Figure 4 presents a visual representation of this progression. The steady
increase in Fleiss’ Kappa indicates a positive relationship between prompt
refinement and label reliability. The final prompt supports more complex multiclause reasoning while maintaining high inter-model consistency. This iterative
prompt engineering strategy, combining quantitative agreement measurement
and qualitative analysis, is effective for constructing a high-quality Vietnamese
legal NLI dataset.

<!-- page 11 -->
## Page 11

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
11

Table 5: Fleiss’ Kappa across prompt refinement rounds

Round
κ
Main Improvement
1
0.67
Basic prompt, ambiguous hypotheses
2
0.80
Added clearer inference constraints
3
0.83
Reduced linguistic ambiguity
4
0.85
Introduced causal and purposive reasoning
5
0.85
Increased diversity of legal scenarios
6
0.87
Multi-clause legal reasoning

Fig. 4: Fleiss’ Kappa across prompt refinement rounds

4.1.5 Hypothesis Generation

The hypotheses in ViLegalNLI are automatically generated using the Gemini-
2.5 Flash model, guided by a predefined set of generation rules (Table 6) and
a finalized prompt derived through iterative refinement (Section 4.1.4).
The generation framework is specifically designed to reflect the linguistic
structure and normative characteristics of Vietnamese legal texts. It is designed
to ensure that the generated hypotheses accurately represent standard inference
labels (Entailment and Non-entailment) while preserving the logical consistency
and formal structure of statutory provisions.
The prompting strategy follows a structured reasoning paradigm to encourage step-by-step inferential consistency, thereby enhancing logical coherence
and label reliability.

4.1.6 Data Validation

After large-scale generation, ViLegalNLI undergoes a dedicated evaluation and
label validation phase (Step 6 in Figure 2) to reduce single-model bias and
ensure label reliability.

<!-- page 12 -->
## Page 12

Springer Nature 2021 LATEX template

12
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

Table 6: Generation rules for entailment and non-entailment

Entailment
Non-entailment
ID
Description
ID
Description
1
Active–passive transformation with
semantic preservation.
1
Structural transformation
introducing contradiction.
2
Replace entities with synonymous
legal references.
2
Alter entities, time, or actions.

3
Nominal–clausal reformulation.
3
Create semantic inconsistency.
4
Conditional reformulation
preserving logic.
4
Add contradictory conditions.

5
Equivalent numerical modification.
5
Modify numerical values.
6
Sentence complexity expansion
without meaning change.
6
Generate invalid reasoning
statements.
7
Logical consequence inference.
7
Introduce unsupported assumptions.
8
General-to-specific rule application.
8
Misapply general legal rules.
9
Link to related clauses without
altering meaning.
9
Link to unrelated clauses.

10
Create independent, non-inferable
statements.

We adopt a multi-layer evaluation framework that combines automatic
cross-labeling with manual verification. Three independent models—GPT-4o,
DeepSeek-R1, and LLaMA-4 Scout—re-annotated the entire dataset without
access to the original labels generated by Gemini-2.5 Flash, ensuring objective
assessment.
A sample is retained if at least two of the three models agree with the
original label. Samples with no agreement are discarded, whereas those with
only one agreeing model are subjected to manual review involving detailed
semantic and legal analysis.

Table 7: Inter-model agreement statistics on the generated dataset

Label
## 3 Agreements
≥2 Agreements
## 1 Disagreement
0 (Non-entailment)
93.28%
98.81%
1.19%
1 (Entailment)
62.44%
84.75%
15.25%
Total
79.34%
92.45%
7.55%

As shown in Table 7, 92.45% of the data achieved agreement from at least
two models, and 79.34% reached full three-model agreement. Most disagreements can be attributed to labeling variation rather than true inferential
inconsistency, with genuinely problematic cases accounting for approximately
1.2% of the dataset.
Overall, the consensus-based filtering strategy helps ensure high label
quality while maintaining sufficient dataset scale for legal NLI research.

<!-- page 13 -->
## Page 13

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
13

4.1.7 Data Difficulty Evaluation

Beyond label validation, Step 7 (Section 4.1.7) focus on controlling dataset
difficulty, enhancing diversity, and mitigating annotation artifacts—cases where
models rely on superficial lexical cues rather than genuine semantic reasoning.
To analyze potential lexical artifacts in the dataset, we employ CafeBERT
[7] as a diagnostic model, given its effectiveness in capturing linguistic patterns
in Vietnamese text. An NLI model trained on ViLegalNLI achieves nearly
90% accuracy (Table 8). However, competitive performance in a hypothesisonly setting (i.e., without access to the premise) suggests the presence of
label-correlated lexical patterns, indicating that models may partially rely on
surface-level signals rather than deep semantic reasoning.

Table 8: Performance of the NLI model on the dataset before artifact mitigation

Model
Dev Set
Test Set

Accuracy
F1-score
Accuracy
F1-score

CafeBERT
89.91%
89.78%
88.63%
88.50%

To further detect annotation artifacts, we compute Pointwise Mutual
Information (PMI) between hypothesis tokens and inference labels.

PMI(w, y) = log
P(w, y)
P(w)P(y)
(2)

where P(w, y) denotes the joint probability of token w occurring in hypotheses with label y, while P(w) and P(y) represent the marginal probabilities of
the token and label, respectively. A higher PMI value indicates a stronger association between a token and a specific label, thereby indicating the presence of
potential lexical artifacts.
Tokens with high PMI scores are identified as label-indicative artifacts.
Instances containing such tokens are revised through controlled paraphrasing,
in which the generative model rewrites the hypothesis while preserving its
semantic meaning and removing artifact-related cues. Representative artifact
tokens and their corresponding synonym substitutions are presented in Table 9.

4.1.8 Dataset Splitting

The ViLegalNLI dataset is divided into training, validation, and test sets with
an 8:1:1 ratio. This split is designed to ensure sufficient training data while
maintaining balanced label distributions across Entailment and Non-entailment
classes.
To prevent potential data leakage, all hypotheses derived from the same
premise are assigned to the same subset, so that no premise appears in multiple
splits. This design reduces memorization effects and enables fair evaluation of
genuine reasoning capability.

<!-- page 14 -->
## Page 14

Springer Nature 2021 LATEX template

14
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

Table 9: Trigger expressions and their semantic variations

No.
Trigger
Relation
Representative Variants
1
“Dù” (although)
Non-entailment
Mặc dù (although); Tuy (though); Dẫu
(even though); Mặc cho (despite); Tuy rằng
(although); etc.
2
“Khi” (when)
Entailment
Một khi (once); Ngay khi (as soon as);
Trong khi (while); Giảsử(if / suppose);
etc.
3
“Căn cứ” (based
on)
Entailment
Dựa theo (according to); Dựa vào (based
on); Dựa trên cơ sở(on the basis of ); etc.
4
“không cần” (not
required)
Non-entailment
Chẳng cần (no need); Không yêu cầu (not
required); Không nhất thiết (not necessarily required); etc.

Additionally, label and legal sub-domain distributions are controlled to
mitigate potential bias toward specific inference types or legal fields. This
structured splitting strategy facilitates reliable model training, evaluation, and
benchmarking for Vietnamese legal NLI.

4.2 Dataset Analysis

4.2.1 Dataset Overview and Distribution

Overview.

ViLegalNLI is a Vietnamese Natural Language Inference (NLI) dataset developed for the legal domain. It comprises 42,012 premise–hypothesis pairs derived
from 168 statutory documents currently in force, covering 27 legal sub-domains.
To the best of our knowledge, this is the first Vietnamese dataset specifically
designed for legal NLI. It serves as both a benchmark for evaluating Vietnamese
NLI models and a testbed for assessing legal reasoning capabilities.

Data Structure.

Each instance is represented as a structured record that includes legal metadata
(e.g., document ID, promulgation date, legal domain, hierarchical positions such
as chapter, section, article, clause, and point), along with the textual premise,
hypothesis, and inference label (Table 4). This structured representation
facilitates sub-domain analysis and legal traceability.

Sub-domain Distribution.

ViLegalNLI covers 27 legal domains (Table 10), indicating broad coverage of the
Vietnamese legal system. However, the distribution is not uniform. Sub-domains
such as Administrative Organization and Natural Resources–Environment
account for larger proportions of the dataset, while Intellectual Property and
Legal Services contain fewer instances. This imbalance reflects differences in
regulatory density and legislative volume across legal fields.
To ensure fair evaluation, domain proportions are preserved across data
splits to mitigate domain-specific bias (Table 11).

<!-- page 15 -->
## Page 15

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
15

Table 10: Legal domains covered in ViLegalNLI

No.
Legal Domain
1
Administrative Organization
2
State Finance
3
Culture – Society
4
Natural Resources – Environment
5
Real Estate
6
Construction – Urban Planning
7
Commercial Law
8
Sports – Health
9
Education
10
Tax – Fees
11
Transportation
12
Labor – Wages
13
Information Technology
14
Investment
15
Enterprise
16
Import – Export
17
Civil Rights
18
Banking – Monetary
19
Legal Services
20
Insurance
21
Procedural Law
22
Administrative Violations
23
Accounting – Auditing
24
Criminal Liability
25
Intellectual Property
26
Securities
27
Other Domains

Sentence Characteristics.

The average length of premises is 43.08 tokens, while hypotheses average 43.74
tokens, indicating relatively long and structurally complex legal sentences.
Table 11 presents the overall label distribution.

4.2.2 Textual Characteristics and Lexical Overlap

Figure 5 shows the length distributions of premises and hypotheses. Premises
exhibit a right-skewed distribution, with most sentences ranging between 20–80
tokens and a long tail exceeding 200 tokens. In contrast, hypotheses are more
concentrated within 25–60 tokens. This difference suggests that hypotheses are
typically concise inferential statements derived from longer premises, reflecting
deeper reasoning rather than direct textual paraphrasing.
Lexical overlap is measured using Jaccard similarity, Longest Common
Subsequence (LCS), and New Word Rate (Table 12). Although entailment
pairs exhibit slightly higher lexical overlap, both labels maintain substantial
new word rates, indicating that hypotheses are not simple surface-level copies
of premises.

<!-- page 16 -->
## Page 16

Springer Nature 2021 LATEX template

16
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

Table 11: Overall statistics of ViLegalNLI across legal domains and data splits

Legal Sub-domain
Train
Dev
Test
Total
Administrative Organization
5119
980
943
7042
State Finance
1800
262
232
2294
Culture – Society
3785
548
491
4374
Natural Resources – Environment
5343
350
289
4182
Real Estate
2261
132
111
2504
Construction – Urban Planning
1292
158
135
1585
Commercial Law
2427
349
320
3096
Sports – Health
1310
129
112
1151
Education
756
132
132
1020
Tax – Fees
476
108
137
721
Transportation
1326
91
80
1497
Labor – Wages
1380
156
137
1673
Information Technology
1046
169
154
1369
Investment
930
102
76
1008
Enterprise
2493
169
135
2797
Import – Export
468
78
73
619
Civil Rights
1760
316
285
2361
Banking – Monetary
876
104
79
1059
Legal Services
278
52
40
370
Insurance
938
104
89
1131
Procedural Law
2204
299
264
2767
Administrative Violations
296
26
24
364
Accounting – Auditing
574
78
68
720
Criminal Liability
700
164
167
1031
Intellectual Property
156
26
25
207
Securities
420
26
24
472
Other Domains
1448
206
189
1672
Total
34,121
4,160
3,731
42,012
Avg Premise Length
43.05
43.52
42.83
43.08
Avg Hypothesis Length
43.05
43.52
42.83
43.08

4.2.3 Linguistic Feature Analysis

Part-of-speech (POS) distribution of hypotheses is presented in Table 12. Nouns
and verbs dominate both labels, reflecting the entity- and action-centered
nature of legal reasoning. A slightly higher proportion of noun in entailment
cases suggests stronger alignment with legally defined entities and concepts.

4.2.4 Generation Rule Distribution

Figure 6 presents the distribution of premise–hypothesis pairs across ten
generation rules.
Certain rules (e.g., Rule 1 and Rule 7) tend to yield more entailment pairs, as
they involve paraphrasing and valid generalization strategies. In contrast, other
rules (e.g., Rule 6 and Rule 10) tend to yield more non-entailment instances

<!-- page 17 -->
## Page 17

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
17

(a) Premise
(b) Hypothesis

Fig. 5: Length distribution of premises and hypotheses

Table 12: Lexical overlap and POS distributions between premise and hypothesis.

Label
Jaccard LCS New word
Part-Of-Speech (%)

(%)
(%)
rate (%)
Noun Verb Adj Pron Adv Other

Entailment
28.71
41.34
60.00
32.37 26.32 3.03
2.04
4.12
0.04
Non-entailment
18.43
34.29
75.39
28.85 25.47 4.15
2.40
5.87
0.09

Fig. 6: Distribution across generation rules

through negation or condition reversal. No rule is exclusively associated with a
single label, which help reduce rule-based annotation artifacts.

4.2.5 Artifact Analysis and Dataset Difficulty

To detect annotation artifacts, we compute Pointwise Mutual Information
(PMI) between hypothesis tokens and labels (Table 13).

<!-- page 18 -->
## Page 18

Springer Nature 2021 LATEX template

18
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

Table 13: Top label-discriminative tokens based on PMI

Token
Label
## Pmi
Frequency (%)
không cần (not required)
Non-entailment
0.95
13.02
Dù (although)
Non-entailment
0.97
8.15
bất kể(regardless of )
Non-entailment
0.89
4.26
chỉcần (only need)
Non-entailment
0.91
3.70
tựdo (freely)
Non-entailment
0.89
3.48
Khi (when)
Entailment
0.99
5.52
Theo quy định (according to regulations)
Entailment
0.98
5.44
đồng thời (simultaneously)
Entailment
0.89
5.27
Những (those)
Entailment
0.85
3.91
thiết lập (establish / set up)
Entailment
0.80
2.94

PMI results reveal strong label-specific lexical signals, particularly for
Non-entailment. To address this issue, artifact tokens are paraphrased under
controlled rewriting constraints, ensuring that superficial lexical cues are
minimized.
Semantic preservation is verified using cosine similarity between original
and revised hypotheses. The average cosine similarity reaches 0.883, with 55.5%
of instances exceeding 0.9. Lower similarity values typically correspond to
controlled logical transformations (e.g., negation or scope modification) rather
than semantic distortion. Figure 7 illustrates the cosine similarity distribution.

Fig. 7: Cosine similarity distribution before and after artifact mitigation

Overall, these analyses indicate that ViLegalNLI achieves balanced label
distribution, broad domain coverage, reduced lexical artifacts, and substantial
semantic complexity, making it a challenging and reliable benchmark for legal
## Nli.

## 5 Methodology

To evaluate the effectiveness of language inference on the dataset, this study
conducts experiments with multiple groups of models, including multilingual

<!-- page 19 -->
## Page 19

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
19

pretrained language models, Vietnamese monolingual models, and large language models. The selection of diverse architectures and modeling paradigms
is intended to enable a comprehensive comparison of different representation
learning and reasoning strategies.

• Multilingual NLI models are employed to assess the ability to transfer
knowledge from high-resource languages to Vietnamese. Representative models in this group include mBERT [27], XLM-R (Base, Large), and InfoXLM
(Base, Large). These encoder-based models are pretrained on large-scale
multilingual corpora, allowing them to learn shared semantic representations across languages. This group serves as a baseline for evaluating the
effectiveness of language-specific pretraining for Vietnamese.
• Vietnamese monolingual NLI models are designed and pretrained
specifically for Vietnamese, with the goal of better capturing languagespecific characteristics such as compound words, syntactic structures, and
semantic expressions. The models used in this group include PhoBERT
(Base, Large) [5], viBERT [6], and CafeBERT [7]. By focusing exclusively on
Vietnamese data during pretraining, these models are expected to achieve
stronger performance than multilingual models on Vietnamese NLI tasks.
• Improved Transformer-based models are included alongside traditional
BERT-style architectures. DeBERTa V3 (Base, Large), which represents
an enhanced Transformer architecture through its disentangled attention
mechanism, is used to examine the impact of architectural improvements on
semantic inference performance in Vietnamese.
• Large Language Models (LLMs) are incorporated to investigate the
inference capabilities of modern decoder-only models in the context of
Vietnamese NLI. Two main approaches are considered: fine-tuning a compact
LLM (Gemma-2) and applying prompting strategies (zero-shot and few-shot)
to more recent models such as Gemma-3 and Qwen2.5. This group enables a
direct comparison between inference driven by pretrained knowledge alone
and performance gains achieved through task-specific fine-tuning.

## 6 Experiments and Results

6.1 Experimental Settings

In this study, we fine-tune the NLI models presented in Section 5 on the proposed dataset. Evaluation and checkpointing are performed at each epoch, and
the best-performing model is selected based on development set performance
and subsequently evaluated on the test set.
All models are optimized using a the Adam optimizer with an initial learning
rate of 1e-5. The batch size is set to 16 for training and 32 for evaluation,
while gradient accumulation with a factor of 2 is applied to stabilize parameter
updates. Each model is trained for 5 epochs, with a weight decay of 0.01 to
mitigate overfitting.

<!-- page 20 -->
## Page 20

Springer Nature 2021 LATEX template

20
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

To improve computational efficiency and reduce memory consumption,
mixed-precision training (FP16) is employed. Metrics are logged every 50
steps to monitor training dynamics and convergence behavior. This experimental configuration is kept consistent across all models to ensure fairness and
comparability.

6.2 Evaluation Metrics

To evaluate model performance on the ViLegalNLI dataset, we adopt two
widely used classification metrics: Accuracy and macro-averaged F1-score.

Accuracy.
Accuracy measures the proportion of correctly predicted instances over the
total number of samples:

Accuracy =
## Tp + Tn
## Tp + Tn + Fp + Fn
(3)

where TP, TN, FP, and FN denote true positives, true negatives, false
positives, and false negatives, respectively. While Accuracy provides an overall
assessment of model correctness, it may be insufficient in the presence of class
imbalance or prediction bias.

F1-score.

To address this limitation, we additionally report the macro-averaged F1-score
(macro-F1), which balances Precision and Recall:

F1 = 2 · Precision · Recall

Precision + Recall
(4)

Macro-F1 is computed by averaging F1-scores across the Entailment and
Non-entailment classes, assigning equal weight to each label. This metric
provides a more robust evaluation under label imbalance and better reflects
the model’s ability to capture both positive and negative inference relations.
Overall, Accuracy and macro-F1 jointly provide a comprehensive evaluation,
capturing both overall correctness and balanced reasoning performance in
Vietnamese legal NLI.

6.3 Experimental Results

Table 14 reports the performance of a range of models, including multilingual,
Vietnamese-specific, and large language models on the Dev and Test sets of
ViLegalNLI, evaluated using Accuracy and F1-score.
In general, large language models in the few-shot setting achieve the
strongest performance, with Qwen2.5 obtaining the highest Test accuracy
(90.72%) and F1-score (90.64%). Among pretrained encoder models, InfoXLM

<!-- page 21 -->
## Page 21

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
21

(large) and CafeBERT show strong and stable results, highlighting the
importance of domain adaptation and multilingual pretraining.
In contrast, zero-shot LLMs and smaller monolingual models exhibit noticeably lower performance. This suggests that legal inference remains challenging
without task-specific adaptation or in-context guidance. Fine-tuned Gemma-
2 improves over zero-shot settings but does not surpass few-shot prompting,
indicating that prompt-based adaptation can be highly effective for this task.

Table 14: Performance evaluation results of NLI models on the Dev and Test
sets.

Model
Dev Set
Test Set

Accuracy (%)
F1-score (%)
Accuracy (%)
F1-score (%)
Multilingual NLI models
XLM-R (base)
84.34
84.18
83.65
83.43
XLM-R (large)
86.98
86.81
86.37
86.19
mBERT
80.41
79.83
79.36
78.75
InfoXLM (base)
83.96
83.65
83.25
82.85
InfoXLM (large)
89.24
89.15
87.98
87.85
Vietnamese monolingual NLI models
PhoBERT (base)
85.14
84.84
84.46
84.13
PhoBERT (large)
86.13
85.97
84.98
84.78
viBERT
75.00
74.24
74.53
73.54
CafeBERT
87.56
87.44
87.49
87.36
Improved Transfomer-based Models
DeBERTa V3 (base)
76.15
75.56
76.01
75.52
DeBERTa V3 (large)
86.16
85.98
85.35
85.18
Large Language Models (Zero-shot Prompting)
Gemma-3
81.56
81.52
80.76
80.72
Qwen2.5
80.65
79.15
79.62
77.83
Large Language Models (Few-shot Prompting)
Gemma-3
89.49
89.49
88.92
88.86
Qwen2.5
90.89
90.78
90.72
90.64
Large Language Models (Finetuning)
Gemma-2
84.11
82.46
83.74
81.80

## 7 Result Analysis and Discussion

To evaluate the effectiveness of NLI models on the proposed dataset, we conducted a comprehensive performance analysis across multiple data dimensions
in Section 7.

7.1 Impact of Hypothesis Length

To better understand how the amount of semantic information in hypotheses
affects legal inference difficulty, we analyze model performance across different
hypothesis lengths. Figure 8 illustrates the relationship between hypothesis
length and model accuracy on the Dev set. Overall, performance improves
substantially when hypothesis length increases from short (0–20 tokens) to
medium (21–60 tokens), and then stabilizes or slightly declines for longer
hypotheses.

<!-- page 22 -->
## Page 22

Springer Nature 2021 LATEX template

22
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

Pretrained language models (PLM) such as viBERT [6], mBERT [27], and
DeBERTa [30] show relatively low performance on very short hypotheses, likely
due to insufficient legal context. In contrast, instruction-tuned LLMs under
few-shot prompting remain relatively robust, indicating stronger contextual
reasoning ability. Medium-length hypotheses yield the best overall performance,
suggesting that adequate semantic information—without excessive noise—is
crucial for legal NLI reasoning.

Fig. 8: Effect of hypothesis length on model accuracy.

7.2 Impact of Lexical Overlap

To examine whether NLI models rely on superficial lexical cues rather than
genuine semantic reasoning, we analyze lexical overlap using multiple similarity
measures.

Jaccard Similarity.
Figure 9 presents model accuracy across different levels of Jaccard similarity
between premise and hypothesis. Accuracy does not increase monotonically
with lexical overlap, indicating that models do not rely solely on surface word
matching. Performance peaks at moderate overlap (11–30%), where shared
vocabulary provides useful semantic cues without causing spurious entailment.
At high overlap levels (>40%), smaller pretrained models exhibit performance
degradation, likely due to over-reliance on superficial lexical similarity.

Longest Common Subsequence (LCS).
To further examine structural similarity, Figure 10 shows performance across
different LCS levels. Most models achieve optimal performance at moderate
LCS levels (21–60 %). Low LCS (0–20 %) significantly reduces accuracy for
traditional PLMs, reflecting limited deep semantic reasoning when structural
similarity is minimal. In contrast, instruction-tuned LLMs maintain more stable

<!-- page 23 -->
## Page 23

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
23

Fig. 9: Model performance by Jaccard similarity.

performance across LCS ranges, demonstrating stronger generalization beyond
surface structure.

Fig. 10: Model performance across LCS ranges.

New Word Rate.
Complementing the above analyses, Figure 11 evaluates performance with
respect to New Word Rate, defined as the proportion of hypothesis tokens absent
from the premise. Accuracy generally improves from low to moderate levels (0–
60 %), suggesting that controlled semantic expansion enhances inference clarity.
However, extremely high rates (80+ %) may slightly degrade performance in
fine-tuned PLMs, indicating difficulty in handling extensive semantic divergence.
Instruction-tuned LLMs remain comparatively stable.

<!-- page 24 -->
## Page 24

Springer Nature 2021 LATEX template

24
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

Fig. 11: Model performance by New Word Rate.

7.3 Performance by Inference Label

To analyze differences in model performance across inference labels, we evaluate
## results separately for Entailment and Non-entailment instances. Figure 12
reports model accuracy for each label.
Most models consistently achieve higher accuracy on Non-entailment than
on Entailment. This suggests that Entailment is inherently more challenging,
as it requires precise semantic inclusion and strict logical consistency, which
are particularly demanding in legal texts.
This difficulty is more pronounced in traditional PLMs, which exhibit
larger performance gaps between the two labels. In contrast, instructiontuned LLMs (e.g., Qwen2.5-7B-Instruct and Gemma-3-4B-it) demonstrate
more balanced and stable performance, especially under few-shot prompting,
indicating stronger capability in handling fine-grained legal reasoning.

Fig. 12: Accuracy by inference label.

<!-- page 25 -->
## Page 25

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
25

7.4 Performance Across Legal Sub-domains

The ViLegalNLI dataset is constructed from 168 legal documents spanning 27
domains, each characterized by distinct terminology and contextual structures.
Analyzing performance across domains provides insights into the model’s ability
to generalize to different legal areas.
Figure 13 shows accuracy across 27 legal domains, revealing noticeable variation in performance. Higher accuracy is generally observed in sub-domains
with more standardized language (e.g., civil, criminal, administrative law),
whereas technically specialized domains (e.g., finance, taxation, securities, intellectual property) present greater challenges due to their complex terminology
and domain-specific reasoning patterns.

Fig. 13: Model accuracy across legal domains.

7.5 Impact of Generation Rules

To better understand model behavior, we analyze model performance across
different data generation rules. This analysis allows us to examine how models
handle diverse inference patterns (e.g., lexical substitution, negation, and
semantic generalization) and to identify potential dataset artifacts or reasoning
weaknesses. Figures 14 and 15 illustrate model performance across hypothesis
generation rules.
For Entailment, rules involving simple transformation that preserve core
lefgal meaning tend to yield higher accuracy, whereas rules requiring deeper
logical or causal reasoning lead to noticeable performance drops. In contrast, for
Non-entailment, performance is generally higher and more stable, particularly
when hypotheses exhibit clear semantic deviations from the premise. However,
subtle logical inconsistencies remain challenging, indicating that models still
struggle with fine-grained reasoning beyond explicit semantic differences.

<!-- page 26 -->
## Page 26

Springer Nature 2021 LATEX template

26
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

Fig. 14: Performance across Entailment generation rules.

Fig. 15: Performance across Non-entailment generation rules.

7.6 Cross-Domain Evaluation

To assess domain generalization, we conduct cross-law evaluation, where the
training, development, and test sets are drawn from different legal sub-domains.
XLM-R (large) and CafeBERT are evaluated under both in-domain and crossdomain settings (Table 15).
The results indicate minimal performance degradation under cross-domain
settings, suggesting that both multilingual and Vietnamese-specific models capture generalizable legal reasoning patterns. However, this robustness primarily
reflects surface-level reasoning ability. While current models perform well under
domain shifts, deeper legal inference remains challenging. Instruction-tuned
LLMs exhibit stronger robustness and semantic generalization, highlighting
their potential for Vietnamese legal NLI applications.

<!-- page 27 -->
## Page 27

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
27

Table 15: Cross-domain evaluation results (%).

Model
Dev set
Test set

Accuracy (%)
F1-score (%)
Accuracy (%)
F1-score (%)
In-domain evaluation results

XLM-R (large)
86.98
86.81
86.37
86.19
CafeBERT
87.56
87.44
87.49
87.36
Cross-domain evaluation results

XLM-R (large)
88.95
88.91
87.55
87.52
CafeBERT
88.39
88.39
87.98
87.96

7.7 Error Analysis

Although aggregate metrics such as Accuracy, Precision, Recall, and F1-score
provide an overall assessment of model performance, they offer limited insight
into the underlying causes of prediction failures. To better understand these limitations, we conduct a fine-grained error analysis by hypothesis type (Figure 16),
aiming to uncover systematic error patterns and identify inference rules that
pose particular challenges.

(a) Entailment (False Negatives)
(b) Non-entailment (False Positives)

Fig. 16: Error analysis of prediction errors across entailment and nonentailment classes.

As shown in Table 16, the most prevalent error type is the misclassification
of Entailment instances as Non-entailment (False Negatives), especially under
Entailment Rules 6 and 7 (22%). These rules require recognizing implicit
clauses or legal consequences that are not explicitly articulated in the premise.
The results suggest that models rely predominantly on surface-level semantic
cues and struggle when entailment depends on implicit or consequence-based
reasoning.
Entailment Rules 8 and 9 (13%) further reinforce this limitation, as they
involve multi-step inference and the integration of multiple related legal
provisions. Such cases require hierarchical reasoning across clauses or articles, a capability that current models appear to handle inadequately. This
finding underscores the inherent difficulty of modeling multi-layered logical
dependencies in formal legal texts.

<!-- page 28 -->
## Page 28

Springer Nature 2021 LATEX template

28
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

Table 16: Error Types and Their Proportions

Type
Pattern
Description
Rate

22%

Type 1: E →N
Entailment Rules 6,
7
Failure to recognize implied clauses and
legal consequences derived from the
premise.

Type 2: N →E
Non-entailment
Rule 1
Being misled by lexical overlap.
15%

13%

Type 3: E →N
Entailment Rules 8,
9
Inability to reason from general principles to specific cases and to combine
related legal provisions.

37%

Type 4
Model-specific Bias
Tendency to predict Non-entailment
when the model fails to understand the
sentence meaning.

Conversely, False Positives primarily arise from Non-entailment Rule 1
(15%), where substantial lexical overlap between premise and hypothesis misleads the model. In these instances, surface similarity is incorrectly interpreted
as inferential validity. This behavior indicates insufficient separation between
lexical resemblance and true semantic entailment.
Beyond rule-specific errors, the analysis also reveals a systematic prediction
bias in large language models under zero-shot settings (Figure 17). In particular,
Qwen2.5 exhibits a strong tendency to predict Non-entailment when semantic
interpretation is uncertain, leading to an error rate of up to 37% in ambigous
cases. This conservative prediction strategy suggests that, in the absence of
task-specific guidance, the model defaults to a safer negative classification.
This observation highlights the critical role of prompting design in improving
reasoning reliability for legal NLI tasks and suggests that better calibration
strategies may further reduce such biases.

## 8 Conclusion and Future Work

This paper introduces ViLegalNLI, the first large-scale dataset for Vietnamese
legal natural language inference, comprising 42,012 premise–hypothesis pairs
derived from officially promulgated statutory documents. The dataset is constructed through a semi-automatic pipeline that leverages large language
models for controlled hypothesis generation and initial labeling, followed by
multi-stage validation to ensure consistency and reliability. ViLegalNLI serves
as a standardized benchmark for evaluating Vietnamese legal NLI models.
We conduct comprehensive evaluations across multilingual pretrained
models, Vietnamese-specific transformer models, and instruction-tuned large
language models under both fine-tuning and in-context learning settings. The
## results demonstrate that domain-adapted models and few-shot LLM configurations achieve strong performance. However, our analysis reveals that current
models still struggle with deeper legal reasoning, particularly in cases involving
implicit inference, multi-step logic, and low lexical overlap.

<!-- page 29 -->
## Page 29

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
29

Fig. 17: Error Rate by Generation Rule for the Entailment Class.

In future work, we plan to extend the dataset to additional types of legal
In future work, we plan to extend the dataset to additional types of legal
documents and incorporate more complex inference phenomena, such as multistep reasoning, exception handling, and cross-article dependencies. We also
aim to expand the task to paragraph- and document-level inference, enabling
more realistic modeling of legal reasoning in practical applications.

Declarations

Conflict of interest The authors declare that they have no conflict of interest.

Data Availability

Data will be made available on reasonable request.

## References

[1] MacCartney, B.: Natural language inference. PhD thesis, Standford
University (2009)

[2] Dagan, I., Glickman, O.: Probabilistic textual entailment: Generic applied
modeling of language variability. In: PASCAL Workshop on Learning
## Methods for Text Understanding and Mining, pp. 26–29 (2004)

<!-- page 30 -->
## Page 30

Springer Nature 2021 LATEX template

30
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

[3] Koreeda, Y., Manning, C.: Contractnli: A dataset for document-level
natural language inference for contracts. In: Findings of the Association
for Computational Linguistics: EMNLP 2021, pp. 1907–1919 (2021)

[4] Bruno, W., Roth, D.: LawngNLI: A long-premise benchmark for in-domain
generalization from short to long contexts and for implication-based
retrieval. In: Goldberg, Y., Kozareva, Z., Zhang, Y. (eds.) Findings of the
Association for Computational Linguistics: EMNLP 2022, pp. 5019–5043
(2022)

[5] Nguyen, D.Q., Nguyen, A.T.: Phobert: Pre-trained language models for
vietnamese. In: Findings of the Association for Computational Linguistics:
EMNLP, pp. 1037–1042 (2020)

[6] Bui, T.V., Tran, T.O., Le-Hong, P.: Improving sequence tagging for vietnamese text using transformer-based neural models. In: Proceedings of the
34th Pacific Asia Conference on Language, Information and Computation,
pp. 13–20 (2020)

[7] Do, P.N.-T., Tran, S.Q., Hoang, P.G., Nguyen, K.V., Nguyen, N.L.-T.:
Improving sequence tagging for vietnamese text using transformerbased neural models. In: Findings of the Association for Computational
Linguistics, pp. 211–222 (2024)

[8] Marelli, M., Menini, S., Baroni, M., Bentivogli, L., Bernardi, R., Zamparelli,
R.: A sick cure for the evaluation of compositional distributional semantic
models. In: Proceedings of the Ninth International Conference on Language
Resources and Evaluation (LREC’14), pp. 216–223 (2014)

[9] Bowman, S.R., Angeli, G., Potts, C., Manning, C.D.: A large annotated
corpus for learning natural language inference. In: Proceedings of the 2015
Conference on Empirical Methods in Natural Language Processing, pp.
632–642 (2015)

[10] Williams, A., Nangia, N., Bowman, S.R.: A broad-coverage challenge
corpus for sentence understanding through inference. In: Proceedings of
the 2018 Conference of the North American Chapter of the Association for
Computational Linguistics: Human Language Technologies, pp. 1112–1122
(2018)

[11] Romanov, A., Shivade, C.: Lessons from natural language inference in
the clinical domain. In: Proceedings of the 2018 Conference on Empirical
## Methods in Natural Language Processing (EMNLP), pp. 1586–1596 (2018)

[12] Khot, T., Sabharwal, A., Clark, P.: Scitail: A textual entailment dataset
from science question answering. In: Proceedings of the AAAI Conference
on Artificial Intelligence (2018)

<!-- page 31 -->
## Page 31

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
31

[13] Nie, Y., Williams, A., Dinan, E., Bansal, M., Weston, J., Kiela, D.:
Adversarial nli: A new benchmark for natural language understanding. In: Proceedings of the 58th Annual Meeting of the Association for
Computational Linguistics„ pp. 4885–4901 (2020)

[14] Conneau, A.e.a.: Xnli: Evaluating cross-lingual sentence representations.
In: Proceedings of the 2018 Conference on Empirical Methods in Natural
Language Processing, pp. 2475–2485 (2018)

[15] Quyen, N., Anh, H., Huyen, N., Lien, N.: Vlsp 2021 - vnnli challenge:
Vietnamese and english-vietnamese textual entailment. VNU Journal of
Science: Computer Science and Communication Engineering 38(2) (2022)

[16] Bui, T.B., Thi-Thuy Nguyen, L., Van Huynh, T.: Vietx-nli: A cross-lingual
natural language inference dataset with vietnamese as the source language.
In: 2025 International Conference on Multimedia Analysis and Pattern
Recognition (MAPR), pp. 1–6 (2025). https://doi.org/10.1109/MAPR67
746.2025.11133930

[17] Hu, H., Richardson, K., Xu, L., Li, L., K ̈ubler, S., Moss, L.S.: Ocnli:
Original chinese natural language inference. In: Findings of the Association
for Computational Linguistics: EMNLP 2020, pp. 3512–3526 (2020)

[18] Mahendra, R., Aji, A.F., Louvan, S., Rahman, F., Vania, C.: Indonli: A
natural language inference dataset for indonesian. In: Proceedings of the
## 2021 Conference on Empirical Methods in Natural Language Processing,
pp. 10511–10527 (2021)

[19] Ham, J., Choe, Y.J., Park, K., Choi, I., Soh, H.: Kornli and korsts:
New benchmark datasets for korean natural language understanding. In:
Findings of the Association for Computational Linguistics: EMNLP 2020,
pp. 422–430 (2020)

[20] Amirkhani, H., AzariJafari, M., Faridan-Jahromi, S., Loulouei, M., Zarrieß,
S.: FarsTail: a Persian natural language inference dataset. Soft Computing
27(21), 15831–15844 (2023)

[21] Khanuja, S., Dandapat, S., Sitaram, S., Choudhury, M.: A new dataset for
natural language inference from code-mixed conversations. In: Proceedings
of the 4th Workshop on Computational Approaches to Code Switching,
pp. 9–16 (2020)

[22] Huynh, T.V., Nguyen, K.V., Nguyen, N.L.-T.: Vinli: A vietnamese corpus
for studies on open-domain natural language inference. In: Proceedings of
the 3rd Annual Meeting of the Special Interest Group on Under-resourced
Languages @ LREC-COLING, pp. 3858–3872 (2022)

<!-- page 32 -->
## Page 32

Springer Nature 2021 LATEX template

32
ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts

[23] Van Huynh, T., Van Nguyen, K., Luu-Thuy Nguyen, N.: A new benchmark
dataset and mixture-of-experts language models for adversarial natural
language inference in vietnamese. Expert Systems with Applications 306,
130109 (2026). https://doi.org/10.1016/j.eswa.2025.130109

[24] Nguyen, H., Ngo, Q.T., Do, T.-H., Hoang, T.-A.: Vihealthnli: A dataset
for vietnamese natural language inference in healthcare. In: Proceedings
of SIGUL @ LREC-COLING, pp. 404–409 (2024)

[25] Nguyen, C.T., Nguyen, D.T.: Building a Vietnamese dataset for natural
language inference models. SN Computer Science 3(5), 395 (2022)

[26] Alabbas, M.: A dataset for Arabic textual entailment. In: Proceedings of
the Student Research Workshop Associated with RANLP 2013, pp. 7–13
(2013)

[27] Devlin, J., Chang, M.-W., Lee, K., Toutanova, K.: Bert: Pre-training
of deep bidirectional transformers for language understanding. In: Proceedings of the 2019 Conference of the North American Chapter of the
Association for Computational Linguistics: Human Language Technologies,
pp. 4171–4186 (2019)

[28] Conneau, A.e.a.: Unsupervised cross-lingual representation learning at
scale. In: Proceedings of the 58th Annual Meeting of the Association for
Computational Linguistics, pp. 8440–8451 (2020)

[29] Chi, Z., Dong, L., Wei, F., Yang, N., Singhal, S., Wang, W.e.a.: Infoxlm:
An information-theoretic framework for cross-lingual language model pretraining. In: Proc. North American Chapter of the ACL: Human Language
Technologies (NAACL–HLT, pp. 3576–3588 (2021)

[30] He, P., Liu, X., Gao, J., Chen, W.: Deberta: Decoding-enhanced bert with
disentangled attention. arXiv preprint arXiv:2006.03654 (2020)

[31] Dagan, I., Glickman, O., Magnini, B.: The pascal recognising textual
entailment challenge. In: Machine Learning Challenges Workshop, pp.
177–190 (2005)

[32] Bar-Haim, R., Dagan, I., Szpektor, I.: Benchmarking applied semantic
inference: The PASCAL recognising textual entailment challenges. In:
Language, Culture, Computation. Computing – Theory and Technology,
pp. 409–424 (2014)

[33] Agirre, E., Cer, D., Diab, M., Gonzalez-Agirre, A.: Semeval-2012 task 6:
A pilot on semantic textual similarity. In: Proceedings of the First Joint
Conference on Lexical and Computational Semantics (SEM), pp. 385–393
(2012)

<!-- page 33 -->
## Page 33

Springer Nature 2021 LATEX template

ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts
33

[34] Johnson, A.E.W.e.a.: Mimic-iii, a freely accessible critical care database.
Scientific Data 3, 1–9 (2016)

[35] Landis, J.R., Koch, G.G.: The measurement of observer agreement for
categorical data. Biometrics 33(1), 159–174 (1977)

[36] Fleiss, J.L.: Measuring nominal scale agreement among many raters.
Psychological Bulletin 76(5), 378–382 (1971)

[37] Bernsohn, D., Semo, G., Vazana, Y., Hayat, G., Hagag, B., Niklaus, J.,
Saha, R., Truskovskyi, K.: LegalLens: Leveraging LLMs for legal violation
identification in unstructured text. In: Graham, Y., Purver, M. (eds.)
Proceedings of the 18th Conference of the European Chapter of the
Association for Computational Linguistics (Volume 1: Long Papers), pp.
2129–2145 (2024)

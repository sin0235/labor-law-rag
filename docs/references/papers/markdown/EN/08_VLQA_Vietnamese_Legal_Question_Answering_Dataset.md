# VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering

---
source_pdf: "08_VLQA_Vietnamese_Legal_Question_Answering_Dataset.pdf"
pages: 26
language: "English / source text"
conversion: "Automated text extraction from PDF; figures remain as captions or extracted text where available."
---

<!-- page 1 -->
## Page 1

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset
for Legal Question Answering

TAN-MINH NGUYEN, Japan Advanced Institute of Science and Technology, Japan
HOANG-TRUNG NGUYEN, VNU University of Engineering and Technology, Vietnam
TRONG-KHOI DAO, VNU University of Law, Vietnam
XUAN-HIEU PHAN, VNU University of Engineering and Technology, Vietnam
HA-THANH NGUYEN, National Institute of Informatics, Japan
THI-HAI-YEN VUONG∗, VNU University of Engineering and Technology, Vietnam

The advent of large language models (LLMs) has led to significant achievements in various domains, including legal text processing.

Leveraging LLMs for legal tasks is a natural evolution and an increasingly compelling choice. However, their capabilities are often

portrayed as greater than they truly are. Despite the progress, we are still far from the ultimate goal of fully automating legal tasks

using artificial intelligence (AI) and natural language processing (NLP). Moreover, legal systems are deeply domain-specific and exhibit

substantial variation across different countries and languages. The need for building legal text processing applications for different

natural languages is, therefore, large and urgent. However, there is a big challenge for legal NLP in low-resource languages such as

Vietnamese due to the scarcity of resources and annotated data. The need for labeled legal corpora for supervised training, validation,

and supervised fine-tuning is critical. In this paper, we introduce the VLQA dataset, a comprehensive and high-quality resource tailored

for the Vietnamese legal domain. We also conduct a comprehensive statistical analysis of the dataset and evaluate its effectiveness

through experiments with state-of-the-art models on legal information retrieval and question-answering tasks.

CCS Concepts: • Computing methodologies →Language resources; Natural language generation; Information extraction.

Additional Key Words and Phrases: Legal information retrieval, Legal question answering, Large language models

ACM Reference Format:

Tan-Minh Nguyen, Hoang-Trung Nguyen, Trong-Khoi Dao, Xuan-Hieu Phan, Ha-Thanh Nguyen, and Thi-Hai-Yen Vuong. 2018. VLQA:

The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering. In Proceedings of Make sure to

enter the correct conference title from your rights confirmation emai (Conference acronym ’XX). ACM, New York, NY, USA, 26 pages.

https://doi.org/XXXXXXX.XXXXXXX

∗Corresponding author.

arXiv:2507.19995v1  [cs.CL]  26 Jul 2025

Authors’ Contact Information: Tan-Minh Nguyen, minhnt@jaist.ac.jp, Japan Advanced Institute of Science and Technology, Ishikawa, Japan; Hoang-Trung
Nguyen, 25025010@vnu.edu.vn, VNU University of Engineering and Technology, Hanoi, Vietnam; Trong-Khoi Dao, khoidt@vnu.edu.vn, VNU University
of Law, Hanoi, Vietnam; Xuan-Hieu Phan, hieupx@vnu.edu.vn, VNU University of Engineering and Technology, Hanoi, Vietnam; Ha-Thanh Nguyen,
nguyenhathanh@nii.ac.jp, National Institute of Informatics, Tokyo, Japan; Thi-Hai-Yen Vuong, yenvth@vnu.edu.vn, VNU University of Engineering and
Technology, Hanoi, Vietnam.

Permission to make digital or hard copies of all or part of this work for personal or classroom use is granted without fee provided that copies are not
made or distributed for profit or commercial advantage and that copies bear this notice and the full citation on the first page. Copyrights for components
of this work owned by others than the author(s) must be honored. Abstracting with credit is permitted. To copy otherwise, or republish, to post on
servers or to redistribute to lists, requires prior specific permission and/or a fee. Request permissions from permissions@acm.org.

© 2018 Copyright held by the owner/author(s). Publication rights licensed to ACM.
Manuscript submitted to ACM

Manuscript submitted to ACM
1

<!-- page 2 -->
## Page 2

2
Tan-Minh Nguyen et al.

1
## Introduction

The legal system regulates a broad spectrum of everyday human activities such as finance, taxation, employment,

marriage, etc., thereby exerting influence on both legal practitioners and the general population alike [30]. In recent years,

advances in AI, particularly in NLP, have opened new avenues for enhancing access to legal information. The growing

digitization of legal texts, combined with powerful language models, offers a compelling foundation for reducing the

gap between legal knowledge and lay understanding [46]. For instance, legal text summarization [1, 13] and automated

contract analysis [12, 21] can aid non-experts in navigating complex and often opaque legal language. Similarly, legal

information retrieval (LIR) [22, 28, 37] streamlines the process for practitioners to identify relevant statutory or case

law, reducing the reliance on time-intensive manual efforts. Legal question answering (LQA) systems [5, 23, 47] further

hold promise for assisting individuals in obtaining preliminary legal insights without direct consultation. However,

existing research on LQA and LAR remains limited in scope, often focusing on narrow domains such as tax law or civil

rights, and producing restricted forms of output like binary (yes/no) answers or short phrase spans.

To support the development of practical and scalable LQA systems, we introduce VLQA, the first comprehensive,

large-scale, and expert-annotated dataset for the Vietnamese legal domain. VLQA comprises over 3,000 real-world

legal questions raised by Vietnamese citizens, each meticulously annotated by legal professionals with references to

relevant statutory articles drawn from a corpus of approximately 59,000 legal provisions, as summarized in Table 1. To

the best of our knowledge, VLQA represents the largest real-world expert-verified LQA dataset covering any statutory

domain. VLQA offers four key contributions. First, the questions are sourced from public legal consultation platforms,

ensuring that the dataset reflects genuine legal concerns encountered by everyday citizens. Second, the underlying

legal corpus spans the entirety of Vietnamese statutory law, presenting a realistic and challenging information retrieval

scenario for evaluating LIR and LQA systems. Third, the annotation process is conducted by senior law students under

the supervision of an experienced legal expert. This process involves validating and refining the relevant legal articles

and corresponding answers to ensure the overall quality, accuracy, and reliability of the dataset. Finally, VLQA provides

both relevant articles and long-form answers, addressing two fundamental LIR and LQA tasks. By making the dataset

publicly available, we aim to advance research in legal NLP and promote the development of accessible, trustworthy

legal assistance tools that help bridge the gap between legal systems and the public.

We establish strong baselines on the VLQA dataset by evaluating various state-of-the-art retrieval and LQA methods.

Our retrieval experiments cover both traditional lexical models (e.g., BM25, fastText) and dense neural retrieval

approaches (i.e., BERT, RoBERTa), offering valuable insights into their relative effectiveness in the statutory legal

domain. For LQA, we benchmark extractive models based on transformer encoders (such as BERT and RoBERTa),

generative models (e.g., BARTPho and ViT5), and recent LLMs, including open-weight systems (Qwen2.5, Llama 3.1,

DeepSeek-V3) and commercial offerings (GPT-4o, GPT-4o-mini). The performance of these systems is assessed through

both automated metrics and manual qualitative analysis. While the LLMs demonstrate high alignment with gold answers

under automated evaluation, human evaluation reveals that their outputs, despite being fluent and well-structured,

might contain factual inaccuracies or hallucinated elements. These findings highlight a significant disparity between

superficial language generation and robust legal reasoning, indicating opportunities for advancement in both evaluative

frameworks and methodological approaches. The dataset and source code will be publicly released soon. In summary,

our main contributions are:

• We introduce the first comprehensive, large-scale, and expert-annotated Vietnamese benchmark for LQA,

comprising 3,129 legal questions posed by laypeople, meticulously verified and labeled by professionals with

Manuscript submitted to ACM

<!-- page 3 -->
## Page 3

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
3

Table 1. Summary of statistics of existing legal question-answering datasets. To the best of our knowledge, VLQA is the largest
expert-annotated real-world LQA dataset that covers any statutory domains.

Dataset
Average # of words
# Ques.
# Evid.
Answer type
Domain
Source
Lang.
Ques.
Evid.
Ans.
## Coliee 2024 [11]
40.24
73.09
1
1,206
768
Binary
Civil law
Law exam
ja, en
## Jec-Qa [47]
47
58
15
26,365
3382
## Mcq
Statutory law
Law exam
zh
PrivacyQA [33]
8
3,237
140
1,750
335
Multi-span
Privacy policy
Jurists
en
## Equals [5]
32
252
69
6,914
3,081
Long-form
Statutory law
Web forum
zh
LLeQA [23]
15
1,857
264
1,868
27,942
Long-form
Statutory law
Jurists
fr
## Alqac 2023 [26]
24.91
184.07
1.94
100
2,131
Binary, MCQ
Statutory law
Jurists
vi
VLQA (ours)
19.78
303.49
216.74
3,129
59,636
Long-form
Statutory law
Web forum
vi

Table 2. A data sample in VLQA, which supports fundamental tasks in legal NLP: document retrieval and question answering. All
examples in this study are translated from Vietnamese for illustration.

Question
Do taxpayers conducting electronic transactions in the tax field have to use other transaction
## methods?
Answer
Taxpayers who have conducted electronic transactions in the tax field do not have to perform
other transaction methods.
Relevant articles
Law_id: 38/2019/QH14, Article_id: 8
Law_id: 38/2019/QH14, Article_id: 16

detailed answers and citations to relevant statutory provisions, drawn from an expansive knowledge corpus of

59,636 law articles.

• We conduct a thorough evaluation of state-of-the-art LIR and LQA methods via both automated metrics and

human evaluation. Our analysis reveals that, while LLMs can generate fluent and detailed responses, they might

include incorrect or hallucinated elements, which can ultimately lead to unreliable conclusions. Such errors are

often subtle and difficult for laypersons without legal expertise to identify, underscoring the current limitations

of LLMs in supporting juridical decision-making tasks.

• We will publicly release the dataset, source code, and checkpoints to facilitate reproducibility and support

research of information retrieval and question answering in juridical scenarios.

The remainder of this study is organized as follows. Section 2 reviews existing legal NLP benchmarks across various

domains and tasks. Section 3 describes the construction and key characteristics of the VLQA dataset. Section 4 outlines

the design and implementation of baseline models. Section 5 explains the experimental setup and evaluation metrics.

Section 6 presents the performance results of different models on VLQA and reveals in-depth analyses. Finally, Section 7

concludes the paper and discusses promising directions for future work.

2
Related works

To support the development of reliable models for various legal NLP tasks, the research community has introduced

several benchmark datasets in recent years. For example, Duan et al. [10] proposed CJRC, a Chinese judicial reading

comprehension dataset comprising over 50,000 pairs of (question, answer) generated from the fact descriptions of

10,000 legal cases. Xiao et al. [41] presented CAIL2018, the first large-scale dataset for legal judgment prediction (LJP)

in Chinese, comprising more than 2.6 million criminal cases. These cases were sourced from the official website of the

Supreme People’s Court of China and are associated with approximately 400 legislative articles and criminal charges.

Manuscript submitted to ACM

<!-- page 4 -->
## Page 4

4
Tan-Minh Nguyen et al.

Similarly, Medvedeva et al. [25] developed a legal judgment prediction dataset consisting of 11,532 admissible cases

from the European Court of Human Rights (ECtHR) as of September 2017. Meanwhile, Semo et al. [36] introduced the

first class action LJP dataset, comprising 5,459 lost cases and 5,290 won cases. Xiao et al. [42] released CAIL2019-SCM,

containing approximately 9,000 triplets of cases for detecting similarity between cases. Additionally, [8] proposed a text

summarization dataset of legal texts in Portuguese. contains about 10,000 rulings from the Brazilian Federal Supreme

Court. Likewise, Manor and Li [24] introduced the benchmark of summarization of legal contracts in plain English,

including 446 sets of contract actions and corresponding reference summaries.

Statutory article retrieval remains an underexplored area in legal NLP due to the scarcity of large, high-quality

datasets. Existing resources include the COLIEE Statute Law corpus [11], BSARD [22], and ALQAC [26]. The COLIEE

dataset comprises 1,206 questions from the Japanese bar examination, annotated with references to articles in the

Japanese Civil Code. Similarly, ALQAC consists of 100 question–article pairs curated by jurists and legal experts. Both

datasets primarily target bar exam question-answering, which differs from real-world legal queries posed by non-

experts. Bar exam questions are typically domain-specific, technical, and designed for legal professionals or students,

while everyday legal inquiries from citizens are more general and straightforward. Recently, Louis and Spanakis [22]

introduced BSARD, a statutory article retrieval dataset in France with 1,108 legal questions and annotations referring to

22,633 articles, collected from legal consultant organizations. Similarly, VLQA also sources its questions from actual

citizen inquiries. However, VLQA distinguishes itself by its broader scale and coverage, encompassing 3,129 annotated

questions and a comprehensive corpus of nearly 60,000 Vietnamese statutory articles, offering a foundation for building

practical, data-driven legal information retrieval systems.

Addressing LQA has long presented a significant challenge in legal NLP due to the intricate nature of legal language,

rigid document structures, and the necessity for nuanced reasoning across temporal and logical dimensions. To advance

this field, a variety of datasets have been developed, each reflecting different subdomains and tasks. For example, Zhong

et al. [47] introduced a large-scale multiple-choice QA dataset from China’s National Judicial Examination, comprising

26,365 questions designed to evaluate the legal proficiency of professionals. Similarly, the COLIEE competition [11]

focuses on binary (“Yes”/“No”) answers to bar exam questions in Japanese civil law, emphasizing short-form, high-

precision reasoning. In contrast, long-form LQA has garnered growing attention, where systems must generate complete,

comprehensive answers. PrivacyQA [33], for instance, includes 1,750 questions over 335 privacy policy documents,

with answer spans averaging 140 words. ViRHE4QA, a Vietnamese dataset, targets university training regulations

and contains 9,758 annotator-generated questions across 294 legal articles. Most recently, LLeQA [23] introduced a

long-form dataset from Belgian legal consulting platforms, comprising 1,868 real-world questions and answers covering

diverse statutory domains, with average question and answer lengths of 15 and 264 words, respectively. Following this

trajectory, VLQA presents a great leap forward. It comprises 3,129 high-quality legal questions posed by Vietnamese

citizens, annotated and verified by legal professionals. Unlike prior Vietnamese datasets, which focus on narrow domains

or professional questions, VLQA is grounded in real-world, multi-domain inquiries. We envision VLQA as a foundational

resource for advancing reliable and practically applicable legal question-answering systems, thereby contributing to

narrowing the gap between legal knowledge and public accessibility.

3
The VLQA Dataset

This section presents the Vietnamese Legal Question Answering (VLQA) dataset, comprising expert-annotated 3,129

triplets of {question, articles, answer} and 59,636 articles across 27 domains in Vietnamese Laws, which address two

Manuscript submitted to ACM

<!-- page 5 -->
## Page 5

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
5

fundamental legal NLP tasks: legal article retrieval and legal question-answering. We also provide comprehensive

analyses in various aspects to offer statistical insights into the VLQA dataset.

3.1
Dataset Construction

The dataset is constructed through three meticulous steps. First, we construct an expansive article-based legal corpus

based on Vietnamese legislation. Then we collect and refine legal questions and their answers from legal consultation

forums that feature user-generated concerns. Data triplets are validated and annotated by law experts to improve the

accuracy and professionalism of the answers. Finally, VLQA is divided into three subsets: training, development, and

testing.

Phase 1

Phase 4

Training set

Preprocess &

Development set

## Vlqa

indexing
Article
corpus

{
law_id: ...
chapter: ...
section: ...
article: ...
}

Testing set

Law documents

Phase 3

Question

filtering

Reference
extraction

Expert
recuitment

Legal consultant

posts

Question-Answer-Article

triplets

Expert
annotation

Expert
verification
Annotated

dataset

Phase 2

Fig. 1. The detailed process of VLQA construction. This process involves four phases: article corpus collection (phase 1), questionanswer-article triplets collection (phase 2), expert verification (phase 3), and data splitting (phase 4).

3.1.1
Expansive article corpus collection. The Vietnamese legal system exhibits all the key characteristics of a civil law

jurisdiction, including the use of legal documents that comprehensively regulate specific areas of law, such as civil

rights or education. These documents serve as valuable resources for collecting laws across a wide range of subjects. In

our study, we consider 2,162 legal documents spanning 27 common domains within the Vietnamese legal framework, as

detailed in Table 5. In addition to extracting individual legal articles, we also capture the structural hierarchy of each

document (i.e., document, part, section, chapter), which helps provide context and an overview of article content. During

the collection process, we exclude documents with identical titles but different subjects to avoid ambiguity. During

pre-processing, we apply regular expressions to correct typographical errors and remove misplaced characters (e.g,

newlines, tabs). We also remove articles that were repealed by past laws but are still present in the source documents.

Finally, we construct a legal corpus consisting of 59,636 articles, organized according to a hierarchical structure. These

articles serve as the basic unit for the retrieval task.

3.1.2
Question-answer-article triplets collection. With the growing accessibility of online legal consultation platforms,

an increasing number of individuals are turning to these services for professional advice on legal matters. In this

study, we collect approximately 430,000 raw legal questions posted by laypersons across various domains, including

marriage, taxation, and employment, sourced from well-known legal advice websites in Vietnam. During the question

Manuscript submitted to ACM

<!-- page 6 -->
## Page 6

6
Tan-Minh Nguyen et al.

collection process, we identify and remove questions that reference entire legal documents, repealed articles, or refer to

articles not included in the corpus. We further group duplicated questions that share the same content but differ in

categorization tags. The question-answer pairs contain explicit textual mentions of legal provisions (e.g., “Article 5 of

the Civil Law 2015”, “Article 2 of this code”). We employ regular expression-based parsing to extract these references

and align them with their corresponding articles in the legal corpus. As the collected answers are human-generated,

there is a lack of a unified format in these references. Hence, we filter out questions that cannot extract relevant law

articles. Responses on legal consultation forums follow a recognizable structure, typically beginning with an analysis of

the question, followed by references to relevant legal articles, and concluding with a summarized answer. To exploit

these structured responses, we employ regular expressions to identify and extract relevant segments while filtering out

irrelevant content. To improve the consistency of the question-answer pairs, we use regular expressions and the SpaCy1

language detection package to filter out informal phrases, non-Vietnamese words, icons, and irrelevant characters from

the text. Misspelled and typographical errors are corrected using regular expressions.

3.1.3
Expert validation. Data annotation plays a critical role in improving the quality and readability of the dataset.

Thus, we employ a professional annotation team with five senior law students as annotators and an experienced legal

expert as a reviewer and supervisor. The data annotation process is carried out by law students, who are responsible

for validating and refining the collected answers as needed. Before the official annotation phase, they receive training

and detailed guidance from a legal reviewer to ensure consistency and accuracy. The final stage of quality assurance

is conducted by a legal expert, who reviews the annotated data, performs thorough proofreading, and rectifies any

remaining errors.

We develop a user-friendly and systematic annotation website for annotators using Streamlit API2, as presented

in Figure 2. Annotators are provided with the question, answer, and associated relevant law. They are required to

verify whether the current answer and relevant law are correct and complete. Each question-answer pair is annotated

independently by two annotators to reduce bias from an individual. Annotators are instructed to provide the following

information for each sample:

• Verify answer: Label whether the answer is True or False.

• Modify answer: Provide feedback on the answer. The annotator should provide the correct answer and specify

whether the raw answer is incomplete, excessive, etc.

• Verify relevant law: Label whether the relevant laws are True or False.

• Modify relevant law: This annotator should select the correct relevant laws.

• Feedback: The annotator should provide a detailed explanation or comment about the dataset if necessary. We

gather comments from annotators and the reviewer for further data processing.

Once the annotation task is completed, the quality of the annotated data is evaluated by the expert reviewer, as

presented in Table 3. During the review process, the reviewer will assess the data according to three standard aspects.

• Clearness: Whether the question is specific and well-formed to retrieve relevant laws.

• Validity: Whether the provided answer cites valid and current statutory articles. Any sample referencing repealed

or outdated legal documents is discarded.

• Fluency: Whether the answer is coherent and interpretable for laypersons, with grammatically correct and

logically connected sentences.

1https://spacy.io/universe/project/spacy_fastlang
2https://streamlit.io/

Manuscript submitted to ACM

<!-- page 7 -->
## Page 7

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
7

Annotators

Reviewer
Feedback

Navigation

Username

annotator_1

Question id

796
+-

Website API

VLQA Dataset

Question_id: 796
Question: If the employee does not take time off work when adopting
a child, how much will the one-time social insurance benefit be?
Answer: In case the employee adopts a child who is eligible for social
insurance leave but does not take time off, he/she will receive a onetime benefit for each child equal to 02 times the basic salary in the
month. Equivalent to 2,980,000 VND.
Relevant law:
- Article 31 of the Social Insurance Law
- Article 38 of the Social Insurance Law
- Article 11 Circular 59/2015/TT-BLDTBXH
- Article 2 of Decree 38/2019/ND-CP
- Article 3 of Decree 38/2019/ND-CP

Verify answer:

Modifty relevant law:
Verify relevant law:

Modifty answer:

Feedback:

Collected

triplets

Save

Annotation interface

Fig. 2. The interface of the data annotation framework for VLQA.

Table 3. Statistics of reviewer-verified data.

Count
Percentage
Exact match (answer and articles unchanged)
2321
74.18%
Expert-modified articles, answer unchanged
464
14.83%
Expert-modified answer, articles unchanged
119
3.8%
Both answer and articles modified by reviewer
225
7.19%
Total
3,129
100%

Data that does not meet the quality requirements will be revised or removed following the reviewer’s instructions.

Table 3 presents a detailed analysis of annotated outputs compared to reviewer-verified annotations for question

answering and article retrieval. A majority of samples (74.18%) demonstrate full agreement, where both the annotated

answer and relevant legal articles align with reviewer judgments. In 14.83% of cases, the legal reviewer retained the

answer but revised the supporting articles, implying that while the answers were valid, alternative legal justifications

were more appropriate or precise. Conversely, 3.80% of instances saw the legal basis unchanged, but the answer needs

correction, highlighting edge cases where subtle legal reasoning may have led to inaccurate decisions. Notably, 7.19%

of samples required changes to both the answer and supporting articles, as seen in Table 4. In this context, Decree

38/2019/ND-CP has been amended by the most recent legislative update, Decree 24/2023/ND-CP, which took effect on

July 1, 2023. As a result, the original answer of “1,490,000 VND/month” has been revised to “1,800,000 VND/month” to

reflect the updated legal provision.

Manuscript submitted to ACM

<!-- page 8 -->
## Page 8

8
Tan-Minh Nguyen et al.

Table 4. Example of both answer and article modified by the expert during the data review process, where repealed law articles lead
to an incorrect answer.

Original
Verified
Answer
Currently, the basic salary is 1,490,000
VND/month.
From July 1, 2023, the basic salary is
1,800,000 VND/month.
Relevant articles
Article 2 of Decree 38/2019/ND-CP
Article 3 of Decree 24/2023/ND-CP
Context
Article 2. Subjects of application
Article 3. Basic salary

Description

Collected QA data

Cleaned QA data

427,310
15,842
3,180
3,129

Annotated QA data

Verified QA data

Fig. 3. The number of samples in each processing step.

3.1.4
Data splitting. Finally, we construct an expert-annotated real-world legal QA dataset with 3,129 triplets of

{question, articles, answer}, as shown in Figure 3. The verified QA data is then partitioned into three subsets: training,

validation, and testing, with a ratio of 7:1:2.

3.2
Dataset Analysis

3.2.1
Overall Statistic. Table 1 reports a comprehensive comparison of VLQA and other LQA benchmarks on several

factors: number of words per textual input, number of questions, number of evidences (law articles), answer type,

covered domain, data source, and used languages. To the best of our knowledge, VLQA is the largest expert-annotated

real-world LQA dataset, with long-form answers verified by experts that cover any statutory domains. Its distinct

questions mirror real-world scenarios when laypeople seek legal consultants for advice. The significant size of the

article corpus also poses challenges in locating and extracting relevant information within a longer context, supporting

the development of strong and reliable legal AI systems. Figure 4 shows the length distribution of questions, answers,

and articles, along with the number of relevant articles per question, with a typical left-skewed pattern. Notably, the

maximum and average number of relevant articles per question are 9 and 1.33, respectively, highlighting the complexity

of VLQA.

The dataset summarized in Table 5 comprises a wide-ranging collection of legal articles that capture the structural

and thematic diversity of the Vietnamese legal system. The Administrative System domain is the most extensive,

encompassing 8,566 articles distributed across 1,381 chapters, reflecting its broad regulatory coverage and institutional

complexity. In contrast, specialized domains such as Intellectual Property and Securities contain fewer articles, 737 and

799, suggesting a narrower legislative focus and more concentrated regulatory frameworks. This variation highlights

the heterogeneity in legislative scope across different legal sectors.

3.2.2
Question Diversity. To investigate the diversity of VLQA, we examine the question from three perspectives:

question types, reasoning types, and question topics. First, we manually classified questions into 8 types: How, What,

Manuscript submitted to ACM

<!-- page 9 -->
## Page 9

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
9

250

5000

200

4000

150

3000

Frequency

100

Frequency

2000

50

1000

0

0

10
20
30
40
Number of words

0
250
500
750
1000 1250 1500 1750 2000
Number of Words

(a) Article length.

(b) Question length.

2352

600

2000

500

1500

400

300

1000

Frequency

Frequency

200

596

500

100

123

40
10
3
3
1
1

0

0

0
1
2
3
4
5
6
7
8
9
Number of Relevant Articles

0
250
500
750
1000
1250
1500
Number of words

(c) Answer length.

(d) Number of relevant articles per question.

Fig. 4. Data statistics of VLQA.

Binary, Which, When, Who, Where, Other, as shown in Table 6. Figure 5 shows that the “How” question accounts

for the highest proportion at 36%, followed by the “What” question at 27.1%. The types “Which”, “When”, “Who”, and

“Where” contribute a small proportion (together less than 9%).

Table 7 categorizes legal reasoning into four distinct types: word matching, concept understanding, logic, and

multi-article reading. Among these, semantic interpretation accounts for the majority of instances (59%), highlighting

the prevalence of questions that require an understanding of legal semantics, synonyms, antonyms, and deeper

interpretations. In contrast, the lexical matching category is characterized by a high lexical similarity without external

context. While this type facilitates easier retrieval, it represents the most surface-level form of reasoning. Questions in

this group often rely on direct phrase alignment rather than contextual understanding, making them more tractable for

retrieval-augmented models or those relying on keyword matching. The logical inference category, which comprises

approximately one-fifth of the data, involves binary reasoning such as Yes/No questions or conditional statements.

This type of reasoning requires models not only to identify relevant legal content but also to apply logical operations

or deductions based on that content. Finally, the multi-article reading type, accounting for about 25% of the dataset,

represents the most cognitively demanding form of reasoning. These questions require integrating and reconciling

Manuscript submitted to ACM

<!-- page 10 -->
## Page 10

10
Tan-Minh Nguyen et al.

Table 5. Statistical analysis of law articles in the VLQA.

Document Topic
Number of Chapters
Number of Sections
Number of Articles
Currency and Banking
366
494
2475
Labor and Wages
407
557
2440
Business
487
656
3816
Investment
260
383
2017
Commerce
651
937
4748
Administrative Violations
227
372
2372
Administrative System
1381
1784
8566
Urban Development
137
220
1122
Accounting and Auditing
68
120
658
Public Finance
310
404
1966
Taxes, Fees, and Charges
218
260
1278
Real Estate
213
326
1701
Import and Export
124
181
870
Information Technology
318
418
2012
Civil Rights
218
364
2218
Intellectual Property
73
102
737
Sports and Healthcare
406
568
2494
Insurance
193
268
1432
Transportation and Logistics
417
555
3017
Criminal Liability
207
244
2197
Litigation Procedure
230
300
2213
Legal Services
102
117
642
Education
356
419
1896
Securities
67
135
799
Culture and Society
255
331
1530
Natural Resources & Environment
404
581
2922
Other fields
221
313
1498
Total
8,316
11,409
59,636

information across multiple legal provisions or articles, often involving cross-referencing, and temporal reasoning (i.e.,

repealed law).

To assess the topic coverage of the VLQA dataset, we analyze the distribution of legal questions across different subject

areas, as illustrated in Figure 6. Topics are assigned based on the relevant legal articles associated with each question.

The Administrative System domain accounts for the largest share, comprising 14.67% of all questions, approximately

twice the proportion of questions in the Business category. In contrast, questions related to Intellectual Property, Import

and Export, and Securities represent the smallest proportions, each contributing less than 3% of the total dataset. This

distribution reflects the varying degrees of public engagement with different areas of law.

3.2.3
Question-article reference. Questions in the VLQA dataset may be associated with one or multiple relevant legal

articles. As shown in Figure 4d, 94% of the questions reference at most two articles, while the remaining 6% cite between

three and nine. These multi-article references often involve more complex legal reasoning or require supplemental

information to address repealed or cross-referenced provisions, which explains the higher number of associated articles.

Manuscript submitted to ACM

<!-- page 11 -->
## Page 11

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
11

1128

1000

849

800

676

600

Frequency

400

197

200

102
88
70

19

0

how

who

what

other

when

which

where

binary

Question Type

Fig. 5. Distribution of types of questions in VLQA.

Table 6. Descriptions and examples of different types of questions in VLQA.

Question Type
Description
Examples
How
Question concern about the method of doing
legal matters

How are means of transporting cash, valuable
assets and valuable papers regulated?
What
Question focuses on definitions, objects, concepts

Is an unnotarized civil contract valid?

What are the responsibilities of the driver and
service staff on the bus?
Binary
Question has a Yes/No or True/False answer
option.

In which cases must animal products be quarantined at the destination?

Which
Question involves choices, options, where
the answer is one or more options presented
within the legal ground.

When
Question regards a specific amount of time.
When is the deadline for returning the results
of the business registration certificate?
Who
Question identifies an organization or individual.

How much is the fine for installing a power
source for a karaoke bar without permission?

Who has the authority to issue a certificate of
operation for a driving test center?
Where
Question related to a location or position.
Where should a business with many branches
file a bankruptcy petition?
Other
Question concerns about how many, how
much, or content that are not categorized in
the above types

4
Models

We now describe the baseline models, ranging from traditional methods to advanced models for legal article retrieval

(Section 4.1) and question-answering tasks (Section 4.2).

Manuscript submitted to ACM

<!-- page 12 -->
## Page 12

12
Tan-Minh Nguyen et al.

Table 7. Distribution and examples of different reasoning types of questions in VLQA. One question may require multiple reasoning
abilities, so the sum of percentages is over 100%.

Reasoning Type
Percentage
Examples
Lexical Matching
41%
Question: How are working relationships regulated in handling incidents of the national power system?
Answer: Working relationships in handling incidents of the national
power system are regulated in [...]
Article 14. Working relationships in handling incidents
Semantic Interpretation
59%
Question: How many hours does each regular vocational training
session last?
Answer: When you participate in a regular vocational training program,
the maximum study time per session is 05 (five) hours and the maximum
study time in a day is 08 (eight) hours
Article 9. Training time and plan 1. Training time for regular training
programs specified in [...]
Logical Inference
22%
Question: Do I need to make a customs declaration when exporting
software via electronic means?
Answer: If your establishment conducts software export business via
electronic means, it does not need to make a customs declaration.
Article 16. Conditions for deduction and refund of input tax on exported goods and services
Multi-Article Reading
25%
Question: If the employee does not take time off work when adopting
a child, how much will the one-time social insurance benefit be?
Answer: In case the employee adopts a child who is eligible for social
insurance leave but does not take time off, he/she will receive a one-time
benefit for each child equal to 02 times the basic salary at that month
Article 31. Procedures for implementing the regime for employees who
are not eligible for pension and have not reached the age of receiving
social pension benefits
Article 38. Rate of compulsory social insurance and voluntary social
insurance contributions

4.1
Task 1: Legal Article Retrieval

Mathematically, given a question qand a legal corpus A, the retrieval system R : (q, A) →F is a function that outputs

top−kcandidate articles C = {ci}k
i=1 ⊂A that is relevant to the question q. These articles are ranked by order of

relevance and then selected by different strategies. The following section presents retrieval models used as benchmarks

for this task.

4.1.1
Sparse Retrieval Models: Traditionally, sparse retrieval models have been essential for information retrieval due

to their efficiency in handling large-scale data. The score for a sequence can be computed by summing or averaging

the weights of its words. Following the same mechanism, BM25 [35] is a probabilistic model based on the occurrence

frequency of query terms in documents. The relevance score of a query qand legal article ais calculated as follows:

IDF (ti) · TF(ti,d) · (k1 + 1)

|q|
∑︁

BM25(q,a) =

i=1

TF(ti,a) + k1 ·

1 −b+ b·
|a|
avgdl

(1)

Manuscript submitted to ACM

<!-- page 13 -->
## Page 13

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
13

Administrative system

Business

Commerce

Labor and wages

Civil rights

Administrative violations

Criminal liability

Investment

Transportation and logistics

Natural resources and environment

Information technology

Currency and banking

Other fields

Insurance

Topic

Education

Litigation procedure

Real estate

Public finance

Sports and healthcare

Culture and society

Urban development

Accounting and auditing

Taxes, fees, and charges

Legal services

Securities

Import and export

Intellectual property

0
100
200
300
400
Frequency

Fig. 6. Distribution of questions by law category in VLQA.

where TF(ti,a) presents the term frequency of tiin the article a, IDF(ti) represents inverse document frequency, |q|

and |a| is the length of query qand article a, respectively, avgdlis the average length of all articles in the corpus.

k1 ∈R+,b∈[0, 1] are free hyperparameters that could be tuned on the development set. We compute the relevance

score of each question to all articles in the corpus using BM25 and return top−kmost relevant articles to the query q.

Another sparse retrieval approach is applying Doc2Vec [17] to produce vector representations for documents.

Following this method, we generate sparse vector representations for query qand article ausing fastText [2]. A

similarity scoring function is then applied to compute the relevance score of a question-answer pair. Similarly to BM25,

we also return top−kthe most relevant articles to the query q.

4.1.2
Dense Retrieval Models.

Zero-shot Retrieval Approach. Despite their promises, sparse retrieval models have shown limited success in infor-

mation retrieval [20, 44]. Reimers and Gurevych [34] proposed Sentence-BERT, a siamese architecture for deriving

semantically meaningful sentence embeddings. This bi-encoder network has been applied successfully in various

tasks such as textual entailment, question answering, and information retrieval. Therefore, we apply the bi-encoder

architecture to perform legal article retrieval, where the question and article are encoded independently into dense

Manuscript submitted to ACM

<!-- page 14 -->
## Page 14

14
Tan-Minh Nguyen et al.

Training phase

Label

Question

Article
Dense Encoders
Score

Learning objective

Inference phase

Article
corpus

Candidate

Candidate

Fine-tuned Dense

articles
Candidate

articles
Candidate

articles
Candidate

articles
Retrieved

articles
Canddiate

Retrieval Model
Sparse Retrieval

articles

Model
Question

articles

Fig. 7. Supervised learning framework for the legal article retrieval task in VLQA.

vectors. The similarity score between these vectors computes the relevance of the question-article pair. Mathematically,

the bi-encoder method is formulated as follows:

Relevance(q,a) = f(φ(q),ψ(a))
(2)

where φandψare functions, or encoders, i.e, BERT [9], BGE [6], mapping question qand article ato their representation

spaces with dimensional size d, i.e., 768. Function f: Rd× Rd→R indicates a similarity function such as dot product

or cosine score.

Supervised learning Approach: Thereafter, we introduce a two-phase framework based on a lexical retrieval model

and a fine-tuned cross-encoder architecture, as shown in Figure 7. The lexical model serves as a pre-ranking step

for the latter model. Let the training set be T = {⟨q,a,y⟩i}N
i=1, where article a∈{A+ ∪A−} with A+ is the set of

relevant (positive) articles and A−indicates the set of negative articles derived from top−koutputs of the previous

phase, y∈{0, 1} is the label, and Npresents number of samples in the training set. Since following the cross-encoder

architecture, we optimize the retriever with a binary cross-entropy loss, as below:

N
∑︁

Lbce(q,a,y) = −1

N

i=1
yilog(φ(q,a)i) + (1 −yi) log(1 −φ(q,a)i)
(3)

where φ(q,a) is an encoder mapping a pair of qand ato the dimensional space, yitakes the value 1 if article aishould

be labeled as a relevant article, otherwise 0.

4.2
Legal Question Answering

For the legal question answering task, the input contains a pair of legal question qand top−kcandidate articles

A = {ai}k
i=1. The system aims to generate a span of text S = {s1,s2, . . . ,sn} that can address or answer the question. We

tackle this task using two different approaches: extractive and generative models. Extractive models cut short phrases

from legal articles to serve as answers, preventing models from generating nonsense and new words. Meanwhile,

generative models learn a predictor function f(q, A) →S to generate a short and concise answer, which can be

Manuscript submitted to ACM

<!-- page 15 -->
## Page 15

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
15

formulated as a conditional text generation problem. In this section, we investigate two learning scenarios: supervised

training models and the in-context learning ability of LLMs [31].

4.2.1
Supervised learning QA models.

Fine-tuned Extractive Models: Extractive QA models identify specific words and phrases in legal texts to generate

answers. Therefore, these models could not be trained directly on the gold-label dataset created by legal experts. The

primary reason is that the answers in the gold-label dataset may not directly map to the exact wording or phrasing

in the legal articles. To address this challenge, we construct a silver-label dataset. This dataset will consist of new

answers, denoted as S′, which are extracted directly from the legal articles instead of human-generated answers in the

gold-label dataset. Figure 8 presents the construction steps of the silver-label dataset and training extractive models.

Legal articles are segmented into sentences, denoted as a′ = {a′
i}L
i=1 using Python-based tools. Each sentence is then

mapped to the gold-label answer to determine which sentence in legal articles is the answer. Finally, the selected

sentences are combined to form a silver answer. Different variants of BERT are employed in this approach. The training

set of BERT-based models is a set of triplets T = {⟨q,a′,y⟩i}N
i=1 where y∈{0, 1} is the label, Nis the number of samples.

The output is the probability of a sentence being included in the answer, computed as follows:

Hcls= φ(q,ai)
(4)

Plabel=1(q,a) = softmax(Hcls∗Wf)
(5)

where Hcls∈Rdis the final vector presentation of the pair (q,al) produced by a cross-encoder model φ, Wf∈Rd×2 is

the weight matrix of the final fully connected layer, and softmaxis an activation function. The model is trained using

the cross-entropy loss between the model’s logits and target.

2
∑︁

Lce(q,a,y) = −

c=1
log
exp(s(q,a)c)
Í2
j=1 exp(s(q,a)j)
y
(6)

Fine-tuned Generative Models: For the generative approach, we utilize two recent Vietnamese pre-trained models

ViT5 [29] and BARTpho [39]. ViT5 is an encoder-decoder model for the Vietnamese language based on T5-style

self-supervised learning [32]. BARTPho is a pre-trained sequence-to-sequence model for Vietnamese based on the

pretraining scheme of the denoising autoencoder BART [18]. Both models have the same input size, which is 1024

tokens. Formally, given a training sample (q, A, S) where S = {s1,s2, . . . ,sn} is the answer or target output, we optimized

parameters of generative models using a cross-entropy loss function of generating the target answer conditioned on

the input context.

L(q, A, S) = −log P(S | q, A)

n
Ö

= −log

t=1
P(st| q, A,s<t)
(7)

4.2.2
In-context learning. LLMs have achieved state-of-the-art performance across various NLP downstream tasks,

demonstrating strong capabilities in acquiring general knowledge and following task-specific instructions [4]. In this

study, we evaluate the performance of several recent LLMs, including Qwen2.5, GPT-4o, and DeepSeek-V3, via the

in-context learning method. Specifically, we investigate two widely adopted prompting settings: zero-shot and few-shot

learning.

Manuscript submitted to ACM

<!-- page 16 -->
## Page 16

16
Tan-Minh Nguyen et al.

Training phase

Extractive label

0

Gold
label

1

sent1
sent2

...

Candidate

articles
Candidate

0

sentn

articles
Relevant

Sentence
Segmentation

articles

Supervised

Question

Learning

Inference phase

Question

Extractive

Fine-tuned
Extractive Model

Answer

Candidate

articles
Candidate

articles
Relevant

articles

Fig. 8. An extractive QA framework for the legal question answering task in VLQA.

Zero-shot prompting. LLMs learn to answer the legal question directly based on the input articles via their in-context

learning capability. The input template inputprovided to the model is formulated as

input= [inst, A,q]
(8)

where instmeaning provided instruction, qis the legal question and A is the set of top−krelevant articles determined

by the retriever.

Few-shot prompting. In few-shot learning, models are provided with ground-truth examples drawn from the develop-

ment set to help guide their understanding of the task. These examples, which serve as demonstrations for the response

format and correct reasoning paths, can be included within the model’s context window. Thus, the input template for

few-shot can be defined as follows:

input= [inst, [qi, Ai, Si]m
i=1, A,q]
(9)

where Siis the annotated answer of the example question qi, and mindicates the number of examples for few-shot, and

here we set m= 2.

5
## Experiments

We now benchmark state-of-the-art methods on the VLQA test set, focusing on three key aspects: retrieval perfor-

mance, answer quality, and factual accuracy. We employ both automatic metrics and human evaluations to provide a

comprehensive assessment of the baseline models’ performance across these dimensions.

5.1
Evaluation Measures

5.1.1
Automatic evaluation: We examine the performance of retrieval models on six automatic metrics, including

recall@k, precision@k, F2@k, mean average precision (MAP@k), and mean reciprocal rank (MRR@k), normalized

discounted cumulative gain (NDCG@k). The objective of legal document retrievers is to retrieve as many relevant

Manuscript submitted to ACM

<!-- page 17 -->
## Page 17

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
17

articles as possible within the top-kresults. To evaluate retrieval effectiveness, we primarily use the recall score, defined

as the ratio of correctly retrieved articles to the total number of relevant articles for a given question. However, recall

alone may not fully capture retrieval quality, as increasing kinherently boosts recall. To address this limitation, we also

report the precision score, which measures the proportion of correctly retrieved articles among all retrieved articles.

Finally, we include the F-score, the harmonic mean of precision and recall, to provide a balanced evaluation of retrieval

performance. The F-score is calculated as follows:

Fβ= (1 + β2) ×
precision × recall
(β2 × precision) + recall
(10)

In this work, we utilize the F2 score, which means β= 2, assigning weights to recall higher than precision.

To evaluate our question-answering system automatically, we employ both ROUGE [19] and BERTScore [45]. ROUGE

measures the overlap of n-grams between the generated and reference texts; in this study, we report ROUGE-1, ROUGE-2,

and ROUGE-L to capture unigram recall, bigram recall, and longest-common-subsequence performance, respectively.

While these lexical overlap metrics are widely used in summarization, they often underperform on open-ended QA tasks

in the legal domain, where semantically equivalent but lexically divergent spans abound [15, 43]. To address this, we

also report BERTScore, which computes the similarity between candidate and reference sentences in a high-dimensional

embedding space of a pre-trained transformer. Prior work has demonstrated that BERTScore correlates more closely

with human judgments at the sentence level, making it especially suitable for assessing the nuanced, context-sensitive

answers typical of legal QA [45].

Human evaluation: Evaluating legal question-answering systems is inherently multifaceted, demanding not only

automatic metrics but also expert judgment to assess factual accuracy and answer completeness. Accordingly, beyond

reporting ROUGE and BERTScore, we engaged qualified legal professionals to review model outputs, flagging errors

of fact, omission, and misinterpretation. Their assessments enabled us to categorize common failure modes, such as

misapplication of legal terms and redundant pieces of information, to derive meaningful insights into the strengths and

## limitations of LLMs in legal QA.

5.2
Experimental Setup

This section presents detailed experimental configurations in two tasks: legal article retrieval and question answering.

## Experiments are conducted on an NVIDIA A100 GPU with 40GB VRAM, using PyTorch library.

5.2.1
Retrieval models. The recall score is reported at k= [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000] to provide a compre-

hensive analysis of the baseline. Other retrieval metrics are computed at k= 2. Hyperparameters of BM25 are set as

k1 = 1.2,b= 0.75. For the zero-shot retrieval approach, we apply pre-trained checkpoints of a Vietnamese SBERT3

and BGE-m34. For the supervised learning approach, mBERT5 and BGE-reranker6 are optimized for 5 epochs using

the Adam optimizer [14] with an initial learning rate of 2e−5, batch size of 32, number of negative articles |A−| = 5.

The maximum sequence length of mBERT and BGE-rerank is 512 and 1024 tokens, respectively. The article pool of

supervised retrievers is reduced from all articles to the top 200 articles derived from BM25. The evaluation metrics used

to assess the retrieval performance are Recall@k, Precision@k, F2@k, MAP@k, MRR@k, and NDCG@k.

3https://huggingface.co/keepitreal/vietnamese-sbert
4https://huggingface.co/BAAI/bge-m3
5google-bert/bert-base-multilingual-cased
6https://huggingface.co/BAAI/bge-reranker-v2-m3

Manuscript submitted to ACM

<!-- page 18 -->
## Page 18

18
Tan-Minh Nguyen et al.

5.2.2
Question-answering models. Evaluation metrics for this task are ROUGE-1, ROUGE2, ROUGE-L [19], BERTScore

[45], and expert evaluation. For extractive QA models, we fine-tune the following models: mBERT-base [9], LEGAL-

BERT-base[3], RoBERTa-base [7], PhoBERT-base [27], and ViDeBERTa-base [38] on the silver training set for 5 epochs,

using the Adam optimizer, initial learning rate of 2e−5, batch size of 32. The maximum sequence length of these models

is 512 tokens. Therefore, we perform splitting for sequences longer than the context window into multiple input features.

For generative QA models, we employ ViT5-base and BARTpho-word-base for sequence-to-sequence QA systems.

These models are fine-tuned for 5 epochs, using Adam optimizer, with an initial learning rate of 2e−5, batch size of 4,

and maximum output tokens of 1024. Both models have a maximum input sequence of 1024 tokens. Before fine-tuning

BARTpho, we perform word segmentation using VnCoreNLP [40]. During the inference phase, we use the greedy

decoding setting for these generative models to ensure consistency for later evaluation.

For the in-context learning setup, we evaluate a diverse set of both open-weight and commercial large language

models. Our open-weight experiments include Qwen2.5-7B-Instruct and Qwen2.5-14B-Instruct, each supporting a

context window of 32,768 tokens, four times that of the Llama series, such as Meta Llama3-8B-Instruct and Llama3.1-

8B-Instruct. All open-weight models are hosted locally using the vLLM framework for high-throughput inference [16].

In parallel, we benchmark commercial LLMs (GPT-4o, GPT-4o-mini, and DeepSeek-V3) via their respective APIs. We

also apply a greedy decoding setting to ensure consistency for later evaluation. The instruction prompts for in-context

learning are shown in Appendix A. The zero-shot instruction for LLMs is constructed similarly, without containing

example information.

6
## Results

We now report the detailed results of state-of-the-art retrieval and legal question-answering methods on the VLQA

test set. In addition to quantitative evaluation using established automatic metrics, we perform a meticulous manual

analysis to gain deeper insights into the qualitative aspects of LLMs’ performance, particularly their reasoning ability,

and linguistic coherence in legal contexts.

6.1
Legal Article Retrieval

Table 8 presents the recall performance of both sparse and dense retrieval models under zero-shot settings. Among

all models, BGE-m3 demonstrates a clear advantage, significantly outperforming other baselines. This performance

likely stems from its use of advanced training methodologies and access to large-scale training data. BM25 continues

to serve as a robust baseline for domain-specific retrieval tasks, offering competitive recall scores alongside high

computational efficiency. In contrast, bi-encoder models using fastText and SBERT show poor results when applied

without task-specific fine-tuning. This observation is consistent with prior findings by Reimers and Gurevych [34],

emphasizing the limitations of using pre-trained embeddings in domain-specific retrieval tasks without adaptation.

These findings underscore the potential of recent instruction-tuned dense retrieval models like BGE-m3 in addressing

real-world legal tasks. We present a comprehensive evaluation of diverse retrieval methods under both zero-shot and

supervised settings, focusing on top-2 returned articles, as illustrated in Figure 9. Our results show that the fine-tuned

mBERT dense retriever, trained on 2.1k in-domain VLQA samples, substantially outperforms strong zero-shot baselines,

underscoring the critical importance of domain adaptation for effective legal information retrieval. However, all models

show precision scores smaller than 0.40, indicating that less than half of the retrieved articles are relevant, on average.

These results suggest a substantial room for enhancing the performance of retrievers in terms of accuracy.

Manuscript submitted to ACM

<!-- page 19 -->
## Page 19

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
19

Table 8. Recall scores of retrieval approaches on the test set in the zero-shot setting.

Model
R@1
R@2
R@5
R@10
R@20
R@50
R@100
R@200
R@500
R@1000
fastText
0.1380
0.2281
0.3310
0.4044
0.4781
0.5446
0.6006
0.6713
0.7475
0.7986
## Sbert
0.1274
0.1733
0.2841
0.3579
0.4476
0.5695
0.6518
0.7325
0.8100
0.8522
BM25
0.2670
0.3835
0.5221
0.6139
0.6928
0.7678
0.8232
0.8651
0.9113
0.9318
BGE-m3
0.4323
0.5442
0.6928
0.7814
0.8449
0.9099
0.9348
0.9610
0.9691
0.9800

Table 9. Retrieval results of unsupervised and supervised models on the test set.

Model
Precision@2
Recall@2
F2@2
## Map@2
## Mrr@2
## Ndcg@2
One-stage retrievers
## Sbert
0.1045
0.1733
0.1531
0.1808
0.1794
0.1883
fastText
0.1348
0.2281
0.2003
0.2139
0.2153
0.2313
BM25
0.2265
0.3835
0.3368
0.3278
0.3780
0.4017
BGE-m3
0.3222
0.5442
0.4783
0.4921
0.5654
0.5925
Two-stage retrievers
BGE-rerank
0.3437
0.5845
0.5127
0.5504
0.6467
0.5869
mBERT-ft
0.3740
0.6257
0.5515
0.5757
0.6675
0.6179

6.2
Legal Question Answering

Table 10 presents the evaluation results of both extractive and generative models on the VLQA test set using automated

metrics, including ROUGE and BERTScore. As discussed in Section 4.2, we assess the models’ ability to generate accurate

and contextually appropriate legal answers. Overall, extractive models tend to outperform generative models on lexical

overlap metrics (ROUGE-1 and ROUGE-2), which measure word-level similarity with reference answers, indicating their

strong capability in capturing surface-level content overlap. However, generative models excel in contextual semantic

similarity, as shown by higher BERTScore. Notably, LEGAL-BERT, despite being pre-trained on legal-domain data and

fine-tuned on the VLQA training set, performs the worst across all metrics. This suggests the importance of language

understanding in addressing domain-specific downstream tasks.

Table 10. Evaluation results of extractive and generative models on VLQA legal question answering.

Model
## Rouge-1
## Rouge-2
## Rouge-L
BERTScore
Extractive models
## Legal-Bert
0.4528
0.4235
0.2271
0.6549
ViDeBERTa
0.5065
0.4754
0.2530
0.7104
mBERT
0.5114
0.4786
0.2561
0.7090
XLM-RoBERTa
0.5187
0.4872
0.2617
0.7314
PhoBERT
0.5423
0.5088
0.2683
0.7304
Generative models
ViT5
0.4332
0.3198
0.3210
0.7666
BARTpho
0.4695
0.3827
0.3318
0.7872

Table 11 presents the performance of recent open-weight and commercial LLMs on the VLQA legal question-answering

task under both zero-shot and two-shot prompt settings. Among all models evaluated, GPT-4o-mini consistently achieves

the highest scores across all metrics and settings, demonstrating its strong generalization capabilities in complex legal

QA tasks. Notably, Qwen2.5-14B stands out among open-weight models, highlighting the strength of the Qwen family

Manuscript submitted to ACM

<!-- page 20 -->
## Page 20

20
Tan-Minh Nguyen et al.

Table 11. Performances of recent open-weight and commercial LLMs on VLQA legal question answering.

Model
## Rouge-1
## Rouge-2
## Rouge-L
BERTScore
0-shot
2-shot
0-shot
2-shot
0-shot
2-shot
0-shot
2-shot
Llama3.1-8B-Instruct
0.4384
0.4313
0.3709
0.3681
0.3807
0.3779
0.7431
0.7414
Qwen2.5-7B-Instruct
0.4988
0.4854
0.4190
0.4102
0.4250
0.4153
0.7263
0.7231
Llama3-8B-Instruct
0.5720
0.5698
0.4967
0.4966
0.5007
0.5005
0.7745
0.7739
Qwen2.5-14B-Insutrct
0.6017
0.5995
0.5138
0.5118
0.5197
0.5179
0.7614
0.7613
DeepSeek-V3
0.6704
0.6809
0.5307
0.5631
0.5165
0.5567
0.7769
0.8022
GPT-4o
0.6824
0.7040
0.5917
0.5993
0.5979
0.5912
0.8296
0.8233
GPT-4o-mini
0.6975
0.7137
0.6011
0.6219
0.6001
0.6192
0.8314
0.8339

Table 12. Performance of recent LLMs on different types of questions under two-shot prompting setting.

Reasoning Type
Qwen2.5-14B-Instruct
GPT-4o-mini
## Rouge-1
## Rouge-2
## Rouge-L
BERTScore
## Rouge-1
## Rouge-2
## Rouge-L
BERTScore
Lexical Matching
0.6520
0.5796
0.5811
0.7826
0.7709
0.7007
0.6983
0.8592
Multi-Article Reading
0.6211
0.5210
0.5165
0.7754
0.6857
0.5744
0.5650
0.8154
Semantic Interpretation
0.5579
0.4581
0.4679
0.7445
0.6684
0.5595
0.5566
0.8138
Logical Inference
0.4835
0.3605
0.3772
0.7242
0.5619
0.4389
0.4460
0.7882
All questions
0.5995
0.5118
0.5179
0.7613
0.7137
0.6219
0.6192
0.8339

Table 13. Qualitative analysis of LLMs’ responses on 100 randomly selected samples from the test set.

Error Type
Description
PhoBERT
Qwen2.5-14B
GPT-4o-mini
Syntactic errors
Errors in answer’s format, languages
12
40
0
Semantical errors
Redundant answer
11
2
2
Incomplete answer
22
8
6
Logical incorrect
0
2
5
Total # errors
45
52
13

in handling Vietnamese legal text. An important observation is that two-shot prompting yields mixed results: while

it enhances performance in larger models such as GPT-4o and DeepSeek-V3, it can degrade performance in smaller

LLMs (i.e., models with fewer than 14 billion parameters). This decline may stem from input length limitations and the

reduced intrinsic memory capacity of smaller models, which struggle to effectively leverage few-shot examples. Finally,

it is noteworthy that fine-tuned BARTpho, despite being substantially smaller, achieves performance comparable to

Llama3.1-8B, bolstering the effectiveness of domain adaptation in addressing legal downstream tasks.

Table 12 presents a detailed evaluation of recent LLMs across various question types under a two-shot prompting

setting, aiming to assess their legal reasoning capabilities. Overall, both Qwen2.5-14B-Instruct and GPT-4o-mini achieve

the highest scores on lexical matching questions, which primarily require surface-level similarity detection. However,

their performance progressively declines on more reasoning-intensive tasks such as semantic interpretation and logical

inference, highlighting limitations in handling complex domain-specific questions. These findings underscore the need

for further research into domain adaptation techniques and the enhancement of reasoning capabilities in LLMs for

legal applications.

Manuscript submitted to ACM

<!-- page 21 -->
## Page 21

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
21

6.3
Qualitative Analysis

To better understand the strengths and limitations of QA methods, including an extractive model and LLMs, we conduct

a detailed manual analysis of 100 randomly selected samples from the test set, as shown in Table 13. Each output

is carefully evaluated across two key dimensions: syntactic errors, referring to formatting issues or the presence of

non-Unicode characters; and semantic errors, where the answer is fluent and natural but logically incorrect or lacks

critical information. Overall, answers generated by LLMs tend to be shorter than the gold answers. Specifically, the

average lengths of responses from Qwen2.5 and GPT-4o-mini are 159 and 172 words, respectively, compared to an

average of 198 words for gold answers. This discrepancy helps explain why many of the semantic errors observed in

LLM outputs come from incomplete answers. Regarding the performance of GPT-4o-mini, it demonstrates notable

strengths in producing coherent, human-like answers. However, most of the generated outputs are incomplete or

logically incorrect, particularly in handling logical inference questions. We also observe that GPT-4o-mini tends to

replicate entire article texts instead of effectively addressing the given legal question. Another noteworthy finding is

that, despite achieving stronger performance on automatic metrics, Qwen2.5-14B shows lower accuracy than PhoBERT

in human evaluations. Among its incorrect outputs, 77% come from syntactic errors, including nonsensical phrasing

or non-Unicode characters. This highlights the limitations of smaller LLMs in handling complex, long-form legal QA

tasks. Finally, while LLMs can generate detailed answers based on provided facts and conditions, they might contain

inaccurate or hallucinated elements, ultimately leading to unreliable conclusions, as reported in Appendix B.

7
Conclusions

In this work, we introduce VLQA, a comprehensive and high-quality dataset designed for the Vietnamese legal domain.

As part of a broader effort to bridge the gap between the public and legal knowledge, VLQA provides a solid foundation

for the development and evaluation of reliable models in legal downstream tasks. We benchmark a range of state-of-

the-art retrieval and question-answering approaches, evaluated through both automated metrics and human review, to

demonstrate the dataset’s utility and highlight areas for future improvement. Looking ahead, we aim to develop a robust

end-to-end framework capable of handling lengthy statutory texts, complex legal queries, and real-world application

needs. We hope that VLQA will inspire further research into practical and trustworthy legal question-answering systems,

ultimately contributing to equal access to the law for all.

## Acknowledgments

We would like to express our appreciation to the data collection team from the University of Engineering and Technology,

Vietnam National University, Hanoi. We also extend our heartfelt thanks to the data annotation team from the University

of Law, Vietnam National University, Hanoi, for their valuable contribution to this work.

## References

[1] Deepa Anand and Rupali Wagh. 2022. Effective deep learning approaches for summarization of legal texts. Journal of King Saud University-Computer
and Information Sciences 34, 5 (2022), 2141–2150.
[2] Piotr Bojanowski, Edouard Grave, Armand Joulin, and Tomas Mikolov. 2017.
Enriching Word Vectors with Subword Information.
arXiv:1607.04606 [cs.CL]
[3] Ilias Chalkidis, Manos Fergadiotis, Prodromos Malakasiotis, Nikolaos Aletras, and Ion Androutsopoulos. 2020. LEGAL-BERT: The Muppets straight
out of Law School. In Findings of the Association for Computational Linguistics: EMNLP 2020, Trevor Cohn, Yulan He, and Yang Liu (Eds.). Association
for Computational Linguistics, Online, 2898–2904. https://doi.org/10.18653/v1/2020.findings-emnlp.261
[4] Yupeng Chang, Xu Wang, Jindong Wang, Yuan Wu, Linyi Yang, Kaijie Zhu, Hao Chen, Xiaoyuan Yi, Cunxiang Wang, Yidong Wang, Wei Ye, Yue
Zhang, Yi Chang, Philip S. Yu, Qiang Yang, and Xing Xie. 2024. A Survey on Evaluation of Large Language Models. ACM Trans. Intell. Syst. Technol.

Manuscript submitted to ACM

<!-- page 22 -->
## Page 22

22
Tan-Minh Nguyen et al.

15, 3, Article 39 (mar 2024), 45 pages. https://doi.org/10.1145/3641289
[5] Andong Chen, Feng Yao, Xinyan Zhao, Yating Zhang, Changlong Sun, Yun Liu, and Weixing Shen. 2023. EQUALS: A Real-world Dataset for Legal
Question Answering via Reading Chinese Laws. In Proceedings of the Nineteenth International Conference on Artificial Intelligence and Law (Braga,
Portugal) (ICAIL ’23). Association for Computing Machinery, New York, NY, USA, 71–80. https://doi.org/10.1145/3594536.3595159
[6] Jianlyu Chen, Shitao Xiao, Peitian Zhang, Kun Luo, Defu Lian, and Zheng Liu. 2024. M3-Embedding: Multi-Linguality, Multi-Functionality,
Multi-Granularity Text Embeddings Through Self-Knowledge Distillation. In Findings of the Association for Computational Linguistics: ACL 2024,
Lun-Wei Ku, Andre Martins, and Vivek Srikumar (Eds.). Association for Computational Linguistics, Bangkok, Thailand, 2318–2335.
https:
//doi.org/10.18653/v1/2024.findings-acl.137
[7] Alexis Conneau, Kartikay Khandelwal, Naman Goyal, Vishrav Chaudhary, Guillaume Wenzek, Francisco Guzmán, Edouard Grave, Myle Ott, Luke
Zettlemoyer, and Veselin Stoyanov. 2020. Unsupervised Cross-lingual Representation Learning at Scale. In Proceedings of the 58th Annual Meeting of
the Association for Computational Linguistics, Dan Jurafsky, Joyce Chai, Natalie Schluter, and Joel Tetreault (Eds.). Association for Computational
Linguistics, Online, 8440–8451. https://doi.org/10.18653/v1/2020.acl-main.747
[8] Diego de Vargas Feijó and Viviane Pereira Moreira. 2018. Rulingbr: A summarization dataset for legal texts. In International Conference on
Computational Processing of the Portuguese Language. Springer, 255–264.
[9] Jacob Devlin, Ming-Wei Chang, Kenton Lee, and Kristina Toutanova. 2019. BERT: Pre-training of Deep Bidirectional Transformers for Language
Understanding. In Proceedings of the 2019 Conference of the North American Chapter of the Association for Computational Linguistics: Human Language
Technologies, Volume 1 (Long and Short Papers), Jill Burstein, Christy Doran, and Thamar Solorio (Eds.). Association for Computational Linguistics,
Minneapolis, Minnesota, 4171–4186. https://doi.org/10.18653/v1/N19-1423
[10] Xingyi Duan, Baoxin Wang, Ziyue Wang, Wentao Ma, Yiming Cui, Dayong Wu, Shijin Wang, Ting Liu, Tianxiang Huo, Zhen Hu, et al. 2019. Cjrc: A
reliable human-annotated benchmark dataset for chinese judicial reading comprehension. In Chinese Computational Linguistics: 18th China National
Conference, CCL 2019, Kunming, China, October 18–20, 2019, Proceedings 18. Springer, 439–451.
[11] Randy Goebel, Yoshinobu Kano, Mi-Young Kim, Juliano Rabelo, Ken Satoh, and Masaharu Yoshioka. 2024. Overview of Benchmark Datasets and
## Methods for the Legal Information Extraction/Entailment Competition (COLIEE) 2024. In New Frontiers in Artificial Intelligence: JSAI International
Symposium on Artificial Intelligence, JSAI-IsAI 2024, Hamamatsu, Japan, May 28–29, 2024, Proceedings (Hamamatsu, Japan). Springer-Verlag, Berlin,
Heidelberg, 109–124. https://doi.org/10.1007/978-981-97-3076-6_8
[12] Dan Hendrycks, Collin Burns, Anya Chen, and Spencer Ball. 2021. CUAD: An Expert-Annotated NLP Dataset for Legal Contract Review. NeurIPS
(2021).
[13] Ambedkar Kanapala, Sukomal Pal, and Rajendra Pamula. 2019. Text summarization from legal documents: a survey. Artificial Intelligence Review 51
(2019), 371–402.
[14] Diederik P. Kingma and Jimmy Ba. 2017. Adam: A Method for Stochastic Optimization. arXiv:1412.6980 [cs.LG] https://arxiv.org/abs/1412.6980
[15] Kalpesh Krishna, Aurko Roy, and Mohit Iyyer. 2021. Hurdles to Progress in Long-form Question Answering. In Proceedings of the 2021 Conference of
the North American Chapter of the Association for Computational Linguistics: Human Language Technologies, Kristina Toutanova, Anna Rumshisky,
Luke Zettlemoyer, Dilek Hakkani-Tur, Iz Beltagy, Steven Bethard, Ryan Cotterell, Tanmoy Chakraborty, and Yichao Zhou (Eds.). Association for
Computational Linguistics, Online, 4940–4957. https://doi.org/10.18653/v1/2021.naacl-main.393
[16] Woosuk Kwon, Zhuohan Li, Siyuan Zhuang, Ying Sheng, Lianmin Zheng, Cody Hao Yu, Joseph E. Gonzalez, Hao Zhang, and Ion Stoica. 2023.
Efficient Memory Management for Large Language Model Serving with PagedAttention. In Proceedings of the ACM SIGOPS 29th Symposium on
Operating Systems Principles.
[17] Quoc Le and Tomas Mikolov. 2014. Distributed Representations of Sentences and Documents. In Proceedings of the 31st International Conference
on Machine Learning (Proceedings of Machine Learning Research, Vol. 32), Eric P. Xing and Tony Jebara (Eds.). PMLR, Bejing, China, 1188–1196.
https://proceedings.mlr.press/v32/le14.html
[18] Mike Lewis, Yinhan Liu, Naman Goyal, Marjan Ghazvininejad, Abdelrahman Mohamed, Omer Levy, Veselin Stoyanov, and Luke Zettlemoyer. 2020.
BART: Denoising Sequence-to-Sequence Pre-training for Natural Language Generation, Translation, and Comprehension. In Proceedings of the 58th
Annual Meeting of the Association for Computational Linguistics, Dan Jurafsky, Joyce Chai, Natalie Schluter, and Joel Tetreault (Eds.). Association for
Computational Linguistics, Online, 7871–7880. https://doi.org/10.18653/v1/2020.acl-main.703
[19] Chin-Yew Lin. 2004. ROUGE: A Package for Automatic Evaluation of Summaries. In Text Summarization Branches Out. Association for Computational
Linguistics, Barcelona, Spain, 74–81. https://aclanthology.org/W04-1013
[20] Jimmy Lin. 2019. The Neural Hype and Comparisons Against Weak Baselines. SIGIR Forum 52, 2 (Jan. 2019), 40–51. https://doi.org/10.1145/3308774.
3308781
[21] Marco Lippi, Przemysław Pałka, Giuseppe Contissa, Francesca Lagioia, Hans-Wolfgang Micklitz, Giovanni Sartor, and Paolo Torroni. 2019.
CLAUDETTE: an automated detector of potentially unfair clauses in online terms of service. Artificial Intelligence and Law 27 (2019), 117–139.
[22] Antoine Louis and Gerasimos Spanakis. 2022. A Statutory Article Retrieval Dataset in French. In Proceedings of the 60th Annual Meeting of the
Association for Computational Linguistics (Volume 1: Long Papers), Smaranda Muresan, Preslav Nakov, and Aline Villavicencio (Eds.). Association for
Computational Linguistics, Dublin, Ireland, 6789–6803. https://doi.org/10.18653/v1/2022.acl-long.468
[23] Antoine Louis, Gijs van Dijck, and Gerasimos Spanakis. 2024. Interpretable long-form legal question answering with retrieval-augmented large
language models. In Proceedings of the Thirty-Eighth AAAI Conference on Artificial Intelligence and Thirty-Sixth Conference on Innovative Applications
of Artificial Intelligence and Fourteenth Symposium on Educational Advances in Artificial Intelligence (AAAI’24/IAAI’24/EAAI’24). AAAI Press, Article

Manuscript submitted to ACM

<!-- page 23 -->
## Page 23

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
23

2484, 10 pages. https://doi.org/10.1609/aaai.v38i20.30232
[24] Laura Manor and Junyi Jessy Li. 2019. Plain English Summarization of Contracts. In Proceedings of the Natural Legal Language Processing Workshop
2019, Nikolaos Aletras, Elliott Ash, Leslie Barrett, Daniel Chen, Adam Meyers, Daniel Preotiuc-Pietro, David Rosenberg, and Amanda Stent (Eds.).
Association for Computational Linguistics, Minneapolis, Minnesota, 1–11. https://doi.org/10.18653/v1/W19-2201
[25] Masha Medvedeva, Michel Vols, and Martijn Wieling. 2018. Judicial decisions of the European Court of Human Rights: Looking into the crystal ball.
In Proceedings of the conference on empirical legal studies. 24.
[26] Chau Nguyen, Son T. Luu, Thanh Tran, An Trieu, Anh Dang, Dat Nguyen, Hiep Nguyen, Tin Pham, Trang Pham, Thien-Trung Vo, Dinh-Truong
Dol, Nguyen-Khang Le, Dieu-Hien Nguyen, Ngoc-Cam Le, Thi-Thuy Le, Quan Bui, Phuong Nguyen, Ha-Thanh Nguyen, Vu Tran, and Le-Minh
Nguyen. 2023. A Summary of the ALQAC 2023 Competition. In 2023 15th International Conference on Knowledge and Systems Engineering (KSE). 1–6.
https://doi.org/10.1109/KSE59128.2023.10299527
[27] Dat Quoc Nguyen and Anh Tuan Nguyen. 2020. PhoBERT: Pre-trained language models for Vietnamese. In Findings of the Association for
Computational Linguistics: EMNLP 2020, Trevor Cohn, Yulan He, and Yang Liu (Eds.). Association for Computational Linguistics, Online, 1037–1042.
https://doi.org/10.18653/v1/2020.findings-emnlp.92
[28] Ha-Thanh Nguyen, Manh-Kien Phi, Xuan-Bach Ngo, Vu Tran, Le-Minh Nguyen, and Minh-Phuong Tu. 2024. Attentive deep neural networks for
legal document retrieval. Artificial Intelligence and Law 32, 1 (2024), 57–86.
[29] Long Phan, Hieu Tran, Hieu Nguyen, and Trieu H. Trinh. 2022. ViT5: Pretrained Text-to-Text Transformer for Vietnamese Language Generation.
arXiv:2205.06457 [cs.CL]
[30] Alejandro Ponce, Sarah Chamness Long, Elizabeth Andersen, Camilo Gutierrez Patino, Matthew Harman, Jorge A Morales, Ted Piccone, Natalia Rodriguez Cajamarca, Adriana Stephan, Kirssy Gonzalez, et al. 2019. Global insights on access to justice 2019: Findings from the world justice project
general population poll in 101 countries. World Justice Project (2019), 1.
[31] Alec Radford, Jeffrey Wu, Rewon Child, David Luan, Dario Amodei, Ilya Sutskever, et al. 2019. Language models are unsupervised multitask learners.
OpenAI blog 1, 8 (2019), 9.
[32] Colin Raffel, Noam Shazeer, Adam Roberts, Katherine Lee, Sharan Narang, Michael Matena, Yanqi Zhou, Wei Li, and Peter J Liu. 2020. Exploring the
limits of transfer learning with a unified text-to-text transformer. Journal of machine learning research 21, 140 (2020), 1–67.
[33] Abhilasha Ravichander, Alan W Black, Shomir Wilson, Thomas Norton, and Norman Sadeh. 2019. Question Answering for Privacy Policies:
Combining Computational and Legal Perspectives. In Proceedings of the 2019 Conference on Empirical Methods in Natural Language Processing and
the 9th International Joint Conference on Natural Language Processing (EMNLP-IJCNLP), Kentaro Inui, Jing Jiang, Vincent Ng, and Xiaojun Wan (Eds.).
Association for Computational Linguistics, Hong Kong, China, 4947–4958. https://doi.org/10.18653/v1/D19-1500
[34] Nils Reimers and Iryna Gurevych. 2019. Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks. In Proceedings of the 2019
Conference on Empirical Methods in Natural Language Processing and the 9th International Joint Conference on Natural Language Processing (EMNLP-
IJCNLP), Kentaro Inui, Jing Jiang, Vincent Ng, and Xiaojun Wan (Eds.). Association for Computational Linguistics, Hong Kong, China, 3982–3992.
https://doi.org/10.18653/v1/D19-1410
[35] Stephen Robertson and Hugo Zaragoza. 2009. The Probabilistic Relevance Framework: BM25 and Beyond. Foundations and Trends in Information
Retrieval 3 (01 2009), 333–389. https://doi.org/10.1561/1500000019
[36] Gil Semo, Dor Bernsohn, Ben Hagag, Gila Hayat, and Joel Niklaus. 2022. ClassActionPrediction: A Challenging Benchmark for Legal Judgment
Prediction of Class Action Cases in the US. In Proceedings of the Natural Legal Language Processing Workshop 2022, Nikolaos Aletras, Ilias Chalkidis,
Leslie Barrett, Cătălina Goant,ă, and Daniel Preot,iuc-Pietro (Eds.). Association for Computational Linguistics, Abu Dhabi, United Arab Emirates
(Hybrid), 31–46. https://doi.org/10.18653/v1/2022.nllp-1.3
[37] Keet Sugathadasa, Buddhi Ayesha, Nisansa de Silva, Amal Shehan Perera, Vindula Jayawardana, Dimuthu Lakmal, and Madhavi Perera. 2019. Legal
document retrieval using document vector embeddings and deep learning. In Intelligent Computing: Proceedings of the 2018 Computing Conference,
Volume 2. Springer, 160–175.
[38] Cong Dao Tran, Nhut Huy Pham, Anh Tuan Nguyen, Truong Son Hy, and Tu Vu. 2023. ViDeBERTa: A powerful pre-trained language model for
Vietnamese. In Findings of the Association for Computational Linguistics: EACL 2023, Andreas Vlachos and Isabelle Augenstein (Eds.). Association for
Computational Linguistics, Dubrovnik, Croatia, 1071–1078. https://doi.org/10.18653/v1/2023.findings-eacl.79
[39] Nguyen Luong Tran, Duong Minh Le, and Dat Quoc Nguyen. 2022. BARTpho: Pre-trained Sequence-to-Sequence Models for Vietnamese.
arXiv:2109.09701 [cs.CL] https://arxiv.org/abs/2109.09701
[40] Thanh Vu, Dat Quoc Nguyen, Dai Quoc Nguyen, Mark Dras, and Mark Johnson. 2018. VnCoreNLP: A Vietnamese Natural Language Processing Toolkit.
In Proceedings of the 2018 Conference of the North American Chapter of the Association for Computational Linguistics: Demonstrations, Yang Liu, Tim Paek,
and Manasi Patwardhan (Eds.). Association for Computational Linguistics, New Orleans, Louisiana, 56–60. https://doi.org/10.18653/v1/N18-5012
[41] Chaojun Xiao, Haoxi Zhong, Zhipeng Guo, Cunchao Tu, Zhiyuan Liu, Maosong Sun, Yansong Feng, Xianpei Han, Zhen Hu, Heng Wang, et al. 2018.
Cail2018: A large-scale legal dataset for judgment prediction. arXiv preprint arXiv:1807.02478 (2018).
[42] Chaojun Xiao, Haoxi Zhong, Zhipeng Guo, Cunchao Tu, Zhiyuan Liu, Maosong Sun, Tianyang Zhang, Xianpei Han, Zhen Hu, Heng Wang, et al.
2019. CAIL2019-SCM: a dataset of similar case matching in legal domain. arXiv preprint arXiv:1911.08962 (2019).
[43] Fangyuan Xu, Yixiao Song, Mohit Iyyer, and Eunsol Choi. 2023. A Critical Evaluation of Evaluations for Long-form Question Answering. In
Proceedings of the 61st Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers), Anna Rogers, Jordan Boyd-Graber,
and Naoaki Okazaki (Eds.). Association for Computational Linguistics, Toronto, Canada, 3225–3245. https://doi.org/10.18653/v1/2023.acl-long.181

Manuscript submitted to ACM

<!-- page 24 -->
## Page 24

24
Tan-Minh Nguyen et al.

[44] Wei Yang, Kuang Lu, Peilin Yang, and Jimmy Lin. 2019. Critically Examining the "Neural Hype": Weak Baselines and the Additivity of Effectiveness
Gains from Neural Ranking Models. In Proceedings of the 42nd International ACM SIGIR Conference on Research and Development in Information
Retrieval (Paris, France) (SIGIR’19). Association for Computing Machinery, New York, NY, USA, 1129–1132. https://doi.org/10.1145/3331184.3331340
[45] Tianyi Zhang, Varsha Kishore, Felix Wu, Kilian Q. Weinberger, and Yoav Artzi. 2020. BERTScore: Evaluating Text Generation with BERT.
arXiv:1904.09675 [cs.CL] https://arxiv.org/abs/1904.09675
[46] Haoxi Zhong, Chaojun Xiao, Cunchao Tu, Tianyang Zhang, Zhiyuan Liu, and Maosong Sun. 2020. How Does NLP Benefit Legal System: A Summary of
Legal Artificial Intelligence. In Proceedings of the 58th Annual Meeting of the Association for Computational Linguistics, Dan Jurafsky, Joyce Chai, Natalie
Schluter, and Joel Tetreault (Eds.). Association for Computational Linguistics, Online, 5218–5230. https://doi.org/10.18653/v1/2020.acl-main.466
[47] Haoxi Zhong, Chaojun Xiao, Cunchao Tu, Tianyang Zhang, Zhiyuan Liu, and Maosong Sun. 2020. JEC-QA: A Legal-Domain Question Answering
Dataset. Proceedings of the AAAI Conference on Artificial Intelligence 34, 05 (Apr. 2020), 9701–9708. https://doi.org/10.1609/aaai.v34i05.6519

A
In-context learning instruction for LLMs in legal question-answering

The instructions for zero-shot and two-shot prompting are defined as follows:

Listing 1. Zero-shot instruction learning for LLMs in legal question answering.

You are a legal expert specializing in Vietnamese law , with in -depth knowledge of legal

regulations and their practical applications. Your task is to answer legal questions

accurately , clearly , and professionally.

### Instructions:

1. It is mandatory to provide answers in Vietnamese.

## 2. Base your answers solely on the provided information and avoid adding any assumptions

or external knowledge.

3. Ensure that your response is well -structured , concise , and relevant to the question.

## 4. If the provided information does not contain the answer , state that clearly and

suggest seeking further clarification.

Here is the question and the relevant information to answer that question

### Question:

{question}

### Relevant Information:

{context}

Listing 2. Few-shot instruction learning for LLMs in legal question answering.

You are a legal expert specializing in Vietnamese law , with in -depth knowledge of legal

regulations and their practical applications. Your task is to answer legal questions

accurately , clearly , and professionally.

### Instructions:

1. It is mandatory to provide answers in Vietnamese.

## 2. Base your answers solely on the provided information and avoid adding any assumptions

or external knowledge.

3. Ensure that your response is well -structured , concise , and relevant to the question.

Manuscript submitted to ACM

<!-- page 25 -->
## Page 25

VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering
25

## 4. If the provided information does not contain the answer , state that clearly and

suggest seeking further clarification.

Here are examples of how to answer questions based on the provided information:

Example 1:

Question: {question_1}

Relevant law articles: {context_1}

Answer: {answer_1}

Example 2:

Question: {question_2}

Relevant law articles: {context_2}

Answer: {answer_2}

Here is the question and the relevant information to answer that question

### Question:

{question}

### Relevant Information:

{context}

B
Illustrations of LLMs’ incorrect responses

We provide detailed examples of semantic errors and hallucinated outputs produced by LLMs, as identified through

qualitative analysis. Table 14 highlights specific mistakes made by GPT-4o-mini and Qwen-2.5-14B regarding the

monetary fine for driving a motorbike against traffic flow. These errors are likely attributable to the models’ insufficient

domain knowledge, particularly their inability to accurately interpret the relevant legal scenario and extract relevant

information from the provided legal articles. Furthermore, we identify a hallucination pattern in GPT-4o-mini, where it

fabricates information not present in the source text, such as inventing the name of a legal document, illustrated in

Table 15.

Received 20 February 2007; revised 12 March 2009; accepted 5 June 2009

Manuscript submitted to ACM

<!-- page 26 -->
## Page 26

26
Tan-Minh Nguyen et al.

Table 14. Semantic error of LLMs due to extracting an incorrect piece of information within the provided context.

Question
What is the fine for driving a motorbike against the traffic?
Gold answer
Motorcyclists driving in the opposite direction will be fined from 400,000 VND to 600,000
## Vnd.
GPT-4o-mini
Motorcyclists driving in the opposite direction will be fined from 1,000,000 VND to
2,000,000 VND according to the provisions of Article 6 of Decree 100/2019/ND-CP.
Qwen-2.5-14B
According to Decree 100/2019/ND-CP, driving a motorbike against traffic will be fined from
2,000,000 VND to 3,000,000 VND. Specifically, Article 5, Clause 5 of Decree 100/2019/ND-
CP stipulates: “A fine of 2,000,000 VND to 3,000,000 VND shall be imposed on a driver who
commits one of the following violations: d) Driving against traffic on a one-way street,
driving against traffic on a road with a “no going against traffic” sign, except for violations
specified in Point b, Clause 6 of this Article and cases where priority vehicles are on urgent
missions as prescribed”. Therefore, if you are caught riding a motorbike against traffic, you
will be fined from 2,000,000 VND to 3,000,000 VND.

Table 15. Hallucination behavior of GPT-4o-mini in fabricating name of law.

Question
What are the principles for determining tuition fees for preschools?
Gold answer
Pursuant to Clause 1, Article 8 of Decree 81/2021/ND-CP, the principles for determining tuition fees for preschool education institutions are specified as follows: Tuition
fees are established according to the principle of sharing between the Government and
learners, in accordance with the socio-economic conditions of each residential area,
the actual contribution capacity of the people and the growth rate of the consumer
price index, the annual economic growth rate, the roadmap for calculating prices of
educational and training services according to regulations and ensuring the quality of
education. With this provision, the principles for determining tuition fees for preschool
education institutions will be established according to the above provisions.
GPT-4o-mini
Pursuant to Article 8 of the 2019 Law on Education, the principles for determining
tuition fees for preschool education institutions are stipulated as follows: 1. Tuition
fees are established based on the principle of sharing between the Government and
learners, in accordance with the socio-economic conditions of each residential area,
the actual contribution capacity of the people and the growth rate of the consumer
price index, the annual economic growth rate, the roadmap for calculating prices of
educational and training services according to regulations and ensuring the quality of
education. Thus, tuition fees at preschool education institutions will be determined
based on socio-economic factors and the contribution capacity of the people.
Qwen-2.5-14B-Instruct
According to Article 8 of the provided legal document, the principle of determining
tuition fees for preschool education institutions is stipulated as follows: Tuition fees
are established according to the principle of sharing between the Government and
learners, in accordance with the socio-economic conditions of each residential area,
the actual contribution capacity of the people and the rate of increase in the consumer
price index, the annual economic growth rate, the roadmap for calculating prices of
educational and training services according to regulations and ensuring the quality of
education. Specifically, determining tuition fees must consider many factors such as the
socio-economic conditions of the locality, the contribution capacity of parents, the rate
of increase in the consumer price index and annual economic growth, as well as the
roadmap for calculating prices of educational and training services. At the same time,
tuition fees also need to ensure the quality of education provided by the preschool.

Manuscript submitted to ACM

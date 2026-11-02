[Mục lục proposal](Research_Proposal.md)

# TÀI LIỆU THAM KHẢO

[1] Lewis, P. và cộng sự (2020). [Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks](https://arxiv.org/abs/2005.11401). NeurIPS 2020.

[2] de Martim, H. (2025). [An Ontology-Driven Graph RAG for Legal Norms: A Structural, Temporal, and Deterministic Approach](https://arxiv.org/abs/2505.00039v5). Bản v5; kiến trúc khái niệm và case study.

[3] Fan, W. và cộng sự (2026). [Can LLMs Time Travel? Enhancing Temporal Consistency in Legal Agentic Search through Reinforcement Learning](https://arxiv.org/abs/2605.25920). arXiv preprint; LegalSearch-R1.

[4] Vuong, T.-H.-Y. và cộng sự (2025). [DRILL Shared Task 2025: The Challenge of Deep Retrieval in the Expansive Legal Landscape](https://aclanthology.org/2025.vlsp-1.16/). VLSP 2025, tr. 113–119.

[5] Nguyen, D. T. và cộng sự (2026). [ViLegalExpert: A Large-Scale Benchmark for Vietnamese Legal Retrieval and Question Answering from Real-World Consultations](https://arxiv.org/abs/2609.39189). arXiv preprint.

[6] Nguyen, T.-P., Nguyen, Q.-N. và Nguyen, M.-T. (2026). [ViLegalLM: Language Models for Vietnamese Legal Text](https://aclanthology.org/2026.findings-acl.1801/). Findings of ACL 2026. Tài nguyên được đối chiếu: [ntphuc149/ViLegalNLI](https://huggingface.co/datasets/ntphuc149/ViLegalNLI).

[7] Duong, N. T.-H. và cộng sự (2026). [ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts](https://arxiv.org/abs/2605.00116). arXiv preprint. Công trình khác với tài nguyên NLI của [6].

[8] Chen, J. và cộng sự (2024). [M3-Embedding: Multi-Linguality, Multi-Functionality, Multi-Granularity Text Embeddings Through Self-Knowledge Distillation](https://aclanthology.org/2024.findings-acl.137/). Findings of ACL 2024, tr. 2318–2335.

[9] Cormack, G. V., Clarke, C. L. A. và Büttcher, S. (2009). [Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods](https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf). SIGIR 2009.

[10] Tran, D. X., Truong, T. D. và Nguyen, K. C. (2025). [ViDRILL: A Multi-Stage Retrieval Framework for Vietnamese Legal Document Search](https://aclanthology.org/2025.vlsp-1.17/). VLSP 2025, tr. 120–126.

[11] Pipitone, N. và Alami, G. H. (2024). [LegalBench-RAG: A Benchmark for Retrieval-Augmented Generation in the Legal Domain](https://arxiv.org/abs/2408.10343). arXiv preprint.

[12] Gao, T. và cộng sự (2023). [Enabling Large Language Models to Generate Text with Citations](https://aclanthology.org/2023.emnlp-main.398/). EMNLP 2023; ALCE.

[13] Wallat, J., Heuss, M., de Rijke, M. và Anand, A. (2025). [Correctness is not Faithfulness in Retrieval Augmented Generation Attributions](https://mariaheuss.com/assets/correctness.pdf). ICTIR 2025. Bản preprint: [arXiv:2412.18004](https://arxiv.org/abs/2412.18004).

[14] Nguyen, M. C. và cộng sự (2026). [Cross-Lingual Legal QA for Vietnamese Labour Law: Retrieval, Translation, and Verifier-Guided Correction](https://arxiv.org/abs/2609.27376). Bản arXiv v1, ngày 23/09/2026; tham khảo cả phần giới hạn về gold temporal và evaluator.

[15] Hieu, X.-D. và Do, T.-D. (2025). [DRiLL at VLSP 2025: A Simple Two-Stage Retrieval Framework for Vietnamese Legal Document Retrieval](https://aclanthology.org/2025.vlsp-1.20/). VLSP 2025, tr. 140–145; cấu hình và giới hạn tuning tại mục 3.1.

[16] Ban tổ chức ALQAC (2022). [ALQAC 2022: dataset, nhiệm vụ và protocol](https://alqac.github.io/alqac-2022/). Nguồn file: [nguyenlab/ALQAC](https://huggingface.co/datasets/nguyenlab/ALQAC), thư mục `additional_data/ALQAC_2022_training_data`; nhãn công khai của training release.

[17] Karpukhin, V. và cộng sự (2020). [Dense Passage Retrieval for Open-Domain Question Answering](https://aclanthology.org/2020.emnlp-main.550/). EMNLP 2020, tr. 6769–6781; positive passage từ answer string tại mục 4.2.

[18] Dai, L., Liu, H. và Xiong, H. (2024). [Improve Dense Passage Retrieval with Entailment Tuning](https://aclanthology.org/2024.emnlp-main.636/). EMNLP 2024, tr. 11375–11387; phân biệt chứa answer string với passage hỗ trợ suy ra đáp án.

[19] Chen, Z. và cộng sự (2026). [LegalGraphRAG: Multi-Agent Graph Retrieval-Augmented Generation for Reliable Legal Reasoning](https://aclanthology.org/2026.acl-long.1738/). ACL 2026, tr. 37455–37484; tham khảo biểu diễn nhiều mức và kiểm chứng từ nguồn, không xem kết quả trên corpus khác là bằng chứng cho graph của đề tài.

[20] Robertson, S. và Zaragoza, H. (2009). [The Probabilistic Relevance Framework: BM25 and Beyond](https://doi.org/10.1561/1500000019). Foundations and Trends in Information Retrieval 3(4), tr. 333–389.

[21] Lv, Y. và Zhai, C. (2011). [Lower-Bounding Term Frequency Normalization](https://doi.org/10.1145/2063576.2063584). CIKM 2011, tr. 7–16; cơ sở của BM25+.

[22] Vu, T., Nguyen, D. Q., Nguyen, D. Q., Dras, M. và Johnson, M. (2018). [VnCoreNLP: A Vietnamese Natural Language Processing Toolkit](https://aclanthology.org/N18-5012/). NAACL 2018 Demonstrations, tr. 56–60.

[23] Nguyen, D. Q. và Nguyen, A. T. (2020). [PhoBERT: Pre-trained Language Models for Vietnamese](https://aclanthology.org/2020.findings-emnlp.92/). Findings of EMNLP 2020, tr. 1037–1042; tiền huấn luyện trên 20GB văn bản mức từ, độ dài tối đa 256 subword token, đầu vào cần tách từ bằng RDRSegmenter.

[24] Reimers, N. và Gurevych, I. (2019). [Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks](https://aclanthology.org/D19-1410/). EMNLP-IJCNLP 2019, tr. 3982–3992.

[25] Qu, Y. và cộng sự (2021). [RocketQA: An Optimized Training Approach to Dense Passage Retrieval for Open-Domain Question Answering](https://aclanthology.org/2021.naacl-main.466/). NAACL 2021, tr. 5835–5847; khoảng 70% passage top-retrieved chưa gán nhãn trên 100 câu MSMARCO được kiểm là positive hoặc rất liên quan.

[26] Xiong, L. và cộng sự (2021). [Approximate Nearest Neighbor Negative Contrastive Learning for Dense Text Retrieval](https://arxiv.org/abs/2007.00808). ICLR 2021; negative lấy từ index của chính corpus để khớp phân phối huấn luyện với lúc truy xuất.

[27] Moreira, G. de S. P. và cộng sự (2024). [NV-Retriever: Improving Text Embedding Models with Effective Hard-Negative Mining](https://arxiv.org/abs/2407.15831). arXiv preprint; khai thác negative có nhận biết điểm positive để loại false negative.

[28] van den Oord, A., Li, Y. và Vinyals, O. (2018). [Representation Learning with Contrastive Predictive Coding](https://arxiv.org/abs/1807.03748). arXiv preprint; nguồn của contrastive loss dạng InfoNCE.

[29] Hu, E. J. và cộng sự (2022). [LoRA: Low-Rank Adaptation of Large Language Models](https://arxiv.org/abs/2106.09685). ICLR 2022.

[30] Pham, N.-M., Nguyen, H.-T. và Do, T.-H. (2022). [Multi-stage Information Retrieval for Vietnamese Legal Texts](https://arxiv.org/abs/2209.14494). arXiv preprint; BM25+ và SPhoBERT bi-encoder trên Zalo Legal Text Retrieval 2021.

[31] Pham Tien, S., Nguyen Doan, H., Nguyen Dai, A. và Dinh Viet, S. (2024). [Improving Vietnamese Legal Document Retrieval using Synthetic Data](https://arxiv.org/abs/2412.00657). arXiv preprint; bi-encoder PhoBERT-base-v2 fine-tune và hiện tượng giảm hiệu quả ngoài miền.

[32] Marone, M., Weller, O., Fleshman, W., Yang, E., Lawrie, D. và Van Durme, B. (2025). [mmBERT: A Modern Multilingual Encoder with Annealed Language Learning](https://arxiv.org/abs/2509.06888). arXiv:2509.06888; encoder đa ngữ kiến trúc ModernBERT, tiền huấn luyện MLM trên hơn 1.800 ngôn ngữ; model `jhu-clsp/mmBERT-base`: 307 triệu tham số, ngữ cảnh 8192 token, giấy phép MIT (theo model card).

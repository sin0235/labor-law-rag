"""Sinh thêm N_PER_SEED câu hỏi cho mỗi seed N_TEMP (seeds_ntemp.jsonl) từ corpus C1 v49 trên Kaggle T4 x2 bằng vLLM (chạy dạng script).

MODE=sample: chạy mọi model trong MODELS trên sample_ids để so chất lượng. MODE=full: một model trên mọi seed.
Mỗi model chạy trong subprocess riêng để giải phóng GPU. Log giai đoạn, heartbeat và checkpoint theo chunk
nằm trong /kaggle/working/out. Model lỗi được ghi FAILED kèm traceback trong receipt, không bị bỏ qua im lặng.
"""

import hashlib
import json
import subprocess
import sys
import time
import traceback
from pathlib import Path

MODE = "full"
# Chọn sau mẫu 60 seed ngày 01/11/2026: Qwen3-14B-AWQ bám nội dung seed sát hơn Qwen3.5-9B.
MODELS = [
    {
        "name": "Qwen/Qwen3-14B-AWQ",
        "revision": "31c69efc29464b6bb0aee1398b5a7b50a99340c3",
        "multimodal": False,
    },
]
VLLM_VERSION = "0.32.0"
N_PER_SEED = 8  # seed N_TEMP hiếm (162 seed): lấy nhiều mẫu mỗi seed để tăng số câu có N_TEMP
SAMPLING = {
    "temperature": 0.7,
    "top_p": 0.8,
    "top_k": 20,
    "presence_penalty": 1.5,
    "max_tokens": 160,
    "seed": 20261102,
    "n": N_PER_SEED,
}
CHUNK = 512
MAX_TEXT_CHARS = (
    8000  # unit rất dài (bảng, phụ lục) chỉ đưa phần đầu vào prompt; positive vẫn là cả unit
)
OUT = Path("/kaggle/working/out")

SYSTEM = "Bạn tạo dữ liệu huấn luyện cho hệ thống tìm kiếm văn bản pháp luật lao động Việt Nam."
USER = """Dưới đây là một đoạn quy định pháp luật.
Văn bản: {document}
Vị trí: {context}
Nội dung:
\"\"\"{text}\"\"\"

Hãy viết MỘT câu hỏi mà người lao động, người sử dụng lao động hoặc cán bộ nhân sự có thể thực sự hỏi và đoạn quy định trên trả lời được trực tiếp.
Yêu cầu:
- Viết như người dân hỏi trên cổng hỏi đáp chính sách; có thể nêu ngắn gọn tình huống cụ thể.
- Không nhắc số hiệu văn bản, số Điều, Khoản, Điểm; không chép nguyên văn cụm dài từ đoạn quy định.
- Không đưa đáp án vào câu hỏi.
- Nếu đoạn quy định chỉ về hiệu lực thi hành, bãi bỏ, trách nhiệm thi hành, hoặc không đủ nội dung để hỏi, chỉ trả lời đúng một từ: BỎ_QUA
Chỉ trả về câu hỏi, không giải thích."""
PROMPT_SHA = hashlib.sha256((SYSTEM + "\n" + USER).encode()).hexdigest()


def log(stage, **fields):
    print(
        json.dumps({"t": time.strftime("%H:%M:%S"), "stage": stage, **fields}, ensure_ascii=False),
        flush=True,
    )


def find(name):
    hits = list(Path("/kaggle/input").rglob(name))
    if len(hits) != 1:
        raise FileNotFoundError(f"{name}: {hits}")
    return hits[0]


def prompt_parts(seed):
    lines = seed["context_header"].splitlines()
    document = lines[0].removeprefix("[DOCUMENT] ").strip()
    try:
        start = lines.index("[STRUCTURAL_CONTEXT]") + 1
        context = " > ".join(
            x.strip() for x in lines[start:] if x.strip() and not x.startswith("[")
        )
    except ValueError:
        context = ""
    return USER.format(
        document=document,
        context=context or "(không có)",
        text=seed["text"].strip()[:MAX_TEXT_CHARS],
    )


def worker(index):
    spec = MODELS[index]
    slug = spec["name"].replace("/", "__")
    from vllm import LLM, SamplingParams

    with open(find("seeds_ntemp.jsonl"), encoding="utf-8") as f:
        seeds = [json.loads(x) for x in f]
    if MODE == "sample":
        wanted = set(json.loads(find("sample_ids.json").read_text()))
        seeds = [s for s in seeds if s["seed_id"] in wanted]
    path = OUT / f"{slug}.jsonl"
    done = set()
    if path.exists():
        with open(path, encoding="utf-8") as f:
            done = {json.loads(x)["seed_id"] for x in f}
    todo = [s for s in seeds if s["seed_id"] not in done]
    log("load_model", model=spec["name"], todo=len(todo), done=len(done))
    kwargs = {"limit_mm_per_prompt": {"image": 0, "video": 0}} if spec["multimodal"] else {}
    llm = LLM(
        model=spec["name"],
        revision=spec["revision"],
        dtype="float16",
        tensor_parallel_size=2,
        max_model_len=8192,
        gpu_memory_utilization=0.90,
        seed=SAMPLING["seed"],
        **kwargs,
    )
    params = SamplingParams(**SAMPLING)
    started = time.time()
    with open(path, "a", encoding="utf-8") as sink:
        for offset in range(0, len(todo), CHUNK):
            batch = todo[offset : offset + CHUNK]
            messages = [
                [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": prompt_parts(s)},
                ]
                for s in batch
            ]
            outputs = llm.chat(
                messages, params, chat_template_kwargs={"enable_thinking": False}, use_tqdm=False
            )
            for seed, output in zip(batch, outputs):
                sink.writelines(
                    json.dumps(
                        {
                            "seed_id": seed["seed_id"],
                            "model": spec["name"],
                            "revision": spec["revision"],
                            "prompt_sha256": PROMPT_SHA,
                            "output": choice.text,
                            "finish_reason": choice.finish_reason,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                    for choice in output.outputs
                )
            sink.flush()
            progress = {
                "model": spec["name"],
                "done": len(done) + offset + len(batch),
                "total": len(seeds),
                "elapsed_s": round(time.time() - started),
            }
            (OUT / "heartbeat.json").write_text(json.dumps(progress))
            log("chunk", **progress)
    log("model_done", model=spec["name"], elapsed_s=round(time.time() - started))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    log("install", vllm=VLLM_VERSION)
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", f"vllm=={VLLM_VERSION}"], check=True
    )
    # torchaudio sẵn có của Kaggle build cho CUDA khác torch do vLLM kéo về; transformers import nó và chết.
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchaudio"], check=True)
    gpu = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    log("env", gpu=gpu)
    results = []
    for index, spec in enumerate(MODELS[: 1 if MODE == "full" else None]):
        proc = subprocess.run(
            [sys.executable, __file__, "--worker", str(index)],
            capture_output=True,
            text=True,
            check=False,
        )
        print(proc.stdout[-20000:], flush=True)
        status = "SUCCEEDED" if proc.returncode == 0 else "FAILED"
        results.append(
            {
                **spec,
                "status": status,
                "returncode": proc.returncode,
                "stderr_tail": proc.stderr[-6000:] if status == "FAILED" else None,
            }
        )
        log("model_status", model=spec["name"], status=status)
    versions = subprocess.run(
        [
            sys.executable,
            "-c",
            "import vllm,torch,transformers;print(vllm.__version__,torch.__version__,transformers.__version__)",
        ],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    receipt = {
        "mode": MODE,
        "gpu": gpu,
        "versions_vllm_torch_transformers": versions,
        "sampling": SAMPLING,
        "prompt_sha256": PROMPT_SHA,
        "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "inputs_sha256": {
            n: hashlib.sha256(find(n).read_bytes()).hexdigest() for n in ("seeds_ntemp.jsonl",)
        },
        "outputs_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(OUT.glob("*.jsonl"))
        },
        "models": results,
        "responsible_person": "Trần Phúc Toàn",
    }
    (OUT / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    log("finished", statuses=[r["status"] for r in results])


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        try:
            worker(int(sys.argv[2]))
        except Exception:  # noqa: BLE001 - in traceback và thoát mã 1; main ghi FAILED vào receipt
            traceback.print_exc()
            sys.exit(1)
    else:
        main()

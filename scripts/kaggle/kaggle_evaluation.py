"""Đóng gói job CPU riêng tư để tạo bộ đánh giá từ nguồn đã khóa."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

WORKER = """
import base64,hashlib,io,json,os,platform,shutil,subprocess,sys,time,traceback,zipfile
from pathlib import Path
root=Path('/kaggle/working/evaluation_project')
out=Path('/kaggle/working')
receipt={'schema_version':1,'namespace':'expand','scope':'EVALUATION_DATASET_CONSTRUCTION',
         'status':'RUNNING','runtime_activated':False,'benchmark_executed':False,
         'responsible_person':'Trần Phúc Toàn'}
receipt['runtime']={'python':sys.version,'platform':platform.platform()}
receipt['input_files_sha256']=INPUT_HASHES
if ORIGINAL_CONFIG_SHA256 is not None:
    receipt['original_config_sha256']=ORIGINAL_CONFIG_SHA256
started=time.monotonic()
def sha(data):return hashlib.sha256(data).hexdigest()
try:
    if PAYLOAD is None:
        candidates=list(Path('/kaggle/input').rglob('cohort_payload.bin'))
        assert len(candidates)==1,'Không xác định duy nhất payload cohort'
        payload=candidates[0].read_bytes()
    else:
        payload=base64.b64decode(PAYLOAD)
    assert sha(payload)==PAYLOAD_SHA256
    root.mkdir(exist_ok=False)
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        assert set(archive.namelist())==set(INPUT_HASHES)
        for name in archive.namelist():
            relative=Path(name)
            assert not relative.is_absolute() and '..' not in relative.parts
            data=archive.read(name)
            assert sha(data)==INPUT_HASHES[name],name
            target=root/relative
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(data)
    sys.path.insert(0,str(root/'src'))
    if SOURCE_GOLD_ASSERTIONS_CONFIG is not None or TEMPORAL_ALIGNMENT_CONFIG is not None:
        try:
            import bs4,bm25s
        except ModuleNotFoundError:
            with (out/'source_assertions_install.log').open('w') as log:
                subprocess.run([sys.executable,'-m','pip','install','beautifulsoup4','bm25s==0.3.11'],
                               check=True,stdout=log,stderr=subprocess.STDOUT)
            import bs4,bm25s
    if TEMPORAL_ALIGNMENT_CONFIG is not None:
        from labor_law_rag.evaluation.source_temporal_alignment import build_temporal_alignment
        from labor_law_rag.evaluation.source_binding import audit_source_binding
        spec=json.loads((root/TEMPORAL_ALIGNMENT_CONFIG).read_bytes())
        receipt['temporal_alignment_job']=spec
        receipt.update(inference_executed=False,semantic_certification=False,manual_review_required=False)
        dataset=out/'source_temporal_alignment'
        dataset.mkdir()
        panel_summaries={}
        for name,panel in spec['panels'].items():
            alignment=build_temporal_alignment(root/panel['gold'],root/panel['dataset'],
                root/spec['corpus_manifest'],{s:root/p for s,p in spec['index_dirs'].items()},root)
            assert alignment['artifact_kind']=='SOURCE_TEMPORAL_VERSION_ALIGNMENT'
            target=dataset/(name+'.json')
            target.write_text(json.dumps(alignment,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\\n')
            os.chdir(root)
            binding_path=dataset/(name+'_binding.json')
            audit_source_binding(root/panel['dataset'],root/spec['corpus_manifest'],
                {s:Path(p) for s,p in spec['index_dirs'].items()},binding_path)
            os.chdir(out)
            panel_summaries[name]={'sha256':sha(target.read_bytes()),'counts':alignment['counts'],
                                   'binding_sha256':sha(binding_path.read_bytes())}
        manifest={'namespace':'expand','schema_version':1,'artifact_kind':'SOURCE_TEMPORAL_ALIGNMENT_BATCH',
                  'panels':panel_summaries,'inference_executed':False,'benchmark_executed':False,
                  'responsible_person':'Trần Phúc Toàn'}
        (dataset/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\\n')
        receipt['verification']={'valid':True,'panels':len(panel_summaries)}
    elif SOURCE_GOLD_ASSERTIONS_CONFIG is not None:
        spec=json.loads((root/SOURCE_GOLD_ASSERTIONS_CONFIG).read_bytes())
        receipt['source_gold_assertions_job']=spec
        receipt['runtime']['beautifulsoup4']=bs4.__version__
        receipt['runtime']['bm25s']=bm25s.__version__
        receipt.update(annotation_origin='PRIMARY_SOURCE_AUTOMATED_BATCH_ANNOTATION',
                       inference_executed=False,semantic_certification=False,manual_review_required=False)
        from labor_law_rag.evaluation.source_gold import build_source_gold,verify_source_gold
        from labor_law_rag.evaluation.source_families import build_family_audit,verify_family_audit
        source_dataset=root/spec['dataset']
        dataset=out/'source_gold_assertions'
        build_source_gold(source_dataset,root/spec['pack'],root,dataset)
        receipt['source_gold_verification']=verify_source_gold(dataset,source_dataset,root)
        family=out/'gold_family_audit'
        parent_args={'parent_family_dir':root/spec['parent_family']} if spec.get('parent_family') else {}
        build_family_audit(source_dataset,dataset,family,**parent_args)
        receipt['family_verification']=verify_family_audit(family,source_dataset,dataset)
        if (receipt['source_gold_verification'].get('valid') is not True or
                receipt['family_verification'].get('valid') is not True):
            raise ValueError('Source gold/family verification chưa hợp lệ')
        gold_manifest=json.loads((dataset/'manifest.json').read_bytes())
        receipt['family_manifest']=json.loads((family/'manifest.json').read_bytes())
        if (gold_manifest.get('artifact_kind')!='SOURCE_GROUNDED_GOLD_SUPPLEMENT' or
                receipt['family_manifest'].get('artifact_kind')!='SOURCE_GOLD_FAMILY_AUDIT'):
            raise ValueError('Output không phải source gold/family đúng loại')
        receipt['family_output_files_sha256']={str(p.relative_to(family)):sha(p.read_bytes())
                                               for p in family.rglob('*') if p.is_file()}
        family_archive=out/'gold_family_audit.zip'
        with zipfile.ZipFile(family_archive,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            for name in sorted(receipt['family_output_files_sha256']):archive.write(family/name,name)
        receipt['gold_family_audit_archive_sha256']=sha(family_archive.read_bytes())
    elif FAMILY_AUDIT_CONFIG is not None:
        spec=json.loads((root/FAMILY_AUDIT_CONFIG).read_bytes())
        receipt['family_audit_job']=spec
        dataset=root/'data/processed/expand/evaluation/family_audit'
        if spec.get('artifact_kind')=='HISTORY_FAMILY_EXTENSION_AUDIT':
            import bs4
            from labor_law_rag.evaluation.source_history_families import (
                build_history_family_audit,verify_history_family_audit)
            receipt['runtime']['beautifulsoup4']=bs4.__version__
            args=(root/spec['dataset'],root/spec['gold'],root/spec['parent_family'],
                  root/spec['history'],root)
            build_history_family_audit(*args,dataset)
            receipt['verification']=verify_history_family_audit(dataset,*args)
        else:
            from labor_law_rag.evaluation.source_families import build_family_audit,verify_family_audit
            parent=root/spec['parent_family'] if spec.get('parent_family') else None
            build_family_audit(root/spec['dataset'],root/spec['gold'],dataset,parent_family_dir=parent)
            receipt['verification']=verify_family_audit(dataset,root/spec['dataset'],root/spec['gold'])
    elif SOURCE_EVIDENCE_CONFIG is not None:
        import bs4
        from labor_law_rag.evaluation.source_evidence import build_source_evidence,verify_source_evidence
        spec=json.loads((root/SOURCE_EVIDENCE_CONFIG).read_bytes())
        receipt['source_reference_job']=spec
        receipt['runtime']['beautifulsoup4']=bs4.__version__
        identity=json.loads((root/spec['identity_source']).read_bytes())
        dataset=root/'data/processed/expand/evaluation/source_reference'
        build_source_evidence(root/spec['catalog'],root/spec['scope_config'],root,dataset,
                              identity_source=identity)
        receipt['verification']=verify_source_evidence(dataset,root)
    elif GOLD_AUTHOR_CONFIG is not None:
        spec=json.loads((root/GOLD_AUTHOR_CONFIG).read_bytes())
        backend={'USE_TF':'0','USE_FLAX':'0','XLA_PYTHON_CLIENT_PREALLOCATE':'false'}
        os.environ.update(backend)
        receipt['runtime']['backend_environment']=backend
        with (out/'gold_author_install.log').open('w') as log:
            subprocess.run([sys.executable,'-m','pip','install','transformers==4.51.3',
                            'accelerate==1.6.0','beautifulsoup4','bm25s==0.3.11',
                            'llguidance==1.3.0'],check=True,
                           stdout=log,stderr=subprocess.STDOUT)
        import accelerate,bs4,torch,transformers
        receipt['runtime'].update({'torch':torch.__version__,'transformers':transformers.__version__,
                                   'accelerate':accelerate.__version__,
                                   'beautifulsoup4':bs4.__version__})
        mode=spec.get('mode','AUTHOR_GOLD')
        if mode=='REVIEWER_CALIBRATION':
            from labor_law_rag.evaluation.source_gold_reviewer_calibration import calibrate_reviewer
            dataset=out/'gold_reviewer_calibration'
            receipt['reviewer_calibration']=calibrate_reviewer(root/spec['controls'],root,dataset)
            assert receipt['reviewer_calibration']['calibration_only'] is True
            assert receipt['reviewer_calibration']['new_gold_produced'] is False
            calibration_manifest=json.loads((dataset/'manifest.json').read_bytes())
            assert calibration_manifest['artifact_kind']=='GOLD_REVIEWER_CALIBRATION'
            assert calibration_manifest['new_gold_produced'] is False
        elif mode=='AUTHOR_GOLD':
            from labor_law_rag.evaluation.source_gold_author import author_source_gold
            source_dataset=root/spec['dataset']
            authored=out/'primary_source_gold_authored'
            receipt['gold_authoring']=author_source_gold(
                source_dataset,root/spec['source_catalog'],root/spec['seed_pack'],root,authored)
            assert isinstance(receipt['gold_authoring'],dict),'Kết quả authoring phải là object'
            assert receipt['gold_authoring'].get('model') and receipt['gold_authoring'].get('revision')
            family_archive=out/'gold_family_audit.zip'
            assert receipt['gold_authoring'].get('verification',{}).get('valid') is True
            assert receipt['gold_authoring'].get('family_audit',{}).get('valid') is True
            assert family_archive.is_file() and (out/'gold_family_audit').is_dir()
            assert (out/'gold_author_logs').is_dir()
            receipt['gold_family_audit_archive_sha256']=sha(family_archive.read_bytes())
            dataset=authored
        else:
            raise ValueError('Mode author không được hỗ trợ')
    elif COHORT_CONFIG is None:
        from labor_law_rag.evaluation.dataset import build_dataset,verify_dataset
        dataset=root/'data/processed/expand/evaluation/alqac_2022'
        build_dataset(root/'data/external/expand/alqac_2022',dataset)
        receipt['verification']=verify_dataset(dataset)
    else:
        from labor_law_rag.evaluation.cohort import build_cohort,verify_cohort
        dataset=root/'data/processed/expand/evaluation/cohort'
        build_cohort(root/COHORT_CONFIG,dataset)
        receipt['verification']=verify_cohort(dataset)
    receipt['manifest']=json.loads((dataset/'manifest.json').read_text())
    receipt['output_files_sha256']={str(p.relative_to(dataset)):sha(p.read_bytes())
                                  for p in dataset.rglob('*') if p.is_file()}
    result=out/'evaluation_dataset.zip'
    with zipfile.ZipFile(result,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(receipt['output_files_sha256']):archive.write(dataset/name,name)
    receipt['archive_sha256']=sha(result.read_bytes())
    receipt['status']=('SOURCE_TEMPORAL_ALIGNMENTS_VERIFIED' if TEMPORAL_ALIGNMENT_CONFIG is not None else
                       'SOURCE_GOLD_ASSERTIONS_FROZEN_AND_FAMILIES_AUDITED'
                       if SOURCE_GOLD_ASSERTIONS_CONFIG is not None else
                       'GOLD_REVIEWER_CALIBRATION_COMPLETED' if 'reviewer_calibration' in receipt else
                       'SOURCE_GOLD_AUTHORED_AND_FAMILIES_AUDITED' if GOLD_AUTHOR_CONFIG is not None else
                       'SOURCE_GOLD_FAMILIES_AUDITED' if FAMILY_AUDIT_CONFIG is not None else
                       'SOURCE_REFERENCE_DATASET_VERIFIED' if SOURCE_EVIDENCE_CONFIG is not None else
                       'EVALUATION_DATASET_FROZEN_VERIFIED'
                       if receipt['manifest']['status']=='FROZEN_DATASET_VERIFIED'
                       else 'EVALUATION_COHORT_DEFINED')
except Exception as error:
    receipt.update(status='FAILED',error=repr(error),traceback=traceback.format_exc())
    raise
finally:
    receipt['elapsed_seconds']=time.monotonic()-started
    receipt['worker_sha256']=sha(Path(__file__).read_bytes().removeprefix(b'# %% [code]\\n'))
    (out/'evaluation_dataset_execution.json').write_text(
        json.dumps(receipt,ensure_ascii=False,indent=2)+'\\n')
    shutil.rmtree(root,ignore_errors=True)
"""


def prepare_dataset_job(source_dir: Path, output_dir: Path, *, kernel_id: str) -> dict:
    """Kiểm checksum rồi đóng đúng input/code cần dùng; không tự gửi job."""
    source_dir, output_dir = Path(source_dir), Path(output_dir)
    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError(output_dir)
    receipt_path = source_dir / "receipt.json"
    source_receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    hashes = {row["locator"]: row["sha256"] for row in source_receipt["files"]}
    files = {}
    for name in ("law.json", "question.json"):
        data = (source_dir / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != hashes.get(name):
            raise ValueError(f"Nguồn ALQAC sai checksum: {name}")
        files[f"data/external/expand/alqac_2022/{name}"] = data
    files["data/external/expand/alqac_2022/receipt.json"] = receipt_path.read_bytes()
    return _prepare_job(files, output_dir, kernel_id=kernel_id)


def prepare_cohort_job(config_path: Path, output_dir: Path, *, kernel_id: str) -> dict:
    """Chỉ kiểm và đóng input khai báo; thuật toán toàn nguồn chạy trên Kaggle."""
    from labor_law_rag.evaluation.cohort import _validate_config
    from labor_law_rag.evaluation.cohort_sources import canonical, checked_bytes, strict_json

    config_path, output_dir = Path(config_path), Path(output_dir)
    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError(output_dir)
    original = config_path.read_bytes()
    config = strict_json(original)
    _validate_config(config)
    files = {}

    def relocate(descriptor, revision=None):
        raw, _ = checked_bytes(descriptor, config_path.parent, revision)
        name = f"data/external/expand/cohort_inputs/{descriptor['sha256']}.json"
        files[name] = raw
        descriptor["path"] = "../../" + name

    for source in config["sources"]:
        for key in ("questions", "laws"):
            if key in source:
                relocate(source[key], source["revision"])
        for descriptor in source.get("contexts", {}).values():
            relocate(descriptor, source["revision"])
    for key in ("corpus", "training_inventory"):
        if key in config:
            relocate(config[key])
    name = "configs/evaluation/cohort.json"
    files[name] = canonical(config)
    for source in ("cohort.py", "cohort_sources.py"):
        relative = f"src/labor_law_rag/evaluation/{source}"
        files[relative] = (ROOT / relative).read_bytes()
    return _prepare_job(
        files,
        output_dir,
        kernel_id=kernel_id,
        cohort_config=name,
        original_config_sha256=hashlib.sha256(original).hexdigest(),
    )


def prepare_source_evidence_job(
    catalog_path: Path,
    scope_config_path: Path,
    identity_source_path: Path,
    output_dir: Path,
    *,
    kernel_id: str,
) -> dict:
    """Đóng QA/raw/catalog có hash; chỉ Kaggle chạy parser và tạo toàn bộ nhãn."""
    from labor_law_rag.evaluation.cohort import _validate_config
    from labor_law_rag.evaluation.cohort_sources import canonical, checked_bytes, strict_json

    catalog_raw = Path(catalog_path).read_bytes()
    catalog = strict_json(catalog_raw)
    config_raw = Path(scope_config_path).read_bytes()
    config = strict_json(config_raw)
    _validate_config(config)
    if catalog.get("namespace") != "expand" or not isinstance(catalog.get("records"), list):
        raise ValueError("Catalog QA sai namespace hoặc records")
    files = {}

    def transport_name(descriptor, suffix):
        path = Path(descriptor["path"])
        if path.is_absolute():
            return f"data/external/expand/source_inputs/{descriptor['sha256']}{suffix}"
        if ".." in path.parts:
            raise ValueError("Source reference phải dùng path tương đối trong project")
        return path.as_posix()

    for entry in catalog["records"]:
        raw_spec = {
            **entry["raw_artifact"],
            "source_url": entry["source_url"],
            "checked_at": entry["checked_at"],
            "revision": entry["raw_artifact"]["sha256"],
        }
        raw, _ = checked_bytes(raw_spec, ROOT)
        name = transport_name(raw_spec, ".body")
        files[name] = raw
        entry["raw_artifact"]["path"] = name
    for source in catalog.get("question_sources", []):
        raw, _ = checked_bytes(source["questions"], ROOT, source["revision"])
        name = transport_name(source["questions"], ".json")
        files[name] = raw
        source["questions"]["path"] = name
    identity = strict_json(Path(identity_source_path).read_bytes())
    raw, _ = checked_bytes(identity, ROOT)
    name = transport_name(identity, ".jsonl")
    files[name] = raw
    identity["path"] = name
    spec = {
        "catalog": "configs/evaluation/source_catalog.json",
        "scope_config": "configs/evaluation/source_scope.json",
        "identity_source": "configs/evaluation/source_identity.json",
        "original_catalog_sha256": hashlib.sha256(catalog_raw).hexdigest(),
        "original_scope_config_sha256": hashlib.sha256(config_raw).hexdigest(),
    }
    files[spec["catalog"]] = canonical(catalog)
    files[spec["scope_config"]] = canonical({"namespace": "expand", "scope": config["scope"]})
    if "training_inventory" in config:
        descriptor = dict(config["training_inventory"])
        raw, _ = checked_bytes(descriptor, ROOT)
        name = transport_name(descriptor, ".json")
        files[name] = raw
        descriptor["path"] = name
        files[spec["scope_config"]] = canonical(
            {"namespace": "expand", "scope": config["scope"], "training_inventory": descriptor}
        )
    files[spec["identity_source"]] = canonical(identity)
    job_config = "configs/evaluation/source_evidence_job.json"
    files[job_config] = canonical(spec)
    for source in ("source_evidence.py", "source_qa.py", "cohort.py", "cohort_sources.py"):
        relative = f"src/labor_law_rag/evaluation/{source}"
        files[relative] = (ROOT / relative).read_bytes()
    relative = "docs/reports/expand/temporal_evidence_gold_protocol_2026-10-17.md"
    files[relative] = (ROOT / relative).read_bytes()
    return _prepare_job(
        files,
        output_dir,
        kernel_id=kernel_id,
        source_evidence_config=job_config,
        original_config_sha256=hashlib.sha256(config_raw).hexdigest(),
    )


def prepare_source_assertions_job(
    dataset_dir: Path,
    pack_path: Path,
    output_dir: Path,
    *,
    kernel_id: str,
    parent_family_dir: Path | None = None,
) -> dict:
    """Đóng cohort và assertion đã khóa để dựng gold/family trên Kaggle CPU."""
    from labor_law_rag.evaluation.cohort_sources import canonical, strict_json

    dataset_dir, pack_path, output_dir = Path(dataset_dir), Path(pack_path), Path(output_dir)
    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError(output_dir)
    if dataset_dir.is_symlink() or not dataset_dir.is_dir():
        raise ValueError("Dataset cohort phải là thư mục thường")
    manifest_raw = _read_packaged_file(dataset_dir / "manifest.json")
    manifest = strict_json(manifest_raw)
    if (
        not isinstance(manifest, dict)
        or manifest.get("namespace") != "expand"
        or manifest.get("artifact_kind") != "AUTO_SOURCE_EVIDENCE_COHORT"
    ):
        raise ValueError("Dataset không phải AUTO_SOURCE_EVIDENCE_COHORT expand")

    names = (
        "manifest.json",
        "queries.jsonl",
        "labels.jsonl",
        "groups.jsonl",
        "train_exclusions.jsonl",
        "exposure_inventory.json",
    )
    target = "data/processed/expand/evaluation/source_assertions"
    files = {f"{target}/manifest.json": manifest_raw}
    hashes = manifest.get("files_sha256")
    for name in names[1:]:
        expected = hashes.get(name) if isinstance(hashes, dict) else None
        if not isinstance(expected, str) or len(expected) != 64:
            raise ValueError(f"Thiếu checksum trong manifest cohort: {name}")
        files[f"{target}/{name}"] = _read_packaged_file(dataset_dir / name, expected)

    pack_raw = _read_packaged_file(pack_path)
    pack = strict_json(pack_raw)
    if (
        not isinstance(pack, dict)
        or set(pack)
        != {"schema_version", "namespace", "source_manifest_sha256", "sources", "clauses", "cases"}
        or pack.get("schema_version") != 2
        or pack.get("namespace") != "expand"
        or pack.get("source_manifest_sha256") != hashlib.sha256(manifest_raw).hexdigest()
        or not isinstance(pack.get("sources"), dict)
        or not pack["sources"]
        or not isinstance(pack.get("clauses"), dict)
        or not isinstance(pack.get("cases"), list)
    ):
        raise ValueError("Assertion pack khác schema hoặc cohort đã khóa")
    for source in pack["sources"].values():
        if not isinstance(source, dict) or not isinstance(source.get("path"), str):
            raise TypeError("Assertion source thiếu path")
        expected = source.get("sha256")
        if (
            not isinstance(expected, str)
            or len(expected) != 64
            or any(char not in "0123456789abcdefABCDEF" for char in expected)
        ):
            raise ValueError("Assertion source thiếu SHA-256 hợp lệ")
        source["path"] = _package_primary_source(files, source)

    pack_target = f"{target}/assertions.json"
    files[pack_target] = canonical(pack)
    config = "configs/evaluation/source_gold_assertions_job.json"
    spec = {"dataset": target, "pack": pack_target}
    if parent_family_dir is not None:
        _package_family_parent(files, spec, parent_family_dir, pack["source_manifest_sha256"])
    files[config] = canonical(spec)
    _package_source_code(files)
    return _prepare_job(
        files,
        output_dir,
        kernel_id=kernel_id,
        source_gold_assertions_config=config,
        original_config_sha256=hashlib.sha256(pack_raw).hexdigest(),
    )


def _package_family_parent(files, spec, parent_family_dir, source_manifest_sha256):
    """Chỉ chuyển các input cha thực sự dùng để bảo toàn partition và protection."""
    from labor_law_rag.evaluation.source_families import _checked

    parent_dir = Path(parent_family_dir)
    parent, parent_hash, payloads = _checked(
        parent_dir, "SOURCE_GOLD_FAMILY_AUDIT", ("groups.jsonl", "train_exclusions.jsonl")
    )
    if parent["source_manifest_sha256"] != source_manifest_sha256:
        raise ValueError("Family cha khác cohort")
    spec["parent_family"] = "data/processed/expand/evaluation/family_parent"
    spec["parent_family_manifest_sha256"] = parent_hash
    manifest_raw = _read_packaged_file(parent_dir / "manifest.json", parent_hash)
    for name, raw in {"manifest.json": manifest_raw, **payloads}.items():
        files[spec["parent_family"] + "/" + name] = raw


def prepare_family_audit_job(
    dataset_dir: Path,
    gold_dir: Path,
    output_dir: Path,
    *,
    kernel_id: str,
    parent_family_dir: Path | None = None,
) -> dict:
    """Khóa input family; grounding gold kiểm local, closure toàn inventory chạy Kaggle."""
    from labor_law_rag.evaluation.cohort_sources import canonical
    from labor_law_rag.evaluation.source_families import family_inputs
    from labor_law_rag.evaluation.source_gold import verify_source_gold

    grounding = verify_source_gold(gold_dir, dataset_dir, ROOT)
    _args, lineage = family_inputs(dataset_dir, gold_dir)
    files = {}
    spec = {
        "dataset": "data/processed/expand/evaluation/family_source",
        "gold": "data/processed/expand/evaluation/family_gold",
        "gold_grounding_checked_locally": grounding,
        **lineage,
    }
    for directory, target, names in (
        (
            Path(dataset_dir),
            spec["dataset"],
            (
                "manifest.json",
                "groups.jsonl",
                "train_exclusions.jsonl",
                "queries.jsonl",
                "exposure_inventory.json",
            ),
        ),
        (Path(gold_dir), spec["gold"], ("manifest.json", "labels.jsonl", "clauses.json")),
    ):
        for name in names:
            files[target + "/" + name] = (directory / name).read_bytes()
    for name in ("source_families.py", "cohort_sources.py"):
        relative = "src/labor_law_rag/evaluation/" + name
        files[relative] = (ROOT / relative).read_bytes()
    if parent_family_dir is not None:
        _package_family_parent(files, spec, parent_family_dir, lineage["source_manifest_sha256"])
    name = "configs/evaluation/family_audit_job.json"
    files[name] = canonical(spec)
    return _prepare_job(
        files,
        output_dir,
        kernel_id=kernel_id,
        family_audit_config=name,
        original_config_sha256=hashlib.sha256(canonical(spec)).hexdigest(),
    )


def prepare_temporal_alignment_job(
    panels: dict[str, tuple[Path, Path]],
    corpus_manifest: Path,
    index_dirs: dict[str, Path],
    output_dir: Path,
    *,
    kernel_id: str,
) -> dict:
    """Đóng gold/nguồn và view corpus để nối version trên Kaggle CPU."""
    from labor_law_rag.evaluation.cohort_sources import canonical, strict_json
    from labor_law_rag.evaluation.source_gold import verify_source_gold

    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError(output_dir)
    if not panels or set(index_dirs) != {"B0", "C1"}:
        raise ValueError("Thiếu panel hoặc hai view B0/C1")
    files, entries = {}, {}

    def add(path, expected=None):
        path = Path(path)
        relative = path.resolve().relative_to(ROOT).as_posix()
        if "baseline" in Path(relative).parts:
            raise ValueError("Chỉ đóng artifact expand")
        files[relative] = _read_packaged_file(path, expected)
        return relative

    corpus = strict_json(_read_packaged_file(corpus_manifest))
    if corpus.get("namespace") != "expand":
        raise ValueError("Corpus ngoài expand")
    corpus_path = add(corpus_manifest)
    for system, folder in index_dirs.items():
        for name in ("index_manifest.json", "metadata.jsonl", "exact_reference_lookup.json"):
            add(folder / name)
        prefix = "b0_articles" if system == "B0" else "logical_units"
        for relative in (
            "catalog/expanded.json",
            prefix + "/logical_retrieval_units.jsonl",
            prefix + "/run.json",
        ):
            add(corpus_manifest.parent / relative, corpus["files"][relative]["sha256"])
    for name, (source, gold) in sorted(panels.items()):
        if not name.isidentifier():
            raise ValueError("Tên panel không hợp lệ")
        verify_source_gold(gold, source, ROOT)
        for folder, names in ((source, ("queries.jsonl", "labels.jsonl")), (gold, None)):
            manifest = strict_json(_read_packaged_file(folder / "manifest.json"))
            add(folder / "manifest.json")
            for relative in names or manifest["files_sha256"]:
                target = folder / relative
                target.resolve().relative_to(folder.resolve())
                add(target, manifest["files_sha256"][relative])
        assertions = strict_json((gold / "assertions.json").read_bytes())
        for spec in assertions["sources"].values():
            _package_primary_source(files, spec)
        entries[name] = {
            "dataset": source.resolve().relative_to(ROOT).as_posix(),
            "gold": gold.resolve().relative_to(ROOT).as_posix(),
        }
    _package_source_code(files)
    spec = {
        "namespace": "expand",
        "panels": entries,
        "corpus_manifest": corpus_path,
        "index_dirs": {s: p.resolve().relative_to(ROOT).as_posix() for s, p in index_dirs.items()},
    }
    config = "configs/evaluation/temporal_alignment_job.json"
    files[config] = canonical(spec)
    return _prepare_job(
        files,
        output_dir,
        kernel_id=kernel_id,
        temporal_alignment_config=config,
        original_config_sha256=hashlib.sha256(files[config]).hexdigest(),
    )


def prepare_history_family_audit_job(
    dataset_dir: Path,
    gold_dir: Path,
    parent_family_dir: Path,
    history_dir: Path,
    output_dir: Path,
    *,
    kernel_id: str,
) -> dict:
    """Khóa gold đã grounding; audit toàn family/exposure chạy trên Kaggle CPU."""
    from labor_law_rag.evaluation.cohort_sources import canonical
    from labor_law_rag.evaluation.source_families import _checked, family_inputs
    from labor_law_rag.evaluation.source_gold import verify_source_gold
    from labor_law_rag.evaluation.source_history import verify_history_gold

    grounding = verify_source_gold(gold_dir, dataset_dir, ROOT)
    history_grounding = verify_history_gold(history_dir, ROOT)
    _args, lineage = family_inputs(dataset_dir, gold_dir)
    parent, _sha, _payloads = _checked(
        parent_family_dir, "SOURCE_GOLD_FAMILY_AUDIT", ("groups.jsonl", "train_exclusions.jsonl")
    )
    parent_names = set(parent["files_sha256"])
    allowed_parent_names = {
        "groups.jsonl",
        "train_exclusions.jsonl",
        "query_roles.jsonl",
        "gold_ledger.jsonl",
        "additional_edges.jsonl",
        "parent_manifest.json",
        "parent_groups.jsonl",
        "parent_train_exclusions.jsonl",
    }
    if not parent_names <= allowed_parent_names:
        raise ValueError("Family cha có payload ngoài allowlist")
    if (
        parent["source_manifest_sha256"] != lineage["source_manifest_sha256"]
        or parent["gold_manifest_sha256"] != lineage["gold_manifest_sha256"]
    ):
        raise ValueError("Family cha khác cohort/gold")
    spec = {
        "artifact_kind": "HISTORY_FAMILY_EXTENSION_AUDIT",
        "dataset": "data/processed/expand/evaluation/family_source",
        "gold": "data/processed/expand/evaluation/family_gold",
        "parent_family": "data/processed/expand/evaluation/family_parent",
        "history": "data/processed/expand/evaluation/family_history",
        "gold_grounding_checked_locally": grounding,
        "history_grounding_checked_locally": history_grounding,
        **lineage,
    }
    files = {}
    for directory, key, names in (
        (
            dataset_dir,
            "dataset",
            (
                "manifest.json",
                "groups.jsonl",
                "train_exclusions.jsonl",
                "queries.jsonl",
                "exposure_inventory.json",
                "records.jsonl",
            ),
        ),
        (gold_dir, "gold", ("manifest.json", "labels.jsonl", "clauses.json")),
        (parent_family_dir, "parent_family", ("manifest.json", *sorted(parent_names))),
        (
            history_dir,
            "history",
            ("manifest.json", "labels.jsonl", "clauses.json", "cohort/queries.jsonl"),
        ),
    ):
        for name in names:
            files[spec[key] + "/" + name] = _read_packaged_file(Path(directory) / name)
    clauses = json.loads((Path(history_dir) / "clauses.json").read_bytes())
    for clause in clauses.values():
        source = clause["source"]
        path = _official_source_path(source["path"])
        files[str(path.relative_to(ROOT))] = _read_packaged_file(path, source["sha256"])
    for name in (
        "evaluation/cohort.py",
        "evaluation/cohort_sources.py",
        "evaluation/source_families.py",
        "evaluation/source_history_families.py",
        "parsing/__init__.py",
        "parsing/source_text.py",
    ):
        path = "src/labor_law_rag/" + name
        files[path] = (ROOT / path).read_bytes()
    name = "configs/evaluation/history_family_audit_job.json"
    files[name] = canonical(spec)
    return _prepare_job(
        files,
        output_dir,
        kernel_id=kernel_id,
        family_audit_config=name,
        original_config_sha256=hashlib.sha256(canonical(spec)).hexdigest(),
    )


def _read_packaged_file(path: Path, expected_sha256: str | None = None) -> bytes:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Input không phải file thường: {path}")
    data = path.read_bytes()
    if expected_sha256 is not None and hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError(f"Sai checksum input: {path}")
    return data


def _official_source_path(storage_path: str) -> Path:
    path = Path(storage_path)
    if ".." in path.parts:
        raise ValueError("Đường dẫn nguồn chứa traversal")
    candidate = path if path.is_absolute() else ROOT / path
    try:
        relative = candidate.relative_to(ROOT)
    except ValueError as error:
        raise ValueError("Nguồn phải nằm trong project") from error
    if relative.parts[:3] != ("data", "raw", "vbpl"):
        raise ValueError("Nguồn không thuộc raw VBPL")
    current = ROOT
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Raw source không được đi qua symlink")
    if not current.is_file():
        raise ValueError(f"Không tìm thấy raw source: {storage_path}")
    return current


def _package_source_code(files: dict[str, bytes]) -> None:
    """Giữ đủ import gián tiếp và mã kiểm lineage trong cùng snapshot vận chuyển."""
    for path in sorted((ROOT / "src/labor_law_rag").rglob("*.py")):
        relative = path.relative_to(ROOT)
        if "baseline" not in relative.parts:
            files[relative.as_posix()] = _read_packaged_file(path)


def _package_primary_source(files, spec):
    """Giữ cùng raw và phụ thuộc phiên chép cho producer gold, author và alignment."""
    from labor_law_rag.evaluation.source_docx import DOCX_SOURCE_FORMAT, load_docx_source
    from labor_law_rag.evaluation.source_pdf import (
        PDF_SOURCE_FORMATS,
        load_pdf_source,
        pdf_source_files,
    )

    if spec.get("source_format") == DOCX_SOURCE_FORMAT:
        raw_path = Path(spec["path"])
        if raw_path.parts[:2] != ("data", "raw") or raw_path.suffix.lower() != ".docx":
            raise ValueError("Raw DOCX phải nằm trong data/raw")
        load_docx_source(spec, ROOT)
        files[spec["path"]] = _read_packaged_file(ROOT / spec["path"], spec["sha256"])
        return spec["path"]
    if spec.get("source_format") in PDF_SOURCE_FORMATS:
        raw_path = Path(spec["path"])
        if raw_path.parts[:2] != ("data", "raw") or raw_path.suffix.lower() != ".pdf":
            raise ValueError("Raw PDF phải nằm trong data/raw")
        load_pdf_source(spec, ROOT)
        for ref in pdf_source_files(spec, ROOT):
            files[ref["path"]] = _read_packaged_file(ROOT / ref["path"], ref["sha256"])
        return spec["path"]
    path = _official_source_path(spec["path"])
    relative = path.relative_to(ROOT).as_posix()
    files[relative] = _read_packaged_file(path, spec["sha256"].lower())
    return relative


def prepare_gold_author_job(
    dataset_dir: Path,
    official_manifest: Path,
    seed_dir: Path,
    output_dir: Path,
    *,
    kernel_id: str,
) -> dict:
    """Đóng dữ liệu và raw VBPL đã kiểm hash cho job author gold riêng tư."""
    from labor_law_rag.evaluation.cohort_sources import canonical, checked_bytes

    dataset_dir, seed_dir, output_dir = Path(dataset_dir), Path(seed_dir), Path(output_dir)
    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError(output_dir)

    dataset_manifest_raw = _read_packaged_file(dataset_dir / "manifest.json")
    dataset_manifest = json.loads(dataset_manifest_raw)
    if dataset_manifest.get("namespace") != "expand":
        raise ValueError("Dataset eval sai namespace")
    dataset_names = (
        "manifest.json",
        "queries.jsonl",
        "labels.jsonl",
        "groups.jsonl",
        "train_exclusions.jsonl",
        "exposure_inventory.json",
    )
    files: dict[str, bytes] = {}
    dataset_target = "data/processed/expand/evaluation/gold_author_source_dataset"
    for name in dataset_names:
        expected = (
            None if name == "manifest.json" else dataset_manifest.get("files_sha256", {}).get(name)
        )
        if expected is None and name != "manifest.json":
            raise ValueError(f"Thiếu checksum trong manifest dataset: {name}")
        files[f"{dataset_target}/{name}"] = _read_packaged_file(dataset_dir / name, expected)

    seed_manifest_raw = _read_packaged_file(seed_dir / "manifest.json")
    seed_manifest = json.loads(seed_manifest_raw)
    if seed_manifest.get("namespace") != "expand":
        raise ValueError("Seed gold sai namespace")
    seed_names = (
        "manifest.json",
        "assertions.json",
        "clauses.json",
        "labels.jsonl",
        "train_exclusions.jsonl",
    )
    seed_target = "data/processed/expand/evaluation/gold_author_seed"
    for name in seed_names:
        expected = (
            None if name == "manifest.json" else seed_manifest.get("files_sha256", {}).get(name)
        )
        if expected is None and name != "manifest.json":
            raise ValueError(f"Thiếu checksum trong manifest seed: {name}")
        files[f"{seed_target}/{name}"] = _read_packaged_file(seed_dir / name, expected)

    seed_assertions = json.loads(files[f"{seed_target}/assertions.json"])
    if not isinstance(seed_assertions, dict):
        raise TypeError("Seed assertions phải là object")
    manifest_raw = _read_packaged_file(Path(official_manifest))
    manifest = json.loads(manifest_raw)
    if not isinstance(manifest, dict):
        raise TypeError("Official manifest phải là object")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise TypeError("Official manifest phải có danh sách artifacts")
    catalog_sources = {}
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            raise TypeError("Official manifest chứa artifact sai kiểu")
        validation = artifact.get("validation")
        if not isinstance(validation, dict):
            continue
        if not (
            artifact.get("source") == "vbpl"
            and artifact.get("media_type") == "application/json"
            and artifact.get("quality_status") == "PASSED"
            and validation.get("status") == "PASSED"
        ):
            continue
        storage_path = artifact.get("storage_path")
        digest = artifact.get("sha256")
        if not isinstance(storage_path, str) or not isinstance(digest, str) or len(digest) != 64:
            raise ValueError("VBPL JSON đã PASSED thiếu path hoặc SHA-256")
        if any(char not in "0123456789abcdefABCDEF" for char in digest):
            raise ValueError("SHA-256 nguồn không hợp lệ")
        source_path = _official_source_path(storage_path)
        raw = _read_packaged_file(source_path, digest.lower())
        relative_path = source_path.relative_to(ROOT).as_posix()
        files[relative_path] = raw
        source_id = str(artifact.get("source_id") or artifact.get("artifact_id") or "")
        document_key = str(artifact.get("document_key") or "")
        stable_key = hashlib.sha256(
            f"{source_id}\0{document_key}\0{digest.lower()}".encode()
        ).hexdigest()
        source_spec = {
            "path": relative_path,
            "sha256": digest.lower(),
            "revision": artifact.get("source_revision") or digest.lower(),
            "source_url": artifact.get("source_url"),
            "checked_at": artifact.get("retrieved_at"),
            "locator": "$.data.documentContent.content",
            "original_locator": artifact.get("locator"),
            "source_id": source_id,
            "document_key": document_key,
            "artifact_id": artifact.get("artifact_id"),
        }
        if not all(
            source_spec.get(key) for key in ("revision", "source_url", "checked_at", "locator")
        ):
            raise ValueError(f"VBPL source thiếu provenance: {storage_path}")
        if stable_key in catalog_sources and catalog_sources[stable_key] != source_spec:
            raise ValueError("Stable source key bị trùng với provenance khác")
        catalog_sources[stable_key] = source_spec

    packaged_source_paths = {spec["path"] for spec in catalog_sources.values()}
    seed_sources = seed_assertions.get("sources", {})
    if not isinstance(seed_sources, dict):
        raise TypeError("Seed assertions thiếu source map hợp lệ")
    for source_id, source_spec in sorted(seed_sources.items()):
        if not isinstance(source_spec, dict):
            raise TypeError(f"Seed source sai kiểu: {source_id}")
        storage_path = source_spec.get("path")
        digest = source_spec.get("sha256")
        if not isinstance(storage_path, str) or not isinstance(digest, str):
            raise TypeError(f"Seed source path/SHA-256 sai kiểu: {source_id}")
        relative_path = _package_primary_source(files, source_spec)
        raw, _ = checked_bytes(source_spec, ROOT)
        files[relative_path] = raw
        if relative_path in packaged_source_paths:
            continue
        extra_spec = {
            **source_spec,
            "source_id": source_id,
            "document_key": source_spec.get("document_key", source_id),
            "locator": source_spec["locator"],
            "original_locator": source_spec.get("locator"),
        }
        stable_key = hashlib.sha256(
            f"{source_id}\0{extra_spec['document_key']}\0{digest}".encode()
        ).hexdigest()
        catalog_sources[stable_key] = extra_spec
        packaged_source_paths.add(relative_path)
    if not catalog_sources:
        raise ValueError("Official manifest không có VBPL JSON quality PASSED")

    catalog_path = "configs/evaluation/gold_author_source_catalog.json"
    files[catalog_path] = canonical(
        {
            "schema_version": 1,
            "namespace": "expand",
            "source_manifest_sha256": hashlib.sha256(manifest_raw).hexdigest(),
            "sources": catalog_sources,
        }
    )
    spec = {
        "dataset": dataset_target,
        "source_catalog": catalog_path,
        "seed_pack": f"{seed_target}/assertions.json",
        "original_manifest_sha256": hashlib.sha256(manifest_raw).hexdigest(),
        "dataset_manifest_sha256": hashlib.sha256(dataset_manifest_raw).hexdigest(),
        "seed_manifest_sha256": hashlib.sha256(seed_manifest_raw).hexdigest(),
        "source_count": len(catalog_sources),
    }
    gold_config = "configs/evaluation/gold_author_job.json"
    files[gold_config] = canonical(spec)
    _package_source_code(files)
    if "src/labor_law_rag/evaluation/source_gold_author.py" not in files:
        raise FileNotFoundError("Thiếu evaluation/source_gold_author.py")
    return _prepare_job(
        files,
        output_dir,
        kernel_id=kernel_id,
        gold_author_config=gold_config,
        original_config_sha256=hashlib.sha256(manifest_raw).hexdigest(),
    )


def _prepare_job(
    files: dict[str, bytes],
    output_dir: Path,
    *,
    kernel_id: str,
    cohort_config: str | None = None,
    source_evidence_config: str | None = None,
    source_gold_assertions_config: str | None = None,
    temporal_alignment_config: str | None = None,
    family_audit_config: str | None = None,
    gold_author_config: str | None = None,
    original_config_sha256: str | None = None,
) -> dict:
    uses_dataset = any(
        config is not None
        for config in (
            cohort_config,
            source_evidence_config,
            source_gold_assertions_config,
            temporal_alignment_config,
            family_audit_config,
            gold_author_config,
        )
    )
    if uses_dataset and not 6 <= len(kernel_id.rsplit("/", 1)[-1] + "-inputs") <= 50:
        raise ValueError("Dataset slug Kaggle phải có từ 6 đến 50 ký tự, kể cả hậu tố -inputs")
    for name in (
        "src/labor_law_rag/__init__.py",
        "src/labor_law_rag/evaluation/__init__.py",
        "src/labor_law_rag/evaluation/dataset.py",
        "pyproject.toml",
        "docs/reports/expand/evaluation_protocol.md",
    ):
        files[name] = (ROOT / name).read_bytes()
    input_hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 10, 16, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    payload = buffer.getvalue()
    dataset_id = (
        kernel_id + "-inputs"
        if cohort_config is not None
        or source_evidence_config is not None
        or source_gold_assertions_config is not None
        or temporal_alignment_config is not None
        or family_audit_config is not None
        or gold_author_config is not None
        else None
    )
    encoded = base64.b64encode(payload).decode() if dataset_id is None else None
    worker_description = (
        "Đóng gói author gold nguồn trên Kaggle GPU riêng tư."
        if gold_author_config is not None
        else "Đóng gói assertion gold nguồn trên Kaggle CPU riêng tư."
        if source_gold_assertions_config is not None
        else "Đóng gói bộ đánh giá trên Kaggle CPU riêng tư."
    )
    code = (
        f'"""{worker_description}"""\n'
        f"PAYLOAD = {encoded!r}\n"
        f"PAYLOAD_SHA256 = {hashlib.sha256(payload).hexdigest()!r}\n"
        f"INPUT_HASHES = {input_hashes!r}\n"
        f"COHORT_CONFIG = {cohort_config!r}\n"
        f"SOURCE_EVIDENCE_CONFIG = {source_evidence_config!r}\n"
        f"SOURCE_GOLD_ASSERTIONS_CONFIG = {source_gold_assertions_config!r}\n"
        f"TEMPORAL_ALIGNMENT_CONFIG = {temporal_alignment_config!r}\n"
        f"FAMILY_AUDIT_CONFIG = {family_audit_config!r}\n"
        f"GOLD_AUTHOR_CONFIG = {gold_author_config!r}\n"
        f"ORIGINAL_CONFIG_SHA256 = {original_config_sha256!r}\n" + WORKER
    )
    compile(code, "run_dataset.py", "exec")
    metadata = {
        "id": kernel_id,
        "title": kernel_id.rsplit("/", 1)[-1].replace("-", " "),
        "code_file": "run_dataset.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": gold_author_config is not None,
        "enable_tpu": False,
        "enable_internet": (
            gold_author_config is not None
            or source_gold_assertions_config is not None
            or temporal_alignment_config is not None
        ),
        "dataset_sources": [dataset_id] if dataset_id else [],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }
    result = {
        "namespace": "expand",
        "scope": "PRIVATE_GOLD_AUTHORING_TRANSPORT"
        if gold_author_config is not None
        else "PRIVATE_SOURCE_GOLD_ASSERTIONS_TRANSPORT"
        if source_gold_assertions_config is not None
        else "PRIVATE_DATASET_CONSTRUCTION_TRANSPORT",
        "kernel": metadata["id"],
        "files_sha256": input_hashes,
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
        "worker_sha256": hashlib.sha256(code.encode()).hexdigest(),
        "runtime_activated": False,
        "benchmark_executed": False,
        "responsible_person": "Trần Phúc Toàn",
    }
    if (
        cohort_config is not None
        or source_evidence_config is not None
        or source_gold_assertions_config is not None
        or temporal_alignment_config is not None
        or family_audit_config is not None
        or gold_author_config is not None
    ):
        result["original_config_sha256"] = original_config_sha256
        result["transport_config_sha256"] = input_hashes[
            cohort_config
            or source_evidence_config
            or source_gold_assertions_config
            or temporal_alignment_config
            or family_audit_config
            or gold_author_config
        ]
        result["input_dataset"] = dataset_id
    output_dir.mkdir(parents=True)
    (output_dir / "run_dataset.py").write_text(code, encoding="utf-8")
    if dataset_id is not None:
        transport = output_dir / "dataset"
        transport.mkdir()
        # Kaggle tự bung file .zip khi gắn dataset; .bin giữ đúng bytes/hash vận chuyển.
        (transport / "cohort_payload.bin").write_bytes(payload)
        (transport / "dataset-metadata.json").write_text(
            json.dumps(
                {
                    "id": dataset_id,
                    "title": dataset_id.rsplit("/", 1)[-1].replace("-", " "),
                    "licenses": [{"name": "other"}],
                    "description": "Input nghiên cứu riêng tư; không tái cấp phép nguồn. "
                    "Chỉ job dựng dữ liệu được đọc; không cấp nhãn cho runtime QA.",
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    for name, value in (("kernel-metadata.json", metadata), ("input_receipt.json", result)):
        (output_dir / name).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--source-dir", type=Path)
    source.add_argument("--cohort-config", type=Path)
    source.add_argument("--source-evidence-catalog", type=Path)
    source.add_argument("--source-assertions-pack", type=Path)
    source.add_argument("--family-dataset", type=Path)
    source.add_argument("--gold-author-manifest", type=Path)
    parser.add_argument("--gold-dir", type=Path)
    parser.add_argument("--history-gold", type=Path)
    parser.add_argument("--parent-family", type=Path)
    parser.add_argument("--dataset-dir", type=Path)
    parser.add_argument("--seed-dir", type=Path)
    parser.add_argument("--scope-config", type=Path)
    parser.add_argument("--identity-source", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--kernel-id", required=True)
    args = parser.parse_args(argv)
    if args.source_assertions_pack is not None:
        if args.dataset_dir is None:
            parser.error("Source assertions cần --dataset-dir")
        prepare_source_assertions_job(
            args.dataset_dir,
            args.source_assertions_pack,
            args.output_dir,
            kernel_id=args.kernel_id,
        )
    elif args.gold_author_manifest is not None:
        if args.dataset_dir is None or args.seed_dir is None:
            parser.error("Gold author cần --dataset-dir và --seed-dir")
        prepare_gold_author_job(
            args.dataset_dir,
            args.gold_author_manifest,
            args.seed_dir,
            args.output_dir,
            kernel_id=args.kernel_id,
        )
    elif args.family_dataset is not None:
        if args.gold_dir is None:
            parser.error("Family audit cần --gold-dir")
        if args.history_gold is not None:
            if args.parent_family is None:
                parser.error("Family lịch sử cần --parent-family")
            prepare_history_family_audit_job(
                args.family_dataset,
                args.gold_dir,
                args.parent_family,
                args.history_gold,
                args.output_dir,
                kernel_id=args.kernel_id,
            )
        else:
            prepare_family_audit_job(
                args.family_dataset, args.gold_dir, args.output_dir, kernel_id=args.kernel_id
            )
    elif args.source_evidence_catalog is not None:
        if args.scope_config is None or args.identity_source is None:
            parser.error("Source evidence cần --scope-config và --identity-source")
        prepare_source_evidence_job(
            args.source_evidence_catalog,
            args.scope_config,
            args.identity_source,
            args.output_dir,
            kernel_id=args.kernel_id,
        )
    elif args.cohort_config is not None:
        prepare_cohort_job(args.cohort_config, args.output_dir, kernel_id=args.kernel_id)
    else:
        prepare_dataset_job(args.source_dir, args.output_dir, kernel_id=args.kernel_id)
    mode = "GPU" if args.gold_author_manifest is not None else "CPU"
    print(f"Đã đóng job Kaggle {mode} riêng tư tại {args.output_dir}")


if __name__ == "__main__":
    main()

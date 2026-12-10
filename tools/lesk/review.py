#!/usr/bin/env python3
"""Prepare an independent blind review CSV and lock its verified gold labels."""
import argparse
import csv
import json
from pathlib import Path

try:
    from .sample import file_sha256, write_json
except ImportError:
    from sample import file_sha256, write_json

RESPONSE = ["baseline_correct", "gold_choice", "review_status", "reason"]
STATUSES = {"clear", "unclear", "missing_sense"}
GUIDE = """# Hướng dẫn gán nhãn mù

Hoàn thành tất cả các dòng trước khi mở prediction của bất kỳ thuật toán nào. Không đổi `candidate_id`, thứ tự dòng, thứ tự nghĩa hoặc stable sense ID.

1. Mở `blind-review.csv` bằng trình bảng tính có lưu CSV UTF-8.
2. Đọc câu đúng vị trí từ đích, baseline gloss và các gloss ứng viên trên cùng dòng. Chọn nghĩa theo ngữ cảnh, không chọn theo độ quen thuộc của gloss.
3. Điền `baseline_correct=yes` khi gloss hiện tại phù hợp ngữ cảnh. Điền `no` khi gloss hiện tại lệch nghĩa, kể cả khi đó là một nghĩa phổ biến của từ.
4. Chọn `gold_choice` là `S1`, `S2`, `S3` hoặc `S4` theo cột nghĩa phù hợp nhất. Sense ID ổn định và gloss tương ứng nằm ngay trên dòng đó.
5. Đặt `review_status=clear` khi có đủ ngữ cảnh và sense phù hợp. Chọn `unclear` khi câu không cho phép phân xử đáng tin. Chọn `missing_sense` khi nghĩa đúng không có trong các ứng viên. Hai trường hợp sau không cần `gold_choice` hay `baseline_correct`.
6. Ghi `reason` ngắn cho mọi dòng, nêu tín hiệu quyết định hoặc lý do loại.
7. Lưu file rồi chạy lệnh khóa từ gốc repository:

```bash
python tools/lesk/review.py lock --corpus .lexiread-local/lesk/corpus-locked.json --review .lexiread-local/lesk/review/blind-review.csv --out .lexiread-local/lesk/gold-reviewed.json
```

Lệnh khóa từ chối dòng `pending`, lựa chọn không hợp lệ hoặc dòng thiếu lý do. Đoạn sách và nhãn chỉ nằm trong `.lexiread-local`, không trong runtime.
"""


def fields():
    result = ["candidate_id", "split", "book", "lemma", "chapter", "sentence", "baseline_gloss"] + RESPONSE
    for number in range(1, 5):
        result.extend((f"S{number}_id", f"S{number}_gloss"))
    return result


def prepare(corpus, selection, out, corpus_sha=None):
    out.mkdir(parents=True, exist_ok=True)
    destination = out / "blind-review.csv"
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite an existing review: {destination}")
    rows = []
    for case in corpus["cases"]:
        native = case["native"]
        row = {
            "candidate_id": case["candidate_id"], "split": case["split"], "book": case["book"],
            "lemma": case["lemma"], "chapter": native["chapter"], "sentence": native["sentence"],
            "baseline_gloss": native["baseline_gloss"],
            "baseline_correct": "", "gold_choice": "", "review_status": "pending", "reason": "",
        }
        for number, sense in enumerate(selection["entries"][case["lemma"]], 1):
            row[f"S{number}_id"] = sense["id"]
            row[f"S{number}_gloss"] = sense["gloss"]
        rows.append(row)
    with destination.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields())
        writer.writeheader()
        writer.writerows(rows)
    write_json(out / "annotation-protocol.json", {
        "schema": "lexiread-lesk-blind-review-v1", "reviewer": "independent human user",
        "reviewer_blind_to_lesk": True, "corpus_sha256": corpus_sha,
        "cases": len(rows), "required_fields": RESPONSE, "allowed_statuses": sorted(STATUSES),
    })
    (out / "GUIDE.md").write_text(GUIDE, encoding="utf-8", newline="\n")
    return destination


def lock_labels(corpus, review_rows, corpus_sha, review_sha, reviewer="independent human user"):
    expected = {case["candidate_id"]: case for case in corpus["cases"]}
    supplied = {}
    results = []
    pending = []
    for row in review_rows:
        identifier = row["candidate_id"]
        if identifier in supplied:
            raise ValueError(f"Duplicate review row: {identifier}")
        if identifier not in expected:
            raise ValueError(f"Unknown candidate in review: {identifier}")
        supplied[identifier] = True
        status = row["review_status"].strip()
        reason = row["reason"].strip()
        choice = row["gold_choice"].strip()
        baseline = row["baseline_correct"].strip()
        if status == "pending" or status not in STATUSES:
            pending.append(f"{identifier}: {status or 'empty'}")
            continue
        if len(reason) < 3:
            raise ValueError(f"A short independent reason is required for {identifier}")
        if status == "clear":
            options = {f"S{number}" for number in range(1, 5) if row.get(f"S{number}_id", "").strip()}
            if choice not in options:
                raise ValueError(f"Invalid gold choice {choice!r} for {identifier}")
            if baseline not in {"yes", "no"}:
                raise ValueError(f"baseline_correct must be yes/no for {identifier}")
            sense_id = row[f"{choice}_id"]
            candidate_ids = [row[f"S{number}_id"] for number in range(1, 5) if row.get(f"S{number}_id", "").strip()]
            baseline_correct = baseline == "yes"
        else:
            sense_id = None
            candidate_ids = [row[f"S{number}_id"] for number in range(1, 5) if row.get(f"S{number}_id", "").strip()]
            baseline_correct = None
        results.append({
            "candidate_id": identifier, "review_status": status, "gold_sense_id": sense_id,
            "candidate_sense_ids": candidate_ids, "baseline_correct": baseline_correct,
            "reason": reason, "reviewer": reviewer,
            "independent_human_review": reviewer == "independent human user", "blind_to_lesk": True,
        })
    if pending:
        raise ValueError(f"{len(pending)} reviews are pending or invalid: " + ", ".join(pending[:10]))
    missing = sorted(set(expected) - set(supplied))
    extra = sorted(set(supplied) - set(expected))
    if missing or extra:
        raise ValueError(f"Review/corpus mismatch: missing={missing}, extra={extra}")
    return {
        "schema": "lexiread-lesk-reviewed-gold-v1", "corpus_sha256": corpus_sha,
        "review_csv_sha256": review_sha, "cases": results,
    }


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("--corpus", type=Path, required=True)
    prepare_parser.add_argument("--senses", type=Path, required=True)
    prepare_parser.add_argument("--out-dir", type=Path, required=True)
    lock_parser = commands.add_parser("lock")
    lock_parser.add_argument("--corpus", type=Path, required=True)
    lock_parser.add_argument("--review", type=Path, required=True)
    lock_parser.add_argument("--out", type=Path, required=True)
    lock_parser.add_argument("--reviewer", default="independent human user")
    args = parser.parse_args()
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    if args.command == "prepare":
        selection = json.loads(args.senses.read_text(encoding="utf-8"))
        output = prepare(corpus, selection, args.out_dir, file_sha256(args.corpus))
        print(f"BLIND REVIEW cases={len(corpus['cases'])} path={output}")
    else:
        with args.review.open(encoding="utf-8-sig", newline="") as source:
            rows = list(csv.DictReader(source))
        result = lock_labels(corpus, rows, file_sha256(args.corpus), file_sha256(args.review), args.reviewer)
        write_json(args.out, result)
        print(f"GOLD LOCKED cases={len(result['cases'])} path={args.out}")


if __name__ == "__main__":
    main()

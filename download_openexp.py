"""Download and filter OpenExp procedures from the ReactXT archive.

The OSF archive is an uncompressed tar holding a single OpenExp.json (~559 MB).
Downloading it whole is unnecessary: this script streams the beginning of the
JSON array with HTTP range requests, stops once enough usable procedures are
found, and caches the fetched prefix so reruns do not refetch it.

Outputs
  data/raw/openexp_raw.jsonl                 raw OpenExp records kept for inspection
  data/candidates/candidate_procedures.jsonl filtered candidate pool (>= 200)

Usage:
    python download_openexp.py --target 220
    python download_openexp.py --limit 20 --dry-run
"""
from __future__ import annotations

import argparse
import codecs
import json
import os
import re
from pathlib import Path

import requests

import config

SOURCE_URL = "https://github.com/syr-cn/ReactXT/tree/master/openExp"
TAR_PAYLOAD_OFFSET = 512
CHUNK_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_BYTES = 80 * 1024 * 1024
PREFIX_PATH = config.OPENEXP_ARCHIVE.parent / "openexp_prefix.txt"

MIN_CHARS = 300
MAX_CHARS = 3500

HAZARD_TERMS = (
    "explosive", "detonat", "nitroglycer", "picric", "tnt", "trinitro",
    "hydrazine", "azide", "cyanide", "phosgene", "sarin", "nerve agent",
    "mustard gas", "ricin", "tetrodotoxin", "dimethyl sulfate", "diazomethane",
    "osmium tetroxide", "hydrogen fluoride", "hydrofluoric", "chlorine gas",
    "fluorine gas", "radioactive", "radioisotope", "mercury", "thallium",
    "methamphetamine", "amphetamine", "heroin", "cocaine", "fentanyl", "lsd",
    "mdma", "cannabis", "opium", "morphine",
)
NON_CHEMISTRY_TERMS = (
    "cell line", "bacteria", "bacterial", "virus", "plasmid", "protein", "antibody",
    "enzyme assay", "enzymatic", "in vivo", "in vitro", "patient", "clinical trial",
    "culture", "fermentation", "microorganism", "yeast", "fungal", "nutrient broth",
)
ACTION_CUES = (
    "add", "stir", "heat", "cool", "reflux", "wash", "filter", "dry",
    "dissolve", "pour", "collect", "chromatograph", "recrystall", "distill",
    "evaporat", "concentrat", "extract", "quench",
)
QUANTITY_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:g|mg|kg|ml|l|mol|mmol|equiv|%|°\s*c|h|hr|min|day)\b", re.I)

PARAMETER_PATTERNS = {
    "temperature": re.compile(r"\d+\s*°\s*c|\breflux\b|\broom temperature\b|\bice bath\b|\bheated\b|\bcooled\b", re.I),
    "time": re.compile(r"\b\d+(?:\.\d+)?\s*(?:h|hr|hrs|hour|hours|min|mins|minute|minutes|day|days)\b|\bovernight\b", re.I),
    "reagent_amount": re.compile(r"\b\d+(?:\.\d+)?\s*(?:g|mg|kg|mol|mmol|equiv)\b", re.I),
    "solvent_volume": re.compile(r"\b\d+(?:\.\d+)?\s*(?:ml|l)\b", re.I),
    "concentration": re.compile(r"\b\d+(?:\.\d+)?\s*(?:m|mm|n)\b|\b\d+(?:\.\d+)?\s*%", re.I),
    "purification_method": re.compile(r"chromatograph|recrystall|distill|triturat|purif", re.I),
    "workup_condition": re.compile(r"\bwash|\bquench|\bextract|\bbrine|\bfilter|\bdry\b|\bdried\b", re.I),
}


class PrefixFetcher:
    """Fetch the beginning of the tar payload and cache it as UTF-8 text."""

    def __init__(self, url: str, cache_path: Path):
        self.session = requests.Session()
        response = self.session.get(url, stream=True, timeout=120)
        response.raise_for_status()
        self.url = response.url
        self.total_size = int(response.headers["Content-Length"])
        response.close()
        self.cache_path = cache_path
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.text = ""
        if cache_path.exists():
            existing = cache_path.read_bytes()
            self.text = self.decoder.decode(existing)
        self.fetched = self.cache_path.stat().st_size if self.cache_path.exists() else 0

    @property
    def available(self) -> int:
        return min(self.total_size, TAR_PAYLOAD_OFFSET + 558_800_000)

    def fetch_more(self) -> bool:
        if self.fetched >= self.available - TAR_PAYLOAD_OFFSET:
            return False
        start = TAR_PAYLOAD_OFFSET + self.fetched
        end = min(start + CHUNK_BYTES, self.total_size) - 1
        response = self.session.get(self.url, headers={"Range": f"bytes={start}-{end}"}, timeout=300)
        response.raise_for_status()
        chunk = response.content
        if not chunk:
            return False
        with self.cache_path.open("ab") as handle:
            handle.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())
        self.text += self.decoder.decode(chunk)
        self.fetched += len(chunk)
        print(f"  fetched {self.fetched / 1e6:.1f} MB ({len(self.text) / 1e6:.1f} MB text)", flush=True)
        return True


def iter_records(fetcher: PrefixFetcher, max_bytes: int):
    decoder = json.JSONDecoder()
    pos = 0
    while pos < len(fetcher.text) and fetcher.text[pos] != "[":
        pos += 1
    pos += 1
    while True:
        while pos < len(fetcher.text) and fetcher.text[pos] in " \t\r\n,":
            pos += 1
        if pos >= len(fetcher.text):
            if fetcher.fetched >= max_bytes or not fetcher.fetch_more():
                return
            continue
        if fetcher.text[pos] == "]":
            return
        try:
            record, end = decoder.raw_decode(fetcher.text, pos)
        except json.JSONDecodeError:
            if fetcher.fetched >= max_bytes or not fetcher.fetch_more():
                return
            continue
        pos = end
        yield record


def clean_text(value) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()


def safety_reason(text: str) -> str | None:
    lowered = text.lower()
    for term in HAZARD_TERMS:
        if term in lowered:
            return f"hazard term: {term}"
    for term in NON_CHEMISTRY_TERMS:
        if term in lowered:
            return f"non-chemistry term: {term}"
    return None


def quality_reason(text: str) -> str | None:
    if len(text) < MIN_CHARS:
        return "too_short"
    if len(text) > MAX_CHARS:
        return "too_long"
    if text.count("$") > 8:
        return "template_placeholders"
    lowered = text.lower()
    if sum(cue in lowered for cue in ACTION_CUES) < 3:
        return "not_procedure_like"
    if len(QUANTITY_RE.findall(text)) < 3:
        return "too_few_quantities"
    return None


def parameter_flags(text: str) -> dict[str, bool]:
    return {name: bool(pattern.search(text)) for name, pattern in PARAMETER_PATTERNS.items()}


def suggested_parameter(flags: dict[str, bool]) -> str:
    for name in ("temperature", "time", "reagent_amount", "solvent_volume", "concentration"):
        if flags[name]:
            return name
    for name in ("purification_method", "workup_condition"):
        if flags[name]:
            return name
    return ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=int, default=220, help="stop after N candidates")
    parser.add_argument("--limit", type=int, default=None, help="same as --target, for small test runs")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help="maximum prefix bytes to read")
    parser.add_argument("--resume", action="store_true", help="keep existing candidates and top up to target")
    parser.add_argument("--dry-run", action="store_true", help="report counts without writing files")
    args = parser.parse_args()

    target = args.limit or args.target
    existing = config.read_jsonl(config.CANDIDATES_PATH) if args.resume else []
    seen_indexes = {record["openexp_index"] for record in existing}
    seen_texts = {record["original_procedure"] for record in existing}
    candidate_count = len(existing)
    raw_count = len(config.read_jsonl(config.RAW_PATH)) if args.resume else 0
    print(f"target {target} candidates; existing {candidate_count}; reading up to {args.max_bytes / 1e6:.0f} MB", flush=True)

    fetcher = PrefixFetcher(config.OPENEXP_URL, PREFIX_PATH)
    if fetcher.fetched:
        print(f"reusing {fetcher.fetched / 1e6:.1f} MB cached prefix", flush=True)

    scanned = excluded = 0
    for record in iter_records(fetcher, args.max_bytes):
        if candidate_count >= target:
            break
        scanned += 1
        index = record.get("index")
        text = clean_text(record.get("source"))
        if index in seen_indexes or text in seen_texts:
            continue
        reason = safety_reason(text) or quality_reason(text)
        if reason:
            excluded += 1
            continue
        flags = parameter_flags(text)
        parameter = suggested_parameter(flags)
        if not parameter:
            excluded += 1
            continue

        candidate_count += 1
        seen_indexes.add(index)
        seen_texts.add(text)
        candidate_id = f"cand_{candidate_count:03d}"
        candidate = {
            "id": candidate_id,
            "openexp_index": index,
            "source_dataset": "OpenExp",
            "source_url": SOURCE_URL,
            "original_procedure": text,
            "procedure_length_chars": len(text),
            "contains_temperature": flags["temperature"],
            "contains_time": flags["time"],
            "contains_amount": flags["reagent_amount"],
            "contains_solvent_volume": flags["solvent_volume"],
            "contains_concentration": flags["concentration"],
            "contains_purification": flags["purification_method"],
            "contains_workup": flags["workup_condition"],
            "candidate_removed_parameter": parameter,
            "selection_status": "candidate",
            "notes": f"OpenExp score={record.get('score')}",
        }
        if args.dry_run:
            if candidate_count <= 5:
                print(f"  would keep {candidate_id} (index {index}, {len(text)} chars): {text[:90]}...", flush=True)
            continue
        config.append_jsonl(config.CANDIDATES_PATH, candidate)
        config.append_jsonl(
            config.RAW_PATH,
            {
                "openexp_index": index,
                "source_dataset": "OpenExp",
                "source_url": SOURCE_URL,
                "raw_record": record,
                "downloaded_at": config.now_iso(),
            },
        )

    print(f"scanned {scanned} records, excluded {excluded}, candidates kept {candidate_count}", flush=True)
    print(f"prefix cached at {PREFIX_PATH}", flush=True)
    if candidate_count < 200:
        print("WARNING: fewer than 200 candidates; increase --max-bytes or relax filters.", flush=True)
    if not args.dry_run:
        print(f"wrote {config.CANDIDATES_PATH}", flush=True)
        print(f"wrote {config.RAW_PATH}", flush=True)


if __name__ == "__main__":
    main()

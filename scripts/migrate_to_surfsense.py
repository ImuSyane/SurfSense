#!/usr/bin/env python3
"""Hybrid NotebookLM + Open-Notebook migration into SurfSense (surfsense-export/1).

1. Reads all 20 already-migrated notebooks instantaneously from local Open-Notebook API.
2. Pulls the remaining 3 notebooks, any missing sources, saved notes, and Q&A chat
   histories from Google NotebookLM via `notebooklm` CLI.
3. Packages everything into a deterministic `surfsense-export/1` ZIP bundle and
   submits it to SurfSense's `POST /migration/import`.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from zipfile import ZIP_DEFLATED, ZipFile

DEFAULT_ONB_URL = os.environ.get("OPEN_NOTEBOOK_API_URL", "http://127.0.0.1:5055")
DEFAULT_ONB_TOKEN = os.environ.get("OPEN_NOTEBOOK_PASSWORD", "")
DEFAULT_DATA_DIR = Path(
    os.environ.get(
        "SURFSENSE_LOCAL_DATA_DIR",
        str(Path(__file__).resolve().parent.parent / "surfsense_data"),
    )
)


def stable_id(seed: str) -> int:
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(digest[:6], "big") or 1


def sanitize_filename(title: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", title).strip().strip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)[:80].strip()
    if not cleaned:
        cleaned = "Untitled"
    if cleaned.lower() in {"index", "log"}:
        cleaned = f"{cleaned}_"
    return cleaned


def utc_iso(raw: str | None = None) -> str:
    if raw:
        try:
            norm = raw.replace("Z", "+00:00")
            dt = datetime.fromisoformat(norm)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.isoformat()
        except ValueError:
            pass
    return datetime.now(UTC).isoformat()


def onb_get(base_url: str, token: str, path: str) -> object:
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def nlm_json(*args: str) -> dict:
    proc = subprocess.run(
        ["notebooklm", *args, "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "unknown CLI error"
        raise RuntimeError(f"notebooklm {' '.join(args)}: {detail}")
    return json.loads(proc.stdout)


def format_markdown(title: str, body: str, source_type: str, origin_url: str | None = None) -> str:
    body_clean = body.replace("\x00", "").strip()
    frontmatter = [
        "---",
        f"title: {json.dumps(title, ensure_ascii=False)}",
        f"source: {source_type}",
    ]
    if origin_url:
        frontmatter.append(f"resource: {json.dumps(origin_url, ensure_ascii=False)}")
    frontmatter.append("---")
    frontmatter.append("")
    return "\n".join(frontmatter) + body_clean + "\n"


def fetch_onb_sources(onb_url: str, onb_token: str, onb_nb_id: str) -> list[dict]:
    q = urllib.parse.quote(onb_nb_id, safe="")
    stubs: list[dict] = []
    offset = 0
    while True:
        page = onb_get(
            onb_url, onb_token, f"/api/sources?notebook_id={q}&limit=100&offset={offset}"
        )
        if not isinstance(page, list) or not page:
            break
        stubs.extend(page)
        if len(page) < 100:
            break
        offset += 100
    if not stubs:
        return []

    def _one(stub: dict) -> dict | None:
        sid = stub.get("id")
        if not sid:
            return None
        detail = onb_get(onb_url, onb_token, f"/api/sources/{urllib.parse.quote(sid, safe='')}")
        if not isinstance(detail, dict):
            return None
        text = (detail.get("full_text") or "").strip()
        if not text:
            return None
        asset = detail.get("asset") or {}
        origin_url = asset.get("url") if isinstance(asset, dict) else None
        return {
            "key": f"onb:{sid}",
            "title": (detail.get("title") or stub.get("title") or sid).strip(),
            "text": text,
            "origin_url": origin_url,
            "source_type": "OPEN_NOTEBOOK_SOURCE",
        }

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_one, stubs))
    return [r for r in results if r is not None]


def fetch_nlm_sources(nlm_id: str, existing_titles: set[str] | None = None) -> tuple[list[dict], int]:
    listing = nlm_json("source", "list", "-n", nlm_id).get("sources", [])
    docs: list[dict] = []
    failures = 0
    for src in listing:
        sid = src.get("id")
        title = (src.get("title") or sid or "Untitled").strip()
        if existing_titles and title in existing_titles:
            continue
        if not sid:
            continue
        try:
            ft = nlm_json("source", "fulltext", "-n", nlm_id, sid)
            content = (ft.get("content") or "").strip()
            if not content:
                continue
            docs.append({
                "key": f"nlm:src:{nlm_id}:{sid}",
                "title": title,
                "text": content,
                "origin_url": src.get("url"),
                "source_type": "NOTEBOOKLM_SOURCE",
            })
        except Exception as exc:
            failures += 1
            print(f"    [warn] failed source {title!r} in {nlm_id[:8]}: {exc}", file=sys.stderr)
    return docs, failures


def fetch_nlm_notes_and_chats(nlm_id: str, created_iso: str) -> tuple[list[dict], list[dict]]:
    notes_docs: list[dict] = []
    threads: list[dict] = []

    try:
        note_data = nlm_json("note", "list", "-n", nlm_id)
        for note in note_data.get("notes", []):
            nid = note.get("id")
            ntitle = (note.get("title") or f"Note {nid}").strip()
            content = (note.get("content") or note.get("text") or "").strip()
            if not content and nid:
                try:
                    nd = nlm_json("note", "get", "-n", nlm_id, str(nid))
                    content = (nd.get("content") or nd.get("text") or "").strip()
                except Exception:
                    content = ""
            if content:
                notes_docs.append({
                    "key": f"nlm:note:{nlm_id}:{nid}",
                    "title": ntitle,
                    "text": content,
                    "origin_url": None,
                    "source_type": "NOTEBOOKLM_NOTE",
                    "subfolder": "Notes",
                })
    except Exception as exc:
        print(f"    [warn] note list skipped for {nlm_id[:8]}: {exc}", file=sys.stderr)

    try:
        hist = nlm_json("history", "-n", nlm_id)
        qa_pairs = hist.get("qa_pairs") or []
        if qa_pairs:
            conv_id = hist.get("conversation_id") or nlm_id
            messages: list[dict] = []
            for turn in qa_pairs:
                q = (turn.get("question") or "").strip()
                a = (turn.get("answer") or "").strip()
                if q:
                    messages.append({
                        "role": "user",
                        "text": q,
                        "citations": [],
                        "created_at": created_iso,
                    })
                if a:
                    messages.append({
                        "role": "assistant",
                        "text": a,
                        "citations": [],
                        "created_at": created_iso,
                    })
            if messages:
                first_q = (qa_pairs[0].get("question") or "NotebookLM 对话记录").strip()
                threads.append({
                    "id": stable_id(f"nlm:chat:{nlm_id}:{conv_id}"),
                    "title": first_q[:60],
                    "created_at": created_iso,
                    "messages": messages,
                })
    except Exception as exc:
        print(f"    [warn] history skipped for {nlm_id[:8]}: {exc}", file=sys.stderr)

    return notes_docs, threads


def fetch_onb_chats(onb_url: str, onb_token: str, onb_nb_id: str) -> list[dict]:
    threads: list[dict] = []
    try:
        q = urllib.parse.quote(onb_nb_id, safe="")
        sessions = onb_get(onb_url, onb_token, f"/api/chat/sessions?notebook_id={q}")
        if not isinstance(sessions, list):
            return []
        for sess in sessions:
            sid = sess.get("id")
            if not sid:
                continue
            detail = onb_get(onb_url, onb_token, f"/api/chat/sessions/{urllib.parse.quote(sid, safe='')}")
            if not isinstance(detail, dict):
                continue
            raw_msgs = detail.get("messages") or []
            msgs: list[dict] = []
            for m in raw_msgs:
                mtype = m.get("type") or m.get("role")
                role = "user" if mtype in ("human", "user") else ("assistant" if mtype in ("ai", "assistant") else None)
                text = (m.get("content") or m.get("text") or "").strip()
                if role and text:
                    msgs.append({
                        "role": role,
                        "text": text,
                        "citations": [],
                        "created_at": utc_iso(m.get("timestamp") or detail.get("created")),
                    })
            if msgs:
                threads.append({
                    "id": stable_id(f"onb:chat:{sid}"),
                    "title": (detail.get("title") or sess.get("title") or "Open Notebook 对话")[:80],
                    "created_at": utc_iso(detail.get("created")),
                    "messages": msgs,
                })
    except Exception:
        pass
    return threads


def upload_bundle(api_url: str, zip_path: Path) -> dict:
    boundary = f"----SurfSenseBoundary{uuid.uuid4().hex}"
    payload = io.BytesIO()
    payload.write(f"--{boundary}\r\n".encode())
    payload.write(
        f'Content-Disposition: form-data; name="file"; filename="{zip_path.name}"\r\n'
        f"Content-Type: application/zip\r\n\r\n".encode()
    )
    payload.write(zip_path.read_bytes())
    payload.write(f"\r\n--{boundary}--\r\n".encode())
    body = payload.getvalue()

    req = urllib.request.Request(
        f"{api_url.rstrip('/')}/migration/import",
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body)),
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--onb-url", default=DEFAULT_ONB_URL)
    parser.add_argument("--onb-token", default=DEFAULT_ONB_TOKEN)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--skip-upload", action="store_true")
    args = parser.parse_args()

    api_url_file = args.data_dir / "api-url"
    surfsense_api = api_url_file.read_text().strip() if api_url_file.exists() else ""

    print("1. Reading NotebookLM list and local Open-Notebook list...")
    nlm_notebooks = nlm_json("list").get("notebooks", [])
    onb_list = onb_get(args.onb_url, args.onb_token, "/api/notebooks")
    assert isinstance(onb_list, list)
    onb_by_name = {(n.get("name") or "").strip(): n for n in onb_list}

    print(f"   Found {len(nlm_notebooks)} NotebookLM notebooks ({len(onb_by_name)} in Open-Notebook).")

    archive_files: dict[str, bytes] = {}
    manifest_workspaces: list[dict] = []
    total_docs = 0
    total_threads = 0
    total_failures = 0

    for idx, nlm_nb in enumerate(nlm_notebooks, start=1):
        nlm_id = nlm_nb["id"]
        title = (nlm_nb.get("title") or f"Notebook {nlm_id[:8]}").strip()
        ws_id = stable_id(f"workspace:{nlm_id}")
        created_iso = utc_iso(nlm_nb.get("created_at") or nlm_nb.get("created"))

        onb_match = onb_by_name.get(title)
        docs: list[dict] = []
        if onb_match and (onb_match.get("source_count") or 0) > 0:
            docs = fetch_onb_sources(args.onb_url, args.onb_token, onb_match["id"])
            origin_tag = f"open-notebook ({len(docs)} local sources)"
        else:
            docs, fail_cnt = fetch_nlm_sources(nlm_id)
            total_failures += fail_cnt
            origin_tag = f"notebooklm-py ({len(docs)} remote sources)"

        note_docs, nlm_threads = fetch_nlm_notes_and_chats(nlm_id, created_iso)
        docs.extend(note_docs)

        threads = list(nlm_threads)
        if onb_match:
            threads.extend(fetch_onb_chats(args.onb_url, args.onb_token, onb_match["id"]))

        used_paths: set[str] = set()
        ws_docs_manifest: list[dict] = []
        for doc in docs:
            base = sanitize_filename(doc["title"])
            subfolder = doc.get("subfolder")
            folder_prefix = f"workspaces/{ws_id}/documents/{subfolder}" if subfolder else f"workspaces/{ws_id}/documents"
            candidate = f"{folder_prefix}/{base}.md"
            suffix_n = 2
            while candidate.lower() in used_paths:
                candidate = f"{folder_prefix}/{base}_{suffix_n}.md"
                suffix_n += 1
            used_paths.add(candidate.lower())

            md_bytes = format_markdown(
                doc["title"],
                doc["text"],
                doc["source_type"],
                doc.get("origin_url"),
            ).encode("utf-8")
            archive_files[candidate] = md_bytes
            ws_docs_manifest.append({
                "id": stable_id(doc["key"]),
                "path": candidate,
                "title": doc["title"],
                "source": doc["source_type"],
            })

        chats_path = f"workspaces/{ws_id}/chats.json"
        archive_files[chats_path] = json.dumps(threads, ensure_ascii=False, indent=2).encode("utf-8")

        manifest_workspaces.append({
            "id": ws_id,
            "name": title,
            "chats": chats_path,
            "documents": ws_docs_manifest,
        })
        total_docs += len(ws_docs_manifest)
        total_threads += len(threads)
        print(
            f"   [{idx:02d}/{len(nlm_notebooks)}] {title} -> {origin_tag}, "
            f"notes={len(note_docs)}, chats={len(threads)}"
        )

    manifest = {
        "format": "surfsense-export/1",
        "workspaces": manifest_workspaces,
    }
    out_dir = args.data_dir / "imports_archive"
    out_dir.mkdir(parents=True, exist_ok=True)
    bundle_path = out_dir / "notebooklm_hybrid_bundle.zip"

    with ZipFile(bundle_path, "w", compression=ZIP_DEFLATED) as zf:
        # Contract 3 rule: manifest.json MUST be the first entry in the archive.
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for rel_path, content in archive_files.items():
            zf.writestr(rel_path, content)

    size_mb = bundle_path.stat().st_size / (1024 * 1024)
    print(
        f"\n2. Built bundle: {bundle_path} ({size_mb:.2f} MB) | "
        f"workspaces={len(manifest_workspaces)}, documents={total_docs}, threads={total_threads}"
    )

    if not args.skip_upload:
        if not surfsense_api:
            raise RuntimeError(f"SurfSense API URL not found at {api_url_file}")
        print(f"3. Importing bundle into SurfSense ({surfsense_api}/migration/import)...")
        accepted = upload_bundle(surfsense_api, bundle_path)
        imported_ws = accepted.get("workspaces", [])
        print(f"   Import accepted! Created/matched {len(imported_ws)} workspaces in SurfSense.")

    return 1 if total_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

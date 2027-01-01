#!/usr/bin/env python3
"""
APK Automation Script
---------------------
Har repo (v1-v5) ke input/ folder se APK leta hai, API pe process karwata hai,
aur modified APK ko output/ folder me commit karta hai.

API Flow (verified):
  POST /intake            -> multipart 'file'  => {"job_id": "...", "status": "QUEUED"}
  GET  /status/<job_id>   -> {"status": "QUEUED|PROCESSING|COMPLETED|FAILED", ...}
  GET  /takeout/<job_id>  -> modified APK binary (status COMPLETED hone par hi)

Env vars:
  GH_TOKEN   (required) GitHub token, repo scope ke saath
  API_BASE   (optional) default: http://13.211.197.70:8080
  REPOS      (optional) comma-separated repo names, default: v1,v2,v3,v4,v5
  GH_OWNER   (optional) default: xocallvideocallwithgirls
  FORCE      (optional) "1" ho to output pehle se ho tab bhi dobara process karega
"""

import os
import sys
import time
import hashlib
import base64
import json
import urllib.request
import urllib.error
import mimetypes
import uuid
import shutil
from urllib.parse import quote

# ---------------- Config ----------------
GH_TOKEN = os.environ.get("GH_TOKEN", "").strip()
API_BASE = os.environ.get("API_BASE", "http://13.211.197.70:8080").rstrip("/")
GH_OWNER = os.environ.get("GH_OWNER", "xocallvideocallwithgirls")
REPOS = [r.strip() for r in os.environ.get("REPOS", "v1,v2,v3,v4,v5").split(",") if r.strip()]
FORCE = os.environ.get("FORCE", "0").strip().lower() in ("1", "true", "yes")

GH_API = "https://api.github.com"
POLL_INTERVAL = 10          # seconds, /status poll gap
POLL_TIMEOUT = 1800         # seconds, ek job ke liye max wait (30 min)
DOWNLOAD_CHUNK = 1024 * 1024


def log(*args):
    print("[%s]" % time.strftime("%H:%M:%S"), *args, flush=True)


# ---------------- HTTP helpers ----------------
def gh_request(method, path, data=None, raw=False):
    """GitHub API request. data dict ho to JSON bhejega."""
    url = GH_API + quote(path, safe="/:@")
    body = None
    headers = {
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "apk-automation",
    }
    if data is not None and not raw:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    elif raw and data is not None:
        body = data
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            content = resp.read()
            if raw:
                return resp.status, content
            return resp.status, json.loads(content) if content else {}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode(errors="replace")
        if e.code == 404:
            return 404, {}
        raise RuntimeError(f"GitHub API {method} {path} failed: HTTP {e.code} {err_body[:300]}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"GitHub API {method} {path} network error: {e}")


def download_to_file(url, dest):
    """Download (GitHub raw / API download_url) to local file."""
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github.raw",
        "User-Agent": "apk-automation",
    })
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest, "wb") as f:
        while True:
            chunk = resp.read(DOWNLOAD_CHUNK)
            if not chunk:
                break
            f.write(chunk)


def sha256_of_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(DOWNLOAD_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------- APK Engine API ----------------
def api_upload(file_path):
    """POST /intake multipart file -> job_id"""
    boundary = "----apk" + uuid.uuid4().hex
    filename = os.path.basename(file_path)
    ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    with open(file_path, "rb") as f:
        file_bytes = f.read()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {ctype}\r\n\r\n"
    ).encode() + file_bytes + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        API_BASE + "/intake", data=body, method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = json.loads(resp.read().decode())
    job_id = data.get("job_id")
    if not job_id:
        raise RuntimeError(f"/intake response me job_id nahi mila: {data}")
    log(f"  Upload OK -> job_id={job_id} status={data.get('status')}")
    return job_id


def api_wait(job_id):
    """GET /status/<job_id> poll karo jab tak COMPLETED/FAILED na aaye."""
    start = time.time()
    last = None
    while True:
        req = urllib.request.Request(API_BASE + f"/status/{job_id}")
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode())
        status = (data.get("status") or "").upper()
        if status != last:
            log(f"  [{job_id}] status: {status}" + (f" error={data.get('error')}" if data.get("error") else ""))
            last = status
        if status == "COMPLETED":
            return data
        if status in ("FAILED", "ERROR"):
            raise RuntimeError(f"Job {job_id} FAILED: {data}")
        if time.time() - start > POLL_TIMEOUT:
            raise RuntimeError(f"Job {job_id} timeout ({POLL_TIMEOUT}s) status={status}")
        time.sleep(POLL_INTERVAL)


def api_download(job_id, dest):
    """GET /takeout/<job_id> -> modified APK file"""
    req = urllib.request.Request(API_BASE + f"/takeout/{job_id}")
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest, "wb") as f:
        while True:
            chunk = resp.read(DOWNLOAD_CHUNK)
            if not chunk:
                break
            f.write(chunk)
    size = os.path.getsize(dest)
    if size == 0:
        raise RuntimeError(f"Takeout file empty hai job {job_id}")
    log(f"  Downloaded modified APK: {size} bytes")


# ---------------- GitHub repo helpers ----------------
def list_input_apks(repo):
    """repo ke input/ folder me .apk files ki list lao."""
    status, data = gh_request("GET", f"/repos/{GH_OWNER}/{repo}/contents/input")
    if status == 404:
        log(f"  input/ folder nahi mila")
        return []
    apks = [x for x in data if x.get("type") == "file" and x.get("name", "").lower().endswith(".apk")]
    return apks


def get_file_sha(repo, path):
    """File ka current SHA (ho to), warna None."""
    status, data = gh_request("GET", f"/repos/{GH_OWNER}/{repo}/contents/{path}")
    if status == 404:
        return None
    return data.get("sha")


def commit_file(repo, path, file_path, message):
    """Local file ko repo me commit karo (create ya update)."""
    with open(file_path, "rb") as f:
        content_b64 = base64.b64encode(f.read()).decode()
    payload = {"message": message, "content": content_b64}
    existing_sha = get_file_sha(repo, path)
    if existing_sha:
        payload["sha"] = existing_sha
    status, resp = gh_request("PUT", f"/repos/{GH_OWNER}/{repo}/contents/{path}", data=payload)
    log(f"  Committed -> {repo}/{path} (HTTP {status})")


def stage_output(repo, input_name, source_file=None):
    """Stage this repo's output APK for the current Actions run artifact."""
    artifact_dir = os.path.join(os.environ.get("GITHUB_WORKSPACE", os.getcwd()), "run-output", repo)
    os.makedirs(artifact_dir, exist_ok=True)
    dest = os.path.join(artifact_dir, input_name)
    if source_file:
        shutil.copyfile(source_file, dest)
    else:
        status, data = gh_request("GET", f"/repos/{GH_OWNER}/{repo}/contents/output/{input_name}")
        if status == 404 or not data.get("download_url"):
            return False
        download_to_file(data["download_url"], dest)
    log(f"  Staged artifact -> run-output/{repo}/{input_name}")
    return True


def already_processed(repo, input_name, input_sha):
    """
    Output me same naam ki file pehle se hai aur uska content
    input ke SHA256 se match kare to skip karo.
    Output filename convention: input file ka naam hi output me rakha jayega,
    aur andar ek sidecar .sha256 file me input ka hash save hoga.
    """
    out_path = f"output/{input_name}"
    out_sha_path = f"output/{input_name}.sha256"
    if get_file_sha(repo, out_path) is None:
        return False
    # sidecar hash check
    status, data = gh_request("GET", f"/repos/{GH_OWNER}/{repo}/contents/{out_sha_path}")
    if status == 404:
        return False
    try:
        saved = base64.b64decode(data["content"]).decode().strip()
    except Exception:
        return False
    return saved == input_sha


# ---------------- Ek repo process karo ----------------
def process_repo(repo):
    log(f"=== Repo: {repo} ===")
    apks = list_input_apks(repo)
    if not apks:
        log("  Koi APK nahi mila input/ me, skip.")
        return 0

    processed = 0
    for apk in apks:
        name = apk["name"]
        log(f"  APK: {name} ({apk['size']} bytes)")
        tmp_in = f"/tmp/{repo}_in.apk"
        tmp_out = f"/tmp/{repo}_out.apk"

        # Download
        log("  Downloading input APK...")
        download_to_file(apk["download_url"], tmp_in)
        in_hash = sha256_of_file(tmp_in)
        log(f"  Input SHA256: {in_hash[:16]}...")

        # Pehle se processed hai?
        if not FORCE and already_processed(repo, name, in_hash):
            log("  Pehle se processed hai (same hash), skip.")
            stage_output(repo, name)
            continue

        # API pe bhejo
        job_id = api_upload(tmp_in)
        api_wait(job_id)
        api_download(job_id, tmp_out)

        # Output folder me commit karo (same naam)
        out_path = f"output/{name}"
        commit_file(repo, out_path, tmp_out,
                    f"chore: processed APK for {repo} ({name}) [job {job_id}]")

        # Actions run ke downloadable artifact ke liye APK local workspace me stage karo.
        stage_output(repo, name, tmp_out)

        # Hash sidecar bhi commit karo taaki next run me pata chale same hai ya nahi
        hash_file = f"/tmp/{repo}_hash.txt"
        with open(hash_file, "w") as f:
            f.write(in_hash)
        commit_file(repo, f"output/{name}.sha256", hash_file,
                    f"chore: hash for {repo}/{name}")

        processed += 1
        log(f"  DONE: {repo}/{out_path}")

    return processed


def main():
    if not GH_TOKEN:
        print("ERROR: GH_TOKEN env var set karo", file=sys.stderr)
        sys.exit(1)
    log(f"APK Automation shuru. Owner={GH_OWNER} Repos={REPOS} API={API_BASE} FORCE={FORCE}")
    total = 0
    failed = []
    for repo in REPOS:
        try:
            total += process_repo(repo)
        except Exception as e:
            log(f"  ERROR {repo}: {e}")
            failed.append(repo)
    log(f"Finish. Processed: {total}, Failed repos: {failed}")
    # Partial failure ko bhi Actions me failure dikhana, taaki missing repo output chhupe nahi.
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()

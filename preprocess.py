# from flask import Flask, request, jsonify
# import os, json, zipfile, requests, mimetypes

# app = Flask(__name__)

# BASE = "http://127.0.0.1:5001"   # loopback to the same threaded server

# # -------------------------------
# # Helpers: basic detection (fallback only)
# # -------------------------------
# def is_xlsx(file_path):
#     try:
#         with zipfile.ZipFile(file_path, 'r') as z:
#             return '[Content_Types].xml' in z.namelist()
#     except:
#         return False

# def detect_file_format(file_path):
#     """Fallback content sniffing if extension is missing/unknown."""
#     low = file_path.lower()
#     if low.endswith(".xlsx"):
#         return "xlsx" if is_xlsx(file_path) else "xlsx"  # trust extension anyway
#     if low.endswith(".xls"):
#         return "xls"
#     if low.endswith(".pdf"):
#         try:
#             import PyPDF2
#             with open(file_path, "rb") as f:
#                 PyPDF2.PdfReader(f)
#             return "pdf"
#         except:
#             return "invalid-pdf"
#     if low.endswith(".xml"):
#         return "xml"
#     if low.endswith(".csv"):
#         return "csv"

#     # last-ditch sniffing
#     try:
#         with open(file_path, 'rb') as f:
#             chunk = f.read(2048)
#             txt = chunk.decode(errors='ignore').strip()
#             try:
#                 with open(file_path) as jf:
#                     json.load(jf)
#                 return "json"
#             except:
#                 pass
#             if txt.startswith("<"):
#                 return "xml"
#             if "," in txt or '"' in txt:
#                 return "csv"
#             return "unknown"
#     except:
#         return "error"

# def _forward_file(url: str, path: str, filename: str):
#     """Forward a single file to a target URL with key 'file', safe timeout, and JSON/text handling."""
#     mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
#     try:
#         with open(path, "rb") as f:
#             resp = requests.post(
#                 url,
#                 files={"file": (filename, f, mime)},
#                 timeout=30  # don't hang forever
#             )
#         try:
#             body = resp.json()
#         except Exception:
#             body = resp.text
#         return {"status_code": resp.status_code, "ok": resp.ok, "response": body}
#     except requests.exceptions.RequestException as e:
#         return {"status_code": 0, "ok": False, "error": str(e)}

# # -------------------------------
# # Route: upload (accepts one or many under key 'file')
# # -------------------------------
# @app.post("/upload")
# def preprocess_upload():
#     if "file" not in request.files:
#         return jsonify({"error": "No file provided (use form-data key 'file')"}), 400

#     files = request.files.getlist("file")  # supports single or multiple files under same key
#     if not files:
#         return jsonify({"error": "Empty upload"}), 400

#     os.makedirs("temp_uploaded_file", exist_ok=True)
#     results = []

#     for up in files:
#         if not up.filename:
#             continue

#         filename = up.filename
#         filename_lower = filename.lower()
#         temp_path = os.path.join("temp_uploaded_file", filename)
#         up.save(temp_path)

#         try:
#             # 1) MASTER shortcut (case-insensitive, anywhere in name)
#             if "master" in filename_lower:
#                 target = f"{BASE}/master/upload-master"
#                 action = "forwarded to /master/upload-master"
#                 results.append({
#                     "filename": filename,
#                     "action": action,
#                     **_forward_file(target, temp_path, filename)
#                 })
#                 continue

#             # 2) Route by EXTENSION first (fast & robust)
#             _, ext = os.path.splitext(filename_lower)
#             # map both .xlsx and .xls to the transactions uploader
#             route_by_ext = {
#                 ".xml": f"{BASE}/xml/upload-xml",
#                 ".xlsx": f"{BASE}/transactions/upload-xlsx",
#                 ".xls": f"{BASE}/transactions/upload-xlsx",
#                 ".pdf": f"{BASE}/trade/upload-trade-pdf",
#                 ".csv": f"{BASE}/retail/upload-retail-csv",
#             }
#             target = route_by_ext.get(ext)

#             # 3) If no route from extension, fall back to content detection
#             action = None
#             if not target:
#                 kind = detect_file_format(temp_path)
#                 if kind == "xml":
#                     target = f"{BASE}/xml/upload-xml"
#                 elif kind in ("xlsx", "xls"):
#                     target = f"{BASE}/transactions/upload-xlsx"
#                 elif kind == "pdf":
#                     target = f"{BASE}/trade/upload-trade-pdf"
#                 elif kind == "csv":
#                     target = f"{BASE}/retail/upload-retail-csv"
#                 else:
#                     results.append({
#                         "filename": filename,
#                         "action": "unsupported format",
#                         "detected_format": kind
#                     })
#                     continue
#                 action = f"forwarded by sniffing to {target.replace(BASE,'')}"

#             if not action:
#                 # came from extension map
#                 action = f"forwarded by extension to {target.replace(BASE,'')}"

#             results.append({
#                 "filename": filename,
#                 "action": action,
#                 **_forward_file(target, temp_path, filename)
#             })

#         finally:
#             try:
#                 os.remove(temp_path)
#             except:
#                 pass

#     return jsonify({"processed_files": results})

# @app.get("/health")
# def health():
#     return {"ok": "preprocess service running"}
from flask import Flask, request, jsonify
import os, json, zipfile, requests, mimetypes, uuid, threading, time

app = Flask(__name__)

BASE = "http://127.0.0.1:5001"   # loopback to the same threaded server

# --- Globals for managing async jobs ---
# This dictionary will store the status of each upload job.
# In a production environment, you might use a more robust solution like Redis.
jobs = {}
# A lock to ensure thread-safe access to the 'jobs' dictionary.
jobs_lock = threading.Lock()
# ----------------------------------------


# -------------------------------
# Helpers: basic detection (fallback only)
# -------------------------------
def is_xlsx(file_path):
    try:
        with zipfile.ZipFile(file_path, 'r') as z:
            return '[Content_Types].xml' in z.namelist()
    except:
        return False

def detect_file_format(file_path):
    """Fallback content sniffing if extension is missing/unknown."""
    low = file_path.lower()
    if low.endswith(".xlsx"):
        return "xlsx" if is_xlsx(file_path) else "xlsx"
    if low.endswith(".xls"):
        return "xls"
    if low.endswith(".pdf"):
        return "pdf" # Simplified for this example
    if low.endswith(".xml"):
        return "xml"
    if low.endswith(".csv"):
        return "csv"

    # last-ditch sniffing
    try:
        with open(file_path, 'rb') as f:
            chunk = f.read(2048)
            txt = chunk.decode(errors='ignore').strip()
            if txt.startswith("{") or txt.startswith("["):
                 try:
                    json.loads(txt)
                    return "json"
                 except: pass
            if txt.startswith("<"):
                return "xml"
            if "," in txt or '"' in txt:
                return "csv"
            return "unknown"
    except:
        return "error"

def _forward_file(url: str, path: str, filename: str):
    """Forward a single file to a target URL with key 'file', safe timeout, and JSON/text handling."""
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    try:
        with open(path, "rb") as f:
            resp = requests.post(
                url,
                files={"file": (filename, f, mime)},
                timeout=300  # Increased timeout from 30 to 300 seconds
            )
        try:
            body = resp.json()
        except Exception:
            body = resp.text
        return {"status_code": resp.status_code, "ok": resp.ok, "response": body}
    except requests.exceptions.RequestException as e:
        return {"status_code": 0, "ok": False, "error": str(e)}

# -------------------------------
# Background processing function
# -------------------------------
def process_files_async(job_id, files):
    """
    This function runs in a background thread to process the uploaded files.
    It updates the shared 'jobs' dictionary with the progress.
    """
    os.makedirs("temp_uploaded_file", exist_ok=True)
    
    # Each file is a tuple of (temp_path, original_filename)
    for temp_path, filename in files:
        result = {}
        try:
            filename_lower = filename.lower()
            
            # 1) MASTER shortcut
            if "master" in filename_lower:
                target = f"{BASE}/master/upload-master"
                action = "forwarded to /master/upload-master"
                result = {
                    "filename": filename,
                    "action": action,
                    **_forward_file(target, temp_path, filename)
                }
            else:
                # 2) Route by EXTENSION first
                _, ext = os.path.splitext(filename_lower)
                route_by_ext = {
                    ".xml": f"{BASE}/xml/upload-xml",
                    ".xlsx": f"{BASE}/transactions/upload-xlsx",
                    ".xls": f"{BASE}/transactions/upload-xlsx",
                    ".pdf": f"{BASE}/trade/upload-trade-pdf",
                    ".csv": f"{BASE}/retail/upload-retail-csv",
                }
                target = route_by_ext.get(ext)

                # 3) Fall back to content detection
                action = None
                if not target:
                    kind = detect_file_format(temp_path)
                    route_by_kind = {
                        "xml": f"{BASE}/xml/upload-xml",
                        "xlsx": f"{BASE}/transactions/upload-xlsx",
                        "xls": f"{BASE}/transactions/upload-xlsx",
                        "pdf": f"{BASE}/trade/upload-trade-pdf",
                        "csv": f"{BASE}/retail/upload-retail-csv",
                    }
                    target = route_by_kind.get(kind)
                    if not target:
                        result = {
                            "filename": filename,
                            "action": "unsupported format",
                            "detected_format": kind
                        }
                    else:
                        action = f"forwarded by sniffing to {target.replace(BASE,'')}"
                
                if not action and target:
                    action = f"forwarded by extension to {target.replace(BASE,'')}"
                
                if "action" not in result and target:
                     result = {
                        "filename": filename,
                        "action": action,
                        **_forward_file(target, temp_path, filename)
                    }

        except Exception as e:
            result = {"filename": filename, "action": "processing_error", "error": str(e)}
        finally:
            try:
                os.remove(temp_path) # Clean up the temp file
            except OSError:
                pass # Ignore if file not found

        # --- Update job progress (thread-safe) ---
        with jobs_lock:
            jobs[job_id]["processed_count"] += 1
            jobs[job_id]["results"].append(result)
            jobs[job_id]["progress"] = (jobs[job_id]["processed_count"] / jobs[job_id]["total_files"]) * 100

    # --- Mark job as complete ---
    with jobs_lock:
        jobs[job_id]["status"] = "complete"
        jobs[job_id]["end_time"] = time.time()
        jobs[job_id]["total_duration"] = jobs[job_id]["end_time"] - jobs[job_id]["start_time"]


# -------------------------------
# Route: upload (initiates async processing)
# -------------------------------
@app.post("/upload")
def preprocess_upload():
    if "file" not in request.files:
        return jsonify({"error": "No file provided (use form-data key 'file')"}), 400

    uploaded_files = request.files.getlist("file")
    if not uploaded_files or not uploaded_files[0].filename:
        return jsonify({"error": "Empty upload"}), 400

    os.makedirs("temp_uploaded_file", exist_ok=True)
    
    # Save files temporarily to pass their paths to the background thread
    # We can't pass the file stream objects directly.
    files_to_process = []
    for up in uploaded_files:
        if up.filename:
            temp_path = os.path.join("temp_uploaded_file", f"{uuid.uuid4()}_{up.filename}")
            up.save(temp_path)
            files_to_process.append((temp_path, up.filename))

    if not files_to_process:
        return jsonify({"error": "No valid files to process"}), 400
        
    job_id = str(uuid.uuid4())
    
    # --- Create the job entry ---
    with jobs_lock:
        jobs[job_id] = {
            "status": "in_progress",
            "total_files": len(files_to_process),
            "processed_count": 0,
            "progress": 0.0,
            "results": [],
            "start_time": time.time(),
            "end_time": None,
            "total_duration": None
        }

    # --- Start the background thread ---
    thread = threading.Thread(target=process_files_async, args=(job_id, files_to_process))
    thread.start()

    # --- Return immediately with the job ID ---
    status_url = f"/upload/status/{job_id}"
    return jsonify({"job_id": job_id, "status_url": status_url}), 202

# -------------------------------
# NEW Route: Get processing status
# -------------------------------
@app.get("/upload/status/<job_id>")
def get_upload_status(job_id):
    """
    Frontend polls this endpoint to get progress updates.
    """
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return jsonify({"error": "Job not found"}), 404
        
        # Create a copy to avoid holding the lock while calculating elapsed time
        job_copy = job.copy()

    # Calculate elapsed time outside the lock
    if job_copy["status"] == "in_progress":
        job_copy["elapsed_time"] = time.time() - job_copy["start_time"]
    else:
        job_copy["elapsed_time"] = job_copy["total_duration"]

    return jsonify(job_copy)


@app.get("/health")
def health():
    return {"ok": "preprocess service running"}

if __name__ == '__main__':
    # Ensure you run this with threaded=True to handle concurrent requests
    # (i.e., the status check while the upload is processing).
    app.run(debug=True, threaded=True, port=5001)


from flask import Flask, request, jsonify
from pymongo import MongoClient
import pandas as pd
import io
import re

app = Flask(__name__)

# -------------------------------
# MongoDB Setup
# -------------------------------
client = MongoClient("mongodb://localhost:27017/")
db = client["myDB"]
master_collection = db["master"]
error_collection = db["master_errors"]

# -------------------------------
# File Helpers
# -------------------------------
def detect_file_format(filename):
    if filename.endswith(".xlsx"):
        return "Excel_xlsx"
    elif filename.endswith(".xls"):
        return "Excel_xls"
    elif filename.endswith(".csv"):
        return "CSV"
    elif filename.endswith(".json"):
        return "JSON"
    return "Unknown"

def extract_file(file_bytes, fmt):
    if fmt.startswith("Excel"):
        df = pd.read_excel(io.BytesIO(file_bytes))
    elif fmt == "CSV":
        df = pd.read_csv(io.BytesIO(file_bytes), dtype=str)
    elif fmt == "JSON":
        df = pd.read_json(io.BytesIO(file_bytes))
    else:
        df = pd.DataFrame()
    return df

def clean_string_columns(df):
    str_cols = ["Name", "Email", "Address", "City", "State", "Country", "Gender", 
                "Income", "Customer_Segment", "Phone", "Zipcode"]
    for col in str_cols:
        if col in df.columns:
            df[col] = df[col].astype(str).str.strip()
    return df

# -------------------------------
# Preprocessing / Validation
# -------------------------------
def preprocess_row(row):
    row = row.copy()
    errors = []

    # Check required fields
    if not row.get("Customer_ID") or str(row.get("Customer_ID")).strip() == "":
        errors.append("Missing Customer_ID")
    if not row.get("Name") or str(row.get("Name")).strip() == "":
        errors.append("Missing Name")
    if not row.get("Email") or str(row.get("Email")).strip() == "":
        errors.append("Missing Email")
    if not row.get("Phone") or str(row.get("Phone")).strip() == "":
        errors.append("Missing Phone")

    # If there are errors, send to error collection
    if errors:
        row["error_reason"] = "; ".join(errors)
        return None, row

    # Optional: fill other missing optional fields with demo values
    defaults = {
        "Address": "Demo Address",
        "City": "Demo City",
        "State": "Demo State",
        "Country": "Demo Country",
        "Gender": "Not Specified",
        "Income": "Medium",
        "Customer_Segment": "Regular",
        "Zipcode": "000000"
    }
    for key, val in defaults.items():
        if not row.get(key) or str(row.get(key)).strip() == "":
            row[key] = val

    return row, None


# -------------------------------
# Upload Master Route
# -------------------------------
@app.route("/upload-master", methods=["POST"])
def upload_master():
    if 'file' not in request.files:
        return jsonify({"error": "No file part"}), 400
    up = request.files['file']
    if up.filename == '':
        return jsonify({"error": "No file selected"}), 400

    file_bytes = up.read()
    fmt = detect_file_format(up.filename)
    if fmt not in {"Excel_xlsx", "Excel_xls", "CSV", "JSON"}:
        return jsonify({"error": "Unsupported file format"}), 415

    # --- Extract and clean ---
    df = extract_file(file_bytes, fmt)
    df = clean_string_columns(df)

    # --- Preprocess rows ---
    valid_records = []
    error_records = []
    for _, row in df.iterrows():
        row_dict = row.to_dict()
        processed, error = preprocess_row(row_dict)
        if error:
            error["filename"] = up.filename
            error_records.append(error)
        else:
            valid_records.append(processed)

    # --- Insert into MongoDB ---
    inserted_count = 0
    if valid_records:
        master_collection.insert_many(valid_records)
        inserted_count = len(valid_records)

    error_count = 0
    if error_records:
        error_collection.insert_many(error_records)
        error_count = len(error_records)

    return jsonify({
        "filename": up.filename,
        "total_rows": int(df.shape[0]),
        "valid_rows_inserted": inserted_count,
        "error_rows": error_count,
        "columns": df.columns.tolist()
    })

# -------------------------------
# Health Check
# -------------------------------
@app.get("/health")
def health():
    return {"ok": "server running"}

# -------------------------------
# Run Flask
# -------------------------------
if __name__ == "__main__":
    app.run(debug=True)

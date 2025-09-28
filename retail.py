from flask import Flask, request, jsonify
from pymongo import MongoClient
import pandas as pd
import io

app = Flask(__name__)

# -------------------------------
# MongoDB Setup
# -------------------------------
client = MongoClient("mongodb://localhost:27017/")
db = client["myDB"]
retail_master_collection = db["retail_master"]
retail_error_collection = db["retail_errors"]

# -------------------------------
# File Helpers
# -------------------------------
def extract_csv(file_bytes):
    df = pd.read_csv(io.BytesIO(file_bytes), dtype=str)
    return df

def clean_columns(df):
    # Strip strings
    for col in df.columns:
        df[col] = df[col].astype(str).str.strip()
    return df

# -------------------------------
# Validation / Preprocessing
# -------------------------------
def preprocess_retail_row(row):
    row = row.copy()
    errors = []

    # Required fields
    if not row.get("Transaction_ID") or str(row.get("Transaction_ID")).strip() == "":
        errors.append("Missing Transaction_ID")
    if not row.get("Customer_ID") or str(row.get("Customer_ID")).strip() == "":
        errors.append("Missing Customer_ID")
    if not row.get("Date") or str(row.get("Date")).strip() == "":
        errors.append("Missing Date")
    if not row.get("Amount") or str(row.get("Amount")).strip() == "":
        errors.append("Missing Amount")

    # Convert Date to standard format
    try:
        row["Date"] = pd.to_datetime(row["Date"]).strftime("%Y-%m-%d")
    except:
        errors.append(f"Invalid Date format: {row.get('Date')}")

    if errors:
        row["error_reason"] = "; ".join(errors)
        return None, row

    # Optional fields default values
    defaults = {
        "Total_Purchases": "0",
        "Total_Amount": "0",
        "Product_Category": "Unknown",
        "Product_Brand": "Unknown",
        "Product_Type": "Unknown",
        "Feedback": "No Feedback",
        "Shipping_Method": "Standard",
        "Payment_Method": "Unknown",
        "Order_Status": "Pending",
        "Ratings": "0",
        "products": "Unknown",
        "Year": "0",
        "Month": "Unknown",
        "Time": "00:00:00"
    }
    for key, val in defaults.items():
        if not row.get(key) or str(row.get(key)).strip() == "":
            row[key] = val

    return row, None

# -------------------------------
# Upload Retail CSV API
# -------------------------------
@app.route("/upload-retail-csv", methods=["POST"])
def upload_retail_csv():
    if 'file' not in request.files:
        return jsonify({"error": "No file part"}), 400
    up = request.files['file']
    if up.filename == '':
        return jsonify({"error": "No file selected"}), 400
    if not up.filename.endswith(".csv"):
        return jsonify({"error": "Only CSV files allowed"}), 415

    file_bytes = up.read()
    df = extract_csv(file_bytes)
    df = clean_columns(df)

    valid_records = []
    error_records = []

    for _, row in df.iterrows():
        row_dict = row.to_dict()
        processed, error = preprocess_retail_row(row_dict)
        if error:
            error["filename"] = up.filename
            error_records.append(error)
        else:
            valid_records.append(processed)

    if valid_records:
        retail_master_collection.insert_many(valid_records)
    if error_records:
        retail_error_collection.insert_many(error_records)

    return jsonify({
        "filename": up.filename,
        "total_rows": int(df.shape[0]),
        "valid_rows_inserted": len(valid_records),
        "error_rows": len(error_records),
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

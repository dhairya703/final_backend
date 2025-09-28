from flask import Flask, request, jsonify
from pymongo import MongoClient
import pandas as pd
import xml.etree.ElementTree as ET

app = Flask(__name__)

# -------------------------------
# MongoDB Setup
# -------------------------------
client = MongoClient("mongodb://localhost:27017/")
db = client["myDB"]
xml_master_collection = db["xml_master"]
xml_error_collection = db["xml_errors"]

# -------------------------------
# XML Helpers
# -------------------------------
def xml_to_dataframe(file_bytes):
    """Convert XML <Customer> elements to DataFrame"""
    tree = ET.ElementTree(ET.fromstring(file_bytes))
    root = tree.getroot()
    records = []
    for customer in root.findall("Customer"):
        record = {}
        for elem in customer:
            record[elem.tag] = elem.text if elem.text else ""
        records.append(record)
    return pd.DataFrame(records)

def preprocess_xml_row(row):
    """Check required fields and fill defaults for XML"""
    row = row.copy()
    errors = []

    # Required field: CUST_ID
    if not row.get("CUST_ID") or str(row.get("CUST_ID")).strip() == "":
        errors.append("Missing CUST_ID")

    if errors:
        row["error_reason"] = "; ".join(errors)
        return None, row

    # Fill missing optional numeric/demo fields
    defaults = {
        "BALANCE": "0", "BALANCE_FREQUENCY": "0", "PURCHASES": "0",
        "ONEOFF_PURCHASES": "0", "INSTALLMENTS_PURCHASES": "0", "CASH_ADVANCE": "0",
        "PURCHASES_FREQUENCY": "0", "ONEOFF_PURCHASES_FREQUENCY": "0",
        "PURCHASES_INSTALLMENTS_FREQUENCY": "0", "CASH_ADVANCE_FREQUENCY": "0",
        "CASH_ADVANCE_TRX": "0", "PURCHASES_TRX": "0", "CREDIT_LIMIT": "0",
        "PAYMENTS": "0", "MINIMUM_PAYMENTS": "0", "PRC_FULL_PAYMENT": "0",
        "TENURE": "0"
    }
    for key, val in defaults.items():
        if not row.get(key) or str(row.get(key)).strip() == "":
            row[key] = val

    return row, None

# -------------------------------
# Upload XML API
# -------------------------------
@app.route("/upload-xml", methods=["POST"])
def upload_xml():
    if 'file' not in request.files:
        return jsonify({"error": "No file part"}), 400
    up = request.files['file']
    if up.filename == '':
        return jsonify({"error": "No file selected"}), 400
    if not up.filename.endswith(".xml"):
        return jsonify({"error": "Only XML files allowed"}), 415

    file_bytes = up.read()
    df = xml_to_dataframe(file_bytes)

    valid_records = []
    error_records = []

    for _, row in df.iterrows():
        row_dict = row.to_dict()
        processed, error = preprocess_xml_row(row_dict)
        if error:
            error["filename"] = up.filename
            error_records.append(error)
        else:
            valid_records.append(processed)

    if valid_records:
        xml_master_collection.insert_many(valid_records)
    if error_records:
        xml_error_collection.insert_many(error_records)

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

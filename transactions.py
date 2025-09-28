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

transactions_master_collection = db["transactions_master"]   # valid transactions
transactions_error_collection = db["transactions_errors"]    # invalid/error transactions
master_collection = db["master"]                             # valid Customer IDs

# -------------------------------
# File Helpers
# -------------------------------
def extract_xlsx(file_bytes):
    """Read Excel file into pandas DataFrame"""
    df = pd.read_excel(io.BytesIO(file_bytes), dtype=str)
    df.columns = [c.strip() for c in df.columns]
    for col in df.columns:
        df[col] = df[col].astype(str).str.strip()
    return df

# -------------------------------
# Validation Logic
# -------------------------------
def validate_transactions(df):
    required_fields = [
        "transaction id", "Customer id", "timestamp",
        "transaction type", "merchant_category", "amount (INR)",
        "transaction_status", "fraud_flag"
    ]

    # Ensure error_reason column exists
    if "error_reason" not in df.columns:
        df["error_reason"] = ""

    # Flag missing required fields
    for field in required_fields:
        if field not in df.columns:
            raise ValueError(f"Missing required column: {field}")
        mask_missing = df[field].isna() | (df[field].str.strip() == "")
        df.loc[mask_missing, "error_reason"] += f"; Missing {field}"

    # Validate amount
    def check_amount(x):
        try:
            val = float(x)
            return None if val >= 0 else "Amount cannot be negative"
        except:
            return f"Invalid amount: {x}"

    df["amount_error"] = df["amount (INR)"].apply(check_amount)
    df.loc[df["amount_error"].notna(), "error_reason"] += "; " + df.loc[df["amount_error"].notna(), "amount_error"]
    df.drop(columns=["amount_error"], inplace=True)

    # Validate fraud_flag
    def check_fraud(x):
        try:
            val = int(x)
            return None if val in [0, 1] else "Fraud flag must be 0 or 1"
        except:
            return "Fraud flag must be integer"

    df["fraud_error"] = df["fraud_flag"].apply(check_fraud)
    df.loc[df["fraud_error"].notna(), "error_reason"] += "; " + df.loc[df["fraud_error"].notna(), "fraud_error"]
    df.drop(columns=["fraud_error"], inplace=True)

    # Validate timestamp
    def check_timestamp(x):
        try:
            return pd.to_datetime(x).strftime("%Y-%m-%d %H:%M:%S")
        except:
            return None

    parsed_ts = df["timestamp"].apply(check_timestamp)
    mask_invalid_ts = parsed_ts.isna()
    df.loc[mask_invalid_ts, "error_reason"] += "; Invalid timestamp"
    df.loc[~mask_invalid_ts, "timestamp"] = parsed_ts[~mask_invalid_ts]

    # Validate Customer ID against master (make sure master has Customer_ID field)
    master_customer_ids = set(str(doc["Customer_ID"]) for doc in master_collection.find({}, {"Customer_ID": 1, "_id": 0}))
    mask_invalid_master = ~df["Customer id"].isin(master_customer_ids)
    df.loc[mask_invalid_master, "error_reason"] += "; Customer ID not in master"

    # Split valid/error
    errors = df[df["error_reason"].str.strip() != ""].copy()
    valid = df[df["error_reason"].str.strip() == ""].copy()

    if "error_reason" in valid.columns:
        valid = valid.drop(columns=["error_reason"])

    return valid, errors

# -------------------------------
# Upload Excel API
# -------------------------------
@app.route("/upload-xlsx", methods=["POST"])
def upload_xlsx():
    if 'file' not in request.files:
        return jsonify({"error": "No file part"}), 400
    up = request.files['file']
    if up.filename == '' or not up.filename.lower().endswith(".xlsx"):
        return jsonify({"error": "Please upload a .xlsx file"}), 400

    try:
        file_bytes = up.read()
        df = extract_xlsx(file_bytes)
    except Exception as e:
        return jsonify({"error": f"Failed to read Excel: {str(e)}"}), 415

    # Validation
    try:
        valid_df, error_df = validate_transactions(df)
    except Exception as e:
        return jsonify({"error": str(e)}), 422

    valid_records = valid_df.to_dict(orient="records")
    error_records = error_df.to_dict(orient="records")

    if valid_records:
        transactions_master_collection.insert_many(valid_records, ordered=False)
    if error_records:
        transactions_error_collection.insert_many(error_records, ordered=False)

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
    return {"ok": "transactions service running"}

if __name__ == "__main__":
    app.run(debug=True)
